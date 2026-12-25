"""Verify CARLA 1.0 native dynamics in a new, isolated Windows engine.

Run with the Python client matching the engine:
  python modules/simulation/services/simulation-service/tools/verify_world_dynamics.py --carla-root <1.0 package>

The JSON report covers throttle, coasting, braking, steering, vehicle contact
and Traffic Manager control for two vehicles. Exit 0 means the functional
checks passed. Wall-clock data describes the isolated NullRHI workload. It
excludes camera, LiDAR and hardware-in-loop timing.
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
from dataclasses import replace
from importlib.metadata import version as package_version
import json
import math
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infrastructure.carla.traffic_manager_adapter import CarlaTrafficManagerAdapter
from shared.config import load_carla_settings


DT = .05
SEPARATION = 16.


def isolated_port(value):
    port = int(value)
    if not 24000 <= port <= 47996:
        raise argparse.ArgumentTypeError("use a test port from 24000 to 47996")
    return port


def require_available(ports):
    with ExitStack() as stack:
        for port in ports:
            server = stack.enter_context(socket.socket())
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                server.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(f"Test port {port} is unavailable") from exc


def listener_pids(ports):
    report = subprocess.run(
        ["netstat.exe", "-ano", "-p", "TCP"],
        capture_output=True, text=True, errors="replace", timeout=6, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    owners = {port: set() for port in ports}
    for line in report.stdout.splitlines():
        fields = line.split()
        if len(fields) == 5 and fields[2] in {"0.0.0.0:0", "[::]:0"}:
            _, _, raw_port = fields[1].rpartition(":")
            if raw_port.isdecimal() and int(raw_port) in owners and fields[-1].isdecimal():
                owners[int(raw_port)].add(int(fields[-1]))
    return owners


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("memoryLoad", wintypes.DWORD),
                ("totalPhys", ctypes.c_uint64), ("availPhys", ctypes.c_uint64),
                ("totalPageFile", ctypes.c_uint64), ("availPageFile", ctypes.c_uint64),
                ("totalVirtual", ctypes.c_uint64), ("availVirtual", ctypes.c_uint64),
                ("availExtendedVirtual", ctypes.c_uint64)]


def available_memory():
    status = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise RuntimeError("Could not read host memory")
    return {"physicalBytes": status.availPhys, "commitAvailableBytes": status.availPageFile}


def observe_resources(child, stop, live_owners, report):
    """Record read-only host health and stop only the isolated test engine."""
    health = report["resourceGuard"] = {"minimumAvailablePhysicalBytes": None,
                                        "observedLiveOwnersAtStart": sorted(live_owners), "samples": []}
    started = time.monotonic()
    while child.poll() is None and not stop.is_set():
        memory = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
        try:
            current_live = listener_pids((2000,))[2000]
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
                raise RuntimeError("available memory query failed")
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            health["aborted"] = f"read-only resource query failed: {error}"
        else:
            health["samples"].append({"elapsedSec": round(time.monotonic() - started, 3),
                                      "availablePhysicalBytes": memory.availPhys, "liveOwners": sorted(current_live)})
            previous = health["minimumAvailablePhysicalBytes"]
            health["minimumAvailablePhysicalBytes"] = min(previous, memory.availPhys) if previous is not None else memory.availPhys
            if memory.availPhys < 2 * 1024**3:
                health["aborted"] = "available physical memory fell below 2 GiB"
            elif current_live != live_owners:
                health["aborted"] = "read-only production CARLA listener ownership changed"
        if "aborted" in health:
            if child.poll() is None:
                child.terminate()
            return
        stop.wait(4.)


def wait_for_child(carla, engine, ports, timeout, *, client_workers=0):
    deadline = time.monotonic() + timeout
    last_error = "waiting for listeners"
    client = None
    while time.monotonic() < deadline:
        if engine.poll() is not None:
            raise RuntimeError(f"Isolated CARLA exited with status {engine.returncode}")
        owners = listener_pids(ports)
        if any(pids - {engine.pid} for pids in owners.values()):
            raise RuntimeError(f"Isolated CARLA ports have an unexpected owner: {owners}")
        if all(pids == {engine.pid} for pids in owners.values()):
            try:
                if client is None:
                    client = (carla.Client("127.0.0.1", ports[0], client_workers) if client_workers
                              else carla.Client("127.0.0.1", ports[0]))
                    client.set_timeout(2.)
                version = client.get_server_version()
                if version != client.get_client_version():
                    raise ValueError(f"Isolated CARLA server/client version mismatch: {version}")
                world = client.get_world()
                if world.get_snapshot().frame > 0:
                    return client, world, version
            except (RuntimeError, UnicodeDecodeError) as exc:
                # Boost may format a transient Windows socket error using the
                # system code page. The Python binding expects UTF-8.
                last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(.4)
    raise RuntimeError(f"Isolated CARLA did not become ready: {last_error}")


def lane_fixture(world_map):
    """Choose a continuous, approximately level 65 m section on the live map."""
    for start in world_map.generate_waypoints(8.):
        if start.is_junction or abs(start.transform.rotation.pitch) > 1.5:
            continue
        points = [start]
        for distance in (SEPARATION, 30., 45., 65.):
            candidates = start.next(distance)
            if len(candidates) != 1 or candidates[0].is_junction:
                break
            candidate = candidates[0]
            turn = (candidate.transform.rotation.yaw - start.transform.rotation.yaw + 180) % 360 - 180
            rise = candidate.transform.location.z - start.transform.location.z
            if abs(turn) > .75 or abs(rise) > .30:
                break
            points.append(candidate)
        if len(points) == 5:
            return points[:3]
    raise RuntimeError(f"No suitable straight lane on {world_map.name}")


class TwoVehicleRun:
    def __init__(self, carla, client, world, start, lead, distant_lead, blueprints):
        self.carla, self.client, self.world = carla, client, world
        self.start, self.lead, self.distant_lead = start, lead, distant_lead
        self.heading = math.radians(start.transform.rotation.yaw)
        self.blueprints = blueprints
        self.vehicles = []
        self.durations = []

    def spawn(self, lead):
        for waypoint, blueprint in zip((self.start, lead), self.blueprints, strict=True):
            transform = waypoint.transform
            transform.location.z += .45
            actor = self.world.try_spawn_actor(blueprint, transform)
            if actor is None:
                raise RuntimeError("Isolated test vehicle spawn failed")
            self.vehicles.append(actor)
            actor.set_simulate_physics(True)
        self.advance(24, [self.carla.VehicleControl(hand_brake=True)] * 2)

    def destroy(self):
        for actor in reversed(self.vehicles):
            if actor.is_alive and not actor.destroy():
                raise RuntimeError(f"Isolated test vehicle {actor.id} was not destroyed")
        self.vehicles.clear()

    def longitudinal(self, vector):
        return vector.x * math.cos(self.heading) + vector.y * math.sin(self.heading)

    def advance(self, steps, controls=None, *, record_control=False):
        if controls is not None:
            commands = [
                self.carla.command.ApplyVehicleControl(actor.id, control)
                for actor, control in zip(self.vehicles, controls, strict=True)
            ]
            replies = self.client.apply_batch_sync(commands, False)
            if len(replies) != len(commands) or any(reply.error for reply in replies):
                raise RuntimeError(f"CARLA rejected controls: {[reply.error for reply in replies]}")
        records = []
        previous = self.world.get_snapshot()
        for _ in range(steps):
            started = time.perf_counter()
            frame = self.world.tick()
            snapshot = self.world.get_snapshot()
            self.durations.append((time.perf_counter() - started) * 1000)
            elapsed = snapshot.timestamp.elapsed_seconds
            if (snapshot.frame != frame or frame != previous.frame + 1
                    or not math.isclose(elapsed - previous.timestamp.elapsed_seconds, DT,
                                        rel_tol=0, abs_tol=1e-6)):
                raise RuntimeError("Isolated CARLA did not confirm one 50 ms simulation step")
            states = [snapshot.find(actor.id) for actor in self.vehicles]
            if any(state is None for state in states):
                raise RuntimeError("Isolated vehicle missing from the CARLA world snapshot")
            transforms = [state.get_transform() for state in states]
            speeds = [self.longitudinal(state.get_velocity()) for state in states]
            positions = [self.longitudinal(transform.location) for transform in transforms]
            yaw = [transform.rotation.yaw for transform in transforms]
            if not all(math.isfinite(value) for value in speeds + positions + yaw):
                raise RuntimeError("CARLA returned a non-finite vehicle state")
            record = {"frame": frame, "timeS": elapsed, "speedMps": speeds, "positionM": positions, "yawDeg": yaw}
            if record_control:
                record["control"] = self.read_control()
            records.append(record)
            previous = snapshot
        return records

    def read_control(self):
        controls = [actor.get_control() for actor in self.vehicles]
        if any(not math.isfinite(value) for control in controls
               for value in (control.throttle, control.brake, control.steer)):
            raise RuntimeError("CARLA returned a non-finite vehicle control")
        return [{"throttle": control.throttle, "brake": control.brake, "steer": control.steer,
                 "handBrake": control.hand_brake} for control in controls]

    def drive(self):
        self.spawn(self.distant_lead)
        accelerated = self.advance(50, [self.carla.VehicleControl(throttle=.7)] * 2)
        coast = self.advance(25, [self.carla.VehicleControl()] * 2)
        coast_control = [actor.get_control() for actor in self.vehicles]
        braked = self.advance(45, [self.carla.VehicleControl(brake=1.)] * 2)
        min_gap = min(sample["positionM"][1] - sample["positionM"][0]
                      for phase in (accelerated, coast, braked) for sample in phase)
        contact_distance = sum(actor.bounding_box.extent.x + abs(actor.bounding_box.location.x)
                               for actor in self.vehicles)
        vehicles = []
        for index, (actor, control) in enumerate(zip(self.vehicles, coast_control, strict=True)):
            powered_speed = accelerated[-1]["speedMps"][index]
            rolling_speed = coast[-1]["speedMps"][index]
            rolling_distance = coast[-1]["positionM"][index] - accelerated[-1]["positionM"][index]
            stopped_speed = braked[-1]["speedMps"][index]
            vehicles.append({"actorId": actor.id, "blueprint": actor.type_id,
                             "acceleratedMps": powered_speed, "coastingMps": rolling_speed,
                             "rollingDistanceM": rolling_distance, "brakedMps": stopped_speed,
                             "coastThrottle": control.throttle, "coastBrake": control.brake,
                             "passed": (powered_speed > 2 and rolling_speed > 1 and rolling_distance > 1
                                        and abs(stopped_speed) < .5 and control.throttle == control.brake == 0)})
        self.destroy()
        return {"vehicles": vehicles, "minimumCenterGapM": min_gap,
                "passed": min_gap > contact_distance and all(vehicle["passed"] for vehicle in vehicles)}

    def steer(self):
        self.spawn(self.distant_lead)
        initial = self.advance(1)[0]
        inputs = [.32, -.32]
        directed = self.advance(29, [self.carla.VehicleControl(throttle=.60, steer=value) for value in inputs])
        vehicles = []
        for index, (actor, command) in enumerate(zip(self.vehicles, inputs, strict=True)):
            yaw_before = initial["yawDeg"][index]
            yaw_end = directed[-1]["yawDeg"][index]
            change = (yaw_end - yaw_before + 180) % 360 - 180
            vehicles.append({"actorId": actor.id, "blueprint": actor.type_id, "steerInput": command,
                             "yawChangeDeg": change, "passed": math.copysign(1, command) * change > 2})
        self.destroy()
        return {"vehicles": vehicles, "passed": all(vehicle["passed"] for vehicle in vehicles)}

    def traffic(self, settings):
        self.spawn(self.lead)
        initial = self.advance(1, record_control=True)[0]
        handle = CarlaTrafficManagerAdapter(settings).get_or_create(self.client, port_span=1)
        manager, port = handle.manager, handle.port
        if listener_pids([port]) != {port: {os.getpid()}}:
            raise RuntimeError("Isolated Traffic Manager listener is not owned by the verifier")
        try:
            manager.set_synchronous_mode(True)
            manager.set_random_device_seed(7)
            for actor in self.vehicles:
                actor.set_autopilot(True, port)
                manager.set_desired_speed(actor, 25.)
                manager.auto_lane_change(actor, False)
            samples = self.advance(70, record_control=True)
            vehicles = []
            for index, actor in enumerate(self.vehicles):
                first_input = next((sample for sample in samples
                                    if sample["control"][index]["throttle"] > .05), None)
                speed = samples[-1]["speedMps"][index]
                distance = samples[-1]["positionM"][index] - initial["positionM"][index]
                vehicles.append({"actorId": actor.id, "blueprint": actor.type_id, "before": initial["control"][index],
                                 "firstThrottleFrame": first_input["frame"] if first_input else None,
                                 "firstDrivingControl": first_input["control"][index] if first_input else None,
                                 "endSpeedMps": speed, "travelM": distance,
                                 "passed": first_input is not None and speed > 1 and distance > 2})
            return {"port": port, "hybridModeRequested": False, "vehicles": vehicles,
                    "passed": all(vehicle["passed"] for vehicle in vehicles)}
        finally:
            for actor in self.vehicles:
                actor.set_autopilot(False, port)
            manager.set_synchronous_mode(False)
            manager.shut_down()
            self.destroy()

    def contact(self):
        self.spawn(self.lead)
        actors = [vehicle.id for vehicle in self.vehicles]
        impulse_events = []
        received = threading.Event()

        def record(event):
            first, second = event.actor.id, event.other_actor.id
            if first != second and first in actors and second in actors:
                impulse = event.normal_impulse
                impulse_events.append({"frame": event.frame, "actor": first, "other": second,
                                       "normalImpulseNs": math.hypot(impulse.x, impulse.y, impulse.z)})
                received.set()

        with ExitStack() as stack:
            sensor_blueprint = self.world.get_blueprint_library().find("sensor.other.collision")
            for vehicle in self.vehicles:
                sensor = self.world.spawn_actor(sensor_blueprint, self.carla.Transform(), attach_to=vehicle)
                stack.callback(sensor.destroy)
                sensor.listen(record)
                stack.callback(sensor.stop)
            samples = self.advance(115, [self.carla.VehicleControl(throttle=.65), self.carla.VehicleControl()])
            received.wait(2)
        self.destroy()
        events = [event for event in impulse_events if math.isfinite(event["normalImpulseNs"])
                  and event["normalImpulseNs"] > 0]
        result = {"actorIds": actors, "events": events, "passed": False}
        directions_by_frame = {}
        for event in events:
            directions_by_frame.setdefault(event["frame"], set()).add((event["actor"], event["other"]))
        paired_directions = {(actors[0], actors[1]), (actors[1], actors[0])}
        paired_frames = sorted(frame for frame, directions in directions_by_frame.items()
                               if directions == paired_directions)
        if paired_frames:
            first_frame = paired_frames[0]
            before = [sample for sample in samples if first_frame - 4 <= sample["frame"] < first_frame]
            after = [sample for sample in samples if first_frame <= sample["frame"] < first_frame + 8]
            if before and after:
                rear_before, lead_before = before[-1]["speedMps"]
                rear_loss = rear_before - min(sample["speedMps"][0] for sample in after)
                lead_gain = max(sample["speedMps"][1] for sample in after) - lead_before
                result.update(firstContactFrame=first_frame, rearBeforeMps=rear_before,
                              leadBeforeMps=lead_before, rearSpeedReductionMps=rear_loss,
                              leadSpeedIncreaseMps=lead_gain,
                              passed=rear_before > 1 and abs(lead_before) < .5
                              and rear_loss > .3 and lead_gain > .3)
        return result


def verify(args, report):
    if sys.platform != "win32":
        raise RuntimeError("This verifier launches a Windows CARLA package")
    import carla

    if package_version("carla") != "1.0":
        raise RuntimeError("Run the verifier with the CARLA 1.0 Python client installed")

    root = args.carla_root.resolve(strict=True)
    executable = root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    if not executable.is_file():
        raise RuntimeError(f"Cannot find the CARLA 1.0 shipping executable at {executable}")
    ports = tuple(range(args.port, args.port + 3))
    traffic_port = args.port + 3
    require_available((*ports, traffic_port))
    with TemporaryDirectory(prefix="aistar-carla-physics-", ignore_cleanup_errors=True) as temp:
        log = Path(temp) / "engine-output.log"
        with log.open("wb") as output:
            engine = subprocess.Popen(
                [str(executable), "CarlaUnreal", "-nullrhi", "-nosound", "-unattended",
                 "-stdout", "-FullStdOutLogOutput",
                 "-SaveToUserDir", f"-UserDir={temp}", f"-ABSLOG={Path(temp) / 'carla.log'}",
                 f"-carla-rpc-port={ports[0]}", f"-carla-streaming-port={ports[1]}",
                 f"-carla-secondary-port={ports[2]}"],
                cwd=root, stdout=output, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        report.update(enginePid=engine.pid, ports=ports, rendering="NullRHI", stage="wait-for-engine")
        try:
            client, world, version = wait_for_child(carla, engine, ports, args.startup_timeout)
            report["stage"] = "map-and-settings"
            client.set_timeout(8.)
            world_map = world.get_map()
            report.update(engineVersion=version, worldId=str(world.id), map=world_map.name)
            existing = world.get_actors().filter("vehicle.*")
            if len(existing):
                raise RuntimeError("Isolated CARLA contains preexisting vehicle actors")
            settings = world.get_settings()
            settings.synchronous_mode = True
            settings.fixed_delta_seconds = DT
            settings.no_rendering_mode = True
            world.apply_settings(settings)
            start, lead, distant_lead = lane_fixture(world_map)
            report["road"] = {"id": start.road_id, "lane": start.lane_id, "startM": start.s}
            library = world.get_blueprint_library()
            blueprints = tuple(library.find(name) for name in (args.blueprint, args.lead_blueprint))
            run = TwoVehicleRun(carla, client, world, start, lead, distant_lead, blueprints)
            report["stage"] = "drive"
            report["drive"] = run.drive()
            report["stage"] = "steering"
            report["steering"] = run.steer()
            report["stage"] = "contact"
            report["contact"] = run.contact()
            report["stage"] = "traffic-manager"
            traffic_settings = replace(load_carla_settings(root), host="127.0.0.1",
                                       rpc_port=args.port, traffic_manager_port=traffic_port)
            report["trafficManager"] = run.traffic(traffic_settings)
            times = sorted(run.durations)
            report["tickWallTime"] = {"samples": len(times), "medianMs": statistics.median(times),
                                      "p95Ms": times[math.ceil(.95 * len(times)) - 1],
                                      "maxMs": times[-1], "exceeding50Ms": sum(t > 50 for t in times)}
            report["passed"] = all(report[stage]["passed"]
                                   for stage in ("drive", "steering", "contact", "trafficManager"))
            report["stage"] = "complete"
        finally:
            if engine.poll() is None:
                engine.terminate()
                engine.wait(timeout=10)
            engine_log = next((path for path in (log, Path(temp) / "carla.log")
                               if path.is_file() and path.stat().st_size), None)
            if engine_log is not None:
                with engine_log.open("rb") as output:
                    output.seek(max(0, engine_log.stat().st_size - 4096))
                    report["engineLogTail"] = output.read().decode("utf-8", errors="replace")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--port", default=24600, type=isolated_port)
    parser.add_argument("--startup-timeout", type=int, choices=range(10, 181), default=75,
                        metavar="[10-180]")
    parser.add_argument("--blueprint", default="vehicle.tesla.model3")
    parser.add_argument("--lead-blueprint", default="vehicle.nissan.patrol")
    args = parser.parse_args()
    report = {"schemaVersion": "1.0", "backend": "carla-native-chaos",
              "stepSeconds": DT, "scope": "two vehicles, local engine only", "passed": False}
    try:
        verify(args, report)
    except Exception as exc:
        report.update(passed=False, error=str(exc))
    print(json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
