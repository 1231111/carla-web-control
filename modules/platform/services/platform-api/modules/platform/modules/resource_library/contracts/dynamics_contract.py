"""Management-side validation of the gateway's sparse native dynamics contract.

The platform is independently deployable. It must be able to reject invalid
profiles and verify historical receipts without importing the gateway or CARLA.
"""
import hashlib
import hmac
import json
import math
import re


MASS_SCHEMA = "aw-hil.native-mass/1"
DYNAMICS_SCHEMA = "aw-hil.native-dynamics/2"
BLUEPRINTS = {"tesla-model3": "vehicle.tesla.model3", "nissan-patrol": "vehicle.nissan.patrol"}
# Declared engine families a profile may target. "0.9" in the local version
# switcher is the 0.9.16 family; profiles must name the exact family so the
# capability matrix below is unambiguous.
TARGET_CARLA_VERSIONS = ("1.0", "0.9.16")

# Single source of truth for parameter display metadata (Chinese name + unit),
# shared by the report builder and the capability-matrix API so the frontend
# never hard-codes its own mapping. Keys are the sparse params keys; wheel
# fields are addressed as wheels.<position>.<field> in reports.
PARAMETER_META = {
    "massKg": {"labelZh": "整车质量", "unit": "kg"},
    "centerOfMassM": {"labelZh": "重心位置", "unit": "m"},
    "dragCoefficient": {"labelZh": "风阻系数", "unit": ""},
    "maxRpm": {"labelZh": "发动机最高转速", "unit": "r/min"},
    "maxTorqueNm": {"labelZh": "最大扭矩", "unit": "N·m"},
    "torqueCurve": {"labelZh": "扭矩曲线", "unit": "r/min → N·m"},
    "finalRatio": {"labelZh": "主减速比", "unit": ""},
    "forwardGearRatios": {"labelZh": "前进挡齿比", "unit": ""},
    "reverseGearRatios": {"labelZh": "倒挡齿比", "unit": ""},
    "useAutomaticGears": {"labelZh": "自动换挡", "unit": ""},
    "gearChangeTimeS": {"labelZh": "换挡时间", "unit": "s"},
    "revUpMoi": {"labelZh": "发动机转动惯量", "unit": "kg·m²"},
    "steeringCurve": {"labelZh": "转向曲线", "unit": "km/h → 倍率"},
    "idleRpm": {"labelZh": "怠速转速", "unit": "r/min"},
    "engineBrakeEffect": {"labelZh": "发动机制动系数", "unit": ""},
    "revDownRate": {"labelZh": "发动机降转速率（原生值）", "unit": ""},
    "differentialType": {"labelZh": "差速器类型", "unit": ""},
    "frontRearSplit": {"labelZh": "前后驱动力分配（原生比例）", "unit": ""},
    "changeUpRpm": {"labelZh": "升挡转速", "unit": "r/min"},
    "changeDownRpm": {"labelZh": "降挡转速", "unit": "r/min"},
    "transmissionEfficiency": {"labelZh": "传动效率", "unit": ""},
    "chassisWidthM": {"labelZh": "车身物理宽度", "unit": "m"},
    "chassisHeightM": {"labelZh": "车身物理高度", "unit": "m"},
    "downforceCoefficient": {"labelZh": "下压力系数", "unit": ""},
    "dragAreaM2": {"labelZh": "迎风面积", "unit": "m²"},
    "inertiaTensorScale": {"labelZh": "惯量张量缩放", "unit": ""},
    "sleepThresholdMps": {"labelZh": "休眠速度阈值", "unit": "m/s"},
    "sleepSlopeLimit": {"labelZh": "休眠坡度阈值（原生值）", "unit": ""},
    "wheels": {"labelZh": "车轮参数", "unit": ""},
}
WHEEL_PARAMETER_META = {
    "frictionMultiplier": {"labelZh": "轮胎摩擦倍率", "unit": ""},
    "radiusM": {"labelZh": "车轮半径", "unit": "m"},
    "maxSteerAngleDeg": {"labelZh": "最大转向角", "unit": "°"},
    "maxBrakeTorqueNm": {"labelZh": "最大制动力矩", "unit": "N·m"},
    "maxHandbrakeTorqueNm": {"labelZh": "最大驻车制动力矩", "unit": "N·m"},
    "steeringEnabled": {"labelZh": "受转向影响", "unit": ""},
    "brakeEnabled": {"labelZh": "受行车制动影响", "unit": ""},
    "handbrakeEnabled": {"labelZh": "受驻车制动影响", "unit": ""},
    "engineEnabled": {"labelZh": "受驱动影响", "unit": ""},
    "absEnabled": {"labelZh": "防抱死制动（ABS）", "unit": ""},
    "tractionControlEnabled": {"labelZh": "牵引力控制", "unit": ""},
}
WHEEL_POSITION_LABELS = {"FL": "左前轮", "FR": "右前轮", "RL": "左后轮", "RR": "右后轮"}

