"""Strict native existing-session variant of the existing SceneSnapshot.

No CARLA/backend import: business persistence validates its wire contract.
The normalized editor's schema 1.0 remains a separate supported variant.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from modules.platform.modules.scenarios.contracts.scene_models import SceneSnapshot, ValidationIssue, validate_snapshot


NATIVE_SCHEMA = "carla-native-bind-existing/1.0"
WEATHER_KEYS = {"cloudiness", "precipitation", "precipitation_deposits", "wind_intensity",
    "sun_azimuth_angle", "sun_altitude_angle", "fog_density", "fog_distance", "fog_falloff",
    "wetness", "scattering_intensity", "mie_scattering_scale", "rayleigh_scattering_scale", "dust_storm"}
REQUIRED_WEATHER = {"precipitation", "fog_density", "sun_altitude_angle", "sun_azimuth_angle",
                    "wetness", "cloudiness", "wind_intensity"}


def _exact(value, keys, path):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError(f"{path}: exact fields required: {', '.join(sorted(keys))}")


def _number(value, path, *, integer=False, nullable=False, minimum=0):
    if nullable and value is None: return
    if (type(value) not in ((int,) if integer else (int, float))
            or value < minimum or value > 2**53 - 1 or not math.isfinite(value)):
        raise ValueError(f"{path}: finite {'safe integer' if integer else 'number'} required")


def _text(value, path, size=256):
    if type(value) is not str or not value.strip() or len(value) > size:
        raise ValueError(f"{path}: bounded nonempty string required")


def _uuid(value, path):
    try:
        if type(value) is not str or str(uuid.UUID(value)) != value: raise ValueError
    except ValueError: raise ValueError(f"{path}: canonical UUID required") from None


def _identity(row, path):
    _exact(row, {"kind", "sensorId", "parentId", "generation"}, path)
    _text(row["kind"], path + ".kind", 64)
    for key in ("sensorId", "parentId", "generation"):
        _number(row[key], path + "." + key, integer=True, nullable=True)


def validate_native(value):
    _exact(value, {"schemaVersion", "mode", "sceneId", "map", "identity", "ego", "nativeSensors",
                   "auxiliarySources", "nativeWeather", "captureEvidence", "metadata"}, "snapshot")
    if value["schemaVersion"] != NATIVE_SCHEMA or value["mode"] != "bind-existing":
        raise ValueError("native schema requires bind-existing mode")
    _uuid(value["sceneId"], "sceneId")
    map_fields = {"nativeName"}
    if isinstance(value["map"], dict) and "opendriveSha256" in value["map"]:
        map_fields.add("opendriveSha256")
        digest = value["map"]["opendriveSha256"]
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("map.opendriveSha256: expected lowercase SHA256")
    _exact(value["map"], map_fields, "map")
    _text(value["map"]["nativeName"], "map.nativeName", 512)
    identity = value["identity"]
    _exact(identity, {"gatewayId", "source", "sensors"}, "identity")
    _uuid(identity["gatewayId"], "identity.gatewayId")
    source = identity["source"]
    _exact(source, {"worldId", "egoId", "cameraId"}, "identity.source")
    world = source["worldId"]
    if type(world) is not str or not re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", world) or int(world) > 2**64 - 1:
        raise ValueError("identity.source.worldId: decimal uint64 string required")
    _number(source["egoId"], "identity.source.egoId", integer=True)
    _number(source["cameraId"], "identity.source.cameraId", integer=True, nullable=True)
    if type(identity["sensors"]) is not list or len(identity["sensors"]) > 32:
        raise ValueError("identity.sensors: bounded list required")
    for row in identity["sensors"]: _identity(row, "identity.sensor")
    ego = value["ego"]
    _exact(ego, {"actorId", "typeId", "initialStatePolicy", "physics"}, "ego")
    _number(ego["actorId"], "ego.actorId", integer=True)
    if ego["actorId"] != source["egoId"]: raise ValueError("ego Actor differs from source")
    _text(ego["typeId"], "ego.typeId")
    if not ego["typeId"].startswith("vehicle.") or ego["initialStatePolicy"] != "preserve-existing":
        raise ValueError("ego must preserve an existing native vehicle")
    _exact(ego["physics"], {"nativeModel", "massKg"}, "ego.physics")
    if ego["physics"]["nativeModel"] != "carla-native": raise ValueError("ego.physics.nativeModel must be carla-native")
    _number(ego["physics"]["massKg"], "ego.physics.massKg", minimum=1e-12)
    native, auxiliary = value["nativeSensors"], value["auxiliarySources"]
    if type(native) is not list or len(native) > 32 or type(auxiliary) is not list or len(auxiliary) > 1:
        raise ValueError("sensor collections exceed bounded capacity")
    identities = []
    for row in native:
        _exact(row, {"kind", "sensorId", "parentId", "generation", "typeId", "attributes", "attributesHash", "mountPolicy"}, "nativeSensor")
        if row["kind"] not in {"camera", "lidar", "radar", "gnss", "imu"}:
            raise ValueError("unsupported native sensor kind")
        for key in ("sensorId", "parentId", "generation"): _number(row[key], "nativeSensor." + key, integer=True)
        if row["parentId"] != source["egoId"]: raise ValueError("native sensor parent differs from ego")
        _text(row["typeId"], "nativeSensor.typeId")
        expected_type = {"camera": "sensor.camera.rgb", "lidar": "sensor.lidar.ray_cast", "radar": "sensor.other.radar", "gnss": "sensor.other.gnss", "imu": "sensor.other.imu"}
        if row["typeId"] != expected_type[row["kind"]] or row["mountPolicy"] != "preserve-existing":
            raise ValueError("native sensor type/mount policy mismatch")
        attrs = row["attributes"]
        if type(attrs) is not dict or len(attrs) > 128: raise ValueError("nativeSensor.attributes exceeds bounds")
        for key, item in attrs.items():
            _text(key, "attribute key", 128)
            if type(item) is not str or len(item) > 1024: raise ValueError("native sensor attributes must contain bounded strings")
        hashed = hashlib.sha256(json.dumps(attrs, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        if row["attributesHash"] != hashed: raise ValueError("native sensor attributesHash mismatch")
        if row["kind"] == "camera" and row["sensorId"] != source["cameraId"]:
            raise ValueError("native camera differs from source")
        identities.append({key: row[key] for key in ("kind", "sensorId", "parentId", "generation")})
    for row in auxiliary:
        _exact(row, {"kind", "sensorId", "parentId", "generation", "model", "policy"}, "auxiliarySource")
        if row["kind"] != "ultrasonic" or row["sensorId"] is not None or row["model"] != "ray-proximity" or row["policy"] != "observe-only":
            raise ValueError("auxiliary source must remain observe-only ray proximity")
        for key in ("parentId", "generation"): _number(row[key], "auxiliarySource." + key, integer=True, nullable=True)
        if row["parentId"] not in (None, source["egoId"]): raise ValueError("auxiliary parent differs from source")
        identities.append({key: row[key] for key in ("kind", "sensorId", "parentId", "generation")})
    kinds = [row["kind"] for row in identities]
    if len(kinds) != len(set(kinds)) or sorted(identities, key=lambda r: r["kind"]) != sorted(identity["sensors"], key=lambda r: r["kind"]):
        raise ValueError("identity sensors do not match native/auxiliary source identities")
    if source["cameraId"] is not None and not any(row["kind"] == "camera" for row in native):
        raise ValueError("bound source camera must have a native camera row")
    weather = value["nativeWeather"]
    if type(weather) is not dict or not REQUIRED_WEATHER.issubset(weather) or set(weather) - WEATHER_KEYS:
        raise ValueError("nativeWeather: required measured fields missing or unsupported fields present")
    for key, item in weather.items(): _number(item, "nativeWeather." + key, minimum=-(2**53 - 1))
    evidence = value["captureEvidence"]
    _exact(evidence, {"observedAt", "clock", "egoPose", "speedMps"}, "captureEvidence")
    _number(evidence["observedAt"], "captureEvidence.observedAt")
    _number(evidence["speedMps"], "captureEvidence.speedMps")
    _exact(evidence["clock"], {"frame", "simulationTime", "ageMs"}, "captureEvidence.clock")
    for key in ("frame", "simulationTime", "ageMs"):
        _number(evidence["clock"][key], "captureEvidence.clock." + key, integer=key == "frame")
    if evidence["clock"]["ageMs"] > 1500:
        raise ValueError("captureEvidence.clock.ageMs: native capture must be at most 1500 ms old")
    _exact(evidence["egoPose"], {"x", "y", "z", "yaw"}, "captureEvidence.egoPose")
    for key, item in evidence["egoPose"].items(): _number(item, "captureEvidence.egoPose." + key, minimum=-(2**53 - 1))
    _exact(value["metadata"], {"name", "source"}, "metadata")
    _text(value["metadata"]["name"], "metadata.name")
    if value["metadata"]["source"] != "native-current-world": raise ValueError("metadata source must identify measured current native world")
    return value


class NativeSceneSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schemaVersion: Literal["carla-native-bind-existing/1.0"]
    mode: Literal["bind-existing"]
    sceneId: str
    map: dict
    identity: dict
    ego: dict
    nativeSensors: list[dict]
    auxiliarySources: list[dict]
    nativeWeather: dict
    captureEvidence: dict
    metadata: dict

    @model_validator(mode="before")
    @classmethod
    def validate_wire(cls, value):
        return validate_native(value)


def is_native(value):
    return isinstance(value, dict) and value.get("schemaVersion") == NATIVE_SCHEMA


def validate_scene_snapshot(value):
    if not is_native(value): return validate_snapshot(value)
    try:
        NativeSceneSnapshot.model_validate(value)
        return []
    except (ValidationError, ValueError, TypeError, OverflowError) as exc:
        return [ValidationIssue(field="snapshot", message=str(exc))]


def parse_scene_snapshot(value):
    model = NativeSceneSnapshot if is_native(value) else SceneSnapshot
    return model.model_validate(value).model_dump(mode="json")
