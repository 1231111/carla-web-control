"""CARLA official PID functional baseline, explicitly using map/actor truth.

This is a control reference for exercising the loop, never a tested perception
or planning AI. It computes a command only: the leased provider owns all writes.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import math
from copy import deepcopy
from pathlib import Path
import sys
import time
import uuid

from .execution_kernel import ExecutionNotApplied
from .braking_contract import CONTRACT_VERSION, make_braking_output, validate_braking_input, validate_braking_output

RUNTIME = "carla-pid-baseline/v1"
DT = .05
BRAKING_LIMITS = {"minimumDistanceM": (6., 30.), "reactionTimeSec": (0., 3.),
    "comfortableDecelMps2": (1., 6.), "lateralMarginM": (.5, 5.), "brakeStrength": (.1, 1.)}


def _fail(code, message):
    raise ExecutionNotApplied(code, message)


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def braking_configuration(value):
    """Validate an optional immutable early-braking policy, never safety limits."""
    if (not isinstance(value, dict) or set(value) != {"enabled", *BRAKING_LIMITS}
            or type(value["enabled"]) is not bool):
        _fail("invalid_baseline_configuration", "braking requires enabled and every bounded early-braking parameter")
    for key, (lower, upper) in BRAKING_LIMITS.items():
        if not _finite(value[key]) or not lower <= value[key] <= upper:
            _fail("invalid_baseline_configuration", f"braking.{key} must be a finite number from {lower} to {upper}")
    return deepcopy(value)


def official_pid_factory(carla_root):
    """Resolve the already installed official module, without installing code."""
    root = (Path(carla_root) / "PythonAPI" / "carla").resolve()
    source = root / "agents" / "navigation" / "controller.py"
    if not source.is_file():
        _fail("baseline_unavailable", "Installed CARLA official PID controller is unavailable")
    if str(root) not in sys.path:
        sys.path.append(str(root))
    try:
        module = importlib.import_module("agents.navigation.controller")
    except ImportError as exc:
        raise ExecutionNotApplied("baseline_unavailable", "Official PID dependencies are unavailable; none were installed") from exc
    if Path(module.__file__).resolve() != source:
        _fail("baseline_module_conflict", "PID module is not from the configured CARLA PythonAPI")
    controller_type = module.VehiclePIDController
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    def build(world, ego, algorithm_snapshot):
        from .brake_service_client import RemoteBrakePlugin
        from .wasm_brake_plugin import WasmBrakePlugin
        configuration = (algorithm_snapshot.get("params") or {}).get("brakePlugin")
        plugin = (WasmBrakePlugin.from_snapshot(algorithm_snapshot) if isinstance(configuration, dict) and configuration.get("transport") == "wasm"
            else RemoteBrakePlugin.from_snapshot(algorithm_snapshot))
        try:
            return CarlaPIDBaseline(world, ego, algorithm_snapshot, controller_factory=controller_type,
                implementation_hash=source_hash, brake_plugin=plugin)
        except BaseException:
            if callable(getattr(plugin, "close", None)): plugin.close()
            raise
    return build


class CarlaPIDBaseline:
    def __init__(self, world, ego, algorithm_snapshot, *, controller_factory,
                 implementation_hash=None, monotonic=time.perf_counter, brake_plugin=None):
        params = algorithm_snapshot.get("params") if isinstance(algorithm_snapshot, dict) else None
        allowed = {"runtime", "targetSpeedKmh", "lookaheadM", "maxSteps"}
        if (not isinstance(params, dict) or not allowed <= set(params) <= allowed | {"braking", "brakePlugin"} or params["runtime"] != RUNTIME
                or algorithm_snapshot.get("type") != "control" or algorithm_snapshot.get("protocol") != "none"):
            _fail("invalid_baseline_configuration", "PID baseline requires an explicit complete control/none configuration")
        speed, lookahead, steps = (params[key] for key in ("targetSpeedKmh", "lookaheadM", "maxSteps"))
        if (not _finite(speed) or not 0 <= speed <= 10 or not _finite(lookahead) or not 1 <= lookahead <= 15
                or type(steps) is not int or not 1 <= steps <= 60):
            _fail("invalid_baseline_configuration", "Baseline requires target 0..10 km/h, lookahead 1..15 m and 1..60 steps")
        self._world, self._ego, self._clock = world, ego, monotonic
        self._speed, self._lookahead, self._limit = speed, lookahead, steps
        self._braking = braking_configuration(params["braking"]) if "braking" in params else None
        self._plugin, self._timeouts, self._previous_control = brake_plugin, 0, None
        self._pending_control = None
        if "brakePlugin" in params and brake_plugin is None:
            _fail("invalid_baseline_configuration", "The bound external braking plugin is not available")
        self._context = {"algorithmVersionId": (f'{algorithm_snapshot["id"]}@v{algorithm_snapshot["version"]}'
            if algorithm_snapshot.get("id") and type(algorithm_snapshot.get("version")) is int else None),
            "source": {"engine": "carla", "gatewayId": None, "worldId": None, "egoId": ego.id,
                "cameraId": None, "runRecordId": None, "inputSource": "native-map-and-actor-ground-truth"}}
        self._steps, self._source_hash = 0, implementation_hash
        self._controller = controller_factory(ego,
            args_lateral={"K_P": 1.95, "K_I": .05, "K_D": .01, "dt": DT},
            args_longitudinal={"K_P": 1., "K_I": 0., "K_D": 0., "dt": DT},
            max_throttle=.3, max_brake=1., max_steering=.6)

    def bind_execution_context(self, binding):
        """Called once by the provider with the same immutable leased binding."""
        if self._steps or not isinstance(binding, dict) or not isinstance(binding.get("source"), dict):
            _fail("braking_binding_invalid", "Braking execution context requires the original pre-step Run binding")
        source = binding["source"]
        if source.get("egoId") != self._ego.id:
            _fail("braking_binding_invalid", "Braking execution context ego does not match the native actor")
        self._context = {"algorithmVersionId": binding.get("algorithmVersionId"),
            "source": {"engine": "carla", "gatewayId": binding.get("gatewayId"), "worldId": source.get("worldId"),
                "egoId": source.get("egoId"), "cameraId": source.get("cameraId"), "runRecordId": binding.get("runRecordId"),
                "inputSource": "native-map-and-actor-ground-truth"}}

    def confirm_control(self, algorithm_step):
        """Only the provider calls this after apply_control and verified tick."""
        if (self._pending_control is not None and isinstance(algorithm_step, dict)
                and algorithm_step.get("observation", {}).get("brakingInput", {}).get("requestId") == self._pending_control[0]
                and algorithm_step.get("control") == self._pending_control[1]):
            self._previous_control = deepcopy(self._pending_control[1])
            self._pending_control = None

    def close(self):
        if callable(getattr(self._plugin, "close", None)):
            self._plugin.close()
        self._previous_control = self._pending_control = None

    def step(self):
        self._pending_control = None
        if self._steps >= self._limit:
            _fail("baseline_step_limit", "The bound algorithm step limit is reached; stop this Run")
        started = self._clock()
        snapshot = self._world.get_snapshot()
        frame = getattr(snapshot, "frame", None)
        sim = getattr(getattr(snapshot, "timestamp", None), "elapsed_seconds", None)
        if type(frame) is not int or frame < 0 or not _finite(sim) or sim < 0:
            _fail("baseline_clock_missing", "Native input frame/simulation time is missing")
        actor = snapshot.find(self._ego.id)
        if actor is None:
            _fail("baseline_actor_missing", "Ego is absent from this native input snapshot")
        transform, velocity = actor.get_transform(), actor.get_velocity()
        pose = {key: getattr(transform.location, key, None) for key in ("x", "y", "z")}
        vector = [getattr(velocity, key, None) for key in ("x", "y", "z")]
        yaw = getattr(transform.rotation, "yaw", None)
        if not all(_finite(value) for value in [*pose.values(), *vector, yaw]):
            _fail("baseline_state_missing", "Native ego pose/velocity is invalid")
        speed = math.sqrt(sum(value * value for value in vector))
        native_map = self._world.get_map()
        waypoint = native_map.get_waypoint(transform.location, project_to_road=False)
        if waypoint is None:
            _fail("baseline_route_missing", "Ego is not on a native road waypoint; no route is fabricated")
        lane_yaw = getattr(getattr(getattr(waypoint, "transform", None), "rotation", None), "yaw", None)
        if not _finite(lane_yaw) or math.cos(math.radians(lane_yaw - yaw)) <= .5:
            _fail("baseline_route_misaligned", "Ego heading is not aligned within 60 degrees of its native driving lane")
        successors = list(waypoint.next(self._lookahead))
        if len(successors) != 1:
            _fail("baseline_route_ambiguous", "The map has no unique forward waypoint; an explicit route is required")
        target = successors[0]
        target_pose = {key: getattr(target.transform.location, key, None) for key in ("x", "y", "z")}
        if not all(_finite(value) for value in target_pose.values()):
            _fail("baseline_route_missing", "Native target waypoint is invalid")
        forward = ((target_pose["x"] - pose["x"]) * math.cos(math.radians(yaw))
            + (target_pose["y"] - pose["y"]) * math.sin(math.radians(yaw)))
        if forward <= .1:
            _fail("baseline_target_behind", "Native successor is not ahead of ego; no automatic U-turn is planned")
        hazard = self._hazard(transform, speed)
        decision_started = self._clock()
        command = self._controller.run_step(0. if hazard else self._speed, target)
        control = {key: getattr(command, key, None) for key in ("throttle", "steer", "brake")}
        if (not all(_finite(value) for value in control.values()) or not 0 <= control["throttle"] <= 1
                or not -1 <= control["steer"] <= 1 or not 0 <= control["brake"] <= 1):
            _fail("baseline_invalid_control", "Official PID returned an invalid control command")
        observed = time.time()
        braking_input = validate_braking_input({"schemaVersion": CONTRACT_VERSION, "requestId": str(uuid.uuid4()),
            **deepcopy(self._context), "frame": frame, "simulationTime": sim, "observedAt": observed, "deadlineAt": observed + .05,
            "vehicle": {"speedMps": speed, "positionM": pose, "headingDeg": yaw}, "participants": self._participant_observation,
            "trafficLightState": self._traffic_light_state, "candidateControl": control,
            "mandatoryBrake": bool(hazard and hazard["policy"] == "mandatory-safety"), "braking": deepcopy(self._braking)})
        local_brake = (1. if hazard["policy"] == "mandatory-safety" else self._braking["brakeStrength"]) if hazard else 0.
        local_output = make_braking_output(braking_input, local_brake, hazard["policy"] if hazard else "no-local-hazard")
        plugin_output = None
        plugin_policy = {"state": "ok", "reason": "built-in-braking", "consecutiveTimeouts": 0}
        if self._plugin is not None:
            try:
                plugin_output = validate_braking_output(self._plugin(deepcopy(braking_input)), braking_input)
                self._timeouts = 0
                plugin_policy = {"state": "ok", "reason": "external-output-validated", "consecutiveTimeouts": 0}
                requested = max(control["brake"], local_brake, plugin_output["brake"])
                control = {"throttle": 0. if requested > 0 else control["throttle"], "steer": control["steer"], "brake": requested}
            except TimeoutError:
                self._timeouts += 1
                if self._previous_control is not None and self._timeouts < 3:
                    control = deepcopy(self._previous_control)
                    plugin_policy = {"state": "hold", "reason": "external-timeout-hold-previous-confirmed-control", "consecutiveTimeouts": self._timeouts}
                else:
                    control = {"throttle": 0., "steer": control["steer"], "brake": 1.}
                    plugin_policy = {"state": "safe-stop", "reason": "external-timeout-no-previous-or-limit", "consecutiveTimeouts": self._timeouts}
            except Exception as exc:
                control = {"throttle": 0., "steer": control["steer"], "brake": 1.}
                # Do not include endpoint URLs or arbitrary plugin messages.
                plugin_policy = {"state": "safe-stop", "reason": f"external-response-invalid:{type(exc).__name__}", "consecutiveTimeouts": self._timeouts}
            if plugin_policy["state"] == "safe-stop" and callable(getattr(self._plugin, "close", None)):
                self._plugin.close()
        if local_brake > 0:
            control = {"throttle": 0., "steer": control["steer"], "brake": max(control["brake"], local_brake)}
        confirmation = self._world.get_snapshot()
        if (confirmation.frame != frame or confirmation.timestamp.elapsed_seconds != sim):
            _fail("baseline_input_changed", "World advanced while computing the baseline command")
        if self._plugin is not None and plugin_policy["state"] == "ok":
            self._pending_control = (braking_input["requestId"], deepcopy(control))
        # Full input is delivered to the plugin, but a Run receipt stays bounded
        # even when the world contains thousands of participants.
        braking_evidence = {key: deepcopy(value) for key, value in braking_input.items() if key != "participants"}
        braking_evidence["participantCount"] = len(braking_input["participants"])
        braking_evidence["inputHash"] = hashlib.sha256(json.dumps(braking_input, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        braking_evidence["participantPreview"] = deepcopy(braking_input["participants"][:4])
        finished = self._clock()
        self._steps += 1
        return {"control": control,
            "observation": {"frame": frame, "simulationTime": sim, "actorId": self._ego.id,
                "pose": {**pose, "yaw": yaw}, "speedMps": speed,
                "waypoint": {**target_pose, "roadId": target.road_id, "laneId": target.lane_id},
                "targetSpeedKmh": self._speed, "appliedTargetSpeedKmh": 0. if hazard else self._speed,
                "hazard": hazard, "inputSource": "native-map-and-actor-ground-truth",
                "braking": {"configuration": deepcopy(self._braking), "mandatorySafetyProtection": True},
                "brakingInput": braking_evidence, "brakingOutput": local_output, "brakePluginOutput": plugin_output,
                "brakePluginPolicy": plugin_policy,
                "runtime": RUNTIME, "implementationHash": self._source_hash, "stepIndex": self._steps},
            "timing": {"acquisitionMs": max(0., (decision_started - started) * 1000),
                "decisionMs": max(0., (finished - decision_started) * 1000),
                "totalMs": max(0., (finished - started) * 1000)}}

    def _hazard(self, transform, speed):
        self._participant_observation, self._traffic_light_state = [], None
        if self._ego.is_at_traffic_light():
            light = self._ego.get_traffic_light()
            state = str(light.get_state()) if light is not None else None
            self._traffic_light_state = state
            if state is None or state.rsplit(".", 1)[-1].lower() in {"red", "yellow", "unknown", "off"}:
                # A confirmed signal stop does not depend on an unnecessary
                # participant scan succeeding before the mandatory brake.
                return {"kind": "traffic-light", "state": state, "policy": "mandatory-safety"}
        actors = self._world.get_actors()
        if len(actors) > 4096:
            _fail("baseline_actor_capacity", "Native hazard scan exceeds the bounded actor budget")
        heading = math.radians(transform.rotation.yaw)
        front_x, front_y = math.cos(heading), math.sin(heading)
        braking_range = max(6., speed * speed / 6. + 3.)
        early = self._braking if self._braking and self._braking["enabled"] else None
        early_range = (max(early["minimumDistanceM"], speed * early["reactionTimeSec"]
            + speed * speed / (2. * early["comfortableDecelMps2"])) if early else 0.)
        safety_hazards, early_hazards = [], []
        for actor in actors:
            if actor.id == self._ego.id or not actor.type_id.startswith(("vehicle.", "walker.")):
                continue
            location = actor.get_location()
            values = [getattr(location, key, None) for key in ("x", "y", "z")]
            if not all(_finite(value) for value in values):
                _fail("baseline_hazard_missing", "Native participant location is invalid")
            dx, dy = location.x - transform.location.x, location.y - transform.location.y
            forward, lateral = dx * front_x + dy * front_y, -dx * front_y + dy * front_x
            self._participant_observation.append({"actorId": actor.id, "typeId": actor.type_id, "forwardM": forward,
                "lateralM": lateral, "verticalM": location.z - transform.location.z})
            if -.5 <= forward <= braking_range and abs(lateral) <= 2. and abs(location.z - transform.location.z) <= 3.:
                safety_hazards.append({"kind": "native-participant", "actorId": actor.id, "typeId": actor.type_id,
                    "forwardM": forward, "lateralM": lateral, "policy": "mandatory-safety", "thresholdM": braking_range})
            elif (early and -.5 <= forward <= early_range and abs(lateral) <= early["lateralMarginM"]
                    and abs(location.z - transform.location.z) <= 3.):
                early_hazards.append({"kind": "native-participant", "actorId": actor.id, "typeId": actor.type_id,
                    "forwardM": forward, "lateralM": lateral, "policy": "configured-early", "thresholdM": early_range})
        # Actor iteration order cannot allow a mild early command to hide a
        # nearer mandatory stop. This policy cannot disable the original guard.
        hazards = safety_hazards or early_hazards
        return min(hazards, key=lambda item: item["forwardM"]) if hazards else None
