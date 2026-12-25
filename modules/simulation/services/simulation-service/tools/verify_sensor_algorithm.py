"""Exercise native LiDAR/radar -> external HTTP algorithm -> CARLA -> Run archive.

Run on Windows with the CARLA 1.0 Python wheel and repository runtime dependencies.
The script owns an isolated CARLA executable, isolated HTTP services and temporary
data folders. It never connects to the live CARLA port or management service.
The remote algorithm is a deterministic test service, with an intentional stale
frame reply after normal sensor-driven control. It is not a driving model.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version as package_version
from itertools import count
import json
import math
import os
from pathlib import Path
import secrets
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
import uuid

from loop_timing import (
    WAL_MODE, apply_realtime_gate, meets_realtime_20hz, normal_completion, timing_stats,
    verified_realtime_batch, wal_confirmation_stats,
)
from verify_raw_sensor_archive import native_payload_metadata, sensor_configs
from verify_world_dynamics import (
    DT, available_memory, isolated_port, lane_fixture, listener_pids, observe_resources, require_available, wait_for_child,
)
from loop_evidence import apply_smoothness_gate, motion_evidence, sensor_clock_check, smooth_control


ROOT = Path(__file__).resolve().parents[5]
sys.path.append(str(ROOT / "modules/platform/services/platform-api"))
MEDIA_TYPE = "application/vnd.aw-hil.carla-sensor-frame"
SCHEMA = "aw-hil.carla-sensor-rest/1"
KINDS = ("lidar", "radar")
RESPONSE_PLAN = [{"x": 1.0, "y": 0.0, "relativeTimeSec": .25},
                 {"x": 2.0, "y": 0.0, "relativeTimeSec": .5}]
MAX_BODY = 8 * 1024 * 1024
COMPARISON_STEPS = 35
OPENER = build_opener(ProxyHandler({}))
EXECUTION_PREFIX = "/api/engine/execution"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--vehicle", choices=("vehicle.tesla.model3", "vehicle.nissan.patrol"),
                        default="vehicle.tesla.model3")
    parser.add_argument("--mass-probe", action="store_true",
                        help="Request a synthetic +1 percent native mass perturbation and verify restoration")
    parser.add_argument("--port", type=isolated_port, default=24840)
    parser.add_argument("--request-count", type=int, choices=range(8, 59), metavar="[8-58]", default=15)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fault-suite", action="store_true",
                      help="Run eight isolated native sensor input fault tests")
    mode.add_argument("--continuous", action="store_true", help="run an automatic bounded healthy loop and a stale-frame recovery loop")
    mode.add_argument("--pause-resume", action="store_true", help="pause an active automatic loop and resume through a fresh bounded batch")
    parser.add_argument("--continuous-steps", type=int, choices=range(31, 241), metavar="[31-240]", default=35)
    parser.add_argument("--archive-mode", choices=("strict", WAL_MODE), default="strict",
                        help="use the original strict journal or opt into the separate WAL confirmation experiment")
    parser.add_argument("--require-wal-timing", action="store_true",
                        help="require healthy WAL confirmations within 50 ms and at least 20 Hz including final publication")
    parser.add_argument("--require-realtime", action="store_true",
                        help="fail unless each healthy continuous batch meets the 20 Hz timing gate")
    parser.add_argument("--smooth-control", action="store_true",
                        help="use a proportional low-speed test controller with a normal throttle slew limit")
    parser.add_argument("--require-smoothness", action="store_true",
                        help="require the platform longitudinal jerk metric for each healthy continuous batch")
    parser.add_argument("--compare-confirmation", action="store_true",
                        help="also compare equal native batches with embedded and legacy confirmation")
    parser.add_argument("--algorithm-http", choices=("http10", "close", "keep-alive"), default="http10",
                        help="test peer response mode: legacy HTTP/1.0 or HTTP/1.1 with close or persistent connections")
    parser.add_argument("--trace-checkpoints", action="store_true",
                        help="collect per-frame platform checkpoint timings from the isolated management process")
    parser.add_argument("--trace-advances", action="store_true",
                        help="measure native dispatch, settings, HTTP worker and receipt stages in this isolated gateway")
    parser.add_argument("--client-workers", type=int, choices=range(0, 33), metavar="[0-32]", default=0,
                        help="CARLA background workers for this isolated client only (0 keeps CARLA's default)")
    parser.add_argument("--guard-resources", action="store_true",
                        help="monitor available memory and live CARLA listener ownership during this trial")
    parser.add_argument("--isolated-priority", choices=("default", "above-normal"), default="default",
                        help="optionally raise only the verifier's new CARLA child to Windows Above Normal")
    parser.add_argument("--startup-timeout", type=int, choices=range(15, 181), metavar="[15-180]", default=75)
    result = parser.parse_args()
    if result.mass_probe and (not result.continuous or result.compare_confirmation):
        parser.error("--mass-probe requires --continuous without confirmation comparisons")
    if result.archive_mode == WAL_MODE:
        if not (result.continuous or result.pause_resume):
            parser.error("--archive-mode realtime-wal requires --continuous or --pause-resume")
        if result.require_realtime or result.compare_confirmation or result.trace_checkpoints:
            parser.error("--require-realtime, --compare-confirmation and --trace-checkpoints require strict mode")
    if result.require_wal_timing and not (result.continuous and result.archive_mode == WAL_MODE):
        parser.error("--require-wal-timing requires --continuous --archive-mode realtime-wal")
    if result.require_realtime and not result.continuous:
        parser.error("--require-realtime requires --continuous")
    if (result.smooth_control or result.require_smoothness) and not result.continuous:
        parser.error("--smooth-control and --require-smoothness require --continuous")
    if result.compare_confirmation and not result.continuous:
        parser.error("--compare-confirmation requires --continuous")
    if result.trace_checkpoints and not result.continuous:
        parser.error("--trace-checkpoints requires --continuous")
    if result.trace_advances and not result.continuous:
        parser.error("--trace-advances requires --continuous")
    return result


def http(port, path, payload=None, *, expected_status=200, headers=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request_headers = {"Content-Type": "application/json"} if data is not None else {}
    request_headers.update(headers or {})
    request = Request(f"http://127.0.0.1:{port}{path}", data=data, headers=request_headers)
    try:
        response = OPENER.open(request, timeout=8)
    except HTTPError as error:
        response = error
    with response:
        status = response.code
        value = json.load(response)
    require(status == expected_status, f"{path} returned HTTP {status}: {value}")
    return value.get("data", value)


class TestAlgorithm:
    def __init__(self, witness, lock, normal_requests, http_mode="http10"):
        self.witness, self.lock = witness, lock
        self.http_mode = http_mode
        self.connection_ids = []
        self.speed_limited = False
        self.smooth = False
        self.reset(normal_requests)

    def reset(self, normal_requests):
        self.normal_requests = normal_requests
        self.requests, self.errors = [], []
        self.filter_probe = None
        self.filtered_samples = {}
        self.connection_ids.clear()

    def respond(self, packet):
        header_size, = struct.unpack_from("!I", packet)
        require(0 < header_size <= 65536 and header_size + 4 <= len(packet), "Invalid algorithm header length")
        header = json.loads(packet[4:4 + header_size])
        require(header["schemaVersion"] == SCHEMA, "Invalid algorithm schema")
        frame = header["frame"]
        descriptors = header["sensors"]
        require({row["kind"] for row in descriptors} == set(KINDS) and len(descriptors) == len(KINDS),
                "Algorithm expected both configured native sensors")
        offset = header_size + 4
        evidence, nonempty = [], False
        for sensor in descriptors:
            size = sensor["bytes"]
            require(type(size) is int and size >= 0 and offset + size <= len(packet), "Invalid native packet size")
            payload = packet[offset:offset + size]
            digest = hashlib.sha256(payload).hexdigest()
            key = (sensor["kind"], frame)
            with self.lock:
                callback = self.witness.get(key)
            if (self.filter_probe and self.filter_probe["kind"] == sensor["kind"]
                    and 1 <= len(self.requests) <= self.filter_probe["length"]):
                # Deliberately filtered inputs are checked independently against
                # the original byte stream once the raw archive is sealed.
                require(callback, "Missing native callback for injected sensor")
                if self.filter_probe["effect"] in ("range", "occlusion"):
                    require(size < callback[0] and digest != callback[1],
                            "Scheduled sensor filter did not remove native points")
                self.filtered_samples[frame] = payload
            else:
                require(callback is not None and (size, digest) == callback,
                        f"Input is not equal to native {sensor['kind']} callback for frame {frame}")
            require(digest == sensor["sha256"] and sensor["frame"] == frame
                    and abs(sensor["timestamp"] - header["simulationTime"]) <= 1e-6,
                    "Algorithm metadata does not match the source callback")
            evidence.append({key: sensor[key] for key in ("kind", "bytes", "sha256", "frame")})
            offset += size
            nonempty |= size > 0
        require(offset == len(packet) and nonempty, "Binary payload does not contain valid native sensor data")
        stale = self.normal_requests is not None and len(self.requests) >= self.normal_requests
        speed = math.hypot(header["ego"]["vx"], header["ego"]["vy"])
        response_control = {"throttle": .72, "steer": 0., "brake": 0.}
        if self.smooth:
            previous = self.requests[-1]["responseControl"]["throttle"] if self.requests else 0.
            response_control = smooth_control(speed, previous, target=1.5, ceiling=.55, brake_at=1.8, brake=.15)
        elif self.speed_limited:
            response_control.update(throttle=.55 if speed < 1.5 else 0., brake=.15 if speed > 1.8 else 0.)
        self.requests.append({"frame": frame, "simulationTime": header["simulationTime"], "runId": header["runId"],
                              "runRecordId": header["runRecordId"], "algorithmVersionId": header["algorithmVersionId"],
                              "source": header["source"], "sensors": evidence, "staleEcho": stale,
                              "responseControl": response_control})
        return {"schemaVersion": SCHEMA, "requestId": header["requestId"], "frame": frame - stale,
                "control": response_control, "plan": RESPONSE_PLAN}

    def handler(self, *, http_mode="http10", connection_ids=None):
        # OpenDRIVE also uses this handler with its own packet validator.
        algorithm = self
        connections = count(1)

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0" if http_mode == "http10" else "HTTP/1.1"
            disable_nagle_algorithm = http_mode != "http10"

            def setup(self):
                super().setup()
                self.connection_id = next(connections)

            def log_message(self, *_):
                pass

            def do_POST(self):
                try:
                    size = int(self.headers["Content-Length"])
                    require(self.path == "/sense" and self.headers.get("Content-Type") == MEDIA_TYPE
                            and 4 <= size <= MAX_BODY, "Unsupported algorithm request")
                    self.connection.settimeout(.8)
                    if connection_ids is not None:
                        connection_ids.append(self.connection_id)
                    reply = algorithm.respond(self.rfile.read(size))
                    status = 200
                except Exception as exc:
                    algorithm.errors.append(str(exc))
                    reply, status = {"error": str(exc)}, 400
                encoded = json.dumps(reply).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                if http_mode == "close":
                    self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(encoded)

        return Handler


class GatewayTrace:
    def __init__(self, profile=None):
        self.profile = profile
        self.events = []
        self.peers = []
        self.advance_proofs = []
        self.legacy_confirmation = False

    def wrap(self, app):
        async def traced(scope, receive, send):
            if scope["type"] == "http":
                tag = f"{scope['method']} {scope['path']}"
                event = {"path": tag}
                self.events.append(event)
                self.peers.append(scope.get("client"))
                if tag == f"POST {EXECUTION_PREFIX}/command":
                    body = bytearray()
                    arrived_ns = time.perf_counter_ns() if self.profile else None

                    async def record_command():
                        item = await receive()
                        body.extend(item.get("body", b"")[:65536 - len(body)])
                        if not item.get("more_body") and body:
                            command = json.loads(body)
                            event["action"] = command.get("action")
                            if self.profile and event["action"] == "advance":
                                self.profile.begin(command, arrived_ns)
                        return item

                    await app(scope, record_command, send)
                    if self.profile and event.get("action") == "advance":
                        self.profile.finish()
                    return
            await app(scope, receive, send)

        return traced


def make_gateway(carla, world, raw, live, key, witness, witness_lock, trace, speed_limited, stack,
                 vehicle="vehicle.tesla.model3"):
    from fastapi import FastAPI
    from application.runtime.carla_runtime_provider import CarlaRuntimeProvider
    from application.runtime.execution_service import ExecutionService
    from application.runtime.mutation_gate import MutationGate
    from interfaces.http.engine_execution_controller import create_engine_execution_router

    require(not len(world.get_actors().filter("vehicle.*")), "The isolated world has unexpected vehicles")
    settings = world.get_settings()
    settings.no_rendering_mode = True
    world.apply_settings(settings)
    library = world.get_blueprint_library()
    start, lead, distant_lead = lane_fixture(world.get_map())
    for index, waypoint in enumerate((start, distant_lead if speed_limited else lead)):
        transform = waypoint.transform
        transform.location.z += .45
        actor = world.spawn_actor(library.find(vehicle if index == 0 else "vehicle.tesla.model3"), transform)
        actor.apply_control(carla.VehicleControl(hand_brake=index == 1, brake=1.0))
        if not index:
            ego = actor
    source = {"worldId": str(world.id), "egoId": ego.id, "cameraId": None}
    gateway_id = str(uuid.uuid4())
    sensors = {}

    def received(kind, identity, data):
        payload = data.raw_data
        descriptor = native_payload_metadata(kind, data)
        admitted = raw.ingest(kind, identity, data.frame, data.timestamp, payload, descriptor)
        # Only admitted samples can be inputs. Keep them until readback,
        # even when the asynchronous world advances after the stop.
        if admitted:
            digest = (len(payload), hashlib.sha256(payload).hexdigest())
            with witness_lock:
                witness[(kind, data.frame)] = digest
        live.ingest(kind, identity, data.frame, data.timestamp, payload, descriptor)

    for kind, (blueprint_id, attributes, mount) in sensor_configs(carla, False).items():
        blueprint = library.find(blueprint_id)
        for name, value in {**attributes, "sensor_tick": "0.0"}.items():
            blueprint.set_attribute(name, value)
        actor = world.spawn_actor(blueprint, carla.Transform(mount), attach_to=ego)
        sensors[kind] = actor
        identity = (source["worldId"], actor.id, ego.id, 1)
        actor.listen(lambda data, kind=kind, identity=identity: received(kind, identity, data))

    detector = dict.fromkeys(("model", "modelId", "inputWidth", "inputHeight", "confidenceThreshold", "inferenceMs", "measuredHz"))

    def session():
        snapshot = world.get_snapshot()
        rows = [{"kind": kind, "sensorId": actor.id, "parentId": ego.id, "generation": 1,
                 "frame": None, "ageMs": None, "status": "waiting"} for kind, actor in sensors.items()]
        return {"schemaVersion": "1.0", "engine": "carla", "gatewayId": gateway_id, "source": source, "sensors": rows,
                "connected": True, "observedAt": time.time(), "detector": detector,
                "clock": {"frame": snapshot.frame, "simulationTime": snapshot.timestamp.elapsed_seconds, "ageMs": 0.},
                "capabilities": {**{name: provider.capabilities()[name] for name in
                                     ("runLifecycle", "synchronousStep", "pause", "algorithmExecution", "rawRecording")},
                                 "observe": True}, "limitations": ["Isolated NullRHI test"]}

    gate = MutationGate(lambda: source)
    provider_world = trace.profile.observe_world(world) if trace.profile else world
    provider = CarlaRuntimeProvider(lambda: {"world": provider_world, "ego": ego, "sensors": sensors}, session, gate,
                                    lambda: service.read_ticket(), control_factory=carla.VehicleControl,
                                    settings_factory=carla.WorldSettings, raw_sensor_archive=raw, live_sensor_frames=live)
    class ObservedExecutionService(ExecutionService):
        def status(self):
            status = super().status()
            if trace.legacy_confirmation:
                status["providerCapabilities"].pop("confirmedCommandLease", None)
            return status

        async def command(self, body):
            receipt = await super().command(body)
            if trace.legacy_confirmation:
                receipt.pop("leaseConfirmation", None)
            if body.get("action") == "advance" and receipt.get("status") == "succeeded":
                trace.advance_proofs.append("leaseConfirmation" in receipt)
            return receipt

    service = ObservedExecutionService(session, provider, gate, enabled=True,
                                       command_capacity=2048, kernel_options={"receipt_capacity": 512})
    if trace.profile:
        trace.profile.install(stack, service)
    app = FastAPI()
    app.get("/api/engine/session")(session)
    app.include_router(create_engine_execution_router(service, execution_key=key, enabled=True, raw_archive=raw))
    return trace.wrap(app), ego, sensors


def wait_http(port, health, alive, timeout=30):
    deadline, error = time.monotonic() + timeout, None
    while alive() and time.monotonic() < deadline:
        try:
            return http(port, health)
        except (OSError, URLError, ValueError, RuntimeError) as exc:
            error = exc
        time.sleep(.2)
    raise RuntimeError(f"Isolated HTTP service {port} not ready: {error}")


def stop_child(child):
    if child.poll() is None:
        child.terminate()
        child.wait(timeout=15)


def verify_authenticated_archive(gateway_port, key, run_id, requests, completed_steps):
    headers = {"X-AIStar-Execution-Key": key}
    base = f"/api/engine/execution/raw-sensors/{run_id}"
    for kind in KINDS:
        index = http(gateway_port, f"{base}/{kind}", headers=headers)
        require(index["kind"] == kind and index["total"] == completed_steps and index["status"] == "complete",
                "Authenticated same-Run archive index does not reflect all committed world steps")
        descriptor = next(row for row in requests[0]["sensors"] if row["kind"] == kind)
        route = f"{base}/{kind}/{descriptor['frame']}"
        require(http(gateway_port, route, expected_status=401)["code"] == "unauthorized",
                "Raw archive sample is accessible without the deployment execution key")
        request = Request(f"http://127.0.0.1:{gateway_port}{route}", headers=headers)
        with OPENER.open(request, timeout=8) as response:
            payload = response.read(MAX_BODY + 1)
            require(response.headers.get("X-AIStar-SHA256") == descriptor["sha256"]
                    and hashlib.sha256(payload).hexdigest() == descriptor["sha256"]
                    and len(payload) == descriptor["bytes"], "Binary GET did not return the exact input sensor bytes")


def open_run(gateway_port, platform_port, endpoint, label, *, mass_probe=None, fault_plan=None):
    from app.sensor_rest_contract import sensor_rest_contract

    session = http(gateway_port, "/api/engine/session")
    binding = {key: session[key] for key in ("gatewayId", "source")}
    binding["sensors"] = [{key: row[key] for key in ("kind", "sensorId", "parentId", "generation")}
                          for row in session["sensors"]]
    scenario = http(platform_port, "/api/v1/scenarios/capture-existing",
                    {"name": f"Sensor REST acceptance / {label}", "expectedGateway": binding})
    registration = http(platform_port, "/api/v1/algorithms", {
        "name": f"Separate native binary HTTP test service / {label}", "type": "control", "protocol": "http",
        "params": {"runtime": "carla-sensor-rest/v1", "endpoint": endpoint, "sensors": list(KINDS)},
        "contract": sensor_rest_contract(),
    })
    reference = f"{registration['id']}@v{registration['version']}"
    project = http(platform_port, "/api/v1/projects", {"name": "Isolated sensor validation / " + registration["id"]})
    rule = http(platform_port, "/api/v1/evaluation-rules")["evaluationRules"][0]
    resources = []
    if mass_probe is not None:
        vehicle = mass_probe["blueprintId"]
        model = {"vehicle.tesla.model3": "tesla-model3", "vehicle.nissan.patrol": "nissan-patrol"}[vehicle]
        asset = http(platform_port, "/api/v1/resources", {
            "name": "Synthetic mass response probe", "type": "vehicle",
            "config": {"model": model, "nativePhysics": {"schemaVersion": "aw-hil.native-mass/1",
                "blueprintId": vehicle, "massKg": mass_probe["massKg"],
                "source": "Synthetic 1% perturbation of native CARLA readback. Not a calibrated load."}}})
        resources.append({k: asset[k] for k in ("id", "version", "type")})
    task = http(platform_port, "/api/v1/test-tasks", {
        "name": label, "projectId": project["id"], "scenarioVersionId": scenario["currentVersionId"],
        "algorithmVersionId": reference, "evaluationConfig": {"ruleId": rule["id"], "ruleVersion": rule["version"]},
        "executionConfig": {"executionTarget": "carla-gateway", "mode": "single-ai", "resourceVersions": resources,
                            **({"faults": fault_plan} if fault_plan else {})}})
    preflight = http(platform_port, f"/api/v1/test-tasks/{task['id']}/preflight")
    require(any(row["name"] == "simulation_snapshot" and row["passed"] for row in preflight["checks"]),
            f"Task configuration was not admitted: {preflight['checks']}")
    snapshot = preflight["binding"]["simulationSnapshot"]
    record = http(platform_port, "/api/v1/engine/run", {"taskId": task["id"],
                  "expectedSimulationSnapshotHash": snapshot["sha256"], "expectedGateway": binding})
    require(record["simulationSnapshot"] == snapshot and snapshot["components"]["map"]["value"]["openDriveSha256"],
            "Run did not preserve the task version and native OpenDRIVE hash")
    record_id = record["id"]
    prefix = "/api/v1/engine/run"
    base = f"{prefix}/{record_id}"
    initialized = http(platform_port, base + "/initialize", {})
    require(initialized["state"] == "READY", "Run did not initialize")
    if mass_probe:
        receipt = initialized["gatewayExecution"]["dynamicsReceipts"]["initialize"]
        require(receipt["state"] == "applied" and math.isclose(receipt["readbackMassKg"], mass_probe["massKg"],
                                                               rel_tol=1e-6), "Mass readback missing")
    run = http(platform_port, prefix + "/start", {})
    require(run["state"] == "RUNNING", "Run did not start")
    require(run["runId"] in http(platform_port, f"/api/v1/test-tasks/{task['id']}")["runIds"],
            "Confirmed Run was not linked to its task")
    return run["runId"], record_id, reference, binding


def verify_task_evidence(port, run_id, replay, expected_stops):
    from app.simulation_snapshot import verify_snapshot
    snapshot = verify_snapshot(replay["simulationSnapshot"])
    parts = snapshot["components"]
    task_id = parts["task"]["id"]
    task = http(port, f"/api/v1/test-tasks/{task_id}")
    results = http(port, f"/api/v1/evaluations?runId={run_id}")["evaluations"]
    require(task["runIds"] == [run_id] and len(results) == 1 and results[0]["taskId"] == task_id,
            "Task, Run and automatic report lost their association after restart")
    recovered, = task["aggregation"]["runs"]
    # A captured safety stop terminates the requested algorithm sequence early.
    # Its raw stream must remain intact, but its task coverage is incomplete.
    coverage = replay["recording"]["sensorAlgorithmCoverage"]
    require(coverage["safeStopFrames"] == expected_stops and coverage["missingFrames"] == 0,
            "Unexpected safety stop count or missing archived decision")
    require(recovered["state"] == "STOPPED" and recovered["frames"] == replay["totalFrames"]
            and recovered["dataStatus"] == ("incomplete" if expected_stops else "complete"),
            f"Task did not recover a confirmed stop: {recovered}")
    evidence = results[0]["capabilityEvidence"]
    receipts = replay["recording"].get("dynamicsReceipts")
    if parts["faults"]["value"] is not None:
        coverage = replay["recording"]["sensorFaultCoverage"]
        require(coverage == results[0]["sensorFaultCoverage"] and coverage["status"] == "verified"
                and coverage["plan"] == parts["faults"]["value"], "Fault evidence lost on restart")
    if parts["resources"]["value"]:
        require(receipts and receipts == results[0].get("dynamicsReceipts")
                and receipts["stop"]["state"] == "restored" and not receipts["stop"]["driftDetected"],
                "Incomplete native dynamics report")
    require(evidence["simulationSnapshotHash"] == replay["recording"]["simulationSnapshotHash"] == snapshot["sha256"]
            and evidence["registry"] == snapshot["capabilityRegistry"] and evidence["ruleSource"] == "frozen"
            and evidence["registry"]["productionAccepted"] is False, "Report and replay evidence differ")
    return {"taskId": task_id, "recoveredRun": recovered,
            "sensorFaultCoverage": results[0].get("sensorFaultCoverage"),
            "vehicle": parts["vehicle"]["value"]["typeId"], "dynamicsReceipts": receipts,
            "bodyVelocityAngle": results[0].get("bodyVelocityAngle"),
            "evaluationId": results[0]["id"], "ruleVersion": results[0]["ruleVersion"],
            "mode": snapshot["mode"], "simulationSnapshotHash": snapshot["sha256"],
            "mapSha256": parts["map"]["value"]["openDriveSha256"], "registrySha256": evidence["registry"]["sha256"],
            "productionAccepted": False}


def verify_sensor_faults(world, ego, raw, algorithm, gateway, platform, endpoint, key, report):
    # Fixed experiment plan, isolated launch and local endpoint only. No existing gateway is targeted.
    cases = [
        ("lidar", "failure", {}), ("radar", "drop", {}),
        ("lidar", "range", {"maxRangeM": 5.0}), ("radar", "occlusion", {"halfAngleDeg": 30.0}),
        ("lidar", "freeze", {"length": 2}), ("radar", "delay", {"delayMs": 8}),
        ("lidar", "soiling", {"transmission": .5}), ("radar", "distortion", {"rangeScale": 1.25}),
    ]
    for kind, effect, settings in cases:
        plan = {"schemaVersion": "aw-hil.sensor-fault/1", "kind": kind, "effect": effect,
                "startStep": 2, "length": 1, **settings}
        case = report[effect] = {"plan": plan, "passed": False}
        intercepted = effect in ("failure", "drop")
        algorithm.reset(None)
        if not intercepted:
            algorithm.filter_probe = plan
        run_id, record_id, _, _ = open_run(gateway, platform, endpoint, effect, fault_plan=plan)
        case.update(runId=run_id, recordId=record_id)
        base = "/api/v1/engine/run/" + record_id
        count = 3 if intercepted else 3 + plan["length"]
        for _ in range(count):
            step = http(platform, base + "/advance", {})
            require(step["state"] == "RUNNING", "Unexpected early Run transition")
        if intercepted:
            require(ego.get_control().brake == 1 and len(algorithm.requests) == 1,
                    "Injected failure did not suppress algorithm dispatch and apply full brake")
            clock = world.get_snapshot().frame
            http(platform, base + "/advance", {}, expected_status=409)
            require(world.get_snapshot().frame == clock, "Rejected advance moved the world")
        require(http(platform, "/api/v1/engine/run/stop", {})["state"] == "STOPPED", "Stop not confirmed")
        http(platform, base + "/release", {})
        replay = read_replay(platform, run_id, count)
        frames = replay["frames"]
        decision = frames[2]["algorithmStep"]["observation"]["sensorAlgorithm"]
        event = decision["fault"]
        require(event["kind"] == kind and event["effect"] == effect and event["step"] == 2
                and not algorithm.errors, "Injected event not bound to configured step")
        for row in frames:
            frame = row["recordedFrame"]["frame"]
            for channel in KINDS:
                _, payload = raw.read_sample(run_id, channel, frame)
                with algorithm.lock:
                    original = algorithm.witness.get((channel, frame))
                require(original == (len(payload), hashlib.sha256(payload).hexdigest()), "Raw callback changed")
        original_frame = frames[1]["recordedFrame"]["frame"]
        info, original = raw.read_sample(run_id, kind, original_frame)
        require(info["sha256"] == event["original"]["sha256"], "Original event data not in archive")
        if intercepted:
            require(decision["state"] == "safe-stop" and decision["reason"] == "injected-" + effect
                    and event["injected"] is None, "Missing fault-specific safety evidence")
        else:
            require(len(algorithm.requests) == count - 1 and decision["state"] == "applied"
                    and set(algorithm.filtered_samples) == set(range(original_frame, original_frame + plan["length"])),
                    "Filtered input did not reach the algorithm at the expected clock")
        if effect in ("range", "occlusion"):
            expected = bytearray()
            for pos in range(0, len(original), 16):
                x, y, z, _ = struct.unpack_from("<ffff", original, pos)
                keep = (math.hypot(x, y, z) <= plan["maxRangeM"] if effect == "range"
                        else abs(math.degrees(y)) > plan["halfAngleDeg"])
                if keep:
                    expected.extend(original[pos:pos+16])
            require(expected == algorithm.filtered_samples[original_frame] and len(expected) < len(original)
                    and hashlib.sha256(expected).hexdigest() == event["injected"]["sha256"],
                    "Independent byte-for-byte filter check failed")
        elif effect == "freeze":
            source, held = raw.read_sample(run_id, kind, original_frame - 1)
            case["heldEvents"] = []
            for index, (frame, received) in enumerate(algorithm.filtered_samples.items(), start=2):
                held_event = frames[index]["algorithmStep"]["observation"]["sensorAlgorithm"]["fault"]
                require(received == held and received != raw.read_sample(run_id, kind, frame)[1]
                        and held_event["source"]["sha256"] == source["sha256"] == held_event["injected"]["sha256"]
                        and held_event["source"]["frame"] == original_frame - 1
                        and held_event["original"]["frame"] == held_event["injected"]["frame"] == frame,
                        "Frozen measurement does not match the archived pre-fault frame")
                case["heldEvents"].append(held_event)
        elif effect == "delay":
            stage_ms = frames[2]["algorithmStep"]["timing"]["requestBuildMs"]
            require(algorithm.filtered_samples[original_frame] == original
                    and plan["delayMs"] <= event["actualDelayMs"] <= stage_ms,
                    "Injected delay not measured within the normal deadline")
            case["requestBuildMs"] = stage_ms
        elif effect in ("soiling", "distortion"):
            # Radar depth and LiDAR intensity are both the fourth float in their wire formats.
            factor = settings["transmission"] if effect == "soiling" else settings["rangeScale"]
            expected = b"".join(struct.pack("<ffff", a, b, c, d * factor)
                                for a, b, c, d in struct.iter_unpack("<ffff", original))
            require(expected != original and expected == algorithm.filtered_samples[original_frame]
                    and hashlib.sha256(expected).hexdigest() == event["injected"]["sha256"],
                    "Independent synthetic transformation check failed")
        verify_authenticated_archive(gateway, key, run_id, algorithm.requests, count)
        case.update(frames=[row["recordedFrame"]["frame"] for row in frames], event=event,
                    sensorAlgorithmCoverage=replay["recording"]["sensorAlgorithmCoverage"],
                    replayFramesSha256=replay_digest(replay), expectedStops=int(intercepted),
                    independentRawCheck=True, httpInputs=len(algorithm.requests), passed=True)


def verify_run(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, execution_key, report):
    run_id, record_id, reference, binding = open_run(gateway_port, platform_port, endpoint, "manual")
    prefix = "/api/v1/engine/run"
    base = f"{prefix}/{record_id}"
    initial = ego.get_transform().location
    report.update(runId=run_id, recordId=record_id, algorithmVersionId=reference, source=binding["source"])
    advancing = []
    for index in range(sidecar.normal_requests + 2):
        wall_started = time.perf_counter()
        result = http(platform_port, base + "/advance", {})
        round_trip = (time.perf_counter() - wall_started) * 1000
        receipt = result["gatewayExecution"]["lastReceipt"]["result"]
        row = receipt["recordedFrame"]
        control = row["control"]
        advancing.append({"frame": row["frame"], "simulationTime": row["simulationTime"],
                          "wallStepMs": row["wallStepMs"], "managementHttpRoundTripMs": round_trip,
                          "control": control, "algorithmStep": receipt.get("algorithmStep")})
        require(result["state"] == "RUNNING", "Unexpected Run state during advance")
        require(row["ego"]["actorId"] == ego.id, "Recorded step uses a different CARLA vehicle")
        if 0 < index <= sidecar.normal_requests:
            request = sidecar.requests[index - 1]
            require(request["runId"] == run_id and request["runRecordId"] == record_id
                    and request["algorithmVersionId"] == reference
                    and request["source"] == {**binding["source"], "gatewayId": binding["gatewayId"]}
                    and row["frame"] == request["frame"] + 1
                    and abs(row["simulationTime"] - request["simulationTime"] - DT) <= 1e-6,
                    "No exact causal mapping between the sensor request and applied CARLA step")
            require(math.isclose(control["throttle"], .72, abs_tol=1e-7) and control["brake"] == 0.,
                    "Valid algorithm output did not drive the native throttle")
            algorithm = receipt["algorithmStep"]["observation"]["sensorAlgorithm"]
            require(algorithm["state"] == "applied" and algorithm["plan"] == RESPONSE_PLAN,
                    "Validated external plan is missing from the step receipt")
        else:
            require(control["throttle"] == 0. and control["brake"] == 1.,
                    "Prime and rejected algorithm frames must apply full brake")
    require(advancing[0]["algorithmStep"]["observation"]["sensorAlgorithm"] == {"state": "priming"}
            and advancing[-1]["algorithmStep"]["observation"]["sensorAlgorithm"] ==
                {"state": "safe-stop", "reason": "algorithm-response-invalid"},
            "The source of the two brake commands is not known")
    last_frame = world.get_snapshot().frame
    report["algorithmAppliedFramesObserved"] = sidecar.normal_requests
    report["safeStopFrameObserved"] = last_frame
    require(ego.get_control().brake == 1., "CARLA did not observe the safe-stop brake")
    http(platform_port, base + "/advance", {}, expected_status=409)
    require(world.get_snapshot().frame == last_frame, "A rejected advance ticked the world")
    final = ego.get_transform().location
    movement = initial.distance(final)
    require(movement > .05, "Remote valid commands did not move the native vehicle")
    require(len(sidecar.requests) == sidecar.normal_requests + 1 and not sidecar.errors,
            f"Unexpected external requests or callback integrity errors: {sidecar.errors}")
    require(sidecar.requests[-1]["staleEcho"], "Fault injection did not run")
    require(http(platform_port, prefix + "/stop", {})["state"] == "STOPPED", "Could not stop the faulted Run")
    http(platform_port, base + "/release", {})
    replay = http(platform_port, f"/api/v1/replays/{run_id}")
    evaluations = http(platform_port, f"/api/v1/evaluations?runId={run_id}")["evaluations"]
    require(replay["recordId"] == record_id and replay["totalFrames"] == len(advancing),
            "A same-Run replay is missing confirmed native steps")
    report["observedEvaluationVerdicts"] = [row["verdict"] for row in evaluations]
    require(len(evaluations) == 1 and evaluations[0]["verdict"] in {"incomplete", "failed"},
            f"Expected exactly one non-passing automatic evaluation, found {report['observedEvaluationVerdicts']}")
    evaluation = http(platform_port, f"/api/v1/evaluations/{evaluations[0]['id']}")
    evaluated_metrics = evaluation.get("metrics") or []
    failed_metrics = [row for row in evaluated_metrics if row["result"] == "failed"]
    require(evaluations[0]["verdict"] != "failed" or any(row["dataStatus"] == "complete" for row in failed_metrics),
            "Evaluation failed without a measured metric failure")
    coverage = replay["recording"]["sensorAlgorithmCoverage"]
    require(coverage == {"primingFrames": 1, "appliedFrames": sidecar.normal_requests,
                         "safeStopFrames": 1, "missingFrames": 0},
            f"Native replay does not preserve the full sensor-algorithm step evidence: {coverage}")
    manifest = raw.manifest(run_id)
    require(manifest["status"] == "complete" and manifest["recordId"] == record_id
            and all(len(row["samples"]) == len(advancing) for row in manifest["sensors"]),
            "Same-Run raw sensor archive does not cover the two verified native streams")
    for sample in sidecar.requests:
        for descriptor in sample["sensors"]:
            info, payload = raw.read_sample(run_id, descriptor["kind"], descriptor["frame"])
            require(len(payload) == descriptor["bytes"] and info["sha256"] == descriptor["sha256"],
                    "Archived raw bytes cannot be matched to the external algorithm input")
    verify_authenticated_archive(gateway_port, execution_key, run_id, sidecar.requests, len(advancing))
    report.update({"frames": advancing, "algorithmRequests": sidecar.requests,
                   "vehicleMovementM": movement, "staleEchoSafeBrake": ego.get_control().brake,
                   "rejectedAdvanceNoTick": True, "sameRunReplay": True, "sensorAlgorithmCoverage": coverage,
                   "evaluationVerdict": evaluations[0]["verdict"], "evaluationFailedMetrics": failed_metrics,
                   "authenticatedArchiveReadback": True,
                   "confirmedSensorSamples": {row["kind"]: len(row["samples"]) for row in manifest["sensors"]},
                   "passed": True})
    return run_id


def verify_gateway_trace(events, proofs, expected_steps, legacy, peers):
    observe = {"path": "GET /api/engine/session"}
    status = {"path": f"GET {EXECUTION_PREFIX}/status"}
    renew = {"path": f"POST {EXECUTION_PREFIX}/lease/renew"}
    command = {"path": f"POST {EXECUTION_PREFIX}/command"}
    advance = {**command, "action": "advance"}
    stop = {**command, "action": "stop"}
    require(events and events[0] == status, "Continuous admission did not independently read the gateway budget")
    offset = 1
    counts = []
    shared = 0
    advance_peers = set()
    require(len(peers) == len(events) and all(peers), "Gateway trace lacks TCP peer evidence")
    for _ in range(expected_steps):
        require(events[offset:offset + 2] == [observe, status], "A step bypassed source or lease observation")
        index = offset + 2
        if events[index:index + 1] == [renew]:
            index += 1
        require(events[index:index + 1] == [advance], "Observed unexpected gateway request before an advance")
        shared += int(peers[offset] == peers[offset + 1] == peers[index])
        advance_peers.add(peers[index])
        index += 1
        if legacy:
            require(events[index:index + 1] == [status], "Legacy advance did not independently confirm lease")
            index += 1
        counts.append(index - offset)
        offset = index
    require(events[offset:] == [observe, status, stop, status], "Unexpected extra gateway calls or missing stop confirmation")
    require(not advance_peers.intersection([peers[0], *peers[offset:]]),
            "The advance connection crossed admission or stop boundaries")
    require(proofs == [not legacy] * expected_steps, "Actual successful advance receipts differ from negotiated confirmation")
    return {"admissionRequests": 1, "stopRequests": len(events) - offset,
            "advancePeerCount": len(advance_peers),
            "stepsSharingSessionStatusCommandConnection": shared,
            "advanceRequests": sum(counts), "requestsPerAdvance": dict(sorted(Counter(counts).items())),
            "periodicRenewals": sum(event == renew for event in events),
            "embeddedLeaseConfirmations": sum(proofs), "pathCounts": dict(Counter(event["path"] for event in events))}


def read_replay(port, run_id, expected_steps):
    base = f"/api/v1/replays/{run_id}"
    frames = []
    replay = None
    for start in range(0, expected_steps, 60):
        end = min(start + 59, expected_steps - 1)
        page = http(port, f"{base}?fromFrame={start}&toFrame={end}")
        require(page["fromFrame"] == start and page["toFrame"] == end and page["totalFrames"] == expected_steps
                and len(page["frames"]) == end - start + 1, "Replay pagination does not cover the complete confirmed Run")
        if replay is None:
            replay = page
        elif page["recordId"] != replay["recordId"] or page["recording"] != replay["recording"]:
            raise RuntimeError("Replay source or coverage changed between pages")
        frames.extend(page["frames"])
    return {**replay, "frames": frames, "toFrame": expected_steps - 1}


def replay_digest(replay):
    payload = json.dumps(replay["frames"], sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def verify_wal_seal(seal, expected_steps):
    require(isinstance(seal, dict) and type(seal.get("count")) is int and seal["count"] == expected_steps
            and isinstance(seal.get("digest"), str) and len(seal["digest"]) == 64
            and all(c in "0123456789abcdef" for c in seal["digest"]),
            "Replay is missing a matching WAL seal")
    return seal


def check_replay_mode(replay, archive_mode, expected_steps):
    recording = replay["recording"]
    require(recording.get("archiveMode", "strict") == archive_mode, "Replay has the wrong archive mode")
    if archive_mode == WAL_MODE:
        return verify_wal_seal(recording.get("walSeal"), expected_steps)
    require("walSeal" not in recording, "Unexpected WAL seal on strict replay")


def confirmed_movement(replay):
    """Measure only the confirmed batch, excluding motion after restoration."""
    frames = replay["frames"]
    positions = []
    for frame in (frames[0], frames[-1]):
        ego = frame["recordedFrame"]["ego"]
        xyz = [ego[axis] for axis in "xyz"]
        require(all(type(value) in (int, float) and math.isfinite(value) for value in xyz),
                "Invalid native position for confirmed movement")
        positions.append(xyz)
    return math.dist(*positions)


def read_checkpoint_timings(log):
    traces = {}
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        _, marker, payload = line.partition("CARLA_CHECKPOINT_TIMING ")
        if marker:
            trace = json.loads(payload)
            require(trace["runId"] not in traces, "Duplicate checkpoint trace")
            traces[trace["runId"]] = trace
    return traces


def attach_checkpoint_timings(log, runs):
    """Match the isolated process's opt-in trace to the confirmed replay before restart."""
    traces = read_checkpoint_timings(log)
    for run in runs:
        trace = traces.pop(run["runId"], {})
        rows = trace.get("rows", [])
        require([row["frame"] for row in rows] == [row["frame"] for row in run["frames"]],
                "Checkpoint trace did not match confirmed native frames")
        for row, stage in zip(rows, run["loop"]["stageTimingsMs"], strict=True):
            times = row["stagesMs"]
            require({"dispatchAndValidation", "workerQueue", "archivePreparation", "encode", "openTemp",
                     "writeFlush", "fileSync", "closeTemp", "replace", "appendComplete", "resume", "complete"} <= times.keys()
                    and all(type(ms) in (int, float) and math.isfinite(ms) and ms >= 0 for ms in times.values())
                    and sum(times.values()) <= stage["platformConfirmationMs"] + .001,
                    "Incomplete or inconsistent platform checkpoint profile")
        stop = trace.get("stopMs")
        loop = run["loop"]
        stop_keys = {"gatewayStop", "archiveDispatch", "stopMarker", "assembleReplay", "saveReplay",
                     "journalCleanup", "archiveResume", "autoEvaluate"}
        if run.get("staleFaultBrake") is None:
            stop_keys.add("verifyReplay")
        require(isinstance(stop, dict) and set(stop) == stop_keys
                and all(type(ms) in (float, int) and math.isfinite(ms) and ms >= 0 for ms in stop.values())
                and len(loop["stepWallMs"]) == len(rows)
                and math.fsum(stop.values()) + math.fsum(loop["stepWallMs"])
                    <= loop["totalWallMs"] + (len(rows) + 1) * .0005 + len(stop) * .000005,
                "Incomplete stop trace or stage times exceed the measured batch")
        run["stopTimingsMs"] = stop
        run["checkpointTimings"] = rows
    require(not traces, "Unexpected checkpoint trace for another Run")