# Version capability matrix — the ONLY place that states which sparse
# parameters each CARLA family can apply. Status meanings:
#   supported           field existence is evidenced in this codebase
#                       (gateway alias table / native transaction / fixture)
#                       and the gateway still preflights the live object
#                       before any write;
#   unsupported         evidenced absent on that family — saving a profile
#                       that targets it is rejected;
#   needs-verification  no field-existence evidence in this codebase for
#                       that family — saving a profile that targets it is
#                       conservatively rejected until a real-machine check
#                       promotes the entry. Legacy profiles without
#                       targetCarlaVersion are not rejected at save time;
#                       the gateway field preflight decides at initialize.
# Evidence notes cite the code that proves existence; do not promote an
# entry without adding evidence here.
_ALIAS_EVIDENCE = "backend physics_fields 旧版字段别名表（两版同义字段）"
_MATRIX_1_0 = {key: ("supported", "native_dynamics 事务字段表与离线夹具；网关写入前逐字段预检")
               for key in PARAMETER_META}
_MATRIX_1_0.update({f"wheels.{key}": ("supported", "native_dynamics 车轮字段表与离线夹具；网关写入前逐字段预检")
                    for key in WHEEL_PARAMETER_META})
_MATRIX_0_9_16 = {key: ("needs-verification", "代码内无 0.9.16 字段存在性证据，需真机核验")
                  for key in PARAMETER_META}
_MATRIX_0_9_16.update({f"wheels.{key}": ("needs-verification", "代码内无 0.9.16 字段存在性证据，需真机核验")
                       for key in WHEEL_PARAMETER_META})
_MATRIX_0_9_16.update({
    "massKg": ("supported", "native-mass/1 旧档案与网关质量事务在两版共用"),
    "useAutomaticGears": ("supported", _ALIAS_EVIDENCE),
    "gearChangeTimeS": ("supported", _ALIAS_EVIDENCE),
    "wheels.frictionMultiplier": ("supported", _ALIAS_EVIDENCE),
    "wheels.radiusM": ("supported", _ALIAS_EVIDENCE),
    "wheels.maxHandbrakeTorqueNm": ("supported", _ALIAS_EVIDENCE),
    "wheels.absEnabled": ("unsupported", "backend physics_fields 注明逐轮 ABS 在旧版无对应字段、无回退"),
})
CAPABILITY_MATRIX = {"1.0": _MATRIX_1_0, "0.9.16": _MATRIX_0_9_16}
MATRIX_SCHEMA = "aw-hil.dynamics-capability-matrix/1"


def capability_matrix():
    """JSON-ready matrix for the API/frontend; statuses are never proof of a Run."""
    parameters = []
    for key, meta in PARAMETER_META.items():
        if key == "wheels":
            continue
        parameters.append({"key": key, **meta, "versions": {
            version: {"status": CAPABILITY_MATRIX[version][key][0],
                      "evidence": CAPABILITY_MATRIX[version][key][1]}
            for version in TARGET_CARLA_VERSIONS}})
    for key, meta in WHEEL_PARAMETER_META.items():
        parameters.append({"key": f"wheels.{key}", **meta, "versions": {
            version: {"status": CAPABILITY_MATRIX[version][f"wheels.{key}"][0],
                      "evidence": CAPABILITY_MATRIX[version][f"wheels.{key}"][1]}
            for version in TARGET_CARLA_VERSIONS}})
    return {"schemaVersion": MATRIX_SCHEMA, "targetCarlaVersions": list(TARGET_CARLA_VERSIONS),
            "parameters": parameters, "productionAccepted": False,
            "note": "supported 仍以网关初始化时对运行中引擎对象的逐字段预检为准；"
                    "needs-verification/unsupported 字段在保存目标版本档案时拦截；"
                    "无 targetCarlaVersion 的旧档案兼容保存，初始化时由网关预检裁决"}


