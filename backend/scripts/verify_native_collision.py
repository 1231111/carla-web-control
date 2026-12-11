"""Exercise native collision evidence on a dedicated Windows CARLA 1.0 instance."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, ExitStack
from importlib.metadata import version as package_version
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import time
import uuid

from verify_sensor_algorithm import ROOT, http, read_replay, replay_digest, require, stop_child, wait_http
from verify_world_dynamics import DT, isolated_port, lane_fixture, listener_pids, require_available, wait_for_child


CONTROL = {"throttle": 0., "steer": 0., "brake": 1.}
PREFIX = "/api/v1/engine/run"


def speed(actor):
    velocity = actor.get_velocity()
    return math.hypot(velocity.x, velocity.y, velocity.z)


class ContactFixture:
    def __init__(self, carla, world, collector):
        self.carla, self.world, self.collector = carla, world, collector
        self.gateway_id = str(uuid.uuid4())
        self.ego = self.target = self.sensor = None
        self.callbacks, self.callback_errors = [], []
        self.retired_vehicle_ids = set()
        self.lock = Lock()

    def source(self):
        return {"worldId": str(self.world.id), "egoId": self.ego.id if self.ego is not None else None, "cameraId": None}

    def collision_source(self):
        return (id(self.world), id(self.ego), id(self.sensor), self.world.id, self.ego.id) if self.sensor is not None else None

    def runtime(self):
        return {"world": self.world, "ego": self.ego, "sensors": {}, "collisionSensor": self.sensor}

    def observe(self, event, source):
        accepted = self.collector.observe(event, source)
        # This witness independently reads the CARLA callback; its records never
        # enter the application journal or reach the management API.
        try:
            impulse = event.normal_impulse
            row = {"frame": event.frame, "simulationTime": event.timestamp, "actorId": event.actor.id,
                   "otherActorId": event.other_actor.id, "otherActorType": event.other_actor.type_id,
                   "normalImpulse": {"x": impulse.x, "y": impulse.y, "z": impulse.z}, "collectorAccepted": accepted}
            with self.lock:
                self.callbacks.append(row)
        except (AttributeError, RuntimeError, TypeError) as exc:
            with self.lock:
                self.callback_errors.append(str(exc))

    def events(self):
        with self.lock:
            return list(self.callbacks)

    @contextmanager
    def place(self, case):
        deadline = time.monotonic() + 4.
        while vehicles := self.world.get_actors().filter("vehicle.*"):
            require(all(actor.id in self.retired_vehicle_ids for actor in vehicles), "Unexpected vehicle in isolated world")
            require(time.monotonic() < deadline, "Prior fixture vehicles did not disappear after destroy")
            self.world.wait_for_tick(1.)
        road, _, _ = lane_fixture(self.world.get_map())
        blueprint = self.world.get_blueprint_library().find("vehicle.tesla.model3")
        transform = road.transform
        transform.location.z += .45
        self.callbacks, self.callback_errors = [], []
        with ExitStack() as stack:
            try:
                self.ego = self.world.spawn_actor(blueprint, transform)
                stack.callback(self.ego.destroy)
                self.ego.apply_control(self.carla.VehicleControl(brake=1.))
                if case == "contact":
                    forward = road.transform.rotation.get_forward_vector()
                    ahead = self.carla.Location(transform.location.x + forward.x * 6.2,
                                                transform.location.y + forward.y * 6.2, transform.location.z)
                    self.target = self.world.spawn_actor(blueprint, self.carla.Transform(ahead, transform.rotation))
                    stack.callback(self.target.destroy)
                    self.target.apply_control(self.carla.VehicleControl(brake=1., hand_brake=True))
                steady, deadline = 0, time.monotonic() + 6.
                while steady < 4:
                    require(time.monotonic() < deadline, "Fixture actors failed to settle before the Run")
                    self.world.wait_for_tick(1.)
                    at_rest = speed(self.ego) < .08 and (self.target is None or speed(self.target) < .08)
                    steady = steady + 1 if at_rest else 0
                if case != "missing":
                    collision = self.world.get_blueprint_library().find("sensor.other.collision")
                    self.sensor = self.world.spawn_actor(collision, self.carla.Transform(), attach_to=self.ego)
                    stack.callback(self.sensor.destroy)
                    source = self.collision_source()
                    self.sensor.listen(lambda event: self.observe(event, source))
                    stack.callback(self.sensor.stop)
                yield
            finally:
                self.retired_vehicle_ids.update(actor.id for actor in (self.ego, self.target) if actor is not None)
                self.ego = self.target = self.sensor = None


def make_gateway(fixture, key):
    from fastapi import FastAPI
    from application.runtime.carla_runtime_provider import CarlaRuntimeProvider
    from application.runtime.execution_service import ExecutionService
    from application.runtime.mutation_gate import MutationGate
    from interfaces.http.engine_execution_controller import create_engine_execution_router

    def session():
        timestamp = fixture.world.get_snapshot().timestamp
        detector = dict.fromkeys(("model", "modelId", "inputWidth", "inputHeight", "confidenceThreshold", "inferenceMs", "measuredHz"))
        capabilities = provider.capabilities()
        names = ("runLifecycle", "synchronousStep", "pause", "rawRecording", "algorithmExecution")
        return {"schemaVersion": "1.0", "engine": "carla", "gatewayId": fixture.gateway_id, "source": fixture.source(),
                "sensors": [], "connected": fixture.ego is not None, "observedAt": time.time(), "detector": detector,
                "clock": {"frame": timestamp.frame, "simulationTime": timestamp.elapsed_seconds, "ageMs": 0.},
                "capabilities": {**{name: capabilities[name] for name in names}, "observe": True},
                "limitations": ["Isolated NullRHI test"]}

    gate = MutationGate(fixture.source)
    provider = CarlaRuntimeProvider(fixture.runtime, session, gate, lambda: service.read_ticket(),
                                    control_factory=fixture.carla.VehicleControl, settings_factory=fixture.carla.WorldSettings,
                                    collision_evidence=fixture.collector, read_collision_source=fixture.collision_source)
    service = ExecutionService(session, provider, gate, enabled=True, command_capacity=2048,
                               kernel_options={"receipt_capacity": 512})
    app = FastAPI()
    app.get("/api/engine/session")(session)
    app.include_router(create_engine_execution_router(service, execution_key=key, enabled=True))
    return app


def begin_run(management_port, gateway_port, case):
    source = http(gateway_port, "/api/engine/session")
    binding = {key: source[key] for key in ("gatewayId", "source", "sensors")}
    scene = http(management_port, "/api/v1/scenarios/capture-existing",
                 {"name": f"Native collision acceptance / {case}", "expectedGateway": binding})
    algorithm = http(management_port, "/api/v1/algorithms", {
        "name": "Isolated native collision / explicit test controller", "type": "control", "protocol": "none",
        "contract": {"input": {"control": {"type": "object"}},
                     "output": {key: {"type": "number"} for key in CONTROL}},
    })
    record = http(management_port, PREFIX, {"executionTarget": "carla-gateway", "expectedGateway": binding,
                  "scenarioId": scene["id"], "versionId": scene["currentVersionId"],
                  "algorithmVersionId": f"{algorithm['id']}@v{algorithm['version']}"})
    record_id = record["id"]
    require(http(management_port, f"{PREFIX}/{record_id}/initialize", {})["state"] == "READY", "Native Run did not initialize")
    started = http(management_port, PREFIX + "/start", {})
    require(started["state"] == "RUNNING", "Native Run did not start")
    return record_id, started


def drive(port, record_id, fixture, case):
    advances = []
    target = fixture.target.id if fixture.target is not None else None
    route = f"{PREFIX}/{record_id}/advance"
    stop_required = False
    flagged_tick_control = None
    for _ in range(76 if target is not None else 8):
        if stop_required or (target is not None and fixture.events()):
            break
        control = dict(CONTROL)
        if case == "contact":
            control.update(throttle=.6 if speed(fixture.ego) < 2.5 else 0., brake=0.)
        try:
            record = http(port, route, {"control": control})
        except RuntimeError as exc:
            if target is None or "HTTP 409" not in str(exc) or "collision_stop_required" not in str(exc):
                raise
            stop_required = True
            break
        require(record["state"] == "RUNNING", "An isolated advance did not remain in RUNNING")
        receipt = record["gatewayExecution"]["lastReceipt"]["result"]
        advances.append(receipt["recordedFrame"])
        stop_required = receipt.get("collisionStopRequired") is True
        if stop_required:
            control = fixture.ego.get_control()
            flagged_tick_control = {"frame": fixture.world.get_snapshot().frame,
                                    "brake": control.brake, "throttle": control.throttle}
    if target is not None and (stop_required or fixture.events()):
        frame = fixture.world.get_snapshot().frame
        http(port, route, {"control": CONTROL}, expected_status=409)
        after = fixture.world.get_snapshot().frame
        run = http(port, f"{PREFIX}/{record_id}")
        require(run.get("collisionStopRequired") is True and not run.get("gatewayOutcomeUnknown") and after == frame,
                f"Unexpected advance rejection: frames {frame}/{after}, collision={run.get('collisionStopRequired')}, "
                f"unknown={run.get('gatewayOutcomeUnknown')}")
        stop_required = True
    return advances, stop_required, flagged_tick_control


def verify_collision(case, report, fixture, management_port, gateway_port):
    from application.runtime.carla_runtime_provider import _settings_equal

    before = fixture.world.get_settings()
    record_id, started = begin_run(management_port, gateway_port, case)
    run_id = started["runId"]
    initial = started["gatewayExecution"]["clock"]
    report.update(runId=run_id, recordId=record_id, source=fixture.source(), start=initial,
                  sensorId=fixture.sensor.id if fixture.sensor is not None else None,
                  targetId=fixture.target.id if fixture.target is not None else None)
    if fixture.sensor is not None:
        sensor = fixture.sensor
        listening = sensor.is_listening
        report["sensorStart"] = {"parentId": getattr(sensor.parent, "id", None), "isAlive": sensor.is_alive,
                                 "isListening": listening() if callable(listening) else listening, "type": sensor.type_id,
                                 "armedSensorId": started["gatewayExecution"]["lastReceipt"]["result"].get("collisionSensorId")}
        require(report["sensorStart"]["armedSensorId"] == sensor.id, "Native collision sensor was not armed by the start receipt")
    try:
        advances, blocked, flagged_tick_control = drive(management_port, record_id, fixture, case)
    except Exception:
        report["nativeCallbacksObservedBeforeError"] = fixture.events()
        raise
    require(advances, "No native advance was confirmed")
    last = advances[-1]
    report.update(confirmedFrames=len(advances), blockedAdvanceWithoutTick=blocked,
                  end={"frame": last["frame"], "simulationTime": last["simulationTime"]})
    require(all(frame["frame"] == initial["frame"] + offset and frame["ego"]["actorId"] == fixture.ego.id
                and math.isclose(frame["simulationTime"] - initial["simulationTime"], DT * offset, abs_tol=1e-5)
                for offset, frame in enumerate(advances, 1)), "Native Run frame or source discontinuity")
    stopped = http(management_port, PREFIX + "/stop", {})
    require(stopped["state"] == "STOPPED" and _settings_equal(before, fixture.world.get_settings()),
            "STOP did not restore native world settings")
    native_control = fixture.ego.get_control()
    report["postStopControlReadback"] = {"actorId": fixture.ego.id, "brake": native_control.brake,
                                        "throttle": native_control.throttle}
    if flagged_tick_control is not None:
        report["flaggedTickControlReadback"] = flagged_tick_control
    if case == "contact":
        require(native_control.brake == 1. and native_control.throttle == 0.,
                "Native ego did not confirm full brake and zero throttle after STOP")
    require(http(management_port, f"{PREFIX}/{record_id}/release", {})["gatewayExecution"]["lease"] is None,
            "Could not release the stopped native world")
    replay = read_replay(management_port, run_id, len(advances))
    require(replay["recordId"] == record_id and [row["recordedFrame"] for row in replay["frames"]] == advances,
            "Replay does not contain the confirmed native Run frames")
    collisions = [row for row in replay["events"] if row["type"] == "collision"]
    native = [row for row in fixture.events() if initial["frame"] < row["frame"] <= last["frame"]]
    coverage = replay["recording"].get("collisionEvidence")
    report.update(nativeCallbacks=native, replayCollisionEvents=collisions, collisionEvidence=coverage,
                  restoreSettings=True, leaseReleased=True, replayFramesSha256=replay_digest(replay))
    require(not fixture.callback_errors, f"Independent CARLA witness error: {fixture.callback_errors}")
    if case == "contact":
        matches = [row for row in native if row["otherActorId"] == fixture.target.id]
        require(matches and collisions and blocked, "The fixture did not preserve and latch a real target contact")
        require(coverage["coverage"] == "sparse" and coverage["sensorId"] == fixture.sensor.id
                and coverage["sampleCount"] == len(collisions), "Sparse collision coverage differs from preserved native contacts")
        for event in collisions:
            match = next((row for row in native if row["frame"] == event["frame"]
                          and row["otherActorId"] == event["otherActorId"]
                          and row["normalImpulse"] == event["normalImpulse"]), None)
            require(match is not None and match["actorId"] == fixture.ego.id and event["sensorId"] == fixture.sensor.id
                    and event["source"] == "carla-collision-sensor" and event["otherActorType"] == match["otherActorType"]
                    and math.isclose(event["simulationTime"], match["simulationTime"], abs_tol=1e-6)
                    and math.hypot(*match["normalImpulse"].values()) > 0,
                    f"Replay collision has no matching native frame, source or impulse: {event}")
        require(any(event["otherActorId"] == fixture.target.id for event in collisions), "No archived contact with the fixture target")
    else:
        require(not native and not collisions, "A stationary test recorded a collision")
        if case == "silence":
            require(coverage["coverage"] == "sparse" and coverage["sensorId"] == fixture.sensor.id
                    and coverage["sampleCount"] == 0, "Silence was not distinguished from missing source")
        else:
            require(coverage is None, "No sensor must not create collision evidence")
    evaluations = http(management_port, f"/api/v1/evaluations?runId={run_id}")["evaluations"]
    require(len(evaluations) == 1, "Expected one auto-evaluation for the native Run")
    evaluation = http(management_port, f"/api/v1/evaluations/{evaluations[0]['id']}")
    metric = next(row for row in evaluation["metrics"] if row["metricId"] == "safety.collisions")
    report.update(evaluationVerdict=evaluations[0]["verdict"], collisionMetric=metric)
    if case == "contact":
        require(metric["result"] == "failed" and metric["value"] > 0 and evaluations[0]["verdict"] == "failed",
                "Positive native evidence did not fail the required collision metric")
    else:
        require(metric["result"] == "inconclusive" and metric["value"] is None and evaluations[0]["verdict"] != "passed",
                "Silence or absent collision source was presented as a passing zero")


def verify(args, report):
    require(sys.platform == "win32" and package_version("carla") == "1.0", "Use Windows and the CARLA 1.0 Python wheel")
    import carla
    import uvicorn
    from application.runtime.collision_evidence import CollisionEvidence

    root = args.carla_root.resolve(strict=True)
    executable = root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    require(executable.is_file(), f"Cannot find CARLA 1.0 at {executable}")
    ports = tuple(range(args.port, args.port + 5))
    require_available(ports)
    rpc, streaming, secondary, gateway_port, management_port = ports
    with TemporaryDirectory(prefix="aistar-collision-qa-", ignore_cleanup_errors=True) as temp, ExitStack() as stack:
        directory = Path(temp)
        engine_log, management_log = directory / "engine.log", directory / "management.log"

        def spawn(command, cwd, log, env=None):
            with log.open("wb") as stream:
                process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                                           stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            stack.callback(stop_child, process)
            return process

        report["stage"] = "isolated-engine"
        engine = spawn([str(executable), "CarlaUnreal", "-nullrhi", "-nosound", "-unattended", "-SaveToUserDir",
                        f"-UserDir={temp}", f"-carla-rpc-port={rpc}", f"-carla-streaming-port={streaming}",
                        f"-carla-secondary-port={secondary}"], root, engine_log)
        try:
            client, world, version = wait_for_child(carla, engine, ports[:3], args.startup_timeout)
            client.set_timeout(8.)
            settings = world.get_settings()
            settings.no_rendering_mode = True
            world.apply_settings(settings)
            report.update(engineVersion=version, enginePid=engine.pid, ports=ports, worldId=str(world.id), map=world.get_map().name)
            fixture = ContactFixture(carla, world, CollisionEvidence())
            key = secrets.token_urlsafe(48)
            app = make_gateway(fixture, key)
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=gateway_port, log_level="error", access_log=False))
            gateway_thread = Thread(target=server.run, daemon=True)
            gateway_thread.start()

            def stop_gateway():
                server.should_exit = True
                gateway_thread.join(5.)
                require(not gateway_thread.is_alive(), "Isolated gateway failed to stop")

            stack.callback(stop_gateway)
            wait_http(gateway_port, "/api/engine/session", gateway_thread.is_alive)
            require(listener_pids((gateway_port,)) == {gateway_port: {os.getpid()}}, "Isolated gateway bind has an unexpected owner")
            management_env = {**os.environ, "AW_HIL_ADAPTER": "demo", "AW_HIL_ENABLE_GATEWAY_EXECUTION": "1",
                              "AW_HIL_CARLA_GATEWAY_URL": f"http://127.0.0.1:{gateway_port}",
                              "AW_HIL_CARLA_EXECUTION_KEY": key, "AW_HIL_GATEWAY_REQUEST_TIMEOUT": "2",
                              "PYTHONPATH": os.pathsep.join(str(Path(path).resolve()) for path in sys.path if path)}
            for name in ("SCENARIO", "REPLAY", "MANAGEMENT", "EVALUATION", "DATA_CENTER", "CARLA_VERSION_STATE"):
                management_env[f"AW_HIL_{name}_DIR"] = str(directory / name.lower())
            management_path = ROOT / "services/platform-api"
            command = [sys._base_executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                       "--port", str(management_port), "--log-level", "warning"]

            def start_management():
                process = spawn(command, management_path, management_log, management_env)
                wait_http(management_port, "/health", lambda: process.poll() is None)
                require(listener_pids((management_port,)) == {management_port: {process.pid}}, "Management bind has an unexpected owner")
                return process

            management = start_management()
            report["cases"] = {}
            for case in ("contact", "silence", "missing"):
                report["stage"] = case
                run_report = report["cases"][case] = {}
                with fixture.place(case):
                    verify_collision(case, run_report, fixture, management_port, gateway_port)
            require(len({run["runId"] for run in report["cases"].values()}) == 3, "Fixture cases reused a Run ID")
            report["stage"] = "restart-replay"
            stop_child(management)
            start_management()
            for case in report["cases"].values():
                replay = read_replay(management_port, case["runId"], case["confirmedFrames"])
                require(replay["recordId"] == case["recordId"] and replay_digest(replay) == case["replayFramesSha256"]
                        and replay["events"] == case["replayCollisionEvents"]
                        and replay["recording"].get("collisionEvidence") == case["collisionEvidence"],
                        "Collision replay or coverage changed after management restart")
                case["replaySurvivesManagementRestart"] = True
            report.update(stage="complete", passed=True)
        except Exception:
            for label, path in (("engineLogTail", engine_log), ("managementLogTail", management_log)):
                if path.exists():
                    with path.open("rb") as stream:
                        stream.seek(max(0, path.stat().st_size - 4096))
                        report[label] = stream.read().decode("utf-8", errors="replace")
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", type=Path, required=True)
    parser.add_argument("--port", type=isolated_port, default=24850)
    parser.add_argument("--startup-timeout", type=int, choices=range(15, 181), metavar="[15-180]", default=75)
    args = parser.parse_args()
    report = {"schemaVersion": "1.0", "scope": "Isolated real CARLA collision sensor with production gateway and management routes",
              "rendering": "NullRHI", "simulationStepSeconds": DT, "passed": False}
    try:
        verify(args, report)
    except Exception as exc:
        report.update(passed=False, error=f"{type(exc).__name__}: {exc}")
    print(json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
