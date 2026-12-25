"""Unified dynamics binding semantics for every formal entrance.

One binding shape is used by workstation tasks, brake trials, test-task
creation, plan-generated tasks, the four-VUT cloud task and direct formal
Runs:

    executionConfig.dynamicsBinding = {
      "schemaVersion": "aw-hil.dynamics-binding/1",
      "mode": "single" | "per-vehicle" | "uniform",
      "vehicles": [{"vehicleKey": "ego" | "V1".."V4",
                    "resourceId": ..., "resourceVersion": ...,
                    "resourceType": "vehicle"}, ...]}

- single: exactly one ego vehicle (single-ai / brake / direct Run).
- per-vehicle: exactly V1..V4, each bound to its own profile version
  (the same resource may repeat at the same version).
- uniform: one profile expanded to V1..V4 at freeze time; the stored
  binding is always the expanded per-vehicle form so snapshots never
  depend on expansion rules later.

Legacy single-vehicle tasks that only carry
``resourceVersions=[{type: vehicle, id, version}]`` normalize to the same
single binding. ``resourceIds`` (unversioned) is a draft/legacy reference
only and never satisfies a formal binding.

Formal entrances are those declaring a simulation mode or a formal marker
(brakeTest / trafficPlan / faults / cloudControl / bsm). Formal tasks
without a binding are rejected at creation with a Chinese error.
Non-formal drafts (no mode, no marker) may stay unbound; historical tasks
already stored unbound remain readable, but submitting/initializing them
is blocked until they are recreated with a binding.
"""
from copy import deepcopy

from modules.platform.modules.resource_library.contracts.dynamics_contract import effective_params, matches, parameter_meta, parameter_names, target_carla_version, validate_profile
from modules.platform.modules.tasks.domain.execution_preflight import content_hash

BINDING_SCHEMA = "aw-hil.dynamics-binding/1"
REPORT_SCHEMA = "aw-hil.dynamics-report/1"
VUT_KEYS = ("V1", "V2", "V3", "V4")
FORMAL_MARKERS = ("brakeTest", "trafficPlan", "faults", "cloudControl", "bsm")
UNBOUND_MESSAGE = ("正式任务必须绑定车辆动力学档案：请在 executionConfig.dynamicsBinding "
                   "中为每辆车指定动力学档案资源及版本后再创建")


def is_formal_config(cfg):
    cfg = cfg or {}
    return bool(cfg.get("mode") or any(key in cfg for key in FORMAL_MARKERS))


def expected_vehicle_keys(cfg):
    cfg = cfg or {}
    if cfg.get("mode") == "multi-vut" or "cloudControl" in cfg or "bsm" in cfg:
        return VUT_KEYS
    return ("ego",)


def _ref(row):
    if (type(row) is not dict or set(row) != {"vehicleKey", "resourceId", "resourceVersion", "resourceType"}
            or type(row["vehicleKey"]) is not str or not row["vehicleKey"]
            or type(row["resourceId"]) is not str or not row["resourceId"].strip()
            or len(row["resourceId"]) > 128 or type(row["resourceVersion"]) is not int
            or row["resourceVersion"] < 1 or row["resourceType"] != "vehicle"):
        raise ValueError("动力学绑定 vehicles 每项必须是 {vehicleKey, resourceId, resourceVersion, "
                         "resourceType: vehicle}，且版本为正整数")
    return {"vehicleKey": row["vehicleKey"], "resourceId": row["resourceId"],
            "resourceVersion": row["resourceVersion"], "resourceType": "vehicle"}


