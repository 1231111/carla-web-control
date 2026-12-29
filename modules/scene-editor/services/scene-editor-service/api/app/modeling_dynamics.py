"""Vehicle dynamics snapshot for modeled vehicles.

Parameter names, ranges and target-version capability mirror the platform
``dynamics_contract`` native-dynamics/2 contract. A modeled vehicle has no
CARLA blueprint until UE import exists, so a snapshot is configured and
frozen with the model version but explicitly not applied to an engine.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re

SNAPSHOT_SCHEMA = "aw-hil.modeling-dynamics/1"
PARAMS_SCHEMA = "aw-hil.native-dynamics/2"
TARGET_VERSIONS = ("1.0", "0.9.16")

# key -> label, unit, group, input kind, inclusive max, zero allowed
SCALARS = {
    "massKg": ("整车质量", "kg", "车身与质心", "number", 10000, False),
    "dragCoefficient": ("风阻系数", "", "气动", "number", 2, True),
    "maxRpm": ("发动机最高转速", "r/min", "动力与传动", "number", 30000, False),
    "maxTorqueNm": ("最大扭矩", "N·m", "动力与传动", "number", 10000, False),
    "torqueCurve": ("扭矩曲线", "r/min → N·m", "动力与传动", "curve", None, True),
    "finalRatio": ("主减速比", "", "动力与传动", "number", 20, False),
    "forwardGearRatios": ("前进挡齿比", "", "动力与传动", "ratios", None, True),
    "reverseGearRatios": ("倒挡齿比", "", "动力与传动", "ratios", None, True),
    "useAutomaticGears": ("自动换挡", "", "动力与传动", "switch", None, True),
    "gearChangeTimeS": ("换挡时间", "s", "动力与传动", "number", 5, True),
    "revUpMoi": ("发动机转动惯量", "kg·m²", "动力与传动", "number", 100, True),
    "steeringCurve": ("转向曲线", "km/h → 倍率", "转向", "curve", None, True),
    "idleRpm": ("怠速转速", "r/min", "动力与传动", "number", 30000, True),
    "engineBrakeEffect": ("发动机制动系数", "", "动力与传动", "number", 100, True),
    "revDownRate": ("发动机降转速率（原生值）", "", "动力与传动", "number", 100000, True),
    "differentialType": ("差速器类型", "", "动力与传动", "enum", 3, True),
    "frontRearSplit": ("前后驱动力分配（原生比例）", "", "动力与传动", "number", 1, True),
    "changeUpRpm": ("升挡转速", "r/min", "动力与传动", "number", 30000, True),
    "changeDownRpm": ("降挡转速", "r/min", "动力与传动", "number", 30000, True),
    "transmissionEfficiency": ("传动效率", "", "动力与传动", "number", 1, True),
    "chassisWidthM": ("车身物理宽度", "m", "车身与质心", "number", 20, False),
    "chassisHeightM": ("车身物理高度", "m", "车身与质心", "number", 20, False),
    "downforceCoefficient": ("下压力系数", "", "气动", "number", 10, True),
    "dragAreaM2": ("迎风面积", "m²", "气动", "number", 1000, True),
    "sleepThresholdMps": ("休眠速度阈值", "m/s", "车身与质心", "number", 10, True),
    "sleepSlopeLimit": ("休眠坡度阈值（原生值）", "", "车身与质心", "number", 1, True),
}
VECTORS = {
    "centerOfMassM": ("重心位置", "m", 5),
    "inertiaTensorScale": ("惯量张量缩放", "", 100),
}
DIFFERENTIAL_OPTIONS = [
    {"value": 0, "labelZh": "未定义（原生值）"},
    {"value": 1, "labelZh": "四轮驱动"},
    {"value": 2, "labelZh": "前轮驱动"},
    {"value": 3, "labelZh": "后轮驱动"},
]
WHEEL_FIELDS = {
    "frictionMultiplier": ("轮胎摩擦倍率", "", "轮胎", "number", 10, True),
    "radiusM": ("车轮半径", "m", "轮胎", "number", 2, False),
    "maxSteerAngleDeg": ("最大转向角", "°", "转向", "number", 90, True),
    "maxBrakeTorqueNm": ("最大制动力矩", "N·m", "制动", "number", 100000, True),
    "maxHandbrakeTorqueNm": ("最大驻车制动力矩", "N·m", "制动", "number", 100000, True),
    "steeringEnabled": ("受转向影响", "", "转向", "switch", None, True),
    "brakeEnabled": ("受行车制动影响", "", "制动", "switch", None, True),
    "handbrakeEnabled": ("受驻车制动影响", "", "制动", "switch", None, True),
    "engineEnabled": ("受驱动影响", "", "动力与传动", "switch", None, True),
    "absEnabled": ("防抱死制动（ABS）", "", "制动", "switch", None, True),
    "tractionControlEnabled": ("牵引力控制", "", "轮胎", "switch", None, True),
}
POSITIONS = ("FL", "FR", "RL", "RR")
POSITION_LABELS = {"FL": "左前轮", "FR": "右前轮", "RL": "左后轮", "RR": "右后轮"}
SUPPORTED_0_9 = {"massKg", "useAutomaticGears", "gearChangeTimeS",
                 "wheels.frictionMultiplier", "wheels.radiusM",
                 "wheels.maxHandbrakeTorqueNm"}
READONLY_FIELDS = [
    {"key": "geometry.wheelWidth", "labelZh": "轮胎宽度", "unit": "m", "group": "轮胎",
     "status": "readonly", "detail": "由建模几何决定；官方 CARLA 服务端不把 wheel_width 写入物理，需改 CARLA 源码后才可能生效"},
    {"key": "corneringStiffness", "labelZh": "轮胎侧偏刚度", "unit": "N/rad", "group": "轮胎",
     "status": "needs-carla-source", "detail": "官方服务端未下发到物理；禁止在此填写冒充生效"},
    {"key": "springRate", "labelZh": "悬架弹簧刚度", "unit": "N/m", "group": "悬架",
     "status": "needs-carla-source", "detail": "官方服务端未下发到物理；需改 CARLA 源码并真机回读"},
    {"key": "suspensionDampingRatio", "labelZh": "悬架阻尼比", "unit": "", "group": "悬架",
     "status": "needs-carla-source", "detail": "官方服务端未下发到物理；压缩/回弹分离亦需源码桥接"},
    {"key": "rollbarScaling", "labelZh": "防倾杆缩放", "unit": "", "group": "悬架",
     "status": "unavailable", "detail": "平台动力学契约未接入；不得用无量纲缩放冒充 N·m/rad 刚度"},
    {"key": "inertiaTensor", "labelZh": "车身惯量张量", "unit": "kg·m²", "group": "车身与质心",
     "status": "unavailable", "detail": "绝对车身惯量张量未接入；可配置的 XYZ 惯量缩放是无量纲比例，发动机转动惯量也不代表车身惯量"},
    {"key": "frontalAreaM2", "labelZh": "迎风面积旧字段说明", "unit": "m²", "group": "气动",
     "status": "readonly", "detail": "旧说明字段保留只读，不接受为参数；请使用上方平台契约字段 dragAreaM2 配置迎风面积，不自动改写历史快照"},
]


class DynamicsConfigError(ValueError):
    pass


def _status(key: str, version: str) -> str:
    if version == "1.0":
        return "supported"
    if key in SUPPORTED_0_9:
        return "supported"
    if key == "wheels.absEnabled":
        return "unsupported"
    return "needs-verification"


def specs_payload() -> dict:
    fields = []
    for key, (label, unit, group, kind, maximum, _zero) in SCALARS.items():
        fields.append({"key": key, "labelZh": label, "unit": unit, "group": group,
                       "kind": kind, "max": maximum,
                       **({"options": copy.deepcopy(DIFFERENTIAL_OPTIONS)} if key == "differentialType" else {}),
                       "versions": {v: _status(key, v) for v in TARGET_VERSIONS}})
    for key, (label, unit, maximum) in VECTORS.items():
        fields.append({"key": key, "labelZh": label, "unit": unit,
                       "group": "车身与质心", "kind": "vector", "max": maximum,
                       **({"detail": "须完整填写 X/Y/Z 正无量纲比例，不代表绝对惯量"} if key == "inertiaTensorScale" else {}),
                       "versions": {v: _status(key, v) for v in TARGET_VERSIONS}})
    for key, (label, unit, group, kind, maximum, _zero) in WHEEL_FIELDS.items():
        fields.append({"key": f"wheels.{key}", "labelZh": label, "unit": unit,
                       "group": group, "kind": kind, "max": maximum, "perWheel": True,
                       "versions": {v: _status(f"wheels.{key}", v) for v in TARGET_VERSIONS}})
    return {
        "schemaVersion": SNAPSHOT_SCHEMA, "paramsSchemaVersion": PARAMS_SCHEMA,
        "targetCarlaVersions": list(TARGET_VERSIONS), "fields": fields,
        "wheelPositions": [{"key": p, "labelZh": POSITION_LABELS[p]} for p in POSITIONS],
        "readonlyFields": READONLY_FIELDS,
        "effectiveness": "configured_not_applied",
        "note": "supported 表示平台 native-dynamics/2 契约可配置；新建模车辆尚无 CARLA 蓝图，导入后仍须逐字段预检和回读，当前不宣称已生效",
        "productionAccepted": False,
    }


def default_dynamics() -> dict:
    return {"targetCarlaVersion": "1.0", "source": "", "params": {}, "referenceProfile": None}


def _number(value, maximum, zero=True, signed=False) -> bool:
    return (type(value) in (int, float) and math.isfinite(value)
            and (-maximum if signed else 0) <= value <= maximum
            and (zero or value != 0))


def _validate_value(key: str, value) -> None:
    if key in SCALARS:
        _label, _unit, _group, kind, maximum, zero = SCALARS[key]
        if kind == "number" and not _number(value, maximum, zero):
            raise DynamicsConfigError(f"动力学参数 {key} 超出平台契约范围")
        if kind == "switch" and type(value) is not bool:
            raise DynamicsConfigError(f"动力学参数 {key} 须为开关值")
        if kind == "enum" and (type(value) is not int or value not in (0, 1, 2, 3)):
            raise DynamicsConfigError("差速器类型 differentialType 须为整数 0、1、2 或 3")
        if key in ("forwardGearRatios", "reverseGearRatios"):
            if (type(value) is not list or not 1 <= len(value) <= 12
                    or not all(_number(n, 20, False, signed=key == "reverseGearRatios") for n in value)):
                raise DynamicsConfigError(f"动力学参数 {key} 齿比无效")
        if key in ("torqueCurve", "steeringCurve"):
            torque = key == "torqueCurve"
            lo, hi, x_max, y_max = (2, 32, 30000, 10000) if torque else (1, 64, 400, 2)
            if (type(value) is not list or not lo <= len(value) <= hi
                    or not all(type(p) is list and len(p) == 2
                               and _number(p[0], x_max) and _number(p[1], y_max) for p in value)
                    or (torque and not all(a[0] < b[0] for a, b in zip(value, value[1:])))):
                raise DynamicsConfigError(f"动力学参数 {key} 曲线无效")
        return
    if key == "centerOfMassM":
        if (type(value) is not dict or not value or set(value) - {"x", "y", "z"}
                or not all(_number(n, 5, signed=True) for n in value.values())):
            raise DynamicsConfigError("重心位置 centerOfMassM 无效")
        return
    if key == "inertiaTensorScale":
        if (type(value) is not dict or set(value) != {"x", "y", "z"}
                or not all(_number(n, 100, False) for n in value.values())):
            raise DynamicsConfigError("惯量缩放 inertiaTensorScale 须为完整 X/Y/Z 正无量纲比例")
        return
    raise DynamicsConfigError(f"动力学参数 {key} 不在平台 native-dynamics/2 契约内，禁止假配置")


def validate_dynamics(raw, geometry: dict | None = None) -> dict:
    """Validate sparse params + geometry consistency; return normalized config."""
    if raw is None:
        return default_dynamics()
    if type(raw) is not dict or set(raw) - {"targetCarlaVersion", "source", "params", "referenceProfile"}:
        raise DynamicsConfigError("车辆动力学配置字段不符")
    version = raw.get("targetCarlaVersion", "1.0")
    if version not in TARGET_VERSIONS:
        raise DynamicsConfigError("目标 CARLA 版本只能是 1.0 或 0.9.16")
    source = raw.get("source", "")
    if type(source) is not str or len(source) > 160 or re.search(r"[\x00-\x1f\x7f]", source):
        raise DynamicsConfigError("动力学参数来源须为不超过 160 字的可追溯说明")
    params = raw.get("params", {})
    if type(params) is not dict:
        raise DynamicsConfigError("动力学 params 须为对象")
    params = copy.deepcopy(params)
    for key, value in params.items():
        if key != "wheels":
            _validate_value(key, value)
    # Sparse profiles retain native settings for omitted fields, so compare
    # RPM constraints only when both sides have been explicitly configured.
    for low, high, equality in (("idleRpm", "maxRpm", False),
                                ("changeDownRpm", "changeUpRpm", True),
                                ("changeUpRpm", "maxRpm", True),
                                ("changeDownRpm", "maxRpm", True)):
        if low in params and high in params and (params[low] > params[high]
                or not equality and params[low] == params[high]):
            raise DynamicsConfigError(f"{low} 须{'不大于' if equality else '小于'} {high}")
    if "wheels" in params:
        wheels = params["wheels"]
        if type(wheels) is not list or not 1 <= len(wheels) <= 4:
            raise DynamicsConfigError("逐轮动力学参数须为 1–4 个车轮")
        seen = set()
        for wheel in wheels:
            if type(wheel) is not dict or wheel.get("position") not in POSITIONS or wheel["position"] in seen:
                raise DynamicsConfigError("逐轮动力学位置须为不重复的 FL/FR/RL/RR")
            seen.add(wheel["position"])
            if len(wheel) < 2:
                raise DynamicsConfigError(f"{POSITION_LABELS[wheel['position']]}至少填写一个参数")
            for field, value in wheel.items():
                if field == "position":
                    continue
                if field not in WHEEL_FIELDS:
                    raise DynamicsConfigError(f"逐轮参数 {field} 不在平台契约内，禁止假配置")
                _label, _unit, _group, kind, maximum, zero = WHEEL_FIELDS[field]
                if kind == "switch" and type(value) is not bool:
                    raise DynamicsConfigError(f"逐轮参数 {field} 须为开关值")
                if kind == "number" and not _number(value, maximum, zero):
                    raise DynamicsConfigError(f"逐轮参数 {field} 超出平台契约范围")
        params["wheels"] = sorted(wheels, key=lambda w: POSITIONS.index(w["position"]))
    blocked = []
    for key in params:
        keys = ([f"wheels.{f}" for w in params["wheels"] for f in w if f != "position"]
                if key == "wheels" else [key])
        blocked.extend(k for k in keys if _status(k, version) != "supported")
    if blocked:
        raise DynamicsConfigError(
            f"目标 CARLA {version} 暂不能配置：{'、'.join(sorted(set(blocked)))}（未支持/待真机核验，禁止保存冒充生效）")
    reference = raw.get("referenceProfile")
    if reference is not None:
        if (type(reference) is not dict
                or set(reference) != {"resourceId", "resourceVersion", "resourceType", "blueprintId", "sha256"}
                or type(reference["resourceId"]) is not str or not reference["resourceId"].strip()
                or type(reference["resourceVersion"]) is not int or reference["resourceVersion"] < 1
                or reference["resourceType"] != "vehicle"
                or type(reference["blueprintId"]) is not str or not reference["blueprintId"].strip()
                or not re.fullmatch(r"[a-f0-9]{64}", str(reference["sha256"]))):
            raise DynamicsConfigError("参考动力学档案须绑定精确 resourceId/version/sha256")
    if params and not source.strip():
        raise DynamicsConfigError("填写动力学参数时必须填写参数来源")
    if geometry:
        _check_geometry(params, geometry)
    return {"targetCarlaVersion": version, "source": source.strip(),
            "params": params, "referenceProfile": reference}


def _check_geometry(params: dict, geometry: dict) -> None:
    com = params.get("centerOfMassM") or {}
    if "x" in com and abs(com["x"]) > geometry["wheelbase"] / 2:
        raise DynamicsConfigError("重心 X 超出前后轴范围，与建模轴距不一致")
    if "y" in com and abs(com["y"]) > geometry["track"] / 2:
        raise DynamicsConfigError("重心 Y 超出左右轮距范围，与建模轮距不一致")
    if "z" in com and not 0 <= com["z"] <= geometry["height"]:
        raise DynamicsConfigError("重心 Z 须在地面与车高之间，与建模车高不一致")
    for wheel in params.get("wheels", []):
        radius = wheel.get("radiusM")
        if radius is not None and abs(radius - geometry["wheelRadius"]) > 0.005:
            raise DynamicsConfigError(
                f"{POSITION_LABELS[wheel['position']]}动力学轮半径 {radius}m 与建模几何 "
                f"{geometry['wheelRadius']}m 不一致；请先改几何或同步动力学参数")
    if geometry["wheelRadius"] * 2 > geometry["height"]:
        raise DynamicsConfigError("轮直径超过车高，几何与动力学不一致")


def canonical_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True,
                         allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_snapshot(*, model_id: str, version: int | None, geometry: dict,
                   dynamics: dict, frozen_at: str) -> dict:
    config = validate_dynamics(dynamics, geometry)
    snapshot = {
        "schemaVersion": SNAPSHOT_SCHEMA,
        "paramsSchemaVersion": PARAMS_SCHEMA,
        "modelId": model_id,
        "modelVersion": version,
        "targetCarlaVersion": config["targetCarlaVersion"],
        "source": config["source"],
        "params": config["params"],
        "referenceProfile": config["referenceProfile"],
        "geometry": {key: geometry[key] for key in
                     ("length", "width", "height", "wheelbase", "track", "wheelRadius", "wheelWidth")},
        "effectiveness": "configured_not_applied",
        "engineVerified": False,
        "productionAccepted": False,
        "frozenAt": frozen_at,
        "detail": "动力学已随模型版本冻结；新建模车辆尚无 CARLA 蓝图，导入后须逐字段预检、写入并回读才算生效",
    }
    snapshot["sha256"] = canonical_hash({k: v for k, v in snapshot.items() if k != "frozenAt"})
    return snapshot
