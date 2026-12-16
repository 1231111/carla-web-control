"""Exercise Model 3 baseline and +20 kg retest on an already isolated local stack.

This changes the test world's map and creates one vehicle. It never starts or
terminates a service, retries a write, or contacts a default workstation port.
Preserve the output directory on failure to reconcile any pending operations.
"""
from __future__ import annotations

import argparse
import hashlib
from http.client import HTTPConnection
import json
import math
from pathlib import Path
import time
from urllib.parse import urlencode
from uuid import uuid4


MANAGEMENT, GATEWAY, CARLA = 28000, 28001, 27920
PAD = Path(__file__).resolve().parents[2] / "docs/verification/vehicle-dynamics-2026-12-14/run/test-pad.xodr"
SHA = "956790bf351dd7c6266436371579c42dc8ae6cdba158f6ae86c351de21808914"
MODEL = "vehicle.tesla.model3"
V2 = "aw-hil.native-dynamics/2"
API = "/api/v1"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def request(path, payload=None, *, port=MANAGEMENT, binary=False):
    require(port in (MANAGEMENT, GATEWAY) and path.startswith("/"), "Unexpected route")
    # Direct loopback HTTP only. No proxies, redirects or automatic retries.
    connection = HTTPConnection("127.0.0.1", port, timeout=40)
    headers = {}
    if payload is not None:
        if isinstance(payload, bytes):
            headers["Content-Type"] = "application/xml"
        else:
            payload = json.dumps(payload, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"
    try:
        connection.request("POST" if payload is not None else "GET", path, body=payload, headers=headers)
        response = connection.getresponse()
        body = response.read(32 * 1024 * 1024 + 1)
        if response.status != 200:
            raise RuntimeError(f"{port}{path} HTTP {response.status}: {body[:1500].decode(errors='replace')}")
        require(len(body) <= 32 * 1024 * 1024, "Oversized HTTP response")
        if binary:
            return body
        value = json.loads(body)
        return value.get("data", value)
    finally:
        connection.close()


def wait(read, done, seconds):
    deadline = time.monotonic() + seconds
    while True:
        row = read()
        if done(row):
            return row
        require(time.monotonic() < deadline, "No confirmation before deadline. Inspect the operation or Run ID.")
        time.sleep(.25)


def identity(session):
    return {"gatewayId": session["gatewayId"], "source": session["source"],
            "sensors": [{k: s[k] for k in ("kind", "sensorId", "parentId", "generation")}
                        for s in session["sensors"]]}


def isolated_world():
    status = request("/api/status", port=GATEWAY)
    require(status["host"] in ("localhost", "127.0.0.1") and status["port"] == CARLA
            and status["connected"] is True and status["ego"] is None and status["connected_at"] > 0
            and status["autopilot_enabled"] is False and status["ai_loop"]["enabled"] is False
            and status["safety"]["emergency_stop"] is False and status["operation_queue"]["pending_count"] == 0,
            "Expected an empty, idle local gateway attached to CARLA 27920")
    session = identity(request("/api/engine/session", port=GATEWAY))
    manual = request("/api/manual-driving/traffic-review", port=GATEWAY)
    engine = request(API + "/engine/status")
    require(session == identity(request("/engine-api/engine/session")) and session["source"]["worldId"]
            and session["source"]["egoId"] is None and manual["active"] is False
            and manual["worldId"] == session["source"]["worldId"]
            and engine["adapter"] == "carla-gateway" and engine["reason"] is None
            and engine["status"] == "idle" and engine["runRecord"] is None,
            "Isolated management and gateway must be idle and agree on source")
    return session, status["connected_at"]


def load_pad(report):
    raw = PAD.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SHA, "Unexpected test pad bytes")
    initial, _ = isolated_world()
    report["initial"] = initial
    route = API + "/scenarios/source-files"
    upload = report["upload"] = request(route + "?name=test-pad.xodr", raw)
    route += "/" + SHA
    require(upload["id"] == SHA and upload["bytes"] == len(raw)
            and request(route + "/original", binary=True) == raw, "Source changed in storage")
    op = report["loadRequestId"] = str(uuid4())
    route += "/load-opendrive"
    report["admission"] = request(route, {"requestId": op, "expectedGateway": initial})
    # Reading the operation is idempotent, including when a map reload temporarily
    # interrupts the gateway. Never send the activation request a second time.
    def read():
        try:
            row = request(f"{route}/{op}")
        except (OSError, RuntimeError) as exc:
            if isinstance(exc, RuntimeError) and not any(reason in str(exc) for reason in (
                    "gateway_execution_unreachable", "gateway_busy", "opendrive_invalid_gateway_receipt")):
                raise
            report.setdefault("readErrors", []).append(str(exc))
            return None
        require(row["requestId"] == op and row["sha256"] == SHA, "Load identity changed")
        return row

    receipt = report["load"] = wait(read, lambda r: r and r["status"] not in ("pending", "running"), 75)
    require(receipt["status"] == "succeeded" and receipt["world"]["opendriveSha256"] == SHA,
            f"Map did not load: {receipt}")
    current, connected = isolated_world()
    require(current["source"]["worldId"] == receipt["world"]["worldId"] != initial["source"]["worldId"]
            and current["gatewayId"] == initial["gatewayId"], "Gateway did not adopt the new world")
    return current, connected


