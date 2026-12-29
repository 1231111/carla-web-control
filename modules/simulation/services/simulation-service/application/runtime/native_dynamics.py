"""CARLA 1.0/0.9.16 native vehicle-dynamics configuration on an owned actor.

Two archive schemas are accepted:

- ``aw-hil.native-mass/1`` (legacy): ``{schemaVersion, blueprintId, massKg, source}``
- ``aw-hil.native-dynamics/2``: ``{schemaVersion, blueprintId, source, params}``
  where ``params`` is sparse and only carries user-changed parameters.

The provider owns the mutation ticket, world settings and phase. Only the
provider advances a braked preparation frame. A settings readback leaves
vehicle calibration and road-force validation outstanding. Fields absent on
the running engine build fail the transaction (and roll back); they are never
fabricated. The Run contract rejects read-only wheel values even when mixed
with valid overrides. The lower-level normalizer can also filter these out
when inspecting a blueprint.
"""
from __future__ import annotations

from copy import copy, deepcopy
import math
import re
from types import SimpleNamespace

from .execution_kernel import ExecutionError, ExecutionNotApplied
from .native_scene import NATIVE_SCHEMA, _hash
from .dynamics_capability import blocked_params, carla_family
from .physics_fields import native_field


_MODELS = {"tesla-model3": "vehicle.tesla.model3", "nissan-patrol": "vehicle.nissan.patrol"}
_POSITIONS = ("FL", "FR", "RL", "RR")
# Canonical params order used for paramsApplied and readbackParams.
_ORDER = ("massKg", "centerOfMassM", "dragCoefficient", "maxRpm", "maxTorqueNm",
          "torqueCurve", "finalRatio", "forwardGearRatios", "reverseGearRatios",
          "useAutomaticGears", "gearChangeTimeS", "revUpMoi", "steeringCurve",
          "idleRpm", "engineBrakeEffect", "revDownRate", "differentialType", "frontRearSplit",
          "changeUpRpm", "changeDownRpm", "transmissionEfficiency", "chassisWidthM",
          "chassisHeightM", "downforceCoefficient", "dragAreaM2", "inertiaTensorScale",
          "sleepThresholdMps", "sleepSlopeLimit", "wheels")
# params key -> (VehiclePhysicsControl attribute, low, high, low-inclusive)
_SCALARS = {
    "massKg": ("mass", 0.0, 10000.0, False),
    "dragCoefficient": ("drag_coefficient", 0.0, 2.0, True),
    "maxRpm": ("max_rpm", 0.0, 30000.0, False),
    "finalRatio": ("final_ratio", 0.0, 20.0, False),
    "gearChangeTimeS": ("gear_change_time", 0.0, 5.0, True),
    "revUpMoi": ("rev_up_moi", 0.0, 100.0, True),
    "idleRpm": ("idle_rpm", 0.0, 30000.0, True),
    "engineBrakeEffect": ("brake_effect", 0.0, 100.0, True),
    "revDownRate": ("rev_down_rate", 0.0, 100000.0, True),
    "frontRearSplit": ("front_rear_split", 0.0, 1.0, True),
    "changeUpRpm": ("change_up_rpm", 0.0, 30000.0, True),
    "changeDownRpm": ("change_down_rpm", 0.0, 30000.0, True),
    "transmissionEfficiency": ("transmission_efficiency", 0.0, 1.0, True),
    "chassisWidthM": ("chassis_width", 0.0, 20.0, False),
    "chassisHeightM": ("chassis_height", 0.0, 20.0, False),
    "downforceCoefficient": ("downforce_coefficient", 0.0, 10.0, True),
    "dragAreaM2": ("drag_area", 0.0, 1000.0, True),
    "sleepThresholdMps": ("sleep_threshold", 0.0, 10.0, True),
    # Native raw threshold: the source default is .866 (30 degrees), not radians.
    "sleepSlopeLimit": ("sleep_slope_limit", 0.0, 1.0, True),
}
_SCALES = {"chassisWidthM": 100.0, "chassisHeightM": 100.0, "sleepThresholdMps": 100.0}
_MAX_TORQUE_RANGE = (0.0, 10000.0, False)
# params key -> (WheelPhysicsControl attribute, low, high, low-inclusive, scale to engine units)
_WHEEL_NUMBERS = {
    "frictionMultiplier": ("friction_force_multiplier", 0.0, 10.0, True, 1.0),
    "radiusM": ("wheel_radius", 0.0, 2.0, False, 100.0),  # engine stores cm
    "maxSteerAngleDeg": ("max_steer_angle", 0.0, 90.0, True, 1.0),
    "maxBrakeTorqueNm": ("max_brake_torque", 0.0, 100000.0, True, 1.0),
    "maxHandbrakeTorqueNm": ("max_hand_brake_torque", 0.0, 100000.0, True, 1.0),
}
_WHEEL_BOOLEANS = {
    "steeringEnabled": "affected_by_steering",
    "brakeEnabled": "affected_by_brake",
    "handbrakeEnabled": "affected_by_handbrake",
    "engineEnabled": "affected_by_engine",
    "absEnabled": "abs_enabled",
    "tractionControlEnabled": "traction_control_enabled",
}
# Blueprint-only wheel values: accepted in params, ignored on apply.
_WHEEL_READ_ONLY = {"corneringStiffness", "springRate", "suspensionDampingRatio", "wheelWidthM"}


