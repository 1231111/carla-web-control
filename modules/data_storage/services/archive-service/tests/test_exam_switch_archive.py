"""Exact immutable transition ledger with actual archive/evaluation roundtrip."""
from copy import deepcopy
from pathlib import Path
import sys
import pytest

ROOT = next(p for p in Path(__file__).resolve().parents if (p/"cluster_runtime").is_dir())
sys.path.insert(0, str(ROOT/"modules/platform/services/platform-api"))
from cold_archive.exam_archive import ExamArchive
from cluster_runtime.exam_contracts import canonical_hash, output_header
from cluster_runtime.exam_transitions import object_identity
from cluster_runtime.input_catalog import fixed_check_frame
from modules.platform.modules.evaluation.api.exam import evaluate_exam


def fixture():
    selected = [{"inputId": key, "frequencyHz": 20., "required": True} for key in ("ego_state", "target_speed")]
    old = {"id": "old", "type": "control", "version": "1", "configurationHash": "a"*64, "selectedInputs": selected,
        "deadlineMs": 1000., "outputMode": "control"}
    new = {**deepcopy(old), "id": "new", "version": "2", "configurationHash": "b"*64}
    frozen = {"contractVersion": "aw-hil.exam-run/1", "runId": "switch-run", "frameCount": 4, "objects": [old],
        "evaluation": {"contractVersion": "aw-hil.exam-criteria/1", "thresholds": {"control": {
            "native_apply_delay_frames": {"operator": "<=", "value": 1, "unit": "frame"}}}},
        "scenario": {"actors": [{"id": "ego", "role": "ego"}], "route": [{"x": 0., "y": 0., "z": 0.}, {"x": 20., "y": 0., "z": 0.}]}}
    shadow = {"contractVersion": "aw-hil.exam-shadow/1", "runId": "switch-run", "vehicleId": "ego",
        "activeLeaseId": "active-lease", "candidateLeaseId": "candidate-lease", "active": object_identity(old),
        "candidate": object_identity(new), "policy": {"stableFrames": 2, "maxControlDelta": {"throttle": .1, "brake": .1, "steer": .1}}}
    frames = []
    event = None
    for index in range(4):
        frame_id, stamp = 100+index, 5.+index*.05
        request = fixed_check_frame("control", selected)
        request.update(runId="switch-run", vehicleId="ego", frameId=frame_id, simTimeSec=stamp)
        for observation in request["inputs"].values(): observation.update(frameId=frame_id, simTimeSec=stamp)
        control = {"throttle": 0., "brake": 1., "steer": 0.}
        active_output = {**output_header(request, "control"), "control": control}
        candidate_output = deepcopy(active_output)
        obj = old if index < 2 else new
        output = active_output if index < 2 else candidate_output
        truth = {"contractVersion": "aw-hil.ground-truth/1", "runId": "switch-run", "vehicleId": "ego", "frameId": frame_id,
            "simTimeSec": stamp, "ego": {"position": {"x": 0., "y": 0., "z": 0.}, "orientation": {"roll": 0., "pitch": 0., "yaw": 0.},
                "velocity": {"x": 0., "y": 0., "z": 0.}, "speedMps": 0.}, "objects": [], "trafficLights": [], "collisions": [],
            "coverage": {"ego": {"complete": True, "source": "carla-actor-snapshot"}}}
        exchange = {"algorithmId": obj["id"], "implementationVersion": obj["version"], "configurationHash": obj["configurationHash"],
            "input": request, "output": output, "latencyMs": 1., "status": "ok", "reason": ""}
        row = {"vehicleId": "ego", "groundTruth": truth, "exchanges": [exchange], "control": control,
            "controlReadback": {"nativeFrameId": frame_id+1, **control}, "events": []}
        frame = {"contractVersion": "aw-hil.exam-evidence-frame/1", "runId": "switch-run", "frameId": frame_id,
            "simTimeSec": stamp, "worldId": "5", "vehicles": [row]}
        if index <= 2:
            receipt = {"contractVersion": "aw-hil.exam-shadow/1", "shadowId": "shadow-1", "runId": "switch-run", "vehicleId": "ego",
                "frameId": frame_id, "simTimeSec": stamp, "shadowOnly": True, "status": ["warming", "stable", "prepared"][index],
                "stableFramesObserved": index+1, "requiredStableFrames": 2, "withinBounds": True,
                "inputHash": canonical_hash(request), "activeOutputHash": canonical_hash(active_output),
                "outputHash": canonical_hash(candidate_output), "shadowOutput": candidate_output, "receipts": [], "frozenSha256": canonical_hash(shadow)}
            if index >= 1: receipt.update(switchToken="token-fixture", atFrameId=102)
            row["shadowComparisons"] = [{"input": request, "activeOutput": active_output, "receipt": receipt}]
            if index == 2:
                event = {"contractVersion": "aw-hil.exam-controller-switch/1", "event": "controller-switch", "runId": "switch-run",
                    "vehicleId": "ego", "frameId": frame_id, "simTimeSec": stamp, "shadowId": "shadow-1", "frozenShadow": shadow,
                    "frozenShadowSha256": canonical_hash(shadow), "stableFramesObserved": 3, "inputHash": receipt["inputHash"],
                    "activeOutputHash": receipt["activeOutputHash"], "outputHash": receipt["outputHash"], "productionAccepted": False}
        frames.append(frame)
    return frozen, frames, event


