"""Verify capture, managed Run, replay and sensor evidence on a generated CARLA world."""
from __future__ import annotations

import hashlib
from http.server import ThreadingHTTPServer
import json
import math
from struct import unpack_from
from threading import Thread
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request
import uuid

from loop_timing import STEP_BUDGET_MS, meets_realtime_20hz, timing_stats, verified_realtime_batch
from verify_sensor_algorithm import (
    KINDS, OPENER, RESPONSE_PLAN, SCHEMA, TestAlgorithm, confirmed_movement, http, open_run, read_replay,
    replay_digest, require,
)
from verify_world_dynamics import DT
from loop_evidence import motion_evidence, sensor_clock_check, smooth_control


def verify_camera_archive(gateway, key, run_id, source, recorded, summary):
    from application.runtime.raw_sensor_archive import MAX_SAMPLE_BYTES

    archive = f"/api/engine/execution/raw-sensors/{run_id}/camera"
    headers = {"X-AIStar-Execution-Key": key}
    index = http(gateway, archive, headers=headers)
    samples = index["samples"]
    camera = next(row for row in source["sensors"] if row["kind"] == "camera")
    coverage = next(row for row in summary["sensors"] if row["kind"] == "camera")
    require(summary["source"] == source["source"] and summary["runId"] == run_id
            and all(coverage[key] == camera[key] for key in camera)
            and index["runId"] == run_id and index["kind"] == "camera"
            and index["total"] == coverage["sampleCount"] == len(samples) and len(samples) >= 3,
            f"Camera archive source or coverage is incomplete: {coverage}")
    clock_check = sensor_clock_check(samples, ({"recordedFrame": row} for row in recorded), allow_gaps=True)
    checked = []
    for sample in samples:
        frame = sample["frame"]
        metadata = sample["metadata"]
        require(metadata["format"] == "carla-camera-bgra8"
                and sample["bytes"] == metadata["width"] * metadata["height"] * 4,
                f"Raw camera archive differs from its confirmed frame: {sample}")
        request = Request(f"http://127.0.0.1:{gateway}{archive}/{frame}", headers=headers)
        with OPENER.open(request, timeout=8.) as response:
            payload = response.read(MAX_SAMPLE_BYTES + 1)
            require(len(payload) == sample["bytes"] and hashlib.sha256(payload).hexdigest() == sample["sha256"]
                    and response.headers.get("X-AIStar-SHA256") == sample["sha256"],
                    f"Raw camera payload differs from the stored evidence at frame {frame}")
        checked.append({"frame": frame, "sha256": sample["sha256"], "bytes": len(payload),
                        "width": metadata["width"], "height": metadata["height"]})
    return {"status": index["status"], "cameraCoverage": coverage, "sensorClock": clock_check,
            "verifiedSamples": checked}


