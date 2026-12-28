"""Native AI exam executor sharing the gateway's sole world mutation gate.

Every object runs through a leased algorithm port. This runtime alone owns
native actor creation, the WorldClock and control dispatch. Immutable storage
is a separate port; neither algorithms nor the web UI can tick this world.
"""
from __future__ import annotations

from copy import deepcopy
import math
import threading
import time
import hashlib
import random
import platform
import re
import uuid

from cluster_runtime.exam_contracts import canonical_hash, contract_for, validate_output
from cluster_runtime.input_catalog import CATALOG, select_frame_inputs, validate_selected_inputs
from cluster_runtime.safety_observation import SafetyVerdictTrace
from .exam_frames import COLLISION_SENSOR_ID, NativeFrameCapture, SENSOR_IDS, FrameUnavailable
from .simulation_runtime import WorldClock
from .authoring_transaction import AuthoringTransaction, role_name
from .authoring_run_contract_v1 import validate_authoring_plan as validate_authoring_plan_v1
from .authoring_run_contract_v2 import validate_authoring_plan as validate_authoring_plan_v2
from .actor_scheduler import ActorScheduler
from .official_scene_contract import PLAN_SCHEMA as OFFICIAL_PLAN_SCHEMA, FOUR_PLAN_SCHEMA, validate_official_scene_plan
from .official_native_source import capture_native_source, verify_official_source
from .cloud_exam_runtime import CloudExamRouter
from .native_source_ready import ready_native_snapshot
from .exam_sensor_preflight import validate_evaluation_sensor_binding, validate_sensor_configuration
from .exam_signal_observation import observe_bound_signals
from .exam_switching_runtime import ExamSwitchingRuntime
from .exam_clients import frozen_exam_hash


MODES = {"single", "full-stack", "end-to-end", "cloud-four"}


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _require_formal_safety(plan):
    """Formal CARLA starts require the new immutable safety/determinism gates."""
    if plan.get("contractVersion") != "aw-hil.exam-run/2":
        raise ValueError("formal Run blocked: legacy task has no frozen safety roster/seed; freeze a new task version")
    safety = plan.get("safetyObservation")
    if not isinstance(safety, dict) or safety.get("contractVersion") != "aw-hil.safety-plan/2":
        raise ValueError("formal Run blocked: versioned safety observation plan required")
    if safety.get("status") not in {None, "ready"}:
        raise ValueError("formal Run blocked: frozen safety observation roster/geometry policy is incomplete")
    from cluster_runtime.safety_observation import validate_safety_plan
    validate_safety_plan(safety)
    scene_actors=plan["scenario"]["actors"]
    if {row["participantId"] for row in safety["roster"]} != {row["id"] for row in scene_actors}:
        raise ValueError("formal Run blocked: safety roster differs from frozen scene actors")
    colliders=[row["id"] for row in scene_actors if row["kind"] in {"vehicle","pedestrian","cyclist","obstacle"}]
    tested=plan.get("testedVehicleIds", [row["id"] for row in scene_actors if row["role"] == "ego"])
    required_pairs={(ego,other) for ego in tested for other in colliders if other != ego}
    if {(p["egoActorId"],p["participantActorId"]) for p in safety["geometry"]["expectedPairs"]} != required_pairs:
        raise ValueError("formal Run blocked: safety pair roster omits a frozen participant")
    if {row["participantId"] for row in safety["expectedSources"] if row["kind"] == "collision"} != set(colliders):
        raise ValueError("formal Run blocked: missing collision source in frozen roster")
    expected_sources = safety.get("expectedSources")
    if not isinstance(expected_sources, list) or not expected_sources:
        raise ValueError("formal Run blocked: frozen safety expected source registry is empty")
    source_ids = set()
    for source in expected_sources:
        if not isinstance(source, dict) or not isinstance(source.get("sourceId"), str) or not source["sourceId"] or source["sourceId"] in source_ids:
            raise ValueError("formal Run blocked: safety expected source registry is invalid")
        source_ids.add(source["sourceId"])
        if source.get("kind") not in {"collision", "traffic-light", "script-trigger"}:
            raise ValueError("formal Run blocked: unsupported safety source class")
    geometry = safety.get("geometry")
    if (not isinstance(geometry, dict) or geometry.get("source") != "actor.bounding_box+snapshot.find"
            or geometry.get("metric") != "oriented-bounding-box-overlap"
            or not isinstance(geometry.get("expectedPairs"), list)):
        raise ValueError("formal Run blocked: frozen native geometry policy is incomplete")
    pair_ids = set()
    for pair in geometry["expectedPairs"]:
        if (not isinstance(pair, dict) or not {"sourceId", "egoActorId", "participantActorId"} <= pair.keys()
                or any(not isinstance(pair[key], str) or not pair[key] for key in ("sourceId", "egoActorId", "participantActorId"))
                or pair["egoActorId"] == pair["participantActorId"] or pair["sourceId"] in pair_ids):
            raise ValueError("formal Run blocked: frozen geometry pair roster is invalid")
        pair_ids.add(pair["sourceId"])
    determinism = plan.get("determinism")
    if not isinstance(determinism, dict) or determinism.get("contractVersion") not in {"aw-hil.determinism/1", "aw-hil.determinism/2"}:
        raise ValueError("formal Run blocked: versioned deterministic execution plan required")
    tm = determinism.get("trafficManager", {})
    if (type(determinism.get("seed")) is not int or not 0 <= determinism["seed"] <= 0xffffffff
            or not isinstance(tm, dict) or tm.get("status") not in {"not-applicable", "applied"}):
        raise ValueError("formal Run blocked: fixed random seed and traffic manager status are incomplete")
    for key, method in (("python","random.seed"),("numpy","numpy.random.seed")):
        if determinism.get(key) != {"method":method,"seed":determinism["seed"]}:
            raise ValueError("formal Run blocked: deterministic seed declarations differ")
    if "observationFault" in plan:
        fault=plan["observationFault"]
        fields={"kind","participantId"}
        if type(fault) is dict and safety.get("eventDelivery"):
            if fault.get("kind") == "late": fields.add("delayFrames")
            if fault.get("kind") == "duplicate": fields.add("conflicting")
        if (type(fault) is not dict or not fields <= fault.keys() or set(fault)-fields-{"participantIds","occurrence"}
                or type(fault["kind"]) is not str or fault["kind"] not in {"late","drop","duplicate"}
                or type(fault["participantId"]) is not str or fault["participantId"] not in colliders):
            raise ValueError("formal Run blocked: invalid frozen observation fault")
        if {"participantIds","occurrence"} & fault.keys() and not safety.get("eventDelivery"):
            raise ValueError("formal Run blocked: observation fault scope requires a frozen event delivery policy")
        if "participantIds" in fault:
            participants=fault["participantIds"]
            if (type(participants) is not list or not participants
                    or any(type(item) is not str or item not in colliders for item in participants)
                    or len(set(participants)) != len(participants) or participants[0] != fault["participantId"]):
                raise ValueError("formal Run blocked: invalid frozen observation fault participant list")
        if "occurrence" in fault and (type(fault["occurrence"]) is not str or fault["occurrence"] not in {"first","all"}):
            raise ValueError("formal Run blocked: invalid frozen observation fault occurrence")
        if "delayFrames" in fault and (type(fault["delayFrames"]) is not int or not 1 <= fault["delayFrames"] <= 60):
            raise ValueError("formal Run blocked: invalid event delivery delay")
        if "conflicting" in fault and type(fault["conflicting"]) is not bool:
            raise ValueError("formal Run blocked: duplicate conflict flag must be explicit boolean")


