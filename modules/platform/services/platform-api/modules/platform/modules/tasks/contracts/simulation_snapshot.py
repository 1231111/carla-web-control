"""Immutable Run evidence. A configuration binding is never an application receipt."""
from copy import deepcopy
import json
import os

from modules.simulation.api.ports import capability_registry as _port_simulation_capability_registry
registry_snapshot = _port_simulation_capability_registry.registry_snapshot
from modules.platform.modules.tasks.domain.dynamics_binding import UNBOUND_MESSAGE, binding_from_config, is_formal_config, normalize_binding, validate_frozen_binding
from modules.platform.modules.resource_library.contracts.dynamics_contract import validate_profile as validate_native_mass
from modules.platform.modules.tasks.domain.execution_preflight import content_hash, same_gateway
from modules.platform.modules.scenarios.contracts.native_scene_models import is_native, validate_native
from modules.algorithm_center.api.ports import sensor_rest_contract as _port_algorithm_center_sensor_rest_contract
is_sensor_rest = _port_algorithm_center_sensor_rest_contract.is_sensor_rest
validate_fault_plan = _port_algorithm_center_sensor_rest_contract.validate_fault_plan
from modules.simulation.api.ports import run_traffic as _port_simulation_run_traffic
behaviors = _port_simulation_run_traffic.behaviors
bound_traffic_plan = _port_simulation_run_traffic.bound_traffic_plan
validate_plan = _port_simulation_run_traffic.validate_plan


SCHEMA = "aw-hil.run-simulation-snapshot/1"
MAX_BYTES = 4 * 1024 * 1024
_COMPONENTS = frozenset(("scene", "map", "vehicle", "dynamics", "traffic", "behaviors",
                         "environment", "sensors", "faults", "algorithm", "cloudControl",
                         "bsm", "evaluation", "resources", "task", "execution"))
RUN_DEFAULTS = {"npcCount": 8, "seed": 42, "timeScale": 1.0, "durationSec": None,
                "dynamicsModel": None, "participants": None}


def dynamics_binding(snapshot):
    """Canonical binding frozen in a snapshot (execution or legacy task config)."""
    parts = snapshot["components"]
    execution = parts["execution"]["value"] or {}
    if execution.get("dynamicsBinding"):
        return normalize_binding(execution["dynamicsBinding"], ("ego",))
    task = parts["task"]["value"] or {}
    return binding_from_config(task.get("executionConfig") or {}, required=False)


def dynamics_required(snapshot):
    parts = snapshot["components"]
    execution = parts["execution"]["value"] or {}
    if "dynamicsBindingRequired" in execution:
        return execution["dynamicsBindingRequired"] is True
    task = parts["task"]["value"] or {}
    return is_formal_config(task.get("executionConfig") or {})


def dynamics_resource(snapshot):
    """The single ego profile row for the gateway, in legacy row shape."""
    parts = snapshot["components"]
    rows = parts["resources"]["value"]
    if not rows:
        return None
    if not isinstance(rows, list) or len(rows) != 1 or rows[0]["kind"] != "vehicle":
        raise ValueError("当前网关仅可执行单个匹配车辆的原生动力学档案，其余资源尚不支持应用和回读")
    row = rows[0]
    settings = validate_native_mass(row["value"])
    data = parts["scene"]["value"]
    task = parts["task"]["value"] or {}
    config = task.get("executionConfig") or {}
    execution = parts["execution"]["value"] or {}
    # Direct formal Runs carry mode/binding in the execution component;
    # task Runs carry them in the frozen task configuration.
    mode = config.get("mode") or execution.get("mode") or snapshot["mode"]
    if (not is_native(data) or mode != "single-ai" or snapshot["mode"] != "single-ai"
            or not data.get("map", {}).get("opendriveSha256")
            or settings["blueprintId"] != data["ego"]["typeId"]):
        raise ValueError("原生动力学档案要求匹配单车 AI 任务的 CARLA 蓝图与已采集的地图摘要")
    binding = dynamics_binding(snapshot)
    if binding is not None:
        frozen = [{**row, "vehicleKey": row.get("vehicleKey", "ego")}]
        validate_frozen_binding(binding, frozen, {"ego": data["ego"]["typeId"]})
    elif config.get("resourceVersions") != [{"type": "vehicle", "id": row["id"], "version": row["version"]}]:
        raise ValueError("原生动力学档案版本或摘要与任务不一致")
    if (type(row["version"]) is not int or row["version"] < 1 or type(row["id"]) is not str
            or not row["id"].strip() or len(row["id"]) > 128
            or row["sha256"] != content_hash(row["value"])):
        raise ValueError("原生动力学档案版本或摘要与任务不一致")
    return {key: deepcopy(row[key]) for key in ("kind", "id", "version", "sha256", "value")}