def parameter_meta(key):
    """Display metadata for a report parameter key.

    Accepts sparse keys (``massKg``), positional keys (``wheels.FL.radiusM``,
    ``centerOfMassM.x``) and fully expanded leaf keys produced by
    :func:`expand_params` (``forwardGearRatios[0]``, ``torqueCurve[1][0]``).
    """
    if key.startswith("wheels."):
        parts = key.split(".")
        if len(parts) == 3 and parts[1] in WHEEL_POSITION_LABELS and parts[2] in WHEEL_PARAMETER_META:
            meta = WHEEL_PARAMETER_META[parts[2]]
            return {"labelZh": f"{WHEEL_POSITION_LABELS[parts[1]]}{meta['labelZh']}", "unit": meta["unit"]}
        return {"labelZh": key, "unit": ""}
    if key.startswith("centerOfMassM.") and key.rsplit(".", 1)[1] in ("x", "y", "z"):
        return {"labelZh": f"重心位置 {key.rsplit('.', 1)[1].upper()} 轴", "unit": "m"}
    if key.startswith("inertiaTensorScale.") and key.rsplit(".", 1)[1] in ("x", "y", "z"):
        return {"labelZh": f"惯量张量 {key.rsplit('.', 1)[1].upper()} 轴缩放", "unit": ""}
    match = re.fullmatch(r"(forwardGearRatios|reverseGearRatios)\[(\d+)\]", key)
    if match:
        label = PARAMETER_META[match.group(1)]["labelZh"]
        return {"labelZh": f"{label} 第{int(match.group(2)) + 1}挡", "unit": ""}
    match = re.fullmatch(r"(torqueCurve|steeringCurve)\[(\d+)\]\[([01])\]", key)
    if match:
        point = int(match.group(2)) + 1
        if match.group(1) == "torqueCurve":
            axis = ("转速", "r/min") if match.group(3) == "0" else ("扭矩", "N·m")
            return {"labelZh": f"扭矩曲线 第{point}点{axis[0]}", "unit": axis[1]}
        axis = ("车速", "km/h") if match.group(3) == "0" else ("转向倍率", "")
        return {"labelZh": f"转向曲线 第{point}点{axis[0]}", "unit": axis[1]}
    return dict(PARAMETER_META.get(key, {"labelZh": key, "unit": ""}))


def _matrix_keys(params):
    keys = []
    for key in params:
        if key == "wheels":
            fields = {field for wheel in params["wheels"] for field in wheel if field != "position"}
            keys.extend(f"wheels.{field}" for field in sorted(fields))
        else:
            keys.append(key)
    return keys


def check_target_capability(params, target_version):
    """Reject params the declared target family cannot (yet) apply. Chinese errors."""
    if target_version is None:
        return
    matrix = CAPABILITY_MATRIX[target_version]
    blocked = [(key, matrix[key][0]) for key in _matrix_keys(params)
               if matrix[key][0] != "supported"]
    if blocked:
        detail = "、".join(
            f"{parameter_meta(key)['labelZh']}（{key}，{'该版本不支持' if status == 'unsupported' else '需真机核验'}）"
            for key, status in blocked)
        raise ValueError(
            f"动力学档案目标版本 CARLA {target_version} 暂不能应用以下参数：{detail}。"
            "请移除这些参数、改选目标版本，或待真机核验后更新能力矩阵")
_POSITIONS = ("FL", "FR", "RL", "RR")
# Inclusive upper limit and whether zero is allowed.
_SCALARS = {"massKg": (10000, False), "dragCoefficient": (2, True),
            "maxRpm": (30000, False), "maxTorqueNm": (10000, False),
            "finalRatio": (20, False), "gearChangeTimeS": (5, True), "revUpMoi": (100, True),
            "idleRpm": (30000, True), "engineBrakeEffect": (100, True), "revDownRate": (100000, True),
            "frontRearSplit": (1, True), "changeUpRpm": (30000, True), "changeDownRpm": (30000, True),
            "transmissionEfficiency": (1, True), "chassisWidthM": (20, False), "chassisHeightM": (20, False),
            "downforceCoefficient": (10, True), "dragAreaM2": (1000, True),
            "sleepThresholdMps": (10, True), "sleepSlopeLimit": (1, True)}