def start_loop(port, route, steps, archive_mode):
    payload = {"maxSteps": steps}
    if archive_mode == WAL_MODE:
        payload["archiveMode"] = archive_mode
    admission = http(port, route, payload)
    loop = admission["algorithmLoop"]
    require(loop.get("archiveMode", "strict") == archive_mode and loop["maxSteps"] == steps,
            "Loop admission differs from the requested archive mode or bound")
    return admission


def stage_summaries(loop, expected_steps):
    stages = loop["stageTimingsMs"]
    require(len(stages) == expected_steps, "A confirmed step lacks its execution stage timings")
    stage_stats = {name: timing_stats([stage[name] for stage in stages])
                   for name in ("observationMs", "leaseMs", "commandMs", "confirmationMs", "platformConfirmationMs", "totalMs")}
    provider_stages = ("admissionAndSettingsMs", "inputSnapshotMs", "algorithmMs", "preWriteChecksMs",
                       "applyControlAndGuardMs", "beforeTickMs", "tickAndSnapshotMs", "resultMs", "totalMs")
    provider_stats = {name: timing_stats([stage["provider"][name] for stage in stages]) for name in provider_stages}
    return {"stageTimingStatsMs": stage_stats, "providerTimingStatsMs": provider_stats}


def wal_batch_evidence(loop, expected_steps, *, previous=None, paused=False):
    stats = wal_confirmation_stats(loop, expected_steps=expected_steps, previous=previous, paused=paused)
    stages = stage_summaries(loop, expected_steps)
    for interval, stage in zip(loop["walStepWallMs"], loop["stageTimingsMs"], strict=True):
        require(stage["platformConfirmationMs"] <= stage["totalMs"] + .001 and stage["totalMs"] <= interval + .001,
                "WAL confirmation stage exceeds the measured step")
    return {"walConfirmedStepWallMs": stats, "walFullBatchHz": expected_steps * 1000 / loop["totalWallMs"], **stages}