class _FieldUnavailable(Exception):
    """A requested parameter has no field on this engine build's physics control."""


def _is_number(value):
    return type(value) in (int, float) and abs(value) < 2**53 and math.isfinite(value)


def _number(value, low, high, low_inclusive, field):
    if not _is_number(value) or value > high or (value < low if low_inclusive else value <= low):
        raise ValueError(f"{field} out of range")
    return float(value)


def _curve(value, x_range, y_range, field, *, min_points=1, max_points=64, strict_x=False):
    if type(value) is not list or not min_points <= len(value) <= max_points:
        raise ValueError(f"{field} point count out of range")
    points = []
    for point in value:
        if type(point) not in (list, tuple) or len(point) != 2:
            raise ValueError(f"{field} points must be [x, y] pairs")
        x = _number(point[0], *x_range, f"{field} x")
        y = _number(point[1], *y_range, f"{field} y")
        if strict_x and points and x <= points[-1][0]:
            raise ValueError(f"{field} x must strictly increase")
        points.append([x, y])
    return points


def _gear_ratios(value, field):
    if type(value) is not list or not 1 <= len(value) <= 12:
        raise ValueError(f"{field} length out of range")
    if field == "reverseGearRatios":
        # CARLA 倒挡齿比带负号；接受非零且绝对值不超过 20，正负以引擎回读为准。
        ratios = [_number(item, -20.0, 20.0, True, field) for item in value]
        if any(ratio == 0 for ratio in ratios):
            raise ValueError(f"{field} must be non-zero")
        return ratios
    return [_number(item, 0.0, 20.0, False, field) for item in value]


def validate_params(params):
    """Validate sparse v2 params and return a normalized copy (floats, canonical order).

    Raises ValueError naming the offending field. Unknown keys are rejected;
    read-only wheel values are validated then dropped (blueprint values).
    """
    if type(params) is not dict or not set(params) <= set(_ORDER):
        raise ValueError("params has unknown fields")
    normalized = {}
    for key in _ORDER:
        if key not in params:
            continue
        value = params[key]
        if key in _SCALARS:
            _, low, high, inclusive = _SCALARS[key]
            normalized[key] = _number(value, low, high, inclusive, key)
        elif key == "maxTorqueNm":
            normalized[key] = _number(value, *_MAX_TORQUE_RANGE, key)
        elif key == "centerOfMassM":
            # Sparse per-axis: omitted axes keep the blueprint/original value,
            # resolved against the actor at apply time.
            if type(value) is not dict or not value or not set(value) <= {"x", "y", "z"}:
                raise ValueError("centerOfMassM must carry at least one of x/y/z")
            normalized[key] = {axis: _number(value[axis], -5.0, 5.0, True, f"centerOfMassM.{axis}")
                               for axis in "xyz" if axis in value}
        elif key == "inertiaTensorScale":
            if type(value) is not dict or set(value) != {"x", "y", "z"}:
                raise ValueError("inertiaTensorScale must carry exactly x/y/z positive scale factors")
            normalized[key] = {axis: _number(value[axis], 0.0, 100.0, False,
                                           f"inertiaTensorScale.{axis}") for axis in "xyz"}
        elif key == "differentialType":
            if type(value) is not int or value not in (0, 1, 2, 3):
                raise ValueError("differentialType must be 0, 1, 2 or 3")
            normalized[key] = value
        elif key == "torqueCurve":
            normalized[key] = _curve(value, (0.0, 30000.0, True), (0.0, 10000.0, True), key,
                                     min_points=2, max_points=32, strict_x=True)
        elif key == "steeringCurve":
            normalized[key] = _curve(value, (0.0, 400.0, True), (0.0, 2.0, True), key)
        elif key in ("forwardGearRatios", "reverseGearRatios"):
            normalized[key] = _gear_ratios(value, key)
        elif key == "useAutomaticGears":
            if type(value) is not bool:
                raise ValueError("useAutomaticGears must be a boolean")
            normalized[key] = value
        elif key == "wheels":
            normalized[key] = _validate_wheels(value)
    # Check only explicitly selected values; sparse profiles retain native settings.
    for low, high, equality in (("idleRpm", "maxRpm", False),
                                ("changeDownRpm", "changeUpRpm", True),
                                ("changeUpRpm", "maxRpm", True),
                                ("changeDownRpm", "maxRpm", True)):
        if low in normalized and high in normalized and (normalized[low] > normalized[high]
                or not equality and normalized[low] == normalized[high]):
            raise ValueError(f"{low} must be {'at most' if equality else 'below'} {high}")
    return normalized


