"""Geometric regression for the explicitly unqualified reference candidate."""
import importlib.util
from pathlib import Path

import pytest

path=Path(__file__).resolve().parents[1]/"tools/reference_exam.py"
spec=importlib.util.spec_from_file_location("_reference_route_regression",path)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def frame(x,y=0.,yaw=0.):
    ego={"position":{"x":x,"y":y,"z":0.},"orientation":{"yaw":yaw},"speedMps":1.}
    route=[{"x":0.,"y":0.,"z":0.},{"x":20.,"y":0.,"z":0.}]
    return {"runId":"route-fixture","vehicleId":"ego","inputs":{key:{"data":value} for key,value in {
        "ego_state":ego,"route_waypoints":route,"target_speed":2.,"perception_objects":[]}.items()}}


@pytest.mark.parametrize("x",[3.,8.,11.,17.])
def test_two_point_route_midsegment_keeps_forward_lookahead_and_does_not_turn_back_to_passed_start(x):
    candidate=module.ReferenceCandidate();value=frame(x)
    planned=candidate.planning(value)
    assert planned["targetSpeedMps"]==2.
    assert planned["trajectory"][0]["positionM"]["x"]==pytest.approx(x)
    assert planned["trajectory"][1]["positionM"]["x"]>x
    value["inputs"]["planning_trajectory"]={"data":planned}
    assert candidate.control(value)["steer"]==pytest.approx(0.)


def test_direct_controller_tracks_segment_progress_even_with_original_start_far_behind():
    candidate=module.ReferenceCandidate();value=frame(7.)
    value["inputs"]["planning_trajectory"]={"data":{"targetSpeedMps":2.,"trajectory":[
        {"positionM":{"x":0.,"y":0.,"z":0.}}, {"positionM":{"x":20.,"y":0.,"z":0.}}]}}
    assert candidate.control(value)["steer"]==pytest.approx(0.)
    value["inputs"]["ego_state"]["data"]["position"]["y"]=.2
    steer=candidate.control(value)["steer"]
    assert -.2<steer<0.


def test_route_end_does_not_stop_at_nearest_endpoint_midsegment_and_only_stops_when_reached():
    candidate=module.ReferenceCandidate()
    assert candidate.planning(frame(11.))["targetSpeedMps"]==2.
    assert candidate.planning(frame(19.9))["targetSpeedMps"]==0.
