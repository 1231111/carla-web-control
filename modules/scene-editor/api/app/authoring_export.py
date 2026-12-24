"""Strict SceneDocument -> OpenSCENARIO 1.0 package compiler.

This compiler only accepts fields with an explicit standardDefinition. It never
fills vehicle geometry, performance, weather or behavior values with defaults.
"""
from __future__ import annotations

import hashlib, io, json, math, re, tempfile, zipfile
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET

from scenariogeneration import xosc

from .schemas import ActorAsset, SceneDocument
from .pipeline import OSC_REV_MAJOR, OSC_REV_MINOR, _gen_lock
from .vehicle_dynamics_routes import config_digest, native_config, DynamicsFailure

CONTRACT = "aw-hil.authoring-export/1"
MAX_PACKAGE = 512 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_ASSET = 128 * 1024 * 1024
# Asset capacity grows without increasing XML/JSON/CSV limits.
MAX_UNCOMPRESSED = 512 * 1024 * 1024
MAX_MEMBERS = 3 * 4096 + 5
ID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")
MAPPING_BOUNDARIES = [
    "CARLA blueprint and native dynamics remain exact sidecar references; esmini does not apply CARLA physics",
    "roadState/timeOfDay/lighting labels are retained in document.json; explicit standard environment fields define OSC weather",
    "modelToVehicle transforms and asset sources remain in exact asset metadata; no CARLA import is performed",
]


class ExportFailure(Exception):
    def __init__(self, code, message, field=None):
        super().__init__(message); self.code, self.field = code, field


