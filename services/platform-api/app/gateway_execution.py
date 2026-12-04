"""Explicit platform-to-gateway lifecycle adapter, disabled unless opted in.

This adapter owns no CARLA objects and runs no timer/tick loop. Every phase is
confirmed by an identity-checked gateway receipt; unknown writes only reconcile.
"""
from __future__ import annotations

import asyncio
import copy
import math
import os
import time
import uuid

from .engine_gateway import EngineGatewayError, GatewayOutcomeUnknown, MAX_SAFE_INTEGER, encode_execution_body
from .execution_preflight import content_hash, same_gateway


PREFIX = "/api/engine/execution"
TARGET_STATE = {"initialize": "READY", "start": "RUNNING", "pause": "PAUSED",
                "resume": "RUNNING", "step": "PAUSED", "advance": "RUNNING", "stop": "STOPPED"}


class GatewayExecutionRejected(EngineGatewayError):
    pass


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
    def __init__(self, client, *, wall_clock=time.time):
        self.client, self.clock = client, wall_clock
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
        session = (await self.client.observe())["session"]
        if not session["connected"] or not same_gateway(binding["gateway"], session):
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
        return {"runRecordId": record["id"], "runId": record["pendingRunId"],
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

    async def _post(self, path, request, state):
        try:
            return await self.client.execute_request("POST", path, request)
        except GatewayOutcomeUnknown:
            raise
        except EngineGatewayError:
            # Only the immediately failed POST can prove it was not sent.
            # A later GET failure must retain the preceding write envelope.
            state["pending"] = None
            raise

    async def _status(self, record):
        value = await self.client.execute_request("GET", PREFIX + "/status")
        if not isinstance(value, dict) or value.get("enabled") is not True or type(value.get("inFlight")) is not bool:
            raise GatewayOutcomeUnknown()
        lease = self._lease(value.get("lease"), record)
        current = self._state(record).get("lease")
        if current and (lease["leaseId"] != current["leaseId"] or lease["fence"] != current["fence"]):
            raise GatewayOutcomeUnknown()
        self._state(record)["lease"] = lease
        return value

    def _receipt(self, value, record, pending):
        if (not isinstance(value, dict) or value.get("commandId") != pending["command"]["commandId"]
                or value.get("runRecordId") != record["id"] or value.get("runId") != record["pendingRunId"]
                or value.get("status") not in {"pending", "succeeded", "unknown", "rejected"}):
            raise GatewayOutcomeUnknown()
        if value["status"] != "succeeded":
            return copy.deepcopy(value)
        result = value.get("result")
        if not isinstance(result, dict) or result.get("state") != TARGET_STATE[pending["action"]]:
            raise GatewayOutcomeUnknown()
        if not _number(result.get("frame"), integer=True) or not _number(result.get("simulationTime")):
            raise GatewayOutcomeUnknown()
        previous = self._state(record).get("clock")
        if previous and (result["frame"] < previous["frame"] or result["simulationTime"] < previous["simulationTime"]
                or pending["action"] in {"step", "advance"} and (result["frame"] <= previous["frame"] or result["simulationTime"] <= previous["simulationTime"])):
            raise GatewayOutcomeUnknown()
        return copy.deepcopy(value)

    def _confirm(self, record, receipt, pending):
        state = self._state(record)
        state["lastReceipt"] = receipt
        if receipt["status"] in {"pending", "unknown"}:
            raise GatewayOutcomeUnknown()
        if receipt["status"] == "rejected":
            state["pending"] = None
            _fail("gateway rejected command: " + str(receipt.get("code")))
        state["confirmedPhase"] = receipt["result"]["state"]
        state["clock"] = {"frame": receipt["result"]["frame"],
                          "simulationTime": receipt["result"]["simulationTime"]}
        state["confirmedAt"] = self.clock()
        state["pending"] = None
        return {"action": pending["action"], "receipt": receipt}

    async def _renew(self, record, *, renew=True):
        state = self._state(record)
        status = await self._status(record)
        lease = state["lease"]
        if status["inFlight"] or lease.get("recoveryRequired") or lease.get("invalidReason"):
            _fail("gateway requires reconciliation before another command")
        if lease["remainingMs"] <= 0:
            _fail("world lease expired; it cannot be silently reacquired")
        if not renew:
            # Stop already has a valid lease and a reserved command receipt.
            # Requiring a new admission-ledger slot here could make that
            # emergency exit unreachable when normal renewal capacity is full.
            return
        request = {"requestId": str(uuid.uuid4()), "leaseId": lease["leaseId"], "fence": lease["fence"], "ttl": 30.0}
        state["pending"] = {"kind": "renew", "request": request}
        response = await self._post(PREFIX + "/lease/renew", request, state)
        self._admission(response, request, state)
        renewed = self._lease(response.get("lease"), record)
        if (renewed["leaseId"], renewed["fence"]) != (lease["leaseId"], lease["fence"]):
            raise GatewayOutcomeUnknown()
        state["lease"], state["pending"] = renewed, None

    def _command_envelope(self, record, action, payload, lease):
        return {"commandId": str(uuid.uuid4()), "leaseId": lease["leaseId"], "fence": lease["fence"],
            "binding": self._flat(record), "action": action, "expectedState": lease["phase"],
            "deadlineAt": self.clock() + 1.5, "payload": payload}

    async def _command(self, record, action, payload):
        state = self._state(record)
        command = self._command_envelope(record, action, copy.deepcopy(payload), state["lease"])
        pending = {"kind": "command", "action": action, "command": command,
                   "fingerprint": content_hash(command)}
        state["pending"] = pending
        response = await self._post(PREFIX + "/command", command, state)
        receipt = self._receipt(response, record, pending)
        # Receipt has no source/fence fields: confirm the lease independently
        # before trusting it as this Run's current world-owner transition.
        status = await self._status(record)
        if receipt["status"] == "succeeded" and (status["inFlight"] or state["lease"].get("invalidReason")
                or state["lease"]["phase"] != TARGET_STATE[action]):
            raise GatewayOutcomeUnknown()
        return self._confirm(record, receipt, pending)

    async def perform(self, record, action, payload=None):
        if self._busy:
            _fail("one explicit execution action is in flight; no action was queued")
        self._busy = True
        state = self._state(record)
        try:
            if state["pending"] is not None:
                raise GatewayOutcomeUnknown()
            if action in {"step", "advance"}:
                payload = _control_payload(payload)
            elif payload not in (None, {}):
                _fail("lifecycle actions do not accept arbitrary payload overrides")
            capability = "pause" if action in {"pause", "resume"} else "synchronousStep" if action in {"step", "advance"} else "runLifecycle"
            # An initialized external-step world intentionally keeps its last
            # frame while paused. Its native provider verifies actual clock
            # and ownership for each write; telemetry frame age is not a lease.
            await self._current(record, capability=capability, require_fresh=action == "initialize")
            if action == "initialize":
                binding = record["executionBinding"]
                payload = {"mode": "bind-existing", "snapshot": binding["scene"]["snapshot"],
                    "snapshotHash": binding["scene"]["snapshotHash"],
                    "algorithmSnapshot": binding["algorithm"]["snapshot"], "controlPolicy": "external-step"}
                if state["lease"] is None:
                    record.setdefault("pendingRunId", str(uuid.uuid4()))
                    # The immutable scene and embedded module travel together. Reserve
                    # the maximum legal fence and wire width of a finite JSON float
                    # before acquiring the world, using the client's exact encoder.
                    admission = self._command_envelope(record, action, payload, {
                        "leaseId": str(uuid.UUID(int=0)), "fence": MAX_SAFE_INTEGER, "phase": "LEASED"})
                    admission["deadlineAt"] = 1.7976931348623157e308
                    encode_execution_body(admission)
                    request = {"requestId": str(uuid.uuid4()), "binding": self._flat(record), "ttl": 30.0}
                    state["pending"] = {"kind": "acquire", "request": request}
                    response = await self._post(PREFIX + "/lease", request, state)
                    self._admission(response, request, state)
                    state["lease"] = self._lease(response.get("lease"), record)
                    if state["lease"]["phase"] != "LEASED":
                        raise GatewayOutcomeUnknown()
                    state["pending"] = None
                else:
                    status = await self._status(record)
                    if status["inFlight"] or state["lease"]["phase"] != "LEASED" or state["lease"]["remainingMs"] <= 0:
                        _fail("only a reconciled unexpired LEASED session can resume explicit initialization")
            else:
                if state["lease"] is None:
                    _fail("no initialized world lease exists")
                await self._renew(record, renew=action != "stop")
            return await self._command(record, action, payload or {})
        except GatewayOutcomeUnknown:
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
            request = {"requestId": str(uuid.uuid4()), "leaseId": lease["leaseId"], "fence": lease["fence"]}
            state["pending"] = {"kind": "release", "request": request}
            response = await self._post(PREFIX + "/lease/release", request, state)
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
            if pending is None:
                return {"action": None, "status": await self._status(record)}
            await self._current(record, require_fresh=False)
            if pending["kind"] in {"acquire", "renew", "release"}:
                request_id = pending["request"]["requestId"]
                response = await self.client.execute_request("GET", PREFIX + "/lease-request/" + request_id)
                self._admission(response, pending["request"], state)
                if pending["kind"] == "release":
                    self._released(response, pending["request"])
                    await self._release_status(record)
                    state["lease"], state["pending"] = None, None
                    return {"action": "release"}
                state["lease"] = self._lease(response.get("lease"), record)
                await self._status(record)
                state["pending"] = None
                return {"action": None, "status": "lease_confirmed", "nextAction": "initialize-command" if pending["kind"] == "acquire" else "resubmit-explicit-action"}
            response = await self.client.execute_request("GET", PREFIX + "/receipt/" + pending["command"]["commandId"])
            receipt = self._receipt(response, record, pending)
            status = await self._status(record)
            if receipt["status"] == "succeeded" and (status["inFlight"] or state["lease"].get("invalidReason")
                    or state["lease"]["phase"] != TARGET_STATE[pending["action"]]):
                raise GatewayOutcomeUnknown()
            return self._confirm(record, receipt, pending)
        finally:
            self._busy = False
