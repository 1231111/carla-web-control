"""Explicitly borrow one frozen map traffic light; never spawn/destroy/freeze it."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import math

from .execution_kernel import ExecutionError
from .authoring_run_contract_v1 import AUTHORING_TOLERANCES


def _fail(reason):
    raise ExecutionError("authoring_native_signal_binding",reason)


def frozen(actor):
    value = getattr(actor,"is_frozen",None)
    result = value() if callable(value) else value
    if type(result) is not bool:
        _fail("原生交通灯冻结状态不可读")
    return result


def state_name(carla,value):
    return next((name.lower() for name in ("Red","Yellow","Green","Off")
                 if getattr(carla.TrafficLightState,name,None)==value),None)


class NativeSignalBinding:
    def __init__(self,spec,world,carla,guard):
        self.spec,self.world,self.carla,self.guard = spec,world,carla,guard
        binding = spec["nativeBinding"]
        self.guard()
        native_map = world.get_map()
        if (spec["kind"]!="traffic-light" or str(world.id)!=binding["worldId"]
                or native_map.name!=binding["nativeMapName"]
                or sha256(native_map.to_opendrive().encode()).hexdigest()!=binding["opendriveSha256"]):
            _fail("冻结交通灯的世界、地图或道路摘要变化")
        self.actor = world.get_actor(binding["nativeActorId"])
        self._identity()
        pose = self.actor.get_transform()
        expected=spec["pose"]
        if (math.dist([pose.location.x,pose.location.y,pose.location.z],
                      [expected["x"],-expected["y"],expected["z"]])>AUTHORING_TOLERANCES["positionM"]
                or abs(math.remainder(pose.rotation.yaw+expected["yawDeg"],360))>AUTHORING_TOLERANCES["yawDeg"]):
            _fail("原生交通灯位姿与冻结场景不同，禁止自动挑选附近交通灯")
        self.before_state=self.actor.get_state()
        self.before_name=state_name(carla,self.before_state)
        self.before_frozen=frozen(self.actor)
        if self.before_name is None:
            _fail("原生交通灯状态枚举无法精确映射")
        self.before_pose=deepcopy(expected)
        self.restored=False

    def _identity(self):
        self.guard()
        actual=self.world.get_actor(self.spec["nativeBinding"]["nativeActorId"])
        if (actual is None or self.actor is None or actual.id!=self.actor.id
                or actual.type_id!="traffic.traffic_light" or actual.is_alive is not True
                or not callable(getattr(actual,"get_state",None)) or not callable(getattr(actual,"set_state",None))):
            _fail("原生交通灯身份、存活或set/get接口不匹配")
        return self.actor

    def receipt(self):
        return {"schemaVersion":"aw-hil.native-signal-custody/1","binding":deepcopy(self.spec["nativeBinding"]),
                "beforeState":self.before_name,"beforeFrozen":self.before_frozen,
                "poseENU":deepcopy(self.before_pose),"ownership":"borrowed-map-actor",
                "destroyAllowed":False,"freezeWritten":False}

    def request_restore(self):
        actor=self._identity()
        if frozen(actor)!=self.before_frozen:
            _fail("借用灯的冻结状态被外部改变；禁止对整组灯调用freeze修复")
        actor.set_state(self.before_state)
        return {"requestedState":self.before_name,"readbackConfirmed":False,"freezeWritten":False}

    def confirm_restore(self):
        actor=self._identity()
        if actor.get_state()!=self.before_state or frozen(actor)!=self.before_frozen:
            _fail("借用交通灯原状态在同一确认原生恢复帧未匹配；原生计时器变化不可冒充恢复")
        self.restored=True
        return {**self.receipt(),"stateRestored":True,"readbackState":self.before_name,
                "frozenRestored":True,"alive":actor.is_alive,"destroyed":False}

    def restore(self, advance=None):
        if not callable(advance):
            _fail("借用灯恢复必须由唯一WorldClock推进确认，不能立即读旧缓存")
        self.request_restore()
        advance()
        return self.confirm_restore()
