# Published aw-hil.scene-document/1 contract. DO NOT EDIT; use tools/publish-contract.py.
"""Additive, mechanically published authoring execution wire contract.

This pure validator establishes internal closure consistency only. The sole
platform store authenticates versions and reviews; the runtime independently
reads the generated native state. No client boolean is evidence of either.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import re

from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import ActorAsset, SceneDocument
from modules.platform.modules.resource_library.api.ports import actor_asset_frames as _port_resource_library_actor_asset_frames
validate_frame = _port_resource_library_actor_asset_frames.validate_frame

ENGINE_PLAN_SCHEMA = "aw-hil.authoring-plan/1"
MAX_PLAN_BYTES = 4 * 1024 * 1024
AUTHORING_TOLERANCES = {"positionM": .02, "yawDeg": .1, "initialSpeedMps": .05, "weather": 1e-4}
AUTHORING_PREPARATION_LIMITS = {"initializeSeconds": 90, "stopSeconds": 30,
                               "leaseSeconds": 120, "responseWaitSeconds": 1.5}
AUTHORING_SUPPORT = {"version": 1, "modes": ["single-ai"],
    "actorKinds": ["vehicle", "pedestrian", "traffic-light", "obstacle"],
    "actions": ["set-speed", "stop"], "triggers": ["time", "speed", "distance"],
    "roadSources": ["opendrive"], "coordinateSystem": "ENU", "uniformRoadMu": True,
    "sensorConfiguration": False, "dynamicSignals": False}
SEGMENTED_AUTHORING_SUPPORT = {**deepcopy(AUTHORING_SUPPORT), "version": 2, "segmentedRoadMu": True,
    "roadMuMethod": "wheel-center-lane-projected-equivalent-tire-friction"}
SHA = re.compile(r"^[0-9a-f]{64}$")
PLAN_FIELDS = {"schemaVersion", "scenarioId", "scenarioVersionId", "sceneSnapshotHash", "documentSha256",
               "document", "road", "assets", "dynamics", "actorBindings", "support", "productionAccepted"}


def canonical_plan(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")


def plan_hash(value):
    return sha256(canonical_plan(value)).hexdigest()


def _doc_hash(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def _need(condition, path, reason):
    if not condition:
        raise ValueError(path + "：" + reason)


def _sha(value, path):
    _need(type(value) is str and SHA.fullmatch(value), path, "须为小写SHA256")
    return value


def _native_environment(environment):
    native = environment.nativeWeather
    _need(native is not None, "environment.nativeWeather", "原生天气未配置，不能用OSC目录冒充下发")
    _need(environment.weather in ("clear", "cloudy", "rain", "fog", "night"),
          "environment.weather", "雪/沙尘未验证，黎明/黄昏没有已定义的原生分类阈值")
    _need(environment.snow in (None, 0) and environment.roadState in (None, "dry", "wet"),
          "environment", "雪冰积水等原生语义未接入")
    for key in ("timeOfDay", "lighting"):
        _need(getattr(environment, key) is None, "environment." + key, "未实现的独立光照语义不能静默忽略")
    parameters = native.parameters
    _need(parameters.get("dust_storm", 0) == 0, "environment.nativeWeather.parameters.dust_storm",
          "非零沙尘的原生执行尚未验证")
    for key, native_key in (("rain", "precipitation"), ("fog", "fog_density")):
        fraction = getattr(environment, key)
        if fraction is not None:
            expected, actual = fraction * 100, parameters[native_key]
            # Permit binary decimal multiplication error only. Zero never means positive weather.
            _need(actual == expected or expected != 0 and abs(actual - expected) <= 4 * math.ulp(expected),
                  "environment." + key, "须与nativeWeather.parameters." + native_key + "一致（归一化值×100）")
    rain, fog, clouds = (parameters[key] for key in ("precipitation", "fog_density", "cloudiness"))
    # These predicates establish a conservative supported subset, not meteorological thresholds.
    supported = {"clear": rain == fog == clouds == 0,
                 "cloudy": clouds > 0 and rain == fog == 0,
                 "rain": rain > 0, "fog": fog > 0,
                 "night": parameters["sun_altitude_angle"] < 0}
    _need(supported[environment.weather], "environment.weather", "天气名称与显式原生天气参数矛盾")
    if environment.roadState is not None:
        wetness = parameters["wetness"]
        _need(wetness == 0 if environment.roadState == "dry" else wetness > 0,
              "environment.roadState", "干/湿路面须与nativeWeather.parameters.wetness一致")
    # clockTime and openScenario are retained for export only. No date/lux-to-CARLA mapping exists.
    return native


def _explicit_friction(config, road_mu, path):
    params = config["nativePhysics"].get("params")
    _need(type(params) is dict, path + ".params", "原生动力学参数无效")
    wheels = params.get("wheels", [])
    _need(type(wheels) is list, path + ".params.wheels", "逐轮参数须为列表")
    for index, wheel in enumerate(wheels):
        field = path + f".params.wheels[{index}]"
        _need(type(wheel) is dict, field, "逐轮参数须为对象")
        if "frictionMultiplier" not in wheel:
            continue  # Omitted factors require actual native readback; never guess a baseline.
        factor = wheel["frictionMultiplier"]
        _need(type(factor) in (int, float) and math.isfinite(factor) and 0 <= factor <= 10,
              field + ".frictionMultiplier", "显式轮胎摩擦倍率须在原生0–10范围内")
        _need(0 <= factor * road_mu / .8 <= 10, field + ".frictionMultiplier",
              "按路面μ/0.8等效换算后超出原生0–10范围，不能截断或冒充接触材料")


def _material_index(value, road):
    path = "roadMaterialIndex"
    _need(type(value) is dict and set(value) == {"schemaVersion", "sourceSha256", "roads"}
          and value["schemaVersion"] == "aw-hil.road-material-index/1"
          and value["sourceSha256"] == road["fileSha256"], path, "派生索引未绑定同一权威原件")
    rows = value["roads"]
    _need(type(rows) is list and 0 < len(rows) <= 512, path, "道路索引数量无效")
    ids = []
    lengths = {}
    for index, row in enumerate(rows):
        field = path + f".roads[{index}]"
        _need(type(row) is dict and set(row) == {"roadId", "lengthM", "sectionId", "laneIds", "intervals"}, field, "道路索引字段无效")
        rid, length = row["roadId"], row["lengthM"]
        _need(type(rid) is str and re.fullmatch(r"[0-9]{1,10}", rid) and rid not in ids
              and str(int(rid)) == rid and int(rid) <= 2147483647
              and type(length) in (int, float) and math.isfinite(length) and 0 < length <= 100_000
              and type(row["sectionId"]) is int and row["sectionId"] == 0, field, "道路编号/长度/唯一车道段无效")
        lanes = row["laneIds"]
        _need(type(lanes) is list and len(lanes) <= 64 and all(type(lane) is int and 0 < abs(lane) <= 2147483647 for lane in lanes)
              and lanes == sorted(set(lanes)), field + ".laneIds", "可行驶车道编号无效或重复")
        ids.append(rid); lengths[rid] = length
        boundaries = {0., length}
        for segment in road["segments"]:
            if segment["roadId"] == rid:
                _need(0 <= segment["startM"] < segment["endM"] <= length and lanes,
                      field, "分段超出实际可行驶道路")
                boundaries.update((segment["startM"], segment["endM"]))
        stations = sorted(boundaries); expected = []
        for start, end in zip(stations, stations[1:]):
            found = [(i, item) for i, item in enumerate(road["segments"])
                     if item["roadId"] == rid and item["startM"] <= start < item["endM"]]
            _need(len(found) <= 1, field, "材料分段重叠")
            segment_index, mu = (found[0][0], found[0][1]["roadMu"]) if found else (None, road["roadMu"])
            expected.append({"startM": start, "endM": end, "roadMu": mu, "segmentIndex": segment_index})
        intervals = row["intervals"]
        _need(type(intervals) is list and len(intervals) == len(expected), field + ".intervals", "区间数量不一致")
        for actual in intervals:
            _need(type(actual) is dict and set(actual) == {"startM", "endM", "roadMu", "segmentIndex"}
                  and all(type(actual[key]) in (int, float) and math.isfinite(actual[key]) for key in ("startM", "endM", "roadMu"))
                  and (actual["segmentIndex"] is None or type(actual["segmentIndex"]) is int), field + ".intervals", "索引区间不是有限数值或包含无效编号")
        _need(intervals == expected, field + ".intervals", "半开区间与冻结文档不一致")
    _need(ids == sorted(ids) and sum(lengths.values()) <= 100_000
          and all(segment["roadId"] in lengths for segment in road["segments"]), path, "索引排序/总长/引用不一致")


def validate_authoring_plan(value):
    _need(type(value) is dict and PLAN_FIELDS <= value.keys() and not value.keys() - PLAN_FIELDS - {"roadMaterialIndex"},
          "authoringPlan", "计划字段不完整或包含未知字段")
    try:
        raw = canonical_plan(value)
    except (ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise ValueError("authoringPlan：必须是有限规范JSON") from exc
    _need(0 < len(raw) <= MAX_PLAN_BYTES, "authoringPlan", "超过4MiB既有文档预算")
    _need(value["schemaVersion"] == ENGINE_PLAN_SCHEMA and value["productionAccepted"] is False,
          "authoringPlan.schemaVersion", "版本无效或宣称未经验证的生产验收")
    for key in ("scenarioId", "scenarioVersionId"):
        _need(type(value[key]) is str and re.fullmatch(r"[\w-](?:[\w.-]{0,126}[\w-])?", value[key]), key, "编号无效")
    _sha(value["sceneSnapshotHash"], "sceneSnapshotHash")
    _need(_sha(value["documentSha256"], "documentSha256") == _doc_hash(value["document"]),
          "documentSha256", "原文摘要不一致")
    try:
        doc = SceneDocument.model_validate(value["document"])
    except ValueError as exc:
        raise ValueError("document：制作文档未通过统一契约") from exc
    _need(doc.script is None, "document.script", "版本化剧本尚未完成原生事件/判定回读，正式运行阻断；禁止忽略剧本执行兼容投影")
    _need(_doc_hash(doc.model_dump(mode="json", exclude_none=True)) == value["documentSha256"],
          "document", "原文不是统一契约的完整规范版本")
    segmented = bool(doc.road.segments)
    _need(value["support"] == (SEGMENTED_AUTHORING_SUPPORT if segmented else AUTHORING_SUPPORT),
          "support", "运行支持域与已发布契约不一致")
    _need(doc.road.source == "opendrive", "road", "正式运行需要权威OpenDRIVE原件")
    road = value["road"]
    _need(type(road) is dict and set(road) == {"source", "sourceFileId", "fileSha256", "semanticSha256", "bytes", "roadMu", "segments"},
          "road", "道路原件引用字段无效")
    _need(road["source"] == "opendrive" and _sha(road["fileSha256"], "road.fileSha256") == road["sourceFileId"]
          and road["fileSha256"] == doc.road.fileSha256 and road["roadMu"] == doc.road.roadMu
          and road["segments"] == [segment.model_dump(mode="json") for segment in doc.road.segments]
          and type(road["bytes"]) is int and 0 < road["bytes"] <= 2 * 1024 * 1024,
          "road", "道路引用与文档/原件大小不一致")
    _sha(road["semanticSha256"], "road.semanticSha256")
    if segmented:
        _material_index(value.get("roadMaterialIndex"), road)
    else:
        _need("roadMaterialIndex" not in value, "roadMaterialIndex", "旧均匀μ计划不应增加派生索引或改变摘要")
    native = _native_environment(doc.environment)
    rows = value["assets"]
    _need(type(rows) is list and 0 < len(rows) <= len(doc.actors), "assets", "精确资产闭包缺失或重复")
    assets = {}
    for index, row in enumerate(rows):
        path = f"assets[{index}]"
        fields = {"assetId", "version", "assetSha256", "sourceSha256", "frameDeclaration", "config", "engineAssetBinding"}
        _need(type(row) is dict and fields <= row.keys() and not row.keys() - fields - {"productionBundle"}, path, "资产闭包字段不完整")
        try:
            config = ActorAsset.model_validate(row["config"]).model_dump(mode="json", exclude_none=True)
        except ValueError as exc:
            raise ValueError(path + ".config：统一资产契约无效") from exc
        identity = (row["assetId"], row["version"])
        _need(identity not in assets and identity == (config["assetId"], config["version"]), path, "资产版本重复或身份不一致")
        _need(row["assetSha256"] == _doc_hash(config) and row["sourceSha256"] == config["source"]["sha256"], path, "资产原文或来源摘要不一致")
        try:
            validate_frame(row["frameDeclaration"], row["sourceSha256"])
        except ValueError as exc:
            raise ValueError(path + ".frameDeclaration：" + str(exc)) from exc
        binding = row["engineAssetBinding"]
        _need(type(binding) is dict and set(binding) == {"sourceSha256", "blueprintId", "targetCarlaVersion", "reviewState", "evidenceSha256"},
              path + ".engineAssetBinding", "缺少服务端精确原生资产审核，不得用蓝图名替代上传模型")
        _need(binding["sourceSha256"] == row["sourceSha256"] and binding["blueprintId"] == config["blueprintId"]
              and binding["targetCarlaVersion"] == native.targetCarlaVersion and binding["reviewState"] == "approved",
              path + ".engineAssetBinding", "原生资产审核未绑定同源/蓝图/目标版本")
        _sha(binding["evidenceSha256"], path + ".engineAssetBinding.evidenceSha256")
        bundle = row.get("productionBundle")
        if bundle is not None:
            _need(type(bundle) is dict and bundle.get("previewSha256") == row["sourceSha256"], path + ".productionBundle", "制作包未绑定同一GLB")
            for key in ("sha256", "previewSha256", "fbxSha256", "manifestSha256", "profileSha256", "sourceSha256"):
                _sha(bundle.get(key), path + ".productionBundle." + key)
        assets[identity] = config
    dynamics = {}
    _need(type(value["dynamics"]) is list, "dynamics", "须为精确档案目录")
    for index, row in enumerate(value["dynamics"]):
        path = f"dynamics[{index}]"
        _need(type(row) is dict and set(row) == {"resourceId", "resourceVersion", "configSha256", "config"}, path, "档案字段无效")
        identity = (row["resourceId"], row["resourceVersion"])
        _need(type(identity[0]) is str and type(identity[1]) is int and identity[1] > 0 and identity not in dynamics, path, "档案身份重复或无效")
        _need(_sha(row["configSha256"], path + ".configSha256") == plan_hash(row["config"]), path, "档案配置摘要不一致")
        dynamics[identity] = row["config"]
    _need(type(value["actorBindings"]) is list and len(value["actorBindings"]) == len(doc.actors), "actorBindings", "对象绑定数量不一致")
    expected_bindings, used_assets, used_dynamics = [], set(), set()
    for actor in doc.actors:
        path = f"actors[{actor.id}]"
        _need(actor.kind in AUTHORING_SUPPORT["actorKinds"], path + ".kind", "对象类型未接入")
        identity = (actor.assetId, actor.assetVersion)
        _need(identity in assets, path, "缺少精确资产版本")
        asset = assets[identity]
        _need(actor.assetDigest is None or actor.assetDigest == asset["source"]["sha256"], path + ".assetDigest", "参与者原件摘要与冻结资产不一致")
        used_assets.add(identity)
        _need(asset["blueprintId"] == actor.blueprintId and asset["kind"] == actor.kind, path, "蓝图或种类不一致")
        reference = actor.dynamicsProfile.model_dump(mode="json") if actor.dynamicsProfile else None
        _need(reference == asset.get("dynamicsProfile"), path + ".dynamicsProfile", "资产与实例动力学引用不一致")
        binding = {"actorId": actor.id, "assetId": actor.assetId, "assetVersion": actor.assetVersion}
        if actor.kind == "vehicle":
            _need(reference is not None, path + ".dynamicsProfile", "正式车辆必须精确绑定动力学档案")
            key = (reference["resourceId"], reference["resourceVersion"])
            _need(key in dynamics and dynamics[key].get("nativePhysics", {}).get("blueprintId") == actor.blueprintId, path, "动力学蓝图或版本不一致")
            _need(dynamics[key].get("nativePhysics", {}).get("targetCarlaVersion") == native.targetCarlaVersion,
                  path, "动力学目标CARLA版本不一致")
            _need(dynamics[key].get("nativePhysics", {}).get("schemaVersion") == "aw-hil.native-dynamics/2",
                  path, "均匀μ等效需要native-dynamics/2完整逐轮回执，旧质量档案尚不支持")
            _explicit_friction(dynamics[key], road["roadMu"], path + ".dynamicsProfile.nativePhysics")
            for segment in road["segments"]:
                _explicit_friction(dynamics[key], segment["roadMu"], path + ".dynamicsProfile.nativePhysics")
            binding["dynamicsRef"] = reference
            used_dynamics.add(key)
        if actor.role == "ego":
            _need(not actor.route and not actor.behaviors, path, "主车由冻结的被测算法控制，不能再有第二场景控制器")
        for index, behavior in enumerate(actor.behaviors):
            _need(behavior.action in AUTHORING_SUPPORT["actions"] and behavior.targetId is None,
                  path + f".behaviors[{index}]", "此动作未实现确定原生语义")
        expected_bindings.append(binding)
    _need(set(assets) == used_assets and set(dynamics) == used_dynamics, "authoringPlan", "目录包含未引用或缺失的资产/档案")
    _need(value["actorBindings"] == expected_bindings, "actorBindings", "实例与目录绑定不一致")
    return deepcopy(value)
