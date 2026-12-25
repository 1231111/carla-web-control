"""Scene model (P05, total spec §6 / §11).

SceneSnapshot + ScenarioVersion as Pydantic v2 models, with field-path
validation. This module is the single source of truth for the backend
scene schema; the frontend mirrors it in
apps/sim-workstation/src/modules/simulation/models/scene.ts (same field
names, same rules, same field-path format).

Schema version: "1.0" (see A45). Bumping the schema version is a
compatibility decision, not something any endpoint does silently.

Validation has two layers:
1. Structural (Pydantic field constraints): required fields, numeric
   ranges, enum values. Reported as {field, message} with dot-path
   fields, e.g. "environment.roadFriction".
2. Referential (validate_snapshot): entity-ID uniqueness across the
   whole snapshot, mountEntityId / routeId references, known mapId.
   These cannot be expressed as field constraints.

validate_snapshot(data) never raises: it returns a list of
ValidationIssue dicts (empty = valid). Endpoints use it so callers
always get the {valid, issues} shape inside the standard envelope
instead of a bare 422.
"""

from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, ValidationInfo, field_validator, model_serializer, model_validator

SCHEMA_VERSION = "1.0"

KNOWN_MAP_IDS = {"Town01", "Town03", "Town05"}
WEATHERS = {"clear", "cloudy", "rain", "snow", "fog", "dust", "night", "dawn", "dusk"}
TIMES_OF_DAY = {"day", "night", "dawn", "dusk", "morning", "afternoon", "evening"}
# P10: environment enums (our proposals, A73; the spec book names the
# concepts only — weather/lighting/time/fog/rain/snow/road state/friction).
ROAD_STATES = {"dry", "wet", "standing-water", "snow-covered", "icy"}
LIGHTINGS = {"day", "dusk", "night"}
CLOCK_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def derive_time_of_day_from_clock(clock: str) -> str:
    """HH:MM -> coarse timeOfDay (our proposal, A74).

    Mirrors the frontend helper in scene.ts (same buckets, locked by
    tests on both sides): 05:00-07:59 dawn, 08:00-16:59 day,
    17:00-18:59 dusk, otherwise night.
    """
    hour = int(clock.split(":")[0])
    if 5 <= hour < 8:
        return "dawn"
    if 8 <= hour < 17:
        return "day"
    if 17 <= hour < 19:
        return "dusk"
    return "night"


def derive_time_of_day(
    *, lighting: str | None = None, clock: str | None = None,
) -> str | None:
    """Derive timeOfDay from lighting / clockTime (clock wins, A74)."""
    if clock is not None:
        return derive_time_of_day_from_clock(clock)
    if lighting is not None:
        return {"day": "day", "dusk": "dusk", "night": "night"}[lighting]
    return None
# Ranges below are OUR proposals (A48): the spec book gives no numbers
# for them (only road friction 0.1-0.9 is verbatim, §2.4).
MAX_SPEED_MPS = 60.0
MAX_SENSOR_FREQUENCY_HZ = 200.0
MAX_SENSOR_RANGE_M = 500.0
MAX_DYNAMICS_MASS_KG = 10000.0
MAX_WHEELBASE_M = 10.0
# P08: 3-DOF bicycle parameter ranges (our proposals, A61; the spec book
# gives no numbers for them). Defaults mirror BicycleParams (dynamics.py).
MAX_CORNERING_STIFFNESS_N_PER_RAD = 500000.0
MIN_CG_HEIGHT_M = 0.05
MAX_CG_HEIGHT_M = 1.5
MAX_ENGINE_FORCE_N = 100000.0
MAX_BRAKE_FORCE_N = 100000.0
# Front/rear axle distances must add up to the wheelbase (tolerance).
AXLE_SUM_TOLERANCE_M = 0.05

PARTICIPANT_KINDS = {"vehicle", "pedestrian", "cyclist"}
PARTICIPANT_BEHAVIORS = {"cruise", "follow", "stop", "parked", "crossing", "idle", "yield"}
# P09：按种类的速度上限（我方提议，见 A68；规格书只给车辆 ≤60 m/s）。
# 行人步行 0–3 m/s，自行车骑行 0–10 m/s，交通车辆沿用 60 m/s。
PARTICIPANT_SPEED_LIMITS = {"pedestrian": 3.0, "cyclist": 10.0, "vehicle": MAX_SPEED_MPS}
# P09：触发类型。none = 无触发条件，Run 启动即运动；manual = 手动触发，
# P09 不提供触发动作（无新增接口），手动触发的参与者保持等待（见 A68）。
TRIGGER_TYPES = {"none", "time", "distance", "manual"}
# P09：单条轨迹最多航点数（我方提议，见 A68）。
MAX_TRAJECTORY_POINTS = 100
# P09：单次 Run 最多参与者数（我方提议，见 A68）。
MAX_PARTICIPANTS_PER_RUN = 32
# P09：轨迹航点须在场景编辑边界内（±100 m，A55）。
TRAJECTORY_BOUND_M = 100.0
SENSOR_TYPES = {"camera", "lidar", "radar", "gnss", "imu", "ultrasonic"}
# P11: calibration parameters per sensor type (our proposals, A80).
# Keys are the allowed entries of SensorEntity.calibration; ranges are
# enforced by validate_snapshot. timeOffsetMs (time sync) is allowed
# for every type; focalLengthPx/principalPointX/Y are camera intrinsics;
# channels is the LiDAR line count (mirrors the suite config).
CALIBRATION_KEYS = {
    "camera": {"focalLengthPx", "principalPointX", "principalPointY",
               "timeOffsetMs"},
    "lidar": {"channels", "timeOffsetMs"},
    "radar": {"timeOffsetMs"},
    "gnss": {"timeOffsetMs"},
    "imu": {"timeOffsetMs"},
    "ultrasonic": {"timeOffsetMs"},
}
CALIBRATION_RANGES = {
    "focalLengthPx": (100.0, 10000.0),
    "principalPointX": (0.0, 10000.0),
    "principalPointY": (0.0, 10000.0),
    "timeOffsetMs": (-1000.0, 1000.0),
    "channels": (1, 128),
}
# P11: pseudo-entity id for scene-fixed mounts (not a real entity;
# accepted wherever a mountEntityId is validated).
SENSOR_MOUNT_SCENE_ID = "scene"


