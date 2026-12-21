"""B productization route: self canvas -> generate -> validate -> execute.

Route (user selected 2026-12-18; drawtonomy body is not open source and
Truevision free tier is non-commercial, neither enters the delivery chain):
- Edit: self-developed web canvas (apps/scene-editor), own code.
- Generate: scenariogeneration (MPL-2.0) emits OpenSCENARIO locked to the
  1.0 subset ScenarioRunner implements; elements outside the subset are
  rejected by the subset guard, never silently dropped.
- Validate: esmini (MPL-2.0), invoked only when ESMINI_BIN is configured
  and executable; otherwise validation reports not-configured, never pass.
- Execute: CARLA ScenarioRunner (MIT; CARLA 1.0 uses its ue58-dev branch),
  invoked only when SCENARIO_RUNNER_CMD is configured; otherwise execution
  is refused with an explicit not-configured error. No fake runs.
- Road editing: interface reserved (.xodr validation only).
"""
from __future__ import annotations
import hashlib, os, re, shutil, subprocess, tempfile, threading
from pathlib import Path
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
     "note": "配置 ESMINI_BIN 后真校验，未配置明确未接入"},
    {"stage": "execute", "tool": "CARLA ScenarioRunner", "license": "MIT",
     "output": "CARLA 内执行与判定", "status": "env-gated",
     "note": "配置 SCENARIO_RUNNER_CMD 后真执行；CARLA 1.0 用 ue58-dev 分支"},
    {"stage": "road-edit", "tool": "待选型（GPL 隔离部署）",
     "license": "待核实", "output": "OpenDRIVE .xodr",
     "status": "interface-reserved", "note": "仅预留 .xodr 校验接口，未嵌入编辑器"},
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
    outside = sorted({el.tag for el in root.iter()} - OSC_1_0_SUBSET)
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
    esmini_bin = os.environ.get("ESMINI_BIN", "")
    if esmini_bin and (shutil.which(esmini_bin) or Path(esmini_bin).is_file()):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "scene.xosc"
            p.write_bytes(raw)
            try:
                r = subprocess.run([esmini_bin, "--osc", str(p), "--headless"],
                                   capture_output=True, text=True, timeout=60)
                esmini = {"status": "ran", "exitCode": r.returncode,
                          "passed": r.returncode == 0,
                          "stderrTail": r.stderr[-500:]}
            except (OSError, subprocess.TimeoutExpired) as exc:
                esmini = {"status": "error", "passed": False,
                          "detail": str(exc)}
    else:
        esmini = {"status": "not-configured", "passed": None,
                  "detail": "ESMINI_BIN 未配置，esmini 校验未接入，不计通过"}
    structural = all(c["passed"] for c in checks)
    return {"contract": PIPELINE_CONTRACT,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "structuralPassed": structural, "checks": checks,
            "esmini": esmini,
            "passed": structural and esmini.get("passed") is True,
            "fullyValidated": esmini.get("status") == "ran"}

def execute_xosc(raw: bytes, timeout: float = 300) -> dict:
    """ScenarioRunner execution; refuse explicitly when not configured."""
    subset = validate_xosc(raw)
    if not subset["structuralPassed"]:
        return {"contract": PIPELINE_CONTRACT, "status": "rejected",
                "detail": "未通过 1.0 子集守卫，拒绝执行",
                "checks": subset["checks"]}
    cmd = os.environ.get("SCENARIO_RUNNER_CMD", "").strip()
    if not cmd:
        return {"contract": PIPELINE_CONTRACT, "status": "not-configured",
                "detail": "SCENARIO_RUNNER_CMD 未配置，ScenarioRunner 执行未接入，未伪造运行"}
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "scene.xosc"
        p.write_bytes(raw)
        try:
            r = subprocess.run(cmd.split() + ["--openscenario", str(p)],
                               capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"contract": PIPELINE_CONTRACT, "status": "error",
                    "detail": str(exc)}
        return {"contract": PIPELINE_CONTRACT, "status": "ran",
                "exitCode": r.returncode, "passed": r.returncode == 0,
                "stdoutTail": r.stdout[-1000:],
                "stderrTail": r.stderr[-1000:],
                "sha256": hashlib.sha256(raw).hexdigest()}

def validate_xodr(raw: bytes) -> dict:
    """Reserved road-edit interface: structural .xodr check only."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return {"contract": PIPELINE_CONTRACT, "passed": False,
                "detail": str(exc), "editorStatus": "interface-reserved"}
    roads = len(root.findall("road"))
    return {"contract": PIPELINE_CONTRACT,
            "passed": root.tag == "OpenDRIVE" and roads > 0,
            "roads": roads, "sha256": hashlib.sha256(raw).hexdigest(),
            "editorStatus": "interface-reserved",
            "detail": "道路编辑器未嵌入，仅校验接口"}