_WHEELS = {"frictionMultiplier": (10, True), "radiusM": (2, False),
           "maxSteerAngleDeg": (90, True), "maxBrakeTorqueNm": (100000, True),
           "maxHandbrakeTorqueNm": (100000, True)}
_SWITCHES = {"steeringEnabled", "brakeEnabled", "handbrakeEnabled", "engineEnabled",
             "absEnabled", "tractionControlEnabled"}


def _number(value, limit, zero=True, *, signed=False):
    return (type(value) in (int, float) and (-limit if signed else 0) <= value <= limit
            and (zero or value != 0) and math.isfinite(value))


def _valid_param(key, value):
    if key in _SCALARS:
        return _number(value, *_SCALARS[key])
    if key == "useAutomaticGears":
        return type(value) is bool
    if key == "centerOfMassM":
        return (type(value) is dict and bool(value) and set(value) <= {"x", "y", "z"}
                and all(_number(n, 5, signed=True) for n in value.values()))
    if key == "inertiaTensorScale":
        return (type(value) is dict and set(value) == {"x", "y", "z"}
                and all(_number(n, 100, False) for n in value.values()))
    if key == "differentialType":
        return type(value) is int and value in (0, 1, 2, 3)
    if key in ("forwardGearRatios", "reverseGearRatios"):
        return (type(value) is list and 1 <= len(value) <= 12
                and all(_number(n, 20, False, signed=key == "reverseGearRatios") for n in value))
    if key in ("torqueCurve", "steeringCurve"):
        torque = key == "torqueCurve"
        lo, hi, x_max, y_max = (2, 32, 30000, 10000) if torque else (1, 64, 400, 2)
        return (type(value) is list and lo <= len(value) <= hi
                and all(type(p) is list and len(p) == 2 and _number(p[0], x_max) and _number(p[1], y_max)
                        for p in value)
                and (not torque or all(a[0] < b[0] for a, b in zip(value, value[1:]))))
    if key == "wheels":
        if type(value) is not list or not 1 <= len(value) <= 4:
            return False
        seen = set()
        for wheel in value:
            if (type(wheel) is not dict or len(wheel) < 2 or wheel.get("position") not in _POSITIONS
                    or wheel["position"] in seen):
                return False
            seen.add(wheel["position"])
            for field, item in wheel.items():
                if field in _SWITCHES:
                    if type(item) is not bool:
                        return False
                elif field != "position" and (field not in _WHEELS or not _number(item, *_WHEELS[field])):
                    return False
        return True
    return False


def target_carla_version(profile):
    """Declared target family, or None for legacy profiles saved before the field."""
    return (profile or {}).get("targetCarlaVersion")


def validate_profile(config, *, enforce_capability=True):
    if (type(config) is not dict or set(config) != {"model", "nativePhysics"}
            or type(config["model"]) is not str or config["model"] not in BLUEPRINTS):
        raise ValueError("nativePhysics requires an exact supported model and no other configuration")
    settings = config["nativePhysics"]
    if type(settings) is not dict or settings.get("blueprintId") != BLUEPRINTS[config["model"]]:
        raise ValueError("nativePhysics requires a matching CARLA blueprint")
    source = settings.get("source")
    if type(source) is not str or not source.strip() or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,160}", source):
        raise ValueError("nativePhysics.source must carry a 1–160 character provenance")
    schema = settings.get("schemaVersion")
    if schema not in (MASS_SCHEMA, DYNAMICS_SCHEMA):
        raise ValueError("unsupported nativePhysics schema")
    field = "massKg" if schema == MASS_SCHEMA else "params"
    allowed = {"schemaVersion", "blueprintId", field, "source"}
    if "targetCarlaVersion" in settings:
        allowed.add("targetCarlaVersion")
        if settings["targetCarlaVersion"] not in TARGET_CARLA_VERSIONS:
            raise ValueError("动力学档案 targetCarlaVersion 只能是 1.0 或 0.9.16；"
                             "旧档案可不填该字段，按兼容口径在初始化时由网关预检裁决")
    if set(settings) != allowed:
        raise ValueError("unexpected nativePhysics profile fields")
    params = {"massKg": settings["massKg"]} if schema == MASS_SCHEMA else settings["params"]
    if type(params) is not dict or not params:
        raise ValueError("nativePhysics requires at least one writable parameter")
    for key, value in params.items():
        if not _valid_param(key, value):
            raise ValueError(f"invalid or unsupported nativePhysics parameter: {key}")
    # Relations apply only when both fields are explicitly selected in this sparse profile.
    for low, high, equality in (("idleRpm", "maxRpm", False),
                                ("changeDownRpm", "changeUpRpm", True),
                                ("changeUpRpm", "maxRpm", True),
                                ("changeDownRpm", "maxRpm", True)):
        if low in params and high in params and (params[low] > params[high]
                or not equality and params[low] == params[high]):
            raise ValueError(f"{low} must be {'at most' if equality else 'below'} {high}")
    if enforce_capability:
        check_target_capability(params, target_carla_version(settings))
    return settings


