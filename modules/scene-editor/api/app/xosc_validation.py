"""Bounded XML and semantic guard for the aw-hil OpenSCENARIO subset."""
from __future__ import annotations

from pathlib import PurePosixPath
from xml.etree import ElementTree as ET
import re
from typing import Any

from .export_contract import EXPORT_CONTRACT, ExportError, MAX_XOSC_BYTES, safe_relative

ALLOWED = {
    "OpenSCENARIO", "FileHeader", "ParameterDeclarations", "CatalogLocations", "RoadNetwork", "LogicFile",
    "Entities", "ScenarioObject", "Vehicle", "Pedestrian", "MiscObject", "BoundingBox", "Center", "Dimensions",
    "Performance", "Axles", "FrontAxle", "RearAxle", "Properties", "Property", "Storyboard", "Init", "Actions",
    "Private", "PrivateAction", "TeleportAction", "Position", "WorldPosition", "GlobalAction", "EnvironmentAction",
    "Environment", "TimeOfDay", "Weather", "Sun", "Fog", "Precipitation", "RoadCondition", "Story", "Act",
    "StopTrigger", "ConditionGroup", "Condition", "ByValueCondition", "SimulationTimeCondition",
}
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _fail(code, message, path=""):
    raise ExportError(code, message, path)


def _safe_xml(raw: bytes):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_XOSC_BYTES:
        _fail("xosc_size_limit", "OpenSCENARIO 为空或超过 2 MiB")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _fail("invalid_encoding", "OpenSCENARIO 必须是 UTF-8")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        _fail("xml_external_entity", "OpenSCENARIO 禁止 DTD 和实体声明")
    try:
        return ET.fromstring(raw, ET.XMLParser())
    except ET.ParseError as exc:
        _fail("xml_parse", "OpenSCENARIO XML 解析失败", str(exc))


def validate_xosc(raw: bytes) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    try:
        root = _safe_xml(raw)
        checks.append({"name": "xml-parse", "passed": True})
        if root.tag != "OpenSCENARIO":
            _fail("root_invalid", "根节点必须是 OpenSCENARIO")
        unknown = sorted({node.tag for node in root.iter()} - ALLOWED)
        if unknown:
            _fail("unsupported_element", "包含未登记的 OpenSCENARIO 子集元素：" + ",".join(unknown))
        header = root.find("FileHeader")
        if header is None or header.get("revMajor") != "1" or header.get("revMinor") != "0":
            _fail("unsupported_revision", "只接受 OpenSCENARIO 1.0")
        network = root.find("RoadNetwork")
        logic = network.find("LogicFile") if network is not None else None
        if logic is None:
            _fail("missing_road", "缺少 RoadNetwork/LogicFile")
        road_path = safe_relative(logic.get("filepath"), "RoadNetwork/LogicFile.filepath")
        if not (road_path.endswith(".xodr") or road_path.startswith("carla-map/")):
            _fail("invalid_road", "道路引用必须是 .xodr 或已登记内置地图")
        entities = root.find("Entities")
        if entities is None:
            _fail("missing_entities", "缺少 Entities")
        names: set[str] = set()
        for index, entity in enumerate(entities.findall("ScenarioObject")):
            name = entity.get("name", "")
            if not NAME_RE.fullmatch(name) or name in names:
                _fail("duplicate_entity", "实体名称为空、非法或重复", f"Entities/ScenarioObject[{index}]")
            names.add(name)
            models = [child for child in entity if child.tag in {"Vehicle", "Pedestrian", "MiscObject"}]
            if len(models) != 1 or any(child.tag not in {"Vehicle", "Pedestrian", "MiscObject", "Properties"} for child in entity):
                _fail("invalid_entity", "实体必须有且只有一个受支持的模型", f"Entities/{name}")
            if entity.find("Properties") is None and entity[0].find("Properties") is None:
                _fail("missing_provenance", "实体缺少资产来源属性", f"Entities/{name}")
        storyboard = root.find("Storyboard")
        if storyboard is None or storyboard.find("Init") is None or storyboard.find("StopTrigger") is None:
            _fail("missing_storyboard", "Storyboard 必须包含 Init 和 StopTrigger")
        for private in root.findall(".//Private"):
            if private.get("entityRef") not in names:
                _fail("dangling_reference", "PrivateAction 引用了不存在实体", "Storyboard/Init")
            if private.find(".//WorldPosition") is None:
                _fail("missing_position", "实体缺少初始 WorldPosition", "Storyboard/Init")
        for position in root.findall(".//WorldPosition"):
            try:
                h = float(position.get("h", ""))
                if not (-6.2831853072 <= h <= 6.2831853072):
                    _fail("invalid_heading", "WorldPosition.h 必须是弧度", "WorldPosition.h")
            except ValueError:
                _fail("invalid_heading", "WorldPosition.h 必须是有限数字", "WorldPosition.h")
        condition = root.find(".//SimulationTimeCondition")
        if condition is None or condition.get("rule") != "greaterThan":
            _fail("missing_duration", "缺少场景时长停止条件", "Storyboard/StopTrigger")
        checks.extend([
            {"name": "osc-1.0", "passed": True},
            {"name": "entity-references", "passed": True},
            {"name": "road-reference", "passed": True, "path": road_path},
        ])
    except ExportError as exc:
        checks.append({"name": exc.code, "passed": False, "detail": exc.as_dict()})
        return {"contract": EXPORT_CONTRACT, "structuralPassed": False, "passed": False, "checks": checks}
    return {"contract": EXPORT_CONTRACT, "structuralPassed": True, "passed": False,
            "checks": checks, "esmini": {"status": "not-run", "passed": None}}