def verify_continuous(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, key, trace, max_steps, fail_after,
                      report, *, archive_mode="strict", mass_probe=None):
    report["realTime20Hz"] = False
    report["archiveMode"] = archive_mode
    label = "healthy automated loop" if fail_after is None else "deliberate stale-frame fault"
    sidecar.reset(fail_after)
    with sidecar.lock:
        sidecar.witness.clear()
    run_id, record_id, reference, binding = open_run(gateway_port, platform_port, endpoint, label, mass_probe=mass_probe)
    if mass_probe:
        require(math.isclose(ego.get_physics_control().mass, mass_probe["massKg"], rel_tol=1e-6),
                "Independent getter did not observe applied mass")
    report.update(scenario=label, runId=run_id, recordId=record_id, algorithmVersionId=reference, expectedMaxSteps=max_steps)
    base = f"/api/v1/engine/run/{record_id}"
    event_index, proof_index = len(trace.events), len(trace.advance_proofs)
    started = time.perf_counter()
    admission = start_loop(platform_port, base + "/algorithm-loop", max_steps, archive_mode)
    admission_ms = (time.perf_counter() - started) * 1000
    reported_limit = admission["algorithmLoopMaxSteps"]
    require(reported_limit == (60 if trace.legacy_confirmation else 240), "Gateway negotiated an unexpected continuous batch limit")
    deadline = started + max(30, max_steps * .25)
    while True:
        record = http(platform_port, base)
        loop = record["algorithmLoop"]
        report["loop"] = loop
        if loop["state"] != "running":
            break
        require(time.perf_counter() < deadline, "Isolated loop did not reach a terminal state within the verifier budget")
        time.sleep(.14)
    management_observed_ms = (time.perf_counter() - started) * 1000
    expected_applied = max_steps - 1 if fail_after is None else fail_after
    expected_safe_stops = 0 if fail_after is None else 1
    expected_steps = 1 + expected_applied + expected_safe_stops
    require(loop["state"] == "stopped" and record["state"] == "STOPPED", f"Loop failed to stop: {loop}")
    require(loop["completedSteps"] == expected_steps, f"Unexpected number of confirmed steps: {loop}, {record.get('lastSensorAlgorithmDecision')}")
    require(loop["checkpointFailures"] == 0, "A continuous native step could not be durably recorded")
    require(loop.get("archiveMode", "strict") == archive_mode, "Loop archive mode changed after admission")
    if archive_mode == WAL_MODE:
        report.update(wal_batch_evidence(loop, expected_steps))
    report["gatewayTraffic"] = verify_gateway_trace(trace.events[event_index:], trace.advance_proofs[proof_index:],
                                                   expected_steps, trace.legacy_confirmation, trace.peers[event_index:])
    if expected_safe_stops:
        decision = record["lastSensorAlgorithmDecision"]
        require(decision["state"] == "safe-stop" and decision["reason"] == "algorithm-response-invalid" and loop["lastError"],
                f"Wrong observed loop fault: {loop}, {decision}")
        require(sidecar.requests and sidecar.requests[-1]["staleEcho"] and ego.get_control().brake == 1.,
                "Stale-frame stop did not brake native ego")
    else:
        require(not loop.get("lastError") and record["lastSensorAlgorithmDecision"]["state"] == "applied",
                f"Healthy loop did not stop cleanly at the configured bound: {loop}")
    require(not world.get_settings().synchronous_mode, "Stopping did not restore the isolated engine settings")
    if mass_probe:
        require(math.isclose(ego.get_physics_control().mass, mass_probe["beforeMassKg"], rel_tol=1e-6),
                "Independent getter did not observe restored mass")
    http(platform_port, base + "/advance", {}, expected_status=409)
    require(http(platform_port, base + "/release", {})["gatewayExecution"]["lease"] is None,
            "Terminal automated Run did not release its execution lease")
    replay = read_replay(platform_port, run_id, expected_steps)
    seal = check_replay_mode(replay, archive_mode, expected_steps)
    if seal is not None:
        report["walSeal"] = seal
    if trace.profile:
        report["advanceTimings"] = trace.profile.confirmed(run_id, replay["frames"])
    coverage = replay["recording"]["sensorAlgorithmCoverage"]
    expected_coverage = {"primingFrames": 1, "appliedFrames": expected_applied,
                         "safeStopFrames": expected_safe_stops, "missingFrames": 0}
    require(replay["recordId"] == record_id and replay["totalFrames"] == expected_steps and coverage == expected_coverage,
            f"Replay and frozen algorithm evidence differ: {coverage}")
    for index, frame in enumerate(replay["frames"]):
        row = frame["recordedFrame"]
        observation = frame["algorithmStep"]["observation"]
        decision = observation["sensorAlgorithm"]
        require(row["ego"]["actorId"] == ego.id and observation["frame"] + 1 == row["frame"]
                and abs(row["simulationTime"] - observation["simulationTime"] - DT) <= 1e-6,
                "Replay misses an exact F→F+1 native observation")
        if index:
            prior = replay["frames"][index - 1]["recordedFrame"]
            require(row["frame"] == prior["frame"] + 1, "The same-Run replay contains a native frame gap")
        if 1 <= index <= expected_applied:
            request = sidecar.requests[index - 1]
            require(request["runId"] == run_id and request["runRecordId"] == record_id and request["algorithmVersionId"] == reference
                    and request["source"] == {**binding["source"], "gatewayId": binding["gatewayId"]}
                    and request["frame"] == observation["frame"] and not request["staleEcho"],
                    "An applied plan used a different Run, frame, or source")
            require(decision["state"] == "applied" and decision["plan"] == RESPONSE_PLAN
                    and all(math.isclose(row["control"][key], value, abs_tol=1e-7)
                            for key, value in request["responseControl"].items()),
                    "A valid external plan or native command is absent from replay")
        else:
            expected_state = "priming" if index == 0 else "safe-stop"
            require(decision["state"] == expected_state and row["control"]["throttle"] == 0. and row["control"]["brake"] == 1.,
                    "A priming or stale-feedback safety brake is missing")
            if index:
                require(sidecar.requests[-1]["frame"] == observation["frame"],
                        "Stale-frame response does not match the recorded safe-stop decision")
    requests = sidecar.requests
    report["algorithmConnections"] = sorted(set(sidecar.connection_ids))
    require(len(sidecar.connection_ids) == len(requests)
            and len(report["algorithmConnections"]) == (1 if sidecar.http_mode == "keep-alive" else len(requests)),
            "Unexpected number of algorithm connections")
    require(len(requests) == expected_applied + expected_safe_stops and not sidecar.errors,
            f"Wrong HTTP count or callback integrity errors: {sidecar.errors}")
    manifest = raw.manifest(run_id)
    require(manifest["status"] == "complete" and manifest["recordId"] == record_id
            and {row["kind"]: len(row["samples"]) for row in manifest["sensors"]} == dict.fromkeys(KINDS, expected_steps),
            "Same-Run raw streams do not cover each confirmed world frame")
    report["sensorClocks"] = {s["kind"]: sensor_clock_check(s["samples"], replay["frames"])
                              for s in manifest["sensors"]}
    # No next inference consumes the last output frame. Check its payload
    # separately against the persisted index and original callback digest.
    for sensor in manifest["sensors"]:
        sample = sensor["samples"][-1]
        kind, frame = sensor["kind"], sample["frame"]
        info, payload = raw.read_sample(run_id, kind, frame)
        with sidecar.lock:
            witness = sidecar.witness.get((kind, frame))
        require(info == sample and witness == (len(payload), hashlib.sha256(payload).hexdigest()),
                "Final raw frame differs from its native callback")
    for sample in requests:
        for row in sample["sensors"]:
            info, payload = raw.read_sample(run_id, row["kind"], row["frame"])
            require(len(payload) == row["bytes"] and info["sha256"] == row["sha256"]
                    and hashlib.sha256(payload).hexdigest() == row["sha256"], "Raw archive differs from external sensor input")
    verify_authenticated_archive(gateway_port, key, run_id, requests, expected_steps)
    evaluations = http(platform_port, f"/api/v1/evaluations?runId={run_id}")["evaluations"]
    require(len(evaluations) == 1 and evaluations[0]["verdict"] in {"incomplete", "failed"},
            "Evidence-limited automated loop did not yield one truthful evaluation")
    evaluation = http(platform_port, f"/api/v1/evaluations/{evaluations[0]['id']}")
    report["motionEvidence"] = motion_evidence(replay, evaluation)
    failed_metrics = [row for row in evaluation["metrics"] if row["result"] == "failed"]
    require(evaluations[0]["verdict"] != "failed" or any(row["dataStatus"] == "complete" for row in failed_metrics),
            "Evaluation failed without a measured metric failure")
    wall = loop["totalWallMs"]
    require(math.isfinite(wall) and wall > 0, "Invalid elapsed wall-clock time for continuous loop")
    duration = loop["simulationDurationSec"]
    require(math.isclose(duration, expected_steps * DT, abs_tol=1e-5), "Loop's simulated duration differs from native frame interval")
    movement = confirmed_movement(replay)
    require(expected_safe_stops or movement > .05, "Healthy loop did not move the native vehicle")
    if archive_mode == "strict":
        steps = loop["stepWallMs"]
        require(len(steps) == expected_steps, "A confirmed step lacks its internal elapsed time measurement")
        stats = timing_stats(steps)
        require(loop["stepP95Ms"] == stats["p95"], "Loop P95 does not match its recorded step timings")
        report.update(realTime20Hz=meets_realtime_20hz(loop, expected_steps=max_steps, functional_completion=fail_after is None),
                      effectiveFullLoopHz=expected_steps / (wall / 1000), confirmedStepWallMs=stats,
                      effectiveSteppingOnlyHz=expected_steps / (sum(steps) / 1000), **stage_summaries(loop, expected_steps))
    report.update(passed=True, gatewaySource=binding["source"], sensorAlgorithmCoverage=coverage,
                  replayFramesSha256=replay_digest(replay), negotiatedMaxSteps=reported_limit,
                  archiveManifestStatus=manifest["status"],
                  vehicleMovementM=movement, staleFaultBrake=(ego.get_control().brake if expected_safe_stops else None),
                  admissionHttpRoundTripMs=admission_ms,
                  managementObservedStopWallMs=management_observed_ms, authenticatedArchiveReadback=True,
                  confirmedSensorSamples=dict.fromkeys(KINDS, expected_steps), evaluationVerdict=evaluations[0]["verdict"],
                  evaluationFailedMetrics=failed_metrics,
                  frames=[{"frame": row["frameId"], "native": row["recordedFrame"], "algorithmStep": row["algorithmStep"]}
                          for row in replay["frames"]],
                  algorithmRequests=requests)
    return run_id


