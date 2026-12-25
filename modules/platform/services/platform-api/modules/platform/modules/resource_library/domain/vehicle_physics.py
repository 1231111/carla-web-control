"""Versioned four-wheel configuration evidence. No simulator I/O or actuation."""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timedelta
from typing import Annotated, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from modules.platform.modules.scenarios.contracts.scene_models import MAX_DYNAMICS_MASS_KG, MAX_WHEELBASE_M, MAX_CG_HEIGHT_M, MIN_CG_HEIGHT_M

SCHEMA = "aw-hil.vehicle-physics/1"
POSITIONS = ("FL", "FR", "RL", "RR")
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[^\x00-\x1f\x7f]+$")]
Blueprint = Annotated[str, Field(max_length=128, pattern=r"^vehicle\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_.-]+$")]
Mass = Annotated[float, Field(gt=0, le=MAX_DYNAMICS_MASS_KG)]
Frame = Annotated[int, Field(ge=0, lt=2**53)]
Torque = Annotated[float, Field(ge=0, le=100000)]


class _Exact(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Vector(_Exact):
    x: float = Field(ge=-1e6, le=1e6)
    y: float = Field(ge=-1e6, le=1e6)
    z: float = Field(ge=-1e6, le=1e6)

    def xyz(self):
        return self.x, self.y, self.z


class NativeSource(_Exact):
    kind: Literal["carla-native"]
    blueprintId: Blueprint
    gatewayId: str = Field(max_length=36)
    worldId: str = Field(pattern=r"^(0|[1-9][0-9]{0,19})$")
    actorId: int = Field(gt=0, lt=2**32)
    engineVersion: Literal["1.0"]
    frameStart: Frame
    frameEnd: Frame
    observedAt: str = Field(max_length=40)

    @model_validator(mode="after")
    def check_identity(self):
        if str(uuid.UUID(self.gatewayId)) != self.gatewayId or int(self.worldId) >= 2**64:
            raise ValueError("invalid gateway or world identity")
        if self.frameEnd < self.frameStart:
            raise ValueError("reversed capture interval")
        stamp = datetime.fromisoformat(self.observedAt)
        if stamp.utcoffset() != timedelta(0) or "T" not in self.observedAt:
            raise ValueError("expected ISO UTC observation time")
        return self


class ReferenceSource(_Exact):
    kind: Literal["reference"]
    blueprintId: Blueprint
    documentId: Text
    documentSha256: Digest
    vehicleVersion: Text
    loadCase: Text
    frontAxleLoadKg: Mass
    rearAxleLoadKg: Mass
    tireSpec: Text
    tirePressureKPa: float = Field(gt=0, le=2000)
    tireTemperatureC: float = Field(gt=-273.15, le=300)
    escEnabled: bool
    driveCalibrationId: Text
    brakeSystem: Text
    steeringSystem: Text

    @field_validator("documentId", "vehicleVersion", "loadCase", "tireSpec",
                     "driveCalibrationId", "brakeSystem", "steeringSystem")
    @classmethod
    def non_blank(cls, value):
        if not value.strip():
            raise ValueError("missing source identifier")
        return value


class Wheel(_Exact):
    position: Literal["FL", "FR", "RL", "RR"]
    wheelIndex: int | None = Field(default=None, ge=0, le=3)
    centerWorldM: Vector | None = None
    radiusM: float = Field(gt=0, le=2)
    widthM: float = Field(gt=0, le=2)
    frictionMultiplier: float | None = Field(ge=0, le=100)
    maxBrakeTorqueNm: Torque
    maxHandbrakeTorqueNm: Torque
    maxSteerAngleDeg: float = Field(ge=0, le=90)
    steeringEnabled: bool
    brakeEnabled: bool
    handbrakeEnabled: bool
    absEnabled: bool
    tractionControlEnabled: bool


def axle_span(centers):
    """3-D separation of axle midpoints, including suspension displacement."""
    fl, fr, rl, rr = centers
    front, rear = (tuple((a + b) / 2 for a, b in zip(left, right))
                   for left, right in ((fl, fr), (rl, rr)))
    span = math.dist(front, rear)
    # Both track vectors must point to the same side and across the car.
    tracks = [tuple(b - a for a, b in zip(l, r)) for l, r in ((fl, fr), (rl, rr))]
    longitudinal = tuple(f - r for f, r in zip(front, rear))
    if (not .5 < span <= MAX_WHEELBASE_M
            or any(not .25 < math.dist(l, r) <= 5 for l, r in ((fl, fr), (rl, rr)))
            or sum(a * b for a, b in zip(*tracks)) <= 0
            or any(abs(sum(a * b for a, b in zip(t, longitudinal))) > .25 * span for t in tracks)
            or any(abs(math.dist(f, r) - span) > .25 for f, r in ((fl, rl), (fr, rr)))):
        raise ValueError("invalid or uninitialized four-wheel geometry")
    return span


class PhysicsProfile(_Exact):
    schemaVersion: Literal["aw-hil.vehicle-physics/1"]
    source: NativeSource | ReferenceSource = Field(discriminator="kind")
    massKg: Mass
    wheelbaseM: float = Field(gt=.5, le=MAX_WHEELBASE_M)
    centerOfMassSettingM: Vector | None
    centerOfMassM: Vector | None
    wheels: list[Wheel] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def check_semantics(self):
        if tuple(w.position for w in self.wheels) != POSITIONS:
            raise ValueError("expected four distinct wheels in FL FR RL RR order")
        if not any(w.steeringEnabled and w.maxSteerAngleDeg > 0 for w in self.wheels):
            raise ValueError("missing active steering")
        if not any(w.brakeEnabled and w.maxBrakeTorqueNm > 0 for w in self.wheels):
            raise ValueError("missing service brake")
        if isinstance(self.source, NativeSource):
            if self.centerOfMassM is not None or self.centerOfMassSettingM is None:
                raise ValueError("native center-of-mass setting cannot establish the actual CG")
            if max(map(abs, self.centerOfMassSettingM.xyz())) > MAX_WHEELBASE_M:
                raise ValueError("center-of-mass setting outside vehicle envelope")
            if any(w.wheelIndex != i or w.centerWorldM is None or w.frictionMultiplier is None
                   for i, w in enumerate(self.wheels)):
                raise ValueError("native wheel index, center or multiplier missing")
            span = axle_span([w.centerWorldM.xyz() for w in self.wheels])
            if abs(span - self.wheelbaseM) > 1e-6:
                raise ValueError("wheelbaseM disagrees with native axle centers")
        else:
            if self.centerOfMassSettingM is not None or self.centerOfMassM is None:
                raise ValueError("reference requires a measured center of mass")
            if any(w.centerWorldM is not None or w.wheelIndex is not None or w.frictionMultiplier is not None
                   for w in self.wheels):
                raise ValueError("native wheel fields are not real-vehicle references")
            x, y, z = self.centerOfMassM.xyz()
            if not (0 < x < self.wheelbaseM and abs(y) <= 2 and MIN_CG_HEIGHT_M <= z <= MAX_CG_HEIGHT_M):
                raise ValueError("reference CG must be above ground between the axles")
            total = self.source.frontAxleLoadKg + self.source.rearAxleLoadKg
            if abs(total - self.massKg) > max(1., self.massKg * .01):
                raise ValueError("reference axle loads disagree with massKg")
        return self


def _canonical_number(value):
    # Web clients round-trip 1.0 and -0.0 as 1 and 0. Validate types before hashing.
    if isinstance(value, dict):
        return {k: _canonical_number(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_canonical_number(v) for v in value]
    return int(value) if type(value) is float and value.is_integer() else value


def seal_profile(raw):
    """Create a digest for the exact supplied fields. No inferred defaults."""
    try:
        profile = PhysicsProfile.model_validate(raw)
    except ValidationError as exc:
        error = exc.errors(include_input=False, include_url=False)[0]
        raise ValueError(".".join(map(str, error["loc"])) + ": " + error["msg"]) from None
    body = profile.model_dump(exclude_unset=True)
    encoded = json.dumps(_canonical_number(body), allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    return {**body, "sha256": hashlib.sha256(encoded).hexdigest()}


def validate_profile(config):
    raw = config.get("physicsProfile")
    if not isinstance(raw, dict) or not isinstance(raw.get("sha256"), str):
        raise ValueError("missing profile or sha256")
    profile = seal_profile({k: v for k, v in raw.items() if k != "sha256"})
    if profile["sha256"] != raw["sha256"]:
        raise ValueError("sha256 differs from parameter evidence")
    source = profile["source"]
    expected = "tesla-model3" if source["blueprintId"] == "vehicle.tesla.model3" else "carla-vehicle"
    if config.get("model") != expected or "dynamics" in config:
        raise ValueError("wrong vehicle model or mixed editor dynamics and parameter evidence")
    return profile


def check_profile_update(current, proposed, version, expected):
    """Never silently strip a profile or replace its vehicle with another one."""
    if "physicsProfile" in current or "physicsProfile" in proposed:
        if type(expected) is not int or version != expected:
            raise ValueError("expectedVersion must match the current vehicle resource version")
        if "physicsProfile" in current:
            previous = current["physicsProfile"]["source"]
            after = proposed.get("physicsProfile", {}).get("source", {})
            if any(previous[k] != after.get(k) for k in ("blueprintId", "kind")):
                raise ValueError("profile removal, blueprint or source kind change requires a separate resource")
