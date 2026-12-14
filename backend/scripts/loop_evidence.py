"""Isolated low-speed controller and independent checks of confirmed Run data."""
from __future__ import annotations

import math

if __package__ == "backend.scripts":
    from ..application.runtime.sensor_algorithm import SENSOR_CLOCK_TOLERANCE_SEC
    from .loop_timing import normal_completion
else:
    # Standalone CLI modules may be loaded after another verifier restored
    # sys.path. Do not depend on verify_world_dynamics import side effects.
    from pathlib import Path
    import sys
    backend_dir = str(Path(__file__).resolve().parents[1])
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    from application.runtime.sensor_algorithm import SENSOR_CLOCK_TOLERANCE_SEC
    from loop_timing import normal_completion


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def smooth_control(speed, previous_throttle, *, target, ceiling, brake_at, brake):
    """One normal 50 ms test step. The gateway owns priming and fault braking."""
    if not _finite(speed) or speed < 0 or not _finite(previous_throttle) or not 0 <= previous_throttle <= ceiling:
        raise ValueError("Invalid speed or previous test throttle")
    if speed > brake_at:
        return {"throttle": 0., "steer": 0., "brake": brake}
    # Reduce torque before reaching the setpoint. Limit normal pedal changes
    # without delaying the overspeed response or filtering the measured speed.
    demand = min(ceiling, max(0., .10 + 1.3 * (target - speed)))
    throttle = min(previous_throttle + .085, max(previous_throttle - .11, demand))
    return {"throttle": throttle, "steer": 0., "brake": 0.}


def sensor_clock_check(samples, frames, *, allow_gaps=False):
    """Match callbacks to native clocks, including the last unconsumed frame."""
    clocks = {}
    for row in frames:
        native = row["recordedFrame"]
        frame, stamp = native["frame"], native["simulationTime"]
        if (type(frame) is not int or frame < 0 or not _finite(stamp) or stamp < 0
                or clocks and (frame != previous + 1 or stamp <= clocks[previous])):
            raise ValueError("Invalid reference clock in confirmed replay")
        clocks[frame] = stamp
        previous = frame
    if not clocks:
        raise ValueError("No confirmed native clocks")
    errors = []
    last = None
    for sample in samples:
        frame, stamp = sample["frame"], sample["timestamp"]
        if (type(frame) is not int or frame not in clocks or last is not None and frame <= last
                or not _finite(stamp) or stamp < 0):
            raise ValueError("Invalid or duplicate raw sensor clock")
        delta = abs(stamp - clocks[frame])
        if delta > SENSOR_CLOCK_TOLERANCE_SEC:
            raise ValueError(f"Raw sensor timestamp differs from native frame {frame}")
        errors.append(delta)
        last = frame
    if not allow_gaps and len(errors) != len(clocks):
        raise ValueError("Missing raw sensor clocks")
    return {"matched": len(errors), "maxErrorSec": max(errors, default=None),
            "lastFrameMatched": last == previous}