def _component(kind, value, identifier=None, version=None):
    return {"kind": kind, "id": identifier, "version": version, "sha256": content_hash(value),
            "value": deepcopy(value)}


def freeze_resources(config, catalogue):
    """Resolve exact resource revisions before bounded management history can expire."""
    from modules.platform.modules.tasks.domain.dynamics_binding import freeze_binding_resources
    binding = binding_from_config(config, required=False)
    bound_rows = freeze_binding_resources(binding, catalogue) if binding is not None else []
    versions = [ref for ref in config.get("resourceVersions", [])
                if not (binding is not None and isinstance(ref, dict) and ref.get("type") == "vehicle")]
    if not isinstance(versions, list):
        raise ValueError("resourceVersions must be an array")
    references = list(versions)
    if config.get("resourceIds"):
        if versions:
            raise ValueError("use either resourceVersions or legacy resourceIds")
        for key in config["resourceIds"]:
            current = catalogue.get(key) or {}
            references.append({"id": key, "type": current.get("type"), "version": current.get("version")})
    seen, result = set(), []
    for ref in references:
        if (not isinstance(ref, dict) or set(ref) != {"id", "version", "type"}
                or type(ref["id"]) is not str or type(ref["version"]) is not int
                or ref["version"] < 1 or ref["id"] in seen):
            raise ValueError("resourceVersions contains an invalid or duplicate version reference")
        key = ref["id"]
        current = catalogue.get(key)
        if not current or ref["type"] != current.get("type"):
            raise ValueError("resourceVersions: missing resource or mismatched type")
        row = next((r for r in (current, *current.get("history", []))
                    if r.get("version") == ref["version"]), None)
        if not row or not isinstance(row.get("config"), dict):
            raise ValueError("resourceVersions: requested version unavailable")
        seen.add(key)
        result.append(_component(ref["type"], row["config"], key, ref["version"]))
    return bound_rows + result


def freeze_evaluation(config, rule, metrics):
    if (not rule or config.get("ruleId", rule["id"]) != rule["id"]
            or config.get("ruleVersion", rule["version"]) != rule["version"]):
        raise ValueError("evaluationConfig: missing or inconsistent evaluation rule version")
    required = config.get("required", [])
    if not isinstance(required, list) or any(key not in rule["metrics"] for key in required):
        raise ValueError("evaluationConfig: invalid required metrics")
    if not rule["metrics"] or any(key not in metrics for key in rule["metrics"]):
        raise ValueError("evaluationConfig: incomplete metric definitions")
    return deepcopy({"rule": rule, "config": config, "metrics": {k: metrics[k] for k in rule["metrics"]}})


def task_configuration(task):
    if not task:
        return None
    return {k: deepcopy(task.get(k)) for k in ("id", "projectId", "testPlanId", "scenarioVersionId",
                                                "algorithmVersionId", "executionConfig", "evaluationConfig")}


def _identity(gateway):
    if not gateway:
        return None
    # Exclude moving clocks, receipt timestamps and health from configuration identity.
    return {"gatewayId": gateway["gatewayId"], "source": deepcopy(gateway["source"]),
            "sensors": sorted(deepcopy(gateway["sensors"]), key=lambda row: row["kind"])}


