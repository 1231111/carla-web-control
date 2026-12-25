"""Deterministic actuator commands for isolated vehicle characterization.

Inputs are normalized, piecewise constant requests at simulation timestamps.
The engineering defaults have no measured vehicle calibration. Pressure is
computed from the brake state and never exported as measured hydraulic data.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import math


_DEFAULT = {
    "brake": {"delayMs": 50., "riseMs": 100., "fallMs": 80., "saturation": 1., "ratePerS": 6.},
    "steer": {"delayMs": 50., "riseMs": 120., "fallMs": 120., "saturation": 1., "ratePerS": 2.},
    "maxPressureKPa": 10000.,
}
_MAX_PENDING = 4096


def _number(name, value, lower, upper):
    if type(value) not in (int, float) or not lower <= value <= upper or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number in [{lower}, {upper}]")
    return float(value)


def _settings(spec):
    if spec is None:
        spec = {}
    if not isinstance(spec, dict) or set(spec) - _DEFAULT.keys():
        raise ValueError("expected brake, steer and maxPressureKPa actuator settings")
    pressure = spec.get("maxPressureKPa", _DEFAULT["maxPressureKPa"])
    normalized = {"maxPressureKPa": _number("maxPressureKPa", pressure, 1e-6, 1e6)}
    # Numerical operating bounds for this model, not vehicle acceptance limits.
    bounds = {"delayMs": (0., 60000.), "riseMs": (.001, 60000.), "fallMs": (.001, 60000.),
              "saturation": (0., 1.), "ratePerS": (1e-6, 1e6)}
    for key in ("brake", "steer"):
        values = spec.get(key, {})
        if not isinstance(values, dict) or set(values) - bounds.keys():
            raise ValueError(f"invalid {key} settings")
        normalized[key] = {
            field: _number(f"{key}.{field}", values.get(field, default), *bounds[field])
            for field, default in _DEFAULT[key].items()
        }
    return normalized


class _Channel:
    def __init__(self, spec):
        self.delay = spec["delayMs"] / 1000
        self.rise = spec["riseMs"] / 1000
        self.fall = spec["fallMs"] / 1000
        self.rate = spec["ratePerS"]
        self.limit = spec["saturation"]
        self.pending = deque()
        self.command = self.target = self.value = self.time = 0.

    def prepare(self, t, requested):
        command = max(-self.limit, min(self.limit, requested))
        if command != self.command and len(self.pending) >= _MAX_PENDING and self.pending[0][0] > t:
            raise ValueError("actuator delay queue full")
        return command

    def _advance(self, dt):
        # Exact solution of y' = clip((target-y)/tau, -rate, +rate).
        # On a reversal, use release dynamics until zero, then build up on
        # the other side. No rounding latency to an integer number of frames.
        y, target = self.value, self.target
        if dt <= 0 or y == target:
            return
        reverse = y < 0 < target or target < 0 < y
        tau = self.fall if reverse or abs(target) < abs(y) else self.rise
        if reverse:
            error, transition = abs(target - y), self.rate * tau
            if abs(target) >= transition:
                to_zero = abs(y) / self.rate
            else:
                to_zero = (max(0., error - transition) / self.rate
                           + tau * (math.log(min(error, transition)) - math.log(abs(target))))
            if dt >= to_zero:
                y, dt, tau = 0., dt - to_zero, self.rise
        error = abs(target - y)
        linear = min(dt, max(0., error - self.rate * tau) / self.rate)
        moved = self.rate * linear
        moved += (error - moved) * -math.expm1(-(dt - linear) / tau)
        new = y + math.copysign(moved, target - y)
        self.value = max(min(y, target), min(max(y, target), new))

    def step(self, t, command):
        while self.pending and self.pending[0][0] <= t:
            due, target = self.pending.popleft()
            self._advance(due - self.time)
            self.time, self.target = due, target
        self._advance(t - self.time)
        self.time = t
        if command != self.command:
            self.command = command
            if self.delay == 0:
                self.target = command
            else:
                self.pending.append((t + self.delay, command))
        return self.value

    def snapshot(self):
        return {"target": self.target, "pending": [{"dueS": t, "target": value} for t, value in self.pending]}


class Actuators:
    """One independent brake/steer pair per maneuver, initially unloaded."""

    def __init__(self, spec=None):
        self._spec = _settings(spec)
        self.reset()

    @property
    def spec(self):
        return deepcopy(self._spec)

    def reset(self):
        self._brake = _Channel(self._spec["brake"])
        self._steer = _Channel(self._spec["steer"])
        self._time = None
        self._last = None

    def step(self, t_s, brake, steer):
        """Sample at t_s. Each request is held from its own timestamp onward."""
        t = _number("t_s", t_s, 0., 2**32)
        if self._time is not None and t <= self._time:
            raise ValueError("simulation time must be strictly increasing")
        brake = _number("brake", brake, 0., 1.)
        steer = _number("steer", steer, -1., 1.)
        # Validate both channels before either delay line is modified.
        b = self._brake.prepare(t, brake)
        s = self._steer.prepare(t, steer)
        self._time = t
        self._last = {"requestedBrake": brake, "requestedSteer": steer,
                      "appliedBrake": self._brake.step(t, b), "appliedSteer": self._steer.step(t, s),
                      "modelPressureKPa": self._brake.value * self._spec["maxPressureKPa"]}
        return self._last.copy()

    def snapshot(self):
        return {"model": "delayed-rate-limited-first-order/1", "calibrationVerified": False,
                "spec": self.spec, "tS": self._time, "last": deepcopy(self._last),
                "brake": self._brake.snapshot(), "steer": self._steer.snapshot()}