def spawn(report, session, connected):
    world = session["source"]["worldId"]
    route = "/engine-api/spawn/if-empty/"
    command = {"expected_world_id": world, "expected_connected_at": connected, "blueprint_filter": MODEL}
    expected = {"worldId": world, "connectedAt": connected, "blueprint": MODEL}
    preview = report["check"] = request(route + "check?" + urlencode(command))
    require(preview["ok"] is True and preview["spawnPoints"] > 0 and {"camera", "collision"} <= preview["sensors"].keys()
            and all(preview[k] == v for k, v in expected.items()), "Empty-world preflight failed")
    op = report["operationId"] = expected["operationId"] = str(uuid4())
    row = request(route + "verified", {**command, "operation_id": op})
    if row["state"] == "pending":
        row = wait(lambda: request(route + "operations/" + op), lambda x: x["state"] != "pending", 15)
    report["receipt"] = row
    require(row["state"] == "committed" and row["ok"] is True and all(row[k] == v for k, v in expected.items())
            and row["ego"]["type"] == MODEL and row["ego"]["id"] == row["actorId"] > 0, "Unconfirmed Model 3")
    sensors = row["sensors"]
    require(sensors.keys() == preview["sensors"].keys()
            and all(sensors[k]["parentId"] == row["actorId"] and sensors[k]["type"] == v
                    for k, v in preview["sensors"].items()), "Vehicle sensor attachment mismatch")
    fresh = wait(lambda: request("/api/engine/session", port=GATEWAY), lambda s: s["connected"] is True, 15)
    source = {"egoId": row["actorId"], "cameraId": sensors["camera"]["id"], "worldId": world}
    require(fresh["gatewayId"] == session["gatewayId"] and fresh["source"] == source
            and identity(fresh) == identity(request("/engine-api/engine/session")), "Unexpected live source")
    return identity(fresh)


def setup(report):
    binding = report["binding"] = spawn(report, *load_pad(report))
    scenario = report["scenario"] = request(API + "/scenarios/capture-existing",
        {"name": "Isolated Model 3 stop", "expectedGateway": binding})
    algorithm = report["algorithm"] = request(API + "/algorithms", {
        "name": "Isolated 60 km/h stop", "type": "control", "protocol": "none",
        "params": {"runtime": "carla-emergency-stop/v1", "targetSpeedKmh": 60, "maxSteps": 240},
        "contract": {"input": {"vehicleState": {"type": "object"}}, "output": {"control": {"type": "object"}}}})
    project = report["project"] = request(API + "/projects", {"name": "Isolated Model 3 stop " + algorithm["id"]})
    rule = request(API + "/evaluation-rules")["evaluationRules"][0]
    return binding, {"projectId": project["id"], "scenarioVersionId": scenario["currentVersionId"],
        "algorithmVersionId": f"{algorithm['id']}@v{algorithm['version']}",
        "evaluationConfig": {"ruleId": rule["id"], "ruleVersion": rule["version"]}}


def replay_pages(run_id, record_id, snapshot):
    frames = []
    first = None
    while first is None or len(frames) < first["totalFrames"]:
        offset = len(frames)
        page = request(f"{API}/replays/{run_id}?fromFrame={offset}&toFrame={offset + 59}")
        if first is None:
            first = page
        require(page["recordId"] == record_id and page["simulationSnapshot"] == snapshot
                and page["recording"] == first["recording"] and not page["gaps"]
                and page["fromFrame"] == offset and 1 <= page["totalFrames"] == first["totalFrames"] <= 240
                and page["toFrame"] == min(offset + 60, page["totalFrames"]) - 1
                and len(page["frames"]) == page["toFrame"] - offset + 1, "Incomplete Run replay")
        frames.extend(page["frames"])
    return {"recording": first["recording"], "frames": frames}


