"""B productization route: self canvas -> generate -> validate -> execute.

Route (user selected 2026-12-18; drawtonomy body is not open source and
Truevision free tier is non-commercial, neither enters the delivery chain):
- Edit: self-developed web canvas (apps/scene-editor), own code.
- Generate: scenariogeneration (MPL-2.0) emits OpenSCENARIO locked to the
  1.0 subset ScenarioRunner implements; elements outside the subset are
  rejected by the subset guard, never silently dropped.
- Validate: the legacy URL performs only local structure/XSD checks. A
  separate authoritative-version job runs the pinned esmini offline player.
- Execute: direct ScenarioRunner commands are blocked. Formal CARLA runs
  must use the platform's immutable bindings and the single runtime lease.
- Road editing: interface reserved (.xodr validation only).
"""
from __future__ import annotations
import hashlib, re, threading
from xml.etree import ElementTree as ET

PIPELINE_CONTRACT = "aw-hil.scene-pipeline/1"
OSC_REV_MAJOR, OSC_REV_MINOR = 1, 0  # locked: ScenarioRunner 1.x subset
ROUTE = [
    {"stage": "edit", "tool": "自研网页画布", "license": "自有",
     "output": "参与者位姿/速度 + 地图/天气/时长",
     "status": "implemented", "note": "独立模块画布编辑，可保存场景库"},
    {"stage": "generate", "tool": "scenariogeneration", "license": "MPL-2.0",
     "output": "OpenSCENARIO 1.0 .xosc", "status": "implemented",
     "note": "锁定 1.0 子集，子集外元素拦截报错"},
    {"stage": "validate", "tool": "esmini", "license": "MPL-2.0",
     "output": "storyboard 校验结论", "status": "env-gated",
     "note": "只从权威版本提交离线作业，文件锁与真实版本探针通过后运行并复核产物"},
    {"stage": "execute", "tool": "CARLA ScenarioRunner", "license": "MIT",
     "output": "CARLA 内执行与判定", "status": "not-integrated",
     "note": "旧命令入口已封闭；正式执行须走主平台冻结、唯一运行时租约及原生回读"},
    {"stage": "road-edit", "tool": "自研参数化模板（直路/弯路/十字路口）",
     "license": "自有", "output": "OpenDRIVE 1.6 .xodr",
     "status": "implemented", "note": "一期模板生成+离线校验；CARLA 真机加载未验，左转连接路二期"},
]

OSC_1_0_SUBSET = {
    "OpenSCENARIO", "FileHeader", "ParameterDeclarations", "CatalogLocations",
    "RoadNetwork", "LogicFile", "SceneGraphFile", "Entities", "ScenarioObject",
    "Vehicle", "Pedestrian", "BoundingBox", "Center", "Dimensions",
    "Performance", "Axles", "FrontAxle", "RearAxle", "Properties", "Property",
    "Storyboard", "Init", "Actions", "GlobalAction", "EnvironmentAction",
    "Environment", "TimeOfDay", "Weather", "Sun", "Fog", "Precipitation",
    "RoadCondition", "Private", "PrivateAction", "TeleportAction", "Position",
    "WorldPosition", "Story", "Act", "ManeuverGroup", "Actors", "Maneuver",
    "Event", "Action", "StartTrigger", "StopTrigger", "ConditionGroup",
    "Condition", "ByValueCondition", "SimulationTimeCondition",
    "ByEntityCondition", "TriggeringEntities", "EntityRef",
}

class GenerationUnavailable(RuntimeError):
    """scenariogeneration not installed: explicit not-configured, no fallback."""

_gen_lock = threading.Lock()  # scenariogeneration version is process-global

def _participants(scenario: dict) -> list:
    snap = scenario.get("snapshot") or {}
    out = []
    ego = snap.get("egoVehicle") or scenario.get("egoVehicle")
    if isinstance(ego, dict):
        out.append(ego)
    for key in ("traffic", "participants"):
        items = snap.get(key) or scenario.get(key) or []
        if isinstance(items, list):
            out.extend(i for i in items if isinstance(i, dict))
    return out

