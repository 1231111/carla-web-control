"""Management-side validation of the gateway's sparse native dynamics contract.

The platform is independently deployable. It must be able to reject invalid
profiles and verify historical receipts without importing the gateway or CARLA.
"""
import math
import re


MASS_SCHEMA = "aw-hil.native-mass/1"
DYNAMICS_SCHEMA = "aw-hil.native-dynamics/2"
BLUEPRINTS = {"tesla-model3": "vehicle.tesla.model3", "nissan-patrol": "vehicle.nissan.patrol"}
_POSITIONS = ("FL", "FR", "RL", "RR")
# Inclusive upper limit and whether zero is allowed.
_SCALARS = {"massKg": (10000, False), "dragCoefficient": (2, True),
            "maxRpm": (30000, False), "maxTorqueNm": (10000, False),
            "finalRatio": (20, False), "gearChangeTimeS": (5, True), "revUpMoi": (100, True)}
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


def validate_profile(config):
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
    if set(settings) != {"schemaVersion", "blueprintId", field, "source"}:
        raise ValueError("unexpected nativePhysics profile fields")
    params = {"massKg": settings["massKg"]} if schema == MASS_SCHEMA else settings["params"]
    if type(params) is not dict or not params:
        raise ValueError("nativePhysics requires at least one writable parameter")
    for key, value in params.items():
        if not _valid_param(key, value):
            raise ValueError(f"invalid or unsupported nativePhysics parameter: {key}")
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
