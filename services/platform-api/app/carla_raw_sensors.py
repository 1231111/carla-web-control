"""Verify raw-sensor coverage receipts without opening gateway-owned files."""
from __future__ import annotations

import copy

RAW_SENSOR_SCHEMA = "aw-hil.carla-raw-sensors/1"
RAW_SENSOR_KINDS = {"camera", "lidar", "radar"}
RAW_SENSOR_ERRORS = ("raw_sensor_begin_failed", "raw_sensor_confirm_failed", "raw_sensor_finish_failed")
_SUMMARY_FIELDS = {"schemaVersion", "runId", "recordId", "gatewayId", "source",
                   "startFrame", "endFrame", "status", "sensors"}
_IDENTITY_FIELDS = ("kind", "sensorId", "parentId", "generation")
_COUNT_FIELDS = ("sampleCount", "droppedCount", "missingCount")
_SENSOR_FIELDS = {*_IDENTITY_FIELDS, *_COUNT_FIELDS}
_MAX_SAFE_INTEGER = 2**53 - 1


def _bounded_int(value, ceiling=_MAX_SAFE_INTEGER):
    return type(value) is int and 0 <= value <= ceiling


def _same_values(left, right):
    return (isinstance(left, dict) and set(left) == set(right)
            and all(type(left[key]) is type(value) and left[key] == value
                    for key, value in right.items()))


def validate_raw_sensor_summary(summary, *, run_id, record_id, gateway, start_frame, end_frame):
    """Accept only the stopped Run's frozen identity and conservative coverage."""
    if (not isinstance(summary, dict) or set(summary) != _SUMMARY_FIELDS
            or summary["schemaVersion"] != RAW_SENSOR_SCHEMA
            or summary["runId"] != run_id or summary["recordId"] != record_id
            or summary["gatewayId"] != gateway["gatewayId"]
            or not _same_values(summary["source"], gateway["source"])
            or not _bounded_int(summary["startFrame"]) or summary["startFrame"] != start_frame
            or not _bounded_int(summary["endFrame"]) or summary["endFrame"] != end_frame
            or end_frame < start_frame
            or summary["status"] not in ("complete", "partial", "failed")):
        raise ValueError("CARLA raw-sensor summary does not match the confirmed Run")

    sensors = summary["sensors"]
    bound = {row["kind"]: {key: row[key] for key in _IDENTITY_FIELDS}
             for row in gateway["sensors"] if row["kind"] in RAW_SENSOR_KINDS and row["sensorId"] is not None}
    if not isinstance(sensors, list) or len(sensors) > len(bound):
        raise ValueError("CARLA raw-sensor summary has an invalid sensor list")

    confirmed_frames = end_frame - start_frame
    seen = set()
    proven_complete = bool(confirmed_frames and bound)
    for sensor in sensors:
        if not isinstance(sensor, dict) or set(sensor) != _SENSOR_FIELDS or type(sensor["kind"]) is not str:
            raise ValueError("CARLA raw-sensor summary has an invalid sensor entry")
        kind = sensor["kind"]
        if (kind not in bound or kind in seen
                or not _same_values({key: sensor[key] for key in _IDENTITY_FIELDS}, bound[kind])
                or sensor["parentId"] != gateway["source"]["egoId"]
                or any(not _bounded_int(sensor[key]) for key in ("sensorId", "parentId", "generation"))):
            raise ValueError("CARLA raw-sensor summary ownership differs from the frozen sensors")
        if (not _bounded_int(sensor["sampleCount"], confirmed_frames)
                or not _bounded_int(sensor["droppedCount"])
                or (sensor["missingCount"] is not None
                    and not _bounded_int(sensor["missingCount"], confirmed_frames - sensor["sampleCount"]))):
            raise ValueError("CARLA raw-sensor summary has invalid coverage counts")
        seen.add(kind)
        proven_complete &= (sensor["sampleCount"] == confirmed_frames
                            and sensor["droppedCount"] == 0 and sensor["missingCount"] == 0)

    if summary["status"] == "complete" and (not proven_complete or set(bound) != seen):
        raise ValueError("CARLA raw-sensor completeness is not supported by its coverage")
    return copy.deepcopy(summary)


def raw_sensor_samples(recording):
    """Count published samples even if a different sample made the Run fail."""
    summary = recording.get("rawSensorArchive") or {}
    if summary.get("status") not in ("complete", "partial", "failed"):
        return 0
    return sum(sensor["sampleCount"] for sensor in summary["sensors"])


def raw_sensor_coverage(recording):
    """A gateway-side error makes any existing sample coverage incomplete."""
    status = (recording.get("rawSensorArchive") or {}).get("status")
    if status == "failed":
        return status
    if recording.get("rawSensorArchiveError"):
        return "partial" if raw_sensor_samples(recording) else "failed"
    return status
