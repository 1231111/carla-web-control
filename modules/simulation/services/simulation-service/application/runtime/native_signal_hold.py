"""Bounded per-controller signal timing custody; never freeze a light group."""
from copy import deepcopy
import math

from .execution_kernel import ExecutionError
from .native_signal_binding import frozen, state_name

STATES=("red","green","yellow")


def _fail(message):
    raise ExecutionError("native_signal_hold_unconfirmed",message)


def read_timings(actor):
    result={}
    for state in STATES:
        reader=getattr(actor,"get_"+state+"_time",None)
        writer=getattr(actor,"set_"+state+"_time",None)
        if not callable(reader) or not callable(writer):_fail("原生信号灯缺少逐状态时长set/get，禁止假定可保持")
        value=reader()
        if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=86400:
            _fail("原生信号灯时长不可读或超出预算")
        result[state]=float(value)
    return result


def timing_manifest(actor):
    readers=("get_opendrive_id","get_pole_index","get_group_traffic_lights")
    if any(not callable(getattr(actor,name,None)) for name in readers):
        _fail("原生信号灯缺少控制器/组目录读接口")
    group=list(actor.get_group_traffic_lights())
    if not group or len(group)>64 or actor.id not in {peer.id for peer in group}:
        _fail("原生信号灯组目录缺失选中对象或超过预算")
    rows=[]
    for peer in sorted(group,key=lambda value:value.id):
        if peer.type_id!="traffic.traffic_light" or peer.is_alive is not True:_fail("原生信号灯组包含身份不符对象")
        rows.append({"nativeActorId":int(peer.id),"openDriveId":str(peer.get_opendrive_id()),
            "poleIndex":int(peer.get_pole_index()),"timings":read_timings(peer)})
    return {"openDriveId":str(actor.get_opendrive_id()),"poleIndex":int(actor.get_pole_index()),"group":rows}


