"""Causal checkpoint fixtures; not native Run acceptance evidence."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_safety_event_delivery import fixture, event, delivered, anomaly
from test_exam_evaluation import row
from cluster_runtime.safety_observation import (SafetyVerdictTrace, validate_safety_verdict_checkpoint,
    validate_safety_event, event_delivery_anomaly_status)
from modules.platform.modules.evaluation.api.exam import evaluate_exam


def sample(*, overlap=False):
    frozen,frames=fixture(overlap=overlap)
    for frame in frames:
        truth=row(frame)["groundTruth"];rec=truth["coverage"]["collision"]["receipt"]
        rec["expectedSources"]=["collision:ego","collision:other"]
        rec["missingSources"]=["collision:ego","collision:other"]
        for src,logical in zip(rec["sources"],("ego","other")):src["sourceId"]="collision:"+logical
        for src in truth["coverage"]["geometry"]["sources"]:
            local=src["observation"]["callbackReceipt"];sid=src["sourceId"]
            local["expectedSources"]=local["missingSources"]=[sid]
            local["sources"][0]["sourceId"]=sid
    return frozen,frames


def static_event(frame,**kw):
    payload=event(frame,**kw);payload["sourceId"]="collision:ego";payload["otherActorId"]="0"
    channel=payload["channelDelivery"];raw={k:v for k,v in payload.items()if k!="channelDelivery"}
    channel.update(channelEventId="collision:ego:1",rawEvent=deepcopy(raw),
        payloadSha256=hashlib.sha256(json.dumps(raw,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest())
    return payload


def checkpoints(frozen,frames):
    trace=SafetyVerdictTrace(frozen)
    for frame in frames:frame["safetyVerdictCheckpoint"]=trace.observe(frame)
    return [frame["safetyVerdictCheckpoint"] for frame in frames]


def test_no_collision_checkpoint_is_provisional_and_never_passed():
    frozen,frames=sample();records=checkpoints(frozen,frames)
    assert all(c["final"]is False for c in records)
    assert all(c["vehicles"][0]["collisionVerdict"]=="no-collision-observed" for c in records)
    assert all(c["vehicles"][0]["evidenceStatus"]=="provisional-complete" for c in records)
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="passed" and result["safetyVerdictTrace"]["verified"]
    assert not result["safetyVerdictTrace"]["transitionRefs"]


@pytest.mark.parametrize("lag",[1,2])
def test_actual_late_delivery_flips_only_its_checkpoint_and_records_exact_window(lag):
    frozen,frames=sample();payload=static_event(frames[0],disposition="late",received=frames[lag]["frameId"])
    anomaly(frames,lag,payload,"late","native-collision-callback-within-grace")
    trace=SafetyVerdictTrace(frozen);before=trace.observe(frames[0]);saved=deepcopy(before)
    records=[before]+[trace.observe(frame)for frame in frames[1:]]
    assert before==saved and before["vehicles"][0]["collisionVerdict"]=="no-collision-observed"
    assert records[lag]["vehicles"][0]["collisionVerdict"]=="failed"
    assert sum(c["vehicles"][0]["transition"]is not None for c in records)==1
    ref=records[lag]["vehicles"][0]["eventRefs"][0]
    assert ref["windowStartFrameId"]==frames[0]["frameId"]
    assert ref["graceThroughFrameId"]==frames[0]["frameId"]+2
    assert ref["receivedAtFrameId"]==frames[lag]["frameId"]
    assert ref["receivedAtSimTimeSec"]==frames[lag]["simTimeSec"]
    assert ref["windowStartSimTimeSec"]==frames[0]["simTimeSec"]
    assert ref["graceThroughSimTimeSec"]==frames[0]["simTimeSec"]+.1
    for f,c in zip(frames,records):f["safetyVerdictCheckpoint"]=c
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="failed" and result["safetyVerdictTrace"]["verified"]
    assert result["safetyVerdictTrace"]["transitionRefs"][0]["frameId"]==frames[lag]["frameId"]


def test_drop_keeps_checkpoint_provisional_no_positive_and_insufficient():
    frozen,frames=sample();payload=static_event(frames[0],disposition="dropped",received=frames[1]["frameId"])
    anomaly(frames,1,payload,"missing","frozen-observation-fault:drop-native-callback")
    records=checkpoints(frozen,frames);last=records[-1]["vehicles"][0]
    assert last["collisionVerdict"]=="no-collision-observed" and last["observedEventCount"]==0
    assert last["evidenceStatus"]=="insufficient" and last["transition"]is None
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive" and result["safetyVerdictTrace"]["verified"]


def test_pending_payload_is_diagnostic_only_and_cannot_be_final_positive():
    frozen,frames=sample();payload=static_event(frames[0],disposition="pending",received=frames[1]["frameId"])
    validate_safety_event(payload)
    anomaly(frames,1,payload,"late","event-delivery-pending-without-collected-frame")
    records=checkpoints(frozen,frames);last=records[-1]["vehicles"][0]
    assert last["collisionVerdict"]=="no-collision-observed" and last["evidenceStatus"]=="pending"
    result=evaluate_exam(frozen,frames);s=result["safetyObservation"]["vehicles"][0]
    assert result["verdict"]=="inconclusive" and s["observedEventCount"]==0
    assert s["eventDiagnostics"]["pending"]==1


def test_terminal_pending_cannot_masquerade_as_delivered_collision():
    frozen,frames=sample();last=frames[-1];payload=static_event(frames[0],disposition="pending",received=last["frameId"])
    terminal={"contractVersion":"aw-hil.safety-observation-terminal/1","runId":frozen["runId"],"vehicleId":"ego",
        "sourceId":"collision:ego","lastCollectedFrameId":last["frameId"],"sequenceThrough":1,"droppedCount":0,
        "diagnosticOverflowCount":0,"complete":False,"reason":"native-collision-frame-watermark-unavailable",
        "pendingAnomalies":[{"kind":"late","sourceId":"collision:ego","eventFrameId":payload["frameId"],
            "receivedAtFrameId":last["frameId"],"sequence":1,"reason":"event-delivery-pending-without-collected-frame","event":payload}]}
    result=evaluate_exam(frozen,frames,incidents=[{"runId":frozen["runId"],"vehicleId":"ego","safetyObservationTerminal":terminal}])
    assert result["verdict"]=="inconclusive"
    assert result["safetyObservation"]["vehicles"][0]["observedEventCount"]==0


def test_cumulative_geometry_failure_does_not_reset_and_transitions_once():
    frozen,frames=sample(overlap=True);records=checkpoints(frozen,frames)
    assert [c["vehicles"][0]["geometryContactCount"]for c in records]==[1,2,3]
    assert [c["vehicles"][0]["transition"]is not None for c in records]==[True,False,False]
    assert all(c["vehicles"][0]["collisionVerdict"]=="failed" for c in records)


def test_late_event_self_consistent_metadata_cannot_forge_native_clock():
    frozen,frames=sample();original=deepcopy(frames[0]);original["simTimeSec"]+=.01
    payload=static_event(original,disposition="late",received=frames[1]["frameId"])
    anomaly(frames,1,payload,"late","native-collision-callback-within-grace")
    records=checkpoints(frozen,frames);late=records[1]["vehicles"][0]
    assert late["observedEventCount"]==0 and late["transition"]is None
    assert late["collisionVerdict"]=="no-collision-observed" and late["evidenceStatus"]=="insufficient"
    assert "invalid native event delivery"in late["evidenceReasons"]


@pytest.mark.parametrize("tamper",[lambda c:c.update(final=True),lambda c:c.update(runId="other"),
    lambda c:c["vehicles"][0].update(collisionVerdict="passed"),lambda c:c["vehicles"][0].update(observedEventCount=True)])
def test_checkpoint_shape_rejects_finality_identity_and_optimistic_pass(tamper):
    frozen,frames=sample();c=SafetyVerdictTrace(frozen).observe(frames[0]);tamper(c)
    with pytest.raises(ValueError):validate_safety_verdict_checkpoint(c,frames[0])


def test_platform_recomputes_cumulative_trace_and_rejects_tampered_or_partial_trace():
    frozen,frames=sample();checkpoints(frozen,frames)
    frames[1]["safetyVerdictCheckpoint"]["vehicles"][0]["observedEventCount"]=3
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive" and result["safetyVerdictTrace"]["verified"]is False
    assert any(g["code"]=="safety-checkpoint-invalid" for g in result["gaps"])
    frames[1].pop("safetyVerdictCheckpoint")
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive" and result["safetyVerdictTrace"]["verified"]is False


def test_old_archive_without_checkpoint_or_pending_keeps_result_shape():
    frozen,frames=sample();result=evaluate_exam(frozen,frames)
    assert "safetyVerdictTrace"not in result
    assert "pending"not in result["safetyObservation"]["vehicles"][0]["eventDiagnostics"]