def verify_run(management, gateway, key, world, ego, source, rendered, report):
    from application.runtime.carla_runtime_provider import _settings_equal

    prefix = "/api/v1/engine/run"
    before = world.get_settings()
    scene = http(management, "/api/v1/scenarios/capture-existing",
                 {"name": "Generated OpenDRIVE acceptance", "expectedGateway": source})
    require(scene["snapshot"]["identity"]["source"] == source["source"], "Saved scenario uses a different world")
    control = {"throttle": 0., "steer": 0., "brake": 1.}
    algorithm = http(management, "/api/v1/algorithms", {
        "name": "OpenDRIVE acceptance step input", "type": "control", "protocol": "none",
        "contract": {"input": {"control": {"type": "object"}},
                     "output": {key: {"type": "number"} for key in control}},
    })
    record = http(management, prefix, {"executionTarget": "carla-gateway", "expectedGateway": source,
                  "scenarioId": scene["id"], "versionId": scene["currentVersionId"],
                  "algorithmVersionId": f"{algorithm['id']}@v{algorithm['version']}"})
    route = f"{prefix}/{record['id']}"
    require(http(management, route + "/initialize", {})["state"] == "READY", "Generated world Run did not initialize")
    started = http(management, prefix + "/start", {})
    require(started["state"] == "RUNNING" and world.get_settings().synchronous_mode,
            "Generated world Run did not acquire the native clock")
    run_id = started["runId"]
    clock = started["gatewayExecution"]["clock"]
    report.update(runId=run_id, recordId=record["id"], sceneId=scene["id"], versionId=scene["currentVersionId"],
                  initialFrame=clock["frame"], source=source["source"], steps=[])
    recorded = []
    for offset in range(1, 13):
        began = time.perf_counter()
        response = http(management, route + "/advance", {"control": control})
        row = response["gatewayExecution"]["lastReceipt"]["result"]["recordedFrame"]
        require(response["state"] == "RUNNING" and row["frame"] == clock["frame"] + offset
                and row["ego"]["actorId"] == ego.id
                and math.isclose(row["simulationTime"] - clock["simulationTime"], offset * DT, abs_tol=1e-5)
                and row["control"]["brake"] == 1., "Run confirmation differs from the native world")
        recorded.append(row)
        report["steps"].append({"frame": row["frame"], "httpWallMs": round(1000 * (time.perf_counter() - began), 3)})
    stopped = http(management, prefix + "/stop", {})
    require(stopped["state"] == "STOPPED" and _settings_equal(before, world.get_settings()),
            "Stopping the generated-world Run did not restore native settings")
    require(http(management, route + "/release", {})["gatewayExecution"]["lease"] is None,
            "The stopped Run still owns a lease")
    replay = read_replay(management, run_id, len(recorded))
    require(replay["recordId"] == record["id"] and [row["recordedFrame"] for row in replay["frames"]] == recorded,
            "Published replay differs from the generated-world Run confirmations")
    evaluations = http(management, f"/api/v1/evaluations?runId={run_id}")["evaluations"]
    require(len(evaluations) == 1 and evaluations[0]["verdict"] != "passed", "Expected scoped evidence and one auto-evaluation")
    report.update(leaseReleased=True, restoredNativeSettings=True, replaySha256=replay_digest(replay),
                  evaluationId=evaluations[0]["id"], evaluationVerdict=evaluations[0]["verdict"],
                  rawCoverage=replay["recording"].get("rawSensorCoverage"))
    if rendered:
        report["cameraArchive"] = verify_camera_archive(gateway, key, run_id, source, recorded,
                                                        replay["recording"]["rawSensorArchive"])


class ArchiveCheckedAlgorithm:
    """Witness gateway inputs independently; validate against native archive after the Run."""

    handler = TestAlgorithm.handler

    def __init__(self, *, smooth=False):
        self.smooth = smooth
        self.requests = []
        self.errors = []

    def respond(self, packet):
        from application.runtime.sensor_algorithm import MAX_HEADER_BYTES

        header_size, = unpack_from("!I", packet)
        require(0 < header_size <= MAX_HEADER_BYTES and header_size + 4 <= len(packet), "Malformed sidecar input header")
        header = json.loads(packet[4:4 + header_size])
        require(header["schemaVersion"] == SCHEMA, "Unexpected sidecar contract")
        descriptors = header["sensors"]
        require(len(descriptors) == len(KINDS) and {row["kind"] for row in descriptors} == set(KINDS),
                "Both configured native streams are required")
        offset = 4 + header_size
        received = []
        for descriptor in descriptors:
            size = descriptor["bytes"]
            require(type(size) is int and size >= 0 and offset + size <= len(packet), "Invalid sample size")
            payload = packet[offset:offset + size]
            require(size % 16 == 0 and descriptor["frame"] == header["frame"]
                    and abs(descriptor["timestamp"] - header["simulationTime"]) <= 1e-6
                    and hashlib.sha256(payload).hexdigest() == descriptor["sha256"],
                    "Sidecar input digest or source frame mismatch")
            received.append({key: descriptor[key] for key in ("kind", "bytes", "sha256", "frame")})
            offset += size
        require(offset == len(packet) and any(row["bytes"] for row in received), "Unexpected native packet contents")
        speed = math.hypot(header["ego"]["vx"], header["ego"]["vy"])
        if self.smooth:
            previous = self.requests[-1]["control"]["throttle"] if self.requests else 0.
            control = smooth_control(speed, previous, target=.65, ceiling=.42, brake_at=.9, brake=.12)
        else:
            control = {"throttle": .42 if speed < .65 else 0., "steer": 0., "brake": .12 if speed > .9 else 0.}
        self.requests.append({**{key: header[key] for key in ("runId", "runRecordId", "algorithmVersionId",
                                                             "source", "frame", "simulationTime")},
                              "sensors": received, "control": control})
        return {"schemaVersion": SCHEMA, "requestId": header["requestId"], "frame": header["frame"],
                "control": control, "plan": RESPONSE_PLAN}


