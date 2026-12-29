"""Platform-owned immutable authoring execution closure and receipt checks.

Consumes published wire contracts and the platform's sole asset/source stores.
No editor source import, CARLA client, second scene store or inferred model
approval is allowed here. A source GLB and a blueprint name are insufficient:
the exact asset version must carry server-owned engine binding evidence.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import math
import re
import uuid
import xml.etree.ElementTree as ET

from modules.platform.modules.scenarios.api.ports import authoring_document_v1 as _port_scenarios_authoring_document_v1
read_document = _port_scenarios_authoring_document_v1.read_document
canonical_sha256 = _port_scenarios_authoring_document_v1.canonical_sha256
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import ActorAsset, AUTHORING_SOURCE
from modules.platform.modules.resource_library.api.ports import actor_asset_frames as _port_resource_library_actor_asset_frames
validate_asset_frame = _port_resource_library_actor_asset_frames.validate_frame
from modules.platform.modules.resource_library.api.ports import actor_assets as _port_resource_library_actor_assets
resolve_vehicle_dynamics = _port_resource_library_actor_assets.resolve_vehicle_dynamics
freeze_vehicle_dynamics = _port_resource_library_actor_assets.freeze_vehicle_dynamics
validate_carla_content = _port_resource_library_actor_assets.validate_carla_content
AssetError = _port_resource_library_actor_assets.AssetError
from modules.platform.modules.resource_library.api.ports import actor_asset_reviews as _port_resource_library_actor_asset_reviews
validate_engine_binding = _port_resource_library_actor_asset_reviews.validate_engine_binding
from modules.platform.modules.resource_library.contracts.dynamics_contract import validate_profile
from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import ENGINE_PLAN_SCHEMA as SCHEMA, MAX_PLAN_BYTES, AUTHORING_SUPPORT as SUPPORT, AUTHORING_TOLERANCES as TOLERANCES, SEGMENTED_AUTHORING_SUPPORT, canonical_plan as canonical, plan_hash, validate_authoring_plan as validate_authoring_plan_v1
from modules.platform.modules.tasks.contracts.authoring_run_contract_v2 import ENGINE_PLAN_SCHEMA as SCRIPT_SCHEMA, SCRIPT_AUTHORING_SUPPORT, SCRIPT_SEGMENTED_AUTHORING_SUPPORT, SCRIPT_TEMPLATES, SCRIPT_ACTIONS, validate_authoring_plan as validate_authoring_plan_v2
from modules.platform.modules.tasks.domain.authoring_road_material_binding import build_road_material_index

MAX_ROAD_BYTES = 2 * 1024 * 1024
SHA = re.compile(r"^[0-9a-f]{64}$")


def is_authoring(snapshot):
    return isinstance(snapshot, dict) and (snapshot.get("metadata") or {}).get("source") == AUTHORING_SOURCE


def _require(value, message):
    if not value:
        raise ValueError(message)


def _engine_binding(value, config):
    return validate_engine_binding(value, config)


def authoring_blocker(error):
    """Public, actionable diagnosis of a failed authoritative closure check.

    This is presentation of the existing server validation, never a second
    engine approval or a client-supplied readiness flag.
    """
    message = str(error)
    code = message.split("：", 1)[0].split(":", 1)[0]
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,80}", code):
        code = "authoring_closure_incomplete"
    field, step = "scene", "核对已发布场景的完整文档、道路原件和精确资产版本后重新检查；本次未冻结任务。"
    if code.startswith("road_marking"):
        field, step = "document.actors.kind", "路面标线原生运行尚未接入；保留本制作版本。请在新版本中明确移除标线及依赖它的判定，或待标线原生语义经验证后再发布，禁止静默忽略。"
    elif code.startswith("engine_"):
        field, step = "assets.nativeQualification", "由资产维护者为同一资产 ID、精确版本及原件完成 CARLA 内容包、唯一蓝图、生成/控制/碰撞或灯态回读与清理资格验证。禁止用官方相似模型或客户端 engineVerified 替代。"
    elif code.startswith("quality_"):
        field, step = "assets.qualityReview", "先完成该精确资产版本的来源、坐标和质量审核；质量审核不代替 CARLA 原生资格。"
    elif code.startswith("authoring_road"):
        field, step = "document.road", "重新读取场景绑定的同一 SHA-256 OpenDRIVE 原件并核对材料；不要改写已发布版本。"
    elif code == "native_weather_missing":
        field, step = "document.environment.nativeWeather", "在新制作版本填写有来源、与目标 CARLA 版本一致的原生天气参数后重新发布。"
    elif code == "native_weather_edit_not_integrated":
        field, step = "document.environment.nativeWeather", "原生编辑运行当前只验证并保持目录天气默认值；保留此手动天气制作版本，请在新版本中显式绑定原生回读天气，或待原生天气写入/回读/恢复能力验证后再运行。"
    elif code == "native_vut_double_control":
        field, step = "document.actors.route", "被测主车只由被测对象决策执行。请保留此制作版本，在新版本移除主车剧本/行为/Actor自动路线，将导航点显式填入任务route输入后重新发布冻结；NPC路线与触发保持独立。"
    elif code.startswith("native_dynamics"):
        field, step = "document.actors.dynamicsProfile", "核对车辆蓝图、动力学档案编号及精确版本、目标CARLA版本和登记摘要；保存新的场景版本后重新预检，不使用最新档案替代旧引用。"
    elif code.startswith("native_"):
        field, step = "document.provenance", "重新读取完整原生目录，显式绑定相同地图、资产、原生世界和配置并保存发布新版本；不得改写旧任务或借用自制资产编号。"
    elif code.startswith("authoring_support") or code == "script_runtime_unverified":
        field, step = "document.script", "核对原生支持范围；未接入的对象、动作和依赖判定需明确阻断，不得替换或静默删除。"
    return {"code": code, "field": field, "message": message, "nextStep": step, "blocking": True}


def _support(document):
    scripted = document.script is not None
    _require(not scripted or document.script.template in SCRIPT_TEMPLATES,
             "script_runtime_unverified：剧本模板未在版本化原生支持域中声明")
    _require(document.road.source == "opendrive", "authoring_support：正式制作运行需要权威OpenDRIVE原件")
    environment = document.environment.model_dump(mode="json", exclude_none=True)
    _require(type(environment.get("nativeWeather")) is dict,
             "native_weather_missing：缺少有来源的CARLA原生天气参数，不能将OSC参数冒充生效")
    support = SCRIPT_AUTHORING_SUPPORT if scripted else SUPPORT
    for actor in document.actors:
        _require(actor.kind != "road-marking",
                 f"road_marking_runtime_not_integrated：对象{actor.id}的路面标线原生语义未接入；相关判定不能执行")
        native_binding = getattr(actor, "nativeBinding", None)
        if native_binding is not None:
            _require(actor.kind == "traffic-light" and native_binding.opendriveSha256 == document.road.fileSha256,
                     "authoring_native_binding：借用灯必须绑定同一冻结道路原件")
        _require(actor.kind in support["actorKinds"], f"authoring_support：对象{actor.id}的种类未接入")
        if scripted:
            _require(not actor.behaviors, f"authoring_support：剧本参与者{actor.id}不能同时保留旧行为源")
            continue
        for index, behavior in enumerate(actor.behaviors):
            _require(behavior.action in SUPPORT["actions"] and behavior.targetId is None
                     and behavior.trigger.type in SUPPORT["triggers"],
                     f"authoring_support：对象{actor.id}动作{index + 1}未接入，禁止忽略")
    if scripted:
        for event in document.script.events:
            _require(event.action.type in SCRIPT_ACTIONS, "authoring_support：剧本动作未接入原生运行")


def freeze_native_editor_plan(scene, registry, native_source):
    """Reuse the native runtime for this exact published editor snapshot.

    Native refs have independent provenance. Custom refs retain every original
    registry/quality/engine/content gate and can never inherit native defaults.
    """
    from modules.platform.modules.scenarios.contracts.official_scene_contract import (
        validate_native_editor_document, build_editor_official_scene_plan)
    _require(type(native_source) is dict,"native_source_missing：正式冻结需要服务器新鲜读取完整原生目录")
    snapshot=scene.get("snapshot")
    _require(is_authoring(snapshot) and scene.get("versionId") and scene.get("scenarioId")==snapshot.get("sceneId")
             and scene.get("snapshotHash")==plan_hash(snapshot), "authoring_version：需要原编辑场景的不可变版本和完整快照摘要")
    document=read_document(snapshot).model_dump(mode="json",exclude_none=True)
    # Marking cannot be silently dropped by either native/custom classification.
    for actor in document["actors"]:
        _require(actor["kind"]!="road-marking",
                 f"road_marking_runtime_not_integrated：对象{actor['id']}的路面标线原生语义未接入；相关判定不能执行")
        if actor["role"]=="ego":
            scripted=any(event["actorId"]==actor["id"] for event in document.get("script",{}).get("events",[]))
            _require(not actor.get("route") and not actor.get("behaviors") and not scripted,
                     "native_vut_double_control：被测主车不能同时由Actor自动路线、行为或剧本控制；导航须作为任务route输入")
    refs=validate_native_editor_document(document,native_source,custom_asset_ids=registry.registered_asset_ids())
    try:
        registry.validate_scene(snapshot,require_frame=True,verify_files=True,native_source=native_source)
        for actor in refs["customActors"]:
            row=registry.get(actor["assetId"],actor["assetVersion"])
            registry.require_quality_review(row)
            config=row["config"]
            binding=_engine_binding(row.get("engineAssetBinding"),config)
            try:validate_carla_content(row.get("carlaContent"),config,binding,row.get("qualityReview"))
            except (ValueError,TypeError,KeyError) as exc:
                raise ValueError("engine_asset_content_missing：自制资产正式运行需要同版本原生包和生成/控制/碰撞或灯态资格") from exc
            original=registry.files.read(config["source"]["sha256"])
            _require(sha256(original).hexdigest()==config["source"]["sha256"],"authoring_asset：自制资产原件摘要不符")
    except AssetError as exc:raise ValueError(str(exc)) from exc
    _require(not refs["customActors"],
             "engine_mixed_runtime_not_integrated：自制与原生混合运行适配未接入；禁止用原生蓝图替代已登记自制资产")
    _require(document["environment"]["nativeWeather"]["parameters"]==native_source["weather"],
             "native_weather_edit_not_integrated：原生编辑运行尚未接入手动天气写入/回读/恢复；制作参数已保留但不能宣称生效")
    dynamics = {}
    for actor in refs["nativeActors"]:
        reference = actor.get("dynamicsProfile")
        if reference is not None:
            try:
                row = freeze_vehicle_dynamics(registry.resources, reference, actor["blueprintId"])
            except (AssetError, ValueError) as exc:
                raise ValueError("native_dynamics_invalid：" + str(exc)) from exc
            dynamics[(row["resourceId"], row["resourceVersion"])] = row
    return build_editor_official_scene_plan(scene["scenarioId"],scene["versionId"],document,native_source,
                                           custom_asset_ids=registry.registered_asset_ids(),
                                           dynamics=list(dynamics.values()) if dynamics else None)


def freeze_authoring_plan(scene, registry, source_files, resources):
    snapshot = scene.get("snapshot")
    if not is_authoring(snapshot):
        return None
    _require(scene.get("versionId") and scene.get("scenarioId") == snapshot.get("sceneId")
             and scene.get("snapshotHash") == plan_hash(snapshot), "authoring_version：需要一致的不可变场景版本和原件摘要")
    document = read_document(snapshot)
    _support(document)
    try:
        registry.validate_scene(snapshot, require_frame=True, verify_files=True)
    except AssetError as exc:
        raise ValueError(str(exc)) from exc
    doc = document.model_dump(mode="json", exclude_none=True)
    road = doc["road"]
    raw = source_files.open_drive_for_load(road["sourceFileId"])
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_ROAD_BYTES
             and sha256(raw).hexdigest() == road["fileSha256"], "authoring_road：道路原件缺失、超限或摘要不符")
    assets, dynamics, bindings, seen, seen_dyn = [], [], [], {}, {}
    for actor in document.actors:
        key = (actor.assetId, actor.assetVersion)
        if key not in seen:
            row = registry.get(*key)
            config = ActorAsset.model_validate(row["config"]).model_dump(mode="json", exclude_none=True)
            _require(row["status"] == "active" and config["assetId"] == actor.assetId
                     and config["version"] == actor.assetVersion and config["kind"] == actor.kind
                     and config["blueprintId"] == actor.blueprintId, "authoring_asset：资产精确版本、种类或蓝图不符")
            # Human quality and native engine approval are independent gates.
            # The plan's established native binding wire format stays frozen.
            try:
                registry.require_quality_review(row)
            except AssetError as exc:
                raise ValueError(str(exc)) from exc
            binding = _engine_binding(row.get("engineAssetBinding"), config)
            try:
                validate_carla_content(row.get("carlaContent"), config, binding, row.get("qualityReview"))
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError("engine_asset_content_missing：正式运行需要同一资产版本的CARLA原生包回执和清洁功能验证") from exc
            original = registry.files.read(config["source"]["sha256"])
            _require(sha256(original).hexdigest() == config["source"]["sha256"], "authoring_asset：资产原件摘要不符")
            frame = validate_asset_frame(row.get("frameDeclaration"), config["source"]["sha256"])
            asset = {"assetId": actor.assetId, "version": actor.assetVersion, "config": config,
                     "assetSha256": canonical_sha256(config), "sourceSha256": config["source"]["sha256"],
                     "frameDeclaration": frame, "engineAssetBinding": binding}
            if row.get("productionBundle") is not None:
                asset["productionBundle"] = registry.bundle(config, row["productionBundle"]["sha256"])
            seen[key] = asset
            assets.append(asset)
        config = seen[key]["config"]
        _require(config["kind"] == actor.kind and config["blueprintId"] == actor.blueprintId,
                 "authoring_asset：同版本资产不能绑定不同蓝图")
        reference = actor.dynamicsProfile.model_dump(mode="json") if actor.dynamicsProfile else None
        _require(actor.kind != "vehicle" or reference is not None,
                 f"missing_dynamics_profile：车辆{actor.id}正式运行必须引用精确动力学档案")
        _require(config.get("dynamicsProfile") == reference, "authoring_dynamics：资产与实例动力学精确引用不一致")
        actor_binding = {"actorId": actor.id, "assetId": actor.assetId, "assetVersion": actor.assetVersion}
        if reference:
            actor_binding["dynamicsRef"] = deepcopy(reference)
            dyn_key = (reference["resourceId"], reference["resourceVersion"])
            if dyn_key not in seen_dyn:
                row = freeze_vehicle_dynamics(resources, reference, actor.blueprintId)
                dynamics.append(row)
                seen_dyn[dyn_key] = row
        bindings.append(actor_binding)
    scripted = document.script is not None
    segmented = bool(road.get("segments"))
    result = {"schemaVersion": SCRIPT_SCHEMA if scripted else SCHEMA,
              "scenarioId": scene["scenarioId"], "scenarioVersionId": scene["versionId"],
              "sceneSnapshotHash": scene["snapshotHash"], "documentSha256": canonical_sha256(doc), "document": doc,
              "road": {**{key: deepcopy(road[key]) for key in ("source", "sourceFileId", "fileSha256", "roadMu")},
                       "segments": deepcopy(road.get("segments", [])), "bytes": len(raw),
                       "semanticSha256": road_semantic_hash(raw)}, "assets": assets, "dynamics": dynamics,
              "actorBindings": bindings,
              "support": deepcopy((SCRIPT_SEGMENTED_AUTHORING_SUPPORT if segmented else SCRIPT_AUTHORING_SUPPORT)
                                   if scripted else (SEGMENTED_AUTHORING_SUPPORT if segmented else SUPPORT)),
              "productionAccepted": False}
    if scripted:
        result["scriptSha256"] = canonical_sha256(doc["script"])
    if road.get("segments"):
        result["roadMaterialIndex"] = build_road_material_index(raw, road)
    verify_plan(result)
    return result


def verify_plan(plan):
    # Mechanically published by the editor-owned pure wire contract. The
    # platform never imports the editor's working source directory.
    if type(plan) is not dict:
        raise ValueError("authoringPlan：计划必须是对象")
    schema = plan.get("schemaVersion")
    if schema == SCHEMA:
        return validate_authoring_plan_v1(plan)
    if schema == SCRIPT_SCHEMA:
        return validate_authoring_plan_v2(plan)
    raise ValueError("authoringPlan.schemaVersion：不支持的运行计划版本")


def verify_frozen_plan(scene, plan, registry, source_files, resources):
    verify_plan(plan)
    current = freeze_authoring_plan(scene, registry, source_files, resources)
    _require(current == plan, "authoring_plan：冻结场景或精确资产历史已变化，禁止替换后执行")
    return plan


def load_road(plan, source_files):
    raw = source_files.open_drive_for_load(plan["road"]["sourceFileId"])
    _require(len(raw) == plan["road"]["bytes"] and sha256(raw).hexdigest() == plan["road"]["fileSha256"]
             and road_semantic_hash(raw) == plan["road"]["semanticSha256"],
             "authoring_road：冻结道路原件已变化")
    return raw


def road_semantic_hash(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_ROAD_BYTES, "authoring_road：原件无效或超限")
    text = raw.decode("utf-8-sig")
    _require(not re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I), "authoring_road：禁止DTD或实体")
    return sha256(ET.canonicalize(text, strip_text=True).encode("utf-8")).hexdigest()


def identity(value, *, allow_missing_ego=False):
    _require(type(value) is dict and set(value) == {"gatewayId", "source", "sensors"}, "authoring_identity：原生身份字段不完整")
    try:
        _require(type(value["gatewayId"]) is str and str(uuid.UUID(value["gatewayId"])) == value["gatewayId"], "authoring_identity：网关编号无效")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("authoring_identity：网关编号无效") from exc
    source = value["source"]
    _require(type(source) is dict and set(source) == {"worldId", "egoId", "cameraId"}
             and type(source["worldId"]) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", source["worldId"])
             and int(source["worldId"]) <= 2**64 - 1, "authoring_identity：世界编号无效")
    for key in ("egoId", "cameraId"):
        number = source[key]
        nullable = key == "cameraId" or allow_missing_ego
        _require(number is None and nullable or type(number) is int and 0 <= number < 2**53, "authoring_identity：Actor编号无效")
    _require(type(value["sensors"]) is list and len(value["sensors"]) <= 32, "authoring_identity：传感器目录无效")
    seen = set()
    for row in value["sensors"]:
        _require(type(row) is dict and set(row) == {"kind", "sensorId", "parentId", "generation"}
                 and type(row["kind"]) is str and row["kind"] and row["kind"] not in seen, "authoring_identity：传感器身份缺失或重复")
        seen.add(row["kind"])
        for key in ("sensorId", "parentId", "generation"):
            _require(row[key] is None or type(row[key]) is int and 0 <= row[key] < 2**53, "authoring_identity：传感器编号无效")
        if row["sensorId"] is not None:
            _require(row["parentId"] == source["egoId"] and row["generation"] is not None, "authoring_identity：传感器父实体或代次不符")
            if row["kind"] == "camera":
                _require(row["sensorId"] == source["cameraId"], "authoring_identity：相机身份不符")
    if source["egoId"] is None:
        _require(source["cameraId"] is None and all(row["sensorId"] is None for row in value["sensors"]),
                 "authoring_identity：无主车的世界不能声明挂载传感器")
    if source["cameraId"] is not None:
        _require(any(row["kind"] == "camera" and row["sensorId"] == source["cameraId"] for row in value["sensors"]),
                 "authoring_identity：来源相机缺少完整传感器归属")
    return deepcopy(value)


def validate_handoffs(rows, flat, command, final, *, partial=False):
    stages = ["streams-retired", "world-loaded", "ego-created", "sensors-created"]
    fields = {"stage", "commandId", "leaseId", "fence", "runRecordId", "runId", "planHash", "commandFingerprint",
              "originBindingHash", "before", "after", "sha256"}
    _require(type(rows) is list and (0 <= len(rows) <= len(stages) if partial else len(rows) == len(stages)), "authoring_handoff：缺少完整四阶段交接")
    previous = identity({key: deepcopy(flat[key]) for key in ("gatewayId", "source", "sensors")}, allow_missing_ego=True)
    for stage, row in zip(stages, rows):
        _require(type(row) is dict and set(row) == fields and row["stage"] == stage,
                 "authoring_handoff：阶段次序或字段不符")
        expected = {"commandId": command["commandId"], "leaseId": command["leaseId"], "fence": command["fence"],
                    "runRecordId": flat["runRecordId"], "runId": flat["runId"], "planHash": flat["authoringPlanHash"],
                    "commandFingerprint": plan_hash(command), "originBindingHash": plan_hash(flat)}
        _require(all(type(row[key]) is type(item) and row[key] == item for key, item in expected.items())
                 and row["sha256"] == plan_hash({key: value for key, value in row.items() if key != "sha256"})
                 and row["before"] == previous, "authoring_handoff：命令/租约/摘要或连续身份不符")
        previous = identity(row["after"], allow_missing_ego=True)
        _require(previous["gatewayId"] == flat["gatewayId"], "authoring_handoff：交接不得更换网关")
        before, after = row["before"]["source"], previous["source"]
        same_world = before["worldId"] == after["worldId"]
        if stage == "streams-retired":
            _require(same_world and before["egoId"] == after["egoId"], "authoring_handoff：退役订阅不得更换世界或主车")
        elif stage == "world-loaded":
            _require(not same_world and after["egoId"] is None and after["cameraId"] is None
                     and all(sensor["sensorId"] is None for sensor in previous["sensors"]), "authoring_handoff：新世界必须为空")
        elif stage == "ego-created":
            _require(same_world and before["egoId"] is None and after["egoId"] is not None, "authoring_handoff：主车必须在已交接世界生成")
        else:
            _require(same_world and before["egoId"] == after["egoId"] and after["egoId"] is not None,
                     "authoring_handoff：传感器不得换绑主车")
    _require(previous == identity(final, allow_missing_ego=partial), "authoring_handoff：最终原生身份与准备回读不符")
    return deepcopy(rows)


def active_identity(record):
    binding = record["executionBinding"]
    if binding.get("authoringPlan") is None:
        return deepcopy(binding["gateway"])
    state = record.get("gatewayExecution") or {}
    preparation = state.get("authoringPreparation")
    if preparation is None and state.get("authoringAbortEvidence") is not None:
        before = validate_abort_evidence(binding["authoringPlan"], state["authoringAbortEvidence"],
                                         record_id=record["id"], run_id=record["pendingRunId"])
        if state.get("authoringCleanup") is None:
            return before
        final = validate_abort_cleanup(binding["authoringPlan"], state["authoringAbortEvidence"], state["authoringCleanup"],
                                       state.get("authoringStopCommand"), state.get("cleanupHandoff"))
        _require(final == state.get("runtimeIdentity"), "authoring_identity：部分准备清理交接不符")
        return final
    command = state.get("authoringInitializationCommand")
    _require(type(command) is dict and type(preparation) is dict
             and preparation.get("planSha256") == binding["authoringPlanHash"],
             "authoring_identity：尚无可信准备回执证明身份交接")
    _require(command["binding"].get("algorithmVersionId") == binding["algorithm"]["reference"]
             and command["binding"].get("algorithmSnapshotHash") == binding["algorithm"]["snapshotHash"],
             "authoring_identity：初始化算法与冻结运行绑定不符")
    verify_identity_evidence(binding["authoringPlan"], preparation["runtimeIdentity"], {
        "originGateway": {key: deepcopy(binding["gateway"][key]) for key in ("gatewayId", "source", "sensors")},
        "authoringPlanHash": binding["authoringPlanHash"],
        "authoringInitializationCommand": command, "authoringPreparation": preparation,
        "sourceHandoffs": state.get("sourceHandoffs")}, record_id=record["id"], run_id=record["pendingRunId"])
    if state.get("authoringCleanup") is not None:
        validate_cleanup(binding["authoringPlan"], preparation, state["authoringCleanup"])
        final = validate_cleanup_handoff(state.get("cleanupHandoff"), command["binding"],
            state.get("authoringStopCommand"), preparation["runtimeIdentity"])
    else:
        final = preparation["runtimeIdentity"]
    _require(final == state.get("runtimeIdentity"), "authoring_identity：当前身份缺少已核验交接证明")
    return identity(final, allow_missing_ego=state.get("authoringCleanup") is not None)


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value) and abs(value) < 2**53


def validate_preparation(plan, flat, command, value, handoffs):
    _validate_initialization_command(plan, flat, command)
    fields = {"schemaVersion", "planSha256", "sourceSnapshotHash", "documentSha256", "admittedIdentity",
              "runtimeIdentity", "world", "actors", "environment", "roadMu", "frame", "simulationTime",
              "checks", "cleanupPolicy", "productionAccepted", "transaction"}
    segmented = bool(plan["document"]["road"].get("segments"))
    if segmented:
        fields.add("roadGripFrame")
    _require(type(value) is dict and set(value) == fields and value["schemaVersion"] == "aw-hil.authoring-preparation/1"
             and value["productionAccepted"] is False and value["planSha256"] == plan_hash(plan)
             and value["sourceSnapshotHash"] == plan["sceneSnapshotHash"]
             and value["documentSha256"] == plan["documentSha256"], "authoring_preparation：准备回执字段或冻结计划摘要不符")
    original = {key: deepcopy(flat[key]) for key in ("gatewayId", "source", "sensors")}
    _require(value["admittedIdentity"] == original, "authoring_preparation：原始租约锚点被替换")
    final = identity(value["runtimeIdentity"])
    validate_handoffs(handoffs, flat, command, final)
    _require(type(value["world"]) is dict and set(value["world"]) == {"worldId", "opendriveSha256", "nativeReadback"}
             and value["world"]["worldId"] == final["source"]["worldId"]
             and type(value["world"]["opendriveSha256"]) is str and SHA.fullmatch(value["world"]["opendriveSha256"]), "authoring_preparation：原生世界或道路摘要不符")
    native_road = value["world"]["nativeReadback"]
    _require(type(native_road) is dict and set(native_road) == {"opendriveSha256", "semanticSha256", "inputSemanticSha256", "mapName"}
             and type(native_road["opendriveSha256"]) is str and SHA.fullmatch(native_road["opendriveSha256"])
             and native_road["opendriveSha256"] == value["world"]["opendriveSha256"]
             and native_road["semanticSha256"] == native_road["inputSemanticSha256"] == plan["road"]["semanticSha256"]
             and type(native_road["mapName"]) is str and 0 < len(native_road["mapName"]) <= 256,
             "authoring_preparation：原生道路语义与权威原件不符")
    _require(type(value["frame"]) is int and 0 <= value["frame"] < 2**53
             and _finite(value["simulationTime"]) and value["simulationTime"] >= 0, "authoring_preparation：原生准备时钟无效")
    expected_actors = plan["document"]["actors"]
    _require(type(value["actors"]) is list and len(value["actors"]) == len(expected_actors), "authoring_preparation：原生对象清单数量不符")
    assets = {(row["assetId"], row["version"]): row for row in plan["assets"]}
    profiles = {(row["resourceId"], row["resourceVersion"]): row for row in plan["dynamics"]}
    actual_actors = {row.get("instanceId"): row for row in value["actors"] if type(row) is dict}
    _require(set(actual_actors) == {row["id"] for row in expected_actors}, "authoring_preparation：对象实例身份缺失或重复")
    ids = set()
    for actor in expected_actors:
        actual = actual_actors[actor["id"]]
        required = {"instanceId", "assetId", "assetVersion", "blueprintId", "nativeActorId", "poseENU", "currentPoseENU",
                    "speedMps", "assetSourceSha256", "frameDeclarationSha256"}
        _require(type(actual) is dict and required <= actual.keys() and not actual.keys() - required - {"dynamicsReceipt", "nativeSignalCustody"},
                 "authoring_preparation：对象原生回读字段不完整")
        asset = assets[(actor["assetId"], actor["assetVersion"])]
        _require(actual["instanceId"] == actor["id"] and actual["assetId"] == actor["assetId"]
                 and type(actual["assetVersion"]) is int and actual["assetVersion"] == actor["assetVersion"]
                 and actual["blueprintId"] == actor["blueprintId"]
                 and actual["assetSourceSha256"] == asset["sourceSha256"]
                 and actual["frameDeclarationSha256"] == plan_hash(asset["frameDeclaration"]), "authoring_preparation：对象资产原件/版本/蓝图或坐标证据不符")
        native_id = actual["nativeActorId"]
        _require(type(native_id) is int and 0 < native_id < 2**53 and native_id not in ids, "authoring_preparation：原生对象编号无效或重复")
        ids.add(native_id)
        if actor.get("nativeBinding") is not None:
            declared = actor["nativeBinding"]
            _require(declared["worldId"] == final["source"]["worldId"]
                     and declared["worldId"] == original["source"]["worldId"]
                     and declared["nativeMapName"] == native_road["mapName"]
                     and declared["opendriveSha256"] == native_road["opendriveSha256"] == plan["road"]["fileSha256"]
                     and declared["nativeActorId"] == native_id,
                     "authoring_native_binding：借用灯的世界、地图、道路或Actor不符")
            custody = actual.get("nativeSignalCustody")
            _validate_signal_custody(actor, custody)
            _require(value["transaction"].get("borrowedSignals", {}).get(actor["id"]) == custody,
                     "authoring_native_binding：借用灯原始归属与公开回读不符")
        else:
            _require("nativeSignalCustody" not in actual, "authoring_native_binding：未冻结借用的对象不可宣称借用")
        if actor["role"] == "ego":
            _require(native_id == final["source"]["egoId"], "authoring_preparation：主车编号与最终会话不符")
        for key in ("poseENU", "currentPoseENU"):
            _require(type(actual[key]) is dict and set(actual[key]) == {"x", "y", "z", "yawDeg"}
                     and all(_finite(item) for item in actual[key].values()), "authoring_preparation：位姿回读不是有限ENU坐标")
        pose, target = actual["poseENU"], actor["pose"]
        _require(all(abs(pose[key] - target[key]) <= TOLERANCES["positionM"] for key in ("x", "y", "z"))
                 and abs((pose["yawDeg"] - target["yawDeg"] + 180) % 360 - 180) <= TOLERANCES["yawDeg"],
                 "authoring_preparation：初始放置位姿超出容差")
        _require(_finite(actual["speedMps"]) and abs(actual["speedMps"] - actor["speedMps"]) <= TOLERANCES["initialSpeedMps"],
                 "authoring_preparation：初始速度回读超出容差")
        reference = actor.get("dynamicsProfile")
        if reference is not None:
            profile = profiles[(reference["resourceId"], reference["resourceVersion"])]
            receipt = actual.get("dynamicsReceipt")
            _require(type(receipt) is dict and receipt.get("resourceId") == profile["resourceId"]
                     and receipt.get("resourceVersion") == profile["resourceVersion"]
                     and receipt.get("resourceSha256") == profile["configSha256"]
                     and receipt.get("blueprintId") == actor["blueprintId"] and receipt.get("state") == "applied",
                     "authoring_preparation：动力学精确档案回读不符")
    weather = value["environment"]
    requested = plan["document"]["environment"]["nativeWeather"]["parameters"]
    _require(type(weather) is dict and set(weather) == {"requestedHash", "readbackHash", "parameters"}
             and weather["requestedHash"] == plan_hash(requested) and type(weather["parameters"]) is dict
             and set(weather["parameters"]) == set(requested) and weather["readbackHash"] == plan_hash(weather["parameters"])
             and all(_finite(weather["parameters"][key]) and abs(weather["parameters"][key] - expected) <= TOLERANCES["weather"]
                     for key, expected in requested.items()), "authoring_preparation：天气原生回读或摘要不符")
    mu = value["roadMu"]
    _require(type(mu) is dict and set(mu) == {"method", "requestedMu", "actors"}
             and mu["method"] == "equivalent-tire-friction" and mu["requestedMu"] == plan["road"]["roadMu"]
             and type(mu["actors"]) is list, "authoring_preparation：路面μ等效方法或目标不符")
    vehicle_specs = [actor for actor in expected_actors if actor["kind"] == "vehicle"]
    _require(len(mu["actors"]) == len(vehicle_specs), "authoring_preparation：路面μ逐车证据不完整")
    mu_actors = {row.get("instanceId"): row for row in mu["actors"] if type(row) is dict}
    _require(set(mu_actors) == {row["id"] for row in vehicle_specs}, "authoring_preparation：路面μ实例身份缺失或重复")
    if segmented:
        validate_road_grip_frame(plan, value, value.get("roadGripFrame"), phase="preparation", frame=value["frame"], seconds=value["simulationTime"])
        _require(value["transaction"].get("roadGripFrame") == value["roadGripFrame"], "authoring_preparation：原生分段等效原件与外层证明不符")
    for actor in vehicle_specs:
        row = mu_actors[actor["id"]]
        _require(type(row) is dict and set(row) == {"instanceId", "nativeActorId", "baselineFriction", "targetFriction", "readbackFriction"}
                 and row["instanceId"] == actor["id"]
                 and row["nativeActorId"] == next(item["nativeActorId"] for item in value["actors"] if item["instanceId"] == actor["id"]),
                 "authoring_preparation：路面μ对象身份不符")
        for key in ("baselineFriction", "targetFriction", "readbackFriction"):
            _require(type(row[key]) is list and len(row[key]) == 4 and all(_finite(number) and 0 <= number <= 10 for number in row[key]),
                     "authoring_preparation：路面μ四轮证据无效")
        config = profiles[(actor["dynamicsProfile"]["resourceId"], actor["dynamicsProfile"]["resourceVersion"])]["config"]
        profile = validate_profile(config)
        params = profile.get("params", {})
        supplied = {wheel["position"]: wheel for wheel in params.get("wheels", [])}
        for index, position in enumerate(("FL", "FR", "RL", "RR")):
            base = supplied.get(position, {}).get("frictionMultiplier", row["baselineFriction"][index])
            selected_mu = (_grip_actor(value["roadGripFrame"], actor["id"])["wheels"][index]["requestedMu"]
                           if segmented else plan["road"]["roadMu"])
            expected = base * selected_mu / .8
            _require(math.isclose(row["targetFriction"][index], expected, rel_tol=1e-6)
                     and math.isclose(row["readbackFriction"][index], expected, rel_tol=1e-6),
                     "authoring_preparation：路面μ等效目标或原生回读不符")
        receipt = actual_actors[actor["id"]]["dynamicsReceipt"]
        derived = _derived_dynamics(plan, actor, row, receipt, grip=value.get("roadGripFrame"))
        from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
        validate_receipt = _port_simulation_dynamics_evidence.validate_receipt
        validate_receipt(derived, receipt.get("beforeMassKg"), receipt, "applied")
        _require(receipt["preparationFrames"][-1]["frame"] < value["frame"]
                 and receipt["preparationFrames"][-1]["simulationTime"] < value["simulationTime"],
                 "authoring_preparation：动力学准备帧未在业务准备帧之前完成")
    checks = value["checks"]
    expected_checks = [("world", plan["road"]["semanticSha256"], native_road["semanticSha256"]),
        ("actors", len(expected_actors), len(value["actors"])), ("environment", requested, weather["parameters"]),
        ("roadMu", [row["targetFriction"] for row in mu["actors"]], [row["readbackFriction"] for row in mu["actors"]])]
    _require(type(checks) is list and len(checks) == len(expected_checks)
             and all(type(check) is dict and set(check) == {"field", "passed", "expected", "actual"}
                and check == {"field": field, "passed": True, "expected": expected, "actual": actual}
                for check, (field, expected, actual) in zip(checks, expected_checks))
             and value["cleanupPolicy"] == "owned-actors-and-restore-native/v1" and type(value["transaction"]) is dict,
             "authoring_preparation：原生检查或所有权清理策略未确认")
    raw = value["transaction"]
    _require(raw.get("schemaVersion") == "aw-hil.authoring-preparation/1" and raw.get("planHash") == plan_hash(plan)
             and raw.get("frame") == value["frame"] and raw.get("simulationTime") == value["simulationTime"]
             and raw.get("weather") == weather["parameters"] and raw.get("readbackTolerances") == TOLERANCES
             and raw.get("productionAccepted") is False and raw.get("engineVerified") is False
             and raw.get("visualAssetEquivalenceVerified") is False
             and raw.get("dynamicsReceipts") == {aid: row["dynamicsReceipt"] for aid, row in actual_actors.items() if "dynamicsReceipt" in row},
             "authoring_preparation：原生事务原件与对外回读或真实性标识不符")
    # Cross-check the retained native rows; this view is only a validator input,
    # and never becomes a replacement native receipt or persisted frame.
    validate_frame(plan, value, {"frame": raw["frame"], "simulationTime": raw["simulationTime"], "step": 0,
        "actors": raw.get("actors"), "triggeredActions": [], "productionAccepted": False,
        **({"roadGripFrame": raw.get("roadGripFrame")} if segmented else {})},
        frame=value["frame"], seconds=value["simulationTime"], step=0)
    placements = raw.get("placementReadback")
    native_rows = {row["actorId"]: row for row in raw["actors"]}
    _require(type(placements) is dict and set(placements) == set(actual_actors), "authoring_preparation：缺少原生初始放置原件")
    for aid, actor in actual_actors.items():
        spawn = placements[aid].get("observedCarlaPose") if type(placements[aid]) is dict else None
        _require(type(spawn) is dict and all(_finite(spawn.get(key)) for key in ("x", "y", "z", "yaw"))
                 and actor["poseENU"] == {"x": spawn["x"], "y": -spawn["y"], "z": spawn["z"], "yawDeg": -spawn["yaw"]}
                 and actor["currentPoseENU"] == {"x": native_rows[aid]["x"], "y": -native_rows[aid]["y"],
                                               "z": native_rows[aid]["z"], "yawDeg": -native_rows[aid]["yawDeg"]}
                 and actor["speedMps"] == native_rows[aid]["speedMps"], "authoring_preparation：原生CARLA原件与ENU投影不符")
    return deepcopy(value)


def _derived_dynamics(plan, actor, mu, receipt, *, grip=None):
    reference = actor["dynamicsProfile"]
    profile = next(row for row in plan["dynamics"]
        if (row["resourceId"], row["resourceVersion"]) == (reference["resourceId"], reference["resourceVersion"]))
    config = deepcopy(profile["config"])
    _require(config["nativePhysics"]["schemaVersion"] == "aw-hil.native-dynamics/2", "authoring_dynamics：μ等效需要native-dynamics/2")
    params = config["nativePhysics"]["params"]
    supplied = {wheel["position"]: wheel for wheel in params.get("wheels", [])}
    native_before = {wheel["position"]: wheel for wheel in (receipt.get("beforeParams") or {}).get("wheels", [])}
    combined = []
    for index, position in enumerate(("FL", "FR", "RL", "RR")):
        entry = deepcopy(supplied.get(position, {"position": position}))
        base = entry.get("frictionMultiplier", native_before.get(position, {}).get("frictionMultiplier"))
        _require(_finite(base) and 0 <= base <= 10 and math.isclose(base, mu["baselineFriction"][index], rel_tol=1e-6, abs_tol=1e-9),
                 "authoring_dynamics：μ基线未绑定精确档案或原生动力学基线")
        selected_mu = _grip_actor(grip, actor["id"])["wheels"][index]["requestedMu"] if grip is not None else plan["road"]["roadMu"]
        entry["frictionMultiplier"] = base * selected_mu / .8
        combined.append(entry)
    params["wheels"] = combined
    # Verification-only expectation. The actual resource and its source SHA
    # remain immutable; uniform road grip is a separately declared derivation.
    return {"kind": "vehicle", "id": profile["resourceId"], "version": profile["resourceVersion"],
            "sha256": profile["configSha256"], "value": config}


def _validate_signal_custody(actor, value, *, restored=False, original=None):
    fields = {"schemaVersion", "binding", "beforeState", "beforeFrozen", "poseENU", "ownership", "destroyAllowed", "freezeWritten"}
    if restored:
        fields |= {"stateRestored", "readbackState", "frozenRestored", "alive", "destroyed"}
    _require(type(value) is dict and set(value) == fields
             and value["schemaVersion"] == "aw-hil.native-signal-custody/1"
             and value["binding"] == actor.get("nativeBinding") and value["poseENU"] == actor["pose"]
             and value["beforeState"] in {"red", "yellow", "green", "off"}
             and type(value["beforeFrozen"]) is bool and value["ownership"] == "borrowed-map-actor"
             and value["destroyAllowed"] is False and value["freezeWritten"] is False,
             "authoring_native_binding：借用灯归属、原状态或位姿不符")
    if restored:
        _require(value["stateRestored"] is True and value["readbackState"] == value["beforeState"]
                 and value["frozenRestored"] is True and value["alive"] is True and value["destroyed"] is False
                 and (original is None or all(value[key] == item for key, item in original.items())),
                 "authoring_native_binding：借用灯恢复未确认或原始状态被替换")
    return value


def validate_cleanup(plan, preparation, value):
    fields = {"schemaVersion", "planSha256", "actors", "environmentRestored", "dynamicsRestored", "inputsReleased", "cleanupConfirmed", "productionAccepted",
              "transaction", "sensorIdsRemoved", "settingsRestored", "inputReleasePolicy"}
    _require(type(value) is dict and set(value) == fields and value["schemaVersion"] == "aw-hil.authoring-cleanup/1"
             and value["planSha256"] == plan_hash(plan) and value["productionAccepted"] is False
             and all(value[key] is True for key in ("environmentRestored", "dynamicsRestored", "cleanupConfirmed", "settingsRestored"))
             and value["inputsReleased"] is False and value["inputReleasePolicy"] == "same-lease-release",
             "authoring_cleanup：原生恢复、输入释放或清理未确认")
    _require(type(value["actors"]) is list and len(value["actors"]) == len(preparation["actors"]), "authoring_cleanup：清理对象数量不符")
    actors = {row.get("instanceId"): row for row in value["actors"] if type(row) is dict}
    _require(set(actors) == {row["instanceId"] for row in preparation["actors"]}, "authoring_cleanup：清理实例身份缺失或重复")
    raw = value["transaction"]
    _require(type(raw) is dict and raw.get("restored") is True and raw.get("weatherRestored") is True
             and raw.get("unknownNativeWrite") is False and raw.get("brakeConfirmed") is True and raw.get("errors") == [],
             "authoring_cleanup：真实事务未完成原生恢复")
    checks = raw.get("allCustodyCleanupChecks")
    _require(type(checks) is list and len(checks) >= 2 and all(type(row) is dict
             and set(row) == {"frame", "inSnapshot", "liveActors", "inWorldRegistry"}
             and row["inSnapshot"] == [] and row["liveActors"] == [] and row["inWorldRegistry"] == []
             for row in checks[-2:]), "authoring_cleanup：真实清理事务缺少连续无残留证明")
    for previous in preparation["actors"]:
        actual = actors[previous["instanceId"]]
        spec = next(row for row in plan["document"]["actors"] if row["id"] == previous["instanceId"])
        if spec.get("nativeBinding") is not None:
            _require(type(actual) is dict and set(actual) == {"instanceId", "nativeActorId", "destroyed", "absentFrames", "nativeSignalRestored"}
                     and actual["nativeActorId"] == previous["nativeActorId"] and actual["destroyed"] is False
                     and actual["absentFrames"] == [] and actual["nativeActorId"] not in raw.get("destroyedActorIds", []),
                     "authoring_native_binding：借用灯不得销毁或假报不存在")
            restored = _validate_signal_custody(spec, actual["nativeSignalRestored"], restored=True,
                                              original=previous["nativeSignalCustody"])
            _require(raw.get("borrowedSignals", {}).get(spec["id"]) == restored,
                     "authoring_native_binding：借用灯恢复原件不符")
            continue
        _require(type(actual) is dict and set(actual) == {"instanceId", "nativeActorId", "destroyed", "absentFrames"}
                 and actual["instanceId"] == previous["instanceId"] and type(actual["nativeActorId"]) is int
                 and actual["nativeActorId"] == previous["nativeActorId"] and actual["destroyed"] is True,
                 "authoring_cleanup：原生销毁身份或结果不符")
        frames = actual["absentFrames"]
        _require(type(frames) is list and len(frames) == 2 and all(type(frame) is int and frame >= preparation["frame"] for frame in frames)
                 and frames[1] == frames[0] + 1 and frames == [row["frame"] for row in checks[-2:]]
                 and actual["nativeActorId"] in raw.get("destroyedActorIds", []), "authoring_cleanup：缺少连续两帧无残留回读")
        if "dynamicsReceipt" in previous:
            actor = next(row for row in plan["document"]["actors"] if row["id"] == previous["instanceId"])
            mu = next(row for row in preparation["roadMu"]["actors"] if row["instanceId"] == previous["instanceId"])
            receipt = deepcopy((raw.get("dynamicsRestored") or {}).get(previous["instanceId"]))
            _require(type(receipt) is dict and receipt.pop("fullPhysicsReadbackMatched", None) is True,
                     "authoring_cleanup：完整原生物理恢复回读未确认")
            from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
            validate_receipt = _port_simulation_dynamics_evidence.validate_receipt
            validate_receipt(_derived_dynamics(plan, actor, mu, previous["dynamicsReceipt"], grip=preparation.get("roadGripFrame")),
                previous["dynamicsReceipt"]["beforeMassKg"], receipt, "restored", applied=previous["dynamicsReceipt"])
    expected_sensors = {row["sensorId"] for row in preparation["runtimeIdentity"]["sensors"] if row["sensorId"] is not None}
    sensors = value["sensorIdsRemoved"]
    _require(type(sensors) is list and len(sensors) == len(set(sensors)) and expected_sensors <= set(sensors)
             and all(type(number) is int and 0 < number < 2**53 for number in sensors), "authoring_cleanup：传感器归属清理未确认")
    _validate_custody(plan, value, require_all=True, identity_before=preparation["runtimeIdentity"])
    return deepcopy(value)


def validate_cleanup_handoff(value, flat, command, before):
    fields = {"stage", "commandId", "leaseId", "fence", "runRecordId", "runId", "planHash", "commandFingerprint",
              "originBindingHash", "before", "after", "sha256"}
    _require(type(command) is dict and set(command) == {"commandId", "leaseId", "fence", "binding", "action", "expectedState", "deadlineAt", "payload"}
             and command.get("action") == "stop" and command.get("binding") == flat
             and type(command.get("fence")) is int and 0 < command["fence"] < 2**53 and _finite(command.get("deadlineAt")),
             "authoring_cleanup：停止命令与原始锚点不符")
    expected = {"stage": "actors-cleaned", "commandId": command["commandId"], "leaseId": command["leaseId"],
                "fence": command["fence"], "runRecordId": flat["runRecordId"], "runId": flat["runId"],
                "planHash": flat["authoringPlanHash"], "commandFingerprint": plan_hash(command),
                "originBindingHash": plan_hash(flat), "before": before}
    _require(type(value) is dict and set(value) == fields and all(type(value[key]) is type(item) and value[key] == item for key, item in expected.items())
             and value["sha256"] == plan_hash({key: item for key, item in value.items() if key != "sha256"}),
             "authoring_cleanup：清理交接证据不符")
    after = identity(value["after"], allow_missing_ego=True)
    _require(after["gatewayId"] == before["gatewayId"]
             and after["source"] == {"worldId": before["source"]["worldId"], "egoId": None, "cameraId": None}
             and after["sensors"] == [], "authoring_cleanup：清理交接不得更换世界或保留Actor")
    return after


def validate_abort_evidence(plan, evidence, *, record_id=None, run_id=None):
    verify_plan(plan)
    _require(type(evidence) is dict and set(evidence) == {"initializationCommand", "terminalReceipt", "status"},
             "authoring_abort：缺少原始命令、终态回执和空闲持有者证明")
    command, receipt, status = evidence["initializationCommand"], evidence["terminalReceipt"], evidence["status"]
    _require(type(command) is dict and command.get("action") == "initialize" and type(command.get("binding")) is dict,
             "authoring_abort：不是原始初始化命令")
    flat = command["binding"]
    _validate_initialization_command(plan, flat, command)
    _require(flat.get("authoringPlanHash") == plan_hash(plan) and flat.get("sceneSnapshotHash") == plan["sceneSnapshotHash"]
             and flat.get("scenarioVersionId") == plan["scenarioVersionId"]
             and (record_id is None or flat.get("runRecordId") == record_id)
             and (run_id is None or flat.get("runId") == run_id), "authoring_abort：原始制作计划或运行身份不符")
    _require(type(receipt) is dict and receipt.get("status") in ("unknown", "rejected")
             and receipt.get("commandId") == command.get("commandId")
             and all(receipt.get(key) == flat[key] for key in ("runRecordId", "runId"))
             and type(status) is dict and status.get("inFlight") is False and status.get("enabled") is True,
             "authoring_abort：原命令尚未终态或工作线程仍在途")
    lease = status.get("lease")
    _require(type(lease) is dict and lease.get("binding") == flat and lease.get("phase") in ("UNKNOWN", "LEASED")
             and lease.get("leaseId") == command.get("leaseId") and lease.get("fence") == command.get("fence"),
             "authoring_abort：原持有租约、栅栏或阶段不符")
    validate_handoffs(lease.get("sourceHandoffs"), flat, command, lease.get("runtimeIdentity"), partial=True)
    return identity(lease["runtimeIdentity"], allow_missing_ego=True)


def _validate_custody(plan, value, *, require_all, identity_before):
    raw = value["transaction"]
    custody = raw.get("custody")
    _require(type(raw.get("partialPreparation")) is bool and type(custody) is dict
             and set(custody) == {"actorIds", "ownedActorIds", "sensorIds", "unknownNativeWrite", "transactionPrepared"}
             and custody["unknownNativeWrite"] is False and type(custody["transactionPrepared"]) is bool
             and type(custody["actorIds"]) is dict, "authoring_cleanup：原生事务归属或准备状态缺失")
    expected = {actor["id"] for actor in plan["document"]["actors"]}
    ids = custody["actorIds"]
    _require(set(ids) <= expected and (not require_all and raw["partialPreparation"] or set(ids) == expected)
             and all(type(number) is int and 0 < number < 2**53 for number in ids.values())
             and len(set(ids.values())) == len(ids) and custody["ownedActorIds"] == sorted(ids.values())
             and custody["sensorIds"] == sorted(value["sensorIdsRemoved"]), "authoring_cleanup：已归属对象不是冻结计划子集或清单不完整")
    actors = value["actors"]
    _require(type(actors) is list and len(actors) == len(ids)
             and {row.get("instanceId"): row.get("nativeActorId") for row in actors if type(row) is dict} == ids,
             "authoring_cleanup：清理对象与原生事务归属不符")
    ego = next(actor["id"] for actor in plan["document"]["actors"] if actor["role"] == "ego")
    _require(ids.get(ego) == identity_before["source"]["egoId"], "authoring_cleanup：归属主车与原生交接身份不符")
    borrowed = {actor["id"]: actor for actor in plan["document"]["actors"] if actor.get("nativeBinding") and actor["id"] in ids}
    _require(type(raw.get("destroyedActorIds")) is list and len(raw["destroyedActorIds"]) == len(ids) - len(borrowed)
             and set(raw["destroyedActorIds"]) == {number for aid, number in ids.items() if aid not in borrowed},
             "authoring_cleanup：原生销毁清单与归属不符")
    checks = raw.get("allCustodyCleanupChecks")
    _require(type(checks) is list and len(checks) >= 2 and all(type(check) is dict
             and set(check) == {"frame", "inSnapshot", "liveActors", "inWorldRegistry"}
             and type(check["frame"]) is int and check["frame"] >= 0
             and all(check[key] == [] for key in ("inSnapshot", "liveActors", "inWorldRegistry")) for check in checks[-2:])
             and checks[-1]["frame"] == checks[-2]["frame"] + 1,
             "authoring_cleanup：缺少连续两帧全部归属对象和传感器无残留证明")
    for row in actors:
        if row["instanceId"] in borrowed:
            _require(set(row) == {"instanceId", "nativeActorId", "destroyed", "absentFrames", "nativeSignalRestored"}
                     and row["destroyed"] is False and row["absentFrames"] == [], "authoring_native_binding：借用灯清理结果不符")
            _validate_signal_custody(borrowed[row["instanceId"]], row["nativeSignalRestored"], restored=True)
            _require(raw.get("borrowedSignals", {}).get(row["instanceId"]) == row["nativeSignalRestored"],
                     "authoring_native_binding：借用灯恢复回读缺失")
            continue
        _require(type(row) is dict and set(row) == {"instanceId", "nativeActorId", "destroyed", "absentFrames"}
                 and row["destroyed"] is True and row["absentFrames"] == [check["frame"] for check in checks[-2:]],
                 "authoring_cleanup：对象销毁结果或无残留帧不符")
    sensor_ids = value["sensorIdsRemoved"]
    _require(type(sensor_ids) is list and len(sensor_ids) == len(set(sensor_ids))
             and all(type(number) is int and 0 < number < 2**53 for number in sensor_ids)
             and {row["sensorId"] for row in identity_before["sensors"] if row["sensorId"] is not None} <= set(sensor_ids),
             "authoring_cleanup：归属传感器清理不完整")


def validate_abort_cleanup(plan, evidence, cleanup, command, handoff):
    before = validate_abort_evidence(plan, evidence)
    flat = evidence["initializationCommand"]["binding"]
    fields = {"schemaVersion", "planSha256", "actors", "environmentRestored", "dynamicsRestored", "inputsReleased", "cleanupConfirmed", "productionAccepted",
              "transaction", "sensorIdsRemoved", "settingsRestored", "inputReleasePolicy"}
    _require(type(cleanup) is dict and set(cleanup) == fields and cleanup["schemaVersion"] == "aw-hil.authoring-cleanup/1"
             and cleanup["planSha256"] == plan_hash(plan) and cleanup["productionAccepted"] is False
             and all(cleanup[key] is True for key in ("environmentRestored", "dynamicsRestored", "cleanupConfirmed", "settingsRestored"))
             and cleanup["inputsReleased"] is False and cleanup["inputReleasePolicy"] == "same-lease-release",
             "authoring_abort：恢复、清理或输入释放策略未确认")
    raw = cleanup["transaction"]
    _require(type(raw) is dict and raw.get("restored") is True and raw.get("weatherRestored") is True
             and raw.get("unknownNativeWrite") is False and raw.get("errors", []) == [],
             "authoring_abort：原生事务仍存在未知写或恢复错误")
    _validate_custody(plan, cleanup, require_all=False, identity_before=before)
    dynamics = raw.get("dynamicsRestored")
    _require(type(dynamics) is dict, "authoring_abort：缺少原生物理恢复清单")
    profiles = {(row["resourceId"], row["resourceVersion"]): row for row in plan["dynamics"]}
    specs = {row["id"]: row for row in plan["document"]["actors"]}
    from modules.platform.modules.resource_library.contracts.dynamics_contract import matches
    for aid, row in dynamics.items():
        _require(aid in raw["custody"]["actorIds"] and type(row) is dict and row.get("fullPhysicsReadbackMatched") is True,
                 "authoring_abort：原生物理恢复对象或完整回读未确认")
        spec = specs[aid]
        ref = spec["dynamicsProfile"]
        profile = profiles[(ref["resourceId"], ref["resourceVersion"])]
        _require(row.get("resourceId") == profile["resourceId"] and row.get("resourceVersion") == profile["resourceVersion"]
                 and row.get("resourceSha256") == profile["configSha256"] and row.get("blueprintId") == spec["blueprintId"]
                 and row.get("state") in ("restored", "rolled-back") and type(row.get("beforeParams")) is dict
                 and matches(row.get("beforeParams"), row.get("readbackParams")), "authoring_abort：动力学未恢复精确档案原始基线")
    _require(type(command) is dict and command.get("leaseId") == evidence["initializationCommand"]["leaseId"]
             and command.get("fence") == evidence["initializationCommand"]["fence"], "authoring_abort：清理必须使用原始租约")
    return validate_cleanup_handoff(handoff, flat, command, before)


def verify_identity_evidence(plan, runtime, evidence, *, record_id=None, run_id=None):
    verify_plan(plan)
    _require(type(evidence) is dict, "authoring_identity：缺少准备交接证明")
    command = evidence.get("authoringInitializationCommand")
    _require(type(command) is dict and command.get("action") == "initialize" and type(command.get("binding")) is dict,
             "authoring_identity：缺少原始初始化命令")
    flat = command["binding"]
    _require(evidence.get("authoringPlanHash") == flat.get("authoringPlanHash") == plan_hash(plan)
             and flat.get("scenarioVersionId") == plan["scenarioVersionId"]
             and flat.get("sceneSnapshotHash") == plan["sceneSnapshotHash"]
             and (record_id is None or flat.get("runRecordId") == record_id)
             and (run_id is None or flat.get("runId") == run_id)
             and evidence.get("originGateway") == {key: flat[key] for key in ("gatewayId", "source", "sensors")},
             "authoring_identity：原始命令与冻结计划或运行身份不符")
    preparation = validate_preparation(plan, flat, command, evidence.get("authoringPreparation"), evidence.get("sourceHandoffs"))
    _require(preparation["runtimeIdentity"] == runtime, "authoring_identity：回放来源不是已核验的新原生身份")
    return identity(runtime)


def _validate_initialization_command(plan, flat, command):
    fields = {"commandId", "leaseId", "fence", "binding", "action", "expectedState", "deadlineAt", "payload"}
    _require(type(command) is dict and set(command) == fields and command["action"] == "initialize"
             and command["expectedState"] == "LEASED" and type(command["fence"]) is int and 0 < command["fence"] < 2**53
             and command["binding"] == flat and _finite(command["deadlineAt"]) and command["deadlineAt"] > 0,
             "authoring_command：原始命令字段、租约栅栏或阶段不符")
    for key in ("commandId", "leaseId"):
        try:
            _require(type(command[key]) is str and str(uuid.UUID(command[key])) == command[key], "authoring_command：命令或租约编号无效")
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValueError("authoring_command：命令或租约编号无效") from exc
    payload = command["payload"]
    _require(type(payload) is dict and set(payload) == {"mode", "planHash", "snapshotHash", "algorithmSnapshot", "controlPolicy"}
             and payload["mode"] == "authoring-plan" and payload["planHash"] == plan_hash(plan)
             and payload["snapshotHash"] == plan["sceneSnapshotHash"] and payload["controlPolicy"] == "external-step"
             and plan_hash(payload["algorithmSnapshot"]) == flat.get("algorithmSnapshotHash"),
             "authoring_command：原始计划、场景或算法载荷不符")


def record_evidence(record, *, cleanup=False):
    binding, state = record["executionBinding"], record["gatewayExecution"]
    active_identity(record)
    result = {"originGateway": {key: deepcopy(binding["gateway"][key]) for key in ("gatewayId", "source", "sensors")},
              "authoringPlanHash": binding["authoringPlanHash"],
              **{key: deepcopy(state[key]) for key in ("authoringInitializationCommand", "authoringPreparation", "sourceHandoffs")}}
    if cleanup:
        result.update({key: deepcopy(state[key]) for key in ("authoringStopCommand", "authoringCleanup", "cleanupHandoff")})
        verify_cleanup_evidence(binding["authoringPlan"], result)
    return result


def verify_cleanup_evidence(plan, evidence):
    preparation = evidence["authoringPreparation"]
    verify_identity_evidence(plan, preparation["runtimeIdentity"], evidence)
    validate_cleanup(plan, preparation, evidence.get("authoringCleanup"))
    command = evidence.get("authoringStopCommand")
    initialize = evidence["authoringInitializationCommand"]
    _require(type(command) is dict and command.get("leaseId") == initialize["leaseId"] and command.get("fence") == initialize["fence"],
             "authoring_cleanup：清理未使用原始租约")
    return validate_cleanup_handoff(evidence.get("cleanupHandoff"), initialize["binding"], command, preparation["runtimeIdentity"])


def validate_scene_script_frame(plan, preparation, value, *, frame, seconds, run_id=None):
    """Validate confirmed v2 evidence; trigger intents never imply native writes."""
    fields = {"schemaVersion", "runId", "frameId", "simTimeSec", "inputFrameId", "step",
              "eventReceipts", "nativeReadback", "coverage"}
    _require(type(value) is dict and set(value) == fields
             and value["schemaVersion"] == "aw-hil.scene-script-frame/2"
             and type(value["runId"]) is str and 0 < len(value["runId"]) <= 128
             and (run_id is None or value["runId"] == run_id)
             and type(value["frameId"]) is int and value["frameId"] == frame
             and _finite(value["simTimeSec"]) and value["simTimeSec"] == seconds
             and type(value["inputFrameId"]) is int and value["inputFrameId"] == frame - 1,
             "scene_script_frame：确认帧、Run或版本不符")
    script = plan["document"].get("script") or {}
    actors = {row["instanceId"]: row for row in preparation["actors"]}
    specs = {row["id"]: row for row in plan["document"]["actors"]}
    events = {row["id"]: row for row in script.get("events", [])}
    rules = {row["id"]: row for row in script.get("evaluations", [])}
    intent = value["step"]
    _require(type(intent) is dict and set(intent) == {"schemaVersion", "frame", "simulationTimeS", "commands", "eventReceipts"}
             and intent["schemaVersion"] == "aw-hil.scene-script-step/1"
             and type(intent["frame"]) is int and intent["frame"] == frame - 1
             and _finite(intent["simulationTimeS"]) and intent["simulationTimeS"] >= 0
             and type(intent["commands"]) is list and type(intent["eventReceipts"]) is list,
             "scene_script_frame：意图帧字段或时钟不符")
    for command in intent["commands"]:
        _require(type(command) is dict and set(command) == {"eventId", "actorId", "action", "phase", "startFrame", "startTimeS", "endTimeS"}
                 and command["eventId"] in events and command["actorId"] == events[command["eventId"]]["actorId"]
                 and command["action"] == events[command["eventId"]]["action"]
                 and command["phase"] in {"start", "active", "completed"}
                 and type(command["startFrame"]) is int and 0 <= command["startFrame"] <= intent["frame"]
                 and all(_finite(command[key]) and command[key] >= 0 for key in ("startTimeS", "endTimeS"))
                 and command["endTimeS"] >= command["startTimeS"], "scene_script_frame：意图不符冻结动作")
    for receipt in intent["eventReceipts"]:
        _require(type(receipt) is dict and set(receipt) == {"eventId", "actorId", "state", "frame", "simulationTimeS"}
                 and receipt["eventId"] in events and receipt["actorId"] == events[receipt["eventId"]]["actorId"]
                 and receipt["state"] in {"triggered", "completed"} and receipt["frame"] == intent["frame"]
                 and _finite(receipt["simulationTimeS"]) and receipt["simulationTimeS"] == intent["simulationTimeS"],
                 "scene_script_frame：触发意图来源或时钟不符")
    receipts = value["eventReceipts"]
    _require(type(receipts) is list and len(receipts) <= 4096, "scene_script_frame：原生事件清单无效")
    seen = set()
    for receipt in receipts:
        required = {"runId", "eventId", "actorId", "state", "frame", "simulationTimeS", "kind"}
        optional = {"targetId", "stopLineId", "distanceM", "durationS"}
        _require(type(receipt) is dict and required <= set(receipt) <= required | optional
                 and receipt["runId"] == value["runId"] and receipt["frame"] == frame
                 and type(receipt["frame"]) is int and _finite(receipt["simulationTimeS"])
                 and receipt["simulationTimeS"] == seconds and receipt["actorId"] in specs
                 and receipt["kind"] in {"scene-script-receipt", "script-action-confirmed", "change-lane-start", "change-lane-complete",
                    "overtaking-start", "overtaking-complete", "stop-before-line", "red-light-violation", "collision"}
                 and receipt["state"] in {"triggered", "active", "started", "applied", "completed", "observed"},
                 "scene_script_frame：原生事件Run、参与者或时钟不符")
        definition = events.get(receipt["eventId"]) or rules.get(receipt["eventId"])
        _require(definition is not None and definition["actorId"] == receipt["actorId"],
                 "scene_script_frame：原生事件未绑定冻结事件或判定")
        key = receipt["eventId"], receipt["kind"], receipt["state"]
        _require(key not in seen, "scene_script_frame：原生事件重复"); seen.add(key)
        for key in ("distanceM", "durationS"):
            _require(key not in receipt or _finite(receipt[key]) and (key != "durationS" or receipt[key] >= 0),
                     "scene_script_frame：原生事件含非有限量值")
        _require("targetId" not in receipt or receipt["targetId"] == definition.get("targetId"), "scene_script_frame：目标参与者不符")
        _require("stopLineId" not in receipt or receipt["stopLineId"] == definition.get("stopLineId"), "scene_script_frame：停止线不符")
    native = value["nativeReadback"]
    _require(type(native) is list and len(native) <= 4096, "scene_script_frame：原生回读清单无效")
    for row in native:
        common = {"eventId", "actorId", "nativeActorId", "action", "applied"}
        lane_fields = {"targetLane", "observedLane", "centreErrorM", "headingErrorDeg", "stableFrames", "completed", "newlyCompleted"}
        _require(type(row) is dict and common <= set(row) <= common | {"readbackState"} | lane_fields
                 and row["eventId"] in events and row["actorId"] in actors
                 and row["actorId"] == events[row["eventId"]]["actorId"]
                 and row["nativeActorId"] == actors[row["actorId"]]["nativeActorId"]
                 and row["action"] == events[row["eventId"]]["action"] and row["applied"] is True,
                 "scene_script_frame：原生动作回读身份不符")
        if row["action"]["type"] == "signal-state":
            _require(set(row) == common | {"readbackState"} and row["readbackState"] == row["action"]["signalState"],
                     "scene_script_frame：原生灯态回读不符")
        elif row["action"]["type"] == "change-lane":
            _require(set(row) == common | lane_fields
                     and row["targetLane"] == row["action"]["targetLane"]
                     and type(row["observedLane"]) is dict and set(row["observedLane"]) == {"roadId", "laneId"}
                     and type(row["observedLane"]["roadId"]) is str and type(row["observedLane"]["laneId"]) is int
                     and _finite(row["centreErrorM"]) and row["centreErrorM"] >= 0 and _finite(row["headingErrorDeg"])
                     and type(row["stableFrames"]) is int and row["stableFrames"] >= 0
                     and type(row["completed"]) is bool and type(row["newlyCompleted"]) is bool
                     and (not row["completed"] or row["observedLane"] == row["targetLane"] and row["stableFrames"] >= 1)
                     and (not row["newlyCompleted"] or row["completed"]), "scene_script_frame：变道回读缺失")
        else:
            _require(False, "scene_script_frame：未知原生回读动作")
    coverage = value["coverage"]
    _require(type(coverage) is dict and set(coverage) == {"collision", "trafficLights", "redLights"},
             "scene_script_frame：观测覆盖字段不完整")
    world = preparation["runtimeIdentity"]["source"]["worldId"]
    collision = coverage["collision"]
    collision_fields = {"status", "runId", "frameId", "simTimeSec", "observer", "sensorId", "actorId",
                        "nativeActorId", "source", "continuous", "droppedCount", "reason"}
    _require(type(collision) is dict and set(collision) == collision_fields
             and collision["status"] in {"unavailable", "observed"} and collision["runId"] == value["runId"]
             and collision["frameId"] == frame and type(collision["frameId"]) is int
             and _finite(collision["simTimeSec"]) and collision["simTimeSec"] == seconds
             and collision["observer"] == "carla-collision-sensor" and collision["source"] == world
             and type(collision["continuous"]) is bool and type(collision["droppedCount"]) is int and collision["droppedCount"] >= 0
             and (collision["sensorId"] is None or type(collision["sensorId"]) is int and collision["sensorId"] > 0)
             and collision["actorId"] in actors and collision["nativeActorId"] == actors[collision["actorId"]]["nativeActorId"],
             "scene_script_frame：碰撞观测身份或时钟不符")
    if collision["status"] == "observed":
        _require(collision["continuous"] is True and collision["sensorId"] is not None
                 and collision["droppedCount"] == 0 and collision["reason"] is None,
                 "scene_script_frame：碰撞无连续观测不可宣称observed")
    else:
        _require(collision["continuous"] is False and type(collision["reason"]) is str and bool(collision["reason"]),
                 "scene_script_frame：碰撞缺覆盖必须有原因")
    signals = {key: row for key, row in specs.items() if row["kind"] == "traffic-light"}
    light_rows = coverage["trafficLights"]
    _require(type(light_rows) is list and len(light_rows) == len(signals)
             and {row.get("actorId") for row in light_rows if type(row) is dict} == set(signals),
             "scene_script_frame：灯态观测缺失或重复")
    for row in light_rows:
        _require(set(row) == {"actorId", "nativeActorId", "state", "frameId", "simTimeSec", "observer", "source", "healthy"}
                 and row["nativeActorId"] == actors[row["actorId"]]["nativeActorId"]
                 and row["state"] in {"red", "yellow", "green", "off", "unknown"}
                 and row["frameId"] == frame and _finite(row["simTimeSec"]) and row["simTimeSec"] == seconds
                 and row["observer"] == "carla-traffic-light" and row["source"] == world
                 and type(row["healthy"]) is bool, "scene_script_frame：灯态观测来源不符")
    lines = {row["id"]: row for row in script.get("stopLines", [])}
    red_rows = coverage["redLights"]
    _require(type(red_rows) is list and len(red_rows) == len({(row.get("actorId"), row.get("stopLineId")) for row in red_rows if type(row) is dict}),
             "scene_script_frame：停止线观测重复")
    for row in red_rows:
        _require(type(row) is dict and set(row) == {"actorId", "nativeActorId", "stopLineId", "signalActorId", "nativeSignalActorId",
            "state", "signedDistanceM", "violated", "frameId", "simTimeSec", "observer", "source", "continuous", "healthy", "reason"}
             and row["actorId"] in actors and row["nativeActorId"] == actors[row["actorId"]]["nativeActorId"]
             and row["stopLineId"] in lines and row["signalActorId"] == lines[row["stopLineId"]]["signalActorId"]
             and row["nativeSignalActorId"] == actors[row["signalActorId"]]["nativeActorId"]
             and row["state"] in {"red", "yellow", "green", "off", "unknown"} and _finite(row["signedDistanceM"])
             and type(row["violated"]) is bool and row["frameId"] == frame
             and _finite(row["simTimeSec"]) and row["simTimeSec"] == seconds
             and row["observer"] == "carla-stop-line-observation" and row["source"] == world
             and type(row["continuous"]) is bool and type(row["healthy"]) is bool
             and (row["reason"] is None or type(row["reason"]) is str and bool(row["reason"])),
             "scene_script_frame：停止线覆盖身份、时钟或量值不符")
        _require(not row["healthy"] or row["continuous"] and row["reason"] is None and row["state"] != "unknown",
                 "scene_script_frame：停止线不连续不可宣称healthy")
    return deepcopy(value)


def validate_frame(plan, preparation, value, *, frame, seconds, step, previous_grip=None, run_id=None):
    fields = {"frame", "simulationTime", "step", "actors", "triggeredActions", "productionAccepted"}
    segmented = bool(plan["document"]["road"].get("segments"))
    if segmented:
        fields.add("roadGripFrame")
    scripted = plan.get("schemaVersion") == SCRIPT_SCHEMA and step > 0
    if scripted:
        fields.add("sceneScript")
    _require(type(value) is dict and set(value) == fields and type(value["frame"]) is int and value["frame"] == frame
             and _finite(value["simulationTime"]) and value["simulationTime"] == seconds
             and type(value["step"]) is int and value["step"] == step and value["productionAccepted"] is False,
             "authoring_frame：制作原生帧、时钟或步号不符")
    previous = {row["instanceId"]: row for row in preparation["actors"]}
    rows = value["actors"]
    _require(type(rows) is list and len(rows) == len(previous), "authoring_frame：原生Actor清单数量不符")
    actual = {row.get("actorId"): row for row in rows if type(row) is dict}
    _require(set(actual) == set(previous), "authoring_frame：原生Actor清单身份缺失或重复")
    states = {"x", "y", "z", "yawDeg", "vx", "vy", "vz", "speedMps"}
    for aid, original in previous.items():
        row = actual[aid]
        _require(set(row) == states | {"actorId", "nativeActorId", "blueprintId", "assetId", "assetVersion", "sourceSha256", "assetSha256"}
                 and all(_finite(row[key]) for key in states)
                 and all(row[key] == original[key] for key in ("nativeActorId", "blueprintId", "assetId", "assetVersion"))
                 and row["sourceSha256"] == original["assetSourceSha256"]
                 and math.isclose(row["speedMps"], math.sqrt(sum(row[key] ** 2 for key in ("vx", "vy", "vz"))), rel_tol=1e-6, abs_tol=1e-9),
                 "authoring_frame：同帧原生位姿、速度或资产身份不符")
        asset = next(item for item in plan["assets"] if item["assetId"] == row["assetId"] and item["version"] == row["assetVersion"])
        _require(row["assetSha256"] == asset["assetSha256"], "authoring_frame：资产配置摘要不符")
    actions = value["triggeredActions"]
    _require(type(actions) is list and len(actions) == len({(row.get("actorId"), row.get("index")) for row in actions if type(row) is dict}),
             "authoring_frame：动作证据无效或重复")
    specs = {row["id"]: row for row in plan["document"]["actors"]}
    for row in actions:
        _require(type(row) is dict and set(row) == {"actorId", "index"} and row["actorId"] in specs
                 and type(row["index"]) is int and 0 <= row["index"] < len(specs[row["actorId"]]["behaviors"]),
                 "authoring_frame：动作证据未绑定冻结行为")
    if segmented:
        # step=0 is the retained raw preparation view, checked separately
        # through the complete preparation evidence rather than a fake step.
        phase = "preparation" if step == 0 else "step"
        validate_road_grip_frame(plan, preparation, value.get("roadGripFrame"), phase=phase, frame=frame, seconds=seconds,
                                previous=previous_grip or (preparation.get("roadGripFrame") if step == 1 else None))
    if scripted:
        validate_scene_script_frame(plan, preparation, value["sceneScript"], frame=frame, seconds=seconds, run_id=run_id)
    return deepcopy(value)


def _grip_actor(grip, actor_id):
    return next(row for row in grip["actors"] if row["instanceId"] == actor_id)


def _grip_interval(plan, projection):
    _require(type(projection) is dict and set(projection) == {"roadId", "sectionId", "laneId", "sM"}
             and type(projection["roadId"]) is str and type(projection["sectionId"]) is int
             and type(projection["laneId"]) is int and _finite(projection["sM"]), "road_grip：车道投影字段或类型无效")
    road = next((row for row in plan["roadMaterialIndex"]["roads"] if row["roadId"] == projection["roadId"]), None)
    _require(road is not None and projection["sectionId"] == road["sectionId"] and projection["laneId"] in road["laneIds"]
             and 0 <= projection["sM"] < road["lengthM"], "road_grip：投影不是权威道路有效行驶车道")
    parts = [row for row in road["intervals"] if row["startM"] <= projection["sM"] < row["endM"]]
    _require(len(parts) == 1, "road_grip：投影无法唯一匹配半开区间")
    return parts[0]


def validate_road_grip_frame(plan, preparation, value, *, phase, frame, seconds, previous=None):
    fields = {"schemaVersion", "implementation", "sourceSha256", "semanticSha256", "worldId", "frame", "simulationTime", "phase", "physicalContactVerified", "actors"}
    _require(type(value) is dict and set(value) == fields and value["schemaVersion"] == "aw-hil.road-grip-frame/2"
             and value["implementation"] == "wheel-center-lane-projected-equivalent-tire-friction"
             and value["sourceSha256"] == plan["road"]["fileSha256"] and value["semanticSha256"] == plan["road"]["semanticSha256"]
             and value["worldId"] == preparation["runtimeIdentity"]["source"]["worldId"]
             and type(value["frame"]) is int and value["frame"] == frame and _finite(value["simulationTime"])
             and value["simulationTime"] == seconds and value["phase"] == phase and value["physicalContactVerified"] is False,
             "road_grip：逐轮等效证据来源、帧或真实性标识不符")
    specs = {row["id"]: row for row in plan["document"]["actors"] if row["kind"] == "vehicle"}
    actors = value["actors"]
    _require(type(actors) is list and len(actors) == len(specs) and {row.get("instanceId") for row in actors if type(row) is dict} == set(specs),
             "road_grip：逐车证据缺失或重复")
    native = {row["instanceId"]: row for row in preparation["actors"]}
    for row in actors:
        aid = row["instanceId"]
        spec, initial = specs[aid], native[aid]
        ref = spec["dynamicsProfile"]
        profile = next(item for item in plan["dynamics"] if (item["resourceId"], item["resourceVersion"]) == (ref["resourceId"], ref["resourceVersion"]))
        _require(set(row) == {"instanceId", "nativeActorId", "resourceSha256", "inputClock", "appliedForFrame", "readbackClock", "wheels"}
                 and type(row["nativeActorId"]) is int and row["nativeActorId"] == initial["nativeActorId"]
                 and row["resourceSha256"] == profile["configSha256"], "road_grip：原生车辆或档案身份不符")
        before, after = row["inputClock"], row["readbackClock"]
        _require(type(before) is dict and set(before) == {"frame", "simulationTime"}
                 and type(before["frame"]) is int and before["frame"] >= 0 and _finite(before["simulationTime"])
                 and before["simulationTime"] >= 0 and before["frame"] < frame
                 and type(row["appliedForFrame"]) is int and row["appliedForFrame"] == before["frame"] + 1
                 and after == {"frame": frame, "simulationTime": seconds}
                 and abs(seconds - before["simulationTime"] - (frame - before["frame"]) * .05) <= 1e-6
                 and (phase == "preparation" or row["appliedForFrame"] == frame), "road_grip：输入、应用或回读时钟不符")
        wheels = row["wheels"]
        _require(type(wheels) is list and len(wheels) == 4 and [wheel.get("position") for wheel in wheels if type(wheel) is dict] == ["FL", "FR", "RL", "RR"],
                 "road_grip：逐轮顺序或清单不完整")
        declared = {wheel["position"]: wheel for wheel in profile["config"]["nativePhysics"]["params"].get("wheels", [])}
        baseline = {wheel["position"]: wheel for wheel in initial["dynamicsReceipt"]["beforeParams"]["wheels"]}
        for index, wheel in enumerate(wheels):
            _require(set(wheel) == {"position", "centerWorldM", "projection", "segmentIndex", "requestedMu", "baselineSource", "baselineMultiplier",
                "previousTargetMultiplier", "targetMultiplier", "readbackMultiplier", "observedCenterWorldM", "observedProjection", "observedSegmentIndex"},
                "road_grip：逐轮证明字段不完整")
            for key in ("centerWorldM", "observedCenterWorldM"):
                _require(type(wheel[key]) is dict and set(wheel[key]) == {"x", "y", "z"} and all(_finite(number) for number in wheel[key].values()),
                         "road_grip：原生轮心世界坐标非有限")
            selected = _grip_interval(plan, wheel["projection"])
            observed = _grip_interval(plan, wheel["observedProjection"])
            position = wheel["position"]
            source = "frozen-dynamics" if "frictionMultiplier" in declared.get(position, {}) else "native-readback"
            base = declared.get(position, {}).get("frictionMultiplier", baseline[position]["frictionMultiplier"])
            target = base * selected["roadMu"] / .8
            _require(wheel["segmentIndex"] == selected["segmentIndex"] and type(wheel["segmentIndex"]) is type(selected["segmentIndex"])
                     and wheel["observedSegmentIndex"] == observed["segmentIndex"]
                     and type(wheel["observedSegmentIndex"]) is type(observed["segmentIndex"])
                     and wheel["requestedMu"] == selected["roadMu"] and wheel["baselineSource"] == source
                     and _finite(wheel["baselineMultiplier"]) and math.isclose(wheel["baselineMultiplier"], base, rel_tol=1e-6, abs_tol=1e-9)
                     and all(_finite(wheel[key]) and 0 <= wheel[key] <= 10 for key in ("previousTargetMultiplier", "targetMultiplier", "readbackMultiplier"))
                     and 0 <= target <= 10 and math.isclose(wheel["targetMultiplier"], target, rel_tol=1e-6, abs_tol=1e-9)
                     and math.isclose(wheel["readbackMultiplier"], target, rel_tol=1e-6, abs_tol=1e-9)
                     and (phase != "preparation" or selected["roadMu"] == observed["roadMu"]),
                     "road_grip：半开区间、固定基线、等效目标或原生回读不符")
            expected_previous = (baseline[position]["frictionMultiplier"] if phase == "preparation" else
                _grip_actor(previous, aid)["wheels"][index]["targetMultiplier"] if previous is not None else None)
            if expected_previous is not None:
                _require(math.isclose(wheel["previousTargetMultiplier"], expected_previous, rel_tol=1e-6, abs_tol=1e-9),
                         "road_grip：逐轮前目标与原始基线或上个确认帧不符")
    return deepcopy(value)
