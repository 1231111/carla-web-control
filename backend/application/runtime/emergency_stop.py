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


# Keep the same bounds in preflight, reposition, rollback and every business tick.
_PAD_BOUNDS = {"x": (10, 380), "y": (START_Y - 3, START_Y + 3), "z": (-.5, .5),
               "yaw": (-3, 3), "pitch": (-5, 5), "roll": (-5, 5), "vx": (-.1, None),
               "vy": (-1, 1), "vz": (-1, 1)}
_START_POSE = {"x": (START_X, .05), "y": (START_Y, .05), "yaw": (0., .2)}


def _bounds_issue(row, *, at_start=False):
    for field, (low, high) in _PAD_BOUNDS.items():
        if row[field] < low or high is not None and row[field] > high:
            return field, {"min": low, "max": high}, row[field], "核对直道边界、车身姿态与速度"
    if at_start:
        for field, (target, tolerance) in _START_POSE.items():
            if abs(row[field] - target) > tolerance:
                return field, {"target": target, "tolerance": tolerance}, row[field], "核对起点复位回读和场地"
    return None


def preparation_detail(field, requested, observed, reason):
    """Use the existing native preparation evidence contract on rejected commands."""
    check = {"field": field, "status": "missing" if observed is None else "mismatch",
             "requested": requested, "observed": observed, "reason": reason}
    return {"mode": "bind-existing", "preparationReady": False, "checks": [check], "operations": []}


