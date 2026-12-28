"""Execute actual local CARLA exams against independently deployed mTLS services.

No generated sensor/truth fixture is used by this tool. It preserves each
attempt and failure, restores owned actors/settings, and keeps acceptance false.
Use a matching installed CARLA SDK on PYTHONPATH. The selected Run may fail:
successful transport and execution do not establish algorithm quality.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[5]
SIM=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"deploy/cluster"),str(SIM)]
from test_tls_helpers import TestTLS,service_entry
from application.runtime.exam_clients import ExamAlgorithmClient,ExamArchiveClient,ExamCloudClient
from application.runtime.exam_runtime import ExamRuntime
from application.runtime.mutation_gate import MutationGate
from application.runtime.official_native_source import capture_native_source
from application.runtime.official_scene_contract import (build_official_scene_plan,build_official_four_vut_plan,
    official_hash,validate_official_scene_plan)
from application.runtime.authoring_pid import authoring_pid_factory
from application.runtime.cloud_exam_runtime import CloudExamRouter
from application.runtime.native_lane_change import NativeLaneChange,lane_ref
from application.runtime.dynamics_capability import carla_family
from application.runtime.exam_sensor_preflight import validate_evaluation_sensor_binding


SELECTIONS={
 "perception":["lidar_points","ego_state"],
 "localization":["gnss","imu","map_lanes"],
 "planning":["localization_pose","perception_objects","route_waypoints","target_speed"],
 "control":["localization_pose","planning_trajectory"],
 "end_to_end":["lidar_points","ego_state","route_waypoints","target_speed"],
 "cloud_control":["cloud_bsm"],
}


def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")


def archive_hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(",",":"),allow_nan=False).encode("utf8")).hexdigest()


def new_evaluation_sources():
    """New tasks declare evaluation-only sensors; old freezes are not repaired."""
    return validate_evaluation_sensor_binding({"collision":{
        "contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
        "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}})


def reusable_archive(path,current_source):
    """Read and verify an immutable local archive; never rebuild its scene.

    Native source is captured by the caller. Full source equality is required;
    no map/source repair, threshold replacement or missing-blob substitution.
    """
    path=Path(path).resolve()
    raw=path.read_bytes();value=json.loads(raw)
    if (value.get("contractVersion")!="aw-hil.exam-archive/1" or value.get("productionAccepted") is not False
            or value.get("runId")!=value.get("frozen",{}).get("runId")
            or value.get("result",{}).get("runId")!=value.get("runId")
            or value["result"].get("status")!="completed"
            or value["result"].get("cleanup",{}).get("confirmed") is not True):
        raise ValueError("reuse requires a sealed completed cleanup-confirmed exam archive")
    if value.get("frozenSha256")!=archive_hash(value["frozen"]):raise ValueError("reused frozen archive digest differs")
    if value.get("frames")!=[{"frameId":row["frameId"],"sha256":archive_hash(row)} for row in value["timeline"]]:
        raise ValueError("reused sealed frame digests differ")
    if value.get("events"):raise ValueError("controller-handoff archive cannot be reused by this fixed-candidate tool")
    frozen=value["frozen"];scenario=frozen["scenario"]
    validate_evaluation_sensor_binding(frozen.get("evaluationSensors"))
    plan=validate_official_scene_plan(scenario["authoringPlan"])
    if (scenario["versionId"]!=plan["scenarioVersionId"] or scenario["map"]!=plan["nativeSource"]["mapName"]
            or scenario["mapSha256"]!=plan["nativeSource"]["opendriveSha256"]):
        raise ValueError("reused scene version/map is not the original official plan")
    if current_source!=plan["nativeSource"]:
        raise ValueError("reused scene requires exact same native world/map/source metadata")
    if len(value["timeline"])!=frozen["frameCount"]:raise ValueError("reused sealed archive has incomplete frames")
    verified_blobs={}
    def verify_refs(item):
        if type(item) is dict:
            if {"uri","bytes","sha256","encoding"}<=item.keys():
                digest=item["sha256"]
                if (type(digest) is not str or re.fullmatch("[0-9a-f]{64}",digest) is None
                        or item["uri"]!=f"artifact://{value['runId']}/blobs/{digest}"
                        or type(item["bytes"]) is not int or item["bytes"]<0):
                    raise ValueError("reused binary reference identity/digest invalid")
                if digest not in verified_blobs:
                    blob=(path.parent/"blobs"/(digest+".bin")).read_bytes()
                    if hashlib.sha256(blob).hexdigest()!=digest:raise ValueError("reused binary evidence digest differs")
                    verified_blobs[digest]=len(blob)
                if verified_blobs[digest]!=item["bytes"]:raise ValueError("reused binary evidence length differs")
            for child in item.values():verify_refs(child)
        elif type(item) is list:
            for child in item:verify_refs(child)
    verify_refs(value["timeline"])
    receipt={"sourceRunId":value["runId"],"sourceArchiveFileSha256":hashlib.sha256(raw).hexdigest(),
        "sourceFrozenSha256":value["frozenSha256"],"scenarioVersionId":scenario["versionId"],
        "authoringPlanSha256":official_hash(plan),"verifiedBlobCount":len(verified_blobs),
        "nativeSourceExactMatch":True,"sceneRebuilt":False,"productionAccepted":False}
    return deepcopy(frozen),receipt


def reuse_frozen(base,run_id,objects):
    """Replace only candidate identity/version/hash after exact slot checks."""
    validate_evaluation_sensor_binding(base.get("evaluationSensors"))
    if len(base["objects"])!=len(objects):raise ValueError("reused candidate stage count differs")
    value=deepcopy(base);value.update(runId=run_id,taskId=str(uuid.uuid4()))
    mapping={}
    for before,after in zip(base["objects"],objects):
        condition=lambda obj:{key:item for key,item in obj.items() if key not in {"id","version","configurationHash"}}
        if condition(before)!=condition(after):raise ValueError("reused candidate type/inputs/deadline/output/hardware conditions differ")
        mapping[before["id"]]=after["id"]
    value["objects"]=deepcopy(objects)
    if "testedAlgorithmIds" in value:value["testedAlgorithmIds"]=[mapping[identity] for identity in value["testedAlgorithmIds"]]
    if "cloudBinding" in value:
        cloud=next(obj for obj in objects if obj["type"]=="cloud_control")
        value["cloudBinding"].update(runId=run_id,implementationVersion=cloud["version"],configurationHash=cloud["configurationHash"])
    return value


def cloud_constraints_file(path,plan):
    """Apply explicit conflict geometry only after the current binding checks."""
    raw=Path(path).read_bytes()
    if len(raw)>256*1024:raise ValueError("explicit cloud constraints exceed bounded JSON budget")
    value=json.loads(raw)
    if type(value) is not dict or not value.get("conflictZones"):
        raise ValueError("explicit cloud constraints require nonempty conflictZones; no generated geometry")
    checked=deepcopy(plan);checked["cloudBinding"]["constraints"]=value
    CloudExamRouter.validate_binding(checked)
    return deepcopy(value)


def document(source,world,carla,scenario,pedestrian_placement=None):
    spawn=source["spawnPoints"][0]["poseENU"]
    transform=world.get_map().get_spawn_points()[0]
    waypoint=world.get_map().get_waypoint(transform.location)
    next_points=waypoint.next(20.)
    if len(next_points)!=1: raise RuntimeError("explicit selected spawn has ambiguous next road; choose a new published scene")
    end=next_points[0].transform.location
    route=[{k:spawn[k] for k in "xyz"},{"x":end.x,"y":-end.y,"z":end.z}]
    bp="vehicle.tesla.model3"
    if bp not in {b["id"] for b in source["blueprints"]}: raise RuntimeError("required official Tesla blueprint absent")
    ego={"id":"ego","role":"ego","kind":"vehicle","name":"官方主车","assetId":"official-tesla-model3","assetVersion":1,"blueprintId":bp,
         "pose":spawn,"speedMps":0.,"route":[],"behaviors":[],"evaluationRefs":[]}
    actors=[ego]
    doc={"schemaVersion":"aw-hil.scene-document/1","name":"原生AI考试-"+scenario,
         "coordinateSystem":{"type":"ENU","unit":"m","yawConvention":"ccw-from-east","yawUnit":"deg","speedUnit":"m/s","timeUnit":"s"},
         "road":{"schemaVersion":"aw-hil.road-reference/1","source":"carla-map","mapName":source["mapName"],"roadMu":.8,"segments":[]},
         "actors":actors,"environment":{"weather":"clear","nativeWeather":{"source":"native-readback","targetCarlaVersion":carla_family(source["serverVersion"]),"parameters":source["weather"]}},
         "durationS":30.,"provenance":{"source":"installed-official-carla-blueprint-inventory"}}
    if scenario=="pedestrian-crossing":
        # Explicit poses are derived from this selected official lane transform,
        # then frozen before spawning. No ground truth is sent to the candidate.
        yaw=math.radians(spawn["yawDeg"]);forward=(math.cos(yaw),math.sin(yaw));left=(-math.sin(yaw),math.cos(yaw))
        if pedestrian_placement is None: raise ValueError("pedestrian scene requires a prior recorded native placement confirmation")
        measured=json.loads(Path(pedestrian_placement).read_bytes())
        start={"x":spawn["x"]+8*forward[0]-3*left[0],"y":spawn["y"]+8*forward[1]-3*left[1],"z":measured["actualZ"]}
        finish={"x":start["x"]+6*left[0],"y":start["y"]+6*left[1],"z":start["z"]}
        walkers=[b["id"] for b in source["blueprints"] if b["id"].startswith("walker.pedestrian.")]
        person={"id":"person","role":"traffic","kind":"pedestrian","name":"官方行人","assetId":"official-pedestrian","assetVersion":1,"blueprintId":walkers[0],
                "pose":{**start,"yawDeg":math.degrees(math.atan2(left[1],left[0]))},"speedMps":0.,"route":[start,finish],"behaviors":[],"evaluationRefs":["spacing"]}
        ego["evaluationRefs"]=["spacing"]
        actors.append(person)
        doc["script"]={"schemaVersion":"aw-hil.scene-script/1","template":"pedestrian-crossing","stopLines":[],
            "events":[{"id":"cross","name":"真实行人横穿","actorId":"person","trigger":{"type":"time","value":0.,"comparison":"at-least"},"action":{"type":"set-speed","speedMps":1.,"accelerationMps2":1.},"durationS":20.}],
            "evaluations":[{"id":"spacing","metric":"minimum-gap","actorId":"ego","targetId":"person","comparison":"at-least","threshold":1.,"required":True}]}
    return doc,route


def criteria(kinds,doc):
    thresholds={kind:{"response_rate":{"operator":">=","value":1.,"unit":"ratio"},"latency_p95_ms":{"operator":"<=","value":1000.,"unit":"ms"}} for kind in kinds}
    params={}
    if "perception" in kinds:
        thresholds["perception"]["recall"]={"operator":">=","value":.8,"unit":"ratio"}
        person=next((a for a in doc["actors"] if a["kind"]=="pedestrian"),doc["actors"][0])
        center=person["pose"]
        params={"perceptionMaxDistanceM":3.,"perceptionRegion":{"coordinate":"world","min":{k:center[k]-10 for k in "xyz"},"max":{k:center[k]+10 for k in "xyz"},"categories":["pedestrian"]}}
    if "localization" in kinds:thresholds["localization"]["position_rmse_m"]={"operator":"<=","value":1.,"unit":"m"}
    if "control" in kinds:thresholds["control"]["speed_tracking_rmse_mps"]={"operator":"<=","value":1.,"unit":"m/s"}
    return {"contractVersion":"aw-hil.exam-criteria/1","thresholds":thresholds,"parameters":params}


def four_vehicle_document(source, minimum_separation_m=25.):
    """Select only exact observed native spawn points; never invent a grid."""
    chosen = []
    for row in source["spawnPoints"]:
        pose = row["poseENU"]
        if all(math.hypot(pose["x"]-old["poseENU"]["x"], pose["y"]-old["poseENU"]["y"]) >= minimum_separation_m for old in chosen):
            chosen.append(deepcopy(row))
        if len(chosen) == 4: break
    if len(chosen) != 4:
        raise RuntimeError("native source lacks four explicit spawn points with requested minimum separation")
    blueprint = "vehicle.tesla.model3"
    if blueprint not in {row["id"] for row in source["blueprints"]}:
        raise RuntimeError("required official Tesla blueprint absent")
    actors = [{"id": "VUT"+str(index+1), "role": "ego" if index == 0 else "traffic", "kind": "vehicle",
        "name": "官方被测车"+str(index+1), "assetId": "official-tesla-model3", "assetVersion": 1,
        "blueprintId": blueprint, "pose": row["poseENU"], "speedMps": 0., "route": [], "behaviors": [],
        "evaluationRefs": []} for index, row in enumerate(chosen)]
    doc = {"schemaVersion": "aw-hil.scene-document/1", "name": "原生四车云控考试",
        "road": {"schemaVersion": "aw-hil.road-reference/1", "source": "carla-map", "mapName": source["mapName"],
            "roadMu": .8, "segments": []}, "actors": actors,
        "environment": {"weather": "clear", "nativeWeather": {"source": "native-readback",
            "targetCarlaVersion": carla_family(source["serverVersion"]), "parameters": source["weather"]}},
        "durationS": 30., "provenance": {"source": "actual-official-native-four-vut-spawn-inventory"}}
    return doc, chosen


def native_document(source,actors,name):
    return {"schemaVersion":"aw-hil.scene-document/1","name":name,
        "road":{"schemaVersion":"aw-hil.road-reference/1","source":"carla-map","mapName":source["mapName"],"roadMu":.8,"segments":[]},
        "actors":actors,"environment":{"weather":"clear","nativeWeather":{"source":"native-readback",
            "targetCarlaVersion":carla_family(source["serverVersion"]),"parameters":deepcopy(source["weather"])}},
        "durationS":30.,"provenance":{"source":"actual-official-native-scene-geometry"}}


def native_ego(pose,name):
    return {"id":"ego","role":"ego","kind":"vehicle","name":name,"assetId":"official-tesla-model3",
        "assetVersion":1,"blueprintId":"vehicle.tesla.model3","pose":deepcopy(pose),"speedMps":0.,
        "route":[],"behaviors":[],"evaluationRefs":[]}


def waypoint_record(waypoint):
    value=waypoint.transform
    return {"roadId":str(waypoint.road_id),"laneId":waypoint.lane_id,"s":float(waypoint.s),
        "isJunction":bool(waypoint.is_junction),"laneType":str(waypoint.lane_type),"laneWidthM":float(waypoint.lane_width),
        "laneChange":str(waypoint.lane_change),"poseENU":{"x":float(value.location.x),"y":-float(value.location.y),
            "z":float(value.location.z),"yawDeg":math.remainder(-float(value.rotation.yaw),360.)}}


def unique_lane_point(points, reference):
    rows=[point for point in points if lane_ref(point)==lane_ref(reference)]
    if len(rows)!=1:raise ValueError("native lane path has no single exact same-road/lane waypoint")
    return rows[0]


def red_light_document(source,world,carla,traffic_light_id,stop_waypoint_index,approach_m=12.,clearance_m=.6,moving_red=False):
    if traffic_light_id is None or stop_waypoint_index is None:
        raise ValueError("red-light scene requires explicit --traffic-light-id and --stop-waypoint-index")
    manifest=next((row for row in source["mapActors"] if row["nativeActorId"]==traffic_light_id),None)
    actor=world.get_actor(traffic_light_id)
    if manifest is None or actor is None or actor.type_id!="traffic.traffic_light":
        raise ValueError("explicit native traffic light absent from frozen inventory")
    stops=list(actor.get_stop_waypoints())
    if not 0<=stop_waypoint_index<len(stops):raise ValueError("selected native stop waypoint absent")
    stop=stops[stop_waypoint_index]
    if stop.lane_type!=carla.LaneType.Driving or not math.isfinite(stop.lane_width) or stop.lane_width<=0:
        raise ValueError("native stop waypoint must have an explicit driving lane width")
    start=unique_lane_point(stop.previous(approach_m),stop)
    if start.is_junction:raise ValueError("approach spawn must be outside a native junction")
    record=waypoint_record(start);pose=deepcopy(record["poseENU"]);pose["z"]+=clearance_m
    # Base schema is built from official native source, then all requested
    # geometry is replaced by the explicitly selected stop-lane geometry.
    ego=native_ego(pose,"官方红灯测试主车");ego["evaluationRefs"]=["red-count","stop-before"]
    doc=native_document(source,[ego],"真实原生红灯停止线考试")
    signal={"id":"signal","role":"static","kind":"traffic-light","name":"明确选择的原生交通灯",
        "assetId":"official-map-light-"+str(traffic_light_id),"assetVersion":1,"blueprintId":manifest["blueprintId"],
        "pose":deepcopy(manifest["poseENU"]),"speedMps":0.,"route":[],"behaviors":[],"evaluationRefs":[],
        "nativeBinding":{"schemaVersion":"aw-hil.native-actor-binding/1","nativeActorId":traffic_light_id,
            "worldId":source["worldId"],"nativeMapName":source["mapName"],"opendriveSha256":source["opendriveSha256"]}}
    doc["actors"].append(signal)
    point=stop.transform.location;yaw=math.radians(-stop.transform.rotation.yaw)
    left=(-math.sin(yaw),math.cos(yaw));half=stop.lane_width*.5
    line={"id":"native-stop-line","name":"原生交通灯控制车道停止线","signalActorId":"signal",
        "start":{"x":point.x-left[0]*half,"y":-point.y-left[1]*half,"z":point.z},
        "end":{"x":point.x+left[0]*half,"y":-point.y+left[1]*half,"z":point.z},
        "approachYawDeg":math.degrees(yaw)}
    doc["script"]={"schemaVersion":"aw-hil.scene-script/1","template":"red-light-stop","stopLines":[line],
        "events":[{"id":"set-red","name":"明确原生灯设红","actorId":"signal",
            "trigger":{"type":"time","value":0.,"comparison":"at-least"},"action":{"type":"signal-state","signalState":"red"},"durationS":20.}],
        "evaluations":[{"id":"red-count","metric":"red-light-violations","actorId":"ego","stopLineId":line["id"],
            "comparison":"at-most","threshold":0.,"required":True},
            {"id":"stop-before","metric":"stop-before-line","actorId":"ego","stopLineId":line["id"],
                "comparison":"at-most","threshold":8.,"required":True}]}
    if moving_red:
        doc["script"]["events"]=[{"id":"set-green","name":"原生灯初始绿灯确认","actorId":"signal",
            "trigger":{"type":"time","value":0.,"comparison":"at-least"},
            "action":{"type":"signal-state","signalState":"green"},"durationS":.05},
            {"id":"moving-red","name":"真实主车速度触发红灯","actorId":"signal",
                "trigger":{"type":"speed","value":.8,"comparison":"at-least","actorId":"ego"},
                "action":{"type":"signal-state","signalState":"red"},"durationS":20.}]
    receipt={"method":"native-traffic-light-get-stop-waypoints","nativeActorId":traffic_light_id,
        "worldId":source["worldId"],"mapName":source["mapName"],"opendriveSha256":source["opendriveSha256"],
        "stopWaypointIndex":stop_waypoint_index,"nativeStopWaypoints":[waypoint_record(row) for row in stops],
        "approachWaypoint":record,"approachDistanceM":approach_m,"requestedVehicleClearanceM":clearance_m,
        "stopLine":deepcopy(line),"productionAccepted":False}
    receipt["movingRedTrigger"]={"source":"native-confirmed-ego-speed","minimumSpeedMps":.8} if moving_red else None
    doc["provenance"]["sourceSha256"]=official_hash(receipt)
    route=[{key:pose[key] for key in "xyz"},{"x":point.x,"y":-point.y,"z":point.z}]
    return doc,route,receipt


def overtaking_document(source,world,carla,spawn_index,direction,clearance_m=.6):
    row=next((row for row in source["spawnPoints"] if row["index"]==spawn_index),None)
    if row is None or direction not in {"left","right"}:raise ValueError("overtaking requires an exact native spawn index and lane-change side")
    location=carla.Location(x=row["poseENU"]["x"],y=-row["poseENU"]["y"],z=row["poseENU"]["z"])
    start=world.get_map().get_waypoint(location,project_to_road=False)
    if start is None:raise ValueError("selected native spawn has no exact driving waypoint")
    npc=unique_lane_point(start.next(12.),start)
    adjacent=getattr(npc,"get_"+direction+"_lane")()
    if adjacent is None:raise ValueError("native adjacent lane absent")
    planner=NativeLaneChange(world,carla,lane_ref(adjacent),guard=lambda:None)
    planner._driving(npc);planner._adjacent(npc)
    end=unique_lane_point(npc.next(20.),npc)
    target_end=unique_lane_point(adjacent.next(20.),adjacent)
    ego=native_ego(row["poseENU"],"官方超车测试主车");ego["evaluationRefs"]=["overtake"]
    doc=native_document(source,[ego],"真实原生换道与超车判定考试")
    npc_record=waypoint_record(npc);npc_pose=deepcopy(npc_record["poseENU"]);npc_pose["z"]+=clearance_m
    def point(waypoint):return {key:waypoint_record(waypoint)["poseENU"][key] for key in "xyz"}
    participant={**deepcopy(ego),"id":"npc","role":"traffic","name":"官方原生换道参照车","pose":npc_pose,
        "route":[point(npc),point(end)],"evaluationRefs":["overtake"]}
    doc.update(name="真实原生换道与超车判定考试",actors=[ego,participant])
    doc["script"]={"schemaVersion":"aw-hil.scene-script/1","template":"overtaking","stopLines":[],
        "events":[{"id":"native-lane-change","name":"原生相邻车道换道","actorId":"npc",
            "trigger":{"type":"time","value":0.,"comparison":"at-least"},
            "action":{"type":"change-lane","speedMps":2.,"accelerationMps2":1.,"targetLane":lane_ref(adjacent)},"durationS":20.}],
        "evaluations":[{"id":"overtake","metric":"overtaking-time","actorId":"ego","targetId":"npc",
            "comparison":"at-most","threshold":20.,"required":True,"overtaking":{"triggerDistanceM":25.,
                "earliestLaneChangeS":0.,"targetLane":lane_ref(adjacent),"maxAccelerationMps2":2.,"completionGapM":8.}}]}
    receipt={"method":"native-same-direction-adjacent-marking-verified","spawnIndex":spawn_index,"side":direction,
        "worldId":source["worldId"],"mapName":source["mapName"],"opendriveSha256":source["opendriveSha256"],
        "sourceWaypoint":waypoint_record(start),"participantWaypoint":npc_record,"adjacentWaypoint":waypoint_record(adjacent),
        "routeEnd":waypoint_record(end),"targetRouteEnd":waypoint_record(target_end),
        "laneMarkingChange":str(getattr(npc,direction+"_lane_marking").lane_change),"requestedVehicleClearanceM":clearance_m,
        "baselineCapability":"quality-unqualified; tested ego does not claim an overtaking controller","productionAccepted":False}
    doc["provenance"]["sourceSha256"]=official_hash(receipt)
    return doc,[point(start),point(end)],receipt


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--mode",choices=("perception","localization","planning","planning-control","control","full-stack","end-to-end","cloud-four"),default="perception")
    parser.add_argument("--frames",type=int,default=40);parser.add_argument("--scenario",choices=("stationary","pedestrian-crossing","red-light-stop","overtaking"),default="pedestrian-crossing")
    parser.add_argument("--pedestrian-placement",type=Path)
    parser.add_argument("--minimum-vut-separation",type=float,default=25.)
    parser.add_argument("--plan-only",action="store_true")
    parser.add_argument("--inspect-native-scenarios",action="store_true")
    parser.add_argument("--traffic-light-id",type=int)
    parser.add_argument("--stop-waypoint-index",type=int)
    parser.add_argument("--approach-distance",type=float,default=12.)
    parser.add_argument("--vehicle-clearance",type=float,default=.6)
    parser.add_argument("--ego-spawn-index",type=int)
    parser.add_argument("--lane-change-side",choices=("left","right"))
    parser.add_argument("--carla-root",type=Path)
    parser.add_argument("--candidate-fault",choices=("none","reject","timeout","crash","invalid-output"),default="none")
    parser.add_argument("--fault-after",type=int,default=3)
    parser.add_argument("--shadow-after",type=int)
    parser.add_argument("--shadow-stable",type=int,default=2)
    parser.add_argument("--moving-red",action="store_true")
    parser.add_argument("--target-speed",type=float,default=1.)
    parser.add_argument("--reuse-scene-from",type=Path)
    parser.add_argument("--implementation-version",default="transparent-reference-1")
    parser.add_argument("--cloud-constraints",type=Path)
    args=parser.parse_args()
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    result={"productionAccepted":False,"stage":"connecting-native","mode":args.mode}
    started=time.monotonic()
    try:
        if not math.isfinite(args.target_speed) or not 0<=args.target_speed<=10:
            raise ValueError("explicit verification target speed must be finite in 0..10 m/s")
        if re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,127}",args.implementation_version) is None:
            raise ValueError("explicit reference implementation version must be a bounded identifier")
        if args.reuse_scene_from and (args.shadow_after is not None or args.candidate_fault!="none" or args.inspect_native_scenarios):
            raise ValueError("scene reuse requires independent fixed candidates without shadow/fault/inspection overrides")
        if args.cloud_constraints and args.mode!="cloud-four":
            raise ValueError("--cloud-constraints is only valid for --mode cloud-four")
        dump(output/"execution-intent.json",{"mode":args.mode,"scenario":args.scenario,"requestedFrames":args.frames,
            "candidateFault":args.candidate_fault,"faultAfterRealRequests":args.fault_after,
            "reuseSceneFrom":str(args.reuse_scene_from) if args.reuse_scene_from else None,
            "implementationVersion":args.implementation_version,"referenceSourceSha256":hashlib.sha256(
                (ROOT/"modules/algorithm_center/services/algorithm-service/tools/reference_exam.py").read_bytes()).hexdigest(),
            "declaredVersionDoesNotEstablishPerformanceImprovement":True,
            "negativePathEvidence":args.candidate_fault!="none","productionAccepted":False})
        import carla
        client=carla.Client("127.0.0.1",2000);client.set_timeout(10.)
        world=client.get_world();version=client.get_server_version()
        if not world.get_settings().synchronous_mode: world.wait_for_tick(10.)
        source=capture_native_source(world,version);dump(output/"native-source.json",source)
        if args.moving_red and (args.scenario!="red-light-stop" or args.mode!="planning-control"):
            raise ValueError("moving-red verification requires explicit red-light-stop planning-control chain")
        if args.inspect_native_scenarios:
            lights=[]
            for manifest in source["mapActors"]:
                native_light=world.get_actor(manifest["nativeActorId"])
                lights.append({"nativeActorId":manifest["nativeActorId"],"stopWaypoints":[waypoint_record(wp) for wp in native_light.get_stop_waypoints()]})
            lane_options=[]
            for spawn_row in source["spawnPoints"]:
                p=spawn_row["poseENU"]
                wp=world.get_map().get_waypoint(carla.Location(x=p["x"],y=-p["y"],z=p["z"]),project_to_road=False)
                if wp is None:continue
                for side in ("left","right"):
                    try:
                        npc_wp=unique_lane_point(wp.next(12.),wp)
                        other=getattr(npc_wp,"get_"+side+"_lane")()
                        if other is None:continue
                        check=NativeLaneChange(world,carla,lane_ref(other),guard=lambda:None)
                        check._driving(npc_wp);check._adjacent(npc_wp)
                        lane_options.append({"spawnIndex":spawn_row["index"],"side":side,
                            "participantWaypoint":waypoint_record(npc_wp),"targetLane":lane_ref(other)})
                    except (ValueError,RuntimeError):continue
            dump(output/"native-scenario-options.json",{"source":"native-read-only-geometry","trafficLights":lights,"laneChangeOptions":lane_options,"productionAccepted":False})
            result.update(stage="native-inspection-only",readOnly=True)
            return 0
        is_cloud = args.mode == "cloud-four"
        reuse_base=None
        if args.reuse_scene_from:
            reuse_base,reuse_receipt=reusable_archive(args.reuse_scene_from,source)
            official=deepcopy(reuse_base["scenario"]["authoringPlan"])
            expected_mode="cloud-four" if is_cloud else "full-stack" if args.mode=="full-stack" else "end-to-end" if args.mode=="end-to-end" else "single"
            if (reuse_base["mode"]!=expected_mode or reuse_base["frameCount"]!=args.frames
                    or reuse_base["scenario"].get("targetSpeedMps")!=args.target_speed):
                raise ValueError("reuse mode/frame count/target speed must exactly match the sealed source")
            doc=official["document"];route=deepcopy(reuse_base["scenario"]["route"])
            dump(output/"source-reuse-receipt.json",reuse_receipt)
        elif is_cloud:
            if not math.isfinite(args.minimum_vut_separation) or args.minimum_vut_separation < 20.:
                raise ValueError("minimum VUT separation must be a finite value of at least 20 metres")
            doc, selected_spawns = four_vehicle_document(source, args.minimum_vut_separation)
            dump(output/"selected-native-spawns.json", {"minimumSeparationM": args.minimum_vut_separation,
                "spawnPoints": selected_spawns, "source": "native-get-spawn-points", "productionAccepted": False})
            route = [{key: doc["actors"][0]["pose"][key] for key in "xyz"}]
            official=build_official_four_vut_plan(str(uuid.uuid4()),str(uuid.uuid4()),doc,source,[a["id"] for a in doc["actors"]])
        else:
            if (not math.isfinite(args.vehicle_clearance) or not 0<=args.vehicle_clearance<=2
                    or not math.isfinite(args.approach_distance) or not 5<=args.approach_distance<=100):
                raise ValueError("explicit native placement clearance/approach is outside verification budget")
            if args.scenario=="red-light-stop":
                doc,route,geometry=red_light_document(source,world,carla,args.traffic_light_id,args.stop_waypoint_index,args.approach_distance,args.vehicle_clearance,args.moving_red)
                dump(output/"native-scene-geometry.json",geometry)
            elif args.scenario=="overtaking":
                doc,route,geometry=overtaking_document(source,world,carla,args.ego_spawn_index,args.lane_change_side,args.vehicle_clearance)
                dump(output/"native-scene-geometry.json",geometry)
            else:
                doc,route=document(source,world,carla,args.scenario,args.pedestrian_placement)
            official=build_official_scene_plan(str(uuid.uuid4()),str(uuid.uuid4()),doc,source)
        doc=official["document"]
        dump(output/"official-scene-plan.json",official)
        if args.plan_only:
            result.update(stage="native-plan-only",readOnly=True,scenarioVersionId=official["scenarioVersionId"])
            return 0
        kinds=["cloud_control","control"] if is_cloud else ["perception","planning","control"] if args.mode=="planning-control" else ["perception","planning"] if args.mode=="planning" else ["perception","localization","planning","control"] if args.mode=="full-stack" else ["end_to_end"] if args.mode=="end-to-end" else [args.mode]
        if args.mode=="control": SELECTIONS["control"]=["ego_state","target_speed"]
        if args.mode=="planning": SELECTIONS["planning"]=["ego_state","perception_objects","route_waypoints","target_speed"]
        if args.mode=="planning-control":
            SELECTIONS["planning"]=["ego_state","perception_objects","route_waypoints","target_speed","traffic_light_observation"]
            SELECTIONS["control"]=["ego_state","planning_trajectory"]
        if is_cloud: SELECTIONS["control"]=["ego_state","target_speed","constraints"]
        run_id=str(uuid.uuid4())
        with ExitStack() as stack:
            private=output/"private";private.mkdir()
            tls=TestTLS(private)
            aw,ar,asensor=(tls.token_file("archive-"+name) for name in ("writer","reader","sensor"))
            archive_url=stack.enter_context(tls.service(service_entry("archive"),"archive",{"AW_HIL_ARCHIVE_DIR":private/"archive","AW_HIL_ARCHIVE_TOKEN_FILE":aw,"AW_HIL_ARCHIVE_READ_TOKEN_FILE":ar,"AW_HIL_ARCHIVE_SENSOR_TOKEN_FILE":asensor},aw))
            sensor_config=private/"sensor-source.json"
            dump(sensor_config,{"url":archive_url,"caFile":str(tls.path/"ca.crt"),"certFile":str(tls.path/"client.crt"),"keyFile":str(tls.path/"client.key"),"tokenFile":asensor})
            token=tls.token_file("algorithm")
            shadow_token=tls.token_file("algorithm-shadow") if args.shadow_after is not None else None
            algorithm_settings={"AW_HIL_ALGORITHM_TOKEN_FILE":token,"AW_HIL_EXAM_ALGORITHM_DIR":private/"algorithms","AW_HIL_EXAM_SLOTS":"8"}
            if shadow_token:algorithm_settings["AW_HIL_EXAM_SHADOW_TOKEN_FILE"]=shadow_token
            algorithm_url=stack.enter_context(tls.service(service_entry("algorithm-runtime"),"algorithm-runtime",algorithm_settings,token))
            algorithm=tls.endpoint(algorithm_url,token);archive=tls.endpoint(archive_url,aw);reader=tls.endpoint(archive_url,ar)
            for port in (algorithm,archive,reader):stack.callback(port.close)
            objects=[];registered_configs={}
            for kind in kinds:
                slot=len(objects)
                if reuse_base is not None and (slot>=len(reuse_base["objects"]) or reuse_base["objects"][slot]["type"]!=kind):
                    raise ValueError("reuse requires the original candidate stage types/order")
                selected=deepcopy(reuse_base["objects"][slot]["selectedInputs"]) if reuse_base is not None else [{"inputId":key,"frequencyHz":20.,"required":True} for key in SELECTIONS[kind]]
                command = ([sys.executable,"-B","-u",str(ROOT/"modules/cloud_control/services/cloud-control-service/tools/reference_exam_cloud.py")]
                    if kind == "cloud_control" else [sys.executable,"-B","-u",str(ROOT/"modules/algorithm_center/services/algorithm-service/tools/reference_exam.py"),"--sensor-source-config",str(sensor_config)])
                if args.candidate_fault!="none":
                    if kind=="cloud_control":raise ValueError("cloud fault injection needs its own explicitly frozen candidate")
                    command=[sys.executable,"-B","-u",str(SIM/"tools/exam_fault_candidate.py"),"--candidate",str(ROOT/"modules/algorithm_center/services/algorithm-service/tools/reference_exam.py"),
                        "--sensor-source-config",str(sensor_config),"--fault",args.candidate_fault,"--after",str(args.fault_after)]
                implementation_version=("transparent-bsm-reference-1" if kind=="cloud_control" and args.implementation_version=="transparent-reference-1" else args.implementation_version)
                config={"name":"reference-"+kind,"type":kind,"contractVersion":kind+"/1","implementationVersion":implementation_version,
                    "transport":{"kind":"process","command":command},
                    "selectedInputs":selected,"timeoutMs":reuse_base["objects"][slot]["deadlineMs"] if reuse_base is not None else 2000.,"resource":{"cpuCores":2.,"memoryMb":512,"gpuCount":0},
                    "outputMode":reuse_base["objects"][slot]["outputMode"] if reuse_base is not None else {"perception":"objects","localization":"pose","planning":"trajectory","control":"control","end_to_end":"control","cloud_control":"commands"}[kind]}
                registered=algorithm.json("POST","/internal/v1/exam/algorithms",config,timeout=10)
                checked=algorithm.json("POST",f"/internal/v1/exam/algorithms/{registered['id']}/check",{},timeout=20)
                dump(output/(kind+"-check.json"),checked)
                if checked["state"]!="ready":raise RuntimeError("candidate fixed health check failed: "+json.dumps(checked["check"]))
                objects.append({"id":registered["id"],"type":kind,"version":registered["implementationVersion"],"configurationHash":registered["configurationHash"],"selectedInputs":selected,"deadlineMs":config["timeoutMs"],"outputMode":config["outputMode"]})
                registered_configs[kind]=deepcopy(config)
            shadow_candidate=None
            if args.shadow_after is not None:
                if (not 0<=args.shadow_after<args.frames or not 2<=args.shadow_stable<=1000
                        or is_cloud or args.candidate_fault!="none"):
                    raise ValueError("shadow verification requires a supported direct-control mode, no injected fault and bounded native frame policy")
                direct=[obj for obj in objects if obj["type"] in {"control","end_to_end"} and obj["outputMode"]=="control"]
                if len(direct)!=1:raise ValueError("shadow verification requires exactly one direct-control output")
                candidate_config=deepcopy(registered_configs[direct[0]["type"]])
                candidate_config.update(name="reference-shadow-"+direct[0]["type"],implementationVersion="transparent-reference-shadow-2")
                shadow_candidate=algorithm.json("POST","/internal/v1/exam/algorithms",candidate_config,timeout=10)
                shadow_checked=algorithm.json("POST",f"/internal/v1/exam/algorithms/{shadow_candidate['id']}/check",{},timeout=20)
                dump(output/"shadow-candidate-check.json",shadow_checked)
                if shadow_checked["state"]!="ready":raise RuntimeError("shadow candidate fixed health check failed")
            sensorConfig={"lidar_points":{"attributes":{"channels":32,"range":50.,"points_per_second":64000,"rotation_frequency":20,"sensor_tick":.05},"mount":{"x":0.,"y":0.,"z":2.}},
                "gnss":{"attributes":{"sensor_tick":.05},"mount":{"x":0.,"y":0.,"z":0.}},"imu":{"attributes":{"sensor_tick":.05},"mount":{"x":0.,"y":0.,"z":0.}}}
            cloud_client = None
            if is_cloud:
                cloud_token=tls.token_file("cloud-admin")
                cloud_env={"AW_CLOUD_MODE":"production","AW_CLOUD_DATA_DIR":private/"cloud",
                    "AW_CLOUD_ADMIN_KEY":Path(cloud_token).read_text(encoding="ascii").strip(), "AW_CLOUD_ACK_TIMEOUT_MS":"10000"}
                for vehicle in ("V1","V2","V3","V4"):
                    cloud_env["AW_CLOUD_"+vehicle+"_KEY"]=Path(tls.token_file("cloud-"+vehicle)).read_text(encoding="ascii").strip()
                cloud_url=stack.enter_context(tls.service(ROOT/"modules/cloud_control/services/cloud-control-service/main.py","cloud-control",cloud_env,cloud_token))
                cloud_endpoint=tls.endpoint(cloud_url,cloud_token);stack.callback(cloud_endpoint.close)
                cloud_client=ExamCloudClient(cloud_endpoint)
            frozen={"contractVersion":"aw-hil.exam-run/1","runId":run_id,"taskId":str(uuid.uuid4()),"mode":"cloud-four" if is_cloud else "full-stack" if args.mode=="full-stack" else "end-to-end" if args.mode=="end-to-end" else "single","frameCount":args.frames,
                "evaluationSensors":new_evaluation_sources(),
                "objects":objects,"sensorConfig":sensorConfig,"evaluation":criteria(["planning"] if args.mode in {"planning","planning-control"} else kinds,doc),"scenario":{"versionId":official["scenarioVersionId"],"map":source["mapName"],"mapSha256":source["opendriveSha256"],
                    "actors":[{"id":a["id"],"role":a["role"],"kind":a["kind"],"blueprint":a["blueprintId"],"poseENU":{**{k:a["pose"][k] for k in "xyz"},"yawRad":math.radians(a["pose"]["yawDeg"])}} for a in doc["actors"]],
                    "route":route,"targetSpeedMps":args.target_speed,"authoringPlan":official}}
            if "script" in doc:frozen["scenario"]["script"]=doc["script"]
            if args.mode in {"planning","planning-control"}:frozen["testedAlgorithmIds"]=[obj["id"] for obj in objects if obj["type"]=="planning"]
            if is_cloud:
                frozen["testedVehicleIds"]=deepcopy(official["testedVehicleIds"])
                frozen["cloudBinding"]={"contractVersion":"aw-hil.cloud-exam-run/1","runId":run_id,
                    "vehicleIds":deepcopy(official["testedVehicleIds"]),"implementationVersion":objects[0]["version"],
                    "configurationHash":objects[0]["configurationHash"],"selectedInputs":deepcopy(objects[0]["selectedInputs"]),
                    "deadlineMs":objects[0]["deadlineMs"],"runner":"external","constraints":{"maxSpeedMps":1.,
                        "allowedLanes":[],"priorityOrder":deepcopy(official["testedVehicleIds"]),"conflictZones":[]}}
            if reuse_base is not None:frozen=reuse_frozen(reuse_base,run_id,objects)
            if args.cloud_constraints:
                explicit_constraints=cloud_constraints_file(args.cloud_constraints,frozen)
                if reuse_base is not None and explicit_constraints!=frozen["cloudBinding"]["constraints"]:
                    raise ValueError("explicit cloud constraints cannot override a reused frozen Run")
                frozen["cloudBinding"]["constraints"]=explicit_constraints
                dump(output/"cloud-constraints-receipt.json",{"constraintsSha256":archive_hash(explicit_constraints),
                    "vehicleIds":deepcopy(frozen["testedVehicleIds"]),"source":"explicit-external-json",
                    "geometryGenerated":False,"productionAccepted":False})
            dump(output/"frozen.json",frozen)
            gate=MutationGate(lambda:{"worldId":str(world.id)})
            runtime=ExamRuntime(world,carla,gate,ExamAlgorithmClient(algorithm,Path(shadow_token).read_text(encoding="ascii").strip() if shadow_token else None),ExamArchiveClient(archive),read_world=lambda:world,native_version=version,apply_batch=client.apply_batch_sync,cloud_client=cloud_client)
            if (args.scenario=="overtaking" or any(event.get("action",{}).get("type")=="change-lane" for event in doc.get("script",{}).get("events",[]))) and not is_cloud:
                if args.carla_root is None:raise ValueError("overtaking NPC needs explicit --carla-root with installed official PythonAPI PID source")
                runtime.traffic_controller_factory=authoring_pid_factory(args.carla_root)
            runtime.start(frozen);result.update(stage="native-running",runId=run_id)
            deadline=time.monotonic()+240
            shadow_control_thread=None;shadow_result={}
            if shadow_candidate is not None:
                import threading
                def shadow_handoff():
                    try:
                        while True:
                            active=runtime.status()
                            if active["status"] not in {"preparing","running"}:raise RuntimeError("native Run ended before shadow preparation")
                            if active["status"]=="running" and active.get("frames",0)>=args.shadow_after:break
                            runtime.wait(.01)
                        prepared=runtime.prepare_shadow(run_id,{"algorithmId":shadow_candidate["id"],
                            "configurationHash":shadow_candidate["configurationHash"],"vehicleId":"ego",
                            "stableFrames":args.shadow_stable,"maxControlDelta":{"throttle":.1,"brake":.1,"steer":.1}})
                        shadow_result["preparation"]=prepared
                        shadow_result["activation"]=runtime.activate_shadow(run_id,{"shadowId":prepared["shadowId"]})
                    except Exception as exc:
                        shadow_result["error"]=type(exc).__name__+": "+str(exc)
                shadow_control_thread=threading.Thread(target=shadow_handoff,daemon=True,name="explicit-native-shadow-request")
                shadow_control_thread.start()
            while time.monotonic()<deadline:
                status=runtime.wait(1.)
                if status["status"] not in {"preparing","running"}:break
            else:runtime.stop(run_id);status=runtime.wait(30.)
            result.update(stage="native-result",result=status)
            if shadow_control_thread:
                shadow_control_thread.join(30.)
                if shadow_control_thread.is_alive():shadow_result["error"]="shadow request outcome unconfirmed"
                dump(output/"shadow-request.json",shadow_result)
            sealed=reader.json("GET",f"/internal/v1/exam/runs/{run_id}/archive",timeout=20,max_bytes=64*1024*1024)
            dump(output/"archive.json",sealed)
            if shadow_candidate is not None:
                switches=[event for event in sealed.get("events",[]) if event.get("event")=="controller-switch"]
                result["shadowSwitchCount"]=len(switches)
                result["shadowSwitchConfirmed"]=len(switches)==1 and "error" not in shadow_result
            # Copy blobs only; private service credentials are never evidence.
            for path in (private/"archive/exam"/run_id/"blobs").glob("*.bin"):
                destination=output/"blobs"/path.name;destination.parent.mkdir(exist_ok=True);destination.write_bytes(path.read_bytes())
            result["evidenceFrames"]=len(sealed["timeline"])
    except Exception as exc:
        result.update(stage="failed",error=type(exc).__name__+": "+str(exc))
    finally:
        result["wallTimeSec"]=time.monotonic()-started
        dump(output/"result.json",result)
        print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    return 0 if result.get("result",{}).get("status")=="completed" else 1


if __name__=="__main__":raise SystemExit(main())
