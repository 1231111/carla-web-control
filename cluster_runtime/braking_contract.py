"""Versioned simulation braking I/O shared by built-in and REST plugins.

Coordinates are CARLA native metres, heading degrees, speed m/s, clocks seconds.
This intentionally describes map/Actor truth and never sensor perception.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
import time

CONTRACT_VERSION = "aw-hil.braking/1.0"
CLUSTER_BRAKING_PATH = "/internal/v1/braking/decide"
MAX_REQUEST_BYTES = 1024 * 1024
MAX_REPLY_BYTES = 16384
MAX_PARTICIPANTS = 4096
BRAKING_LIMITS = {"minimumDistanceM": (6., 30.), "reactionTimeSec": (0., 3.),
    "comfortableDecelMps2": (1., 6.), "lateralMarginM": (.5, 5.), "brakeStrength": (.1, 1.)}
INPUT_FIELDS = {"schemaVersion", "requestId", "algorithmVersionId", "source", "frame", "simulationTime",
    "observedAt", "deadlineAt", "vehicle", "participants", "trafficLightState", "candidateControl", "mandatoryBrake", "braking"}
SOURCE_FIELDS = {"engine", "gatewayId", "worldId", "egoId", "cameraId", "runRecordId", "inputSource"}
OUTPUT_FIELDS = {"schemaVersion", "requestId", "algorithmVersionId", "source", "frame", "simulationTime", "brake", "reason"}


class BrakingContractError(ValueError):
    """A stable contract code, independent of gateway run-control exceptions."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _fail(code, message):
    raise BrakingContractError(code, message)


def _number(value, low=-math.inf, high=math.inf):
    try:
        return type(value) in (int, float) and math.isfinite(value) and low <= value <= high
    except OverflowError:
        return False


def _object(value, fields):
    return isinstance(value, dict) and set(value) == fields


def braking_configuration(value):
    """Validate the immutable early-braking policy shared with the PID baseline."""
    if not _object(value, {"enabled", *BRAKING_LIMITS}) or type(value["enabled"]) is not bool:
        _fail("invalid_baseline_configuration", "braking requires enabled and every bounded early-braking parameter")
    for key, (lower, upper) in BRAKING_LIMITS.items():
        if not _number(value[key], lower, upper):
            _fail("invalid_baseline_configuration", f"braking.{key} must be a finite number from {lower} to {upper}")
    return deepcopy(value)


def _text(value, limit=200):
    return isinstance(value, str) and 0 < len(value) <= limit and value == value.strip() and not any(ord(char) < 32 for char in value)


def _source(value):
    if (not _object(value, SOURCE_FIELDS) or value["engine"] != "carla"
            or value["inputSource"] != "native-map-and-actor-ground-truth"
            or type(value["egoId"]) is not int or value["egoId"] <= 0
            or value["cameraId"] is not None and (type(value["cameraId"]) is not int or value["cameraId"] <= 0)):
        return False
    for key in ("gatewayId", "runRecordId"):
        if value[key] is not None and not _text(value[key]):
            return False
    world = value["worldId"]
    return world is None or isinstance(world, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", world) is not None and int(world) <= 2**64 - 1


def validate_braking_input(value, *, now=None):
    if not _object(value, INPUT_FIELDS) or value["schemaVersion"] != CONTRACT_VERSION:
        _fail("braking_contract_invalid", "Braking input has unsupported version, missing or unknown fields")
    if (not _text(value["requestId"]) or value["algorithmVersionId"] is not None and not _text(value["algorithmVersionId"])
            or not _source(value["source"]) or type(value["frame"]) is not int or value["frame"] < 0
            or not _number(value["simulationTime"], 0) or type(value["mandatoryBrake"]) is not bool):
        _fail("braking_contract_invalid", "Braking input identity, clock or mandatory brake flag is invalid")
    checked_at = time.time() if now is None else now
    if (not _number(checked_at, 0) or not _number(value["observedAt"], 0) or not _number(value["deadlineAt"], 0)
            or not 0 < value["deadlineAt"] - value["observedAt"] <= 2.000001):
        _fail("braking_contract_invalid", "Braking observedAt/deadlineAt require a positive deadline no longer than 2 seconds")
    if value["observedAt"] > checked_at + .05 or checked_at > value["deadlineAt"]:
        _fail("braking_input_expired", "Braking input is from the future or past its local execution deadline")
    vehicle = value["vehicle"]
    if (not _object(vehicle, {"speedMps", "positionM", "headingDeg"}) or not _number(vehicle["speedMps"], 0, 150)
            or not _number(vehicle["headingDeg"], -360, 360) or not _object(vehicle["positionM"], {"x", "y", "z"})
            or not all(_number(v, -1e7, 1e7) for v in vehicle["positionM"].values())):
        _fail("braking_contract_invalid", "Braking vehicle requires finite native metres, m/s and degrees")
    participants = value["participants"]
    if not isinstance(participants, list) or len(participants) > MAX_PARTICIPANTS:
        _fail("braking_contract_capacity", "Braking participant input exceeds its bounded capacity")
    seen = set()
    for participant in participants:
        if (not _object(participant, {"actorId", "typeId", "forwardM", "lateralM", "verticalM"})
                or type(participant["actorId"]) is not int or participant["actorId"] <= 0
                or participant["actorId"] in seen or participant["actorId"] == value["source"]["egoId"]
                or not _text(participant["typeId"]) or not participant["typeId"].startswith(("vehicle.", "walker."))
                or not all(_number(participant[key], -1e7, 1e7) for key in ("forwardM", "lateralM", "verticalM"))):
            _fail("braking_contract_invalid", "Braking participant identity, type or relative native metre coordinates are invalid")
        seen.add(participant["actorId"])
    if value["trafficLightState"] is not None and not _text(value["trafficLightState"], 80):
        _fail("braking_contract_invalid", "Braking traffic light state is invalid")
    control = value["candidateControl"]
    if (not _object(control, {"throttle", "steer", "brake"}) or not _number(control["throttle"], 0, 1)
            or not _number(control["steer"], -1, 1) or not _number(control["brake"], 0, 1)):
        _fail("braking_contract_invalid", "Braking candidate control is outside normalized vehicle command bounds")
    if value["braking"] is not None:
        braking_configuration(value["braking"])
    return deepcopy(value)


def validate_braking_output(value, expected_input, *, now=None):
    request = validate_braking_input(expected_input, now=now)
    if not _object(value, OUTPUT_FIELDS) or value["schemaVersion"] != CONTRACT_VERSION:
        _fail("braking_output_invalid", "Braking output has unsupported version, missing or unknown fields")
    if not _source(value["source"]) or type(value["frame"]) is not int or not _number(value["simulationTime"], 0):
        _fail("braking_output_invalid", "Braking output source or frame types are invalid")
    for key in ("requestId", "algorithmVersionId", "source", "frame", "simulationTime"):
        if (key != "simulationTime" and type(value[key]) is not type(request[key])) or value[key] != request[key]:
            _fail("braking_output_mismatch", f"Braking output {key} does not match the bound input")
    if not _number(value["brake"], 0, 1) or not _text(value["reason"], 240):
        _fail("braking_output_invalid", "Braking output requires brake 0..1 and a bounded reason")
    return deepcopy(value)


def make_braking_output(input_value, brake, reason, *, now=None):
    result = {key: deepcopy(input_value[key]) for key in ("schemaVersion", "requestId", "algorithmVersionId", "source", "frame", "simulationTime")}
    result.update(brake=brake, reason=reason)
    return validate_braking_output(result, input_value, now=now)