class NativeSignalHold:
    def __init__(self,spec,manifest,world,carla,guard):
        self.spec,self.world,self.carla,self.guard=spec,world,carla,guard
        self.actor=world.get_actor(spec["nativeBinding"]["nativeActorId"])
        self.before=deepcopy(manifest)
        self.expected={row["nativeActorId"]:deepcopy(row["timings"]) for row in manifest["group"]}
        self.original=deepcopy(self.expected)
        self.group_ids=set(self.expected)
        if self.actor.id not in self.group_ids or timing_manifest(self.actor)!=manifest:
            _fail("冻结原生灯组/控制器或时长目录与当前源不一致")
        self.before_frozen={identity:frozen(self.world.get_actor(identity)) for identity in self.group_ids}
        self.written=False;self.pending=None;self.requests=[];self.restoration_requested=False
        self.prepared_horizon=None

    def _identity(self):
        self.guard()
        actor=self.world.get_actor(self.actor.id)
        if actor is None or actor.is_alive is not True or actor.type_id!="traffic.traffic_light":_fail("保持事务信号灯身份变化")
        current=timing_manifest(actor)
        if ({row["nativeActorId"] for row in current["group"]}!=self.group_ids
                or current["openDriveId"]!=self.before["openDriveId"] or current["poleIndex"]!=self.before["poleIndex"]):
            _fail("保持事务灯组或控制器目录已变化")
        return actor

    def diagnostics(self,requested=None):
        actor=self._identity()
        elapsed=actor.get_elapsed_time()
        if type(elapsed) not in (int,float) or not math.isfinite(elapsed) or elapsed<0:_fail("原生信号灯阶段elapsed不可读")
        return {"nativeActorId":actor.id,"requestedState":requested,
            "observedState":state_name(self.carla,actor.get_state()),"elapsedTimeS":float(elapsed),
            "timings":read_timings(actor),"frozen":frozen(actor)}

    def request(self,state,remaining,snapshot,event_id):
        actor=self._identity()
        if state not in STATES or not math.isfinite(remaining) or not 0<remaining<=86400:_fail("保持状态或剩余时间无效")
        before=self.diagnostics(state)
        horizon=before["elapsedTimeS"]+remaining+.1
        if horizon>86400:_fail("原生灯保持horizon超过预算")
        intended={key:max(self.expected[actor.id][key],horizon) for key in STATES}
        changed=False
        for key in STATES:
            if intended[key]>self.expected[actor.id][key]+1e-6:
                self.guard();getattr(actor,"set_"+key+"_time")(intended[key]);changed=True;self.written=True
        self.expected[actor.id]=intended
        self.pending={"schemaVersion":"aw-hil.native-signal-hold/1","eventId":event_id,"nativeActorId":actor.id,
            "inputFrameId":snapshot.frame,"expectedReadbackFrameId":snapshot.frame+1,"requestedState":state,
            "remainingS":remaining,"elapsedBeforeS":before["elapsedTimeS"],"holdHorizonS":horizon,
            "requestedTimings":deepcopy(intended),"timingWritten":changed,"freezeWritten":False,
            "otherGroupStatesWritten":False,"nativePhaseResetClaimed":False,"confirmed":False}
        return deepcopy(self.pending)

    def request_preparation_horizon(self,duration):
        """Protect the controller's unknown internal phase before formal frames."""
        actor=self._identity();before=self.diagnostics()
        if not math.isfinite(duration) or not 0<duration<=86400:_fail("准备保持时长无效")
        horizon=before["elapsedTimeS"]+duration+.1
        if horizon>86400:_fail("准备保持horizon超过预算")
        intended={key:max(self.expected[actor.id][key],horizon) for key in STATES}
        for key,target in intended.items():
            if target>self.expected[actor.id][key]+1e-6:
                self.guard();getattr(actor,"set_"+key+"_time")(target);self.written=True
        self.expected[actor.id]=intended
        self.prepared_horizon={"schemaVersion":"aw-hil.native-signal-timing-preparation/1",
            "nativeActorId":actor.id,"actualElapsedBeforeS":before["elapsedTimeS"],"plannedSceneDurationS":duration,
            "requestedHorizonS":horizon,"requestedTimings":deepcopy(intended),"timingWritten":self.written,
            "otherGroupStatesWritten":False,"freezeWritten":False,"elapsedPhaseRestored":False}

    def confirm_preparation_horizon(self,snapshot):
        actor=self._identity()
        current=timing_manifest(actor)
        for peer in current["group"]:
            if any(not math.isclose(peer["timings"][key],value,rel_tol=1e-6,abs_tol=1e-6)
                   for key,value in self.expected[peer["nativeActorId"]].items()):
                _fail("原生信号灯准备horizon未匹配或影响同组其他head")
        return {**deepcopy(self.prepared_horizon),"confirmed":True,"readbackFrameId":snapshot.frame,
            "actual":self.diagnostics(),"groupTimingReadback":current["group"]}

    def confirm(self,snapshot):
        if self.pending is None:return None
        if snapshot.frame!=self.pending["expectedReadbackFrameId"]:_fail("原生灯保持必须在下一唯一确认帧读回")
        observed=self.diagnostics(self.pending["requestedState"])
        group=timing_manifest(self.actor)["group"]
        unexpected=[]
        for row in group:
            identity=row["nativeActorId"]
            for key,target in self.expected[identity].items():
                if not math.isclose(row["timings"][key],target,rel_tol=1e-6,abs_tol=1e-6):
                    unexpected.append({"nativeActorId":identity,"state":key,"expected":target,"observed":row["timings"][key]})
            if frozen(self.world.get_actor(identity))!=self.before_frozen[identity]:_fail("保持期间原生组灯冻结标志被外部改变")
        if unexpected:_fail("原生灯保持改变了未声明的组timing或有效值未确认："+str(unexpected))
        if observed["observedState"]!=self.pending["requestedState"]:
            _fail("原生灯保持状态回读不符："+str(observed))
        receipt={**deepcopy(self.pending),"confirmed":True,"readbackFrameId":snapshot.frame,
            "simTimeSec":snapshot.timestamp.elapsed_seconds,"actual":observed,"groupTimingReadback":group}
        self.requests.append(receipt);self.pending=None
        return receipt

    def request_restore(self):
        self._identity()
        for identity in sorted(self.group_ids):
            actor=self.world.get_actor(identity);actual=read_timings(actor)
            for key,target in self.original[identity].items():
                if not math.isclose(actual[key],target,rel_tol=1e-6,abs_tol=1e-6):
                    self.guard();getattr(actor,"set_"+key+"_time")(target)
        self.restoration_requested=True

    def confirm_restore(self,snapshot):
        self._identity()
        if not self.restoration_requested:_fail("未请求恢复灯组timing")
        observed=timing_manifest(self.actor)
        for row in observed["group"]:
            if any(not math.isclose(row["timings"][key],target,rel_tol=1e-6,abs_tol=1e-6)
                   for key,target in self.original[row["nativeActorId"]].items()):_fail("灯组原timing在确认恢复帧未匹配")
        return {"schemaVersion":"aw-hil.native-signal-timing-custody/1","nativeActorId":self.actor.id,
            "before":deepcopy(self.before),"restored":observed,"timingWritten":self.written,
            "timingsRestored":True,"nativeRestoreFrame":snapshot.frame,"freezeWritten":False,
            "otherGroupStatesWritten":False,"elapsedPhaseRestored":False,
            "phaseRestorationReason":"native SDK exposes no elapsed-phase setter; elapsed state was not fabricated"}
