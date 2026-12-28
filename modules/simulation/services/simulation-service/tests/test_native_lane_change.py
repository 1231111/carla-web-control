"""Native lane map protocol and confirmation tests; no client or simulation claim."""
from types import SimpleNamespace as NS

import pytest

from application.runtime.native_lane_change import NativeLaneChange
from application.runtime.execution_kernel import ExecutionError


CARLA = NS(Location=NS,LaneType=NS(Driving="Driving"),LaneChange=NS(Left="Left",Right="Right",Both="Both"))


class Waypoint:
    def __init__(self,lane,y,*,yaw=0,change="Both",driving="Driving",junction=False):
        self.road_id,self.lane_id,self.lane_width=7,lane,3.5
        self.is_junction,self.lane_type,self.lane_change=junction,driving,change
        self.left_lane_marking=self.right_lane_marking=NS(lane_change=change)
        self.transform=NS(location=NS(x=0.,y=y,z=0.),rotation=NS(yaw=yaw))
        self.left=self.right=None
        self.options=None
    def get_left_lane(self):return self.left
    def get_right_lane(self):return self.right
    def next(self,distance):
        if self.options is not None:return self.options
        row=Waypoint(self.lane_id,self.transform.location.y)
        row.transform.location.x=distance
        return [row]


def fixture():
    source,target=Waypoint(-1,0.),Waypoint(-2,3.5)
    source.right=target;target.left=source
    mapping=NS(get_waypoint=lambda location,**kw:source if location.y<1.75 else target)
    calls=[]
    world=NS(get_map=lambda:mapping)
    change=NativeLaneChange(world,CARLA,{"roadId":"7","laneId":-2},guard=lambda:calls.append("guard"))
    state={"x":0.,"y":0.,"z":0.,"speedMps":2.,"yawDeg":0.}
    return change,source,target,state,calls


def test_native_adjacent_target_and_confirmed_pose_are_required_for_completion():
    change,source,target,state,calls=fixture()
    assert change.target(state,10)=={"x":3.,"y":3.5,"z":0.}
    assert not change.observe(state,11)["completed"]
    centred={**state,"y":3.5}
    assert not change.observe(centred,12)["completed"]
    assert not change.observe(centred,13)["completed"]
    final=change.observe(centred,14)
    assert final["newlyCompleted"] and final["completed"] and final["stableFrames"]==3
    assert change.target(centred,14)["y"]==3.5
    assert calls


@pytest.mark.parametrize("invalid",["missing","solid","opposite","junction","shoulder","fork","wrong-road"])
def test_illegal_or_ambiguous_native_lane_has_no_control_or_teleport(invalid):
    change,source,target,state,calls=fixture()
    if invalid=="missing":source.right=None
    elif invalid=="solid":source.right_lane_marking.lane_change="None"
    elif invalid=="opposite":target.transform.rotation.yaw=180.
    elif invalid=="junction":target.is_junction=True
    elif invalid=="shoulder":target.lane_type="Shoulder"
    elif invalid=="fork":target.options=[target,target]
    elif invalid=="wrong-road":target.road_id=8
    with pytest.raises(ExecutionError):change.target(state,10)
    assert not change.completed


def test_missing_heading_alignment_and_frame_gap_cannot_fake_native_completion():
    change,_,_,state,_=fixture();change.target(state,10)
    off={**state,"y":3.5,"yawDeg":45.}
    for frame in (11,12,13):assert not change.observe(off,frame)["completed"]
    with pytest.raises(ExecutionError,match="连续"):change.observe({**off,"yawDeg":0.},15)


def test_guard_revocation_is_checked_before_map_query():
    change,_,_,state,_=fixture()
    change.guard=lambda:(_ for _ in ()).throw(RuntimeError("lease revoked"))
    with pytest.raises(RuntimeError,match="lease revoked"):change.target(state,10)


def test_only_confirmed_two_native_lane_union_can_bridge_exact_waypoint_boundary_gap():
    change,source,target,state,_=fixture()
    change.target(state,10)
    transition={**state,"y":1.75}
    calls=[]
    def waypoint(location,**kwargs):
        calls.append(kwargs)
        return source if kwargs.get("project_to_road") else None
    change.world.get_map=lambda:NS(get_waypoint=waypoint)
    # No exact native lane at the shared border. The projection is used only
    # as an identity candidate, constrained by both real native lane widths.
    row=change.observe(transition,11)
    assert not row["completed"] and row["stableFrames"]==0
    assert change._transition_observation["originLane"]=={"roadId":"7","laneId":-1}
    assert any(row["inside"] for row in change._transition_observation["corridors"])
    assert calls[-1]=={"project_to_road":True,"lane_type":"Driving"}
    with pytest.raises(ExecutionError,match="走廊"):
        change.target({**transition,"y":100.},11)


def test_projected_unbound_lane_or_junction_cannot_replace_frozen_native_transition_corridor():
    change,source,target,state,_=fixture();change.target(state,10)
    unrelated=Waypoint(-3,1.75)
    change.world.get_map=lambda:NS(get_waypoint=lambda location,**kwargs:unrelated if kwargs.get("project_to_road") else None)
    with pytest.raises(ExecutionError,match="冻结源/目标"):
        change.observe({**state,"y":1.75},11)