def effective_params(profile):
    if profile["schemaVersion"] == MASS_SCHEMA:
        return {"massKg": profile["massKg"]}
    params = dict(profile["params"])
    if "torqueCurve" in params:
        params.pop("maxTorqueNm", None)  # A complete curve takes precedence over peak scaling.
    if "wheels" in params:
        params["wheels"] = sorted(params["wheels"], key=lambda w: _POSITIONS.index(w["position"]))
    return params


def parameter_names(params):
    return set(params).difference({"wheels"}) | {
        f"wheels.{wheel['position']}.{key}" for wheel in params.get("wheels", [])
        for key in wheel if key != "position"}


def matches(actual, expected):
    """Exact shape and types, with single-precision tolerance for physics numbers."""
    if type(expected) in (int, float):
        return (_number(actual, 2**53 - 1, signed=True)
                and math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-9))
    if type(expected) is not type(actual):
        return False
    if type(expected) is dict:
        return set(expected) == set(actual) and all(matches(actual[k], v) for k, v in expected.items())
    if type(expected) is list:
        return len(expected) == len(actual) and all(matches(a, b) for a, b in zip(actual, expected))
    return actual == expected


# --- complete expansion + deterministic hash --------------------------------
#
# A sparse profile only carries user-changed parameters, and several of them
# are containers (wheels per position, center-of-mass axes, gear ratios,
# curve points).  ``expand_params`` flattens every leaf to a positional key
# so receipts, reports and hashes all address the same complete field set:
#
#   massKg                          scalar, unchanged
#   centerOfMassM.x                 axis leaf
#   wheels.FL.frictionMultiplier    wheel position + field
#   forwardGearRatios[0]            list index leaf
#   torqueCurve[1][0] / [1][1]      curve point x / y leaf
#
# Expansion is structural only: value ranges stay with ``validate_profile``
# (profile side) and ``matches``/receipt validation (readback side), so an
# out-of-range readback still expands and can be judged per parameter
# instead of crashing the report builder.  Unknown container shapes and
# non-finite / non-numeric leaves are rejected.

EXPANDED_PARAMS_SCHEMA = "aw-hil.native-dynamics-expanded/1"
_PARAMETER_ORDER = tuple(PARAMETER_META)
_WHEEL_FIELD_ORDER = tuple(WHEEL_PARAMETER_META)


def parameter_key_order(key):
    """Canonical sort key for sparse/positional/expanded parameter keys.

    Order follows the gateway canonical params order (PARAMETER_META), then
    wheel position FL/FR/RL/RR, wheel field order, axis x/y/z and numeric
    list indices.  Unknown roots sort after known ones, by name.
    """
    root = re.split(r"[.\[]", key, maxsplit=1)[0]
    rank = _PARAMETER_ORDER.index(root) if root in _PARAMETER_ORDER else len(_PARAMETER_ORDER)
    parts = []
    for token in re.findall(r"\.([^.\[]+)|\[(\d+)\]", key):
        name, index = token
        if index:
            parts.append((2, int(index), ""))
        elif name in _POSITIONS:
            parts.append((0, _POSITIONS.index(name), ""))
        elif name in _WHEEL_FIELD_ORDER:
            parts.append((1, _WHEEL_FIELD_ORDER.index(name), ""))
        elif name in ("x", "y", "z"):
            parts.append((1, "xyz".index(name), ""))
        else:
            parts.append((3, 0, name))
    return (rank, root if rank == len(_PARAMETER_ORDER) else "", tuple(parts))


