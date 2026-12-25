"""Verify native CARLA 1.0 raw sensor capture in a separate Windows engine.

Use the matching CARLA 1.0 Python interpreter:
    python modules/simulation/services/simulation-service/tools/verify_raw_sensor_archive.py --carla-root <package>

NullRHI verifies LiDAR and radar. --render also verifies an offscreen camera.
The temporary Run and engine are independent of the production gateway.
The JSON output contains sample counts and the SHA-256 of archived test frames.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from importlib.metadata import version as package_version
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import uuid

from verify_world_dynamics import DT, isolated_port, lane_fixture, require_available, wait_for_child


SENSOR_FORMATS = {
    "camera": "carla-camera-bgra8",
    "lidar": "carla-lidar-xyzi-f32le",
    "radar": "carla-radar-velocity-azimuth-altitude-depth-f32le",
}


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", type=Path, required=True)
    parser.add_argument("--port", type=isolated_port, default=24740)
    parser.add_argument("--startup-timeout", type=int, choices=range(10, 181), metavar="[10-180]", default=75)
    parser.add_argument("--frames", type=int, choices=range(2, 41), metavar="[2-40]", default=8)
    parser.add_argument("--radar-tick", type=float, choices=(0., .1), default=.1,
                        help="radar period in simulation seconds, where 0 captures each frame")
    parser.add_argument("--render", action="store_true", help="include a low-resolution offscreen RGB camera")
    return parser.parse_args()


def sensor_configs(carla, render):
    configs = {
        "lidar": (
            "sensor.lidar.ray_cast", {"range": "55", "channels": "16", "rotation_frequency": "20",
                                     "points_per_second": "32000", "upper_fov": "8", "lower_fov": "-24"},
            carla.Location(x=0, z=2.4),
        ),
        "radar": (
            "sensor.other.radar", {"range": "55", "horizontal_fov": "24", "vertical_fov": "10",
                                   "points_per_second": "3000"},
            carla.Location(x=2, z=1.3),
        ),
    }
    if render:
        configs["camera"] = (
            "sensor.camera.rgb", {"image_size_x": "640", "image_size_y": "360", "fov": "85"},
            carla.Location(x=1.5, z=1.7),
        )
    return configs


def native_payload_metadata(kind, data):
    metadata = {"format": SENSOR_FORMATS[kind]}
    transform = data.transform
    metadata["transform"] = {name: getattr(group, name)
                             for group, names in ((transform.location, ("x", "y", "z")),
                                                  (transform.rotation, ("pitch", "yaw", "roll")))
                             for name in names}
    if kind == "camera":
        metadata.update(width=data.width, height=data.height)
    elif kind == "lidar":
        metadata["channels"] = data.channels
    return metadata


class NativeSensorEvidence:
    def __init__(self, archive):
        self.archive = archive
        self.binding = None
        self.witness = {}
        self.condition = threading.Condition()
        self.errors = []

    def received(self, kind, identity, data):
        try:
            with self.condition:
                run_frames = self.binding
            if run_frames is None or not run_frames[0] <= data.frame <= run_frames[1]:
                return
            payload = data.raw_data
            metadata = native_payload_metadata(kind, data)
            accepted = self.archive.ingest(kind, identity, data.frame, data.timestamp, payload, metadata)
            with self.condition:
                if not accepted:
                    self.errors.append(f"{kind} frame {data.frame}: recorder refused a delivered packet")
                self.witness[(kind, data.frame)] = (len(payload), hashlib.sha256(payload).hexdigest())
                self.condition.notify_all()
        except Exception as error:
            with self.condition:
                self.errors.append(f"{kind}: {type(error).__name__}: {error}")
                self.condition.notify_all()

    def has_frames(self, sensor_ticks):
        first, last = self.binding
        for kind, period in sensor_ticks.items():
            frames = [frame for channel, frame in self.witness if channel == kind]
            if period <= DT:
                if len(frames) != last - first + 1:
                    return False
            elif not frames or max(frames) < last - math.ceil(period / DT):
                return False
        return True


def tick(world, previous):
    frame = world.tick()
    snapshot = world.get_snapshot()
    elapsed = snapshot.timestamp.elapsed_seconds - previous.timestamp.elapsed_seconds
    if frame != previous.frame + 1 or snapshot.frame != frame or abs(elapsed - DT) > 1e-6:
        raise RuntimeError("The isolated engine did not confirm exactly one native 50 ms step")
    return snapshot


def validate_recording(archive, binding, summary, evidence, first, last, sensor_ticks):
    if summary is None:
        raise RuntimeError("Recorder did not return a stop summary")
    run_id = binding["runId"]
    if summary["runId"] != run_id or summary["source"] != binding["source"]:
        raise RuntimeError("Recorder returned a different Run or sensor origin")
    if summary["startFrame"] != first - 1 or summary["endFrame"] != last:
        raise RuntimeError("Archive boundaries do not match the confirmed engine frames")
    manifest = archive.manifest(run_id)
    if not manifest:
        raise RuntimeError("No manifest available after recorder finish")
    kinds = {row["kind"] for row in binding["sensors"]}
    expected = {row["kind"]: row for row in binding["sensors"]}
    all_checks = []
    for channel in manifest["sensors"]:
        kind = channel["kind"]
        if any(channel[key] != expected[kind][key] for key in ("sensorId", "parentId", "generation")):
            raise RuntimeError(f"Archive read-back has a different {kind} sensor identity")
        frames = [item["frame"] for item in channel["samples"]]
        callback_frames = sorted(frame for name, frame in evidence.witness if name == kind)
        first_sample = None
        for item in channel["samples"]:
            frame = item["frame"]
            row, payload = archive.read_sample(run_id, kind, frame)
            wanted = evidence.witness.get((kind, frame))
            calculated = hashlib.sha256(payload).hexdigest()
            if not first <= frame <= last or wanted != (len(payload), calculated) or row["sha256"] != calculated:
                raise RuntimeError(f"Archive read-back does not match the native {kind} callback of frame {frame}")
            if row != item:
                raise RuntimeError(f"Read-back index does not match manifest for {kind} frame {frame}")
            if kind == "camera":
                expected_bytes = row["metadata"]["width"] * row["metadata"]["height"] * 4
                if len(payload) != expected_bytes:
                    raise RuntimeError("Stored RGB sample is not exactly the native BGRA8 buffer")
            elif len(payload) % 16:
                raise RuntimeError(f"Stored {kind} payload is not a sequence of four float32 values")
            if payload and first_sample is None:
                first_sample = {"frame": frame, "timestamp": row["timestamp"], "bytes": len(payload),
                                "sha256": calculated, "format": row["metadata"]["format"]}
        if frames != callback_frames:
            raise RuntimeError(f"The {kind} manifest does not cover the accepted native callbacks")
        intervals = [after - before for before, after in zip(frames, frames[1:])]
        all_checks.append({"kind": kind, "verifiedSampleCount": len(frames), "firstNonemptySample": first_sample,
                           "frames": frames, "intervalsInWorldFrames": intervals,
                           "everyWorldFrame": len(frames) == last - first + 1})
    def matches_cadence(row):
        interval = max(1, round(sensor_ticks[row["kind"]] / DT))
        frames = row["frames"]
        return (bool(frames) and row["firstNonemptySample"] is not None
                and frames[0] - first < interval and last - frames[-1] < interval
                and all(value == interval for value in row["intervalsInWorldFrames"]))

    exact = (kinds == {row["kind"] for row in all_checks} and all(matches_cadence(row) for row in all_checks)
             and all(sensor["droppedCount"] == 0 for sensor in summary["sensors"]))
    acceptable = summary["status"] in ({"complete", "partial"} if any(period > DT for period in sensor_ticks.values())
                                       else {"complete"})
    return {"summary": summary, "payloadReadback": all_checks, "callbackErrors": evidence.errors,
            "passed": exact and acceptable and not evidence.errors}


def run_native(carla, world, args, output_dir, report):
    from application.runtime.raw_sensor_archive import RawSensorArchive

    report["stage"] = "check-actor-inventory"
    if len(world.get_actors().filter("vehicle.*")):
        raise RuntimeError("Refusing to change a CARLA world with preexisting vehicles")
    report["stage"] = "apply-synchronous-settings"
    settings = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = DT
    settings.no_rendering_mode = not args.render
    world.apply_settings(settings)
    report["stage"] = "road-fixture"
    start, lead, _ = lane_fixture(world.get_map())
    library = world.get_blueprint_library()
    vehicles = library.find("vehicle.tesla.model3")
    archive = RawSensorArchive(output_dir)
    evidence = NativeSensorEvidence(archive)
    configs = sensor_configs(carla, args.render)
    with ExitStack() as stack:
        report["stage"] = "spawn-vehicles"
        for waypoint in (start, lead):
            transform = waypoint.transform
            transform.location.z += .45
            actor = world.spawn_actor(vehicles, transform)
            actor.apply_control(carla.VehicleControl(hand_brake=True, brake=1.0))
            if waypoint is start:
                ego = actor
        stack.callback(archive.shutdown)
        bound = []
        ticks = {}
        for kind, (type_id, attributes, mount) in configs.items():
            report["stage"] = f"spawn-{kind}"
            blueprint = library.find(type_id)
            period = args.radar_tick if kind == "radar" else 0.
            for name, value in {**attributes, "sensor_tick": str(period)}.items():
                blueprint.set_attribute(name, value)
            sensor = world.spawn_actor(blueprint, carla.Transform(mount), attach_to=ego)
            stack.callback(sensor.stop)
            row = {"kind": kind, "sensorId": sensor.id, "parentId": ego.id, "generation": 1}
            identity = (str(world.id), sensor.id, ego.id, row["generation"])
            sensor.listen(lambda data, kind=kind, identity=identity: evidence.received(kind, identity, data))
            bound.append(row)
            ticks[kind] = float(sensor.attributes["sensor_tick"])
        report["stage"] = "warm-up-sensor-stream"
        snapshot = world.get_snapshot()
        for _ in range(6):
            snapshot = tick(world, snapshot)
        camera = next((row["sensorId"] for row in bound if row["kind"] == "camera"), None)
        binding = {"runId": str(uuid.uuid4()), "runRecordId": str(uuid.uuid4()), "gatewayId": str(uuid.uuid4()),
                   "source": {"worldId": str(world.id), "egoId": ego.id, "cameraId": camera},
                   "sensors": bound}
        first = snapshot.frame + 1
        last = snapshot.frame + args.frames
        if not archive.begin(binding, snapshot.frame, step_seconds=DT, sensor_ticks=ticks):
            raise RuntimeError("Recorder refused the isolated native Run")
        with evidence.condition:
            evidence.binding = (first, last)
        report["stage"] = "capture-native-packets"
        timings_ms = []
        for _ in range(args.frames):
            started = time.perf_counter()
            snapshot = tick(world, snapshot)
            archive.confirm(snapshot.frame, simulation_time=snapshot.timestamp.elapsed_seconds)
            timings_ms.append((time.perf_counter() - started) * 1000)
        # RGB may complete on the render thread after its world frame. Extra
        # owned ticks can flush those callbacks but cannot extend this Run.
        for _ in range(8):
            with evidence.condition:
                if evidence.condition.wait_for(lambda: evidence.has_frames(ticks), timeout=.18):
                    break
            snapshot = tick(world, snapshot)
        with evidence.condition:
            evidence.condition.wait_for(lambda: evidence.has_frames(ticks), timeout=1.0)
        report["stage"] = "finish-and-read-back"
        report.update(confirmedFrames=args.frames, sensorTicks=ticks, engineTickWallMs=timings_ms,
                      **validate_recording(archive, binding, archive.finish(), evidence, first, last, ticks))


def verify(args, report):
    if sys.platform != "win32":
        raise RuntimeError("This verifier launches a Windows CARLA package")
    import carla

    if package_version("carla") != "1.0":
        raise RuntimeError("Run with the CARLA 1.0 Python client")
    root = args.carla_root.resolve(strict=True)
    executable = root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    if not executable.is_file():
        raise RuntimeError(f"Cannot find the CARLA 1.0 shipping executable at {executable}")
    ports = tuple(range(args.port, args.port + 3))
    require_available(ports)
    with TemporaryDirectory(prefix="aistar-native-raw-qa-", ignore_cleanup_errors=True) as temp:
        work = Path(temp)
        log = work / "engine.log"
        render_flags = (
            ("-RenderOffScreen", "-quality-level=Low", "-ResX=640", "-ResY=360", "-fps=30")
            if args.render else ("-nullrhi",)
        )
        with log.open("wb") as output:
            engine = subprocess.Popen(
                [str(executable), "CarlaUnreal", *render_flags, "-nosound", "-unattended",
                 "-stdout", "-FullStdOutLogOutput", "-SaveToUserDir", f"-UserDir={temp}",
                 f"-ABSLOG={work / 'carla.log'}", f"-carla-rpc-port={ports[0]}",
                 f"-carla-streaming-port={ports[1]}", f"-carla-secondary-port={ports[2]}"],
                cwd=root, stdout=output, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        report.update(enginePid=engine.pid, ports=ports, stage="wait-for-engine")
        try:
            client, world, version = wait_for_child(carla, engine, ports, args.startup_timeout)
            client.set_timeout(20. if args.render else 8.)
            report.update(engineVersion=version, worldId=str(world.id), map=world.get_map().name, stage="native-setup")
            run_native(carla, world, args, work / "archive", report)
        finally:
            # This child owns all test actors. Exit disposes them even when
            # the RPC server is unresponsive and cannot process destruction.
            if engine.poll() is None:
                engine.terminate()
                engine.wait(timeout=15)
            if not report["passed"] and log.stat().st_size:
                with log.open("rb") as output:
                    output.seek(max(0, log.stat().st_size - 4096))
                    report["engineLogTail"] = output.read().decode("utf-8", errors="replace")


def main():
    args = arguments()
    report = {"schemaVersion": "1.0", "scope": "Dedicated real CARLA and raw recorder; no production gateway or HIL throughput claim",
              "rendering": "offscreen-low" if args.render else "NullRHI", "simulationStepSeconds": DT, "passed": False}
    try:
        verify(args, report)
    except Exception as exc:
        report.update(passed=False, error=f"{type(exc).__name__}: {exc}")
    print(json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
