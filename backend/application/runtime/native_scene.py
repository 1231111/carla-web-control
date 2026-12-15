"""Strict native, existing-source scene snapshots without guessed semantics.

The schema describes preservation of an identified CARLA source and its measured
configuration. Captured pose/speed are evidence, never requested spawn positions.
No engine API, wall clock, imports of CARLA, or mutations belong in this module.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re
import uuid


NATIVE_SCHEMA = "carla-native-bind-existing/1.0"
SENSOR_KINDS = {"camera", "lidar", "radar", "gnss", "imu"}
SENSOR_TYPES = {"camera": "sensor.camera.rgb", "lidar": "sensor.lidar.ray_cast",
    "radar": "sensor.other.radar", "gnss": "sensor.other.gnss", "imu": "sensor.other.imu"}
WEATHER_REQUIRED = {"precipitation", "fog_density", "sun_altitude_angle", "sun_azimuth_angle",
                    "wetness", "cloudiness", "wind_intensity"}
WEATHER_FIELDS = WEATHER_REQUIRED | {"precipitation_deposits", "fog_distance", "fog_falloff",
    "scattering_intensity", "mie_scattering_scale", "rayleigh_scattering_scale", "dust_storm"}
IDENTITY_FIELDS = {"kind", "sensorId", "parentId", "generation"}
MAX_SAFE = 2**53 - 1
MAX_AGE_MS = 1500.


class NativeSceneError(ValueError):
    def __init__(self, checks):
        super().__init__("Native source capture is incomplete or invalid")
        self.checks = checks


def _number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and abs(value) <= MAX_SAFE
    except OverflowError:
        return False


def _id(value, nullable=False):
    return nullable and value is None or type(value) is int and 0 <= value <= MAX_SAFE


def _text(value, limit=256):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _hash(value):
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest() if len(raw) <= 2 * 1024 * 1024 else None
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None


def _safe(value):
    if value is None or type(value) in (str, int, bool):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return {str(key): _safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value]
    return repr(value)


def _identities(rows):
    return sorted(({key: row.get(key) for key in IDENTITY_FIELDS} for row in rows), key=lambda row: row["kind"])


def validate_native_snapshot(snapshot):
    """Return field issues without normalizing, defaulting or discarding keys."""
    issues = []
    def issue(field, message):
        issues.append({"field": field, "message": message})
    def obj(value, keys, path):
        if not isinstance(value, dict):
            issue(path, "an explicit object is required")
            return {}
        for key in set(value) - keys:
            issue(f"{path}.{key}" if path else str(key), "unknown field")
        for key in keys - set(value):
            issue(f"{path}.{key}" if path else key, "explicit value is required")
        return value
    def exact(value, expected, path):
        if type(value) is not type(expected) or value != expected:
            issue(path, f"must be {expected!r}")
    def positive(value, path, *, zero=False):
        if not _number(value) or (value < 0 if zero else value <= 0):
            issue(path, "must be a finite nonnegative number" if zero else "must be a finite positive number")
    def sensor_identity(value, path, *, nullable):
        value = obj(value, IDENTITY_FIELDS, path)
        if not _text(value.get("kind"), 64):
            issue(path + ".kind", "bounded sensor kind is required")
        for key in IDENTITY_FIELDS - {"kind"}:
            if not _id(value.get(key), nullable):
                issue(path + "." + key, "safe integer identity is required")
        return value

    if _hash(snapshot) is None:
        issue("snapshot", "bounded finite JSON is required")
    snap = obj(snapshot, {"schemaVersion", "mode", "sceneId", "map", "identity", "ego", "nativeSensors",
                         "auxiliarySources", "nativeWeather", "captureEvidence", "metadata"}, "")
    exact(snap.get("schemaVersion"), NATIVE_SCHEMA, "schemaVersion")
    exact(snap.get("mode"), "bind-existing", "mode")
    if not _uuid(snap.get("sceneId")):
        issue("sceneId", "canonical scene UUID is required")
    map_fields = {"nativeName"}
    if isinstance(snap.get("map"), dict) and "opendriveSha256" in snap["map"]:
        map_fields.add("opendriveSha256")
        digest = snap["map"]["opendriveSha256"]
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            issue("map.opendriveSha256", "lowercase SHA256 of the native OpenDRIVE bytes is required")
    map_ref = obj(snap.get("map"), map_fields, "map")
    if not _text(map_ref.get("nativeName"), 512):
        issue("map.nativeName", "exact native map name is required")
    identity = obj(snap.get("identity"), {"gatewayId", "source", "sensors"}, "identity")
    if not _uuid(identity.get("gatewayId")):
        issue("identity.gatewayId", "canonical gateway UUID is required")
    source = obj(identity.get("source"), {"worldId", "egoId", "cameraId"}, "identity.source")
    world = source.get("worldId")
    if not isinstance(world, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", world) or int(world) >= 2**64:
        issue("identity.source.worldId", "canonical uint64 decimal string is required")
    if not _id(source.get("egoId")):
        issue("identity.source.egoId", "safe Actor integer is required")
    if not _id(source.get("cameraId"), True):
        issue("identity.source.cameraId", "safe Actor integer or null is required")
    identity_rows = identity.get("sensors")
    if not isinstance(identity_rows, list) or len(identity_rows) > 32:
        issue("identity.sensors", "bounded sensor list is required")
        identity_rows = []
    for index, row in enumerate(identity_rows):
        sensor_identity(row, f"identity.sensors[{index}]", nullable=True)
    ego = obj(snap.get("ego"), {"actorId", "typeId", "initialStatePolicy", "physics"}, "ego")
    if not _id(ego.get("actorId")) or ego.get("actorId") != source.get("egoId"):
        issue("ego.actorId", "must equal the bound source egoId")
    if not _text(ego.get("typeId")) or not ego["typeId"].startswith("vehicle."):
        issue("ego.typeId", "exact native vehicle type is required")
    exact(ego.get("initialStatePolicy"), "preserve-existing", "ego.initialStatePolicy")
    physics = obj(ego.get("physics"), {"nativeModel", "massKg"}, "ego.physics")
    exact(physics.get("nativeModel"), "carla-native", "ego.physics.nativeModel")
    positive(physics.get("massKg"), "ego.physics.massKg")
    native_rows, auxiliary_rows = snap.get("nativeSensors"), snap.get("auxiliarySources")
    for field, rows in (("nativeSensors", native_rows), ("auxiliarySources", auxiliary_rows)):
        if not isinstance(rows, list) or len(rows) > 32:
            issue(field, "bounded explicit sensor list is required")
    native_rows = native_rows if isinstance(native_rows, list) else []
    auxiliary_rows = auxiliary_rows if isinstance(auxiliary_rows, list) else []
    for index, row in enumerate(native_rows):
        path = f"nativeSensors[{index}]"
        row = obj(row, IDENTITY_FIELDS | {"typeId", "attributes", "attributesHash", "mountPolicy"}, path)
        sensor_identity({key: row.get(key) for key in IDENTITY_FIELDS}, path, nullable=False)
        if row.get("kind") not in SENSOR_KINDS:
            issue(path + ".kind", "only implemented native sensor kinds are supported")
        if row.get("parentId") != source.get("egoId") or row.get("kind") == "camera" and row.get("sensorId") != source.get("cameraId"):
            issue(path, "native sensor must have the bound ego/camera identity")
        if not _text(row.get("typeId")) or row["typeId"] != SENSOR_TYPES.get(row.get("kind")):
            issue(path + ".typeId", "exact native sensor type is required")
        attrs = row.get("attributes")
        if (not isinstance(attrs, dict) or len(attrs) > 128 or any(not _text(key, 128) or not isinstance(value, str)
                or len(value) > 1024 for key, value in attrs.items())):
            issue(path + ".attributes", "complete bounded native string attributes are required")
        if not isinstance(row.get("attributesHash"), str) or row["attributesHash"] != _hash(attrs):
            issue(path + ".attributesHash", "must hash the exact complete attributes")
        exact(row.get("mountPolicy"), "preserve-existing", path + ".mountPolicy")
    for index, row in enumerate(auxiliary_rows):
        path = f"auxiliarySources[{index}]"
        row = obj(row, IDENTITY_FIELDS | {"model", "policy"}, path)
        sensor_identity({key: row.get(key) for key in IDENTITY_FIELDS}, path, nullable=True)
        exact(row.get("kind"), "ultrasonic", path + ".kind")
        exact(row.get("sensorId"), None, path + ".sensorId")
        exact(row.get("model"), "ray-proximity", path + ".model")
        exact(row.get("policy"), "observe-only", path + ".policy")
        if row.get("parentId") not in (None, source.get("egoId")):
            issue(path + ".parentId", "auxiliary parent must be null or the bound ego")
    all_rows = native_rows + auxiliary_rows
    if source.get("cameraId") is not None and not any(isinstance(row, dict) and row.get("kind") == "camera"
            and row.get("sensorId") == source["cameraId"] for row in native_rows):
        issue("identity.source.cameraId", "the bound camera must have an explicit native sensor row")
    if all(isinstance(row, dict) and _text(row.get("kind"), 64) for row in all_rows + identity_rows):
        kinds = [row["kind"] for row in all_rows]
        if len(set(kinds)) != len(kinds) or len(set(row["kind"] for row in identity_rows)) != len(identity_rows):
            issue("identity.sensors", "sensor kinds must be unique")
        if _identities(identity_rows) != _identities(all_rows):
            issue("identity.sensors", "every session sensor must be explicitly native or auxiliary")
    else:
        issue("identity.sensors", "malformed sensor identities")
    weather = snap.get("nativeWeather")
    if (not isinstance(weather, dict) or not WEATHER_REQUIRED.issubset(weather) or set(weather) - WEATHER_FIELDS
            or any(not _number(value) for value in weather.values())):
        issue("nativeWeather", "explicit finite native weather fields and all seven required fields are needed")
    evidence = obj(snap.get("captureEvidence"), {"observedAt", "clock", "egoPose", "speedMps"}, "captureEvidence")
    positive(evidence.get("observedAt"), "captureEvidence.observedAt", zero=True)
    clock = obj(evidence.get("clock"), {"frame", "simulationTime", "ageMs"}, "captureEvidence.clock")
    if not _id(clock.get("frame")):
        issue("captureEvidence.clock.frame", "actual safe frame integer is required")
    for key in ("simulationTime", "ageMs"):
        positive(clock.get(key), "captureEvidence.clock." + key, zero=True)
    if _number(clock.get("ageMs")) and clock["ageMs"] > MAX_AGE_MS:
        issue("captureEvidence.clock.ageMs", "capture must have a measured age at most 1500 ms")
    pose = obj(evidence.get("egoPose"), {"x", "y", "z", "yaw"}, "captureEvidence.egoPose")
    for key, value in pose.items():
        if not _number(value):
            issue("captureEvidence.egoPose." + key, "finite observed pose is required")
    positive(evidence.get("speedMps"), "captureEvidence.speedMps", zero=True)
    metadata = obj(snap.get("metadata"), {"name", "source"}, "metadata")
    if not _text(metadata.get("name")):
        issue("metadata.name", "bounded scene name is required")
    exact(metadata.get("source"), "native-current-world", "metadata.source")
    return issues


def compile_native_scene(snapshot, profile, expected_source=None):
    """Compare preserved native identities/configuration; never move the ego."""
    checks = []
    def add(field, status, requested=None, observed=None, reason=""):
        checks.append({"field": field, "status": status, "requested": _safe(requested),
                       "observed": _safe(observed), "reason": reason})
    def compare(field, requested, observed, *, numeric=False):
        match = (_number(requested) and _number(observed) and abs(requested - observed) <= 1e-6) if numeric else type(requested) is type(observed) and requested == observed
        add(field, "matched" if match else "missing" if observed is None else "mismatch", requested, observed,
            "Native measured constraint; no settings or source substitution")
    snapshot_hash, profile_hash = _hash(snapshot), _hash(profile)
    issues = validate_native_snapshot(snapshot)
    for issue in issues:
        add(issue["field"], "unsupported", reason=issue["message"])
    result = {"mode": "bind-existing", "preparationReady": False, "checks": checks, "source": None,
              "snapshotHash": snapshot_hash, "profileHash": profile_hash, "operations": []}
    if issues or not isinstance(profile, dict) or profile_hash is None:
        if not isinstance(profile, dict) or profile_hash is None:
            add("profile", "unsupported", reason="Bounded finite native profile is required")
        return result
    identity = deepcopy(snapshot["identity"])
    identity["sensors"] = _identities(identity["sensors"])
    profile_rows = profile.get("sensors"), profile.get("auxiliarySources", [])
    if not all(isinstance(rows, list) and len(rows) <= 32 and all(isinstance(row, dict) and _text(row.get("kind"), 64) for row in rows) for rows in profile_rows):
        add("profile.sensors", "missing", reason="Complete bounded native and auxiliary source identities are required")
        return result
    native_rows, auxiliary_rows = profile_rows
    actual_identity = {"gatewayId": profile.get("gatewayId"), "source": profile.get("source"), "sensors": _identities(native_rows + auxiliary_rows)}
    compare("identity", identity, actual_identity)
    if expected_source is not None:
        expected = {key: expected_source.get(key) for key in ("gatewayId", "source", "sensors")} if isinstance(expected_source, dict) else None
        if expected and isinstance(expected.get("sensors"), list):
            try:
                expected["sensors"] = _identities(expected["sensors"])
            except (TypeError, AttributeError, KeyError):
                expected = None
        compare("expectedIdentity", identity, expected)
    result["source"] = deepcopy(identity["source"])
    clock = profile.get("clock") if isinstance(profile.get("clock"), dict) else {}
    for field in ("frame", "simulationTime", "ageMs"):
        value = clock.get(field)
        valid = _id(value) if field == "frame" else _number(value) and value >= 0
        if field == "ageMs" and valid:
            valid = value <= MAX_AGE_MS
        add("profile.clock." + field, "matched" if valid else "missing", observed=value,
            reason="Measured source age is required; getter calls never renew an old frame")
    observed_at = profile.get("observedAt")
    add("profile.observedAt", "matched" if _number(observed_at) and observed_at >= 0 else "missing", observed=observed_at)
    compare("map.nativeName", snapshot["map"]["nativeName"], profile.get("mapId"))
    if "opendriveSha256" in snapshot["map"]:
        compare("map.opendriveSha256", snapshot["map"]["opendriveSha256"], profile.get("opendriveSha256"))
    ego = profile.get("ego") if isinstance(profile.get("ego"), dict) else {}
    for field in ("actorId", "typeId"):
        compare("ego." + field, snapshot["ego"][field], ego.get(field))
    physics = ego.get("physics") if isinstance(ego.get("physics"), dict) else {}
    compare("ego.physics.nativeModel", snapshot["ego"]["physics"]["nativeModel"], physics.get("nativeModel"))
    compare("ego.physics.massKg", snapshot["ego"]["physics"]["massKg"], physics.get("massKg"), numeric=True)
    add("ego.initialStatePolicy", "matched", "preserve-existing", reason="Captured pose/speed are observations; no spawn, placement, or velocity constraint is inferred")
    actual_sensors = {row["kind"]: row for row in native_rows}
    compare("nativeSensors.kinds", sorted(row["kind"] for row in snapshot["nativeSensors"]), sorted(actual_sensors))
    for index, sensor in enumerate(snapshot["nativeSensors"]):
        actual = actual_sensors.get(sensor["kind"], {})
        path = f"nativeSensors[{index}]"
        for field in IDENTITY_FIELDS | {"typeId", "attributes"}:
            compare(path + "." + field, sensor[field], actual.get(field))
        compare(path + ".attributesHash", sensor["attributesHash"], _hash(actual.get("attributes")))
        add(path + ".mountPolicy", "matched", "preserve-existing", reason="Existing identified sensor remains attached; no guessed rigid mount is synthesized")
    actual_auxiliary = [{key: row.get(key) for key in IDENTITY_FIELDS | {"model", "policy"}} for row in auxiliary_rows]
    compare("auxiliarySources", snapshot["auxiliarySources"], sorted(actual_auxiliary, key=lambda row: row["kind"]))
    native_weather = profile.get("environment")
    if not isinstance(native_weather, dict):
        native_weather = {}
    compare("nativeWeather.fields", sorted(snapshot["nativeWeather"]), sorted(native_weather))
    for field, value in snapshot["nativeWeather"].items():
        compare("nativeWeather." + field, value, native_weather.get(field), numeric=True)
    add("captureEvidence", "matched", reason="Retained historical capture evidence; does not renew live age or constrain current pose")
    result["preparationReady"] = bool(checks) and all(row["status"] == "matched" for row in checks)
    return result


def capture_native_scene(profile, scene_id, name):
    """Build an immutable native scene solely from a measured profile."""
    if not isinstance(profile, dict):
        raise NativeSceneError([{"field": "profile", "message": "native profile is required"}])
    ego = profile.get("ego") if isinstance(profile.get("ego"), dict) else {}
    native_rows, auxiliary_rows = profile.get("sensors"), profile.get("auxiliarySources", [])
    if not isinstance(native_rows, list) or not isinstance(auxiliary_rows, list) or any(not isinstance(row, dict) for row in native_rows + auxiliary_rows):
        raise NativeSceneError([{"field": "profile.sensors", "message": "explicit native and auxiliary sources are required"}])
    sensors = [{**{key: row.get(key) for key in IDENTITY_FIELDS | {"typeId", "attributes"}},
                "attributesHash": _hash(row.get("attributes")), "mountPolicy": "preserve-existing"} for row in native_rows]
    sensors.sort(key=lambda row: str(row["kind"]))
    auxiliary = [{key: row.get(key) for key in IDENTITY_FIELDS | {"model", "policy"}} for row in auxiliary_rows]
    auxiliary.sort(key=lambda row: str(row["kind"]))
    try:
        identity_rows = _identities(native_rows + auxiliary_rows)
    except (KeyError, TypeError):
        raise NativeSceneError([{"field": "profile.sensors", "message": "valid sensor kinds are required"}]) from None
    snapshot = {"schemaVersion": NATIVE_SCHEMA, "mode": "bind-existing", "sceneId": scene_id,
        "map": {"nativeName": profile.get("mapId")},
        "identity": {"gatewayId": profile.get("gatewayId"), "source": deepcopy(profile.get("source")), "sensors": identity_rows},
        "ego": {"actorId": ego.get("actorId"), "typeId": ego.get("typeId"), "initialStatePolicy": "preserve-existing", "physics": deepcopy(ego.get("physics"))},
        "nativeSensors": deepcopy(sensors), "auxiliarySources": deepcopy(auxiliary), "nativeWeather": deepcopy(profile.get("environment")),
        "captureEvidence": {"observedAt": profile.get("observedAt"), "clock": deepcopy(profile.get("clock")),
                            "egoPose": deepcopy(ego.get("pose")), "speedMps": ego.get("speedMps")},
        "metadata": {"name": name, "source": "native-current-world"}}
    if "opendriveSha256" in profile:
        snapshot["map"]["opendriveSha256"] = profile["opendriveSha256"]
    issues = validate_native_snapshot(snapshot)
    if issues:
        raise NativeSceneError(issues)
    prepared = compile_native_scene(snapshot, profile, snapshot["identity"])
    if not prepared["preparationReady"]:
        raise NativeSceneError(prepared["checks"])
    return snapshot
