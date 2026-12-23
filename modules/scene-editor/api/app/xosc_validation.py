"""Bounded subset admission and the complete, byte-locked OSC 1.0 XSD.

These two local checks are distinct from esmini, ScenarioRunner, and CARLA.
No network schemas, external entities, expressions, or parameter expansion.
"""
from __future__ import annotations

from hashlib import sha256
import json
import math
from pathlib import Path
import re
from typing import Any
from xml.etree import ElementTree as ET

from lxml import etree

from .export_contract import EXPORT_CONTRACT, ExportError, MAX_XOSC_BYTES, safe_relative

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
ALLOWED = {
    "OpenSCENARIO", "FileHeader", "ParameterDeclarations", "CatalogLocations", "RoadNetwork", "LogicFile",
    "Entities", "ScenarioObject", "Vehicle", "Pedestrian", "MiscObject", "BoundingBox", "Center", "Dimensions",
    "Performance", "Axles", "FrontAxle", "RearAxle", "Properties", "Property", "Storyboard", "Init", "Actions",
    "Private", "PrivateAction", "TeleportAction", "Position", "WorldPosition", "GlobalAction", "EnvironmentAction",
    "Environment", "TimeOfDay", "Weather", "Sun", "Fog", "Precipitation", "RoadCondition", "Story", "Act",
    "StopTrigger", "ConditionGroup", "Condition", "ByValueCondition", "SimulationTimeCondition",
    "LongitudinalAction", "SpeedAction", "SpeedActionDynamics", "SpeedActionTarget", "AbsoluteTargetSpeed",
    "RoutingAction", "AssignRouteAction", "Route", "Waypoint", "ManeuverGroup", "Actors", "EntityRef",
    "Maneuver", "Event", "Action", "StartTrigger", "ByEntityCondition", "TriggeringEntities", "EntityCondition",
    "SpeedCondition", "RelativeDistanceCondition",
}
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
NUMERIC = {
    "WorldPosition": ("x", "y", "z", "h", "p", "r"), "Center": ("x", "y", "z"),
    "Dimensions": ("width", "length", "height"), "Performance": ("maxSpeed", "maxAcceleration", "maxDeceleration"),
    "FrontAxle": ("maxSteering", "wheelDiameter", "trackWidth", "positionX", "positionZ"),
    "RearAxle": ("maxSteering", "wheelDiameter", "trackWidth", "positionX", "positionZ"),
    "Pedestrian": ("mass",), "MiscObject": ("mass",), "Sun": ("azimuth", "elevation", "intensity"),
    "Fog": ("visualRange",), "Precipitation": ("intensity",), "RoadCondition": ("frictionScaleFactor",),
    "Condition": ("delay",), "SimulationTimeCondition": ("value",), "SpeedCondition": ("value",),
    "RelativeDistanceCondition": ("value",), "AbsoluteTargetSpeed": ("value",), "SpeedActionDynamics": ("value",),
}


def _fail(code, message, path=""):
    raise ExportError(code, message, path)


def _safe_xml(raw: bytes):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_XOSC_BYTES:
        _fail("xosc_size_limit", "OpenSCENARIO 为空或超过 2 MiB")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _fail("invalid_encoding", "OpenSCENARIO 必须是 UTF-8")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        _fail("xml_external_entity", "OpenSCENARIO 禁止 DTD 和实体声明")
    try:
        return ET.fromstring(raw, ET.XMLParser())
    except ET.ParseError:
        _fail("xml_parse", "OpenSCENARIO XML 解析失败")


def schema_evidence():
    """Rehash the fixed local resource on each use; no path supplied by callers."""
    try:
        lock_path, path = CONTRACTS / "xosc-1.0.lock.json", CONTRACTS / "xosc-1.0.xsd"
        if path.is_symlink() or lock_path.is_symlink() or lock_path.stat().st_size > 16384:
            raise ValueError("invalid schema resource")
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        if path.stat().st_size != lock["bytes"] or path.stat().st_size > 256 * 1024:
            raise ValueError("schema size mismatch")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != lock["sha256"]:
            raise ValueError("schema digest mismatch")
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
        tree = etree.fromstring(raw, parser)
        if tree.xpath("//*[local-name()='include' or local-name()='import' or local-name()='redefine']"):
            raise ValueError("external schema reference")
        schema = etree.XMLSchema(tree)
        return schema, {"version": "1.0.0", "sha256": lock["sha256"], "source": lock["source"],
                        "license": lock["license"]["name"]}
    except (OSError, ValueError, KeyError, etree.LxmlError) as exc:
        raise ExportError("xsd_unavailable", "完整 OpenSCENARIO 1.0 XSD 缺失、摘要不符或无法加载", "xsd") from exc


