"""Registration-time schema checks; never connects to algorithm endpoints."""
from __future__ import annotations

from copy import deepcopy
import math
from urllib.parse import urlsplit
from .wasm_brake_validation import validate_wasm_plugin

CONTRACT_VERSION = "aw-hil.braking/1.0"
_SOURCE = {"type": "object", "required": ["engine", "gatewayId", "worldId", "egoId", "cameraId", "runRecordId", "inputSource"]}


def braking_contract():
    """Declared fields mirror the real gateway braking_contract validators."""
    common = {"schemaVersion": {"type": "string", "const": CONTRACT_VERSION}, "requestId": {"type": "string"},
        "algorithmVersionId": {"type": "string"}, "source": deepcopy(_SOURCE),
        "frame": {"type": "integer", "minimum": 0}, "simulationTime": {"type": "number", "minimum": 0, "unit": "s"}}
    return {"input": {**deepcopy(common), "observedAt": {"type": "number", "unit": "unix-s"},
        "deadlineAt": {"type": "number", "unit": "unix-s"},
        "vehicle": {"type": "object", "required": ["speedMps", "positionM", "headingDeg"],
            "properties": {"speedMps": {"type": "number", "unit": "m/s"}, "positionM": {"type": "object", "unit": "m"}, "headingDeg": {"type": "number", "unit": "deg"}}},
        "participants": {"type": "array", "maxItems": 4096, "unit": "m"},
        "trafficLightState": {"type": "string", "nullable": True},
        "candidateControl": {"type": "object", "required": ["throttle", "steer", "brake"]},
        "mandatoryBrake": {"type": "boolean"}, "braking": {"type": "object", "nullable": True}},
        "output": {**deepcopy(common), "brake": {"type": "number", "minimum": 0, "maximum": 1, "unit": "normalized"},
            "reason": {"type": "string", "minLength": 1, "maxLength": 240}}}


def _number(value, low, high):
    try:
        return type(value) in (int, float) and math.isfinite(value) and low <= value <= high
    except OverflowError:
        return False


def algorithm_response(record, *, include_current_file):
    """Project blobs out of lists/history, leaving the authoritative snapshot untouched."""
    def without_file(version):
        params = version.get("params") or {}
        plugin = params.get("brakePlugin")
        if not isinstance(plugin, dict) or "moduleBase64" not in plugin:
            return version
        summary = {k: v for k, v in plugin.items() if k != "moduleBase64"}
        return {**version, "params": {**params, "brakePlugin": summary}}
    current = record if include_current_file else without_file(record)
    return {**current, "history": [without_file(v) for v in current.get("history", [])]}


def validate_braking_registration(record):
    """Legacy PID records remain compatible; new braking versions are strict."""
    params = record.get("params")
    if not isinstance(params, dict) or not ({"braking", "brakePlugin"} & set(params)):
        return
    if record.get("type") != "control" or record.get("protocol") != "none" or params.get("runtime") != "carla-pid-baseline/v1":
        raise ValueError("braking: requires control/none and carla-pid-baseline/v1 driver")
    required = {"runtime", "targetSpeedKmh", "lookaheadM", "maxSteps"}
    if (not required <= set(params) <= required | {"braking", "brakePlugin"}
            or not _number(params["targetSpeedKmh"], 0, 10) or not _number(params["lookaheadM"], 1, 15)
            or type(params["maxSteps"]) is not int or not 1 <= params["maxSteps"] <= 60):
        raise ValueError("braking: baseline params require complete bounded speed/lookahead/maxSteps")
    if record.get("contract") != braking_contract():
        raise ValueError("braking: declared input/output must match aw-hil.braking/1.0 fields, units and limits")
    if "braking" in params:
        braking = params["braking"]
        limits = {"minimumDistanceM": (6, 30), "reactionTimeSec": (0, 3), "comfortableDecelMps2": (1, 6),
            "lateralMarginM": (.5, 5), "brakeStrength": (.1, 1)}
        if (not isinstance(braking, dict) or set(braking) != {"enabled", *limits} or type(braking["enabled"]) is not bool
                or any(not _number(braking[key], *bounds) for key, bounds in limits.items())):
            raise ValueError("braking: requires enabled and all five finite bounded early-braking parameters")
    if "brakePlugin" in params:
        plugin = params["brakePlugin"]
        if isinstance(plugin, dict) and plugin.get("transport") == "wasm":
            validate_wasm_plugin(plugin, CONTRACT_VERSION)
            return
        if (not isinstance(plugin, dict) or set(plugin) != {"contractVersion", "transport", "endpoint"}
                or plugin["contractVersion"] != CONTRACT_VERSION or plugin["transport"] != "rest"):
            raise ValueError("brakePlugin: requires a valid aw-hil.braking/1.0 REST or WASM configuration")
        endpoint = plugin["endpoint"]
        if not isinstance(endpoint, str) or not 0 < len(endpoint) <= 2048 or any(ord(c) <= 32 for c in endpoint) or "\\" in endpoint:
            raise ValueError("brakePlugin.endpoint: invalid HTTP(S) URL")
        try:
            parsed = urlsplit(endpoint)
            invalid = (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment or parsed.port is not None and not 1 <= parsed.port <= 65535)
        except ValueError as exc:
            raise ValueError("brakePlugin.endpoint: invalid HTTP(S) URL") from exc
        if invalid:
            raise ValueError("brakePlugin.endpoint: requires HTTP(S), no credentials, query or fragment")
