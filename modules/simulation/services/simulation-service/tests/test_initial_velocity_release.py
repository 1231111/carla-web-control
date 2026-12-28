"""Native-interface timing fixture, not CARLA physics or formal Run evidence."""
from copy import deepcopy
import math
from types import MethodType,SimpleNamespace as NS

import pytest

from application.runtime.actor_scheduler import ActorScheduler
from application.runtime.authoring_transaction import AuthoringTransaction,role_name
from application.runtime.execution_kernel import ExecutionError
from application.runtime.official_scene_contract import build_official_scene_plan
from tests.test_official_native_source import fixture
from tests.test_authoring_transaction import CARLA

EGO="actor-e63415dd-2e35-4047-8819-84c5160c3373"
NPC="actor-9ac5caca-4f2b-49b9-87aa-1fd9ff3ac10a"


def delayed_native_fixture(*,reject_release=False,ignore_velocity=False,initial_speed=2.):
    world,old,source=fixture();doc=deepcopy(old["document"])
    doc["actors"][0]["id"]=EGO
    npc=deepcopy(doc["actors"][0]);npc.update(id=NPC,role="traffic",name="nonzero initial NPC",speedMps=initial_speed)
    npc["pose"]["x"]+=20.
    npc["route"]=[{key:npc["pose"][key] for key in "xyz"},
        {**{key:npc["pose"][key] for key in "xyz"},"x":npc["pose"]["x"]+20.}]
    doc["actors"].append(npc)
    plan=build_official_scene_plan("private-initial-speed","private-initial-speed-v1",doc,source)
    world.plan=plan;world.ego.attributes["role_name"]=role_name(plan,EGO)
    setters=[];release_requests=[]
    def install(actor):
        def apply_control(self,control):
            world.writes.append(("queued-control",self.id))
            self.pending_control=deepcopy(control)
            if control.brake==0.:release_requests.append(self.id)
        def set_velocity(self,value):
            setters.append({"nativeActorId":self.id,"controlBrakeAtSetter":self.control.brake})
            if not ignore_velocity:self.pending_velocity=deepcopy(value)
        def step(self):
            # Separate command ACK from state committed at the stream frame.
            if self.pending_velocity is not None:
                self.velocity=deepcopy(self.pending_velocity);self.pending_velocity=None
            speed=math.sqrt(sum(getattr(self.velocity,key)**2 for key in "xyz"))
            if self.control.brake and speed:
                remaining=max(0.,speed-.5)
                self.velocity=NS(**{key:getattr(self.velocity,key)*remaining/speed for key in "xyz"})
            for key in "xyz":setattr(self.pose.location,key,getattr(self.pose.location,key)+getattr(self.velocity,key)*.05)
            pending=getattr(self,"pending_control",None)
            if pending is not None:
                if not(reject_release and pending.brake==0.):self.control=pending
                self.pending_control=None
        actor.apply_control=MethodType(apply_control,actor)
        actor.set_target_velocity=MethodType(set_velocity,actor)
        actor.step=MethodType(step,actor)
        return actor
    install(world.ego);spawn=world.try_spawn_actor
    world.try_spawn_actor=lambda blueprint,pose:install(spawn(blueprint,pose))
    baseline=lambda *_:NS(step=lambda *_:CARLA.VehicleControl(throttle=0.,brake=0.,steer=0.))
    guard=lambda:None
    tx=AuthoringTransaction(plan,world=world,carla=CARLA,guard=guard,scheduler=ActorScheduler(guard,CARLA),
        clock=NS(advance=world.advance),native_version="1.0.0",baseline_factory=baseline)
    return tx,world,plan,setters,release_requests


def test_nonzero_initial_speed_waits_for_confirmed_release_before_velocity_write():
    tx,world,plan,setters,releases=delayed_native_fixture();original=deepcopy(plan)
    prepared=tx.prepare(world.ego)
    try:
        assert setters and all(row["controlBrakeAtSetter"]==0. for row in setters)
        assert releases and tx.plan==original
        npc=next(row for row in prepared["actors"] if row["actorId"]==NPC)
        assert npc["speedMps"]==pytest.approx(2.)
        released=next(row for row in prepared["preparationSteps"] if row["phase"]=="initial-vehicle-controls-released")
        initial=next(row for row in prepared["preparationSteps"] if row["phase"]=="initial-speed-readback")
        assert released["nativeControlReadbackConfirmed"] is True
        assert initial["frameId"]==released["frameId"]+1 and initial["complete"] is True
        assert initial["actors"][NPC]["observed"]["speedMps"]==pytest.approx(2.)
        assert initial["actors"][NPC]["requestedSpeedMps"]==2.
        assert initial["formalExamFrame"] is False and released["formalExamFrame"] is False
    finally:assert tx.close()["restored"]


def test_release_ack_without_native_release_readback_blocks_before_target_velocity():
    tx,world,_,setters,_=delayed_native_fixture(reject_release=True)
    with pytest.raises(ExecutionError) as error:tx.prepare(world.ego)
    assert error.value.code=="authoring_control_mismatch"
    assert setters==[]
    released=next(row for row in error.value.authoringPreparation["preparationSteps"] if row["phase"]=="initial-vehicle-controls-released")
    assert released["nativeControlReadbackConfirmed"] is False
    assert tx.close()["restored"]


def test_ignored_target_velocity_still_fails_exact_original_speed_tolerance_with_measured_record():
    tx,world,plan,_,_=delayed_native_fixture(ignore_velocity=True)
    with pytest.raises(ExecutionError) as error:tx.prepare(world.ego)
    assert error.value.code=="authoring_initial_speed_mismatch"
    initial=next(row for row in error.value.authoringPreparation["preparationSteps"] if row["phase"]=="initial-speed-readback")
    assert initial["complete"] is False and initial["readbackTolerances"]["initialSpeedMps"]==.05
    assert initial["actors"][NPC]["observed"]["speedMps"]==0.
    assert initial["actors"][NPC]["requestedSpeedMps"]==plan["document"]["actors"][1]["speedMps"]==2.
    assert tx.close()["restored"]
