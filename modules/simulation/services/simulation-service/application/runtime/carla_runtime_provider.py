"""Explicit existing-world synchronous provider, inactive until service wiring.

No CARLA import, connection or map load lives here. Bound traffic is scheduled by the shared runtime.
The runtime owner injects existing handles and a shared MutationGate ticket.
Step/advance issues one world.tick. An opted-in dynamics transaction additionally
uses bounded, braked preparation frames outside the Run. No background loop.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import copy, deepcopy
import hashlib
import json
import logging
import math
import threading
import time

from .execution_kernel import ExecutionError, ExecutionNotApplied, ExecutionRolledBack
from .emergency_stop import EmergencyStop, RUNTIME as BRAKE_TRIAL_RUNTIME, preparation_detail
from .native_dynamics import prepare_dynamics
from .simulation_runtime import SimulationRuntime, compile_scene
from .sensor_fault import prepare_fault
from .sensor_overrides import overrides_hash, verify_readback as verify_sensor_readback
from .native_scene import capture_native_scene, NativeSceneError, WEATHER_FIELDS, WEATHER_REQUIRED
from .raw_archive_contracts import RAW_SENSOR_KINDS
from .sensor_algorithm import SENSOR_ALGORITHM_RUNTIME, SensorAlgorithm

if __package__ == "application.runtime":
    from infrastructure.carla.camera_geometry import relative_camera_mount
else:
    from ...infrastructure.carla.camera_geometry import relative_camera_mount


STATES = {"start": ({"READY"}, "RUNNING"), "pause": ({"RUNNING"}, "PAUSED"),
    "resume": ({"PAUSED"}, "RUNNING"), "step": ({"PAUSED"}, "PAUSED"),
    "advance": ({"RUNNING"}, "RUNNING"), "stop": ({"READY", "RUNNING", "PAUSED"}, "STOPPED")}
DT = .05
RECORDED_FRAME_SCHEMA = "aw-hil.carla-run-frame/1"
RAW_ARCHIVE_STOP_BUDGET_SECONDS = .75
FULL_BRAKE = {"throttle": 0., "steer": 0., "brake": 1.}
NEUTRAL_BRAKE = {**FULL_BRAKE, "gear": 0, "manual_gear_shift": True}
logger = logging.getLogger(__name__)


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


def sensor_listener_state(actor) -> bool | None:
    """Read the original CARLA handle once. Unknown cannot confirm either edge."""
    state = getattr(actor, "is_listening", None)
    value = state() if callable(state) else state
    return value if type(value) is bool else None


def _sensor_is_listening(actor):
    try:
        return sensor_listener_state(actor) is True
    except RuntimeError:
        logger.exception("Cannot confirm the native sensor listener")
        return False


def _clock(snapshot):
    frame = getattr(snapshot, "frame", None)
    elapsed = getattr(getattr(snapshot, "timestamp", None), "elapsed_seconds", None)
    if type(frame) is not int or frame < 0 or not _finite(elapsed) or elapsed < 0:
        raise ExecutionError("invalid_native_clock", "Native snapshot frame/simulation time is unavailable")
    return frame, float(elapsed)


def _pose(transform):
    return {**{key: _number(getattr(transform.location, key, None)) for key in ("x", "y", "z")},
        "yaw": _number(getattr(transform.rotation, "yaw", None))}


def _recorded_ego(snapshot, actor_id):
    """Only archive kinematics from the confirmed frame's CARLA ActorSnapshot."""
    try:
        actor = snapshot.find(actor_id)
        if actor is None or actor.id != actor_id:
            return None
        transform = actor.get_transform()
        location, rotation = transform.location, transform.rotation
        velocity = actor.get_velocity()
        acceleration = actor.get_acceleration()
        angular_velocity = actor.get_angular_velocity()
        values = {"x": location.x, "y": location.y, "z": location.z,
            "pitch": rotation.pitch, "yaw": rotation.yaw, "roll": rotation.roll,
            "vx": velocity.x, "vy": velocity.y, "vz": velocity.z,
            "ax": acceleration.x, "ay": acceleration.y, "az": acceleration.z,
            "wx": angular_velocity.x, "wy": angular_velocity.y, "wz": angular_velocity.z}
    except Exception:
        # A missing observation cannot make a world tick already confirmed by
        # the native clock unknown, and must never be filled from a later frame.
        return None
    if not all(_finite(value) for value in values.values()):
        return None
    return {"actorId": actor_id, **{key: float(value) for key, value in values.items()}}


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
                 read_profile=None, baseline_factory=None, settings_factory=None, participants=None, traffic_backend=None,
                 raw_sensor_archive=None, live_sensor_frames=None,
                 collision_evidence=None, read_collision_source=None,
                 authoring_backend=None, content_pack_backend=None,
                 wall_clock=time.time, monotonic=time.perf_counter):
        self._runtime, self._session, self._gate, self._ticket = read_runtime, read_session, gate, read_ticket
        self._control_factory, self._profile = control_factory, read_profile
        self._baseline_factory, self._baseline = baseline_factory, None
        self._brake_fault = None
        self._live_sensor_frames = live_sensor_frames
        self._sensor_algorithm = None
        self._sensor_primed = False
        self._sensor_algorithm_fault = False
        self._settings_factory = settings_factory
        self._authoring_backend = authoring_backend
        self._content_packs = content_pack_backend
        self._participants = participants
        self._traffic_backend = traffic_backend
        self._simulation = None
        self._raw_sensor_archive = raw_sensor_archive
        self._raw_archive_armed = False
        self._raw_archive_error = None
        self._collision_evidence = collision_evidence
        self._read_collision_source = read_collision_source
        self._wall, self._mono = wall_clock, monotonic
        self._lock = threading.Lock()
        self._saved_settings = None
        self._mass = None
        self._world = self._ego = None
        self._binding = None
        self._phase = "IDLE"
        self._last_frame = self._last_sim = None

    @property
    def has_active_settings(self):
        return self._saved_settings is not None

    @property
    def has_authoring_custody(self):
        return bool(self._authoring_backend is not None and self._authoring_backend.has_custody)

    @property
    def algorithm_stop_required(self):
        """An acknowledged braking step can still lock further advances."""
        return (self._sensor_algorithm_fault or self._brake_fault is not None or bool(self._mass and self._mass.drift)
                or isinstance(self._baseline, EmergencyStop) and self._baseline.terminal)

    def close_idle_transport(self):
        """Kernel owns the idle command slot. Leave world and evidence intact."""
        if self._sensor_algorithm is not None:
            self._sensor_algorithm.close()

    def capabilities(self):
        collision = self._collision_evidence is not None and self._read_collision_source is not None
        return {"runLifecycle": True, "pause": True, "synchronousStep": True,
            "algorithmExecution": False, "rawRecording": False,
            "sensorRestAlgorithm": self._live_sensor_frames is not None,
            "emergencyStop60": collision and self._traffic_backend is not None,
            "collisionEvidence": collision,
            "authoringPreparation": self._authoring_backend is not None,
            "contentPacks": self._content_packs is not None and self._content_packs.enabled}

    def observe_content_packs(self):
        if self._content_packs is None:
            raise ExecutionNotApplied("content_pack_api_unavailable", "Content pack observation is unavailable", 501)
        return self._content_packs.observe()

    def content_pack_receipt(self, command_id):
        if self._content_packs is None:
            raise ExecutionNotApplied("content_pack_api_unavailable", "Durable content pack receipts are unavailable", 501)
        return self._content_packs.receipt(command_id)

    def _archive_call(self, operation, *args, **kwargs):
        """An archive failure must not change the outcome of a CARLA command."""
        if self._raw_sensor_archive is None:
            return None
        try:
            return getattr(self._raw_sensor_archive, operation)(*args, **kwargs)
        except Exception:
            self._raw_archive_error = f"raw_sensor_{operation}_failed"
            logger.exception("Raw sensor archive %s failed", operation)
            return None

    def _trial_archive_error(self, run_id):
        if self._raw_archive_error or not self._raw_archive_armed:
            return self._raw_archive_error
        try:
            observe = getattr(self._raw_sensor_archive, "advance_error", None)
            if observe is None:  # Older recorders only implement begin/confirm/finish.
                return None
            issue = observe(run_id)
            if issue is None or isinstance(issue, str) and issue:
                return issue
            raise ValueError("Invalid raw archive health result")
        except Exception:
            # Even if health observation fails after tick, retain the applied frame.
            logger.exception("Cannot verify raw sensor archive for Run %s", run_id)
            return "raw_sensor_archive_unavailable"

    def _guard_trial_archive(self, trial, run_id):
        if trial.terminal:
            return  # Preserve a prior stop decision, including its safety command.
        issue = self._trial_archive_error(run_id)
        if issue:
            trial.terminal = True
            raise ExecutionNotApplied(issue, "原始传感器归档异常，已禁止继续推进，请停止制动试验并核查归档")

    def _check_algorithm_sensors(self, algorithm, runtime, binding):
        attached = {row["kind"] for row in binding["sensors"] if row["sensorId"] is not None
                    and row["parentId"] == binding["source"]["egoId"] and row["generation"] is not None}
        for kind in algorithm.kinds:
            actor = runtime["sensors"].get(kind)
            if kind not in attached or not _sensor_is_listening(actor):
                raise ExecutionNotApplied("sensor_algorithm_source_unavailable",
                                          f"An active, ego-bound {kind} sensor is required")
            try:
                tick = float(actor.attributes["sensor_tick"])
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                tick = None
            if not _finite(tick) or not 0 <= tick <= DT + 1e-12:
                raise ExecutionNotApplied("sensor_algorithm_cadence_mismatch",
                                          f"The {kind} sensor must produce each 50 ms simulation frame")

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
        native_map = world.get_map()
        map_id = native_map.name
        map_evidence = {}
        # Admission/capture only. Never serialize the road network on a control step.
        export_map = getattr(native_map, "to_opendrive", None)
        if callable(export_map):
            collected()
            try:
                xodr = export_map()
                if not isinstance(xodr, str) or not xodr.strip():
                    raise ValueError("missing OpenDRIVE content")
                map_evidence["opendriveSha256"] = hashlib.sha256(xodr.encode("utf-8")).hexdigest()
            except (RuntimeError, ValueError, OSError) as exc:
                raise ExecutionError("native_map_unavailable", "Cannot verify the current OpenDRIVE map") from exc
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
            "mapId": map_id, **map_evidence,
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

    @staticmethod
    def _result(state, frame, simulation_time):
        return {"state": state, "frame": frame, "simulationTime": simulation_time, "controlPolicy": "external-step"}

    def _collision_identity(self, runtime, binding):
        if self._collision_evidence is None or self._read_collision_source is None:
            return
        sensor = runtime.get("collisionSensor")
        source = self._read_collision_source()
        if (getattr(sensor, "type_id", None) != "sensor.other.collision"
                or getattr(sensor, "is_alive", None) is not True
                or not _sensor_is_listening(sensor)
                or getattr(getattr(sensor, "parent", None), "id", None) != binding["source"]["egoId"]
                or not source or tuple(source[:3]) != (id(runtime["world"]), id(runtime["ego"]), id(sensor))):
            return
        sensor_id = getattr(sensor, "id", None)
        if type(sensor_id) is not int or not 0 < sensor_id <= (1 << 32) - 1:
            return
        return source, sensor_id

    def _start_collision_observation(self, runtime, binding, result):
        identity = self._collision_identity(runtime, binding)
        if not identity:
            return
        source, sensor_id = identity
        self._collision_evidence.begin(binding, source, sensor_id, result["frame"], result["simulationTime"], DT)
        result["collisionSensorId"] = sensor_id

    def _script_collision_observations(self, result, runtime, binding):
        script = (result.get("authoringFrame") or {}).get("sceneScript")
        if not isinstance(script,dict) or script.get("schemaVersion") != "aw-hil.scene-script-frame/2":
            return
        coverage = script["coverage"]["collision"]
        identity = self._collision_identity(runtime,binding)
        observation = (self._collision_evidence.frame_observations(binding["runId"],result["frame"],result["simulationTime"])
                       if identity and self._collision_evidence is not None else None)
        if observation is None:
            coverage.update(reason="native-collision-listener-or-run-unavailable")
            return
        coverage.update({key:observation[key] for key in ("sensorId","nativeActorId","droppedCount","continuous","status","reason")})
        plan = self._simulation.authoring.plan
        actor_id = coverage["actorId"]
        rules = [rule for rule in plan["document"]["script"]["evaluations"]
                 if rule["metric"]=="collision-count" and rule["actorId"]==actor_id]
        for event in observation["events"]:
            for rule in rules:
                script["eventReceipts"].append({"runId":binding["runId"],"eventId":rule["id"],
                    "actorId":actor_id,"state":"observed","frame":event["frame"],
                    "simulationTimeS":event["simulationTime"],"kind":"collision"})

    @staticmethod
    def _collision_stop_error():
        return ExecutionNotApplied("native_collision_stop_required", "本次 Run 发生碰撞，请停止并封存已有证据")

    def _authoring_initialize(self, binding, payload, guard):
        backend = self._authoring_backend
        if backend is None:
            raise ExecutionNotApplied("authoring_unavailable", "制作场景正式运行尚未接入")
        algorithm = payload.get("algorithmSnapshot") if isinstance(payload, dict) else None
        params = algorithm.get("params") if isinstance(algorithm, dict) else None
        runtime_kind = params.get("runtime") if isinstance(params, dict) else None
        if runtime_kind not in {"carla-pid-baseline/v1", SENSOR_ALGORITHM_RUNTIME}:
            raise ExecutionNotApplied("unsupported_authoring_algorithm", "制作场景需绑定已实现的冻结PID功能基准或传感器算法")
        if runtime_kind == "carla-pid-baseline/v1" and self._baseline_factory is None:
            raise ExecutionNotApplied("unsupported_algorithm", "官方PID功能基准未配置")
        if runtime_kind == SENSOR_ALGORITHM_RUNTIME and self._live_sensor_frames is None:
            raise ExecutionNotApplied("unsupported_algorithm", "真实传感器算法输入未配置")
        if self._saved_settings is not None or self._phase not in {"IDLE", "STOPPED"}:
            raise ExecutionNotApplied("provider_state_conflict", "运行时已有准备或原生设置所有权")
        backend.retire()
        prepared = backend.prepare(binding, payload, guard)
        effective, world, ego = prepared["binding"], prepared["world"], prepared["ego"]
        self._binding, self._world, self._ego = deepcopy(effective), world, ego
        self._saved_settings, self._simulation = prepared["savedSettings"], prepared["simulation"]
        self._mass = self._baseline = self._sensor_algorithm = None
        if runtime_kind == "carla-pid-baseline/v1":
            self._baseline = self._baseline_factory(world, ego, deepcopy(algorithm))
            if self._baseline is None or not callable(getattr(self._baseline, "step", None)):
                raise ExecutionError("unsupported_algorithm", "官方PID未提供同步纯控制接口")
            if hasattr(self._baseline, "bind_execution_context"):
                self._baseline.bind_execution_context(effective)
        else:
            self._sensor_algorithm = SensorAlgorithm(algorithm, effective, self._live_sensor_frames)
            self._check_algorithm_sensors(self._sensor_algorithm, self._runtime(), effective)
        self._sensor_primed = self._sensor_algorithm_fault = False
        self._brake_fault = None
        self._raw_archive_armed, self._raw_archive_error = False, None
        receipt = prepared["receipt"]
        self._last_frame, self._last_sim = receipt["frame"], receipt["simulationTime"]
        self._phase = "READY"
        return {**self._result("READY", self._last_frame, self._last_sim), "authoringPreparation": receipt}

    def _authoring_stop(self, binding, payload, guard):
        if self._authoring_backend is None or type(payload) is not dict or payload:
            raise ExecutionNotApplied("invalid_authoring_stop", "制作停止只接受空对象")
        if callable(getattr(self._baseline, "close", None)):
            self._baseline.close()
        if self._sensor_algorithm is not None:
            self._sensor_algorithm.close()
            self._live_sensor_frames.close()
        raw_archive = None
        if self._raw_archive_armed:
            raw_archive = self._archive_call("finish", timeout=RAW_ARCHIVE_STOP_BUDGET_SECONDS)
            if raw_archive is None and self._raw_archive_error is None:
                self._raw_archive_error = "raw_sensor_finish_failed"
            self._raw_archive_armed = False
        collision = None
        if self._collision_evidence is not None:
            self._collision_evidence.restore_async()
            collision = self._collision_evidence.finish()
        result = self._authoring_backend.stop(guard)
        if self._last_frame is not None and self._last_sim is not None:
            # Preparation/cleanup frames are evidence, outside the business Run.
            result.update(frame=self._last_frame, simulationTime=self._last_sim)
        if raw_archive is not None:
            result["rawSensorArchive"] = raw_archive
        if self._raw_archive_error:
            result["rawSensorArchiveError"] = self._raw_archive_error
        if collision is not None:
            result["collisionEvidence"] = collision
        self._saved_settings = None
        self._world = self._ego = self._binding = self._simulation = None
        self._baseline = self._sensor_algorithm = None
        self._phase = "STOPPED"
        return result

    def execute(self, *, binding, action, payload, guard):
        if not self._lock.acquire(blocking=False):
            raise ExecutionNotApplied("provider_busy", "Native provider has an actual operation in flight")
        wrote = False
        initializing_baseline = None
        advancing_trial = None
        sensor_algorithm_step = self._sensor_algorithm is not None and action in {"step", "advance"}
        brake_trial_step = action == "advance" and isinstance(self._baseline, EmergencyStop)
        stages = {} if sensor_algorithm_step or brake_trial_step else None
        started = previous_stage = time.perf_counter() if stages is not None else None

        def mark(stage):
            nonlocal previous_stage
            if stages is not None:
                measured = time.perf_counter()
                stages[stage] = round((measured - previous_stage) * 1000, 3)
                previous_stage = measured

        @contextmanager
        def compensate_traffic():
            try:
                yield
            except BaseException:
                # The native batch or clock may have advanced despite a lost reply.
                # Never retry it. Submit a distinct stop before releasing this ticket.
                simulation = self._simulation
                if wrote and simulation and (simulation.traffic or isinstance(self._baseline, EmergencyStop)
                                             or isinstance(initializing_baseline, EmergencyStop)):
                    if simulation.traffic:
                        try:
                            simulation.check()
                            simulation.traffic.emergency_brake()
                        except Exception:
                            logger.exception("Traffic emergency stop not confirmed")
                    try:
                        simulation.scheduler.dispatch([(self._ego, self._control_factory(**FULL_BRAKE))])
                    except Exception:
                        logger.exception("Ego emergency stop not confirmed")
                raise

        try:
            if action in {"mount-content-pack", "verify-content-pack", "unmount-content-pack"}:
                if self._content_packs is None:
                    raise ExecutionNotApplied("content_pack_api_unavailable", "Native content pack backend is unavailable", 501)
                with self._gate.execution(self._ticket()):
                    guard()
                    return self._content_packs.execute(binding=binding, action=action, payload=payload, guard=guard)
            if "authoringPlanHash" in binding and action in {"initialize", "stop"}:
                # Preparation swaps tickets only through the service's durable
                # handoffs. Never enter the bind-existing context with an old one.
                return (self._authoring_initialize(binding, payload, guard) if action == "initialize"
                        else self._authoring_stop(binding, payload, guard))
            ticket = self._ticket()
            with self._gate.execution(ticket), compensate_traffic():
                runtime = self._guard(binding, guard, ticket)
                world, ego = runtime["world"], runtime["ego"]
                def mass_guard():
                    self._owned_settings(world)
                    self._guard(binding, guard, ticket)
                def current_owner():
                    self._guard(binding, guard, ticket)

                def read_ego():
                    snapshot = world.get_snapshot()
                    return *_clock(snapshot), _recorded_ego(snapshot, ego.id)

                def traffic_tick():
                    before_snap = world.get_snapshot()
                    mass_guard()
                    self._simulation.scheduler.dispatch([(ego, self._control_factory(**FULL_BRAKE))])
                    return self._simulation.clock.advance(*_clock(before_snap))

                def preparation_frame(*, neutral=False):
                    old_frame, old_sim = _clock(world.get_snapshot())
                    mass_guard()
                    control = NEUTRAL_BRAKE if neutral else FULL_BRAKE
                    self._simulation.scheduler.dispatch([(ego, self._control_factory(**control))])
                    mass_guard()
                    snapshot = self._simulation.clock.advance(old_frame, old_sim)
                    advanced = snapshot.frame
                    now_frame, now_sim = _clock(snapshot)
                    if (type(advanced) is not int or advanced != now_frame or old_frame + 1 != now_frame
                            or abs(now_sim - old_sim - DT) > 1e-6 or snapshot.find(ego.id) is None):
                        raise ExecutionError("invalid_preparation_tick", "Unexpected native preparation frame")
                    if trial:
                        trial.require_holding_brake(FULL_BRAKE, neutral=neutral)
                    return now_frame, now_sim
                if action == "initialize":
                    required = {"mode", "snapshot", "snapshotHash", "algorithmSnapshot", "controlPolicy"}
                    if "dynamicsResourceHash" in binding:
                        required.update(("dynamicsResource", "dynamicsPreparation"))
                    if "sensorFaultHash" in binding:
                        required.add("sensorFault")
                    if "trafficPlanHash" in binding:
                        required.add("trafficPlan")
                    if "sensorOverridesHash" in binding:
                        required.add("sensorOverrides")
                    if (not isinstance(payload, dict) or set(payload) != required or payload["mode"] != "bind-existing"
                            or payload["controlPolicy"] != "external-step" or not isinstance(payload["snapshot"], dict)
                            or not isinstance(payload["algorithmSnapshot"], dict)
                            or payload["snapshotHash"] != binding["sceneSnapshotHash"]
                            or _hash(payload["snapshot"]) != binding["sceneSnapshotHash"]
                            or _hash(payload["algorithmSnapshot"]) != binding["algorithmSnapshotHash"]):
                        raise ExecutionNotApplied("invalid_initialize_payload", "Initialize requires exact bound snapshot/algorithm hashes, bind-existing and external-step")
                    if self._saved_settings is not None or self._phase not in {"IDLE", "STOPPED"}:
                        raise ExecutionNotApplied("provider_state_conflict", "Provider already owns native settings")
                    plan = payload.get("trafficPlan")
                    if "trafficPlanHash" in binding and (self._traffic_backend is None or "sensorFault" in payload
                            or payload["snapshot"].get("schemaVersion") != "carla-native-bind-existing/1.0"):
                        raise ExecutionNotApplied("unsupported_traffic", "Traffic requires a compatible isolated native Run")
                    try:
                        scene = compile_scene("single-ai", binding["runId"], payload["snapshot"].get("map"),
                                              plan, binding.get("trafficPlanHash"), snapshot=payload["snapshot"])
                    except ValueError as exc:
                        raise ExecutionNotApplied("invalid_traffic_plan", str(exc)) from exc
                    algorithm = payload["algorithmSnapshot"]
                    params = algorithm.get("params") if isinstance(algorithm.get("params"), dict) else {}
                    needs_batch = bool(plan) or params.get("runtime") == BRAKE_TRIAL_RUNTIME
                    carla, batch = self._traffic_backend() if needs_batch and self._traffic_backend else (None, None)
                    if needs_batch and (not callable(batch) or carla is None):
                        raise ExecutionNotApplied("unsupported_traffic", "Native batch control unavailable")
                    simulation = SimulationRuntime(scene, world, current_owner, carla=carla, apply_batch=batch)
                    client = runtime.get("client") if isinstance(runtime, dict) else None
                    server_version = None
                    if client is not None and callable(getattr(client, "get_server_version", None)):
                        try:
                            server_version = client.get_server_version()
                        except Exception:
                            server_version = None
                    mass = prepare_dynamics(binding, payload, ego, server_version)
                    baseline = None
                    sensor_algorithm = None
                    trial = None
                    if params.get("runtime") == BRAKE_TRIAL_RUNTIME:
                        source = self._collision_identity(runtime, binding)

                        def collision_ready():
                            return source is not None and self._collision_identity(self._runtime(), binding) == source

                        initializing_baseline = trial = baseline = EmergencyStop(binding, payload, runtime, collision_ready)
                        trial.check_parked(read_ego()[2])
                    elif params.get("runtime") == "carla-pid-baseline/v1":
                        if self._baseline_factory is None:
                            raise ExecutionNotApplied("unsupported_algorithm", "The declared native PID baseline factory is not installed")
                        baseline = self._baseline_factory(world, ego, deepcopy(algorithm))
                        initializing_baseline = baseline
                        if baseline is None or not callable(getattr(baseline, "step", None)):
                            raise ExecutionNotApplied("unsupported_algorithm", "The declared native PID baseline has no synchronous step")
                        if hasattr(baseline, "bind_execution_context"):
                            baseline.bind_execution_context(binding)
                    elif params.get("runtime") == SENSOR_ALGORITHM_RUNTIME:
                        if self._live_sensor_frames is None:
                            raise ExecutionNotApplied("unsupported_algorithm", "The native live sensor input is unavailable")
                        sensor_algorithm = SensorAlgorithm(algorithm, binding, self._live_sensor_frames)
                        self._check_algorithm_sensors(sensor_algorithm, runtime, binding)
                    sensor_receipt = None
                    if "sensorOverridesHash" in binding:
                        try:
                            if overrides_hash(payload.get("sensorOverrides")) != binding["sensorOverridesHash"]:
                                raise ValueError("传感器参数覆盖摘要与绑定不一致")
                            sensor_receipt = verify_sensor_readback(runtime.get("sensors") or {},
                                                                    payload["sensorOverrides"])
                        except ValueError as exc:
                            raise ExecutionNotApplied("sensor_overrides_not_applied", str(exc)) from exc
                    if "sensorFaultHash" in binding:
                        if sensor_algorithm is None:
                            raise ExecutionNotApplied("invalid_sensor_fault", "Only bound sensor REST inputs support faults")
                        sensor_algorithm.fault = prepare_fault(binding, payload, sensor_algorithm.kinds)
                    before = world.get_settings()
                    if before.synchronous_mode is not False:
                        raise ExecutionNotApplied("foreign_synchronous_owner", "World is already synchronous or its prior mode is unknown")
                    profile = self._profile() if self._profile is not None else self.collect_profile(binding)
                    preparation = scene.verify_world(profile, binding)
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
                    if receipt_size + (16384 if mass else 0) + (8192 if plan else 0) + (2048 if trial else 0) > 65536:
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
                    self._simulation = simulation
                    simulation.clock.configure(configured)
                    self._owned_settings(world)
                    result = {}
                    try:
                        if self._participants is not None:
                            self._participants.traffic_clock(world, True, lambda: self._guard(binding, guard, ticket))
                        if plan:
                            result.update(simulation.prepare_actors([ego], traffic_tick))
                        if trial:
                            result["emergencyStopPreparation"] = trial.prepare(mass_guard, preparation_frame, read_ego)
                        if mass:
                            mass_guard()
                            if not trial or not trial.neutral_before_write:
                                self._simulation.scheduler.dispatch([(ego, self._control_factory(**FULL_BRAKE))])
                            result["dynamicsReceipt"] = mass.apply(ego, mass_guard, preparation_frame)
                        if trial:
                            trial.check_parked(read_ego()[2], at_start=True)
                        frame, sim = _clock(world.get_snapshot())
                    except Exception as failure:
                        if plan:
                            try:
                                cleanup = simulation.cleanup(traffic_tick).get("trafficCleanup")
                                if not cleanup or cleanup.get("restored") is not True:
                                    raise RuntimeError("Participant removal not confirmed")
                                restored = (mass.restore(ego, mass_guard, preparation_frame, rollback=True)
                                            if mass and mass.original is not None else None)
                                if self._participants is not None:
                                    self._participants.traffic_clock(world, False, current_owner)
                                simulation.clock.configure(before)
                                if not _settings_equal(before, world.get_settings()):
                                    raise RuntimeError("World settings not restored")
                                current_owner()
                            except Exception as recovery:
                                raise ExecutionError("traffic_restore_unconfirmed", "Traffic rollback not confirmed") from recovery
                            self._saved_settings = self._world = self._ego = self._binding = self._simulation = None
                            wrote = False
                            raise ExecutionRolledBack(cleanup, traffic=True,
                                                      dynamics_receipt=restored) from failure
                        if not mass and not trial:
                            raise
                        # Compensation must run inside the same mutation ticket, never
                        # as an independent cleanup job after the lease has expired.
                        try:
                            restored = None
                            if trial and simulation.clock.uncertain:
                                raise RuntimeError("Cannot compensate an unconfirmed preparation tick")
                            if mass and (not trial or mass.original is not None):
                                restored = mass.restore(ego, mass_guard, preparation_frame, rollback=True)
                            if trial:
                                trial.rollback(mass_guard, preparation_frame, read_ego)
                                trial.require_holding_brake(FULL_BRAKE)
                            if self._participants is not None:
                                self._participants.traffic_clock(world, False, lambda: self._guard(binding, guard, ticket))
                            mass_guard()
                            simulation.clock.configure(before)
                            if not _settings_equal(before, world.get_settings()):
                                raise RuntimeError("Native world settings restoration is unconfirmed")
                            self._guard(binding, guard, ticket)
                        except Exception as recovery:
                            raise ExecutionError("dynamics_restore_unconfirmed", "Vehicle or world rollback is unconfirmed") from recovery
                        self._saved_settings = self._world = self._ego = self._binding = self._simulation = None
                        wrote = False
                        if not trial:
                            raise ExecutionRolledBack(restored) from failure
                        # Compensation proves the prior state, not why admission
                        # failed. Preserve both facts for the command receipt.
                        detail = getattr(failure, "preparation", None)
                        if not detail:
                            detail = preparation_detail(
                                "preparation", "confirmed", getattr(failure, "code", type(failure).__name__),
                                "核对准备帧、制动回读及动力学应用回执")
                        rejection = (ExecutionRolledBack(restored) if restored is not None else
                                     ExecutionNotApplied("brake_preparation_rolled_back",
                                                         "制动试验准备失败，原车与时钟已回滚"))
                        rejection.preparation = detail
                        raise rejection from failure
                    self._mass = mass
                    self._last_frame, self._last_sim, self._phase = frame, sim, "READY"
                    self._baseline = baseline
                    self._sensor_algorithm = sensor_algorithm
                    self._sensor_primed = False
                    self._sensor_algorithm_fault = False
                    initializing_baseline = None
                    self._brake_fault = None
                    self._raw_archive_armed = False
                    self._raw_archive_error = None
                    return {"state": "READY", "frame": frame, "simulationTime": sim, "preparation": preparation,
                            "controlPolicy": "external-step",
                            **({"sensorOverrideReceipt": sensor_receipt} if sensor_receipt else {}), **result}

                if action not in STATES or not isinstance(payload, dict):
                    raise ExecutionNotApplied("unsupported_action", "Unknown native action")
                if self._binding != binding or self._saved_settings is None:
                    raise ExecutionNotApplied("provider_not_initialized", "The exact existing-world binding is not initialized")
                simulation = self._simulation
                simulation.guard = current_owner
                allowed, target = STATES[action]
                if self._phase not in allowed:
                    raise ExecutionNotApplied("provider_state_conflict", "Action differs from the last native confirmed phase")
                if set(payload) - ({"control"} if action in {"step", "advance"} else set()):
                    raise ExecutionNotApplied("invalid_payload", "Only an optional strict control object is supported for step/advance")
                control = None
                command = None
                algorithm_step = None
                recorded_frame = None
                collision_stop_required = False
                if (self._baseline is not None or self._sensor_algorithm is not None) and action in {"step", "advance"} and payload:
                    raise ExecutionNotApplied("algorithm_control_conflict", "Bound algorithm steps do not accept external control overrides")
                if "control" in payload:
                    fields = payload["control"]
                    if (not isinstance(fields, dict) or set(fields) != {"throttle", "steer", "brake"}
                            or not all(_finite(value) for value in fields.values())
                            or not 0 <= fields["throttle"] <= 1 or not -1 <= fields["steer"] <= 1 or not 0 <= fields["brake"] <= 1):
                        raise ExecutionNotApplied("invalid_control", "Throttle/brake must be finite [0,1], steer finite [-1,1]")
                    control = self._control_factory(**fields)
                    command = {"source": "external", **fields}
                # Priming sends no sensor data. Its write-time read below also
                # covers admission. Real inference verifies native settings both
                # before exposing the data and after waiting for a decision.
                if not sensor_algorithm_step or self._sensor_primed:
                    self._owned_settings(world)
                if self._mass and action in {"start", "resume"}:
                    self._mass.verify(ego)
                trial = self._baseline if isinstance(self._baseline, EmergencyStop) else None
                if trial and action == "start":
                    trial.check_parked(read_ego()[2], at_start=True)
                if trial and action in {"pause", "resume", "step"}:
                    raise ExecutionNotApplied("brake_trial_continuous_only", "Stop the continuous brake trial to interrupt")
                mark("admissionAndSettingsMs")
                if (action in {"resume", "step", "advance"} and self._collision_evidence is not None
                        and self._collision_evidence.stop_required()):
                    raise self._collision_stop_error()
                if action in {"step", "advance"}:
                    if self._brake_fault:
                        raise ExecutionNotApplied("brake_plugin_safe_stop", "制动插件已触发安全停车，请停止当前 Run 并核对插件配置")
                    if self._sensor_algorithm_fault:
                        raise ExecutionNotApplied("sensor_algorithm_safe_stop", "外部传感器算法已触发安全停车，请停止当前 Run 并核对数据和算法")
                    before_tick = world.get_snapshot()
                    frame, sim = _clock(before_tick)
                    mark("inputSnapshotMs")
                    if frame != self._last_frame or abs(sim - self._last_sim) > 1e-6:
                        raise ExecutionNotApplied("foreign_tick", "Another world tick occurred outside this explicit execution")
                    if trial:
                        self._guard_trial_archive(trial, binding["runId"])
                        advancing_trial = trial
                        algorithm_step = trial.step(frame, sim, _recorded_ego(before_tick, ego.id))
                        mark("algorithmMs")
                        self._owned_settings(world)
                        current_frame, current_sim = _clock(world.get_snapshot())
                        if current_frame != frame or abs(current_sim - sim) > 1e-6:
                            raise ExecutionNotApplied("foreign_tick", "Native clock changed during brake observation")
                    elif self._baseline is not None:
                        algorithm_step = self._baseline.step()
                    elif self._sensor_algorithm is not None:
                        if not self._sensor_primed:
                            algorithm_step = {"control": dict(FULL_BRAKE),
                                "observation": {"frame": frame, "simulationTime": sim,
                                    "sensorAlgorithm": {"state": "priming"}},
                                "timing": dict.fromkeys(("acquisitionMs", "requestBuildMs", "transportMs",
                                                         "validationMs", "decisionMs", "totalMs"), 0.)}
                        else:
                            algorithm_step = self._sensor_algorithm.step(
                                frame, sim, _recorded_ego(before_tick, binding["source"]["egoId"]))
                        mark("algorithmMs")
                        self._owned_settings(world)
                        current_frame, current_sim = _clock(world.get_snapshot())
                        if current_frame != frame or abs(current_sim - sim) > 1e-6:
                            raise ExecutionNotApplied("foreign_tick", "Native clock changed while waiting for the sensor algorithm")
                    if self._baseline is not None or self._sensor_algorithm is not None:
                        if not isinstance(algorithm_step, dict) or set(algorithm_step) != {"control", "observation", "timing"}:
                            raise ExecutionNotApplied("invalid_algorithm_result", "Algorithm step requires control, observation and timing")
                        fields, observation, timing = (algorithm_step[key] for key in ("control", "observation", "timing"))
                        if (not isinstance(fields, dict) or set(fields) != {"throttle", "steer", "brake"}
                                or not all(_finite(value) for value in fields.values())
                                or not 0 <= fields["throttle"] <= 1 or not -1 <= fields["steer"] <= 1 or not 0 <= fields["brake"] <= 1
                                or not isinstance(observation, dict) or type(observation.get("frame")) is not int
                                or observation["frame"] != frame or not _finite(observation.get("simulationTime"))
                                or abs(observation["simulationTime"] - sim) > 1e-6 or not isinstance(timing, dict)):
                            raise ExecutionNotApplied("invalid_algorithm_result", "Algorithm step returned invalid control, observation, or finite timing evidence")
                        try:
                            encoded = json.dumps(algorithm_step, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
                        except (ValueError, TypeError, OverflowError, RecursionError) as error:
                            raise ExecutionNotApplied("invalid_algorithm_result", "Algorithm evidence must be finite JSON") from error
                        if len(encoded) > 32768:
                            raise ExecutionNotApplied("algorithm_result_too_large", "Algorithm evidence exceeds the bounded execution result")
                        algorithm_step = deepcopy(algorithm_step)
                        if self._sensor_algorithm is not None:
                            sensor_policy = observation.get("sensorAlgorithm")
                            valid_states = {"applied", "safe-stop"} if self._sensor_primed else {"priming"}
                            if (not isinstance(sensor_policy, dict) or sensor_policy.get("state") not in valid_states
                                    or sensor_policy["state"] in {"priming", "safe-stop"} and fields != FULL_BRAKE):
                                raise ExecutionNotApplied("invalid_algorithm_result", "Unconfirmed sensor policy or safety command")
                        control = self._control_factory(**fields)
                        command = {"source": "algorithm", **fields}
                    mark("preWriteChecksMs")
                    if self._collision_evidence is not None and self._collision_evidence.stop_required():
                        raise self._collision_stop_error()
                    if self._mass:
                        self._mass.verify(ego)
                    if trial:
                        self._guard_trial_archive(trial, binding["runId"])
                    if control is not None or simulation.traffic or simulation.authoring:
                        wrote = True  # Scheduler rechecks the current operation immediately before dispatch.
                        simulation.dispatch([(ego, control)] if control is not None else [])
                    mark("applyControlAndGuardMs")
                    if self._participants is not None:
                        self._guard(binding, guard, ticket)
                        wrote = True
                        self._participants.before_owned_tick(world, sim, lambda: self._guard(binding, guard, ticket))
                    self._guard(binding, guard, ticket)
                    if (self._collision_evidence is not None
                            and not self._collision_evidence.admit_tick(frame + 1)):
                        if wrote:
                            # A callback arrived after native command(s) were
                            # sent. Confirm the full-brake compensation and
                            # unchanged clock before reporting no advance.
                            self._simulation.scheduler.dispatch([(ego, self._control_factory(**FULL_BRAKE))])
                            self._owned_settings(world)
                            unchanged_frame, unchanged_sim = _clock(world.get_snapshot())
                            self._guard(binding, guard, ticket)
                            if unchanged_frame != frame or abs(unchanged_sim - sim) > 1e-6:
                                raise ExecutionError("collision_compensation_unconfirmed",
                                                     "Native clock changed during collision stop compensation")
                            wrote = False
                        raise self._collision_stop_error()
                    wrote = True
                    mark("beforeTickMs")
                    tick_started = self._mono()
                    snapshot = simulation.clock.advance(frame, sim)
                    advanced = snapshot.frame
                    wall_step_ms = (self._mono() - tick_started) * 1000.
                    mark("tickAndSnapshotMs")
                    frame, sim = _clock(snapshot)
                    if type(advanced) is not int or frame != advanced or frame != self._last_frame + 1 or abs(sim - self._last_sim - DT) > 1e-6:
                        raise ExecutionError("invalid_tick_confirmation", "Native tick did not confirm exactly one .05-second step")
                    self._last_frame, self._last_sim = frame, sim
                    if self._collision_evidence is not None:
                        collision_stop_required = self._collision_evidence.confirm_tick(frame)
                    if self._raw_archive_armed:
                        self._archive_call("confirm", frame, simulation_time=sim)
                    if trial:
                        # The clock, collision and raw archive confirmations precede
                        # the F+1 state and control reads. Keep sensor AI's existing split.
                        mark("sensorConfirmationMs")
                    recorded_frame = {"schemaVersion": RECORDED_FRAME_SCHEMA, "frame": frame,
                        "simulationTime": sim, "wallStepMs": wall_step_ms,
                        "ego": _recorded_ego(snapshot, binding["source"]["egoId"]), "control": command}
                    if algorithm_step is not None:
                        if hasattr(self._baseline, "confirm_control"):
                            self._baseline.confirm_control(algorithm_step)
                        if trial:
                            point = algorithm_step["observation"]["emergencyStop"]
                            if not recorded_frame["ego"] and point["phase"] != "safe-stop":
                                trial.terminal = True
                                point.update(phase="safe-stop", reason="native-ego-unconfirmed")
                            if not collision_stop_required and point["phase"] != "safe-stop":
                                issue = self._trial_archive_error(binding["runId"])
                                if issue:
                                    trial.terminal = True
                                    point.update(phase="safe-stop", reason=issue)
                            if point["phase"] == "safe-stop":
                                self._simulation.scheduler.dispatch([(ego, self._control_factory(**FULL_BRAKE))])
                            mark("readbackMs")
                        policy = algorithm_step["observation"].get("brakePluginPolicy") or {}
                        if policy.get("state") == "safe-stop":
                            self._brake_fault = policy
                        if self._sensor_algorithm is not None:
                            self._sensor_primed = True
                            self._sensor_algorithm_fault = algorithm_step["observation"]["sensorAlgorithm"]["state"] == "safe-stop"
                elif action == "stop":
                    if callable(getattr(self._baseline, "close", None)):
                        self._baseline.close()
                    if self._sensor_algorithm is not None:
                        self._sensor_algorithm.close()
                        self._live_sensor_frames.close()
                    brake = self._control_factory(**FULL_BRAKE)
                    self._guard(binding, guard, ticket); wrote = True
                    simulation.scheduler.dispatch([(ego, brake)])
                    restored = None
                    traffic_end = {}
                    if simulation.traffic:
                        if self._collision_evidence is not None:
                            self._collision_evidence.restore_async()
                        traffic_end = simulation.cleanup(traffic_tick)
                        if traffic_end["trafficCleanup"]["restored"] is not True:
                            raise ExecutionError("traffic_restore_unconfirmed", "Participant restoration not confirmed")
                    if self._mass:
                        try:
                            if self._collision_evidence is not None:
                                self._collision_evidence.restore_async()
                            # A stop may interrupt a moving vehicle. Never request
                            # neutral unless already stationary with confirmed brakes.
                            # No extra tick is permitted here: only the two automatic
                            # post-write controls are confirmed during restoration.
                            if trial and trial.can_request_neutral(read_ego()[2], FULL_BRAKE):
                                mass_guard()
                                simulation.scheduler.dispatch([(ego, self._control_factory(**NEUTRAL_BRAKE))])
                            restored = self._mass.restore(ego, mass_guard, preparation_frame)
                            # ApplyPhysicsControl may recreate a drivetrain.
                            self._guard(binding, guard, ticket)
                            simulation.scheduler.dispatch([(ego, brake)])
                        except Exception as recovery:
                            raise ExecutionError("dynamics_restore_unconfirmed", "Native vehicle restoration is unconfirmed") from recovery
                    if self._participants is not None:
                        self._participants.traffic_clock(world, False, lambda: self._guard(binding, guard, ticket))
                    self._guard(binding, guard, ticket); wrote = True
                    if self._collision_evidence is not None:
                        self._collision_evidence.restore_async()
                    simulation.clock.configure(self._saved_settings)
                    if not _settings_equal(self._saved_settings, world.get_settings()):
                        raise ExecutionError("settings_restore_unconfirmed", "Native settings restoration is not confirmed")
                    result = self._result(target, self._last_frame, self._last_sim) if restored or traffic_end or trial else self._result(target, *_clock(world.get_snapshot()))
                    result.update(traffic_end)
                    if restored:
                        result["dynamicsReceipt"] = restored
                        self._mass = None
                    # Keep archive draining within the stop receipt's 1.5 s admission budget.
                    raw_archive = (self._archive_call("finish", timeout=RAW_ARCHIVE_STOP_BUDGET_SECONDS)
                                   if self._raw_archive_armed else None)
                    if self._raw_archive_armed and raw_archive is None and self._raw_archive_error is None:
                        self._raw_archive_error = "raw_sensor_finish_failed"
                    self._raw_archive_armed = False
                    if raw_archive is not None:
                        result["rawSensorArchive"] = raw_archive
                    if self._raw_archive_error:
                        result["rawSensorArchiveError"] = self._raw_archive_error
                    if self._collision_evidence is not None:
                        collision = self._collision_evidence.finish()
                        if collision is not None:
                            result["collisionEvidence"] = collision
                    self._saved_settings = None
                    self._world = self._ego = self._binding = self._simulation = None
                    self._baseline = None
                    self._sensor_algorithm = None
                    self._phase = target
                    return result
                if recorded_frame is None:
                    result = self._result(target, *_clock(world.get_snapshot()))
                else:
                    result = self._result(target, frame, sim)
                    result["recordedFrame"] = recorded_frame
                    result.update(simulation.observe(snapshot))
                if action == "start" and self._sensor_algorithm is not None:
                    self._check_algorithm_sensors(self._sensor_algorithm, runtime, binding)
                    self._live_sensor_frames.begin(binding, result["frame"], self._sensor_algorithm.kinds)
                    if "sensorFaultHash" in binding:
                        self._sensor_algorithm.fault.origin = result["frame"]
                if action == "start" and self._raw_sensor_archive is not None:
                    sensor_ticks = {kind: (getattr(actor, "attributes", None) or {}).get("sensor_tick")
                                    for kind, actor in runtime["sensors"].items()
                                    if kind in RAW_SENSOR_KINDS}
                    armed = self._archive_call("begin", binding, result["frame"],
                                               step_seconds=DT, sensor_ticks=sensor_ticks)
                    self._raw_archive_armed = result["rawSensorArchiveArmed"] = armed is True
                    if armed is not True and self._raw_archive_error is None:
                        self._raw_archive_error = "raw_sensor_begin_failed"
                    if self._raw_archive_error:
                        result["rawSensorArchiveError"] = self._raw_archive_error
                if action == "start":
                    self._start_collision_observation(runtime, binding, result)
                self._script_collision_observations(result,runtime,binding)
                if recorded_frame is not None and self._collision_evidence is not None:
                    # A callback may arrive shortly after the engine snapshot.
                    if collision_stop_required or self._collision_evidence.stop_required():
                        self._guard(binding, guard, ticket)
                        self._simulation.scheduler.dispatch([(ego, self._control_factory(**FULL_BRAKE))])
                        result["collisionStopRequired"] = True
                if algorithm_step is not None:
                    result["algorithmStep"] = algorithm_step
                if self._sensor_algorithm is not None and (target == "PAUSED" or result.get("collisionStopRequired")):
                    self._sensor_algorithm.close()
                if stages is not None:
                    mark("resultMs")
                    stages["totalMs"] = round((previous_stage - started) * 1000, 3)
                    result["providerTimingMs"] = stages
                self._phase = target
                return result
        except BaseException as error:
            if isinstance(getattr(error, "content_pack_evidence", None), dict):
                # Preserve the native pack backend's explicit unknown boundary;
                # the ordinary bind-existing precheck adapter cannot downgrade it.
                raise
            if ("authoringPlanHash" in binding and self._authoring_backend is not None
                    and self._authoring_backend.has_custody):
                wrote = True
            if advancing_trial:
                # A sampled decision advanced controller state. Never retry it
                # against the same input frame, even on a rejected admission.
                advancing_trial.terminal = True
            if self._sensor_algorithm is not None:
                self._sensor_algorithm.close()
            if callable(getattr(initializing_baseline, "close", None)):
                initializing_baseline.close()
            if wrote and callable(getattr(self._baseline, "close", None)):
                self._baseline.close()
            if wrote:
                if self._collision_evidence is not None:
                    self._collision_evidence.abort()
                if self._sensor_algorithm is not None:
                    self._live_sensor_frames.close()
                if self._raw_archive_armed:
                    self._archive_call("abort")
                    self._raw_archive_armed = False
                self._phase = "UNKNOWN"
                if isinstance(error, ExecutionNotApplied):
                    raise ExecutionError(error.code, str(error), error.status) from error
                raise
            if isinstance(error, (ExecutionNotApplied, ExecutionRolledBack)):
                raise
            if isinstance(error, Exception):
                raise ExecutionNotApplied(getattr(error, "code", "native_precheck_failed"), str(error), getattr(error, "status", 409)) from error
            raise
        finally:
            self._lock.release()
