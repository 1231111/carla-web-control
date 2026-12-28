"""Selected native signal observations come from SDK readback, never intent."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from application.runtime.exam_signal_observation import observe_bound_signals
from application.runtime.exam_frames import FrameUnavailable


def fixture():
    line={"id":"line","signalActorId":"signal","name":"Native stop-line",
        "start":{"x":10.,"y":-2.,"z":0.},"end":{"x":10.,"y":2.,"z":0.},"approachYawDeg":0.}
    plan={"scenario":{"authoringPlan":{"document":{"actors":[{"id":"signal","kind":"traffic-light",
        "blueprintId":"traffic.traffic_light","nativeBinding":{"worldId":"123","nativeActorId":22}}],
        "script":{"stopLines":[line],"events":[{"action":{"signalState":"red"}}]}}}}}
    actor=NS(id=22,is_alive=True,type_id="traffic.traffic_light",get_state=lambda:"Green",
        get_transform=lambda:NS(location=NS(x=10.,y=-3.,z=3.)))
    snapshot=NS(frame=7,timestamp=NS(elapsed_seconds=.35))
    world=NS(id=123,get_actor=lambda identity:actor,get_snapshot=lambda:snapshot)
    carla=NS(TrafficLightState=NS(Red="Red",Yellow="Yellow",Green="Green",Off="Off"))
    return plan,world,carla,snapshot,actor


def test_signal_state_comes_from_actual_native_readback_and_geometry_is_a_detached_frozen_copy():
    plan,world,carla,snapshot,_=fixture()
    result=observe_bound_signals(plan,world,carla,snapshot)
    from cluster_runtime.input_catalog import validate_input_value
    validate_input_value("traffic_light_observation",result,{"frameId":snapshot.frame,"simTimeSec":snapshot.timestamp.elapsed_seconds})
    assert result["data"][0]["state"]=="green"  # Frozen script requests red, native is green.
    assert result["source"]=="carla-native-signal-interface-with-frozen-lane-geometry"
    assert result["data"][0]["position"]=={"x":10.,"y":3.,"z":3.}
    result["data"][0]["stopLines"][0]["start"]["x"]=999.
    assert plan["scenario"]["authoringPlan"]["document"]["script"]["stopLines"][0]["start"]["x"]==10.


def test_signal_source_identity_or_snapshot_change_cannot_emit_healthy_input():
    plan,world,carla,snapshot,actor=fixture()
    actor.type_id="traffic.changed"
    with pytest.raises(FrameUnavailable):observe_bound_signals(plan,world,carla,snapshot)
    plan,world,carla,snapshot,_=fixture()
    count=0
    def current():
        nonlocal count
        count+=1
        return snapshot if count==1 else NS(frame=8)
    world.get_snapshot=current
    with pytest.raises(FrameUnavailable,match="confirmed frame"):
        observe_bound_signals(plan,world,carla,snapshot)


def test_reference_planning_uses_observed_red_line_and_does_not_stop_for_sidewalk_cluster():
    import importlib.util
    from pathlib import Path
    root=Path(__file__).resolve().parents[5]
    path=root/"modules/algorithm_center/services/algorithm-service/tools/reference_exam.py"
    spec=importlib.util.spec_from_file_location("_reference_moving_red_test",path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    ego={"position":{"x":0.,"y":0.,"z":0.},"orientation":{"yaw":0.},"speedMps":1.}
    line={"id":"line","start":{"x":12.,"y":-2.,"z":0.},"end":{"x":12.,"y":2.,"z":0.},"approachYawDeg":0.}
    side={"positionM":{"x":1.,"y":4.,"z":1.},"dimensionsM":{"x":2.,"y":.5,"z":2.}}
    frame={"inputs":{key:{"data":value} for key,value in {
        "ego_state":ego,"route_waypoints":[{"x":0.,"y":0.,"z":0.},{"x":20.,"y":0.,"z":0.}],
        "target_speed":1.,"perception_objects":[side],"traffic_light_observation":[{"id":"signal","state":"green","stopLines":[line]}]}.items()}}
    candidate=module.ReferenceCandidate()
    assert candidate.planning(frame)["targetSpeedMps"]==1.
    frame["inputs"]["traffic_light_observation"]["data"][0]["state"]="red"
    assert candidate.planning(frame)["targetSpeedMps"]==1.  # Native line still twelve metres ahead.
    ego["position"]["x"]=7.5
    assert 0<candidate.planning(frame)["targetSpeedMps"]<1.
    ego["position"]["x"]=8.
    assert candidate.planning(frame)["targetSpeedMps"]==0.
