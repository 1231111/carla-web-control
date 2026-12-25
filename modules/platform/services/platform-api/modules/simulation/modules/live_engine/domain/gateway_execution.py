"""Explicit platform-to-gateway lifecycle adapter, disabled unless opted in.

This adapter owns no CARLA objects and runs no timer/tick loop. Every phase is
confirmed by an identity-checked gateway receipt; unknown writes only reconcile.
"""
from __future__ import annotations

import asyncio
import copy
import math
import os
import secrets
import threading
import time
import uuid

from modules.simulation.modules.live_engine.domain.engine_gateway import EngineGatewayError, GatewayOutcomeUnknown, MAX_SAFE_INTEGER, encode_execution_body
from modules.platform.modules.tasks.api.ports import execution_preflight as _port_tasks_execution_preflight
content_hash = _port_tasks_execution_preflight.content_hash
same_gateway = _port_tasks_execution_preflight.same_gateway
from modules.platform.modules.tasks.contracts.simulation_snapshot import dynamics_resource
from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
validate_receipt = _port_simulation_dynamics_evidence.validate_receipt
from modules.simulation.api.ports import run_traffic
from modules.algorithm_center.api.ports import sensor_rest_contract as _port_algorithm_center_sensor_rest_contract
is_sensor_rest = _port_algorithm_center_sensor_rest_contract.is_sensor_rest
validate_fault_plan = _port_algorithm_center_sensor_rest_contract.validate_fault_plan
from modules.platform.modules.tasks.contracts.authoring_run_contract_v1 import AUTHORING_PREPARATION_LIMITS


PREFIX = "/api/engine/execution"
TARGET_STATE = {"initialize": "READY", "start": "RUNNING", "pause": "PAUSED",
                "resume": "RUNNING", "step": "PAUSED", "advance": "RUNNING", "stop": "STOPPED"}
CONTINUOUS_RENEWAL_MARGIN_MS = 10_000
COMMAND_DEADLINE_SEC = 1.5
LEGACY_ALGORITHM_LOOP_MAX_STEPS = 60
ALGORITHM_LOOP_MAX_STEPS = 240
_LEASE_CONFIRMATION_FIELDS = {"leaseId", "fence", "binding", "phase", "remainingMs", "invalidReason", "recoveryRequired"}
_CAPACITY_FIELDS = {"receiptCount", "receiptCapacity", "commandCount", "commandCapacity"}
_BRAKE_PROVIDER_STAGES = ("admissionAndSettingsMs", "inputSnapshotMs", "algorithmMs",
    "preWriteChecksMs", "applyControlAndGuardMs", "beforeTickMs", "tickAndSnapshotMs",
    "sensorConfirmationMs", "readbackMs", "resultMs")


def add_brake_provider_timing(row, provider):
    """Telemetry can be absent on older gateways. It never authorizes or rejects a command."""
    row["providerStatus"] = "missing" if provider is None else "invalid"
    if (not isinstance(provider, dict) or set(provider) != {*_BRAKE_PROVIDER_STAGES, "totalMs"}
            or any(type(value) not in (int, float) or not 0 <= value <= MAX_SAFE_INTEGER
                   or not math.isfinite(value) for value in provider.values())):
        return
    total = provider["totalMs"]
    # Ten exclusive durations and one independently rounded total, in 0.001 ms.
    if (total > row["commandMs"]
            or abs(math.fsum(provider[key] for key in _BRAKE_PROVIDER_STAGES) - total) > .006):
        return
    row.update(providerStatus="available", provider=dict(provider),
               transferWaitMs=round(row["commandMs"] - total, 3))

_id_lock = threading.Lock()
_last_id_ms = 0