def scenario_to_xosc(scenario: dict) -> bytes:
    """Generate OpenSCENARIO 1.0 via scenariogeneration.

    Only fields actually present are emitted; participants without a
    position are skipped and counted in a comment, never invented.
    Raises GenerationUnavailable when the generator library is absent.
    """
    try:
        from scenariogeneration import xosc
        from scenariogeneration.xosc import (CloudState, ConditionEdge,
            PrecipitationType, Rule, VehicleCategory)
    except ImportError as exc:
        raise GenerationUnavailable(
            "scenariogeneration 未安装，标准场景生成未接入") from exc
    snap = scenario.get("snapshot") or {}
    name = str(scenario.get("name") or (snap.get("metadata") or {}).get("name")
               or "scenario")
    map_id = ((scenario.get("map") or {}).get("mapId")
              or (snap.get("map") or {}).get("mapId") or "")
    env_in = scenario.get("environment") or snap.get("environment") or {}
    weather = str(env_in.get("weather") or "clear")
    duration = scenario.get("durationS") or snap.get("durationS") or 60
    entities = xosc.Entities()
    init = xosc.Init()
    skipped, used = 0, set()
    for i, p in enumerate(_participants(scenario)):
        pos = p.get("pose") or p.get("position") or {}
        x, y = pos.get("x"), pos.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            skipped += 1
            continue
        ename = re.sub(r"[^A-Za-z0-9_]", "_",
                       str(p.get("name") or p.get("id") or f"participant_{i}"))
        if ename in used:
            ename = f"{ename}_{i}"
        used.add(ename)
        vehicle = xosc.Vehicle(
            ename, VehicleCategory.car,
            xosc.BoundingBox(1.8, 4.5, 1.5, 0, 0, 0.75),
            xosc.Axle(0.6, 0.66, 1.6, 1.4, 0.33),
            xosc.Axle(0, 0.66, 1.6, -1.4, 0.33), 50, 5, 8)
        entities.add_scenario_object(ename, vehicle)
        yaw = pos.get("yaw", pos.get("heading", 0)) or 0
        init.add_init_action(ename, xosc.TeleportAction(
            xosc.WorldPosition(float(x), float(y),
                               float(pos.get("z") or 0), float(yaw))))
    environment = xosc.Environment(
        weather, xosc.TimeOfDay(False, 2026, 1, 1, 12, 0, 0),
        xosc.Weather(CloudState.free, sun=xosc.Sun(1, 0, 1.2),
                     fog=xosc.Fog(100000),
                     precipitation=xosc.Precipitation(
                         PrecipitationType.dry, 0)),
        xosc.RoadCondition(1))
    init.add_global_action(xosc.EnvironmentAction(environment))
    group = xosc.ConditionGroup()
    group.add_condition(xosc.ValueTrigger(
        "end", 0, ConditionEdge.rising,
        xosc.SimulationTimeCondition(float(duration), Rule.greaterThan)))
    trigger = xosc.Trigger("stop")
    trigger.add_conditiongroup(group)
    with _gen_lock:  # osc_minor_version mutates process-global version state
        generated = xosc.Scenario(
            name, "aw-hil", xosc.ParameterDeclarations(), entities,
            xosc.StoryBoard(init, trigger),
            xosc.RoadNetwork(f"{map_id}.xodr" if map_id else None),
            xosc.Catalog(), osc_minor_version=OSC_REV_MINOR)
        raw = ET.tostring(generated.get_element(), encoding="utf-8",
                          xml_declaration=True)
    comment = (f"<!-- generated by {PIPELINE_CONTRACT} via scenariogeneration; "
               f"osc=1.0-subset; skippedParticipants={skipped} -->\n").encode()
    head, _, body = raw.partition(b"\n")
    return head + b"\n" + comment + body if body else comment + raw

def _subset_check(root) -> dict:
    header = root.find("FileHeader")
    rev = None
    if header is not None:
        try:
            rev = (int(header.get("revMajor", "0")),
                   int(header.get("revMinor", "0")))
        except ValueError:
            rev = None
    from .xosc_validation import ALLOWED
    outside = sorted({el.tag for el in root.iter()} - ALLOWED)
    passed = rev == (OSC_REV_MAJOR, OSC_REV_MINOR) and not outside
    detail = f"rev={rev}" + (f" 子集外元素={outside}" if outside else "")
    return {"name": "osc-1.0-subset", "passed": passed, "detail": detail}

def validate_xosc(raw: bytes) -> dict:
    """Structural + 1.0-subset validation always; esmini when configured."""
    checks = []
    try:
        root = ET.fromstring(raw)
        checks.append({"name": "xml-parse", "passed": True})
    except ET.ParseError as exc:
        return {"contract": PIPELINE_CONTRACT, "passed": False,
                "checks": [{"name": "xml-parse", "passed": False,
                            "detail": str(exc)}],
                "esmini": {"status": "not-run"}}
    checks.append({"name": "root-openscenario",
                   "passed": root.tag == "OpenSCENARIO"})
    checks.append(_subset_check(root))
    checks.append({"name": "storyboard",
                   "passed": root.find("Storyboard") is not None})
    logic = root.find("./RoadNetwork/LogicFile")
    checks.append({"name": "road-network-ref",
                   "passed": bool(logic is not None and logic.get("filepath")),
                   "detail": logic.get("filepath") if logic is not None else None})
    from .xosc_validation import validate_xosc as standard_validate
    standard = standard_validate(raw)
    structural = all(c["passed"] for c in checks) and standard["structuralPassed"]
    return {"contract": PIPELINE_CONTRACT,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "structuralPassed": structural, "xsdPassed": standard["xsdPassed"],
            "checks": checks + standard["checks"], "xsd": standard["xsd"],
            "esmini": {"status": "not-run", "passed": None,
                       "detail": "请从主平台不可变版本提交离线校验作业"},
            "scenarioRunner": {"status": "not-run", "passed": None},
            "passed": False, "fullyValidated": False, "engineVerified": False}


def execute_xosc(raw: bytes, timeout: float = 300) -> dict:
    """Historical pure API: never launch a second CARLA world writer."""
    return {"contract": PIPELINE_CONTRACT, "status": "blocked", "passed": False,
            "engineVerified": False,
            "detail": "正式执行须通过测试任务冻结与仿真运行时租约，禁止直接启动ScenarioRunner"}


def validate_xodr(raw: bytes) -> dict:
    """Offline road validation: geometry continuity, lanes, junction refs,
    lane friction material. Engine loading is not claimed."""
    from .road_templates import validate_road_xodr
    result = validate_road_xodr(raw)
    result["pipeline"] = PIPELINE_CONTRACT
    return result
