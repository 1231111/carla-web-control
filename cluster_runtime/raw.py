"""Canonical wire representation of the existing v1 raw sensor archive."""
import hashlib
import re

from .raw_contracts import (
    MAX_MANIFEST_BYTES, MAX_METADATA_BYTES, MAX_SAMPLE_BYTES, MAX_SAMPLES,
    PACKET_HEADER_MAX, PACKET_LENGTH, RAW_SENSOR_KINDS, RAW_SENSOR_SCHEMA,
    canonical_uuid, encode_json, valid_frame, valid_seconds,
)
from .transport import strict_json

FORMATS = {"camera": "carla-camera-bgra8", "lidar": "carla-lidar-xyzi-f32le",
           "radar": "carla-radar-velocity-azimuth-altitude-depth-f32le"}
MAX_PACKET = PACKET_LENGTH.size + PACKET_HEADER_MAX + MAX_SAMPLE_BYTES


def validate_row(row, kind, frame):
    if (kind not in RAW_SENSOR_KINDS or not valid_frame(frame) or type(row) is not dict
            or set(row) != {"frame", "timestamp", "bytes", "metadata", "sha256"}
            or not valid_frame(row["frame"]) or row["frame"] != frame
            or not valid_seconds(row["timestamp"]) or type(row["sha256"]) is not str
            or not re.fullmatch("[0-9a-f]{64}", row["sha256"])):
        raise ValueError("Invalid sample identity or digest")
    meta, size = row["metadata"], row["bytes"]
    if (type(meta) is not dict or meta.get("format") != FORMATS[kind]
            or len(encode_json(meta)) > MAX_METADATA_BYTES or type(size) is not int
            or not 0 <= size <= MAX_SAMPLE_BYTES or size % (4 if kind == "camera" else 16)):
        raise ValueError("Invalid sample format or size")
    if kind == "camera":
        if not size:
            raise ValueError("Empty camera sample")
        if "width" in meta or "height" in meta:
            w, h = meta.get("width"), meta.get("height")
            if type(w) is not int or type(h) is not int or min(w, h) <= 0 or w * h * 4 != size:
                raise ValueError("Invalid BGRA dimensions")
    return row


def encode_packet(row, payload):
    header = encode_json(row)
    if len(header) > PACKET_HEADER_MAX or len(payload) != row["bytes"]:
        raise ValueError("Invalid packet length")
    return PACKET_LENGTH.pack(len(header)) + header + payload


def decode_packet(data, kind, frame):
    if not PACKET_LENGTH.size < len(data) <= MAX_PACKET:
        raise ValueError("Invalid packet length")
    size, = PACKET_LENGTH.unpack_from(data)
    start = PACKET_LENGTH.size + size
    if not 0 < size <= PACKET_HEADER_MAX or start > len(data):
        raise ValueError("Invalid packet header")
    row = validate_row(strict_json(data[PACKET_LENGTH.size:start]), kind, frame)
    payload = data[start:]
    if len(payload) != row["bytes"] or hashlib.sha256(payload).hexdigest() != row["sha256"]:
        raise ValueError("Corrupt raw packet")
    return row, payload


def validate_manifest(document, run_id):
    if (type(document) is not dict or document.get("runId") != canonical_uuid(run_id)
            or document.get("schemaVersion") != RAW_SENSOR_SCHEMA
            or document.get("status") not in ("complete", "partial", "failed")
            or len(encode_json(document)) > MAX_MANIFEST_BYTES):
        raise ValueError("Invalid raw manifest")
    for key in ("recordId", "gatewayId"):
        canonical_uuid(document.get(key))
    start, end = document.get("startFrame"), document.get("endFrame")
    source, sensors = document.get("source"), document.get("sensors")
    if (not valid_frame(start) or not valid_frame(end) or start > end
            or type(source) is not dict or not valid_frame(source.get("egoId"))
            or type(source.get("worldId")) is not str or not re.fullmatch("[0-9]{1,20}", source["worldId"])
            or int(source["worldId"]) >= 2**64 or type(sensors) is not list
            or len(sensors) > len(RAW_SENSOR_KINDS)):
        raise ValueError("Invalid raw frame range or source")
    seen, count, total = set(), 0, 0
    complete = bool(sensors and end > start)
    for sensor in sensors:
        if type(sensor) is not dict or type(sensor.get("samples")) is not list:
            raise ValueError("Invalid sensor manifest")
        kind = sensor.get("kind")
        if (kind not in RAW_SENSOR_KINDS or kind in seen
                or not all(valid_frame(sensor.get(k)) for k in ("parentId", "generation", "sensorId", "droppedCount"))
                or sensor["parentId"] != source["egoId"]
                or kind == "camera" and sensor["sensorId"] != source.get("cameraId")):
            raise ValueError("Sensor binding mismatch")
        seen.add(kind)
        previous, gaps = start, []
        for row in sensor["samples"]:
            frame = row.get("frame") if type(row) is dict else None
            validate_row(row, kind, frame)
            if not previous < frame <= end:
                raise ValueError("Unordered or unconfirmed sample")
            if frame > previous + 1:
                gaps.append([previous + 1, frame - 1])
            previous = frame
            count += 1
            total += row["bytes"]
        if previous < end:
            gaps.append([previous + 1, end])
        missing = sensor.get("missingCount")
        if ("missingCount" not in sensor or "missingFrameRanges" not in sensor
                or missing is not None and (not valid_frame(missing) or missing != end - start - len(sensor["samples"]))
                or encode_json(sensor["missingFrameRanges"]) != encode_json(gaps if missing is not None else None)):
            raise ValueError("Invalid sample coverage")
        complete = complete and missing == 0 and not sensor["droppedCount"]
    if (count > MAX_SAMPLES or total > 1024**3 or document["status"] != "failed"
            and document["status"] != ("complete" if complete else "partial")):
        raise ValueError("Invalid archive status or capacity")
    return document
