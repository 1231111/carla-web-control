"""Read native lane topology and steer through the owned scheduler; never teleport.

This object returns a waypoint target only. The caller owns the lease, controller,
control dispatch and the single world tick. Completion uses the confirmed Actor
pose, lane centre and heading for three consecutive native frames.
"""
from __future__ import annotations

import math

from .execution_kernel import ExecutionError


def _fail(code, message):
    raise ExecutionError("authoring_lane_" + code, message)


def lane_ref(waypoint):
    return {"roadId": str(waypoint.road_id), "laneId": waypoint.lane_id}


def _angle(first, second):
    return abs((first - second + 180.) % 360. - 180.)


class NativeLaneChange:
    def __init__(self, world, carla, target_lane, *, guard):
        self.world, self.carla, self.guard = world, carla, guard
        self.target_lane = dict(target_lane)
        self.origin_lane = None
        self.direction = None
        self.started_frame = self.last_frame = None
        self.stable_frames = 0
        self.completed = False
        self._native_target = None
        self._native_target_frame = None
        self._transition_observation = None

    def _transition_waypoint(self,state):
        if self.origin_lane is None:
            _fail("transition_unbound", "未绑定原生源车道时不能投影恢复换道目标")
        native_map=self.world.get_map()
        location=self.carla.Location(**{key:state[key] for key in "xyz"})
        candidate=native_map.get_waypoint(location,project_to_road=True,lane_type=self.carla.LaneType.Driving)
        self._driving(candidate)
        if lane_ref(candidate) not in (self.origin_lane,self.target_lane):
            _fail("transition_outside", "投影候选不属于冻结源/目标两条车道，禁止吸附其他道路")
        if lane_ref(candidate)==self.origin_lane:
            source=candidate
        else:
            opposite="get_right_lane" if self.direction=="Left" else "get_left_lane"
            source=getattr(candidate,opposite)()
        if source is None or lane_ref(source)!=self.origin_lane:
            _fail("transition_source_missing", "换道过渡未确认同一原生源车道")
        direction,target=self._adjacent(source)
        if direction!=self.direction or lane_ref(target)!=self.target_lane:
            _fail("transition_topology_changed", "换道过渡的原生两车道邻接或标线许可已变化")
        corridors=[]
        for waypoint in (source,target):
            self._driving(waypoint)
            yaw=math.radians(waypoint.transform.rotation.yaw)
            dx=state["x"]-waypoint.transform.location.x
            dy=state["y"]-waypoint.transform.location.y
            lateral=abs(-dx*math.sin(yaw)+dy*math.cos(yaw))
            longitudinal=abs(dx*math.cos(yaw)+dy*math.sin(yaw))
            heading_error=_angle(state["yawDeg"],waypoint.transform.rotation.yaw)
            corridors.append({"lane":lane_ref(waypoint),"lateralDistanceM":lateral,
                "longitudinalResidualM":longitudinal,"halfWidthM":waypoint.lane_width*.5,
                "headingErrorDeg":heading_error,
                "inside":lateral<=waypoint.lane_width*.5+1e-6 and longitudinal<=waypoint.lane_width*.5 and heading_error<=45.})
        if not any(row["inside"] for row in corridors):
            _fail("transition_outside", "车辆超出冻结两条原生车道宽度并集或航向走廊："+str(corridors))
        self._transition_observation={"source":"native-frozen-two-lane-union","originLane":dict(self.origin_lane),
            "targetLane":dict(self.target_lane),"candidateLane":lane_ref(candidate),"corridors":corridors,
            "exactLaneMembership":False,"completionClaimed":False}
        return candidate

    def _waypoint(self, state):
        self.guard()
        waypoint = self.world.get_map().get_waypoint(
            self.carla.Location(**{key: state[key] for key in "xyz"}), project_to_road=False)
        self._transition_observation=None
        try:
            if waypoint is None and self.origin_lane is not None:
                return self._transition_waypoint(state)
            self._driving(waypoint)
        except ExecutionError as exc:
            detail={"phase":"actor-current-lane","state":dict(state),"expectedTargetLane":dict(self.target_lane),
                "originLane":self.origin_lane,"nativeWaypoint":None if waypoint is None else {
                    **lane_ref(waypoint),"isJunction":waypoint.is_junction,"laneType":str(waypoint.lane_type),
                    "laneWidthM":waypoint.lane_width}}
            raise ExecutionError(exc.code,str(exc)+" "+str(detail)) from exc
        return waypoint

    def _driving(self, waypoint):
        driving = getattr(getattr(self.carla, "LaneType", None), "Driving", None)
        if (waypoint is None or driving is None or waypoint.lane_type != driving
                or waypoint.is_junction is not False
                or not math.isfinite(waypoint.lane_width) or waypoint.lane_width <= 0):
            _fail("unavailable", "变道只接受有明确宽度、非路口的原生行车道")
        if not all(math.isfinite(value) for value in (
                waypoint.transform.location.x,waypoint.transform.location.y,waypoint.transform.location.z,
                waypoint.transform.rotation.yaw)):
            _fail("unavailable", "原生车道几何包含非有限值")

    def _adjacent(self, current):
        candidates = []
        for direction, getter in (("Left", "get_left_lane"), ("Right", "get_right_lane")):
            target = getattr(current, getter)()
            if target is not None and lane_ref(target) == self.target_lane:
                candidates.append((direction, target))
        if len(candidates) != 1:
            _fail("not_adjacent", "冻结目标必须是当前原生车道的唯一相邻车道")
        direction, target = candidates[0]
        self._driving(target)
        if _angle(current.transform.rotation.yaw, target.transform.rotation.yaw) > 45:
            _fail("opposite_direction", "禁止跨入反向行车道")
        lane_change = getattr(self.carla, "LaneChange", None)
        allowed = {getattr(lane_change, direction, None), getattr(lane_change, "Both", None)} - {None}
        marking = getattr(current, "left_lane_marking" if direction == "Left" else "right_lane_marking", None)
        if (not allowed or current.lane_change not in allowed
                or marking is None or marking.lane_change not in allowed):
            _fail("prohibited", "原生车道及边线不允许此方向变道")
        return direction, target

    def target(self, state, frame):
        current = self._waypoint(state)
        if self.origin_lane is None:
            if lane_ref(current) == self.target_lane:
                _fail("already_target", "变道起点已经处于冻结目标车道，不能制造完成事件")
            self.direction, target = self._adjacent(current)
            self.origin_lane, self.started_frame = lane_ref(current), frame
        elif lane_ref(current) == self.target_lane:
            target = current
        elif lane_ref(current) == self.origin_lane:
            direction, target = self._adjacent(current)
            if direction != self.direction:
                _fail("topology_changed", "变道期间原生车道拓扑发生变化")
        else:
            _fail("unexpected_lane", "车辆离开冻结起点及目标车道，禁止猜测路线")
        # A short, unambiguous native target keeps the controller on the legal
        # adjacent lane. Forks, junctions and lane endings fail before a write.
        lookahead = max(3., min(15., state["speedMps"] * 1.5))
        options = [point for point in target.next(lookahead) if lane_ref(point) == self.target_lane]
        if len(options) != 1:
            _fail("route_ambiguous", "原生目标车道前方没有唯一可达路线")
        point = options[0]
        try:
            self._driving(point)
        except ExecutionError as exc:
            raise ExecutionError(exc.code,str(exc)+" phase=target-next " + str({**lane_ref(point),
                "isJunction":point.is_junction,"laneType":str(point.lane_type),"lookaheadM":lookahead})) from exc
        self._native_target,self._native_target_frame = point,frame
        return {key: float(getattr(point.transform.location, key)) for key in "xyz"}

    def native_target(self,frame):
        self.guard()
        if self._native_target is None or self._native_target_frame != frame:
            _fail("target_unconfirmed", "原生控制目标必须来自本帧已验证的唯一相邻车道路径")
        if lane_ref(self._native_target) != self.target_lane:
            _fail("target_changed", "原生控制目标车道身份发生变化")
        self._driving(self._native_target)
        return self._native_target

    def observe(self, state, frame):
        if self.started_frame is None or frame != (self.last_frame if self.last_frame is not None else self.started_frame) + 1:
            _fail("frame_changed", "变道完成只能使用连续原生确认帧")
        current = self._waypoint(state)
        ref = lane_ref(current)
        if ref not in (self.origin_lane, self.target_lane):
            _fail("unexpected_lane", "确认帧车辆位于未授权车道")
        centre = current.transform.location
        centre_error = math.hypot(state["x"] - centre.x, state["y"] - centre.y)
        heading_error = _angle(state["yawDeg"], current.transform.rotation.yaw)
        aligned = (self._transition_observation is None and ref == self.target_lane and centre_error <= min(.5, current.lane_width * .15)
                   and heading_error <= 5.)
        self.stable_frames = self.stable_frames + 1 if aligned else 0
        newly_completed = not self.completed and self.stable_frames >= 3
        self.completed = self.completed or newly_completed
        self.last_frame = frame
        return {"targetLane": dict(self.target_lane), "observedLane": ref,
                "centreErrorM": centre_error, "headingErrorDeg": heading_error,
                "stableFrames": self.stable_frames, "completed": self.completed,
                "newlyCompleted": newly_completed}