def _validate_wheels(value):
    if type(value) is not list or not value:
        raise ValueError("wheels must be a non-empty list")
    allowed = {"position", *_WHEEL_NUMBERS, *_WHEEL_BOOLEANS, *_WHEEL_READ_ONLY}
    seen, wheels = set(), []
    for entry in value:
        if type(entry) is not dict or not set(entry) <= allowed or entry.get("position") not in _POSITIONS:
            raise ValueError("wheels entry has unknown fields or position")
        position = entry["position"]
        if position in seen:
            raise ValueError(f"wheels.{position} duplicated")
        seen.add(position)
        wheel = {"position": position}
        for key, (_, low, high, inclusive, _) in _WHEEL_NUMBERS.items():
            if key in entry:
                wheel[key] = _number(entry[key], low, high, inclusive, f"wheels.{position}.{key}")
        for key in _WHEEL_BOOLEANS:
            if key in entry:
                if type(entry[key]) is not bool:
                    raise ValueError(f"wheels.{position}.{key} must be a boolean")
                wheel[key] = entry[key]
        for key in _WHEEL_READ_ONLY & set(entry):
            if not _is_number(entry[key]):
                raise ValueError(f"wheels.{position}.{key} must be a finite number")
        if len(wheel) > 1:  # entries carrying only read-only values apply nothing
            wheels.append(wheel)
    wheels.sort(key=lambda wheel: _POSITIONS.index(wheel["position"]))
    return wheels


def _expected_params(params):
    """Params the transaction must write and confirm.

    An explicit torqueCurve wins over maxTorqueNm peak scaling; an all
    read-only wheels list applies nothing and is dropped.
    """
    expected = {key: value for key, value in params.items()
                if not (key == "maxTorqueNm" and "torqueCurve" in params)
                and not (key == "wheels" and not value)}
    return expected


def _applied_names(expected):
    names = []
    for key in _ORDER:
        if key not in expected:
            continue
        if key == "wheels":
            names.extend(f"wheels.{wheel['position']}.{field}"
                         for wheel in expected["wheels"] for field in wheel if field != "position")
        else:
            names.append(key)
    return names


def _matches(observed, expected):
    # CARLA stores physics scalars as single-precision floats.
    return _is_number(observed) and 0 < observed < 2**53 and math.isclose(observed, expected, rel_tol=1e-6)


def _params_match(observed, expected):
    if type(expected) is bool:
        return observed is expected
    if type(expected) in (int, float):
        return _is_number(observed) and math.isclose(observed, expected, rel_tol=1e-6, abs_tol=1e-9)
    if type(expected) is dict:
        return (type(observed) is dict and set(observed) == set(expected)
                and all(_params_match(observed[key], expected[key]) for key in expected))
    if type(expected) is list:
        return (type(observed) is list and len(observed) == len(expected)
                and all(_params_match(item, want) for item, want in zip(observed, expected)))
    return observed == expected


def _point_xy(point, field):
    if type(point) in (list, tuple) and len(point) == 2:
        x, y = point
    else:
        x, y = getattr(point, "x", None), getattr(point, "y", None)
    if not _is_number(x) or not _is_number(y):
        raise _FieldUnavailable(field)
    return [float(x), float(y)]


def _read_curve(physics, attribute, field):
    if not hasattr(physics, attribute):
        raise _FieldUnavailable(field)
    raw = getattr(physics, attribute)
    if type(raw) not in (list, tuple):
        raise _FieldUnavailable(field)
    return [_point_xy(point, field) for point in raw]


def _read_wheels(physics):
    wheels = getattr(physics, "wheels", None)
    if type(wheels) not in (list, tuple) or len(wheels) != 4:
        raise _FieldUnavailable("wheels")
    for index, wheel in enumerate(wheels):
        if getattr(wheel, "wheel_index", index) != index:
            raise _FieldUnavailable("wheels")
    return wheels