def _json(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("duplicate key")
            value[key] = item
        return value
    try:
        return json.loads(raw, object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-finite number")))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ExportFailure("package-readback-failed", "包内JSON无效、重复字段或含非有限数值") from exc


def _name(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ExportFailure("invalid-actor-id", "Actor 编号不符合导出身份规则")
    # Hex encoding is reversible and cannot collide across punctuation variants.
    return "actor_" + value.encode("utf-8").hex()


def _definition(row, actor):
    definition = row.get("standardDefinition") or row.get("config", {}).get("standardDefinition")
    if not isinstance(definition, dict):
        raise ExportFailure("missing-standard-definition", "资产缺少标准车辆/Actor导出定义，禁止猜测几何", actor.id)
    if definition.get("schemaVersion") != "aw-hil.standard-vehicle-definition/1":
        raise ExportFailure("invalid-standard-definition", "标准导出定义版本不受支持", actor.id)
    return definition


def _num(value, field):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ExportFailure("missing-standard-definition", f"标准导出字段 {field} 不是有限数字", field)
    return float(value)


def _vehicle(actor, row):
    definition = _definition(row, actor)
    category = definition.get("vehicleCategory")
    categories = {"car": xosc.VehicleCategory.car, "van": xosc.VehicleCategory.van,
                  "truck": xosc.VehicleCategory.truck, "trailer": xosc.VehicleCategory.trailer,
                  "semitrailer": xosc.VehicleCategory.semitrailer, "bus": xosc.VehicleCategory.bus,
                  "motorbike": xosc.VehicleCategory.motorbike, "bicycle": xosc.VehicleCategory.bicycle,
                  "train": xosc.VehicleCategory.train, "tram": xosc.VehicleCategory.tram}
    if category not in categories: raise ExportFailure("missing-standard-definition", "车辆类别没有受支持的 XOSC 1.0 映射", actor.id)
    axles, perf = definition.get("axles"), definition.get("performance")
    if not isinstance(axles, dict) or not isinstance(perf, dict):
        raise ExportFailure("missing-standard-definition", "车辆缺少 Axles 或 Performance 标准定义", actor.id)
    def axle(key):
        value = axles.get(key)
        if not isinstance(value, dict): raise ExportFailure("missing-standard-definition", f"缺少{key}轴定义", actor.id)
        return xosc.Axle(_num(value.get("maxSteeringRad"), f"axles.{key}.maxSteeringRad"),
                         _num(value.get("wheelDiameter"), f"axles.{key}.wheelDiameter"),
                         _num(value.get("trackWidth"), f"axles.{key}.trackWidth"),
                         _num(value.get("positionX"), f"axles.{key}.positionX"),
                         _num(value.get("positionZ"), f"axles.{key}.positionZ"))
    bbox = definition.get("boundingBox") or {}; dims = bbox.get("dimensions") or {}; center = bbox.get("center") or {}
    box = xosc.BoundingBox(_num(dims.get("widthM"), "boundingBox.dimensions.widthM"),
                           _num(dims.get("lengthM"), "boundingBox.dimensions.lengthM"),
                           _num(dims.get("heightM"), "boundingBox.dimensions.heightM"),
                           _num(center.get("x"), "boundingBox.center.x"), _num(center.get("y"), "boundingBox.center.y"),
                           _num(center.get("z"), "boundingBox.center.z"))
    for key in ("maxSpeedMps", "maxAccelerationMps2", "maxDecelerationMps2"): _num(perf.get(key), f"performance.{key}")
    return xosc.Vehicle(_name(actor.id), categories[category], box, axle("front"), axle("rear"),
                        _num(perf["maxSpeedMps"], "performance.maxSpeedMps"),
                        _num(perf["maxAccelerationMps2"], "performance.maxAccelerationMps2"),
                        _num(perf["maxDecelerationMps2"], "performance.maxDecelerationMps2"))


def _condition(trigger, actor_name, names, predecessor=None):
    comparison = {"at-least": (xosc.Rule.greaterThan, xosc.Rule.equalTo),
                  "at-most": (xosc.Rule.lessThan, xosc.Rule.equalTo)}[trigger.comparison]
    result = xosc.Trigger("start")
    for rule in comparison:
        if trigger.type == "time": cond = xosc.SimulationTimeCondition(trigger.value, rule)
        elif trigger.type == "speed": cond = xosc.SpeedCondition(trigger.value, rule)
        elif trigger.type == "distance":
            raise ExportFailure("distance-semantics-incomplete",
                "距离触发尚未定义参考点、空间投影及包围盒间距规则，禁止猜测中心或外壳距离", actor_name)
        else: raise ExportFailure("unsupported-trigger", "未知触发器类型", actor_name)
        if trigger.type in ("distance", "speed"):
            wrapped = xosc.EntityTrigger("trigger", 0, xosc.ConditionEdge.none, cond, actor_name)
        else:
            wrapped = xosc.ValueTrigger("trigger", 0, xosc.ConditionEdge.none, cond)
        group = xosc.ConditionGroup(); group.add_condition(wrapped)
        if predecessor is not None:
            # The document's array is ordered.  Every inclusive-trigger OR
            # group must also require completion of the preceding action.
            group.add_condition(xosc.ValueTrigger(
                "previous-completed", 0, xosc.ConditionEdge.none,
                xosc.StoryboardElementStateCondition(
                    xosc.StoryboardElementType.event, predecessor,
                    xosc.StoryboardElementState.completeState)))
        result.add_conditiongroup(group)
    return result


def compile_document(document: SceneDocument, assets: dict[str, dict], road: bytes, *, source_rows: dict | None = None):
    # scenariogeneration stores its version in VersionBase, process-wide.
    with _gen_lock:
        xosc.VersionBase().setVersion(OSC_REV_MAJOR, OSC_REV_MINOR)
        return _compile_document(document, assets, road, source_rows=source_rows)


def _compile_document(document: SceneDocument, assets: dict[str, dict], road: bytes, *, source_rows: dict | None = None):
    if document.script is not None:
        raise ExportFailure("script-semantics-not-mapped", "此版本的事件、停止线与判定尚未映射标准执行器，不能静默导出空剧本")
    if document.road.source != "opendrive": raise ExportFailure("builtin-road-original-missing", "只允许绑定可读回 OpenDRIVE 原件")
    names = {actor.id: _name(actor.id) for actor in document.actors}
    entities, init = xosc.Entities(), xosc.Init()
    actors = {}
    for actor in document.actors:
        if not actor.blueprintId:
            raise ExportFailure("engine-blueprint-missing", "候选尚未映射引擎蓝图，不能导出可执行标准场景", actor.id)
        row = assets.get(f"{actor.assetId}@{actor.assetVersion}")
        if not row: raise ExportFailure("asset-reference-missing", "精确资产尚未读回", actor.id)
        name = _name(actor.id); actors[actor.id] = name
        if actor.kind != "vehicle": raise ExportFailure("missing-standard-definition", "非车辆 Actor 的 XOSC 1.0 标准定义尚未接入", actor.id)
        entity = _vehicle(actor, row)
        entity.add_property("aw-hil.actorId", actor.id)
        entity.add_property("aw-hil.assetId", actor.assetId); entity.add_property("aw-hil.assetVersion", str(actor.assetVersion))
        entity.add_property("aw-hil.blueprintId", actor.blueprintId)
        if actor.dynamicsProfile is not None:
            entity.add_property("aw-hil.dynamicsProfile", json.dumps(actor.dynamicsProfile.model_dump(mode='json'), sort_keys=True, separators=(',',':')))
        entities.add_scenario_object(name, entity)
        init.add_init_action(name, xosc.TeleportAction(xosc.WorldPosition(actor.pose.x, actor.pose.y, actor.pose.z, math.radians(actor.pose.yawDeg))))
        init.add_init_action(name, xosc.AbsoluteSpeedAction(actor.speedMps,
            xosc.TransitionDynamics(xosc.DynamicsShapes.step, xosc.DynamicsDimension.time, 0)))
    story_events = []
    for actor in document.actors:
        predecessor = None
        if actor.route:
            if len(actor.route) < 2: raise ExportFailure("route-compiler-missing", "路线至少需要两个点", actor.id)
            route = xosc.Route(f"{_name(actor.id)}-route", False)
            for point in actor.route: route.add_waypoint(xosc.WorldPosition(point.x, point.y, point.z), xosc.RouteStrategy.shortest)
            init.add_init_action(_name(actor.id), xosc.AssignRouteAction(route))
        prior_time = -math.inf
        for behavior in actor.behaviors:
            if behavior.action not in ("set-speed", "stop"):
                raise ExportFailure("behavior-semantics-incomplete", f"行为 {behavior.action} 尚无无损 XOSC 1.0 映射", actor.id)
            if behavior.targetId is not None:
                raise ExportFailure("behavior-semantics-incomplete",
                    "变速或停车动作携带了另一对象目标，尚无明确执行语义，禁止忽略目标后导出", actor.id)
            if behavior.trigger.type == "time":
                if behavior.trigger.value < prior_time:
                    raise ExportFailure("behavior-order-ambiguous", "同一 Actor 的时间动作必须按非递减触发时刻编排，逆序动作拒绝导出", actor.id)
                prior_time = behavior.trigger.value
            if behavior.action == "set-speed":
                action = xosc.AbsoluteSpeedAction(behavior.speedMps, xosc.TransitionDynamics(xosc.DynamicsShapes.step, xosc.DynamicsDimension.time, 0))
            else:
                action = xosc.AbsoluteSpeedAction(0, xosc.TransitionDynamics(xosc.DynamicsShapes.step, xosc.DynamicsDimension.time, 0))
            trigger = _condition(behavior.trigger, _name(actor.id), names, predecessor)
            event_name = f"{_name(actor.id)}_{behavior.action}_{len(story_events)}"
            event = xosc.Event(event_name, xosc.Priority.overwrite)
            event.add_action("behavior", action); event.add_trigger(trigger); story_events.append((actor.id, event))
            predecessor = event_name
    env, standard = document.environment, document.environment.standardDefinition
    if standard is None: raise ExportFailure("environment-mapping-missing", "缺少标准环境定义，禁止固定日期、太阳强度和能见距离")
    if env.weather == 'dust' or env.fog is not None:
        raise ExportFailure("environment-mapping-missing", "扬尘或简化雾比例没有无损XOSC映射，请使用明确标准环境能见距离")
    # Keep descriptive labels in the sidecar; they must not conflict with an
    # explicitly supplied clock/solar definition or claim a second weather.
    stamp = __import__('datetime').datetime.fromisoformat(standard.dateTime)
    clouds = {key:getattr(xosc.CloudState,key) for key in ('skyOff','free','cloudy','overcast','rainy')}
    precip_types = {'dry':xosc.PrecipitationType.dry,'rain':xosc.PrecipitationType.rain,'snow':xosc.PrecipitationType.snow}
    environment = xosc.Environment("aw-hil", xosc.TimeOfDay(standard.animation, stamp.year, stamp.month, stamp.day, stamp.hour, stamp.minute, stamp.second),
        xosc.Weather(clouds[standard.cloudState], sun=xosc.Sun(standard.sun.intensityLux, standard.sun.azimuthRad, standard.sun.elevationRad),
            fog=xosc.Fog(standard.fogVisualRangeM), precipitation=xosc.Precipitation(precip_types[standard.precipitation.type],standard.precipitation.intensity)),
        xosc.RoadCondition(document.road.roadMu))
    init.add_global_action(xosc.EnvironmentAction(environment))
    stop_group = xosc.ConditionGroup(); stop_group.add_condition(xosc.ValueTrigger("end", 0, xosc.ConditionEdge.rising,
        xosc.SimulationTimeCondition(document.durationS, xosc.Rule.greaterThan)))
    stop = xosc.Trigger("stop"); stop.add_conditiongroup(stop_group)
    storyboard = xosc.StoryBoard(init, stop)
    if story_events:
        story = xosc.Story("aw-hil-behaviors")
        act = xosc.Act("aw-hil-act")
        for index, (actor_id, event) in enumerate(story_events):
            maneuver = xosc.Maneuver(f"{_name(actor_id)}-maneuver-{index}")
            maneuver.add_event(event)
            group = xosc.ManeuverGroup(f"{_name(actor_id)}-group-{index}")
            group.add_actor(_name(actor_id)); group.add_maneuver(maneuver)
            # Maneuver groups belong to StoryBoard through an Act in OSC 1.0;
            # each group is appended directly to the act's maneuver groups.
            act.add_maneuver_group(group)
        story.add_act(act); storyboard.add_story(story)
    scenario = xosc.Scenario(document.name, "aw-hil", xosc.ParameterDeclarations(), entities,
        storyboard, xosc.RoadNetwork("road.xodr"), xosc.Catalog(), osc_minor_version=0)
    raw = ET.tostring(scenario.get_element(), encoding="utf-8", xml_declaration=True)
    return raw


def _check_payload_budget(sizes):
    fixed_limits = {"scene.xosc": 4 * 1024 * 1024,
                    "road.xodr": 2 * 1024 * 1024,
                    "document.json": 4 * 1024 * 1024,
                    "manifest.json": MAX_FILE,
                    "validation/trajectory.csv": MAX_FILE}
    if len(sizes) > MAX_MEMBERS or sum(sizes.values()) > MAX_UNCOMPRESSED:
        raise ExportFailure("package-size-limit", "导出包成员数量或解压总字节超过约定预算")
    for name, size in sizes.items():
        limit = fixed_limits.get(name)
        if limit is None:
            if re.fullmatch(r"assets/[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}@[1-9][0-9]*\.glb", name):
                limit = MAX_ASSET
            elif re.fullmatch(r"(?:assets|dynamics)/[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}@[1-9][0-9]*\.json", name):
                limit = 1024 * 1024
        if limit is None or not 0 < size <= limit:
            raise ExportFailure("package-size-limit", "导出包成员名称或单件字节超过约定预算")


def package(document, xosc_bytes, road, assets, dynamics, *, asset_metadata=None, validation=None):
    files = {"scene.xosc": xosc_bytes, "road.xodr": road,
             "document.json": json.dumps(document.model_dump(mode="json",exclude_none=True), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()}
    for key, raw in assets.items(): files[f"assets/{key}.glb"] = raw
    for key, value in (asset_metadata or {}).items(): files[f"assets/{key}.json"] = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    for key, value in dynamics.items(): files[f"dynamics/{key}.json"] = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    validation = deepcopy(validation)
    if isinstance(validation, dict) and "csvText" in validation:
        text = validation.pop("csvText")
        if not isinstance(text, str):
            raise ExportFailure("invalid-validation-evidence", "逐帧校验证据不是UTF-8文本")
        csv_raw = text.encode("utf-8")
        if (not csv_raw or len(csv_raw) > 16 * 1024 * 1024
                or validation.get("csvBytes") != len(csv_raw)
                or validation.get("csvSha256") != hashlib.sha256(csv_raw).hexdigest()):
            raise ExportFailure("invalid-validation-evidence", "逐帧校验证据字节或摘要不符")
        files["validation/trajectory.csv"] = csv_raw
        validation["csvFile"] = "validation/trajectory.csv"
    manifest = {"contract": CONTRACT, "files": {name: {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()} for name, raw in files.items()},
                "validated": bool(validation and validation.get('passed') is True), "validation": validation,
                "actorNames": {actor.id:_name(actor.id) for actor in document.actors},
                "mappingBoundaries": MAPPING_BOUNDARIES,
                "engineVerified": False, "productionAccepted": False}
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode()
    _check_payload_budget({name: len(raw) for name, raw in files.items()})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, raw in files.items(): archive.writestr(name, raw)
    if len(out.getvalue()) > MAX_PACKAGE: raise ExportFailure("package-size-limit", "导出包超过 512 MiB")
    return out.getvalue(), manifest


def validate_xosc_bytes(raw: bytes):
    """Real ASAM XSD check plus independent scenariogeneration parse."""
    import scenariogeneration
    from lxml import etree as LXML
    schema_path = Path(scenariogeneration.__file__).resolve().parent.parent / "schemas" / "OpenSCENARIO_1_0.xsd"
    if not schema_path.is_file(): raise ExportFailure("xsd-not-configured", "缺少 ASAM OpenSCENARIO 1.0 XSD")
    parser = LXML.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = LXML.fromstring(raw, parser)
    schema = LXML.XMLSchema(LXML.parse(str(schema_path), parser))
    schema.assertValid(root)
    with tempfile.TemporaryDirectory(prefix="aw-hil-xosc-read-") as directory:
        source = Path(directory) / "scene.xosc"; source.write_bytes(raw)
        with _gen_lock:
            parsed = xosc.ParseOpenScenario(str(source))
        if parsed is None: raise ExportFailure("xosc-readback-failed", "标准文档复读为空")
    return {"xsdPassed": True, "parsed": True, "schemaSha256": hashlib.sha256(schema_path.read_bytes()).hexdigest()}


def _verify_manifest_semantics(manifest, document, xosc_bytes, road, archive):
    names = {actor.id: _name(actor.id) for actor in document.actors}
    validation = manifest.get("validation")
    if (type(manifest.get("validated")) is not bool
            or manifest.get("engineVerified") is not False
            or manifest.get("productionAccepted") is not False
            or manifest.get("actorNames") != names
            or manifest.get("mappingBoundaries") != MAPPING_BOUNDARIES
            or validation is not None and not isinstance(validation, dict)
            or manifest["validated"] != bool(validation and validation.get("passed") is True)):
        raise ExportFailure("package-readback-failed", "清单能力、Actor身份或校验标记不一致")
    if manifest["validated"]:
        if (validation.get("processSucceeded") is not True
                or validation.get("status") != "passed"
                or validation.get("durationS") != document.durationS
                or type(validation.get("simEndTime")) not in (int, float)
                or not math.isfinite(validation["simEndTime"])
                or validation["simEndTime"] < document.durationS
                or validation.get("xoscSha256") != hashlib.sha256(xosc_bytes).hexdigest()
                or validation.get("xodrSha256") != hashlib.sha256(road).hexdigest()
                or not isinstance(validation.get("entities"), dict)
                or set(validation["entities"]) != set(names.values())
                or validation.get("csvFile") != "validation/trajectory.csv"):
            raise ExportFailure("package-readback-failed", "清单实际校验证据与场景原件或完整时长不一致")
        csv_raw = archive.read(validation["csvFile"])
        if (len(csv_raw) != validation.get("csvBytes")
                or hashlib.sha256(csv_raw).hexdigest() != validation.get("csvSha256")):
            raise ExportFailure("package-readback-failed", "逐帧校验证据摘要不符")
        # Reparse the preserved bytes instead of trusting summary fields that
        # were serialized beside them in the manifest.
        from .esmini_runner import _csv_evidence
        with tempfile.TemporaryDirectory(prefix="aw-hil-evidence-read-") as directory:
            source = Path(directory) / "trajectory.csv"; source.write_bytes(csv_raw)
            evidence = _csv_evidence(source, list(names.values()), document.durationS)
        if any(validation.get(key) != evidence[key] for key in
               ("simEndTime", "rowCount", "entities", "csvSha256", "csvBytes")):
            raise ExportFailure("package-readback-failed", "逐帧证据与清单摘要独立复读不一致")
        for actor in document.actors:
            first = validation["entities"][names[actor.id]].get("first")
            expected = {"time": 0, "x": actor.pose.x, "y": actor.pose.y,
                        "z": actor.pose.z, "speedMps": actor.speedMps}
            if not isinstance(first, dict) or any(
                    type(first.get(key)) not in (int, float)
                    or not math.isfinite(first[key])
                    or not math.isclose(first[key], value, rel_tol=0, abs_tol=1e-3)
                    for key, value in expected.items()):
                raise ExportFailure("package-readback-failed", "实际运行首帧位姿或初速与制作文档不一致")
            heading = first.get("headingRad")
            if (type(heading) not in (int, float) or not math.isfinite(heading)
                    or abs(math.remainder(heading - math.radians(actor.pose.yawDeg), 2 * math.pi)) > 1e-3):
                raise ExportFailure("package-readback-failed", "实际运行首帧朝向与制作文档不一致")
        if any(actor.kind == "vehicle" and actor.dynamicsProfile is None for actor in document.actors):
            raise ExportFailure("package-readback-failed", "已校验车辆缺少动力学精确引用")


def _verify_dynamics(profile, reference, blueprint):
    try:
        settings = native_config(profile.get("config"))
        digest = config_digest(profile["config"])
    except (DynamicsFailure, ValueError, TypeError, KeyError) as exc:
        raise ExportFailure("package-readback-failed", "动力学旁车配置无效") from exc
    if (profile.get("resourceId") != reference.resourceId
            or profile.get("resourceType") != reference.resourceType
            or type(profile.get("resourceVersion")) is not int
            or profile["resourceVersion"] != reference.resourceVersion
            or profile.get("blueprintId") != blueprint
            or settings.get("blueprintId") != blueprint
            or profile.get("sha256") != digest):
        raise ExportFailure("package-readback-failed", "动力学精确身份、版本、蓝图或配置摘要不符")


def verify_package(blob):
    """Reopen archive and verify every payload digest, exact references and XML."""
    if not isinstance(blob, bytes) or len(blob) > MAX_PACKAGE:
        raise ExportFailure("package-size-limit", "导出包超过 512 MiB")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        if len(archive.namelist()) != len(set(archive.namelist())): raise ExportFailure("package-readback-failed", "包内成员重复")
        # Inspect the central directory before inflating any JSON, GLB or CSV.
        # A tiny compressed archive must not bypass the original byte budgets.
        _check_payload_budget({item.filename: item.file_size for item in archive.infolist()})
        if any(item.flag_bits & 1 or item.is_dir() for item in archive.infolist()):
            raise ExportFailure("package-readback-failed", "导出包不接受加密成员或目录")
        try:
            manifest = _json(archive.read("manifest.json"))
        except (KeyError, ValueError, UnicodeError, TypeError) as exc:
            raise ExportFailure("package-readback-failed", "导出清单不是有效JSON") from exc
        if (not isinstance(manifest, dict) or manifest.get("contract") != CONTRACT
                or not isinstance(manifest.get("files"), dict)):
            raise ExportFailure("package-readback-failed", "导出清单版本或成员摘要不符")
        expected = set(manifest["files"]) | {"manifest.json"}
        if "manifest.json" in manifest["files"]:
            raise ExportFailure("package-readback-failed", "清单不能把自身作为载荷成员")
        if set(archive.namelist()) != expected: raise ExportFailure("package-readback-failed", "导出包成员与清单不一致")
        for name, receipt in manifest["files"].items():
            if (not isinstance(name, str) or not isinstance(receipt, dict)
                    or name.startswith('/') or '..' in name.split('/')
                    or not isinstance(receipt.get("bytes"), int)
                    or not isinstance(receipt.get("sha256"), str)
                    or len(receipt["sha256"]) != 64):
                raise ExportFailure("package-readback-failed", "包内成员摘要格式或路径越界")
            raw = archive.read(name)
            if len(raw) != receipt.get("bytes") or hashlib.sha256(raw).hexdigest() != receipt.get("sha256"):
                raise ExportFailure("package-readback-failed", "包内字节摘要与清单不符")
        document = SceneDocument.model_validate(_json(archive.read("document.json")))
        payloads = {"scene.xosc", "road.xodr", "document.json"}
        for actor in document.actors:
            payloads.update({f"assets/{actor.assetId}@{actor.assetVersion}.json",
                             f"assets/{actor.assetId}@{actor.assetVersion}.glb"})
            if actor.dynamicsProfile:
                ref = actor.dynamicsProfile
                payloads.add(f"dynamics/{ref.resourceId}@{ref.resourceVersion}.json")
        validation = manifest.get("validation")
        if isinstance(validation, dict) and validation.get("csvFile") == "validation/trajectory.csv":
            payloads.add("validation/trajectory.csv")
        if set(manifest["files"]) != payloads:
            raise ExportFailure("package-readback-failed", "包内文件不完全对应制作文档的精确引用")
        road = archive.read("road.xodr")
        if hashlib.sha256(road).hexdigest() != document.road.fileSha256: raise ExportFailure("package-readback-failed", "路网原件与文档不符")
        raw = archive.read("scene.xosc"); checks = validate_xosc_bytes(raw)
        _verify_manifest_semantics(manifest, document, raw, road, archive)
        root = ET.fromstring(raw)
        logic = root.find('./RoadNetwork/LogicFile')
        if logic is None or logic.get('filepath')!='road.xodr': raise ExportFailure('package-readback-failed','标准场景路网引用不符')
        if len(root.findall('./Entities/ScenarioObject'))!=len(document.actors): raise ExportFailure('package-readback-failed','导出Actor数量不符')
        for actor in document.actors:
            name=_name(actor.id)
            entity=root.find(f"./Entities/ScenarioObject[@name='{name}']")
            if entity is None: raise ExportFailure('package-readback-failed','导出Actor身份丢失')
            metadata_name=f'assets/{actor.assetId}@{actor.assetVersion}.json'
            try:
                metadata=ActorAsset.model_validate(_json(archive.read(metadata_name))).model_dump(mode='json',exclude_none=True)
            except (ValueError, TypeError) as exc:
                raise ExportFailure('package-readback-failed','资产metadata未通过完整唯一制作契约') from exc
            if (metadata.get('assetId')!=actor.assetId or metadata.get('version')!=actor.assetVersion
                    or metadata.get('blueprintId')!=actor.blueprintId or metadata.get('kind')!=actor.kind
                    or metadata.get('dynamicsProfile') != (actor.dynamicsProfile.model_dump(mode='json') if actor.dynamicsProfile else None)):
                raise ExportFailure('package-readback-failed','资产metadata与Actor精确引用不符')
            asset_raw=archive.read(f'assets/{actor.assetId}@{actor.assetVersion}.glb')
            if (len(asset_raw) < 12 or asset_raw[:4] != b'glTF'
                    or int.from_bytes(asset_raw[4:8], 'little') != 2
                    or int.from_bytes(asset_raw[8:12], 'little') != len(asset_raw)):
                raise ExportFailure('package-readback-failed','资产原件不是完整GLB')
            if hashlib.sha256(asset_raw).hexdigest()!=(metadata.get('source')or{}).get('sha256'):
                raise ExportFailure('package-readback-failed','资产原件与metadata摘要不符')
            position=root.find(f"./Storyboard/Init/Actions/Private[@entityRef='{name}']/PrivateAction/TeleportAction/Position/WorldPosition")
            if position is None or any(not math.isclose(float(position.get(k,'nan')),v,abs_tol=1e-9) for k,v in {'x':actor.pose.x,'y':actor.pose.y,'z':actor.pose.z,'h':math.radians(actor.pose.yawDeg)}.items()):
                raise ExportFailure('package-readback-failed','Actor初始位姿或角度复读不一致')
            speed=root.find(f"./Storyboard/Init/Actions/Private[@entityRef='{name}']/PrivateAction/LongitudinalAction/SpeedAction/SpeedActionTarget/AbsoluteTargetSpeed")
            if speed is None or not math.isclose(float(speed.get('value','nan')),actor.speedMps,abs_tol=1e-9): raise ExportFailure('package-readback-failed','Actor初速复读不一致')
            route=root.findall(f"./Storyboard/Init/Actions/Private[@entityRef='{name}']/PrivateAction/RoutingAction/AssignRouteAction/Route/Waypoint")
            if len(route)!=len(actor.route): raise ExportFailure('package-readback-failed','Actor空间路线点数不一致')
            for element,point in zip(route,actor.route):
                pos=element.find('./Position/WorldPosition')
                if pos is None or any(not math.isclose(float(pos.get(k,'nan')),getattr(point,k),abs_tol=1e-9) for k in ('x','y','z')): raise ExportFailure('package-readback-failed','Actor路线坐标不一致')
            if actor.dynamicsProfile:
                profile=_json(archive.read(f'dynamics/{actor.dynamicsProfile.resourceId}@{actor.dynamicsProfile.resourceVersion}.json'))
                if metadata.get('dynamicsProfile') != actor.dynamicsProfile.model_dump(mode='json'):
                    raise ExportFailure('package-readback-failed','资产metadata动力学引用与Actor不符')
                _verify_dynamics(profile, actor.dynamicsProfile, actor.blueprintId)
        # Regenerate from independently read JSON metadata, then compare the
        # semantically significant XML tree after removing timestamp only.
        metadata={f'{actor.assetId}@{actor.assetVersion}':_json(archive.read(f'assets/{actor.assetId}@{actor.assetVersion}.json')) for actor in document.actors}
        expected=ET.fromstring(compile_document(document,metadata,road))
        for tree in (root,expected):
            header=tree.find('FileHeader')
            if header is not None: header.attrib.pop('date',None)
        if ET.tostring(root)!=ET.tostring(expected): raise ExportFailure('package-readback-failed','XOSC语义与完整文档独立复读不一致')
        return {**checks, "manifest": manifest, "document": document.model_dump(mode="json", exclude_none=True)}
