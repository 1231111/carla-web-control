"""Sensor parameter overrides: task-bound edits applied to native sensors.

Contract ``aw-hil.sensor-overrides/1``: a list of per-kind edits
``{kind, frequencyHz?, fovDeg?, rangeM?, noiseSigma?}``. Saving the task
respawns the native sensor with these blueprint attributes; Run
initialization verifies the live actor attributes against the frozen
overrides and returns a readback receipt. A mismatch fails initialization
honestly instead of silently running with stale parameters.
"""
from __future__ import annotations

import hashlib
import json
import math

SCHEMA = "aw-hil.sensor-overrides/1"
KINDS = ("camera", "lidar", "radar", "gnss", "imu")
_RANGES = {
    "frequencyHz": (0.1, 200.0),
    "fovDeg": (1.0, 360.0),
    "rangeM": (0.1, 500.0),
    "noiseSigma": (0.0, 5.0),
}
_NO_FOV_RANGE = ("gnss", "imu")


def validate_overrides(value):
    """Return the canonical override list or raise ValueError (Chinese)."""
    if value is None:
        return None
    if not isinstance(value, list) or not value or len(value) > len(KINDS):
        raise ValueError("传感器参数覆盖必须是非空列表，每种传感器最多一条")
    seen, result = set(), []
    for row in value:
        if not isinstance(row, dict) or set(row) - {"kind", *_RANGES} or "kind" not in row:
            raise ValueError("传感器参数覆盖每条只能含 kind 与 frequencyHz/fovDeg/rangeM/noiseSigma")
        kind = row["kind"]
        if kind not in KINDS or kind in seen:
            raise ValueError(f"传感器参数覆盖类型无效或重复：{kind}")
        seen.add(kind)
        edits = {key: row[key] for key in _RANGES if key in row}
        if not edits:
            raise ValueError(f"{kind} 传感器参数覆盖没有任何可修改参数")
        for key, number in edits.items():
            if kind in _NO_FOV_RANGE and key in ("fovDeg", "rangeM"):
                raise ValueError(f"{kind} 没有视场角/量程，不能覆盖 {key}")
            low, high = _RANGES[key]
            if type(number) not in (int, float) or not math.isfinite(number) or not low <= number <= high:
                raise ValueError(f"{kind}.{key} 必须在 [{low}, {high}] 内")
        result.append({"kind": kind, **{key: float(edits[key]) for key in sorted(edits)}})
    return sorted(result, key=lambda row: row["kind"])


def overrides_hash(value):
    canonical = validate_overrides(value)
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def expected_attributes(kind, edits):
    """Blueprint attribute values a respawned native sensor must read back."""
    expected = {}
    if "frequencyHz" in edits:
        if kind == "lidar":
            expected["rotation_frequency"] = edits["frequencyHz"]
        else:
            expected["sensor_tick"] = 1.0 / edits["frequencyHz"]
    if "fovDeg" in edits:
        expected["fov" if kind == "camera" else "horizontal_fov"] = edits["fovDeg"]
    if "rangeM" in edits and kind in ("lidar", "radar"):
        expected["range"] = edits["rangeM"]
    if "noiseSigma" in edits and kind == "lidar":
        expected["noise_stddev"] = edits["noiseSigma"]
    return expected


def verify_readback(sensors, value):
    """Compare live actor attributes with frozen overrides; return receipt rows.

    ``sensors`` maps kind -> actor with an ``attributes`` dict of strings.
    Raises ValueError listing every mismatch; never fabricates a pass.
    """
    canonical = validate_overrides(value)
    rows, problems = [], []
    for row in canonical:
        kind = row["kind"]
        actor = sensors.get(kind) if isinstance(sensors, dict) else None
        attrs = getattr(actor, "attributes", None) if actor is not None else None
        if not isinstance(attrs, dict):
            problems.append(f"{kind} 传感器未挂载，无法回读")
            continue
        readback = {}
        for attr, target in expected_attributes(kind, row).items():
            raw = attrs.get(attr)
            try:
                actual = float(raw)
            except (TypeError, ValueError):
                problems.append(f"{kind}.{attr} 回读缺失（目标 {target}）")
                continue
            readback[attr] = actual
            if abs(actual - target) > max(1e-6, abs(target) * 0.01):
                problems.append(f"{kind}.{attr} 回读 {actual} 与目标 {target} 不一致")
        # Camera range / radar noise have no native blueprint attribute:
        # they stay recorded in the task, labeled not-applied, never faked.
        not_applied = [key for key in row if key != "kind" and not any(
            key == "frequencyHz" and attr in ("sensor_tick", "rotation_frequency")
            or key == "fovDeg" and attr in ("fov", "horizontal_fov")
            or key == "rangeM" and attr == "range"
            or key == "noiseSigma" and attr == "noise_stddev"
            for attr in expected_attributes(kind, row))]
        rows.append({"kind": kind, "target": {k: v for k, v in row.items() if k != "kind"},
                     "readback": readback, "actorId": getattr(actor, "id", None),
                     "notApplied": not_applied})
    if problems:
        raise ValueError("传感器参数未应用到引擎：" + "；".join(problems)
                         + "。请在工作站传感器页签重新保存应用后再初始化。")
    return {"schema": SCHEMA, "applied": True, "sensors": rows}
