"""Wall-clock evidence for one bounded sensor-algorithm Run."""

from math import ceil, fsum, isclose, isfinite
from statistics import median


STEP_BUDGET_MS = 50
WAL_MODE = "realtime-wal"


def timing_stats(values):
    ordered = sorted(values)
    if not ordered or not all(type(value) in (int, float) and isfinite(value) and value >= 0 for value in ordered):
        raise RuntimeError("Loop has missing or invalid timing samples")
    return {"count": len(ordered), "median": median(ordered),
            "p95": ordered[ceil(len(ordered) * .95) - 1], "max": ordered[-1],
            "over50ms": sum(value > STEP_BUDGET_MS for value in ordered)}


def normal_completion(loop, *, expected_steps, functional_completion):
    """Require a full, fault-free batch independently of its wall-clock speed."""
    if functional_completion is not True or not isinstance(loop, dict):
        return False
    if type(expected_steps) is not int or expected_steps <= 0:
        return False
    if (loop.get("state") != "stopped" or "lastError" not in loop or loop["lastError"] is not None
            or type(loop.get("checkpointFailures")) is not int or loop["checkpointFailures"] != 0):
        return False
    for key in ("completedSteps", "maxSteps"):
        if type(loop.get(key)) is not int or loop[key] != expected_steps:
            return False
    return True


def meets_realtime_20hz(loop, *, expected_steps, functional_completion):
    """Require a normal, fully verified batch and a timely measurement for every step."""
    if not normal_completion(loop, expected_steps=expected_steps, functional_completion=functional_completion):
        return False
    if loop.get("archiveMode", "strict") != "strict" or "walStepWallMs" in loop or "wal" in loop:
        return False

    steps = loop.get("stepWallMs")
    if not isinstance(steps, list) or len(steps) != expected_steps:
        return False
    if not all(type(ms) in (int, float) and 0 < ms <= STEP_BUDGET_MS for ms in steps):
        return False

    # The batch timer includes stopping and final persistence. Both timers
    # are rounded independently to 0.001 ms by the management service.
    wall = loop.get("totalWallMs")
    if type(wall) not in (int, float) or not 0 < wall <= expected_steps * STEP_BUDGET_MS:
        return False
    return fsum(steps) <= wall + (expected_steps + 1) * .0005


def verified_realtime_batch(run, expected_steps):
    """Recheck the original loop against the CLI bound, then cross-check its published summary."""
    if (not isinstance(run, dict) or run.get("realTime20Hz") is not True
            or run.get("archiveMode", "strict") != "strict"):
        return False
    loop = run.get("loop")
    if not meets_realtime_20hz(loop, expected_steps=expected_steps, functional_completion=run.get("passed")):
        return False
    stats = timing_stats(loop["stepWallMs"])
    summary = run.get("confirmedStepWallMs")
    hz = run.get("effectiveFullLoopHz")
    return (isinstance(summary, dict)
            and all(type(summary.get(k)) is type(v) and summary[k] == v for k, v in stats.items())
            and type(loop.get("stepP95Ms")) in (int, float) and loop["stepP95Ms"] == stats["p95"]
            and type(hz) in (int, float) and hz >= 1000 / STEP_BUDGET_MS
            and isclose(hz, expected_steps * 1000 / loop["totalWallMs"], rel_tol=1e-12))


def wal_confirmation_stats(loop, *, expected_steps, previous=None, paused=False):
    """Validate batch timings and the Run-wide watermark after a pause or final publication."""
    prior = 0 if previous is None else previous["accepted"]
    if (type(expected_steps) is not int or expected_steps <= 0
            or loop.get("archiveMode") != WAL_MODE or loop.get("stepWallMs") != []
            or loop.get("state") != ("paused" if paused else "stopped")
            or type(loop.get("completedSteps")) is not int or loop["completedSteps"] != expected_steps
            or type(loop.get("checkpointFailures")) is not int or loop["checkpointFailures"] != 0):
        raise RuntimeError("WAL batch state or confirmation boundary is inconsistent")
    wal = loop.get("wal")
    keys = ("accepted", "synced", "pending", "peakPending", "capacity", "syncBatches")
    if (not isinstance(wal, dict) or not all(type(wal.get(k)) is int for k in keys)
            or wal.get("published") is not (not paused) or wal.get("failed") is not False
            or wal["accepted"] != prior + expected_steps or wal["synced"] != wal["accepted"] or wal["pending"] != 0
            or not 0 < wal["peakPending"] <= min(wal["capacity"], wal["accepted"])
            or not 0 < wal["syncBatches"] <= wal["accepted"]):
        raise RuntimeError("WAL counters do not prove a complete drained Run")
    if previous is not None and (wal["capacity"] != previous["capacity"] or wal["peakPending"] < previous["peakPending"]
                                 or not 0 < wal["syncBatches"] - previous["syncBatches"] <= expected_steps):
        raise RuntimeError("WAL counters changed inconsistently across resume")
    steps, wall = loop.get("walStepWallMs"), loop.get("totalWallMs")
    if (not isinstance(steps, list) or len(steps) != expected_steps
            or not all(type(v) in (int, float) and isfinite(v) and v > 0 for v in steps)
            or type(wall) not in (int, float) or not isfinite(wall) or wall <= 0
            or fsum(steps) > wall + (expected_steps + 1) * .0005):
        raise RuntimeError("WAL confirmation timings are missing or inconsistent")
    stats = timing_stats(steps)
    if type(loop.get("stepP95Ms")) not in (int, float) or loop["stepP95Ms"] != stats["p95"]:
        raise RuntimeError("WAL P95 differs from the confirmed intervals")
    return {**stats, "mean": fsum(steps) / expected_steps, "p99": sorted(steps)[ceil(expected_steps * .99) - 1],
            "over50msRate": stats["over50ms"] / expected_steps}


def apply_realtime_gate(report, checks):
    """Keep functional results visible when strict timing makes the process fail."""
    functional = report.get("passed") is True
    failed = [name for name, ok in checks.items() if ok is not True]
    report["realtimeGate"] = {"functionalPassed": functional, "checkedBatches": list(checks),
                              "failedBatches": failed}
    report["passed"] = functional and bool(checks) and not failed
