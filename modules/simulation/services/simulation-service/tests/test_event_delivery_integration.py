"""Policy-driven actual capture fixtures; not formal CARLA evidence."""
from copy import deepcopy

import pytest

from cluster_runtime.safety_observation import (dual_path_collision_status,
    event_delivery_anomaly_status,event_path_clean,validate_geometry_observation)
from tests.test_event_delivery_channel import POLICY
from tests.test_exam_safety_runtime_integration import _fixture,_collect,_callback
from application.runtime.exam_runtime import ExamRuntime, _require_formal_safety


def delivery_fixture(**kwargs):
    fixture=_fixture(**kwargs)
    fixture.plan["safetyObservation"]["eventDelivery"]=deepcopy(POLICY)
    fixture.capture.bind_safety(fixture.plan["safetyObservation"],fixture.participants)
    for ledger in fixture.ledgers.values():ledger.configure_delivery(POLICY)
    return fixture


def advance(fixture,frame_id):
    fixture.snapshot.frame=frame_id
    fixture.snapshot.timestamp.elapsed_seconds=frame_id*.05
    return _collect(fixture)


def assert_mandatory_receipt(geometry,*,complete=True,received=3,missing=None):
    receipt=geometry["frameReceipt"]
    assert receipt["expectedSources"]==["traffic-light:signal","script-trigger:departure","geometry:ego:lead"]
    assert receipt["receivedCount"]==received
    assert receipt["missingSources"]==(missing or [])
    assert receipt["complete"] is complete
    assert all(not source.startswith("collision:") for source in receipt["expectedSources"])
    assert [s["sourceId"] for s in geometry["sources"] if s["kind"]=="collision"]==["collision:ego","collision:lead"]


def test_zero_event_sources_remain_auditable_but_outside_mandatory_frame_denominator():
    fixture=delivery_fixture()
    previous=[]
    for frame_id in (7,8,9):
        _,truth,geometry,exact=advance(fixture,frame_id)
        assert_mandatory_receipt(geometry)
        assert [s["receivedCount"] for s in geometry["sources"] if s["kind"]=="collision"]==[0,0]
        event_receipt=truth["coverage"]["collision"]["receipt"]
        assert event_receipt["complete"] is False and event_receipt["receivedCount"]==0
        status=dual_path_collision_status(event_receipt,geometry,plan=fixture.plan["safetyObservation"],
            frame=exact,events=truth["collisions"])
        assert status["status"]=="clear" and status["eventDrainRequired"] is False
        previous.append(deepcopy(truth))
    assert previous[0]["frameId"]==7
    fixture.capture.close()


@pytest.mark.parametrize("delay,classification,clean",[(1,"late-within-grace",True),(3,"late-beyond-grace",False)])
def test_real_callback_channel_late_delivery_keeps_native_frame_and_frozen_grace(delay,classification,clean):
    fixture=delivery_fixture()
    fixture.ledgers["ego"].configure_fault("late",delay_frames=delay)
    _callback(fixture)
    _,first,first_geometry,_=_collect(fixture)
    preserved=deepcopy(first)
    assert first["collisions"]==[]
    assert_mandatory_receipt(first_geometry)
    for frame_id in range(8,7+delay):advance(fixture,frame_id)
    _,truth,geometry,exact=advance(fixture,7+delay)
    anomaly,=truth["coverage"]["collision"]["receipt"]["anomalies"]
    assert event_delivery_anomaly_status(anomaly,POLICY)==classification
    event=anomaly["event"]
    assert event["frameId"]==7 and event["channelDelivery"]["receivedAtFrameId"]==7+delay
    assert event["channelDelivery"]["rawEvent"]["actorId"]=="1"
    assert event["channelDelivery"]["rawEvent"]["impulse"]=={"x":2.,"y":-1.,"z":0.}
    assert event_path_clean(truth["coverage"]["collision"]["receipt"],truth,truth["collisions"],policy=POLICY) is clean
    assert_mandatory_receipt(geometry)
    validate_geometry_observation(geometry,exact,plan=fixture.plan["safetyObservation"])
    assert first==preserved
    fixture.capture.close()