class ValidationIssue(BaseModel):
    field: str
    message: str


class Pose3D(BaseModel):
    x: float
    y: float
    z: float = 0.0
    # Yaw in degrees, CCW from +X (platform convention, A47).
    yaw: float = 0.0


class RotationDeg(BaseModel):
    roll: float = Field(default=0.0, ge=-180.0, le=180.0)
    pitch: float = Field(default=0.0, ge=-180.0, le=180.0)
    yaw: float = Field(default=0.0, ge=-180.0, le=180.0)


class Vec3(BaseModel):
    x: float
    y: float
    z: float = 0.0


class DynamicsParams(BaseModel):
    massKg: float = Field(default=1500.0, gt=0.0, le=MAX_DYNAMICS_MASS_KG)
    wheelbaseM: float = Field(default=2.8, gt=0.5, le=MAX_WHEELBASE_M)
    # Optional 3-DOF bicycle parameters (Phase 4 defaults); absent = kinematic.
    corneringStiffnessNPerRad: Optional[float] = Field(default=None, gt=0.0)
    maxDecelMps2: Optional[float] = Field(default=None, gt=0.0)
    # P08: full 3-DOF bicycle parameter set (BicycleParams in dynamics.py).
    # All optional: absent = backend default. Front/rear stiffness win over
    # the single corneringStiffnessNPerRad when present (see A61).
    lfM: Optional[float] = Field(default=None, gt=0.0, le=MAX_WHEELBASE_M)
    lrM: Optional[float] = Field(default=None, gt=0.0, le=MAX_WHEELBASE_M)
    corneringStiffnessFrontNPerRad: Optional[float] = Field(
        default=None, gt=0.0, le=MAX_CORNERING_STIFFNESS_N_PER_RAD)
    corneringStiffnessRearNPerRad: Optional[float] = Field(
        default=None, gt=0.0, le=MAX_CORNERING_STIFFNESS_N_PER_RAD)
    cgHeightM: Optional[float] = Field(
        default=None, ge=MIN_CG_HEIGHT_M, le=MAX_CG_HEIGHT_M)
    maxEngineForceN: Optional[float] = Field(
        default=None, gt=0.0, le=MAX_ENGINE_FORCE_N)
    maxBrakeForceN: Optional[float] = Field(
        default=None, gt=0.0, le=MAX_BRAKE_FORCE_N)
    topSpeedMps: Optional[float] = Field(
        default=None, gt=0.0, le=MAX_SPEED_MPS)
    # Dynamics model reference: 'kinematic' (default) or 'bicycle' (3-DOF).
    # Draft only in P08: applied at the next Run start (P13), see A63.
    dynamicsModel: Literal["kinematic", "bicycle"] = "kinematic"

    @field_validator("lrM", mode="after")
    @classmethod
    def _axles_add_up_to_wheelbase(
        cls, v: Optional[float], info: ValidationInfo,
    ) -> Optional[float]:
        # Cross-field rule (same as frontend validateDynamicsParams, A62):
        # lfM + lrM must equal wheelbaseM (±0.05 m). Field validator (not
        # model validator) so the issue is reported on dynamics.lrM,
        # matching the frontend field path.
        if v is None:
            return v
        lf = info.data.get("lfM")
        wb = info.data.get("wheelbaseM")
        if lf is not None and wb is not None:
            if abs(lf + v - wb) > AXLE_SUM_TOLERANCE_M:
                raise ValueError(
                    f"lfM + lrM ({lf + v:.2f}) must equal "
                    f"wheelbaseM ({wb:.2f})"
                )
        return v


class VehicleEntity(BaseModel):
    id: str = Field(min_length=1)
    role: Literal["ego"] = "ego"
    model: str | None = Field(default=None, min_length=1)
    pose: Pose3D
    speedMps: float = Field(default=0.0, ge=0.0, le=MAX_SPEED_MPS)
    dynamics: DynamicsParams = Field(default_factory=DynamicsParams)
    behavior: str = Field(default="cruise")
    routeId: Optional[str] = None
    color: Optional[str] = None
    # P12: display name (rename draft, A50/A86). Optional so pre-P12
    # snapshots still parse; absent = fall back to the default label.
    name: Optional[str] = None