def verify_pause_resume(world, raw, sidecar, gateway_port, platform_port, endpoint, key, report, *, archive_mode="strict"):
    sidecar.reset(None)
    run_id, record_id, reference, binding = open_run(gateway_port, platform_port, endpoint, "operator pause/resume")
    prefix = "/api/v1/engine/run"
    base = f"{prefix}/{record_id}"
    loop_route = base + "/algorithm-loop"
    report.update(runId=run_id, recordId=record_id, algorithmVersionId=reference, source=binding["source"])
    first_bound = 35
    start_loop(platform_port, loop_route, first_bound, archive_mode)
    deadline = time.monotonic() + 20
    while True:
        loop = http(platform_port, base)["algorithmLoop"]
        require(loop["state"] == "running" and time.monotonic() < deadline, "Loop ended before the operator could pause it")
        if loop["completedSteps"] >= 3:
            break
        time.sleep(.025)
    paused = http(platform_port, prefix + "/pause", {})
    batch = paused["algorithmLoop"]
    report["pausedBatch"] = batch
    completed = batch["completedSteps"]
    require(paused["state"] == "PAUSED" and batch["state"] == "paused" and not batch["lastError"]
            and batch["checkpointFailures"] == 0 and 3 <= completed < first_bound,
            "Operator pause did not interrupt the active batch before its configured bound")
    if archive_mode == WAL_MODE:
        report["pausedWalEvidence"] = wal_batch_evidence(batch, completed, paused=True)
    snapshot = world.get_snapshot()
    require(snapshot.frame == paused["gatewayExecution"]["clock"]["frame"] and world.get_settings().synchronous_mode,
            "Pause did not retain native world ownership or its confirmed frame")
    input_count = len(sidecar.requests)
    observe_started = time.monotonic()
    while time.monotonic() - observe_started < .3:
        current = world.get_snapshot()
        require(current.frame == snapshot.frame and current.timestamp.elapsed_seconds == snapshot.timestamp.elapsed_seconds
                and len(sidecar.requests) == input_count, "The PAUSED Run consumed input or advanced native simulation")
        time.sleep(.02)
    report.update(pausedFrame=snapshot.frame, pausedSimTime=snapshot.timestamp.elapsed_seconds,
                  pausedObservedStableSec=time.monotonic() - observe_started, requestsAtPause=input_count)
    resumed = http(platform_port, prefix + "/resume", {})
    require(resumed["state"] == "RUNNING" and resumed["gatewayExecution"]["clock"]["frame"] == snapshot.frame,
            "Resume did not retain the paused native frame")
    second_bound = 8
    start_loop(platform_port, loop_route, second_bound, archive_mode)
    deadline = time.monotonic() + 20
    while True:
        stopped = http(platform_port, base)
        resumed_batch = stopped["algorithmLoop"]
        if resumed_batch["state"] != "running":
            break
        require(time.monotonic() < deadline, "Resumed batch did not finish")
        time.sleep(.05)
    report["resumedBatch"] = resumed_batch
    require(stopped["state"] == "STOPPED" and resumed_batch["state"] == "stopped" and not resumed_batch["lastError"]
            and resumed_batch["checkpointFailures"] == 0 and resumed_batch["completedSteps"] == second_bound
            and not world.get_settings().synchronous_mode, "Resumed batch did not finish and restore native settings")
    if archive_mode == WAL_MODE:
        report["resumedWalEvidence"] = wal_batch_evidence(resumed_batch, second_bound, previous=batch["wal"])
    require(http(platform_port, base + "/release", {})["gatewayExecution"]["lease"] is None,
            "Could not release ownership after the resumed batch")
    expected_total = completed + second_bound
    before = set(sidecar.connection_ids[:input_count])
    after = set(sidecar.connection_ids[input_count:])
    require(before and after and before.isdisjoint(after), "Algorithm connection survived pause")
    report["connectionsByBatch"] = [len(before), len(after)]
    replay = http(platform_port, f"/api/v1/replays/{run_id}")
    seal = check_replay_mode(replay, archive_mode, expected_total)
    if seal is not None:
        report["walSeal"] = seal
    coverage = replay["recording"]["sensorAlgorithmCoverage"]
    require(replay["totalFrames"] == expected_total and len(sidecar.requests) == expected_total - 1 and not sidecar.errors
            and coverage == {"primingFrames": 1, "appliedFrames": expected_total - 1, "safeStopFrames": 0, "missingFrames": 0},
            "The two batches did not leave continuous same-Run replay and algorithm evidence")
    native_frames = [frame["recordedFrame"]["frame"] for frame in replay["frames"]]
    require(native_frames == list(range(snapshot.frame - completed + 1, snapshot.frame + second_bound + 1)),
            "Confirmed frame sequence has a gap or duplicate across pause and resume")
    verify_authenticated_archive(gateway_port, key, run_id, sidecar.requests, expected_total)
    require(raw.manifest(run_id)["status"] == "complete", "Pause/resume raw archive is incomplete")
    report.update(frames=native_frames, replayFramesSha256=replay_digest(replay),
                  sensorAlgorithmCoverage=coverage, leaseReleased=True, archiveAuthenticatedReadback=True)