@pytest.mark.parametrize("lead_x,expected",[(6.,"inconclusive"),(1.5,"collision-observed")])
def test_known_drop_does_not_change_geometric_path_or_become_delivered_collision(lead_x,expected):
    fixture=delivery_fixture(lead_x=lead_x)
    fixture.ledgers["ego"].configure_fault("drop")
    _callback(fixture)
    _,truth,geometry,exact=_collect(fixture)
    receipt=truth["coverage"]["collision"]["receipt"]
    assert truth["collisions"]==[] and receipt["droppedCount"]==1
    missing,=receipt["anomalies"]
    assert missing["kind"]=="missing" and missing["event"]["channelDelivery"]["disposition"]=="dropped"
    assert geometry["overlaps"][0]["overlap"] is (lead_x==1.5)
    assert geometry["overlaps"][0]["egoBox"]["halfExtents"]=={"x":1.,"y":1.,"z":1.}
    assert_mandatory_receipt(geometry)
    status=dual_path_collision_status(receipt,geometry,plan=fixture.plan["safetyObservation"],
        frame=exact,events=truth["collisions"])
    assert status["status"]==expected and status["eventPathClean"] is False
    assert status["evidenceInsufficient"] is True
    fixture.capture.close()


@pytest.mark.parametrize("conflicting,clean",[(False,True),(True,False)])
def test_duplicate_classification_preserves_original_event_and_geometry(conflicting,clean):
    fixture=delivery_fixture(lead_x=1.5)
    fixture.ledgers["ego"].configure_fault("duplicate",conflicting=conflicting)
    _callback(fixture)
    _,truth,geometry,exact=_collect(fixture)
    receipt=truth["coverage"]["collision"]["receipt"]
    assert len(truth["collisions"])==1
    delivered=truth["collisions"][0]
    duplicate,=receipt["anomalies"]
    assert duplicate["event"]["channelDelivery"]["channelEventId"]==delivered["channelDelivery"]["channelEventId"]
    assert duplicate["event"]["channelDelivery"]["rawEvent"]==delivered["channelDelivery"]["rawEvent"]
    assert event_path_clean(receipt,truth,truth["collisions"],policy=POLICY) is clean
    assert_mandatory_receipt(geometry)
    assert geometry["overlaps"][0]["overlap"] is True
    status=dual_path_collision_status(receipt,geometry,plan=fixture.plan["safetyObservation"],
        frame=exact,events=truth["collisions"])
    assert status["status"]=="collision-observed"
    assert status["evidenceInsufficient"] is conflicting
    fixture.capture.close()


def test_absent_event_ledger_does_not_change_periodic_denominator_but_still_blocks_safety():
    fixture=delivery_fixture(missing_ledger=["lead"])
    _,truth,geometry,exact=_collect(fixture)
    assert_mandatory_receipt(geometry)
    missing=next(s for s in geometry["sources"] if s["sourceId"]=="collision:lead")
    assert missing["status"]=="unavailable"
    status=dual_path_collision_status(truth["coverage"]["collision"]["receipt"],geometry,
        plan=fixture.plan["safetyObservation"],frame=exact,events=truth["collisions"])
    assert status["status"]=="inconclusive"
    fixture.capture.close()


