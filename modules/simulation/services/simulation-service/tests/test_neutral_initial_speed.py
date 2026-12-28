"""Explicit gearbox interface fixture, not a CARLA physics claim or calibration."""
from copy import deepcopy
import math
from types import MethodType
from types import SimpleNamespace as NS

import pytest

from application.runtime.execution_kernel import ExecutionError
from tests.test_initial_velocity_release import delayed_native_fixture,EGO,NPC
from tests.test_authoring_transaction import CARLA
from application.runtime.exam_runtime import ExamRuntime
from application.runtime.mutation_gate import MutationGate
from application.runtime.official_scene_contract import official_hash,official_actor_manifest,build_editor_official_scene_plan,EDITOR_SOURCE
from application.runtime.authoring_schema_v1 import SceneDocument
from tests.test_exam_script_integration import Algorithms,Archive,with_collision_blueprint,freeze_safety_fixture
from tests.test_event_delivery_channel import POLICY


def neutral_native_fixture(*,initial_speed=2.,reject_neutral=False,reject_auto=False):
    tx,world,plan,setters,releases=delayed_native_fixture(initial_speed=initial_speed)
    def install(actor):
        original_step=actor.step
        def step(self):
            neutral_before=(getattr(self.control,"manual_gear_shift",False) and getattr(self.control,"gear",1)==0)
            pending=getattr(self,"pending_control",None)
            was_neutral=neutral_before
            original_step()
            speed=math.sqrt(sum(getattr(self.velocity,key)**2 for key in "xyz"))
            # A transparent test-only drivetrain load. This is deliberately
            # not fitted to the actual failed Run or used as engine evidence.
            if speed and not neutral_before:
                self.velocity=type(self.velocity)(**{key:getattr(self.velocity,key)*max(0.,speed-.3)/speed for key in "xyz"})
            if reject_neutral and getattr(self.control,"manual_gear_shift",False):self.control.gear=1
            elif reject_auto and was_neutral and pending is not None and not pending.manual_gear_shift:
                self.control.manual_gear_shift=True;self.control.gear=0
            elif not getattr(self.control,"manual_gear_shift",False):self.control.gear=3
        actor.step=MethodType(step,actor)
        return actor
    install(world.ego);spawn=world.try_spawn_actor
    world.try_spawn_actor=lambda blueprint,pose:install(spawn(blueprint,pose))
    return tx,world,plan,setters,releases


def test_nonzero_velocity_has_native_confirmed_neutral_and_unmodified_speed_tolerance():
    tx,world,plan,_,_=neutral_native_fixture();before=deepcopy(plan)
    try:
        prepared=tx.prepare(world.ego)
        released=next(s for s in prepared["preparationSteps"] if s["phase"]=="initial-vehicle-controls-released")
        assert released["controls"][NPC]["observed"]["manual_gear_shift"] is True
        assert released["controls"][NPC]["observed"]["gear"]==0
        assert released["controls"][EGO]["observed"]["manual_gear_shift"] is False
        assert released["controls"][EGO]["observed"]["gear"]==3
        measured=next(s for s in prepared["preparationSteps"] if s["phase"]=="initial-speed-readback")
        assert measured["actors"][NPC]["observed"]["speedMps"]==pytest.approx(2.)
        assert measured["actors"][NPC]["nativeControl"]["manual_gear_shift"] is True
        assert measured["actors"][NPC]["nativeControl"]["gear"]==0
        assert measured["readbackTolerances"]["initialSpeedMps"]==.05
        assert prepared["initialVelocityPolicy"]["neutralVehicleIds"]==[NPC]
        assert prepared["initialVelocityPolicy"]["constantVelocityOverride"] is False
        assert tx.plan==before and measured["formalExamFrame"] is False
    finally:assert tx.close()["restored"]


def test_wrong_native_neutral_gear_blocks_before_velocity_setter():
    tx,world,_,setters,_=neutral_native_fixture(reject_neutral=True)
    with pytest.raises(ExecutionError) as error:tx.prepare(world.ego)
    assert error.value.code=="authoring_control_mismatch" and setters==[]
    step=next(s for s in error.value.authoringPreparation["preparationSteps"] if s["phase"]=="initial-vehicle-controls-released")
    assert step["nativeControlReadbackConfirmed"] is False and step["controls"][NPC]["observed"]["gear"]==1
    assert tx.close()["restored"]


def test_first_formal_frame_hands_back_to_automatic_and_records_actual_gear_without_requiring_zero():
    tx,world,_,_,_=neutral_native_fixture()
    try:
        prepared=tx.prepare(world.ego);initial=world.get_snapshot()
        actions=tx.actions(initial,1)
        tx.scheduler.dispatch([(world.ego,CARLA.VehicleControl(throttle=0.,brake=1.,steer=0.))],actions)
        snapshot=world.advance(world.frame,world.elapsed);frame=tx.observe(snapshot)
        handoff=frame["initialVelocityAutomaticHandoff"]
        assert handoff["inputFrameId"]==initial.frame and handoff["readbackFrameId"]==initial.frame+1
        assert handoff["complete"] is True and set(handoff["actors"])=={EGO,NPC}
        assert all(row["observed"]["manual_gear_shift"] is False and row["observed"]["gear"]==3 for row in handoff["actors"].values())
        assert prepared["initialVelocityPolicy"]["neutralVehicleIds"]==[NPC]
    finally:assert tx.close()["restored"]


