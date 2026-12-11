"""Static registration and bounded receipt evidence for CARLA sensor control."""
from __future__ import annotations

import ipaddress
import math
import re
import uuid
from urllib.parse import urlsplit

SENSOR_REST_RUNTIME = "carla-sensor-rest/v1"
SENSOR_REST_SCHEMA = "aw-hil.carla-sensor-rest/1"
SENSOR_FORMATS = {"lidar": "carla-lidar-xyzi-f32le",
                  "radar": "carla-radar-velocity-azimuth-altitude-depth-f32le"}
_TIMING = {"acquisitionMs", "requestBuildMs", "transportMs", "validationMs", "decisionMs", "totalMs"}
_SAFE_STOP_REASONS = {"ego-state-missing", "sensor-frame-unavailable", "sensor-clock-mismatch",
                      "sensor-deadline-expired", "algorithm-busy", "algorithm-transport-error",
                      "algorithm-response-invalid"}
_BRAKE = {"throttle": 0, "steer": 0, "brake": 1}
_MAX_SAFE_INTEGER = 2**53 - 1


def sensor_rest_contract():
    """Declaration of the HTTP header and response fields."""
    shared = {"schemaVersion": "string", "requestId": "string", "frame": "integer"}
    contract = {
        "input": {name: {"type": kind} for name, kind in {
            **shared, "runId": "string", "runRecordId": "string", "algorithmVersionId": "string",
            "source": "object", "simulationTime": "number", "ego": "object", "sensors": "array",
        }.items()},
        "output": {name: {"type": kind} for name, kind in {
            **shared, "control": "object", "plan": "array",
        }.items()},
    }
    for side in contract.values():
        side["schemaVersion"]["const"] = SENSOR_REST_SCHEMA
    return contract


def is_sensor_rest(record):
    params = (record or {}).get("params")
    return isinstance(params, dict) and params.get("runtime") == SENSOR_REST_RUNTIME


def validate_sensor_rest_registration(record):
    if not is_sensor_rest(record):
        return
    params = record["params"]
    if record.get("type") != "control" or record.get("protocol") != "http":
        raise ValueError("sensor REST: requires a control algorithm with protocol http")
    if set(params) != {"runtime", "endpoint", "sensors"}:
        raise ValueError("sensor REST: params must declare runtime, endpoint and sensors")
    sensors = params["sensors"]
    if (not isinstance(sensors, list) or not 1 <= len(sensors) <= len(SENSOR_FORMATS)
            or any(type(kind) is not str or kind not in SENSOR_FORMATS for kind in sensors)
            or len(set(sensors)) != len(sensors)):
        raise ValueError("sensor REST: sensors must contain lidar, radar or both without duplicates")
    if record.get("contract") != sensor_rest_contract():
        raise ValueError("sensor REST: input and output declarations must match the sensor control contract")

    endpoint = params["endpoint"]
    if (not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048 or not endpoint.isascii()
            or any(ord(char) <= 32 or ord(char) == 127 for char in endpoint)
            or any(char in endpoint for char in "\\?#")):
        raise ValueError("sensor REST: invalid endpoint")
    try:
        parsed = urlsplit(endpoint)
        host = parsed.hostname
        port = parsed.port
        if (parsed.scheme not in {"http", "https"} or not host or parsed.username is not None
                or parsed.password is not None or "%" in parsed.netloc or parsed.netloc.endswith(":")
                or port == 0 or not parsed.path.startswith("/")):
            raise ValueError
        if parsed.scheme == "http" and not ipaddress.ip_address(host).is_loopback:
            raise ValueError
    except ValueError as exc:
        raise ValueError("sensor REST: use HTTP with numeric loopback or HTTPS, with a path and no credentials/query/fragment") from exc


def sensor_rest_sensors(gateway, kinds):
    """Return the frozen, native actor identity for every requested sensor."""
    source = gateway["source"]
    result = {}
    for row in gateway["sensors"]:
        if (row["kind"] in kinds and row["parentId"] == source["egoId"]
                and all(type(row[field]) is int and 0 < row[field] <= _MAX_SAFE_INTEGER
                        for field in ("sensorId", "parentId"))
                and type(row["generation"]) is int and 0 <= row["generation"] <= _MAX_SAFE_INTEGER):
            result[row["kind"]] = row
    return result


