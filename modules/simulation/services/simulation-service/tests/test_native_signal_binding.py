"""Official map light borrowing protocol; no real engine or asset qualification."""
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace as NS

import pytest

from application.runtime.native_signal_binding import NativeSignalBinding
from application.runtime.execution_kernel import ExecutionError


def fixture():
    state={"value":"Green","frozen":False}
    writes=[]
    actor=NS(id=22,type_id="traffic.traffic_light",is_alive=True,
        get_state=lambda:state["value"],is_frozen=lambda:state["frozen"],
        get_transform=lambda:NS(location=NS(x=1.,y=-2.,z=3.),rotation=NS(yaw=-30.)))
    def set_state(value):writes.append(value);state["value"]=value
    actor.set_state=set_state
    world=NS(id=123,get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road"),
        get_actor=lambda identity:actor if identity==22 else None)
    spec={"kind":"traffic-light","pose":{"x":1.,"y":2.,"z":3.,"yawDeg":30.},
        "nativeBinding":{"schemaVersion":"aw-hil.native-actor-binding/1","nativeActorId":22,
            "worldId":"123","nativeMapName":"TownFixture","opendriveSha256":sha256(b"fixture-road").hexdigest()}}
    carla=NS(TrafficLightState=NS(Red="Red",Yellow="Yellow",Green="Green",Off="Off"))
    return spec,world,carla,actor,state,writes


def test_borrow_only_exact_actor_and_restore_without_destroy_or_freeze():
    spec,world,carla,actor,state,writes=fixture()
    borrowed=NativeSignalBinding(spec,world,carla,lambda:None)
    assert borrowed.actor is actor and writes==[]
    assert borrowed.receipt()["beforeState"]=="green"
    actor.set_state("Red")
    restored=borrowed.restore(lambda:None)
    assert state["value"]=="Green" and writes==["Red","Green"]
    assert restored["stateRestored"] and restored["frozenRestored"]
    assert restored["destroyed"] is False and restored["freezeWritten"] is False


@pytest.mark.parametrize("field,value",[("worldId","other"),("nativeActorId",23),("nativeMapName","other"),("opendriveSha256","0"*64)])
def test_changed_binding_is_rejected_without_a_write(field,value):
    spec,world,carla,_,_,writes=fixture();spec["nativeBinding"][field]=value
    with pytest.raises(ExecutionError):NativeSignalBinding(spec,world,carla,lambda:None)
    assert writes==[]


def test_shifted_pose_or_external_freeze_never_retargets_or_group_freezes():
    spec,world,carla,actor,state,writes=fixture();spec["pose"]["x"]+=.1
    with pytest.raises(ExecutionError):NativeSignalBinding(spec,world,carla,lambda:None)
    spec,world,carla,actor,state,writes=fixture();borrowed=NativeSignalBinding(spec,world,carla,lambda:None)
    state["frozen"]=True
    with pytest.raises(ExecutionError):borrowed.restore(lambda:None)
    assert writes==[]


def test_replaced_actor_and_revoked_owner_fail_before_restoration_write():
    spec,world,carla,actor,state,writes=fixture();lease={"valid":True}
    def guard():
        if not lease["valid"]:raise RuntimeError("lease revoked")
    borrowed=NativeSignalBinding(spec,world,carla,guard);lease["valid"]=False
    with pytest.raises(RuntimeError,match="lease revoked"):borrowed.restore(lambda:None)
    assert writes==[]


def test_restore_requires_owned_confirmation_frame_and_preserves_timer_or_state_drift_failure():
    spec,world,carla,actor,state,writes=fixture()
    borrowed=NativeSignalBinding(spec,world,carla,lambda:None)
    with pytest.raises(ExecutionError,match="唯一WorldClock"):
        borrowed.restore()
    assert writes==[]
    actor.set_state("Red")
    def timer_advanced():state["value"]="Yellow"
    with pytest.raises(ExecutionError,match="计时器变化"):
        borrowed.restore(timer_advanced)
    assert borrowed.restored is False and writes==["Red","Green"]


def test_cached_get_state_does_not_prove_restoration_until_the_owned_frame_advanced():
    spec,world,carla,actor,state,writes=fixture()
    borrowed=NativeSignalBinding(spec,world,carla,lambda:None)
    state["value"]="Red"
    pending=[]
    actor.set_state=lambda value:pending.append(value)
    def advance():
        assert state["value"]=="Red" and pending==["Green"]
        state["value"]=pending.pop()
    result=borrowed.restore(advance)
    assert result["stateRestored"] and state["value"]=="Green"