def ready_sensor_source(gateway, world, ego):
    before = http(gateway, "/api/engine/session")
    original_radar = next(row.get("sensorId") for row in before["sensors"] if row["kind"] == "radar")
    require(http(gateway, "/api/sensor", {"sensor_type": "radar", "fps": 20})["ok"], "Could not request native radar cadence")
    deadline = time.monotonic() + 10.
    while True:
        session = http(gateway, "/api/engine/session")
        require(session["source"]["worldId"] == str(world.id) and session["source"]["egoId"] == ego.id,
                "World or ego changed while configuring native radar")
        rows = {row["kind"]: row for row in session["sensors"] if row["kind"] in KINDS}
        if (set(rows) == set(KINDS) and rows["radar"]["sensorId"] != original_radar
                and all(row.get("sensorId") and row.get("parentId") == ego.id and row.get("frame") is not None
                        for row in rows.values())):
            cadences = {kind: float(world.get_actor(row["sensorId"]).attributes["sensor_tick"]) for kind, row in rows.items()}
            require(all(0. <= value <= DT for value in cadences.values()), f"Native sensor cadence is too slow: {cadences}")
            return {kind: {"sensorId": rows[kind]["sensorId"], "sensorTickSec": tick}
                    for kind, tick in cadences.items()}
        require(time.monotonic() < deadline, f"Could not confirm new 20 Hz native radar and LiDAR: {rows}")
        time.sleep(.14)


def managed_loop_timely(run, steps):
    if not verified_realtime_batch(run, steps):
        return False
    loop = run["loop"]
    return (run.get("runState") == "STOPPED" and run.get("loopState") == loop["state"]
            and run.get("loopError") is None and "loopError" in run
            and type(run.get("totalWallMs")) in (int, float) and run["totalWallMs"] == loop["totalWallMs"]
            and all(type(run.get(k)) is int and run[k] == n for k, n in
                    (("requestedSteps", steps), ("confirmedSteps", steps), ("deadlineMisses", 0), ("checkpointFailures", 0)))
            and run.get("safeStopVerified") is False and run.get("replayAfterManagementRestart") is True)


def verify_loop(management, gateway, key, world, ego, endpoint, report, steps, *, smooth=False):
    """Exercise the real gateway and management services using a bounded test controller."""
    report.update(stage="native-sensor-cadence", requestedSteps=steps,
                  fixtureController="smooth low speed" if smooth else "speed-gated local test sidecar",
                  realTime20Hz=False)
    report["nativeSensorCadence"] = ready_sensor_source(gateway, world, ego)
    sidecar = ArchiveCheckedAlgorithm(smooth=smooth)
    with ThreadingHTTPServer(("127.0.0.1", urlsplit(endpoint).port), sidecar.handler()) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            return _verify_started_loop(management, gateway, key, world, ego, endpoint, report, steps,
                                        sidecar)
        finally:
            server.shutdown()
            worker.join()