def _extract(physics, expected):
    """Read the expected parameter keys back from a physics control, in params space."""
    observed = {}
    for key in _ORDER:
        if key not in expected:
            continue
        if key in _SCALARS:
            attribute = native_field(physics, _SCALARS[key][0])
            value = getattr(physics, attribute, None)
            if not hasattr(physics, attribute) or not _is_number(value):
                raise _FieldUnavailable(key)
            observed[key] = float(value) / _SCALES.get(key, 1.0)
        elif key in ("centerOfMassM", "inertiaTensorScale"):
            com = getattr(physics, "center_of_mass" if key == "centerOfMassM" else "inertia_tensor_scale", None)
            parts = {axis: getattr(com, axis, None) for axis in "xyz"}
            if com is None or not all(_is_number(part) for part in parts.values()):
                raise _FieldUnavailable(key)
            observed[key] = {axis: float(parts[axis]) for axis in "xyz"}
        elif key == "differentialType":
            value = getattr(physics, "differential_type", None)
            if type(value) is not int or value not in (0, 1, 2, 3):
                raise _FieldUnavailable(key)
            observed[key] = value
        elif key == "maxTorqueNm":
            if hasattr(physics, "max_torque"):
                if not _is_number(physics.max_torque):
                    raise _FieldUnavailable(key)
                observed[key] = float(physics.max_torque)
                continue
            curve = _read_curve(physics, "torque_curve", key)
            if not curve:
                raise _FieldUnavailable(key)
            observed[key] = max(point[1] for point in curve)
        elif key == "torqueCurve":
            observed[key] = _read_curve(physics, "torque_curve", key)
        elif key == "steeringCurve":
            observed[key] = _read_curve(physics, "steering_curve", key)
        elif key in ("forwardGearRatios", "reverseGearRatios"):
            attribute = "forward_gear_ratios" if key == "forwardGearRatios" else "reverse_gear_ratios"
            raw = getattr(physics, attribute, None)
            if not hasattr(physics, attribute) or type(raw) not in (list, tuple) \
                    or not all(_is_number(item) for item in raw):
                raise _FieldUnavailable(key)
            observed[key] = [float(item) for item in raw]
        elif key == "useAutomaticGears":
            value = getattr(physics, native_field(physics, "use_automatic_gears"), None)
            if type(value) is not bool:
                raise _FieldUnavailable(key)
            observed[key] = value
        elif key == "wheels":
            wheels = _read_wheels(physics)
            rows = []
            for entry in expected["wheels"]:
                wheel = wheels[_POSITIONS.index(entry["position"])]
                row = {"position": entry["position"]}
                for field in entry:
                    if field == "position":
                        continue
                    if field in _WHEEL_NUMBERS:
                        attribute, _, _, _, scale = _WHEEL_NUMBERS[field]
                        attribute = native_field(wheel, attribute)
                        value = getattr(wheel, attribute, None)
                        if not hasattr(wheel, attribute) or not _is_number(value):
                            raise _FieldUnavailable(f"wheels.{entry['position']}.{field}")
                        row[field] = float(value) / scale
                    else:
                        value = getattr(wheel, _WHEEL_BOOLEANS[field], None)
                        if type(value) is not bool:
                            raise _FieldUnavailable(f"wheels.{entry['position']}.{field}")
                        row[field] = value
                rows.append(row)
            observed[key] = rows
    return observed


def _make_point(template, x, y):
    """Construct a curve point with the existing point type; degrade to a namespace."""
    if template:
        cls = type(template[0])
        try:
            point = cls(x, y)
            if _is_number(getattr(point, "x", None)) and _is_number(getattr(point, "y", None)):
                return point
        except Exception:
            pass
        try:
            point = cls()
            point.x, point.y = x, y
            return point
        except Exception:
            pass
    return SimpleNamespace(x=x, y=y)


def _make_center_of_mass(template, values):
    try:
        com = type(template)(values["x"], values["y"], values["z"])
        if all(_is_number(getattr(com, axis, None)) for axis in "xyz"):
            return com
    except Exception:
        pass
    return SimpleNamespace(**values)


