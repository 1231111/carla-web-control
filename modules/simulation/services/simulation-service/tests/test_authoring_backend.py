"""Full backend protocol substitutes, never CARLA execution/security evidence."""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace as NS
import uuid

import pytest

from application.runtime.authoring_backend import AuthoringBackend
from application.runtime.authoring_run_contract_v1 import plan_hash
from application.runtime.execution_kernel import ExecutionError
from tests.test_authoring_transaction import (Actor, CARLA as BASE_CARLA, World, make_plan, utf8_hash)
from tests.test_opendrive_loads import MAP


class BackendWorld(World):
    def __init__(self,plan,number):
        super().__init__(plan)
        self.id=number;self.registry={};self.ego=None
        self.settings=NS(synchronous_mode=False,fixed_delta_seconds=None,no_rendering_mode=False)
        self.map_bytes=MAP
        self.sensor_order=[]
        self.fail_sensor_register=False
    def get_settings(self):return deepcopy(self.settings)
    def apply_settings(self,value):
        self.writes.append(("settings",self.id));self.settings=deepcopy(value)
    def get_map(self):return NS(name="IsolatedOpenDrive",to_opendrive=lambda:self.map_bytes.decode())
    def tick(self):return self.advance(self.frame,self.elapsed).frame
    def spawn_actor(self,bp,mount,attach_to=None):
        actor=Sensor(self,200+len(self.registry),bp.id,attach_to,mount)
        self.registry[actor.id]=actor
        self.writes.append(("sensor-spawn",actor.id))
        return actor


class Sensor(Actor):
    def __init__(self,world,number,model,parent,pose):
        super().__init__(world,number,model,"owned-sensor",pose)
        self.parent=parent;self.is_listening=False
    def listen(self,callback):
        self.is_listening=True;self.world.writes.append(("listen",self.id))
    def stop(self):
        self.is_listening=False;self.world.writes.append(("sensor-stop",self.id))
    def destroy(self):
        self.world.writes.append(("sensor-destroy",self.id))
        return super().destroy()


class Gate:
    def __init__(self):self.owned=True
    def check(self,ticket):
        if not self.owned:raise ExecutionError("isolated_gate_revoked","isolated gate revoked")
    @contextmanager
    def execution(self,ticket):
        self.check(ticket);yield ticket


class Guard:
    def __init__(self,fixture):
        self.fixture=fixture
        self.origin_binding=deepcopy(fixture.binding)
        self.identity=fixture.identity()
        self.stages=[]
    def __call__(self):self.fixture.gate.check(self.fixture.ticket)
    def read_authoring_inputs(self):return {"plan":deepcopy(self.fixture.plan),"road":MAP,"roadSha256":sha256(MAP).hexdigest()}
    def runtime_identity(self):return deepcopy(self.identity)
    def handoff(self,stage,identity,publish):
        self();publish();self.identity=deepcopy(identity);self.stages.append(stage)
        return {**self.fixture.binding,**deepcopy(identity)}
    def cleanup_handoff(self,identity,publish):
        self();publish();self.identity=deepcopy(identity);self.stages.append("actors-cleaned")


