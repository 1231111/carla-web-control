"""Validate native parameter receipts across Run, restart and report boundaries."""
import math

from .simulation_snapshot import dynamics_resource


def validate_receipts(snapshot, receipts, *, start=None, end=None):
    resource = dynamics_resource(snapshot) if snapshot else None
    if resource is None:
        if receipts is not None:
            raise ValueError("unbound dynamics evidence")
        return None
    if not isinstance(receipts, dict) or set(receipts) != {"initialize", "stop"}:
        raise ValueError("missing native mass application or restore evidence")
    profile = resource["value"]["nativePhysics"]
    vehicle = snapshot["components"]["vehicle"]["value"]
    original = vehicle["physics"]["massKg"]
    target = profile["massKg"]
    identifiers = {"resourceId": resource["id"], "resourceVersion": resource["version"],
                   "resourceSha256": resource["sha256"], "blueprintId": profile["blueprintId"]}
    for name, state, readback in (("initialize", "applied", target), ("stop", "restored", original)):
        row = receipts[name]
        if (not isinstance(row, dict) or set(row) != {*identifiers, "state", "driftDetected",
                "beforeMassKg", "targetMassKg", "readbackMassKg", "preparationFrames"}
                or any(type(row[k]) is not type(v) or row[k] != v for k, v in identifiers.items())
                or row["state"] != state or type(row["driftDetected"]) is not bool
                or (name == "initialize" and row["driftDetected"])):
            raise ValueError("native mass receipt does not match the frozen resource")
        for key, value in (("beforeMassKg", original), ("targetMassKg", target), ("readbackMassKg", readback)):
            if type(row[key]) not in (int, float) or not 0 < row[key] < 2**53 or not math.isclose(row[key], value, rel_tol=1e-6):
                raise ValueError(f"unexpected native mass receipt {name}.{key}")
        frames = row["preparationFrames"]
        if not isinstance(frames, list) or not 2 <= len(frames) <= 4:
            raise ValueError("missing or excessive native preparation frames")
        for index, item in enumerate(frames):
            if (not isinstance(item, dict) or set(item) != {"frame", "simulationTime", "readbackMassKg"}
                    or type(item["frame"]) is not int or not 0 <= item["frame"] < 2**53
                    or type(item["simulationTime"]) not in (int, float) or not 0 <= item["simulationTime"] < 2**53
                    or type(item["readbackMassKg"]) not in (int, float) or not 0 < item["readbackMassKg"] < 2**53
                    or index and (item["frame"] != frames[index - 1]["frame"] + 1
                                  or abs(item["simulationTime"] - frames[index - 1]["simulationTime"] - .05) > 1e-6)
                    or index >= len(frames) - 2 and not math.isclose(item["readbackMassKg"], readback, rel_tol=1e-6)):
                raise ValueError("invalid native preparation frame evidence")
        boundary = start if name == "initialize" else end
        if boundary is not None:
            offset = 0 if name == "initialize" else 1
            measured = frames[-1] if offset == 0 else frames[0]
            if (not isinstance(boundary, dict) or type(boundary.get("frame")) is not int
                    or type(boundary.get("simulationTime")) not in (int, float)
                    or not 0 <= boundary["simulationTime"] < 2**53
                    or measured["frame"] != boundary["frame"] + offset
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
    validate_receipts(snapshot, receipts, start=recording.get("start"), end=recording.get("end"))