def build_snapshot(binding, cfg, task, resources, evaluation):
    scene = binding.get("scene") or {}
    data = scene.get("snapshot") or {}
    native = is_native(data)
    algorithm = binding.get("algorithm") or {}
    source = algorithm.get("snapshot") or {}
    vehicle = data.get("ego" if native else "egoVehicle")
    dynamics = (vehicle or {}).get("physics" if native else "dynamics")
    road = data.get("map")
    actors = data.get("traffic")
    if "trafficPlan" in cfg:
        actors = validate_plan(cfg["trafficPlan"])
        actions = behaviors(actors)
    else:
        actions = None if actors is None else [{"id": row.get("id"), "behavior": row.get("behavior")} for row in actors]
    task_cfg = (task or {}).get("executionConfig") or {}
    sensors = ({"nativeSensors": data.get("nativeSensors"), "auxiliarySources": data.get("auxiliarySources")}
               if native else data.get("sensors"))
    if cfg.get("sensorOverrides") is not None or task_cfg.get("sensorOverrides") is not None:
        from modules.platform.modules.resource_library.contracts.sensor_override_contract import validate_overrides
        overrides = validate_overrides(cfg.get("sensorOverrides", task_cfg.get("sensorOverrides")))
        sensors = {"scene": sensors, "overrides": overrides}
    version = scene.get("version")
    rule = evaluation["rule"]
    # A direct Run against a captured native scene is a formal entrance;
    # a non-native candidate without formal markers stays a legacy draft.
    required = bool(is_formal_config(cfg) or is_formal_config(task_cfg)
                    or cfg.get("dynamicsBindingRequired") is True
                    or (not task and native and scene.get("versionId")))
    try:
        bound_dynamics = binding_from_config(cfg if cfg.get("dynamicsBinding") or cfg.get("resourceVersions")
                                       else task_cfg, required=False)
    except ValueError:
        bound_dynamics = None  # check_execution reports the Chinese binding error
    execution = {"target": cfg.get("executionTarget"), "scenarioId": scene.get("scenarioId"),
                 "gateway": _identity(binding.get("gateway")),
                 "mode": cfg.get("mode") or task_cfg.get("mode"),
                 "dynamicsBinding": bound_dynamics, "dynamicsBindingRequired": required,
                 "sensorAlgorithmKinds": source["params"]["sensors"] if is_sensor_rest(source) else None,
                 "requested": {key: cfg.get(key, value) for key, value in RUN_DEFAULTS.items()}}
    from modules.platform.modules.tasks.domain.authoring_execution import is_authoring, verify_plan, plan_hash
    authored = is_authoring(data)
    if authored:
        plan = verify_plan(binding.get("authoringPlan"))
        if binding.get("authoringPlanHash") != plan_hash(plan):
            raise ValueError("制作运行计划与绑定摘要不一致")
        document = plan["document"]
        vehicle = next(actor for actor in document["actors"] if actor["role"] == "ego")
        dynamics = plan["dynamics"]
        road = plan["road"]
        actors = [actor for actor in document["actors"] if actor["role"] != "ego"]
        actions = [{"actorId": actor["id"], "behaviors": actor["behaviors"]} for actor in document["actors"]]
        execution.update(authoringPlan=deepcopy(plan), authoringPlanHash=plan_hash(plan),
                         dynamicsBinding=None, dynamicsBindingRequired=False)
    components = {
        "scene": _component("scene", scene.get("snapshot"), scene.get("versionId"), version),
        # A name or asset pointer cannot establish the hash of the underlying OpenDRIVE bytes.
        "map": _component("map", {"reference": road, "openDriveSha256": (road or {}).get("fileSha256" if authored else "opendriveSha256")},
                          (road or {}).get("nativeName" if native else "mapId"), version),
        "vehicle": _component("vehicle", vehicle, (vehicle or {}).get("actorId" if native else "id"), version),
        "dynamics": _component("dynamics", dynamics, version=version),
        "traffic": _component("traffic", actors, version=version),
        "behaviors": _component("behaviors", actions, version=version),
        "environment": _component("environment", document["environment"] if authored else data.get("nativeWeather" if native else "environment"), version=version),
        "sensors": _component("sensors", sensors, version=version),
        "faults": _component("faults", cfg.get("faults"), version=version),
        # Full algorithm settings remain in the private execution binding. Do not publish
        # endpoints or credentials into the replay catalogue.
        "algorithm": _component("algorithm", {"reference": algorithm.get("reference"),
            "snapshotHash": algorithm.get("snapshotHash")}, source.get("id"), source.get("version")),
        "cloudControl": _component("cloudControl", cfg.get("cloudControl")),
        "bsm": _component("bsm", cfg.get("bsm")),
        "evaluation": _component("evaluation", evaluation, rule["id"], rule["version"]),
        "resources": _component("resources", resources),
        "task": _component("task", task_configuration(task), task.get("id") if task else None, 1 if task else None),
        "execution": _component("execution", execution),
    }
    result = {"schemaVersion": SCHEMA, "mode": cfg.get("mode", "single-ai"),
              "capabilityRegistry": registry_snapshot(), "components": components, "productionAccepted": False}
    result["sha256"] = content_hash(result)
    return verify_snapshot(result)


