"""Software native-interface fixture; no CARLA/services or formal Run evidence."""
from copy import deepcopy
import math
from types import SimpleNamespace as NS

from application.runtime.exam_runtime import ExamRuntime,validate_exam_plan
from application.runtime.mutation_gate import MutationGate
from application.runtime.authoring_schema_v1 import SceneDocument
from application.runtime.official_scene_contract import (
    EDITOR_SOURCE,official_hash,official_actor_manifest,build_editor_official_scene_plan)
from tests.test_official_native_source import fixture,Library
from tests.test_authoring_backend import BackendWorld
from tests.test_authoring_transaction import CARLA
from tests.test_exam_script_integration import Algorithms,Archive,with_collision_blueprint,freeze_safety_fixture
from tests.test_event_delivery_channel import POLICY

EGO = "actor-e63415dd-2e35-4047-8819-84c5160c3373"
NPC = "actor-9ac5caca-4f2b-49b9-87aa-1fd9ff3ac10a"


def test_single_runtime_slot_sensor_capture_and_safety_use_role_actor_uuid():
    _,legacy,source=fixture();doc=deepcopy(legacy["document"])
    ego=doc["actors"][0];ego["id"]=EGO
    digest=official_actor_manifest(ego,source)["manifestSha256"]
    ego.update(assetId="carla-native-"+digest,assetVersion=1,assetDigest=digest)
    npc=deepcopy(ego);npc.update(id=NPC,role="traffic",name="private static NPC")
    npc["pose"]["x"]+=20.;doc["actors"].append(npc)
    doc["provenance"]={"source":EDITOR_SOURCE,"sourceSha256":official_hash(source)}
    doc=SceneDocument.model_validate(doc).model_dump(mode="json",exclude_none=True)
    official=build_editor_official_scene_plan("private-editor-scene","private-editor-version",doc,source)
    value=freeze_safety_fixture({"contractVersion":"aw-hil.exam-run/2","runId":"private-editor-id-run","taskId":"private-editor-id-task",
        "mode":"single","frameCount":2,"sensorConfig":{},"evaluation":{},
        "evaluationSensors":{"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
            "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}},
        "objects":[{"id":"control-fixture","type":"control","version":"1","deadlineMs":1000.,"configurationHash":"1"*64,
            "selectedInputs":[{"inputId":"ego_state","frequencyHz":20.,"required":True},{"inputId":"target_speed","frequencyHz":20.,"required":True}]}],
        "scenario":{"versionId":official["scenarioVersionId"],"authoringPlan":official,"script":None,
            "map":source["mapName"],"mapSha256":source["opendriveSha256"],"targetSpeedMps":0.,"route":[{"x":1.,"y":2.,"z":.5}],
            "actors":[{"id":a["id"],"kind":a["kind"],"role":a["role"],"blueprint":a["blueprintId"],
                "poseENU":{"x":a["pose"]["x"],"y":a["pose"]["y"],"z":a["pose"]["z"],"yawRad":math.radians(a["pose"]["yawDeg"])}} for a in doc["actors"]]}})
    value["safetyObservation"]["eventDelivery"]=deepcopy(POLICY)
    assert validate_exam_plan(value)==value
    # The old World helper initializes its placeholder with a legacy ID; the
    # BackendWorld clears it. Only runtime then creates real fixture handles.
    world=BackendWorld(legacy,123);world.plan=official
    world.get_blueprint_library=Library;with_collision_blueprint(world)
    world.get_map=lambda:NS(name=source["mapName"],to_opendrive=lambda:"fixture-road",get_spawn_points=lambda:[
        NS(location=NS(x=1.,y=-2.,z=.5),rotation=NS(yaw=-30.))])
    carla=NS(**vars(CARLA));carla.WorldSettings=lambda:NS()
    carla.Rotation=lambda yaw=0.,pitch=0.,roll=0.:NS(yaw=yaw,pitch=pitch,roll=roll)
    class IdentityAlgorithms(Algorithms):
        def __init__(self):self.leased=[];self.requests=[]
        def lease(self,identifier,run,vehicle):
            self.leased.append(vehicle);return super().lease(identifier,run,vehicle)
        def exchange(self,lease,request):
            self.requests.append(deepcopy(request));return super().exchange(lease,request)
    algorithms=IdentityAlgorithms();archive=Archive()
    runtime=ExamRuntime(world,carla,MutationGate(lambda:world.id),algorithms,archive,native_version="1.0.0")
    original=deepcopy(value);runtime.start(value);result=runtime.wait(10)
    assert result["status"]=="completed",result
    assert algorithms.leased==[EGO] and [r["vehicleId"] for r in algorithms.requests]==[EGO,EGO]
    assert {row["vehicleId"] for row in result["evaluationSensorBindings"]}=={EGO,NPC}
    assert {row["sourceId"] for row in result["evaluationSensorBindings"]}=={f"collision:{EGO}",f"collision:{NPC}"}
    for frame in archive.frames:
        vehicle,=frame["vehicles"];assert vehicle["vehicleId"]==vehicle["groundTruth"]["vehicleId"]==EGO
        geometry=vehicle["groundTruth"]["coverage"]["geometry"]
        assert geometry["vehicleId"]==geometry["frameReceipt"]["vehicleId"]==EGO
        assert geometry["expectedPairs"]==[{"sourceId":f"geometry:{EGO}:{NPC}","egoActorId":EGO,"participantActorId":NPC}]
        assert vehicle["exchanges"][0]["input"]["vehicleId"]==vehicle["exchanges"][0]["output"]["vehicleId"]==EGO
        assert "groundTruth" not in vehicle["exchanges"][0]["input"]
    assert result["cleanup"]["confirmed"] and value==original and world.registry=={}
