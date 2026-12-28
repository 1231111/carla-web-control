"""Confirmed native frame evidence; fixtures cannot establish physical accuracy."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from application.runtime.scene_script_evidence import SceneScriptEvidence
from application.runtime.execution_kernel import ExecutionError
from tests.test_native_lane_change import CARLA,Waypoint


def fixture():
    carla=NS(**vars(CARLA),TrafficLightState=NS(Red="Red",Yellow="Yellow",Green="Green",Off="Off"))
    clock={"frame":10}
    light=NS(id=22,state="Red")
    light.get_state=lambda:light.state
    box=NS(extent=NS(x=2.,y=1.),location=NS(x=0.,y=0.),rotation=NS(yaw=0.))
    actors={"ego":NS(id=11,bounding_box=box),"light":light,"lead":NS(id=33,bounding_box=deepcopy(box))}
    lane={"id":-1}
    world=NS(id=123,get_snapshot=lambda:NS(frame=clock["frame"]),get_map=lambda:NS(
        get_waypoint=lambda *args,**kw:Waypoint(lane["id"],0.)))
    line={"id":"line","name":"Stop line","signalActorId":"light",
        "start":{"x":0.,"y":-3.,"z":0.},"end":{"x":0.,"y":3.,"z":0.},"approachYawDeg":0.}
    script={"stopLines":[line],"evaluations":[
        {"id":"red","metric":"red-light-violations","actorId":"ego","stopLineId":"line"},
        {"id":"stop","metric":"stop-before-line","actorId":"ego","stopLineId":"line"}]}
    specs={"ego":{"role":"ego","kind":"vehicle"},"lead":{"role":"traffic","kind":"vehicle"},"light":{"role":"static","kind":"traffic-light"}}
    capture=SceneScriptEvidence(script,specs,world=world,carla=carla,guard=lambda:None,run_id="run-fixture")
    states={aid:{"x":x,"y":0.,"z":0.,"yawDeg":0.,"speedMps":0.} for aid,x in [("ego",-5.),("lead",10.),("light",0.)]}
    return capture,clock,light,actors,states,lane


def frame(capture,clock,actors,states):
    n=clock["frame"]
    return capture.frame(NS(frame=n),states,actors,input_frame=n-1,seconds=n*.05,elapsed=(n-10)*.05,
                         step={"commands":[]},native_readback=[],events=[])


def test_red_zero_coverage_comes_from_native_signal_and_consecutive_front_bumper_pose():
    capture,clock,light,actors,states,_=fixture()
    capture.prime(NS(frame=10,timestamp=NS(elapsed_seconds=.5)),states,actors)
    clock["frame"]=11
    result=frame(capture,clock,actors,states)
    red=result["coverage"]["redLights"][0]
    assert red["healthy"] and red["continuous"] and not red["violated"]
    assert red["signedDistanceM"]==-3.  # Actor centre -5 plus native front extent2.
    assert result["eventReceipts"][0]["kind"]=="stop-before-line"
    collision=result["coverage"]["collision"]
    assert collision["status"]=="unavailable" and not collision["continuous"]
    assert collision["sensorId"] is None


def test_native_red_crossing_generates_same_confirmation_frame_violation():
    capture,clock,light,actors,states,_=fixture()
    capture.prime(NS(frame=10,timestamp=NS(elapsed_seconds=.5)),states,actors)
    states["ego"].update(x=-1.5,speedMps=1.)
    clock["frame"]=11
    result=frame(capture,clock,actors,states)
    assert result["coverage"]["redLights"][0]["violated"]
    event=result["eventReceipts"][0]
    assert event["kind"]=="red-light-violation" and event["frame"]==11
    assert event["runId"]=="run-fixture" and event["simulationTimeS"]==.55


def test_missing_interval_or_signal_transition_cannot_prove_zero_red():
    capture,clock,light,actors,states,_=fixture();clock["frame"]=11
    assert not frame(capture,clock,actors,states)["coverage"]["redLights"][0]["healthy"]
    capture,clock,light,actors,states,_=fixture()
    capture.prime(NS(frame=10,timestamp=NS(elapsed_seconds=.5)),states,actors)
    clock["frame"]=11;light.state="Green";states["ego"]["x"]=-1.
    row=frame(capture,clock,actors,states)["coverage"]["redLights"][0]
    assert not row["healthy"] and row["reason"]=="signal-transition-during-crossing"


def test_foreign_tick_during_native_signal_read_is_rejected():
    capture,clock,light,actors,states,_=fixture();clock["frame"]=11
    def moved():clock["frame"]+=1;return "Red"
    light.get_state=moved
    with pytest.raises(ExecutionError,match="原生帧"):frame(capture,clock,actors,states)


def test_overtaking_requires_target_lane_and_native_extent_net_gap():
    capture,clock,_,actors,states,lane=fixture()
    capture.script={"stopLines":[],"evaluations":[{"id":"overtake","metric":"overtaking-time",
        "actorId":"ego","targetId":"lead","overtaking":{"triggerDistanceM":25.,"earliestLaneChangeS":0.,
            "targetLane":{"roadId":"7","laneId":-2},"maxAccelerationMps2":3.,"completionGapM":8.}}]}
    clock["frame"]=11
    assert [e["kind"] for e in frame(capture,clock,actors,states)["eventReceipts"]]==["overtaking-start"]
    states["ego"]["x"]=25.;clock["frame"]=12
    assert frame(capture,clock,actors,states)["eventReceipts"]==[]  # Still original lane.
    lane["id"]=-2;clock["frame"]=13
    result=frame(capture,clock,actors,states)
    assert result["eventReceipts"][0]["kind"]=="overtaking-complete"
    assert result["eventReceipts"][0]["distanceM"]==11.


def roundtrip_fixture():
    capture, clock, light, actors, states, lane = fixture()
    mapping = capture.world.get_map()
    mapping.get_waypoint = lambda *args, **kwargs: Waypoint(lane["id"], states["ego"]["y"])
    capture.world.get_map = lambda: mapping
    capture.script = {"stopLines": [], "evaluations": [{"id": "overtake", "metric": "overtaking-time",
        "actorId": "ego", "targetId": "lead", "threshold": 10., "overtaking": {
            "triggerDistanceM": 25., "earliestLaneChangeS": 0., "targetLane": {"roadId": "7", "laneId": -2},
            "maxAccelerationMps2": 3., "completionGapM": 8., "returnToOriginLane": True}}]}
    return capture, clock, actors, states, lane


def test_candidate_roundtrip_requires_stable_target_pass_and_stable_return_without_controls():
    capture, clock, actors, states, lane = roundtrip_fixture()
    rows = []
    def observe(x, y, lane_id):
        clock["frame"] += 1
        states["ego"].update(x=x, y=y)
        lane["id"] = lane_id
        result = frame(capture, clock, actors, states)
        rows.append(result)
        return result
    assert observe(-5., 0., -1)["eventReceipts"][0]["kind"] == "overtaking-start"
    for _ in range(3):
        result = observe(-4., 3.5, -2)
    assert any(e["kind"] == "overtaking-lane-change-complete" for e in result["eventReceipts"])
    result = observe(25., 3.5, -2)
    assert [e["kind"] for e in result["eventReceipts"]] == ["overtaking-passed-target"]
    assert not any(e["kind"] == "overtaking-complete" for row in rows for e in row["eventReceipts"])
    observe(25., 0., -1); observe(25., 0., -1)
    result = observe(25., 0., -1)
    complete = next(e for e in result["eventReceipts"] if e["kind"] == "overtaking-complete")
    assert complete["returnCompleted"] and complete["stableFrames"] == 3
    assert complete["netGapM"] == 11. and complete["lane"] == {"roadId": "7", "laneId": -1}
    assert complete["laneChangeStartFrameId"] == 12 and complete["laneChangeEndFrameId"] == 14
    assert result["coverage"]["overtaking"][0]["phase"] == "completed"
    assert all(not row["nativeReadback"] and row["step"]["commands"] == [] for row in rows)
    ids = [e["eventId"] for row in rows for e in row["eventReceipts"]]
    assert len(ids) == len(set(ids))


def test_candidate_return_before_passing_is_abort_and_stationary_timeout_is_abandonment():
    capture, clock, actors, states, lane = roundtrip_fixture()
    clock["frame"] = 11; frame(capture, clock, actors, states)
    states["ego"]["y"] = 1.; clock["frame"] = 12
    frame(capture, clock, actors, states)
    states["ego"]["y"] = 0.; clock["frame"] = 13
    result = frame(capture, clock, actors, states)
    assert any(e["kind"] == "overtaking-aborted" for e in result["eventReceipts"])
    capture, clock, actors, states, lane = roundtrip_fixture()
    capture.script["evaluations"][0]["threshold"] = .1
    for n in range(11, 15):
        clock["frame"] = n
        result = frame(capture, clock, actors, states)
    assert capture.overtaking["overtake"]["phase"] == "abandoned"


def test_missing_native_overtaking_interval_cannot_complete_return():
    capture, clock, actors, states, lane = roundtrip_fixture()
    clock["frame"] = 11; frame(capture, clock, actors, states)
    clock["frame"] = 13; states["ego"]["y"] = 3.5; lane["id"] = -2
    result = frame(capture, clock, actors, states)
    assert result["coverage"]["overtaking"][0]["healthy"] is False
    assert capture.overtaking["overtake"]["coverageComplete"] is False