def _admission_id():
    """UUIDv7 on Python 3.12. Strictly increasing across adapters, including clock rollback."""
    global _last_id_ms
    with _id_lock:
        _last_id_ms = max(time.time_ns() // 1_000_000, _last_id_ms + 1)
        return str(uuid.UUID(int=(_last_id_ms << 80) | (7 << 76) | (secrets.randbits(12) << 64)
                             | (2 << 62) | secrets.randbits(62)))


def _mismatch(field, expected, actual):
    _fail(f"安全核验 {field} 不符，期望 {expected}，实测 {actual}，请只读核对原会话")


class GatewayExecutionRejected(EngineGatewayError):
    pass


class GatewayRecoveryBlocked(EngineGatewayError):
    """The original owner is fenced and cannot prove native restoration."""


def enabled():
    return os.environ.get("AW_HIL_ENABLE_GATEWAY_EXECUTION", "0") == "1"


def _fail(message):
    raise GatewayExecutionRejected("gateway_execution_rejected", message)


def _uuid(value):
    try:
        return type(value) is str and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _number(value, *, integer=False):
    return type(value) in ((int,) if integer else (int, float)) and 0 <= value <= 2**53 - 1 and math.isfinite(value)


def _commands_confirm_lease(status):
    capabilities = status.get("providerCapabilities")
    return isinstance(capabilities, dict) and capabilities.get("confirmedCommandLease") is True


def _loop_capacity(status):
    values = {name: status.get(name) for name in _CAPACITY_FIELDS}
    if not all(_number(value, integer=True) for value in values.values()):
        return None
    remaining = [values[f"{ledger}Capacity"] - values[f"{ledger}Count"] for ledger in ("receipt", "command")]
    if min(remaining) < 0:
        return None
    return min(values["receiptCapacity"], values["commandCapacity"]), min(remaining)


def algorithm_loop_limit(status):
    capacity = _loop_capacity(status)
    return (ALGORITHM_LOOP_MAX_STEPS if _commands_confirm_lease(status) and capacity is not None
            and capacity[0] > ALGORITHM_LOOP_MAX_STEPS else LEGACY_ALGORITHM_LOOP_MAX_STEPS)


def _control_payload(payload):
    if payload is None or payload == {}:
        return {}
    if not isinstance(payload, dict) or set(payload) != {"control"}:
        _fail("step/advance payload must be empty or contain only control")
    control = payload["control"]
    if not isinstance(control, dict) or set(control) != {"throttle", "steer", "brake"}:
        _fail("control requires throttle, steer and brake")
    for key, low, high in (("throttle", 0, 1), ("steer", -1, 1), ("brake", 0, 1)):
        value = control[key]
        if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
            _fail("control fields must be finite and within their supported ranges")
    return copy.deepcopy(payload)


class GatewayExecutionAdapter:
    def __init__(self, client, *, wall_clock=time.time, checkpoint=None, authoring_inputs=None):
        self.client, self.clock = client, wall_clock
        self.checkpoint = checkpoint
        self.authoring_inputs = authoring_inputs
        self._busy = False

    def _state(self, record):
        return record.setdefault("gatewayExecution", {"lease": None, "pending": None,
            "confirmedPhase": None, "lastReceipt": None, "clock": None,
            "executionMode": "external-step", "algorithmRuntimeConnected": False})

    async def _current(self, record, *, capability="runLifecycle", require_fresh=True):
        if not enabled():
            _fail("gateway execution is disabled by deployment configuration")
        binding = record.get("executionBinding") or {}
        if any(binding.get(key) is None for key in ("scene", "algorithm", "gateway")):
            _fail("complete immutable scene, algorithm and gateway bindings are required")
        scene, algorithm = binding["scene"], binding["algorithm"]
        if (not scene.get("versionId") or not scene.get("snapshot")
                or content_hash(scene["snapshot"]) != scene.get("snapshotHash")
                or content_hash(algorithm.get("snapshot")) != algorithm.get("snapshotHash")):
            _fail("immutable binding contents do not match their version/hash")
        contract = algorithm["snapshot"].get("contract") or {}
        types = {"number", "string", "integer", "boolean", "object", "array"}
        if not isinstance(contract, dict) or not all(isinstance(contract.get(side), dict) and contract[side]
                and all(isinstance(row, dict) and row.get("type") in types for row in contract[side].values())
                for side in ("input", "output")):
            _fail("a valid bound algorithm contract is required; no runtime is inferred")
        authoring = binding.get("authoringPlan")
        state = self._state(record)
        if authoring is not None:
            from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
            verify_plan = _port_tasks_authoring_execution.verify_plan
            plan_hash = _port_tasks_authoring_execution.plan_hash
            SUPPORT = _port_tasks_authoring_execution.SUPPORT
            try:
                verify_plan(authoring)
                if plan_hash(authoring) != binding.get("authoringPlanHash"):
                    raise ValueError("制作计划摘要不符")
            except (ValueError, KeyError, TypeError) as exc:
                _fail(str(exc))
            if not state.get("runtimeIdentity"):
                # A lease excludes fresh native capture. The gateway rechecks
                # its cached admitted source under that same lease before init.
                candidate = (binding.get("preparationSource") if state.get("lease") is not None
                             else await self.client.preparation_source())
                expected = binding["gateway"]
                support_key = "segmentedAuthoringSupport2" if authoring["document"]["road"].get("segments") else "support"
                if (not isinstance(candidate, dict) or not candidate["worldConnected"] or any(candidate[key] != expected[key]
                        for key in ("gatewayId", "source", "sensors"))
                        or candidate["capabilities"]["authoringPreparation"] is not True
                        or candidate["capabilities"].get(support_key) != authoring["support"]
                        or candidate["capabilities"].get(capability) is not True):
                    _fail("制作准备源、支持域或原始租约锚点已变化")
                return candidate
            from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
            active_identity = _port_tasks_authoring_execution.active_identity
            try:
                expected_authoring = active_identity(record)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                _fail(str(exc))
            if state.get("authoringCleanup") is not None or state.get("authoringAbortEvidence") is not None:
                # Native actors are absent after cleanup; ordinary session
                # connected is correctly false. Release still checks status.
                return expected_authoring
        session = (await self.client.observe())["session"]
        expected = state.get("runtimeIdentity") if authoring is not None else binding["gateway"]
        if not session["connected"] or not same_gateway(expected, session):
            for field in ("gatewayId", "worldId", "egoId", "cameraId"):
                before = expected if field == "gatewayId" else expected["source"]
                now = session if field == "gatewayId" else session.get("source") or {}
                if before.get(field) != now.get(field):
                    _mismatch(field, before.get(field), now.get(field))
            _fail("gateway/source/sensor ownership differs from the immutable Run binding")
        clock = session["clock"]
        if require_fresh and (any(clock[key] is None for key in ("frame", "simulationTime", "ageMs")) or clock["ageMs"] > 1500):
            _fail("current gateway clock is missing or stale")
        if session["capabilities"].get(capability) is not True:
            _fail("gateway does not support " + capability)
        return session

    def _flat(self, record):
        binding = record["executionBinding"]
        scene, algorithm, gateway = (binding[key] for key in ("scene", "algorithm", "gateway"))
        resource = self._state(record).get("dynamicsResource")
        fault_hash = self._state(record).get("sensorFaultHash")
        traffic_hash = self._state(record).get("trafficPlanHash")
        overrides_hash = self._state(record).get("sensorOverridesHash")
        return {"runRecordId": record["id"], "runId": record["pendingRunId"],
            **({"authoringPlanHash": binding["authoringPlanHash"]} if binding.get("authoringPlanHash") else {}),
            **({"dynamicsResourceHash": content_hash(resource)} if resource else {}),
            **({"sensorFaultHash": fault_hash} if fault_hash else {}),
            **({"trafficPlanHash": traffic_hash} if traffic_hash else {}),
            **({"sensorOverridesHash": overrides_hash} if overrides_hash else {}),
            "scenarioVersionId": scene["versionId"], "sceneSnapshotHash": scene["snapshotHash"],
            "algorithmVersionId": algorithm["reference"], "algorithmSnapshotHash": algorithm["snapshotHash"],
            "gatewayId": gateway["gatewayId"], "source": copy.deepcopy(gateway["source"]),
            "sensors": copy.deepcopy(gateway["sensors"])}

    def _lease(self, value, record):
        if (not isinstance(value, dict) or not _uuid(value.get("leaseId"))
                or not _number(value.get("fence"), integer=True)
                or value.get("binding") != self._flat(record)
                or value.get("phase") not in {"LEASED", *TARGET_STATE.values(), "UNKNOWN"}
                or not _number(value.get("remainingMs"))):
            raise GatewayOutcomeUnknown()
        if record["executionBinding"].get("authoringPlan") is not None:
            from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
            identity = _port_tasks_authoring_execution.identity
            try:
                identity(value.get("runtimeIdentity"), allow_missing_ego=True)
                if type(value.get("sourceHandoffs")) is not list:
                    raise ValueError("missing authoring lease handoffs")
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise GatewayOutcomeUnknown() from exc
        return copy.deepcopy(value)

    def _admission(self, response, request, state):
        if (not isinstance(response, dict) or response.get("requestId") != request["requestId"]
                or response.get("status") not in {"pending", "succeeded", "rejected", "unknown"}):
            raise GatewayOutcomeUnknown()
        if response["status"] == "rejected":
            state["pending"] = None
            _fail("gateway admission rejected: " + str(response.get("code")))
        if response["status"] != "succeeded":
            raise GatewayOutcomeUnknown()
        return response

    async def _post(self, path, request, record):
        state = self._state(record)
        try:
            if self.checkpoint and request.get("action") not in ("advance", "step"):
                try:
                    self.checkpoint(record)
                except (OSError, TypeError, ValueError) as exc:
                    raise GatewayExecutionRejected("checkpoint_failed",
                        f"执行意图未持久化，未发送写请求。{type(exc).__name__}，系统错误 {getattr(exc, 'errno', None)}") from exc
            return await self.client.execute_request("POST", path, request)
        except GatewayOutcomeUnknown:
            raise
        except EngineGatewayError as exc:
            # An unsent POST or explicit pre-admission capacity refusal has
            # no receipt. A later GET failure must retain the write envelope.
            state["pending"] = None
            exc.request_id = request.get("requestId") or request.get("commandId")
            raise

    def _check_quarantined_owner(self, record, status):
        """A restarted gateway may expose only the old owner, not its session.

        This is evidence of an interrupted execution, never a lease that
        can be reconstructed into an authorized writer.
        """
        if not isinstance(status, dict) or status.get("unreconciledOwner") is None:
            return
        owner = status["unreconciledOwner"]
        if (status.get("enabled") is not False or status.get("inFlight") is not False
                or "lease" not in status or status["lease"] is not None or not isinstance(owner, dict)
                or not _uuid(owner.get("requestId")) or not _uuid(owner.get("leaseId"))
                or type(owner.get("fence")) is not int or owner["fence"] < 1):
            _fail("原网关持有记录不可核验，请人工核对，禁止重新发起控制")
        state = self._state(record)
        prior = state.get("lease")
        pending = state.get("pending") or {}
        if prior:
            for key in ("leaseId", "fence"):
                if prior[key] != owner[key] or type(prior[key]) is not type(owner[key]):
                    _mismatch(key, prior[key], owner[key])
        elif pending.get("kind") != "acquire" or pending["request"]["requestId"] != owner["requestId"]:
            _fail("无法确认原申请身份，禁止将隔离记录归入本次运行")
        expected, actual = content_hash(self._flat(record)), content_hash(owner.get("binding"))
        if expected != actual:
            _mismatch("binding", expected, actual)
        raise GatewayRecoveryBlocked("gateway_owner_quarantined",
            "原持有记录已隔离，网关无法证明原生恢复，请人工核查原世界、车辆参数与时钟，禁止重发")

    async def _status(self, record, *, reconciling=False):
        value = await self.client.execute_request("GET", PREFIX + "/status")
        if reconciling:
            self._check_quarantined_owner(record, value)
        if not isinstance(value, dict) or value.get("enabled") is not True or type(value.get("inFlight")) is not bool:
            raise GatewayOutcomeUnknown()
        current = self._state(record).get("lease")
        observed = value.get("lease") or {}
        if current and isinstance(observed, dict):
            for key in ("leaseId", "fence"):
                if current[key] != observed.get(key) or type(current[key]) is not type(observed.get(key)):
                    _mismatch(key, current[key], observed.get(key))
            if observed.get("binding") != self._flat(record):
                _mismatch("binding", content_hash(self._flat(record)), content_hash(observed.get("binding")))
        lease = self._lease(observed, record)
        state = self._state(record)
        state["lease"] = lease
        if (reconciling and current and not value["inFlight"] and lease["phase"] == "UNKNOWN"
                and state.get("authoringAbortEvidence") is None
                and lease.get("recoveryRequired") is True):
            # A worker may still finish after the HTTP deadline. Only a
            # completed worker with unknown native effects requires isolation.
            raise GatewayRecoveryBlocked("gateway_write_unresolved",
                "原生写入已结束但结果无法核验，请人工核查原车辆和时钟，禁止重发或释放")
        if _commands_confirm_lease(value):
            state["confirmedCommandLease"] = True
        return value

    async def admit_algorithm_loop(self, record, max_steps):
        state = self._state(record)
        if self._busy or state["pending"] is not None or state["lease"] is None:
            _fail("a confirmed idle world lease is required to run the algorithm continuously")
        self._busy = True
        try:
            status = await self._status(record)
        finally:
            self._busy = False
        lease = state["lease"]
        if (status["inFlight"] or lease["phase"] != "RUNNING" or lease["remainingMs"] <= 0
                or lease.get("invalidReason") is not None or lease.get("recoveryRequired") is not False
                or content_hash(lease["binding"]) != content_hash(self._flat(record))):
            _fail("the current world lease is not healthy and RUNNING")
        capacity = _loop_capacity(status)
        if capacity is None:
            if state.get("confirmedCommandLease") is True or _CAPACITY_FIELDS & status.keys():
                _fail("gateway did not provide valid command and receipt capacity counters")
        limit = algorithm_loop_limit(status)
        if max_steps > limit:
            _fail(f"the deployed gateway supports at most {limit} continuous algorithm steps")
        if capacity is not None and max_steps >= capacity[1]:
            _fail(f"gateway command or receipt budget allows {max(0, capacity[1] - 1)} more steps after reserving stop")
        return limit

    def _receipt(self, value, record, pending):
        if (not isinstance(value, dict) or value.get("commandId") != pending["command"]["commandId"]
                or value.get("runRecordId") != record["id"] or value.get("runId") != record["pendingRunId"]
                or value.get("status") not in {"pending", "succeeded", "unknown", "rejected"}):
            raise GatewayOutcomeUnknown()
        resource = self._state(record).get("dynamicsResource")
        if resource and pending["action"] in ("initialize", "stop"):
            rollback = (pending["action"] == "initialize" and value["status"] == "rejected"
                        and value.get("code") in ("dynamics_apply_rolled_back", "traffic_apply_rolled_back")
                        and isinstance(value.get("result"), dict)
                        and "dynamicsReceipt" in value["result"])
            if rollback or value["status"] == "succeeded":
                data = value.get("result")
                receipt = data.get("dynamicsReceipt") if isinstance(data, dict) else None
                phase = "rolled-back" if rollback else "applied" if pending["action"] == "initialize" else "restored"
                self._verify_mass_receipt(record, resource, receipt, phase)
        if value["status"] != "succeeded":
            return copy.deepcopy(value)
        result = value.get("result")
        if not isinstance(result, dict) or result.get("state") != TARGET_STATE[pending["action"]]:
            raise GatewayOutcomeUnknown()
        if not _number(result.get("frame"), integer=True) or not _number(result.get("simulationTime")):
            raise GatewayOutcomeUnknown()
        state = self._state(record)
        previous = state.get("clock")
        action = pending["action"]
        if record["executionBinding"].get("authoringPlan") is not None:
            self._authoring_receipt(record, value, pending)
        fields = {"initialize": "trafficPreparation", "step": "trafficFrame", "advance": "trafficFrame",
                  "stop": "trafficCleanup"}
        traffic_keys = set(result).intersection(fields.values())
        field = fields.get(action) if state.get("trafficPlanHash") else None
        if traffic_keys != ({field} if field else set()):
            raise GatewayOutcomeUnknown()
        if field:
            try:
                plan = run_traffic.bound_traffic_plan(record["simulationSnapshot"])
                if not plan or content_hash(plan) != state["trafficPlanHash"]:
                    raise ValueError("Traffic plan changed")
                if action == "initialize":
                    own = self._flat(record)["source"]["egoId"]
                    dyn_frames = len((result.get("dynamicsReceipt") or {}).get("preparationFrames") or [])
                    run_traffic.validate_preparation(plan, result[field], result["frame"], own, dyn_frames)
                elif action == "stop":
                    if result["frame"] != previous["frame"] or result["simulationTime"] != previous["simulationTime"]:
                        raise ValueError("Recovery ticks leaked into Run clock")
                    run_traffic.validate_cleanup(plan, state["trafficPreparation"], result[field], previous["frame"])
                else:
                    if result["frame"] != previous["frame"] + 1:
                        raise ValueError("Traffic clock gap")
                    step = (state.get("trafficFrame") or {}).get("step", 0) + 1
                    dyn = (state.get("dynamicsReceipts") or {}).get("initialize") or {}
                    run_traffic.validate_frame(plan, state["trafficPreparation"], result[field], step,
                                               result["frame"], len(dyn.get("preparationFrames") or []))
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                raise GatewayOutcomeUnknown() from error
        if resource and pending["action"] in ("initialize", "stop"):
            frames = result["dynamicsReceipt"]["preparationFrames"]
            if pending["action"] == "initialize":
                boundary, delta = frames[-1], 0
            else:
                boundary, delta = frames[0], 1
                if (not previous or result["frame"] != previous["frame"]
                        or abs(result["simulationTime"] - previous["simulationTime"]) > 1e-6):
                    raise GatewayOutcomeUnknown()
            expected = result["frame"] + delta
            if pending["action"] == "stop" and state.get("trafficPlanHash"):
                expected = result["trafficCleanup"]["frame"] + 1
                delta = expected - result["frame"]
            if (boundary["frame"] != expected
                    or abs(boundary["simulationTime"] - result["simulationTime"] - delta * .05) > 1e-6):
                raise GatewayOutcomeUnknown()
        if previous and (result["frame"] < previous["frame"] or result["simulationTime"] < previous["simulationTime"]
                or pending["action"] in {"step", "advance"} and (result["frame"] <= previous["frame"] or result["simulationTime"] <= previous["simulationTime"])):
            raise GatewayOutcomeUnknown()
        return copy.deepcopy(value)

    def _authoring_receipt(self, record, receipt, pending):
        from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
        validate_preparation = _port_tasks_authoring_execution.validate_preparation
        validate_cleanup = _port_tasks_authoring_execution.validate_cleanup
        validate_cleanup_handoff = _port_tasks_authoring_execution.validate_cleanup_handoff
        validate_frame = _port_tasks_authoring_execution.validate_frame
        active_identity = _port_tasks_authoring_execution.active_identity
        validate_abort_cleanup = _port_tasks_authoring_execution.validate_abort_cleanup
        state = self._state(record)
        result, action = receipt["result"], pending["action"]
        plan = record["executionBinding"]["authoringPlan"]
        try:
            if action != "stop" and receipt.get("completedAfterDeadline") is not False:
                raise ValueError("authoring native completion deadline is not confirmed")
            if action == "initialize":
                preparation = validate_preparation(plan, self._flat(record), pending["command"],
                    result.get("authoringPreparation"), result.get("sourceHandoffs"))
                if (result.get("runtimeIdentity") != preparation["runtimeIdentity"]
                        or any(result[key] != preparation[key] for key in ("frame", "simulationTime"))
                        or "cleanupHandoff" in result):
                    raise ValueError("authoring preparation identity or clock mismatch")
            else:
                preparation = state.get("authoringPreparation")
                if result.get("sourceHandoffs") != state["sourceHandoffs"]:
                    raise ValueError("original authoring handoff evidence changed")
                if action == "stop":
                    if preparation is None:
                        final = validate_abort_cleanup(plan, state["authoringAbortEvidence"], result.get("authoringCleanup"),
                                                       pending["command"], result.get("cleanupHandoff"))
                    else:
                        validate_cleanup(plan, preparation, result.get("authoringCleanup"))
                        final = validate_cleanup_handoff(result.get("cleanupHandoff"), self._flat(record),
                            pending["command"], active_identity(record))
                    if (result.get("runtimeIdentity") != final or preparation is not None and (
                            result["frame"] != state["clock"]["frame"] or result["simulationTime"] != state["clock"]["simulationTime"])):
                        raise ValueError("cleanup ticks leaked into the Run clock or final identity mismatch")
                else:
                    if result.get("runtimeIdentity") != active_identity(record) or "cleanupHandoff" in result:
                        raise ValueError("runtime identity changed without a handoff")
                    if action in ("step", "advance"):
                        previous = state["clock"]
                        if (result["frame"] != previous["frame"] + 1
                                or abs(result["simulationTime"] - previous["simulationTime"] - .05) > 1e-6):
                            raise ValueError("authoring clock gap")
                        validate_frame(plan, preparation, result.get("authoringFrame"), frame=result["frame"],
                            seconds=result["simulationTime"], step=(state.get("authoringFrame") or {}).get("step", 0) + 1,
                            previous_grip=(state.get("authoringFrame") or {}).get("roadGripFrame") or preparation.get("roadGripFrame"))
                    elif "authoringFrame" in result:
                        raise ValueError("unexpected authoring frame on a lifecycle-only action")
            allowed = ({"authoringPreparation"} if action == "initialize" else {"authoringCleanup"} if action == "stop"
                       else {"authoringFrame"} if action in ("step", "advance") else set())
            if set(result).intersection({"authoringPreparation", "authoringCleanup", "authoringFrame"}) != allowed:
                raise ValueError("authoring phase evidence mismatch")
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            raise GatewayOutcomeUnknown() from exc

    @staticmethod
    def _verify_mass_receipt(record, resource, receipt, phase):
        try:
            before = record["executionBinding"]["scene"]["snapshot"]["ego"]["physics"]["massKg"]
            applied = record.get("gatewayExecution", {}).get("dynamicsReceipts", {}).get("initialize")
            validate_receipt(resource, before, receipt, phase, applied=applied)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            raise GatewayOutcomeUnknown() from exc

    def _confirm(self, record, receipt, pending):
        state = self._state(record)
        state["lastReceipt"] = receipt
        if receipt["status"] in {"pending", "unknown"}:
            raise GatewayOutcomeUnknown()
        if (state.get("dynamicsResource") and pending["action"] in {"initialize", "stop"}
                and (receipt["status"] == "succeeded" or pending["action"] == "initialize"
                     and receipt.get("code") in ("dynamics_apply_rolled_back", "traffic_apply_rolled_back")
                     and "dynamicsReceipt" in (receipt.get("result") or {}))):
            state.setdefault("dynamicsReceipts", {})[pending["action"]] = copy.deepcopy(receipt["result"]["dynamicsReceipt"])
        if receipt["status"] == "rejected":
            if record["executionBinding"].get("authoringPlan") is not None and pending["action"] == "initialize":
                # A terminal provider rejection can still own a partially
                # prepared world. GET the same receipt/status before deciding
                # whether the original owner may run its explicit cleanup.
                raise GatewayOutcomeUnknown()
            state["pending"] = None
            if receipt.get("code") == "renew_receipt_exists" and state.get("guardedRenewal"):
                # The renew arrived between receipt lookup and stop admission.
                # The stop did not run. Reconcile the original envelope again.
                state["pending"] = state.pop("guardedRenewal")
                state.pop("reconcileRenewId", None)
                raise GatewayExecutionRejected("renew_receipt_exists", "续租已迟到，须核对原续租回执后再停止")
            preparation = (receipt.get("result") or {}).get("preparation")
            if isinstance(preparation, dict) and preparation.get("checks"):
                state["preparationFailure"] = copy.deepcopy(preparation)
                _fail(f"gateway rejected command: {receipt.get('code')}，准备核验失败 {preparation['checks']}")
            _fail("gateway rejected command: " + str(receipt.get("code")))
        for key in ("trafficPreparation", "trafficFrame", "trafficCleanup"):
            if key in receipt["result"]:
                state[key] = copy.deepcopy(receipt["result"][key])
        if record["executionBinding"].get("authoringPlan") is not None:
            for key in ("runtimeIdentity", "sourceHandoffs", "cleanupHandoff", "authoringPreparation", "authoringFrame", "authoringCleanup"):
                if key in receipt["result"]:
                    state[key] = copy.deepcopy(receipt["result"][key])
            if pending["action"] in ("initialize", "stop"):
                state["authoringInitializationCommand" if pending["action"] == "initialize" else "authoringStopCommand"] = copy.deepcopy(pending["command"])
        previous_clock = state["clock"]
        state["confirmedPhase"] = receipt["result"]["state"]
        state["clock"] = {"frame": receipt["result"]["frame"],
                          "simulationTime": receipt["result"]["simulationTime"]}
        state["confirmedAt"] = self.clock()
        state["pending"] = None
        return {"action": pending["action"], "receipt": receipt, "previousClock": previous_clock}

    async def _renew(self, record, *, renew=True, continuous=False, recovery_stop=False):
        state = self._state(record)
        status = await self._status(record)
        lease = state["lease"]
        state["leaseRemainingMs"] = lease["remainingMs"]
        if status["inFlight"]:
            _mismatch("inFlight", False, True)
        if recovery_stop and state.get("authoringAbortEvidence") is not None:
            from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
            validate_abort_evidence = _port_tasks_authoring_execution.validate_abort_evidence
            try:
                before = validate_abort_evidence(record["executionBinding"]["authoringPlan"], state["authoringAbortEvidence"],
                    record_id=record["id"], run_id=record["pendingRunId"])
                if (lease["phase"] not in ("UNKNOWN", "LEASED") or lease.get("runtimeIdentity") != before
                        or lease.get("sourceHandoffs") != state["sourceHandoffs"]):
                    raise ValueError("authoring abort owner changed")
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                _fail(str(exc))
            state.update(recoveryStop=True, recoveryOnly=True)
            return
        expired = lease["remainingMs"] <= 0 or lease.get("invalidReason") == "lease_expired"
        if recovery_stop and expired:
            # Original holder only: _status already verified leaseId/fence/
            # binding identity. Safe-stop/restore is allowed; driving and
            # renewal remain forbidden and the lease is never reacquired.
            if lease["phase"] not in {"READY", "RUNNING", "PAUSED"}:
                _fail("expired lease recovery requires an initialized execution phase")
            state["recoveryStop"] = True
            return
        if expired:
            raise GatewayExecutionRejected("lease_expired",
                f"原租约已过期，剩余 {lease['remainingMs']} ms，禁止恢复驾驶，请原持有者核验后安全停止")
        if lease.get("recoveryRequired") or lease.get("invalidReason"):
            _fail("gateway requires reconciliation before another command")
        if not renew:
            # Stop already has a valid lease and a reserved command receipt.
            # Requiring a new admission-ledger slot here could make that
            # emergency exit unreachable when normal renewal capacity is full.
            return
        if continuous and lease["remainingMs"] > CONTINUOUS_RENEWAL_MARGIN_MS:
            # The fresh gateway status already checked lease identity, phase
            # and recovery. The command still rechecks the fence and expiry.
            return
        ttl = AUTHORING_PREPARATION_LIMITS["leaseSeconds"] if record["executionBinding"].get("authoringPlan") is not None else 30.0
        request = {"requestId": _admission_id(), "leaseId": lease["leaseId"], "fence": lease["fence"], "ttl": ttl}
        state["pending"] = {"kind": "renew", "request": request}
        response = await self._post(PREFIX + "/lease/renew", request, record)
        self._admission(response, request, state)
        renewed = self._lease(response.get("lease"), record)
        if (renewed["leaseId"], renewed["fence"]) != (lease["leaseId"], lease["fence"]):
            raise GatewayOutcomeUnknown()
        state["lease"], state["pending"] = renewed, None

    async def keepalive(self, record):
        """Renew a READY lease before expiry so initialize->inspect->start
        cannot strand applied dynamics. Never revives an expired lease."""
        if self._busy:
            return False
        state = self._state(record)
        if state["pending"] is not None or state["lease"] is None or state.get("recoveryOnly"):
            return False
        self._busy = True
        try:
            await self._renew(record, renew=True)
            state["leaseRemainingMs"] = state["lease"]["remainingMs"]
            return True
        finally:
            self._busy = False

    def _lease_confirmation(self, record, receipt, command, elapsed):
        value = receipt.get("leaseConfirmation")
        fields = _LEASE_CONFIRMATION_FIELDS
        if record["executionBinding"].get("authoringPlan") is not None:
            fields = fields | {"runtimeIdentity", "sourceHandoffs"}
            if command["action"] == "stop":
                fields = fields | {"cleanupHandoff"}
        if (receipt.get("replayed") is not False or receipt.get("completedAfterDeadline") is not False
                or elapsed > COMMAND_DEADLINE_SEC or self.clock() > command["deadlineAt"]
                or not isinstance(value, dict) or set(value) != fields
                or value.get("invalidReason") is not None or value.get("recoveryRequired") is not False):
            raise GatewayOutcomeUnknown()
        lease = self._lease(value, record)
        if (lease["leaseId"] != command["leaseId"] or lease["fence"] != command["fence"]
                or lease["phase"] != TARGET_STATE[command["action"]] or lease["remainingMs"] <= 0
                or content_hash(lease["binding"]) != content_hash(command["binding"])):
            raise GatewayOutcomeUnknown()
        self._authoring_lease_result(record, lease, receipt)
        return lease

    def _command_envelope(self, record, action, payload, lease):
        budget = COMMAND_DEADLINE_SEC
        if record["executionBinding"].get("authoringPlan") is not None and action in ("initialize", "stop"):
            budget = AUTHORING_PREPARATION_LIMITS["initializeSeconds" if action == "initialize" else "stopSeconds"]
        return {"commandId": str(uuid.uuid4()), "leaseId": lease["leaseId"], "fence": lease["fence"],
            "binding": self._flat(record), "action": action, "expectedState": lease["phase"],
            "deadlineAt": self.clock() + budget, "payload": payload}

    @staticmethod
    def _authoring_lease_result(record, lease, receipt):
        if record["executionBinding"].get("authoringPlan") is not None and receipt["status"] == "succeeded":
            result = receipt["result"]
            keys = {"runtimeIdentity", "sourceHandoffs"} | ({"cleanupHandoff"} if "cleanupHandoff" in result else set())
            if any(lease.get(key) != result.get(key) for key in keys):
                raise GatewayOutcomeUnknown()

    async def _command(self, record, action, payload, timing, *, continuous):
        state = self._state(record)
        command = self._command_envelope(record, action, copy.deepcopy(payload), state["lease"])
        pending = {"kind": "command", "action": action, "command": command,
                   "fingerprint": content_hash(command)}
        state["pending"] = pending
        started = time.perf_counter()
        response = await self._post(PREFIX + "/command", command, record)
        elapsed = time.perf_counter() - started
        if timing is not None:
            timing["commandMs"] = round(elapsed * 1000, 3)
        receipt = self._receipt(response, record, pending)
        started = time.perf_counter()
        # Profiling a brake trial must not change its post-command lease verification.
        if continuous and state.get("confirmedCommandLease") is True and receipt["status"] == "succeeded":
            state["lease"] = self._lease_confirmation(record, receipt, command, elapsed)
        else:
            # Legacy gateways and other actions use a separate lease read.
            status = await self._status(record)
            self._authoring_lease_result(record, state["lease"], receipt)
            invalid = state["lease"].get("invalidReason")
            if receipt["status"] == "succeeded" and (status["inFlight"]
                    or invalid not in (None, "lease_expired" if action == "stop" else None)
                    or state["lease"]["phase"] != TARGET_STATE[action]):
                raise GatewayOutcomeUnknown()
        if timing is not None:
            timing["confirmationMs"] = round((time.perf_counter() - started) * 1000, 3)
        result = self._confirm(record, receipt, pending)
        if timing is not None:
            result["adapterTimingMs"] = timing
        return result

    async def perform(self, record, action, payload=None, *, continuous=False):
        if self._busy:
            _fail("one explicit execution action is in flight; no action was queued")
        self._busy = True
        state = self._state(record)
        try:
            if state["pending"] is not None:
                raise GatewayOutcomeUnknown()
            if state.get("recoveryOnly") and action != "stop":
                _fail("原租约已锁定为仅恢复，禁止重新取得驾驶权限")
            if continuous and (action != "advance" or payload not in (None, {})):
                _fail("continuous mode accepts only bound algorithm advances")
            brake = action in ("advance", "stop") and (record.get("brakeLoop") or {}).get("state") == "running"
            timing = {} if continuous or brake else None
            if action in {"step", "advance"}:
                payload = _control_payload(payload)
            elif payload not in (None, {}):
                _fail("lifecycle actions do not accept arbitrary payload overrides")
            capability = "pause" if action in {"pause", "resume"} else "synchronousStep" if action in {"step", "advance"} else "runLifecycle"
            # An initialized external-step world intentionally keeps its last
            # frame while paused. Its native provider verifies actual clock
            # and ownership for each write; telemetry frame age is not a lease.
            started = time.perf_counter()
            await self._current(record, capability=capability, require_fresh=action == "initialize")
            if timing is not None:
                timing["observationMs"] = round((time.perf_counter() - started) * 1000, 3)
            if action == "initialize":
                binding = record["executionBinding"]
                authored = binding.get("authoringPlan") is not None
                payload = {"mode": "bind-existing", "snapshot": binding["scene"]["snapshot"],
                    "snapshotHash": binding["scene"]["snapshotHash"],
                    "algorithmSnapshot": binding["algorithm"]["snapshot"], "controlPolicy": "external-step"}
                authoring_raw = None
                if authored:
                    from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
                    canonical = _port_tasks_authoring_execution.canonical
                    plan_hash = _port_tasks_authoring_execution.plan_hash
                    if self.authoring_inputs is None:
                        _fail("制作原件权威读取未接入，禁止准备")
                    plan, road_raw = await asyncio.to_thread(self.authoring_inputs, record)
                    if plan != binding["authoringPlan"] or plan_hash(plan) != binding["authoringPlanHash"]:
                        _fail("制作原件与冻结计划不一致")
                    authoring_raw = canonical(plan), road_raw
                    payload = {"mode": "authoring-plan", "planHash": binding["authoringPlanHash"],
                               "snapshotHash": binding["scene"]["snapshotHash"],
                               "algorithmSnapshot": binding["algorithm"]["snapshot"], "controlPolicy": "external-step"}
                if "simulationSnapshot" in record and not authored:
                    try:
                        resource = dynamics_resource(record["simulationSnapshot"])
                    except (ValueError, KeyError, TypeError, AttributeError) as exc:
                        _fail("invalid frozen dynamics binding: " + str(exc))
                    if state["lease"] and resource != state.get("dynamicsResource"):
                        _fail("dynamics resource changed since lease acquisition")
                    if resource:
                        payload["dynamicsResource"] = state["dynamicsResource"] = copy.deepcopy(resource)
                        payload["dynamicsPreparation"] = "owned-braked-frames/v1"
                    else:
                        state.pop("dynamicsResource", None)
                    try:
                        plan = run_traffic.bound_traffic_plan(record["simulationSnapshot"])
                    except (KeyError, ValueError, TypeError, AttributeError) as exc:
                        _fail("invalid traffic plan: " + str(exc))
                    if plan is not None:
                        if state["lease"] and state.get("trafficPlanHash") != content_hash(plan):
                            _fail("traffic plan changed since lease acquisition")
                        state["trafficPlanHash"] = content_hash(plan)
                        payload["trafficPlan"] = copy.deepcopy(plan)
                    elif state.get("trafficPlanHash"):
                        _fail("traffic plan missing after lease acquisition")
                    fault = record["simulationSnapshot"]["components"]["faults"]
                    if fault["value"] is not None:
                        algorithm = binding["algorithm"]["snapshot"]
                        if (os.environ.get("AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS") != "1" or not is_sensor_rest(algorithm)
                                or content_hash(fault["value"]) != fault["sha256"]
                                or state["lease"] and state.get("sensorFaultHash") != fault["sha256"]):
                            _fail("fault injection requires a matching isolated sensor REST Run")
                        try:
                            validate_fault_plan(fault["value"], algorithm["params"]["sensors"])
                        except (KeyError, ValueError, TypeError) as exc:
                            _fail("invalid sensor fault: " + str(exc))
                        state["sensorFaultHash"] = fault["sha256"]
                        payload["sensorFault"] = copy.deepcopy(fault["value"])
                    elif state.get("sensorFaultHash"):
                        _fail("sensor fault plan changed since lease acquisition")
                    sensors_component = record["simulationSnapshot"]["components"]["sensors"]["value"]
                    overrides = sensors_component.get("overrides") if isinstance(sensors_component, dict) else None
                    if overrides is not None:
                        from modules.platform.modules.resource_library.contracts.sensor_override_contract import overrides_hash as _overrides_hash
                        digest = _overrides_hash(overrides)
                        if state["lease"] and state.get("sensorOverridesHash") != digest:
                            _fail("sensor overrides changed since lease acquisition")
                        state["sensorOverridesHash"] = digest
                        payload["sensorOverrides"] = copy.deepcopy(overrides)
                    elif state.get("sensorOverridesHash"):
                        _fail("sensor overrides missing after lease acquisition")
                if state["lease"] is None:
                    record.setdefault("pendingRunId", str(uuid.uuid4()))
                    # The immutable scene and embedded module travel together. Reserve
                    # the maximum legal fence and wire width of a finite JSON float
                    # before acquiring the world, using the client's exact encoder.
                    admission = self._command_envelope(record, action, payload, {
                        "leaseId": str(uuid.UUID(int=0)), "fence": MAX_SAFE_INTEGER, "phase": "LEASED"})
                    admission["deadlineAt"] = 1.7976931348623157e308
                    encode_execution_body(admission)
                    request = {"requestId": _admission_id(), "binding": self._flat(record),
                               "ttl": AUTHORING_PREPARATION_LIMITS["leaseSeconds"] if authored else 30.0}
                    state["pending"] = {"kind": "acquire", "request": request}
                    response = await self._post(PREFIX + "/lease", request, record)
                    self._admission(response, request, state)
                    state["lease"] = self._lease(response.get("lease"), record)
                    if state["lease"]["phase"] != "LEASED":
                        raise GatewayOutcomeUnknown()
                    state["pending"] = None
                else:
                    status = await self._status(record)
                    if status["inFlight"] or state["lease"]["phase"] != "LEASED" or state["lease"]["remainingMs"] <= 0:
                        _fail("only a reconciled unexpired LEASED session can resume explicit initialization")
                if authored:
                    lease = state["lease"]
                    await self.client.stage_authoring_input(lease["leaseId"], lease["fence"],
                        binding["authoringPlanHash"], "plan", authoring_raw[0])
                    await self.client.stage_authoring_input(lease["leaseId"], lease["fence"],
                        binding["authoringPlan"]["road"]["fileSha256"], "road", authoring_raw[1])
            elif action == "stop" and state.get("confirmedPhase") == "STOPPED" and state["lease"] is not None:
                # Idempotent recovery retry: restoration already confirmed.
                return {"action": "stop", "idempotent": True,
                        "receipt": state.get("lastReceipt"), "previousClock": state.get("clock")}
            else:
                if state["lease"] is None:
                    _fail("no initialized world lease exists")
                started = time.perf_counter()
                await self._renew(record, renew=action != "stop", continuous=action in ("advance", "step"),
                                  recovery_stop=action == "stop")
                if action == "stop" and state.get("reconcileRenewId"):
                    # Only the gateway can exclude a late arrival under the same lock as stop.
                    payload = {"reconcileRenewId": state["reconcileRenewId"]}
                if timing is not None:
                    timing["leaseMs"] = round((time.perf_counter() - started) * 1000, 3)
            result = await self._command(record, action, payload or {}, timing, continuous=continuous)
            if brake and action == "advance":
                add_brake_provider_timing(timing, result["receipt"]["result"].get("providerTimingMs"))
            return result
        except GatewayOutcomeUnknown:
            raise
        except GatewayExecutionRejected:
            raise
        except EngineGatewayError:
            if state["pending"] is not None:
                raise GatewayOutcomeUnknown() from None
            raise
        except asyncio.CancelledError:
            if state["pending"] is not None:
                raise GatewayOutcomeUnknown() from None
            raise
        finally:
            self._busy = False

    async def release(self, record):
        if self._busy:
            _fail("one execution action is in flight")
        self._busy = True
        state = self._state(record)
        try:
            if state["pending"] is not None:
                raise GatewayOutcomeUnknown()
            await self._current(record, require_fresh=False)
            status = await self._status(record)
            lease = state["lease"]
            if status["inFlight"] or lease["phase"] not in {"LEASED", "STOPPED"}:
                _fail("running or unknown execution cannot release world ownership")
            if record["executionBinding"].get("authoringPlan") is not None:
                from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
                active_identity = _port_tasks_authoring_execution.active_identity
                if state.get("authoringCleanup") is not None:
                    if (lease["phase"] != "STOPPED" or lease.get("runtimeIdentity") != active_identity(record)
                            or lease.get("sourceHandoffs") != state.get("sourceHandoffs")
                            or lease.get("cleanupHandoff") != state.get("cleanupHandoff")):
                        _fail("authoring cleanup proof no longer matches the original idle lease")
                elif (lease["phase"] != "LEASED" or lease.get("sourceHandoffs") != []
                        or lease.get("runtimeIdentity") != {key: self._flat(record)[key] for key in ("gatewayId", "source", "sensors")}):
                    _fail("authoring world cannot release without confirmed cleanup")
            request = {"requestId": _admission_id(), "leaseId": lease["leaseId"], "fence": lease["fence"]}
            state["pending"] = {"kind": "release", "request": request}
            response = await self._post(PREFIX + "/lease/release", request, record)
            self._admission(response, request, state)
            self._released(response, request)
            await self._release_status(record)
            state["lease"], state["pending"] = None, None
            return {"action": "release"}
        except GatewayOutcomeUnknown:
            raise
        except EngineGatewayError:
            if state["pending"] is not None:
                raise GatewayOutcomeUnknown() from None
            raise
        finally:
            self._busy = False

    @staticmethod
    def _released(response, request):
        if (not isinstance(response, dict) or response.get("requestId") != request["requestId"]
                or response.get("status") != "succeeded" or response.get("lease") is not None):
            raise GatewayOutcomeUnknown()

    async def _release_status(self, record):
        status = await self.client.execute_request("GET", PREFIX + "/status")
        if (not isinstance(status, dict) or status.get("enabled") is not True
                or status.get("lease") is not None or status.get("inFlight") is not False):
            raise GatewayOutcomeUnknown()

    async def reconcile(self, record):
        if self._busy:
            _fail("an action is in flight; reconciliation was not queued")
        self._busy = True
        state = self._state(record)
        try:
            pending = state["pending"]
            try:
                authoring_pending = (record["executionBinding"].get("authoringPlan") is not None
                    and pending is not None and pending.get("kind") == "command" and pending.get("action") in ("initialize", "stop"))
                if not authoring_pending:
                    await self._current(record, require_fresh=False)
            except EngineGatewayError:
                # The new gateway cannot advertise the old live session. Its
                # status may still prove that the prior owner is quarantined.
                if enabled() and (state["lease"] or pending):
                    observed = await self.client.execute_request("GET", PREFIX + "/status")
                    self._check_quarantined_owner(record, observed)
                raise
            if pending is None:
                status = await self._status(record, reconciling=True)
                if status["inFlight"]:
                    _mismatch("inFlight", False, True)
                step = status.get("lastCommittedStep")
                if state.get("recoveryOnly") and step is not None:
                    if (not isinstance(step, dict) or not _uuid(step.get("commandId"))
                            or step.get("action") not in ("advance", "step")
                            or TARGET_STATE[step["action"]] != state["lease"]["phase"]):
                        raise GatewayOutcomeUnknown()
                    if step["commandId"] != (state.get("lastReceipt") or {}).get("commandId"):
                        # No synthetic intermediate frames. Only recover the
                        # last confirmed business clock for a guarded stop.
                        raw = await self.client.execute_request("GET", PREFIX + "/receipt/" + step["commandId"])
                        committed = {"action": step["action"], "command": step}
                        receipt = self._receipt(raw, record, committed)
                        if receipt["status"] != "succeeded":
                            raise GatewayOutcomeUnknown()
                        self._confirm(record, receipt, committed)
                return {"action": None, "status": status}
            if pending["kind"] in {"acquire", "renew", "release"}:
                request_id = pending["request"]["requestId"]
                try:
                    response = await self.client.execute_request("GET", PREFIX + "/lease-request/" + request_id)
                except EngineGatewayError as exc:
                    if exc.reason != "receipt_not_found" or pending["kind"] != "renew":
                        raise
                    status = await self._status(record, reconciling=True)
                    if status["inFlight"]:
                        _mismatch("inFlight", False, True)
                    if "renewalHighWater" not in status:
                        _fail("网关不支持受限停止屏障，请人工核对请求和租约，禁止重发")
                    for key in ("leaseId", "fence"):
                        if pending["request"][key] != state["lease"][key]:
                            _mismatch(key, pending["request"][key], state["lease"][key])
                    # No execution conclusion from GET alone. Preserve the ID for atomic stop.
                    state.update(reconcileRenewId=request_id, guardedRenewal=pending, recoveryOnly=True, pending=None)
                    return {"action": None, "status": "receipt_not_found", "nextAction": "guarded-stop"}
                self._admission(response, pending["request"], state)
                if pending["kind"] == "release":
                    self._released(response, pending["request"])
                    await self._release_status(record)
                    state["lease"], state["pending"] = None, None
                    return {"action": "release"}
                accepted = self._lease(response.get("lease"), record)
                if pending["kind"] == "renew":
                    for key in ("leaseId", "fence"):
                        if accepted[key] != pending["request"][key] or accepted[key] != state["lease"][key]:
                            _mismatch(key, pending["request"][key], accepted[key])
                    state["recoveryOnly"] = True
                state["lease"] = accepted
                if (await self._status(record, reconciling=True))["inFlight"]:
                    _mismatch("inFlight", False, True)
                state["pending"] = None
                return {"action": None, "status": "lease_confirmed", "nextAction": "initialize-command" if pending["kind"] == "acquire" else "resubmit-explicit-action"}
            response = await self.client.execute_request("GET", PREFIX + "/receipt/" + pending["command"]["commandId"])
            receipt = self._receipt(response, record, pending)
            initial_abort = (record["executionBinding"].get("authoringPlan") is not None and pending["action"] == "initialize"
                             and receipt["status"] in ("unknown", "rejected"))
            status = await self._status(record, reconciling=not initial_abort)
            if initial_abort and not status["inFlight"]:
                from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
                validate_abort_evidence = _port_tasks_authoring_execution.validate_abort_evidence
                evidence = {"initializationCommand": copy.deepcopy(pending["command"]),
                            "terminalReceipt": copy.deepcopy(receipt), "status": copy.deepcopy(status)}
                try:
                    before = validate_abort_evidence(record["executionBinding"]["authoringPlan"], evidence,
                        record_id=record["id"], run_id=record["pendingRunId"])
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise GatewayOutcomeUnknown() from exc
                no_writes = (status["lease"].get("preparationNoWritesConfirmed") is True
                    and receipt["status"] == "rejected" and status["lease"]["phase"] == "LEASED"
                    and status["lease"]["sourceHandoffs"] == []
                    and before == {key: self._flat(record)[key] for key in ("gatewayId", "source", "sensors")})
                next_action = "authoring-release" if no_writes else "authoring-abort-stop"
                state.update(authoringAbortEvidence=evidence, runtimeIdentity=before,
                             sourceHandoffs=copy.deepcopy(status["lease"]["sourceHandoffs"]),
                             recoveryOnly=True, pending=None, lastReceipt=receipt, authoringAbortNextAction=next_action)
                return {"action": None, "status": next_action + "-required", "nextAction": next_action}
            self._authoring_lease_result(record, state["lease"], receipt)
            if receipt["status"] == "succeeded" and (status["inFlight"]
                    or state["lease"].get("invalidReason") not in (None, "lease_expired" if pending["action"] == "stop" else None)
                    or state["lease"]["phase"] != TARGET_STATE[pending["action"]]):
                raise GatewayOutcomeUnknown()
            return self._confirm(record, receipt, pending)
        finally:
            self._busy = False
