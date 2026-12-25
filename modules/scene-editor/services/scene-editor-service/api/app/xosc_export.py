"""Authoritatively resolved SceneDocument -> executable OSC 1.0 subset.

No engine execution, authority resolution, model defaults, or persistent state.
The HTTP boundary must resolve the immutable platform closure before calling.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import math
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from pydantic import ValidationError

from .asset_frames import validate_frame
from .export_contract import (EXPORT_CONTRACT, ExportError, ExportInput, MAX_MANIFEST_BYTES,
                              MAX_XOSC_BYTES, canonical_bytes, digest_bytes, parse_input,
                              require_sha, safe_relative)
from .schemas import ActorAsset, SceneDocument
from .xosc_validation import schema_evidence, validate_xosc

GENERATOR_VERSION = "aw-hil.xosc-compiler/2"
COORDINATE_TRANSFORM = {
    "source": "ENU/metres/ccw-from-east/degrees",
    "target": "OpenSCENARIO-1.0/world/cartesian/metres/radians",
    "position": "identity-x-y-z", "heading": "yawDeg*pi/180",
    "modelCoordinates": "reviewed-native-basis-to-actor-forward-left-up",
    "collisionCenter": "dot(nativeCenter-origin,reviewed-forward-left-up)",
    "dimensions": "asset-length-width-height-in-actor-local-space",
    "carlaTransformApplied": False,
}


def _number(value, path, *, positive=False, nonnegative=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ExportError("invalid_asset_field", "字段必须是有限数字", path)
    if positive and value <= 0 or nonnegative and value < 0:
        raise ExportError("invalid_asset_field", "字段须为正数" if positive else "字段不能小于零", path)
    return format(float(value), ".17g")


def _name(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9_]", "_", value)
    if not result or not (result[0].isalpha() or result.startswith("_")):
        result = "a_" + result
    return result[:128]


def _property(parent, name, value):
    properties = parent.find("Properties")
    if properties is None:
        properties = ET.SubElement(parent, "Properties")
    ET.SubElement(properties, "Property", name=name, value=str(value))


def _asset_config(value, path):
    try:
        fields = {key: item for key, item in value.items() if key in ActorAsset.model_fields}
        return ActorAsset.model_validate(fields).model_dump(mode="json", exclude_none=True)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ExportError("invalid_asset", "精确资产版本未通过统一资产契约", path) from exc


def _mass(asset, path):
    for parameter in asset["physics"]:
        if parameter["key"] == "massKg" and parameter.get("value") is not None and parameter.get("source"):
            return _number(parameter["value"], path + ".physics.massKg", positive=True)
    raise ExportError("missing_asset_field", "标准模型缺少有来源的质量参数，不能猜测默认值", path + ".physics.massKg")


def _document(request: ExportInput):
    try:
        doc = SceneDocument.model_validate(request.document)
    except ValidationError as exc:
        item = exc.errors(include_input=False, include_url=False)[0]
        path = "document." + ".".join(map(str, item["loc"]))
        raise ExportError("invalid_document", "制作文档字段无效：" + item["type"], path) from exc
    if any(actor.kind == "road-marking" for actor in doc.actors):
        raise ExportError("road_marking_semantics_not_mapped", "路面标线尚无保真 XOSC 映射，禁止导出为障碍物或静默丢弃", "document.actors")
    if doc.script is not None:
        raise ExportError("script_semantics_not_mapped", "剧本事件、停止线和判定未映射本标准执行器，禁止静默丢弃", "document.script")
    ids = {actor.id for actor in doc.actors}
    if set(request.assets) != ids or set(request.asset_closures) != ids:
        raise ExportError("asset_closure_mismatch", "资产目录及闭包必须与文档 Actor 身份完全一致", "assetClosures")
    assets, closures = {}, {}
    for actor in doc.actors:
        path = f"actors[{actor.id}].asset"
        asset = _asset_config(request.assets[actor.id], path)
        if (asset["assetId"] != actor.assetId or asset["version"] != actor.assetVersion
                or asset["kind"] != actor.kind or asset["blueprintId"] != actor.blueprintId):
            raise ExportError("asset_identity_mismatch", "资产目录与场景引用身份不一致", path)
        closure = request.asset_closures[actor.id]
        if (type(closure) is not dict or set(closure) - {"assetSha256", "sourceSha256", "frameDeclaration", "productionBundle", "dynamics"}
                or not {"assetSha256", "sourceSha256", "frameDeclaration"} <= closure.keys()):
            raise ExportError("missing_asset_closure", "资产原件、坐标和版本闭包不完整", path)
        if require_sha(closure["assetSha256"], path + ".assetSha256") != digest_bytes(canonical_bytes(asset)):
            raise ExportError("asset_hash_mismatch", "资产目录内容摘要与服务端闭包不一致", path)
        if require_sha(closure["sourceSha256"], path + ".sourceSha256") != asset["source"]["sha256"]:
            raise ExportError("asset_source_mismatch", "资产原件摘要与版本不一致", path)
        try:
            frame = validate_frame(closure["frameDeclaration"], asset["source"]["sha256"])
        except ValueError as exc:
            raise ExportError("asset_frame_invalid", "资产坐标审核无效：" + str(exc), path + ".frameDeclaration") from exc
        bundle = closure.get("productionBundle")
        if bundle is not None:
            if type(bundle) is not dict:
                raise ExportError("invalid_production_bundle", "资产制作包闭包无效", path)
            for key in ("sha256", "previewSha256", "fbxSha256", "manifestSha256", "profileSha256", "sourceSha256"):
                require_sha(bundle.get(key), path + ".productionBundle." + key)
            if (bundle["previewSha256"] != asset["source"]["sha256"] or type(bundle.get("bytes")) is not int
                    or not 0 < bundle["bytes"] <= 256 * 1024 * 1024):
                raise ExportError("invalid_production_bundle", "资产制作包未绑定精确原件或长度无效", path)
        if frame["source"]["method"] == "blender-profile":
            if (bundle is None or frame["source"].get("evidenceSha256") != bundle["sha256"]
                    or frame["source"]["reference"] != "sha256:" + bundle["sha256"] + "#report.json"):
                raise ExportError("asset_frame_bundle_mismatch", "Blender 坐标证据未绑定当前完整制作包", path)
        reference = actor.dynamicsProfile.model_dump(mode="json") if actor.dynamicsProfile else None
        if asset.get("dynamicsProfile") != reference:
            raise ExportError("dynamics_reference_mismatch", "资产与场景动力学引用不一致", path)
        dynamics = closure.get("dynamics")
        if reference:
            if type(dynamics) is not dict or set(dynamics) != set(reference) | {"configSha256"} or any(dynamics.get(k) != v for k, v in reference.items()):
                raise ExportError("dynamics_closure_mismatch", "动力学精确版本闭包不完整", path)
            require_sha(dynamics["configSha256"], path + ".dynamics.configSha256")
        elif dynamics is not None:
            raise ExportError("dynamics_closure_mismatch", "未绑定动力学的资产不能附加其他档案", path)
        if actor.kind == "vehicle" and asset.get("openScenario") is None:
            raise ExportError("missing_asset_field", "车辆缺少有来源的 OpenSCENARIO 性能与前后轴目录", path + ".openScenario")
        if actor.kind == "vehicle":
            max_speed = asset["openScenario"]["performance"]["maxSpeedMps"]
            if actor.speedMps > max_speed:
                raise ExportError("speed_exceeds_asset_capability", "初始速度超过资产已登记最大速度，不能依赖外部工具静默限幅", f"actors[{actor.id}].speedMps")
            for index, behavior in enumerate(actor.behaviors):
                if behavior.speedMps is not None and behavior.speedMps > max_speed:
                    raise ExportError("speed_exceeds_asset_capability", "动作目标速度超过资产已登记最大速度，不能静默限幅", f"actors[{actor.id}].behaviors[{index}].speedMps")
        if actor.kind == "cyclist":
            raise ExportError("unsupported_actor_kind", "自行车尚无经审核的标准车辆目录，不能冒充行人导出", path)
        for index, behavior in enumerate(actor.behaviors):
            if behavior.action not in ("set-speed", "stop") or behavior.targetId is not None:
                raise ExportError("unsupported_behavior", f"动作 {behavior.action} 缺少确定执行映射，整单拒绝", f"actors[{actor.id}].behaviors[{index}]")
        assets[actor.id] = asset
        closures[actor.id] = {**deepcopy(closure), "frameDeclaration": frame}
    env = doc.environment.model_dump(mode="json", exclude_none=True)
    if not isinstance(env.get("openScenario"), dict):
        raise ExportError("missing_environment_catalog", "环境缺少有来源的标准日期、太阳照度和能见度目录", "environment.openScenario")
    # This is the compiler's conservative supported subset, not an additional
    # ASAM XSD restriction. Coarse weather labels cannot silently contradict
    # the source-backed exact catalog or disappear from exported semantics.
    weather_clouds = {"clear": {"free", "skyOff"}, "cloudy": {"cloudy", "overcast"},
                      "rain": {"rainy"}, "snow": {"overcast", "rainy"}}
    if env["weather"] not in weather_clouds:
        raise ExportError("unsupported_environment", "此天气标签尚无已实现的确定标准语义，不能静默丢弃", "environment.weather")
    if env["openScenario"]["cloudState"] not in weather_clouds[env["weather"]]:
        raise ExportError("environment_conflict", "天气标签与有来源的标准云况目录不一致，请核对后再导出", "environment.openScenario.cloudState")
    for key in ("timeOfDay", "lighting", "fog"):
        if key in env:
            raise ExportError("unsupported_environment_field", "环境字段尚无与精确标准目录一致的已实现映射，不能静默丢弃", "environment." + key)
    if env.get("roadState") not in (None, "dry"):
        raise ExportError("unsupported_environment_field", "道路表面状态尚无已实现标准执行映射，不能静默丢弃", "environment.roadState")
    # The road carries location-dependent material semantics. OSC's explicit
    # global scaling factor is independent; never flatten the declared road
    # intervals into it. Independently verify every retained driving-lane
    # material against the complete document before admitting either uniform
    # or segmented roads, including when recompiling an imported ZIP closure.
    from .road_material_binding import verify_road_material
    try:
        verify_road_material(request.road_bytes, doc.road.model_dump(mode="json", exclude_none=True))
    except (ValueError, TypeError, KeyError) as exc:
        raise ExportError("road_material_mismatch", "道路原件与完整材料分段不一致：" + str(exc), "road.segments") from exc
    return doc, assets, closures


def _asset_object(parent, actor, asset, closure):
    path = f"actors[{actor.id}].asset"
    if actor.kind == "vehicle":
        obj = ET.SubElement(parent, "Vehicle", name=actor.blueprintId, vehicleCategory="car")
    elif actor.kind == "pedestrian":
        obj = ET.SubElement(parent, "Pedestrian", name=actor.blueprintId,
                            model="asset://" + closure["sourceSha256"], pedestrianCategory="pedestrian", mass=_mass(asset, path))
    else:
        obj = ET.SubElement(parent, "MiscObject", name=actor.blueprintId,
                            miscObjectCategory="none" if actor.kind == "traffic-light" else "obstacle", mass=_mass(asset, path))
    box = ET.SubElement(obj, "BoundingBox")
    basis = closure["frameDeclaration"]["collision"]
    delta = [asset["collision"]["center"][axis] - origin for axis, origin in zip("xyz", basis["origin"])]
    center = [sum(a * b for a, b in zip(delta, basis[axis])) for axis in ("forward", "left", "up")]
    ET.SubElement(box, "Center", **{axis: _number(value, path + ".collision.center." + axis) for axis, value in zip("xyz", center)})
    dimensions = asset["dimensions"]
    ET.SubElement(box, "Dimensions", **{label: _number(dimensions[key], path + ".dimensions." + key, positive=True)
                                         for label, key in (("length", "lengthM"), ("width", "widthM"), ("height", "heightM"))})
    if actor.kind == "vehicle":
        catalog = asset["openScenario"]
        perf = catalog["performance"]
        ET.SubElement(obj, "Performance", **{label: _number(perf[key], path + ".openScenario.performance." + key, positive=True)
                                             for label, key in (("maxSpeed", "maxSpeedMps"), ("maxAcceleration", "maxAccelerationMps2"), ("maxDeceleration", "maxDecelerationMps2"))})
        axles = ET.SubElement(obj, "Axles")
        for key, tag in (("frontAxle", "FrontAxle"), ("rearAxle", "RearAxle")):
            ET.SubElement(axles, tag, **{field: _number(value, path + ".openScenario." + key + "." + field)
                                          for field, value in catalog[key].items()})
    for key, value in (("sourceActorId", actor.id), ("assetId", actor.assetId), ("assetVersion", actor.assetVersion),
                       ("sourceSha256", closure["sourceSha256"]), ("assetSha256", closure["assetSha256"]),
                       ("frameSha256", digest_bytes(canonical_bytes(closure["frameDeclaration"])))):
        _property(obj, "aw-hil." + key, value)
    if closure.get("dynamics"):
        _property(obj, "aw-hil.dynamicsSha256", closure["dynamics"]["configSha256"])
    return obj


def _world(parent, point, yaw=None):
    attrs = {axis: _number(getattr(point, axis), "WorldPosition." + axis) for axis in "xyz"}
    if yaw is not None:
        attrs["h"] = _number(math.radians(yaw), "WorldPosition.h")
    return ET.SubElement(ET.SubElement(parent, "Position"), "WorldPosition", **attrs)


def _speed_action(parent, speed):
    private = ET.SubElement(parent, "PrivateAction")
    action = ET.SubElement(ET.SubElement(private, "LongitudinalAction"), "SpeedAction")
    # A step is the exact requested target-speed operation, not an acceleration calibration.
    ET.SubElement(action, "SpeedActionDynamics", dynamicsShape="step", dynamicsDimension="time", value="0")
    ET.SubElement(ET.SubElement(action, "SpeedActionTarget"), "AbsoluteTargetSpeed", value=_number(speed, "speedMps", nonnegative=True))


def _trigger(parent, tag, kind, value, comparison, names, actor_id, target_id=None, label="trigger"):
    trigger = ET.SubElement(parent, tag)
    strict_rule = "greaterThan" if comparison == "at-least" else "lessThan"
    # OSC 1.0 has no inclusive Rule. Separate ConditionGroups are OR, so preserve equality.
    for rule in (strict_rule, "equalTo"):
        condition = ET.SubElement(ET.SubElement(trigger, "ConditionGroup"), "Condition",
                                  name=label + "_" + rule, delay="0", conditionEdge="none")
        if kind == "time":
            ET.SubElement(ET.SubElement(condition, "ByValueCondition"), "SimulationTimeCondition",
                          value=_number(value, label, nonnegative=True), rule=rule)
        else:
            by_entity = ET.SubElement(condition, "ByEntityCondition")
            ET.SubElement(ET.SubElement(by_entity, "TriggeringEntities", triggeringEntitiesRule="any"), "EntityRef", entityRef=names[actor_id])
            entity = ET.SubElement(by_entity, "EntityCondition")
            attrs = {"value": _number(value, label, nonnegative=True), "rule": rule}
            if kind == "speed":
                ET.SubElement(entity, "SpeedCondition", **attrs)
            else:
                ET.SubElement(entity, "RelativeDistanceCondition", entityRef=names[target_id],
                              relativeDistanceType="cartesianDistance", freespace="false", **attrs)


def _environment(parent, doc):
    source = doc.environment.model_dump(mode="json", exclude_none=True)
    exact = source["openScenario"]
    cloud_state = exact["cloudState"]
    kind = "rain" if source["weather"] == "rain" else "snow" if source["weather"] == "snow" else "dry"
    if kind != "dry" and source.get(kind) is None:
        raise ExportError("missing_precipitation", "降水天气须填写明确的归一化降水强度", "environment." + kind)
    if kind == "dry" and (source.get("rain", 0) or source.get("snow", 0)):
        raise ExportError("environment_conflict", "天气与降水配置矛盾，不能静默忽略降水", "environment")
    if kind == "rain" and source.get("snow", 0) or kind == "snow" and source.get("rain", 0):
        raise ExportError("environment_conflict", "同时雨雪尚无确定执行映射", "environment")
    action = ET.SubElement(ET.SubElement(parent, "GlobalAction"), "EnvironmentAction")
    environment = ET.SubElement(action, "Environment", name="aw-hil-environment")
    ET.SubElement(environment, "TimeOfDay", animation="false", dateTime=exact["dateTime"])
    weather = ET.SubElement(environment, "Weather", cloudState=cloud_state)
    sun = exact["sun"]
    ET.SubElement(weather, "Sun", azimuth=_number(sun["azimuthRad"], "environment.sun.azimuthRad"),
                  elevation=_number(sun["elevationRad"], "environment.sun.elevationRad"),
                  intensity=_number(sun["intensity"], "environment.sun.intensity", nonnegative=True))
    ET.SubElement(weather, "Fog", visualRange=_number(exact["fogVisualRangeM"], "environment.fogVisualRangeM", positive=True))
    ET.SubElement(weather, "Precipitation", precipitationType=kind,
                  intensity=_number(source[kind] if kind != "dry" else 0, "environment.precipitation", nonnegative=True))
    ET.SubElement(environment, "RoadCondition", frictionScaleFactor=_number(exact["roadFrictionScaleFactor"], "environment.openScenario.roadFrictionScaleFactor", positive=True))


def _generated_at(payload):
    stamp = payload.get("generatedAt")
    if stamp is None:
        return datetime.now(timezone.utc).isoformat(timespec="microseconds")
    try:
        parsed = datetime.fromisoformat(stamp)
        if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
            raise ValueError("not UTC")
        return parsed.isoformat(timespec="microseconds")
    except (ValueError, TypeError) as exc:
        raise ExportError("invalid_generated_at", "生成时间须为明确的UTC时刻", "generator.generatedAt") from exc


def export_xosc(payload: dict) -> tuple[bytes, dict]:
    request = parse_input(payload)
    doc, assets, closures = _document(request)
    names = {actor.id: _name(actor.id) for actor in doc.actors}
    if len(set(names.values())) != len(names):
        raise ExportError("duplicate_entity", "参与者名称标准化后重复", "actors")
    generated = _generated_at(payload)
    _, xsd = schema_evidence()
    rows = [{"actorId": actor.id, "assetId": actor.assetId, "version": actor.assetVersion,
             "blueprintId": actor.blueprintId, "assetDocument": assets[actor.id], **closures[actor.id]}
            for actor in doc.actors]
    closure = {"scenarioId": request.scenario_id, "scenarioVersionId": request.version_id,
               "sourceSnapshotSha256": request.source_snapshot_sha256, "documentSha256": request.document_sha256,
               "sceneDocument": request.document, "coordinateTransform": COORDINATE_TRANSFORM, "assets": rows,
               "generator": {"version": GENERATOR_VERSION, "generatedAt": generated, "xsdSha256": xsd["sha256"]},
               "frictionSemantics": {"openScenario": "explicit-source-backed-scaling-factor-not-contact-mu",
                                     "openDrive": "source-backed-contact-mu-separate-from-osc-scaling",
                                     "carla": "equivalent-tire-friction-mapping-requires-runtime-readback",
                                     "nativeContactMaterialVerified": False}}
    closure_sha = digest_bytes(canonical_bytes(closure))
    root = ET.Element("OpenSCENARIO")
    ET.SubElement(root, "FileHeader", revMajor="1", revMinor="0", date=generated, author="aw-hil",
                  description=f"{EXPORT_CONTRACT};scenario={request.scenario_id};version={request.version_id};documentSha256={request.document_sha256};closureSha256={closure_sha}")
    ET.SubElement(root, "ParameterDeclarations")
    ET.SubElement(root, "CatalogLocations")
    network = ET.SubElement(root, "RoadNetwork")
    road_path = request.road_path if request.road_bytes is not None else safe_relative(f"carla-map/{doc.road.mapName}.xodr")
    ET.SubElement(network, "LogicFile", filepath=road_path)
    entities = ET.SubElement(root, "Entities")
    storyboard = ET.SubElement(root, "Storyboard")
    init = ET.SubElement(ET.SubElement(storyboard, "Init"), "Actions")
    _environment(init, doc)  # InitActions requires global actions before private actions.
    for actor in doc.actors:
        _asset_object(ET.SubElement(entities, "ScenarioObject", name=names[actor.id]), actor, assets[actor.id], closures[actor.id])
        private = ET.SubElement(init, "Private", entityRef=names[actor.id])
        _world(ET.SubElement(ET.SubElement(private, "PrivateAction"), "TeleportAction"), actor.pose, actor.pose.yawDeg)
        if actor.role != "static":
            _speed_action(private, actor.speedMps)
        if actor.route:
            routing = ET.SubElement(ET.SubElement(private, "PrivateAction"), "RoutingAction")
            route = ET.SubElement(ET.SubElement(routing, "AssignRouteAction"), "Route", name=names[actor.id] + "_route", closed="false")
            for point in actor.route:
                _world(ET.SubElement(route, "Waypoint", routeStrategy="shortest"), point)
    story = ET.SubElement(storyboard, "Story", name="aw_hil_story")
    act = ET.SubElement(story, "Act", name="aw_hil_act")
    for actor in doc.actors:
        if actor.role == "static":
            continue
        group = ET.SubElement(act, "ManeuverGroup", name=names[actor.id] + "_group", maximumExecutionCount="1")
        ET.SubElement(ET.SubElement(group, "Actors", selectTriggeringEntities="false"), "EntityRef", entityRef=names[actor.id])
        if not actor.behaviors:
            continue
        maneuver = ET.SubElement(group, "Maneuver", name=names[actor.id] + "_maneuver")
        for index, behavior in enumerate(actor.behaviors):
            label = names[actor.id] + "_behavior_" + str(index + 1)
            event = ET.SubElement(maneuver, "Event", name=label, priority="overwrite", maximumExecutionCount="1")
            action = ET.SubElement(event, "Action", name=label + "_action")
            _speed_action(action, 0 if behavior.action == "stop" else behavior.speedMps)
            trigger = behavior.trigger
            _trigger(event, "StartTrigger", trigger.type, trigger.value, trigger.comparison, names,
                     actor.id, trigger.targetId, label)
    _trigger(act, "StartTrigger", "time", 0, "at-least", names, doc.actors[0].id, label="start")
    _trigger(storyboard, "StopTrigger", "time", doc.durationS, "at-least", names, doc.actors[0].id, label="duration")
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if len(raw) > MAX_XOSC_BYTES:
        raise ExportError("xosc_size_limit", "OpenSCENARIO 超过 2 MiB")
    validation = validate_xosc(raw)
    if not validation["structuralPassed"] or validation["xsdPassed"] is not True:
        message = "生成结果未通过完整标准结构与XSD校验"
        if validation["xsd"].get("issues"):
            message += "：" + validation["xsd"]["issues"][0]["message"]
        raise ExportError("generated_xosc_invalid", message, "scene.xosc")
    manifest = {"contract": EXPORT_CONTRACT, **closure, "closureSha256": closure_sha,
                "roadSha256": digest_bytes(request.road_bytes) if request.road_bytes is not None else None,
                "members": {"scene.xosc": digest_bytes(raw)}, "validation": validation,
                "engineVerified": False, "productionAccepted": False}
    if request.road_bytes is not None:
        manifest["members"][request.road_path] = digest_bytes(request.road_bytes)
    if len(canonical_bytes(manifest)) > MAX_MANIFEST_BYTES:
        raise ExportError("manifest_size_limit", "完整导出闭包超过 256 KiB，不能截断证据")
    return raw, manifest


def export_bundle(payload: dict) -> tuple[bytes, dict]:
    raw, manifest = export_xosc(payload)
    request = parse_input(payload)
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        archive.writestr("scene.xosc", raw)
        if request.road_bytes is not None:
            archive.writestr(request.road_path, request.road_bytes)
        archive.writestr("manifest.json", canonical_bytes(manifest))
    return output.getvalue(), manifest
