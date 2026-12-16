"""Source-bound CARLA sensor checks for a Windows startup or reconnect."""
from __future__ import annotations

import math
from typing import Any, Mapping


_TELEMETRY_KINDS = ("camera", "lidar", "radar", "gnss", "imu")


def _finite(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _integer(value: Any) -> bool:
    return type(value) is int and value >= 0


def _measurement_valid(kind: str, values: Any) -> bool:
    if not isinstance(values, Mapping):
        return False
    if kind == "camera":
        return all(_integer(values.get(key)) and values[key] > 0 for key in ("width", "height"))
    if kind == "lidar":
        raw = values.get("point_count")
        visible = values.get("displayed_point_count", raw)
        return _integer(raw) and _integer(visible) and 0 < visible <= raw
    if kind == "radar":
        # A live radar can legitimately report zero targets.
        return _integer(values.get("detection_count"))
    if kind == "gnss":
        return all(_finite(values.get(name)) for name in ("latitude_deg", "longitude_deg", "altitude_m"))
    if kind == "imu":
        return _finite(values.get("compass_rad")) and all(
            isinstance(values.get(name), Mapping) and all(_finite(values[name].get(axis)) for axis in ("x", "y", "z"))
            for name in ("accelerometer_mps2", "gyroscope_radps"))
    return False


def check_sensors(session: Mapping[str, Any], status: Mapping[str, Any],
                  previous: Mapping[str, Any] | None = None,
                  *, expected: Mapping[str, Any] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """Validate the gateway's session and telemetry against the native spawn receipt, if any.

    Session and status are separate observations. They must agree on source,
    generation and health. Each stream must advance in both observations on
    the next poll, without assuming the two requests sampled the same frame.
    """
    if not isinstance(session, Mapping) or not isinstance(status, Mapping):
        return None, "invalid_session_or_status"
    source = session.get("source")
    if session.get("engine") != "carla" or session.get("connected") is not True or not isinstance(source, Mapping):
        return None, "ego_session_not_connected"
    world, ego, camera = source.get("worldId"), source.get("egoId"), source.get("cameraId")
    if not isinstance(world, str) or not world or not _integer(ego) or not _integer(camera):
        return None, "ego_session_not_connected"
    if status.get("connected") is not True:
        return None, "ego_status_not_connected"
    vehicle = status.get("ego")
    if not isinstance(vehicle, Mapping) or not _integer(vehicle.get("id")) or vehicle["id"] != ego:
        return None, "ego_identity_mismatch"
    if str(status.get("world_id", world)) != world:
        return None, "world_identity_mismatch"
    geometry = status.get("camera_geometry")
    if isinstance(geometry, Mapping) and (geometry.get("camera_id") != camera or geometry.get("parent_actor_id") != ego):
        return None, "camera_mount_mismatch"
    telemetry = status.get("sensor_telemetry")
    rows = telemetry.get("sensors") if isinstance(telemetry, Mapping) else None
    if not isinstance(rows, Mapping):
        return None, "sensor_telemetry_missing"
    if not isinstance(session.get("sensors"), list):
        return None, "session_sensors_missing"
    channels = {}
    for item in session["sensors"]:
        if not isinstance(item, Mapping) or not isinstance(item.get("kind"), str):
            return None, "invalid_session_sensor"
        kind = item["kind"]
        if kind in channels:
            return None, f"{kind}_session_duplicate"
        channels[kind] = item
    if expected is not None and (not isinstance(expected, Mapping) or "camera" not in expected
                                 or set(expected).difference(_TELEMETRY_KINDS, ("collision",))):
        return None, "invalid_expected_sensors"

    platform = status.get("platform")
    configs = platform.get("sensors", []) if isinstance(platform, Mapping) else []
    if not isinstance(configs, list):
        return None, "invalid_sensor_configuration"
    enabled = {}
    for config in configs:
        if not isinstance(config, Mapping) or config.get("sensor_type") not in _TELEMETRY_KINDS:
            continue
        kind = config["sensor_type"]
        if kind in enabled or type(config.get("enabled", True)) is not bool:
            return None, "invalid_sensor_configuration"
        enabled[kind] = config.get("enabled", True)

    report = {"worldId": world, "egoId": ego, "cameraId": camera, "gatewayId": session.get("gatewayId"),
              "source": dict(source), "sensors": {}}
    if previous is not None and (not isinstance(previous, Mapping) or previous.get("source") != source
                                 or previous.get("gatewayId") != report["gatewayId"]
                                 or not isinstance(previous.get("sensors"), Mapping)):
        return None, "sensor_source_changed"
    seen = {ego}
    for kind in _TELEMETRY_KINDS:
        row, channel = rows.get(kind), channels.get(kind)
        if not isinstance(row, Mapping):
            return None, f"{kind}_missing"
        if channel is None:
            return None, f"{kind}_session_missing"
        if (kind != "camera" and enabled.get(kind, False) is False and (expected is None or kind not in expected)
                and channel.get("status") == row.get("status") == "disabled"):
            continue
        if enabled.get(kind, True) is False or channel.get("status") != "live" or row.get("status") != "live":
            return None, f"{kind}_not_live"
        sensor, generation = row.get("sensor_id"), row.get("generation")
        if row.get("source") != "carla" or not _integer(row.get("parent_id")) or row["parent_id"] != ego:
            return None, f"{kind}_source_mismatch"
        if not _integer(sensor) or not _integer(generation) or sensor in seen or (kind == "camera" and sensor != camera):
            return None, f"{kind}_identity_mismatch"
        seen.add(sensor)
        if any(not _integer(channel.get(key)) or channel[key] != value
               for key, value in (("sensorId", sensor), ("parentId", ego), ("generation", generation))):
            return None, f"{kind}_session_mismatch"
        if expected is not None:
            receipt = expected.get(kind)
            if not isinstance(receipt, Mapping) or not _integer(receipt.get("id")) or not _integer(receipt.get("parentId")):
                return None, f"{kind}_invalid_receipt"
            if receipt["id"] != sensor or receipt["parentId"] != ego:
                return None, f"{kind}_receipt_mismatch"
        if (not _integer(row.get("frame")) or not _integer(channel.get("frame"))
                or not _finite(row.get("age_ms")) or row["age_ms"] < 0
                or not _finite(channel.get("ageMs")) or channel["ageMs"] < 0):
            return None, f"{kind}_frame_missing"
        timing = row.get("timing")
        if isinstance(timing, Mapping):
            for name in ("delayed_after_ms", "stale_after_ms"):
                limit = timing.get(name)
                if limit is not None and (not _finite(limit) or max(row["age_ms"], channel["ageMs"]) >= limit):
                    return None, f"{kind}_not_live"
        if not _measurement_valid(kind, row.get("values")):
            return None, f"{kind}_measurement_invalid"
        if previous is not None:
            old = previous["sensors"].get(kind)
            if not isinstance(old, Mapping) or old.get("sensorId") != sensor or old.get("generation") != generation:
                return None, f"{kind}_source_changed"
            if (not _integer(old.get("frame")) or row["frame"] <= old["frame"]
                    or not _integer(old.get("sessionFrame")) or channel["frame"] <= old["sessionFrame"]):
                return None, f"{kind}_frame_not_advanced"
        report["sensors"][kind] = {
            "sensorId": sensor, "parentId": ego, "generation": generation, "frame": row["frame"],
            "sessionFrame": channel["frame"], "ageMs": row["age_ms"],
            "pointCount": row["values"].get("point_count"), "detectionCount": row["values"].get("detection_count"),
        }
    if previous is not None and previous["sensors"].keys() != report["sensors"].keys():
        return None, "sensor_configuration_changed"
    return report, None
