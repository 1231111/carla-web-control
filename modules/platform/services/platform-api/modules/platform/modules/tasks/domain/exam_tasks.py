"""Task-owned immutable AI-exam snapshots; independent ports own algorithms/archive."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import threading
import uuid

from cluster_runtime.exam_contracts import CLOUD_POLICY_VERSIONS, canonical_hash, contract_for, identifier
from cluster_runtime.input_catalog import validate_selected_inputs
from modules.platform.modules.scenarios.contracts.official_scene_contract import OFFICIAL_PLAN_SCHEMAS, FOUR_PLAN_SCHEMAS


def _bytes(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf8")


def validate_exam_seed(value):
    if type(value) is not int or not 0 <= value <= 0xffffffff:
        raise ValueError("随机种子须为0到4294967295的整数")
    return value


def validate_event_grace_frames(value):
    if type(value) is not int or not 1 <= value <= 60:
        raise ValueError("事件交付宽限须为1到60的整数帧")
    return value


class ExamTasks:
    def __init__(self, directory):
        self.root = Path(directory)
        self.lock = threading.RLock()

    def _publish(self, kind, identity, value):
        identifier(identity)
        path = self.root / kind / (identity+".json")
        path.parent.mkdir(parents=True,exist_ok=True)
        raw = _bytes(value)
        pending = path.with_suffix("."+uuid.uuid4().hex+".pending")
        try:
            with pending.open("xb") as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            try: os.link(pending,path)
            except FileExistsError:
                if path.read_bytes()!=raw: raise FileExistsError("immutable exam record differs")
        finally: pending.unlink(missing_ok=True)
        return deepcopy(value)

    def get(self, identity, actor, kind="tasks"):
        identifier(identity)
        value = json.loads((self.root/kind/(identity+".json")).read_bytes())
        if actor["role"] != "admin" and value["ownerId"] != actor["id"]: raise PermissionError("考试记录属于其他用户")
        return value

    def list(self, actor):
        return [value for path in sorted((self.root/"tasks").glob("*.json"))
                if (value:=json.loads(path.read_bytes()))["ownerId"]==actor["id"] or actor["role"]=="admin"]

    def freeze(self, body, actor, scene, closure, configurations, native_source):
        required={"scenarioId","scenarioVersionId","algorithmIds","mode","frameCount","sensorConfig","evaluation","seed"}
        optional={"route","targetSpeedMps","cloudConstraints","supportAlgorithmIds","vehicleRoutes","observationFault","eventGraceFrames"}
        validate_exam_seed(body.get("seed"))
        grace_frames = validate_event_grace_frames(body.get("eventGraceFrames", 2))
        if set(body)-required-optional or not required <= body.keys(): raise ValueError("考试任务字段不完整或含未知字段")
        if not closure: raise ValueError("请选择已发布的制作场景版本，不能用页面草稿启动考试")
        if type(body["frameCount"]) is not int or not 1<=body["frameCount"]<=12000: raise ValueError("考试帧数须为1到12000")
        if type(body["evaluation"]) is not dict or not body["evaluation"]: raise ValueError("请冻结有量化阈值的评价标准")
        if type(body["algorithmIds"]) is not list or len(set(body["algorithmIds"]))!=len(body["algorithmIds"]): raise ValueError("被测对象须唯一")
        mode=body["mode"]
        if "vehicleRoutes" in body and mode != "cloud-four": raise ValueError("分车导航路线仅适用于四车云控任务")
        kinds=[c["type"] for c in configurations]
        supports=body.get("supportAlgorithmIds",[])
        if type(supports) is not list or len(set(supports))!=len(supports) or set(supports)&set(body["algorithmIds"]):raise ValueError("输入上游与被测对象须使用唯一版本")
        if supports and mode!="single":raise ValueError("上游仅提供数据的绑定用于单类考试")
        tested_kinds=[c["type"] for c in configurations if c["id"] in body["algorithmIds"]]
        from modules.platform.modules.evaluation.api.exam import validate_exam_criteria
        validate_exam_criteria(body["evaluation"],tested_kinds)
        if mode=="single" and len(tested_kinds)!=1 or mode=="full-stack" and kinds!=["perception","localization","planning","control"]:
            raise ValueError("组合顺序须为感知、定位、规划、控制")
        if mode=="end-to-end" and kinds not in (["end_to_end"],["end_to_end","control"]): raise ValueError("端到端对象和控制器组合不符")
        if mode=="cloud-four" and kinds!=["cloud_control","control"]:raise ValueError("云控考试须依序选择云控对象和车端控制器")
        if mode not in {"single","full-stack","end-to-end","cloud-four"}: raise ValueError("考试模式无效")
        if [c["id"] for c in configurations]!=supports+body["algorithmIds"]: raise ValueError("算法配置查询身份不符")
        objects=[]
        for config in configurations:
            if config.get("state") not in {"ready","released","bound","running"} or config.get("check",{}).get("status")!="ready": raise ValueError("所有对象须通过当前版本体检")
            contract_for(config["type"])
            inputs=validate_selected_inputs(config["type"],config["selectedInputs"])
            if any(row["frequencyHz"]!=20 for row in inputs): raise ValueError("当前CARLA精确帧考试按20 Hz交付，请先以20 Hz体检并冻结对象")
            objects.append({"id":config["id"],"type":config["type"],"version":config["implementationVersion"],
                            "configurationHash":config["configurationHash"],"selectedInputs":inputs,
                            "deadlineMs":config["deadlineMs"],"outputMode":config.get("outputMode")})
            if "policyVersion" in config:
                if config["type"] != "cloud_control" or config["policyVersion"] not in CLOUD_POLICY_VERSIONS:
                    raise ValueError("云控政策须使用明确支持的版本标识")
                if config.get("configuration", {}).get("policyVersion") != config["policyVersion"]:
                    raise ValueError("云控政策与已体检对象配置不符")
                objects[-1]["policyVersion"] = config["policyVersion"]
            if config.get("hardwareBinding") is not None:
                binding=config["hardwareBinding"]
                if config.get("configuration",{}).get("transport",{}).get("kind")!="hil":raise ValueError("硬件绑定只允许已体检HIL对象")
                if type(binding) is not dict or set(binding)!={"deviceId","deviceConfigurationHash","mappingVersion","mappingSha256"}:raise ValueError("硬件绑定字段不完整")
                identifier(binding["deviceId"]);identifier(binding["mappingVersion"])
                import re
                if any(type(binding[k]) is not str or not re.fullmatch('[a-f0-9]{64}',binding[k])for k in ('deviceConfigurationHash','mappingSha256')):raise ValueError("硬件绑定摘要无效")
                objects[-1]["hardwareBinding"]=deepcopy(binding)
        doc=closure["document"]
        if closure.get("scenarioVersionId") is not None and closure["scenarioVersionId"]!=scene["versionId"]:raise ValueError("场景发布版本与运行闭包不符")
        if doc.get("durationS") is not None and body["frameCount"]*.05>doc["durationS"]+1e-6:raise ValueError("考试帧数超过已发布剧本时长")
        native_map=native_source.get("map",{})
        map_sha=closure["nativeSource"]["opendriveSha256"] if closure.get("schemaVersion") in OFFICIAL_PLAN_SCHEMAS else closure["road"]["fileSha256"]
        if not native_source.get("worldConnected") or native_map.get("opendriveSha256")!=map_sha:
            raise ValueError("当前CARLA道路与发布原件不符，请先加载并核验同一地图")
        published_route=next((a["route"] for a in doc["actors"] if a["role"]=="ego"),[])
        if published_route and body.get("route") not in (None,[],published_route):raise ValueError("任务导航路线不能覆盖已发布主车路线")
        route=body.get("route") or published_route
        if not route: raise ValueError("请为被测主车冻结导航路线")
        for p in route:
            if set(p)!={"x","y","z"} or any(type(v) not in (int,float) or not math.isfinite(v) for v in p.values()): raise ValueError("路线点必须是有限ENU米坐标")
        if type(body["sensorConfig"]) is not dict:raise ValueError("传感器配置必须是对象")
        for key,cfg in body["sensorConfig"].items():
            if key not in {"camera_image","lidar_points","radar_detections","gnss","imu"} or type(cfg) is not dict or set(cfg)!={"attributes","mount"}:raise ValueError("传感器种类或配置字段不符")
            if type(cfg["attributes"]) is not dict or len(cfg["attributes"])>64 or any(type(v) not in (str,int,float,bool) or type(v) in (float,int) and not math.isfinite(v) for v in cfg["attributes"].values()):raise ValueError("原生传感器属性须为有限标量")
            mount=cfg["mount"]
            if type(mount) is not dict or not {"x","y","z"}<=mount.keys() or set(mount)-{"x","y","z","yawRad","pitchRad","rollRad"} or any(type(v) not in (float,int) or not math.isfinite(v) for v in mount.values()):raise ValueError("传感器安装位姿须为有限米与弧度")
            if any(abs(mount[k])>20 for k in ("x","y","z")) or any(abs(mount[k])>math.pi for k in ("yawRad","pitchRad","rollRad") if k in mount):raise ValueError("传感器安装位置或角度超范围")
            if "sensor_tick" in cfg["attributes"] and float(cfg["attributes"]["sensor_tick"])!=.05:raise ValueError("当前原生传感器精确帧频率为20 Hz")
        actors=[{"id":a["id"],"role":a["role"],"kind":a["kind"],"blueprint":a["blueprintId"],
                 "poseENU":{**{k:a["pose"][k] for k in ("x","y","z")},"yawRad":math.radians(a["pose"]["yawDeg"])}} for a in doc["actors"]]
        task_id=str(uuid.uuid4()); run_id=str(uuid.uuid4())
        # The safety roster and deterministic inputs are authored from the
        # immutable published document. The client cannot provide or infer them.
        doc_actors = [row for row in doc.get("actors", []) if isinstance(row, dict) and isinstance(row.get("id"), str)]
        actor_by_id = {row["id"]: row for row in doc_actors}
        tested_ids = list(closure.get("testedVehicleIds", [])) if mode == "cloud-four" else [
            row["id"] for row in doc_actors if row.get("role") == "ego"]
        if not tested_ids or any(actor_by_id.get(identity, {}).get("kind") != "vehicle" for identity in tested_ids):
            raise ValueError("安全观测必须绑定已发布车辆主车/四车身份")
        collider_kinds = {"vehicle", "pedestrian", "cyclist", "obstacle"}
        events = [row for row in (doc.get("script") or {}).get("events", [])
                  if isinstance(row, dict) and isinstance(row.get("id"), str)]
        expected_sources, roster = [], []
        for participant in doc_actors:
            identity, kind = participant["id"], participant.get("kind")
            collision_id = f"collision:{identity}" if kind in collider_kinds else None
            light_id = f"traffic-light:{identity}" if kind == "traffic-light" else None
            trigger_ids = [f"script-trigger:{event['id']}" for event in events if event.get("actorId") == identity]
            if collision_id:
                expected_sources.append({"sourceId": collision_id, "kind": "collision", "participantId": identity,
                    "sourceClass": "carla-event-only"})
            if light_id:
                expected_sources.append({"sourceId": light_id, "kind": "traffic-light", "participantId": identity,
                    "sourceClass": "native-traffic-light-state"})
            expected_sources.extend({"sourceId": event_id, "kind": "script-trigger", "participantId": identity,
                "eventId": event_id.removeprefix("script-trigger:"), "sourceClass": "native-script-trigger"}
                for event_id in trigger_ids)
            roster.append({"participantId": identity, "role": participant.get("role"), "kind": kind,
                "collisionSourceId": collision_id, "trafficLightSourceId": light_id,
                "scriptTriggerIds": trigger_ids})
        colliders = [row for row in doc_actors if row.get("kind") in collider_kinds]
        observation_fault = body.get("observationFault")
        if "observationFault" in body:
            if (type(observation_fault) is not dict or not {"kind", "participantId"} <= observation_fault.keys()
                    or type(observation_fault.get("kind")) is not str or observation_fault["kind"] not in {"late", "drop", "duplicate"}
                    or type(observation_fault.get("participantId")) is not str
                    or observation_fault["participantId"] not in {row["id"] for row in colliders}):
                raise ValueError("观测故障须明确迟到/丢失/重复及已发布碰撞参与者编号")
            fault_kind = observation_fault["kind"]
            allowed = {"kind", "participantId", "participantIds", "occurrence"} | ({"delayFrames"} if fault_kind == "late" else {"conflicting"} if fault_kind == "duplicate" else set())
            if set(observation_fault) - allowed:
                raise ValueError("观测故障包含与故障类型不符的字段")
            if "participantIds" in observation_fault:
                participants = observation_fault["participantIds"]
                if (type(participants) is not list or not participants
                        or any(type(item) is not str or item not in {row["id"] for row in colliders} for item in participants)
                        or len(set(participants)) != len(participants) or participants[0] != observation_fault["participantId"]):
                    raise ValueError("观测故障参与者列表须唯一、均为已发布碰撞参与者，且首项等于participantId")
            if "occurrence" in observation_fault and (type(observation_fault["occurrence"]) is not str
                    or observation_fault["occurrence"] not in {"first", "all"}):
                raise ValueError("观测故障作用次数须为first或all")
            observation_fault = deepcopy(observation_fault)
            if fault_kind == "late":
                delay = observation_fault.setdefault("delayFrames", 1)
                if type(delay) is not int or not 1 <= delay <= 60:
                    raise ValueError("迟到故障延迟须为1到60的整数帧")
            elif fault_kind == "duplicate":
                if type(observation_fault.setdefault("conflicting", False)) is not bool:
                    raise ValueError("重复故障冲突标记须为布尔值")
        expected_pairs = [{"sourceId": f"geometry:{tested}:{other['id']}", "egoActorId": tested,
            "participantActorId": other["id"]} for tested in tested_ids for other in colliders if other["id"] != tested]
        safety_plan = {"contractVersion": "aw-hil.safety-plan/2", "roster": roster,
            "expectedSources": expected_sources,
            "eventDelivery": {"contractVersion": "aw-hil.safety-event-delivery/1", "graceFrames": grace_frames,
                "beyondGrace": "fail-and-insufficient", "identicalDuplicates": "deduplicate",
                "conflictingDuplicates": "insufficient", "droppedEvents": "insufficient"},
            "geometry": {"source": "actor.bounding_box+snapshot.find", "metric": "oriented-bounding-box-overlap",
                "inflationFactor": 1.0, "overlapToleranceM": 1e-7, "expectedPairs": expected_pairs}}
        determinism = {"contractVersion": "aw-hil.determinism/2", "seed": body["seed"],
            "seedSource": "task-author", "python": {"method": "random.seed", "seed": body["seed"]},
            "numpy": {"method": "numpy.random.seed", "seed": body["seed"]},
            "trafficManager": {"status": "not-applicable", "reason": "formal-exam-does-not-use-traffic-manager"}}
        plan={"contractVersion":"aw-hil.exam-run/2","runId":run_id,"taskId":task_id,"mode":mode,
              "frameCount":body["frameCount"],"objects":objects,"sensorConfig":deepcopy(body["sensorConfig"]),
              "evaluationSensors":{"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1",
                "source":"carla-native-event","blueprintId":"sensor.other.collision",
                "binding":"per-tested-vehicle","algorithmInput":False}},
              "evaluation":deepcopy(body["evaluation"]),"safetyObservation":safety_plan,
              "determinism":determinism,"scenario":{"versionId":scene["versionId"],"map":native_map["name"],
                "mapSha256":map_sha,"actors":actors,"route":route,"authoringPlan":closure}}
        if observation_fault is not None:
            plan["observationFault"] = deepcopy(observation_fault)
        if supports:plan["testedAlgorithmIds"]=deepcopy(body["algorithmIds"])
        if "script" in doc: plan["scenario"]["script"]=deepcopy(doc["script"])
        if mode=="cloud-four":
            if closure.get("schemaVersion") not in FOUR_PLAN_SCHEMAS:raise ValueError("请选择冻结四辆被测车的官方场景版本")
            if "cloudConstraints" not in body:raise ValueError("云控考试须冻结车速、车道、优先次序与冲突区约束")
            ids=deepcopy(closure["testedVehicleIds"]); cloud=objects[0]
            if "vehicleRoutes" in body:
                from modules.platform.modules.scenarios.contracts.official_scene_contract import validate_four_vehicle_routes
                vehicle_routes = validate_four_vehicle_routes(body["vehicleRoutes"], ids)
                for row in vehicle_routes["routes"]:
                    published = next(a["route"] for a in doc["actors"] if a["id"] == row["vehicleId"])
                    if published and published != row["waypoints"]:
                        raise ValueError("任务分车导航路线不能覆盖已发布车辆路线：" + row["vehicleId"])
                plan["scenario"]["vehicleRoutes"] = vehicle_routes
            constraints=deepcopy(body["cloudConstraints"])
            if (type(constraints) is not dict or set(constraints)!={"maxSpeedMps","allowedLanes","priorityOrder","conflictZones"}
                    or set(constraints["priorityOrder"])!=set(ids) or len(constraints["priorityOrder"])!=4):raise ValueError("四车约束字段或通行次序不符")
            if type(constraints["maxSpeedMps"]) not in (float,int) or not math.isfinite(constraints["maxSpeedMps"]) or not 0<=constraints["maxSpeedMps"]<=60:raise ValueError("云控最大速度超范围")
            if type(constraints["allowedLanes"]) is not list or len(constraints["allowedLanes"])>128 or len(set(constraints["allowedLanes"]))!=len(constraints["allowedLanes"]):raise ValueError("云控车道须为唯一的版本化车道标识")
            for lane in constraints["allowedLanes"]:identifier(lane)
            if type(constraints["conflictZones"]) is not list or len(constraints["conflictZones"])>64:raise ValueError("冲突区域数量超限")
            zone_ids=set()
            for zone in constraints["conflictZones"]:
                if type(zone) is not dict or set(zone)!={"id","polygon"} or type(zone["polygon"]) is not list or not 3<=len(zone["polygon"])<=64:raise ValueError("冲突区域须有名称及至少三个世界坐标点")
                identifier(zone["id"])
                if zone["id"] in zone_ids:raise ValueError("冲突区域编号不能重复")
                zone_ids.add(zone["id"])
                for point in zone["polygon"]:
                    if type(point) is not dict or set(point)!={"x","y","z"} or any(type(v) not in (float,int) or not math.isfinite(v) for v in point.values()):raise ValueError("冲突区点必须是有限ENU坐标")
                points=zone["polygon"]
                if abs(sum(p["x"]*points[(i+1)%len(points)]["y"]-points[(i+1)%len(points)]["x"]*p["y"] for i,p in enumerate(points)))<1e-6:raise ValueError("冲突区域面积不能为零")
            if "vehicleRoutes" in body:
                validate_four_vehicle_routes(body["vehicleRoutes"], ids, constraints["conflictZones"])
            plan["testedVehicleIds"]=ids
            plan["cloudBinding"]={"contractVersion":"aw-hil.cloud-exam-run/1","runId":run_id,"vehicleIds":ids,
                "implementationVersion":cloud["version"],"configurationHash":cloud["configurationHash"],"selectedInputs":cloud["selectedInputs"],
                "deadlineMs":cloud["deadlineMs"],"runner":"external","constraints":constraints}
            if "policyVersion" in cloud:
                if cloud["policyVersion"] == "aw-hil.shared-conflict-reservation/1" and len(constraints["conflictZones"]) != 1:
                    raise ValueError("共享预约政策须冻结一个共享冲突区域")
                plan["cloudBinding"]["policyVersion"] = cloud["policyVersion"]
        if "targetSpeedMps" in body:
            speed=body["targetSpeedMps"]
            if type(speed) not in (float,int) or not math.isfinite(speed) or not 0<=speed<=60: raise ValueError("目标速度超范围")
            plan["scenario"]["targetSpeedMps"]=speed
        available={k:20. for k in {"ego_state","route_waypoints","map_lanes","constraints","steering_angle"}}
        for sensor_id in body["sensorConfig"]:
            if sensor_id in {"camera_image","lidar_points","radar_detections","gnss","imu"}: available[sensor_id]=20.
        if "targetSpeedMps" in body: available["target_speed"]=20.
        if closure.get("schemaVersion") in OFFICIAL_PLAN_SCHEMAS:
            bound_lights={a['id']for a in doc['actors']if a.get('kind')=='traffic-light'and type(a.get('nativeBinding'))is dict}
            if any(line.get('signalActorId')in bound_lights for line in doc.get('script',{}).get('stopLines',[])):
                available['traffic_light_observation']=20.
        if mode=="cloud-four":available.update(cloud_bsm=20.,target_speed=20.)
        for kind,key in (("perception","perception_objects"),("localization","localization_pose"),("planning","planning_trajectory")):
            if kind in kinds: available[key]=20.
        for obj in objects: validate_selected_inputs(obj["type"],obj["selectedInputs"],available)
        record={"id":task_id,"runId":run_id,"ownerId":actor["id"],"scenarioId":body["scenarioId"],
                "scenarioVersionId":body["scenarioVersionId"],"frozen":plan,"configurationHash":hashlib.sha256(_bytes(plan)).hexdigest(),
                "scene":deepcopy(scene),"productionAccepted":False}
        with self.lock:
            self._publish("runs",run_id,{"id":run_id,"taskId":task_id,"ownerId":actor["id"]})
            return self._publish("tasks",task_id,record)

    def save_evaluation(self, run_id, actor, evaluation):
        run=self.get(run_id,actor,"runs")
        digest=hashlib.sha256(_bytes(evaluation)).hexdigest()
        record={"id":digest,"runId":run_id,"ownerId":run['ownerId'],"sha256":digest,"evaluation":evaluation}
        with self.lock:
            self._publish("evaluation-revisions/"+run_id,digest,record)
            original=self.root/'evaluations'/(run_id+'.json')
            if not original.exists():self._publish("evaluations",run_id,{"id":run_id,"ownerId":run['ownerId'],"evaluation":evaluation})
        return {"runId":run_id,"revisionId":digest,"sha256":digest,"source":"immutable-evaluation-revision"}


def verify_archive(value):
    if value.get("contractVersion")!="aw-hil.exam-archive/1" or value.get("productionAccepted") is not False: raise ValueError("归档合同无效")
    sha=lambda x:hashlib.sha256(_bytes(x)).hexdigest()
    if value.get("frozenSha256")!=sha(value["frozen"]): raise ValueError("冻结快照摘要不符")
    if value.get("frames")!=[{"frameId":r["frameId"],"sha256":sha(r)} for r in value["timeline"]]: raise ValueError("归档帧摘要不符")
    if value["frozen"]["runId"]!=value["runId"]: raise ValueError("归档Run身份不符")
    return value
