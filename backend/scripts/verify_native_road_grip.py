"""Measure CARLA's wheel contact response in an isolated Windows engine."""
from __future__ import annotations

import argparse
from importlib.metadata import version as package_version
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

from verify_world_dynamics import DT, isolated_port, lane_fixture, listener_pids, observe_resources, require_available, wait_for_child


TARGET_SPEED = 6.
STOP_SPEED = .15
MAX_PHYSICS_CONFIRM_TICKS = 4


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def wheel_values(vehicle, field):
    return [float(getattr(wheel, field)) for wheel in vehicle.get_physics_control().wheels]


def apply_wheel_values(vehicle, field, values):
    physics = vehicle.get_physics_control()
    wheels = physics.wheels
    for wheel, value in zip(wheels, values, strict=True):
        setattr(wheel, field, value)
    physics.wheels = wheels
    vehicle.apply_physics_control(physics)


def values_match(observed, expected):
    return len(observed) == len(expected) and all(
        math.isclose(actual, value, abs_tol=1e-5) for actual, value in zip(observed, expected, strict=True))


def assert_values(observed, expected):
    require(values_match(observed, expected), f"Wheel control readback mismatch: {observed}, expected {expected}")


def tick(world, previous):
    frame = world.tick()
    current = world.get_snapshot()
    require(current.frame == frame == previous.frame + 1
            and math.isclose(current.timestamp.elapsed_seconds - previous.timestamp.elapsed_seconds, DT, abs_tol=1e-6),
            "Native world did not confirm the requested synchronous step")
    return current


def confirm_wheel_values(world, snapshot, actor, field, expected, observations):
    # CARLA sends apply_physics_control asynchronously. Confirm after a bounded
    # number of actual synchronous steps of this isolated world.
    for _ in range(MAX_PHYSICS_CONFIRM_TICKS):
        snapshot = tick(world, snapshot)
        observed = wheel_values(actor, field)
        observations.append({"frame": snapshot.frame, "values": observed})
        if values_match(observed, expected):
            return snapshot, observed
    assert_values(observed, expected)


def vector_dot(left, right):
    return left.x * right.x + left.y * right.y + left.z * right.z


def braking_trial(carla, world, actor, start, field, coefficient, witness, witness_values, evidence):
    forward = start.transform.get_forward_vector()
    snapshot = world.get_snapshot()
    actor.apply_control(carla.VehicleControl(brake=1., hand_brake=True))
    for _ in range(16):
        snapshot = tick(world, snapshot)
    baseline = wheel_values(actor, field)
    require(bool(baseline) and all(math.isfinite(value) and value > 0 for value in baseline), "Missing native wheel baseline")
    target = [coefficient] * len(baseline)
    evidence.update(actorId=actor.id, configuredValue=coefficient, baseline=baseline,
                    applyReadback=[], restoreReadback=[], restoredBaseline=False)
    try:
        apply_wheel_values(actor, field, target)
        snapshot, native_readback = confirm_wheel_values(world, snapshot, actor, field, target, evidence["applyReadback"])
        assert_values(wheel_values(witness, field), witness_values)
        actor.apply_control(carla.VehicleControl())
        for _ in range(3):
            snapshot = tick(world, snapshot)
        actor.set_target_velocity(carla.Vector3D(x=forward.x * TARGET_SPEED, y=forward.y * TARGET_SPEED,
                                                  z=forward.z * TARGET_SPEED))
        snapshot = tick(world, snapshot)
        initial = snapshot.find(actor.id)
        point = initial.get_transform().location
        initial_velocity = initial.get_velocity()
        initial_speed = vector_dot(initial_velocity, forward)
        require(abs(initial_speed - TARGET_SPEED) < .3,
                f"Native initial speed differs from the planned fixture: {initial_speed:.3f} m/s")
        start_frame = snapshot.frame
        actor.apply_control(carla.VehicleControl(brake=1.))
        samples = []
        settled = 0
        for _ in range(240):
            snapshot = tick(world, snapshot)
            witness_snapshot = snapshot.find(actor.id)
            require(witness_snapshot is not None, "Native braking vehicle disappeared from the world snapshot")
            transform = witness_snapshot.get_transform()
            velocity = witness_snapshot.get_velocity()
            speed = math.hypot(velocity.x, velocity.y, velocity.z)
            distance = vector_dot(transform.location - point, forward)
            samples.append({"frame": snapshot.frame, "speedMps": speed, "distanceM": distance})
            settled = settled + 1 if speed <= STOP_SPEED else 0
            if settled >= 3:
                break
        require(settled >= 3, "Vehicle did not reach the stopping threshold within 12 simulation seconds")
        last = samples[-settled]
        control = actor.get_control()
        require(control.brake == 1. and control.throttle == 0., "Native braking command readback disagrees")
        assert_values(wheel_values(actor, field), target)
        evidence.update(readback=native_readback, otherActorControlUnchanged=True, startFrame=start_frame,
                        initialSpeedMps=initial_speed, stopDistanceM=last["distanceM"],
                        stopTimeS=(last["frame"] - start_frame) * DT, samples=samples)
    finally:
        apply_wheel_values(actor, field, baseline)
        confirm_wheel_values(world, world.get_snapshot(), actor, field, baseline, evidence["restoreReadback"])
        assert_values(wheel_values(witness, field), witness_values)
        evidence["restoredBaseline"] = True