def _not_ready(field, requested, observed, reason):
    error = ExecutionNotApplied("brake_pad_not_ready", f"{field} 期望 {requested}，实测 {observed}，请{reason}")
    error.preparation = preparation_detail(field, requested, observed, reason)
    return error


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
        # CARLA 1.0 can lose traction when rebuilding an already driven
        # drivetrain. Only this trial owns stationary, braked preparation ticks.
        self.neutral_before_write = server == "1.0" and "dynamicsResourceHash" in binding
        self._neutral_pending = False
        self._world, self._ego = runtime["world"], runtime["ego"]
        self._collision_ready = collision_ready
        self._original = None
        self._last_position = None
        self._distance = self._integral = 0.
        self._steps = 0
        self._launch_frames = 0
        self._launched = False
        self._last_control = None
        self._stable_since = self._trigger = self._low_since = None
        self._actuators = Actuators()
        self.terminal = False

    def _pad_issue(self):
        # get_actors() has already enumerated the world, including non-ego
        # actors not maintained by this gateway's local participant registry.
        active = getattr(self._ego, "is_active", None)
        if active is not True:
            return "is_active", True, active, "确认自车处于活跃状态"
        vehicles = []
        for actor in self._world.get_actors():
            if actor.type_id.startswith("vehicle."):
                vehicles.append(actor.id)
            elif actor.type_id.startswith(("walker.", "controller.", "static.prop.", "dynamic.", "traffic.")):
                return "actor", "empty", actor.type_id, "清理试验场内额外对象"
        if vehicles != [self._ego.id]:
            return "vehicleIds", [self._ego.id], vehicles[:8], "确认试验场只有绑定的自车"
        if not self._collision_ready():
            return "collisionMonitor", True, False, "确认自车碰撞传感器已绑定并监听"
        return None

    def check_parked(self, row, *, at_start=False):
        motion = _motion(row)
        if not motion:
            raise _not_ready("ego", "finite", None, "确认自车快照完整")
        if motion["speedMps"] >= STOP_SPEED:
            raise _not_ready("speedMps", {"below": STOP_SPEED}, motion["speedMps"], "确认制动保持和车身停稳")
        issue = _bounds_issue(row, at_start=at_start) or self._pad_issue()
        if issue:
            raise _not_ready(*issue)
        return motion

    def prepare(self, guard, advance, read):
        """Only under the provider's synchronous mutation ticket, before mass writes."""
        _, _, row = read()
        motion = self.check_parked(row)
        if _bounds_issue(row, at_start=True):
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
        for index in range(2):
            # First confirm a stationary hold at the new pose. Use the second
            # existing preparation tick to confirm neutral before touching physics.
            self._neutral_pending = self.neutral_before_write and index == 1
            frame, sim = advance(neutral=self._neutral_pending)
            frames.append(frame)
            current, _, row = read()
            if frame != current:
                raise ExecutionError("foreign_tick", "Brake preparation frame changed")
            motion = self.check_parked(row, at_start=True)
        return {**self.versions, **motion, "frame": frame, "simulationTime": sim,
                **({"neutralHoldFrame": frame} if self._neutral_pending else {}),
                "preparationFrames": frames}

    def rollback(self, guard, advance, read):
        self.check_parked(read()[2])
        if self._original is None:
            # Encoding can fail before the first automatic post-write tick.
            if self._neutral_pending:
                advance()
                self.check_parked(read()[2])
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
            if self._pad_issue():
                reason = "pad-or-collision-source-changed"
        except (RuntimeError, AttributeError, TypeError):
            reason = "pad-observation-failed"
        if not motion or _bounds_issue(row, at_start=not self._steps):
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
        # The pad points along +X. A vertical settling transient or a reported
        # gear number cannot prove traction. Use the same 0.5 s observation
        # window and standstill tolerance as the trial, counting only confirmed
        # throttle frames. The F+1 observation precedes any new throttle command.
        start_check = None
        if not reason and not self._launched:
            self._launched = row["vx"] > STOP_SPEED
            if not self._launched and self._launch_frames >= HOLD_INTERVALS:
                start_check = {"requested": {"vxMpsAbove": STOP_SPEED}, "observed": row["vx"],
                               "throttleFrames": self._launch_frames, "lastControl": self._last_control}
                reason = (f"起步失败，已确认 {self._launch_frames} 帧油门，前向速度 {row['vx']:.6g} m/s "
                          f"未超过 {STOP_SPEED} m/s，请核查动力传递、物理激活和制动释放")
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
        if start_check:
            observation["startCheck"] = start_check
        end = time.perf_counter()
        return {"control": control, "observation": {"frame": frame, "simulationTime": sim,
                "emergencyStop": observation}, "timing": {"acquisitionMs": (acquired-start)*1000,
                "decisionMs": (end-acquired)*1000, "totalMs": (end-start)*1000}}

    def control_readback(self, requested, *, neutral=False):
        self._last_control = None
        try:
            native = self._ego.get_control()
            actual = {key: getattr(native, key) for key in ("throttle", "brake", "steer")}
            if all(_finite(v) for v in actual.values()):
                self._last_control = {**actual, **{k: getattr(native, k, None) for k in
                                      ("gear", "reverse", "hand_brake", "manual_gear_shift")}}
                return actual, (native.reverse is False and native.hand_brake is False
                                and self._last_control["manual_gear_shift"] is neutral
                                and (not neutral or self._last_control["gear"] == 0)
                                and all(abs(actual[k] - v) <= 1e-5 for k, v in requested.items()))
        except (RuntimeError, AttributeError):
            return None, False
        return None, False

    def require_holding_brake(self, requested, *, neutral=False):
        if not self.control_readback(requested, neutral=neutral)[1]:
            error = ExecutionError("brake_control_unconfirmed", "准备阶段的制动保持回读未确认")
            error.preparation = preparation_detail(
                "neutralControl" if neutral else "holdingControl",
                {**requested, "hand_brake": False, "manual_gear_shift": neutral, "reverse": False,
                 **({"gear": 0} if neutral else {})},
                self._last_control, "核对行车制动、驻车制动、换挡模式和倒挡控制回读")
            raise error
        self._neutral_pending = neutral

    def can_request_neutral(self, row, brake):
        motion = _motion(row)
        return (self.neutral_before_write and motion is not None and motion["speedMps"] < STOP_SPEED
                and self._ego.is_active is True and self.control_readback(brake)[1])

    def confirm_control(self, step):
        """Match the native F+1 control to F without manufacturing missing data."""
        row = step["observation"]["emergencyStop"]
        row["confirmedControl"], matched = self.control_readback(step["control"])
        if matched:
            if not self._launched and row["confirmedControl"]["throttle"] > 0:
                self._launch_frames += 1
            return
        self.terminal = True
        row.update(phase="safe-stop", reason="native-control-unconfirmed", controlMismatch=self._last_control)