class Fixture:
    def __init__(self,*,sensors=False):
        self.plan=make_plan()
        digest=sha256(MAP).hexdigest()
        self.plan["document"]["road"].update(fileSha256=digest,sourceFileId=digest)
        self.plan["road"].update(fileSha256=digest,sourceFileId=digest,bytes=len(MAP))
        from application.runtime.opendrive_loads import inspect_opendrive
        self.plan["road"]["semanticSha256"]=inspect_opendrive(MAP)[1]
        self.plan["documentSha256"]=utf8_hash(self.plan["document"])
        self.initial=BackendWorld(self.plan,1)
        self.generated=BackendWorld(self.plan,2)
        self.gateway=str(uuid.uuid4());self.gate=Gate();self.ticket=object()
        self.runtime={"world":self.initial,"ego":None,"client":None,"camera":None,"sensors":{},"collisionSensor":None,"controlsActive":False}
        self.registrations={};self.generate_calls=0;self.unknown_generation=False
        self.version="1.0.0";self.sensor_requested=sensors;self.fail_registration=False
        self.client=NS(get_world=lambda:self.runtime["world"],generate_opendrive_world=self.generate,
                       apply_batch_sync=self.apply_batch,get_server_version=lambda:self.version)
        self.runtime["client"]=self.client
        self.binding={"runRecordId":"run-record-fixture","runId":"run-fixture","scenarioVersionId":"v-fixture",
                      "sceneSnapshotHash":self.plan["sceneSnapshotHash"],"algorithmVersionId":"algorithm-fixture",
                      "algorithmSnapshotHash":plan_hash({"id":"algorithm-fixture"}),"authoringPlanHash":plan_hash(self.plan),
                      **self.identity()}
        self.payload={"mode":"authoring-plan","planHash":plan_hash(self.plan),"snapshotHash":self.plan["sceneSnapshotHash"],
                      "algorithmSnapshot":{"id":"algorithm-fixture"},"controlPolicy":"external-step"}
        carla=NS(**vars(BASE_CARLA))
        carla.Rotation=lambda pitch=0.,yaw=0.,roll=0.:NS(pitch=pitch,yaw=yaw,roll=roll)
        carla.WorldSettings=lambda:NS(synchronous_mode=False,fixed_delta_seconds=None,no_rendering_mode=False)
        carla.command=NS(ApplyVehicleControl=lambda a,c:NS(actor=a,control=c),ApplyWalkerControl=lambda a,c:NS(actor=a,control=c))
        self.backend=AuthoringBackend(carla=carla,read_runtime=lambda:self.runtime,read_identity=self.identity,
             gateway_id=self.gateway,gate=self.gate,read_ticket=lambda:self.ticket,owned_streams=lambda world:(),
             adopt_local=self.adopt,sensor_specs=self.sensor_specs,register_sensor=self.register,
             clear_local_sensors=lambda:None)
        self.backend.capture_preparation_source()
        self.guard=Guard(self)
    def identity(self):
        rows=[]
        for kind,actor in self.runtime["sensors"].items():
            rows.append({"kind":kind,"sensorId":actor.id,"parentId":actor.parent.id,"generation":1})
        return {"gatewayId":self.gateway,"source":{"worldId":str(self.runtime["world"].id),
                "egoId":getattr(self.runtime["ego"],"id",None),"cameraId":getattr(self.runtime["camera"],"id",None)},
                "sensors":sorted(rows,key=lambda row:row["kind"])}
    def generate(self,text):
        self.generate_calls+=1
        assert text==MAP.decode()
        self.runtime["world"]=self.generated
        if self.unknown_generation:raise RuntimeError("isolated generated-world acknowledgement lost")
        return self.generated
    def adopt(self,stage,world,ego,sensors,collision):
        self.runtime.update(world=world,ego=ego,sensors=sensors,camera=sensors.get("camera"),collisionSensor=collision)
    def sensor_specs(self,world,ego):
        if not self.sensor_requested:return []
        mount=NS(location=NS(x=0.,y=0.,z=1.),rotation=NS(pitch=0.,yaw=0.,roll=0.))
        return [{"kind":kind,"blueprint":NS(id=model),"mount":mount} for kind,model in (("camera","sensor.camera.rgb"),("collision","sensor.other.collision"))]
    def register(self,kind,actor,ego,mount):
        if self.fail_registration:raise RuntimeError("isolated sensor registration failed")
        return {"generation":1,"callback":lambda data:None}
    def apply_batch(self,commands,tick):
        assert tick is False
        for command in commands:self.runtime["world"].registry[command.actor].apply_control(command.control)
        return [NS(error="") for _ in commands]
    def prepare(self):return self.backend.prepare(self.binding,self.payload,self.guard)