def _check_digest(obj):
    if not isinstance(obj, dict) or obj.get("sha256") != content_hash({k: v for k, v in obj.items() if k != "sha256"}):
        raise ValueError("simulation snapshot digest mismatch")


def verify_snapshot(snapshot):
    """Verify a self-contained historical snapshot without consulting today's assets."""
    try:
        _check_digest(snapshot)
        if snapshot["schemaVersion"] != SCHEMA or snapshot["productionAccepted"] is not False:
            raise ValueError("unsupported simulation snapshot schema or acceptance claim")
        registry = snapshot["capabilityRegistry"]
        _check_digest(registry)
        if registry["productionAccepted"] is not False or not any(m["id"] == snapshot["mode"] for m in registry["modes"]):
            raise ValueError("invalid simulation mode or registry")
        components = snapshot["components"]
        if set(components) != _COMPONENTS:
            raise ValueError("incomplete simulation snapshot")
        for kind, row in components.items():
            if row["kind"] != kind:
                raise ValueError("invalid simulation component kind")
        for row in components.values():
            if (set(row) != {"kind", "id", "version", "value", "sha256"}
                    or content_hash(row["value"]) != row["sha256"]):
                raise ValueError("invalid simulation component digest")
        for row in components["resources"]["value"]:
            if (set(row) not in ({"kind", "id", "version", "value", "sha256"},
                                 {"vehicleKey", "kind", "id", "version", "value", "sha256"})
                    or content_hash(row["value"]) != row["sha256"]):
                raise ValueError("invalid simulation component digest")
        execution = components["execution"]["value"] or {}
        if execution.get("dynamicsBinding") is not None:
            normalize_binding(execution["dynamicsBinding"], ("ego",))
        bound_traffic_plan(snapshot)
        evaluation = components["evaluation"]
        value = evaluation["value"]
        rule = value["rule"]
        if (rule["id"] != evaluation["id"] or rule["version"] != evaluation["version"]
                or freeze_evaluation(value["config"], rule, value["metrics"]) != value):
            raise ValueError("invalid frozen evaluation configuration")
        if len(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_BYTES:
            raise ValueError("simulation snapshot exceeds archive limit")
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("invalid simulation snapshot") from exc
    return snapshot


def verify_link(snapshot, expected_hash, scenario_id, version_id, scene_hash, algorithm_id, algorithm_hash, gateway, *, authoring_evidence=None):
    components = verify_snapshot(snapshot)["components"]
    execution = components["execution"]["value"]
    if (snapshot["sha256"] != expected_hash or execution["scenarioId"] != scenario_id
            or components["scene"]["id"] != version_id or components["scene"]["sha256"] != scene_hash
            or components["algorithm"]["value"] != {"reference": algorithm_id, "snapshotHash": algorithm_hash}):
        raise ValueError("simulation snapshot differs from Run binding")
    if authoring_evidence is not None:
        from modules.platform.modules.tasks.domain.authoring_execution import verify_identity_evidence
        plan = execution.get("authoringPlan")
        verify_identity_evidence(plan, gateway, authoring_evidence)
        flat = authoring_evidence["authoringInitializationCommand"]["binding"]
        if (execution["gateway"] != _identity(authoring_evidence["originGateway"])
                or flat.get("algorithmVersionId") != algorithm_id or flat.get("algorithmSnapshotHash") != algorithm_hash
                or plan["scenarioId"] != scenario_id or plan["scenarioVersionId"] != version_id
                or plan["sceneSnapshotHash"] != scene_hash):
            raise ValueError("authoring runtime proof differs from the immutable Run binding")
    elif execution["gateway"] != _identity(gateway):
        raise ValueError("simulation snapshot differs from Run binding")


def verify_replay(record):
    recording = record.get("recording") or {}
    if "simulationSnapshot" not in record and "simulationSnapshotHash" not in recording:
        return
    try:
        verify_link(record["simulationSnapshot"], recording["simulationSnapshotHash"], record["scenarioId"],
                    recording["scenarioVersionId"], record["snapshotHash"], recording["algorithmVersionId"],
                    recording["algorithmSnapshotHash"], recording["gateway"], authoring_evidence=recording.get("authoringEvidence"))
        execution = record["simulationSnapshot"]["components"]["execution"]["value"]
        if execution.get("authoringPlan") is not None:
            from modules.platform.modules.tasks.domain.authoring_execution import verify_cleanup_evidence
            evidence = recording.get("authoringEvidence")
            if not isinstance(evidence, dict):
                raise ValueError("missing authoring replay preparation and cleanup evidence")
            verify_cleanup_evidence(execution["authoringPlan"], evidence)
            flat = evidence["authoringInitializationCommand"]["binding"]
            if flat["runId"] != record["runId"] or flat["runRecordId"] != record["recordId"]:
                raise ValueError("authoring replay evidence refers to a different Run")
            from modules.platform.modules.tasks.domain.authoring_execution import validate_frame as validate_authoring_frame
            start, end = recording["start"], recording["end"]
            previous_grip = evidence["authoringPreparation"].get("roadGripFrame")
            previous_frame = start["frame"]
            for row in sorted([*record.get("frames", []), *record.get("unrenderableFrames", [])], key=lambda item: item["recordedFrame"]["frame"]):
                measurement = row["recordedFrame"]
                if (not start["frame"] < measurement["frame"] <= end["frame"]
                        or not start["simulationTime"] < measurement["simulationTime"] <= end["simulationTime"]):
                    raise ValueError("authoring replay frame is outside its Run boundary")
                validate_authoring_frame(execution["authoringPlan"], evidence["authoringPreparation"], row.get("authoringFrame"),
                    frame=measurement["frame"], seconds=measurement["simulationTime"], step=measurement["frame"] - start["frame"],
                    previous_grip=previous_grip if measurement["frame"] == previous_frame + 1 else None)
                previous_frame = measurement["frame"]
                previous_grip = row["authoringFrame"].get("roadGripFrame")
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError("incomplete simulation snapshot in replay") from exc


def check_execution(snapshot, binding, *, enforce_dynamics_binding=True):
    """Called before lease acquisition/start, never by frame stepping or safety stop.

    Archive integrity verification passes enforce_dynamics_binding=False so
    historical unbound Runs remain readable/verifiable; admission gates
    (preflight/initialize/start) enforce the formal binding.
    """
    from modules.simulation.modules.live_engine.api.ports import emergency_stop as _port_live_engine_emergency_stop
    check_snapshot = _port_live_engine_emergency_stop.check_snapshot
    check_snapshot(snapshot, binding)
    components = snapshot["components"]
    if snapshot["mode"] == "multi-vut":
        raise ValueError("单车网关禁止执行四车任务，需独立四车网关与已冻结的云控策略")
    mode = next(m for m in snapshot["capabilityRegistry"]["modes"] if m["id"] == snapshot["mode"])
    if mode["status"] not in ("supported", "partial"):
        raise ValueError(mode["reason"])
    from modules.platform.modules.tasks.domain.authoring_execution import is_authoring, verify_plan, plan_hash
    if is_authoring(components["scene"]["value"]):
        execution = components["execution"]["value"]
        plan = verify_plan(execution.get("authoringPlan"))
        if (execution.get("authoringPlanHash") != plan_hash(plan)
                or binding.get("authoringPlanHash") != plan_hash(plan)
                or binding.get("authoringPlan") != plan
                or plan["sceneSnapshotHash"] != components["scene"]["sha256"]
                or plan["scenarioVersionId"] != components["scene"]["id"]
                or not (binding.get("algorithm") or {}).get("reference")
                or snapshot["mode"] != "single-ai"):
            raise ValueError("制作运行计划、场景/算法版本或支持模式不一致")
        task = components["task"]["value"] or {}
        if (set(task.get("executionConfig") or {}) - {"mode", "executionTarget", "expectedGateway"}
                or any(components[key]["value"] is not None for key in ("cloudControl", "bsm", "faults"))
                or components["resources"]["value"]):
            raise ValueError("制作任务不接受兼容投影或附加资源覆盖，必须使用完整制作原文")
        return
    if enforce_dynamics_binding:
        if dynamics_required(snapshot) and dynamics_resource(snapshot) is None:
            raise ValueError(UNBOUND_MESSAGE)
        dynamics_resource(snapshot)
    if any(components[key]["value"] is not None for key in ("cloudControl", "bsm")):
        raise ValueError("当前网关无法执行云控或 BSM 配置")
    scene = components["scene"]
    if not scene["id"] or not (binding.get("algorithm") or {}).get("reference"):
        raise ValueError("需要已发布的场景和算法版本")
    task = components["task"]["value"]
    task_config = (task or {}).get("executionConfig") or {}
    plan = components["faults"]["value"]
    if plan is not None or "faults" in task_config:
        algorithm = binding["algorithm"].get("snapshot")
        if (not is_sensor_rest(algorithm) or snapshot["mode"] != "single-ai" or task_config.get("mode") != "single-ai"
                or content_hash(task_config.get("faults")) != components["faults"]["sha256"]):
            raise ValueError("传感器故障要求绑定原生场景、单车任务与传感器 REST 算法")
        validate_fault_plan(plan, algorithm["params"]["sensors"])
        if os.environ.get("AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS") != "1":
            raise ValueError("传感器故障仅允许在显式启用的隔离测试环境中执行")
    if "mode" in task_config:
        data = scene["value"]
        if not is_native(data):
            raise ValueError("当前工作台仅可执行已采集的 CARLA 原生场景版本")
        validate_native(data)
        if not components["map"]["value"]["openDriveSha256"]:
            raise ValueError("原生场景缺少 OpenDRIVE 内容摘要，请更新网关并重新采集")
        if not binding.get("gateway") or not same_gateway(data["identity"], binding["gateway"]):
            raise ValueError("当前网关与场景采集身份不同，需重新采集")
        allowed = {"executionTarget", "mode", "resourceVersions", "resourceIds", "dynamicsBinding",
                   "expectedGateway", "faults", "trafficPlan", "brakeTest", "sensorOverrides"}
        if set(task_config) - allowed:
            raise ValueError("当前原生场景不支持附加执行参数，禁止忽略未应用配置")


def verify_run(record, *, enforce_dynamics_binding=False):
    try:
        binding = record["executionBinding"]
        snapshot = record["simulationSnapshot"]
        scene, algorithm = binding["scene"], binding["algorithm"]
        verify_link(snapshot, binding["simulationSnapshotHash"], record["scenarioId"], record["versionId"],
                    record["snapshotHash"], algorithm["reference"], algorithm["snapshotHash"], binding["gateway"])
        components = snapshot["components"]
        requested = components["execution"]["value"]["requested"]
        if (record.get("taskId") != components["task"]["id"]
                or record["algorithmVersionId"] != algorithm["reference"]
                or record["executionTarget"] != components["execution"]["value"]["target"]
                or any(record[k] != requested[k] for k in ("npcCount", "seed", "timeScale", "durationSec"))
                or record["version"] != components["scene"]["version"] or record["version"] != scene["version"]
                or record["versionId"] != scene["versionId"] or record["scenarioId"] != scene["scenarioId"]
                or record["snapshotHash"] != scene["snapshotHash"] or content_hash(scene["snapshot"]) != scene["snapshotHash"]
                or content_hash(algorithm["snapshot"]) != algorithm["snapshotHash"]):
            raise ValueError("simulation snapshot binding changed")
        check_execution(snapshot, binding, enforce_dynamics_binding=enforce_dynamics_binding)
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError("incomplete Run simulation snapshot") from exc
