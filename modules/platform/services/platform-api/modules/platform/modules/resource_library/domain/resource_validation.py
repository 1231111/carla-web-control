"""Resource/scenario/algorithm validation (extracted verbatim from main).

In-memory tables are fetched through a provider main injects via bind()
before _load_management() runs, so rebinding main.<table> (tests do this)
stays visible. main re-exports every name; no behavior change.
"""
from __future__ import annotations

import copy
import math
import re

from fastapi import HTTPException

from modules.platform.modules.tasks.contracts import simulation_snapshot
from modules.platform.modules.resource_library.domain import vehicle_physics
from modules.algorithm_center.api.ports import process_contract as _port_algorithm_center_process_contract
is_algorithm_process = _port_algorithm_center_process_contract.is_algorithm_process
algorithm_process_trial = _port_algorithm_center_process_contract.trial_run
validate_algorithm_process_registration = _port_algorithm_center_process_contract.validate_algorithm_process_registration
from modules.algorithm_center.api.ports import braking_contract as _port_algorithm_center_braking_contract
validate_braking_registration = _port_algorithm_center_braking_contract.validate_braking_registration
from modules.algorithm_center.api.ports import catalog_application as _port_algorithm_center_catalog
_algorithm_check_contract = _port_algorithm_center_catalog.check_contract
from modules.platform.modules.resource_library.domain.catalog import ALGORITHM_PROTOCOLS, CONTRACT_FIELD_TYPES, DYNAMICS_PARAM_KEYS, RESOURCE_CONFIG_KEYS, RESOURCE_HISTORY_LIMIT, SENSOR_CAPABILITY_MAP, SENSOR_TYPES, VEHICLE_MODEL_IDS, VEHICLE_MODEL_INFO
from modules.platform.modules.resource_library.contracts.dynamics_contract import capability_matrix, target_carla_version
from modules.platform.modules.resource_library.contracts.dynamics_contract import validate_profile as validate_dynamics_profile
from modules.platform.modules.tasks.api.ports import execution_preflight as _port_tasks_execution_preflight
content_hash = _port_tasks_execution_preflight.content_hash
from modules.platform.modules.resource_library.domain.actor_assets import referenced_dynamics_versions
from modules.platform.modules.scenarios.api.ports import scenario_fields as _port_scenarios_scenario_fields
SCENARIO_STATUSES = _port_scenarios_scenario_fields.SCENARIO_STATUSES
from modules.platform.modules.scenarios.contracts.scene_models import CLOCK_TIME_RE, LIGHTINGS, ROAD_STATES
from modules.algorithm_center.api.ports import sensor_rest_contract as _port_algorithm_center_sensor_rest_contract
validate_sensor_rest_registration = _port_algorithm_center_sensor_rest_contract.validate_sensor_rest_registration
from modules.simulation.api.ports import simulation as _port_simulation_simulation
TIMES_OF_DAY = _port_simulation_simulation.TIMES_OF_DAY
WEATHERS = _port_simulation_simulation.WEATHERS

_table_provider = None


def _table(name: str) -> dict:
    return _table_provider(name)


def _load_management() -> None:  # replaced by bind()
    raise RuntimeError("resource_validation.bind() not called")


def bind(**tables):
    globals().update(tables)