def isolated_engine_priority(engine, *, raise_priority=False):
    """Use the owned Popen handle, never reopen another process by PID."""
    import ctypes
    from ctypes import wintypes

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.GetPriorityClass.argtypes = [wintypes.HANDLE]
    api.GetPriorityClass.restype = wintypes.DWORD
    api.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.SetPriorityClass.restype = wintypes.BOOL
    handle = wintypes.HANDLE(int(engine._handle))
    require(engine.poll() is None, "Isolated engine has exited")
    if raise_priority and not api.SetPriorityClass(handle, subprocess.ABOVE_NORMAL_PRIORITY_CLASS):
        raise ctypes.WinError(ctypes.get_last_error())
    value = api.GetPriorityClass(handle)
    if not value:
        raise ctypes.WinError(ctypes.get_last_error())
    if raise_priority:
        require(value == subprocess.ABOVE_NORMAL_PRIORITY_CLASS, "Isolated priority change was not confirmed")
    return value


def wal_preflight(report):
    report["stage"] = "memory-preflight"
    memory = report["memoryPreflight"] = {**available_memory(), "minPhysicalGiB": 8, "minCommitGiB": 10}
    require(memory["physicalBytes"] >= memory["minPhysicalGiB"] * 2**30
            and memory["commitAvailableBytes"] >= memory["minCommitGiB"] * 2**30,
            "Insufficient memory for the isolated WAL trial; engine not started")


