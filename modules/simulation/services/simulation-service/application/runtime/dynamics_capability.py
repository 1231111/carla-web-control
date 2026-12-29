"""Gateway mirror of the platform dynamics capability matrix.

The canonical matrix lives in modules/platform/services/platform-api/app/dynamics_contract.py
(CAPABILITY_MATRIX) with per-field evidence notes. The gateway is
independently deployable and must not import the platform, so the statuses
are mirrored here and a platform test asserts both copies agree. Statuses:
supported / unsupported / needs-verification. The gateway re-checks at
initialize time against the running engine family; field-existence
preflight on the live physics object remains authoritative for supported
fields.
"""

TARGET_CARLA_VERSIONS = ("1.0", "0.9.16")

_PARAMS = ("massKg", "centerOfMassM", "dragCoefficient", "maxRpm", "maxTorqueNm",
           "torqueCurve", "finalRatio", "forwardGearRatios", "reverseGearRatios",
           "useAutomaticGears", "gearChangeTimeS", "revUpMoi", "steeringCurve")
_PARAMS += ("idleRpm", "engineBrakeEffect", "revDownRate", "differentialType", "frontRearSplit",
            "changeUpRpm", "changeDownRpm", "transmissionEfficiency", "chassisWidthM",
            "chassisHeightM", "downforceCoefficient", "dragAreaM2", "inertiaTensorScale",
            "sleepThresholdMps", "sleepSlopeLimit")
_WHEEL_FIELDS = ("frictionMultiplier", "radiusM", "maxSteerAngleDeg", "maxBrakeTorqueNm",
                 "maxHandbrakeTorqueNm", "steeringEnabled", "brakeEnabled",
                 "handbrakeEnabled", "engineEnabled", "absEnabled", "tractionControlEnabled")

_MATRIX_1_0 = {key: "supported" for key in _PARAMS}
_MATRIX_1_0.update({f"wheels.{key}": "supported" for key in _WHEEL_FIELDS})
_MATRIX_0_9_16 = {key: "needs-verification" for key in _PARAMS}
_MATRIX_0_9_16.update({f"wheels.{key}": "needs-verification" for key in _WHEEL_FIELDS})
_MATRIX_0_9_16.update({
    "massKg": "supported",
    "useAutomaticGears": "supported",
    "gearChangeTimeS": "supported",
    "wheels.frictionMultiplier": "supported",
    "wheels.radiusM": "supported",
    "wheels.maxHandbrakeTorqueNm": "supported",
    "wheels.absEnabled": "unsupported",
})
CAPABILITY_MATRIX = {"1.0": _MATRIX_1_0, "0.9.16": _MATRIX_0_9_16}


def carla_family(version):
    """Normalize a server/SDK version string to a matrix family, or None."""
    if type(version) is not str:
        return None
    if version == "0.9.16" or version.startswith("0.9.16."):
        return "0.9.16"
    if version == "1.0" or version.startswith(("1.0.", "1.0-")):
        return "1.0"
    return None


def blocked_params(params, family):
    """Matrix keys in params that the family cannot (yet) apply."""
    if family not in CAPABILITY_MATRIX:
        return []
    matrix = CAPABILITY_MATRIX[family]
    keys = []
    for key in params:
        if key == "wheels":
            fields = {field for wheel in params["wheels"] for field in wheel if field != "position"}
            keys.extend(f"wheels.{field}" for field in sorted(fields))
        else:
            keys.append(key)
    return [(key, matrix.get(key, "needs-verification"))
            for key in keys if matrix.get(key) != "supported"]
