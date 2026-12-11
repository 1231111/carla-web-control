"""Drive CARLA 1.0 through the verified traffic-rule junction in an isolated process."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from importlib.metadata import version as package_version
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

from verify_world_dynamics import DT, isolated_port, listener_pids, observe_resources, require_available, wait_for_child

from infrastructure.carla.manual_traffic_review import TrafficReview, lane_key, read_sample, read_stop_lines
from infrastructure.carla.manual_turn_policy import load_turn_policy


SPEED_MPS = 3.
PATH_INTERVAL_M = .4
LEFT_LANE = (22, 0, 1)
RIGHT_LANE = (22, 0, 2)


@dataclass(frozen=True)
class Trial:
    name: str
    entry_lane: tuple[int, int, int]
    signal: str
    movement: str
    events: tuple[tuple[str, str], ...] = ()


TRIALS = (
    Trial("red-left", LEFT_LANE, "Red", "left", (("red-stop-line", "confirmed"),)),
    Trial("green-left", LEFT_LANE, "Green", "left"),
    Trial("green-wrong-direction", LEFT_LANE, "Green", "right", (("wrong-turn", "confirmed"),)),
    Trial("red-right-review", RIGHT_LANE, "Red", "right", (("red-stop-line", "review-required"),)),
    Trial("red-stop-before-line", LEFT_LANE, "Red", "stopped"),
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def xy(location):
    return location.x, location.y


def native_waypoint(native_map, road, lane, s):
    waypoint = native_map.get_waypoint_xodr(road, lane, s)
    require(waypoint is not None, f"Missing native waypoint on {road}/{lane} at s={s}")
    return waypoint


def follow_native(waypoint, roads, complete):
    points = [waypoint]
    for _ in range(240):
        if complete(waypoint):
            return points
        candidates = [row for row in waypoint.next(PATH_INTERVAL_M) if row.road_id in roads]
        require(len(candidates) == 1, f"Expected one native path at {lane_key(waypoint)}, got "
                f"{[lane_key(row) for row in candidates]}")
        waypoint = candidates[0]
        points.append(waypoint)
    raise RuntimeError("Native path did not reach its intended outlet")


def lane_change(start, end):
    """Join two native junction lanes while the native vehicle remains in motion."""
    p, q = xy(start.transform.location), xy(end.transform.location)
    start_vector = xy(start.transform.get_forward_vector())
    end_vector = xy(end.transform.get_forward_vector())
    points = []
    for i in range(1, 28):
        t = i / 27
        points.append(tuple(
            (2 * t**3 - 3 * t**2 + 1) * x + (-2 * t**3 + 3 * t**2) * y
            + (t**3 - 2 * t**2 + t) * 9 * start_dir + (t**3 - t**2) * 10 * end_dir
            for x, y, start_dir, end_dir in zip(p, q, start_vector, end_vector, strict=True)
        ))
    return points


def route(native_map, trial):
    start = native_waypoint(native_map, 22, trial.entry_lane[2], 12.)
    if trial.movement != "right":
        waypoints = follow_native(start, {22, 100, 6}, lambda row: row.road_id == 6 and row.s <= 78)
        return start, [xy(row.transform.location) for row in waypoints]
    if trial.entry_lane == RIGHT_LANE:
        waypoints = follow_native(start, {22, 33, 7}, lambda row: row.road_id == 7 and row.s >= 12)
        return start, [xy(row.transform.location) for row in waypoints]
    incoming = follow_native(start, {22, 100}, lambda row: row.road_id == 100 and row.s <= 35)
    joining = native_waypoint(native_map, 33, 1, 17.)
    outgoing = follow_native(joining, {33, 7}, lambda row: row.road_id == 7 and row.s >= 12)
    return (start, [xy(row.transform.location) for row in incoming] + lane_change(incoming[-1], joining)
            + [xy(row.transform.location) for row in outgoing[1:]])


class Driver:
    def __init__(self, carla, path):
        self.carla, self.path = carla, path
        self.progress = 0
        self.throttle_integral = 0.

    def control(self, pose, speed, braking):
        if braking:
            return self.carla.VehicleControl(brake=1.)
        x, y = xy(pose.location)
        limit = min(len(self.path), self.progress + 24)
        self.progress = min(range(self.progress, limit), key=lambda index: math.dist((x, y), self.path[index]))
        lookahead = self.progress
        distance = 0.
        while distance < 2.7 and lookahead + 1 < len(self.path):
            distance += math.dist(self.path[lookahead], self.path[lookahead + 1])
            lookahead += 1
        target_x, target_y = self.path[lookahead]
        yaw = math.radians(pose.rotation.yaw)
        angle = math.atan2(target_y - y, target_x - x) - yaw
        steering = math.atan2(2 * 2.85 * math.sin(angle), max(1., math.hypot(target_x - x, target_y - y))) / .6
        speed_error = SPEED_MPS - speed
        self.throttle_integral = max(0., min(.22, self.throttle_integral + .03 * DT * speed_error))
        return self.carla.VehicleControl(throttle=min(.4, max(0., .12 * speed_error + self.throttle_integral)),
                                         brake=min(.35, max(0., -.18 * speed_error - .07)),
                                         steer=max(-.9, min(.9, steering)))


def tick(world, previous):
    frame = world.tick()
    current = world.get_snapshot()
    require(current.frame == frame == previous.frame + 1
            and math.isclose(current.timestamp.elapsed_seconds - previous.timestamp.elapsed_seconds, DT, abs_tol=1e-6),
            "Isolated CARLA did not advance by one 50 ms simulation step")
    return current


def run_trial(carla, world, native_map, policy, lines, trial, result):
    start, path = route(native_map, trial)
    candidates = [line for line in lines if line.lane == trial.entry_lane]
    require(len(candidates) == 1, f"Expected one native stop line for {trial.entry_lane}")
    line = candidates[0]
    light = line.actor
    light.freeze(True)
    expected_signal = getattr(carla.TrafficLightState, trial.signal)
    light.set_state(expected_signal)
    pose = start.transform
    pose.location.z += .4
    blueprint = world.get_blueprint_library().find("vehicle.tesla.model3")
    ego = world.spawn_actor(blueprint, pose)
    try:
        records, changes = [], []
        result.update(egoId=ego.id, signalId=light.id, signal=trial.signal, entryLane=trial.entry_lane,
                      movement=trial.movement, expectedEvents=trial.events, frames=records, updates=changes)
        ego.apply_control(carla.VehicleControl(brake=1., hand_brake=True))
        snapshot = world.get_snapshot()
        for _ in range(20):
            snapshot = tick(world, snapshot)
        require(light.get_state() == expected_signal, "Native signal did not apply the intended state")
        require(snapshot.find(ego.id) is not None, "Native vehicle did not appear in the snapshot")
        review = TrafficReview(world.id, ego.id, trial.name, policy)
        driver = Driver(carla, path)
        observed_crossing = None
        exited = None
        in_junction = False
        prev_row = None
        braking = False
        settled = 0
        for _ in range(520):
            actor = snapshot.find(ego.id)
            require(actor is not None, "Native vehicle disappeared")
            pose = actor.get_transform()
            velocity = actor.get_velocity()
            speed = math.hypot(velocity.x, velocity.y, velocity.z)
            sample = read_sample(world, native_map, ego, carla, lines)
            row = {"frame": snapshot.frame, "time": snapshot.timestamp.elapsed_seconds,
                   "vehiclePosition": (pose.location.x, pose.location.y, pose.location.z),
                   "speedMps": speed, "yawDeg": pose.rotation.yaw}
            records.append(row)
            if sample is None:
                review.break_observation()
            else:
                require(sample.frame == snapshot.frame, "Sample does not correspond to the native frame")
                along, lateral = line.project(sample)
                row.update(lane=sample.lane, junction=sample.junction, front=(sample.x, sample.y, sample.z),
                           alongStopLineM=along, lateralStopLineM=lateral,
                           red=light.id in sample.red)
                changes.extend(review.update(sample, lines))
                if observed_crossing is None and prev_row and prev_row.get("lane") == trial.entry_lane \
                        and prev_row["alongStopLineM"] < 0 <= along:
                    observed_crossing = (prev_row["frame"], sample.frame)
                if sample.junction == policy.junction_id:
                    in_junction = True
                elif in_junction and sample.lane is not None and sample.junction is None and exited is None:
                    exited = (sample.frame, sample.lane, sample.yaw)
                if trial.movement == "stopped" and along >= -3:
                    braking = True
            if braking:
                settled = settled + 1 if speed <= .15 else 0
            if (trial.movement == "stopped" and settled >= 12) or (exited and sample and sample.frame >= exited[0] + 12):
                break
            control = driver.control(pose, speed, braking)
            row["requestedControl"] = {"throttle": control.throttle, "brake": control.brake, "steer": control.steer}
            ego.apply_control(control)
            snapshot = tick(world, snapshot)
            prev_row = row
        events = list(review.events.values())
        result.update(events=events, coveredTransitions=review.covered, crossingFrames=observed_crossing,
                      actualExit=exited, braking=braking, settledFrames=settled)
        require(light.get_state() == expected_signal, "Native signal changed during the trial")
        if trial.movement == "stopped":
            require(settled >= 12 and observed_crossing is None and exited is None and review.covered == 0
                    and records[-1].get("alongStopLineM", 0.) < 0, "Vehicle did not demonstrably stop before the line")
        else:
            require(observed_crossing and observed_crossing[1] == observed_crossing[0] + 1,
                    "No continuous native stop-line crossing observed")
            exits = policy.left_exits if trial.movement == "left" else policy.right_exits
            require(exited and exited[1] in exits and review.covered == 1, "Vehicle did not traverse the intended junction exit")
        require(tuple((event["kind"], event["status"]) for event in events) == trial.events,
                f"Observed traffic events differ from expected: {events}")
        require(all(event["egoId"] == ego.id and event["worldId"] == str(world.id) for event in events),
                "Traffic event provenance does not match the isolated native vehicle")
        if events:
            witnessed_frames = {row["frame"]: row for row in records}
            for event in events:
                if event["kind"] == "red-stop-line":
                    require((event["previousFrame"], event["frame"]) == observed_crossing
                            and all(witnessed_frames[frame]["red"] for frame in observed_crossing),
                            "Reported red crossing does not match the native frames and observed light")
                    if event["status"] == "confirmed":
                        require(event["exitFrame"] == exited[0], "Red event did not use the witnessed exit frame")
                else:
                    require((event["entryFrame"], event["frame"]) == (observed_crossing[1], exited[0])
                            and tuple(event["exitLane"]) == exited[1]
                            and event["allowed"] == policy.incoming_lanes[trial.entry_lane]
                            and event["movement"] == trial.movement, "Wrong turn does not match the native lane/movement")
        result["passed"] = True
    finally:
        require(ego.destroy(), f"CARLA refused fixture cleanup for actor {ego.id}")


def probe(carla, client, world, report):
    require(not list(world.get_actors().filter("vehicle.*")), "Isolated CARLA already has vehicles")
    native_map = world.get_map()
    policy = load_turn_policy(native_map)
    require(policy is not None, "Native map does not match the verified traffic-rule fixture")
    lines = read_stop_lines(world)
    report.update(map=native_map.name, mapSha256=policy.map_sha256, junctionId=policy.junction_id, trials={})
    for trial in TRIALS:
        result = report["trials"][trial.name] = {"passed": False}
        try:
            run_trial(carla, world, native_map, policy, lines, trial, result)
        except (RuntimeError, ValueError) as error:
            result.update(passed=False, error=f"{type(error).__name__}: {error}")
    require(all(result["passed"] for result in report["trials"].values()), "One or more native traffic scenarios failed")


def verify(args, report, *, scenario_probe=probe):
    require(sys.platform == "win32", "This proof launches an isolated Windows CARLA package")
    import carla

    require(package_version("carla") == "1.0", "The fixture requires a matching CARLA 1.0 Python package")
    root = args.carla_root.resolve(strict=True)
    executable = root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    require(executable.is_file(), f"Missing CARLA 1.0 shipping binary: {executable}")
    ports = tuple(range(args.port, args.port + 3))
    require_available(ports)
    live = listener_pids((2000,))[2000]
    with TemporaryDirectory(prefix="aistar-manual-traffic-", ignore_cleanup_errors=True) as temp:
        with (Path(temp) / "engine.log").open("wb") as output:
            engine = subprocess.Popen(
                [str(executable), "CarlaUnreal", "-NullRHI", "-nosound", "-unattended",
                 "-SaveToUserDir", f"-UserDir={temp}", f"-carla-rpc-port={ports[0]}",
                 f"-carla-streaming-port={ports[1]}", f"-carla-secondary-port={ports[2]}"],
                cwd=root, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        stop = Event()
        guard = Thread(target=observe_resources, args=(engine, stop, live, report), daemon=True)
        guard.start()
        report.update(stage="engine-readiness", enginePid=engine.pid, ports=ports, rendering="NullRHI")
        try:
            client, world, version = wait_for_child(carla, engine, ports, args.startup_timeout)
            client.set_timeout(10.)
            report.update(stage="synchronous-fixture", engineVersion=version, worldId=str(world.id))
            before = world.get_settings()
            settings = world.get_settings()
            settings.synchronous_mode, settings.fixed_delta_seconds, settings.no_rendering_mode = True, DT, True
            world.apply_settings(settings)
            try:
                report["stage"] = "native-traffic-motion"
                scenario_probe(carla, client, world, report)
            finally:
                if engine.poll() is None:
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
            report["isolatedListenersClosed"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--port", default=24910, type=isolated_port)
    parser.add_argument("--startup-timeout", type=int, default=75)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = {"schemaVersion": "1.0", "scope": "Native manual-driving traffic evidence",
              "simulationStepSeconds": DT, "passed": False}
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
