"""Archive v2 safety roster/geometry and determinism gates."""
from copy import deepcopy

import pytest

from cold_archive.exam_archive import ExamArchive
from cluster_runtime.safety_observation import safety_plan_sha256
from cluster_runtime.exam_contracts import canonical_hash
from test_exam_archive import frame, plan


def plan_v2():
    value = plan()
    value.update(contractVersion="aw-hil.exam-run/2")
    value["safetyObservation"] = {
        "contractVersion": "aw-hil.safety-plan/2",
        "roster": [{"participantId": "ego", "kind": "vehicle", "role": "ego",
                    "collisionSourceId": "collision:ego", "trafficLightSourceId": None,
                    "scriptTriggerIds": []}],
        "expectedSources": [{"sourceId": "collision:ego", "kind": "collision",
                             "participantId": "ego", "sourceClass": "carla-event-only"}],
        "geometry": {"source": "actor.bounding_box+snapshot.find",
                     "metric": "oriented-bounding-box-overlap", "inflationFactor": 1.0,
                     "overlapToleranceM": 1e-7, "expectedPairs": []}}
    value["determinism"] = {
        "contractVersion": "aw-hil.determinism/2", "seed": 42, "seedSource": "task-author",
        "python": {"method": "random.seed", "seed": 42},
        "numpy": {"method": "numpy.random.seed", "seed": 42},
        "trafficManager": {"status": "not-applicable",
                           "reason": "formal-exam-does-not-use-traffic-manager"}}
    return value


def frame_v2(frozen):
    value = frame({**frozen, "contractVersion": "aw-hil.exam-run/1"})
    truth = value["vehicles"][0]["groundTruth"]
    callback = {"contractVersion": "aw-hil.safety-observation-receipt/1",
        "runId": "run", "vehicleId": "ego", "frameId": 1, "simTimeSec": 0.,
        "expectedSources": ["collision:ego"], "sources": [{"sourceId": "collision:ego", "kind": "collision",
            "sensorId": 47, "sourceClass": "carla-event-only", "receivedCount": 0, "sequenceThrough": 0,
            "drainedThroughFrameId": None, "complete": False, "reason": "native-collision-frame-watermark-unavailable",
            "completionProof": None}], "receivedCount": 0, "missingSources": ["collision:ego"], "complete": False,
        "anomalies": [], "droppedCount": 0, "diagnosticOverflowCount": 0}
    truth["coverage"]["collision"] = {"complete": False, "sensorId": 47, "receipt": callback}
    truth["coverage"]["geometry"] = {
        "contractVersion": "aw-hil.safety-observation/2", "runId": "run",
        "vehicleId": "ego", "worldId": "10", "frameId": 1, "simTimeSec": 0.,
        "source": "carla-native-snapshot.find", "complete": True,
        "safetyPlanSha256": safety_plan_sha256(frozen["safetyObservation"]),
        "egoBox": {"schemaVersion": "aw-hil.native-obb/1", "actorId": "ego", "nativeActorId": 32,
            "worldId": "10", "frameId": 1, "simTimeSec": 0., "source": "carla-native-snapshot.find",
            "center": {"x": 0., "y": 0., "z": 0.}, "halfExtents": {"x": 1., "y": 1., "z": 1.},
            "axes": [{"x": 1., "y": 0., "z": 0.}, {"x": 0., "y": 1., "z": 0.}, {"x": 0., "y": 0., "z": 1.}]},
        "sources": [{"sourceId": "collision:ego", "kind": "collision", "participantId": "ego",
                     "sourceClass": "carla-event-only", "status": "observed", "frameId": 1,
                     "simTimeSec": 0., "receivedCount": 0, "reason": None,
                     "observation": {"sensorId": 47, "nativeActorId": 32,
                                     "callbackReceipt": deepcopy(callback), "events": []}}],
        "bboxPolicy": {key: value for key, value in frozen["safetyObservation"]["geometry"].items()
                       if key != "expectedPairs"},
        "expectedPairs": [], "overlaps": [], "missingSources": [],
        "trafficLights": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True},
        "scriptTriggers": {"expectedSources": [], "observations": [], "missingSources": [], "complete": True}}
    refresh_frame_receipt(truth["coverage"]["geometry"])
    return value


