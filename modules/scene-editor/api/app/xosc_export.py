"""Loss-aware OpenSCENARIO 1.0 subset exporter."""
from __future__ import annotations

from datetime import datetime
import json
import math
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile
from io import BytesIO

from .export_contract import EXPORT_CONTRACT, ExportError, ExportInput, canonical_bytes, digest_bytes, parse_input, safe_relative
from .schemas import SceneDocument

NS = "http://www.asam.net/xml/osc/1.0"
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _number(value, path, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ExportError("missing_asset_field", "资产字段必须是有限数字", path)
    if positive and value <= 0:
        raise ExportError("invalid_asset_field", "资产字段必须大于零", path)
    return float(value)


def _asset_number(asset, key, path):
    if key in asset:
        return _number(asset[key], path, positive=True)
    physics = asset.get("physics")
    if isinstance(physics, list):
        for row in physics:
            if isinstance(row, dict) and row.get("key") == key and row.get("value") is not None:
                return _number(row["value"], path, positive=True)
    raise ExportError("missing_asset_field", f"缺少资产字段 {key}，不能猜测默认值", path)


def _dimensions(asset, path):
    dims = asset.get("dimensions")
    if not isinstance(dims, dict):
        raise ExportError("missing_asset_field", "缺少资产几何尺寸", path + ".dimensions")
    return (_number(dims.get("lengthM"), path + ".dimensions.lengthM", positive=True),
            _number(dims.get("widthM"), path + ".dimensions.widthM", positive=True),
            _number(dims.get("heightM"), path + ".dimensions.heightM", positive=True))


def _name(value: str, fallback: str) -> str:
    result = re.sub(r"[^A-Za-z0-9_]", "_", value or fallback)
    result = result if result and result[0].isalpha() or result.startswith("_") else "a_" + result
    return result[:128]


def _property(parent, name, value):
    properties = parent.find("Properties")
    if properties is None:
        properties = ET.SubElement(parent, "Properties")
    ET.SubElement(properties, "Property", name=name, value=value)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _asset_object(parent, actor, asset):
    kind, path = actor.kind, f"actors[{actor.id}].asset"
    length, width, height = _dimensions(asset, path)
    def bounding_box(obj):
        box = ET.SubElement(obj, "BoundingBox")
        ET.SubElement(box, "Center", x="0", y="0", z=f"{height / 2:.9g}")
        ET.SubElement(box, "Dimensions", width=f"{width:.9g}", length=f"{length:.9g}", height=f"{height:.9g}")
    if kind in ("vehicle",):
        vehicle = ET.SubElement(parent, "Vehicle", name=actor.blueprintId, vehicleCategory="car")
        bounding_box(vehicle)
        perf = asset.get("performance")
        if not isinstance(perf, dict):
            raise ExportError("missing_asset_field", "车辆缺少性能目录，不能猜测最大速度/加速度", path + ".performance")
        ET.SubElement(vehicle, "Performance",
                      maxSpeed=str(_number(perf.get("maxSpeedMps"), path + ".performance.maxSpeedMps", positive=True)),
                      maxAcceleration=str(_number(perf.get("maxAccelerationMps2"), path + ".performance.maxAccelerationMps2")),
                      maxDeceleration=str(_number(perf.get("maxDecelerationMps2"), path + ".performance.maxDecelerationMps2")))
        axles = ET.SubElement(vehicle, "Axles")
        for label in ("frontAxle", "rearAxle"):
            axle = asset.get(label)
            if not isinstance(axle, dict):
                raise ExportError("missing_asset_field", f"车辆缺少 {label} 几何目录", path + "." + label)
            ET.SubElement(axles, "FrontAxle" if label == "frontAxle" else "RearAxle",
                          maxSteering=str(_number(axle.get("maxSteering"), path + "." + label + ".maxSteering")),
                          wheelDiameter=str(_number(axle.get("wheelDiameter"), path + "." + label + ".wheelDiameter", positive=True)),
                          trackWidth=str(_number(axle.get("trackWidth"), path + "." + label + ".trackWidth", positive=True)),
                          positionX=str(_number(axle.get("positionX"), path + "." + label + ".positionX")),
                          positionZ=str(_number(axle.get("positionZ"), path + "." + label + ".positionZ")))
        _property(vehicle, "aw-hil.assetId", str(asset.get("assetId", actor.assetId)))
        _property(vehicle, "aw-hil.assetVersion", str(asset.get("version", actor.assetVersion)))
        return vehicle
    if kind in ("pedestrian", "cyclist"):
        obj = ET.SubElement(parent, "Pedestrian", name=actor.blueprintId, model3d="asset://" + str(asset.get("sourceSha256", actor.assetId)), mass=str(_asset_number(asset, "massKg", path)))
        bounding_box(obj)
        _property(obj, "aw-hil.assetId", str(asset.get("assetId", actor.assetId)))
        return obj
    obj = ET.SubElement(parent, "MiscObject", name=actor.blueprintId, miscObjectCategory="obstacle", mass=str(_asset_number(asset, "massKg", path)))
    bounding_box(obj)
    _property(obj, "aw-hil.assetId", str(asset.get("assetId", actor.assetId)))
    return obj


def _document(payload: ExportInput) -> tuple[SceneDocument, dict]:
    try:
        doc = SceneDocument.model_validate(payload.document)
    except Exception as exc:
        raise ExportError("invalid_document", "制作文档未通过 SceneDocument/1 校验", "document") from exc
    if doc.schemaVersion != "aw-hil.scene-document/1":
        raise ExportError("unsupported_document", "只支持 SceneDocument/1", "document.schemaVersion")
    for actor in doc.actors:
        asset = payload.assets.get(actor.id)
        if not isinstance(asset, dict):
            raise ExportError("missing_asset", "缺少参与者精确资产版本", f"actors[{actor.id}].asset")
        if asset.get("assetId", actor.assetId) != actor.assetId or int(asset.get("version", actor.assetVersion)) != actor.assetVersion:
            raise ExportError("asset_identity_mismatch", "资产目录与场景引用版本不一致", f"actors[{actor.id}].asset")
        _dimensions(asset, f"actors[{actor.id}].asset")
        if actor.kind == "vehicle":
            _asset_number(asset, "wheelbaseM", f"actors[{actor.id}].asset")
        for behavior in actor.behaviors:
            raise ExportError("unsupported_behavior", "行为编排尚无确定的 OpenSCENARIO 执行动作映射，拒绝静默降级", f"actors[{actor.id}].behaviors")
    if not doc.environment.clockTime:
        raise ExportError("missing_environment_time", "环境缺少明确 clockTime，不能猜测日期或时刻", "environment.clockTime")
    try:
        datetime.strptime(doc.environment.clockTime, "%H:%M")
    except ValueError as exc:
        raise ExportError("invalid_environment_time", "环境 clockTime 格式无效", "environment.clockTime") from exc
    return doc, payload.assets


def export_xosc(payload: dict) -> tuple[bytes, dict]:
    request = parse_input(payload)
    doc, assets = _document(request)
    road = request.document["road"]
    root = ET.Element("OpenSCENARIO", revMajor="1", revMinor="0")
    ET.SubElement(root, "FileHeader", revMajor="1", revMinor="0", date="2026-01-01T00:00:00", author="aw-hil",
                  description=f"{EXPORT_CONTRACT};scenario={request.scenario_id};version={request.version_id};documentSha256={request.document_sha256}")
    ET.SubElement(root, "ParameterDeclarations")
    ET.SubElement(root, "CatalogLocations")
    network = ET.SubElement(root, "RoadNetwork")
    road_path = request.road_path if request.road_bytes is not None else safe_relative(f"carla-map/{road['mapName']}.xodr")
    ET.SubElement(network, "LogicFile", filepath=road_path)
    entities = ET.SubElement(root, "Entities")
    init = ET.SubElement(root, "Storyboard")
    init_actions = ET.SubElement(ET.SubElement(init, "Init"), "Actions")
    names = {}
    for actor in doc.actors:
        name = _name(actor.id, "actor")
        if name in names.values():
            raise ExportError("duplicate_entity", "参与者名称转换后重复", f"actors[{actor.id}]")
        names[actor.id] = name
        so = ET.SubElement(entities, "ScenarioObject", name=name)
        obj = _asset_object(so, actor, assets[actor.id])
        _property(so, "aw-hil.sourceActorId", actor.id)
        _property(so, "aw-hil.speedMps", f"{actor.speedMps:.9g}")
        _property(so, "aw-hil.route", _json([p.model_dump(mode="json") for p in actor.route]))
        _property(so, "aw-hil.behaviors", _json([b.model_dump(mode="json") for b in actor.behaviors]))
        private = ET.SubElement(init_actions, "Private", entityRef=name)
        actions = ET.SubElement(private, "PrivateAction")
        teleport = ET.SubElement(ET.SubElement(actions, "TeleportAction"), "Position")
        pose = actor.pose
        ET.SubElement(teleport, "WorldPosition", x=f"{pose.x:.9g}", y=f"{pose.y:.9g}", z=f"{pose.z:.9g}", h=f"{math.radians(pose.yawDeg):.12g}", p="0", r="0")
    global_actions = ET.SubElement(init_actions, "GlobalAction")
    env = ET.SubElement(ET.SubElement(global_actions, "EnvironmentAction"), "Environment", name="aw-hil-environment")
    hour, minute = map(int, doc.environment.clockTime.split(":"))
    ET.SubElement(env, "TimeOfDay", animation="false", dateTime=f"2026-01-01T{hour:02d}:{minute:02d}:00")
    weather = ET.SubElement(env, "Weather", cloudState="free")
    ET.SubElement(weather, "Sun", azimuth="0", elevation="0.7", intensity="1")
    ET.SubElement(weather, "Fog", visualRange=str(100000 * (1 - (doc.environment.fog or 0))))
    ET.SubElement(weather, "Precipitation", precipitationType="rain" if doc.environment.weather == "rain" else "dry", intensity=str(doc.environment.rain or 0))
    ET.SubElement(ET.SubElement(env, "RoadCondition"), "Properties")
    story = ET.SubElement(init, "Story", name="aw-hil-story")
    ET.SubElement(story, "Act", name="aw-hil-act")
    stop = ET.SubElement(init, "StopTrigger")
    group = ET.SubElement(ET.SubElement(stop, "ConditionGroup"), "Condition", name="duration", delay="0", conditionEdge="rising")
    ET.SubElement(ET.SubElement(group, "ByValueCondition"), "SimulationTimeCondition", value=str(doc.durationS), rule="greaterThan")
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if len(raw) > 2 * 1024 * 1024:
        raise ExportError("xosc_size_limit", "OpenSCENARIO 超过 2 MiB")
    manifest = {"contract": EXPORT_CONTRACT, "scenarioId": request.scenario_id, "scenarioVersionId": request.version_id,
                "documentSha256": request.document_sha256, "roadSha256": digest_bytes(request.road_bytes) if request.road_bytes else None,
                "assets": [{"actorId": a.id, "assetId": a.assetId, "version": a.assetVersion,
                             "blueprintId": a.blueprintId} for a in doc.actors], "members": {"scene.xosc": digest_bytes(raw)}}
    if request.road_bytes is not None:
        manifest["members"][request.road_path] = digest_bytes(request.road_bytes)
    return raw, manifest


def export_bundle(payload: dict) -> tuple[bytes, dict]:
    raw, manifest = export_xosc(payload)
    # The manifest intentionally does not hash itself; this avoids a self-referential digest.
    manifest_raw = canonical_bytes(manifest)
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        archive.writestr("scene.xosc", raw)
        request = parse_input(payload)
        if request.road_bytes is not None:
            archive.writestr(request.road_path, request.road_bytes)
        archive.writestr("manifest.json", manifest_raw)
    return output.getvalue(), manifest
