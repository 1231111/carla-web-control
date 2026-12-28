from copy import deepcopy

import pytest

from application.runtime.exam_switching_runtime import ExamSwitchingRuntime,event_digest
from cluster_runtime.exam_contracts import ContractError, canonical_hash, output_header


class FakeAlgorithms:
    def __init__(self): self.calls=[]
    def begin_shadow(self, active, body):
        self.frozen={"activeLeaseId":active,"vehicleId":body["vehicleId"],"candidate":{"algorithmId":body["algorithmId"],"configurationHash":body["configurationHash"],"type":"control","outputMode":"control"}}
        self.calls.append(("begin", active, body)); return {"contractVersion":"aw-hil.exam-shadow/1","shadowId":"shadow-1","shadowOnly":True,"candidateLeaseId":"candidate-1","frozenSha256":canonical_hash(self.frozen),"frozen":self.frozen}
    def shadow_frame(self, active, shadow, body):
        self.calls.append(("frame", active, shadow, body)); frame=body["frame"]; output=body["activeOutput"]
        self.frame=frame;self.active_hash=canonical_hash(output);self.output={**output_header(frame,'control'),'control':{'throttle':0,'brake':1,'steer':0}}
        return {"contractVersion":"aw-hil.exam-shadow/1","shadowId":shadow,"shadowOnly":True,"status":"prepared","frameId":frame["frameId"],"inputHash":canonical_hash(frame),"activeOutputHash":canonical_hash(output),"outputHash":canonical_hash(self.output),"shadowOutput":self.output,"switchToken":"token-1","atFrameId":frame["frameId"],"stableFramesObserved":3}
    def commit_shadow(self, active, shadow, body):
        self.calls.append(("commit", active, shadow, body)); return {"contractVersion":"aw-hil.exam-controller-switch/1","leaseId":"candidate-1","algorithm":self.frozen['candidate'],"event":{"contractVersion":"aw-hil.exam-controller-switch/1","event":"controller-switch","frameId":body["atFrameId"],"simTimeSec":self.frame['simTimeSec'],"runId":self.frame['runId'],"vehicleId":self.frame['vehicleId'],"shadowId":shadow,"frozenShadow":self.frozen,"frozenShadowSha256":canonical_hash(self.frozen),"inputHash":body['inputHash'],"outputHash":body['outputHash'],"activeOutputHash":self.active_hash,"stableFramesObserved":3,"productionAccepted":False},"output":self.output}
    def cancel_shadow(self, active, shadow): self.calls.append(("cancel",active,shadow)); return {"state":"cancelled"}
    def release(self,lease):self.calls.append(('release',lease))


def frame(n): return {"contractVersion":"control/1","runId":"run-1","vehicleId":"ego","frameId":n,"simTimeSec":n*.05,"deadlineMs":100}

def archive_writer(events):
    def store(event):
        events.append(deepcopy(event))
        return {**{key:event[key] for key in ('runId','shadowId','frameId')},'sha256':event_digest(event)}
    return store


def test_runtime_keeps_immutable_ledger_and_archives_only_committed_event():
    algorithms=FakeAlgorithms(); archived=[]; runtime=ExamSwitchingRuntime(algorithms,archive_event=archive_writer(archived))
    ledger=runtime.prepare("active-1",algorithm_id="candidate-1",configuration_hash="c"*64,vehicle_id="ego",stable_frames=3)
    assert ledger["state"] == "warming" and ledger["activeLeaseId"] == "active-1"
    active={"frameId":2,"control":{"throttle":0,"brake":1,"steer":0}}
    receipt=runtime.compare_frame("shadow-1",frame(2),active); assert receipt["status"] == "prepared"
    result=runtime.commit_at_frame("shadow-1",frame(2),active)
    assert result["leaseId"] == "candidate-1" and archived[0]["frameId"] == 2
    saved=runtime.ledger("shadow-1"); assert saved["state"] == "committed"; assert saved["events"][-1]["contractVersion"] == "aw-hil.exam-controller-switch/1"
    with pytest.raises(ContractError): runtime.commit_at_frame("shadow-1",frame(3),active)


def test_runtime_rejects_wrong_vehicle_or_stale_frame_before_service_call():
    algorithms=FakeAlgorithms(); runtime=ExamSwitchingRuntime(algorithms,archive_event=lambda event:None)
    runtime.prepare("active-1",algorithm_id="candidate-1",configuration_hash="c"*64,vehicle_id="ego")
    with pytest.raises(ContractError): runtime.compare_frame("shadow-1",{**frame(1),"vehicleId":"other"},{})
    assert [call[0] for call in algorithms.calls] == ["begin"]


def test_runtime_requires_archive_and_cannot_commit_when_switch_evidence_write_fails():
    algorithms=FakeAlgorithms()
    with pytest.raises(ContractError):ExamSwitchingRuntime(algorithms).prepare('active-1',algorithm_id='candidate-1',configuration_hash='c'*64,vehicle_id='ego')
    assert algorithms.calls==[]
    def unavailable(event):raise OSError('archive unavailable')
    runtime=ExamSwitchingRuntime(algorithms,archive_event=unavailable)
    runtime.prepare('active-1',algorithm_id='candidate-1',configuration_hash='c'*64,vehicle_id='ego')
    runtime.compare_frame('shadow-1',frame(2),{})
    with pytest.raises(OSError):runtime.commit_at_frame('shadow-1',frame(2))
    assert runtime.ledger('shadow-1')['state']=='prepared'
    assert not any(call[0]=='commit' for call in algorithms.calls)


def test_lost_commit_response_closes_known_candidate_and_leaves_pending_event():
    algorithms=FakeAlgorithms();events=[]
    runtime=ExamSwitchingRuntime(algorithms,archive_event=archive_writer(events))
    runtime.prepare('active-1',algorithm_id='candidate-1',configuration_hash='c'*64,vehicle_id='ego')
    runtime.compare_frame('shadow-1',frame(2),{})
    def uncertain(*args):raise ConnectionError('commit response lost')
    algorithms.commit_shadow=uncertain
    with pytest.raises(ConnectionError):runtime.commit_at_frame('shadow-1',frame(2))
    assert len(events)==1 and runtime.ledger('shadow-1')['state']=='failed'
    assert algorithms.calls[-1]==('release','candidate-1')
    assert runtime.cancel('shadow-1')['released'] is True


def test_archive_digest_mismatch_cannot_release_active_controller():
    algorithms=FakeAlgorithms();runtime=ExamSwitchingRuntime(algorithms,archive_event=lambda event:{'runId':event['runId'],'shadowId':event['shadowId'],'frameId':event['frameId'],'sha256':'0'*64})
    runtime.prepare('active-1',algorithm_id='candidate-1',configuration_hash='c'*64,vehicle_id='ego')
    runtime.compare_frame('shadow-1',frame(2),{})
    with pytest.raises(ContractError) as raised:runtime.commit_at_frame('shadow-1',frame(2))
    assert raised.value.code=='switch_archive_unconfirmed'
    assert not any(call[0]=='commit' for call in algorithms.calls)