class ParticipantEntity(BaseModel):
    id: str = Field(min_length=1)
    kind: Literal["vehicle", "pedestrian", "cyclist"]
    model: str | None = Field(default=None, min_length=1)
    pose: Pose3D
    speedMps: float = Field(default=0.0, ge=0.0, le=MAX_SPEED_MPS)
    behavior: str = Field(default="cruise")
    routeId: Optional[str] = None
    # Optional polyline trajectory (waypoints in platform coords).
    trajectory: list[Vec3] = Field(default_factory=list)
    trigger: Optional[dict[str, Any]] = None
    # P09: loop the trajectory when the last waypoint is reached;
    # False (default) = stop at the end.
    loop: bool = False
    # P12: display name (rename draft, A50/A86). Optional, see VehicleEntity.
    name: Optional[str] = None


class SensorEntity(BaseModel):
    id: str = Field(min_length=1)
    type: Literal["camera", "lidar", "radar", "gnss", "imu", "ultrasonic"]
    mountEntityId: str = Field(min_length=1)
    position: Vec3 = Field(default_factory=lambda: Vec3(x=0.0, y=0.0, z=0.0))
    rotation: RotationDeg = Field(default_factory=RotationDeg)
    frequencyHz: float = Field(default=10.0, gt=0.0, le=MAX_SENSOR_FREQUENCY_HZ)
    # Optical sensors only; null for gnss/imu (no field of view).
    fovDeg: Optional[float] = Field(default=None, gt=0.0, le=360.0)
    rangeM: Optional[float] = Field(default=None, gt=0.0, le=MAX_SENSOR_RANGE_M)
    noiseSigma: float = Field(default=0.0, ge=0.0)
    # False = the engine cannot provide this sensor; the scene still
    # records it (unsupported items are flagged, never silently dropped).
    supported: bool = True
    calibration: dict[str, Any] = Field(default_factory=dict)
    # P12: display name (rename draft, A50/A86). Optional, see VehicleEntity.
    name: Optional[str] = None


