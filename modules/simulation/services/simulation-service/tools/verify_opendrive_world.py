"""Exercise native OpenDRIVE world generation in an isolated Windows CARLA 1.0 process."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import ctypes
import hashlib
from importlib.metadata import version as package_version
import json
import math
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
from urllib.error import HTTPError
from urllib.request import Request
import uuid
from zipfile import ZIP_STORED, ZipFile

import verify_connected_junction
from loop_timing import apply_realtime_gate
from verify_opendrive_run import managed_loop_timely, verify_loop as verify_managed_loop, verify_run as verify_managed_run
from verify_sensor_algorithm import OPENER, ROOT, http, read_replay, replay_digest, require, stop_child, wait_http
from verify_world_dynamics import (
    DT, _MemoryStatus, isolated_port, listener_pids, observe_resources, require_available, wait_for_child,
)
from loop_evidence import apply_smoothness_gate


XODR = b'''<?xml version="1.0" encoding="UTF-8"?>
<OpenDRIVE>
  <header revMajor="1" revMinor="4" name="AI-STAR Native Acceptance" version="1.00" date="2026-12-11" north="103.5" south="96.5" east="180" west="100"/>
  <road name="Acceptance Straight" length="80" id="7" junction="-1">
    <type s="0" type="town"><speed max="30" unit="km/h"/></type>
    <planView><geometry s="0" x="100" y="100" hdg="0" length="80"><line/></geometry></planView>
    <elevationProfile><elevation s="0" a="0" b="0" c="0" d="0"/></elevationProfile>
    <lanes>
      <laneSection s="0">
        <left><lane id="1" type="driving" level="false"><width sOffset="0" a="3.5" b="0" c="0" d="0"/></lane></left>
        <center><lane id="0" type="none" level="false"><roadMark sOffset="0" type="solid" color="white" width="0.15"/></lane></center>
        <right><lane id="-1" type="driving" level="false"><width sOffset="0" a="3.5" b="0" c="0" d="0"/></lane></right>
      </laneSection>
    </lanes>
  </road>
</OpenDRIVE>
'''


def geometry(carla, world):
    native_map = world.get_map()
    waypoint_rows = []
    for lane_id in (-1, 1):
        for distance in (10., 40., 70.):
            native = native_map.get_waypoint_xodr(7, lane_id, distance)
            expected = carla.Location(x=100. + distance, y=-100. - lane_id * 1.75, z=0.)
            require(native is not None and native.road_id == 7 and native.lane_id == lane_id
                    and native.lane_type == carla.LaneType.Driving and math.isclose(native.lane_width, 3.5)
                    and native.transform.location.distance(expected) < .02,
                    f"CARLA did not construct expected drivable geometry for lane {lane_id} at s={distance}: {native}")
            location = native.transform.location
            projected = native_map.get_waypoint(location, project_to_road=False, lane_type=carla.LaneType.Driving)
            require(projected is not None and (projected.road_id, projected.lane_id) == (7, lane_id),
                    "The native driving-lane projection disagrees with its OpenDRIVE waypoint")
            waypoint_rows.append({"roadId": native.road_id, "laneId": native.lane_id, "s": distance,
                                  "xyz": [location.x, location.y, location.z], "laneWidthM": native.lane_width})
    outside = native_map.get_waypoint(carla.Location(x=140., y=-106., z=0.), project_to_road=False,
                                      lane_type=carla.LaneType.Driving)
    require(outside is None, "CARLA classified a point outside the test road as drivable")
    return {"map": native_map.name, "sourceSha256": hashlib.sha256(native_map.to_opendrive().encode()).hexdigest(),
            "drivingWaypoints": waypoint_rows, "offRoadRejected": True}


def drive(carla, world, *, start_s=12.):
    native_map = world.get_map()
    waypoint = native_map.get_waypoint_xodr(7, -1, start_s)
    transform = waypoint.transform
    transform.location.z += .35
    settings = world.get_settings()
    initial_settings = world.get_settings()
    settings.synchronous_mode, settings.fixed_delta_seconds, settings.no_rendering_mode = True, DT, True
    world.apply_settings(settings)
    try:
        ego = world.spawn_actor(world.get_blueprint_library().find("vehicle.tesla.model3"), transform)
        try:
            ego.apply_control(carla.VehicleControl(brake=1.))
            for _ in range(12):
                world.tick()
            initial = world.get_snapshot()
            start = initial.find(ego.id).get_transform().location
            start_lane = native_map.get_waypoint(start, project_to_road=False, lane_type=carla.LaneType.Driving)
            ego.apply_control(carla.VehicleControl(throttle=.45))
            for _ in range(26):
                world.tick()
            final = world.get_snapshot()
            end = final.find(ego.id).get_transform().location
            road = native_map.get_waypoint(end, project_to_road=False, lane_type=carla.LaneType.Driving)
            displacement = math.hypot(end.x - start.x, end.y - start.y)
            require(final.frame == initial.frame + 26 and displacement > .25 and abs(end.z) < 2.
                    and start_lane is not None and (start_lane.road_id, start_lane.lane_id) == (7, -1)
                    and road is not None and road.s - start_lane.s > .25
                    and road is not None and (road.road_id, road.lane_id) == (7, -1),
                    f"Ego did not drive on generated road {displacement=}, {end=}")
            return {"actorId": ego.id, "blueprint": ego.type_id, "initialFrame": initial.frame, "finalFrame": final.frame,
                    "displacementM": displacement, "initialXYZ": [start.x, start.y, start.z],
                    "finalXYZ": [end.x, end.y, end.z], "roadId": road.road_id, "laneId": road.lane_id,
                    "roadTravelM": road.s - start_lane.s}
        finally:
            ego.destroy()
    finally:
        world.apply_settings(initial_settings)


def wait_state(read, condition, timeout):
    deadline = time.monotonic() + timeout
    while True:
        value = read()
        if condition(value):
            return value
        require(time.monotonic() < deadline, f"No confirmed state before deadline: {value}")
        time.sleep(.12)


def wire(port, path, raw=None, *, headers=None, expected=200, binary=False, timeout=12.):
    request = Request(f"http://127.0.0.1:{port}{path}", data=raw, headers=headers or {})
    try:
        response = OPENER.open(request, timeout=timeout)
    except HTTPError as exc:
        response = exc
    with response:
        payload = response.read(2 * 1024 * 1024 + 1)
        require(response.code == expected, f"{path} HTTP {response.code}, expected {expected}: {payload[:600]!r}")
    if binary:
        return payload
    value = json.loads(payload)
    return value.get("data", value)


def binding(session):
    identity = {key: session[key] for key in ("gatewayId", "source", "sensors")}
    identity["sensors"] = [{key: row[key] for key in ("kind", "sensorId", "parentId", "generation")}
                           for row in identity["sensors"]]
    return identity


def observe_rendered_camera(gateway, world_id, ego_id):
    """Verify actual changing RGB output from the guarded spawn on the generated map."""
    def read():
        return http(gateway, "/api/engine/session")

    def live_camera(session):
        source = session["source"]
        return (session["connected"] and source["worldId"] == str(world_id) and source["egoId"] == ego_id
                and any(row["kind"] == "camera" and row["sensorId"] == source["cameraId"]
                        and row["parentId"] == ego_id and isinstance(row["frame"], int)
                        for row in session["sensors"]))

    session = wait_state(read, live_camera, 20.)
    camera = next(row for row in session["sensors"] if row["kind"] == "camera")
    from urllib.parse import urlencode
    with OPENER.open(f"http://127.0.0.1:{gateway}/api/camera.mjpg", timeout=12.) as stream:
        require(stream.headers.get_content_type() == "multipart/x-mixed-replace"
                and b"\xff\xd8" in stream.read(2048), "No encoded native camera frame from the generated map")
        query = {"world_id": str(world_id), "camera_id": camera["sensorId"], "parent_id": ego_id,
                 "generation": camera["generation"], "wait_ms": 1500}
        frames, digests = [], []
        for _ in range(3):
            if frames:
                query["after_frame"] = frames[-1]
            with OPENER.open(f"http://127.0.0.1:{gateway}/api/camera/frame.jpg?{urlencode(query)}", timeout=8.) as response:
                require(response.status == 200 and response.headers.get_content_type() == "image/jpeg",
                        "Generated-world camera did not return a JPEG")
                frame, packet = int(response.headers["X-AIStar-Frame"]), response.read(2 * 1024 * 1024 + 1)
                require(2 < len(packet) <= 2 * 1024 * 1024 and packet.startswith(b"\xff\xd8") and packet.endswith(b"\xff\xd9")
                        and (not frames or frame > frames[-1]), "Camera frames did not advance as complete JPEGs")
                frames.append(frame)
                digests.append(hashlib.sha256(packet).hexdigest())
    return {"source": session["source"], "generation": camera["generation"], "frames": frames, "jpegSha256": digests}


def wait_for_load_receipt(port, route, request_id, sha, report, timeout=55.):
    deadline = time.monotonic() + timeout
    availability = report["receiptReadAvailability"] = {"attempts": 0, "transientFailures": []}
    request = Request(f"http://127.0.0.1:{port}{route}")
    while time.monotonic() < deadline:
        availability["attempts"] += 1
        try:
            with OPENER.open(request, timeout=min(8., max(.1, deadline - time.monotonic()))) as response:
                receipt = json.load(response)["data"]
        except HTTPError as exc:
            with exc:
                error = json.load(exc)
            if (exc.code, error.get("message")) not in {
                (503, "gateway_execution_unreachable"), (503, "gateway_busy"), (502, "opendrive_invalid_gateway_receipt"),
            }:
                raise RuntimeError(f"Receipt query HTTP {exc.code}: {error}") from exc
            availability["transientFailures"].append({"http": exc.code, "reason": error.get("message")})
        except (OSError, TimeoutError) as exc:
            availability["transientFailures"].append({"reason": type(exc).__name__})
        else:
            require(receipt["requestId"] == request_id and receipt["sha256"] == sha, "Receipt identity changed while polling")
            if receipt["status"] not in {"pending", "running"}:
                return receipt
        time.sleep(.4)
    raise RuntimeError(f"No terminal receipt after {availability['attempts']} read-only queries; request ID {request_id}")


def management_load(management, gateway, key, directory, client, initial_world, report, *, xodr=XODR,
                    file_name="native-opendrive-acceptance.xodr", road_count=1, junction_count=0, native_probe=None,
                    generated_world_reader=None):
    base = "/api/v1/scenarios/source-files"
    sha = hashlib.sha256(xodr).hexdigest()
    upload_path = base + "?name=" + file_name
    report["loadProbeStage"] = "management-source-upload"
    upload = wire(management, upload_path, xodr, headers={"Content-Type": "application/xml"})
    require(upload["id"] == sha and upload["bytes"] == len(xodr)
            and upload["roads"] == road_count and upload["junctions"] == junction_count,
            "Managed import does not match native fixture bytes")
    report["loadProbeStage"] = "management-original-download"
    original = wire(management, f"{base}/{sha}/original", binary=True)
    report["loadProbeStage"] = "native-world-after-upload"
    require(original == xodr and client.get_world().id == initial_world.id,
            "OpenDRIVE upload did not preserve bytes or changed the isolate without explicit activation")
    report["import"] = upload
    report["loadProbeStage"] = "gateway-current-source"
    initial = binding(http(gateway, "/api/engine/session"))
    require(initial["source"]["worldId"] == str(initial_world.id), "Gateway did not establish the initial isolated world")
    report["initialGateway"] = initial
    wrong = {**initial, "source": {**initial["source"], "worldId": "1"}}
    operation = f"{base}/{sha}/load-opendrive"
    bad_source_request = str(uuid.uuid4())
    report["loadProbeStage"] = "management-wrong-source"
    wrong_reply = http(management, operation, {"requestId": bad_source_request, "expectedGateway": wrong}, expected_status=409)
    require(client.get_world().id == initial_world.id, "Wrong source reached the isolated generation")
    report["wrongExpectedSource"] = {"http": 409, "nativeWorldUnchanged": True, "response": wrong_reply}

    request_id = str(uuid.uuid4())
    damaged_archive = directory / "scenario" / "source-files" / f"{sha}.zip"
    old_archive = damaged_archive.read_bytes()
    with ZipFile(damaged_archive) as archive:
        summary = archive.read("summary.json")
    try:
        with ZipFile(damaged_archive, "w", compression=ZIP_STORED) as archive:
            archive.writestr("summary.json", summary)
            archive.writestr("original", xodr + b"\n")
        report["loadProbeStage"] = "management-tampered-original"
        tamper_reply = http(management, operation, {"requestId": request_id, "expectedGateway": initial}, expected_status=400)
        require(client.get_world().id == initial_world.id, "Tampered archive reached the isolated generation")
        report["tamperedOriginal"] = {"http": 400, "nativeWorldUnchanged": True, "response": tamper_reply}
    finally:
        damaged_archive.write_bytes(old_archive)

    expected = {"Content-Type": "application/xml", "X-AIStar-Execution-Key": key,
                "X-AIStar-Expected-Gateway": json.dumps(initial, separators=(",", ":"))}
    route = f"/api/engine/execution/maps/opendrive/{sha}/{uuid.uuid4()}"
    report["loadProbeStage"] = "gateway-wrong-digest"
    wire(gateway, route, xodr + b"\n", headers=expected, expected=400)
    require(client.get_world().id == initial_world.id, "Gateway permitted a direct mismatched digest to replace world")
    report["gatewayWrongDigest"] = {"http": 400, "nativeWorldUnchanged": True}

    command = {"requestId": request_id, "expectedGateway": initial}
    if native_probe is not None:
        report["loadProbeStage"] = "native-pre-activation-observation"
        native_probe(client, gateway, initial, report)
    started = time.perf_counter()
    report["loadProbeStage"] = "management-activation-post"
    admitted = http(management, operation, command)
    report["load"] = {"admitted": admitted}
    report["loadProbeStage"] = "management-activation-readback"
    receipt = wait_for_load_receipt(management, f"{operation}/{request_id}", request_id, sha, report["load"])
    report["load"].update(terminal=receipt, wallMs=round((time.perf_counter() - started) * 1000., 3))
    require(receipt["status"] == "succeeded" and receipt["sha256"] == sha
            and receipt["world"]["opendriveSha256"] == sha and receipt["requestId"] == request_id,
            f"Managed receipt did not verify generated road source: {receipt}")
    report["loadProbeStage"] = "native-generated-world-readback"
    read_generated_world = generated_world_reader or client.get_world
    generated = read_generated_world()
    require(str(generated.id) == receipt["world"]["worldId"] and generated.id != initial_world.id
            and generated.get_map().name == receipt["world"]["mapName"],
            "Generated source does not match independent native world readback")
    adopted = wait_state(lambda: binding(http(gateway, "/api/engine/session")),
                         lambda identity: identity["source"]["worldId"] == str(generated.id), 10.)
    require(initial["gatewayId"] == adopted["gatewayId"] and adopted["source"]["egoId"] is None,
            "Managed world transition lost the gateway identity or retained an old ego")
    report["adoptedGateway"] = adopted
    duplicate = http(management, operation, command)
    require(duplicate == receipt and read_generated_world().id == generated.id,
            "A duplicate activation did not return its original terminal receipt")
    latest = http(management, f"{operation}/{request_id}")
    require(latest == receipt, "The read-only status changed after duplicate request")
    report["duplicateActivation"] = {"sameReceipt": True, "nativeWorldUnchanged": True}
    reject_stale = http(management, operation, {**command, "requestId": str(uuid.uuid4())}, expected_status=409)
    require(read_generated_world().id == generated.id, "A new request using the old source replaced the current world")
    report["staleSourceAfterLoad"] = {"http": 409, "nativeWorldUnchanged": True, "response": reject_stale}
    report["loadProbeStage"] = "complete"
    return generated


def available_physical_bytes():
    memory = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
    require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)),
            "Could not query available physical memory before engine startup")
    return memory.availPhys


def check_memory_before_start(minimum_gib, report):
    report["stage"] = "memory-preflight"
    evidence = report["memoryPreflight"] = {"minimumFreeGiB": minimum_gib, "passed": False}
    available = available_physical_bytes()
    evidence["availablePhysicalBytes"] = available
    require(available >= minimum_gib * 1024**3,
            f"Insufficient available physical memory ({available} bytes, "
            f"need {minimum_gib} GiB). Isolated engine not started")
    evidence["passed"] = True


def confirmed_world(client, expected_id, phase):
    current = client.get_world()
    require(type(expected_id) is int and 0 <= expected_id < 2**64
            and type(current.id) is int and current.id == expected_id,
            f"Unexpected {phase} world identity during rendering readback")
    return current


def check_rendering(client, expected_id, *, deferred, report):
    """Read back the current episode without altering the gateway-owned generated world."""
    phase = "initial" if deferred else "generated"
    settings = confirmed_world(client, expected_id, phase).get_settings()
    confirmed_world(client, expected_id, phase)
    report["deferredRendering"][phase] = {"worldId": str(expected_id), "synchronousMode": settings.synchronous_mode,
                                         "noRenderingMode": settings.no_rendering_mode}
    require(settings.synchronous_mode is False and settings.no_rendering_mode is deferred,
            f"Expected asynchronous {phase} world with no_rendering_mode={deferred}")


def defer_initial_rendering(client, initial, engine, ports, report):
    report["stage"] = "initial-rendering-deferral"
    report["deferredRendering"] = {}
    require(engine.poll() is None and listener_pids(ports) == {port: {engine.pid} for port in ports},
            "Cannot defer rendering without exclusive ownership of the isolated native listeners")
    current = confirmed_world(client, initial.id, "initial")
    settings = current.get_settings()
    require(settings.synchronous_mode is False, "Initial isolated world is not asynchronous")
    settings.no_rendering_mode = True
    current.apply_settings(settings)
    check_rendering(client, initial.id, deferred=True, report=report)


def real_platform(args, directory, key, client, initial, ports, report, spawn, **map_fixture):
    rpc, _, _, gateway, management, traffic = ports[:6]
    env = {**os.environ, "CARLA_HOST": "127.0.0.1", "CARLA_PORT": str(rpc), "CARLA_TM_PORT": str(traffic),
           "CARLA_ROOT": str(args.carla_root.resolve()), "AISTAR_DATA_DIR": str(directory / "gateway"),
           "AISTAR_SESSION_CHECKPOINT_FILE": str(directory / "gateway-resume.json"), "AISTAR_RESUME_SESSION_FILE": "",
           "AISTAR_AUTO_START_CARLA": "0", "AISTAR_AUTO_CONNECT_CARLA": "0", "AISTAR_ENABLE_RUN_EXECUTION": "1",
           "AW_HIL_CARLA_EXECUTION_KEY": key, "AISTAR_CAMERA_INTRA_THREADS": "1",
           "PYTHONPATH": os.pathsep.join(str(Path(path).resolve()) for path in sys.path if path)}
    loop_steps = getattr(args, "verify_managed_loop", None)
    if loop_steps is not None:
        endpoint = f"http://127.0.0.1:{ports[6]}/sense"
        env["AW_HIL_SENSOR_ALGORITHM_ENDPOINTS"] = endpoint
    gateway_child = spawn([sys._base_executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(gateway),
                           "--log-level", "warning"], ROOT / "modules/simulation/services/simulation-service", directory / "gateway.log", env)
    report["loadProbeStage"] = "gateway-listener-readiness"
    wait_http(gateway, "/api/engine/session", lambda: gateway_child.poll() is None)
    require(listener_pids((gateway,)) == {gateway: {gateway_child.pid}}, "Gateway listener belongs to a different process")
    report["loadProbeStage"] = "gateway-connect-submit"
    http(gateway, "/api/connect", {})
    report["loadProbeStage"] = "gateway-connect-source-readback"
    wait_state(lambda: http(gateway, "/api/engine/session"), lambda session: session["source"]["worldId"] == str(initial.id), 12.)
    report["loadProbeStage"] = "gateway-operation-queue-idle"
    wait_state(lambda: http(gateway, "/api/operations")["queue"],
               lambda queue: queue["pending_count"] == 0 and (queue.get("current") or {}).get("status")
               in {"succeeded", "failed", "cancelled"}, 12.)
    env.update(AW_HIL_ENABLE_GATEWAY_EXECUTION="1",
               AW_HIL_CARLA_GATEWAY_URL=f"http://127.0.0.1:{gateway}")
    for name in ("SCENARIO", "REPLAY", "MANAGEMENT", "EVALUATION", "DATA_CENTER", "CARLA_VERSION_STATE"):
        env[f"AW_HIL_{name}_DIR"] = str(directory / name.lower())
    management_command = [sys._base_executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                          "--port", str(management), "--log-level", "warning"]
    report["loadProbeStage"] = "management-listener-readiness"
    management_child = spawn(management_command, ROOT / "modules/platform/services/platform-api", directory / "management.log", env)
    wait_http(management, "/health", lambda: management_child.poll() is None)
    require(listener_pids((management,)) == {management: {management_child.pid}}, "Management listener belongs to a different process")
    generated = management_load(management, gateway, key, directory, client, initial, report, **map_fixture)
    if getattr(args, "defer_rendering", False):
        report["stage"] = "generated-rendering-readback"
        require(generated.id != initial.id, "Rendering readback requires a new generated world")
        check_rendering(client, generated.id, deferred=False, report=report)
    spawned = None
    if args.verify_gateway_spawn:
        report["stage"] = "generated-world-gateway-spawn"
        report["spawnProbeStage"] = "native-recommended-spawn-points"
        report["recommendedSpawnPoints"] = len(generated.get_map().get_spawn_points())
        report["spawnProbeStage"] = "reject-stale-world"
        http(gateway, "/api/spawn/if-empty", {"expected_world_id": str(initial.id)}, expected_status=409)
        require(not generated.get_actors().filter("vehicle.*"), "Old world identity created a vehicle in the generated world")
        report["staleWorldGatewaySpawnRejected"] = True
        report["spawnProbeStage"] = "submit-current-world-spawn"
        spawn_path = "/api/spawn/if-empty"
        request = json.dumps({"expected_world_id": str(generated.id)}).encode("utf-8")
        reply = wire(gateway, spawn_path, request, headers={"Content-Type": "application/json"}, timeout=30.)
        report["gatewaySpawn"] = reply
        require(reply.get("ok") is True and type(reply.get("ego", {}).get("id")) is int,
                f"Guarded engine spawn could not create an ego on the generated road: {reply}")
        ego_id = reply["ego"]["id"]
        report["spawnProbeStage"] = "read-gateway-new-ego-source"
        detected = wait_state(lambda: binding(http(gateway, "/api/engine/session")),
                              lambda source: source["source"]["egoId"] == ego_id, 8.)
        spawned = generated.get_actor(ego_id)
        require(spawned is not None and spawned.type_id == "vehicle.tesla.model3" and
                detected["source"]["worldId"] == str(generated.id), "Gateway ego source does not match the native generated world")
        report["gatewaySpawnSource"] = detected
        report["spawnProbeStage"] = "complete"
        if getattr(args, "rendered", False):
            report["stage"] = "rendered-camera-readback"
            report["cameraReadback"] = observe_rendered_camera(gateway, generated.id, ego_id)
        if getattr(args, "verify_managed_run", False):
            report["stage"] = "generated-world-managed-run"
            report["managedRun"] = {}
            verify_managed_run(management, gateway, key, generated, spawned, detected, args.rendered, report["managedRun"])
        if loop_steps is not None:
            report["stage"] = "generated-world-managed-loop"
            report["managedLoop"] = {}
            verify_managed_loop(management, gateway, key, generated, spawned, endpoint,
                                report["managedLoop"], loop_steps, smooth=args.smooth_control)
    # Native driving begins after the isolated platform source/readback checks.
    # Stop its watchdog and renderer before directly managing synchronous ticks.
    stop_child(management_child)
    managed_loop = report.get("managedLoop") or {}
    if managed_loop.get("replaySha256"):
        report["stage"] = "restart-management-replay-readback"
        restarted = spawn(management_command, ROOT / "modules/platform/services/platform-api", directory / "management-restarted.log", env)
        wait_http(management, "/health", lambda: restarted.poll() is None)
        require(listener_pids((management,)) == {management: {restarted.pid}}, "Restarted management listener has a different owner")
        replay = read_replay(management, managed_loop["runId"], managed_loop["confirmedSteps"])
        require(replay["recordId"] == managed_loop["recordId"] and replay_digest(replay) == managed_loop["replaySha256"]
                and replay["recording"]["sensorAlgorithmCoverage"] == managed_loop["sensorAlgorithmCoverage"],
                "Durable same-Run replay differs after a management process restart")
        managed_loop["replayAfterManagementRestart"] = True
        stop_child(restarted)
    stop_child(gateway_child)
    require(not any(listener_pids((gateway, management)).values()), "Isolated platform listeners remain while testing native driving")
    if spawned is not None:
        require(spawned.destroy(), "Could not remove fixture ego before controlled native motion proof")
        wait_state(lambda: generated.get_snapshot().find(ego_id), lambda actor_snapshot: actor_snapshot is None, 5.)
    return generated


def verify(args, report):
    if getattr(args, "defer_rendering", False):
        require(args.rendered and args.managed and args.verify_gateway_spawn,
                "Deferred rendering requires managed offscreen verification with gateway spawn")
    if getattr(args, "min_free_memory_gib", None) is not None:
        check_memory_before_start(args.min_free_memory_gib, report)
    require(sys.platform == "win32" and package_version("carla") == "1.0", "Use Windows and the CARLA 1.0 Python wheel")
    import carla

    root = args.carla_root.resolve(strict=True)
    game = root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    require(game.is_file(), f"CARLA 1.0 shipping binary unavailable at {game}")
    junction = getattr(args, "connected_junction", False)
    xodr = verify_connected_junction.FIXTURE.read_bytes() if junction else XODR
    map_fixture = ({"xodr": xodr, "file_name": verify_connected_junction.FIXTURE.name,
                    "road_count": 6, "junction_count": 1} if junction else {})
    ports = tuple(range(args.port, args.port + (7 if getattr(args, "verify_managed_loop", None)
                                               else 6 if args.managed else 3)))
    require_available(ports)
    with TemporaryDirectory(prefix="aistar-opendrive-qa-", ignore_cleanup_errors=True) as temp, ExitStack() as stack:
        directory = Path(temp)
        log = directory / "engine.log"

        def spawn(command, cwd, output_path, env=None):
            with output_path.open("wb") as output:
                child = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                         stdout=output, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            stack.callback(stop_child, child)
            return child

        rendering = (["-RenderOffScreen", "-norhithread", "-quality-level=Low", "-ResX=640", "-ResY=360",
                      "-benchmark", "-fps=30"] if args.rendered else ["-nullrhi"])
        live_owners = listener_pids((2000,))[2000]
        engine = spawn([str(game), "CarlaUnreal", *rendering, "-nosound", "-unattended", "-SaveToUserDir",
                f"-UserDir={temp}", f"-carla-rpc-port={ports[0]}", f"-carla-streaming-port={ports[1]}",
                f"-carla-secondary-port={ports[2]}"], root, log)
        stop_guard = Event()
        guard = Thread(target=observe_resources, args=(engine, stop_guard, live_owners, report), daemon=True)
        guard.start()
        stack.callback(guard.join, 8.)
        stack.callback(stop_guard.set)
        try:
            report.update(stage="isolated-engine", ports=ports)
            client, initial, version = wait_for_child(carla, engine, ports[:3], args.startup_timeout)
            report.update(engineVersion=version, oldWorldId=str(initial.id), oldMap=initial.get_map().name,
                          importSha256=hashlib.sha256(xodr).hexdigest(), importBytes=len(xodr))
            report["stage"] = "native-generate"
            if getattr(args, "defer_rendering", False):
                defer_initial_rendering(client, initial, engine, ports[:3], report)
            else:
                initial_settings = initial.get_settings()
                initial_settings.no_rendering_mode = not args.rendered
                initial.apply_settings(initial_settings)
            client.set_timeout(25.)
            if args.managed:
                report["stage"] = "managed-import-and-generate"
                generated = real_platform(args, directory, secrets.token_urlsafe(48), client, initial, ports, report,
                                          spawn, **map_fixture)
            else:
                started = time.perf_counter()
                params = carla.OpendriveGenerationParameters(enable_mesh_visibility=False)
                generated = client.generate_opendrive_world(xodr.decode("utf-8"), params, reset_settings=False)
                report["worldGenerationWallMs"] = round((time.perf_counter() - started) * 1000., 3)
            report["generatedWorldId"] = str(generated.id)
            require(generated.id != initial.id and client.get_world().id == generated.id,
                    "Native engine did not expose the newly returned world")
            require(listener_pids(ports[:3]) == {port: {engine.pid} for port in ports[:3]}, "Isolated native listener owner changed")
            report["stage"] = "native-waypoints"
            read_geometry = verify_connected_junction.geometry if junction else geometry
            report["geometry"] = read_geometry(carla, generated)
            report["stage"] = "native-drive"
            report["egoDrive"] = drive(carla, generated, start_s=40. if junction else 12.)
            report.update(stage="complete", passed=report.get("managedLoop", {}).get("passed", True))
        except Exception:
            for name in ("engine", "gateway", "management", "management-restarted"):
                path = directory / f"{name}.log"
                if path.exists():
                    with path.open("rb") as stream:
                        stream.seek(max(0, path.stat().st_size - 4096))
                        report[name + "LogTail"] = stream.read().decode("utf-8", errors="replace")
            raise
    require("aborted" not in report.get("resourceGuard", {}), "Resource guard stopped the isolated test engine")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla-root", type=Path, required=True)
    parser.add_argument("--port", type=isolated_port, default=24860)
    parser.add_argument("--startup-timeout", type=int, default=75)
    parser.add_argument("--managed", action="store_true", help="verify the production management and gateway HTTP chain")
    parser.add_argument("--verify-gateway-spawn", action="store_true", help="also create an ego through the existing guarded gateway route")
    parser.add_argument("--verify-managed-run", action="store_true", help="capture, step, stop and replay a Run on the generated map")
    parser.add_argument("--verify-managed-loop", type=int, choices=range(2, 241), metavar="[2-240]",
                        help="test a bounded continuous Run with a local external sensor test controller")
    parser.add_argument("--require-realtime", action="store_true",
                        help="fail unless the managed loop meets the 20 Hz timing gate")
    parser.add_argument("--smooth-control", action="store_true",
                        help="use a proportional low-speed test controller with a normal throttle slew limit")
    parser.add_argument("--require-smoothness", action="store_true",
                        help="require the measured longitudinal jerk metric for the managed loop")
    parser.add_argument("--rendered", action="store_true", help="also verify the generated world's rendered gateway camera")
    parser.add_argument("--defer-rendering", action="store_true",
                        help="disable initial world rendering and require native rendering on the generated map")
    parser.add_argument("--min-free-memory-gib", type=int, metavar="GiB",
                        help="require this many GiB of available physical memory before starting the isolated engine")
    parser.add_argument("--connected-junction", action="store_true", help="test the curved, connected OpenDRIVE fixture")
    args = parser.parse_args()
    if args.verify_gateway_spawn and not args.managed:
        parser.error("--verify-gateway-spawn requires --managed")
    if args.verify_managed_run and not args.verify_gateway_spawn:
        parser.error("--verify-managed-run requires --verify-gateway-spawn")
    if args.verify_managed_loop is not None and not args.verify_gateway_spawn:
        parser.error("--verify-managed-loop requires --verify-gateway-spawn")
    if args.require_realtime and args.verify_managed_loop is None:
        parser.error("--require-realtime requires --verify-managed-loop")
    if (args.smooth_control or args.require_smoothness) and args.verify_managed_loop is None:
        parser.error("--smooth-control and --require-smoothness require --verify-managed-loop")
    if args.rendered and not (args.managed and args.verify_gateway_spawn):
        parser.error("--rendered requires --managed --verify-gateway-spawn")
    if args.defer_rendering and not args.rendered:
        parser.error("--defer-rendering requires --rendered")
    if args.min_free_memory_gib is not None and args.min_free_memory_gib < 2:
        parser.error("--min-free-memory-gib must be at least 2 GiB")
    report = {"schemaVersion": "1.0", "scope": "Isolated native OpenDRIVE verification",
              "rendering": "Low/RenderOffScreen" if args.rendered else "NullRHI",
              "managed": args.managed, "passed": False}
    try:
        verify(args, report)
        if args.require_realtime:
            timely = managed_loop_timely(report.get("managedLoop"), args.verify_managed_loop)
            apply_realtime_gate(report, {"managedLoop": timely})
        if args.require_smoothness:
            apply_smoothness_gate(report, {"managedLoop": (report.get("managedLoop"), args.verify_managed_loop)})
    except Exception as exc:
        report.update(passed=False, error=f"{type(exc).__name__}: {exc}")
    print(json.dumps(report, ensure_ascii=True, allow_nan=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