def _preflight(physics, expected):
    """Every requested field must exist on this engine build before any write."""
    for key in expected:
        if key in _SCALARS:
            if not hasattr(physics, native_field(physics, _SCALARS[key][0])):
                raise _FieldUnavailable(key)
        elif key in ("centerOfMassM", "inertiaTensorScale", "differentialType"):
            attribute = {"centerOfMassM": "center_of_mass", "inertiaTensorScale": "inertia_tensor_scale",
                         "differentialType": "differential_type"}[key]
            if not hasattr(physics, attribute):
                raise _FieldUnavailable(key)
        elif key in ("maxTorqueNm", "torqueCurve"):
            if key == "maxTorqueNm" and hasattr(physics, "max_torque"):
                continue
            curve = _read_curve(physics, "torque_curve", key)
            if key == "maxTorqueNm" and "torqueCurve" not in expected \
                    and (not curve or max(point[1] for point in curve) <= 0):
                raise _FieldUnavailable(key)
        elif key == "steeringCurve":
            if not hasattr(physics, "steering_curve"):
                raise _FieldUnavailable(key)
        elif key in ("forwardGearRatios", "reverseGearRatios"):
            attribute = "forward_gear_ratios" if key == "forwardGearRatios" else "reverse_gear_ratios"
            if not hasattr(physics, attribute):
                raise _FieldUnavailable(key)
        elif key == "useAutomaticGears":
            if not hasattr(physics, native_field(physics, "use_automatic_gears")):
                raise _FieldUnavailable(key)
        elif key == "wheels":
            wheels = _read_wheels(physics)
            for entry in expected["wheels"]:
                wheel = wheels[_POSITIONS.index(entry["position"])]
                for field in entry:
                    if field == "position":
                        continue
                    attribute = (_WHEEL_NUMBERS[field][0] if field in _WHEEL_NUMBERS
                                 else _WHEEL_BOOLEANS[field])
                    if not hasattr(wheel, native_field(wheel, attribute)):
                        raise _FieldUnavailable(f"wheels.{entry['position']}.{field}")


def _encode(physics, expected):
    """Write expected params onto a candidate physics control (not yet applied)."""
    _preflight(physics, expected)
    for key in _ORDER:
        if key not in expected:
            continue
        value = expected[key]
        if key in _SCALARS:
            setattr(physics, native_field(physics, _SCALARS[key][0]), value * _SCALES.get(key, 1.0))
        elif key == "centerOfMassM":
            physics.center_of_mass = _make_center_of_mass(physics.center_of_mass, value)
        elif key == "inertiaTensorScale":
            physics.inertia_tensor_scale = _make_center_of_mass(physics.inertia_tensor_scale, value)
        elif key == "differentialType":
            physics.differential_type = value
        elif key == "torqueCurve":
            template = list(physics.torque_curve)
            physics.torque_curve = [_make_point(template, x, y) for x, y in value]
        elif key == "maxTorqueNm":
            if hasattr(physics, "max_torque"):
                physics.max_torque = value
                continue
            template = list(physics.torque_curve)
            curve = [_point_xy(point, key) for point in template]
            factor = value / max(point[1] for point in curve)
            physics.torque_curve = [_make_point(template, x, y * factor) for x, y in curve]
        elif key == "steeringCurve":
            template = list(physics.steering_curve or [])
            physics.steering_curve = [_make_point(template, x, y) for x, y in value]
        elif key in ("forwardGearRatios", "reverseGearRatios"):
            attribute = "forward_gear_ratios" if key == "forwardGearRatios" else "reverse_gear_ratios"
            setattr(physics, attribute, list(value))
        elif key == "useAutomaticGears":
            setattr(physics, native_field(physics, "use_automatic_gears"), value)
        elif key == "wheels":
            wheels = list(physics.wheels)
            for entry in value:
                index = _POSITIONS.index(entry["position"])
                try:
                    wheel = copy(wheels[index])
                except Exception:
                    wheel = wheels[index]
                for field, field_value in entry.items():
                    if field == "position":
                        continue
                    if field in _WHEEL_NUMBERS:
                        attribute, _, _, _, scale = _WHEEL_NUMBERS[field]
                        setattr(wheel, native_field(wheel, attribute), field_value * scale)
                    else:
                        setattr(wheel, _WHEEL_BOOLEANS[field], field_value)
                wheels[index] = wheel
            physics.wheels = wheels