def _expand_into(out, key, value):
    if type(value) is bool or (type(value) in (int, float) and math.isfinite(value)):
        if key in out:
            raise ValueError(f"duplicate expanded dynamics parameter: {key}")
        out[key] = value
        return
    if type(value) is dict:
        if not value:
            raise ValueError(f"empty dynamics parameter container: {key}")
        for name, item in value.items():
            if type(name) is not str or not name or "." in name or "[" in name:
                raise ValueError(f"invalid dynamics parameter field: {key}.{name}")
            _expand_into(out, f"{key}.{name}", item)
        return
    if type(value) is list:
        if not value:
            raise ValueError(f"empty dynamics parameter list: {key}")
        for index, item in enumerate(value):
            _expand_into(out, f"{key}[{index}]", item)
        return
    raise ValueError(f"invalid dynamics parameter value: {key}")


def expand_params(params):
    """Flatten sparse params to every positional leaf, in canonical order.

    ``wheels`` entries are addressed by their ``position`` (the position
    itself is not a leaf); dict/list containers expand recursively.  The
    result is independent of input dict order and wheel list order, while
    gear-ratio / curve list order is positional and preserved.  ``{}``
    expands to ``{}`` (pre-write rollback receipts carry no parameters).
    """
    if type(params) is not dict:
        raise ValueError("dynamics params must be an object")
    out = {}
    for key, value in params.items():
        if type(key) is not str or not key or "." in key or "[" in key:
            raise ValueError(f"invalid dynamics parameter key: {key}")
        if key == "wheels":
            if type(value) is not list or not value:
                raise ValueError("dynamics wheels must be a non-empty list")
            seen = set()
            for wheel in value:
                if type(wheel) is not dict or wheel.get("position") not in _POSITIONS:
                    raise ValueError("dynamics wheel requires a FL/FR/RL/RR position")
                position = wheel["position"]
                if position in seen:
                    raise ValueError(f"duplicate dynamics wheel position: {position}")
                seen.add(position)
                fields = {name: item for name, item in wheel.items() if name != "position"}
                if not fields:
                    raise ValueError(f"dynamics wheel {position} carries no parameter")
                for name, item in fields.items():
                    if type(name) is not str or not name or "." in name or "[" in name:
                        raise ValueError(f"invalid dynamics wheel field: {position}.{name}")
                    _expand_into(out, f"wheels.{position}.{name}", item)
        else:
            _expand_into(out, key, value)
    return {key: out[key] for key in sorted(out, key=parameter_key_order)}


def _canonical_leaf(value):
    # 1630 and 1630.0 are the same declared parameter; -0.0 is 0.0.  Bools
    # stay bools so a switch never hashes as the number 1.
    if type(value) is bool:
        return value
    if type(value) in (int, float) and math.isfinite(value):
        return float(value) + 0.0
    raise ValueError("expanded dynamics parameter leaf must be a finite number or boolean")


def expanded_dict_hash(expanded):
    """SHA-256 of an already-expanded leaf dict (see :func:`expand_params`).

    The payload is domain-separated by schema and canonicalised (sorted
    keys, compact separators, int/float unified), so the hash depends only
    on the complete positional field set and its values — never on dict
    order, wheel order or int-vs-float spelling.
    """
    if type(expanded) is not dict:
        raise ValueError("expanded dynamics parameters must be an object")
    payload = {"schemaVersion": EXPANDED_PARAMS_SCHEMA,
               "parameters": {key: _canonical_leaf(value) for key, value in expanded.items()}}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def expanded_params_hash(params):
    """Deterministic hash of the complete expansion of sparse ``params``."""
    return expanded_dict_hash(expand_params(params))


def verify_expanded_params_hash(params, expected):
    """True iff ``expected`` is the expanded-params hash of ``params``.

    Malformed hashes or malformed params verify as False rather than
    raising, so this can guard stored/archived hashes directly.
    """
    if type(expected) is not str or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        return False
    try:
        actual = expanded_params_hash(params)
    except (ValueError, TypeError, OverflowError):
        return False
    return hmac.compare_digest(actual, expected.lower())


def profile_expanded_params(profile):
    """Complete expansion of a validated profile's effective parameters.

    Effective means the gateway precedence already applied (a complete
    torque curve supersedes ``maxTorqueNm``).  A sparse center of mass
    keeps only its declared axes here; completing it from the engine
    baseline is receipt semantics and lives in ``dynamics_evidence``.
    """
    return expand_params(effective_params(profile))


def profile_expanded_params_hash(profile):
    """Hash of :func:`profile_expanded_params`; verifiable from the profile alone."""
    return expanded_dict_hash(profile_expanded_params(profile))