def motion_evidence(replay, evaluation):
    """Compare raw-frame jerk with the same Run's unmodified platform metric."""
    if (evaluation["runId"] != replay["runId"] or evaluation["recordId"] != replay["recordId"]
            or not replay["frames"]):
        raise ValueError("Motion evaluation and replay have different sources")
    accel, speeds, jerks, changes = [], [], [], []
    for row in replay["frames"]:
        native = row["recordedFrame"]
        ego = native["ego"]
        stamp = row["simTime"]
        frame, native_time = native["frame"], native["simulationTime"]
        throttle = native["control"]["throttle"]
        if (type(frame) is not int or frame < 0 or type(row["frameId"]) is not int or row["frameId"] != frame
                or not all(_finite(v) for v in (stamp, native_time, throttle, ego["vx"], ego["vy"], ego["ax"],
                                                ego["ay"], ego["az"], ego["pitch"], ego["yaw"]))
                or native_time < 0 or stamp <= 0 or not 0 <= throttle <= 1):
            raise ValueError("Invalid native motion sample")
        if not accel:
            origin = native_time - stamp
        if abs(native_time - origin - stamp) > SENSOR_CLOCK_TOLERANCE_SEC:
            raise ValueError("Replay time differs from native clock")
        pitch, yaw = math.radians(ego["pitch"]), math.radians(ego["yaw"])
        longitudinal = (ego["ax"] * (math.cos(pitch) * math.cos(yaw))
                        + ego["ay"] * (math.cos(pitch) * math.sin(yaw)) + ego["az"] * math.sin(pitch))
        if not _finite(row["ego"]["accel"]) or abs(row["ego"]["accel"] - longitudinal) > 1e-8:
            raise ValueError("Replay acceleration differs from native projection")
        if accel:
            if (frame != previous_frame + 1 or stamp <= previous_time
                    or abs(stamp - previous_time - .05) > SENSOR_CLOCK_TOLERANCE_SEC):
                raise ValueError("Missing or discontinuous motion samples")
            jerks.append((longitudinal - accel[-1]) / (stamp - previous_time))
            changes.append(abs(throttle - previous_throttle))
        speeds.append(math.hypot(ego["vx"], ego["vy"]))
        accel.append(longitudinal)
        previous_time, previous_frame, previous_throttle = stamp, frame, throttle
    rms = math.sqrt(math.fsum(j * j for j in jerks) / len(jerks)) if jerks else None
    metrics = [row for row in evaluation["metrics"] if row["metricId"] == "control.accel_smoothness"]
    if len(metrics) != 1:
        raise ValueError("Missing or duplicate longitudinal jerk metric")
    metric = metrics[0]
    if metric["dataStatus"] == "complete" and (
            rms is None or not _finite(metric["value"]) or round(rms, 3) != metric["value"]):
        raise ValueError("Longitudinal jerk disagrees with confirmed replay")
    return {"frames": len(accel), "intervals": len(jerks), "jerkRmsMps3": rms,
            "peakAbsJerkMps3": max(map(abs, jerks), default=None), "maxAbsAccelMps2": max(map(abs, accel)),
            "maxThrottleChange": max(changes, default=None), "maxSpeedMps": max(speeds),
            "meanSpeedMps": math.fsum(speeds) / len(speeds), "endSpeedMps": speeds[-1],
            "metric": {key: metric[key] for key in ("metricId", "value", "threshold", "rule", "result", "dataStatus")}}


def smooth_batch(run, steps):
    if not isinstance(run, dict) or not normal_completion(
            run.get("loop"), expected_steps=steps, functional_completion=run.get("passed")):
        return False
    # The platform requires at least ten valid differences for this metric
    # (app.evaluation.MIN_SAMPLE_FRAMES). A frame count is one larger.
    if steps < 11:
        return False
    if "requestedSteps" in run:
        if (run.get("replayAfterManagementRestart") is not True or run.get("safeStopVerified") is not False
                or run.get("runState") != "STOPPED" or run["requestedSteps"] != steps
                or run.get("confirmedSteps") != steps):
            return False
    elif run.get("replaySurvivesManagementRestart") is not True or run.get("expectedMaxSteps") != steps:
        return False
    proof = run.get("motionEvidence")
    if (not isinstance(proof, dict) or type(proof.get("frames")) is not int or proof["frames"] != steps
            or type(proof.get("intervals")) is not int or proof["intervals"] != steps - 1):
        return False
    metric, rms = proof.get("metric"), proof.get("jerkRmsMps3")
    return (isinstance(metric, dict) and metric.get("metricId") == "control.accel_smoothness"
            and metric.get("dataStatus") == "complete" and metric.get("result") == "passed"
            and metric.get("rule") == "le" and metric.get("threshold") == 5.
            and _finite(rms) and rms >= 0 and _finite(metric.get("value"))
            and round(rms, 3) == metric["value"] <= metric["threshold"])


def apply_smoothness_gate(report, batches):
    failed = [name for name, (run, steps) in batches.items() if not smooth_batch(run, steps)]
    report["smoothnessGate"] = {"checkedBatches": list(batches), "failedBatches": failed}
    report["passed"] = report.get("passed") is True and bool(batches) and not failed