def prepare_dynamics(binding, payload, ego, server_version=None):
    """Validate the frozen profile against the running engine before writing.

    Second gate behind the platform capability matrix: a declared
    ``targetCarlaVersion`` must match the running server family, and
    parameters the matrix marks unsupported / needs-verification for the
    running family are rejected before any SDK write.
    """
    if "dynamicsResourceHash" not in binding and "dynamicsResource" not in payload:
        return None
    row = payload.get("dynamicsResource")
    snapshot = payload["snapshot"]
    try:
        config = row["value"]
        target = config["nativePhysics"]
        blueprint = _MODELS[config["model"]]
        source = target["source"]
        target_version = target.get("targetCarlaVersion")
        if target_version not in (None, "1.0", "0.9.16"):
            raise ValueError
        if target["schemaVersion"] == "aw-hil.native-mass/1":
            if set(target) - {"targetCarlaVersion"} != {"schemaVersion", "blueprintId", "massKg", "source"}:
                raise ValueError
            params = validate_params({"massKg": target["massKg"]})
        elif target["schemaVersion"] == "aw-hil.native-dynamics/2":
            if set(target) - {"targetCarlaVersion"} != {"schemaVersion", "blueprintId", "source", "params"}:
                raise ValueError
            params = validate_params(target["params"])
            if not params or any(len(wheel) < 2 or set(wheel) & _WHEEL_READ_ONLY
                                 for wheel in target["params"].get("wheels", [])):
                raise ValueError
        else:
            raise ValueError
        if (payload.get("dynamicsPreparation") != "owned-braked-frames/v1"
                or set(row) != {"kind", "id", "version", "sha256", "value"} or row["kind"] != "vehicle"
                or type(row["id"]) is not str or not row["id"].strip() or len(row["id"]) > 128
                or type(row["version"]) is not int or row["version"] < 1
                or type(binding["dynamicsResourceHash"]) is not str or _hash(row) != binding["dynamicsResourceHash"]
                or _hash(config) != row["sha256"] or set(config) != {"model", "nativePhysics"}
                or type(source) is not str or not source.strip() or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,160}", source)
                or snapshot["schemaVersion"] != NATIVE_SCHEMA or not snapshot["map"]["opendriveSha256"]
                or target["blueprintId"] != blueprint or snapshot["ego"]["typeId"] != blueprint
                or ego.type_id != blueprint or not callable(getattr(ego, "apply_physics_control", None))):
            raise ValueError
        family = carla_family(server_version)
        if target_version and family is None:
            raise ExecutionNotApplied(
                "dynamics_version_unverified",
                f"档案声明目标 CARLA {target_version}，但无法确认运行服务端版本，禁止写入")
        if target_version and family != target_version:
            raise ExecutionNotApplied(
                "dynamics_version_mismatch",
                f"档案目标 CARLA {target_version} 与运行服务端 {server_version} 不一致，禁止写入")
        blocked = blocked_params(params, family) if family else []
        if blocked:
            raise ExecutionNotApplied(
                "dynamics_capability_blocked",
                f"CARLA {family} 下以下参数不支持或需真机核验，禁止写入："
                + "、".join(f"{name}（{status}）" for name, status in blocked))
        return NativeDynamics(row, snapshot["ego"]["physics"]["massKg"], params, blueprint,
                              schema_version=target["schemaVersion"],
                              target_carla_version=target_version,
                              server_version=server_version)
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise ExecutionNotApplied("invalid_dynamics_resource",
                                  "A matching native dynamics resource and actor are required") from exc


