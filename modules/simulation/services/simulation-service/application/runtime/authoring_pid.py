"""Pure explicit-route adapter for the existing official low-speed PID baseline.

It neither applies controls nor advances time. The owning simulation runtime
alone dispatches its output; this is a functional ground-truth traffic baseline,
not a tested perception/planning algorithm or a calibrated dynamics model.
"""
from __future__ import annotations

from copy import deepcopy
import math

from .authoring_run_contract_v1 import AUTHORING_TOLERANCES
from .execution_kernel import ExecutionError
from .pid_baseline import official_pid_parameters, resolve_official_controller

MAX_SPEED_KMH = 10.  # Existing baseline admission, not a new tuning parameter.


def _number(value):
    return type(value) in (int,float) and math.isfinite(value)


class AuthoringPID:
    def __init__(self,world,actor,spec,*,controller_type,source_sha):
        speeds=[spec["speedMps"]]+[row["speedMps"] for row in spec.get("behaviors",[]) if row.get("speedMps") is not None]
        if any(not _number(value) or not 0<=value*3.6<=MAX_SPEED_KMH for value in speeds):
            raise ExecutionError("authoring_pid_speed_unsupported","交通车辆超出既有官方PID基准0至10千米/小时范围")
        if spec["role"]=="ego" or spec["kind"]!="vehicle" or len(spec.get("route",[]))<2:
            raise ExecutionError("authoring_pid_invalid_actor","纯交通PID只接受有明确路线的非主车车辆")
        self.world,self.actor,self.spec=world,actor,deepcopy(spec)
        self.source_sha=source_sha
        self._world_id=world.id
        self._last_frame=None
        self._closed=self._failed=False
        self._controller=controller_type(actor,**official_pid_parameters())

    def step(self,snapshot,targetSpeed,routeTarget):
        if self._closed or self._failed:
            raise ExecutionError("authoring_pid_unavailable","交通PID已关闭或先前决策失败")
        try:
            return self._step(snapshot,targetSpeed,routeTarget)
        except BaseException:
            self._failed=True
            raise

    def step_native_waypoint(self,snapshot,speed,waypoint,target_lane):
        """Use an already verified native adjacent.next waypoint without reprojection."""
        if self._closed or self._failed:
            raise ExecutionError("authoring_pid_unavailable","交通PID已关闭或先前决策失败")
        try:
            if (waypoint is None or {"roadId":str(waypoint.road_id),"laneId":waypoint.lane_id} != target_lane
                    or getattr(waypoint,"is_junction",True) is not False):
                raise ExecutionError("authoring_pid_native_lane_identity","原生换道目标身份与本帧冻结邻道不同")
            target={key:float(getattr(waypoint.transform.location,key)) for key in "xyz"}
            return self._step(snapshot,speed,target,native_waypoint=waypoint)
        except BaseException:
            self._failed=True
            raise

    def _step(self,snapshot,speed,target,native_waypoint=None):
        if (not _number(speed) or not 0<=speed*3.6<=MAX_SPEED_KMH or type(target) is not dict
                or set(target)!={"x","y","z"} or not all(_number(v) for v in target.values())):
            raise ExecutionError("authoring_pid_target_invalid","交通速度或显式路线目标无效")
        frame=getattr(snapshot,"frame",None)
        if (type(frame) is not int or frame<0 or self.world.id!=self._world_id
                or self.world.get_snapshot().frame!=frame or snapshot.find(self.actor.id) is None
                or self._last_frame is not None and frame!=self._last_frame+1):
            raise ExecutionError("authoring_pid_frame_changed","交通PID必须使用当前唯一确认帧且不能重复决策")
        if native_waypoint is None:
            location_type=type(self.actor.get_transform().location)
            waypoint=self.world.get_map().get_waypoint(location_type(**target),project_to_road=False)
        else:
            waypoint=native_waypoint
        if waypoint is None:
            raise ExecutionError("authoring_pid_route_unavailable","显式路线目标不在可复读原生车道上")
        position=waypoint.transform.location
        if any(not _number(getattr(position,key,None)) or abs(getattr(position,key)-target[key])>AUTHORING_TOLERANCES["positionM"] for key in "xyz"):
            raise ExecutionError("authoring_pid_route_projection","原生目标与显式路线点不同，不能静默吸附或猜分岔")
        control=self._controller.run_step(speed*3.6,waypoint)
        if self.world.get_snapshot().frame!=frame:
            raise ExecutionError("authoring_pid_foreign_tick","交通PID决策期间世界被其他写者推进")
        if any(not _number(getattr(control,key,None)) or not low<=getattr(control,key)<=1 for key,low in (("throttle",0),("brake",0),("steer",-1))):
            raise ExecutionError("authoring_pid_invalid_control","官方PID输出非有限或越界控制")
        self._last_frame=frame
        return control

    def close(self):
        self._closed=True

    def evidence(self):
        return {"runtime":"aw-hil.authoring-official-pid/1","implementationSha256":self.source_sha,
                "parameters":official_pid_parameters(),"inputSource":"native-actor-and-explicit-route-ground-truth",
                "maxTargetSpeedKmh":MAX_SPEED_KMH,"physicalAccuracyVerified":False,"productionAccepted":False}


def authoring_pid_factory(carla_root):
    controller_type,source_sha=resolve_official_controller(carla_root)
    def build(world,actor,spec):
        return AuthoringPID(world,actor,spec,controller_type=controller_type,source_sha=source_sha)
    return build