def refresh_frame_receipt(geometry):
    """Software fixture, explicit source observations rather than event count."""
    geometry["frameReceipt"] = {
        "contractVersion": "aw-hil.safety-frame-receipt/2",
        **{key: geometry[key] for key in ("runId", "vehicleId", "frameId", "simTimeSec")},
        "expectedSources": [row["sourceId"] for row in geometry["sources"]]
                           + [row["sourceId"] for row in geometry["expectedPairs"]],
        "receivedCount": sum(row["status"] == "observed" for row in geometry["sources"])
                         + len(geometry["overlaps"]),
        "missingSources": [row["sourceId"] for row in geometry["sources"] if row["status"] != "observed"]
                          + geometry["missingSources"],
        "complete": geometry["complete"]}


def test_v2_freeze_and_frame_require_geometry_contract(tmp_path):
    archive = ExamArchive(tmp_path)
    frozen = plan_v2()
    archive.freeze("run", frozen)
    archive.append_frame("run", frame_v2(frozen))
    assert archive.frames("run")[0]["vehicles"][0]["groundTruth"]["coverage"]["geometry"]["complete"] is True


def test_v2_frame_missing_or_tampered_geometry_is_rejected(tmp_path):
    archive = ExamArchive(tmp_path)
    frozen = plan_v2()
    archive.freeze("run", frozen)
    for mutation in ("missing", "wrong-frame", "incomplete", "roster", "plan-hash", "source",
                     "world", "native-actor", "aux", "receipt-missing", "receipt-count", "receipt-roster"):
        value = frame_v2(frozen)
        geometry = value["vehicles"][0]["groundTruth"]["coverage"]["geometry"]
        if mutation == "missing":
            del value["vehicles"][0]["groundTruth"]["coverage"]["geometry"]
        elif mutation == "wrong-frame":
            geometry["frameId"] = 2
        elif mutation in {"incomplete", "roster"}:
            if mutation == "incomplete":
                geometry["complete"] = False
                geometry["missingSources"] = ["geometry:ego:other"]
            else:
                geometry["expectedPairs"] = [{"sourceId": "geometry:ego:other",
                                              "egoActorId": "ego",
                                              "participantActorId": "other"}]
        elif mutation == "plan-hash":
            geometry["safetyPlanSha256"] = "0" * 64
        elif mutation == "source":
            geometry["sources"] = []
        elif mutation == "world":
            geometry["worldId"] = "11"
        elif mutation == "native-actor":
            geometry["sources"][0]["observation"]["nativeActorId"] = 99
        elif mutation == "receipt-missing":
            del geometry["frameReceipt"]
        elif mutation == "receipt-count":
            geometry["frameReceipt"]["receivedCount"] = 0
        elif mutation == "receipt-roster":
            geometry["frameReceipt"]["expectedSources"] = []
        else:
            geometry["trafficLights"]["expectedSources"] = [{"sourceId": "invented-light"}]
        with pytest.raises(ValueError):
            archive.append_frame("run", value)


def test_v2_raw_box_overlap_is_recomputed_and_cannot_be_relabelled(tmp_path):
    from cluster_runtime.safety_observation import obb_overlap_3d
    frozen = plan_v2()
    other_source = {"sourceId": "collision:other", "kind": "collision",
                    "participantId": "other", "sourceClass": "carla-event-only"}
    frozen["safetyObservation"]["expectedSources"].append(other_source)
    frozen["safetyObservation"]["roster"].append({"participantId": "other", "kind": "vehicle", "role": "traffic",
        "collisionSourceId": "collision:other", "trafficLightSourceId": None, "scriptTriggerIds": []})
    pair = {"sourceId": "geometry:ego:other", "egoActorId": "ego", "participantActorId": "other"}
    frozen["safetyObservation"]["geometry"]["expectedPairs"] = [pair]
    value = frame_v2(frozen); geometry = value["vehicles"][0]["groundTruth"]["coverage"]["geometry"]
    geometry["expectedPairs"] = [pair]
    source = deepcopy(geometry["sources"][0]); source.update(sourceId="collision:other", participantId="other")
    source["observation"].update(sensorId=48, nativeActorId=33)
    callback = source["observation"]["callbackReceipt"]
    callback.update(vehicleId="other", expectedSources=["collision:other"], missingSources=["collision:other"])
    callback["sources"][0].update(sourceId="collision:other", sensorId=48)
    geometry["sources"].append(source)
    other_box = deepcopy(geometry["egoBox"])
    other_box.update(actorId="other", nativeActorId=33)
    other_box["center"]["x"] = 1.
    overlap = obb_overlap_3d(geometry["egoBox"], other_box)
    geometry["overlaps"] = [{**pair, **{key: overlap[key] for key in ("overlap", "signedGapM", "penetrationDepthM", "separatingAxis")},
        "status": "overlap", "frameId": 1, "simTimeSec": 0., "egoBox": deepcopy(geometry["egoBox"]),
        "participantBox": other_box, "source": geometry["source"]}]
    refresh_frame_receipt(geometry)
    archive = ExamArchive(tmp_path); archive.freeze("run", frozen)
    archive.append_frame("run", value)
    for mutation in ("result", "box"):
        changed = deepcopy(value); observed = changed["vehicles"][0]["groundTruth"]["coverage"]["geometry"]["overlaps"][0]
        if mutation == "result":
            observed.update(overlap=False, status="separated")
        else:
            observed["participantBox"]["center"]["x"] = 10.
        with pytest.raises(ValueError, match="SAT"):
            archive.append_frame("run", changed)