def verify(args, report):
    require(sys.platform == "win32", "This verifier launches a Windows CARLA package")
    import carla
    import uvicorn
    from application.runtime.raw_sensor_archive import RawSensorArchive
    from application.runtime.sensor_algorithm import LiveSensorFrames

    require(package_version("carla") == "1.0", "Use the CARLA 1.0 Python wheel")
    root = args.carla_root.resolve(strict=True)
    game = root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    require(game.is_file(), f"Cannot find CARLA 1.0 shipping executable at {game}")
    ports = tuple(range(args.port, args.port + 6))
    require_available(ports)
    if args.archive_mode == WAL_MODE and args.guard_resources:
        wal_preflight(report)
    rpc, streaming, secondary, algorithm_port, gateway_port, platform_port = ports
    endpoint = f"http://127.0.0.1:{algorithm_port}/sense"
    os.environ["AW_HIL_SENSOR_ALGORITHM_ENDPOINTS"] = endpoint
    if args.fault_suite:
        os.environ["AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS"] = "1"
    with TemporaryDirectory(prefix="aistar-sensor-rest-qa-", ignore_cleanup_errors=True) as temp, ExitStack() as stack:
        directory = Path(temp)
        engine_log, platform_log = directory / "engine.log", directory / "platform.log"
        def spawn(argv, cwd, log, env=None):
            with log.open("wb") as stream:
                process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                           stdout=stream, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            stack.callback(stop_child, process)
            return process

        if args.guard_resources:
            owners = listener_pids((2000,))[2000]
        engine = spawn([str(game), "CarlaUnreal", "-nullrhi", "-nosound", "-unattended", "-SaveToUserDir", f"-UserDir={temp}",
                        f"-carla-rpc-port={rpc}", f"-carla-streaming-port={streaming}", f"-carla-secondary-port={secondary}"],
                       root, engine_log)
        if args.guard_resources:
            stop_guard = Event()
            guard = Thread(target=observe_resources, args=(engine, stop_guard, owners, report), daemon=True)
            guard.start()
            stack.callback(guard.join, 8.)
            stack.callback(stop_guard.set)
        try:
            report["stage"] = "isolated-engine"
            report["clientWorkersRequested"] = args.client_workers
            client, world, version = wait_for_child(carla, engine, (rpc, streaming, secondary), args.startup_timeout,
                                                    client_workers=args.client_workers)
            report["isolatedPriority"] = {
                "requested": args.isolated_priority,
                "before": isolated_engine_priority(engine),
                "atStart": isolated_engine_priority(engine, raise_priority=args.isolated_priority == "above-normal"),
            }
            client.set_timeout(8.)
            report.update(engineVersion=version, enginePid=engine.pid, worldId=str(world.id), ports=ports)
            report["stage"] = "isolated-http-services"
            witness, witness_lock = {}, Lock()
            raw = RawSensorArchive(directory / "raw")
            stack.callback(raw.shutdown)
            live = LiveSensorFrames()
            key = secrets.token_urlsafe(48)
            sidecar = TestAlgorithm(witness, witness_lock, args.request_count, args.algorithm_http)
            report["algorithmHttp"] = args.algorithm_http
            sidecar.smooth = args.smooth_control
            sidecar.speed_limited = args.continuous and (args.continuous_steps > 60 or args.compare_confirmation or sidecar.smooth)
            handler = sidecar.handler(http_mode=args.algorithm_http, connection_ids=sidecar.connection_ids)
            algorithm = ThreadingHTTPServer(("127.0.0.1", algorithm_port), handler)
            stack.callback(algorithm.server_close)
            Thread(target=algorithm.serve_forever, daemon=True).start()
            stack.callback(algorithm.shutdown)
            profile = None
            if args.trace_advances:
                from advance_profile import AdvanceProfile
                profile = AdvanceProfile()
            trace = GatewayTrace(profile)
            gateway, ego, sensors = make_gateway(carla, world, raw, live, key, witness, witness_lock,
                                                 trace, sidecar.speed_limited, stack, args.vehicle)
            require(ego.type_id == args.vehicle, "Unrequested ego blueprint")
            report["vehicle"] = ego.type_id
            probe = None
            if args.mass_probe:
                mass = ego.get_physics_control().mass
                probe = report["syntheticMassProbe"] = {"blueprintId": ego.type_id, "beforeMassKg": mass, "massKg": mass * 1.01}
            report.update(egoControlFixture="smooth low speed" if sidecar.smooth else
                          "speed-gated low speed" if sidecar.speed_limited else "constant throttle",
                          leadDistanceM=30 if sidecar.speed_limited else 16,
                          gatewayCapacity={"commandLedger": 2048, "kernelReceipts": 512})
            for sensor in sensors.values():
                stack.callback(sensor.stop)
            server = uvicorn.Server(uvicorn.Config(gateway, host="127.0.0.1", port=gateway_port,
                                                    log_level="error", access_log=False))
            gateway_thread = Thread(target=server.run, daemon=True)
            gateway_thread.start()

            def stop_gateway():
                server.should_exit = True
                gateway_thread.join(5.)
                require(not gateway_thread.is_alive(), "Isolated gateway failed to stop")

            stack.callback(stop_gateway)
            wait_http(gateway_port, "/api/engine/session", gateway_thread.is_alive)
            require(listener_pids((gateway_port, algorithm_port)) == {gateway_port: {os.getpid()}, algorithm_port: {os.getpid()}},
                    "Local gateway or algorithm bind did not belong to the verifier")
            platform_env = {**os.environ,
                            "AW_HIL_CARLA_GATEWAY_URL": f"http://127.0.0.1:{gateway_port}",
                            "AW_HIL_ENABLE_GATEWAY_EXECUTION": "1", "AW_HIL_CARLA_EXECUTION_KEY": key,
                            "PYTHONPATH": os.pathsep.join(str(Path(path).resolve()) for path in sys.path if path),
                            "AW_HIL_CARLA_VERSION_STATE_DIR": str(directory / "version")}
            for name in ("SCENARIO", "REPLAY", "MANAGEMENT", "EVALUATION", "DATA_CENTER"):
                platform_env[f"AW_HIL_{name}_DIR"] = str(directory / name.lower())
            platform_env["AW_HIL_GATEWAY_REQUEST_TIMEOUT"] = "2"
            platform_env["AW_HIL_TRACE_CHECKPOINTS"] = "1" if args.trace_checkpoints else "0"
            platform_path = ROOT / "modules/platform/services/platform-api"
            command = [sys._base_executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                       "--port", str(platform_port), "--log-level", "warning"]
            platform = spawn(command, platform_path, platform_log, platform_env)
            wait_http(platform_port, "/health", lambda: platform.poll() is None)
            require(listener_pids((platform_port,)) == {platform_port: {platform.pid}},
                    "Management API bind did not belong to the verifier child")
            report["stage"] = "sensor-algorithm-run"
            if args.fault_suite:
                report["faultRuns"] = {}
                verify_sensor_faults(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, key,
                                     report["faultRuns"])
                runs = tuple(report["faultRuns"].values())
            elif args.pause_resume:
                verify_pause_resume(world, raw, sidecar, gateway_port, platform_port, endpoint, key, report,
                                    archive_mode=args.archive_mode)
                runs = (report,)
            elif args.continuous:
                healthy, fault = {}, {}
                report["runs"] = {"healthy": healthy, "staleFrame": fault}
                comparisons = []
                if args.compare_confirmation:
                    legacy, embedded = {}, {}
                    report["confirmationComparison"] = {"legacy": legacy, "embedded": embedded}
                    trace.legacy_confirmation = True
                    verify_continuous(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, key, trace,
                                      COMPARISON_STEPS, None, legacy, archive_mode=args.archive_mode)
                    trace.legacy_confirmation = False
                    verify_continuous(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, key, trace,
                                      COMPARISON_STEPS, None, embedded, archive_mode=args.archive_mode)
                    comparisons.extend((legacy, embedded))
                verify_continuous(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, key, trace,
                                  args.continuous_steps, None, healthy, archive_mode=args.archive_mode, mass_probe=probe)
                verify_continuous(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, key, trace,
                                  12, 5, fault, archive_mode=args.archive_mode, mass_probe=probe)
                runs = (*comparisons, healthy, fault)
                require(len({run["runId"] for run in runs}) == len({run["recordId"] for run in runs}) == len(runs),
                        "Continuous cases reused a Run identity")
                connections = [n for run in runs for n in run["algorithmConnections"]]
                require(len(connections) == len(set(connections)), "Algorithm connection crossed a Run boundary")
            else:
                verify_run(world, ego, raw, sidecar, gateway_port, platform_port, endpoint, key, report)
                runs = (report,)
            priority = report["isolatedPriority"]
            priority["atStop"] = isolated_engine_priority(engine)
            require(priority["atStart"] == priority["atStop"], "Isolated engine changed priority during the test")
            report["stage"] = "restart-replay"
            stop_child(platform)
            if args.trace_checkpoints:
                attach_checkpoint_timings(platform_log, runs)
            platform = spawn(command, platform_path, platform_log, platform_env)
            wait_http(platform_port, "/health", lambda: platform.poll() is None)
            require(listener_pids((platform_port,)) == {platform_port: {platform.pid}},
                    "Restarted management API bind did not belong to the verifier child")
            for run in runs:
                replay = read_replay(platform_port, run["runId"], len(run["frames"]))
                expected_stops = (run["expectedStops"] if args.fault_suite
                                  else int(not args.pause_resume and (not args.continuous or run is fault)))
                run["taskEvidence"] = verify_task_evidence(platform_port, run["runId"], replay, expected_stops)
                require(check_replay_mode(replay, args.archive_mode, len(run["frames"])) == run.get("walSeal"),
                        "WAL seal changed after management restart")
                require(replay["recordId"] == run["recordId"] and replay["totalFrames"] == len(run["frames"])
                        and replay["recording"]["sensorAlgorithmCoverage"] == run["sensorAlgorithmCoverage"],
                        "Native replay or decision coverage did not survive restart")
                if run.get("replayFramesSha256"):
                    require(replay_digest(replay) == run["replayFramesSha256"], "Native replay frames changed after restart")
                run["replaySurvivesManagementRestart"] = True
            report.update(replaySurvivesManagementRestart=True, stage="complete", passed=True)
        except Exception:
            if args.trace_checkpoints and platform_log.exists():
                try:
                    report["unverifiedCheckpointTraces"] = read_checkpoint_timings(platform_log)
                except (OSError, ValueError, KeyError, RuntimeError, TypeError):
                    report["checkpointTraceUnreadable"] = True
            for label, path in (("engineLogTail", engine_log), ("platformLogTail", platform_log)):
                if path.exists():
                    with path.open("rb") as log:
                        log.seek(max(0, path.stat().st_size - 4096))
                        report[label] = log.read().decode("utf-8", errors="replace")
            raise