class NativeDynamics:
    def __init__(self, row, before, params, blueprint, *, schema_version="aw-hil.native-dynamics/2",
                 target_carla_version=None, server_version=None):
        self.target_carla_version = target_carla_version
        self.server_version = server_version
        self.before, self.blueprint = before, blueprint
        self.params = params
        self.expected = _expected_params(params)
        self.target = self.expected.get("massKg", before)
        self.schema_version = schema_version
        self.resource = {"resourceId": row["id"], "resourceVersion": row["version"],
                         "resourceSha256": row["sha256"], "blueprintId": blueprint}
        self.drift = self.attempted = False
        self.original = None
        self._original_params = None
        self.frames = []

    def _receipt(self, state, observed_mass, readback_params):
        # A failed preflight records no applied fields: no SDK write was attempted.
        v2 = self.schema_version == "aw-hil.native-dynamics/2"
        no_write = v2 and state == "rolled-back" and not self.attempted
        return {**self.resource, "beforeMassKg": self.before, "targetMassKg": self.target,
                "readbackMassKg": observed_mass, "state": state, "driftDetected": self.drift,
                "preparationFrames": list(self.frames),
                "dynamicsSchemaVersion": self.schema_version,
                "targetCarlaVersion": self.target_carla_version,
                "carlaServerVersion": self.server_version,
                "paramsApplied": [] if no_write else _applied_names(self.expected),
                **({"beforeParams": {} if no_write else deepcopy(self._original_params)} if v2 else {}),
                "readbackParams": {} if no_write else readback_params}

    def _confirm(self, ego, expected_mass, expected_params, guard, advance):
        # Each dedicated frame is explicitly requested by the resource
        # preparation policy. No business frame is confirmed here.
        consecutive = 0
        for _ in range(4):
            if self.attempted:
                frame, sim = advance()
            physics = ego.get_physics_control()
            observed_mass = getattr(physics, "mass", None)
            try:
                readback = _extract(physics, expected_params)
                matched = _matches(observed_mass, expected_mass) and _params_match(readback, expected_params)
            except _FieldUnavailable:
                readback, matched = {}, False
            if self.attempted:
                self.frames.append({"frame": frame, "simulationTime": sim, "readbackMassKg": observed_mass})
            consecutive = consecutive + 1 if matched else 0
            if consecutive == 2:
                guard()
                return observed_mass, readback
        raise ExecutionError("dynamics_readback_failed",
                             "Two consistent dynamics readings were not available")

    def _original_intact(self):
        try:
            return (_matches(self.original.mass, self.before)
                    and _params_match(_extract(self.original, self.expected), self._original_params))
        except Exception:
            return False

    def _repair_original(self):
        # Encoding a candidate that shares nested objects with the original
        # must not corrupt the restore value; rewrite it from the snapshot.
        try:
            if self._original_params is not None and not self._original_intact():
                _encode(self.original, self._original_params)
                if "massKg" not in self.expected:
                    self.original.mass = self.before
        except Exception:
            pass

    def apply(self, ego, guard, advance):
        self.original = ego.get_physics_control()
        candidate = ego.get_physics_control()
        if (candidate is self.original or not _matches(self.original.mass, self.before)
                or not _matches(candidate.mass, self.before)):
            raise ExecutionError("dynamics_baseline_changed",
                                 "Native dynamics differ from the captured baseline")
        self.before = float(self.original.mass)
        if "massKg" not in self.expected:
            self.target = self.before
        try:
            com = self.expected.get("centerOfMassM")
            if com is not None and set(com) != {"x", "y", "z"}:
                original_com = _extract(self.original, {"centerOfMassM": {}})["centerOfMassM"]
                self.expected["centerOfMassM"] = {**original_com, **com}
            self._original_params = _extract(self.original, self.expected)
            if self.schema_version == "aw-hil.native-dynamics/2":
                # Reject a baseline that could not pass the same evidence checks
                # on restore. In particular, do not replace an empty reference
                # torque/gear curve and then discover it cannot be confirmed.
                validate_params(self._original_params)
            _encode(candidate, self.expected)
            encoded = _extract(candidate, self.expected)
        except _FieldUnavailable as exc:
            self._repair_original()
            raise ExecutionError("dynamics_field_unavailable",
                                 f"Native physics field unavailable on this engine build: {exc}") from exc
        except Exception as exc:
            self._repair_original()
            raise ExecutionError("dynamics_encoding_failed",
                                 "A separate native control could not encode dynamics") from exc
        if not _params_match(encoded, self.expected) or not self._original_intact():
            self._repair_original()
            raise ExecutionError("dynamics_encoding_failed",
                                 "A separate native control could not encode dynamics")
        guard()
        self.attempted = True
        ego.apply_physics_control(candidate)
        observed_mass, readback = self._confirm(ego, self.target, self.expected, guard, advance)
        return self._receipt("applied", observed_mass, readback)

    def verify(self, ego):
        # A failed readback also latches the failure. Only stop may restore.
        try:
            if self.drift or ego.type_id != self.blueprint:
                raise ValueError
            physics = ego.get_physics_control()
            if not _matches(physics.mass, self.target) \
                    or not _params_match(_extract(physics, self.expected), self.expected):
                raise ValueError
        except Exception as error:
            self.drift = True
            raise ExecutionNotApplied("dynamics_drift",
                                      "Vehicle dynamics drift or unavailable readback. Stop the Run") from error

    def update_wheel_friction(self, ego, targets, guard):
        """Change only tyre factors inside this original transaction, no tick.

        The caller must confirm the new expected values after its one explicit
        business step. Original controls/baselines and preparation receipts are
        retained; this method never starts a second dynamics transaction.
        """
        self.friction_update_attempted = False
        if (type(targets) is not list or len(targets) != 4
                or any(not _is_number(value) or not 0 <= value <= 10 for value in targets)):
            raise ExecutionNotApplied("authoring_mu_native_range", "逐轮等效目标超出原生0–10范围")
        self.verify(ego)
        if not self.attempted or self.original is None or not self._original_intact():
            raise ExecutionNotApplied("dynamics_baseline_changed", "逐轮更新缺少原始事务恢复基线")
        expected = deepcopy(self.expected)
        if [wheel["position"] for wheel in expected.get("wheels", [])] != list(_POSITIONS):
            raise ExecutionNotApplied("authoring_wheel_count", "逐轮更新需要完整四轮事务目标")
        for wheel, target in zip(expected["wheels"], targets):
            wheel["frictionMultiplier"] = float(target)
        expected = validate_params(expected)
        if _params_match(expected, self.expected):
            return False
        candidate = ego.get_physics_control()
        if candidate is self.original or not _params_match(_extract(candidate, self.expected), self.expected):
            raise ExecutionNotApplied("dynamics_drift", "逐轮更新前原生物理目标已漂移")
        # Encode only the intended factor. All remaining native fields are
        # copied from the current control, never reset from an old profile.
        _encode(candidate, {"wheels": [{"position": position, "frictionMultiplier": float(target)}
                                        for position, target in zip(_POSITIONS, targets)]})
        if not self._original_intact() or not _params_match(_extract(candidate, expected), expected):
            self._repair_original()
            raise ExecutionNotApplied("dynamics_encoding_failed", "独立候选无法保留原始恢复基线及其余物理参数")
        guard()
        self.friction_update_attempted = True
        ego.apply_physics_control(candidate)
        self.expected = expected
        return True

    def restore(self, ego, guard, advance, *, rollback=False):
        if not rollback:
            self.frames.clear()
            try:
                self.verify(ego)
            except ExecutionNotApplied:
                pass  # Drift must not prevent a guarded restore.
        if self.attempted:
            guard()
            if ego.type_id != self.blueprint or not self._original_intact():
                raise ExecutionError("dynamics_restore_unconfirmed",
                                     "Native actor or original settings changed")
            ego.apply_physics_control(self.original)
        expected_params = self._original_params if self._original_params is not None else {}
        observed_mass, readback = self._confirm(ego, self.before, expected_params, guard, advance)
        return self._receipt("rolled-back" if rollback else "restored", observed_mass, readback)


