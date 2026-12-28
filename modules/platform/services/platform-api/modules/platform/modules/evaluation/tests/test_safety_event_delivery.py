"""Frozen event-channel rules. Protocol fixtures are not formal Run evidence."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))

from cluster_runtime.safety_observation import (validate_safety_event,
    validate_event_delivery_policy, validate_geometry_observation_v2, safety_plan_sha256)
from test_safety_geometry_v2 import sample
from test_exam_evaluation import row, measurement, vector
from modules.platform.modules.evaluation.api.exam import evaluate_exam


def policy(grace=2):
    return {"contractVersion":"aw-hil.safety-event-delivery/1", "graceFrames":grace,
        "beyondGrace":"fail-and-insufficient", "identicalDuplicates":"deduplicate",
        "conflictingDuplicates":"insufficient", "droppedEvents":"insufficient"}


def fixture(*, overlap=False):
    frozen,frames=sample(overlap=overlap)
    frozen["safetyObservation"]["eventDelivery"]=policy()
    for frame in frames:
        g=row(frame)["groundTruth"]["coverage"]["geometry"]
        g["safetyPlanSha256"]=safety_plan_sha256(frozen["safetyObservation"])
        g["frameReceipt"].update(expectedSources=["geometry:ego:other"],receivedCount=1)
    return frozen,frames


def event(frame, *, disposition="delivered", received=None, grace=2, conflict=False):
    stamp=frame["simTimeSec"];number=frame["frameId"]
    raw={"contractVersion":"aw-hil.safety-event/1", "frameId":number,"simTimeSec":stamp,
        "nativeTimestampSec":stamp,"sourceId":"carla-collision:47","sequence":1,
        "sequenceKind":"callback-receive-order","completeness":"observed",
        "actorId":"32","otherActorId":"35","impulse":vector(1.)}
    at=number if received is None else received
    delivery={"channelEventId":raw["sourceId"]+":1","ingressFrameId":number,
        "receivedAtFrameId":at,"delayFrames":max(0,at-number),"graceFrames":grace,
        "withinGrace":at-number<=grace,"payloadSha256":hashlib.sha256(json.dumps(raw,
            sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest(),
        "rawEvent":deepcopy(raw),"disposition":disposition}
    if conflict:
        changed=deepcopy(raw);changed["impulse"]["x"]+=1
        delivery["conflictingPayload"]={"source":"channel-conflict","event":changed}
    return {**raw,"channelDelivery":delivery}


def update_sequences(frames, start):
    for f in frames[start:]:
        truth=row(f)["groundTruth"]
        truth["coverage"]["collision"]["receipt"]["sources"][0]["sequenceThrough"]=1
        truth["coverage"]["geometry"]["sources"][0]["observation"]["callbackReceipt"]["sources"][0]["sequenceThrough"]=1


def delivered(frames, index, payload):
    truth=row(frames[index])["groundTruth"];truth["collisions"]=[payload]
    receipt=truth["coverage"]["collision"]["receipt"]
    receipt["receivedCount"]=receipt["sources"][0]["receivedCount"]=1
    source=truth["coverage"]["geometry"]["sources"][0];source["receivedCount"]=1
    obs=source["observation"];obs["events"]=[deepcopy(payload)]
    local=obs["callbackReceipt"];local["receivedCount"]=local["sources"][0]["receivedCount"]=1
    update_sequences(frames,index)


def anomaly(frames, index, payload, kind, reason):
    value={"kind":kind,"sourceId":payload["sourceId"],"eventFrameId":payload["frameId"],
        "receivedAtFrameId":payload["channelDelivery"]["receivedAtFrameId"],"sequence":payload["sequence"],
        "reason":reason,"event":payload}
    truth=row(frames[index])["groundTruth"]
    truth["coverage"]["collision"]["receipt"]["anomalies"].append(value)
    truth["coverage"]["geometry"]["sources"][0]["observation"]["callbackReceipt"]["anomalies"].append(deepcopy(value))
    update_sequences(frames,index)


def test_event_policy_exact_and_bounded():
    assert validate_event_delivery_policy(policy())==policy()
    for invalid in (0,61,True):
        with pytest.raises(ValueError):validate_event_delivery_policy(policy(invalid))
    invalid=policy();invalid["droppedEvents"]="fail"
    with pytest.raises(ValueError):validate_event_delivery_policy(invalid)


def test_collision_callbacks_are_outside_mandatory_frame_denominator():
    frozen,frames=fixture();truth=row(frames[0])["groundTruth"]
    assert validate_geometry_observation_v2(truth["coverage"]["geometry"],frozen["safetyObservation"],truth)["complete"]
    assert evaluate_exam(frozen,frames)["verdict"]=="passed"
    truth["coverage"]["geometry"]["frameReceipt"].update(expectedSources=["collision:ego","collision:other","geometry:ego:other"],receivedCount=3)
    assert evaluate_exam(frozen,frames)["verdict"]=="inconclusive"


def test_structural_archive_reader_keeps_geometry_when_callback_unavailable():
    frozen,frames=fixture();truth=row(frames[0])["groundTruth"];g=truth["coverage"]["geometry"]
    source=g["sources"][0]
    source.update(status="unavailable",completeness="missing",reason="callback-unavailable")
    assert validate_geometry_observation_v2(g,frozen["safetyObservation"],truth)["complete"]
    assert validate_geometry_observation_v2(g,None,truth)["complete"]
    result=evaluate_exam(frozen,frames)
    assert result["verdict"]=="inconclusive"


def test_identical_duplicate_preserves_verdict_and_collision_count():
    frozen,frames=fixture();delivered(frames,0,event(frames[0]))
    baseline=evaluate_exam(frozen,frames)
    duplicate=event(frames[0],disposition="duplicate",received=frames[1]["frameId"])
    anomaly(frames,1,duplicate,"duplicate","channel-identical-duplicate-deduplicated")
    result=evaluate_exam(frozen,frames)
    before=baseline["safetyObservation"]["vehicles"][0];after=result["safetyObservation"]["vehicles"][0]
    assert result["verdict"]==baseline["verdict"]=="failed"
    assert after["observedEventCount"]==before["observedEventCount"]==1
    assert after["reasons"]==before["reasons"]
    assert after["eventDiagnostics"]["identicalDuplicates"]==1
    assert after["eventPathClean"] is True


def test_conflicting_duplicate_copy_is_not_observed_contact():
    frozen,frames=fixture()
    payload=event(frames[0],disposition="conflicting-duplicate",received=frames[1]["frameId"],conflict=True)
    anomaly(frames,1,payload,"duplicate","frozen-observation-fault:conflicting-duplicate")
    result=evaluate_exam(frozen,frames);s=result["safetyObservation"]["vehicles"][0]
    assert result["verdict"]=="inconclusive" and s["observedEventCount"]==0
    assert s["eventDiagnostics"]["conflictingDuplicates"]==1
    assert measurement(result,"collision_count")["value"] is None


def test_duplicate_without_matching_accepted_original_cannot_prove_zero():
    frozen,frames=fixture()
    payload=event(frames[0],disposition="duplicate",received=frames[1]["frameId"])
    anomaly(frames,1,payload,"duplicate","channel-identical-duplicate-deduplicated")
    result=evaluate_exam(frozen,frames);s=result["safetyObservation"]["vehicles"][0]
    assert result["verdict"]=="inconclusive" and s["observedEventCount"]==0
    assert s["eventDiagnostics"]["conflictingDuplicates"]==1


def test_direct_payload_cannot_bypass_grace_or_promote_a_drop():
    frozen,frames=fixture()
    delivered(frames,0,event(frames[0],disposition="delivered",received=frames[-1]["frameId"]+2))
    result=evaluate_exam(frozen,frames);s=result["safetyObservation"]["vehicles"][0]
    assert result["verdict"]=="failed" and s["eventDiagnostics"]["graceExceeded"]==1
    assert s["eventPathClean"] is False
    frozen,frames=fixture();delivered(frames,0,event(frames[0],disposition="dropped"))
    result=evaluate_exam(frozen,frames);s=result["safetyObservation"]["vehicles"][0]
    assert result["verdict"]=="inconclusive" and s["observedEventCount"]==0
    assert s["eventPathClean"] is False


@pytest.mark.parametrize("lag,exceeded",[(1,False),(2,False),(3,True)])
def test_late_native_positive_respects_frozen_grace_and_still_fails(lag,exceeded):
    frozen,frames=fixture();payload=event(frames[0],disposition="late",received=frames[0]["frameId"]+lag)
    anomaly(frames,min(lag,2),payload,"late","native-collision-callback-grace-exceeded" if exceeded else "native-collision-callback-within-grace")
    result=evaluate_exam(frozen,frames);s=result["safetyObservation"]["vehicles"][0]
    assert result["verdict"]=="failed" and s["observedEventCount"]==1
    assert s["eventDiagnostics"]["graceExceeded"]==int(exceeded)
    assert s["eventPathClean"] is (not exceeded)
    assert ("event delivery grace exceeded" in s["reasons"]) is exceeded


@pytest.mark.parametrize("geometry_positive",[False,True])
def test_dropped_real_event_is_diagnostic_only_geometry_still_fails(geometry_positive):
    frozen,frames=fixture(overlap=geometry_positive)
    payload=event(frames[0],disposition="dropped",received=frames[1]["frameId"])
    anomaly(frames,1,payload,"missing","frozen-observation-fault:drop-native-callback")
    result=evaluate_exam(frozen,frames);s=result["safetyObservation"]["vehicles"][0]
    assert s["observedEventCount"]==0 and s["complete"] is False
    assert result["verdict"]==("failed" if geometry_positive else "inconclusive")
    assert measurement(result,"collision_count")["value"]==(3 if geometry_positive else None)


@pytest.mark.parametrize("tamper",[lambda c:c.update(payloadSha256="0"*64),
    lambda c:c["rawEvent"]["impulse"].update(x=9.),lambda c:c.update(withinGrace=False),
    lambda c:c.update(channelEventId="forged"),lambda c:c.update(disposition="conflicting-duplicate")])
def test_channel_native_payload_and_hash_cannot_be_forged(tamper):
    frozen,frames=fixture();payload=event(frames[0]);tamper(payload["channelDelivery"])
    with pytest.raises(ValueError):validate_safety_event(payload)


def test_no_policy_legacy_zero_and_old_diagnostic_semantics_still_readable():
    frozen,frames=sample();assert evaluate_exam(frozen,frames)["verdict"]=="passed"
    receipt=row(frames[1])["groundTruth"]["coverage"]["collision"]["receipt"]
    receipt["anomalies"]=[{"kind":"duplicate","sourceId":receipt["expectedSources"][0],
        "eventFrameId":frames[0]["frameId"],"receivedAtFrameId":frames[1]["frameId"],"sequence":1,
        "reason":"legacy-duplicate","event":None}]
    assert evaluate_exam(frozen,frames)["verdict"]=="inconclusive"
