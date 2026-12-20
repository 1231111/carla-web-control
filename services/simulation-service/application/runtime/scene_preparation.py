"""Deterministic bind-existing scene preparation; never touches CARLA.

Inputs are the immutable platform snapshot and an independently source-bound
native preparation profile. A collector must age its clock before every call;
this pure compiler neither reads wall time nor renews cached observations.
Matched means a requested constraint was checked, never that a scene was spawned.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re
import uuid

KNOWN_MAPS = {"Town01", "Town03", "Town05"}
MODEL_ALIASES = {"tesla-model3": "vehicle.tesla.model3"}
SENSOR_KINDS = {"camera", "lidar", "radar", "gnss", "imu"}
MAX_SAFE_INTEGER = 2**53 - 1
MAX_CLOCK_AGE_MS = 1500.
NUMERIC_EPSILON = 1e-6
MISSING = object()


def _number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _id(value, nullable=False):
    return value is None and nullable or type(value) is int and 0 <= value <= MAX_SAFE_INTEGER


def _world(value):
    return isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", value) is not None and int(value) < 2**64


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value.lower()
    except (ValueError, AttributeError):
        return False


def _json_value(value):
    """Keep rejection evidence serializable even for malformed input."""
    if value is MISSING:
        return None
    if value is None or type(value) in (str, bool, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return repr(value)


def _hash(value):
    try:
        body = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(body) > 2 * 1024 * 1024:
            return None
        return hashlib.sha256(body).hexdigest()
    except (TypeError, ValueError, OverflowError, RecursionError):
        return None


def _native_number(value):
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return MISSING
    return value if _number(value) else MISSING


def compile_existing_scene(snapshot, profile, expected_source=None):
    """Compile checks only; no defaults, world operations, imports or clock IO.

    Profile poses/mounts are CARLA coordinates in metres/degrees. ENU x/y/yaw
    map to CARLA x/-y/-yaw per A47. Nonzero roll/pitch are unsupported until a
    complete platform rotation convention is adopted. Native numeric equality
    uses 1e-6 solely for float representation, not a placement tolerance.
    """
    if isinstance(snapshot, dict) and snapshot.get("schemaVersion") == "carla-native-bind-existing/1.0":
        from .native_scene import compile_native_scene
        return compile_native_scene(snapshot, profile, expected_source)
    checks = []

    def add(field, status, requested=MISSING, observed=MISSING, reason=""):
        checks.append({"field": field, "status": status, "requested": _json_value(requested),
            "observed": _json_value(observed), "reason": reason})

    def unknown(value, allowed, field):
        if isinstance(value, dict):
            for key in value:
                if key not in allowed:
                    add(f"{field}.{key}" if field else str(key), "unsupported", value[key], reason="Unknown snapshot field is not silently discarded")

    def required_object(value, field):
        if not isinstance(value, dict):
            add(field, "missing" if value is MISSING else "unsupported", value, reason="An explicit object is required")
            return {}
        return value

    def compare(field, requested, observed, *, native=False, angle=False):
        if requested is MISSING:
            add(field, "missing", requested, observed, "Requested value is absent; no scene default is synthesized")
        elif observed is MISSING or observed is None and requested is not None:
            add(field, "missing", requested, observed, "Actual source-bound measurement is unavailable")
        elif native:
            actual = _native_number(observed)
            if not _number(requested):
                add(field, "unsupported", requested, observed, "Requested measurement must be a finite number, not bool or string")
            elif actual is MISSING:
                add(field, "missing", requested, observed, "Actual numeric attribute is unavailable")
            else:
                difference = abs((requested - actual + 180) % 360 - 180) if angle else abs(requested - actual)
                add(field, "matched" if difference <= NUMERIC_EPSILON else "mismatch", requested, actual,
                    "Compared to measured native value; no mutation or tolerance-based relocation")
        else:
            add(field, "matched" if type(requested) is type(observed) and requested == observed else "mismatch", requested, observed,
                "Explicit constraint compared to native profile")

    snapshot_hash, profile_hash = _hash(snapshot), _hash(profile)
    if snapshot_hash is None:
        add("snapshot", "unsupported", reason="Snapshot must be bounded finite JSON")
    if profile_hash is None:
        add("profile", "unsupported", reason="Preparation profile must be bounded finite JSON")
    if snapshot_hash is None or profile_hash is None or not isinstance(snapshot, dict) or not isinstance(profile, dict):
        if not isinstance(snapshot, dict):
            add("snapshot", "unsupported", reason="Snapshot must be a JSON object")
        if not isinstance(profile, dict):
            add("profile", "unsupported", reason="Preparation profile must be a JSON object")
        return {"mode": "bind-existing", "preparationReady": False, "checks": checks, "source": None,
            "snapshotHash": snapshot_hash, "profileHash": profile_hash, "operations": []}
    snap = required_object(snapshot, "snapshot")
    actual = required_object(profile, "profile")
    unknown(snap, {"schemaVersion", "sceneId", "map", "coordinateSystem", "egoVehicle", "traffic", "sensors", "environment", "obstacles", "routes", "events", "metadata"}, "")
    compare("schemaVersion", snap.get("schemaVersion", MISSING), "1.0")
    for field in ("sceneId",):
        value = snap.get(field, MISSING)
        add(field, "matched" if isinstance(value, str) and value.strip() else "missing", value, reason="Platform scene identity retained; no Actor is created")

    source = actual.get("source")
    source_valid = isinstance(source, dict) and set(source) == {"worldId", "egoId", "cameraId"} and _world(source.get("worldId")) and _id(source.get("egoId")) and _id(source.get("cameraId"), True)
    add("profile.source", "matched" if source_valid and _uuid(actual.get("gatewayId")) else "missing", observed={"gatewayId": actual.get("gatewayId"), "source": source},
        reason="UUID gateway and exact uint64-string world/Actor identity required")
    safe_source = deepcopy(source) if source_valid else None
    if expected_source is not None:
        expected = expected_source.get("source", expected_source) if isinstance(expected_source, dict) else None
        expected_valid = isinstance(expected, dict) and set(expected) == {"worldId", "egoId", "cameraId"} and _world(expected.get("worldId")) and _id(expected.get("egoId")) and _id(expected.get("cameraId"), True)
        add("profile.expectedSource", "matched" if expected_valid and source_valid and expected == source else "mismatch", expected, source,
            "Preparation must refer to the exact admitted world and Actors")
        if isinstance(expected_source, dict) and "gatewayId" in expected_source:
            compare("profile.expectedGatewayId", expected_source["gatewayId"], actual.get("gatewayId", MISSING))
        if isinstance(expected_source, dict) and "sensors" in expected_source:
            rows = actual.get("sensors", [])
            keys = ("kind", "sensorId", "parentId", "generation")
            observed = [{key: row.get(key) for key in keys} for row in rows if isinstance(row, dict)] if isinstance(rows, list) else MISSING
            expected_rows = expected_source["sensors"]
            expected_rows_valid = isinstance(expected_rows, list) and len(expected_rows) <= 32 and all(isinstance(row, dict) and all(key in row for key in keys)
                and isinstance(row.get("kind"), str) and all(_id(row.get(key), True) for key in keys[1:]) for row in expected_rows)
            if isinstance(observed, list) and expected_rows_valid:
                observed = sorted(observed, key=lambda row: str(row.get("kind")))
                expected_rows = sorted(({key: row.get(key) for key in keys} for row in expected_rows), key=lambda row: str(row.get("kind")))
                compare("profile.expectedSensors", expected_rows, observed)
            else:
                add("profile.expectedSensors", "unsupported", expected_rows, observed, "Expected sensor binding must contain complete bounded identities")
    observed_at = actual.get("observedAt", MISSING)
    add("profile.observedAt", "matched" if _number(observed_at) and observed_at >= 0 else "missing", observed=observed_at,
        reason="Collector timestamp retained verbatim; compiler never renews an old observation")
    clock = required_object(actual.get("clock", MISSING), "profile.clock")
    for field in ("frame", "simulationTime", "ageMs"):
        value = clock.get(field, MISSING)
        valid = _id(value) if field == "frame" else _number(value) and value >= 0
        status = "matched" if valid else "missing"
        if field == "ageMs" and valid and value > MAX_CLOCK_AGE_MS:
            status = "mismatch"
        add(f"profile.clock.{field}", status, observed=value,
            reason="Measured clock required; collector-computed age must not exceed 1500 ms")

    map_ref = required_object(snap.get("map", MISSING), "map")
    unknown(map_ref, {"mapId", "name"}, "map")
    map_id = map_ref.get("mapId", MISSING)
    if not isinstance(map_id, str) or map_id not in KNOWN_MAPS:
        add("map.mapId", "unsupported", map_id, actual.get("mapId", MISSING), "Map is not in the accepted SceneSnapshot map catalog; never substitute or load another map")
    else:
        actual_map = actual.get("mapId", MISSING)
        normalized_map = actual_map.rsplit("/", 1)[-1] if isinstance(actual_map, str) else actual_map
        compare("map.mapId", map_id, normalized_map)
    if "name" in map_ref:
        add("map.name", "matched", map_ref["name"], reason="Display label retained, not used as a map identity")

    coords = required_object(snap.get("coordinateSystem", MISSING), "coordinateSystem")
    unknown(coords, {"type", "origin", "unit", "yawConvention"}, "coordinateSystem")
    for field, expected in (("type", "ENU"), ("unit", "m"), ("yawConvention", "ccw-from-east")):
        compare(f"coordinateSystem.{field}", coords.get(field, MISSING), expected)
    origin = required_object(coords.get("origin", MISSING), "coordinateSystem.origin")
    unknown(origin, {"x", "y", "z"}, "coordinateSystem.origin")
    for axis in ("x", "y", "z"):
        value = origin.get(axis, MISSING)
        add(f"coordinateSystem.origin.{axis}", "matched" if _number(value) and value == 0 else "unsupported", value, 0,
            "Only zero-origin ENU to CARLA reflection is implemented")

    ego = required_object(snap.get("egoVehicle", MISSING), "egoVehicle")
    observed_ego = required_object(actual.get("ego", MISSING), "profile.ego")
    unknown(ego, {"id", "role", "model", "pose", "speedMps", "dynamics", "behavior", "routeId", "color", "name"}, "egoVehicle")
    ego_entity_id = ego.get("id", MISSING)
    add("egoVehicle.id", "matched" if isinstance(ego_entity_id, str) and ego_entity_id.strip() else "missing", ego_entity_id, observed_ego.get("actorId", MISSING),
        "Logical entity is explicitly associated with profile.source.egoId; no role-based Actor discovery")
    compare("egoVehicle.actorId", source.get("egoId") if source_valid else MISSING, observed_ego.get("actorId", MISSING))
    if "entityId" in observed_ego:
        compare("egoVehicle.entityId", ego_entity_id, observed_ego["entityId"])
    compare("egoVehicle.role", ego.get("role", MISSING), "ego")
    model = ego.get("model", MISSING)
    native_model = MODEL_ALIASES.get(model, model) if isinstance(model, str) else model
    if not isinstance(native_model, str) or re.fullmatch(r"vehicle\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+", native_model) is None:
        add("egoVehicle.model", "unsupported", model, observed_ego.get("typeId", MISSING), "Exact CARLA vehicle blueprint or an explicitly known alias is required")
    else:
        compare("egoVehicle.model", native_model, observed_ego.get("typeId", MISSING))
    pose = required_object(ego.get("pose", MISSING), "egoVehicle.pose")
    actual_pose = required_object(observed_ego.get("pose", MISSING), "profile.ego.pose")
    unknown(pose, {"x", "y", "z", "yaw"}, "egoVehicle.pose")
    for axis in ("x", "y", "z", "yaw"):
        requested = pose.get(axis, MISSING)
        if _number(requested) and axis in {"y", "yaw"}:
            requested = -requested
        compare(f"egoVehicle.pose.{axis}", requested, actual_pose.get(axis, MISSING), native=True, angle=axis == "yaw")
    compare("egoVehicle.speedMps", ego.get("speedMps", MISSING), observed_ego.get("speedMps", MISSING), native=True)
    if "color" in ego and ego["color"] is not None:
        compare("egoVehicle.color", ego["color"], observed_ego.get("color", MISSING))
    for field in ("behavior", "routeId"):
        if field in ego:
            value = ego[field]
            add(f"egoVehicle.{field}", "matched" if value is None or field == "behavior" and isinstance(value, str) and value in {"idle", "parked", "stop"} and ego.get("speedMps") == 0 else "unsupported", value,
                reason="Preparation does not configure TrafficManager, a route, or an algorithm behavior")
    if "name" in ego:
        add("egoVehicle.name", "matched", ego["name"], reason="Display label retained, not an engine operation")
    dynamics = required_object(ego.get("dynamics", {}), "egoVehicle.dynamics")
    native_physics = observed_ego.get("physics") if isinstance(observed_ego.get("physics"), dict) else {}
    physical_fields = {"massKg", "wheelbaseM", "lfM", "lrM", "cgHeightM"}
    dynamic_fields = physical_fields | {"corneringStiffnessNPerRad", "maxDecelMps2", "corneringStiffnessFrontNPerRad", "corneringStiffnessRearNPerRad", "maxEngineForceN", "maxBrakeForceN", "topSpeedMps", "dynamicsModel"}
    unknown(dynamics, dynamic_fields, "egoVehicle.dynamics")
    for field, value in dynamics.items():
        if field not in dynamic_fields:
            continue
        if value is None:
            add(f"egoVehicle.dynamics.{field}", "matched", value, reason="Optional constraint is explicitly absent")
        elif field in physical_fields:
            compare(f"egoVehicle.dynamics.{field}", value, native_physics.get(field, MISSING), native=True)
        else:
            add(f"egoVehicle.dynamics.{field}", "unsupported", value,
                reason="Platform kinematic/3-DOF or force-limit semantics are not a validated CARLA native physics model")

    for field in ("traffic", "obstacles", "routes", "events"):
        value = snap.get(field, MISSING)
        add(field, "matched" if isinstance(value, list) and not value else "missing" if value is MISSING else "unsupported", value,
            reason="First bind-existing compiler supports empty collections only; no actor/default traffic/script is substituted")

    requested_sensors = snap.get("sensors", MISSING)
    actual_sensors = actual.get("sensors", MISSING)
    if not isinstance(requested_sensors, list) or len(requested_sensors) > 32:
        add("sensors", "missing" if requested_sensors is MISSING else "unsupported", requested_sensors, reason="Explicit bounded sensor collection is required")
        requested_sensors = []
    if not isinstance(actual_sensors, list) or len(actual_sensors) > 32:
        add("profile.sensors", "missing", observed=actual_sensors, reason="Source-bound native sensor profiles are required")
        actual_sensors = []
    sensor_by_kind = {}
    for row in actual_sensors:
        if not isinstance(row, dict) or not isinstance(row.get("kind"), str) or row["kind"] in sensor_by_kind:
            add("profile.sensors", "unsupported", observed=row, reason="Native sensor kinds must be unique")
            continue
        sensor_by_kind[row["kind"]] = row
    kinds = [row.get("type") for row in requested_sensors if isinstance(row, dict)]
    if len(set(str(kind) for kind in kinds)) != len(kinds):
        add("sensors", "unsupported", kinds, reason="Multiple sensors of one kind need an explicit logical-to-Actor map")
    compare("sensors.kinds", sorted(str(kind) for kind in kinds), sorted(sensor_by_kind))
    for index, sensor in enumerate(requested_sensors):
        path = f"sensors[{index}]"
        sensor = required_object(sensor, path)
        unknown(sensor, {"id", "type", "mountEntityId", "position", "rotation", "frequencyHz", "fovDeg", "rangeM", "noiseSigma", "supported", "calibration", "name"}, path)
        kind = sensor.get("type")
        if not isinstance(kind, str) or kind not in SENSOR_KINDS:
            add(path + ".type", "unsupported", kind, reason="Only native camera/LiDAR/radar/GNSS/IMU are supported; ray proximity is not acoustic ultrasound")
            continue
        native = sensor_by_kind.get(kind, {})
        add(path + ".id", "matched" if isinstance(sensor.get("id"), str) and sensor["id"].strip() else "missing", sensor.get("id", MISSING), native.get("sensorId", MISSING), "Logical sensor maps explicitly by unique kind and verified Actor identity")
        compare(path + ".mountEntityId", sensor.get("mountEntityId", MISSING), ego_entity_id)
        compare(path + ".supported", sensor.get("supported", MISSING), True)
        identity_valid = bool(native and _id(native.get("sensorId")) and source_valid and native.get("parentId") == source["egoId"] and _id(native.get("generation"))
            and (kind != "camera" or native.get("sensorId") == source["cameraId"]))
        add(path + ".source", "matched" if identity_valid else "missing", observed={key: native.get(key) for key in ("sensorId", "parentId", "generation")}, reason="Actual sensor ID/parent/generation must belong to the prepared world/ego")
        mount = native.get("mount") if isinstance(native.get("mount"), dict) else {}
        position = required_object(sensor.get("position", MISSING), path + ".position")
        rotation = required_object(sensor.get("rotation", MISSING), path + ".rotation")
        unknown(position, {"x", "y", "z"}, path + ".position")
        unknown(rotation, {"roll", "pitch", "yaw"}, path + ".rotation")
        for field, value in position.items():
            if field in {"x", "y", "z"}:
                target = -value if _number(value) and field == "y" else value
                native_position = mount.get("position") if isinstance(mount.get("position"), dict) else {}
                compare(path + ".position." + field, target, native_position.get(field, MISSING), native=True)
        for field in ("x", "y", "z"):
            if field not in position:
                add(path + ".position." + field, "missing", reason="Explicit rigid mount position is required")
        for field in ("roll", "pitch", "yaw"):
            value = rotation.get(field, MISSING)
            if field != "yaw" and value != 0:
                add(path + ".rotation." + field, "unsupported", value, reason="Nonzero platform roll/pitch rotation convention is not implemented")
            else:
                target = -value if _number(value) and field == "yaw" else value
                native_rotation = mount.get("rotation") if isinstance(mount.get("rotation"), dict) else {}
                compare(path + ".rotation." + field, target, native_rotation.get(field, MISSING), native=True, angle=True)
        attrs = native.get("attributes") if isinstance(native.get("attributes"), dict) else {}
        tick = _native_number(attrs.get("sensor_tick", MISSING))
        frequency = 1 / tick if tick is not MISSING and tick > 0 else MISSING
        compare(path + ".frequencyHz", sensor.get("frequencyHz", MISSING), frequency, native=True)
        fov = sensor.get("fovDeg", MISSING)
        if fov is None and kind in {"gnss", "imu"}:
            add(path + ".fovDeg", "matched", fov, reason="GNSS/IMU have no optical field of view")
        elif kind in {"camera", "lidar", "radar"}:
            compare(path + ".fovDeg", fov, attrs.get({"camera": "fov", "lidar": "horizontal_fov", "radar": "horizontal_fov"}[kind], MISSING), native=True)
        else:
            add(path + ".fovDeg", "unsupported", fov, reason="No native field-of-view mapping")
        sensor_range = sensor.get("rangeM", MISSING)
        if kind in {"lidar", "radar"}:
            compare(path + ".rangeM", sensor_range, attrs.get("range", MISSING), native=True)
        elif sensor_range is None:
            add(path + ".rangeM", "matched", sensor_range, reason="No ranging constraint requested")
        else:
            add(path + ".rangeM", "unsupported", sensor_range, reason="RGB/GNSS/IMU do not expose a validated native detection-range constraint")
        noise = sensor.get("noiseSigma", MISSING)
        if kind == "lidar":
            compare(path + ".noiseSigma", noise, attrs.get("noise_stddev", MISSING), native=True)
        else:
            add(path + ".noiseSigma", "unsupported" if noise is not None else "matched", noise,
                reason="Generic scalar noise units do not map to native RGB/GNSS/IMU/radar vector noise; no zero/default is assumed")
        calibration = required_object(sensor.get("calibration", MISSING), path + ".calibration")
        for field, value in calibration.items():
            if field == "channels" and kind == "lidar":
                compare(path + ".calibration.channels", value, attrs.get("channels", MISSING), native=True)
            elif field == "timeOffsetMs" and _number(value) and value == 0:
                add(path + ".calibration.timeOffsetMs", "matched", value, 0, "No timestamp shift requested; source measurement times remain unchanged")
            else:
                add(path + ".calibration." + field, "unsupported", value, reason="No validated native calibration/extrinsic remapping exists for this field")
        if "name" in sensor:
            add(path + ".name", "matched", sensor["name"], reason="Display label retained")

    environment = required_object(snap.get("environment", MISSING), "environment")
    native_environment = actual.get("environment") if isinstance(actual.get("environment"), dict) else {}
    env_fields = {"weather", "roadFriction", "timeOfDay", "rain", "fog", "lighting", "snow", "roadState", "clockTime"}
    unknown(environment, env_fields, "environment")
    for field in {"weather", "roadFriction", "timeOfDay", "rain", "fog", "snow", "roadState"} - set(environment):
        add("environment." + field, "missing", reason="Explicit scene environmental constraint is required; no preset default is applied")
    for field, value in environment.items():
        if field not in env_fields:
            continue
        if value is None:
            add("environment." + field, "matched", value, reason="Optional environmental constraint is absent")
        elif field == "snow" and value != 0 or field == "weather" and isinstance(value, str) and value in {"snow", "dust"} or field == "roadState" and isinstance(value, str) and value in {"snow-covered", "icy", "standing-water"}:
            add("environment." + field, "unsupported", value, reason="Requested snow/dust/physical road condition has no validated native mapping")
        elif field in {"rain", "fog"}:
            native_key = "precipitation" if field == "rain" else "fog_density"
            native_value = _native_number(native_environment.get(native_key, MISSING))
            compare("environment." + field, value, native_value / 100 if native_value is not MISSING else MISSING, native=True)
        elif field == "snow" and _number(value) and value == 0:
            compare("environment.snow", value, native_environment.get("snow", MISSING), native=True)
        elif field == "roadFriction":
            compare("environment.roadFriction", value, native_environment.get("roadFriction", MISSING), native=True)
        else:
            compare("environment." + field, value, native_environment.get(field, MISSING))
    metadata = required_object(snap.get("metadata", MISSING), "metadata")
    unknown(metadata, {"name", "description", "tags", "createdBy", "createdAt", "source"}, "metadata")
    for field, value in metadata.items():
        add("metadata." + field, "matched", value, reason="Descriptive metadata retained in snapshot hash; it does not configure the world")
    entity_ids = [ego.get("id")] + [row.get("id") for row in requested_sensors if isinstance(row, dict)]
    if len(set(str(value) for value in entity_ids)) != len(entity_ids):
        add("entities.id", "unsupported", entity_ids, reason="Logical entity IDs must be unique; no duplicate binding is admitted")

    return {"mode": "bind-existing", "preparationReady": bool(checks) and all(item["status"] == "matched" for item in checks),
        "checks": checks, "source": safe_source, "snapshotHash": snapshot_hash, "profileHash": profile_hash, "operations": []}
