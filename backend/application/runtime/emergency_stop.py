"""Owned, simulated straight-line brake diagnostic. No independent world tick.

The controller observes frame F and the provider matches the command to the
native control after F+1. The hydraulic response is a software model, never a
pressure measurement. Safety commands bypass it.
"""
from __future__ import annotations

import math
import time

from .brake_pad import TRACK_SHA256
from .execution_kernel import ExecutionError, ExecutionNotApplied
from .native_scene import NATIVE_SCHEMA

if __package__.startswith("backend."):
    from ...scripts.actuator_models import Actuators
else:
    from scripts.actuator_models import Actuators


RUNTIME = "carla-emergency-stop/v1"
MAX_STEPS = 240
TARGET_KMH = 60
DT = .05
HOLD_INTERVALS = 10
STOP_SPEED = .1
START_X, START_Y = 20., .5


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _motion(row):
    if not row:
        return None
    speed = math.hypot(row["vx"], row["vy"], row["vz"])
    pitch, yaw = math.radians(row["pitch"]), math.radians(row["yaw"])
    longitudinal = (math.cos(pitch) * (math.cos(yaw) * row["ax"] + math.sin(yaw) * row["ay"])
                    + math.sin(pitch) * row["az"])
    if not all(map(_finite, (speed, longitudinal))):
        return None
    return {**{key: row[key] for key in ("x", "y", "z", "yaw")},
            "speedMps": speed, "longitudinalAccelerationMps2": longitudinal}


def _in_bounds(row, *, at_start=False):
    # The dedicated, flat 1.2 km pad must retain a generous stopping margin.
    if not row or not (10 <= row["x"] <= 380 and abs(row["y"] - START_Y) <= 3
                       and abs(row["z"]) <= .5 and abs(row["yaw"]) <= 3
                       and abs(row["pitch"]) <= 5 and abs(row["roll"]) <= 5
                       and row["vx"] >= -.1 and abs(row["vy"]) <= 1 and abs(row["vz"]) <= 1):
        return False
    return not at_start or (abs(row["x"] - START_X) <= .05 and abs(row["y"] - START_Y) <= .05
                            and abs(row["yaw"]) <= .2)


