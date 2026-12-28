"""Actual callback-channel policy fixtures; not native CARLA Run evidence."""
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace as NS

import pytest

from application.runtime.collision_evidence import CollisionFrameObservations
from cluster_runtime.safety_observation import (validate_safety_receipt, validate_safety_terminal,
    event_delivery_anomaly_status, event_path_clean)


POLICY = {"contractVersion":"aw-hil.safety-event-delivery/1","graceFrames":2,
    "beyondGrace":"fail-and-insufficient","identicalDuplicates":"deduplicate",
    "conflictingDuplicates":"insufficient","droppedEvents":"insufficient"}


def event(frame=10):
    return NS(frame=frame,timestamp=frame*.05,other_actor=NS(id=12),normal_impulse=NS(x=2.,y=1.,z=0.))


def channel(*,fault=None,delay_frames=1,conflicting=False,occurrence="first"):
    value=CollisionFrameObservations("run","ego",1,47,expected_source_id="collision:ego")
    value.configure_delivery(POLICY)
    if fault:value.configure_fault(fault,delay_frames=delay_frames,conflicting=conflicting,occurrence=occurrence)
    return value


def validate_channel_event(value):
    delivery=value["channelDelivery"]
    raw={key:item for key,item in value.items() if key!="channelDelivery"}
    assert delivery["rawEvent"]==raw
    encoded=json.dumps(raw,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf8")
    assert delivery["payloadSha256"]==hashlib.sha256(encoded).hexdigest()
    assert delivery["channelEventId"]==raw["sourceId"]+":"+str(raw["sequence"])
    assert delivery["delayFrames"]==max(0,delivery["receivedAtFrameId"]-raw["frameId"])
    assert delivery["withinGrace"] is (delivery["delayFrames"]<=POLICY["graceFrames"])


def test_delivered_callback_preserves_native_payload_and_channel_identity():
    capture=channel();capture.observe(event())
    observed,receipt=capture.frame(10,.5)
    assert len(observed)==1
    actual=observed[0];validate_channel_event(actual)
    assert actual["channelDelivery"]["disposition"]=="delivered"
    assert actual["channelDelivery"]["rawEvent"]["impulse"]=={"x":2.,"y":-1.,"z":0.}
    assert actual["nativeTimestampSec"]==.5
    validate_safety_receipt(receipt,receipt,observed)


@pytest.mark.parametrize("delay_frames,within",[(1,True),(2,True),(3,False),(60,False)])
def test_late_release_uses_frozen_frame_window_and_never_rewrites_prior_receipt(delay_frames,within):
    capture=channel(fault="late",delay_frames=delay_frames);capture.observe(event())
    observed,first=capture.frame(10,.5);before=deepcopy(first)
    assert observed==[] and first["anomalies"]==[]
    for frame in range(11,10+delay_frames):
        rows,middle=capture.frame(frame,frame*.05)
        assert rows==[] and middle["anomalies"]==[]
    rows,final=capture.frame(10+delay_frames,(10+delay_frames)*.05)
    anomaly,=final["anomalies"]
    assert rows==[] and anomaly["kind"]=="late" and anomaly["eventFrameId"]==10
    validate_channel_event(anomaly["event"])
    assert anomaly["event"]["channelDelivery"]["withinGrace"] is within
    assert anomaly["receivedAtFrameId"]==10+delay_frames
    assert event_delivery_anomaly_status(anomaly,POLICY)==("late-within-grace" if within else "late-beyond-grace")
    assert anomaly["reason"]==("native-collision-callback-within-grace" if within else "native-collision-callback-grace-exceeded")
    assert first==before
    validate_safety_receipt(final,final,rows)
    assert event_path_clean(final,final,rows,policy=POLICY) is within


def test_drop_is_counted_and_only_diagnostic_original_raw_event_survives():
    capture=channel(fault="drop");capture.observe(event())
    rows,receipt=capture.frame(10,.5)
    anomaly,=receipt["anomalies"]
    assert rows==[] and receipt["droppedCount"]==1 and anomaly["kind"]=="missing"
    assert anomaly["event"]["channelDelivery"]["disposition"]=="dropped"
    validate_channel_event(anomaly["event"])
    validate_safety_receipt(receipt,receipt,rows)


def test_identical_duplicate_reuses_original_identity_and_does_not_add_second_event():
    capture=channel(fault="duplicate");capture.observe(event())
    rows,receipt=capture.frame(10,.5)
    anomaly,=receipt["anomalies"]
    assert len(rows)==1 and anomaly["kind"]=="duplicate"
    assert anomaly["reason"]=="channel-identical-duplicate-deduplicated"
    assert anomaly["sequence"]==rows[0]["sequence"]==1
    assert anomaly["event"]["channelDelivery"]["rawEvent"]==rows[0]["channelDelivery"]["rawEvent"]
    assert receipt["droppedCount"]==0
    assert event_path_clean(receipt,receipt,rows,policy=POLICY) is True
    validate_channel_event(anomaly["event"])
    validate_safety_receipt(receipt,receipt,rows)


def test_conflicting_duplicate_is_a_labelled_channel_copy_never_native_replacement():
    capture=channel(fault="duplicate",conflicting=True);capture.observe(event())
    rows,receipt=capture.frame(10,.5)
    anomaly,=receipt["anomalies"]
    assert len(rows)==1 and anomaly["kind"]=="duplicate"
    assert anomaly["reason"]=="frozen-observation-fault:conflicting-duplicate"
    original=rows[0]["channelDelivery"]["rawEvent"]
    evidence=anomaly["event"]["channelDelivery"]
    assert evidence["channelEventId"]==rows[0]["channelDelivery"]["channelEventId"]
    assert evidence["rawEvent"]==original
    assert evidence["conflictingPayload"]["source"]=="channel-conflict"
    changed=evidence["conflictingPayload"]["event"]
    assert changed["sequence"]==original["sequence"] and changed["sourceId"]==original["sourceId"]
    assert changed["impulse"]["x"]!=original["impulse"]["x"]
    assert rows[0]["impulse"]["x"]==2.
    assert event_path_clean(receipt,receipt,rows,policy=POLICY) is False
    validate_channel_event(anomaly["event"])
    validate_safety_receipt(receipt,receipt,rows)


def test_conflicting_copy_always_differs_for_large_finite_native_impulse():
    capture=channel(fault="duplicate",conflicting=True)
    native=event();native.normal_impulse.x=1e100
    capture.observe(native)
    rows,receipt=capture.frame(10,.5)
    anomaly,=receipt["anomalies"]
    conflict=anomaly["event"]["channelDelivery"]["conflictingPayload"]["event"]
    assert rows[0]["impulse"]["x"]==1e100 and conflict["impulse"]["x"]==-1e100
    validate_safety_receipt(receipt,receipt,rows)


def test_naturally_repeated_native_callback_deduplicates_same_payload_before_evaluation():
    capture=channel();native=event();capture.observe(native);capture.observe(native)
    rows,receipt=capture.frame(10,.5)
    assert len(rows)==1 and receipt["sources"][0]["sequenceThrough"]==2
    duplicate,=receipt["anomalies"]
    assert duplicate["sequence"]==rows[0]["sequence"]==1
    assert duplicate["reason"]=="channel-identical-duplicate-deduplicated"
    validate_safety_receipt(receipt,receipt,rows)


def test_pending_delayed_native_event_survives_terminal_receipt():
    capture=channel(fault="late",delay_frames=60);capture.observe(event());capture.frame(10,.5)
    terminal=capture.summary()
    anomaly,=terminal["pendingAnomalies"]
    assert anomaly["event"]["channelDelivery"]["rawEvent"]["frameId"]==10
    assert anomaly["event"]["channelDelivery"]["disposition"]=="pending"
    assert anomaly["reason"]=="event-delivery-pending-without-collected-frame"
    assert event_delivery_anomaly_status(anomaly,POLICY)=="pending"
    validate_safety_terminal(terminal,"run","ego")


@pytest.mark.parametrize("after_receipt",[False,True])
def test_terminal_summary_cannot_promote_uncollected_native_callback_to_delivered_event(after_receipt):
    capture=channel()
    if after_receipt:capture.frame(10,.5)
    capture.observe(event())
    summary=capture.summary()
    anomaly,=summary["pendingAnomalies"]
    assert anomaly["event"]["channelDelivery"]["disposition"]=="pending"
    assert event_delivery_anomaly_status(anomaly,POLICY)=="pending"
    assert summary["complete"] is False
    validate_channel_event(anomaly["event"])
    validate_safety_terminal(summary,"run","ego")


@pytest.mark.parametrize("change",[
    lambda p:p.update(graceFrames=0),lambda p:p.update(graceFrames=61),
    lambda p:p.update(graceFrames=True),lambda p:p.update(beyondGrace="ignore"),
    lambda p:p.update(extra=True)])
def test_invalid_delivery_policy_is_rejected(change):
    policy=deepcopy(POLICY);change(policy)
    capture=CollisionFrameObservations("run","ego",1,47)
    with pytest.raises(ValueError):capture.configure_delivery(policy)


def test_policy_cannot_change_after_receiving_native_data():
    capture=CollisionFrameObservations("run","ego",1,47);capture.observe(event())
    with pytest.raises(ValueError,match="before collection"):capture.configure_delivery(POLICY)


@pytest.mark.parametrize("fault,conflicting",[("late",False),("drop",False),("duplicate",False),("duplicate",True)])
def test_all_occurrences_inject_each_distinct_real_callback_and_preserve_raw_payload(fault,conflicting):
    capture=channel(fault=fault,occurrence="all",conflicting=conflicting)
    observed=[];anomalies=[]
    for frame in (10,11,12):
        capture.observe(event(frame))
        rows,receipt=capture.frame(frame,frame*.05)
        observed.extend(rows);anomalies.extend(receipt["anomalies"])
    rows,receipt=capture.frame(13,.65)
    observed.extend(rows);anomalies.extend(receipt["anomalies"])
    evidence=capture.fault_evidence()
    assert evidence["occurrence"]=="all" and evidence["injectedEventCount"]==3 and evidence["applied"] is True
    assert len(anomalies)==3
    assert [a["event"]["sequence"] for a in anomalies]==[1,2,3]
    assert [a["event"]["frameId"] for a in anomalies]==[10,11,12]
    for anomaly in anomalies:
        validate_channel_event(anomaly["event"])
        assert anomaly["event"]["channelDelivery"]["rawEvent"]["impulse"]=={"x":2.,"y":-1.,"z":0.}
    assert len(observed)==(3 if fault=="duplicate" else 0)
    assert receipt["droppedCount"]==(3 if fault=="drop" else 0)


def test_all_occurrences_without_native_callback_never_creates_event_or_success_evidence():
    capture=channel(fault="drop",occurrence="all")
    for frame in (10,11,12):
        rows,receipt=capture.frame(frame,frame*.05)
        assert rows==[] and receipt["anomalies"]==[] and receipt["droppedCount"]==0
    evidence=capture.fault_evidence()
    assert evidence["applied"] is False and evidence["injectedEventCount"]==0


def test_all_late_pending_buffer_is_bounded_and_terminal_omissions_are_counted():
    capture=CollisionFrameObservations("run","ego",1,47,capacity=2,expected_source_id="collision:ego")
    capture.configure_delivery(POLICY);capture.configure_fault("late",delay_frames=60,occurrence="all")
    for frame in (10,11,12):capture.observe(event(frame))
    summary=capture.summary()
    assert summary["droppedCount"]==1
    assert len(summary["pendingAnomalies"])==2
    assert summary["diagnosticOverflowCount"]==1
    assert capture.summary()==summary
    assert capture.fault_evidence()["injectedEventCount"]==3
    validate_safety_terminal(summary,"run","ego")


@pytest.mark.parametrize("fault",["late","drop","duplicate"])
def test_all_occurrences_also_inject_real_callbacks_received_after_frame_receipt(fault):
    capture=channel(fault=fault,occurrence="all")
    capture.frame(10,.5)
    capture.observe(event(10))
    rows,receipt=capture.frame(11,.55)
    assert capture.fault_evidence()["injectedEventCount"]==1
    assert rows==[]
    assert len(receipt["anomalies"])==(2 if fault=="duplicate" else 1)
    if fault=="drop":
        assert receipt["droppedCount"]==1 and receipt["anomalies"][0]["kind"]=="missing"
    validate_safety_receipt(receipt,receipt,rows)
    for anomaly in receipt["anomalies"]:validate_channel_event(anomaly["event"])


def test_default_first_occurrence_keeps_existing_fault_evidence_shape_and_next_callback_delivers():
    capture=channel(fault="drop")
    for frame in (10,11):
        capture.observe(event(frame));rows,receipt=capture.frame(frame,frame*.05)
        assert len(rows)==(frame-10)
    assert capture.fault_evidence()=={"kind":"drop","sourceId":"collision:ego","applied":True,
        "nativeCallbacksOnly":True,"policy":POLICY,"delayFrames":1,"conflicting":False,
        "channel":"native-callback-to-evaluator"}


@pytest.mark.parametrize("occurrence",[None,True,1,[],"each",""])
def test_invalid_occurrence_is_rejected(occurrence):
    with pytest.raises(ValueError,match="frozen collision delivery fault"):
        channel(fault="drop",occurrence=occurrence)