def test_full_known_protocol_uses_one_injected_client_and_cleans_sensors_before_ego():
    fixture=Fixture(sensors=True)
    receipt=fixture.prepare()
    assert fixture.generate_calls==1
    assert receipt["world"] is fixture.generated and receipt["ego"].id>0
    assert fixture.guard.stages==["streams-retired","world-loaded","ego-created","sensors-created"]
    cleanup=fixture.backend.stop(fixture.guard)
    assert cleanup["authoringCleanup"]["cleanupConfirmed"] is True
    writes=fixture.generated.writes
    sensor_indexes=[i for i,row in enumerate(writes) if row[0]=="sensor-destroy"]
    ego_index=next(i for i,row in enumerate(writes) if row==("destroy",receipt["ego"].id))
    assert max(sensor_indexes)<ego_index
    assert fixture.generated.registry=={}
    assert fixture.generated.settings.synchronous_mode is False


def test_unknown_world_generation_cannot_be_repeated_or_release_cleanup():
    fixture=Fixture()
    fixture.unknown_generation=True
    with pytest.raises(RuntimeError,match="acknowledgement"):
        fixture.prepare()
    with pytest.raises(ExecutionError):fixture.prepare()
    with pytest.raises(ExecutionError,match="不明"):
        fixture.backend.stop(fixture.guard)
    assert fixture.generate_calls==1


def test_known_sensor_registration_failure_can_clean_confirmed_partial_custody():
    fixture=Fixture(sensors=True)
    fixture.fail_registration=True
    with pytest.raises(RuntimeError,match="registration"):
        fixture.prepare()
    cleanup=fixture.backend.stop(fixture.guard)
    assert cleanup["authoringCleanup"]["cleanupConfirmed"] is True
    assert fixture.generated.registry=={}
    assert fixture.generated.settings.synchronous_mode is False


def test_constructor_failure_after_known_ego_spawn_can_restore_settings_and_cleanup():
    fixture=Fixture()
    fixture.version="0.9.16"
    with pytest.raises(ExecutionError):fixture.prepare()
    cleanup=fixture.backend.stop(fixture.guard)
    assert cleanup["authoringCleanup"]["cleanupConfirmed"] is True
    assert fixture.generated.registry=={}
    assert fixture.generated.settings.synchronous_mode is False


def test_stop_receipt_is_replayable_without_second_native_cleanup():
    fixture=Fixture()
    fixture.prepare()
    first=fixture.backend.stop(fixture.guard)
    writes=list(fixture.generated.writes)
    assert fixture.backend.stop(fixture.guard)==first
    assert fixture.generated.writes==writes


def test_preparation_current_pose_is_converted_back_to_enu():
    fixture=Fixture()
    result=fixture.prepare()["receipt"]
    current=result["actors"][0]["currentPoseENU"]
    assert current["y"]==2. and current["yawDeg"]==30.


def test_known_ego_spawn_rejection_can_clean_generated_world_without_repeating_spawn():
    fixture=Fixture()
    fixture.generated.fail_spawn=True
    with pytest.raises(ExecutionError,match="明确拒绝"):
        fixture.prepare()
    assert fixture.generated.spawn_count==1
    result=fixture.backend.stop(fixture.guard)
    assert result["authoringCleanup"]["cleanupConfirmed"] is True
    assert result["authoringCleanup"]["actors"]==[]
    assert fixture.generated.spawn_count==1


def test_lost_ego_spawn_reply_is_not_replayed_or_called_clean():
    fixture=Fixture()
    fixture.generated.unknown_spawn=True
    with pytest.raises(RuntimeError,match="lost spawn"):
        fixture.prepare()
    assert fixture.backend.has_custody is True
    with pytest.raises(ExecutionError,match="不明"):
        fixture.backend.stop(fixture.guard)
    assert fixture.generated.spawn_count==1