class EmergencyStop:
    def __init__(self, binding, payload, runtime, collision_ready):
        algorithm = payload["algorithmSnapshot"]
        params = algorithm["params"]
        scene = payload["snapshot"]
        if (algorithm.get("type") != "control" or algorithm.get("protocol") != "none"
                or not isinstance(algorithm.get("id"), str) or not algorithm["id"].strip()
                or type(algorithm.get("version")) is not int or algorithm["version"] < 1
                or f'{algorithm["id"]}@v{algorithm["version"]}' != binding["algorithmVersionId"]
                or set(params) != {"runtime", "targetSpeedKmh", "maxSteps"}
                or params["runtime"] != RUNTIME or type(params["targetSpeedKmh"]) is not int
                or params["targetSpeedKmh"] != TARGET_KMH
                or type(params["maxSteps"]) is not int or params["maxSteps"] != MAX_STEPS):
            raise ExecutionNotApplied("invalid_brake_trial", "Expected the bound 60 km/h brake trial profile")
        if (scene.get("schemaVersion") != NATIVE_SCHEMA
                or (scene.get("map") or {}).get("opendriveSha256") != TRACK_SHA256
                or (scene.get("ego") or {}).get("typeId") != "vehicle.tesla.model3"
                or runtime["ego"].type_id != "vehicle.tesla.model3"
                or "trafficPlan" in payload or "sensorFault" in payload):
            raise ExecutionNotApplied("invalid_brake_pad", "Use a single Model 3 on the verified brake pad")
        client = runtime.get("client")
        if not client:
            raise ExecutionNotApplied("brake_sdk_unavailable", "The live CARLA client is required")
        sdk, server = client.get_client_version(), client.get_server_version()
        if sdk != server or sdk not in {"1.0", "0.9.16"}:
            raise ExecutionNotApplied("brake_sdk_mismatch", "The CARLA server and SDK must be 1.0 or 0.9.16")
        self.versions = {"clientVersion": sdk, "serverVersion": server}
        self._world, self._ego = runtime["world"], runtime["ego"]
        self._collision_ready = collision_ready
        self._original = None
        self._last_position = None
        self._distance = self._integral = 0.
        self._steps = 0
        self._stable_since = self._trigger = self._low_since = None
        self._actuators = Actuators()
        self.terminal = False

    def _clear(self):
        # get_actors() has already enumerated the world, including non-ego
        # actors not maintained by this gateway's local participant registry.
        vehicles = []
        for actor in self._world.get_actors():
            if actor.type_id.startswith("vehicle."):
                vehicles.append(actor.id)
            elif actor.type_id.startswith(("walker.", "controller.", "static.prop.", "dynamic.", "traffic.")):
                return False
        return vehicles == [self._ego.id] and self._collision_ready()

    def check_parked(self, row, *, at_start=False):
        motion = _motion(row)
        if (not motion or not _in_bounds(row, at_start=at_start) or motion["speedMps"] >= STOP_SPEED
                or not self._clear()):
            raise ExecutionNotApplied("brake_pad_not_ready",
                "Require a stationary, aligned, collision-monitored single Model 3 on a clear brake pad")
        return motion

    def prepare(self, guard, advance, read):
        """Only under the provider's synchronous mutation ticket, before mass writes."""
        _, _, row = read()
        motion = self.check_parked(row)
        if not _in_bounds(row, at_start=True):
            self._original = self._ego.get_transform()
            target = self._ego.get_transform()
            if target is self._original:
                raise ExecutionError("brake_pose_copy_failed", "Cannot preserve the original vehicle transform")
            location, rotation = target.location, target.rotation
            location.x, location.y = START_X, START_Y
            rotation.yaw = 0.
            target.location, target.rotation = location, rotation
            guard()
            self._ego.set_transform(target)
        frames = []
        for _ in range(2):
            frame, sim = advance()
            frames.append(frame)
            current, _, row = read()
            if frame != current:
                raise ExecutionError("foreign_tick", "Brake preparation frame changed")
            motion = self.check_parked(row, at_start=True)
        return {**self.versions, **motion, "frame": frame, "simulationTime": sim,
                "preparationFrames": frames}

    def rollback(self, guard, advance, read):
        self.check_parked(read()[2])
        if self._original is None:
            return
        guard()
        self._ego.set_transform(self._original)
        for _ in range(2):
            frame, _ = advance()
            current, _, row = read()
            self.check_parked(row)
            if (frame != current or abs(row["x"] - self._original.location.x) > .05
                    or abs(row["y"] - self._original.location.y) > .05
                    or abs(row["yaw"] - self._original.rotation.yaw) > .2):
                raise ExecutionError("brake_pose_restore_unconfirmed", "Original position not confirmed")

    def _plan(self, frame, motion):
        speed = motion["speedMps"]
        if self._trigger is None:
            error = TARGET_KMH / 3.6 - speed
            if abs(error) <= .5 / 3.6:
                if self._stable_since is None:
                    self._stable_since = frame
                if frame - self._stable_since >= HOLD_INTERVALS:
                    self._trigger = (frame, speed, self._distance)
            else:
                self._stable_since = None
            if self._trigger is None:
                # Bounded PI near the target. Never set the actor velocity.
                if abs(error) < 1.:
                    self._integral = min(.4, max(-.18, self._integral + .65 * error * DT))
                throttle = min(.85, max(0., .18 + .5 * error + self._integral))
                return "stabilize" if self._stable_since is not None else "accelerate", throttle
        if speed >= STOP_SPEED:
            self._low_since = None
        elif self._low_since is None:
            self._low_since = (frame, self._distance)
        if self._low_since and frame - self._low_since[0] >= HOLD_INTERVALS:
            return "stopped", 0.
        return "brake", 0.

    def step(self, frame, sim, row):
        if self.terminal:
            raise ExecutionNotApplied("brake_trial_finished", "Brake trial is terminal; stop the Run")
        start = time.perf_counter()
        motion = _motion(row)
        reason = None
        try:
            if not self._clear():
                reason = "pad-or-collision-source-changed"
        except (RuntimeError, AttributeError, TypeError):
            reason = "pad-observation-failed"
        if not motion or not _in_bounds(row, at_start=not self._steps):
            reason = "invalid-ego-or-out-of-bounds"
        elif (not self._steps and motion["speedMps"] >= STOP_SPEED) or motion["speedMps"] > 66 / 3.6:
            reason = "speed-out-of-bounds"
        if motion:
            point = tuple(motion[k] for k in ("x", "y", "z"))
            if self._last_position is not None:
                segment = math.dist(point, self._last_position)
                if not _finite(segment) or segment > 1.2:
                    reason = "discontinuous-motion"
                else:
                    self._distance += segment
            self._last_position = point
        acquired = time.perf_counter()
        phase, throttle = self._plan(frame, motion) if not reason else ("safe-stop", 0.)
        if self._steps + 1 >= MAX_STEPS and phase != "stopped":
            reason = reason or "step-limit"
        if reason:
            phase, throttle = "safe-stop", 0.
        demand = 1. if phase in {"brake", "stopped", "safe-stop"} else 0.
        modeled = self._actuators.step(self._steps * DT, demand, 0.) if not reason else None
        control = {"throttle": throttle, "steer": 0., "brake": modeled["appliedBrake"] if modeled else 1.}
        self._steps += 1
        self.terminal = phase in {"safe-stop", "stopped"}
        stop = self._low_since if phase == "stopped" else None
        measured = motion or dict.fromkeys(("x", "y", "z", "yaw", "speedMps", "longitudinalAccelerationMps2"))
        observation = {**self.versions, **measured, "phase": phase, "reason": reason, "distanceM": self._distance,
            "triggerFrame": self._trigger[0] if self._trigger else None,
            "triggerSpeedMps": self._trigger[1] if self._trigger else None,
            "brakeDistanceM": (stop[1] if stop else self._distance) - self._trigger[2] if self._trigger else None,
            "stopFrame": stop[0] if stop else None, "requestedBrake": demand,
            "modelPressureKPa": modeled["modelPressureKPa"] if modeled else None, "confirmedControl": None}
        end = time.perf_counter()
        return {"control": control, "observation": {"frame": frame, "simulationTime": sim,
                "emergencyStop": observation}, "timing": {"acquisitionMs": (acquired-start)*1000,
                "decisionMs": (end-acquired)*1000, "totalMs": (end-start)*1000}}

    def control_readback(self, requested):
        try:
            native = self._ego.get_control()
            actual = {key: getattr(native, key) for key in ("throttle", "brake", "steer")}
            if all(_finite(v) for v in actual.values()):
                return actual, (native.reverse is False and native.hand_brake is False
                                and all(abs(actual[k] - v) <= 1e-5 for k, v in requested.items()))
        except (RuntimeError, AttributeError):
            pass
        return None, False

    def confirm_control(self, step):
        """Match the native F+1 control to F without manufacturing missing data."""
        row = step["observation"]["emergencyStop"]
        row["confirmedControl"], matched = self.control_readback(step["control"])
        if matched:
            return
        self.terminal = True
        row.update(phase="safe-stop", reason="native-control-unconfirmed")
