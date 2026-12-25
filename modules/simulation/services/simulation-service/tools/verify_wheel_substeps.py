"""Check one offline Chaos export against an independently supplied capture identity.

0 = complete wheel records, 1 = invalid input, 2 = missing or inapplicable
measurements. No exit code certifies force units, road adhesion or a vehicle.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys


SCHEMA = "aw-hil.chaos-wheel-substeps/1"
MAX_BYTES = 32 * 1024 * 1024
HEADER = {"schemaVersion", "captureId", "worldId", "actorId", "stepCount", "steps"}
STEP = {"sequence", "startS", "dtS", "wheels"}
WHEEL = {"index", "contact", "materialPath", "pointCm", "fxRaw", "loadRaw",
         "surfaceFriction", "omegaRadS", "radiusCm", "groundSpeedCmS", "slipRatio"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        _require(key not in obj, f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _record(obj, fields, label):
    _require(isinstance(obj, dict) and obj.keys() == fields, f"{label}: unexpected or missing fields")


def _half_ulp32(seconds):
    # The simulator clock originates in binary32, even in a double JSON export.
    _require(0 <= seconds <= 3.4028234663852886e38, "invalid binary32 time")
    if not seconds:
        return 2.**-150
    return 2.**max(-150, math.frexp(seconds)[1] - 25)


def _check_wheel(wheel, index, sequence, counts):
    label = f"step {sequence} wheel {index}"
    _record(wheel, WHEEL, label)
    _require(type(wheel["index"]) is int and wheel["index"] == index, f"{label}: wheel order")
    contact, material, point = wheel["contact"], wheel["materialPath"], wheel["pointCm"]
    _require(type(contact) is bool, f"{label}: invalid contact")
    for key in ("fxRaw", "loadRaw", "surfaceFriction", "omegaRadS", "radiusCm", "groundSpeedCmS"):
        _require(_number(wheel[key]), f"{label}: invalid {key}")
    _require(wheel["radiusCm"] > 0 and wheel["surfaceFriction"] >= 0, f"{label}: radius or friction")
    speed, slip = wheel["groundSpeedCmS"], wheel["slipRatio"]
    if not contact:
        _require(material is point is slip is None, f"{label}: stale airborne data")
        counts["airborne"] += 1
        return

    counts["contact"] += 1
    if material is not None:
        _require(isinstance(material, str) and material.isprintable()
                 and re.fullmatch(r"/[^/\s]+(?:/[^/\s]+)+", material)
                 and ".." not in material, f"{label}: invalid material path")
    if point is not None:
        _require(isinstance(point, list) and len(point) == 3 and all(map(_number, point)),
                 f"{label}: invalid contact point")
    counts["missingMaterial"] += material is None
    counts["missingPoint"] += point is None
    counts["nonpositiveLoad"] += wheel["loadRaw"] <= 0
    if abs(speed) < 100.:
        _require(slip is None, f"{label}: low-speed slip must be null")
        counts["lowSpeed"] += 1
    elif slip is None:
        counts["missingSlip"] += 1
    else:
        expected = (wheel["omegaRadS"] * wheel["radiusCm"] - speed) / abs(speed)
        _require(_number(slip) and math.isclose(slip, expected, rel_tol=5e-7, abs_tol=5e-7),
                 f"{label}: inconsistent slip ratio")
        counts["validSlip"] += 1
        if material is not None and point is not None and wheel["loadRaw"] > 0:
            counts["complete"] += 1


def verify(path: Path, *, capture_id: str, world_id: str, actor_id: int, steps: int) -> dict:
    _require(isinstance(capture_id, str) and re.fullmatch(r"[0-9a-f]{32}", capture_id),
             "invalid capture ID")
    _require(isinstance(world_id, str) and re.fullmatch(r"0|[1-9][0-9]{0,19}", world_id)
             and int(world_id) < 2**64, "invalid world ID")
    _require(type(actor_id) is int and 0 < actor_id < 2**32, "invalid actor ID")
    _require(type(steps) is int and 2 <= steps <= 4096, "expected 2 to 4096 steps")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    _require(len(raw) <= MAX_BYTES, "wheel substep file too large")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    _record(data, HEADER, "header")
    _require(data["schemaVersion"] == SCHEMA, "unsupported schema version")
    _require(data["captureId"] == capture_id and data["worldId"] == world_id
             and type(data["actorId"]) is int and data["actorId"] == actor_id, "capture identity mismatch")
    _require(type(data["stepCount"]) is int and data["stepCount"] == steps
             and isinstance(data["steps"], list) and len(data["steps"]) == steps, "step count mismatch")

    counts = dict(contact=0, airborne=0, missingMaterial=0, missingPoint=0, nonpositiveLoad=0,
                  lowSpeed=0, missingSlip=0, validSlip=0, complete=0)
    for seq, step in enumerate(data["steps"]):
        label = f"step {seq}"
        _record(step, STEP, label)
        _require(type(step["sequence"]) is int and step["sequence"] == seq, f"{label}: sequence mismatch")
        start, dt = step["startS"], step["dtS"]
        _require(_number(start) and _number(dt) and start >= 0 and dt > 0, f"{label}: invalid clock")
        error, dt_error = _half_ulp32(start), _half_ulp32(dt)
        # Intersect the possible clock ranges at each boundary. A local
        # tolerance alone could hide a small but systematic drift on every step.
        lower, upper = start - error, start + error
        if seq:
            _require(start > previous and error * 4 < previous_dt, f"{label}: clock order or precision")
            lower, upper = max(lower, earliest), min(upper, latest)
            _require(lower <= upper, f"{label}: discontinuous clock")
        _require(error * 4 < dt and dt_error * 4 < dt, f"{label}: insufficient clock precision")
        earliest, latest = lower + dt - dt_error, upper + dt + dt_error
        previous, previous_dt = start, dt
        wheels = step["wheels"]
        _require(isinstance(wheels, list) and len(wheels) == 4, f"{label}: expected four wheels")
        for index, wheel in enumerate(wheels):
            _check_wheel(wheel, index, seq, counts)

    return {"status": "complete" if counts["complete"] == steps * 4 else "incomplete",
            "physicsVerified": False, "forceUnitsVerified": False, "sha256": hashlib.sha256(raw).hexdigest(),
            "captureId": capture_id, "worldId": world_id, "actorId": actor_id, "stepCount": steps,
            "startS": data["steps"][0]["startS"], "endExclusiveS": previous + previous_dt,
            "wheelSamples": counts}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)  # Exit 2 is reserved for incomplete measurements.


def main(argv=None):
    parser = _Parser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture-id", required=True)
    parser.add_argument("--world-id", required=True)
    parser.add_argument("--actor-id", type=int, required=True)
    parser.add_argument("--steps", type=int, required=True)
    try:
        report = verify(**vars(parser.parse_args(argv)))
        print(json.dumps(report, allow_nan=False))
        return 0 if report["status"] == "complete" else 2
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        print(f"invalid wheel substeps: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