def prepare_fleet_dynamics(row, actor, blueprint, server_version=None):
    """Build a dynamics transaction for one spawned fleet vehicle.

    ``row`` is a frozen binding row (with vehicleKey); the same profile,
    blueprint, target-version and capability checks as the single-vehicle
    path apply. The baseline is the actor's current engine readback.
    """
    try:
        config = row["value"]
        target = config["nativePhysics"]
        target_version = target.get("targetCarlaVersion")
        if target_version not in (None, "1.0", "0.9.16"):
            raise ValueError
        if target["schemaVersion"] == "aw-hil.native-mass/1":
            if set(target) - {"targetCarlaVersion"} != {"schemaVersion", "blueprintId", "massKg", "source"}:
                raise ValueError
            params = validate_params({"massKg": target["massKg"]})
        elif target["schemaVersion"] == "aw-hil.native-dynamics/2":
            if set(target) - {"targetCarlaVersion"} != {"schemaVersion", "blueprintId", "source", "params"}:
                raise ValueError
            params = validate_params(target["params"])
            if not params or any(len(wheel) < 2 or set(wheel) & _WHEEL_READ_ONLY
                                 for wheel in target["params"].get("wheels", [])):
                raise ValueError
        else:
            raise ValueError
        plain = {k: row[k] for k in ("kind", "id", "version", "sha256", "value")}
        if (row["kind"] != "vehicle" or _hash(config) != row["sha256"]
                or set(config) != {"model", "nativePhysics"}
                or _MODELS[config["model"]] != blueprint
                or target["blueprintId"] != blueprint or actor.type_id != blueprint
                or not callable(getattr(actor, "apply_physics_control", None))):
            raise ValueError
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise ExecutionNotApplied("invalid_dynamics_resource",
                                  "四车动力学档案与车辆蓝图不匹配，禁止写入") from exc
    family = carla_family(server_version)
    if target_version and family is None:
        raise ExecutionNotApplied("dynamics_version_unverified",
                                  f"档案声明目标 CARLA {target_version}，但无法确认运行服务端版本，禁止写入")
    if target_version and family != target_version:
        raise ExecutionNotApplied("dynamics_version_mismatch",
                                  f"档案目标 CARLA {target_version} 与运行服务端 {server_version} 不一致，禁止写入")
    blocked = blocked_params(params, family) if family else []
    if blocked:
        raise ExecutionNotApplied("dynamics_capability_blocked",
                                  f"CARLA {family} 下以下参数不支持或需真机核验，禁止写入："
                                  + "、".join(f"{name}（{status}）" for name, status in blocked))
    before = actor.get_physics_control().mass
    return NativeDynamics(plain, before, params, blueprint,
                          schema_version=target["schemaVersion"],
                          target_carla_version=target_version,
                          server_version=server_version)