def test_actual_road_bytes_and_semantics_are_retained_separately_from_source():
    fixture=Fixture()
    fixture.generated.map_bytes=MAP+b"\n"
    result=fixture.prepare()["receipt"]
    actual=sha256(MAP+b"\n").hexdigest()
    assert actual!=fixture.plan["road"]["fileSha256"]
    assert result["world"]["opendriveSha256"]==actual
    native=result["world"]["nativeReadback"]
    assert native["opendriveSha256"]==actual
    assert native["semanticSha256"]==fixture.plan["road"]["semanticSha256"]
    assert native["inputSemanticSha256"]==fixture.plan["road"]["semanticSha256"]
    check=next(row for row in result["checks"] if row["field"]=="world")
    assert check["expected"]==fixture.plan["road"]["semanticSha256"] and check["actual"]==native["semanticSha256"]


def test_actual_mu_checks_use_native_wheel_observations():
    fixture=Fixture()
    result=fixture.prepare()["receipt"]
    mu=next(row for row in result["checks"] if row["field"]=="roadMu")
    assert mu["expected"]==[[.5,.5,.5,.5]] and mu["actual"]==[[.5,.5,.5,.5]]
    assert result["roadMu"]["actors"][0]["readbackFriction"]==mu["actual"][0]


def test_raw_road_semantic_mismatch_is_rejected_before_any_generation():
    fixture=Fixture()
    fixture.plan["road"]["semanticSha256"]="4"*64
    fixture.binding["authoringPlanHash"]=plan_hash(fixture.plan)
    fixture.payload["planHash"]=plan_hash(fixture.plan)
    with pytest.raises(ExecutionError,match="实际语义摘要"):
        fixture.prepare()
    assert fixture.generate_calls==0 and fixture.initial.writes==[]
    assert fixture.backend.has_custody is False


def test_receipt_over_budget_is_explicit_prewrite_rejection_not_truncated_evidence():
    fixture=Fixture()
    template=deepcopy(fixture.plan["document"]["actors"][0])
    for index in range(5):
        actor=deepcopy(template)
        actor.update(id="parked-"+str(index),role="traffic")
        fixture.plan["document"]["actors"].append(actor)
        fixture.plan["actorBindings"].append({"actorId":actor["id"],"assetId":actor["assetId"],"assetVersion":1,
                                              "dynamicsRef":actor["dynamicsProfile"]})
    fixture.plan["documentSha256"]=utf8_hash(fixture.plan["document"])
    fixture.binding["authoringPlanHash"]=plan_hash(fixture.plan)
    fixture.payload["planHash"]=plan_hash(fixture.plan)
    with pytest.raises(ExecutionError,match="64KiB"):
        fixture.prepare()
    assert fixture.generate_calls==0 and fixture.initial.writes==[]
    assert fixture.backend.has_custody is False


def test_dead_sensor_proxy_does_not_override_two_confirmed_absent_frames():
    fixture=Fixture(sensors=True)
    fixture.prepare()
    live_lookup=fixture.generated.get_actor
    dead={}
    for actor in list(fixture.generated.registry.values()):
        if not actor.type_id.startswith("sensor."):continue
        original=actor.destroy
        def destroy(actor=actor,original=original):
            result=original();dead[actor.id]=actor;return result
        actor.destroy=destroy
    fixture.generated.get_actor=lambda aid:live_lookup(aid) or dead.get(aid)
    result=fixture.backend.stop(fixture.guard)
    assert result["authoringCleanup"]["cleanupConfirmed"] is True
    checks=result["authoringCleanup"]["transaction"]["allCustodyCleanupChecks"]
    assert len(checks)==2 and all(not row["liveActors"] and not row["inSnapshot"] for row in checks)


def test_failed_cleanup_is_not_automatically_retried_with_a_second_stop():
    fixture=Fixture()
    fixture.prepare()
    fixture.generated.fail_destroy=True
    with pytest.raises(ExecutionError):fixture.backend.stop(fixture.guard)
    writes=list(fixture.generated.writes)
    with pytest.raises(ExecutionError):fixture.backend.stop(fixture.guard)
    assert fixture.generated.writes==writes
