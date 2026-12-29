"""Frozen round-trip rules need native interval evidence, not a completion label."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from modules.platform.modules.evaluation.tests.test_script_evaluation import evaluate_scene_script, frame, event, rule, script


def evidence(outcome="completed"):
    goal={"triggerDistanceM":25.,"earliestLaneChangeS":0.,"targetLane":{"roadId":"7","laneId":-2},
          "maxAccelerationMps2":3.,"completionGapM":8.,"returnToOriginLane":True}
    requirement=rule("overtaking-time",10.,targetId="npc",overtaking=goal)
    origin={"roadId":"7","laneId":-1}
    events=[event("start","overtaking-start",10,1.,actorId="ego",targetId="npc",ruleId=requirement["id"],
        proof="native-overtaking-roundtrip/1",originLane=origin,targetLane=goal["targetLane"])]
    ending="overtaking-complete" if outcome=="completed" else "overtaking-"+outcome
    events.append(event("end",ending,18,1.4,actorId="ego",targetId="npc",ruleId=requirement["id"],
        proof="native-overtaking-roundtrip/1",returnCompleted=True,stableFrames=3,durationS=.4,
        startFrameId=10,laneChangeStartFrameId=11,laneChangeEndFrameId=13,passFrameId=15,
        reason="candidate-returned-before-passing" if outcome!="completed" else None))
    observations=[]
    for n in range(10,19):
        phase="approaching" if n<13 else "passing" if n<15 else "returning" if n<18 else outcome
        is_target=11<=n<=15
        if outcome=="abandoned":phase="approaching" if n<18 else outcome;is_target=False
        observations.append({"runId":"run-1","frameId":n,"simTimeSec":1.+(n-10)*.05,"overtaking":[{
            "runId":"run-1","frameId":n,"actorId":"ego","targetId":"npc","ruleId":requirement["id"],
            "observer":"native-overtaking-roundtrip/1","healthy":True,"source":"17",
            "nativeActorId":31,"nativeTargetActorId":32,"simTimeSec":1.+(n-10)*.05,
            "phase":phase,"lane":goal["targetLane"]if is_target else origin,
            "originLane":origin,"targetLane":goal["targetLane"],"lateralDisplacementM":3.5 if is_target else 0.,
            "combinedHalfLengthM":4.,"longitudinalDistanceM":16. if n>=15 else -3.,"netGapM":12. if n>=15 else -7.,
            "centred":True,"targetStableFrames":n-10 if is_target else 0,"returnStableFrames":max(0,n-15),
            "startFrameId":10,"laneChangeStartFrameId":None if outcome=="abandoned"or n<11 else 11,
            "laneChangeEndFrameId":None if n<13 else 13,"passFrameId":None if n<15 else 15,
            "returnStartFrameId":None if n<16 else 16}]})
    data={"runId":"run-1","frames":[{**frame(n,1.+(n-10)*.05),"worldId":"17"}for n in range(10,19)],
          "events":events,"observationCoverage":observations}
    return script(requirement),data


def test_roundtrip_complete_requires_continuous_native_return_evidence():
    frozen,data=evidence()
    result=evaluate_scene_script(frozen,data)
    assert result["verdict"]=="passed"
    assert result["metrics"][0]["outcome"]=="completed-and-returned"
    changed=deepcopy(data);changed["observationCoverage"].pop(1)
    result=evaluate_scene_script(frozen,changed)
    assert result["verdict"]=="inconclusive" and result["metrics"][0]["actual"] is None
    changed=deepcopy(data);changed["events"][-1]["returnCompleted"]=False
    assert evaluate_scene_script(frozen,changed)["verdict"]=="inconclusive"


def test_abort_and_abandonment_are_failures_even_before_duration_threshold():
    for outcome in ("aborted","abandoned","invalid"):
        frozen,data=evidence(outcome)
        result=evaluate_scene_script(frozen,data)
        assert result["verdict"]=="failed"
        assert result["metrics"][0]["actual"]==.4
        assert result["metrics"][0]["passed"] is False
        assert result["metrics"][0]["outcome"]=="overtaking-"+outcome


def test_a_completion_label_without_origin_lane_net_gap_and_interval_is_not_a_pass():
    frozen,data=evidence()
    data["observationCoverage"][-1]["overtaking"][0]["lane"]={"roadId":"7","laneId":-2}
    assert evaluate_scene_script(frozen,data)["verdict"]=="inconclusive"
    frozen,data=evidence()
    data["observationCoverage"][-1]["overtaking"][0]["netGapM"]=1.
    assert evaluate_scene_script(frozen,data)["verdict"]=="inconclusive"
    frozen,data=evidence()
    data["events"][-1]["proof"]="script-intent"
    assert evaluate_scene_script(frozen,data)["verdict"]=="inconclusive"


def test_tampered_source_time_sequence_or_fake_stability_never_proves_roundtrip():
    for mutate in (
        lambda d:d["observationCoverage"][3]["overtaking"][0].update(source="other-world"),
        lambda d:d["observationCoverage"][3]["overtaking"][0].update(simTimeSec=99.),
        lambda d:d["observationCoverage"][3]["overtaking"][0].update(nativeActorId=99),
        lambda d:d["observationCoverage"].append(deepcopy(d["observationCoverage"][3])),
        lambda d:d["observationCoverage"][3]["overtaking"].append(deepcopy(d["observationCoverage"][3]["overtaking"][0])),
        lambda d:d["observationCoverage"][2]["overtaking"][0].update(lane={"roadId":"7","laneId":-1}),
        lambda d:d["observationCoverage"][-2]["overtaking"][0].update(centred=False),
        lambda d:d["observationCoverage"][-1]["overtaking"][0].update(returnStableFrames=2),
        lambda d:d["events"][-1].update(durationS=.01),
        lambda d:d["events"][-1].update(laneChangeEndFrameId=12),
    ):
        frozen,data=evidence();mutate(data)
        assert evaluate_scene_script(frozen,data)["verdict"]in{"inconclusive","blocked"}


def test_failure_label_without_matching_native_failure_phase_is_not_a_failed_score():
    frozen,data=evidence("aborted")
    data["observationCoverage"][-1]["overtaking"][0]["phase"]="completed"
    result=evaluate_scene_script(frozen,data)
    assert result["verdict"]=="inconclusive" and result["metrics"][0]["actual"] is None