def normalize_binding(raw, expected_keys):
    """Validate + expand a dynamicsBinding to canonical per-vehicle form."""
    if type(raw) is not dict or set(raw) != {"schemaVersion", "mode", "vehicles"} \
            or raw.get("schemaVersion") != BINDING_SCHEMA:
        raise ValueError(f"动力学绑定必须是 schemaVersion={BINDING_SCHEMA} 且只含 mode/vehicles")
    mode, vehicles = raw.get("mode"), raw.get("vehicles")
    if mode not in ("single", "per-vehicle", "uniform") or type(vehicles) is not list or not vehicles:
        raise ValueError("动力学绑定 mode 只能是 single、per-vehicle 或 uniform，且 vehicles 非空")
    rows = [_ref(row) for row in vehicles]
    if mode == "uniform":
        if len(rows) != 1:
            raise ValueError("统一动力学档案绑定（uniform）只能指定一份档案，再展开到每辆车")
        if tuple(expected_keys) == ("ego",):
            raise ValueError("单车任务请使用 single 动力学绑定，不要使用 uniform")
        rows = [{**rows[0], "vehicleKey": key} for key in expected_keys]
        mode = "per-vehicle"
    keys = [row["vehicleKey"] for row in rows]
    if tuple(keys) != tuple(expected_keys):
        raise ValueError("动力学绑定必须按顺序为每辆车各绑定一份档案："
                         + "、".join(expected_keys) + f"（当前为 {'、'.join(keys) or '空'}）")
    if mode == "single" and tuple(expected_keys) != ("ego",):
        raise ValueError("四车任务必须使用 per-vehicle 或 uniform 动力学绑定，逐车绑定 V1-V4")
    if mode == "per-vehicle" and tuple(expected_keys) == ("ego",):
        raise ValueError("单车任务请使用 single 动力学绑定")
    return {"schemaVersion": BINDING_SCHEMA, "mode": mode, "vehicles": rows}


def binding_from_config(cfg, *, required=None):
    """Canonical binding declared by an executionConfig, or None.

    Accepts dynamicsBinding, or the legacy single resourceVersions form.
    Raises ValueError (Chinese) when a formal config is unbound or the
    declared binding does not cover exactly the expected vehicles.
    ``required`` overrides the formal-marker detection (direct formal Runs).
    """
    cfg = cfg or {}
    expected = expected_vehicle_keys(cfg)
    formal = is_formal_config(cfg) if required is None else required
    raw = cfg.get("dynamicsBinding")
    legacy = cfg.get("resourceVersions")
    vehicle_refs = []
    if legacy:
        if type(legacy) is not list or any(
                type(ref) is not dict or set(ref) != {"type", "id", "version"} for ref in legacy):
            if formal or raw is not None:
                raise ValueError("resourceVersions 每项必须是 {type, id, version}")
            return None
        vehicle_refs = [ref for ref in legacy if ref["type"] == "vehicle"]
    if raw is not None:
        binding = normalize_binding(raw, expected)
        if vehicle_refs and vehicle_refs != binding_resource_refs(binding):
            raise ValueError("dynamicsBinding 与 resourceVersions 中的车辆档案不一致，"
                             "请只保留动力学绑定这一处声明")
        return binding
    if vehicle_refs:
        if tuple(expected) != ("ego",):
            raise ValueError("四车任务不能只用 resourceVersions 绑定动力学档案，"
                             "请使用 dynamicsBinding 逐车绑定 V1-V4 或 uniform 统一档案")
        if len(vehicle_refs) != 1:
            raise ValueError("正式单车任务只能绑定一份 vehicle 动力学档案")
        ref = vehicle_refs[0]
        return normalize_binding(
            {"schemaVersion": BINDING_SCHEMA, "mode": "single",
             "vehicles": [{"vehicleKey": "ego", "resourceId": ref["id"],
                           "resourceVersion": ref["version"], "resourceType": "vehicle"}]},
            expected)
    if formal:
        raise ValueError(UNBOUND_MESSAGE)
    return None


def binding_resource_refs(binding):
    """Unique resourceVersions refs for a binding (single-vehicle restatement)."""
    refs, seen = [], set()
    for row in binding["vehicles"]:
        key = (row["resourceId"], row["resourceVersion"])
        if key not in seen:
            seen.add(key)
            refs.append({"type": "vehicle", "id": row["resourceId"], "version": row["resourceVersion"]})
    return refs


