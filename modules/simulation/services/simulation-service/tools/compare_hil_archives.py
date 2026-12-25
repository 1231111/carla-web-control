"""Offline paired archive comparison. No simulator, ECU or production verdict.

Replay the same previously measured native telemetry and decisions through
both journals. The earlier reports did not retain command IDs or the complete
Run manifest. Distinct test IDs identify reconstructed envelopes. No sensor
payloads, commands or records leave a fresh temporary directory.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile
from time import perf_counter_ns
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "modules/platform/services/platform-api"))
from app.carla_run_archive import CarlaRunArchive, WAL_MODE
from app.replay_store import JsonFileReplayStore
from app.sensor_rest_contract import SENSOR_REST_RUNTIME

SOURCE = ROOT / "docs/verification/hil-deadlines-2026-12-14.zip"
EXPECTED = "109a5bd4357482c4f74d50b4733db225155862873ee7a00674e850c7dcfc7ac0"


def fixture(run):
    frames = run["frames"]
    if len(frames) != 240 or run["passed"] is not True:
        raise ValueError("Expected an original 240-frame functional run")
    first = frames[0]["algorithmStep"]["observation"]
    sensors = frames[1]["algorithmStep"]["observation"]["sensorAlgorithm"]["inputSensors"]
    bindings = [{key: row[key] for key in ("kind", "sensorId", "parentId", "generation")} for row in sensors]
    def fixture_id(key):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"offline-comparison/{run['runId']}/{key}"))

    record = {"runId": fixture_id("run"), "id": fixture_id("record"),
              "scenarioName": "OFFLINE journal comparison", "executionBinding": {
                  "scene": {"versionId": fixture_id("scene")},
                  "algorithm": {"reference": run["algorithmVersionId"], "snapshotHash": None,
                                "snapshot": {"params": {"runtime": SENSOR_REST_RUNTIME,
                                                       "sensors": [row["kind"] for row in bindings]}}},
                  "gateway": {"source": run["gatewaySource"], "sensors": bindings,
                              "gatewayId": run["algorithmRequests"][0]["source"]["gatewayId"]}}}
    inputs = [{"commandId": fixture_id(frame["frame"]), "runId": record["runId"],
               "runRecordId": record["id"], "status": "succeeded",
               "result": {"frame": frame["frame"], "simulationTime": frame["native"]["simulationTime"],
                          "recordedFrame": frame["native"], "algorithmStep": frame["algorithmStep"]}}
              for frame in frames]
    return record, first, inputs


def elapsed(start):
    return round((perf_counter_ns() - start) / 1e6, 6)


def compare(run, mode):
    record, first, inputs = fixture(run)
    with tempfile.TemporaryDirectory(prefix="hil-archive-compare-") as tmp:
        store = JsonFileReplayStore(tmp)
        journal = CarlaRunArchive(store, record, first)
        start = perf_counter_ns()
        journal.bind_mode(mode)
        prepare = elapsed(start)
        samples = []
        drains = []
        try:
            for receipt in inputs:
                before = perf_counter_ns()
                journal.check_advance()
                journal.append(receipt)
                samples.append(elapsed(before))
                # This unpaced offline producer is much faster than CARLA.
                # Explicitly drain after eight records, outside append timing,
                # and include all these waits in the total time.
                if journal.wal is not None and len(samples) % 8 == 0:
                    before = perf_counter_ns()
                    journal.wal.drain()
                    drains.append(elapsed(before))
            before = perf_counter_ns()
            replay = journal.finish("offline comparison", "offline")
            journal.verify_sensor_loop_replay(replay)
            publish = elapsed(before)
            total = elapsed(start)
        finally:
            if journal.wal is not None:
                journal.wal.close()
        if (replay != store.load(record["runId"]) or len(replay["frames"]) != len(inputs)
                or any(row["commandId"] != item["commandId"] or
                       any(row[key] != item["result"][key] for key in ("recordedFrame", "algorithmStep"))
                       for row, item in zip(replay["frames"], inputs, strict=True))):
            raise ValueError("Offline published frames differ from input")
        ordered = sorted(samples)
        return {"mode": mode, "prepareMs": prepare, "appendMs": samples,
                "p95Ms": ordered[math.ceil(.95 * len(samples)) - 1],
                "p99Ms": ordered[math.ceil(.99 * len(samples)) - 1], "maxMs": ordered[-1],
                "drainMs": drains, "finishAndVerifyMs": publish, "totalMs": total,
                "wal": journal.wal.stats() if journal.wal is not None else None, "readbackVerified": True}


def main():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != EXPECTED:
        raise ValueError("Source report archive differs from recorded hash")
    report = {"scope": "offline archive I/O only, reconstructed envelopes, no engine or ECU",
              "sourceSha256": EXPECTED, "pairs": []}
    with zipfile.ZipFile(SOURCE) as source:
        for index in (1, 2, 3):
            run = json.loads(source.read(f"batch-{index}.json"))["runs"]["healthy"]
            order = ("strict", WAL_MODE) if index % 2 else (WAL_MODE, "strict")
            report["pairs"].append({"sourceRunId": run["runId"],
                                    "trials": [compare(run, mode) for mode in order]})
    print(json.dumps(report, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