def _number(value, low, high):
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def validate_sensor_rest_step(step, recorded_frame, sensor_bindings, *, first_frame, input_clock=None):
    """Check native F to F+1 association and the actually issued command."""
    if (not isinstance(recorded_frame, dict) or not isinstance(step, dict)
            or set(step) != {"observation", "control", "timing"}):
        raise ValueError("sensor REST: missing step evidence")
    observation, control, timing = (step[key] for key in ("observation", "control", "timing"))
    if (not isinstance(observation, dict) or set(observation) != {"frame", "simulationTime", "sensorAlgorithm"}
            or type(observation["frame"]) is not int or not 0 <= observation["frame"] < _MAX_SAFE_INTEGER
            or type(recorded_frame.get("frame")) is not int or observation["frame"] + 1 != recorded_frame["frame"]
            or not _number(observation["simulationTime"], 0, _MAX_SAFE_INTEGER)
            or not _number(recorded_frame.get("simulationTime"), 0, _MAX_SAFE_INTEGER)
            or abs(recorded_frame["simulationTime"] - observation["simulationTime"] - .05) > 1e-6
            or not isinstance(timing, dict) or set(timing) != _TIMING
            or not all(_number(value, 0, _MAX_SAFE_INTEGER) for value in timing.values())):
        raise ValueError("sensor REST: step clock or timing differs from the confirmed frame")
    if (input_clock is not None and (observation["frame"] != input_clock["frame"]
            or abs(observation["simulationTime"] - input_clock["simulationTime"]) > 1e-6)):
        raise ValueError("sensor REST: observation did not use the previous confirmed clock")
    if (not isinstance(control, dict) or set(control) != set(_BRAKE)
            or not _number(control["throttle"], 0, 1) or not _number(control["steer"], -1, 1)
            or not _number(control["brake"], 0, 1) or (control["throttle"] > 0 and control["brake"] > 0)
            or not isinstance(recorded_frame.get("control"), dict)
            or not all(type(recorded_frame["control"].get(key)) in (int, float) for key in control)
            or recorded_frame["control"] != {"source": "algorithm", **control}):
        raise ValueError("sensor REST: decision and issued control do not agree")
    sensor_step = observation["sensorAlgorithm"]
    state = sensor_step.get("state") if isinstance(sensor_step, dict) else None
    if state == "priming" and set(sensor_step) == {"state"} and first_frame and control == _BRAKE:
        return sensor_step
    if (state == "safe-stop" and not first_frame and set(sensor_step) == {"state", "reason"}
            and isinstance(sensor_step["reason"], str) and sensor_step["reason"] in _SAFE_STOP_REASONS and control == _BRAKE):
        return sensor_step
    if state != "applied" or first_frame or set(sensor_step) != {"state", "requestId", "inputSensors", "plan"}:
        raise ValueError("sensor REST: invalid step state or safety command")
    try:
        if str(uuid.UUID(sensor_step["requestId"])) != sensor_step["requestId"]:
            raise ValueError
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError("sensor REST: invalid request identity") from exc
    sensors, plan = sensor_step["inputSensors"], sensor_step["plan"]
    if not sensor_bindings or not isinstance(sensors, list) or len(sensors) != len(sensor_bindings):
        raise ValueError("sensor REST: missing sensor bindings")
    sensor_fields = {"kind", "sensorId", "parentId", "generation", "frame", "timestamp", "metadata", "bytes", "sha256"}
    for sensor, kind in zip(sensors, sorted(sensor_bindings), strict=True):
        if not isinstance(sensor, dict) or set(sensor) != sensor_fields:
            raise ValueError("sensor REST: invalid sensor evidence")
        if (sensor["kind"] != kind
                or any(type(sensor[field]) is not int or sensor[field] != sensor_bindings[kind][field]
                       for field in ("sensorId", "parentId", "generation"))
                or type(sensor["frame"]) is not int or sensor["frame"] != observation["frame"]
                or not _number(sensor["timestamp"], 0, _MAX_SAFE_INTEGER)
                or abs(sensor["timestamp"] - observation["simulationTime"]) > 1e-6
                or type(sensor["bytes"]) is not int or not 0 <= sensor["bytes"] <= 4 * 1024**2 or sensor["bytes"] % 16
                or not isinstance(sensor["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", sensor["sha256"])
                or not isinstance(sensor["metadata"], dict) or sensor["metadata"].get("format") != SENSOR_FORMATS[kind]):
            raise ValueError("sensor REST: sensor evidence differs from the bound native frame")
    if not isinstance(plan, list) or not 1 <= len(plan) <= 32:
        raise ValueError("sensor REST: missing bounded plan")
    previous_time = 0
    for point in plan:
        if (not isinstance(point, dict) or set(point) != {"x", "y", "relativeTimeSec"}
                or not _number(point["x"], -1000, 1000) or not _number(point["y"], -1000, 1000)
                or not _number(point["relativeTimeSec"], previous_time, 10) or point["relativeTimeSec"] <= previous_time):
            raise ValueError("sensor REST: invalid plan point")
        previous_time = point["relativeTimeSec"]
    return sensor_step
