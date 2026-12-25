"""Validation and projection of sparse native CARLA collision evidence."""
from __future__ import annotations

import math

COLLISION_SCHEMA = "aw-hil.carla-collision-evidence/1"
COLLISION_SOURCE = "carla-collision-sensor"
_FIELDS = {"schemaVersion", "runId", "recordId", "gatewayId", "worldId", "egoId", "sensorId",
           "startFrame", "endFrame", "events", "droppedCount"}
_EVENT_FIELDS = {"frame", "simulationTime", "otherActorId", "otherActorType", "normalImpulse"}
_SUMMARY_FIELDS = {"schemaVersion", "sensorId", "sampleCount", "droppedCount", "unverifiedCount", "coverage"}
_MAX_SAFE_INTEGER = 2**53 - 1


def _integer(value, low=0):
    return type(value) is int and low <= value <= _MAX_SAFE_INTEGER


def _number(value):
    return type(value) in (int, float) and abs(value) <= _MAX_SAFE_INTEGER and math.isfinite(value)


def valid_collision_sensor_id(value):
    return _integer(value, 1) and value <= (1 << 32) - 1


def _event(value, ego_id, start, end):
    if not isinstance(value, dict) or set(value) != _EVENT_FIELDS:
        return False
    impulse = value["normalImpulse"]
    actor_type = value["otherActorType"]
    return (_integer(value["frame"]) and start["frame"] < value["frame"] <= end["frame"]
            and _number(value["simulationTime"])
            and start["simulationTime"] < value["simulationTime"] <= end["simulationTime"] + 1e-6
            and _integer(value["otherActorId"]) and value["otherActorId"] <= (1 << 32) - 1
            and value["otherActorId"] != ego_id
            and isinstance(actor_type, str) and 0 < len(actor_type) <= 128 and actor_type.isascii() and actor_type.isprintable()
            and isinstance(impulse, dict) and set(impulse) == {"x", "y", "z"}
            and all(type(component) in (int, float) and abs(component) <= 1e308 for component in impulse.values()))


def validate_collision_evidence(value, header, end):
    """Validate the exact start/stop envelope before committing a stop marker."""
    start, gateway = header["start"], header["gateway"]
    source = gateway["source"]
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError("Invalid CARLA collision summary fields")
    if (value["schemaVersion"] != COLLISION_SCHEMA or value["runId"] != header["runId"]
            or value["recordId"] != header["recordId"] or value["gatewayId"] != gateway["gatewayId"]
            or not isinstance(value["worldId"], str) or value["worldId"] != source["worldId"]
            or not _integer(value["egoId"], 1) or value["egoId"] != source["egoId"]
            or not valid_collision_sensor_id(value["sensorId"]) or value["sensorId"] != header.get("collisionSensorId")
            or not _integer(value["startFrame"]) or value["startFrame"] != start["frame"]
            or not _integer(value["endFrame"]) or value["endFrame"] != end["frame"]
            or not _integer(value["droppedCount"])):
        raise ValueError("CARLA collision summary does not match the Run and native source")
    events = value["events"]
    if not isinstance(events, list) or len(events) > 128:
        raise ValueError("CARLA collision summary exceeds the event bound")
    previous = None
    for event in events:
        if not _event(event, value["egoId"], start, end):
            raise ValueError("Invalid CARLA collision event")
        key = (event["frame"], event["otherActorId"])
        if previous is not None and key <= previous:
            raise ValueError("CARLA collision events must be sorted and unique")
        previous = key
    return value


def _at_confirmed_frame(event, clocks):
    clock = clocks.get(event["frame"])
    return clock is not None and abs(event["simulationTime"] - clock) <= 1e-6


def project_collision_evidence(value, clocks, start):
    events = [{**event, "id": f"carla-collision-{event['frame']}-{event['otherActorId']}",
               "type": "collision", "source": COLLISION_SOURCE, "sensorId": value["sensorId"],
               "time": round(event["simulationTime"] - start["simulationTime"], 9),
               "message": f"自车与 {event['otherActorType']} ({event['otherActorId']}) 发生碰撞"}
              for event in value["events"] if _at_confirmed_frame(event, clocks)]
    return ({"schemaVersion": COLLISION_SCHEMA, "sensorId": value["sensorId"],
             "sampleCount": len(events), "droppedCount": value["droppedCount"],
             "unverifiedCount": len(value["events"]) - len(events), "coverage": "sparse"}, events)


def native_collision_count(recording, events=None):
    """Read the validated archive summary. Absence is distinct from zero events."""
    value = recording.get("collisionEvidence")
    if (recording.get("source") != "carla-gateway" or not isinstance(value, dict) or set(value) != _SUMMARY_FIELDS
            or value["schemaVersion"] != COLLISION_SCHEMA or value["coverage"] != "sparse"
            or not valid_collision_sensor_id(value["sensorId"]) or not _integer(value["droppedCount"])
            or not _integer(value["sampleCount"]) or not _integer(value["unverifiedCount"])
            or value["sampleCount"] + value["unverifiedCount"] > 128):
        return None
    if events is not None:
        if not isinstance(events, list) or len(events) != value["sampleCount"]:
            return None
        try:
            start, end = recording["start"], recording["end"]
            ego_id = recording["gateway"]["source"]["egoId"]
            previous = None
            for event in events:
                if (event.get("type") != "collision" or event.get("source") != COLLISION_SOURCE
                        or not valid_collision_sensor_id(event.get("sensorId")) or event["sensorId"] != value["sensorId"]):
                    return None
                native = {key: event[key] for key in _EVENT_FIELDS}
                if not _event(native, ego_id, start, end):
                    return None
                key = (native["frame"], native["otherActorId"])
                if previous is not None and key <= previous:
                    return None
                previous = key
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
    return value["sampleCount"]