def _slug_code(name: str | None, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or fallback


def _unique_project_code(base: str) -> str:
    taken = {p.get("code") for p in _table("projects").values()}
    code, n = base, 2
    while code in taken:
        code = f"{base}-{n}"
        n += 1
    return code


def _unique_scenario_code(project_id: str | None, base: str,
                          exclude_id: str | None = None) -> str:
    taken = {s.get("code") for sid, s in _table("scenarios").items()
             if sid != exclude_id and s.get("projectId") == project_id}
    code, n = base, 2
    while code in taken:
        code = f"{base}-{n}"
        n += 1
    return code


def _validate_scenario_assignment(project_id: str | None, code: str | None,
                                  status: str | None,
                                  exclude_id: str | None = None) -> str | None:
    """Validate a scenario's §11 assignment. Field-level error or None.

    Empty-string projectId means "unassigned" (the P16 unassign
    sentinel — PUT null is indistinguishable from "not sent").
    """
    if project_id == "":
        project_id = None
    if status is not None and status not in SCENARIO_STATUSES:
        return f"status: must be one of {', '.join(SCENARIO_STATUSES)}"
    if project_id is not None:
        proj = _table("projects").get(project_id)
        if not proj:
            return f"projectId: project {project_id} not found"
        if proj.get("status") == "archived":
            return f"projectId: project '{proj.get('name')}' is archived"
    if code is not None:
        code = code.strip()
        if not code:
            return "code: must not be empty"
        for sid, s in _table("scenarios").items():
            if (sid != exclude_id and s.get("projectId") == project_id
                    and s.get("code") == code):
                return f"code: code '{code}' already exists in this project"
    return None


def _validate_resource_ids(resource_ids: list | None) -> str | None:
    if not resource_ids:
        return None
    for rid in resource_ids:
        if rid not in _table("resources"):
            return f"resourceIds: resource {rid} not found"
    return None


# --- resource config validation + capabilities -----------------------------

def _validate_resource_config(res_type: str, config: dict) -> list[str]:
    """Validate a resource config against its real sources. Field errors."""
    issues: list[str] = []
    if not isinstance(config, dict):
        return ["config: must be an object"]
    unknown = sorted(set(config) - RESOURCE_CONFIG_KEYS[res_type])
    for key in unknown:
        issues.append(f"config.{key}: unknown key for type '{res_type}'")
    if res_type == "vehicle":
        model = config.get("model")
        if model not in VEHICLE_MODEL_IDS:
            issues.append(
                f"config.model: must be one of {', '.join(VEHICLE_MODEL_IDS)}")
        role = config.get("role")
        if role is not None and role not in ("ego", "traffic"):
            issues.append("config.role: must be 'ego' or 'traffic'")
        elif (role is not None and isinstance(model, str) and model in VEHICLE_MODEL_INFO
                and role != VEHICLE_MODEL_INFO[model]["role"]):
            issues.append(
                f"config.role: model '{model}' is a "
                f"{VEHICLE_MODEL_INFO[model]['role']} model")
        dyn = config.get("dynamics")
        if dyn is not None:
            if not isinstance(dyn, dict):
                issues.append("config.dynamics: must be an object")
            else:
                for key in sorted(set(dyn) - DYNAMICS_PARAM_KEYS):
                    issues.append(f"config.dynamics.{key}: unknown dynamics key")
                for key, val in dyn.items():
                    if key == "dynamicsModel":
                        if val not in ("kinematic", "bicycle"):
                            issues.append(
                                "config.dynamics.dynamicsModel: must be "
                                "'kinematic' or 'bicycle'")
                    elif type(val) not in (int, float) or not -2**53 < val < 2**53 or not math.isfinite(val):
                        issues.append(f"config.dynamics.{key}: finite number required")
        if "nativePhysics" in config:
            try:
                simulation_snapshot.validate_native_mass(config)
            except ValueError as exc:
                issues.append(f"config.nativePhysics: {exc}")
        if "physicsProfile" in config:
            try:
                vehicle_physics.validate_profile(config)
            except (ValueError, OverflowError) as exc:
                issues.append(f"config.physicsProfile: {exc}")
    elif res_type == "sensor":
        stype = config.get("sensorType")
        if stype not in SENSOR_TYPES:
            issues.append(
                f"config.sensorType: must be one of {', '.join(SENSOR_TYPES)}")
        params = config.get("params")
        if params is not None and not isinstance(params, dict):
            issues.append("config.params: must be an object")
        mount = config.get("mount")
        if mount is not None and not isinstance(mount, dict):
            issues.append("config.mount: must be an object")
    elif res_type == "environment":
        weather = config.get("weather")
        if weather not in WEATHERS:
            issues.append(
                f"config.weather: must be one of {', '.join(WEATHERS)}")
        friction = config.get("friction")
        if friction is not None:
            if not isinstance(friction, (int, float)) or isinstance(friction, bool) \
                    or not 0.1 <= friction <= 0.9:
                issues.append("config.friction: must be 0.1..0.9")
        for key in ("rain", "fog", "snow"):
            val = config.get(key)
            if val is not None and (
                    not isinstance(val, (int, float)) or isinstance(val, bool)
                    or not 0.0 <= val <= 1.0):
                issues.append(f"config.{key}: must be 0..1")
        road = config.get("roadState")
        if road is not None and road not in ROAD_STATES:
            issues.append(f"config.roadState: must be one of {', '.join(ROAD_STATES)}")
        clock = config.get("clockTime")
        if clock is not None and not CLOCK_TIME_RE.match(str(clock)):
            issues.append("config.clockTime: must be HH:MM")
        lighting = config.get("lighting")
        if lighting is not None and lighting not in LIGHTINGS:
            issues.append(f"config.lighting: must be one of {', '.join(LIGHTINGS)}")
        tod = config.get("timeOfDay")
        if tod is not None and tod not in TIMES_OF_DAY:
            issues.append(f"config.timeOfDay: must be one of {', '.join(TIMES_OF_DAY)}")
    return issues


def _resource_capabilities(res_type: str, config: dict) -> dict:
    """Capabilities derived from the real config — never invented."""
    if res_type == "vehicle":
        info = VEHICLE_MODEL_INFO.get(config.get("model"), {})
        caps = {"model": config.get("model"), "label": info.get("label"),
                "role": info.get("role"), "engine": info.get("engine"),
                "lengthM": info.get("lengthM"), "widthM": info.get("widthM"),
                "realModel": info.get("realModel")}
        if info.get("note"):
            caps["note"] = info["note"]
        if "nativePhysics" in config:
            profile = config["nativePhysics"]
            target = target_carla_version(profile)
            matrix = {row["key"]: row["versions"] for row in capability_matrix()["parameters"]}
            params = {"massKg": profile["massKg"]} if "massKg" in profile else profile.get("params") or {}
            keys = [key for key in params if key != "wheels"] + [
                f"wheels.{field}" for wheel in params.get("wheels", [])
                for field in wheel if field != "position"]
            caps["nativePhysics"] = {"blueprintId": profile["blueprintId"],
                "schemaVersion": profile["schemaVersion"], "targetCarlaVersion": target,
                "parameterStatuses": {key: (matrix[key][target]["status"] if target else "legacy-undeclared")
                                      for key in sorted(set(keys))},
                "sha256": content_hash(config), "applied": False, "calibrationStatus": "not-verified"}
        if "physicsProfile" in config:
            profile = config["physicsProfile"]
            caps["physicsProfile"] = {"sourceKind": profile["source"]["kind"],
                "blueprintId": profile["source"]["blueprintId"], "sha256": profile["sha256"],
                "applied": False, "calibrationStatus": "not-verified"}
        return caps
    if res_type == "sensor":
        row = SENSOR_CAPABILITY_MAP.get(config.get("sensorType"), {})
        return {"sensorType": config.get("sensorType"), "carla": row.get("carla"),
                "note": row.get("note")}
    return {"weather": config.get("weather"), "supportsFriction": False,
            "note": "CARLA 网关尚未应用全局附着系数"}


def _verify_stored_vehicle(rec):
    config = rec.get("config") or {}
    history = rec.get("history") or []
    if ("nativePhysics" in config or "nativePhysics" in (rec.get("capabilities") or {})
            or any("nativePhysics" in item.get("config", {}) for item in history)):
        # Stored legacy profiles load even if a later matrix would reject
        # re-saving them; binding/freezing enforces the matrix instead.
        latest = validate_dynamics_profile(config, enforce_capability=False)
        if type(rec["version"]) is not int or rec["version"] < 1 or len(history) != min(rec["version"] - 1, RESOURCE_HISTORY_LIMIT):
            raise ValueError("invalid native mass history")
        for offset, item in enumerate(history, 1):
            old = validate_dynamics_profile(item["config"], enforce_capability=False)
            if (type(item["version"]) is not int or item["version"] != rec["version"] - offset
                    or old["blueprintId"] != latest["blueprintId"]):
                raise ValueError("invalid native mass version or blueprint history")
        rec["capabilities"] = _resource_capabilities("vehicle", config)
    if ("physicsProfile" in config or "physicsProfile" in (rec.get("capabilities") or {})
            or any("physicsProfile" in item.get("config", {}) for item in history)):
        if (type(rec.get("version")) is not int or rec["version"] < 1 or
                len(history) != min(RESOURCE_HISTORY_LIMIT, rec["version"] - 1)):
            raise ValueError("invalid vehicle profile version or truncated history")
        if _validate_resource_config("vehicle", config):
            raise ValueError("invalid vehicle evidence")
        latest = config["physicsProfile"]
        seen_legacy = False
        for i, item in enumerate(history, start=1):
            if type(item["version"]) is not int or item["version"] != rec["version"] - i:
                raise ValueError("invalid vehicle history ordering")
            if "physicsProfile" in item["config"]:
                old = vehicle_physics.validate_profile(item["config"])
                if seen_legacy or any(latest["source"][key] != old["source"][key] for key in ("kind", "blueprintId")):
                    raise ValueError("mixed profile history")
            else:
                seen_legacy = True
        rec["capabilities"] = _resource_capabilities("vehicle", config)




def _resource_references(resource_id: str) -> list[dict]:
    """Who references this resource (scenarios / plans / tasks)."""
    refs: list[dict] = []
    for sc in _table("scenarios").values():
        if resource_id in (sc.get("resourceIds") or []):
            refs.append({"type": "scenario", "id": sc["id"],
                         "name": sc.get("name")})
    def bound(cfg):
        cfg = cfg or {}
        binding = cfg.get("dynamicsBinding") or {}
        if isinstance(binding, dict) and binding.get("id") == resource_id:
            return True
        if isinstance(binding, dict) and any(
                row.get("resourceId") == resource_id
                for row in binding.get("vehicles") or [] if isinstance(row, dict)):
            return True
        return any(ref.get("id") == resource_id
                   for ref in cfg.get("resourceVersions") or [] if isinstance(ref, dict))
    for plan in _table("test_plans").values():
        for i, case in enumerate(plan.get("cases") or []):
            if (resource_id in (case.get("resourceIds") or []) or bound(case)
                    or bound(case.get("executionConfig"))):
                refs.append({"type": "test-plan", "id": plan["id"],
                             "name": plan.get("name"), "case": i})
    for task in _table("test_tasks").values():
        cfg = task.get("executionConfig") or {}
        if (resource_id in (cfg.get("resourceIds") or []) or bound(cfg)
                or any(r.get("id") == resource_id for r in (cfg.get("resourceVersions") or []) if isinstance(r, dict))):
            refs.append({"type": "test-task", "id": task["id"],
                         "name": task.get("name")})
    refs.extend(referenced_dynamics_versions(_table("resources"), _table("scenarios"),
                                            _table("scenario_versions"), resource_id))
    return refs


# --- algorithm contract ----------------------------------------------------

def _check_algorithm_contract(algorithm: dict) -> list[dict]:
    """Structural validation of the declared input/output contract.

    This checks the DECLARATION only — it never claims a live
    connection. A passing check means "contract valid, not connected".
    """
    return _algorithm_check_contract(algorithm)


def _resolve_algorithm_version(ref: str) -> tuple[dict, int]:
    """Resolve "algorithmId" (current version) or "algorithmId@vN"."""
    catalog = globals().get("_algorithm_catalog")
    if callable(catalog):
        catalog = catalog()
    if catalog is None:
        raise RuntimeError("algorithm-center port was not bound")
    try:
        snapshot = catalog.resolve_version(ref)
    except Exception as exc:
        if hasattr(exc, "status"):
            raise HTTPException(exc.status, exc.message) from exc
        raise
    return copy.deepcopy(snapshot["snapshot"]), snapshot["version"]


def _resolve_scenario_version(version_id: str) -> tuple[dict, dict]:
    """Resolve a scenario version record id to (scenario, version record)."""
    for sc_id, versions in _table("scenario_versions").items():
        for v in versions:
            if v["id"] == version_id:
                return _table("scenarios")[sc_id], v
    raise HTTPException(404, f"scenario version {version_id} not found")