def probe(carla, world, field, report):
    require(not list(world.get_actors().filter("vehicle.*")), "Isolated test world already has vehicles")
    world_map = world.get_map()
    start, _, distant = lane_fixture(world_map)
    report["road"] = {"id": start.road_id, "lane": start.lane_id, "startM": start.s}
    test_location, witness_location = start.transform, distant.transform
    test_location.location.z += .4
    witness_location.location.z += .4
    library = world.get_blueprint_library()
    witness = world.spawn_actor(library.find("vehicle.tesla.model3"), witness_location)
    report["vehicles"] = {}
    try:
        witness.apply_control(carla.VehicleControl(brake=1., hand_brake=True))
        witness_values = wheel_values(witness, field)
        for blueprint, order in (("vehicle.tesla.model3", (.1, .9)), ("vehicle.nissan.patrol", (.9, .1))):
            trials = {}
            report["vehicles"][blueprint] = {"trials": trials}
            for coefficient in order:
                actor = world.spawn_actor(library.find(blueprint), test_location)
                try:
                    evidence = trials[str(coefficient)] = {}
                    braking_trial(carla, world, actor, start, field, coefficient, witness, witness_values, evidence)
                finally:
                    require(actor.destroy(), f"CARLA refused fixture cleanup for actor {actor.id}")
            low, high = trials["0.1"], trials["0.9"]
            initial_speed_delta = abs(low["initialSpeedMps"] - high["initialSpeedMps"])
            distance_delta = low["stopDistanceM"] - high["stopDistanceM"]
            report["vehicles"][blueprint].update(initialSpeedDeltaMps=initial_speed_delta, distanceDeltaM=distance_delta)
            require(initial_speed_delta < .3, "Native starting speeds do not match within 0.3 m/s")
            require(distance_delta > .25 and low["stopTimeS"] > high["stopTimeS"],
                    "Native braking did not confirm longer stopping at the lower configured wheel value")
    finally:
        require(witness.destroy(), "CARLA refused witness cleanup")


def verify(args, report):
    require(sys.platform == "win32", "This proof launches an isolated Windows CARLA package")
    import carla

    wheel = package_version("carla")
    executable_name = {"1.0": "CarlaUnreal", "0.9.16": "CarlaUE4"}.get(wheel)
    require(executable_name is not None, f"Unsupported test wheel version {wheel}")
    field = "friction_force_multiplier" if wheel == "1.0" else "tire_friction"
    root = args.carla_root.resolve(strict=True)
    executable = root / executable_name / f"Binaries/Win64/{executable_name}-Win64-Shipping.exe"
    require(executable.is_file(), f"Windows shipping binary unavailable: {executable}")
    ports = tuple(range(args.port, args.port + 3))
    require_available(ports)
    live = listener_pids((2000,))[2000]
    with TemporaryDirectory(prefix="aistar-native-grip-", ignore_cleanup_errors=True) as temp:
        directory = Path(temp)
        output_path = directory / "engine.log"
        with output_path.open("wb") as output:
            engine = subprocess.Popen(
                [str(executable), executable_name, "-NullRHI", "-nosound", "-unattended",
                 "-SaveToUserDir", f"-UserDir={temp}", f"-carla-rpc-port={ports[0]}",
                 f"-carla-streaming-port={ports[1]}", f"-carla-secondary-port={ports[2]}"],
                cwd=root, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        stop = Event()
        guard = Thread(target=observe_resources, args=(engine, stop, live, report), daemon=True)
        guard.start()
        report.update(stage="engine-readiness", enginePid=engine.pid, ports=ports, rendering="NullRHI",
                      wheelField=field)
        try:
            if wheel == "0.9.16":
                from verify_opendrive_0916 import wait_ue4
                client, world, version = wait_ue4(carla, engine, ports, args.startup_timeout, report)
            else:
                client, world, version = wait_for_child(carla, engine, ports, args.startup_timeout)
            client.set_timeout(10.)
            report.update(stage="synchronous-fixture", engineVersion=version, worldId=str(world.id), map=world.get_map().name)
            before = world.get_settings()
            settings = world.get_settings()
            settings.synchronous_mode, settings.fixed_delta_seconds, settings.no_rendering_mode = True, DT, True
            world.apply_settings(settings)
            try:
                report["stage"] = "native-wheel-control-and-braking"
                probe(carla, world, field, report)
            finally:
                world.apply_settings(before)
            require(listener_pids(ports) == {port: {engine.pid} for port in ports}, "Isolated listener ownership changed")
            require(not report["resourceGuard"].get("aborted"), "Resource monitor aborted the isolated engine")
            report.update(stage="complete", passed=True)
        finally:
            stop.set()
            guard.join(8.)
            if engine.poll() is None:
                engine.terminate()
                engine.wait(timeout=15)
            require(not any(listener_pids(ports).values()), "An isolated listener remained after engine cleanup")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--port", default=24890, type=isolated_port)
    parser.add_argument("--startup-timeout", type=int, default=75)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = {"schemaVersion": "1.0", "scope": "CARLA native wheel parameters and stopping response",
              "simulationStepSeconds": DT, "stopSpeedThresholdMps": STOP_SPEED, "targetInitialSpeedMps": TARGET_SPEED,
              "passed": False}
    try:
        verify(args, report)
    except Exception as error:
        report.update(passed=False, error=f"{type(error).__name__}: {error}")
    output = json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
