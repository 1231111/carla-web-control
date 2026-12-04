"""Explicit existing-world synchronous provider, inactive until service wiring.

No CARLA import, connection, map load, spawn, destroy or implicit tick lives here.
The runtime owner injects existing handles and a shared MutationGate ticket.
Only an explicit step/advance issues one world.tick; no background loop is made.
"""
from __future__ import annotations

from copy import copy, deepcopy
import hashlib
import json
import math
import threading
import time

from .execution_kernel import ExecutionError, ExecutionNotApplied
from .scene_preparation import compile_existing_scene
from .native_scene import capture_native_scene, NativeSceneError, WEATHER_FIELDS, WEATHER_REQUIRED

try:
    from infrastructure.carla.camera_geometry import relative_camera_mount
except ModuleNotFoundError:
    from backend.infrastructure.carla.camera_geometry import relative_camera_mount


STATES = {"start": ({"READY"}, "RUNNING"), "pause": ({"RUNNING"}, "PAUSED"),
    "resume": ({"PAUSED"}, "RUNNING"), "step": ({"PAUSED"}, "PAUSED"),
    "advance": ({"RUNNING"}, "RUNNING"), "stop": ({"READY", "RUNNING", "PAUSED"}, "STOPPED")}
DT = .05


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _hash(value):
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(raw) > 2 * 1024 * 1024:
            return None
        return hashlib.sha256(raw).hexdigest()
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None


def _number(value):
    return float(value) if _finite(value) else None


def _clock(snapshot):
    frame = getattr(snapshot, "frame", None)
    elapsed = getattr(getattr(snapshot, "timestamp", None), "elapsed_seconds", None)
    if type(frame) is not int or frame < 0 or not _finite(elapsed) or elapsed < 0:
        raise ExecutionError("invalid_native_clock", "Native snapshot frame/simulation time is unavailable")
    return frame, float(elapsed)


def _pose(transform):
    return {**{key: _number(getattr(transform.location, key, None)) for key in ("x", "y", "z")},
        "yaw": _number(getattr(transform.rotation, "yaw", None))}


def _settings_equal(first, second):
    # Every locally visible saved field must be restored, not only sync/dt.
    keys = {key for key in dir(first) if not key.startswith("_") and not callable(getattr(first, key, None))}
    if not keys:
        return False
    for key in keys:
        left, right = getattr(first, key, None), getattr(second, key, None)
        if _finite(left) and _finite(right):
            if abs(left - right) > 1e-9:
                return False
        elif left != right:
            return False
    return True


