"""Run, source, packet and receipt invariants, independent of HTTP and storage."""
import re

from cluster_runtime.raw import FORMATS
from cluster_runtime.raw_contracts import (
    MAX_METADATA_BYTES, MAX_SAMPLE_BYTES, RAW_SENSOR_KINDS,
    RawPacket, canonical_uuid, encode_json, valid_frame, valid_seconds,
)
from cluster_runtime.transport import strict_json


_IDENTITY = {"kind", "sensorId", "parentId", "generation"}


def encoded(value, limit):
    try:
        body = encode_json(value)
    except (TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("Invalid archive JSON") from exc
    if len(body) > limit:
        raise ValueError("Archive JSON exceeds its size limit")
    return body


def reserve_bytes(value):
    if type(value) is not int or value < 0:
        raise ValueError("Invalid archive disk reserve")
    return value


def validate_binding(binding, start, sensors):
    if (type(binding) is not dict or set(binding) != {"runId", "gatewayId", "recordId", "source"}
            or not valid_frame(start) or type(sensors) is not list or len(sensors) > len(RAW_SENSOR_KINDS)):
        raise ValueError("Invalid archive binding")
    for key in ("runId", "gatewayId", "recordId"):
        canonical_uuid(binding[key])
    source = binding["source"]
    if (type(source) is not dict or type(source.get("worldId")) is not str
            or not re.fullmatch(r"0|[1-9][0-9]{0,19}", source["worldId"])
            or int(source["worldId"]) >= 2**64 or not valid_frame(source.get("egoId"))
            or "cameraId" not in source or source["cameraId"] is not None and not valid_frame(source["cameraId"])):
        raise ValueError("Invalid native world or vehicle")
    encoded(binding, 65536)
    kinds = {}
    for row in sensors:
        if (type(row) is not dict or set(row) != _IDENTITY | {"everyFrame"}
                or row["kind"] not in RAW_SENSOR_KINDS or row["kind"] in kinds
                or type(row["everyFrame"]) is not bool
                or not all(valid_frame(row[key]) for key in ("sensorId", "parentId", "generation"))
                or row["parentId"] != source["egoId"]
                or row["kind"] == "camera" and row["sensorId"] != source["cameraId"]):
            raise ValueError("Invalid or duplicate bound sensor")
        kinds[row["kind"]] = row.copy()
    return kinds


def metadata_for(packet):
    if (not isinstance(packet, RawPacket) or packet.kind not in RAW_SENSOR_KINDS
            or not valid_frame(packet.frame) or not valid_seconds(packet.timestamp)
            or type(packet.metadata) is not bytes or not 0 < len(packet.metadata) <= MAX_METADATA_BYTES
            or type(packet.data) is not bytes or len(packet.data) > MAX_SAMPLE_BYTES):
        raise ValueError("Invalid v1 packet")
    metadata = strict_json(packet.metadata)
    if type(metadata) is not dict or metadata.get("format") != FORMATS[packet.kind]:
        raise ValueError("Invalid packet metadata")
    encoded(metadata, MAX_METADATA_BYTES)
    size = len(packet.data)
    camera = packet.kind == "camera"
    if size % (4 if camera else 16) or camera and not size:
        raise ValueError("Invalid native payload size")
    if camera and ("width" in metadata or "height" in metadata):
        width, height = metadata.get("width"), metadata.get("height")
        if (type(width) is not int or type(height) is not int or width <= 0 or height <= 0
                or width * height * 4 != size):
            raise ValueError("Invalid native image dimensions")
    return metadata


def check_manifest(run, doc):
    # validate_manifest has already checked v1 structure, coverage and ordering.
    if set(doc) != set(run.binding) | {"schemaVersion", "startFrame", "endFrame", "sensors", "status"}:
        raise ValueError("Unexpected manifest fields")
    binding = {key: doc[key] for key in run.binding}
    if doc["startFrame"] != run.start or encode_json(binding) != encode_json(run.binding):
        raise ValueError("Run binding mismatch")
    diagnostic = doc["status"] == "failed"
    if run.fault and not diagnostic:
        raise ValueError("A storage fault requires a failed manifest")
    rows = doc["sensors"]
    if [row["kind"] for row in rows] != sorted(run.sensors):
        raise ValueError("Sensor list differs from binding")
    included = 0
    for row in rows:
        kind = row["kind"]
        sensor = run.sensors[kind]
        if (set(row) != _IDENTITY | {"samples", "missingCount", "missingFrameRanges", "droppedCount"}
                or any(row[key] != sensor[key] for key in _IDENTITY)
                or (row["missingCount"] is not None) != sensor["everyFrame"]):
            raise ValueError("Sensor identity or sampling mode differs from binding")
        for sample in row["samples"]:
            receipt = run.receipts.get((kind, sample["frame"]))
            if receipt is None or encode_json(sample) != encode_json(receipt):
                raise ValueError("Sample does not match a durable receipt")
        included += len(row["samples"])
    # A failed upload may lose the response after fsync. Such a record may
    # omit receipts, but must never claim a sample the service did not store.
    if not diagnostic and included != sum(row is not None for row in run.receipts.values()):
        raise ValueError("Manifest omits a durable receipt")
