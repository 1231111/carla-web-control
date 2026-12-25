"""Transactional CARLA 1.0 settings for a caller-owned, isolated test vehicle.

No client, discovery or live gateway access. The runner owns the newly spawned
actor and supplies a guarded synchronous advance(). Configuration readback
does not establish force calibration, measured CG or road adhesion.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import math
from pathlib import Path
import sys

from pydantic import ConfigDict, TypeAdapter

PLATFORM = str(Path(__file__).resolve().parents[5] / "modules/platform/services/platform-api")
if PLATFORM not in sys.path:
    sys.path.insert(0, PLATFORM)

from app.vehicle_physics import MAX_WHEELBASE_M, Mass, POSITIONS, Vector, Wheel, validate_profile


# Only setters implemented in ACarlaWheeledVehicle::ApplyWheelPhysicsControl.
# The width is returned by GetVehiclePhysicsControl, but there is no width setter.
WHEEL_FIELDS = {
    "radiusM": "wheel_radius",
    "frictionMultiplier": "friction_force_multiplier",
    "maxBrakeTorqueNm": "max_brake_torque",
    "maxHandbrakeTorqueNm": "max_hand_brake_torque",
    "maxSteerAngleDeg": "max_steer_angle",
    "steeringEnabled": "affected_by_steering",
    "brakeEnabled": "affected_by_brake",
    "handbrakeEnabled": "affected_by_handbrake",
    "absEnabled": "abs_enabled",
    "tractionControlEnabled": "traction_control_enabled",
}
_STRICT = ConfigDict(strict=True, allow_inf_nan=False)
_WHEEL_CHECK = {key: TypeAdapter(Wheel.model_fields[key].rebuild_annotation(), config=_STRICT)
                for key in WHEEL_FIELDS}
_MASS_CHECK = TypeAdapter(Mass, config=_STRICT)
MAX_CONFIRM_TICKS = 4


def _center(raw):
    vector = Vector.model_validate(raw)
    if max(map(abs, vector.xyz())) > MAX_WHEELBASE_M:
        raise ValueError("centerOfMassSettingM is outside the profile bounds")
    return vector.model_dump()


def validate_overrides(overrides):
    """Validate a sparse plan before launching an engine. Never apply defaults."""
    if overrides is None:
        return {}
    if not isinstance(overrides, dict) or set(overrides) - {"massKg", "centerOfMassSettingM", "wheels"}:
        raise ValueError("unsupported physics override, expected massKg, centerOfMassSettingM or wheels")
    result = {}
    if "massKg" in overrides:
        result["massKg"] = _MASS_CHECK.validate_python(overrides["massKg"])
    if "centerOfMassSettingM" in overrides:
        result["centerOfMassSettingM"] = _center(overrides["centerOfMassSettingM"])
    if "wheels" in overrides:
        rows = overrides["wheels"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 4:
            raise ValueError("wheels must contain one to four position-specific changes")
        seen = set()
        result["wheels"] = []
        for row in rows:
            if not isinstance(row, dict) or len(row) < 2 or row.get("position") not in POSITIONS:
                raise ValueError("expected wheel position FL/FR/RL/RR and at least one setting")
            position = row["position"]
            if position in seen or set(row) - {"position", *WHEEL_FIELDS}:
                raise ValueError(f"duplicate or unsupported wheel change at {position}")
            seen.add(position)
            change = {"position": position}
            for key, value in row.items():
                if key == "position":
                    continue
                if value is None:
                    raise ValueError(f"null wheel setting at {position}.{key}")
                change[key] = _WHEEL_CHECK[key].validate_python(value)
            result["wheels"].append(change)
    return result


def _check_controls(settings):
    wheels = settings["wheels"]
    if not any(row["brakeEnabled"] and row["maxBrakeTorqueNm"] > 0 for row in wheels):
        raise ValueError("missing active service brake")
    if not any(row["steeringEnabled"] and row["maxSteerAngleDeg"] > 0 for row in wheels):
        raise ValueError("missing active steering")


def _static(control):
    wheels = control.wheels
    if len(wheels) != 4:
        raise ValueError("an initialized four-wheel vehicle is required")
    values = []
    for index, wheel in enumerate(wheels):
        if type(wheel.wheel_index) is not int or wheel.wheel_index != index:
            raise ValueError("uninitialized or reordered wheel")
        fields = {name: getattr(wheel, key) for name, key in WHEEL_FIELDS.items()}
        fields["radiusM"] /= 100
        row = Wheel(position=POSITIONS[index], widthM=wheel.wheel_width / 100, **fields)
        if row.frictionMultiplier is None:
            raise ValueError("missing native wheel multiplier")
        values.append(row.model_dump(exclude_unset=True))
    center = control.center_of_mass
    data = {"massKg": _MASS_CHECK.validate_python(control.mass),
            "centerOfMassSettingM": _center({key: getattr(center, key) for key in "xyz"}),
            "wheels": values}
    _check_controls(data)
    return data


def _equal(a, b):
    # SDK setters and the RPC use binary32. This tolerance is for round-trip
    # quantization only, never for vehicle performance or calibration error.
    return a is b if type(a) is bool else math.isclose(a, b, abs_tol=1e-7, rel_tol=3e-7)


def _differences(expected, observed):
    result = [] if _equal(expected["massKg"], observed["massKg"]) else ["massKg"]
    for key in "xyz":
        if not _equal(expected["centerOfMassSettingM"][key], observed["centerOfMassSettingM"][key]):
            result.append("centerOfMassSettingM." + key)
    for left, right in zip(expected["wheels"], observed["wheels"], strict=True):
        for key in (*WHEEL_FIELDS, "widthM"):
            if not _equal(left[key], right[key]):
                result.append(f"wheels.{left['position']}.{key}")
    return result


def _target(baseline, profile, plan, blueprint):
    target = deepcopy(baseline)
    if profile is not None:
        model = "tesla-model3" if blueprint == "vehicle.tesla.model3" else "carla-vehicle"
        profile = validate_profile({"model": model, "physicsProfile": profile})
        if profile["source"]["kind"] != "carla-native" or profile["source"]["blueprintId"] != blueprint:
            raise ValueError("only a verified native profile for this blueprint can supply settings")
        for row, wheel in zip(target["wheels"], profile["wheels"], strict=True):
            if not _equal(row["widthM"], wheel["widthM"]):
                raise ValueError("CARLA 1.0 cannot change widthM at runtime")
            row.update({key: wheel[key] for key in WHEEL_FIELDS})
        for key in ("massKg", "centerOfMassSettingM"):
            target[key] = profile[key]
    for field in ("massKg", "centerOfMassSettingM"):
        if field in plan:
            target[field] = plan[field]
    for change in plan.get("wheels", []):
        target["wheels"][POSITIONS.index(change["position"])].update(change)
    _check_controls(target)
    return target


def _set(control, target):
    control.mass = target["massKg"]
    center = control.center_of_mass
    for key, value in target["centerOfMassSettingM"].items():
        setattr(center, key, value)
    control.center_of_mass = center
    wheels = control.wheels
    for wheel, row in zip(wheels, target["wheels"], strict=True):
        for name, key in WHEEL_FIELDS.items():
            setattr(wheel, key, row[name] * 100 if name == "radiusM" else row[name])
    # Both wheels and center_of_mass can be value copies in the Python bindings.
    control.wheels = wheels
    if _differences(target, _static(control)):
        raise ValueError("SDK could not encode the requested physics settings")


def _guard(actor, identity):
    world = actor.get_world()
    if (not actor.is_alive or not world.get_settings().synchronous_mode
            or (world.id, actor.id, actor.type_id) != identity):
        raise RuntimeError("lost synchronous actor ownership during physics transaction")


def _confirm(actor, identity, target, advance, observations):
    consecutive = 0
    for _ in range(MAX_CONFIRM_TICKS):
        snapshot = advance()
        _guard(actor, identity)
        if (type(snapshot.frame) is not int or snapshot.frame < 0 or snapshot.find(actor.id) is None
                or (observations and snapshot.frame != observations[-1]["frame"] + 1)):
            raise RuntimeError("invalid frame sequence during physics readback")
        actual = _static(actor.get_physics_control())
        mismatch = _differences(target, actual)
        observations.append({"frame": snapshot.frame, "values": actual, "mismatches": mismatch})
        consecutive = consecutive + 1 if not mismatch else 0
        if consecutive == 2:
            return actual
    raise RuntimeError(f"no stable physics readback after {MAX_CONFIRM_TICKS} ticks")


@contextmanager
def applied_physics(actor, profile, overrides, advance, evidence):
    """Yield verified settings, restoring the original native object on every write path.

    Caller must own this isolated, synchronized world and destroy its disposable
    actor even on failed rollback. Do not reuse a live gateway actor here.
    """
    plan = validate_overrides(overrides)
    identity = (actor.get_world().id, actor.id, actor.type_id)
    _guard(actor, identity)
    original = actor.get_physics_control()
    baseline = _static(original)
    target = _target(baseline, profile, plan, actor.type_id)
    changes = _differences(baseline, target)
    evidence.update(worldId=str(identity[0]), actorId=identity[1], blueprintId=identity[2],
                    sourceSha256=profile["sha256"] if profile else None, baseline=baseline,
                    overrides=plan, target=target, changedFields=changes, writeAttempted=False,
                    applyConfirmed=False, applyReadback=[], restoreAttempted=False,
                    restoredBaseline=False, restoreReadback=[], physicsVerified=False)
    candidate = actor.get_physics_control()
    if _differences(baseline, _static(candidate)):
        raise RuntimeError("physics changed before application")
    if changes:
        if candidate is original:
            raise RuntimeError("native controller did not provide an independent settings copy")
        _set(candidate, target)
    _guard(actor, identity)
    try:
        if changes:
            # apply_physics_control has no durable acknowledgement. Even a
            # timeout can mean the command took effect, so always roll back.
            evidence["writeAttempted"] = True
            actor.apply_physics_control(candidate)
        active = _confirm(actor, identity, target, advance, evidence["applyReadback"])
        evidence["applyConfirmed"] = True
        yield deepcopy(active)
        _guard(actor, identity)
        evidence["endReadback"] = _static(actor.get_physics_control())
        if _differences(target, evidence["endReadback"]):
            raise RuntimeError("physics configuration drifted during the test")
    finally:
        try:
            _guard(actor, identity)
            restore = bool(changes)
            if not restore:
                # Even a run with no planned change can leave a broken wheel
                # configuration. Do not let validation of that state skip rollback.
                try:
                    restore = bool(_differences(baseline, _static(actor.get_physics_control())))
                except (TypeError, ValueError):
                    restore = True
            if restore:
                _guard(actor, identity)
                evidence["restoreAttempted"] = True
                actor.apply_physics_control(original)
                _confirm(actor, identity, baseline, advance, evidence["restoreReadback"])
            evidence["restoredBaseline"] = True
        except Exception as exc:
            evidence["restoreError"] = str(exc)
            raise RuntimeError("baseline physics restoration unconfirmed; discard the test actor") from exc