class CarlaRuntimeProvider:
    def __init__(self, read_runtime, read_session, gate, read_ticket, *, control_factory,
                 read_profile=None, baseline_factory=None, settings_factory=None, participants=None, wall_clock=time.time, monotonic=time.monotonic):
        self._runtime, self._session, self._gate, self._ticket = read_runtime, read_session, gate, read_ticket
        self._control_factory, self._profile = control_factory, read_profile
        self._baseline_factory, self._baseline = baseline_factory, None
        self._brake_fault = None
        self._settings_factory = settings_factory
        self._participants = participants
        self._wall, self._mono = wall_clock, monotonic
        self._lock = threading.Lock()
        self._saved_settings = None
        self._world = self._ego = None
        self._binding = None
        self._phase = "IDLE"
        self._last_frame = self._last_sim = None

    @property
    def has_active_settings(self):
        return self._saved_settings is not None

    def capabilities(self):
        return {"runLifecycle": True, "pause": True, "synchronousStep": True,
            "algorithmExecution": False, "rawRecording": False}

    def _handles(self, binding):
        runtime = self._runtime()
        session = self._session()
        if not isinstance(runtime, dict) or not isinstance(session, dict) or session.get("connected") is not True:
            raise ExecutionError("disconnected", "Runtime/session source is not connected")
        world, ego = runtime.get("world"), runtime.get("ego")
        if world is None or ego is None or str(getattr(world, "id", "")) != binding["source"]["worldId"] or getattr(ego, "id", None) != binding["source"]["egoId"]:
            raise ExecutionError("source_changed", "Injected world/ego differs from the admitted binding")
        expected = {key: binding[key] for key in ("gatewayId", "source")}
        if {key: session.get(key) for key in expected} != expected:
            raise ExecutionError("source_changed", "Gateway/source changed before native access")
        sensors = runtime.get("sensors")
        if not isinstance(sensors, dict):
            raise ExecutionError("missing_sensor_identity", "Injected sensor handles are unavailable")
        session_rows = session.get("sensors")
        if not isinstance(session_rows, list):
            raise ExecutionError("missing_sensor_identity", "Current sensor identities are unavailable")
        fields = ("kind", "sensorId", "parentId", "generation")
        current_rows = [{key: row.get(key) for key in fields} for row in session_rows if isinstance(row, dict)]
        if sorted(current_rows, key=lambda row: str(row["kind"])) != binding["sensors"]:
            raise ExecutionError("source_changed", "Sensor identity/generation changed before native access")
        for row in binding["sensors"]:
            if row["sensorId"] is None:
                continue
            actor = sensors.get(row["kind"])
            if (actor is None or getattr(actor, "id", None) != row["sensorId"]
                    or getattr(getattr(actor, "parent", None), "id", None) != row["parentId"]):
                raise ExecutionError("source_changed", "Native sensor Actor/parent differs from admitted identity")
        if self._saved_settings is not None and (world is not self._world or ego is not self._ego):
            raise ExecutionError("source_changed", "World/ego handles changed while native settings are owned")
        return runtime, session

    def collect_profile(self, binding):
        """Read actual getters only; absent physical semantics stay absent.

        Weather labels, friction, generic noise and wheelbase are deliberately
        not invented from requested values or prior UI/cache declarations.
        """
        started = self._mono()
        deadline = started + 2.
        def collected():
            if self._mono() > deadline:
                raise ExecutionError("native_collection_timeout", "Native profile collection exceeded its two-second admission budget")
        runtime, session = self._handles(binding)
        world, ego = runtime["world"], runtime["ego"]
        collected()
        if world.get_settings().synchronous_mode is not False:
            raise ExecutionError("synchronous_capture_blocked", "A native capture cannot wait for a frame in an owned or foreign synchronous world")
        collected()
        snap = world.get_snapshot()
        frame, sim = _clock(snap)
        frame_arrived = None
        wait_for_frame = getattr(world, "wait_for_tick", None)
        if callable(wait_for_frame):
            # CARLA's wait_for_tick waits for a server frame event; it does not
            # tick the world. Its return time is a local receive observation,
            # unlike Timestamp.platform_timestamp from another clock domain.
            collected()
            newer = wait_for_frame(min(1., max(0., deadline - self._mono())))
            frame_arrived = self._mono()
            new_frame, new_sim = _clock(newer)
            if new_frame <= frame or new_sim <= sim:
                raise ExecutionError("native_frame_not_advanced", "The read-only frame event did not deliver a new native frame")
            snap, frame, sim = newer, new_frame, new_sim
        collected()
        ego_frame = snap.find(ego.id)
        if ego_frame is None:
            raise ExecutionError("missing_native_actor", "Ego is absent from the native world snapshot")
        transform, velocity = ego_frame.get_transform(), ego_frame.get_velocity()
        components = [getattr(velocity, key, None) for key in ("x", "y", "z")]
        speed = math.sqrt(sum(value * value for value in components)) if all(_finite(value) for value in components) else None
        physics = ego.get_physics_control()
        collected()
        raw_weather = world.get_weather()
        collected()
        weather = {key: _number(getattr(raw_weather, key, None)) for key in sorted(WEATHER_FIELDS)
                   if key in WEATHER_REQUIRED or hasattr(raw_weather, key)}
        attributes = dict(getattr(ego, "attributes", {}))
        rows = {row["kind"]: row for row in session["sensors"]}
        sensors = []
        for kind, actor in sorted(runtime["sensors"].items()):
            row = rows.get(kind)
            if row is None:
                raise ExecutionError("source_changed", "Unbound sensor exists in native runtime")
            mount = None
            sensor_frame = snap.find(actor.id)
            if sensor_frame is not None:
                relative = relative_camera_mount(sensor_frame.get_transform(), transform)
                if relative is not None:
                    mount = {"position": relative["location"], "rotation": relative["rotation"]}
            sensors.append({"kind": kind, "sensorId": actor.id, "parentId": getattr(getattr(actor, "parent", None), "id", None),
                "generation": row.get("generation"), "typeId": getattr(actor, "type_id", None),
                "mount": mount, "attributes": dict(getattr(actor, "attributes", {}))})
        auxiliary = []
        for kind, row in sorted(rows.items()):
            if kind in runtime["sensors"]:
                continue
            if row.get("sensorId") is not None or kind != "ultrasonic":
                raise ExecutionError("missing_native_sensor", "A session sensor has no verified native Actor or supported auxiliary model")
            auxiliary.append({**{key: row.get(key) for key in ("kind", "sensorId", "parentId", "generation")},
                              "model": "ray-proximity", "policy": "observe-only"})
        map_id = world.get_map().name
        collected()
        self._handles(binding)
        collected()
        completed_at = self._wall()
        elapsed_ms = max(0., (self._mono() - started) * 1000)
        cached_clock = session.get("clock") or {}
        prior_age = cached_clock.get("ageMs")
        # get_snapshot may return CARLA client-side cached data. A getter's
        # duration is not measurement age: retain a verified same-frame age,
        # or report missing freshness instead of renewing an old native frame.
        age_ms = (max(0., (self._mono() - frame_arrived) * 1000) if frame_arrived is not None else
            prior_age + elapsed_ms if _finite(prior_age) and prior_age >= 0
            and cached_clock.get("frame") == frame and cached_clock.get("simulationTime") == sim else None)
        return {"gatewayId": session["gatewayId"], "source": deepcopy(session["source"]), "observedAt": completed_at,
            "clock": {"frame": frame, "simulationTime": sim, "ageMs": age_ms},
            "clockFreshness": "native-frame-arrival" if frame_arrived is not None else "verified-session-frame" if age_ms is not None else "unavailable",
            "mapId": map_id,
            "ego": {"actorId": ego.id, "typeId": ego.type_id, "pose": _pose(transform), "speedMps": speed,
                "color": attributes.get("color"), "physics": {"massKg": _number(getattr(physics, "mass", None)), "nativeModel": "carla-native"}},
            "sensors": sensors, "auxiliarySources": auxiliary, "environment": weather}

    def capture_scene(self, scene_id, name):
        """One explicit read-only capture; no lease, default scene or write."""
        if not self._lock.acquire(blocking=False):
            raise ExecutionNotApplied("provider_busy", "Native provider has an actual operation in flight")
        try:
            if self._saved_settings is not None:
                raise ExecutionNotApplied("synchronous_capture_blocked", "Capture is unavailable while this provider owns synchronous world settings")
            session = self._session()
            binding = {key: deepcopy(session.get(key)) for key in ("gatewayId", "source", "sensors")}
            if isinstance(binding["sensors"], list):
                fields = ("kind", "sensorId", "parentId", "generation")
                binding["sensors"] = sorted(({key: row.get(key) for key in fields} for row in binding["sensors"]), key=lambda row: str(row["kind"]))
            profile = self.collect_profile(binding)
            try:
                snapshot = capture_native_scene(profile, scene_id, name)
            except NativeSceneError as error:
                rejected = ExecutionNotApplied("native_capture_incomplete", str(error))
                rejected.preparation = {"mode": "bind-existing", "preparationReady": False,
                                        "checks": error.checks, "operations": []}
                raise rejected from error
            return {"snapshot": snapshot, "profileHash": _hash(profile), "observedAt": profile["observedAt"],
                    "limitations": ["Preserves the identified existing world; captured pose/speed are observations, not spawn constraints.",
                        "Native physics mass and measured attributes/weather are checked; physical accuracy and road friction are not certified.",
                        "Ray proximity is observe-only, not acoustic ultrasound; algorithm execution and recording are separate capabilities."]}
        finally:
            self._lock.release()

    def _guard(self, binding, guard, ticket):
        guard()
        self._gate.check(ticket)
        return self._handles(binding)[0]

    def _owned_settings(self, world):
        actual = world.get_settings()
        if actual.synchronous_mode is not True or not _finite(actual.fixed_delta_seconds) or abs(actual.fixed_delta_seconds - DT) > 1e-9:
            raise ExecutionError("settings_changed", "Owned synchronous settings changed outside this execution")
        return actual

    def _copy_settings(self, original):
        # CARLA's Boost.Python WorldSettings does not support copy/pickle.
        # Construct a separate local settings value and copy every exposed
        # field, retaining None fixed_delta_seconds and source quality flags.
        if self._settings_factory is None:
            try:
                result = copy(original)
            except Exception as exc:
                raise ExecutionNotApplied("settings_not_copyable", "Native WorldSettings requires its configured local factory") from exc
        else:
            result = self._settings_factory()
            for key in dir(original):
                if not key.startswith("_") and not callable(getattr(original, key, None)):
                    setattr(result, key, getattr(original, key))
        if result is original or not _settings_equal(original, result):
            raise ExecutionNotApplied("settings_not_copyable", "Independent native settings did not preserve every visible field")
        return result

    def _result(self, state, world, **extra):
        frame, sim = _clock(world.get_snapshot())
        return {"state": state, "frame": frame, "simulationTime": sim, "controlPolicy": "external-step", **extra}

    def execute(self, *, binding, action, payload, guard):
        if not self._lock.acquire(blocking=False):
            raise ExecutionNotApplied("provider_busy", "Native provider has an actual operation in flight")
        wrote = False
        initializing_baseline = None
        try:
            ticket = self._ticket()
            with self._gate.execution(ticket):
                runtime = self._guard(binding, guard, ticket)
                world, ego = runtime["world"], runtime["ego"]
                if action == "initialize":
                    required = {"mode", "snapshot", "snapshotHash", "algorithmSnapshot", "controlPolicy"}
                    if (not isinstance(payload, dict) or set(payload) != required or payload["mode"] != "bind-existing"
                            or payload["controlPolicy"] != "external-step" or not isinstance(payload["snapshot"], dict)
                            or not isinstance(payload["algorithmSnapshot"], dict)
                            or payload["snapshotHash"] != binding["sceneSnapshotHash"]
                            or _hash(payload["snapshot"]) != binding["sceneSnapshotHash"]
                            or _hash(payload["algorithmSnapshot"]) != binding["algorithmSnapshotHash"]):
                        raise ExecutionNotApplied("invalid_initialize_payload", "Initialize requires exact bound snapshot/algorithm hashes, bind-existing and external-step")
                    if self._saved_settings is not None or self._phase not in {"IDLE", "STOPPED"}:
                        raise ExecutionNotApplied("provider_state_conflict", "Provider already owns native settings")
                    algorithm = payload["algorithmSnapshot"]
                    params = algorithm.get("params") if isinstance(algorithm.get("params"), dict) else {}
                    baseline = None
                    if params.get("runtime") == "carla-pid-baseline/v1":
                        if self._baseline_factory is None:
                            raise ExecutionNotApplied("unsupported_algorithm", "The declared native PID baseline factory is not installed")
                        baseline = self._baseline_factory(world, ego, deepcopy(algorithm))
                        initializing_baseline = baseline
                        if baseline is None or not callable(getattr(baseline, "step", None)):
                            raise ExecutionNotApplied("unsupported_algorithm", "The declared native PID baseline has no synchronous step")
                        if hasattr(baseline, "bind_execution_context"):
                            baseline.bind_execution_context(binding)
                    before = world.get_settings()
                    if before.synchronous_mode is not False:
                        raise ExecutionNotApplied("foreign_synchronous_owner", "World is already synchronous or its prior mode is unknown")
                    profile = self._profile() if self._profile is not None else self.collect_profile(binding)
                    preparation = compile_existing_scene(payload["snapshot"], profile, binding)
                    if not preparation["preparationReady"]:
                        error = ExecutionNotApplied("scene_preparation_failed", "Existing scene constraints do not match the measured native profile")
                        error.preparation = preparation
                        raise error
                    preview_frame, preview_sim = _clock(world.get_snapshot())
                    provisional = {"state": "READY", "frame": preview_frame, "simulationTime": preview_sim,
                        "preparation": preparation, "controlPolicy": "external-step"}
                    # Native writes must not precede a known receipt-size fault.
                    try:
                        receipt_size = len(json.dumps(provisional, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8"))
                    except (TypeError, ValueError, OverflowError, RecursionError) as error:
                        raise ExecutionNotApplied("invalid_preparation_result", "Preparation result is not finite JSON") from error
                    if receipt_size > 65536:
                        raise ExecutionNotApplied("preparation_result_too_large", "Prepared native result exceeds the bounded receipt size")
                    configured = self._copy_settings(before)
                    configured.synchronous_mode, configured.fixed_delta_seconds = True, DT
                    if configured is before:
                        raise ExecutionNotApplied("settings_not_copyable", "Native settings cannot be independently copied")
                    self._guard(binding, guard, ticket)
                    current_before = world.get_settings()
                    if not _settings_equal(before, current_before):
                        raise ExecutionNotApplied("settings_changed", "Native settings changed during preparation")
                    self._guard(binding, guard, ticket)
                    self._saved_settings, self._world, self._ego, self._binding = before, world, ego, deepcopy(binding)
                    wrote = True
                    world.apply_settings(configured)
                    self._owned_settings(world)
                    if self._participants is not None:
                        self._participants.traffic_clock(world, True, lambda: self._guard(binding, guard, ticket))
                    frame, sim = _clock(world.get_snapshot())
                    self._last_frame, self._last_sim, self._phase = frame, sim, "READY"
                    self._baseline = baseline
                    initializing_baseline = None
                    self._brake_fault = None
                    return {"state": "READY", "frame": frame, "simulationTime": sim, "preparation": preparation, "controlPolicy": "external-step"}

                if action not in STATES or not isinstance(payload, dict):
                    raise ExecutionNotApplied("unsupported_action", "Unknown native action")
                if self._binding != binding or self._saved_settings is None:
                    raise ExecutionNotApplied("provider_not_initialized", "The exact existing-world binding is not initialized")
                allowed, target = STATES[action]
                if self._phase not in allowed:
                    raise ExecutionNotApplied("provider_state_conflict", "Action differs from the last native confirmed phase")
                if set(payload) - ({"control"} if action in {"step", "advance"} else set()):
                    raise ExecutionNotApplied("invalid_payload", "Only an optional strict control object is supported for step/advance")
                control = None
                algorithm_step = None
                if self._baseline is not None and action in {"step", "advance"} and payload:
                    raise ExecutionNotApplied("algorithm_control_conflict", "Bound PID steps do not accept external control overrides")
                if "control" in payload:
                    fields = payload["control"]
                    if (not isinstance(fields, dict) or set(fields) != {"throttle", "steer", "brake"}
                            or not all(_finite(value) for value in fields.values())
                            or not 0 <= fields["throttle"] <= 1 or not -1 <= fields["steer"] <= 1 or not 0 <= fields["brake"] <= 1):
                        raise ExecutionNotApplied("invalid_control", "Throttle/brake must be finite [0,1], steer finite [-1,1]")
                    control = self._control_factory(**fields)
                self._owned_settings(world)
                if action in {"step", "advance"}:
                    if self._brake_fault:
                        raise ExecutionNotApplied("brake_plugin_safe_stop", "制动插件已触发安全停车，请停止当前 Run 并核对插件配置")
                    frame, sim = _clock(world.get_snapshot())
                    if frame != self._last_frame or abs(sim - self._last_sim) > 1e-6:
                        raise ExecutionNotApplied("foreign_tick", "Another world tick occurred outside this explicit execution")
                    if self._baseline is not None:
                        algorithm_step = self._baseline.step()
                        if not isinstance(algorithm_step, dict) or set(algorithm_step) != {"control", "observation", "timing"}:
                            raise ExecutionNotApplied("invalid_algorithm_result", "PID step requires control, observation and timing")
                        fields, observation, timing = (algorithm_step[key] for key in ("control", "observation", "timing"))
                        if (not isinstance(fields, dict) or set(fields) != {"throttle", "steer", "brake"}
                                or not all(_finite(value) for value in fields.values())
                                or not 0 <= fields["throttle"] <= 1 or not -1 <= fields["steer"] <= 1 or not 0 <= fields["brake"] <= 1
                                or not isinstance(observation, dict) or type(observation.get("frame")) is not int
                                or observation["frame"] != frame or not _finite(observation.get("simulationTime"))
                                or abs(observation["simulationTime"] - sim) > 1e-6
                                or not isinstance(timing, dict) or _hash(algorithm_step) is None):
                            raise ExecutionNotApplied("invalid_algorithm_result", "PID step returned invalid control, observation, or finite timing evidence")
                        encoded = json.dumps(algorithm_step, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
                        if len(encoded) > 32768:
                            raise ExecutionNotApplied("algorithm_result_too_large", "PID evidence exceeds the bounded execution result")
                        algorithm_step = deepcopy(algorithm_step)
                        control = self._control_factory(**fields)
                    if control is not None:
                        self._guard(binding, guard, ticket); wrote = True
                        ego.apply_control(control)
                    if self._participants is not None:
                        self._guard(binding, guard, ticket)
                        wrote = True
                        self._participants.before_owned_tick(world, sim, lambda: self._guard(binding, guard, ticket))
                    self._guard(binding, guard, ticket); wrote = True
                    advanced = world.tick()
                    frame, sim = _clock(world.get_snapshot())
                    if type(advanced) is not int or frame != advanced or frame != self._last_frame + 1 or abs(sim - self._last_sim - DT) > 1e-6:
                        raise ExecutionError("invalid_tick_confirmation", "Native tick did not confirm exactly one .05-second step")
                    self._last_frame, self._last_sim = frame, sim
                    if algorithm_step is not None:
                        if hasattr(self._baseline, "confirm_control"):
                            self._baseline.confirm_control(algorithm_step)
                        policy = algorithm_step["observation"].get("brakePluginPolicy") or {}
                        if policy.get("state") == "safe-stop":
                            self._brake_fault = policy
                elif action == "stop":
                    if callable(getattr(self._baseline, "close", None)):
                        self._baseline.close()
                    brake = self._control_factory(throttle=0., steer=0., brake=1.)
                    self._guard(binding, guard, ticket); wrote = True
                    ego.apply_control(brake)
                    if self._participants is not None:
                        self._participants.traffic_clock(world, False, lambda: self._guard(binding, guard, ticket))
                    self._guard(binding, guard, ticket); wrote = True
                    world.apply_settings(self._saved_settings)
                    if not _settings_equal(self._saved_settings, world.get_settings()):
                        raise ExecutionError("settings_restore_unconfirmed", "Native settings restoration is not confirmed")
                    result = self._result(target, world)
                    self._saved_settings = None
                    self._world = self._ego = self._binding = None
                    self._baseline = None
                    self._phase = target
                    return result
                result = self._result(target, world)
                if algorithm_step is not None:
                    result["algorithmStep"] = algorithm_step
                self._phase = target
                return result
        except BaseException as error:
            if callable(getattr(initializing_baseline, "close", None)):
                initializing_baseline.close()
            if wrote and callable(getattr(self._baseline, "close", None)):
                self._baseline.close()
            if wrote:
                self._phase = "UNKNOWN"
                if isinstance(error, ExecutionNotApplied):
                    raise ExecutionError(error.code, str(error), error.status) from error
                raise
            if isinstance(error, ExecutionNotApplied):
                raise
            if isinstance(error, Exception):
                raise ExecutionNotApplied(getattr(error, "code", "native_precheck_failed"), str(error), getattr(error, "status", 409)) from error
            raise
        finally:
            self._lock.release()
