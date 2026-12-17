"""Validate native parameter receipts across Run, restart and report boundaries."""
import math

from .dynamics_contract import DYNAMICS_SCHEMA, effective_params, matches, parameter_names, validate_profile
from .simulation_snapshot import dynamics_resource


def _validate_params(config, row, applied, before, phase):
    profile = config["nativePhysics"]
    params = effective_params(profile)
    names = row["paramsApplied"]
    readback = row["readbackParams"]
    if row["dynamicsSchemaVersion"] != profile["schemaVersion"]:
        raise ValueError("native dynamics schema mismatch")
    if profile["schemaVersion"] == DYNAMICS_SCHEMA:
        original = row["beforeParams"]
        if phase == "rolled-back" and not row["preparationFrames"]:
            # Unsupported SDK fields rejected before writing do not have native values.
            if original != {} or readback != {} or names != []:
                raise ValueError("unexpected pre-write rollback parameters")
            return
        if type(original) is not dict or set(original) != set(params):
            raise ValueError("missing native dynamics baseline")
        validate_profile({**config, "nativePhysics": {**profile, "params": original}})
        if ("massKg" in params and not matches(original["massKg"], before)
                or parameter_names(original) != parameter_names(params)):
            raise ValueError("native dynamics baseline differs from the frozen fields")
        if "wheels" in params and ([w["position"] for w in original["wheels"]]
                                    != [w["position"] for w in params["wheels"]]):
            raise ValueError("unexpected wheel order in dynamics baseline")
        if "centerOfMassM" in params:
            if set(original["centerOfMassM"]) != {"x", "y", "z"}:
                raise ValueError("incomplete center of mass baseline")
            params["centerOfMassM"] = {**original["centerOfMassM"], **params["centerOfMassM"]}
        if phase == "restored" and (not isinstance(applied, dict) or applied.get("state") != "applied"
                                     or not matches(original, applied.get("beforeParams"))):
            raise ValueError("restore uses a different native dynamics baseline")
    else:
        original = {"massKg": before}
    if (type(names) is not list or not all(type(k) is str for k in names)
            or len(names) != len(set(names)) or set(names) != parameter_names(params)
            or not matches(readback, params if phase == "applied" else original)):
        raise ValueError("native dynamics readback differs from the bound parameters")


def _measurement(value):
    return type(value) in (int, float) and 0 <= value < 2**53 and math.isfinite(value)