@pytest.mark.parametrize("kind",["late","drop","duplicate"])
def test_runtime_configures_every_frozen_source_for_all_real_callbacks(kind):
    fixture=delivery_fixture()
    fault={"kind":kind,"participantId":"ego","participantIds":["ego","lead"],"occurrence":"all"}
    if kind=="late":fault["delayFrames"]=1
    if kind=="duplicate":fault["conflicting"]=False
    fixture.plan["observationFault"]=deepcopy(fault)
    _require_formal_safety(fixture.plan)
    ExamRuntime._configure_observation_fault(fault,fixture.ledgers)
    before=deepcopy(fixture.plan)
    observed=[];anomalies=[]
    for frame in (7,8,9):
        fixture.snapshot.frame=frame;fixture.snapshot.timestamp.elapsed_seconds=frame*.05
        _callback(fixture,"ego");_callback(fixture,"lead")
        _,truth,geometry,_=_collect(fixture)
        observed.extend(truth["collisions"])
        anomalies.extend(truth["coverage"]["collision"]["receipt"]["anomalies"])
        assert geometry["overlaps"][0]["overlap"] is False
        assert_mandatory_receipt(geometry)
    _,truth,geometry,_=advance(fixture,10)
    observed.extend(truth["collisions"])
    anomalies.extend(truth["coverage"]["collision"]["receipt"]["anomalies"])
    assert len(anomalies)==6
    assert len(observed)==(6 if kind=="duplicate" else 0)
    assert truth["coverage"]["collision"]["receipt"]["droppedCount"]==(6 if kind=="drop" else 0)
    evidence=ExamRuntime._observation_fault_evidence(fault,fixture.ledgers)
    assert evidence["applied"] is True and evidence["missingParticipants"]==[]
    assert [(s["participantId"],s["sourceId"],s["injectedEventCount"]) for s in evidence["sources"]]==[
        ("ego","collision:ego",3),("lead","collision:lead",3)]
    assert fixture.plan==before
    fixture.capture.close()


def test_legacy_single_source_runtime_configuration_and_evidence_keep_shape():
    fixture=delivery_fixture()
    fault={"kind":"drop","participantId":"ego"}
    ExamRuntime._configure_observation_fault(fault,fixture.ledgers)
    _callback(fixture,"ego");_callback(fixture,"lead")
    _,truth,_,_=_collect(fixture)
    assert [event["sourceId"] for event in truth["collisions"]]==["collision:lead"]
    evidence=ExamRuntime._observation_fault_evidence(fault,fixture.ledgers)
    assert evidence==fixture.ledgers["ego"].fault_evidence()
    assert "sources" not in evidence and "occurrence" not in evidence and "injectedEventCount" not in evidence
    fixture.capture.close()


@pytest.mark.parametrize("extras",[
    {"participantIds":None},{"participantIds":"ego"},{"participantIds":[]},
    {"participantIds":["ego","ego"]},{"participantIds":["lead","ego"]},
    {"participantIds":["ego","absent"]},{"participantIds":["ego","signal"]},
    {"participantIds":["ego",{}]},{"occurrence":None},{"occurrence":True},
    {"occurrence":[]},{"occurrence":"each"},
])
def test_runtime_rejects_invalid_frozen_fault_scope_before_native_work(extras):
    fixture=delivery_fixture()
    fixture.plan["observationFault"]={"kind":"drop","participantId":"ego",**extras}
    with pytest.raises(ValueError,match="frozen observation fault"):_require_formal_safety(fixture.plan)
    assert all(ledger.fault_evidence()["kind"] is None for ledger in fixture.ledgers.values())
    fixture.capture.close()


def test_multi_source_configuration_rejects_missing_ledger_before_configuring_any_source():
    fixture=delivery_fixture(missing_ledger=["lead"])
    fault={"kind":"drop","participantId":"ego","participantIds":["ego","lead"],"occurrence":"all"}
    with pytest.raises(ValueError,match="every selected participant"):
        ExamRuntime._configure_observation_fault(fault,fixture.ledgers)
    assert fixture.ledgers["ego"].fault_evidence()["kind"] is None
    evidence=ExamRuntime._observation_fault_evidence(fault,fixture.ledgers)
    assert evidence["applied"] is False and evidence["missingParticipants"]==["lead"]
    fixture.capture.close()


def test_new_fault_scope_requires_delivery_policy_while_legacy_single_source_remains_valid():
    fixture=delivery_fixture()
    fixture.plan['safetyObservation'].pop('eventDelivery')
    fixture.plan['observationFault']={'kind':'drop','participantId':'ego'}
    _require_formal_safety(fixture.plan)
    fixture.plan['observationFault']['occurrence']='all'
    with pytest.raises(ValueError,match='scope requires a frozen event delivery policy'):
        _require_formal_safety(fixture.plan)
    fixture.capture.close()
