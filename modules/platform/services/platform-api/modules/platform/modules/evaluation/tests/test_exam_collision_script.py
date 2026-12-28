"""Software protocol fixtures through immutable archive readback and scene scoring."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parent
ROOT = next(parent for parent in HERE.parents if (parent / "cluster_runtime").is_dir())
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "modules/data_storage/services/archive-service"))
from cold_archive.exam_archive import ExamArchive
from test_exam_evaluation import fixture, row, vector
from modules.platform.modules.evaluation.api.exam import evaluate_exam


SOURCE = "carla-collision:47"


def sample():
    frozen, frames = fixture("control", 3, "response_rate", 1.)
    frozen["scenario"]["script"] = {"schemaVersion": "aw-hil.scene-script/1", "evaluations": [
        {"id": "collision-zero", "metric": "collision-count", "actorId": "ego",
         "comparison": "at-most", "threshold": 0., "required": True}]}
    for frame in frames:
        truth = row(frame)["groundTruth"]
        receipt = {"contractVersion": "aw-hil.safety-observation-receipt/1",
            **{k: truth[k] for k in ("runId", "vehicleId", "frameId", "simTimeSec")},
            "expectedSources": [SOURCE], "sources": [{"sourceId": SOURCE, "kind": "collision", "sensorId": 47,
                "sourceClass": "carla-event-only", "receivedCount": 0, "sequenceThrough": 0,
                "drainedThroughFrameId": None, "complete": False,
                "reason": "native-collision-frame-watermark-unavailable", "completionProof": None}],
            "receivedCount": 0, "missingSources": [SOURCE], "complete": False, "anomalies": [],
            "droppedCount": 0, "diagnosticOverflowCount": 0}
        truth["coverage"]["collision"]["receipt"] = receipt
        row(frame)["controlReadback"] = {"nativeFrameId": frame["frameId"]+1, **row(frame)["control"]}
        confirmed, stamp = frame["frameId"]+1, frame["simTimeSec"]+.05
        frame["authoringFrame"] = {"frame": confirmed, "simulationTime": stamp,
            "actors": [{"actorId": "ego", "nativeActorId": 32}], "sceneScript": {
                "schemaVersion": "aw-hil.scene-script-frame/2", "runId": frozen["runId"],
                "frameId": confirmed, "simTimeSec": stamp, "inputFrameId": frame["frameId"],
                "eventReceipts": [], "coverage": {}}}
    return frozen, frames


def collision(frame, sequence=1):
    return {"contractVersion": "aw-hil.safety-event/1", "frameId": frame["frameId"],
        "simTimeSec": frame["simTimeSec"], "nativeTimestampSec": frame["simTimeSec"],
        "sourceId": SOURCE, "sequence": sequence, "sequenceKind": "callback-receive-order",
        "completeness": "observed", "actorId": "32", "otherActorId": "35", "impulse": vector(1.)}


def anomaly(event, kind="late"):
    return {"kind": kind, "sourceId": SOURCE, "eventFrameId": event["frameId"],
        "receivedAtFrameId": event["frameId"], "sequence": event["sequence"],
        "reason": "callback-after-frame-receipt", "event": deepcopy(event)}


def roundtrip(tmp_path, frozen, frames, incidents=()):
    archive = ExamArchive(tmp_path)
    archive.freeze(frozen["runId"], frozen)
    for frame in frames:
        archive.append_frame(frozen["runId"], frame)
    for incident in incidents:
        archive.incident(frozen["runId"], incident)
    archive.seal(frozen["runId"], {"runId": frozen["runId"], "status": "completed", "cleanup": {"confirmed": True}})
    # Reopen the cold store, verify its seal/frame hashes, then evaluate exactly
    # those bytes. These remain protocol fixtures, never native Run evidence.
    readback = ExamArchive(tmp_path).archive(frozen["runId"])
    assert readback["timeline"] == frames
    return evaluate_exam(readback["frozen"], readback["timeline"], incidents=readback["incidents"])


@pytest.mark.parametrize("delivery", ["on-time", "late", "terminal", "native-float-late"])
def test_scene_collision_failure_uses_input_frame_and_survives_archive_seal_reopen(tmp_path, delivery):
    frozen, frames = sample()
    event = collision(frames[-1] if delivery == "terminal" else frames[0])
    incidents = []
    if delivery == "on-time":
        row(frames[0])["groundTruth"]["collisions"] = [event]
        receipt = row(frames[0])["groundTruth"]["coverage"]["collision"]["receipt"]
        receipt["receivedCount"] = receipt["sources"][0]["receivedCount"] = 1
    elif delivery in {"late", "native-float-late"}:
        if delivery == "native-float-late":
            event["nativeTimestampSec"] += 1e-7
            event["simTimeSec"] += 1e-7
        receipt = row(frames[1])["groundTruth"]["coverage"]["collision"]["receipt"]
        receipt["anomalies"] = [anomaly(event), anomaly({**event, "sequence": 2}, "duplicate")]
    else:
        terminal = {"contractVersion": "aw-hil.safety-observation-terminal/1", "runId": frozen["runId"],
            "vehicleId": "ego", "sourceId": SOURCE, "lastCollectedFrameId": frames[-1]["frameId"],
            "sequenceThrough": 2, "droppedCount": 0, "diagnosticOverflowCount": 0,
            "pendingAnomalies": [anomaly(event), anomaly({**event, "sequence": 2}, "duplicate")],
            "complete": False, "reason": "native-collision-frame-watermark-unavailable"}
        incidents = [{"runId": frozen["runId"], "vehicleId": "ego",
                      "reason": "terminal-safety-observation-diagnostics", "safetyObservationTerminal": terminal}]
    for index, frame in enumerate(frames):
        row(frame)["groundTruth"]["coverage"]["collision"]["receipt"]["sources"][0]["sequenceThrough"] = (
            0 if delivery == "terminal" or delivery in {"late", "native-float-late"} and index == 0
            else 2 if delivery in {"late", "native-float-late"} else 1)
    result = roundtrip(tmp_path, frozen, frames, incidents)
    assert result["algorithmVerdict"] == "passed"
    assert result["verdict"] == result["sceneVerdict"] == "failed"
    metric = result["scriptEvaluation"]["metrics"][0]
    assert metric["actual"] == 1 and metric["passed"] is False
    assert metric["observationComplete"] is False and metric["semantics"] == "observed-lower-bound"
    assert metric["sourceFrameRefs"][0]["frame"] == event["frameId"]
    assert metric["sourceEventRefs"][0]["simulationTime"] == next(f["simTimeSec"] for f in frames if f["frameId"] == event["frameId"])
    assert metric["sourceEventRefs"][0]["nativeTimestampSec"] == event["nativeTimestampSec"]
    assert all(not f["authoringFrame"]["sceneScript"]["eventReceipts"] for f in frames)


@pytest.mark.parametrize("mutation", ["zero", "below-limit", "fixture", "wrong-native-time", "wrong-native-actor"])
def test_unknown_or_non_native_collision_observations_never_make_scene_pass_or_falsely_fail(tmp_path, mutation):
    frozen, frames = sample()
    event = collision(frames[0])
    if mutation != "zero":
        row(frames[0])["groundTruth"]["collisions"] = [event]
        receipt = row(frames[0])["groundTruth"]["coverage"]["collision"]["receipt"]
        receipt["receivedCount"] = receipt["sources"][0]["receivedCount"] = 1
        for frame in frames:
            row(frame)["groundTruth"]["coverage"]["collision"]["receipt"]["sources"][0]["sequenceThrough"] = 1
    if mutation == "below-limit":frozen["scenario"]["script"]["evaluations"][0]["threshold"] = 2.
    elif mutation == "fixture":
        for frame in frames:row(frame)["groundTruth"]["coverage"]["collision"]["receipt"]["sources"][0]["sourceClass"] = "fixture"
    elif mutation == "wrong-native-time":event["nativeTimestampSec"] += .05
    elif mutation == "wrong-native-actor":event["actorId"] = "999"
    result = roundtrip(tmp_path, frozen, frames)
    if mutation == "below-limit":
        # A confirmed native collision is a safety failure even when the
        # frozen at-most threshold is greater than the observed count.
        assert result["verdict"] == "failed" and result["sceneVerdict"] == "failed"
        assert result["scriptEvaluation"]["metrics"][0]["actual"] == 1
    else:
        assert result["verdict"] == "inconclusive" and result["sceneVerdict"] != "passed"
        assert result["scriptEvaluation"]["metrics"][0]["actual"] is None


def test_terminal_collision_from_other_run_is_rejected_before_scene_arithmetic(tmp_path):
    frozen, frames = sample()
    terminal = {"contractVersion": "aw-hil.safety-observation-terminal/1", "runId": "other",
        "vehicleId": "ego", "sourceId": SOURCE, "lastCollectedFrameId": frames[-1]["frameId"],
        "sequenceThrough": 1, "droppedCount": 0, "diagnosticOverflowCount": 0,
        "pendingAnomalies": [anomaly(collision(frames[-1]))], "complete": False,
        "reason": "native-collision-frame-watermark-unavailable"}
    incident = {"runId": frozen["runId"], "vehicleId": "ego", "safetyObservationTerminal": terminal}
    archive = ExamArchive(tmp_path); archive.freeze(frozen["runId"], frozen)
    with pytest.raises(ValueError):archive.incident(frozen["runId"], incident)
    result = evaluate_exam(frozen, frames, incidents=[incident])
    assert result["verdict"] == "inconclusive" and result["gaps"][0]["code"] == "invalid-or-incomplete-evidence"