def test_v2_valid_incomplete_observation_is_retained_as_missing_evidence(tmp_path):
    frozen = plan_v2()
    value = frame_v2(frozen)
    geometry = value["vehicles"][0]["groundTruth"]["coverage"]["geometry"]
    geometry["sources"][0].update(status="unavailable", receivedCount=0,
        reason="frozen-collision-sensor-unavailable", observation={})
    geometry["complete"] = False
    refresh_frame_receipt(geometry)
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    archive.append_frame("run", value)
    actual = ExamArchive(tmp_path).frames("run")[0]["vehicles"][0]["groundTruth"]["coverage"]["geometry"]
    assert actual == geometry
    assert actual["frameReceipt"]["missingSources"] == ["collision:ego"]
    assert actual["frameReceipt"]["receivedCount"] == 0 and actual["complete"] is False


def test_v2_npc_terminal_late_event_is_archived_against_exact_frozen_collision_source(tmp_path):
    frozen = plan_v2()
    frozen["safetyObservation"]["roster"].append({"participantId": "npc", "kind": "vehicle", "role": "traffic",
        "collisionSourceId": "collision:npc", "trafficLightSourceId": None, "scriptTriggerIds": []})
    frozen["safetyObservation"]["expectedSources"].append({"sourceId": "collision:npc", "kind": "collision",
        "participantId": "npc", "sourceClass": "carla-event-only"})
    event = {"contractVersion": "aw-hil.safety-event/1", "frameId": 7, "simTimeSec": .35,
        "nativeTimestampSec": .35, "sourceId": "collision:npc", "sequence": 1,
        "sequenceKind": "callback-receive-order", "completeness": "observed",
        "actorId": "33", "otherActorId": "32", "impulse": {"x": 1., "y": 0., "z": 0.}}
    terminal = {"contractVersion": "aw-hil.safety-observation-terminal/1", "runId": "run", "vehicleId": "npc",
        "sourceId": "collision:npc", "lastCollectedFrameId": 7, "sequenceThrough": 1,
        "droppedCount": 0, "diagnosticOverflowCount": 0, "complete": False,
        "reason": "native-collision-frame-watermark-unavailable", "pendingAnomalies": [{
            "kind": "late", "sourceId": "collision:npc", "eventFrameId": 7,
            "receivedAtFrameId": 7, "sequence": 1, "reason": "callback-after-frame-receipt", "event": event}]}
    value = {"runId": "run", "vehicleId": "npc", "reason": "terminal-safety-observation-diagnostics",
             "safetyObservationTerminal": terminal}
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    archive.incident("run", value)
    assert archive.incidents("run") == [value]
    for mutation in ("participant", "source", "run"):
        changed = deepcopy(value)
        if mutation == "participant": changed["vehicleId"] = "unknown"
        elif mutation == "source": changed["safetyObservationTerminal"]["sourceId"] = "collision:ego"
        else: changed["safetyObservationTerminal"]["runId"] = "other"
        with pytest.raises(ValueError):
            archive.incident("run", changed)
    archive.seal("run", {"runId": "run", "status": "failed", "reason": "terminal-event-after-frame-receipt"})
    reopened = ExamArchive(tmp_path)
    assert reopened.archive("run")["incidents"] == [value]
    assert reopened.archive_manifest("run")["archive"]["incidents"] == [value]