def validate_receipt(resource, before, row, phase, *, applied=None):
    """Use the same strict evidence checks at the wire, recovery and replay boundaries."""
    profile = validate_profile(resource["value"])
    target = effective_params(profile).get("massKg", before)
    expected = {"resourceId": resource["id"], "resourceVersion": resource["version"],
                "resourceSha256": resource["sha256"], "blueprintId": profile["blueprintId"], "state": phase}
    fields = {*expected, "beforeMassKg", "targetMassKg", "readbackMassKg", "driftDetected", "preparationFrames"}
    extended = fields | {"dynamicsSchemaVersion", "paramsApplied", "readbackParams"}
    if profile["schemaVersion"] == DYNAMICS_SCHEMA:
        extended.add("beforeParams")
        allowed = (extended, extended | {"targetCarlaVersion", "carlaServerVersion"})
    else:
        allowed = (fields, extended,  # historical V1 mass-only receipts and newer V1 gateways
                   extended | {"targetCarlaVersion", "carlaServerVersion"})
    if (type(row) is not dict or set(row) not in allowed
            or any(type(row[k]) is not type(v) or row[k] != v for k, v in expected.items())
            or type(row["driftDetected"]) is not bool or phase == "applied" and row["driftDetected"]):
        raise ValueError("native dynamics receipt does not match the frozen resource")
    if not _measurement(before) or before <= 0:
        raise ValueError("invalid native mass baseline")
    for key, mass in (("beforeMassKg", before), ("targetMassKg", target),
                      ("readbackMassKg", target if phase == "applied" else before)):
        if not _measurement(row[key]) or row[key] <= 0 or not math.isclose(row[key], mass, rel_tol=1e-6):
            raise ValueError(f"unexpected native mass receipt {phase}.{key}")
    if "targetCarlaVersion" in row and (
            row["targetCarlaVersion"] != profile.get("targetCarlaVersion")
            or row["carlaServerVersion"] is not None
            and type(row["carlaServerVersion"]) is not str):
        raise ValueError("native dynamics receipt version does not match the frozen profile")
    if set(row) >= extended:
        _validate_params(resource["value"], row, applied, before, phase)
    frames = row["preparationFrames"]
    if phase == "rolled-back" and frames == []:
        return
    if type(frames) is not list or not 2 <= len(frames) <= (8 if phase == "rolled-back" else 4):
        raise ValueError("missing or excessive native preparation frames")
    for index, item in enumerate(frames):
        if (type(item) is not dict or set(item) != {"frame", "simulationTime", "readbackMassKg"}
                or type(item["frame"]) is not int or not _measurement(item["frame"])
                or not _measurement(item["simulationTime"])
                or not _measurement(item["readbackMassKg"]) or item["readbackMassKg"] <= 0
                or index and (item["frame"] != frames[index - 1]["frame"] + 1
                              or abs(item["simulationTime"] - frames[index - 1]["simulationTime"] - .05) > 1e-6)
                or index >= len(frames) - 2 and not math.isclose(item["readbackMassKg"], row["readbackMassKg"], rel_tol=1e-6)):
            raise ValueError("invalid native preparation frame evidence")


def validate_receipts(snapshot, receipts, *, start=None, end=None, traffic_cleanup=None):
    resource = dynamics_resource(snapshot) if snapshot else None
    if resource is None:
        if receipts is not None:
            raise ValueError("unbound dynamics evidence")
        return None
    if not isinstance(receipts, dict) or set(receipts) != {"initialize", "stop"}:
        raise ValueError("missing native dynamics application or restore evidence")
    original = snapshot["components"]["vehicle"]["value"]["physics"]["massKg"]
    for name, phase in (("initialize", "applied"), ("stop", "restored")):
        row = receipts[name]
        validate_receipt(resource, original, row, phase, applied=receipts["initialize"])
        frames = row["preparationFrames"]
        boundary = start if name == "initialize" else end
        if boundary is not None:
            offset = 0 if name == "initialize" else 1
            measured = frames[-1] if offset == 0 else frames[0]
            # Stop restores dynamics after traffic cleanup ticks, so the
            # first restore frame follows the cleanup frame, not end+1.
            expected_frame = boundary["frame"] + offset
            if name == "stop" and traffic_cleanup is not None:
                if type(traffic_cleanup.get("frame")) is not int:
                    raise ValueError("dynamics preparation clock conflicts with business frames")
                expected_frame = traffic_cleanup["frame"] + 1
                offset = expected_frame - boundary["frame"]
            if (not isinstance(boundary, dict) or type(boundary.get("frame")) is not int
                    or type(boundary.get("simulationTime")) not in (int, float)
                    or not 0 <= boundary["simulationTime"] < 2**53
                    or measured["frame"] != expected_frame
                    or abs(measured["simulationTime"] - boundary["simulationTime"] - offset * .05) > 1e-6):
                raise ValueError("dynamics preparation clock conflicts with business frames")
    return receipts


def validate_replay_dynamics(record):
    snapshot = record.get("simulationSnapshot")
    recording = record.get("recording")
    if not isinstance(recording, dict):
        if snapshot:
            raise ValueError("missing native recording")
        return
    receipts = recording.get("dynamicsReceipts")
    if receipts is not None and (not recording.get("start") or not recording.get("end")):
        raise ValueError("missing dynamics boundaries")
    validate_receipts(snapshot, receipts, start=recording.get("start"), end=recording.get("end"),
                      traffic_cleanup=recording.get("trafficCleanup"))