def trial(report, binding, common, baseline=None):
    resources = []
    if baseline:
        target = baseline["readback"]["massKg"] + 20
        resource = report["resource"] = request(API + "/resources", {
            "name": "Synthetic +20 kg retest", "type": "vehicle", "config": {"model": "tesla-model3",
            "nativePhysics": {"schemaVersion": V2, "blueprintId": MODEL, "params": {"massKg": target},
                              "source": "Synthetic +20 kg over native mass readback. Not a calibrated load."}}})
        resources.append({k: resource[k] for k in ("id", "version", "type")})
    cfg = {"mode": "single-ai", "executionTarget": "carla-gateway", "resourceVersions": resources,
           "brakeTest": {"schemaVersion": "aw-hil.stop-test/1", "baselineRunId": baseline["runId"] if baseline else None}}
    task = report["task"] = request(API + "/test-tasks", {**common, "executionConfig": cfg,
        "name": "Model 3 60 km/h stop " + ("retest +20 kg" if baseline else "baseline")})
    route = f"{API}/test-tasks/{task['id']}"
    preflight = report["preflight"] = request(route + "/preflight")
    passed = {row["name"] for row in preflight["checks"] if row["passed"] is True}
    require({"simulation_snapshot", "scene_binding", "algorithm_binding", "algorithm_contract",
             "gateway_available", "gateway_connected", "gateway_identity",
             "gateway_clock", "gateway_run_lifecycle", "platform_execution_transport"} <= passed,
            f"Task not admitted: {preflight['checks']}")
    snapshot = preflight["binding"]["simulationSnapshot"]
    parts = snapshot["components"]
    mass = parts["vehicle"]["value"]["physics"]["massKg"]
    require(parts["map"]["value"]["openDriveSha256"] == SHA and parts["vehicle"]["value"]["typeId"] == MODEL
            and parts["task"]["value"]["executionConfig"] == cfg and snapshot["productionAccepted"] is False
            and mass > 0 and (not baseline or target == mass + 20), "Incorrect frozen task")
    record = request(API + "/engine/run", {"taskId": task["id"], "expectedGateway": binding,
                                         "expectedSimulationSnapshotHash": snapshot["sha256"]})
    report["recordId"] = record["id"]
    require(record["simulationSnapshot"] == snapshot, "Snapshot changed after preflight")
    base = f"{API}/engine/run/{record['id']}"
    ready = report["ready"] = request(base + "/initialize", {})
    require(ready["state"] == "READY", "Run not initialized")
    if baseline:
        init = ready["gatewayExecution"]["dynamicsReceipts"]["initialize"]
        require(init["state"] == "applied" and init["dynamicsSchemaVersion"] == V2
                and init["beforeParams"] == {"massKg": mass} and init["resourceId"] == resource["id"]
                and math.isclose(init["readbackParams"]["massKg"], target, rel_tol=1e-6), "No native load readback")
    report["admission"] = request(base + "/emergency-stop", {})

    def read():
        report["terminal"] = request(base)
        return report["terminal"]

    # STOPPED precedes archive publication and evaluation. Release only after
    # the loop owner has finished the complete stop transaction.
    end = wait(read, lambda r: r["brakeLoop"]["finishedAt"] is not None, 180)
    loop = end["brakeLoop"]
    require(end["state"] == "STOPPED" and not end.get("gatewayOutcomeUnknown"),
            f"Unconfirmed Run termination: {loop['lastError']}")
    run_id = report["runId"] = end["runId"]
    released = request(base + "/release", {})
    report["released"] = released["gatewayExecution"]["lease"] is None
    require(report["released"] and request(route)["runIds"] == [run_id], "Lease or task/Run link not confirmed")
    replay = report["replay"] = replay_pages(run_id, record["id"], snapshot)
    results = report["evaluations"] = request(f"{API}/evaluations?runId={run_id}")["evaluations"]
    require(loop["state"] == "stopped" and not loop["lastError"] and not end.get("repositoryError")
            and loop["completedSteps"] == len(replay["frames"]) and end["brakeProgress"]["phase"] == "stopped",
            f"Stop loop or publication failed: {loop['lastError'] or end.get('repositoryError')}")
    require(len(results) == 1 and results[0]["taskId"] == task["id"], "Expected one automatic evaluation")
    stop = results[0]["emergencyStop"]
    require(stop["status"] == "completed" and stop["runId"] == run_id and stop["productionAccepted"] is False
            and stop["frames"] == len(replay["frames"]) == len(stop["curve"])
            and abs(stop["triggerSpeedKmh"] - 60) <= .50001 and stop["brakeDistanceM"] > 0,
            f"Unconfirmed stop: {stop.get('reason')}")
    require(math.isclose(stop["readback"]["massKg"], target if baseline else mass, rel_tol=1e-6),
            "Evaluation mass differs from the native readback")
    if baseline:
        receipts = replay["recording"]["dynamicsReceipts"]
        restored = receipts["stop"]
        comparison = stop["comparison"]
        require(receipts["initialize"] == init and restored["state"] == "restored" and not restored["driftDetected"]
                and math.isclose(restored["readbackParams"]["massKg"], mass, rel_tol=1e-6), "Load was not restored")
        require(comparison["baselineRunId"] == baseline["runId"] != run_id and comparison["comparable"] is True
                and all(math.isclose(comparison["delta"][k], stop[k] - baseline[k], abs_tol=1e-9)
                        for k in ("brakeDistanceM", "brakeTimeS", "triggerSpeedKmh", "peakDecelMps2")),
                "Unconfirmed retest comparison")
    return stop


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    for name, port in (("management", MANAGEMENT), ("gateway", GATEWAY), ("carla", CARLA)):
        parser.add_argument(f"--{name}-port", type=int, choices=[port], required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {"verified": False, "productionAccepted": False, "setup": {}, "baseline": {}, "retest": {}}
    try:
        binding, common = setup(report["setup"])
        baseline = trial(report["baseline"], binding, common)
        retest = trial(report["retest"], binding, common, baseline)
        report["verified"] = True
        print(json.dumps(retest["comparison"], ensure_ascii=False))
    except BaseException as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        with (args.output / "evidence.json").open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)


if __name__ == "__main__":
    main()
