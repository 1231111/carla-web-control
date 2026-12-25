"""Road-mu runtime equivalence: mu -> per-wheel tyre friction multiplier.

CARLA has no runtime road-surface friction API; the physics write surface
is each wheel's friction_force_multiplier. Equivalence model (phase-1,
user selected 2026-12-21): effective grip scales linearly with road mu
relative to the dry-asphalt reference mu0=0.8 (the platform default), so
multiplier_i = base_i * mu / mu0, clamped to the native field range.
This is an equivalent implementation, not a measured road property:
braking-distance calibration against a known surface is still required
before accuracy claims. Base multipliers are captured before writing so
the receipt records original -> target -> readback per wheel.
"""
from __future__ import annotations
import math

ROAD_GRIP_CONTRACT = "aw-hil.road-grip/1"
REFERENCE_MU = 0.8
MU_MIN, MU_MAX = 0.1, 0.9
MULTIPLIER_MIN, MULTIPLIER_MAX = 0.0, 10.0
_WHEEL_FIELDS = ("friction_force_multiplier", "tire_friction")  # 1.0 / 0.9.16

def equivalent_multiplier(base: float, road_mu: float) -> float:
    if not math.isfinite(base) or base < 0:
        raise ValueError("轮胎倍率基线无效")
    if not MU_MIN <= road_mu <= MU_MAX:
        raise ValueError(f"路面 μ 须在 {MU_MIN}–{MU_MAX} 之间")
    scaled = base * road_mu / REFERENCE_MU
    return min(MULTIPLIER_MAX, max(MULTIPLIER_MIN, scaled))

def _wheel_field(wheel) -> str | None:
    for field in _WHEEL_FIELDS:
        if hasattr(wheel, field):
            return field
    return None

def apply_road_mu(actor, road_mu: float) -> dict:
    """Write equivalent multipliers to one vehicle and read them back.

    Returns a receipt; applied=False with a reason when the actor has no
    writable physics surface. Never fabricates readback.
    """
    receipt = {"contract": ROAD_GRIP_CONTRACT, "requestedMu": road_mu,
               "referenceMu": REFERENCE_MU, "applied": False,
               "state": "unsupported", "wheels": []}
    if not MU_MIN <= road_mu <= MU_MAX:
        receipt["state"] = "invalid-mu"
        return receipt
    try:
        physics = actor.get_physics_control()
        wheels = list(getattr(physics, "wheels", []) or [])
    except Exception as exc:
        receipt["detail"] = f"物理控制读取失败：{exc.__class__.__name__}"
        return receipt
    if len(wheels) != 4:
        receipt["detail"] = f"轮数 {len(wheels)}，预期 4"
        return receipt
    targets = []
    for wheel in wheels:
        field = _wheel_field(wheel)
        if field is None:
            receipt["detail"] = "引擎构建无轮胎摩擦倍率字段"
            return receipt
        base = float(getattr(wheel, field))
        target = equivalent_multiplier(base, road_mu)
        targets.append((field, base, target))
        setattr(wheel, field, target)
    try:
        physics.wheels = wheels
        actor.apply_physics_control(physics)
        readback = list(actor.get_physics_control().wheels)
    except Exception as exc:
        receipt["state"] = "write-failed"
        receipt["detail"] = f"写入/回读失败：{exc.__class__.__name__}"
        return receipt
    rows, matched = [], True
    for (field, base, target), wheel in zip(targets, readback):
        observed = float(getattr(wheel, field))
        ok = abs(observed - target) <= max(0.001 * max(target, 1.0), 1e-4)
        matched = matched and ok
        rows.append({"field": field, "baseMultiplier": round(base, 4),
                     "targetMultiplier": round(target, 4),
                     "readbackMultiplier": round(observed, 4), "matched": ok})
    receipt.update({"applied": matched,
                    "state": "applied-equivalent" if matched else "readback-mismatch",
                    "wheels": rows,
                    "detail": "路面 μ 按 μ/0.8 等效换算逐轮轮胎倍率写入并回读；"
                              "等效实现，制动距离标定未做"})
    return receipt