def validate_exam_plan(plan):
    required = {"contractVersion", "runId", "taskId", "scenario", "objects", "mode", "frameCount", "sensorConfig", "evaluation", "evaluationSensors"}
    if isinstance(plan, dict) and plan.get("mode") == "cloud-four":
        required |= {"testedVehicleIds", "cloudBinding"}
    if not isinstance(plan, dict) or not required<=plan.keys() or set(plan)-required-{"testedAlgorithmIds", "evaluationSensors", "safetyObservation", "determinism", "observationFault"} or plan["contractVersion"] not in {"aw-hil.exam-run/1", "aw-hil.exam-run/2"}:
        raise ValueError("complete frozen exam-run/1 plan required")
    if plan["mode"] not in MODES or type(plan["frameCount"]) is not int or not 1 <= plan["frameCount"] <= 12000:
        raise ValueError("unsupported exam mode or frame budget")
    scenario = plan["scenario"]
    if not isinstance(scenario, dict) or not {"versionId", "map", "actors", "route"} <= scenario.keys():
        raise ValueError("published scenario version, map, actors and route required")
    authored = scenario.get("authoringPlan")
    if not isinstance(authored,dict):
        raise ValueError("immutable published authoringPlan required; arbitrary blueprint plans are not admitted")
    official = authored.get("schemaVersion") in {OFFICIAL_PLAN_SCHEMA, FOUR_PLAN_SCHEMA}
    authored = (validate_official_scene_plan(authored) if official else
                validate_authoring_plan_v2(authored) if authored.get("schemaVersion")=="aw-hil.authoring-plan/2"
                else validate_authoring_plan_v1(authored))
    road_sha = authored["nativeSource"]["opendriveSha256"] if official else authored["road"]["fileSha256"]
    if (scenario["versionId"]!=authored["scenarioVersionId"] or scenario.get("mapSha256")!=road_sha
            or scenario.get("script")!=authored["document"].get("script")):
        raise ValueError("exam scenario version, road or script differs from immutable authoring plan")
    if (plan["mode"] == "cloud-four") != (authored.get("schemaVersion") == FOUR_PLAN_SCHEMA):
        raise ValueError("cloud-four requires its independent four-VUT official plan; single-vehicle plans cannot substitute")
    controlled_ids = plan.get("testedVehicleIds", [actor["id"] for actor in scenario["actors"] if actor.get("role") == "ego"])
    if plan["mode"] == "cloud-four" and controlled_ids != authored["testedVehicleIds"]:
        raise ValueError("tested four-VUT identities differ from immutable official plan")
    actors = scenario["actors"]
    if not isinstance(actors, list) or not 1 <= len(actors) <= 128 or len({row["id"] for row in actors}) != len(actors):
        raise ValueError("explicit unique native actors required")
    originals={row["id"]:row for row in authored["document"]["actors"]}
    if {row["id"] for row in actors}!=set(originals):
        raise ValueError("exam actor set differs from immutable authored scene")
    for row in actors:
        original=originals[row["id"]]
        pose=original["pose"]
        expected={"x":pose["x"],"y":pose["y"],"z":pose["z"],"yawRad":math.radians(pose["yawDeg"])}
        if (row.get("role")!=original["role"] or row.get("kind")!=original["kind"]
                or row.get("blueprint")!=original["blueprintId"] or row.get("poseENU")!=expected
                or "spawnIndex" in row):
            raise ValueError("exam actor identity or pose differs from immutable authored scene")
    egos = [row for row in actors if row["id"] in controlled_ids]
    if len(egos) != (4 if plan["mode"] == "cloud-four" else 1):
        raise ValueError("mode and ego count differ")
    object_types = [row["type"] for row in plan["objects"]]
    tested_algorithms=plan.get("testedAlgorithmIds",[row["id"] for row in plan["objects"]])
    if (type(tested_algorithms) is not list or not tested_algorithms or len(set(tested_algorithms))!=len(tested_algorithms)
            or not set(tested_algorithms)<={row["id"] for row in plan["objects"]}):raise ValueError("unique frozen tested algorithm identities required")
    if plan["mode"] == "full-stack" and object_types != ["perception", "localization", "planning", "control"]:
        raise ValueError("full stack requires perception/localization/planning/control in that order")
    if plan["mode"] == "end-to-end" and object_types not in (["end_to_end"], ["end_to_end", "control"]):
        raise ValueError("end-to-end trajectory requires an explicit controller")
    if plan["mode"] == "single" and len(tested_algorithms) != 1:
        raise ValueError("single segment requires one tested object")
    if not object_types:
        raise ValueError("no tested object bound")
    if plan["mode"] == "cloud-four":
        if object_types != ["cloud_control", "control"]:
            raise ValueError("four-VUT mode requires one cloud constraint object and one shared vehicle controller version")
        CloudExamRouter.validate_binding(plan)
    if plan["frameCount"]*.05>authored["document"]["durationS"]:
        raise ValueError("exam frame budget exceeds immutable scenario duration")
    if (plan["mode"]=="end-to-end" and len(object_types)==1
            and plan["objects"][0].get("outputMode")!="control"):
        raise ValueError("end-to-end trajectory output requires a frozen controller object")
    for row in plan["objects"]:
        if not {"id", "type", "version", "selectedInputs", "deadlineMs", "configurationHash"} <= row.keys():
            raise ValueError("exact checked object version and configuration digest required")
        if "hardwareBinding" in row:
            binding=row["hardwareBinding"]
            import re
            if (row["type"]!="control" or row.get("outputMode")!="control" or type(binding)is not dict
                    or set(binding)!={"deviceId","deviceConfigurationHash","mappingVersion","mappingSha256"}):
                raise ValueError("hardware binding is admitted only on a checked direct HIL controller")
            from cluster_runtime.exam_contracts import identifier
            identifier(binding["deviceId"]);identifier(binding["mappingVersion"])
            if any(type(binding[k])is not str or not re.fullmatch('[a-f0-9]{64}',binding[k])for k in ('deviceConfigurationHash','mappingSha256')):
                raise ValueError("hardware binding requires exact device and signal map digests")
        validate_selected_inputs(row["type"], row["selectedInputs"])
        if any(selection["frequencyHz"]!=20. for selection in row["selectedInputs"]):
            raise ValueError("this exact-frame runtime currently admits only frozen 20 Hz input selections")
        if not _finite(row["deadlineMs"]) or not 0 < row["deadlineMs"] <= 30000:
            raise ValueError("bounded per-object deadline required")
    selected_ids = {item["inputId"] for obj in plan["objects"] for item in obj["selectedInputs"]}
    native_available = {key: 20. for key in {"ego_state", "map_lanes", "route_waypoints", "target_speed", "steering_angle", "constraints", "traffic_light_observation"} | SENSOR_IDS.keys() if key in selected_ids}
    if plan["mode"] == "cloud-four": native_available["cloud_bsm"] = 20.
    for kind,key in (("perception","perception_objects"),("localization","localization_pose"),("planning","planning_trajectory")):
        if kind in object_types: native_available[key] = 20.
    for obj in plan["objects"]:
        validate_selected_inputs(obj["type"], obj["selectedInputs"], native_available)
    for key in selected_ids & SENSOR_IDS.keys():
        cfg = plan["sensorConfig"].get(key)
        if not isinstance(cfg,dict) or set(cfg)-{"attributes","mount"}: raise ValueError("frozen native sensor configuration required")
        tick = float(cfg.get("attributes",{}).get("sensor_tick", .05))
        if not math.isclose(tick,.05): raise ValueError("exact native-frame provider currently requires 20 Hz sensor_tick")
    validate_evaluation_sensor_binding(plan["evaluationSensors"])
    return deepcopy(plan)


