"""Deterministic P1-1 maneuver definitions and input reconstruction."""
from __future__ import annotations

from bisect import bisect_right
import math

if __package__:
    from .actuator_models import Actuators
    from .dynamics_metrics import LATERAL, LONGITUDINAL
else:
    from actuator_models import Actuators
    from dynamics_metrics import LATERAL, LONGITUDINAL


GRAVITY = 9.80665
RELEASE = {"step": 2., "slalom": 6., "steady": 6.}
SPEEDS = (20, 40, 60)


def cases_for(repeats=5, maneuvers=None, speeds=None):
    """One fixed vehicle, load and surface per batch. No pooled thresholds."""
    if (maneuvers is not None and (not isinstance(maneuvers, (list, tuple))
                                   or not all(isinstance(k, str) for k in maneuvers))
            or speeds is not None and (not isinstance(speeds, (list, tuple))
                                       or not all(type(v) is int for v in speeds))):
        raise ValueError("expected maneuver names and integer speeds")
    kinds = LONGITUDINAL + LATERAL if maneuvers is None else tuple(maneuvers)
    speeds = SPEEDS if speeds is None else tuple(speeds)
    if (type(repeats) is not int or not 1 <= repeats <= 5
            or not kinds or len(set(kinds)) != len(kinds) or set(kinds) - set(LONGITUDINAL + LATERAL)
            or not speeds or len(set(speeds)) != len(speeds) or set(speeds) - set(SPEEDS)):
        raise ValueError("invalid or duplicate maneuver, speed or repeat count")
    cases = []
    # Collect all calibration runs before the first holdout.
    for repeat in range(1, repeats + 1):
        for kind in kinds:
            lateral = kind in LATERAL
            for speed in speeds:
                if lateral and speed != 40:
                    continue
                for direction in ((-1, 1) if lateral else (0,)):
                    for g in ((.1, .2) if lateral else (0,)):
                        suffix = f"-{('left' if direction < 0 else 'right')}-{int(g * 10)}" if lateral else ""
                        cases.append(dict(id=f"{kind}-{speed}{suffix}-r{repeat}", maneuver=kind,
                                          speedKph=speed, repeat=repeat, targetG=g, direction=direction,
                                          split="calibration" if repeat <= 2 else "holdout",
                                          releaseS=RELEASE.get(kind)))
    if not cases:
        raise ValueError("lateral maneuvers require 40 km/h")
    return cases


def steering_wave(case, t):
    """Unit step, three alternating cycles or smooth entry into steady steering."""
    if t >= case["releaseS"]:
        return 0.
    kind = case["maneuver"]
    if kind == "slalom":
        return math.sin(t * math.pi)
    if kind == "steady":
        return min(1., t / 1.5)
    return 1.


class Inputs:
    def __init__(self, case, spec, wheelbase, max_angle, reference=None, *, gain=1.):
        if type(gain) not in (int, float) or not 0 < gain <= 4:
            raise ValueError("invalid diagnostic steering gain")
        self.case = case
        self.model = Actuators(spec)
        self.replay = reference is not None
        self.commands = reference["commands"] if self.replay else []
        self.times = [c["tS"] for c in self.commands]
        self.cursor = 0
        self.target = case["speedKph"] / 3.6
        self.amplitude = 0.
        if case["maneuver"] in LATERAL:
            if not .5 < wheelbase <= 10 or not 0 < max_angle <= 90:
                raise ValueError("lateral control requires a measured wheelbase and steering limit")
            # Initial kinematic estimate only. Verify actual ay against the plan separately.
            radians = math.atan(wheelbase * case["targetG"] * GRAVITY / self.target**2)
            scale = 1. if self.replay else gain
            self.amplitude = case["direction"] * min(1., scale * math.degrees(radians) / max_angle)

    def request(self, t, speed):
        if type(t) not in (float, int) or not math.isfinite(t) or t < 0:
            raise ValueError("invalid input time")
        if self.replay:
            if not self.times or t < self.times[0] or t > self.times[-1] + 1e-9:
                raise ValueError("实测输入已结束，禁止外推控制")
            cmd = self.commands[bisect_right(self.times, t) - 1]
            return cmd["throttle"], cmd["brake"], cmd["steer"]
        kind = self.case["maneuver"]
        if kind == "acceleration":
            return .7, 0., 0.
        if kind in ("brake", "emergency", "coast"):
            return 0., {"brake": .35, "emergency": 1., "coast": 0.}[kind], 0.
        throttle = min(.65, max(0., .17 + .32 * (self.target - speed)))
        return throttle, 0., self.amplitude * steering_wave(self.case, t)

    def step(self, t, speed):
        throttle, brake, steer = self.request(t, speed)
        # Integrate every intervening measured change at its own time. CARLA
        # still consumes a single output per tick, including for the throttle.
        while self.cursor < len(self.times) and self.times[self.cursor] < t:
            cmd = self.commands[self.cursor]
            self.model.step(cmd["tS"], cmd["brake"], cmd["steer"])
            self.cursor += 1
        item = self.model.step(t, brake, steer)
        if self.replay:
            if self.cursor < len(self.times) and self.times[self.cursor] == t:
                self.cursor += 1
            item["sourceCommandTimeS"] = self.times[self.cursor - 1]
        item["requestedThrottle"] = throttle
        item["appliedThrottle"] = 0. if item["appliedBrake"] > 1e-5 else throttle
        return item


def disqualifications(case, rows):
    """Coverage guards, never a vehicle calibration decision."""
    if not rows:
        return ["未采集仿真样本"]
    if case["maneuver"] not in LATERAL:
        return []
    result = []
    values = [r.get("lateralAccelMps2") for r in rows]
    if any(type(value) not in (float, int) or not math.isfinite(value) for value in values):
        return ["横向加速度缺测"]
    sign = case["direction"]
    peak = max(sign * x for x in values) / GRAVITY
    # Screening band for a requested excitation, not an extra accuracy threshold.
    if abs(peak - case["targetG"]) > .01:
        result.append(f"实测同向峰值 {peak:.4g} g 未落在目标 ±0.01 g 的工况检查范围")
    if case["maneuver"] == "slalom" and min(sign * x for x in values) >= 0:
        result.append("蛇形工况横向加速度没有换向")
    return result
