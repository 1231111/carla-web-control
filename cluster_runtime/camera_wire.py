"""Single-frame I1 camera contract. The only image inputs are BGRA sensor bytes."""
from __future__ import annotations

import json
import math
import struct
import time
import uuid

from .camera_profiles import get_model_profile
from .transport import strict_json

READY_PATH = "/internal/v1/camera/ready"
INFER_PATH = "/internal/v1/camera/infer"
MEDIA_TYPE = "application/octet-stream"
_RAW = 64 * 1024 * 1024
_JPEG = 8 * 1024 * 1024
_HEADER = 65536
MAX_REQUEST_BYTES = 4 + _HEADER + _RAW
MAX_RESULT_BYTES = 4 + _HEADER + _JPEG


def _require(condition):
    if not condition:
        raise ValueError("Invalid camera packet or mismatched frame")


def _number(value):
    return type(value) in (float, int) and abs(value) < 1e308 and math.isfinite(value)


def _pack(header, payload):
    data = json.dumps(header, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()
    _require(0 < len(data) <= _HEADER)
    return struct.pack("!I", len(data)) + data + payload


def _unpack(data, limit):
    _require(4 < len(data) <= limit)
    length, = struct.unpack_from("!I", data)
    _require(0 < length <= _HEADER and 4 + length < len(data))
    head = strict_json(data[4:4+length])
    _require(type(head) is dict and type(head.get("payload_bytes")) is int)
    _require(head["payload_bytes"] == len(data) - 4 - length)
    return head, memoryview(data)[4+length:]


def _identity(head, *, reply=False):
    request_id = head.get("request_id")
    _require(type(request_id) is str and str(uuid.UUID(request_id)) == request_id)
    source = head.get("source")
    _require(type(source) in (list, tuple) and len(source) in (3, 4))
    _require(all(type(v) is int for v in source[:3]) and (len(source) == 3 or type(source[3]) is bool))
    frame = head.get("image_frame" if reply else "frame")
    _require(type(frame) is int and frame >= 0)
    _require(type(head.get("geometry_version")) is int and head["geometry_version"] >= 0)
    _require("measurement_time" in head and (head["measurement_time"] is None or _number(head["measurement_time"])))
    _require(_number(head.get("submitted_at")))
    profile = head.get("model_profile")
    _require(type(profile) is dict)
    expected = get_model_profile(profile.get("model_id")).metadata(intra_op_threads=profile.get("intra_op_threads"))
    _require(profile == expected)
    width, height = (head.get("image_width"), head.get("image_height")) if reply else (head.get("width"), head.get("height"))
    _require(type(width) is int and type(height) is int and width > 0 and height > 0 and width * height * 4 <= _RAW)
    return width, height


def decode_request(data):
    head, raw = _unpack(data, MAX_REQUEST_BYTES)
    width, height = _identity(head)
    _require(len(raw) == width * height * 4)
    geometry = head.get("ego_exclusion")
    if geometry is not None:
        _require(type(geometry) is dict and geometry.get("source") == head["source"])
        if geometry.get("status") == "ready":
            polygon, box = geometry.get("polygon"), geometry.get("bbox")
            _require(type(polygon) is list and 3 <= len(polygon) <= 32 and
                     all(type(p) is list and len(p) == 2 and all(map(_number, p)) for p in polygon))
            _require(type(box) is list and len(box) == 4 and all(map(_number, box)))
    return head, raw


def _validate_result(head, preview):
    width, height = _identity(head, reply=True)
    _require(head.get("type") == "result" and 0 < len(preview) <= _JPEG)
    _require(head.get("payload_bytes") == len(preview) and head.get("preview_width") == width
             and head.get("preview_height") == height)
    _require(preview[:2] == b"\xff\xd8" and preview[-2:] == b"\xff\xd9")
    _require(_number(head.get("inference_ms")) and head["inference_ms"] >= 0)
    boxes = head.get("detections")
    _require(type(boxes) is list and len(boxes) <= 100)
    for item in boxes:
        _require(type(item) is dict and _number(item.get("confidence")) and 0 <= item["confidence"] <= 1)
        _require(type(item.get("label")) is str and item.get("distance_m") is None)
        box = item.get("bbox")
        _require(type(box) is list and len(box) == 4 and all(map(_number, box)))
        _require(0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height)


def encode_result(head, preview):
    _validate_result(head, preview)
    return _pack(head, preview)


def check_ready(endpoint):
    deadline = time.monotonic() + 20.
    endpoint.verify("algorithm-runtime", timeout=1.5)
    return endpoint.json("GET", READY_PATH, timeout=deadline - time.monotonic())


def infer_remote(endpoint, profile, header, raw):
    deadline = time.monotonic() + 10.
    request = {**header, "request_id": str(uuid.uuid4()), "model_profile": profile}
    _identity(request)
    _require(len(raw) == request["payload_bytes"] == request["width"] * request["height"] * 4)
    data = _pack(request, raw)
    result = endpoint.request("POST", INFER_PATH, data, timeout=deadline - time.monotonic(),
                              max_bytes=MAX_RESULT_BYTES, headers={"Content-Type": MEDIA_TYPE}, accept=MEDIA_TYPE)
    head, preview = _unpack(result, MAX_RESULT_BYTES)
    _validate_result(head, preview)
    for key in ("request_id", "model_profile", "measurement_time", "submitted_at", "geometry_version"):
        _require(head[key] == request[key])
    _require(tuple(head["source"]) == tuple(header["source"]) and head["image_frame"] == header["frame"]
             and head["image_width"] == header["width"] and head["image_height"] == header["height"])
    if time.monotonic() > deadline:
        raise TimeoutError("Camera response deadline elapsed")
    del head["request_id"], head["model_profile"]
    return head, bytes(preview)
