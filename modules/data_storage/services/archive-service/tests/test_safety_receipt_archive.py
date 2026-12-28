"""Strict safety receipt archival using explicit software fixtures only."""
from copy import deepcopy
import pytest

from cold_archive.exam_archive import ExamArchive
from test_exam_archive import frame, plan


def receipt_for(truth):
    return {"contractVersion": "aw-hil.safety-observation-receipt/1",
        **{k: truth[k] for k in ("runId", "vehicleId", "frameId", "simTimeSec")},
        "expectedSources": ["carla-collision:47"], "sources": [{"sourceId": "carla-collision:47", "kind": "collision",
            "sensorId": 47, "sourceClass": "carla-event-only", "receivedCount": 0, "sequenceThrough": 0,
            "drainedThroughFrameId": None, "complete": False,
            "reason": "native-collision-frame-watermark-unavailable", "completionProof": None}],
        "receivedCount": 0, "missingSources": ["carla-collision:47"], "complete": False, "anomalies": [],
        "droppedCount": 0, "diagnosticOverflowCount": 0}


def test_archive_keeps_incomplete_collision_receipt_exactly_and_rejects_native_completion(tmp_path):
    archive = ExamArchive(tmp_path); frozen = plan(); archive.freeze("run", frozen)
    value = frame(frozen); truth = value["vehicles"][0]["groundTruth"]
    truth["coverage"]["collision"] = {"complete": False, "receipt": receipt_for(truth)}
    original = deepcopy(value)
    archive.append_frame("run", value)
    assert archive.frames("run") == [original]
    for mutate in (lambda r: r.update(receivedCount=1), lambda r: r.update(runId="other"),
                   lambda r: r.update(complete=True), lambda r: r["sources"][0].update(complete=True, drainedThroughFrameId=1)):
        changed = deepcopy(value); mutate(changed["vehicles"][0]["groundTruth"]["coverage"]["collision"]["receipt"])
        with pytest.raises(ValueError): archive.append_frame("run", changed)
    assert archive.frames("run") == [original]


def test_terminal_safety_diagnostics_bound_to_same_frozen_vehicle_and_run(tmp_path):
    archive = ExamArchive(tmp_path); archive.freeze("run", plan())
    terminal = {"contractVersion": "aw-hil.safety-observation-terminal/1", "runId": "run", "vehicleId": "ego",
        "sourceId": "carla-collision:47", "lastCollectedFrameId": 1, "sequenceThrough": 0,
        "droppedCount": 0, "diagnosticOverflowCount": 0, "pendingAnomalies": [], "complete": False,
        "reason": "native-collision-frame-watermark-unavailable"}
    value = {"runId": "run", "vehicleId": "ego", "reason": "terminal-safety-observation-diagnostics", "safetyObservationTerminal": terminal}
    archive.incident("run", value)
    assert archive.incidents("run") == [value]
    changed = deepcopy(value); changed["safetyObservationTerminal"]["runId"] = "other"
    with pytest.raises(ValueError): archive.incident("run", changed)
    changed = deepcopy(value); changed["vehicleId"] = "unknown"
    with pytest.raises(ValueError): archive.incident("run", changed)