def freeze_binding_resources(binding, catalogue, blueprints=None):
    """Resolve exact profile versions into self-contained frozen rows.

    History eviction in the resource catalogue cannot affect a frozen Run:
    the full profile config is copied into the snapshot. ``blueprints``
    optionally maps vehicleKey -> expected CARLA blueprint id.
    """
    rows = []
    for row in binding["vehicles"]:
        current = catalogue.get(row["resourceId"])
        if not current or current.get("type") != "vehicle":
            raise ValueError(f"动力学档案资源不存在或不是车辆资源：{row['resourceId']}（{row['vehicleKey']}）")
        found = next((item for item in (current, *current.get("history", []))
                      if item.get("version") == row["resourceVersion"]), None)
        if not found or not isinstance(found.get("config"), dict):
            raise ValueError(f"动力学档案版本不可用：{row['resourceId']} v{row['resourceVersion']}"
                             "（可能已被历史淘汰，请改绑仍保留的版本）")
        config = deepcopy(found["config"])
        profile = validate_profile(config)
        if blueprints and profile["blueprintId"] != blueprints.get(row["vehicleKey"]):
            raise ValueError(f"{row['vehicleKey']} 动力学档案蓝图 {profile['blueprintId']} 与车辆蓝图 "
                             f"{blueprints.get(row['vehicleKey'])} 不匹配")
        rows.append({"vehicleKey": row["vehicleKey"], "kind": "vehicle", "id": row["resourceId"],
                     "version": row["resourceVersion"], "sha256": content_hash(config), "value": config})
    return rows


def validate_frozen_binding(binding, rows, blueprints=None):
    """Re-verify a frozen binding + rows without consulting today's catalogue."""
    expected = tuple(row["vehicleKey"] for row in binding["vehicles"]) if binding else ()
    normalized = normalize_binding(binding, expected)
    if type(rows) is not list or len(rows) != len(normalized["vehicles"]):
        raise ValueError("冻结的动力学档案与绑定车辆数不一致")
    for declared, row in zip(normalized["vehicles"], rows):
        if (type(row) is not dict or set(row) != {"vehicleKey", "kind", "id", "version", "sha256", "value"}
                or row["vehicleKey"] != declared["vehicleKey"] or row["kind"] != "vehicle"
                or row["id"] != declared["resourceId"] or row["version"] != declared["resourceVersion"]
                or row["sha256"] != content_hash(row["value"])):
            raise ValueError("冻结的动力学档案与绑定不一致或摘要损坏")
        profile = validate_profile(row["value"])
        if blueprints and profile["blueprintId"] != blueprints.get(row["vehicleKey"]):
            raise ValueError(f"{row['vehicleKey']} 冻结动力学档案蓝图与车辆不匹配")
    return normalized


# --- multi-parameter report -------------------------------------------------

def _flatten(params):
    """Expand params to report keys: scalars as-is, wheels per position/field."""
    out = {}
    for key, value in (params or {}).items():
        if key == "wheels":
            for wheel in value or []:
                for field, item in wheel.items():
                    if field != "position":
                        out[f"wheels.{wheel['position']}.{field}"] = item
        else:
            out[key] = value
    return out