def _structure(raw, checks):
    root = _safe_xml(raw)
    checks.append({"name": "xml-parse", "passed": True})
    if root.tag != "OpenSCENARIO":
        _fail("root_invalid", "根节点必须是 OpenSCENARIO")
    unknown = sorted({node.tag for node in root.iter()} - ALLOWED)
    if unknown:
        _fail("unsupported_element", "包含未登记的执行子集元素：" + ",".join(unknown))
    header = root.find("FileHeader")
    if header is None or header.get("revMajor") != "1" or header.get("revMinor") != "0":
        _fail("unsupported_revision", "只接受 OpenSCENARIO 1.0")
    logic = root.find("RoadNetwork/LogicFile")
    if logic is None:
        _fail("missing_road", "缺少 RoadNetwork/LogicFile")
    road_path = safe_relative(logic.get("filepath"), "RoadNetwork/LogicFile.filepath")
    if not road_path.endswith(".xodr"):
        _fail("invalid_road", "道路引用必须是 .xodr")
    entities = root.find("Entities")
    if entities is None or not len(entities):
        _fail("missing_entities", "缺少场景实体")
    names = set()
    for entity in entities:
        name = entity.get("name", "")
        if entity.tag != "ScenarioObject" or not NAME_RE.fullmatch(name) or name in names:
            _fail("duplicate_entity", "实体名称为空、非法或重复", "Entities")
        names.add(name)
        if len(entity) != 1 or entity[0].tag not in {"Vehicle", "Pedestrian", "MiscObject"}:
            _fail("invalid_entity", "实体必须有且只有一个受支持模型，来源属性须置于模型内", name)
        properties = entity[0].find("Properties")
        props = properties.findall("Property") if properties is not None else []
        if not any(p.get("name") == "aw-hil.sourceActorId" and p.get("value") for p in props):
            _fail("missing_provenance", "实体缺少源资产身份", name)
    initial = root.findall("Storyboard/Init/Actions/Private")
    initial_names = [p.get("entityRef") for p in initial]
    if set(initial_names) != names or len(initial_names) != len(names):
        _fail("missing_position", "每个实体必须有且只有一组初始化动作", "Storyboard/Init")
    for private in initial:
        if private.find("PrivateAction/TeleportAction/Position/WorldPosition") is None:
            _fail("missing_position", "实体缺少初始 WorldPosition", "Storyboard/Init")
    for node in root.iter():
        if "entityRef" in node.attrib and node.get("entityRef") not in names:
            _fail("dangling_reference", "动作或触发引用了不存在实体", node.tag)
        for attr in NUMERIC.get(node.tag, ()):
            if attr not in node.attrib:
                continue
            try:
                value = float(node.get(attr))
            except (TypeError, ValueError):
                _fail("invalid_number", "字段必须是明确的有限数字，不接受参数表达式", node.tag + "." + attr)
            if not math.isfinite(value):
                _fail("invalid_number", "字段必须是有限数字", node.tag + "." + attr)
            if node.tag == "WorldPosition" and attr in ("h", "p", "r") and abs(value) > 2 * math.pi:
                _fail("invalid_heading", "位置姿态须使用弧度", node.tag + "." + attr)
    stop = root.find("Storyboard/StopTrigger")
    conditions = stop.findall(".//SimulationTimeCondition") if stop is not None else []
    if not conditions or any(c.get("rule") not in ("greaterThan", "equalTo") or
                             float(c.get("value", "0")) <= 0 for c in conditions):
        _fail("missing_duration", "缺少有限正数时长停止条件", "Storyboard/StopTrigger")
    checks.extend([{"name": "finite-numbers", "passed": True},
                   {"name": "entity-references", "passed": True},
                   {"name": "road-reference", "passed": True, "path": road_path}])
    return root


def validate_xosc(raw: bytes) -> dict[str, Any]:
    checks = []
    result = {"contract": EXPORT_CONTRACT, "structuralPassed": False, "xsdPassed": None,
              "passed": False, "engineVerified": False, "checks": checks,
              "structure": {"status": "not-run", "passed": None},
              "xsd": {"status": "not-run", "passed": None},
              "esmini": {"status": "not-run", "passed": None},
              "scenarioRunner": {"status": "not-run", "passed": None}}
    try:
        _structure(raw, checks)
        result.update(structuralPassed=True, structure={"status": "passed", "passed": True})
    except ExportError as exc:
        checks.append({"name": exc.code, "passed": False, "detail": exc.as_dict()})
        result["structure"] = {"status": "failed", "passed": False}
        return result
    try:
        schema, evidence = schema_evidence()
        xml = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
        passed = schema.validate(xml)
        result["xsdPassed"] = passed
        result["xsd"] = {"status": "passed" if passed else "failed", "passed": passed, **evidence}
        if not passed:
            result["xsd"]["issues"] = [{"path": (row.path or "")[:256], "line": row.line,
                                        "message": row.message[:512]} for row in list(schema.error_log)[:20]]
    except ExportError as exc:
        result["xsd"] = {"status": "unavailable", "passed": None, "detail": exc.as_dict()}
    except etree.LxmlError:
        result["xsdPassed"] = False
        result["xsd"] = {"status": "failed", "passed": False}
    return result
