"""Owned authoring Actors on injected native handles; no client or second clock.

The backend owns world generation and identity handoff. This transaction owns
the supplied ego and every successfully attributed Actor, weather and dynamics.
All native writes recheck the backend's current opaque ownership guard.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import math

from .authoring_run_contract_v1 import AUTHORING_TOLERANCES, validate_authoring_plan as validate_authoring_plan_v1, plan_hash
from .scene_script_runtime import ActorObservation, ActorSpec, SceneScriptRuntime, SceneScriptRuntimeError
from .dynamics_capability import carla_family
from .execution_kernel import ExecutionError
from .native_dynamics import NativeDynamics, prepare_fleet_dynamics, validate_params
from .native_scene import WEATHER_FIELDS, WEATHER_REQUIRED
from .physics_fields import native_value
from .road_grip import REFERENCE_MU, equivalent_multiplier
from .segmented_road_grip import SegmentedRoadGrip, POSITIONS, clock as grip_clock
from .native_lane_change import NativeLaneChange
from .scene_script_evidence import SceneScriptEvidence
from .native_signal_binding import NativeSignalBinding
from .official_scene_contract import (PLAN_SCHEMA as OFFICIAL_PLAN_SCHEMA, FOUR_PLAN_SCHEMAS, OFFICIAL_PLAN_SCHEMAS,
    validate_official_scene_plan, official_hash)
from .official_native_source import verify_official_source
from .native_signal_hold import NativeSignalHold

EPS = 1e-6  # Existing numeric representation guard, not a placement tolerance.
WHEELS = ("FL", "FR", "RL", "RR")
SEALED = {"wheelWidthM", "corneringStiffness", "springRate", "suspensionDampingRatio"}
STOP = {"throttle": 0., "brake": 1., "steer": 0.}
RELEASE = {"throttle": 0., "brake": 0., "steer": 0.}
NEUTRAL_RELEASE = {**RELEASE, "manual_gear_shift": True, "gear": 0}


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _same(actual, expected):
    return _finite(actual) and _finite(expected) and math.isclose(actual, expected, rel_tol=EPS, abs_tol=EPS)


def _fail(code, message):
    raise ExecutionError(code, message)


def _native_signature(value, depth=0, path="$"):
    """Read finite SDK properties, never substitute requested model values."""
    if depth > 8:
        _fail("authoring_physics_unreadable", "原生完整物理对象嵌套超过预算：" + path)
    if value is None or type(value) in (bool, str, int):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            _fail("authoring_physics_unreadable", "原生物理对象包含非有限字段：" + path)
        return value
    if type(value) is dict:
        if len(value) > 128 or any(type(key) is not str for key in value):
            _fail("authoring_physics_unreadable", "原生物理字典字段超过预算或不可读：" + path)
        return {key: _native_signature(item, depth + 1, path + "." + key) for key, item in value.items()}
    if isinstance(value, (list, tuple)) or (hasattr(value, "__iter__") and hasattr(value, "__len__")):
        if len(value) > 128:
            _fail("authoring_physics_unreadable", "原生物理列表超过预算：" + path)
        return [_native_signature(item,depth+1,path+"["+str(index)+"]") for index, item in enumerate(value)]
    keys = [key for key in dir(value) if not key.startswith("_")]
    result = {}
    if len(keys)>128:
        _fail("authoring_physics_unreadable", "原生物理字段超过预算：" + path)
    for key in keys:
        item = getattr(value,key)
        if not callable(item):
            result[key]=_native_signature(item,depth+1,path+"."+key)
    if not result:
        _fail("authoring_physics_unreadable", "原生物理对象没有可独立回读字段：" + path
              + " nativeType=" + type(value).__module__ + "." + type(value).__name__)
    return result


def _signature_same(actual, expected):
    if type(expected) is dict:
        return type(actual) is dict and set(actual)==set(expected) and all(_signature_same(actual[k],v) for k,v in expected.items())
    if type(expected) is list:
        return type(actual) is list and len(actual)==len(expected) and all(_signature_same(a,b) for a,b in zip(actual,expected))
    if type(expected) in (int,float):
        return _same(actual,expected)
    return type(actual) is type(expected) and actual==expected


def _signature_differences(actual, expected, path="$", limit=32):
    """Bounded actual before/after evidence; never infer configuration semantics."""
    rows = []
    def compare(current, before, field):
        if len(rows) >= limit:
            return
        if type(before) is dict and type(current) is dict and set(before) == set(current):
            for key in sorted(before): compare(current[key], before[key], field + "." + key)
        elif type(before) is list and type(current) is list and len(before) == len(current):
            for index, (item, original) in enumerate(zip(current, before)):
                compare(item, original, field + "[" + str(index) + "]")
        elif not _signature_same(current, before):
            rows.append({"path": field, "before": deepcopy(before), "observed": deepcopy(current)})
    compare(actual, expected, path)
    return rows


def _restorable_physics_signature(physics):
    signature = _native_signature(physics)
    # These are native world observations, not restorable physics settings.
    # Wheel identity/order is checked separately by NativeDynamics._read_wheels.
    for wheel in signature.get("wheels", []):
        for field in ("location", "position", "wheel_index", "old_location", "velocity"):
            wheel.pop(field, None)
    return signature


def role_name(plan, actor_id):
    return "aw-hil-authoring-" + hashlib.sha256((plan_hash(plan) + ":" + actor_id).encode()).hexdigest()[:24]


def _pose_values(pose):
    return {"x": pose["x"], "y": -pose["y"], "z": pose.get("z", 0.), "yaw": -pose["yawDeg"]}


def _state(snapshot, native_id):
    row = snapshot.find(native_id)
    if row is None or row.id != native_id:
        _fail("authoring_actor_missing", "Actor未出现在同一确认仿真帧")
    pose, velocity = row.get_transform(), row.get_velocity()
    values = {"x": pose.location.x, "y": pose.location.y, "z": pose.location.z,
              "yawDeg": pose.rotation.yaw, "vx": velocity.x, "vy": velocity.y, "vz": velocity.z}
    if not all(_finite(value) for value in values.values()):
        _fail("authoring_readback_nonfinite", "Actor原生位姿或速度回读非有限")
    return {**values, "speedMps": math.sqrt(sum(values[key]**2 for key in ("vx", "vy", "vz")))}


class AuthoringTransaction:
    def __init__(self, plan, *, world, carla, guard, scheduler, clock, native_version, baseline_factory=None, run_id=None):
        self.official = plan.get("schemaVersion") in OFFICIAL_PLAN_SCHEMAS
        if self.official:
            self.plan = validate_official_scene_plan(plan)
        elif plan.get("schemaVersion") == "aw-hil.authoring-plan/2":
            from .authoring_run_contract_v2 import validate_authoring_plan as validate_authoring_plan_v2
            self.plan = validate_authoring_plan_v2(plan)
        else:
            self.plan = validate_authoring_plan_v1(plan)
        self.plan_sha = plan_hash(self.plan)
        self.world, self.carla, self.guard, self.clock = world, carla, guard, clock
        if scheduler is None:
            _fail("authoring_scheduler_missing", "必须复用唯一仿真运行时控制调度器")
        self.scheduler = scheduler
        self.native_version, self.family = native_version, carla_family(native_version)
        if self.family not in ("1.0", "0.9.16"):
            _fail("authoring_engine_version", "原生引擎版本未核验")
        self.baseline_factory = baseline_factory
        self.doc = self.plan["document"]
        self.assets = {(row["assetId"], row["version"]): row for row in self.plan.get("assets", [])}
        self.resources = {(row["resourceId"], row["resourceVersion"]): row for row in self.plan.get("dynamics", [])}
        self.official_manifests = {row["actorId"]: row for row in self.plan.get("actors", [])} if self.official else {}
        self._native_defaults = {}
        self._control_mismatches = []
        self.specs = {row["id"]: row for row in self.doc["actors"]}
        self.controlled_ids = frozenset(self.plan.get("testedVehicleIds", [aid for aid, row in self.specs.items() if row["role"] == "ego"]))
        self._initial_neutral_ids = frozenset(aid for aid,row in self.specs.items()
            if row["kind"]=="vehicle" and row["speedMps"]>0.)
        self.roles = {aid:role_name(self.plan,aid) for aid in self.specs}
        self.actors, self.controllers, self.dynamics = {}, {}, {}
        self.equivalence, self.applied_dynamics = {}, {}
        self._physics_original = {}
        self._spawn_readback = {}
        self._registration_receipt = None
        self._preparation_steps = []
        self._world_id = getattr(world, "id", None)
        self._attempted = self._ready = self._failed = False
        self._unknown_spawn = self._unknown_tick = self._unknown_write = False
        self._weather_before = None
        self._weather_written = False
        self._weather_requested = None
        self._frame = self._time = self._origin = None
        self._step = 0
        self._pending = None
        self._script_runtime = None
        self._script_step = None
        self._script_native_readback = []
        self.run_id = run_id
        self._script_evidence = None
        self._lane_changes = {}
        self._lane_events = {}
        self._lane_transition_observations = []
        self._script_events = []
        self._borrowed_signals = {}
        self._signal_holds = {}
        self._signal_hold_frame = []
        self._closed = None
        self._route_index = {}
        self._route_complete = set()
        self._fired = set()
        self._target_speeds = {row["id"]: row["speedMps"] for row in self.doc["actors"]}
        self._ramp_clock = {}
        self.segmented_grip = (SegmentedRoadGrip(self.plan, world, carla, self._check, self.family)
                               if self.doc["road"].get("segments") else None)
        self._grip_inputs, self._grip_bases = {}, {}
        self._validate_supported()
        if self.doc.get("script") is not None:
            role_map = {"ego": "ego", "traffic": "npc"}
            actor_specs = {aid: ActorSpec(spec["kind"],
                                           "traffic-light" if spec["kind"] == "traffic-light" else
                                           "obstacle" if spec["role"] == "static" else
                                           role_map[spec["role"]], len(spec.get("route", [])))
                           for aid, spec in self.specs.items()}
            try:
                self._script_runtime = SceneScriptRuntime(self.doc["script"], self.doc["durationS"], actor_specs)
                self._script_evidence = SceneScriptEvidence(self.doc["script"],self.specs,
                    world=world,carla=carla,guard=self._check,run_id=run_id)
            except SceneScriptRuntimeError as exc:
                _fail("authoring_script_invalid", str(exc))

    def custody(self):
        """Local ownership evidence; never a native-state or cleanup claim."""
        return {"ownedActorIds":[actor.id for actor in self.actors.values()],
                "actorIds":{aid:actor.id for aid,actor in self.actors.items()},
                "attempted":self._attempted,"ready":self._ready,"failed":self._failed,
                "unknownNativeWrite":bool(self._unknown_spawn or self._unknown_tick or self._unknown_write),
                "cleanupAttempted":self._closed is not None}

    def _validate_supported(self):
        if self.doc.get("sensors"):
            _fail("authoring_sensor_edit_unsupported", "本事务不修改传感器配置")
        weather = self.doc["environment"].get("nativeWeather")
        if (type(weather) is not dict or weather.get("targetCarlaVersion") != self.family
                or not isinstance(weather.get("source"), str) or not weather["source"].strip()
                or type(weather.get("parameters")) is not dict
                or not WEATHER_REQUIRED <= weather["parameters"].keys()
                or set(weather["parameters"]) - WEATHER_FIELDS
                or not all(_finite(v) for v in weather["parameters"].values())):
            _fail("authoring_native_weather_required", "需有来源且与引擎版本一致的完整原生天气目录，不能猜测OSC映射")
        for actor in self.specs.values():
            if actor["kind"] == "road-marking":
                _fail("road_marking_unsupported", "路面标线原生部署尚未接入，禁止作为静态障碍物生成或静默忽略")
            if not self.official:
                asset = self.assets[(actor["assetId"], actor["assetVersion"])]
                engine = asset.get("engineAssetBinding")
            if not self.official and (type(engine) is not dict or set(engine) != {"sourceSha256", "blueprintId", "targetCarlaVersion", "reviewState", "evidenceSha256"}
                    or engine["sourceSha256"] != asset["sourceSha256"] or engine["blueprintId"] != actor["blueprintId"]
                    or engine["targetCarlaVersion"] != self.family or engine["reviewState"] != "approved"):
                _fail("authoring_engine_asset_unverified", "资产缺少精确原件与目标蓝图的服务端引擎审核闭包")
            if actor["kind"] == "cyclist":
                _fail("authoring_cyclist_unsupported", "自行车原生动力学与控制尚未验证")
            if actor["id"] in self.controlled_ids and (actor.get("behaviors") or actor.get("route")):
                _fail("authoring_ego_action_conflict", "主车由冻结外部算法唯一控制，尚未接入编排路线或动作控制")
            if actor["kind"] == "vehicle":
                reference = actor.get("dynamicsProfile")
                if (not self.official or reference is not None) and (not reference or (reference["resourceId"], reference["resourceVersion"]) not in self.resources):
                    _fail("missing_dynamics_profile", "每辆运行车辆必须绑定精确动力学档案")
                config = self.resources[(reference["resourceId"], reference["resourceVersion"])]["config"] if reference else {}
                if any(set(wheel) & SEALED for wheel in config.get("nativePhysics", {}).get("params", {}).get("wheels", [])):
                    _fail("authoring_sealed_physics", "四项封存轮胎及悬架参数不得下发")
                if reference:
                    settings = config["nativePhysics"]
                    params = {"massKg": settings["massKg"]} if settings["schemaVersion"] == "aw-hil.native-mass/1" else settings["params"]
                    try:
                        validate_params(params)
                    except ValueError as exc:
                        _fail("invalid_dynamics_resource", "冻结动力学参数无效：" + str(exc))
                if actor["id"] not in self.controlled_ids and (actor["speedMps"] or actor.get("route") or actor.get("behaviors")) and self.baseline_factory is None:
                    _fail("authoring_vehicle_controller_unavailable", "交通车辆的动态速度与路线需要已验证的纯控制基准")
                if actor["id"] not in self.controlled_ids and (actor["speedMps"] or actor.get("behaviors")) and len(actor.get("route", [])) < 2:
                    _fail("authoring_route_required", "动态交通车辆需明确至少两个路线点，不能猜车道")
            elif actor["kind"] == "pedestrian" and (actor["speedMps"] or actor.get("behaviors")) and len(actor.get("route", [])) < 2:
                _fail("authoring_route_required", "移动行人需明确路线点，不能猜方向")
            for index, behavior in enumerate(actor.get("behaviors", [])):
                if behavior["action"] not in ("set-speed", "stop") or behavior.get("targetId") is not None:
                    _fail("authoring_behavior_unsupported", f"对象{actor['id']}动作{index+1}没有已实现的正式控制语义")
        if self.doc.get("script") is not None:
            for event in self.doc["script"]["events"]:
                action = event["action"]
                spec = self.specs.get(event["actorId"])
                if action["type"] in {"set-speed", "follow-route", "change-lane"}:
                    if spec is None or spec["kind"] not in {"vehicle", "pedestrian"}:
                        _fail("authoring_script_actor_unsupported", "速度事件必须绑定车辆或行人")
                    if spec["kind"] == "vehicle" and (self.baseline_factory is None or len(spec.get("route", [])) < 2):
                        _fail("authoring_script_controller_unavailable", "剧本车辆速度事件需要已验证控制器和至少两个路线点")
                if action["type"] == "signal-state" and (spec is None or spec["kind"] != "traffic-light"):
                    _fail("authoring_script_signal_actor_invalid", "信号灯事件必须绑定交通灯参与者")

    def _check(self):
        self.guard()
        if self.world.id != self._world_id:
            _fail("authoring_source_changed", "制作事务所属原生世界已变化")

    def _clock(self, snapshot):
        frame, elapsed = getattr(snapshot, "frame", None), getattr(getattr(snapshot, "timestamp", None), "elapsed_seconds", None)
        if type(frame) is not int or frame < 0 or not _finite(elapsed) or elapsed < 0:
            _fail("authoring_clock_invalid", "缺少确认原生帧和仿真时间")
        return frame, float(elapsed)

    def _advance(self, tick=None):
        if self._unknown_tick:
            _fail("authoring_tick_unknown", "上一次推进结果未知，禁止再次推进")
        self._check()
        before = self.world.get_snapshot()
        frame, elapsed = self._clock(before)
        if self._frame is not None and (frame != self._frame or not _same(elapsed, self._time)):
            _fail("authoring_foreign_tick", "其他写者推进了制作事务时钟")
        self._unknown_tick = True
        snapshot = tick() if tick is not None else self.clock.advance(frame, elapsed)
        observed_frame, observed_time = self._clock(snapshot)
        if observed_frame != frame + 1 or not _same(observed_time - elapsed, .05):
            _fail("authoring_tick_unknown", "推进未确认恰好一帧和0.05秒")
        self._frame, self._time = observed_frame, observed_time
        self._unknown_tick = False
        return snapshot

    def _physics_advance(self, tick):
        self._brake()
        snapshot = self._advance(tick)
        self._verify_stop()
        return self._clock(snapshot)

    def _actor(self, actor_id):
        actor = self.actors[actor_id]
        if actor_id in self._borrowed_signals:
            return self._borrowed_signals[actor_id]._identity()
        native = self.world.get_actor(actor.id)
        if (native is None or native.id != actor.id or native.is_alive is not True
                or native.type_id != self.specs[actor_id]["blueprintId"]
                or native.attributes.get("role_name") != self.roles[actor_id]):
            _fail("authoring_actor_identity_changed", "制作Actor的原生身份或归属已变化")
        return actor

    def _brake(self):
        controls = []
        for aid, actor in self.actors.items():
            kind = self.specs[aid]["kind"]
            if kind == "vehicle":
                controls.append((self._actor(aid), self.carla.VehicleControl(**STOP), False))
            elif kind == "pedestrian":
                controls.append((self._actor(aid), self.carla.WalkerControl(speed=0., direction=self.carla.Vector3D(x=0., y=0., z=0.), jump=False), True))
        self._dispatch(controls)

    def _dispatch(self,controls):
        self._check()
        prior=self._unknown_write
        self._unknown_write=True
        self.scheduler.dispatch((), controls)
        self._unknown_write=prior

    def _verify_stop(self):
        for aid in self.actors:
            kind=self.specs[aid]["kind"]
            if kind=="static" or self.specs[aid]["role"]=="static":
                continue
            control=self._actor(aid).get_control()
            if kind=="vehicle":
                if (any(not _same(getattr(control,key,None),value) for key,value in STOP.items())
                        or getattr(control,"reverse",None) is not False or getattr(control,"hand_brake",None) is not False):
                    expected = self.carla.VehicleControl(**STOP)
                    self._control_mismatch(self._actor(aid), expected, control, False, "stop")
            elif not _same(getattr(control,"speed",None),0.) or getattr(control,"jump",None) is not False:
                expected = self.carla.WalkerControl(speed=0., direction=self.carla.Vector3D(x=0., y=0., z=0.), jump=False)
                self._control_mismatch(self._actor(aid), expected, control, True, "stop")

    def _control_mismatch(self, actor, expected, observed, walker, phase):
        fields = ("speed", "jump") if walker else ("throttle", "brake", "steer", "reverse", "hand_brake")
        if phase=="initial-release":fields=(*fields,"manual_gear_shift","gear")
        def values(control):
            result = {key: getattr(control, key, None) for key in fields}
            if walker:
                result["direction"] = {axis: getattr(getattr(control, "direction", None), axis, None) for axis in "xyz"}
            return result
        before, after = values(expected), values(observed)
        row = {"actorId": next((aid for aid, candidate in self.actors.items() if candidate.id == actor.id), None),
            "nativeActorId": actor.id, "phase": phase, "frameId": self.world.get_snapshot().frame,
            "expected": before, "observed": after, "differences": _signature_differences(after, before)}
        self._control_mismatches.append(row)
        label = "制动控制" if phase == "stop" else "行人方向或控制" if walker else "控制"
        _fail("authoring_brake_mismatch" if phase == "stop" else "authoring_control_mismatch",
              "原生" + label + "回读不一致：" + str(row["actorId"]) + " " + str(row))

    def _placement(self, aid):
        actor, spec = self._actor(aid), self.specs[aid]
        actual = actor.get_transform()
        target = _pose_values(spec["pose"])
        actual_xyz=[getattr(actual.location,axis) for axis in "xyz"]
        position_error = math.dist(actual_xyz, [target[axis] for axis in "xyz"]) if all(_finite(value) for value in actual_xyz) else None
        yaw_error = abs(math.remainder(actual.rotation.yaw-target["yaw"],360)) if _finite(actual.rotation.yaw) else None
        self._spawn_readback[aid] = {"requestedCarlaPose": target,
            "observedCarlaPose": {"x": actual.location.x, "y": actual.location.y, "z": actual.location.z,
                "yaw": actual.rotation.yaw, "pitch": actual.rotation.pitch, "roll": actual.rotation.roll},
            "positionErrorM": position_error, "yawErrorDeg": yaw_error, "matched": False}
        if (not all(_finite(value) for value in actual_xyz) or math.dist(actual_xyz,[target[axis] for axis in "xyz"])>AUTHORING_TOLERANCES["positionM"]
                or not _finite(actual.rotation.yaw) or abs(math.remainder(actual.rotation.yaw-target["yaw"],360))>AUTHORING_TOLERANCES["yawDeg"]):
            _fail("authoring_pose_mismatch", "生成位姿回读与冻结ENU坐标不一致：" + aid
                  + " positionErrorM=" + str(position_error) + " yawErrorDeg=" + str(yaw_error))
        if not _same(actual.rotation.pitch, 0) or not _same(actual.rotation.roll, 0):
            _fail("authoring_pose_mismatch", "生成Actor包含未声明俯仰或侧倾")
        if self.official:
            box = _native_signature(actor.bounding_box)
            self._spawn_readback[aid] = {"requestedCarlaPose": target,
                "observedCarlaPose": {"x": actual.location.x, "y": actual.location.y, "z": actual.location.z, "yaw": actual.rotation.yaw},
                "nativeBoundingBox": box, "nativeBoundingBoxSha256": official_hash(box),
                "manifestSha256": self.official_manifests[aid]["manifestSha256"], "matched": True,
                "source": "official-native-blueprint", "uploadedGeometryClaimed": False}
            return
        asset = self.assets[(spec["assetId"], spec["assetVersion"])]
        dimensions = asset["config"]["dimensions"]
        box = actor.bounding_box
        if any(not _same(getattr(box.extent, axis)*2, dimensions[key]) for axis, key in (("x", "lengthM"), ("y", "widthM"), ("z", "heightM"))):
            _fail("authoring_geometry_mismatch", "原生蓝图包围盒尺寸与审核资产不同，不能冒称上传模型已生效")
        frame = asset["frameDeclaration"]["collision"]
        center = asset["config"]["collision"]["center"]
        delta = [center[axis]-origin for axis, origin in zip("xyz", frame["origin"])]
        expected = [sum(a*b for a,b in zip(delta, frame[key])) for key in ("forward", "left", "up")]
        expected[1] *= -1
        if any(not _same(getattr(box.location, axis), value) for axis, value in zip("xyz", expected)):
            _fail("authoring_collision_mismatch", "原生包围盒原点与审核碰撞坐标不同")
        rotation = getattr(box,"rotation",None)
        if rotation is None or any(not _same(getattr(rotation,key,None),0.) for key in ("pitch","yaw","roll")):
            _fail("authoring_collision_mismatch", "原生包围盒旋转未获审核声明")
        self._spawn_readback[aid] = {"requestedCarlaPose":target,
                                    "observedCarlaPose":{"x":actual.location.x,"y":actual.location.y,"z":actual.location.z,"yaw":actual.rotation.yaw},
                                    "dimensions":deepcopy(dimensions),"matched":True}

    def _apply_weather(self):
        weather = self.doc["environment"]["nativeWeather"]["parameters"]
        if self.official:
            self._weather_requested = deepcopy(weather)
            self._verify_weather(weather)
            return
        before = self.world.get_weather()
        candidate = self.world.get_weather()
        if before is candidate or any(not hasattr(before, key) or not hasattr(candidate, key) for key in weather):
            _fail("authoring_weather_unavailable", "原生天气对象不可独立复制或缺字段")
        self._weather_before = before
        self._weather_requested = deepcopy(weather)
        for key, value in weather.items():
            setattr(candidate, key, value)
        self._check()
        self._unknown_write = True
        self._weather_written = True
        self.world.set_weather(candidate)
        self._unknown_write = False
        self._verify_weather(weather)

    def _settle_native_defaults(self, tick):
        """Observe braked native settling; preparation frames are never exam frames."""
        stable = 0
        for _ in range(100):
            self._brake()
            snapshot = self._advance(tick)
            self._verify_stop()
            speeds = {aid: _state(snapshot, actor.id)["speedMps"] for aid, actor in self.actors.items()
                      if self.specs[aid]["kind"] in {"vehicle", "pedestrian"}}
            within = all(speed <= AUTHORING_TOLERANCES["initialSpeedMps"] for speed in speeds.values())
            stable = stable + 1 if within else 0
            self._preparation_steps.append({"phase": "native-defaults-braked-settling", "frameId": snapshot.frame,
                "simTimeSec": snapshot.timestamp.elapsed_seconds, "speedMps": speeds,
                "stopControlsConfirmed": True, "withinStopTolerance": within, "consecutiveStableFrames": stable,
                "formalExamFrame": False})
            if stable >= 3:
                return
        _fail("official_native_settling_unconfirmed", "原生默认准备在100帧预算内未确认连续三帧制动静止，不开始正式考试")

    def _release_initial_controls(self, tick):
        """Confirm streamed control release before writing initial velocities.

        A non-ticking batch ACK does not prove that the previous braked control
        has left the native physics step. Keep this barrier in preparation and
        use the sole clock plus actual control readback, never a delay/retry.
        """
        vehicles=[aid for aid in self.actors if self.specs[aid]["kind"]=="vehicle"]
        if not vehicles:return
        before=self._frame
        expected={aid:self.carla.VehicleControl(**(NEUTRAL_RELEASE if aid in self._initial_neutral_ids else RELEASE)) for aid in vehicles}
        self._dispatch([(self._actor(aid),expected[aid],False) for aid in vehicles])
        snapshot=self._advance(tick)
        fields=("throttle","brake","steer","hand_brake","reverse","manual_gear_shift","gear")
        controls={}
        mismatches=[]
        for aid in vehicles:
            actor=self._actor(aid);observed=actor.get_control()
            matched=(all(_same(getattr(observed,key,None),value) for key,value in RELEASE.items())
                     and getattr(observed,"hand_brake",None) is False and getattr(observed,"reverse",None) is False)
            comparison_fields=list(fields[:5])
            if aid in self._initial_neutral_ids:
                matched=matched and getattr(observed,"manual_gear_shift",None) is True and type(getattr(observed,"gear",None)) is int and observed.gear==0
                comparison_fields.extend(("manual_gear_shift","gear"))
            controls[aid]={"nativeActorId":actor.id,"requested":{key:getattr(expected[aid],key,None) for key in fields},
                "observed":{key:getattr(observed,key,None) for key in fields},"comparisonFields":comparison_fields,"matched":matched}
            if not matched:mismatches.append((actor,expected[aid],observed))
        self._preparation_steps.append({"phase":"initial-vehicle-controls-released","inputFrameId":before,
            "frameId":snapshot.frame,"simTimeSec":snapshot.timestamp.elapsed_seconds,
            "controls":controls,"nativeControlReadbackConfirmed":not mismatches,"formalExamFrame":False})
        if mismatches:
            actor,requested,observed=mismatches[0]
            self._control_mismatch(actor,requested,observed,False,"initial-release")

    def _initial_velocity_policy(self):
        return {"contractVersion":"aw-hil.native-initial-velocity/1",
            "strategy":"confirmed-native-neutral-one-shot-prephysics-target",
            "neutralVehicleIds":sorted(self._initial_neutral_ids),"requestedSpeedChanged":False,
            "physicsParametersWritten":False,"constantVelocityOverride":False,
            "firstInputSnapshot":"final-preparation-snapshot-neutral-for-listed-actors",
            "firstFormalControl":"automatic","automaticReadback":"first-input-frame+1"}

    def _verify_weather(self, expected=None):
        actual = self.world.get_weather()
        for key, value in (expected or self._weather_requested).items():
            if not _finite(getattr(actual,key,None)) or abs(getattr(actual,key)-value)>AUTHORING_TOLERANCES["weather"]:
                _fail("authoring_weather_mismatch", "原生天气字段写入或回读不一致：" + key)
        return {key: float(getattr(actual, key)) for key in (expected or self._weather_requested)}

    def _apply_dynamics(self, aid, tick):
        spec, actor = self.specs[aid], self._actor(aid)
        if self.official and not spec.get("dynamicsProfile"):
            raw_physics = actor.get_physics_control()
            full_native = _native_signature(raw_physics)
            native = _restorable_physics_signature(raw_physics)
            self._native_defaults[aid] = native
            self.applied_dynamics[aid] = {"schemaVersion": "aw-hil.native-defaults-readback/1",
                "nativeActorId": actor.id, "blueprintId": actor.type_id,
                "manifestSha256": self.official_manifests[aid]["manifestSha256"],
                "physics": deepcopy(native), "physicsSha256": official_hash(native),
                "fullNativePhysics": full_native, "fullNativePhysicsSha256": official_hash(full_native),
                "nativeStateExcludedFromConfiguration": ["wheels[].location", "wheels[].position", "wheels[].wheel_index",
                    "wheels[].old_location", "wheels[].velocity"],
                "physicsWritten": False, "roadFrictionWritten": False, "defaults": "carla-native-defaults"}
            return
        reference = spec["dynamicsProfile"]
        resource = self.resources[(reference["resourceId"], reference["resourceVersion"])]
        row = {"kind": "vehicle", "id": resource["resourceId"], "version": resource["resourceVersion"],
               "sha256": resource["configSha256"], "value": resource["config"]}
        original = prepare_fleet_dynamics(row, actor, spec["blueprintId"], self.native_version)
        params = deepcopy(original.params)
        physics = actor.get_physics_control()
        self._physics_original[aid] = _restorable_physics_signature(physics)
        if self.official:
            # Native roads retain their actual material. Apply only explicitly
            # selected vehicle parameters, without the custom-road mu multiplier.
            self.dynamics[aid] = original
            self._unknown_write = True
            try:
                receipt = original.apply(actor, self._check, lambda: self._physics_advance(tick))
            except BaseException:
                if not original.attempted:
                    self._unknown_write = False
                raise
            self._unknown_write = False
            self.applied_dynamics[aid] = {**receipt, "nativeActorId": actor.id,
                "manifestSha256": self.official_manifests[aid]["manifestSha256"],
                "physicsWritten": original.attempted, "roadFrictionWritten": False,
                "configurationSource": "frozen-native-dynamics"}
            return
        wheels = list(physics.wheels)
        if len(wheels) != 4:
            _fail("authoring_wheel_count", "均匀μ等效要求四轮原生物理回读")
        supplied = {entry["position"]: entry for entry in params.get("wheels", [])}
        combined, evidence = [], []
        mu = self.doc["road"]["roadMu"]
        projected = self.segmented_grip.sample(actor, self.world.get_snapshot(), physics=physics) if self.segmented_grip else None
        bases = []
        for position, wheel in zip(WHEELS, wheels):
            native_base = native_value(wheel, "friction_force_multiplier")
            entry = deepcopy(supplied.get(position, {"position": position}))
            base = entry.get("frictionMultiplier", native_base)
            if not _finite(base):
                _fail("authoring_mu_baseline_missing", "缺少真实轮胎摩擦倍率基线")
            effective_mu = projected["wheels"][WHEELS.index(position)]["requestedMu"] if projected else mu
            possible_mu = [mu, *(part["roadMu"] for part in self.doc["road"].get("segments", []))]
            if self.segmented_grip and any(not 0 <= base * value / REFERENCE_MU <= 10 for value in possible_mu):
                _fail("authoring_mu_native_range", "任一权威区间的派生倍率越界，未开始该车物理修改")
            derived = base * effective_mu / REFERENCE_MU
            if not _finite(derived) or not 0 <= derived <= 10:
                _fail("authoring_mu_native_range", "路面μ等效倍率超出原生范围，不能用静默限幅冒充线性等效")
            target = equivalent_multiplier(base, effective_mu)
            if target != derived:
                _fail("authoring_mu_native_range","路面μ等效倍率超出原生范围，不能用静默限幅冒充线性等效")
            entry["frictionMultiplier"] = target
            combined.append(entry)
            evidence.append({"position": position, "baselineMultiplier": base, "targetMultiplier": target,
                             "baselineSource": "frozen-dynamics" if "frictionMultiplier" in supplied.get(position, {}) else "native-readback"})
            if projected:
                bases.append({"baselineMultiplier": base, "baselineSource": evidence[-1]["baselineSource"]})
                projected["wheels"][WHEELS.index(position)]["previousTargetMultiplier"] = float(native_base)
        params["wheels"] = combined
        transaction = NativeDynamics(row, original.before, validate_params(params), spec["blueprintId"],
                                     target_carla_version=original.target_carla_version,
                                     server_version=original.server_version)
        self.dynamics[aid] = transaction
        self.equivalence[aid] = {"contract": "aw-hil.road-grip/1", "requestedMu": mu, "referenceMu": REFERENCE_MU,
                                 "implementation": "equivalent-tire-friction-not-native-contact-material", "wheels": evidence}
        self._unknown_write = True
        try:
            self.applied_dynamics[aid] = transaction.apply(actor, self._check, lambda: self._physics_advance(tick))
        except BaseException:
            if not transaction.attempted:
                self._unknown_write=False
            raise
        self._unknown_write = False
        if projected:
            self._grip_inputs[aid], self._grip_bases[aid] = projected, bases

    def _prepare_grip_step(self, snapshot):
        """Only a business input frame may change segmented tyre targets."""
        inputs = {}
        for aid, transaction in self.dynamics.items():
            sample = self.segmented_grip.sample(self._actor(aid), snapshot)
            previous = [wheel["frictionMultiplier"] for wheel in transaction.expected["wheels"]]
            targets = []
            for index, row in enumerate(sample["wheels"]):
                target = self._grip_bases[aid][index]["baselineMultiplier"] * row["requestedMu"] / REFERENCE_MU
                if not _finite(target) or not 0 <= target <= 10:
                    _fail("authoring_mu_native_range", "分段派生倍率越界，禁止限幅")
                row["previousTargetMultiplier"] = previous[index]
                targets.append(target)
            self._unknown_write = True
            try:
                transaction.update_wheel_friction(self._actor(aid), targets, self._check)
            except BaseException:
                if getattr(transaction, "friction_update_attempted", True) is False:
                    self._unknown_write = False
                raise
            self._unknown_write = False
            inputs[aid] = sample
        self._grip_inputs = inputs

    def _grip_frame(self, snapshot, phase):
        rows = []
        observed_clock = grip_clock(snapshot)
        for aid, transaction in self.dynamics.items():
            transaction.verify(self._actor(aid))
            observed = self.segmented_grip.sample(self._actor(aid), snapshot)
            original = self._grip_inputs[aid]
            physics = self._actor(aid).get_physics_control()
            if grip_clock(self.world.get_snapshot()) != observed_clock:
                _fail("authoring_grip_clock", "读取原生倍率期间世界被其他写者推进")
            wheels = []
            for index, (before, after, native) in enumerate(zip(original["wheels"], observed["wheels"], physics.wheels)):
                if phase == "preparation" and before["requestedMu"] != after["requestedMu"]:
                    _fail("authoring_grip_preparation_boundary", "准备期间跨过不同μ区间，禁止盲目重新准备")
                target = self._grip_bases[aid][index]["baselineMultiplier"] * before["requestedMu"] / REFERENCE_MU
                actual = native_value(native, "friction_force_multiplier")
                if not _finite(actual) or not _same(actual, target):
                    _fail("authoring_mu_readback_mismatch", "同一确认帧原生轮胎倍率与输入区间目标不符")
                wheels.append({**deepcopy(before), **deepcopy(self._grip_bases[aid][index]),
                    "targetMultiplier": target, "readbackMultiplier": float(actual),
                    "observedCenterWorldM": after["centerWorldM"], "observedProjection": after["projection"],
                    "observedSegmentIndex": after["segmentIndex"]})
            rows.append({"instanceId": aid, "nativeActorId": self.actors[aid].id,
                "resourceSha256": transaction.resource["resourceSha256"], "inputClock": original["inputClock"],
                "appliedForFrame": original["inputClock"]["frame"] + 1, "readbackClock": observed_clock, "wheels": wheels})
        return self.segmented_grip.envelope(snapshot, rows, phase=phase)

    def prepare(self, ego=None, *, tick=None):
        if self._attempted or self._closed is not None:
            _fail("authoring_prepare_repeated", "制作事务初始化不能重复执行")
        self._attempted = True
        try:
            self._check()
            settings=self.world.get_settings()
            if settings.synchronous_mode is not True or not _same(settings.fixed_delta_seconds,.05):
                _fail("authoring_clock_not_owned","制作事务需要当前所有者已配置的0.05秒同步时钟")
            initial = self.world.get_snapshot()
            self._frame, self._time = self._clock(initial)
            if self.official:
                verify_official_source(self.plan, self.world, self.native_version, guard=self._check)
            reserved = {actor.id for actor in self.world.get_actors()}
            if self.plan["schemaVersion"] in FOUR_PLAN_SCHEMAS:
                injected = ego if type(ego) is dict else {}
                if set(injected) != self.controlled_ids:
                    _fail("authoring_ego_required", "四辆VUT须由同一后端生成并按冻结身份完整注入")
            else:
                ego_specs = [row for row in self.specs.values() if row["role"] == "ego"]
                if len(ego_specs) != 1 or ego is None:
                    _fail("authoring_ego_required", "主车须由同一后端交接阶段生成后注入")
                injected = {ego_specs[0]["id"]: ego}
            for aid, controlled in injected.items():
                if (type(getattr(controlled, "id", None)) is not int or controlled.id <= 0
                        or controlled.type_id != self.specs[aid]["blueprintId"]
                        or controlled.attributes.get("role_name") != self.roles[aid]):
                    _fail("authoring_ego_identity", "交接VUT身份或归属不匹配")
                self.actors[aid] = controlled
            if len({actor.id for actor in injected.values()}) != len(injected):
                _fail("authoring_ego_identity", "多辆VUT不能引用同一原生Actor")
            injected_native_ids = {actor.id for actor in injected.values()}
            if any(actor.id not in injected_native_ids and actor.type_id.startswith(("vehicle.","walker.")) for actor in self.world.get_actors()):
                _fail("authoring_unbound_occupancy","世界已有未绑定交通Actor，不能混入正式制作场景")
            library = self.world.get_blueprint_library()
            blueprints = {}
            for aid, spec in self.specs.items():
                if spec.get("nativeBinding"):
                    continue
                bp = library.find(spec["blueprintId"])
                if bp is None or bp.id != spec["blueprintId"] or not bp.has_attribute("role_name"):
                    _fail("authoring_blueprint_missing", "原生蓝图库缺少精确模型或可核验归属字段：" + aid)
                blueprints[aid] = bp
            for aid, spec in self.specs.items():
                if aid in injected:
                    continue
                if spec.get("nativeBinding"):
                    borrowed = NativeSignalBinding(spec,self.world,self.carla,self._check)
                    self._borrowed_signals[aid] = borrowed
                    self.actors[aid] = borrowed.actor
                    if self.official and any(event["actorId"]==aid and event["action"]["type"]=="signal-state"
                                             for event in self.doc.get("script",{}).get("events",[])):
                        native_manifest=next(row for row in self.plan["nativeSource"]["mapActors"] if row["nativeActorId"]==borrowed.actor.id)
                        self._signal_holds[aid]=NativeSignalHold(spec,native_manifest["signalTiming"],self.world,self.carla,self._check)
                    continue
                bp = blueprints[aid]
                bp.set_attribute("role_name", self.roles[aid])
                target = _pose_values(spec["pose"])
                pose = self.carla.Transform(self.carla.Location(**{k: target[k] for k in "xyz"}),
                                           self.carla.Rotation(pitch=0., yaw=target["yaw"], roll=0.))
                self._check()
                self._unknown_spawn = True
                actor = self.world.try_spawn_actor(bp, pose)
                if actor is None:
                    self._unknown_spawn = False
                    _fail("authoring_spawn_rejected", "生成被引擎明确拒绝：" + aid)
                if (type(actor.id) is not int or actor.id <= 0 or actor.id in reserved
                        or actor.id in {old.id for old in self.actors.values()}
                        or actor.type_id != spec["blueprintId"] or actor.attributes.get("role_name") != self.roles[aid]):
                    _fail("authoring_spawn_unknown", "生成返回Actor身份不明确，禁止重试")
                self.actors[aid] = actor
                self._unknown_spawn = False
            # Spawn responses precede CARLA's streaming actor registry. A new
            # actor can report zero transforms before its first confirmed tick.
            registered = self._advance(tick)
            self._registration_receipt = {"schemaVersion": "aw-hil.native-registration-snapshot/1",
                "worldId": str(self._world_id), "planHash": self.plan_sha,
                "frameId": registered.frame, "simTimeSec": registered.timestamp.elapsed_seconds,
                "actors": [], "readbackTolerances": deepcopy(AUTHORING_TOLERANCES),
                "source": "confirmed-native-registration-frame", "requestedDocumentChanged": False}
            for aid, actor in self.actors.items():
                observed = registered.find(actor.id)
                if observed is None or observed.id != actor.id:
                    _fail("authoring_actor_registration_unconfirmed", "生成Actor未出现在唯一准备推进的确认原生帧")
                self._actor(aid)
                self._registration_receipt["actors"].append({"actorId": aid, "nativeActorId": actor.id,
                    "blueprintId": actor.type_id, "requestedPoseENU": deepcopy(self.specs[aid]["pose"]),
                    "observed": _state(registered, actor.id)})
                self._placement(aid)
            self._registration_receipt["sha256"] = official_hash(self._registration_receipt)
            for hold in self._signal_holds.values():
                self._unknown_write=True
                hold.request_preparation_horizon(self.doc["durationS"])
                self._unknown_write=False
            self._brake()
            self._apply_weather()
            if self.official:
                self._settle_native_defaults(tick)
            for aid, spec in self.specs.items():
                if spec["kind"] == "vehicle":
                    self._apply_dynamics(aid, tick)
                if (spec["kind"] == "vehicle" and aid not in self.controlled_ids and self.baseline_factory
                        and (spec["speedMps"] or spec.get("route") or spec.get("behaviors")
                             or self._script_runtime is not None and any(event["actorId"] == aid for event in self.doc.get("script", {}).get("events", [])))):
                    self.controllers[aid] = self.baseline_factory(self.world, self._actor(aid), deepcopy(spec))
                    if not callable(getattr(self.controllers[aid], "step", None)):
                        _fail("authoring_controller_invalid", "交通车辆控制器缺少纯step接口")
            self._release_initial_controls(tick)
            for aid, actor in self.actors.items():
                spec = self.specs[aid]
                if spec["kind"] == "vehicle":
                    yaw = math.radians(-spec["pose"]["yawDeg"])
                    speed = spec["speedMps"]
                    self._check()
                    self._unknown_write = True
                    actor.set_target_velocity(self.carla.Vector3D(x=speed*math.cos(yaw), y=speed*math.sin(yaw), z=0.))
                    self._unknown_write = False
                elif spec["kind"] == "pedestrian" and spec["speedMps"]:
                    self._dispatch([self._walker(aid, spec["speedMps"], _state(self.world.get_snapshot(), actor.id))])
            snapshot = self._advance(tick)
            initial_speeds={}
            for aid, actor in self.actors.items():
                observed=_state(snapshot,actor.id)
                within=abs(observed["speedMps"]-self.specs[aid]["speedMps"])<=AUTHORING_TOLERANCES["initialSpeedMps"]
                row={"nativeActorId":actor.id,"requestedSpeedMps":self.specs[aid]["speedMps"],
                     "observed":observed,"withinInitialSpeedTolerance":within}
                if self.specs[aid]["kind"]=="vehicle":
                    control=self._actor(aid).get_control()
                    row["nativeControl"]={key:getattr(control,key,None) for key in ("throttle","brake","steer","hand_brake","reverse","manual_gear_shift","gear")}
                    if aid in self._initial_neutral_ids:
                        row["nativeNeutralConfirmed"]=(all(_same(getattr(control,key,None),value) for key,value in RELEASE.items())
                            and control.hand_brake is False and control.reverse is False
                            and getattr(control,"manual_gear_shift",None) is True and type(getattr(control,"gear",None)) is int and control.gear==0)
                initial_speeds[aid]=row
            self._preparation_steps.append({"phase":"initial-speed-readback","frameId":snapshot.frame,
                "simTimeSec":snapshot.timestamp.elapsed_seconds,"actors":initial_speeds,
                "readbackTolerances":{"initialSpeedMps":AUTHORING_TOLERANCES["initialSpeedMps"]},
                "complete":all(row["withinInitialSpeedTolerance"] and row.get("nativeNeutralConfirmed",True) for row in initial_speeds.values()),"formalExamFrame":False,
                **({"initialVelocityPolicy":self._initial_velocity_policy()} if self._initial_neutral_ids else {})})
            for aid,row in initial_speeds.items():
                if not row.get("nativeNeutralConfirmed",True):
                    _fail("authoring_initial_neutral_unconfirmed", "初速确认帧未保持原生空挡控制："+aid)
                if not row["withinInitialSpeedTolerance"]:
                    _fail("authoring_initial_speed_mismatch", "原生初速度回读与冻结场景不一致：" + aid)
            self._origin = self._time
            grip_evidence = self._grip_frame(snapshot, "preparation") if self.segmented_grip else None
            self._ready = True
            signal_preparation={aid:hold.confirm_preparation_horizon(snapshot) for aid,hold in self._signal_holds.items()}
            return {"schemaVersion": "aw-hil.official-scene-preparation/1" if self.official else "aw-hil.authoring-preparation/1", "planHash": self.plan_sha,
                    "frame": self._frame, "simulationTime": self._time, "actors": self._actor_rows(snapshot),
                    "placementReadback":deepcopy(self._spawn_readback),
                    "registrationSnapshot": deepcopy(self._registration_receipt),
                    "preparationSteps": deepcopy(self._preparation_steps),
                    **({"initialVelocityPolicy":self._initial_velocity_policy()} if self._initial_neutral_ids else {}),
                    "weather": self._verify_weather(), "dynamicsReceipts": deepcopy(self.applied_dynamics),
                    "environmentCoverage":{"nativeReadbackFields":sorted(self._weather_requested),
                                           "exportOnlyFields":[key for key in ("clockTime","openScenario") if key in self.doc["environment"]],
                                           "dateTimeOrIlluminanceApplied":False},
                    "roadMuEquivalence": deepcopy(self.equivalence), "engineVerified": False,
                    "readbackTolerances":deepcopy(AUTHORING_TOLERANCES),
                    "controllerEvidence":{aid:controller.evidence() for aid,controller in self.controllers.items()
                                          if callable(getattr(controller,"evidence",None)) and isinstance(controller.evidence(),dict)},
                    "visualAssetEquivalenceVerified": False, "productionAccepted": False,
                    **({"signalTimingCustody":{aid:{"before":deepcopy(hold.before),"timingWritten":hold.written,
                        "preparationHorizon":signal_preparation[aid],
                        "plannedRuntimeTimingWrites":True,"freezeWritten":False,"elapsedPhaseRestorable":False}
                        for aid,hold in self._signal_holds.items()}} if self._signal_holds else {}),
                    **({"officialSource": {"schemaVersion": self.plan["schemaVersion"],
                        "nativeSourceSha256": official_hash(self.plan["nativeSource"]),
                        "nativeDefaults": not bool(self.dynamics), "weatherWritten": False,
                        "roadMu": {"requested": self.doc["road"]["roadMu"], "status": "unavailable", "applied": False}}}
                       if self.official else {}),
                    **({"borrowedSignals":{aid:signal.receipt() for aid,signal in self._borrowed_signals.items()}}
                       if self._borrowed_signals else {}),
                    **({"roadGripFrame": grip_evidence} if grip_evidence is not None else {})}
        except BaseException as error:
            self._failed = True
            try:
                error.authoringCustody=self.custody()
                error.authoringPreparation = {"registrationSnapshot": deepcopy(self._registration_receipt),
                    "placementReadback": deepcopy(self._spawn_readback), "planHash": self.plan_sha,
                    "preparationSteps": deepcopy(self._preparation_steps),
                    "ready": False, "requestedDocumentChanged": False}
            except (AttributeError,TypeError):
                pass
            raise

    def _actor_rows(self, snapshot):
        rows = []
        for aid, actor in self.actors.items():
            self._actor(aid)
            spec = self.specs[aid]
            identity = ({"officialManifestSha256": self.official_manifests[aid]["manifestSha256"],
                         "sourceKind": self.official_manifests[aid]["sourceKind"]} if self.official else
                        {"sourceSha256": self.assets[(spec["assetId"], spec["assetVersion"])]["sourceSha256"],
                         "assetSha256": self.assets[(spec["assetId"], spec["assetVersion"])]["assetSha256"]})
            rows.append({"actorId": aid, "nativeActorId": actor.id, "blueprintId": actor.type_id,
                         "assetId": spec["assetId"], "assetVersion": spec["assetVersion"],
                         **identity,
                         **_state(snapshot, actor.id)})
        return rows

    def _trigger(self, trigger, aid, states, elapsed):
        kind = trigger["type"]
        if kind == "time":
            value = elapsed
        elif kind == "speed":
            value = states[aid]["speedMps"]
        else:
            first, second = states[aid], states[trigger["targetId"]]
            value = math.dist([first[k] for k in "xyz"], [second[k] for k in "xyz"])
        return value >= trigger["value"] if trigger["comparison"] == "at-least" else value <= trigger["value"]

    def _route_target(self, aid, state):
        route = self.specs[aid].get("route", [])
        if not route:
            return None
        index = self._route_index.setdefault(aid, 0)
        # Progress follows the explicit segment's end plane. No waypoint radius
        # or hidden shortcut/teleport threshold is introduced.
        while index < len(route):
            previous = route[index-1] if index else self.specs[aid]["pose"]
            target = route[index]
            p = [state["x"], -state["y"], state["z"]]
            segment = [target[k]-previous[k] for k in "xyz"]
            delta = [p[i]-target[k] for i,k in enumerate("xyz")]
            if sum(a*b for a,b in zip(segment,delta)) < 0:
                break
            index += 1
        if index==len(route):
            self._route_complete.add(aid)
            index=len(route)-1
        self._route_index[aid] = index
        target = route[index]
        return {"x": target["x"], "y": -target["y"], "z": target.get("z", 0.)}

    def _walker(self, aid, speed, state):
        target = self._route_target(aid, state)
        if target is None and speed:
            _fail("authoring_route_required", "行人缺少明确路线")
        delta = [target[k]-state[k] for k in "xyz"] if target else [0.,0.,0.]
        distance = math.sqrt(sum(v*v for v in delta))
        direction = [v/distance for v in delta] if distance else [0.,0.,0.]
        control = self.carla.WalkerControl(speed=float(speed if distance and aid not in self._route_complete else 0),
                                          direction=self.carla.Vector3D(**dict(zip("xyz",direction))), jump=False)
        return self._actor(aid), control, True

    def _actions(self, snapshot, step):
        if not self._ready or self._failed or self._closed is not None or self._pending is not None:
            _fail("authoring_actions_unavailable", "制作Actor当前不可执行新帧")
        if type(step) is not int or step != self._step+1 or self._clock(snapshot) != (self._frame, self._time):
            _fail("authoring_frame_changed", "动作必须绑定上一次确认的唯一帧")
        if self._clock(self.world.get_snapshot()) != (self._frame,self._time):
            _fail("authoring_frame_changed", "决策输入不再是当前原生世界帧")
        self._check()
        self._verify_weather()
        if self.segmented_grip:
            self._prepare_grip_step(snapshot)
        states = {aid: _state(snapshot, actor.id) for aid,actor in self.actors.items()}
        script_commands = {}
        if self._script_runtime is not None:
            if not isinstance(self.run_id,str) or not self.run_id:
                _fail("authoring_script_run_unbound", "剧本帧必须绑定已准入的真实Run身份")
            if self._script_evidence.previous_frame is None:
                self._script_evidence.prime(snapshot,states,self.actors)
            self._script_events = []
            observations = {aid: ActorObservation((row["x"], -row["y"], row["z"]), row["speedMps"], -row["yawDeg"])
                            for aid, row in states.items()}
            try:
                self._script_step = self._script_runtime.advance(self._frame, self._time - self._origin, observations)
            except SceneScriptRuntimeError as exc:
                _fail("authoring_script_frame_invalid", str(exc))
            for command in self._script_step.commands:
                if command.actor_id in script_commands:
                    _fail("authoring_script_action_conflict", "同一帧存在多个同一参与者剧本动作")
                script_commands[command.actor_id] = command
            # Validate every native operation before any signal mutation.
            for command in self._script_step.commands:
                spec = self.specs[command.actor_id]
                action = command.action
                if action["type"] == "signal-state":
                    actor = self._actor(command.actor_id)
                    if not callable(getattr(actor, "set_state", None)) or not callable(getattr(actor, "get_state", None)):
                        _fail("authoring_signal_native_unavailable", "交通灯缺少可回读的原生set_state/get_state，禁止下发")
                elif action["type"] in {"set-speed", "follow-route", "change-lane"} and spec["kind"] == "vehicle":
                    if command.actor_id not in self.controllers:
                        _fail("authoring_script_controller_unavailable", "剧本车辆动作没有归属已验证控制器")
                    if action["type"] == "change-lane":
                        aid = command.actor_id
                        if self._lane_events.get(aid) != command.event_id:
                            self._lane_changes[aid] = NativeLaneChange(self.world,self.carla,action["targetLane"],guard=self._check)
                            self._lane_events[aid] = command.event_id
                        # All lane topology checks precede any native signal or control write.
                        self._lane_changes[aid].target(states[aid],self._frame)
            if self._clock(self.world.get_snapshot()) != (self._frame,self._time):
                _fail("authoring_frame_changed", "原生车道/信号读取期间世界被外部推进")
            self._script_native_readback = []
            self._signal_hold_frame = []
            for command in self._script_step.commands:
                if command.action["type"] != "signal-state":
                    continue
                actor = self._actor(command.actor_id)
                state_name = command.action["signalState"]
                state_value = getattr(getattr(self.carla, "TrafficLightState", None), state_name.capitalize(), None)
                if state_value is None:
                    _fail("authoring_signal_state_unsupported", "CARLA交通灯状态枚举缺少精确映射")
                self._check()
                self._unknown_write = True
                hold=self._signal_holds.get(command.actor_id)
                if hold is not None:
                    remaining=command.end_time_s-(self._time-self._origin)
                    hold.request(state_name,remaining,snapshot,command.event_id)
                actor.set_state(state_value)
                self._unknown_write = False
                self._script_native_readback.append({"eventId": command.event_id, "actorId": command.actor_id,
                    "nativeActorId": actor.id, "action": deepcopy(command.action), "applied": False,
                    "requestedState": state_name, "requestedForFrame": self._frame+1})
        controls = []
        for aid,spec in self.specs.items():
            if aid in self.dynamics and not self.segmented_grip:
                self.dynamics[aid].verify(self._actor(aid))
            if aid in self.controlled_ids or spec["role"] == "static":
                continue
            for index,behavior in enumerate(() if self._script_runtime is not None else spec.get("behaviors", [])):
                key = aid,index
                if key not in self._fired and self._trigger(behavior["trigger"],aid,states,self._time-self._origin):
                    self._fired.add(key)
                    self._target_speeds[aid] = 0. if behavior["action"] == "stop" else behavior["speedMps"]
            command = script_commands.get(aid)
            action = command.action if command else None
            speed = (action["speedMps"] if action and action["type"] in {"set-speed", "follow-route", "change-lane"}
                     else 0. if action and action["type"] == "hold" else self._target_speeds[aid])
            if action and action["type"] in {"set-speed","follow-route","change-lane"}:
                previous = self._ramp_clock.get(aid)
                if previous is None:
                    dt = .05
                else:
                    previous_frame, previous_time = previous
                    dt = self._time - previous_time
                    if self._frame != previous_frame + 1 or not _same(dt,.05):
                        _fail("authoring_speed_ramp_clock", "速度命令累计必须绑定恰好一个真实确认帧间隔")
                delta = action["accelerationMps2"] * dt
                prior_target = self._target_speeds[aid]
                speed = max(prior_target-delta,min(prior_target+delta,speed))
                self._target_speeds[aid] = speed
                self._ramp_clock[aid] = self._frame,self._time
            if action and action["type"] == "signal-state":
                continue
            if spec["kind"] == "pedestrian":
                controls.append(self._walker(aid,speed,states[aid]))
            elif aid in self.controllers:
                lane = self._lane_changes.get(aid)
                if action and action["type"] == "follow-route" and lane is not None and lane.completed:
                    del self._lane_changes[aid]
                    lane = None
                target = lane.target(states[aid],self._frame) if lane else self._route_target(aid,states[aid])
                controller=self.controllers[aid]
                native_step=getattr(controller,"step_native_waypoint",None)
                target_speed=float(0. if aid in self._route_complete and not lane else speed)
                control = (native_step(snapshot,target_speed,lane.native_target(self._frame),lane.target_lane)
                    if lane and callable(native_step) else controller.step(snapshot,target_speed,target))
                controls.append((self._actor(aid),control,False))
            else:
                controls.append((self._actor(aid),self.carla.VehicleControl(**STOP),False))
        self._pending = {"step":step,"controls":controls}
        if step==1 and self._initial_neutral_ids:
            for _,control,walker in controls:
                if not walker:control.manual_gear_shift=False
        return tuple(controls)

    def actions(self,snapshot,step):
        try:
            return self._actions(snapshot,step)
        except BaseException:
            self._failed=True
            raise

    def _observe(self, snapshot):
        if self._pending is None or self._closed is not None:
            _fail("authoring_no_pending_frame", "没有待确认的制作动作帧")
        frame, elapsed = self._clock(snapshot)
        if frame != self._frame+1 or not _same(elapsed-self._time,.05):
            self._failed = True
            _fail("authoring_observation_mismatch", "制作帧未确认唯一时钟推进")
        # This snapshot is already the sole clock's confirmed F+1. Consume it
        # before semantic lane validation can fail, so cleanup never retries a
        # known tick as if it were foreign or unknown.
        input_frame, input_time = self._frame, self._time
        confirmed_frame, confirmed_time = frame, elapsed
        self._frame, self._time = confirmed_frame, confirmed_time
        for actor,control,walker in self._pending["controls"]:
            observed = actor.get_control()
            keys = ("speed","jump") if walker else ("throttle","brake","steer")
            if any((getattr(observed,k) is not getattr(control,k)) if k=="jump" else not _same(getattr(observed,k),getattr(control,k)) for k in keys):
                self._failed = True
                self._control_mismatch(actor, control, observed, walker, "business-step")
            if walker and any(not _same(getattr(observed.direction,key,None),getattr(control.direction,key,None)) for key in "xyz"):
                self._failed=True
                self._control_mismatch(actor, control, observed, walker, "business-step")
        automatic_handoff=None
        if self._pending["step"]==1 and self._initial_neutral_ids:
            rows={}
            for aid,spec in self.specs.items():
                if spec["kind"]!="vehicle":continue
                actor=self._actor(aid);control=actor.get_control()
                rows[aid]={"nativeActorId":actor.id,"requestedManualGearShift":False,
                    "observed":{key:getattr(control,key,None) for key in ("throttle","brake","steer","hand_brake","reverse","manual_gear_shift","gear")},
                    "automaticConfirmed":getattr(control,"manual_gear_shift",None) is False and type(getattr(control,"gear",None)) is int}
            automatic_handoff={"contractVersion":"aw-hil.native-initial-velocity-handoff/1",
                "inputFrameId":input_frame,"readbackFrameId":frame,"simTimeSec":elapsed,
                "neutralVehicleIds":sorted(self._initial_neutral_ids),"actors":rows,
                "complete":all(row["automaticConfirmed"] for row in rows.values()),"source":"native-get-control-after-first-formal-advance"}
            if not automatic_handoff["complete"]:
                error=ExecutionError("authoring_automatic_handoff_unconfirmed","首正式F+1原生回读未确认从准备空挡交回自动挡")
                error.authoringAutomaticHandoff=deepcopy(automatic_handoff)
                raise error
        if self._script_step is not None:
            for hold in self._signal_holds.values():
                if hold.pending is not None:
                    self._signal_hold_frame.append(hold.confirm(snapshot))
            for row in self._script_native_readback:
                actor = self._actor(row["actorId"])
                expected = getattr(getattr(self.carla, "TrafficLightState", None), row["requestedState"].capitalize(), None)
                if expected is None or actor.get_state() != expected:
                    self._failed = True
                    details=self._signal_holds[row["actorId"]].diagnostics(row["requestedState"]) if row["actorId"] in self._signal_holds else {
                        "nativeActorId":actor.id,"requestedState":row["requestedState"],"observedNativeState":str(actor.get_state()),"frameId":frame}
                    _fail("authoring_signal_readback_mismatch", "同一确认帧交通灯状态回读不一致："+str(details))
                row.update(applied=True,readbackState=row["requestedState"])
                row.pop("requestedState",None)
                row.pop("requestedForFrame",None)
            for command in self._script_step.commands:
                self._script_events.append(self._script_evidence.event(command.event_id,command.actor_id,
                    "script-action-confirmed",frame,elapsed,state="applied"))
            for aid,lane in self._lane_changes.items():
                row = lane.observe(_state(snapshot,self.actors[aid].id),frame)
                if lane._transition_observation is not None:
                    self._lane_transition_observations.append({"actorId":aid,"frameId":frame,
                        "simTimeSec":elapsed,**deepcopy(lane._transition_observation)})
                eid = self._lane_events[aid]
                original_action = next(event["action"] for event in self.doc["script"]["events"] if event["id"]==eid)
                self._script_native_readback.append({"eventId":eid,"actorId":aid,"nativeActorId":self.actors[aid].id,
                    "action":deepcopy(original_action),"applied":True,**row})
                if lane.started_frame == input_frame:
                    self._script_events.append(self._script_evidence.event(eid,aid,"change-lane-start",frame,elapsed,state="started"))
                if row["newlyCompleted"]:
                    self._script_runtime.confirm_native_completion(eid,frame,elapsed-self._origin)
                    self._script_events.append(self._script_evidence.event(eid,aid,"change-lane-complete",frame,elapsed,state="completed"))
        self._check()
        self._verify_weather()
        for aid,transaction in self.dynamics.items():
            transaction.verify(self._actor(aid))
        for aid, expected in self._native_defaults.items():
            actual = _restorable_physics_signature(self._actor(aid).get_physics_control())
            if not _signature_same(actual, expected):
                paths = [row["path"] for row in _signature_differences(actual, expected)]
                _fail("official_native_defaults_changed", "原生默认物理参数在正式Run期间发生变更：" + aid + " " + ",".join(paths))
        self._frame,self._time = confirmed_frame,confirmed_time
        self._step = self._pending["step"]
        self._pending = None
        result = {"frame":frame,"simulationTime":elapsed,"step":self._step,
                "actors":self._actor_rows(snapshot),"triggeredActions":[{"actorId":aid,"index":i} for aid,i in sorted(self._fired)],
                "productionAccepted":False, **({"roadGripFrame": self._grip_frame(snapshot, "step")} if self.segmented_grip else {})}
        if automatic_handoff is not None:result["initialVelocityAutomaticHandoff"]=automatic_handoff
        if self._lane_transition_observations and self._lane_transition_observations[-1]["frameId"]==frame:
            result["laneTransitionObservations"]=[deepcopy(row) for row in self._lane_transition_observations if row["frameId"]==frame]
        if self._signal_hold_frame:result["signalTimingHolds"]=deepcopy(self._signal_hold_frame)
        if self._script_step is not None:
            result["sceneScript"] = self._script_evidence.frame(snapshot,
                {aid:_state(snapshot,actor.id) for aid,actor in self.actors.items()},self.actors,
                input_frame=frame-1,seconds=elapsed,elapsed=elapsed-self._origin,
                step=self._script_step.as_dict(),native_readback=deepcopy(self._script_native_readback),events=self._script_events)
        return result

    def observe(self,snapshot):
        try:
            return self._observe(snapshot)
        except BaseException:
            self._failed=True
            raise

    def close(self, tick=None):
        if self._closed is not None:
            return deepcopy(self._closed)
        errors, checks, destroyed = [], [], []
        result = self._closed = {"restored":False,"destroyedActorIds":destroyed,"cleanupChecks":checks,"errors":errors,
                                 "brakeConfirmed":not self.actors,"dynamicsRestored":{},"weatherRestored":False}
        if not self._attempted and not self.actors and not self._weather_written:
            result.update(restored=True,weatherRestored=True,unknownNativeWrite=False,
                          frame=self._frame,simulationTime=self._time)
            return deepcopy(result)
        if self._unknown_spawn or self._unknown_tick or self._unknown_write:
            errors.append("unknown-native-write")
        try:
            if not errors:
                for _ in range(32):
                    self._brake()
                    snapshot = self._advance(tick)
                    self._verify_stop()
                    speeds={aid:_state(snapshot,actor.id)["speedMps"] for aid,actor in self.actors.items() if self.specs[aid]["role"] != "static"}
                    result.setdefault("brakeSteps",[]).append({"frameId":snapshot.frame,
                        "simTimeSec":snapshot.timestamp.elapsed_seconds,"nativeControlReadbackConfirmed":True,
                        "dispatch":"acknowledged-batch-no-tick" if self.scheduler.batch is not None else "direct-control-interface",
                        "speedMps":speeds})
                    if all(speed < .1 for speed in speeds.values()):
                        result["brakeConfirmed"] = True
                        break
                else:
                    errors.append("brake-unconfirmed")
        except Exception as exc:
            errors.append("brake-readback")
            result["brakeReadbackFailure"]={"code":getattr(exc,"code",type(exc).__name__),"reason":str(exc),
                "lastConfirmedFrame":self._frame,"lastConfirmedSimTimeSec":self._time}
        if not errors:
            for aid, expected in self._native_defaults.items():
                try:
                    observed = _restorable_physics_signature(self._actor(aid).get_physics_control())
                    if not _signature_same(observed, expected):
                        result.setdefault("nativeDefaultsMismatch", {})[aid] = {
                            "differences": _signature_differences(observed, expected),
                            "observedPhysics": observed, "observedPhysicsSha256": official_hash(observed)}
                        _fail("official_native_defaults_changed", "默认物理参数未保持，不允许伪造恢复")
                    result["dynamicsRestored"][aid] = {"defaultsRetained": True,
                        "physicsWritten": False, "physicsSha256": official_hash(observed)}
                except Exception:
                    errors.append("native-defaults-changed-" + aid)
            for aid,transaction in reversed(list(self.dynamics.items())):
                try:
                    self._unknown_write=True
                    result["dynamicsRestored"][aid] = transaction.restore(self._actor(aid),self._check,lambda:self._physics_advance(tick),rollback=not self._ready)
                    if not _signature_same(_restorable_physics_signature(self._actor(aid).get_physics_control()),self._physics_original[aid]):
                        _fail("authoring_full_physics_restore_mismatch", "完整原生物理对象恢复回读不一致")
                    result["dynamicsRestored"][aid]["fullPhysicsReadbackMatched"]=True
                    self._unknown_write=False
                except Exception:
                    errors.append("dynamics-restore-"+aid)
                    break
            if not errors and self._weather_written:
                try:
                    self._check()
                    self._unknown_write = True
                    self.world.set_weather(self._weather_before)
                    self._unknown_write = False
                    expected = {key:getattr(self._weather_before,key) for key in self._weather_requested}
                    self._verify_weather(expected)
                    result["weatherRestored"] = True
                except Exception:
                    errors.append("weather-restore")
            elif not errors:
                result["weatherRestored"] = True
        for aid,actor in reversed(list(self.actors.items())):
            if aid in self._borrowed_signals:
                continue
            try:
                self._actor(aid)
                self._check()
                if actor.destroy() is not True:
                    errors.append("destroy-unconfirmed-"+aid)
                else:
                    destroyed.append(actor.id)
            except Exception:
                errors.append("destroy-failed-"+aid)
        if not errors:
            try:
                clean=0
                for _ in range(8):
                    snapshot = self._advance(tick)
                    live = [i for i in destroyed if snapshot.find(i) is not None or
                            (self.world.get_actor(i) is not None and self.world.get_actor(i).is_alive is not False)]
                    registry = [actor.id for actor in self.world.get_actors() if actor.id in destroyed]
                    checks.append({"frame":snapshot.frame,"remaining":live,"inWorldRegistry":registry})
                    clean = clean+1 if not live and not registry else 0
                    if clean==2:
                        break
                else:
                    errors.append("removal-unconfirmed")
            except Exception:
                errors.append("cleanup-readback")
        if self._borrowed_signals:
            result["borrowedSignals"] = {}
            pending_signal_restores=[]
            for aid,signal in self._borrowed_signals.items():
                try:
                    self._check()
                    self._unknown_write=True
                    if aid in self._signal_holds:self._signal_holds[aid].request_restore()
                    signal.request_restore()
                    self._unknown_write=False
                    pending_signal_restores.append(aid)
                except Exception:
                    errors.append("borrowed-signal-restore-"+aid)
            if pending_signal_restores:
                try:
                    restored_snapshot=self._advance(tick)
                    result["borrowedSignalRestoreClock"]={"frameId":restored_snapshot.frame,
                        "simTimeSec":restored_snapshot.timestamp.elapsed_seconds,"source":"sole-world-clock-confirmed-restoration-frame"}
                    for aid in pending_signal_restores:
                        if aid in self._signal_holds:
                            result.setdefault("signalTimingRestoration",{})[aid]=self._signal_holds[aid].confirm_restore(restored_snapshot)
                        result["borrowedSignals"][aid]=self._borrowed_signals[aid].confirm_restore()
                except Exception as exc:
                    errors.append("borrowed-signal-restore-confirmation: "+str(exc))
        for controller in self.controllers.values():
            if callable(getattr(controller,"close",None)):
                try:
                    controller.close()
                except Exception:
                    errors.append("controller-close")
        result["restored"] = not errors and result["brakeConfirmed"] and result["weatherRestored"]
        if self._control_mismatches:
            result["controlMismatches"] = deepcopy(self._control_mismatches)
        result.update(frame=self._frame,simulationTime=self._time,unknownNativeWrite=bool(self._unknown_spawn or self._unknown_tick or self._unknown_write))
        return deepcopy(result)