def diagnose_capture(gateway, key):
    session = http(gateway, "/api/engine/session")
    identity = {key: session[key] for key in ("gatewayId", "source")}
    identity["sensors"] = [{key: row[key] for key in ("kind", "sensorId", "parentId", "generation")}
                           for row in session["sensors"]]
    request = Request(f"http://127.0.0.1:{gateway}/api/engine/execution/capture",
        data=json.dumps({"sceneId": str(uuid.uuid4()), "name": "Read-only native capture diagnostic",
                         "expectedGateway": identity}).encode(),
        headers={"X-AIStar-Execution-Key": key, "Content-Type": "application/json"})
    started = time.perf_counter()
    try:
        response = OPENER.open(request, timeout=4.)
    except HTTPError as error:
        response = error
    with response:
        value = json.loads(response.read(256 * 1024))
        return {"http": response.code, "code": value.get("code"),
                "profileHash": value.get("profileHash"), "wallMs": round((time.perf_counter() - started) * 1000, 3)}


def _verify_started_loop(management, gateway, key, world, ego, endpoint, report, steps, sidecar):
    from application.runtime.carla_runtime_provider import _settings_equal

    report["stage"] = "run-admission"
    settings_before = world.get_settings()
    try:
        run_id, record_id, algorithm_version, identity = open_run(gateway, management, endpoint, "generated OpenDRIVE test")
    except RuntimeError as error:
        if "/api/v1/scenarios/capture-existing returned HTTP " in str(error):
            try:
                report["nativeCaptureDiagnostic"] = diagnose_capture(gateway, key)
            except (ValueError, OSError, RuntimeError) as diagnostic_error:
                report["nativeCaptureDiagnostic"] = {"error": str(diagnostic_error)}
        raise
    report.update(runId=run_id, recordId=record_id, algorithmVersionId=algorithm_version, source=identity["source"])
    route = f"/api/v1/engine/run/{record_id}"
    admission = http(management, route + "/algorithm-loop", {"maxSteps": steps})
    negotiated = admission["algorithmLoopMaxSteps"]
    require(admission["algorithmLoop"]["maxSteps"] == steps and negotiated >= steps, "Native gateway did not admit the requested bound")
    report.update(stage="algorithm-loop", negotiatedMaxSteps=negotiated)
    deadline = time.monotonic() + max(30., steps * .35)
    while True:
        terminal = http(management, route)
        loop = terminal["algorithmLoop"]
        completed = loop["completedSteps"]
        if loop["state"] != "running" and loop.get("finishedAt") is not None:
            break
        require(time.monotonic() < deadline, f"Loop did not complete within the verifier window: {completed=}")
        time.sleep(.2)

    report["loop"] = {k: loop[k] for k in ("state", "lastError", "checkpointFailures", "maxSteps",
                                           "completedSteps", "stepWallMs", "stepP95Ms", "totalWallMs") if k in loop}
    step_times, timing_stages = loop["stepWallMs"], loop["stageTimingsMs"]
    timing = timing_stats(step_times) if step_times else None
    full_hz = completed * 1000 / loop["totalWallMs"] if loop["totalWallMs"] else None
    deadline_misses = sum(value > STEP_BUDGET_MS for value in step_times)
    functional_completion = (completed == steps and terminal["state"] == "STOPPED" and loop["state"] == "stopped"
                             and not loop["lastError"] and loop["checkpointFailures"] == 0 and not sidecar.errors
                             and len(sidecar.requests) == steps - 1)
    report.update(confirmedSteps=completed, runState=terminal["state"], loopState=loop["state"],
                  loopError=loop["lastError"], checkpointFailures=loop["checkpointFailures"],
                  lastDecision=terminal.get("lastSensorAlgorithmDecision"),
                  simulationDurationSec=loop["simulationDurationSec"], totalWallMs=loop["totalWallMs"],
                  effectiveFullLoopHz=full_hz, confirmedStepWallMs=timing, sidecarRequestCount=len(sidecar.requests),
                  sidecarErrors=sidecar.errors, deadlineMisses=deadline_misses)
    if timing_stages:
        report["stageTimingStatsMs"] = {key: timing_stats([row[key] for row in timing_stages])
                                        for key, value in timing_stages[0].items() if type(value) in (int, float)}
        provider = [row["provider"] for row in timing_stages if row.get("provider")]
        if provider:
            report["providerTimingStatsMs"] = {key: timing_stats([row[key] for row in provider])
                                               for key in provider[0]}
    decision = terminal.get("lastSensorAlgorithmDecision") or {}
    safe_stop = (terminal["state"] == "STOPPED" and loop["state"] == "stopped"
                 and decision.get("state") == "safe-stop" and isinstance(decision.get("reason"), str)
                 and decision["reason"] in (loop["lastError"] or "")
                 and completed >= 2 and loop["checkpointFailures"] == 0)
    require(functional_completion or safe_stop, "Native sensor loop did not confirm completion or an algorithm safe stop")
    require(len(step_times) == len(timing_stages) == completed and timing["p95"] == loop["stepP95Ms"]
            and math.isclose(loop["simulationDurationSec"], completed * DT, abs_tol=1e-5),
            "Incomplete native clock or stage timing evidence")
    require(_settings_equal(settings_before, world.get_settings()), "Native settings were not restored after the loop")
    require(http(management, route + "/release", {})["gatewayExecution"]["lease"] is None, "Managed loop lease remains active")

    report["stage"] = "archive-readback"
    replay = read_replay(management, run_id, completed)
    applied = completed - 1 - safe_stop
    expected_coverage = {"primingFrames": 1, "appliedFrames": applied, "safeStopFrames": int(safe_stop), "missingFrames": 0}
    require(replay["recordId"] == record_id and replay["recording"]["sensorAlgorithmCoverage"] == expected_coverage,
            "Same-Run replay is missing algorithm evidence")
    for index, sample in enumerate(replay["frames"]):
        frame = sample["recordedFrame"]
        input_row = sample["algorithmStep"]["observation"]
        decision = input_row["sensorAlgorithm"]
        require(frame["ego"]["actorId"] == ego.id and frame["frame"] == input_row["frame"] + 1
                and abs(frame["simulationTime"] - input_row["simulationTime"] - DT) <= 1e-6
                and (not index or frame["frame"] == replay["frames"][index - 1]["recordedFrame"]["frame"] + 1),
                "The replay did not preserve the actual continuous F→F+1 native frame chain")
        if safe_stop and index == completed - 1:
            require(decision["state"] == "safe-stop" and decision["reason"] == terminal["lastSensorAlgorithmDecision"]["reason"]
                    and all(frame["control"][name] == value for name, value in {"throttle": 0., "brake": 1., "steer": 0.}.items())
                    and ego.get_control().brake == 1., "Fault stop lacked confirmed full-brake command and native readback")
            report["faultStep"] = {"reason": decision["reason"], "inputFrame": input_row["frame"], "outputFrame": frame["frame"],
                                   "nativeBrake": ego.get_control().brake, "timingMs": sample["algorithmStep"]["timing"]}
        elif index:
            witness = sidecar.requests[index - 1]
            require(witness["runId"] == run_id and witness["runRecordId"] == record_id
                    and witness["source"] == {**identity["source"], "gatewayId": identity["gatewayId"]}
                    and witness["algorithmVersionId"] == algorithm_version and witness["frame"] == input_row["frame"]
                    and decision["state"] == "applied" and decision["plan"] == RESPONSE_PLAN
                    and all(math.isclose(frame["control"][name], value, abs_tol=1e-7)
                            for name, value in witness["control"].items()),
                    "Sidecar input and applied control do not match the bound native Run")
        else:
            require(decision["state"] == "priming" and frame["control"]["brake"] == 1., "First step did not prime under full brake")

    require(applied <= len(sidecar.requests) <= applied + safe_stop,
            "Unexpected number of test sidecar requests")
    headers = {"X-AIStar-Execution-Key": key}
    summary = replay["recording"]["rawSensorArchive"]
    require(summary["runId"] == run_id and summary["source"] == identity["source"],
            "Raw sensor archive belongs to another Run or source")
    counts, checked_digests = {}, {}
    report["sensorClocks"] = {}
    for kind in KINDS:
        archive = f"/api/engine/execution/raw-sensors/{run_id}/{kind}"
        first = http(gateway, archive + "?offset=0&limit=50", headers=headers)
        total = first["total"]
        frozen = next(row for row in identity["sensors"] if row["kind"] == kind)
        archived_sensor = next(row for row in summary["sensors"] if row["kind"] == kind)
        require(total == archived_sensor["sampleCount"] and all(archived_sensor[key] == frozen[key] for key in frozen)
                and (safe_stop or total == completed), "Raw sensor coverage or frozen identity mismatch")
        rows = {}
        for offset in range(0, total, 50):
            index = first if offset == 0 else http(gateway, archive + f"?offset={offset}&limit=50", headers=headers)
            require(index["runId"] == run_id and index["kind"] == kind and index["offset"] == offset
                    and index["total"] == total and len(index["samples"]) == min(50, total - offset),
                    "Missing or mismatched raw archive index frames")
            rows.update({row["frame"]: row for row in index["samples"]})
        require(len(rows) == total, "Repeated raw archive frame")
        report["sensorClocks"][kind] = sensor_clock_check(rows.values(), replay["frames"], allow_gaps=safe_stop)
        counts[kind] = total
        for witness in sidecar.requests:
            sample = next(row for row in witness["sensors"] if row["kind"] == kind)
            archived = rows.get(sample["frame"], {})
            require(all(archived.get(key) == sample[key] for key in ("bytes", "sha256", "frame")),
                    "Sidecar-observed native bytes differ from the same-Run archive")
        if sidecar.requests:
            sample = next(row for row in sidecar.requests[0]["sensors"] if row["kind"] == kind)
            path = archive + f"/{sample['frame']}"
            require(http(gateway, path, expected_status=401)["code"] == "unauthorized", "Unauthenticated raw sample was readable")
            request = Request(f"http://127.0.0.1:{gateway}{path}", headers=headers)
            with OPENER.open(request, timeout=8.) as response:
                payload = response.read(sample["bytes"] + 1)
                require(len(payload) == sample["bytes"] and hashlib.sha256(payload).hexdigest() == sample["sha256"]
                        and response.headers.get("X-AIStar-SHA256") == sample["sha256"],
                        "Authenticated binary sample differs from its sidecar digest")
            checked_digests[kind] = sample["sha256"]
    evaluations = http(management, f"/api/v1/evaluations?runId={run_id}")["evaluations"]
    require(len(evaluations) == 1 and evaluations[0]["verdict"] in {"incomplete", "failed"},
            "Generated-world sensor loop did not publish its scoped evaluation")
    report["motionEvidence"] = motion_evidence(replay, evaluations[0])
    movement = confirmed_movement(replay)
    require(safe_stop or movement > .05, "The applied test controller did not move the native vehicle")
    report.update(stage="complete", passed=functional_completion, safeStopVerified=safe_stop,
                  realTime20Hz=meets_realtime_20hz(loop, expected_steps=steps, functional_completion=functional_completion),
                  vehicleMovementM=movement, restoredNativeSettings=True,
                  leaseReleased=True, replaySha256=replay_digest(replay), sensorAlgorithmCoverage=expected_coverage,
                  verifiedRawSamples=counts, authenticatedSampleSha256=checked_digests,
                  rawCoverage=replay["recording"].get("rawSensorCoverage"),
                  evaluationId=evaluations[0]["id"], evaluationVerdict=evaluations[0]["verdict"])