def _vehicle_report(row, initialize, stop):
    from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
    build_receipt_evidence = _port_simulation_dynamics_evidence.build_receipt_evidence
    profile = validate_profile(row["value"], enforce_capability=False)
    target = effective_params(profile)
    initialize, stop = initialize or {}, stop or {}
    baseline = initialize.get("beforeParams")
    if baseline is None and initialize.get("beforeMassKg") is not None:
        baseline = {"massKg": initialize["beforeMassKg"]}
    readback = initialize.get("readbackParams")
    if readback is None and initialize.get("readbackMassKg") is not None:
        readback = {"massKg": initialize["readbackMassKg"]}
    restored = stop.get("readbackParams")
    if restored is None and stop.get("readbackMassKg") is not None:
        restored = {"massKg": stop["readbackMassKg"]}
    # A sparse center-of-mass target is completed from the baseline axes by
    # the gateway; report the completed target the readback was checked to.
    if baseline and "centerOfMassM" in target and "centerOfMassM" in baseline:
        target = {**target, "centerOfMassM": {**baseline["centerOfMassM"], **target["centerOfMassM"]}}
    flat = {name: _flatten(value) for name, value in
            (("baseline", baseline), ("target", target), ("readback", readback), ("restored", restored))}
    applied_names = initialize.get("paramsApplied")
    if applied_names is None:
        applied_names = sorted(parameter_names(target)) if initialize else []
    parameters = []
    for key in sorted(flat["target"], key=lambda k: (k.startswith("wheels."), k)):
        values = {name: flat[name].get(key) for name in flat}
        parameters.append({
            "key": key, **parameter_meta(key),
            "baseline": deepcopy(values["baseline"]), "target": deepcopy(values["target"]),
            "readback": deepcopy(values["readback"]), "restored": deepcopy(values["restored"]),
            "applied": key in applied_names,
            "readbackMatched": (matches(values["readback"], values["target"])
                                if values["readback"] is not None else None),
            "restoredMatched": (matches(values["restored"], values["baseline"])
                                if values["restored"] is not None and values["baseline"] is not None else None),
        })
    legacy = bool(initialize) and "paramsApplied" not in initialize
    return {
        "vehicleKey": row["vehicleKey"], "resourceId": row["id"], "resourceVersion": row["version"],
        "resourceSha256": row["sha256"], "blueprintId": profile["blueprintId"],
        "schemaVersion": profile["schemaVersion"], "source": profile["source"],
        "targetCarlaVersion": target_carla_version(profile),
        "legacyMassOnlyReceipt": legacy,
        "parameters": parameters,
        "receiptEvidence": build_receipt_evidence(
            row["value"], initialize or None, stop or None),
        "initialize": deepcopy(initialize) or None,
        "stop": deepcopy(stop) or None,
    }


def build_dynamics_report(binding, rows, receipts_by_vehicle):
    """Full original/target/readback/restored report for frontend rendering.

    ``receipts_by_vehicle`` maps vehicleKey -> {"initialize": receipt,
    "stop": receipt}; missing receipts stay explicit (status incomplete),
    never fabricated. ``binding``/``rows`` None means a legacy unbound Run.
    """
    if not binding or not rows:
        return {"schemaVersion": REPORT_SCHEMA, "status": "legacy-unbound", "binding": None,
                "vehicles": [], "productionAccepted": False,
                "note": "该 Run 未绑定动力学档案（历史/非正式入口），无应用与回读证据"}
    receipts_by_vehicle = receipts_by_vehicle or {}
    vehicles = []
    for row in rows:
        receipts = receipts_by_vehicle.get(row["vehicleKey"]) or {}
        vehicles.append(_vehicle_report(row, receipts.get("initialize"), receipts.get("stop")))
    if all(v["initialize"] and v["stop"] for v in vehicles):
        status = "legacy-mass-only" if all(v["legacyMassOnlyReceipt"] for v in vehicles) \
            else "applied-and-restored"
    elif any(v["initialize"] for v in vehicles):
        status = "incomplete"
    else:
        status = "bound-not-applied"
    return {"schemaVersion": REPORT_SCHEMA, "status": status,
            "binding": deepcopy(binding), "vehicles": vehicles,
            "productionAccepted": False,
            "note": "原始值=应用前引擎回读，目标值=冻结档案参数，回读=应用后引擎回读，"
                    "恢复=停止后引擎回读；回读一致不证明实车标定精度"}
