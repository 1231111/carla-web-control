"""Explicit native-interface substitutes; no CARLA client, process or network.

These tests verify ownership, commands and fault handling, not model physics.
"""
from copy import deepcopy
from hashlib import sha256
import json
import math
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from application.runtime.actor_scheduler import ActorScheduler
from application.runtime.authoring_run_contract_v1 import AUTHORING_SUPPORT, plan_hash
from application.runtime.authoring_schema_v1 import ActorAsset, SceneDocument
from application.runtime.authoring_transaction import AuthoringTransaction, role_name
from application.runtime.execution_kernel import ExecutionError
from application.runtime.native_scene import WEATHER_REQUIRED
from tests.test_native_dynamics import physics


def utf8_hash(value):
    return sha256(json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def make_plan(*, pedestrian=False, vehicle=False, static=False):
    reference={"resourceId":"dyn-fixture","resourceVersion":1,"resourceType":"vehicle"}
    config={"model":"tesla-model3","nativePhysics":{"schemaVersion":"aw-hil.native-dynamics/2",
            "blueprintId":"vehicle.tesla.model3","targetCarlaVersion":"1.0","source":"隔离协议测试非标定",
            "params":{"massKg":1600.}}}
    size={"lengthM":4.,"widthM":2.,"heightM":1.5}
    asset={"schemaVersion":"aw-hil.actor-asset/1","assetId":"car-fixture","version":1,"kind":"vehicle",
           "blueprintId":"vehicle.tesla.model3","name":"隔离测试车辆","dimensions":size,
           "collision":{"shape":"box","dimensions":size,"center":{"x":0.,"y":0.,"z":.75}},
           "physics":[{"key":key,"source":"隔离测试","effect":"unavailable","reason":"未接入","unit":"未接入"}
                      for key in ("wheelWidthM","corneringStiffness","springRate","suspensionDampingRatio")],
           "license":{"name":"仅隔离测试","reference":"test_authoring_transaction.py"},
           "source":{"fileName":"fixture.glb","sha256":"2"*64,"origin":"显式测试夹具"},"dynamicsProfile":reference}
    basis={"forward":[1.,0.,0.],"left":[0.,1.,0.],"up":[0.,0.,1.],"origin":[0.,0.,0.]}
    frame={"schemaVersion":"aw-hil.actor-frame/1","glbSha256":"2"*64,"unit":"m","handedness":"right",
           "glb":deepcopy(basis),"collision":deepcopy(basis),"engineVerified":False,
           "source":{"method":"manual-review","reference":"隔离测试坐标声明非真实模型审核"}}
    def row(value):
        value=ActorAsset.model_validate(value).model_dump(mode="json",exclude_none=True)
        return {"assetId":value["assetId"],"version":1,"config":value,"sourceSha256":"2"*64,
                "assetSha256":utf8_hash(value),"frameDeclaration":deepcopy(frame),"engineAssetBinding":{
                    "sourceSha256":"2"*64,"blueprintId":value["blueprintId"],"targetCarlaVersion":"1.0",
                    "reviewState":"approved","evidenceSha256":"9"*64}}
    assets=[row(asset)]
    ego={"id":"ego","role":"ego","kind":"vehicle","name":"隔离主车","assetId":"car-fixture",
         "assetVersion":1,"blueprintId":"vehicle.tesla.model3","dynamicsProfile":reference,
         "pose":{"x":1.,"y":2.,"z":.5,"yawDeg":30.},"speedMps":0.}
    actors=[ego]
    if pedestrian or static:
        other=deepcopy(asset)
        other.update(assetId="other-fixture",kind="pedestrian" if pedestrian else "obstacle",
                     blueprintId="walker.pedestrian.fixture" if pedestrian else "static.prop.fixture")
        del other["dynamicsProfile"]
        other["physics"]=[]
        assets.append(row(other))
        actors.append({"id":"other","role":"traffic" if pedestrian else "static","kind":other["kind"],
                       "name":"隔离参与者","assetId":"other-fixture","assetVersion":1,"blueprintId":other["blueprintId"],
                       "pose":{"x":10.,"y":2.,"z":.5,"yawDeg":0.},"speedMps":1. if pedestrian else 0.,
                       "route":[{"x":10.,"y":2.,"z":.5},{"x":15.,"y":2.,"z":.5}] if pedestrian else []})
    if vehicle:
        actor=deepcopy(ego)
        actor.update(id="npc",role="traffic",name="隔离交通车",pose={"x":10.,"y":2.,"z":.5,"yawDeg":0.},
                     speedMps=1.,route=[{"x":10.,"y":2.,"z":.5},{"x":15.,"y":2.,"z":.5}])
        actors.append(actor)
    weather={key:0. for key in WEATHER_REQUIRED}
    doc=SceneDocument.model_validate({"schemaVersion":"aw-hil.scene-document/1","name":"隔离事务测试",
         "road":{"source":"opendrive","sourceFileId":"1"*64,"fileSha256":"1"*64,"roadMu":.4},
         "actors":actors,"durationS":5.,"provenance":{"source":"显式隔离接口夹具非仿真证据"},
         "environment":{"weather":"clear","nativeWeather":{"source":"隔离协议测试非气象标定",
                         "targetCarlaVersion":"1.0","parameters":weather}}}).model_dump(mode="json",exclude_none=True)
    bindings=[]
    for actor in actors:
        binding={"actorId":actor["id"],"assetId":actor["assetId"],"assetVersion":1}
        if actor["kind"]=="vehicle":binding["dynamicsRef"]=reference
        bindings.append(binding)
    return {"schemaVersion":"aw-hil.authoring-plan/1","scenarioId":"scene-fixture","scenarioVersionId":"v-fixture",
            "sceneSnapshotHash":"3"*64,"documentSha256":utf8_hash(doc),"document":doc,
            "road":{"source":"opendrive","sourceFileId":"1"*64,"fileSha256":"1"*64,"semanticSha256":"4"*64,"bytes":100,"roadMu":.4,"segments":[]},
            "assets":assets,"dynamics":[{"resourceId":"dyn-fixture","resourceVersion":1,"configSha256":plan_hash(config),"config":config}],
            "actorBindings":bindings,"support":AUTHORING_SUPPORT,"productionAccepted":False}


class Actor:
    def __init__(self,world,number,blueprint,role,pose):
        self.world,self.id,self.type_id=world,number,blueprint
        self.attributes={"role_name":role}
        self.is_alive=True
        self.pose=deepcopy(pose)
        self.velocity=NS(x=0.,y=0.,z=0.)
        self.control=NS(throttle=0.,brake=1.,steer=0.,hand_brake=False,reverse=False)
        self.bounding_box=NS(extent=NS(x=2.,y=1.,z=.75),location=NS(x=0.,y=0.,z=.75),rotation=NS(pitch=0.,yaw=0.,roll=0.))
        self.store=physics()
        self.pending_velocity=None
        self.walking=False
    def get_transform(self):return deepcopy(self.pose)
    def get_velocity(self):return deepcopy(self.velocity)
    def get_physics_control(self):return deepcopy(self.store)
    def apply_physics_control(self,value):
        self.world.writes.append(("physics",self.id))
        if self.world.fail_physics:raise RuntimeError("isolated unknown physics write")
        self.store=deepcopy(value)
    def apply_control(self,control):
        self.world.writes.append(("control",self.id))
        self.control=deepcopy(control)
        self.walking=hasattr(control,"speed")
    def get_control(self):return deepcopy(self.control)
    def set_target_velocity(self,value):
        self.world.writes.append(("velocity",self.id))
        self.pending_velocity=deepcopy(value)
    def destroy(self):
        self.world.writes.append(("destroy",self.id))
        if self.world.fail_destroy:return False
        self.is_alive=False
        self.world.registry.pop(self.id,None)
        return True
    def step(self):
        if self.pending_velocity is not None:
            self.velocity=self.pending_velocity;self.pending_velocity=None
        elif self.walking:
            self.velocity=NS(**{axis:self.control.speed*getattr(self.control.direction,axis) for axis in "xyz"})
        elif self.control.brake:
            self.velocity=NS(x=0.,y=0.,z=0.)
        for axis in "xyz":setattr(self.pose.location,axis,getattr(self.pose.location,axis)+getattr(self.velocity,axis)*.05)


class World:
    def __init__(self,plan):
        self.id=123;self.frame=10;self.elapsed=.5
        self.registry={};self.writes=[]
        self.weather=NS(**{key:5. for key in WEATHER_REQUIRED})
        self.fail_spawn=self.unknown_spawn=self.fail_destroy=self.fail_physics=self.weather_mismatch=False
        self.spawn_count=0
        self.plan=plan
        spec=plan["document"]["actors"][0]
        self.ego=Actor(self,7,spec["blueprintId"],role_name(plan,"ego"),pose(spec["pose"]))
        self.registry[7]=self.ego
    def get_actors(self):return list(self.registry.values())
    def get_settings(self):return NS(synchronous_mode=True,fixed_delta_seconds=.05)
    def get_actor(self,aid):return self.registry.get(aid)
    def get_snapshot(self):
        return NS(frame=self.frame,timestamp=NS(elapsed_seconds=self.elapsed),find=self.registry.get)
    def get_blueprint_library(self):
        def find(name):
            bp=NS(id=name,has_attribute=lambda key:key=="role_name")
            bp.set_attribute=lambda key,value:setattr(bp,key,value)
            return bp
        return NS(find=find)
    def try_spawn_actor(self,bp,location):
        self.spawn_count+=1;self.writes.append(("spawn",bp.id))
        if self.unknown_spawn:raise RuntimeError("isolated lost spawn reply")
        if self.fail_spawn:return None
        actor=Actor(self,100+self.spawn_count,bp.id,bp.role_name,location)
        self.registry[actor.id]=actor
        return actor
    def get_weather(self):return deepcopy(self.weather)
    def set_weather(self,value):
        self.writes.append(("weather",None))
        if not self.weather_mismatch:self.weather=deepcopy(value)
    def advance(self,frame,elapsed):
        assert frame==self.frame and abs(elapsed-self.elapsed)<1e-9
        self.writes.append(("tick",self.frame))
        self.frame+=1;self.elapsed+=.05
        for actor in self.registry.values():actor.step()
        return self.get_snapshot()


def pose(value):
    return NS(location=NS(x=value["x"],y=-value["y"],z=value["z"]),rotation=NS(yaw=-value["yawDeg"],pitch=0.,roll=0.))


CARLA=NS(Location=NS,Rotation=NS,Vector3D=NS,Transform=lambda p,r:NS(location=p,rotation=r),
         VehicleControl=lambda **kw:NS(**{"throttle":0.,"brake":0.,"steer":0.,"hand_brake":False,
             "reverse":False,"manual_gear_shift":False,"gear":0,**kw}),WalkerControl=NS)


def setup(plan=None,baseline=None):
    plan=plan or make_plan()
    world=World(plan)
    owner={"valid":True}
    def guard():
        if not owner["valid"]:raise RuntimeError("isolated ownership revoked")
    scheduler=ActorScheduler(guard,CARLA)
    transaction=AuthoringTransaction(plan,world=world,carla=CARLA,guard=guard,scheduler=scheduler,
                                    clock=NS(advance=world.advance),native_version="1.0.0",baseline_factory=baseline)
    return transaction,world,owner


def test_prepare_reads_real_handles_and_uniform_mu_merges_one_dynamics_transaction():
    tx,world,_=setup()
    result=tx.prepare(world.ego)
    assert result["planHash"]==plan_hash(tx.plan)
    assert result["actors"][0]["nativeActorId"]==7
    assert world.ego.store.mass==1600.
    assert all(w.friction_force_multiplier==.5 for w in world.ego.store.wheels)
    assert result["roadMuEquivalence"]["ego"]["requestedMu"]==.4
    assert result["dynamicsReceipts"]["ego"]["resourceSha256"]==tx.plan["dynamics"][0]["configSha256"]
    assert result["visualAssetEquivalenceVerified"] is False
    assert result["productionAccepted"] is False
    result=tx.close()
    assert result["restored"] is True
    assert len(result["cleanupChecks"])==2
    assert world.registry=={}
    assert tx.close()==result
    assert len([x for x in world.writes if x[0]=="destroy"])==1


def test_native_weather_has_independent_apply_readback_and_restore():
    tx,world,_=setup()
    original=deepcopy(world.weather)
    result=tx.prepare(world.ego)
    assert result["weather"]=={key:0. for key in WEATHER_REQUIRED}
    assert tx.close()["weatherRestored"] is True
    assert vars(world.weather)==vars(original)


def test_missing_engine_review_cannot_be_made_ready_by_blueprint_name():
    plan=make_plan()
    del plan["assets"][0]["engineAssetBinding"]
    with pytest.raises((ValueError,ExecutionError),match="审核|闭包"):
        setup(plan)


@pytest.mark.parametrize("exercise_native_boundary", [False, True])
def test_approved_road_marking_is_rejected_before_any_native_side_effect(exercise_native_boundary, monkeypatch):
    plan=make_plan(static=True)
    marking=plan["document"]["actors"][1]
    marking["kind"]="road-marking"
    plan["document"]=SceneDocument.model_validate(plan["document"]).model_dump(mode="json",exclude_none=True)
    plan["documentSha256"]=utf8_hash(plan["document"])
    asset=plan["assets"][1]
    asset["config"]["kind"]="road-marking"
    asset["config"]["collision"]["shape"]="none"
    asset["config"]=ActorAsset.model_validate(asset["config"]).model_dump(mode="json",exclude_none=True)
    asset["assetSha256"]=utf8_hash(asset["config"])
    assert asset["engineAssetBinding"]["reviewState"]=="approved"
    world=World(plan);guard=Mock();scheduler=ActorScheduler(guard,CARLA)
    before=deepcopy(world.weather);initial_frame=world.frame
    if exercise_native_boundary:
        # Exercise the transaction's independent unsupported-kind guard even
        # if a future/alternative plan validator admits this reviewed kind.
        monkeypatch.setattr("application.runtime.authoring_transaction.validate_authoring_plan_v1",lambda value:deepcopy(value))
        expected=pytest.raises(ExecutionError,match="路面标线原生部署尚未接入")
    else:
        expected=pytest.raises(ValueError,match=r"actors\[other\].kind.*未接入")
    with expected as failure:
        AuthoringTransaction(plan,world=world,carla=CARLA,guard=guard,scheduler=scheduler,
                             clock=NS(advance=world.advance),native_version="1.0.0")
    if exercise_native_boundary:
        assert failure.value.code=="road_marking_unsupported"
    assert world.writes==[] and world.spawn_count==0 and world.frame==initial_frame
    assert vars(world.weather)==vars(before) and set(world.registry)=={7}
    guard.assert_not_called()


def test_missing_dynamic_vehicle_controller_is_a_prewrite_rejection():
    with pytest.raises(ExecutionError,match="控制基准"):
        setup(make_plan(vehicle=True))


def test_exact_pose_and_blueprint_geometry_are_required_not_visual_proxies():
    tx,world,_=setup()
    world.ego.bounding_box.extent.x=3.
    with pytest.raises(ExecutionError,match="包围盒"):
        tx.prepare(world.ego)
    assert not any(row[0]=="physics" for row in world.writes)


def test_unknown_spawn_is_latched_and_never_repeated_or_claimed_clean():
    tx,world,_=setup(make_plan(static=True))
    world.unknown_spawn=True
    with pytest.raises(RuntimeError,match="lost spawn") as failure:
        tx.prepare(world.ego)
    assert failure.value.authoringCustody["ownedActorIds"]==[7]
    assert tx.custody()["unknownNativeWrite"] is True
    result=tx.close()
    assert result["restored"] is False and result["unknownNativeWrite"] is True
    assert world.spawn_count==1
    with pytest.raises(ExecutionError,match="重复"):
        tx.prepare(world.ego)
    assert world.spawn_count==1


def test_foreign_owner_prevents_every_cleanup_write():
    tx,world,owner=setup()
    tx.prepare(world.ego)
    count=len(world.writes)
    owner["valid"]=False
    assert tx.close()["restored"] is False
    assert len(world.writes)==count


def test_pedestrian_route_speed_and_time_stop_use_walker_control_not_teleport():
    plan=make_plan(pedestrian=True)
    plan["document"]["actors"][1]["behaviors"]=[{"action":"stop","trigger":{"type":"time","value":.05,"comparison":"at-least"}}]
    plan["documentSha256"]=utf8_hash(plan["document"])
    tx,world,_=setup(plan)
    tx.prepare(world.ego)
    first=tx.actions(world.get_snapshot(),1)
    assert len(first)==1 and first[0][2] is True and first[0][1].speed==1.
    tx.scheduler.dispatch((),first)
    tx.observe(world.advance(world.frame,world.elapsed))
    second=tx.actions(world.get_snapshot(),2)
    assert second[0][1].speed==0.
    tx.scheduler.dispatch((),second)
    receipt=tx.observe(world.advance(world.frame,world.elapsed))
    assert receipt["triggeredActions"]==[{"actorId":"other","index":0}]
    assert not any(row[0]=="teleport" for row in world.writes)
    assert tx.close()["restored"] is True


def test_native_control_mismatch_and_cleanup_failure_cannot_report_success():
    tx,world,_=setup(make_plan(pedestrian=True))
    tx.prepare(world.ego)
    controls=tx.actions(world.get_snapshot(),1)
    tx.scheduler.dispatch((),controls)
    controls[0][0].control.speed=.2
    with pytest.raises(ExecutionError,match="控制回读"):
        tx.observe(world.advance(world.frame,world.elapsed))
    world.fail_destroy=True
    assert tx.close()["restored"] is False


def test_constructor_and_unused_close_never_spawn_or_tick():
    tx,world,_=setup()
    assert world.writes==[]
    assert tx.close()["restored"] is True
    assert world.writes==[]


def test_native_blueprint_missing_before_npc_spawn_preserves_owned_ego_for_cleanup():
    tx,world,_=setup(make_plan(static=True))
    world.get_blueprint_library=lambda:NS(find=lambda name:None)
    with pytest.raises(ExecutionError,match="蓝图库"):
        tx.prepare(world.ego)
    assert world.spawn_count==0
    assert tx.close()["restored"] is True
    assert world.registry=={}


@pytest.mark.parametrize("mutation", ["source", "frame", "time"])
def test_foreign_native_source_or_tick_is_not_accepted(mutation):
    tx,world,_=setup()
    tx.prepare(world.ego)
    if mutation=="source":world.id+=1
    elif mutation=="frame":world.frame+=1
    else:world.elapsed+=.01
    before=len(world.writes)
    with pytest.raises(ExecutionError):tx.actions(world.get_snapshot(),1)
    assert len(world.writes)==before
    with pytest.raises(ExecutionError):tx.actions(world.get_snapshot(),1)


def test_ambiguous_clock_result_cannot_be_retried_even_during_cleanup():
    tx,world,_=setup()
    tx.prepare(world.ego)
    def bad_tick():
        world.advance(world.frame,world.elapsed)
        world.frame+=1
        return world.get_snapshot()
    with pytest.raises(ExecutionError,match="一帧"):
        tx._advance(bad_tick)
    before=len([row for row in world.writes if row[0]=="tick"])
    assert tx.close()["restored"] is False
    assert len([row for row in world.writes if row[0]=="tick"])==before


def test_unknown_physics_write_keeps_original_resource_and_blocks_restoration_claim():
    tx,world,_=setup()
    world.fail_physics=True
    with pytest.raises(RuntimeError,match="unknown physics"):
        tx.prepare(world.ego)
    receipt=tx.close()
    assert receipt["restored"] is False and receipt["unknownNativeWrite"] is True
    assert len([row for row in world.writes if row[0]=="physics"])==1


def test_weather_mismatch_is_not_reported_as_applied():
    tx,world,_=setup()
    world.weather_mismatch=True
    with pytest.raises(ExecutionError,match="天气字段"):
        tx.prepare(world.ego)
    assert not tx._ready
    assert tx.close()["restored"] is True  # Explicit known-write compensation only.


def test_full_physics_restore_drift_keeps_cleanup_failed_without_further_native_restore_writes():
    tx,world,_=setup()
    tx.prepare(world.ego)
    original_setter=world.ego.apply_physics_control
    def mutate_restore(value):
        original_setter(value)
        if value.mass==1500.:world.ego.store.untouched=99
    world.ego.apply_physics_control=mutate_restore
    result=tx.close()
    assert result["restored"] is False
    assert any("dynamics-restore" in row for row in result["errors"])
    assert result["unknownNativeWrite"] is True
    assert len([row for row in world.writes if row[0]=="weather"])==1


def test_weather_restore_failure_is_not_reported_as_original_environment_restored():
    tx,world,_=setup()
    tx.prepare(world.ego)
    world.weather_mismatch=True
    result=tx.close()
    assert result["restored"] is False and "weather-restore" in result["errors"]


def test_native_physics_drift_latches_run_and_blocks_further_actor_actions():
    tx,world,_=setup()
    tx.prepare(world.ego)
    world.ego.store.wheels[0].friction_force_multiplier=.7
    with pytest.raises(ExecutionError,match="drift"):
        tx.actions(world.get_snapshot(),1)
    with pytest.raises(ExecutionError,match="不可执行"):
        tx.actions(world.get_snapshot(),1)


def test_static_actor_is_spawned_at_exact_enu_pose_and_destroyed_once():
    tx,world,_=setup(make_plan(static=True))
    receipt=tx.prepare(world.ego)
    assert world.spawn_count==1
    state=next(row for row in receipt["actors"] if row["actorId"]=="other")
    assert state["x"]==10. and state["y"]==-2. and state["yawDeg"]==0.
    assert receipt["placementReadback"]["ego"]["requestedCarlaPose"]["yaw"]==-30.
    assert tx.close()["restored"] is True
    assert len([row for row in world.writes if row[0]=="destroy"])==2


@pytest.mark.parametrize("trigger", [
    {"type":"time","value":0.,"comparison":"at-least"},
    {"type":"speed","value":1.,"comparison":"at-least"},
    {"type":"distance","targetId":"ego","value":20.,"comparison":"at-most"},
])
def test_all_supported_trigger_types_drive_explicit_pedestrian_stop(trigger):
    plan=make_plan(pedestrian=True)
    plan["document"]["actors"][1]["behaviors"]=[{"action":"stop","trigger":trigger}]
    plan["documentSha256"]=utf8_hash(plan["document"])
    tx,world,_=setup(plan)
    tx.prepare(world.ego)
    controls=tx.actions(world.get_snapshot(),1)
    assert controls[0][1].speed==0.
    assert len(tx._fired)==1
    tx.scheduler.dispatch((),controls)
    tx.observe(world.advance(world.frame,world.elapsed))
    assert tx.close()["restored"] is True


def test_walker_direction_readback_mismatch_cannot_be_hidden_by_matching_speed():
    tx,world,_=setup(make_plan(pedestrian=True))
    tx.prepare(world.ego)
    controls=tx.actions(world.get_snapshot(),1)
    tx.scheduler.dispatch((),controls)
    controls[0][0].control.direction.y=1.
    with pytest.raises(ExecutionError,match="方向"):
        tx.observe(world.advance(world.frame,world.elapsed))
    mismatch=tx._control_mismatches[-1]
    assert mismatch["actorId"]=="other" and mismatch["nativeActorId"]==101
    assert mismatch["differences"]==[{"path":"$.direction.y","before":0.,"observed":1.}]


def test_npc_vehicle_pure_controller_actions_are_returned_without_second_tick_or_write():
    controller=Mock()
    controller.step.return_value=CARLA.VehicleControl(throttle=.2,brake=0.,steer=.1)
    tx,world,_=setup(make_plan(vehicle=True),baseline=lambda world,actor,spec:controller)
    tx.prepare(world.ego)
    before=len(world.writes)
    actions=tx.actions(world.get_snapshot(),1)
    assert len(world.writes)==before
    assert len(actions)==1 and actions[0][0].id!=world.ego.id and actions[0][2] is False
    args=controller.step.call_args.args
    assert args[1]==1. and args[2]=={"x":15.,"y":-2.,"z":.5}
    tx.scheduler.dispatch((),actions)
    tx.observe(world.advance(world.frame,world.elapsed))
    assert tx.close()["restored"] is True


def test_controller_failure_cannot_be_replayed_against_same_frame():
    controller=Mock()
    controller.step.side_effect=RuntimeError("isolated controller failure")
    tx,world,_=setup(make_plan(vehicle=True),baseline=lambda world,actor,spec:controller)
    tx.prepare(world.ego)
    with pytest.raises(RuntimeError):tx.actions(world.get_snapshot(),1)
    with pytest.raises(ExecutionError):tx.actions(world.get_snapshot(),1)
    assert controller.step.call_count==1


def test_native_initial_speed_mismatch_is_failure_and_not_filled_from_requested_value():
    plan=make_plan()
    plan["document"]["actors"][0]["speedMps"]=2.
    plan["documentSha256"]=utf8_hash(plan["document"])
    tx,world,_=setup(plan)
    world.ego.set_target_velocity=lambda value:None
    with pytest.raises(ExecutionError,match="初速度"):
        tx.prepare(world.ego)
    assert tx.close()["restored"] is True


def test_explicit_tick_callback_does_not_gain_a_second_clock_site():
    tx,world,_=setup()
    tick=Mock(side_effect=lambda:world.advance(world.frame,world.elapsed))
    tx.prepare(world.ego,tick=tick)
    tx.close(tick)
    assert tick.call_count==len([row for row in world.writes if row[0]=="tick"])


def test_native_weather_target_engine_family_mismatch_prevents_all_writes():
    plan=make_plan()
    for row in plan["assets"]:row["engineAssetBinding"]["targetCarlaVersion"]="0.9.16"
    for row in plan["dynamics"]:
        row["config"]["nativePhysics"]["targetCarlaVersion"]="0.9.16"
        row["configSha256"]=plan_hash(row["config"])
    plan["document"]["environment"]["nativeWeather"]["targetCarlaVersion"]="0.9.16"
    plan["documentSha256"]=utf8_hash(plan["document"])
    with pytest.raises(ExecutionError,match="引擎版本"):
        setup(plan)


def test_stationary_vehicle_does_not_prove_brake_control_applied():
    tx,world,_=setup()
    def ignore_control(value):
        world.ego.control=CARLA.VehicleControl(throttle=0.,brake=0.,steer=0.)
    world.ego.apply_control=ignore_control
    with pytest.raises(ExecutionError,match="制动控制"):
        tx.prepare(world.ego)
    assert not tx._ready


def test_static_actor_identity_is_revalidated_in_frame_receipts():
    tx,world,_=setup(make_plan(static=True))
    tx.prepare(world.ego)
    tx.actions(world.get_snapshot(),1)
    world.registry[101].attributes["role_name"]="foreign-owner"
    with pytest.raises(ExecutionError,match="身份"):
        tx.observe(world.advance(world.frame,world.elapsed))


@pytest.mark.parametrize("axis,offset,accepted",[("x",.019,True),("x",.021,False),("yaw",.09,True),("yaw",.11,False)])
def test_initial_authoring_pose_uses_only_shared_new_readback_tolerances(axis,offset,accepted):
    tx,world,_=setup()
    owner=world.ego.pose.rotation if axis=="yaw" else world.ego.pose.location
    setattr(owner,axis,getattr(owner,axis)+offset)
    if accepted:
        receipt=tx.prepare(world.ego)
        assert receipt["readbackTolerances"]["positionM"]==.02
        assert tx.close()["restored"] is True
    else:
        with pytest.raises(ExecutionError,match="生成位姿"):
            tx.prepare(world.ego)


@pytest.mark.parametrize("offset,accepted",[(.04,True),(.06,False)])
def test_native_initial_speed_acceptance_does_not_rewrite_measured_values(offset,accepted):
    tx,world,_=setup()
    setter=world.ego.set_target_velocity
    def changed(value):
        value.x+=offset
        setter(value)
    world.ego.set_target_velocity=changed
    if accepted:
        receipt=tx.prepare(world.ego)
        assert receipt["actors"][0]["speedMps"]==offset
        assert tx.close()["restored"] is True
    else:
        with pytest.raises(ExecutionError,match="初速度"):
            tx.prepare(world.ego)


def test_unknown_weather_write_is_not_automatically_replayed_as_restoration():
    tx,world,_=setup()
    def unknown(value):
        world.writes.append(("weather-unknown",None))
        world.weather=deepcopy(value)
        raise RuntimeError("isolated weather acknowledgement lost")
    world.set_weather=unknown
    with pytest.raises(RuntimeError,match="acknowledgement"):
        tx.prepare(world.ego)
    receipt=tx.close()
    assert receipt["restored"] is False and receipt["unknownNativeWrite"] is True
    assert len([row for row in world.writes if row[0]=="weather-unknown"])==1


def test_unowned_async_clock_and_unbound_vehicle_are_rejected_before_native_preparation():
    tx,world,_=setup()
    world.get_settings=lambda:NS(synchronous_mode=False,fixed_delta_seconds=None)
    with pytest.raises(ExecutionError,match="同步时钟"):
        tx.prepare(world.ego)
    assert world.writes==[]
    tx,world,_=setup()
    world.registry[99]=Actor(world,99,"vehicle.tesla.model3","foreign",pose(tx.doc["actors"][0]["pose"]))
    with pytest.raises(ExecutionError,match="未绑定交通"):
        tx.prepare(world.ego)
    assert not any(row[0] in ("physics","weather","spawn") for row in world.writes)


def test_explicit_mu_derived_outside_native_range_is_rejected_before_any_native_write():
    plan=make_plan()
    plan["document"]["road"]["roadMu"]=.9
    plan["road"]["roadMu"]=.9
    plan["dynamics"][0]["config"]["nativePhysics"]["params"]["wheels"]=[{"position":"FL","frictionMultiplier":10.}]
    plan["dynamics"][0]["configSha256"]=plan_hash(plan["dynamics"][0]["config"])
    plan["documentSha256"]=utf8_hash(plan["document"])
    world=World(plan)
    guard=lambda:None
    with pytest.raises(ValueError,match="frictionMultiplier"):
        AuthoringTransaction(plan,world=world,carla=CARLA,guard=guard,
            scheduler=ActorScheduler(guard,CARLA),clock=NS(advance=world.advance),native_version="1.0.0")
    assert world.writes==[]


@pytest.mark.parametrize("native_base", [10., 8.888889])
def test_native_baseline_mu_outside_range_is_rejected_after_readback_without_physics_write(native_base):
    plan=make_plan()
    plan["document"]["road"]["roadMu"]=.9
    plan["road"]["roadMu"]=.9
    plan["documentSha256"]=utf8_hash(plan["document"])
    assert "wheels" not in plan["dynamics"][0]["config"]["nativePhysics"]["params"]
    tx,world,_=setup(plan)
    world.ego.store.wheels[0].friction_force_multiplier=native_base
    with pytest.raises(ExecutionError) as failure:
        tx.prepare(world.ego)
    assert failure.value.code=="authoring_mu_native_range"
    assert not any(row[0]=="physics" for row in world.writes)
    assert tx.custody()["unknownNativeWrite"] is False
    assert tx.close()["restored"] is True
