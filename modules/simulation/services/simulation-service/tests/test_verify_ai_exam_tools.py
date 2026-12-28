"""Verification-tool topology fixtures; no CARLA connection or world mutation."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from application.runtime.official_scene_contract import build_official_scene_plan
from tests.test_official_native_source import fixture
from tests.test_native_lane_change import CARLA

TOOL_PATH=Path(__file__).resolve().parents[1]/"tools/verify_ai_exam.py"
spec=importlib.util.spec_from_file_location("_verify_ai_exam_tool_tests",TOOL_PATH)
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


class Waypoint:
    def __init__(self,x,lane=-1,y=0.):
        self.road_id=7;self.lane_id=lane;self.s=x;self.lane_width=3.5
        self.is_junction=False;self.lane_type="Driving";self.lane_change="Both"
        self.left_lane_marking=self.right_lane_marking=NS(lane_change="Both")
        self.transform=NS(location=NS(x=x,y=y,z=0.),rotation=NS(yaw=0.))
        self.adjacent=None
    def next(self,distance):
        row=Waypoint(self.s+distance,self.lane_id,self.transform.location.y)
        row.adjacent=self.adjacent
        return [row]
    def previous(self,distance):return [Waypoint(self.s-distance,self.lane_id,self.transform.location.y)]
    def get_left_lane(self):return self.adjacent
    def get_right_lane(self):return None


def test_red_scene_uses_explicit_native_signal_stop_waypoint_lane_width_and_source_binding():
    _,_,source=fixture()
    stop=Waypoint(20.)
    manifest={"nativeActorId":22,"blueprintId":"traffic.traffic_light","poseENU":{"x":20.,"y":4.,"z":3.,"yawDeg":0.},
        "boundingBox":{"location":{"x":0.,"y":0.,"z":0.},"extent":{"x":.5,"y":.5,"z":1.},
            "rotation":{"pitch":0.,"yaw":0.,"roll":0.}}}
    source["mapActors"]=[manifest]
    manifest["signalTiming"]={"openDriveId":"959","poleIndex":2,"group":[{"nativeActorId":22,
        "openDriveId":"959","poleIndex":2,"timings":{"red":2.,"green":10.,"yellow":3.}}]}
    light=NS(type_id="traffic.traffic_light",get_stop_waypoints=lambda:[stop])
    world=NS(get_actor=lambda identity:light if identity==22 else None)
    doc,route,receipt=tool.red_light_document(source,world,CARLA,22,0)
    plan=build_official_scene_plan("native-red-fixture","native-red-v1",doc,source)
    line=plan["document"]["script"]["stopLines"][0]
    assert line["start"]=={"x":20.,"y":-1.75,"z":0.}
    assert line["end"]=={"x":20.,"y":1.75,"z":0.}
    assert plan["document"]["actors"][0]["pose"]["x"]==8.
    assert plan["document"]["actors"][1]["nativeBinding"]["nativeActorId"]==22
    assert receipt["method"]=="native-traffic-light-get-stop-waypoints"
    assert route[-1]=={"x":20.,"y":0.,"z":0.}
    with pytest.raises(ValueError):tool.red_light_document(source,world,CARLA,None,0)
    with pytest.raises(ValueError):tool.red_light_document(source,world,CARLA,22,1)
    moving,_,_=tool.red_light_document(source,world,CARLA,22,0,moving_red=True)
    moving_plan=build_official_scene_plan("moving-red-fixture","moving-red-v1",moving,source)
    trigger=moving_plan["document"]["script"]["events"][1]["trigger"]
    assert trigger["type"]=="speed" and trigger["actorId"]=="ego" and trigger["value"]==.8


def test_overtaking_scene_requires_real_native_adjacent_permission_and_frozen_target_identity():
    _,_,source=fixture()
    source["spawnPoints"]=[{"index":3,"poseENU":{"x":0.,"y":0.,"z":.6,"yawDeg":0.}}]
    start=Waypoint(0.);adjacent=Waypoint(12.,-2,3.5);start.adjacent=adjacent
    native_map=NS(get_waypoint=lambda location,**kw:start)
    world=NS(get_map=lambda:native_map)
    doc,route,receipt=tool.overtaking_document(source,world,CARLA,3,"left")
    plan=build_official_scene_plan("native-lane-fixture","native-lane-v1",doc,source)
    action=plan["document"]["script"]["events"][0]["action"]
    assert action["type"]=="change-lane" and action["targetLane"]=={"roadId":"7","laneId":-2}
    assert plan["document"]["actors"][1]["pose"]["x"]==12.
    assert receipt["spawnIndex"]==3 and "unqualified" in receipt["baselineCapability"]
    adjacent.transform.rotation.yaw=180.
    with pytest.raises(RuntimeError):tool.overtaking_document(source,world,CARLA,3,"left")


def test_four_vut_selector_never_invents_positions_or_accepts_insufficient_separation():
    _,_,source=fixture()
    source["spawnPoints"]=[{"index":index,"poseENU":{"x":index*30.,"y":0.,"z":.6,"yawDeg":0.}} for index in range(4)]
    original=deepcopy(source["spawnPoints"])
    doc,chosen=tool.four_vehicle_document(source)
    assert chosen==original and [actor["pose"] for actor in doc["actors"]]==[row["poseENU"] for row in original]
    with pytest.raises(RuntimeError):tool.four_vehicle_document(source,100.)


def reusable_fixture(tmp_path):
    _,plan,source=fixture()
    payload=b"native-binary-fixture-only";digest=hashlib.sha256(payload).hexdigest()
    (tmp_path/"blobs").mkdir();(tmp_path/"blobs"/(digest+".bin")).write_bytes(payload)
    obj={"id":"candidate-1","version":"reference-1","configurationHash":"a"*64,"type":"control",
        "selectedInputs":[{"inputId":"ego_state","frequencyHz":20.,"required":True}],
        "deadlineMs":2000.,"outputMode":"control"}
    frozen={"contractVersion":"aw-hil.exam-run/1","runId":"base-run","taskId":"base-task","mode":"single",
        "frameCount":1,"objects":[obj],"testedAlgorithmIds":[obj["id"]],"sensorConfig":{"original":"retained"},
        "evaluationSensors":tool.new_evaluation_sources(),
        "evaluation":{"frozenThreshold":17},"scenario":{"versionId":plan["scenarioVersionId"],
            "map":source["mapName"],"mapSha256":source["opendriveSha256"],"authoringPlan":plan,
            "route":[{"x":1.,"y":2.,"z":3.}],"targetSpeedMps":1.}}
    frame={"frameId":100,"payload":{"uri":f"artifact://base-run/blobs/{digest}","sha256":digest,"bytes":len(payload),"encoding":"fixture"}}
    archive={"contractVersion":"aw-hil.exam-archive/1","runId":"base-run","productionAccepted":False,
        "frozen":frozen,"frozenSha256":tool.archive_hash(frozen),"timeline":[frame],
        "frames":[{"frameId":100,"sha256":tool.archive_hash(frame)}],"events":[],
        "result":{"runId":"base-run","status":"completed","cleanup":{"confirmed":True}}}
    path=tmp_path/"archive.json";path.write_text(json.dumps(archive),encoding="utf8")
    return source,archive,path,digest


def test_reuse_verifies_sealed_source_and_bytes_without_rebuilding_or_mutating_version(tmp_path):
    source,archive,path,_=reusable_fixture(tmp_path)
    before=path.read_bytes()
    frozen,receipt=tool.reusable_archive(path,source)
    assert frozen==archive["frozen"] and path.read_bytes()==before
    assert receipt["verifiedBlobCount"]==1 and receipt["sceneRebuilt"] is False
    assert receipt["sourceRunId"]=="base-run" and receipt["nativeSourceExactMatch"] is True
    replacement=deepcopy(frozen["objects"]);replacement[0].update(id="candidate-2",version="transparent-reference-2",configurationHash="b"*64)
    rerun=tool.reuse_frozen(frozen,"new-run",replacement)
    assert rerun["runId"]=="new-run" and rerun["taskId"]!="base-task"
    assert rerun["scenario"]==frozen["scenario"] and rerun["evaluation"]==frozen["evaluation"]
    assert rerun["sensorConfig"]==frozen["sensorConfig"] and rerun["testedAlgorithmIds"]==["candidate-2"]
    assert rerun["evaluationSensors"]==frozen["evaluationSensors"]
    assert frozen==archive["frozen"]


def test_new_verification_run_declares_native_evaluation_source_without_algorithm_input():
    binding=tool.new_evaluation_sources()
    assert binding=={"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
        "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}}
    binding["collision"]["algorithmInput"]=True
    assert tool.new_evaluation_sources()["collision"]["algorithmInput"] is False


def test_old_reuse_freeze_is_rejected_without_editing_or_backfilling_history(tmp_path):
    source,archive,path,_=reusable_fixture(tmp_path)
    archive["frozen"].pop("evaluationSensors")
    archive["frozenSha256"]=tool.archive_hash(archive["frozen"])
    path.write_text(json.dumps(archive),encoding="utf8");before=path.read_bytes()
    with pytest.raises(ValueError,match="freeze a new task"):tool.reusable_archive(path,source)
    assert path.read_bytes()==before and "evaluationSensors" not in archive["frozen"]
    with pytest.raises(ValueError,match="freeze a new task"):
        tool.reuse_frozen(archive["frozen"],"new-run",archive["frozen"]["objects"])
    assert "evaluationSensors" not in archive["frozen"]


@pytest.mark.parametrize("drift",["world","map","source","frozen","frame","blob","blob-missing","failed","cleanup","shadow"])
def test_reuse_fails_closed_on_source_drift_tampering_missing_bytes_and_incomplete_runs(tmp_path,drift):
    source,archive,path,digest=reusable_fixture(tmp_path)
    if drift=="world":source["worldId"]="999"
    elif drift=="map":source["opendriveSha256"]="e"*64
    elif drift=="source":source["weather"]["wetness"]+=1
    elif drift=="frozen":archive["frozen"]["evaluation"]["frozenThreshold"]=18
    elif drift=="frame":archive["timeline"][0]["frameId"]=101
    elif drift=="blob":(tmp_path/"blobs"/(digest+".bin")).write_bytes(b"tampered")
    elif drift=="blob-missing":(tmp_path/"blobs"/(digest+".bin")).unlink()
    elif drift=="failed":archive["result"]["status"]="failed"
    elif drift=="cleanup":archive["result"]["cleanup"]["confirmed"]=False
    elif drift=="shadow":archive["events"]=[{"event":"controller-switch"}]
    path.write_text(json.dumps(archive),encoding="utf8")
    with pytest.raises((ValueError,FileNotFoundError)):tool.reusable_archive(path,source)


@pytest.mark.parametrize("field",["selectedInputs","deadlineMs","outputMode","type","hardwareBinding","futureCondition"])
def test_reuse_rejects_candidate_condition_changes_including_unknown_fields(tmp_path,field):
    _,archive,_,_=reusable_fixture(tmp_path)
    objects=deepcopy(archive["frozen"]["objects"])
    objects[0][field]=["different-input"] if field=="selectedInputs" else "changed"
    with pytest.raises(ValueError):tool.reuse_frozen(archive["frozen"],"new-run",objects)


def explicit_cloud_plan():
    selected=lambda keys:[{"inputId":key,"frequencyHz":20.,"required":True} for key in keys]
    obj={"type":"cloud_control","version":"fixed-1","configurationHash":"a"*64,
        "selectedInputs":selected(["cloud_bsm"]),"deadlineMs":2000.}
    return {"runId":"cloud-run","testedVehicleIds":["VUT1","VUT2","VUT3","VUT4"],
        "scenario":{},
        "objects":[obj,{"selectedInputs":selected(["ego_state","target_speed","constraints"])}],
        "cloudBinding":{"contractVersion":"aw-hil.cloud-exam-run/1","runId":"cloud-run",
            "vehicleIds":["VUT1","VUT2","VUT3","VUT4"],"implementationVersion":obj["version"],
            "configurationHash":obj["configurationHash"],"selectedInputs":obj["selectedInputs"],
            "deadlineMs":obj["deadlineMs"],"runner":"external","constraints":{}}}


def explicit_constraints():
    return {"maxSpeedMps":1.,"allowedLanes":["road7-lane1"],"priorityOrder":["VUT1","VUT2","VUT3","VUT4"],
        "conflictZones":[{"id":"explicit-corridor","polygon":[{"x":1.,"y":2.,"z":0.},
            {"x":4.,"y":2.,"z":0.},{"x":4.,"y":5.,"z":0.},{"x":1.,"y":5.,"z":0.}]}]}


def test_explicit_cloud_constraints_preserve_external_geometry_and_native_four_ids(tmp_path):
    path=tmp_path/"constraints.json";value=explicit_constraints();path.write_text(json.dumps(value),encoding="utf8")
    plan=explicit_cloud_plan();original=deepcopy(plan)
    assert tool.cloud_constraints_file(path,plan)==value and plan==original


@pytest.mark.parametrize("change",["empty","wrong-id","duplicate-id","degenerate","nonfinite","unknown","duplicate-zone"])
def test_explicit_cloud_constraints_use_existing_binding_contract_and_fail_closed(tmp_path,change):
    value=explicit_constraints()
    if change=="empty":value["conflictZones"]=[]
    elif change=="wrong-id":value["priorityOrder"][0]="another-native-car"
    elif change=="duplicate-id":value["priorityOrder"][0]="VUT2"
    elif change=="degenerate":value["conflictZones"][0]["polygon"]=[{"x":1.,"y":1.,"z":0.}]*3
    elif change=="nonfinite":value["conflictZones"][0]["polygon"][0]["x"]=float("inf")
    elif change=="unknown":value["inventedField"]="unsupported"
    elif change=="duplicate-zone":value["conflictZones"]*=2
    path=tmp_path/"constraints.json";path.write_text(json.dumps(value),encoding="utf8")
    with pytest.raises(ValueError):tool.cloud_constraints_file(path,explicit_cloud_plan())
