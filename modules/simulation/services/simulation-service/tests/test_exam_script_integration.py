"""Exam orchestration uses the production authoring transaction and sole clock."""
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import math
import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from application.runtime.exam_runtime import ExamRuntime,validate_exam_plan
from application.runtime.mutation_gate import MutationGate
from tests.test_script_native_execution import scripted_plan
from tests.test_authoring_transaction import CARLA,utf8_hash
from tests.test_authoring_backend import BackendWorld
from tests.test_native_lane_change import Waypoint,CARLA as LANE_CARLA


class CollisionBlueprint:
    id="sensor.other.collision";tags=["sensor"]
    def __iter__(self):return iter(())


def with_collision_blueprint(world):
    library=world.get_blueprint_library()
    class Library:
        def find(self,identity):
            return CollisionBlueprint() if identity=="sensor.other.collision" else library.find(identity)
        def __iter__(self):return iter(library)
    world.get_blueprint_library=Library
    return world


def freeze_safety_fixture(value, seed=1):
    """Explicit software fixture for the same server-owned Task v2 contract."""
    value = deepcopy(value)
    value["contractVersion"] = "aw-hil.exam-run/2"
    actors = value["scenario"]["actors"]
    collider_ids = [row["id"] for row in actors
                    if row.get("kind") in {"vehicle", "pedestrian", "cyclist", "obstacle"}]
    tested = value.get("testedVehicleIds", [row["id"] for row in actors if row.get("role") == "ego"])
    sources = [{"sourceId": "collision:" + identity, "kind": "collision", "participantId": identity,
                "sourceClass": "carla-event-only"} for identity in collider_ids]
    sources += [{"sourceId": "traffic-light:" + row["id"], "kind": "traffic-light",
                 "participantId": row["id"], "sourceClass": "native-traffic-light-state"}
                for row in actors if row.get("kind") == "traffic-light"]
    script = value["scenario"].get("script") or {}
    sources += [{"sourceId": "script-trigger:" + row["id"], "kind": "script-trigger",
                 "participantId": row["actorId"], "eventId": row["id"],
                 "sourceClass": "native-script-trigger"} for row in script.get("events", [])]
    roster = [{"participantId": row["id"], "role": row["role"], "kind": row["kind"],
               "collisionSourceId": "collision:" + row["id"] if row["id"] in collider_ids else None,
               "trafficLightSourceId": "traffic-light:" + row["id"] if row["kind"] == "traffic-light" else None,
               "scriptTriggerIds": ["script-trigger:" + event["id"] for event in script.get("events", [])
                                    if event["actorId"] == row["id"]]} for row in actors]
    value["safetyObservation"] = {"contractVersion": "aw-hil.safety-plan/2",
        "roster": roster, "expectedSources": sources, "geometry": {"source": "actor.bounding_box+snapshot.find",
            "metric": "oriented-bounding-box-overlap", "inflationFactor": 1.0, "overlapToleranceM": 1e-7,
            "expectedPairs": [{"sourceId": "geometry:" + ego + ":" + other,
                               "egoActorId": ego, "participantActorId": other}
                              for ego in tested for other in collider_ids if other != ego]}}
    value["determinism"] = {"contractVersion": "aw-hil.determinism/2", "seed": seed,
        "seedSource": "task-author", "python": {"method": "random.seed", "seed": seed},
        "numpy": {"method": "numpy.random.seed", "seed": seed},
        "trafficManager": {"status": "not-applicable", "reason": "formal-exam-does-not-use-traffic-manager"}}
    return value


