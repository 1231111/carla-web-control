"""Authoring preparation on the existing gateway's client, ticket and clock.

This is an injected backend of CarlaRuntimeProvider, never an HTTP world writer.
The immutable plan remains the scene; native observations are separate evidence.
Local adoption callbacks must not issue SDK calls or enter the legacy queue.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import math
import threading

from .authoring_run_contract_v1 import (AUTHORING_SUPPORT, SEGMENTED_AUTHORING_SUPPORT, canonical_plan, plan_hash,
                                      validate_authoring_plan as validate_authoring_plan_v1)
from .authoring_road_material_binding import build_road_material_index
from .authoring_transaction import AuthoringTransaction, role_name
from .actor_scheduler import ActorScheduler
from .execution_kernel import ExecutionError, ExecutionNotApplied, _identity
from .simulation_runtime import ScenePlan, SimulationRuntime, WorldClock
from .physics_fields import native_value


def _clock(snapshot):
    frame, seconds = snapshot.frame, snapshot.timestamp.elapsed_seconds
    if type(frame) is not int or frame < 0 or type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
        raise ExecutionError("authoring_clock_unavailable", "原生时钟不可用")
    return frame, float(seconds)


def _inventory(world):
    rows = [{"id": actor.id, "blueprintId": actor.type_id,
             "parentId": getattr(getattr(actor, "parent", None), "id", None)} for actor in world.get_actors()]
    return sorted(rows, key=lambda row: row["id"])


def _receipt_budget(plan):
    """Reject a known bounded-receipt fault before the first native mutation.

    Four copies of sparse parameters reserve native before/readback and nested
    public/transaction evidence. Per-Actor reserve covers IDs, doubles, placement,
    controls, uniform-mu and bounded preparation frames; the envelope reserves the
    identity handoffs and complete weather/settings acknowledgements.
    """
    params = {(row["resourceId"],row["resourceVersion"]):row["config"]["nativePhysics"].get("params",{})
              for row in plan["dynamics"]}
    predicted=16*1024
    for actor in plan["document"]["actors"]:
        predicted+=12288 if actor["kind"]=="vehicle" else 4096
        if plan["document"]["road"].get("segments") and actor["kind"] == "vehicle":
            predicted+=8192  # complete outer + retained transaction per-wheel proofs
        reference=actor.get("dynamicsProfile")
        if reference:
            predicted+=4*len(canonical_plan(params[(reference["resourceId"],reference["resourceVersion"])]))
    if predicted>65536:
        raise ExecutionNotApplied("authoring_receipt_budget","完整制作回执超过既有64KiB预算，尚未开始原生修改")
    return predicted


class AuthoringBackend:
    def __init__(self, *, carla, read_runtime, read_identity, gateway_id, gate, read_ticket,
                 owned_streams, adopt_local, sensor_specs, register_sensor,
                 clear_local_sensors, baseline_factory=None, content_pack_capability=lambda: False):
        self.carla, self._runtime, self._local_identity = carla, read_runtime, read_identity
        self._gateway, self.gate, self._ticket = gateway_id, gate, read_ticket
        self._streams, self._adopt = owned_streams, adopt_local
        self._sensor_specs, self._register_sensor = sensor_specs, register_sensor
        self._clear_sensors = clear_local_sensors
        self._baseline_factory = baseline_factory
        self._content_pack_capability = content_pack_capability
        self._cache = None
        self._local_stage = None
        self._cache_lock = threading.RLock()
        self._active = None

    @property
    def has_custody(self):
        active=self._active
        return bool(active is not None and (active.get("writeAttempted") or active.get("coordinationStarted")
                    or active.get("unknown") or active.get("ego") is not None or active.get("sensors")
                    or active.get("savedSettings") is not None))

    @staticmethod
    def _identity_value(value):
        return _identity(value["gatewayId"], value["source"], value["sensors"], allow_missing_ego=True)

    def read_preparation_source(self):
        """Read local handles/cache only. Each native write separately checks them."""
        with self._cache_lock:
            if self._cache is None:
                raise ExecutionError("preparation_source_unavailable", "请先读取真实世界准备源", 503)
            result = deepcopy(self._cache)
        runtime = self._runtime()
        source = result["source"]
        if (runtime.get("world") is None or runtime.get("client") is None
                or str(runtime["world"].id) != source["worldId"]
                or getattr(runtime.get("ego"), "id", None) != source["egoId"]
                or getattr(runtime.get("camera"), "id", None) != source["cameraId"]):
            raise ExecutionError("source_changed", "准备源本地句柄已变化")
        for row in result["sensors"]:
            if row["sensorId"] is not None:
                actor = runtime.get("sensors", {}).get(row["kind"])
                if (actor is None or actor.id != row["sensorId"]
                        or getattr(getattr(actor, "parent", None), "id", None) != row["parentId"]):
                    raise ExecutionError("source_changed", "准备源传感器本地归属已变化")
        if self._local_stage == "sensors-created" and self._identity_value(self._local_identity()) != {
                key: result[key] for key in ("gatewayId", "source", "sensors")}:
            raise ExecutionError("source_changed", "准备源传感器登记代次或真实会话已变化")
        return result

    def capture_preparation_source(self):
        """Explicit native read; caller owns the service's native-read slot/gate."""
        runtime = self._runtime()
        world, client = runtime.get("world"), runtime.get("client")
        if world is None or client is None or runtime.get("controlsActive"):
            raise ExecutionNotApplied("authoring_world_unavailable", "需连接空闲CARLA世界并停止其他驾驶控制")
        if runtime.get("ego") is not None:
            raise ExecutionNotApplied("authoring_world_not_empty", "已有主车，制作运行需要明确的空世界")
        actual = client.get_world()
        if actual.id != world.id or actual.get_settings().synchronous_mode is not False:
            raise ExecutionNotApplied("authoring_world_busy", "世界换源或已被其他同步控制器占用")
        streams = tuple(self._streams(world))
        owned = {actor.id for actor in streams}
        anchor = runtime.get("cameraAnchor")
        if anchor is not None:
            owned.add(anchor.id)
        inventory = _inventory(world)
        if any(row["blueprintId"].startswith(("vehicle.", "walker.", "sensor.")) and row["id"] not in owned
               for row in inventory):
            raise ExecutionNotApplied("authoring_foreign_actors", "世界存在不属于本准备事务的车辆、行人或传感器")
        native_map = world.get_map()
        raw = native_map.to_opendrive().encode("utf-8")
        if not 0 < len(raw) <= 2 * 1024 * 1024:
            raise ExecutionNotApplied("authoring_map_unavailable", "道路读回超过2MiB预算")
        frame, seconds = _clock(world.get_snapshot())
        identity = self._identity_value(self._local_identity())
        if identity["source"]["worldId"] != str(world.id) or client.get_world().id != world.id:
            raise ExecutionNotApplied("source_changed", "读取准备源期间世界变化")
        result = {"schemaVersion": "aw-hil.authoring-preparation-source/1", **identity,
                  "worldConnected": True, "clock": {"frame": frame, "simulationTime": seconds},
                  "map": {"name": native_map.name, "opendriveSha256": sha256(raw).hexdigest()},
                  "inventorySha256": plan_hash(inventory), "ownedStreamIds": sorted(actor.id for actor in streams),
                  "capabilities": {"authoringPreparation": True, "runLifecycle": True,
                                   "synchronousStep": True, "pause": True, "support": deepcopy(AUTHORING_SUPPORT),
                                   "segmentedAuthoringSupport2": deepcopy(SEGMENTED_AUTHORING_SUPPORT),
                                   "contentPacks": self._content_pack_capability() is True}}
        result["evidenceSha256"] = plan_hash(result)
        with self._cache_lock:
            self._cache = deepcopy(result)
            self._local_stage = "captured"
        return deepcopy(result)

    def _publish(self, identity, stage, *, world, ego=None, sensors=None, collision=None):
        """Called only by the service's durable handoff callback, no native RPC."""
        self._adopt(stage, world, ego, sensors or {}, collision)
        with self._cache_lock:
            self._cache = {**self._cache, **deepcopy(identity)}
            self._local_stage = stage
        # Never fabricate the old connected session; only verify its local IDs.
        if stage == "sensors-created" and self._identity_value(self._local_identity()) != identity:
            raise ExecutionError("authoring_local_identity_mismatch", "新传感器本地登记与交接证明不一致")

    def _native_guard(self, guard):
        guard()
        self.gate.check(self._ticket())

    def _handoff(self, guard, stage, identity, **handles):
        if self._active is not None:
            self._active["coordinationStarted"]=True
        with self.gate.execution(self._ticket()):
            return guard.handoff(stage, identity, lambda: self._publish(identity, stage, **handles))

    def prepare(self, binding, payload, guard):
        required = {"mode", "planHash", "snapshotHash", "algorithmSnapshot", "controlPolicy"}
        if (type(payload) is not dict or set(payload) != required or payload["mode"] != "authoring-plan"
                or payload["planHash"] != binding["authoringPlanHash"]
                or payload["snapshotHash"] != binding["sceneSnapshotHash"]
                or plan_hash(payload["algorithmSnapshot"]) != binding["algorithmSnapshotHash"]
                or payload["controlPolicy"] != "external-step"):
            raise ExecutionNotApplied("invalid_authoring_payload", "制作初始化只接受精确冻结摘要和算法")
        if self._active is not None:
            raise ExecutionNotApplied("authoring_preparation_started", "已有制作准备，不能重复生成")
        inputs = guard.read_authoring_inputs()
        if inputs["plan"].get("schemaVersion") == "aw-hil.authoring-plan/2":
            from .authoring_run_contract_v2 import validate_authoring_plan as validate_authoring_plan_v2
            plan = validate_authoring_plan_v2(inputs["plan"])
        else:
            plan = validate_authoring_plan_v1(inputs["plan"])
        _receipt_budget(plan)
        if plan["document"]["road"].get("segments"):
            if build_road_material_index(inputs["road"], plan["document"]["road"]) != plan["roadMaterialIndex"]:
                raise ExecutionNotApplied("authoring_material_index_mismatch", "道路原件独立派生索引与冻结制作计划不符")
        if (plan_hash(plan) != binding["authoringPlanHash"] or plan["sceneSnapshotHash"] != binding["sceneSnapshotHash"]
                or inputs["roadSha256"] != plan["road"]["fileSha256"]
                or sha256(inputs["road"]).hexdigest() != plan["road"]["fileSha256"]):
            raise ExecutionNotApplied("authoring_input_mismatch", "暂存制作输入与租约摘要不一致")
        # Imported here to avoid the legacy helper's provider import cycle.
        from .opendrive_loads import inspect_opendrive
        text, semantic_sha = inspect_opendrive(inputs["road"])
        if semantic_sha!=plan["road"]["semanticSha256"]:
            raise ExecutionNotApplied("authoring_input_semantic_mismatch","道路实际语义摘要与冻结计划不一致")
        runtime = self._runtime()
        world, client = runtime.get("world"), runtime.get("client")
        self._native_guard(guard)
        source = self.read_preparation_source()
        if (world is None or client is None or runtime.get("ego") is not None or runtime.get("controlsActive")
                or client.get_world().id != world.id or world.get_settings().synchronous_mode is not False
                or plan_hash(_inventory(world)) != source["inventorySha256"]):
            raise ExecutionNotApplied("authoring_source_changed", "准备前世界、对象清单或控制状态已变化")
        streams = tuple(self._streams(world))
        if sorted(actor.id for actor in streams) != source["ownedStreamIds"]:
            raise ExecutionNotApplied("authoring_streams_changed", "准备前订阅归属变化")
        active = self._active = {"plan": plan, "world": world, "client": client, "ego": None,
                                 "sensors": {}, "sensorRows": {}, "collision": None, "transaction": None,
                                 "simulation": None, "savedSettings": None, "unknown": False,
                                 "binding": deepcopy(binding), "inputsReleased": False,"generated":False,
                                 "retiredStreams":[],"removedSensors":[],"writeAttempted":False,"coordinationStarted":False}
        native_bindings=[actor["nativeBinding"] for actor in plan["document"]["actors"] if actor.get("nativeBinding")]
        if native_bindings:
            native_map=world.get_map()
            native_bytes=native_map.to_opendrive().encode()
            if (sha256(native_bytes).hexdigest()!=plan["road"]["fileSha256"]
                    or any(row["worldId"]!=str(world.id) or row["nativeMapName"]!=native_map.name
                           or row["opendriveSha256"]!=sha256(native_bytes).hexdigest() for row in native_bindings)):
                raise ExecutionNotApplied("authoring_native_binding_source_changed","借用原生灯要求冻结当前世界、官方地图及完全相同OpenDRIVE原件")
        try:
            with self.gate.execution(self._ticket()):
                for sensor in streams:
                    self._native_guard(guard)
                    active["unknown"] = True
                    active["writeAttempted"]=True
                    sensor.stop()
                    from .carla_runtime_provider import sensor_listener_state
                    if sensor_listener_state(sensor) is not False:
                        raise ExecutionError("authoring_stream_retirement_unknown", "原订阅停止未确认")
                    active["unknown"] = False
                    active["retiredStreams"].append(sensor.id)
            identity = guard.runtime_identity()
            self._handoff(guard, "streams-retired", identity, world=world,
                          sensors=runtime.get("sensors", {}), collision=runtime.get("collisionSensor"))
            with self.gate.execution(self._ticket()):
                self._native_guard(guard)
                if client.get_world().id != world.id or world.get_settings().synchronous_mode is not False:
                    raise ExecutionError("authoring_world_changed", "退役后原世界身份或同步状态变化")
                if native_bindings:
                    # Existing official map lights are persistent map Actors.
                    # Generating an OpenDRIVE world would invalidate every bound
                    # ID and remove their native traffic-light implementation.
                    observed=world
                    active["reusedNativeMap"]=True
                else:
                    active["unknown"] = True
                    active["writeAttempted"]=True
                    created = client.generate_opendrive_world(text)
                    observed = client.get_world()
                    if observed.id != created.id or observed.id == world.id:
                        raise ExecutionError("authoring_world_generation_unknown", "世界生成身份未确认，禁止重试")
                new_map = observed.get_map()
                raw = new_map.to_opendrive().encode("utf-8")
                if not 0<len(raw)<=2*1024*1024:
                    raise ExecutionError("authoring_road_readback_size","原生道路读回超过2MiB预算")
                _,actual_semantics=inspect_opendrive(raw)
                if sha256(raw).hexdigest() != plan["road"]["fileSha256"]:
                    if actual_semantics != semantic_sha:
                        raise ExecutionError("authoring_road_mismatch", "生成道路原件及语义摘要不符")
                if observed.get_settings().synchronous_mode is not False:
                    raise ExecutionError("authoring_world_busy", "新世界未确认异步空闲")
                retained_streams=set(active["retiredStreams"]) if native_bindings else set()
                if any(row["blueprintId"].startswith(("vehicle.", "walker.", "sensor.")) and row["id"] not in retained_streams
                       for row in _inventory(observed)):
                    raise ExecutionError("authoring_generated_world_not_empty", "生成世界已有不明动态对象")
                if native_bindings:
                    for old in streams:
                        self._native_guard(guard)
                        active["unknown"]=True
                        if old.destroy() is not True:
                            raise ExecutionError("authoring_stream_retirement_unknown","原生地图复用时原自有订阅删除未确认")
                        active["unknown"]=False
                        active["removedSensors"].append(old.id)
                active["world"], active["unknown"],active["generated"] = observed, False,not bool(native_bindings)
                active["roadReadback"] = {"opendriveSha256": sha256(raw).hexdigest(),
                                            "semanticSha256": actual_semantics,"inputSemanticSha256":semantic_sha,"mapName": new_map.name}
            world = observed
            identity = {"gatewayId": binding["gatewayId"], "source": {"worldId": str(world.id), "egoId": None, "cameraId": None}, "sensors": []}
            self._handoff(guard, "world-loaded", identity, world=world)
            ego_spec = next(actor for actor in plan["document"]["actors"] if actor["role"] == "ego")
            with self.gate.execution(self._ticket()):
                self._native_guard(guard)
                bp = world.get_blueprint_library().find(ego_spec["blueprintId"])
                if bp is None or bp.id != ego_spec["blueprintId"] or not bp.has_attribute("role_name"):
                    raise ExecutionError("authoring_ego_blueprint_missing", "精确主车蓝图或归属属性缺失")
                bp.set_attribute("role_name", role_name(plan, ego_spec["id"]))
                pose = ego_spec["pose"]
                transform = self.carla.Transform(self.carla.Location(x=pose["x"], y=-pose["y"], z=pose.get("z", 0.)),
                                                 self.carla.Rotation(yaw=-pose["yawDeg"]))
                self._native_guard(guard)
                active["unknown"] = True
                ego = world.try_spawn_actor(bp, transform)
                if ego is None:
                    active["unknown"] = False
                    raise ExecutionError("authoring_ego_spawn_rejected", "引擎明确拒绝主车生成")
                if (type(ego.id) is not int or ego.id <= 0 or ego.type_id != ego_spec["blueprintId"]
                        or ego.attributes.get("role_name") != role_name(plan, ego_spec["id"])):
                    raise ExecutionError("authoring_ego_spawn_unknown", "主车归属未确认，禁止重试")
                active["ego"], active["unknown"] = ego, False
            identity = {**identity, "source": {**identity["source"], "egoId": ego.id}}
            self._handoff(guard, "ego-created", identity, world=world, ego=ego)
            rows = {row["kind"]: {"kind": row["kind"], "sensorId": None, "parentId": None, "generation": None}
                    for row in self._local_identity()["sensors"]}
            with self.gate.execution(self._ticket()):
                for spec in self._sensor_specs(world, ego):
                    kind, bp, mount = spec["kind"], spec["blueprint"], spec["mount"]
                    self._native_guard(guard)
                    active["unknown"] = True
                    actor = world.spawn_actor(bp, mount, attach_to=ego)
                    if (actor is None or type(actor.id) is not int or actor.id <= 0 or actor.type_id != bp.id
                            or getattr(getattr(actor, "parent", None), "id", None) != ego.id):
                        raise ExecutionError("authoring_sensor_spawn_unknown", "传感器生成归属不明")
                    # Retain confirmed handles before any registration/listen can fail.
                    if kind == "collision":
                        active["collision"] = actor
                    else:
                        active["sensors"][kind] = actor
                    active["unknown"] = False
                    registration = self._register_sensor(kind, actor, ego, mount)
                    active["sensorRows"][kind] = registration
                    self._native_guard(guard)
                    active["unknown"] = True
                    actor.listen(registration["callback"])
                    from .carla_runtime_provider import sensor_listener_state
                    if sensor_listener_state(actor) is not True:
                        raise ExecutionError("authoring_sensor_listener_unknown", "传感器原生监听未确认")
                    active["unknown"] = False
                    if kind != "collision":
                        rows[kind] = {"kind": kind, "sensorId": actor.id, "parentId": ego.id,
                                      "generation": registration["generation"]}
            camera = active["sensors"].get("camera")
            identity = {**identity, "source": {**identity["source"], "cameraId": getattr(camera, "id", None)},
                        "sensors": sorted(rows.values(), key=lambda row: row["kind"])}
            effective = self._handoff(guard, "sensors-created", identity, world=world, ego=ego,
                                      sensors=active["sensors"], collision=active["collision"])
            active["binding"] = effective
            with self.gate.execution(self._ticket()):
                def check():
                    self._native_guard(guard)
                scene = ScenePlan("single-ai", binding["runId"], ("ego",), plan["road"]["fileSha256"],
                                  canonical_plan({"authoringPlan": plan, "snapshot": plan["document"], "trafficPlan": None}))
                simulation = SimulationRuntime(scene, world, check, carla=self.carla, apply_batch=client.apply_batch_sync)
                active["simulation"] = simulation
                before = world.get_settings()
                configured = self.carla.WorldSettings()
                for key in dir(before):
                    if not key.startswith("_") and not callable(getattr(before, key, None)):
                        setattr(configured, key, getattr(before, key))
                configured.synchronous_mode, configured.fixed_delta_seconds = True, .05
                active["savedSettings"] = before
                active["unknown"] = True
                simulation.clock.configure(configured)
                if world.get_settings().synchronous_mode is not True or abs(world.get_settings().fixed_delta_seconds-.05) > 1e-9:
                    raise ExecutionError("authoring_settings_unknown", "同步设置未回读确认")
                active["unknown"] = False
                tx = AuthoringTransaction(plan, world=world, carla=self.carla, guard=check,
                    scheduler=simulation.scheduler, clock=simulation.clock, native_version=client.get_server_version(),
                    baseline_factory=self._baseline_factory,run_id=binding["runId"])
                active["transaction"] = tx
                raw_receipt = tx.prepare(ego)
                simulation.authoring = tx
                receipt = self._preparation_receipt(active, raw_receipt, guard)
                return {"binding": effective, "simulation": simulation, "savedSettings": before,
                        "world": world, "ego": ego, "receipt": receipt}
        except BaseException as error:
            if isinstance(error, ExecutionNotApplied):
                raise ExecutionError(error.code, str(error), error.status) from error
            raise

    def _preparation_receipt(self, active, raw, guard):
        plan = active["plan"]
        assets = {(a["assetId"], a["version"]): a for a in plan["assets"]}
        actors, mu_rows = [], []
        for row in raw["actors"]:
            aid = row["actorId"]
            asset = assets[(row["assetId"], row["assetVersion"])]
            spawn = raw["placementReadback"][aid]["observedCarlaPose"]
            actor = {"instanceId": aid, "assetId": row["assetId"], "assetVersion": row["assetVersion"],
                     "blueprintId": row["blueprintId"], "nativeActorId": row["nativeActorId"],
                     "poseENU": {"x": spawn["x"], "y": -spawn["y"], "z": spawn["z"], "yawDeg": -spawn["yaw"]},
                     "speedMps": row["speedMps"], "assetSourceSha256": row["sourceSha256"],
                     "frameDeclarationSha256": plan_hash(asset["frameDeclaration"]),
                     "currentPoseENU": {"x":row["x"],"y":-row["y"],"z":row["z"],"yawDeg":-row["yawDeg"]}}
            if aid in raw["dynamicsReceipts"]:
                actor["dynamicsReceipt"] = raw["dynamicsReceipts"][aid]
                wheels = raw["roadMuEquivalence"][aid]["wheels"]
                physics = active["transaction"].actors[aid].get_physics_control()
                observed=[native_value(w,"friction_force_multiplier") for w in physics.wheels]
                expected=[w["targetMultiplier"] for w in wheels]
                if len(observed)!=len(expected) or any(type(v) not in (int,float) or not math.isfinite(v) or not math.isclose(v,t,rel_tol=1e-6,abs_tol=1e-9) for v,t in zip(observed,expected)):
                    raise ExecutionError("authoring_mu_readback_mismatch","均匀μ派生的实际逐轮倍率回读不匹配")
                mu_rows.append({"instanceId": aid, "nativeActorId": row["nativeActorId"],
                    "baselineFriction": [w["baselineMultiplier"] for w in wheels],
                    "targetFriction": [w["targetMultiplier"] for w in wheels],
                    "readbackFriction": observed})
            if aid in raw.get("borrowedSignals",{}):
                actor["nativeSignalCustody"]=deepcopy(raw["borrowedSignals"][aid])
            actors.append(actor)
        requested = plan["document"]["environment"]["nativeWeather"]["parameters"]
        return {"schemaVersion": "aw-hil.authoring-preparation/1", "planSha256": plan_hash(plan),
                "sourceSnapshotHash": plan["sceneSnapshotHash"], "documentSha256": plan["documentSha256"],
                "admittedIdentity": {k: guard.origin_binding[k] for k in ("gatewayId", "source", "sensors")},
                "runtimeIdentity": guard.runtime_identity(),
                "world": {"worldId": str(active["world"].id), "opendriveSha256": active["roadReadback"]["opendriveSha256"],
                          "nativeReadback": active["roadReadback"]},
                "actors": actors, "environment": {"requestedHash": plan_hash(requested),
                    "readbackHash": plan_hash(raw["weather"]), "parameters": raw["weather"]},
                "roadMu": {"method": "equivalent-tire-friction", "requestedMu": plan["road"]["roadMu"], "actors": mu_rows},
                "frame": raw["frame"], "simulationTime": raw["simulationTime"],
                "checks": [{"field": field, "passed": True, "expected": expected, "actual": actual}
                    for field, expected, actual in (("world", active["roadReadback"]["inputSemanticSha256"], active["roadReadback"]["semanticSha256"]),
                        ("actors", len(plan["document"]["actors"]), len(actors)),
                        ("environment", requested, raw["weather"]),
                        ("roadMu",[row["targetFriction"] for row in mu_rows],[row["readbackFriction"] for row in mu_rows]))],
                "cleanupPolicy": "owned-actors-and-restore-native/v1", "transaction": raw,
                "productionAccepted": False, **({"roadGripFrame": deepcopy(raw["roadGripFrame"])} if "roadGripFrame" in raw else {})}

    def _cleanup_clock(self,active,check):
        from .carla_runtime_provider import _settings_equal
        world,simulation=active["world"],active["simulation"]
        clock=simulation.clock if simulation is not None else WorldClock(world,check)
        if simulation is not None:
            simulation.guard=check
        if clock.uncertain:
            raise ExecutionError("authoring_cleanup_unknown","未确认时钟禁止再次推进")
        current=world.get_settings()
        if active["savedSettings"] is None:
            active["savedSettings"]=current
        if current.synchronous_mode is not True:
            configured=self.carla.WorldSettings()
            for key in dir(current):
                if not key.startswith("_") and not callable(getattr(current,key,None)):
                    setattr(configured,key,getattr(current,key))
            configured.synchronous_mode,configured.fixed_delta_seconds=True,.05
            active["unknown"]=True
            clock.configure(configured)
            if not _settings_equal(configured,world.get_settings()):
                raise ExecutionError("authoring_cleanup_settings_unknown","部分准备的清理时钟未确认")
            active["unknown"]=False
        elif not math.isclose(current.fixed_delta_seconds,.05,rel_tol=0,abs_tol=1e-9):
            raise ExecutionError("authoring_cleanup_clock_changed","清理前同步步长已变化")
        return clock

    def _partial_ego_cleanup(self,active,check,clock):
        """Only the positively attributed ego not yet transferred to a tx."""
        world,ego=active["world"],active["ego"]
        removed=[]
        if ego is not None:
            spec=next(row for row in active["plan"]["document"]["actors"] if row["role"]=="ego")
            native=world.get_actor(ego.id)
            if native is None or native.type_id!=spec["blueprintId"] or native.attributes.get("role_name")!=role_name(active["plan"],spec["id"]):
                raise ExecutionError("authoring_partial_ego_identity","部分准备主车归属未确认")
            scheduler=ActorScheduler(check,self.carla,active["client"].apply_batch_sync)
            active["unknown"]=True
            scheduler.dispatch([(ego,self.carla.VehicleControl(throttle=0.,brake=1.,steer=0.))])
            active["unknown"]=False
            for _ in range(32):
                active["unknown"]=True
                snapshot=clock.advance(*_clock(world.get_snapshot()))
                active["unknown"]=False
                state=snapshot.find(ego.id)
                if state is None:
                    raise ExecutionError("authoring_partial_ego_missing","部分准备主车未出现在确认帧")
                velocity=state.get_velocity()
                control=ego.get_control()
                values=[getattr(velocity,key,None) for key in "xyz"]
                if all(type(v) in (int,float) and math.isfinite(v) for v in values) and math.sqrt(sum(v*v for v in values))<.1:
                    if any(abs(getattr(control,k)-v)>1e-6 for k,v in (("throttle",0.),("brake",1.),("steer",0.))):
                        raise ExecutionError("authoring_partial_brake_unknown","部分准备制动回读不匹配")
                    break
            else:
                raise ExecutionError("authoring_partial_brake_unknown","部分准备主车未停止")
            check()
            active["unknown"]=True
            if ego.destroy() is not True:
                raise ExecutionError("authoring_partial_ego_destroy_unknown","部分准备主车删除未确认")
            active["unknown"]=False
            removed.append(ego.id)
        frame,seconds=_clock(world.get_snapshot())
        return {"restored":True,"destroyedActorIds":removed,"cleanupChecks":[],"errors":[],
                "brakeConfirmed":True,"weatherRestored":True,"dynamicsRestored":{},
                "unknownNativeWrite":False,"frame":frame,"simulationTime":seconds,
                "preparationIncomplete":True,"weatherOrDynamicsNotApplied":True}

    def _confirm_absence(self,active,check,clock,ids):
        world,checks=active["world"],[]
        clean=0
        for _ in range(8):
            check()
            active["unknown"]=True
            snapshot=clock.advance(*_clock(world.get_snapshot()))
            active["unknown"]=False
            present=[i for i in ids if snapshot.find(i) is not None]
            alive=[i for i in ids if world.get_actor(i) is not None and world.get_actor(i).is_alive is not False]
            listed=[actor.id for actor in world.get_actors() if actor.id in ids and actor.is_alive is not False]
            checks.append({"frame":snapshot.frame,"inSnapshot":present,"liveActors":alive,"inWorldRegistry":listed})
            clean=clean+1 if not present and not alive and not listed else 0
            if clean==2:
                return checks
        raise ExecutionError("authoring_cleanup_actor_remaining","未取得连续两帧无Actor及传感器残留证据")

    def stop(self, guard):
        active=self._active
        if active is not None and active.get("cleanupResult") is not None:
            return deepcopy(active["cleanupResult"])
        if active is None or active["unknown"] or active.get("stopAttempted"):
            raise ExecutionError("authoring_cleanup_unknown","原生写或先前清理结果不明，保留世界所有权，禁止盲目清理")
        world,simulation,tx=active["world"],active["simulation"],active["transaction"]
        if not active["generated"] and not active.get("reusedNativeMap") and active["retiredStreams"]:
            raise ExecutionError("authoring_old_stream_recovery_required","旧世界订阅已退役但未交接新世界，需要明确恢复原监听，不能冒称原状已恢复")
        with self.gate.execution(self._ticket()):
            def check():self._native_guard(guard)
            if tx is not None:
                tx.guard=check
                if tx.custody()["unknownNativeWrite"]:
                    raise ExecutionError("authoring_cleanup_unknown","生成或物理写结果不明，禁止重新发送")
            clock=self._cleanup_clock(active,check)
            active["stopAttempted"]=True
            removed_sensors=active["removedSensors"]
            for actor in [*active["sensors"].values(),active["collision"]]:
                if actor is None:continue
                native=world.get_actor(actor.id)
                if (native is None or native.id!=actor.id or native.type_id!=actor.type_id
                        or getattr(getattr(native,"parent",None),"id",None)!=active["ego"].id):
                    raise ExecutionError("authoring_cleanup_sensor_identity","传感器清理前归属变化")
                from .carla_runtime_provider import sensor_listener_state
                listening=sensor_listener_state(actor)
                if listening is None:
                    raise ExecutionError("authoring_cleanup_listener_unknown","传感器监听状态未知")
                if listening:
                    check();active["unknown"]=True
                    actor.stop()
                    if sensor_listener_state(actor) is not False:
                        raise ExecutionError("authoring_cleanup_listener_unknown","监听停止未确认")
                    active["unknown"]=False
                check();active["unknown"]=True
                if actor.destroy() is not True:
                    raise ExecutionError("authoring_cleanup_sensor_unknown","传感器删除未确认")
                active["unknown"]=False
                removed_sensors.append(actor.id)
            custody=tx.custody()["actorIds"] if tx is not None else {}
            if tx is not None:
                raw=tx.close()
                if raw["restored"] is not True or raw["unknownNativeWrite"]:
                    raise ExecutionError("authoring_cleanup_unknown","Actor、天气或动力学清理未确认")
            else:
                raw={"restored":True,"destroyedActorIds":[],"dynamicsRestored":{},"weatherRestored":True,
                     "cleanupChecks":[],"unknownNativeWrite":False}
            ego=active["ego"]
            if ego is not None and ego.id not in custody.values():
                partial=self._partial_ego_cleanup(active,check,clock)
                raw["destroyedActorIds"].extend(partial["destroyedActorIds"])
                raw["preparationIncomplete"]=True
                spec=next(row for row in active["plan"]["document"]["actors"] if row["role"]=="ego")
                custody[spec["id"]]=ego.id
            checks=self._confirm_absence(active,check,clock,raw["destroyedActorIds"]+removed_sensors)
            raw["allCustodyCleanupChecks"]=checks
            raw["partialPreparation"] = tx is None or not tx.custody()["ready"]
            raw["custody"] = {"actorIds": deepcopy(custody), "ownedActorIds": sorted(custody.values()),
                              "sensorIds": sorted(removed_sensors), "unknownNativeWrite": False,
                              "transactionPrepared": bool(tx is not None and tx.custody()["ready"])}
            raw["frame"],raw["simulationTime"]=_clock(world.get_snapshot())
            from .carla_runtime_provider import _settings_equal
            check();active["unknown"]=True
            clock.configure(active["savedSettings"])
            if not _settings_equal(active["savedSettings"],world.get_settings()):
                raise ExecutionError("authoring_settings_restore_unknown","世界设置恢复未确认")
            active["unknown"]=False
            clean_frames=[row["frame"] for row in checks[-2:]]
            identity={"gatewayId":active["binding"]["gatewayId"],"source":{"worldId":str(world.id),"egoId":None,"cameraId":None},"sensors":[]}
        with self.gate.execution(self._ticket()):
            guard.cleanup_handoff(identity,lambda:self._publish(identity,"actors-cleaned",world=world))
        actors=[{"instanceId":aid,"nativeActorId":native_id,"destroyed":native_id in raw["destroyedActorIds"],"absentFrames":clean_frames}
                for aid,native_id in custody.items()]
        for row in actors:
            if row["instanceId"] in raw.get("borrowedSignals",{}):
                row["absentFrames"]=[]
                row["nativeSignalRestored"]=deepcopy(raw["borrowedSignals"][row["instanceId"]])
        receipt={"schemaVersion":"aw-hil.authoring-cleanup/1","planSha256":plan_hash(active["plan"]),"actors":actors,
                 "environmentRestored":raw["weatherRestored"],
                 "dynamicsRestored":all(row.get("fullPhysicsReadbackMatched") is True for row in raw["dynamicsRestored"].values()),
                 "inputsReleased":False,"cleanupConfirmed":True,"productionAccepted":False,"transaction":raw,
                 "sensorIdsRemoved":removed_sensors,"settingsRestored":True,"inputReleasePolicy":"same-lease-release"}
        active["cleanup"]=receipt
        active["cleanupResult"]={"state":"STOPPED","frame":raw["frame"],"simulationTime":raw["simulationTime"],
                                 "controlPolicy":"external-step","authoringCleanup":receipt}
        return deepcopy(active["cleanupResult"])

    def retire(self):
        """Clear local custody only after a confirmed cleanup; never on unknown."""
        if self._active is not None and self._active.get("cleanup", {}).get("cleanupConfirmed") is True:
            self._active = None