@pytest.mark.parametrize("status", ["failed", "blocked", "stopped"])
def test_v2_completed_seal_requires_determinism_evidence_and_failure_retains_partial_result(tmp_path, status):
    archive = ExamArchive(tmp_path)
    frozen = plan_v2()
    archive.freeze("run", frozen)
    archive.append_frame("run", frame_v2(frozen))
    with pytest.raises(ValueError, match="determinism"):
        archive.seal("run", {"runId": "run", "status": "completed"})
    result = {"runId": "run", "status": status,
              "reason": "candidate-rejected", "determinismEvidence": {"seed": 42, "python": {"applied": False}}}
    archive.seal("run", result)
    assert archive.archive("run")["result"] == result


def test_v2_completed_seal_preserves_exact_determinism_application_evidence(tmp_path):
    archive = ExamArchive(tmp_path)
    frozen = plan_v2()
    archive.freeze("run", frozen)
    archive.append_frame("run", frame_v2(frozen))
    evidence = determinism_receipt(frozen)
    result = {"runId": "run", "status": "completed", "determinismEvidence": deepcopy(evidence)}
    archive.seal("run", result)
    evidence["seed"] = 17
    reopened = ExamArchive(tmp_path).archive("run")
    assert reopened["result"]["determinismEvidence"] == result["determinismEvidence"]
    assert reopened["result"]["determinismEvidence"]["seed"] == 42
    manifest = archive.archive_manifest("run")
    assert manifest["archive"]["result"]["determinismEvidence"] == result["determinismEvidence"]


def determinism_receipt(frozen):
    """Explicit software receipt fixture; these strings are not native evidence."""
    return {"contractVersion": "aw-hil.determinism-evidence/2", "seed": 42,
        "requestedSha256": canonical_hash(frozen["determinism"]),
        "pythonVersion": "fixture-python", "numpyVersion": "fixture-numpy", "carlaVersion": "fixture-carla",
        "python": {"method": "random.seed", "seed": 42, "applied": True},
        "numpy": {"method": "numpy.random.seed", "seed": 42, "applied": True},
        "trafficManager": {"status": "not-applicable", "reason": "formal-exam-does-not-use-traffic-manager"},
        "clock": {"synchronousMode": True, "fixedDeltaSeconds": .05}}


@pytest.mark.parametrize("mutation", ["contract", "hash", "seed", "boolean-seed", "python-method", "python-seed",
    "python-applied", "numpy-method", "numpy-applied", "python-version", "numpy-version", "carla-version",
    "traffic-manager", "clock-mode", "clock-delta", "missing-field"])
def test_v2_completed_seal_rejects_mutated_or_unconfirmed_determinism_without_writing_seal(tmp_path, mutation):
    frozen = plan_v2()
    archive = ExamArchive(tmp_path)
    archive.freeze("run", frozen)
    archive.append_frame("run", frame_v2(frozen))
    evidence = determinism_receipt(frozen)
    if mutation == "contract": evidence["contractVersion"] = "aw-hil.determinism-evidence/1"
    elif mutation == "hash": evidence["requestedSha256"] = "0" * 64
    elif mutation == "seed": evidence["seed"] = 43
    elif mutation == "boolean-seed": evidence["seed"] = True
    elif mutation == "python-method": evidence["python"]["method"] = "unverified"
    elif mutation == "python-seed": evidence["python"]["seed"] = 43
    elif mutation == "python-applied": evidence["python"]["applied"] = False
    elif mutation == "numpy-method": evidence["numpy"]["method"] = "unverified"
    elif mutation == "numpy-applied": evidence["numpy"]["applied"] = 1
    elif mutation == "python-version": evidence["pythonVersion"] = ""
    elif mutation == "numpy-version": evidence["numpyVersion"] = None
    elif mutation == "carla-version": evidence["carlaVersion"] = "   "
    elif mutation == "traffic-manager": evidence["trafficManager"]["status"] = "applied"
    elif mutation == "clock-mode": evidence["clock"]["synchronousMode"] = False
    elif mutation == "clock-delta": evidence["clock"]["fixedDeltaSeconds"] = .1
    else: del evidence["requestedSha256"]
    with pytest.raises(ValueError, match="determinism"):
        archive.seal("run", {"runId": "run", "status": "completed", "determinismEvidence": evidence})
    assert not (tmp_path / "run" / "sealed.json").exists()
    valid = determinism_receipt(frozen)
    archive.seal("run", {"runId": "run", "status": "completed", "determinismEvidence": valid})
    assert ExamArchive(tmp_path).archive("run")["result"]["determinismEvidence"] == valid
