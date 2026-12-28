"""Versioned six-object wire schemas. No runtime, storage or engine access.

World = East/North/Up; vehicle = Forward/Left/Up; lengths m, speed m/s,
angles rad. Bulk bytes belong to immutable references, never JSON arrays.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib
import json
import math
import re
from urllib.parse import urlsplit

EXAM_VERSION = "aw-hil.exam/1"
OBJECT_TYPES = ("perception", "localization", "planning", "control", "end_to_end", "cloud_control")
CLOUD_POLICY_VERSIONS = ("aw-hil.cooperative/1", "aw-hil.shared-conflict-reservation/1")
MAX_FRAME_BYTES = 256 * 1024
MAX_OBJECTS = 1024
MAX_TRAJECTORY = 1024
HEADER_FIELDS = {"contractVersion", "runId", "vehicleId", "frameId", "simTimeSec", "deadlineMs"}
COORDINATES = {"world": "east-north-up", "vehicle": "forward-left-up", "length": "m", "speed": "m/s", "angle": "rad"}
_ID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,159}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")

class ContractError(ValueError):
    def __init__(self, code, detail):
        self.code, self.detail = code, detail
        super().__init__(code + ": " + detail)

def fail(code, detail):
    raise ContractError(code, detail)

def number(value, low=-1e7, high=1e7, field="number"):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        fail("invalid_number", field)
    return value

def identifier(value, field="id"):
    if type(value) is not str or not _ID.fullmatch(value): fail("invalid_identity", field)
    return value

def keys(value, required, optional=(), field="object"):
    if type(value) is not dict or set(value) - set(required) - set(optional) or set(required) - set(value):
        fail("invalid_fields", field)
    return value

def bounded_json(value):
    try:
        raw = json.dumps(value, allow_nan=False, separators=(",", ":")).encode()
    except (ValueError, TypeError, RecursionError) as exc:
        fail("invalid_json", str(type(exc).__name__))
    if len(raw) > MAX_FRAME_BYTES: fail("frame_too_large", "bulk data must use references")
    return raw

def canonical_hash(value):
    bounded_json(value)
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def contract_for(object_type):
    if object_type not in OBJECT_TYPES: fail("unsupported_type", str(object_type))
    return object_type + "/1"

def no_ground_truth(value):
    if type(value) is dict:
        for key, item in value.items():
            normalized = str(key).replace("_", "").lower()
            if normalized.startswith(("groundtruth", "gt")) or normalized in {"truth", "truthobjects"}:
                fail("ground_truth_forbidden", str(key))
            if key in {"isGroundTruth", "groundTruth"} and item is not False:
                fail("ground_truth_forbidden", str(key))
            if key in {"source", "origin", "inputSource"} and type(item) is str and any(term in item.lower() for term in ("ground-truth", "ground_truth", "groundtruth")):
                fail("ground_truth_forbidden", str(key))
            no_ground_truth(item)
    elif type(value) is list:
        for item in value: no_ground_truth(item)

def validate_header(frame, expected_contract=None):
    if type(frame) is not dict or not HEADER_FIELDS <= frame.keys(): fail("invalid_header", "missing header fields")
    if expected_contract is not None and frame["contractVersion"] != expected_contract: fail("contract_version", expected_contract)
    if frame["contractVersion"] not in {contract_for(k) for k in OBJECT_TYPES}: fail("contract_version", "unsupported version")
    identifier(frame["runId"], "runId"); identifier(frame["vehicleId"], "vehicleId")
    if type(frame["frameId"]) is not int or not 0 <= frame["frameId"] <= 2**53-1: fail("invalid_frame", "frameId")
    number(frame["simTimeSec"], 0, 1e9, "simTimeSec")
    number(frame["deadlineMs"], .1, 30000, "deadlineMs")
    return frame

def vector(value, field="vector"):
    keys(value, {"x", "y", "z"}, field=field)
    for axis in ("x", "y", "z"): number(value[axis], field=field + "." + axis)
    return value

def pose(value):
    keys(value, {"positionM", "orientationRad"}, field="pose")
    vector(value["positionM"], "positionM"); vector(value["orientationRad"], "orientationRad")
    for axis in ("x", "y", "z"): number(value["orientationRad"][axis], -math.pi, math.pi, "orientationRad")
    return value

def binary_ref(value):
    keys(value, {"uri", "bytes", "sha256", "encoding"}, {"mediaType"}, field="binary reference")
    if (type(value["uri"]) is not str or not 1 <= len(value["uri"]) <= 2048
            or any(c in value["uri"] for c in ("\\", "\x00", "\n", "\r"))): fail("invalid_reference", "ref")
    url = urlsplit(value["uri"])
    if url.scheme not in {"https", "artifact", "urn"} or url.username or url.password or url.fragment:
        fail("invalid_reference", "expected immutable artifact/urn/https reference without credentials")
    if type(value["bytes"]) is not int or not 0 <= value["bytes"] <= 2**40: fail("invalid_reference", "bytes")
    if type(value["sha256"]) is not str or not _SHA.fullmatch(value["sha256"]): fail("invalid_reference", "sha256")
    if type(value["encoding"]) is not str or not 1 <= len(value["encoding"]) <= 128: fail("invalid_reference", "encoding")
    return value

def objects(value):
    if type(value) is not list or len(value) > MAX_OBJECTS: fail("invalid_objects", "objects")
    seen = set()
    for row in value:
        keys(row, {"id", "category", "confidence", "positionM", "dimensionsM", "headingRad", "velocityMps"}, field="object")
        identifier(row["id"])
        if row["id"] in seen: fail("duplicate_object", row["id"])
        seen.add(row["id"]); identifier(row["category"], "category")
        number(row["confidence"], 0, 1, "confidence")
        vector(row["positionM"]); vector(row["velocityMps"]); vector(row["dimensionsM"])
        if any(v <= 0 for v in row["dimensionsM"].values()): fail("invalid_dimensions", row["id"])
        number(row["headingRad"], -math.pi, math.pi, "headingRad")
    return value

def trajectory(value):
    if type(value) is not list or not 1 <= len(value) <= MAX_TRAJECTORY: fail("invalid_trajectory", "trajectory")
    last = -1
    for point in value:
        keys(point, {"timeSec", "positionM", "headingRad", "speedMps"}, field="trajectory point")
        number(point["timeSec"], 0, 3600, "timeSec")
        if point["timeSec"] <= last: fail("invalid_trajectory", "times must increase")
        last = point["timeSec"]; vector(point["positionM"])
        number(point["headingRad"], -math.pi, math.pi, "headingRad"); number(point["speedMps"], 0, 150, "speedMps")
    return value

def control(value):
    keys(value, {"throttle", "brake", "steer"}, field="control")
    number(value["throttle"], 0, 1, "throttle"); number(value["brake"], 0, 1, "brake"); number(value["steer"], -1, 1, "steer")
    if value["throttle"] > 0 and value["brake"] > 0: fail("invalid_control", "simultaneous throttle and brake")
    return value

def validate_input_frame(frame, object_type, selected_inputs):
    from .input_catalog import validate_selected_inputs, validate_input_value
    keys(frame, HEADER_FIELDS | {"inputs"}, field="input frame")
    validate_header(frame, contract_for(object_type)); no_ground_truth(frame); bounded_json(frame)
    selected = validate_selected_inputs(object_type, selected_inputs)
    if type(frame["inputs"]) is not dict: fail("invalid_inputs", "inputs")
    allowed = {row["inputId"] for row in selected}
    if set(frame["inputs"]) - allowed: fail("unselected_input", "only frozen selected inputs may be sent")
    missing = {row["inputId"] for row in selected if row["required"]} - frame["inputs"].keys()
    if missing: fail("missing_input", ",".join(sorted(missing)))
    for input_id, value in frame["inputs"].items(): validate_input_value(input_id, value, frame)
    return deepcopy(frame)

def output_header(request, object_type, status="ok", reason=""):
    return {**{k: request[k] for k in HEADER_FIELDS}, "contractVersion": contract_for(object_type), "type": object_type, "status": status, "reason": reason}

def safe_stop(request, reason):
    """Runtime safety receipt, deliberately distinct from a candidate reply."""
    return {"contractVersion": EXAM_VERSION, "runId": request["runId"], "vehicleId": request["vehicleId"], "frameId": request["frameId"],
            "simTimeSec": request["simTimeSec"], "status": "safe-stop", "reason": reason, "control": {"throttle": 0., "brake": 1., "steer": 0.}}

def validate_output(reply, request, object_type, output_mode=None):
    base = HEADER_FIELDS | {"type", "status", "reason"}
    payload = {"perception": {"objects"}, "localization": {"pose", "velocityMps", "confidence"},
               "planning": {"behavior", "trajectory", "targetSpeedMps"}, "control": {"control"},
               "cloud_control": {"commands"}, "end_to_end": {"control"} if output_mode == "control" else {"trajectory", "targetSpeedMps"}}[object_type]
    keys(reply, base, payload, field="output frame"); validate_header(reply, contract_for(object_type)); bounded_json(reply); no_ground_truth(reply)
    for key in ("runId", "vehicleId", "frameId", "simTimeSec"):
        if reply[key] != request[key]: fail("frame_mismatch", key)
    if reply["deadlineMs"] != request["deadlineMs"] or reply["type"] != object_type: fail("frame_mismatch", "type/deadline")
    if reply["status"] not in {"ok", "rejected"} or type(reply["reason"]) is not str or len(reply["reason"]) > 1024:
        fail("invalid_status", "status/reason")
    if reply["status"] == "rejected":
        if not reply["reason"]: fail("invalid_status", "rejection reason required")
        if set(reply) - base: fail("invalid_fields", "rejected algorithm must not emit actionable payload")
        return deepcopy(reply)
    if set(reply) != base | payload: fail("invalid_fields", "missing type output")
    if object_type == "perception": objects(reply["objects"])
    elif object_type == "localization": pose(reply["pose"]); vector(reply["velocityMps"]); number(reply["confidence"], 0, 1)
    elif object_type == "planning" or object_type == "end_to_end" and output_mode == "trajectory":
        trajectory(reply["trajectory"]); number(reply["targetSpeedMps"], 0, 150)
        if object_type == "planning": identifier(reply["behavior"], "behavior")
    elif object_type in {"control", "end_to_end"}: control(reply["control"])
    else:
        commands = reply["commands"]
        if type(commands) is not list or len(commands) != 4: fail("invalid_cloud_commands", "four vehicle commands required")
        seen = set()
        for row in commands:
            keys(row, {"vehicleId", "action", "targetSpeedMps", "targetLane", "priority", "validUntilFrame"}, field="cloud command")
            identifier(row["vehicleId"])
            if row["vehicleId"] in seen: fail("invalid_cloud_commands", "duplicate vehicle")
            seen.add(row["vehicleId"])
            if row["action"] not in {"proceed", "yield", "stop", "change-lane"}: fail("invalid_cloud_commands", "action")
            number(row["targetSpeedMps"], 0, 60)
            if type(row["priority"]) is not int or not 0 <= row["priority"] <= 255: fail("invalid_cloud_commands", "priority")
            if row["targetLane"] is not None: identifier(row["targetLane"], "targetLane")
            if type(row["validUntilFrame"]) is not int or not request["frameId"] <= row["validUntilFrame"] <= request["frameId"] + 1000: fail("invalid_cloud_commands", "validUntilFrame")
        supplied = {v["vehicleId"] for v in request.get("inputs", {}).get("cloud_bsm", {}).get("data", {}).get("vehicles", [])}
        if supplied and seen != supplied: fail("invalid_cloud_commands", "vehicle set differs from input")
    return deepcopy(reply)