def test_automatic_ack_without_native_mode_handoff_cannot_confirm_first_formal_frame():
    tx,world,_,_,_=neutral_native_fixture(reject_auto=True)
    tx.prepare(world.ego);initial=world.get_snapshot();actions=tx.actions(initial,1)
    tx.scheduler.dispatch([(world.ego,CARLA.VehicleControl(throttle=0.,brake=1.,steer=0.))],actions)
    snapshot=world.advance(world.frame,world.elapsed)
    with pytest.raises(ExecutionError) as error:tx.observe(snapshot)
    assert error.value.code=="authoring_automatic_handoff_unconfirmed"
    assert error.value.authoringAutomaticHandoff["complete"] is False
    assert error.value.authoringAutomaticHandoff["actors"][NPC]["observed"]["manual_gear_shift"] is True


def test_zero_initial_speed_preserves_automatic_path_and_has_no_neutral_policy():
    tx,world,_,_,_=neutral_native_fixture(initial_speed=0.)
    try:
        prepared=tx.prepare(world.ego)
        assert "initialVelocityPolicy" not in prepared
        step=next(s for s in prepared["preparationSteps"] if s["phase"]=="initial-vehicle-controls-released")
        assert all(row["observed"]["manual_gear_shift"] is False for row in step["controls"].values())
        assert all(row["speedMps"]==0. for row in prepared["actors"])
    finally:assert tx.close()["restored"]


@pytest.mark.parametrize("reject_auto",[False,True])
def test_full_exam_runtime_archives_neutral_to_automatic_handoff_or_its_native_failure(reject_auto):
    _,world,original,_,_=neutral_native_fixture(reject_auto=reject_auto)
    source=original["nativeSource"];doc=deepcopy(original["document"])
    for actor in doc["actors"]:
        digest=official_actor_manifest(actor,source)["manifestSha256"]
        actor.update(assetId="carla-native-"+digest,assetDigest=digest)
    doc["provenance"]={"source":EDITOR_SOURCE,"sourceSha256":official_hash(source)}
    doc=SceneDocument.model_validate(doc).model_dump(mode="json",exclude_none=True)
    plan=build_editor_official_scene_plan("private-neutral-scene","private-neutral-version",doc,source)
    world.plan=plan;world.registry={};world.ego=None;with_collision_blueprint(world)
    world.settings=NS(synchronous_mode=False,fixed_delta_seconds=None,no_rendering_mode=False)
    world.apply_settings=lambda value:setattr(world,"settings",deepcopy(value))
    world.get_settings=lambda:deepcopy(world.settings)
    world.tick=lambda:world.advance(world.frame,world.elapsed).frame
    from tests.test_authoring_backend import Sensor
    world.spawn_actor=lambda bp,mount,attach_to=None:_sensor(world,Sensor,bp,mount,attach_to)
    carla=NS(**vars(CARLA));carla.WorldSettings=lambda:NS()
    carla.Rotation=lambda yaw=0.,pitch=0.,roll=0.:NS(yaw=yaw,pitch=pitch,roll=roll)
    value=freeze_safety_fixture({"contractVersion":"aw-hil.exam-run/2","runId":"private-neutral-run","taskId":"private-neutral-task",
        "mode":"single","frameCount":2,"sensorConfig":{},"evaluation":{},
        "evaluationSensors":{"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
            "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}},
        "objects":[{"id":"control-fixture","type":"control","version":"1","deadlineMs":1000.,"configurationHash":"1"*64,
            "selectedInputs":[{"inputId":"ego_state","frequencyHz":20.,"required":True},{"inputId":"target_speed","frequencyHz":20.,"required":True}]}],
        "scenario":{"versionId":plan["scenarioVersionId"],"authoringPlan":plan,"script":None,
            "map":source["mapName"],"mapSha256":source["opendriveSha256"],"targetSpeedMps":0.,"route":[{"x":1.,"y":2.,"z":.5}],
            "actors":[{"id":a["id"],"kind":a["kind"],"role":a["role"],"blueprint":a["blueprintId"],
                "poseENU":{"x":a["pose"]["x"],"y":a["pose"]["y"],"z":a["pose"]["z"],"yawRad":math.radians(a["pose"]["yawDeg"])}} for a in doc["actors"]]}})
    value["safetyObservation"]["eventDelivery"]=deepcopy(POLICY)
    archive=Archive();runtime=ExamRuntime(world,carla,MutationGate(lambda:world.id),Algorithms(),archive,native_version="1.0.0",
        traffic_controller_factory=lambda *_:NS(step=lambda *_:carla.VehicleControl(throttle=0.,brake=0.,steer=0.)))
    before=deepcopy(value);runtime.start(value);result=runtime.wait(10)
    assert value==before
    assert result["cleanup"]["confirmed"] and world.registry=={},result
    if reject_auto:
        assert result["status"]=="failed" and result["frames"]==0
        assert result["authoringAutomaticHandoffFailure"]["complete"] is False
        assert result["authoringAutomaticHandoffFailure"]["actors"][NPC]["observed"]["manual_gear_shift"] is True
        assert archive.incidents and archive.frames==[]
    else:
        assert result["status"]=="completed",result
        initial=result["authoringPreparation"]["preparationSteps"][-1]
        assert initial["actors"][NPC]["nativeControl"]["manual_gear_shift"] is True
        assert archive.frames[0]["frameId"]==initial["frameId"]
        handoff=archive.frames[0]["authoringFrame"]["initialVelocityAutomaticHandoff"]
        assert handoff["inputFrameId"]==initial["frameId"] and handoff["readbackFrameId"]==initial["frameId"]+1
        assert handoff["complete"] is True and all(r["observed"]["manual_gear_shift"] is False for r in handoff["actors"].values())


def _sensor(world,kind,blueprint,mount,parent):
    sensor=kind(world,200+len(world.registry),blueprint.id,parent,mount)
    world.registry[sensor.id]=sensor
    return sensor