class ExamRuntime:
    def __init__(self, world, carla, gate, algorithms, archive, *, owned_actor_ids=(), read_world=None,
                 traffic_controller_factory=None, native_version=None, cloud_client=None, apply_batch=None):
        self.world, self.carla, self.gate = world, carla, gate
        self.algorithms, self.archive = algorithms, archive
        self.owned_actor_ids = frozenset(owned_actor_ids)
        self.read_world = read_world or (lambda: world)
        self.traffic_controller_factory=traffic_controller_factory
        self.native_version=native_version
        self.cloud_client=cloud_client
        self.apply_batch=apply_batch
        self.world_id = world.id
        self._status = {"status": "idle", "productionAccepted": False}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._map_georeference_cache = {}
        self._active_routes={}
        self._shadow_routes={}
        self._active_plan=None
        self._execution_id = None
        self._switching=ExamSwitchingRuntime(algorithms,archive_event=lambda event:archive.event(event["runId"],event)) if algorithms and archive else None

    def prepare_shadow(self,run_id,payload):
        with self._lock:
            if self._status.get("runId")!=run_id or self._status.get("status")!="running":raise ValueError("只可为正在运行的考试准备影子对象")
            vehicle=payload["vehicleId"]
            routes=[(key,value) for key,value in self._active_routes.items() if key[0]==vehicle and value["object"]["type"] in {"control","end_to_end"} and value["object"].get("outputMode")=="control"]
            if len(routes)!=1:raise ValueError("该车辆须有唯一直接控制输出")
            if vehicle in self._shadow_routes:raise ValueError("该车辆已有影子切换")
            key,route=routes[0]
            original_lease=route["leaseId"]
        candidate=self.algorithms.configuration(payload["algorithmId"])
        if candidate["configurationHash"]!=payload["configurationHash"]:raise ValueError("影子对象版本已变化")
        ledger=self._switching.prepare(original_lease,algorithm_id=candidate["id"],configuration_hash=candidate["configurationHash"],vehicle_id=vehicle,
            stable_frames=payload["stableFrames"],max_control_delta=payload["maxControlDelta"])
        with self._lock:
            valid=(self._status.get("runId")==run_id and self._status.get("status")=="running"
                   and self._active_routes.get(key,{}).get("leaseId")==original_lease and vehicle not in self._shadow_routes)
            if valid:self._shadow_routes[vehicle]={"id":ledger["shadowId"],"routeKey":key,"armed":False}
        if not valid:
            self._switching.cancel(ledger["shadowId"])
            raise ValueError("准备期间运行或控制对象已变化")
        return ledger

    def activate_shadow(self,run_id,payload):
        with self._lock:
            if self._status.get("runId")!=run_id:raise ValueError("Run不符")
            shadow=next((s for s in self._shadow_routes.values() if s["id"]==payload["shadowId"]),None)
            if shadow is None:raise ValueError("影子对象不存在")
            shadow["armed"]=True
            return {"shadowId":shadow["id"],"status":"armed","productionAccepted":False}

    def cancel_shadow(self,run_id,payload):
        with self._lock:
            if self._status.get("runId")!=run_id:raise ValueError("Run不符")
            item=next(((v,s) for v,s in self._shadow_routes.items() if s["id"]==payload["shadowId"]),None)
            if item is None:raise ValueError("影子对象不存在")
            del self._shadow_routes[item[0]]
        return self._switching.cancel(item[1]["id"])

    def _check(self, ticket):
        self.gate.check(ticket)
        if self.read_world().id != self.world_id: raise FrameUnavailable("native world source changed")

    def status(self):
        with self._lock:
            retained = deepcopy(self._status)
            dead = self._thread is not None and not self._thread.is_alive() and retained.get("status") in {"preparing", "running"}
            plan = self._active_plan
        if dead and plan is not None:
            try:
                recovered = self._execution_status(self.archive.execution_status(plan["runId"]), plan)
            except Exception as exc:
                recovered = {**retained, "status": "recovery-required", "requiresReconciliation": True,
                             "reason": "executor stopped without a confirmed terminal receipt: " + type(exc).__name__,
                             "worldLeaseRetained": True, "productionAccepted": False}
            with self._lock:
                self._status.update(recovered)
                return deepcopy(self._status)
        return retained

    def native_source(self):
        if not isinstance(self.native_version, str):
            raise ValueError("authenticated native server version required")
        def check_source():
            if self.read_world().id != self.world_id:
                raise ValueError("native world source changed")
        return capture_native_source(self.world, self.native_version, guard=check_source)

    def start(self, frozen):
        plan = validate_exam_plan(frozen)
        _require_formal_safety(plan)
        if self.algorithms is None or self.archive is None:
            raise RuntimeError("独立算法与归档服务未配置，不能启动正式考试")
        if not isinstance(self.native_version,str):
            raise ValueError("native server version must be read by the authenticated runtime factory")
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("this CARLA world already has an active exam; use a distinct world slot")
            # A persisted Run is never restarted. This read does not acquire a
            # world ticket, create an actor or recreate an interrupted thread.
            try:
                previous = self.archive.execution_status(plan["runId"])
            except FileNotFoundError:
                previous = None
            if previous is not None:
                self._status = self._execution_status(previous, plan)
                return self.status()
            ready_native_snapshot(self.world)
            if self.world.get_settings().synchronous_mode:
                raise RuntimeError("foreign synchronous world owner exists")
            native_map = self.world.get_map()
            if native_map.name != plan["scenario"]["map"]:
                raise ValueError("native map differs from immutable scenario; explicit preparation required")
            if hashlib.sha256(native_map.to_opendrive().encode("utf8")).hexdigest() != plan["scenario"].get("mapSha256"):
                raise ValueError("frozen road bytes differ from current native map")
            if plan["scenario"]["authoringPlan"]["schemaVersion"] in {OFFICIAL_PLAN_SCHEMA, FOUR_PLAN_SCHEMA}:
                verify_official_source(plan["scenario"]["authoringPlan"], self.world, self.native_version)
            # A gateway-owned realtime ego/camera is still outside this exam's
            # immutable creation transaction. Never exempt it and spawn a
            # second tested ego or silently adopt its sensors/clock.
            existing = [actor.id for actor in self.world.get_actors()
                        if actor.type_id.startswith(("vehicle.", "walker.", "sensor."))]
            if existing:
                raise RuntimeError("existing vehicle/walker/sensor actors block the exam; release the prior session explicitly; refusing to borrow or destroy them")
            sensor_preflight = validate_sensor_configuration(plan, self.world)
            ticket = self.gate.claim(plan["runId"])
            requested_execution = str(uuid.uuid4())
            request = {"contractVersion": "aw-hil.exam-execution-claim/1", "executionId": requested_execution,
                       "worldId": str(self.world_id), "frozenSha256": frozen_exam_hash(plan), "frozen": plan}
            try:
                receipt = self.archive.claim_execution(plan["runId"], request)
                if (type(receipt) is not dict
                        or set(receipt) != {"contractVersion", "runId", "requestedExecutionId", "accepted", "reason",
                                            "execution", "blockingExecution", "productionAccepted"}
                        or receipt.get("contractVersion") != "aw-hil.exam-execution-claim-receipt/1"
                        or receipt.get("runId") != plan["runId"]
                        or receipt.get("requestedExecutionId") != requested_execution
                        or type(receipt.get("accepted")) is not bool or receipt.get("productionAccepted") is not False):
                    raise ValueError("execution claim receipt identity is unconfirmed")
                execution = receipt.get("execution")
                if not receipt["accepted"]:
                    # Denial is authoritative, not a reusable permit. Another
                    # Run may own this world; do not return its private result.
                    self.gate.release(ticket)
                    ticket = None
                    if execution is None:
                        raise RuntimeError("formal Run blocked: world execution reserved; reconcile its retained owner")
                    self._status = self._execution_status(execution, plan)
                    return self.status()
                execution = self._execution_status(execution, plan)
                if (execution["executionId"] != requested_execution or execution["worldId"] != str(self.world_id)
                        or execution["released"] or execution["status"] != "recovery-required"
                        or execution["result"] is not None or execution["frames"] != 0
                        or execution["lastFrameId"] is not None or receipt.get("blockingExecution") is not None):
                    raise ValueError("execution claim does not authorize this exact world/attempt")
                self._execution_id = requested_execution
                self._active_plan=deepcopy(plan)
                self._active_routes={};self._shadow_routes={}
                self._stop.clear()
                self._status = {"runId": plan["runId"], "taskId": plan["taskId"], "status": "preparing",
                                "frozenSha256": hashlib.sha256(__import__("json").dumps(plan,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf8")).hexdigest(), "frames": 0, "productionAccepted": False}
                self._status["sensorPreflight"] = deepcopy(sensor_preflight)
                self._status["executionId"] = requested_execution
                self._thread = threading.Thread(target=self._execute, args=(plan, ticket, deepcopy(sensor_preflight)),
                                                name="exam-" + plan["runId"], daemon=True)
                self._thread.start()
            except BaseException as exc:
                if ticket is None:
                    raise
                # The claim could already be on disk. Keep the local ticket,
                # and never retry claim/start merely because its ACK was lost.
                self._status = {"runId": plan["runId"], "taskId": plan["taskId"],
                    "executionId": requested_execution, "frozenSha256": frozen_exam_hash(plan),
                    "status": "recovery-required", "reason": "execution-admission-unconfirmed: " + str(exc),
                    "frames": 0, "requiresReconciliation": True, "worldLeaseRetained": True,
                    "productionAccepted": False}
                return self.status()
        return self.status()

    @staticmethod
    def _execution_status(value, plan):
        fields = {"contractVersion", "runId", "executionId", "worldId", "frozenSha256", "status", "reason",
                  "frames", "lastFrameId", "requiresReconciliation", "sealSha256", "result", "released", "productionAccepted"}
        statuses = {"frozen-not-started", "recovery-required", "completed", "failed", "stopped", "blocked"}
        if (type(value) is not dict or set(value) != fields
                or value["contractVersion"] != "aw-hil.exam-execution-status/1"
                or value["runId"] != plan["runId"] or value["frozenSha256"] != frozen_exam_hash(plan)
                or value["status"] not in statuses or value["productionAccepted"] is not False
                or type(value["frames"]) is not int or value["frames"] < 0
                or type(value["requiresReconciliation"]) is not bool or type(value["released"]) is not bool
                or value["lastFrameId"] is not None and (type(value["lastFrameId"]) is not int or value["lastFrameId"] < 0)
                or value["reason"] is not None and type(value["reason"]) is not str):
            raise ValueError("durable execution status differs from the immutable Run")
        if value["executionId"] is not None:
            if (type(value["executionId"]) is not str or str(uuid.UUID(value["executionId"])) != value["executionId"]
                    or type(value["worldId"]) is not str or not re.fullmatch(r"[0-9]{1,20}", value["worldId"])):
                raise ValueError("invalid durable execution/world identity")
        if value["sealSha256"] is not None:
            if (type(value["sealSha256"]) is not str or not re.fullmatch(r"[a-f0-9]{64}", value["sealSha256"])
                    or type(value["result"]) is not dict or value["result"].get("runId") != plan["runId"]
                    or value["result"].get("status") != value["status"]):
                raise ValueError("durable execution seal/result mismatch")
        elif value["result"] is not None or value["released"] or value["status"] != "recovery-required":
            raise ValueError("unsealed execution cannot claim completion or release")
        return deepcopy(value)

    def stop(self, run_id):
        with self._lock:
            if self._status.get("runId") != run_id:
                raise ValueError("Run identity differs")
            self._stop.set()
        return self.status()

    def wait(self, timeout=None):
        thread = self._thread
        if thread:
            thread.join(timeout)
        return self.status()

    def _execute(self, plan, ticket, sensor_preflight):
        actors, captures, leases = [], {}, {}
        collision_sources = {}
        authoring=None
        cloud_router=None
        settings = self.world.get_settings()
        clock = WorldClock(self.world, lambda: self._check(ticket))
        result = {"runId": plan["runId"], "executionId": self._execution_id,
                  "status": "failed", "reason": "unconfirmed initialization", "frames": 0,
                  "sensorPreflight": deepcopy(sensor_preflight), "evaluationSensorBindings": []}
        pending = None
        effective_sensors={row["inputId"]:deepcopy(row) for row in sensor_preflight["sensors"]}
        random_state = random.getstate()
        numpy_state = None
        try:
            with self.gate.execution(ticket):
                import numpy as np
                numpy_state = np.random.get_state()
                seed = plan["determinism"]["seed"]
                random.seed(seed)
                np.random.seed(seed)
                result["determinismEvidence"] = {"contractVersion": "aw-hil.determinism-evidence/2",
                    "seed": seed, "requestedSha256": canonical_hash(plan["determinism"]),
                    "pythonVersion": platform.python_version(), "numpyVersion": np.__version__,
                    "carlaVersion": self.native_version,
                    "python": {"method": "random.seed", "seed": seed, "applied": True},
                    "numpy": {"method": "numpy.random.seed", "seed": seed, "applied": True},
                    "trafficManager": deepcopy(plan["determinism"]["trafficManager"]),
                    "clock": {"synchronousMode": True, "fixedDeltaSeconds": .05}}
                target = self.world.get_settings()
                target.synchronous_mode, target.fixed_delta_seconds = True, .05
                target.substepping = True
                clock.configure(target)
                library = self.world.get_blueprint_library()
                by_id, egos = {}, {}
                tested_ids = set(plan.get("testedVehicleIds", [row["id"] for row in plan["scenario"]["actors"] if row["role"] == "ego"]))
                for spec in plan["scenario"]["actors"]:
                    # AuthoringTransaction owns every participant and borrowed
                    # signal. Exam creates only the tested ego, exactly once.
                    if spec["id"] not in tested_ids:
                        continue
                    self._check(ticket)
                    blueprint = library.find(spec["blueprint"])
                    if blueprint.id != spec["blueprint"]:
                        raise ValueError("native blueprint substitution forbidden")
                    if not blueprint.has_attribute("role_name"):
                        raise ValueError("tested actor must expose verifiable role ownership")
                    blueprint.set_attribute("role_name",role_name(plan["scenario"]["authoringPlan"],spec["id"]))
                    if "poseENU" in spec:
                        value = spec["poseENU"]
                        if set(value) != {"x","y","z","yawRad"} or any(not _finite(v) for v in value.values()): raise ValueError("explicit finite native pose required")
                        pose = self.carla.Transform(self.carla.Location(x=value["x"],y=-value["y"],z=value["z"]), self.carla.Rotation(yaw=-math.degrees(value["yawRad"])))
                    actor = self.world.try_spawn_actor(blueprint, pose)
                    if actor is None:
                        raise RuntimeError("native spawn failed; no relocation or fallback permitted")
                    actors.append(actor)
                    by_id[spec["id"]] = actor
                    if spec["id"] in tested_ids:
                        egos[spec["id"]] = actor
                scheduler=ActorScheduler(lambda:self._check(ticket),self.carla,self.apply_batch)
                authoring=AuthoringTransaction(plan["scenario"]["authoringPlan"],world=self.world,carla=self.carla,
                    guard=lambda:self._check(ticket),scheduler=scheduler,clock=clock,
                    native_version=self.native_version,
                    baseline_factory=self.traffic_controller_factory,run_id=plan["runId"])
                all_inputs = {item["inputId"] for obj in plan["objects"] for item in obj["selectedInputs"]}
                for vehicle_id, ego in egos.items():
                    sensors = {}
                    # Collision is an evaluation-only sensor. It is created for
                    # every controlled vehicle but never added to algorithm inputs.
                    sensor_inputs = sorted(all_inputs & SENSOR_IDS.keys()) + ["collision"]
                    for input_id in sensor_inputs:
                        config = plan["sensorConfig"].get(input_id) if input_id != "collision" else None
                        if input_id != "collision" and not isinstance(config, dict):
                            raise ValueError("required sensor has no frozen configuration")
                        admitted = effective_sensors[input_id]
                        expected_blueprint = COLLISION_SENSOR_ID if input_id == "collision" else SENSOR_IDS[input_id]
                        if admitted.get("blueprintId") != expected_blueprint:
                            raise ValueError("evaluation sensor blueprint differs from frozen preflight")
                        bp = library.find(expected_blueprint)
                        if bp is None or bp.id != expected_blueprint:
                            raise ValueError("native sensor blueprint absent or substituted")
                        for name, value in admitted["effectiveAttributes"].items():
                            if not bp.has_attribute(name):
                                raise ValueError("unsupported native sensor setting: " + name)
                            bp.set_attribute(name, value)
                        mount = admitted["mount"]
                        transform = self.carla.Transform(self.carla.Location(x=mount["x"], y=-mount["y"], z=mount["z"]), self.carla.Rotation(yaw=-math.degrees(mount.get("yawRad",0.)),pitch=-math.degrees(mount.get("pitchRad",0.)),roll=math.degrees(mount.get("rollRad",0.))))
                        self._check(ticket)
                        sensor = self.world.spawn_actor(bp, transform, attach_to=ego)
                        if sensor is None:
                            raise FrameUnavailable("native sensor spawn failed; substitution prohibited")
                        actors.append(sensor)
                        sensors[input_id] = sensor
                        if input_id == "collision":
                            if sensor.type_id != COLLISION_SENSOR_ID or getattr(sensor.parent, "id", None) != ego.id:
                                raise FrameUnavailable("collision sensor type or controlled-vehicle parent differs")
                            result["evaluationSensorBindings"].append({"vehicleId": vehicle_id,
                                "nativeActorId": ego.id, "sensorId": sensor.id,
                                "sourceId": "carla-collision:" + str(sensor.id),
                                "blueprintId": sensor.type_id, "algorithmInput": False,
                                "manifestSha256": admitted["manifestSha256"]})
                    safety_sources = plan.get("safetyObservation", {}).get("expectedSources", [])
                    collision_rows = [row for row in safety_sources
                        if row.get("kind") == "collision" and row.get("participantId") == vehicle_id]
                    if len(collision_rows) != 1:
                        raise ValueError("frozen safety plan must contain exactly one collision source per tested vehicle")
                    result["evaluationSensorBindings"][-1]["sourceId"] = collision_rows[0]["sourceId"]
                    capture = NativeFrameCapture(plan["runId"], vehicle_id, ego, sensors, self.archive.blob,
                        expected_collision_source_id=collision_rows[0]["sourceId"])
                    captures[vehicle_id] = capture
                    if plan["safetyObservation"].get("eventDelivery") and hasattr(capture, "_collision_observations"):
                        capture._collision_observations.configure_delivery(plan["safetyObservation"]["eventDelivery"])
                    capture.start()
                    collision_sources[vehicle_id] = capture._collision_observations if hasattr(capture, "_collision_observations") else None
                    for obj in plan["objects"]:
                        if obj["type"] == "cloud_control":
                            continue
                        lease = self.algorithms.lease(obj["id"], plan["runId"], vehicle_id)
                        leases[vehicle_id, obj["id"]] = lease["leaseId"]
                        with self._lock:self._active_routes[vehicle_id,obj["id"]]={"leaseId":lease["leaseId"],"object":deepcopy(obj)}
                        if lease.get("configurationHashes",{}).get(obj["id"]) != obj["configurationHash"]:
                            raise ValueError("checked object changed since task freeze")
                # Native sensors listen before the owned preparation ticks, so
                # their first algorithm input is the exact final prepared frame.
                # Do not add an unobserved priming tick outside authoring custody.
                preparation=authoring.prepare(egos if plan["mode"] == "cloud-four" else next(iter(egos.values())))
                by_id.update(authoring.actors)
                # Every frozen collider gets its own callback ledger, including
                # participants controlled by the authoring transaction.
                from .collision_evidence import CollisionFrameObservations
                for source in plan["safetyObservation"]["expectedSources"]:
                    if source["kind"] != "collision" or source["participantId"] in collision_sources:
                        continue
                    participant = by_id[source["participantId"]]
                    bp = library.find(COLLISION_SENSOR_ID)
                    sensor = self.world.spawn_actor(bp, self.carla.Transform(self.carla.Location(x=0., y=0., z=0.),
                        self.carla.Rotation(yaw=0., pitch=0., roll=0.)), attach_to=participant)
                    if sensor is None or sensor.type_id != COLLISION_SENSOR_ID or getattr(sensor.parent, "id", None) != participant.id:
                        raise FrameUnavailable("participant collision sensor binding failed")
                    actors.append(sensor)
                    ledger = CollisionFrameObservations(plan["runId"], source["participantId"], participant.id,
                        sensor.id, expected_source_id=source["sourceId"])
                    if plan["safetyObservation"].get("eventDelivery"):
                        ledger.configure_delivery(plan["safetyObservation"]["eventDelivery"])
                    sensor.listen(ledger.observe)
                    collision_sources[source["participantId"]] = ledger
                    result["evaluationSensorBindings"].append({"vehicleId":source["participantId"],
                        "nativeActorId":participant.id,"sensorId":sensor.id,"sourceId":source["sourceId"],
                        "blueprintId":COLLISION_SENSOR_ID,"algorithmInput":False})
                frozen_pairs = plan.get("safetyObservation", {}).get("geometry", {}).get("expectedPairs", [])
                for vehicle_id, capture in captures.items():
                    participants = []
                    for pair in frozen_pairs:
                        if pair.get("egoActorId") != vehicle_id:
                            continue
                        actor = by_id.get(pair.get("participantActorId"))
                        if actor is None:
                            raise ValueError("frozen geometry participant is absent from native authoring roster")
                        participants.append({"actorId": pair["participantActorId"],
                            "sourceId": pair["sourceId"], "actor": actor})
                    capture.geometry_participants = tuple(participants)
                    binder = getattr(capture, "bind_safety", None)
                    if callable(binder):
                        binder(plan["safetyObservation"], by_id)
                result["authoringPreparation"]=preparation
                if plan.get("observationFault"):
                    fault = plan["observationFault"]
                    self._configure_observation_fault(fault, collision_sources)
                    result["observationFault"] = deepcopy(fault)
                if plan["mode"] == "cloud-four":
                    cloud_router = CloudExamRouter(plan, self.cloud_client, self.algorithms)
                    result["cloudBindingReceipt"] = cloud_router.open()
                snapshot = self.world.get_snapshot()
                verdict_trace = SafetyVerdictTrace(plan) if plan["safetyObservation"].get("eventDelivery") else None
                result.update(status="running", reason=None)
                with self._lock:
                    self._status.update(result)
                for step in range(plan["frameCount"]):
                    if self._stop.is_set():
                        result.update(status="stopped", reason="operator-stop")
                        break
                    self._check(ticket)
                    frame_rows, controls = [], []
                    pending = {"runId":plan["runId"],"frameId":snapshot.frame,"simTimeSec":snapshot.timestamp.elapsed_seconds,"vehicles":frame_rows}
                    try:
                        cloud_exchange = cloud_router.begin(snapshot, egos, step + 1) if cloud_router else None
                    except Exception:
                        if cloud_router is not None and isinstance(cloud_router.exchange,dict):
                            pending["cloudExchange"]=deepcopy(cloud_router.exchange)
                        raise
                    if cloud_exchange is not None: pending["cloudExchange"] = cloud_exchange
                    collision_events, collision_receipt = self._collision_frame(plan, collision_sources, snapshot)
                    for vehicle_id, ego in egos.items():
                        captures[vehicle_id].shared_collision_frame = (snapshot.frame, collision_events, collision_receipt)
                        inputs, truth = captures[vehicle_id].collect(self.world, snapshot, all_inputs, timeout=10.)
                        self._native_context(inputs, plan, snapshot, ego)
                        if cloud_router: cloud_router.route(inputs, vehicle_id, snapshot)
                        exchanges, outputs = [], {}
                        control = {"throttle": 0., "brake": 1., "steer": 0.}
                        row = {"vehicleId": vehicle_id, "groundTruth": truth, "exchanges": exchanges,
                               "control": control, "events": []}
                        frame_rows.append(row)
                        for initial_obj in plan["objects"]:
                            if initial_obj["type"] == "cloud_control":
                                continue
                            route_key=(vehicle_id,initial_obj["id"])
                            with self._lock: route=self._active_routes[route_key]; obj=deepcopy(route["object"])
                            self._upstream_inputs(inputs, outputs, snapshot)
                            request = {"contractVersion": contract_for(obj["type"]), "runId": plan["runId"],
                                       "vehicleId": vehicle_id, "frameId": snapshot.frame,
                                       "simTimeSec": snapshot.timestamp.elapsed_seconds, "deadlineMs": obj["deadlineMs"], "inputs": inputs}
                            request = select_frame_inputs(request, obj["type"], obj["selectedInputs"])
                            started = time.perf_counter()
                            exchange = {"algorithmId": obj["id"], "implementationVersion": obj["version"],
                                        "configurationHash": obj["configurationHash"], "input": request,
                                        "output": None, "latencyMs": 0., "status":"rejected", "reason":"exchange-unconfirmed"}
                            exchanges.append(exchange)
                            try:
                                exchange_result = self.algorithms.exchange(route["leaseId"], request)
                            finally:
                                exchange["latencyMs"] = (time.perf_counter()-started)*1000
                            latency = (time.perf_counter() - started) * 1000
                            if exchange_result.get("status")=="rejected":
                                exchange.update(reason=exchange_result.get("reason","rejected"),detail=exchange_result.get("detail"),
                                                receipts=exchange_result.get("receipts",[]),safety=exchange_result.get("safety"))
                                raise FrameUnavailable("object rejected: "+str(exchange["reason"])+": "+str(exchange.get("detail","")))
                            output = exchange_result.get("output", exchange_result)
                            exchange.update(receipts=exchange_result.get("receipts",[]),safety=exchange_result.get("safety"))
                            output = validate_output(output, request, obj["type"], obj.get("outputMode"))
                            exchange.update(output=output,latencyMs=latency,status=exchange_result.get("status"),reason=output["reason"])
                            if latency > obj["deadlineMs"] or output["status"] != "ok":
                                raise FrameUnavailable("object rejected or exceeded frozen frame deadline")
                            with self._lock: shadow=deepcopy(self._shadow_routes.get(vehicle_id))
                            if shadow and shadow["routeKey"]==route_key:
                                compared=self._switching.compare_frame(shadow["id"],request,output)
                                row.setdefault("shadowComparisons",[]).append({"input":deepcopy(request),"activeOutput":deepcopy(output),"receipt":compared})
                                if compared.get("status")=="rejected":
                                    with self._lock:self._shadow_routes.pop(vehicle_id,None)
                                elif shadow["armed"] and compared.get("status")=="prepared":
                                    switched=self._switching.commit_at_frame(shadow["id"],request,output)
                                    candidate=switched["algorithm"]
                                    obj={"id":candidate["algorithmId"],"type":candidate["type"],"version":candidate["implementationVersion"],
                                         "configurationHash":candidate["configurationHash"],"selectedInputs":candidate["selectedInputs"],"deadlineMs":candidate["deadlineMs"],"outputMode":candidate["outputMode"]}
                                    output=switched["output"]
                                    exchange.update(algorithmId=obj["id"],implementationVersion=obj["version"],configurationHash=obj["configurationHash"],output=output)
                                    latency=(time.perf_counter()-started)*1000
                                    exchange.update(latencyMs=latency,receipts=deepcopy(compared.get("receipts",[])))
                                    if latency>obj["deadlineMs"]:raise FrameUnavailable("shadow commit exceeded the frozen native-frame deadline")
                                    row["events"].append(switched["event"])
                                    leases[vehicle_id,initial_obj["id"]]=switched["leaseId"]
                                    with self._lock:
                                        self._active_routes[route_key]={"leaseId":switched["leaseId"],"object":deepcopy(obj)}
                                        self._shadow_routes.pop(vehicle_id,None)
                            outputs[obj["type"]] = output
                            if obj["type"] == "control" or obj["type"] == "end_to_end" and obj.get("outputMode") == "control":
                                control = dict(output["control"])
                        row["control"] = control
                        controls.append((ego, control))
                    for actor, value in controls:
                        self._check(ticket)
                    if cloud_router: cloud_router.ack_constraints()
                    light_states = {source["participantId"]: str(by_id[source["participantId"]].get_state()).lower().split(".")[-1]
                        for source in plan["safetyObservation"]["expectedSources"] if source["kind"] == "traffic-light"}
                    participant_actions=authoring.actions(snapshot,step+1)
                    for row in frame_rows:
                        geometry = row.get("groundTruth", {}).get("coverage", {}).get("geometry")
                        if geometry is not None:
                            self._complete_safety_sources(plan, geometry, collision_receipt, collision_events,
                                by_id, snapshot, authoring, light_states=light_states)
                    scheduler.dispatch([(actor,self.carla.VehicleControl(**{**value,"steer":-value["steer"]}))
                                        for actor,value in controls],participant_actions)
                    next_snapshot = clock.advance(snapshot.frame, snapshot.timestamp.elapsed_seconds)
                    authored_frame=authoring.observe(next_snapshot)
                    for row, (actor, value) in zip(frame_rows, controls):
                        observed = actor.get_control()
                        if any(not math.isclose(float(getattr(observed, key))*(-1 if key=="steer" else 1), value[key], abs_tol=1e-5) for key in value):
                            raise FrameUnavailable("native control readback differs from validated object output")
                        row["controlReadback"] = {"nativeFrameId": next_snapshot.frame, **value}
                    if cloud_router: cloud_router.ack_native(next_snapshot.frame)
                    evidence = {"contractVersion": "aw-hil.exam-evidence-frame/1", "runId": plan["runId"],
                                "frameId": snapshot.frame, "simTimeSec": snapshot.timestamp.elapsed_seconds,
                                "worldId": str(self.world.id), "vehicles": frame_rows,
                                "authoringFrame":authored_frame}
                    if cloud_exchange is not None: evidence["cloudExchange"] = deepcopy(cloud_exchange)
                    if verdict_trace is not None:
                        evidence["safetyVerdictCheckpoint"] = verdict_trace.observe(evidence)
                    self.archive.append_frame(plan["runId"], evidence)
                    pending = None
                    result["frames"] += 1
                    with self._lock:
                        self._status.update(result)
                    snapshot = next_snapshot
                else:
                    result.update(status="completed", reason=None)
        except Exception as exc:
            result.update(status="failed", reason=type(exc).__name__ + ": " + str(exc))
            if isinstance(getattr(exc, "authoringPreparation", None), dict):
                result["authoringPreparationFailure"] = deepcopy(exc.authoringPreparation)
            if isinstance(getattr(exc, "authoringAutomaticHandoff", None), dict):
                result["authoringAutomaticHandoffFailure"] = deepcopy(exc.authoringAutomaticHandoff)
            try:
                self.archive.incident(plan["runId"], {**(pending or {"runId":plan["runId"]}), "reason":result["reason"], "safetyRequested":True})
            except Exception as archive_error:
                result["incidentError"] = str(archive_error)
        finally:
            random.setstate(random_state)
            if numpy_state is not None:
                np.random.set_state(numpy_state)
            cleanup = []
            terminal_safety = []
            for shadow in list(self._shadow_routes.values()):
                try:self._switching.cancel(shadow["id"])
                except Exception as exc:cleanup.append("shadow-release-unconfirmed: "+str(exc))
            # Retain the same ticket until all native calls really finish.
            try:
                with self.gate.execution(ticket):
                    authored_ids = {row.id for row in authoring.actors.values()} if authoring is not None else set()
                    for actor in actors:
                        # AuthoringTransaction owns participant braking and uses
                        # the acknowledged fleet batch. A second direct
                        # apply_control here races its single clock and can make
                        # a confirmed cleanup readback look unknown.
                        if actor.id in authored_ids:
                            continue
                        if actor.type_id.startswith("vehicle.") and actor.is_alive:
                            actor.apply_control(self.carla.VehicleControl(throttle=0., brake=1., steer=0.))
                    for capture in captures.values():
                        capture.close()
                        summary = capture.collision_summary()
                        if summary["pendingAnomalies"] or summary["diagnosticOverflowCount"]:
                            terminal_safety.append(summary)
                    for participant_id, ledger in collision_sources.items():
                        if participant_id in captures or ledger is None:
                            continue
                        binding = next(item for item in result["evaluationSensorBindings"] if item["vehicleId"] == participant_id)
                        sensor = next(actor for actor in actors if actor.id == binding["sensorId"])
                        sensor.stop()
                        summary = ledger.summary()
                        if summary["pendingAnomalies"] or summary["diagnosticOverflowCount"]:
                            terminal_safety.append(summary)
                    # Sensors are owned by Exam; participant/ego custody is
                    # owned by AuthoringTransaction. Borrowed map lights remain.
                    for actor in reversed(actors):
                        if authoring is not None and actor.id in {row.id for row in authoring.actors.values()}:
                            continue
                        if actor.is_alive and actor.destroy() is not True:
                            cleanup.append("native destroy not confirmed: " + str(actor.id))
                    if authoring is not None:
                        restored=authoring.close()
                        result["authoringCleanup"]=restored
                        if not restored["restored"] or restored["unknownNativeWrite"]:
                            raise FrameUnavailable("authored native custody restoration not confirmed; settings lease retained")
                    clock.configure(settings)
                    observed_settings = self.world.get_settings()
                    restored_fields = {}
                    for field in ("synchronous_mode", "fixed_delta_seconds", "no_rendering_mode", "substepping",
                                  "max_substep_delta_time", "max_substeps"):
                        if hasattr(settings, field):
                            requested, observed = getattr(settings, field), getattr(observed_settings, field, None)
                            matched = (type(observed) is type(requested) and (
                                math.isclose(observed, requested, rel_tol=0, abs_tol=1e-7)
                                if type(requested) is float else observed == requested))
                            restored_fields[field] = {"requested": requested, "observed": observed, "matched": matched}
                    if self.read_world().id != self.world_id or any(not row["matched"] for row in restored_fields.values()):
                        raise FrameUnavailable("native world/settings restoration readback differs")
                    remaining = [actor.id for actor in self.world.get_actors()
                                 if actor.type_id.startswith(("vehicle.", "walker.", "sensor."))]
                    result["worldRestoration"] = {"worldId": str(self.world_id), "settings": restored_fields,
                                                   "remainingParticipantIds": remaining, "confirmed": not remaining}
                    if remaining:
                        raise FrameUnavailable("native participants remain after cleanup; world reservation retained")
            except Exception as exc:
                cleanup.append(str(exc))
            if plan.get("observationFault"):
                evidence = self._observation_fault_evidence(plan["observationFault"], collision_sources)
                if evidence is not None:
                    result["observationFaultEvidence"] = evidence
            # Network/archive failure cannot interrupt native braking, actor
            # destruction and settings restoration above. Preserve late final
            # callbacks before sealing; missing archive ACK remains a failure.
            for summary in terminal_safety:
                try:
                    self.archive.incident(plan["runId"], {"runId": plan["runId"],
                        "vehicleId": summary["vehicleId"], "reason": "terminal-safety-observation-diagnostics",
                        "safetyObservationTerminal": summary})
                except Exception as exc:
                    cleanup.append("terminal safety diagnostics archive unconfirmed: " + str(exc))
            for lease in leases.values():
                try:
                    self.algorithms.release(lease)
                except Exception as exc:
                    cleanup.append("slot release not confirmed: " + str(exc))
            if cloud_router:
                try:
                    result["cloudCleanupReceipt"] = cloud_router.close(abort=result.get("status") != "completed",
                        reason=result.get("reason") or "operator-stop-before-cloud-completion")
                except Exception as exc:
                    cleanup.append("cloud slot release not confirmed: " + str(exc))
            result["cleanup"] = {"confirmed": not cleanup, "errors": cleanup}
            if cleanup:
                result["reasonBeforeCleanup"] = result.get("reason")
                result.update(status="failed", reason="cleanup-unconfirmed")
            reconciliation_error = None
            try:
                committed = self._execution_status(self.archive.execution_status(plan["runId"]), plan)
                if (committed["executionId"] != self._execution_id or committed["worldId"] != str(self.world_id)
                        or committed["result"] is not None or not result["frames"] <= committed["frames"] <= plan["frameCount"]):
                    raise ValueError("committed frame progress differs from this execution")
                if committed["frames"] != result["frames"]:
                    result["acknowledgedFrames"] = result["frames"]
                    result["frames"] = committed["frames"]
                    result["lastCommittedFrameId"] = committed["lastFrameId"]
            except Exception as exc:
                reconciliation_error = exc
            sealed_result = deepcopy(result)
            seal_error = None
            if reconciliation_error is None:
                try:
                    self.archive.seal(plan["runId"], sealed_result)
                except Exception as exc:
                    seal_error = exc
            try:
                if reconciliation_error is not None:
                    raise ValueError("committed frame reconciliation unconfirmed: " + str(reconciliation_error))
                # Always read the exact small status/seal receipt. In particular,
                # a lost seal ACK is resolved without repeating seal or native work.
                durable = self._execution_status(self.archive.execution_status(plan["runId"]), plan)
                if (durable["executionId"] != self._execution_id or durable["worldId"] != str(self.world_id)
                        or durable["result"] != sealed_result or durable["sealSha256"] is None):
                    raise ValueError("sealed execution/result readback differs")
                if cleanup:
                    raise ValueError("native cleanup remains unconfirmed")
                try:
                    finished = self.archive.finish_execution(plan["runId"], {"executionId": self._execution_id,
                        "cleanupConfirmed": True, "reason": "native cleanup and exact terminal seal independently read back"})
                    if (type(finished) is not dict
                            or finished.get("contractVersion") != "aw-hil.exam-execution-finish-receipt/1"
                            or finished.get("runId") != plan["runId"] or finished.get("executionId") != self._execution_id
                            or finished.get("released") is not True or finished.get("productionAccepted") is not False):
                        raise ValueError("execution release ACK not confirmed")
                    released = self._execution_status(finished.get("execution"), plan)
                except Exception:
                    # A finish ACK may also be lost after fsync. Only this
                    # readback can confirm release; no second finish is sent.
                    released = self._execution_status(self.archive.execution_status(plan["runId"]), plan)
                if (released["executionId"] != self._execution_id or released["worldId"] != str(self.world_id)
                        or released["sealSha256"] != durable["sealSha256"] or released["result"] != sealed_result
                        or not released["released"] or released["requiresReconciliation"]):
                    raise ValueError("durable world release is unconfirmed")
                self.gate.release(ticket)
                result["executionReceipt"] = released
            except Exception as exc:
                result.update(requiresReconciliation=True, worldLeaseRetained=True,
                              finalizationError="execution-finalization-unconfirmed: " + str(exc))
                if not cleanup:
                    result.update(status="recovery-required", reason=result["finalizationError"])
                if seal_error is not None:
                    result["sealError"] = type(seal_error).__name__
            with self._lock:
                self._status.update(result)

    @staticmethod
    def _configure_observation_fault(fault, ledgers):
        participants = fault.get("participantIds", [fault["participantId"]])
        if any(ledgers.get(identity) is None for identity in participants):
            raise ValueError("fault injection requires an actual native callback ledger for every selected participant")
        for identity in participants:
            ledgers[identity].configure_fault(fault["kind"], delay_frames=fault.get("delayFrames", 1),
                conflicting=fault.get("conflicting", False), occurrence=fault.get("occurrence", "first"))

    @staticmethod
    def _observation_fault_evidence(fault, ledgers):
        if "participantIds" not in fault:
            ledger = ledgers.get(fault["participantId"])
            return ledger.fault_evidence() if ledger is not None else None
        sources = [{"participantId": identity, **ledgers[identity].fault_evidence()}
            for identity in fault["participantIds"] if ledgers.get(identity) is not None]
        missing = [identity for identity in fault["participantIds"] if ledgers.get(identity) is None]
        return {"kind": fault["kind"], "participantIds": deepcopy(fault["participantIds"]),
            "nativeCallbacksOnly": True, "applied": not missing and all(source["applied"] for source in sources),
            "sources": sources, "missingParticipants": missing}

    @staticmethod
    def _collision_frame(plan, ledgers, snapshot):
        from cluster_runtime.safety_observation import VERSION
        events, receipts = [], []
        frame, seconds = snapshot.frame, snapshot.timestamp.elapsed_seconds
        for source in plan["safetyObservation"]["expectedSources"]:
            if source["kind"] != "collision":
                continue
            ledger = ledgers.get(source["participantId"])
            if ledger is None:
                continue  # A fixture capture supplies no native ledger.
            observed, receipt = ledger.frame(frame, seconds)
            events.extend(observed)
            receipts.append(receipt)
        combined = {"contractVersion": VERSION, "runId":plan["runId"],"vehicleId":"shared",
            "frameId":frame,"simTimeSec":seconds,
            "expectedSources":[s["sourceId"] for s in plan["safetyObservation"]["expectedSources"] if s["kind"] == "collision"],
            "sources":[s for receipt in receipts for s in receipt["sources"]],
            "receivedCount":len(events),"missingSources":[s for receipt in receipts for s in receipt["missingSources"]],
            "complete":False,"anomalies":[a for receipt in receipts for a in receipt["anomalies"]],
            "droppedCount":sum(r["droppedCount"] for r in receipts),
            "diagnosticOverflowCount":sum(r["diagnosticOverflowCount"] for r in receipts)}
        combined["sourceReceipts"] = {r["sources"][0]["sourceId"]: deepcopy(r) for r in receipts}
        return events, combined

    def _complete_safety_sources(self, plan, geometry, collision_receipt, collision_events, participants, snapshot, authoring, *, light_states=None):
        """End-of-input-frame receipts use the frozen registry, never discovery."""
        frame, seconds = snapshot.frame, snapshot.timestamp.elapsed_seconds
        geometry["sources"] = []
        trigger_states = getattr(getattr(authoring, "_script_runtime", None), "_states", {})
        for index, source in enumerate(plan["safetyObservation"]["expectedSources"]):
            identity, kind = source["sourceId"], source["kind"]
            actor = participants.get(source["participantId"])
            observation, reason, status, count = {}, None, "observed", 1
            if actor is None or snapshot.find(actor.id) is None:
                status, reason, count = "unavailable", "frozen-participant-missing-from-snapshot", 0
            elif kind == "collision":
                callback = next((item for item in collision_receipt["sources"] if item["sourceId"] == identity), None)
                if callback is None or callback.get("sensorId") is None:
                    status, reason, count = "unavailable", "frozen-collision-sensor-unavailable", 0
                else:
                    count = callback["receivedCount"]
                    source_events=[deepcopy(e) for e in collision_events if e["sourceId"] == identity]
                    local_receipt=deepcopy(collision_receipt["sourceReceipts"][identity])
                    observation = {"sensorId":callback["sensorId"],"nativeActorId":actor.id,
                        "callbackReceipt":local_receipt,"events":source_events,"eventOnly":True}
            elif kind == "traffic-light":
                state = light_states[source["participantId"]] if light_states is not None else str(actor.get_state()).lower().split(".")[-1]
                if state not in {"red","yellow","green","off"}:
                    status, reason, count = "unavailable", "native-signal-state-unrecognized", 0
                else:
                    observation = {"nativeActorId":actor.id,"state":state}
            else:
                event_id = source["eventId"]
                event = next(event for event in plan["scenario"].get("script", {}).get("events", []) if event["id"] == event_id)
                observation = {"eventId":event_id,"state":trigger_states.get(event_id, {}).get("state", "waiting"),
                    "trigger":deepcopy(event["trigger"]),"sampledAtFrameId":frame}
            geometry["sources"].append({**deepcopy(source),"status":status,"frameId":frame,"simTimeSec":seconds,
                "receivedCount":count,"reason":reason,"observation":observation,"sequence":frame,
                "completeness":"observed" if status == "observed" else "missing"})
        for field, kind in (("trafficLights","traffic-light"),("scriptTriggers","script-trigger")):
            expected=[deepcopy(s) for s in plan["safetyObservation"]["expectedSources"] if s["kind"] == kind]
            observed=[deepcopy(s) for s in geometry["sources"] if s["kind"] == kind]
            missing=[s["sourceId"] for s in geometry["sources"] if s["kind"] == kind and s["status"] != "observed"]
            geometry[field]={"expectedSources":expected,"observations":observed,"missingSources":missing,"complete":not missing}
        delivery = plan["safetyObservation"].get("eventDelivery")
        mandatory = [s for s in plan["safetyObservation"]["expectedSources"] if not delivery or s["kind"] != "collision"]
        mandatory_ids={s["sourceId"] for s in mandatory}
        source_receipts=[s for s in geometry["sources"] if s["sourceId"] in mandatory_ids]
        geometry["complete"] = not geometry["missingSources"] and all(item["status"] == "observed" for item in source_receipts)
        geometry["frameReceipt"]={"contractVersion":"aw-hil.safety-frame-receipt/2","runId":plan["runId"],
            "vehicleId":geometry["vehicleId"],"frameId":frame,"simTimeSec":seconds,
            "expectedSources":[s["sourceId"] for s in mandatory]
                +[p["sourceId"] for p in plan["safetyObservation"]["geometry"]["expectedPairs"] if p["egoActorId"] == geometry["vehicleId"]],
            "receivedCount":sum(s["status"] == "observed" for s in source_receipts)+len(geometry["overlaps"]),
            "missingSources":[s["sourceId"] for s in source_receipts if s["status"] != "observed"]+geometry["missingSources"],
            "complete":geometry["complete"]}
        if self.world.get_snapshot().frame != frame:
            raise FrameUnavailable("safety source collection crossed native frame boundary")

    def _native_context(self, inputs, plan, snapshot, ego):
        stamp = {"frameId": snapshot.frame, "simTimeSec": snapshot.timestamp.elapsed_seconds, "health": "healthy"}
        if any(selection["inputId"]=="traffic_light_observation" for obj in plan["objects"] for selection in obj["selectedInputs"]):
            inputs["traffic_light_observation"]=observe_bound_signals(plan,self.world,self.carla,snapshot)
        # Route is frozen authored data, not a ground-truth target list.
        inputs["route_waypoints"] = {**stamp, "coordinate": "world", "unit": "m", "data": deepcopy(plan["scenario"]["route"])}
        map_data = {
            "version": plan["scenario"]["versionId"], "mapId": plan["scenario"].get("mapId", "official-map"),
            "sha256": plan["scenario"]["mapSha256"]}
        if any(selection["inputId"] == "map_lanes" for obj in plan["objects"] for selection in obj["selectedInputs"]):
            map_data["georeference"] = self._map_georeference(plan)
        inputs["map_lanes"] = {**stamp, "coordinate": "world", "unit": "m", "data": map_data}
        if "targetSpeedMps" in plan["scenario"]:
            inputs["target_speed"] = {**stamp, "coordinate": "vehicle", "unit": "m/s", "data": plan["scenario"]["targetSpeedMps"]}
        inputs["constraints"] = {**stamp,"coordinate":"world","unit":"m,m/s,rad","data":deepcopy(plan["scenario"].get("constraints",{}))}
        if hasattr(ego,"get_wheel_steer_angle") and hasattr(self.carla,"VehicleWheelLocation"):
            angles = [float(ego.get_wheel_steer_angle(getattr(self.carla.VehicleWheelLocation,w))) for w in ("FL_Wheel","FR_Wheel")]
            inputs["steering_angle"] = {**stamp,"coordinate":"vehicle","unit":"rad","data":-math.radians(sum(angles)/2)}

    def _map_georeference(self, plan):
        """Read a static native map projection, independent of every actor pose."""
        expected_sha = plan["scenario"]["mapSha256"]
        key = (self.world_id, plan["scenario"]["map"], expected_sha)
        if key not in self._map_georeference_cache:
            native_map = self.world.get_map()
            actual_sha = hashlib.sha256(native_map.to_opendrive().encode("utf8")).hexdigest()
            if native_map.name != key[1] or actual_sha != expected_sha:
                raise FrameUnavailable("native map projection source differs from frozen map")
            try:
                origin, east, north = [native_map.transform_to_geolocation(self.carla.Location(x=x, y=y, z=0.))
                                       for x, y in ((0., 0.), (100., 0.), (0., -100.))]
                for point in (origin, east, north):
                    if (not all(_finite(getattr(point, field)) for field in ("latitude", "longitude", "altitude"))
                            or not -90. <= point.latitude <= 90. or not -180. <= point.longitude <= 180.):
                        raise ValueError("nonfinite or out-of-range native geolocation")
                def longitude_delta(value):
                    return (float(value) - float(origin.longitude) + 180.) % 360. - 180.
                value = {"latitudeDeg": float(origin.latitude), "longitudeDeg": float(origin.longitude),
                         "altitudeM": float(origin.altitude),
                         "latitudePerMeterEast": (east.latitude - origin.latitude) / 100.,
                         "latitudePerMeterNorth": (north.latitude - origin.latitude) / 100.,
                         "longitudePerMeterEast": longitude_delta(east.longitude) / 100.,
                         "longitudePerMeterNorth": longitude_delta(north.longitude) / 100.}
                derivatives = [value[field] for field in ("latitudePerMeterEast", "latitudePerMeterNorth",
                                                          "longitudePerMeterEast", "longitudePerMeterNorth")]
                determinant = derivatives[0] * derivatives[3] - derivatives[1] * derivatives[2]
                if any(not _finite(item) or abs(item) > .01 for item in derivatives) or abs(determinant) < 1e-16:
                    raise ValueError("degenerate native geolocation projection")
            except (AttributeError, TypeError, ValueError) as exc:
                raise FrameUnavailable("native map georeference unavailable: " + str(exc)) from exc
            self._map_georeference_cache[key] = value
        return deepcopy(self._map_georeference_cache[key])

    @staticmethod
    def _upstream_inputs(inputs, outputs, snapshot):
        for kind, input_id, field in (("perception", "perception_objects", "objects"),
                                      ("localization", "localization_pose", "pose"),
                                      ("planning", "planning_trajectory", "trajectory")):
            if kind in outputs:
                payload = (outputs[kind][field] if kind == "perception" else
                           {key: outputs[kind][key] for key in ("pose", "velocityMps", "confidence")} if kind == "localization" else
                           {key: outputs[kind][key] for key in ("behavior", "trajectory", "targetSpeedMps")})
                inputs[input_id] = {"frameId": snapshot.frame, "simTimeSec": snapshot.timestamp.elapsed_seconds,
                                    "health": "healthy", "coordinate": "world", "unit": "m,m/s,rad", "data": deepcopy(payload)}