def verify_wal_batches(runs, steps):
    """Recompute both independent WAL conditions from the complete evidence."""
    for name, count in (("healthy", steps), ("staleFrame", 7)):
        run = runs.get(name)
        require(isinstance(run, dict) and run.get("archiveMode") == WAL_MODE
                and run.get("realTime20Hz") is False and run.get("replaySurvivesManagementRestart") is True
                and run.get("passed") is True, "Missing verified WAL run or conflicting strict timing result")
        verify_wal_seal(run.get("walSeal"), count)
        evidence = wal_batch_evidence(run["loop"], count)
        require(all(run.get(key) == value for key, value in evidence.items()),
                "Inconsistent WAL confirmation summary")
    healthy = runs["healthy"]
    require(healthy.get("expectedMaxSteps") == steps and normal_completion(
        healthy["loop"], expected_steps=steps, functional_completion=healthy["passed"]),
        "WAL batch did not complete normally")
    return (healthy["walConfirmedStepWallMs"]["over50ms"] == 0, healthy["walFullBatchHz"] >= 20)


def check_continuous_gates(args, report):
    def timely(run, steps):
        return (verified_realtime_batch(run, steps) and type(run.get("expectedMaxSteps")) is int
                and run["expectedMaxSteps"] == steps and run.get("replaySurvivesManagementRestart") is True)

    runs = report.get("runs", {})
    # A deliberate stale frame must still stop and survive restart. Its truncated
    # batch is never evaluated as a healthy throughput sample.
    fault = runs.get("staleFrame")
    require(isinstance(fault, dict) and fault.get("passed") is True
            and fault.get("replaySurvivesManagementRestart") is True,
            "Missing verified stale-frame recovery")
    batches = {"healthy": (runs.get("healthy"), args.continuous_steps)}
    if args.compare_confirmation:
        comparison = report.get("confirmationComparison", {})
        for label in ("legacy", "embedded"):
            batches[label] = (comparison.get(label), COMPARISON_STEPS)
    if args.require_realtime:
        apply_realtime_gate(report, {name: timely(*batch) for name, batch in batches.items()})
    if args.archive_mode == WAL_MODE:
        within_budget, throughput_ok = verify_wal_batches(runs, args.continuous_steps)
        report["walTimingGate"] = {"healthyWithin50ms": within_budget, "required": args.require_wal_timing,
                                   "healthyFullBatchAtLeast20Hz": throughput_ok,
                                   "functionalPassed": report.get("passed") is True}
        if args.require_wal_timing and not (within_budget and throughput_ok):
            report["passed"] = False
    if args.require_smoothness:
        apply_smoothness_gate(report, batches)


def main():
    args = arguments()
    report = {"schemaVersion": "1.0", "rendering": "NullRHI", "simulationStepSeconds": DT,
              "scope": "Isolated real LiDAR and radar, with a deterministic external test service",
              "archiveMode": args.archive_mode, "passed": False}
    try:
        verify(args, report)
        if args.guard_resources:
            health = report.get("resourceGuard", {})
            require(health.get("samples") and not health.get("aborted"), "Isolated resource check failed")
        if args.require_realtime or args.require_smoothness or args.continuous and args.archive_mode == WAL_MODE:
            check_continuous_gates(args, report)
    except Exception as exc:
        report.update(passed=False, error=f"{type(exc).__name__}: {exc}")
    print(json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