def test_switch_event_roundtrip_preserves_original_frozen_and_scores_versions_separately(tmp_path):
    frozen, frames, event = fixture()
    archive = ExamArchive(tmp_path); archive.freeze("switch-run", frozen)
    for frame in frames[:2]: archive.append_frame("switch-run", frame)
    receipt = archive.event("switch-run", event)
    assert receipt["sha256"]
    assert archive.event("switch-run", deepcopy(event)) == receipt
    for frame in frames[2:]: archive.append_frame("switch-run", frame)
    archive.seal("switch-run", {"runId": "switch-run", "status": "completed"})
    result = archive.archive("switch-run")
    assert result["frozen"] == frozen and result["events"] == [event]
    evaluated = evaluate_exam(result["frozen"], result["timeline"], events=result["events"])
    assert evaluated["verdict"] == "passed"
    assert [(v["algorithmId"], v["expectedFrames"]) for v in evaluated["types"]["control"]] == [("old", 2), ("new", 2)]
    assert evaluate_exam(frozen, frames)["verdict"] == "inconclusive"
    changed = deepcopy(event); changed["outputHash"] = "f"*64
    (tmp_path/"switch-run/events/shadow-1.json").write_text(__import__("json").dumps(changed), encoding="utf8")
    with pytest.raises(ValueError, match="controller events differ"): archive.archive("switch-run")


@pytest.mark.parametrize("mutate", [
    lambda e: e.update(runId="other"), lambda e: e.update(frameId=103),
    lambda e: e.update(frozenShadowSha256="f"*64),
    lambda e: e["frozenShadow"]["candidate"].update(configurationHash="f"*64),
    lambda e: e["frozenShadow"]["active"].update(algorithmId="unbound"),
])
def test_invalid_immutable_switch_event_rejected(tmp_path, mutate):
    frozen, frames, event = fixture()
    archive = ExamArchive(tmp_path); archive.freeze("switch-run", frozen)
    for frame in frames[:2]: archive.append_frame("switch-run", frame)
    mutate(event)
    with pytest.raises(ValueError): archive.event("switch-run", event)


@pytest.mark.parametrize("mutate", [
    lambda f: f["vehicles"][0].pop("shadowComparisons"),
    lambda f: f["vehicles"][0]["shadowComparisons"][0]["receipt"].update(status="stable"),
    lambda f: f["vehicles"][0]["shadowComparisons"][0]["receipt"].update(outputHash="f"*64),
    lambda f: f["vehicles"][0]["exchanges"][0].update(algorithmId="old"),
])
def test_switch_actual_effect_frame_must_match_prepared_output(tmp_path, mutate):
    frozen, frames, event = fixture()
    archive = ExamArchive(tmp_path); archive.freeze("switch-run", frozen)
    for frame in frames[:2]: archive.append_frame("switch-run", frame)
    archive.event("switch-run", event)
    mutate(frames[2])
    with pytest.raises(ValueError): archive.append_frame("switch-run", frames[2])


def test_without_continuous_shadow_warmup_no_switch_and_sealed_ledger_tamper_detected(tmp_path):
    frozen, frames, event = fixture()
    bad = deepcopy(frames); bad[0]["vehicles"][0].pop("shadowComparisons")
    archive = ExamArchive(tmp_path); archive.freeze("switch-run", frozen)
    for frame in bad[:2]: archive.append_frame("switch-run", frame)
    with pytest.raises(ValueError): archive.event("switch-run", event)


def test_event_conflicts_and_pending_handoff_never_scores_as_effect(tmp_path):
    frozen, frames, event = fixture()
    archive = ExamArchive(tmp_path); archive.freeze("switch-run", frozen)
    for frame in frames[:2]: archive.append_frame("switch-run", frame)
    archive.event("switch-run", event)
    conflicting = deepcopy(event); conflicting["outputHash"] = "f"*64
    with pytest.raises(FileExistsError): archive.event("switch-run", conflicting)
    # A durable prepared event is not an applied frame after a runtime failure.
    archive.seal("switch-run", {"runId": "switch-run", "status": "failed"})
    result = archive.archive("switch-run")
    assert evaluate_exam(frozen, result["timeline"], events=result["events"])["verdict"] == "inconclusive"