def plan():
    authored=scripted_plan()
    raw=b"fixture-road"
    authored["road"]["fileSha256"]=authored["road"]["sourceFileId"]=sha256(raw).hexdigest()
    authored["document"]["road"].update(fileSha256=sha256(raw).hexdigest(),sourceFileId=sha256(raw).hexdigest())
    authored["documentSha256"]=utf8_hash(authored["document"])
    return freeze_safety_fixture({"contractVersion":"aw-hil.exam-run/1","runId":"exam-fixture","taskId":"task-fixture","mode":"single",
        "scenario":{"versionId":authored["scenarioVersionId"],"map":"TownFixture","mapSha256":sha256(raw).hexdigest(),
            "route":[{"x":1.,"y":2.,"z":.5}],"targetSpeedMps":0.,"authoringPlan":authored,
            "script":deepcopy(authored["document"]["script"]),
            "actors":[{"id":a["id"],"kind":a["kind"],"role":a["role"],"blueprint":a["blueprintId"],
                "poseENU":{"x":a["pose"]["x"],"y":a["pose"]["y"],"z":a["pose"]["z"],"yawRad":math.radians(a["pose"]["yawDeg"])}}
                for a in authored["document"]["actors"]]},
        "objects":[{"id":"control-fixture","type":"control","version":"1","selectedInputs":[
            {"inputId":"ego_state","frequencyHz":20.,"required":True},
            {"inputId":"target_speed","frequencyHz":20.,"required":True}],
            "deadlineMs":100.,"configurationHash":"1"*64}],
        "frameCount":2,"sensorConfig":{},"evaluation":{},
        "evaluationSensors":{"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
            "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}}})


class Capture:
    def __init__(self,run,vehicle,ego,sensors,blob,**kwargs):self.ego=ego;self.run=run;self.vehicle=vehicle;self.kwargs=kwargs
    def start(self):pass
    def close(self):pass
    def collision_summary(self):
        return {"contractVersion":"aw-hil.safety-observation-terminal/1","runId":self.run,"vehicleId":self.vehicle,
            "sourceId":"fixture-only-capture","lastCollectedFrameId":-1,"sequenceThrough":0,"droppedCount":0,
            "diagnosticOverflowCount":0,"pendingAnomalies":[],"complete":False,
            "reason":"native-collision-frame-watermark-unavailable"}
    def collect(self,world,snapshot,inputs,timeout,**kwargs):
        p=self.ego.get_transform().location
        data={"position":{"x":p.x,"y":-p.y,"z":p.z},"orientation":{"roll":0.,"pitch":0.,"yaw":0.},
            "velocity":{"x":0.,"y":0.,"z":0.},"speedMps":0.}
        return {"ego_state":{"frameId":snapshot.frame,"simTimeSec":snapshot.timestamp.elapsed_seconds,
            "health":"healthy","coordinate":"world","unit":"m,m/s,rad","data":data}}, {"frameId":snapshot.frame}


class Algorithms:
    def lease(self,identifier,run,vehicle):return {"leaseId":"lease-fixture","configurationHashes":{identifier:"1"*64}}
    def release(self,lease):pass
    def exchange(self,lease,request):
        from cluster_runtime.exam_contracts import output_header
        return {"status":"ok","output":{**output_header(request,"control"),
            "control":{"throttle":0.,"brake":1.,"steer":0.}}}


class Archive:
    def __init__(self):
        self.frames=[];self.incidents=[];self.result=None
        self.execution=None;self.released=False
    def blob(self,*args):raise AssertionError("no binary input selected")
    def freeze(self,*args):pass
    def append_frame(self,run,frame):self.frames.append(deepcopy(frame))
    def incident(self,run,event):self.incidents.append(event)
    def seal(self,run,result):self.result=deepcopy(result)
    def claim_execution(self,run,value):
        if self.execution is None:
            self.freeze(run,value["frozen"])
            self.execution=deepcopy(value)
            accepted=True
        else:accepted=False
        return {"contractVersion":"aw-hil.exam-execution-claim-receipt/1","runId":run,
            "requestedExecutionId":value["executionId"],"accepted":accepted,"reason":None,
            "execution":self.execution_status(run),"blockingExecution":None,"productionAccepted":False}
    def execution_status(self,run):
        if self.execution is None:raise FileNotFoundError(run)
        value=self.execution
        return {"contractVersion":"aw-hil.exam-execution-status/1","runId":run,
            "executionId":value["executionId"],"worldId":value["worldId"],"frozenSha256":value["frozenSha256"],
            "status":self.result["status"] if self.result is not None else "recovery-required",
            "reason":self.result.get("reason") if self.result is not None else "execution outcome not sealed",
            "frames":len(self.frames),"lastFrameId":self.frames[-1]["frameId"] if self.frames else None,
            "requiresReconciliation":not self.released,"released":self.released,
            "sealSha256":sha256(json.dumps(self.result,sort_keys=True).encode()).hexdigest() if self.result is not None else None,
            "result":deepcopy(self.result),"productionAccepted":False}
    def finish_execution(self,run,value):
        assert value["executionId"]==self.execution["executionId"]
        assert value["cleanupConfirmed"] is True and self.result["cleanup"]["confirmed"]
        self.released=True
        return {"contractVersion":"aw-hil.exam-execution-finish-receipt/1","runId":run,
            "executionId":value["executionId"],"released":True,"reason":None,
            "execution":self.execution_status(run),"productionAccepted":False}


def test_unpublished_missing_script_or_mutated_actor_are_prewrite_rejections():
    value=plan();assert validate_exam_plan(value)==value
    for altered in ("missing-plan","missing-script","changed-pose"):
        value=plan()
        if altered=="missing-plan":del value["scenario"]["authoringPlan"]
        elif altered=="missing-script":del value["scenario"]["script"]
        else:value["scenario"]["actors"][0]["poseENU"]["x"]+=1
        with pytest.raises(ValueError):validate_exam_plan(value)


def test_formal_v2_fixture_freezes_all_colliders_trigger_sources_and_seed_without_input_leak():
    value = plan()
    safety = value["safetyObservation"]
    actors = value["scenario"]["actors"]
    colliders = {row["id"] for row in actors
                 if row.get("kind") in {"vehicle", "pedestrian", "cyclist", "obstacle"}}
    assert value["contractVersion"] == "aw-hil.exam-run/2"
    assert {row["participantId"] for row in safety["expectedSources"]
            if row["kind"] == "collision"} == colliders
    assert {row["sourceId"] for row in safety["expectedSources"] if row["kind"] == "script-trigger"} == {
        "script-trigger:" + row["id"] for row in value["scenario"]["script"]["events"]}
    assert {row["participantActorId"] for row in safety["geometry"]["expectedPairs"]} == colliders - {"ego"}
    assert value["determinism"]["python"]["seed"] == value["determinism"]["numpy"]["seed"] == value["determinism"]["seed"] == 1
    assert value["determinism"]["trafficManager"]["status"] == "not-applicable"
    assert all(selection["inputId"] != "collision" for obj in value["objects"] for selection in obj["selectedInputs"])


@pytest.mark.parametrize("actor_type", ["vehicle.test", "walker.pedestrian.test", "sensor.camera.rgb"])
@pytest.mark.parametrize("gateway_owned", [False, True])
def test_existing_realtime_or_foreign_actors_reject_before_claim_archive_or_spawn(actor_type, gateway_owned):
    value=plan();world=BackendWorld(value["scenario"]["authoringPlan"],123)
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road")
    events=[]
    actor=NS(id=41,type_id=actor_type,destroy=lambda:events.append("destroy"))
    world.registry[actor.id]=actor
    gate=NS(claim=lambda run:events.append("claim"))
    archive=Archive();archive.freeze=lambda *args:events.append("freeze")
    runtime=ExamRuntime(world,CARLA,gate,Algorithms(),archive,native_version="1.0",
        owned_actor_ids=[actor.id] if gateway_owned else [])
    with patch("application.runtime.exam_runtime.threading.Thread") as thread:
        with pytest.raises(RuntimeError,match="release the prior session explicitly"):
            runtime.start(value)
        thread.assert_not_called()
    assert events==[] and world.writes==[] and world.spawn_count==0
    assert world.registry=={41:actor} and runtime.status()["status"]=="idle"


def test_exam_has_one_spawn_owner_one_clock_and_archives_production_script_evidence():
    value=plan();world=BackendWorld(value["scenario"]["authoringPlan"],123)
    with_collision_blueprint(world)
    source,target=Waypoint(-1,-2.),Waypoint(-2,1.5);source.right=target;target.left=source
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road",
        get_waypoint=lambda location,**kw:source if location.y<-.25 else target)
    carla=NS(**vars(CARLA));carla.WorldSettings=lambda:NS()
    carla.Rotation=lambda yaw=0.,pitch=0.,roll=0.:NS(yaw=yaw,pitch=pitch,roll=roll)
    carla.LaneType,carla.LaneChange=LANE_CARLA.LaneType,LANE_CARLA.LaneChange
    gate=MutationGate(lambda:world.id);archive=Archive()
    def controller(world,actor,spec):
        return NS(step=lambda snap,speed,point:CARLA.VehicleControl(throttle=.2,brake=0.,steer=.1))
    runtime=ExamRuntime(world,carla,gate,Algorithms(),archive,traffic_controller_factory=controller,native_version="1.0")
    with patch("application.runtime.exam_runtime.NativeFrameCapture",Capture):
        runtime.start(value);result=runtime.wait(5)
    assert result["status"]=="completed",json.dumps(result,ensure_ascii=False)
    assert result["cleanup"]["confirmed"] and archive.incidents==[]
    assert len(result["evaluationSensorBindings"])==2
    assert {row["vehicleId"] for row in result["evaluationSensorBindings"]}=={"ego","npc"}
    assert len({row["sensorId"] for row in result["evaluationSensorBindings"]})==2
    binding=next(row for row in result["evaluationSensorBindings"] if row["vehicleId"]=="ego")
    assert binding["vehicleId"]=="ego" and binding["algorithmInput"] is False
    assert binding["blueprintId"]=="sensor.other.collision" and binding["manifestSha256"]
    assert any(w[0]=="sensor-destroy" and w[1]==binding["sensorId"] for w in world.writes)
    assert world.spawn_count==2  # One ego by Exam; one NPC by AuthoringTransaction.
    assert len(archive.frames)==2 and world.registry=={}
    first=archive.frames[0]
    script=first["authoringFrame"]["sceneScript"]
    assert script["inputFrameId"]==first["frameId"]
    assert script["frameId"]==first["frameId"]+1
    assert any(event["kind"]=="change-lane-start" for event in script["eventReceipts"])
    assert result["authoringPreparation"]["planHash"]
    assert result["authoringCleanup"]["restored"]
    determinism = result["determinismEvidence"]
    assert determinism["contractVersion"] == "aw-hil.determinism-evidence/2"
    assert determinism["seed"] == value["determinism"]["seed"]
    assert determinism["python"] == {"method": "random.seed", "seed": 1, "applied": True}
    assert determinism["numpy"] == {"method": "numpy.random.seed", "seed": 1, "applied": True}
    assert determinism["trafficManager"] == value["determinism"]["trafficManager"]
    assert determinism["clock"] == {"synchronousMode": True, "fixedDeltaSeconds": .05}
    assert determinism["requestedSha256"]
    assert archive.result["determinismEvidence"] == determinism


def test_missing_frozen_evaluation_source_rejects_before_claim_archive_or_world_write():
    value=plan();value.pop("evaluationSensors")
    world=BackendWorld(value["scenario"]["authoringPlan"],123);events=[]
    runtime=ExamRuntime(world,CARLA,NS(claim=lambda run:events.append("claim")),Algorithms(),Archive(),native_version="1.0")
    with pytest.raises(ValueError,match="complete frozen"):runtime.start(value)
    assert events==[] and world.writes==[] and world.registry=={}


def test_failed_collision_listener_still_stops_capture_and_destroys_owned_sensor_and_vehicle():
    value=plan();world=BackendWorld(value["scenario"]["authoringPlan"],123)
    with_collision_blueprint(world)
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road")
    carla=NS(**vars(CARLA));carla.WorldSettings=lambda:NS()
    carla.Rotation=lambda yaw=0.,pitch=0.,roll=0.:NS(yaw=yaw,pitch=pitch,roll=roll)
    def controller(world,actor,spec):
        return NS(step=lambda snap,speed,point:CARLA.VehicleControl(throttle=.2,brake=0.,steer=.1))
    archive=Archive();runtime=ExamRuntime(world,carla,MutationGate(lambda:world.id),Algorithms(),archive,
        traffic_controller_factory=controller,native_version="1.0")
    class BrokenCapture(Capture):
        def start(self):raise RuntimeError("injected collision listener failure")
    with patch("application.runtime.exam_runtime.NativeFrameCapture",BrokenCapture):
        runtime.start(value);result=runtime.wait(5)
    assert result["status"]=="failed" and "listener failure" in result["reason"]
    assert result["cleanup"]["confirmed"] and world.registry=={}
    assert any(w[0]=="sensor-destroy" for w in world.writes)


@pytest.mark.parametrize("archive_fails", [False, True])
def test_terminal_safety_diagnostics_archive_failure_does_not_interrupt_native_cleanup(archive_fails):
    value=plan();world=BackendWorld(value["scenario"]["authoringPlan"],123)
    with_collision_blueprint(world)
    source,target=Waypoint(-1,-2.),Waypoint(-2,1.5);source.right=target;target.left=source
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road",
        get_waypoint=lambda location,**kw:source if location.y<-.25 else target)
    carla=NS(**vars(CARLA));carla.WorldSettings=lambda:NS()
    carla.Rotation=lambda yaw=0.,pitch=0.,roll=0.:NS(yaw=yaw,pitch=pitch,roll=roll)
    carla.LaneType,carla.LaneChange=LANE_CARLA.LaneType,LANE_CARLA.LaneChange
    gate=MutationGate(lambda:world.id);archive=Archive()
    class TerminalCapture(Capture):
        def collision_summary(self):
            value=super().collision_summary()
            value["diagnosticOverflowCount"]=1
            return value
    def incident(run,event):
        assert world.registry=={}  # World restoration finishes before archive I/O.
        if archive_fails:raise RuntimeError("injected archive ACK loss")
        archive.incidents.append(event)
    archive.incident=incident
    def controller(world,actor,spec):
        return NS(step=lambda snap,speed,point:CARLA.VehicleControl(throttle=.2,brake=0.,steer=.1))
    runtime=ExamRuntime(world,carla,gate,Algorithms(),archive,traffic_controller_factory=controller,native_version="1.0")
    with patch("application.runtime.exam_runtime.NativeFrameCapture",TerminalCapture):
        runtime.start(value);result=runtime.wait(5)
    assert world.registry=={} and result["authoringCleanup"]["restored"]
    if archive_fails:
        assert result["status"]=="failed" and result["cleanup"]["confirmed"] is False
        assert any("terminal safety diagnostics archive unconfirmed" in e for e in result["cleanup"]["errors"])
    else:
        assert result["status"]=="completed" and result["cleanup"]["confirmed"]
        assert archive.incidents[0]["safetyObservationTerminal"]["diagnosticOverflowCount"]==1