class EnvironmentModel(BaseModel):
    weather: str = "clear"
    roadFriction: float = Field(default=0.8, ge=0.1, le=0.9)
    timeOfDay: str = "day"
    rain: float = Field(default=0.0, ge=0.0, le=1.0)
    fog: float = Field(default=0.0, ge=0.0, le=1.0)
    lighting: Optional[str] = None
    # P10: snowfall intensity 0-1 (same scale as rain/fog), road surface
    # state, and clock time HH:MM. All optional with safe defaults so
    # pre-P10 snapshots (without these fields) still parse.
    snow: float = Field(default=0.0, ge=0.0, le=1.0)
    roadState: str = "dry"
    clockTime: Optional[str] = None

    @field_validator("roadState")
    @classmethod
    def _road_state_known(cls, v: str) -> str:
        if v not in ROAD_STATES:
            raise ValueError(f"unknown roadState {v}")
        return v

    @field_validator("lighting")
    @classmethod
    def _lighting_known(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in LIGHTINGS:
            raise ValueError(f"unknown lighting {v}")
        return v

    @field_validator("clockTime")
    @classmethod
    def _clock_time_format(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not CLOCK_TIME_RE.match(v):
            raise ValueError(f"clockTime must be HH:MM, got {v!r}")
        return v


class ObstacleEntity(BaseModel):
    id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    pose: Pose3D
    size: Vec3  # length (x) / width (y) / height (z), metres, all > 0
    color: Optional[str] = None
    # P12: display name (rename draft, A50/A86). Optional, see VehicleEntity.
    name: Optional[str] = None


class Waypoint(BaseModel):
    x: float
    y: float
    z: float = 0.0


class RouteEntity(BaseModel):
    id: str = Field(min_length=1)
    name: Optional[str] = None
    waypoints: list[Waypoint] = Field(min_length=2)


class SceneEvent(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    trigger: dict[str, Any]
    action: dict[str, Any]


class MapRef(BaseModel):
    mapId: str = Field(min_length=1)
    name: Optional[str] = None


class CoordinateSystem(BaseModel):
    # Platform convention (A47): ENU, x east, y north, yaw CCW from +X.
    type: Literal["ENU"] = "ENU"
    origin: Vec3 = Field(default_factory=lambda: Vec3(x=0.0, y=0.0, z=0.0))
    unit: Literal["m"] = "m"
    yawConvention: str = "ccw-from-east"


class SceneMetadata(BaseModel):
    name: str = Field(min_length=1)
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    createdBy: Optional[str] = None
    createdAt: Optional[str] = None
    source: Optional[str] = None
    # Versioned authoring envelope, persisted by the ONE platform scene library.
    # Absent on old snapshots: serialization must remain byte-shape compatible.
    authoringDocument: Optional[dict[str, Any]] = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        value = handler(self)
        if self.authoringDocument is None:
            value.pop("authoringDocument", None)
        return value


class SceneSnapshot(BaseModel):
    schemaVersion: Literal["1.0"] = "1.0"
    sceneId: str = Field(min_length=1)
    map: MapRef
    coordinateSystem: CoordinateSystem = Field(default_factory=CoordinateSystem)
    egoVehicle: VehicleEntity
    traffic: list[ParticipantEntity] = Field(default_factory=list)
    sensors: list[SensorEntity] = Field(default_factory=list)
    environment: EnvironmentModel = Field(default_factory=EnvironmentModel)
    obstacles: list[ObstacleEntity] = Field(default_factory=list)
    routes: list[RouteEntity] = Field(default_factory=list)
    events: list[SceneEvent] = Field(default_factory=list)
    metadata: SceneMetadata

    @model_validator(mode="after")
    def candidate_models_require_authoring(self):
        if self.metadata.source != "scene-editor-document/1" and any(
                entity.model is None for entity in (self.egoVehicle, *self.traffic)):
            raise ValueError("只有完整制作文档可保存未映射的候选模型；普通场景必须提供 model")
        return self


class ScenarioVersionRecord(BaseModel):
    id: str = Field(min_length=1)
    scenarioId: str = Field(min_length=1)
    # §11: version is a string; "v<n>" mirrors the scenario int version.
    version: str = Field(min_length=1)
    mapId: str = Field(min_length=1)
    snapshot: SceneSnapshot
    validationStatus: Literal["valid", "invalid", "unknown"] = "unknown"
    createdAt: str
    createdBy: str = "user"


def _field_path(loc: tuple[Any, ...]) -> str:
    """Pydantic error loc -> dot-path field, e.g. ('traffic', 1, 'speedMps')."""
    parts: list[str] = []
    for p in loc:
        if isinstance(p, int):
            parts[-1] = f"{parts[-1]}[{p}]"
        else:
            parts.append(str(p))
    return ".".join(parts)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# P12: unknown-field tightening (A86). Pydantic ignores extra keys by
# default, so a mistyped key was silently dropped and the value never
# applied — the P09 report (participant "waypoints" instead of
# "trajectory") and the P10 report (environment "roadFriction" instead
# of "friction" in the /engine/environment body) both hit this. The
# validators below now report unknown keys as field-path issues.
# The frontend mirrors these sets in scene.ts (same paths, same hints).
_UNKNOWN_KEY_HINTS: dict[str, str] = {
    "waypoints": "did you mean 'trajectory'?",
    "friction": "the snapshot field is 'roadFriction'",
    "roadFriction": "the /engine/environment field is 'friction'",
}
_SNAPSHOT_KEYS = {
    "schemaVersion", "sceneId", "map", "coordinateSystem", "egoVehicle",
    "traffic", "sensors", "environment", "obstacles", "routes", "events",
    "metadata",
}
_MAP_KEYS = {"mapId", "name"}
_COORD_KEYS = {"type", "origin", "unit", "yawConvention"}
_METADATA_KEYS = {"name", "description", "tags", "createdBy", "createdAt", "source", "authoringDocument"}
_POSE_KEYS = {"x", "y", "z", "yaw"}
_VEC3_KEYS = {"x", "y", "z"}
_ROTATION_KEYS = {"roll", "pitch", "yaw"}
_DYNAMICS_KEYS = {
    "massKg", "wheelbaseM", "corneringStiffnessNPerRad", "maxDecelMps2",
    "lfM", "lrM", "corneringStiffnessFrontNPerRad",
    "corneringStiffnessRearNPerRad", "cgHeightM", "maxEngineForceN",
    "maxBrakeForceN", "topSpeedMps", "dynamicsModel",
}
_VEHICLE_KEYS = {
    "id", "role", "model", "pose", "speedMps", "dynamics", "behavior",
    "routeId", "color", "name",
}
_PARTICIPANT_KEYS = {
    "id", "kind", "model", "pose", "speedMps", "behavior", "routeId",
    "trajectory", "trigger", "loop", "name",
}
_SENSOR_KEYS = {
    "id", "type", "mountEntityId", "position", "rotation", "frequencyHz",
    "fovDeg", "rangeM", "noiseSigma", "supported", "calibration", "name",
}
_ENVIRONMENT_KEYS = {
    "weather", "roadFriction", "timeOfDay", "rain", "fog", "lighting",
    "snow", "roadState", "clockTime",
}
_OBSTACLE_KEYS = {"id", "kind", "pose", "size", "color", "name"}
_ROUTE_KEYS = {"id", "name", "waypoints"}
_EVENT_KEYS = {"id", "type", "trigger", "action"}


def _unknown_keys(data: Any, allowed: set[str], base: str) -> list[ValidationIssue]:
    """Report keys of a raw dict that are not in `allowed`.

    Field paths are dot paths (e.g. "traffic[0].waypoints"); known
    confusions carry a hint. Non-dict input reports nothing (the
    structural layer handles it)."""
    issues: list[ValidationIssue] = []
    if not isinstance(data, dict):
        return issues
    for key in data:
        if key not in allowed:
            hint = _UNKNOWN_KEY_HINTS.get(str(key))
            msg = f"unknown field '{key}'"
            if hint:
                msg += f" ({hint})"
            field = f"{base}.{key}" if base else str(key)
            issues.append(ValidationIssue(field=field, message=msg))
    return issues


def _validate_snapshot_unknown_keys(data: dict) -> list[ValidationIssue]:
    """Pre-pass over a raw snapshot dict: unknown keys at every level.

    Runs before the structural parse (Pydantic would silently drop
    extras). Only walks dicts/lists that are present and well-typed;
    anything else is left to the structural layer."""
    issues: list[ValidationIssue] = []
    issues += _unknown_keys(data, _SNAPSHOT_KEYS, "")
    if isinstance(data.get("map"), dict):
        issues += _unknown_keys(data["map"], _MAP_KEYS, "map")
    if isinstance(data.get("coordinateSystem"), dict):
        issues += _unknown_keys(data["coordinateSystem"], _COORD_KEYS, "coordinateSystem")
    if isinstance(data.get("metadata"), dict):
        issues += _unknown_keys(data["metadata"], _METADATA_KEYS, "metadata")
    if isinstance(data.get("egoVehicle"), dict):
        ev = data["egoVehicle"]
        issues += _unknown_keys(ev, _VEHICLE_KEYS, "egoVehicle")
        if isinstance(ev.get("pose"), dict):
            issues += _unknown_keys(ev["pose"], _POSE_KEYS, "egoVehicle.pose")
        if isinstance(ev.get("dynamics"), dict):
            issues += _unknown_keys(ev["dynamics"], _DYNAMICS_KEYS, "egoVehicle.dynamics")
    if isinstance(data.get("environment"), dict):
        issues += _unknown_keys(data["environment"], _ENVIRONMENT_KEYS, "environment")
    if isinstance(data.get("traffic"), list):
        for i, p in enumerate(data["traffic"]):
            issues += _unknown_keys(p, _PARTICIPANT_KEYS, f"traffic[{i}]")
            if isinstance(p, dict) and isinstance(p.get("pose"), dict):
                issues += _unknown_keys(p["pose"], _POSE_KEYS, f"traffic[{i}].pose")
    if isinstance(data.get("sensors"), list):
        for i, s in enumerate(data["sensors"]):
            issues += _unknown_keys(s, _SENSOR_KEYS, f"sensors[{i}]")
            if isinstance(s, dict) and isinstance(s.get("position"), dict):
                issues += _unknown_keys(s["position"], _VEC3_KEYS, f"sensors[{i}].position")
            if isinstance(s, dict) and isinstance(s.get("rotation"), dict):
                issues += _unknown_keys(s["rotation"], _ROTATION_KEYS, f"sensors[{i}].rotation")
    if isinstance(data.get("obstacles"), list):
        for i, o in enumerate(data["obstacles"]):
            issues += _unknown_keys(o, _OBSTACLE_KEYS, f"obstacles[{i}]")
            if isinstance(o, dict) and isinstance(o.get("pose"), dict):
                issues += _unknown_keys(o["pose"], _POSE_KEYS, f"obstacles[{i}].pose")
            if isinstance(o, dict) and isinstance(o.get("size"), dict):
                issues += _unknown_keys(o["size"], _VEC3_KEYS, f"obstacles[{i}].size")
    if isinstance(data.get("routes"), list):
        for i, r in enumerate(data["routes"]):
            issues += _unknown_keys(r, _ROUTE_KEYS, f"routes[{i}]")
    if isinstance(data.get("events"), list):
        for i, e in enumerate(data["events"]):
            issues += _unknown_keys(e, _EVENT_KEYS, f"events[{i}]")
    return issues


def _validate_trigger(trigger: Any, base: str) -> list[ValidationIssue]:
    """P09: trigger shape — {type: none|time|distance|manual, ...}.

    - none: no params, motion starts at run start.
    - time: atSeconds >= 0.
    - distance: withinM > 0 (distance to entityId, default 'ego').
    - manual: no params; never auto-activates (no trigger action in P09).
    """
    issues: list[ValidationIssue] = []
    if trigger is None:
        return issues
    if not isinstance(trigger, dict):
        return [ValidationIssue(field=base, message="trigger must be an object")]
    t = trigger.get("type")
    if t not in TRIGGER_TYPES:
        issues.append(ValidationIssue(
            field=f"{base}.type", message=f"unknown trigger type {t!r}"))
        return issues
    if t == "time":
        at = trigger.get("atSeconds")
        if not _is_number(at) or at < 0:
            issues.append(ValidationIssue(
                field=f"{base}.atSeconds", message="must be >= 0"))
    elif t == "distance":
        within = trigger.get("withinM")
        if not _is_number(within) or within <= 0:
            issues.append(ValidationIssue(
                field=f"{base}.withinM", message="must be > 0"))
        eid = trigger.get("entityId", "ego")
        if not isinstance(eid, str) or not eid:
            issues.append(ValidationIssue(
                field=f"{base}.entityId",
                message="entityId must be a non-empty string"))
    return issues


def _validate_trajectory(traj: Any, base: str) -> list[ValidationIssue]:
    """P09: trajectory shape — list of waypoints, each finite x/y within
    ±100 m (edit boundary, A55); at most MAX_TRAJECTORY_POINTS points."""
    issues: list[ValidationIssue] = []
    if traj is None:
        return issues
    if not isinstance(traj, list):
        return [ValidationIssue(field=base, message="trajectory must be an array")]
    if len(traj) > MAX_TRAJECTORY_POINTS:
        issues.append(ValidationIssue(
            field=base,
            message=f"at most {MAX_TRAJECTORY_POINTS} waypoints"))
    for j, w in enumerate(traj):
        f = f"{base}[{j}]"
        if not isinstance(w, dict) or not _is_number(w.get("x")) or not _is_number(w.get("y")):
            issues.append(ValidationIssue(
                field=f, message="waypoint needs finite x and y"))
        elif abs(w["x"]) > TRAJECTORY_BOUND_M or abs(w["y"]) > TRAJECTORY_BOUND_M:
            issues.append(ValidationIssue(
                field=f,
                message=f"waypoint must be within ±{TRAJECTORY_BOUND_M:.0f} m"))
    return issues


def _validate_participant_dict(
    p: ParticipantEntity, base: str,
) -> list[ValidationIssue]:
    """P09: referential checks for one parsed participant — per-kind speed
    limit, trajectory shape, trigger shape. Same rules as the frontend
    validateSnapshot traffic loop (same field paths)."""
    issues: list[ValidationIssue] = []
    limit = PARTICIPANT_SPEED_LIMITS.get(p.kind, MAX_SPEED_MPS)
    if p.speedMps > limit:
        issues.append(ValidationIssue(
            field=f"{base}.speedMps",
            message=f"{p.kind} speed must be <= {limit} m/s"))
    issues += _validate_trajectory(
        [w.model_dump() for w in p.trajectory], f"{base}.trajectory")
    issues += _validate_trigger(p.trigger, f"{base}.trigger")
    return issues


def validate_participant_configs(data: Any) -> list[ValidationIssue]:
    """P09: validate a run-start participant list (raw dicts).

    Each item must parse as a ParticipantEntity (structural layer) and
    pass the referential checks (per-kind speed, trajectory, trigger).
    Returns field-path issues (empty = valid). Never raises.
    Used by EngineManager.start_run; the frontend mirrors it in
    scene.ts (validateParticipant* + validateSnapshot traffic loop).
    """
    issues: list[ValidationIssue] = []
    if data is None:
        return issues
    if not isinstance(data, list):
        return [ValidationIssue(
            field="participants", message="participants must be an array")]
    for i, item in enumerate(data):
        base = f"participants[{i}]"
        if not isinstance(item, dict):
            issues.append(ValidationIssue(
                field=base, message="participant must be an object"))
            continue
        # P12: unknown keys (e.g. "waypoints" instead of "trajectory")
        # are reported, not silently dropped (A86).
        issues += _unknown_keys(item, _PARTICIPANT_KEYS, base)
        try:
            parsed = ParticipantEntity.model_validate(item)
        except ValidationError as exc:
            for e in exc.errors():
                loc = e.get("loc", ())
                field = _field_path((base,) + tuple(loc)) if loc else base
                issues.append(ValidationIssue(
                    field=field, message=str(e.get("msg", "invalid value"))))
            continue
        issues += _validate_participant_dict(parsed, base)
    return issues


def validate_snapshot(data: Any) -> list[ValidationIssue]:
    """Full validation of a raw snapshot dict.

    Returns field-path issues (empty = valid). Never raises: non-dict
    input, structural errors and referential errors are all reported
    as issues.
    """
    issues: list[ValidationIssue] = []
    if not isinstance(data, dict):
        return [ValidationIssue(field="snapshot", message="snapshot must be an object")]
    # P12: unknown keys are reported first (A86); the structural parse
    # below still runs so callers get all issues at once.
    issues += _validate_snapshot_unknown_keys(data)
    snap: Optional[SceneSnapshot] = None
    try:
        snap = SceneSnapshot.model_validate(data)
    except ValidationError as exc:
        for e in exc.errors():
            loc = e.get("loc", ())
            field = _field_path(loc) if loc else "snapshot"
            issues.append(ValidationIssue(field=field, message=str(e.get("msg", "invalid value"))))
        # Structural errors already reported; referential checks need a
        # parsed snapshot, so stop here.
        return issues
    assert snap is not None
    # --- referential checks on the parsed snapshot ---
    authored = False
    if snap.metadata.source == "scene-editor-document/1" or snap.metadata.authoringDocument is not None:
        # Local published contract snapshot: the service runs independently and
        # never imports the editor source tree or trusts a client supplied hash.
        from modules.platform.modules.scenarios.domain.authoring_document_v1 import read_document, to_snapshot
        try:
            document = read_document(data)
            expected = SceneSnapshot.model_validate(to_snapshot(document, snap.sceneId)).model_dump(mode="json")
            actual = snap.model_dump(mode="json")
            # Platform timestamps/creator may be assigned by the single writer.
            for key in ("createdBy", "createdAt"):
                actual["metadata"][key] = expected["metadata"][key]
            if actual != expected:
                raise ValueError("平台快照与制作文档的完整投影不一致")
            authored = True
        except (ValueError, TypeError, KeyError) as exc:
            issues.append(ValidationIssue(field="metadata.authoringDocument", message=str(exc)))
    if snap.map.mapId not in KNOWN_MAP_IDS and not authored:
        issues.append(ValidationIssue(
            field="map.mapId", message=f"unknown map {snap.map.mapId}"))
    if snap.environment.weather not in WEATHERS:
        issues.append(ValidationIssue(
            field="environment.weather",
            message=f"unknown weather {snap.environment.weather}"))
    if snap.environment.timeOfDay not in TIMES_OF_DAY:
        issues.append(ValidationIssue(
            field="environment.timeOfDay",
            message=f"unknown timeOfDay {snap.environment.timeOfDay}"))
    for i, p in enumerate(snap.traffic):
        if p.kind not in PARTICIPANT_KINDS:
            issues.append(ValidationIssue(
                field=f"traffic[{i}].kind", message=f"unknown kind {p.kind}"))
        if p.behavior not in PARTICIPANT_BEHAVIORS:
            issues.append(ValidationIssue(
                field=f"traffic[{i}].behavior",
                message=f"unknown behavior {p.behavior}"))
        # P09: per-kind speed limit, trajectory shape, trigger shape.
        issues += _validate_participant_dict(p, f"traffic[{i}]")
    for i, s in enumerate(snap.sensors):
        if s.type not in SENSOR_TYPES:
            issues.append(ValidationIssue(
                field=f"sensors[{i}].type", message=f"unknown sensor type {s.type}"))
        # P11: gnss/imu have no field of view (must be null); calibration
        # keys and ranges are per type (CALIBRATION_KEYS/RANGES).
        if s.type in ("gnss", "imu") and s.fovDeg is not None:
            issues.append(ValidationIssue(
                field=f"sensors[{i}].fovDeg",
                message=f"{s.type} has no field of view (must be null)"))
        for key, val in (s.calibration or {}).items():
            base = f"sensors[{i}].calibration.{key}"
            if key not in CALIBRATION_KEYS.get(s.type, set()):
                issues.append(ValidationIssue(
                    field=base,
                    message=f"unknown calibration key {key!r} for {s.type}"))
                continue
            lo, hi = CALIBRATION_RANGES[key]
            if key == "channels":
                if not isinstance(val, int) or isinstance(val, bool) \
                        or not (lo <= val <= hi):
                    issues.append(ValidationIssue(
                        field=base,
                        message=f"channels must be an integer {lo}..{hi}"))
            elif not isinstance(val, (int, float)) or isinstance(val, bool) \
                    or not (lo <= val <= hi):
                issues.append(ValidationIssue(
                    field=base, message=f"{key} must be {lo}..{hi}"))
    # Entity-ID uniqueness across the whole snapshot (one namespace).
    seen: dict[str, str] = {}
    entities: list[tuple[str, str]] = [(snap.egoVehicle.id, "egoVehicle.id")]
    entities += [(p.id, f"traffic[{i}].id") for i, p in enumerate(snap.traffic)]
    entities += [(s.id, f"sensors[{i}].id") for i, s in enumerate(snap.sensors)]
    entities += [(o.id, f"obstacles[{i}].id") for i, o in enumerate(snap.obstacles)]
    entities += [(r.id, f"routes[{i}].id") for i, r in enumerate(snap.routes)]
    entities += [(e.id, f"events[{i}].id") for i, e in enumerate(snap.events)]
    for eid, field in entities:
        if eid in seen:
            issues.append(ValidationIssue(
                field=field, message=f"duplicate entity id {eid!r} (also at {seen[eid]})"))
        else:
            seen[eid] = field
    # P11: 'scene' is a pseudo-entity id for scene-fixed sensor mounts.
    seen[SENSOR_MOUNT_SCENE_ID] = "mount:scene"
    # References must point at existing entities.
    route_ids = {r.id for r in snap.routes}
    if snap.egoVehicle.routeId is not None and snap.egoVehicle.routeId not in route_ids:
        issues.append(ValidationIssue(
            field="egoVehicle.routeId",
            message=f"unknown route {snap.egoVehicle.routeId!r}"))
    for i, p in enumerate(snap.traffic):
        if p.routeId is not None and p.routeId not in route_ids:
            issues.append(ValidationIssue(
                field=f"traffic[{i}].routeId",
                message=f"unknown route {p.routeId!r}"))
    for i, s in enumerate(snap.sensors):
        if s.mountEntityId not in seen:
            issues.append(ValidationIssue(
                field=f"sensors[{i}].mountEntityId",
                message=f"unknown mount entity {s.mountEntityId!r}"))
    # Obstacle sizes must be positive (Pydantic Vec3 has no such rule).
    for i, o in enumerate(snap.obstacles):
        for axis in ("x", "y", "z"):
            if getattr(o.size, axis) <= 0:
                issues.append(ValidationIssue(
                    field=f"obstacles[{i}].size.{axis}",
                    message="obstacle size must be > 0"))
    return issues


def snapshot_to_json(snapshot: SceneSnapshot) -> str:
    """Serialize a snapshot to JSON (round-trip stable)."""
    return snapshot.model_dump_json(by_alias=False)


def snapshot_from_json(raw: str) -> SceneSnapshot:
    """Deserialize a snapshot from JSON; raises ValidationError if invalid."""
    return SceneSnapshot.model_validate_json(raw)


def default_snapshot(
    scene_id: str,
    name: str,
    map_id: str,
    *,
    weather: str = "clear",
    road_friction: float = 0.8,
    time_of_day: str = "day",
    created_by: str = "system",
    created_at: str,
) -> SceneSnapshot:
    """Build a valid minimal snapshot for a named map.

    Used for seed scenarios and for creates without an explicit
    snapshot. Ego is a Tesla Model 3 at the map origin, facing +X;
    the default ego-mounted sensor suite matches the Phase 4/5
    configuration (camera + 32-line LiDAR + radar + GNSS).
    """
    return SceneSnapshot(
        schemaVersion=SCHEMA_VERSION,
        sceneId=scene_id,
        map=MapRef(mapId=map_id, name=map_id),
        coordinateSystem=CoordinateSystem(),
        egoVehicle=VehicleEntity(
            id="ego",
            role="ego",
            model="vehicle.tesla.model3",
            pose=Pose3D(x=0.0, y=0.0, z=0.0, yaw=0.0),
            speedMps=0.0,
            dynamics=DynamicsParams(),
            behavior="cruise",
            routeId=None,
        ),
        traffic=[],
        sensors=[
            SensorEntity(
                id="sensor-camera-ego", type="camera", mountEntityId="ego",
                position=Vec3(x=1.8, y=0.0, z=1.5), rotation=RotationDeg(),
                frequencyHz=20.0, fovDeg=90.0, rangeM=100.0, noiseSigma=0.3,
                supported=True, calibration={},
            ),
            SensorEntity(
                id="sensor-lidar-ego", type="lidar", mountEntityId="ego",
                position=Vec3(x=0.0, y=0.0, z=1.8), rotation=RotationDeg(),
                frequencyHz=10.0, fovDeg=360.0, rangeM=80.0, noiseSigma=0.05,
                supported=True, calibration={"channels": 32},
            ),
            SensorEntity(
                id="sensor-radar-ego", type="radar", mountEntityId="ego",
                position=Vec3(x=2.2, y=0.0, z=0.6), rotation=RotationDeg(),
                frequencyHz=10.0, fovDeg=60.0, rangeM=100.0, noiseSigma=0.1,
                supported=True, calibration={},
            ),
            SensorEntity(
                id="sensor-gnss-ego", type="gnss", mountEntityId="ego",
                position=Vec3(x=0.0, y=0.0, z=1.5), rotation=RotationDeg(),
                frequencyHz=10.0, fovDeg=None, rangeM=None, noiseSigma=0.02,
                supported=True, calibration={},
            ),
        ],
        environment=EnvironmentModel(
            weather=weather, roadFriction=road_friction, timeOfDay=time_of_day,
            rain=0.7 if weather == "rain" else 0.0,
            fog=0.7 if weather == "fog" else 0.0,
        ),
        obstacles=[],
        routes=[],
        events=[],
        metadata=SceneMetadata(
            name=name, tags=[], createdBy=created_by, createdAt=created_at,
            source="seed" if created_by == "system" else "workstation",
        ),
    )


# P12: /engine/environment body validation (A86). Lives here (not in
# main.py) so unit tests can import it without importing app.main —
# importing app.main persists the seed scenarios to the data dir.
# Returns (issues, updates); issues is empty when the body is fully
# valid. Unknown keys (e.g. "roadFriction" — the snapshot field — in
# a body whose field is "friction") are reported, not dropped.
_ENVIRONMENT_UPDATE_KEYS = {
    "weather", "friction", "timeOfDay", "rain", "fog", "snow",
    "roadState", "clockTime", "lighting",
}


def validate_environment_update(body: dict) -> tuple[list[dict[str, str]], dict[str, object]]:
    issues: list[dict[str, str]] = []
    updates: dict[str, object] = {}
    issues += [
        {"field": i.field, "message": i.message}
        for i in _unknown_keys(body, _ENVIRONMENT_UPDATE_KEYS, "")
    ]
    weather = body.get("weather")
    if weather is not None:
        if weather not in WEATHERS:
            issues.append({"field": "weather", "message": f"unknown weather {weather}"})
        else:
            updates["weather"] = weather
    friction = body.get("friction")
    if friction is not None:
        if not isinstance(friction, (int, float)) or isinstance(friction, bool) \
                or not (0.1 <= friction <= 0.9):
            issues.append({"field": "friction", "message": "friction must be 0.1-0.9"})
        else:
            updates["friction"] = friction
    time_of_day = body.get("timeOfDay")
    if time_of_day is not None:
        if time_of_day not in TIMES_OF_DAY:
            issues.append({"field": "timeOfDay", "message": f"unknown timeOfDay {time_of_day}"})
        else:
            updates["timeOfDay"] = time_of_day
    for key in ("rain", "fog", "snow"):
        value = body.get(key)
        if value is not None:
            if not isinstance(value, (int, float)) or isinstance(value, bool) \
                    or not (0.0 <= value <= 1.0):
                issues.append({"field": key, "message": f"{key} must be 0.0-1.0"})
            else:
                updates[key] = value
    road_state = body.get("roadState")
    if road_state is not None:
        if road_state not in ROAD_STATES:
            issues.append({"field": "roadState", "message": f"unknown roadState {road_state}"})
        else:
            updates["roadState"] = road_state
    clock_time = body.get("clockTime")
    if clock_time is not None:
        if not isinstance(clock_time, str) or not CLOCK_TIME_RE.match(clock_time):
            issues.append({"field": "clockTime", "message": "clockTime must be HH:MM"})
        else:
            updates["clockTime"] = clock_time
    lighting = body.get("lighting")
    if lighting is not None:
        if lighting not in LIGHTINGS:
            issues.append({"field": "lighting", "message": f"unknown lighting {lighting}"})
        else:
            updates["lighting"] = lighting
    return issues, updates
