"""R02 execution core: lease/receipts, never a second business Run.

The platform maps its candidate scene.versionId/snapshotHash, algorithm.reference/
snapshotHash and gateway identity to the flat binding below, supplying its own
runRecordId/runId. The explicitly enabled execution service installs this core.
Providers are trusted synchronous adapters and MUST call guard immediately before
each actual world write; blocking native calls cannot be cancelled by a waiter.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import Future
from copy import deepcopy
import hashlib
import json
import logging
import math
import re
import threading
import time
from typing import Callable, Protocol
import uuid

from .engine_session import JS_SAFE_INTEGER, UINT64_MAX
from .serial_worker import SerialWorker


class ExecutionError(RuntimeError):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.status = code, status


class ExecutionNotApplied(ExecutionError):
    """Trusted provider proved it rejected the operation before any write."""


class ExecutionRolledBack(ExecutionError):
    """An initialization write was compensated and the original state was read back."""
    def __init__(self, receipt, *, traffic=False, dynamics_receipt=None):
        self.key = "trafficCleanup" if traffic else "dynamicsReceipt"
        super().__init__("traffic_apply_rolled_back" if traffic else "dynamics_apply_rolled_back",
                         "Native configuration and world settings restored after initialization failure")
        self.receipt = receipt
        self.dynamics_receipt = dynamics_receipt


class RuntimeProvider(Protocol):
    def capabilities(self) -> dict: ...
    def execute(self, *, binding: dict, action: str, payload: dict, guard: Callable[[], None]) -> dict: ...


class UnsupportedRuntimeProvider:
    def capabilities(self):
        return {"runLifecycle": False, "pause": False, "synchronousStep": False}

    def execute(self, **kwargs):
        raise ExecutionError("unsupported", "Production execution provider is not installed", 501)


TRANSITIONS = {"initialize": ({"LEASED"}, "READY", "runLifecycle"),
    "start": ({"READY"}, "RUNNING", "runLifecycle"),
    "pause": ({"RUNNING"}, "PAUSED", "pause"), "resume": ({"PAUSED"}, "RUNNING", "pause"),
    "step": ({"PAUSED"}, "PAUSED", "synchronousStep"),
    "advance": ({"RUNNING"}, "RUNNING", "synchronousStep"),
    "stop": ({"READY", "RUNNING", "PAUSED"}, "STOPPED", "runLifecycle")}
BINDING_KEYS = {"runRecordId", "runId", "scenarioVersionId", "sceneSnapshotHash",
    "algorithmVersionId", "algorithmSnapshotHash", "gatewayId", "source", "sensors"}


def _fail(code, message, status=409):
    raise ExecutionError(code, message, status)


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _id(value, nullable=False):
    return (nullable and value is None) or (type(value) is int and 0 <= value <= JS_SAFE_INTEGER)


def _text(value):
    return isinstance(value, str) and 0 < len(value) <= 256


def _canonical(value):
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(encoded) <= 65536:
            return encoded
    except (TypeError, ValueError, RecursionError):
        pass
    _fail("invalid_request", "Request must be bounded finite JSON", 400)


def _identity(gateway_id, source, sensors, *, allow_missing_ego=False):
    try:
        if not isinstance(gateway_id, str) or str(uuid.UUID(gateway_id)) != gateway_id:
            raise ValueError
        if not isinstance(source, dict) or set(source) != {"worldId", "egoId", "cameraId"}:
            raise ValueError
        world = source["worldId"]
        if (not isinstance(world, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", world)
                or int(world) > UINT64_MAX or not _id(source["egoId"], allow_missing_ego)
                or not _id(source["cameraId"], True)):
            raise ValueError
        if not isinstance(sensors, list) or len(sensors) > 32:
            raise ValueError
        identities, kinds = [], set()
        for row in sensors:
            if not isinstance(row, dict) or not {"kind", "sensorId", "parentId", "generation"}.issubset(row):
                raise ValueError
            kind = row["kind"]
            if not _text(kind) or kind in kinds or not all(_id(row[key], True) for key in ("sensorId", "parentId", "generation")):
                raise ValueError
            if row["sensorId"] is not None and (row["parentId"] != source["egoId"] or row["generation"] is None):
                raise ValueError
            if kind == "camera" and row["sensorId"] is not None and row["sensorId"] != source["cameraId"]:
                raise ValueError
            kinds.add(kind)
            identities.append({key: row[key] for key in ("kind", "sensorId", "parentId", "generation")})
        return {"gatewayId": gateway_id, "source": deepcopy(source),
                "sensors": sorted(identities, key=lambda row: row["kind"])}
    except (ValueError, TypeError, AttributeError):
        _fail("invalid_identity", "Expected UUID gateway, uint64 world and safe sensor identities", 400)


def _binding(value):
    if (not isinstance(value, dict) or not BINDING_KEYS <= value.keys()
            or set(value) - BINDING_KEYS - {"dynamicsResourceHash", "sensorFaultHash", "trafficPlanHash", "sensorOverridesHash"}):
        _fail("invalid_binding", "Complete platform-owned Run/version/hash binding is required", 400)
    for key in ("runRecordId", "runId", "scenarioVersionId", "algorithmVersionId"):
        if not _text(value[key]):
            _fail("invalid_binding", key + " must reference an existing platform record", 400)
    for key in {"sceneSnapshotHash", "algorithmSnapshotHash", "dynamicsResourceHash", "sensorFaultHash", "trafficPlanHash"} & value.keys():
        if not isinstance(value[key], str) or not re.fullmatch(r"[0-9a-f]{64}", value[key]):
            _fail("invalid_binding", key + " must be a SHA256 string", 400)
    _canonical(value)
    result = deepcopy(value)
    result.update(_identity(value["gatewayId"], value["source"], value["sensors"]))
    return result


class ExecutionKernel:
    def __init__(self, read_session: Callable[[], dict], provider: RuntimeProvider | None = None, *,
                 wall_clock=time.time, monotonic=time.monotonic, receipt_capacity=128,
                 max_ttl=30., max_deadline=10., max_clock_age_ms=3000.):
        if type(receipt_capacity) is not int or receipt_capacity < 2:
            raise ValueError("Receipt capacity must reserve at least one normal and one stop slot")
        if not all(_finite(value) and value > 0 for value in (max_ttl, max_deadline, max_clock_age_ms)):
            raise ValueError("Timing bounds must be positive finite values")
        self._read_session, self._provider = read_session, provider or UnsupportedRuntimeProvider()
        self._wall, self._mono = wall_clock, monotonic
        self._capacity, self._max_ttl, self._max_deadline = receipt_capacity, max_ttl, max_deadline
        self._max_clock_age = max_clock_age_ms
        self._lock = threading.RLock()
        self._lease, self._inflight, self._fence = None, None, 0
        self._receipts = {}
        self._last_step = None
        self._receipt_evictions = 0
        self._advances = SerialWorker("engine-execution-command")
        self._idle_deadline = None

    def _arm_expiry(self):
        # A single wake-up per lease or renewal, never a timer per frame.
        self._idle_deadline = self._lease["expiresMono"]
        self._advances.arm_idle(self._idle_deadline - self._mono(), self._on_idle_expiry)

    def _on_idle_expiry(self):
        with self._lock:
            # A concurrent renewal, pause or change of Run can supersede the
            # wake-up. Never change ownership or cancel a native operation.
            if self._idle_deadline is not None:
                if self._mono() >= self._idle_deadline:
                    self._retire_workers()
                else:
                    self._arm_expiry()

    def _close_advances(self):
        self._idle_deadline = None
        self._advances.close()

    def _retire_workers(self):
        # Called with the kernel lock held. An in-flight native call owns its
        # own cleanup until it finishes, including after a waiter times out.
        if self._inflight is not None:
            return
        self._close_advances()
        cleanup = getattr(self._provider, "close_idle_transport", None)
        if cleanup is not None:
            try:
                cleanup()
            except Exception:
                logging.getLogger(__name__).exception("Could not release idle provider transport")

    def _session(self):
        try:
            value = deepcopy(self._read_session())
            if not isinstance(value, dict) or value.get("connected") is not True:
                _fail("disconnected", "Current CARLA connection is not verified")
            identity = _identity(value.get("gatewayId"), value.get("source"), value.get("sensors"))
            return value, identity
        except ExecutionError:
            raise
        except Exception as exc:
            raise ExecutionError("session_unavailable", "Local session reader failed", 503) from exc

    def _support(self, action, session=None):
        capability = TRANSITIONS[action][2]
        if (self._provider.capabilities().get(capability) is not True
                or session is not None and session.get("capabilities", {}).get(capability) is not True):
            _fail("unsupported", "Provider does not support " + action, 501)

    def _ttl(self, value):
        if not _finite(value) or not 0 < value <= self._max_ttl:
            _fail("invalid_ttl", "Lease TTL is outside its bounded range", 400)
        return value

    def check_request_time(self, timestamp):
        # Bound a client's contribution to the UUIDv7 replay high-water
        # mark by the same clock-skew window as command admission.
        if timestamp > self._wall() + self._max_deadline:
            _fail("invalid_request", "Request ID exceeds the gateway admission clock window", 400)

    def same_stop(self, previous, requested):
        if (set(previous) != set(requested) or type(requested["fence"]) is not int
                or requested["leaseId"] != previous["leaseId"] or requested["fence"] != previous["fence"]
                or requested["binding"] != previous["binding"]):
            return False
        binding = _binding(requested["binding"])
        _, actual = self._session()
        return actual == {k: binding[k] for k in ("gatewayId", "source", "sensors")}

    def _authorized(self, lease_id, fence, *, expiry=True, action=None, invalidate_unsupported=True,
                    recovery_stop=False):
        lease = self._lease
        if lease is None or lease["leaseId"] != lease_id or lease["fence"] != fence or not _id(fence):
            _fail("stale_fence", "No matching world lease exists")
        try:
            session, identity = self._session()
            expected = {key: lease["binding"][key] for key in ("gatewayId", "source", "sensors")}
            if identity != expected:
                _fail("source_changed", "Gateway/world/Actor/sensor generation changed")
        except ExecutionError as exc:
            lease["invalidReason"] = exc.code
            self._retire_workers()
            raise
        # Restricted recovery: the original holder may only safe-stop and
        # restore after expiry. Identity (gateway/world/Actor/sensors) was
        # verified above; driving actions and renewal stay forbidden.
        expired = self._mono() >= lease["expiresMono"]
        if recovery_stop and action == "stop" and lease["invalidReason"] in (None, "lease_expired"):
            if expired:
                lease["invalidReason"] = "lease_expired"
            self._support(action, session)
            return lease
        if lease["invalidReason"]:
            _fail(lease["invalidReason"] if lease["invalidReason"] == "lease_expired" else "lease_invalid",
                  "Lease was invalidated; it cannot be revived")
        if expiry and expired:
            lease["invalidReason"] = "lease_expired"
            self._retire_workers()
            _fail("lease_expired", "World lease expired")
        if action is not None:
            try:
                self._support(action, session)
            except ExecutionError as exc:
                if invalidate_unsupported:
                    lease["invalidReason"] = exc.code
                    self._retire_workers()
                raise
        return lease

    def acquire(self, binding, *, ttl=5.):
        binding, ttl = _binding(binding), self._ttl(ttl)
        with self._lock:
            self._support("start")
            session, identity = self._session()
            if identity != {key: binding[key] for key in ("gatewayId", "source", "sensors")}:
                _fail("source_changed", "Candidate binding differs from the current session")
            self._support("start", session)
            if self._inflight is not None:
                _fail("busy", "A native operation still owns the execution slot")
            if self._lease is not None:
                _fail("lease_conflict", "Release the existing lease before acquiring another")
            self._fence += 1
            self._receipt_evictions += len(self._receipts)
            self._receipts.clear()
            self._last_step = None
            self._lease = {"leaseId": str(uuid.uuid4()), "fence": self._fence, "binding": binding,
                "expiresMono": self._mono() + ttl, "phase": "LEASED", "invalidReason": None,
                "lastFrame": None, "lastSimTime": None, "startSimTime": None}
            return self.snapshot()

    def renew(self, lease_id, fence, *, ttl=5.):
        ttl = self._ttl(ttl)
        with self._lock:
            lease = self._authorized(lease_id, fence)
            # A stop submitted under the admission lock is also a barrier for
            # renewals arriving after reconciliation. Never extend a terminal
            # lease, or grant time to a writer whose outcome is unresolved.
            if self._inflight is not None:
                _fail("busy", "A command is still in flight")
            if lease["phase"] in {"STOPPED", "UNKNOWN"}:
                _fail("illegal_state", "Stopped or uncertain execution cannot renew")
            lease["expiresMono"] = self._mono() + ttl
            if self._idle_deadline is not None:
                self._arm_expiry()
            return self.snapshot()

    def release(self, lease_id, fence, *, release_owner=None):
        with self._lock:
            lease = self._lease
            if lease is None or lease["leaseId"] != lease_id or lease["fence"] != fence or not _id(fence):
                _fail("stale_fence", "No matching lease to release")
            if self._inflight is not None:
                _fail("busy", "Unknown native work must finish before ownership can be released")
            if lease["phase"] not in {"LEASED", "READY", "STOPPED"}:
                _fail("stop_required", "A running or unknown execution cannot relinquish world ownership")
            if release_owner is not None:
                _, actual = self._session()
                if actual != {key: lease["binding"][key] for key in ("gatewayId", "source", "sensors")}:
                    _fail("source_changed", "World or Actor identity changed before ownership release")
                release_owner()
            self._retire_workers()
            self._lease = None
            return {"released": True}

    def admission_owner(self) -> tuple[str, int, str] | None:
        """Capacity planning only. The actual operation revalidates identity and expiry."""
        with self._lock:
            lease = self._lease
            if lease is None:
                return None
            return lease["leaseId"], lease["fence"], lease["phase"]

    def snapshot(self):
        with self._lock:
            lease = deepcopy(self._lease)
            if lease is not None:
                lease["remainingMs"] = max(0., (lease.pop("expiresMono") - self._mono()) * 1000)
                if not lease["remainingMs"] and self._idle_deadline is not None:
                    self._retire_workers()
                lease["recoveryRequired"] = bool(lease["phase"] == "UNKNOWN" or
                    self._inflight is not None and any(entry["receipt"]["status"] == "unknown" for entry in self._receipts.values()) or
                    (lease["remainingMs"] == 0 or lease["invalidReason"]) and lease["phase"] not in {"LEASED", "STOPPED"})
            return {"lease": lease, "inFlight": self._inflight is not None,
                    "lastCommittedStep": dict(self._last_step) if lease and self._last_step else None,
                    "receiptCount": len(self._receipts), "receiptCapacity": self._capacity,
                    "receiptEvictions": self._receipt_evictions}

    def receipt(self, command_id):
        with self._lock:
            entry = self._receipts.get(command_id)
            return deepcopy(entry["receipt"]) if entry else None

    async def execute(self, command):
        return await self.submit(command)

    def submit(self, command, *, reserved_stop=False):
        """Admit synchronously, returning a waiter to run outside ledger locks."""
        keys = {"commandId", "leaseId", "fence", "binding", "action", "expectedState", "deadlineAt", "payload"}
        if not isinstance(command, dict) or set(command) != keys or not _text(command.get("commandId")):
            _fail("invalid_request", "Complete bounded command envelope is required", 400)
        body = deepcopy(command)
        body["binding"] = _binding(body["binding"])
        fingerprint = hashlib.sha256(_canonical(body)).hexdigest()
        action = body["action"]
        if not isinstance(action, str) or action not in TRANSITIONS or not isinstance(body["payload"], dict):
            _fail("invalid_request", "Unknown action or non-object payload", 400)
        with self._lock:
            lease = self._lease
            if (lease is None or body["leaseId"] != lease["leaseId"] or body["fence"] != lease["fence"]
                    or not _id(body["fence"]) or body["binding"] != lease["binding"]):
                _fail("binding_mismatch", "Command is not bound to this platform Run and lease")
            old = self._receipts.get(body["commandId"])
            if old is not None:
                if old["fingerprint"] != fingerprint:
                    _fail("idempotency_conflict", "Command ID was already used with different contents")
                return self._wait(None, None, replay={**deepcopy(old["receipt"]), "replayed": True})
            recovery_stop = action == "stop" and (
                self._mono() >= lease["expiresMono"] or lease["invalidReason"] == "lease_expired")
            self._authorized(body["leaseId"], body["fence"], action=action, invalidate_unsupported=False,
                             recovery_stop=recovery_stop)
            if self._inflight is not None:
                _fail("busy", "One command is in flight; commands are never queued")
            allowed, target, _ = TRANSITIONS[action]
            if body["expectedState"] != lease["phase"] or lease["phase"] not in allowed:
                _fail("illegal_state", "Action conflicts with the last provider-confirmed phase")
            remaining = body["deadlineAt"] - self._wall() if _finite(body["deadlineAt"]) else -1
            if not 0 < remaining <= self._max_deadline:
                _fail("deadline_expired", "Command deadline is expired or outside the admission window")
            # Reserve the last slot for stopping; never evict admitted IDs within a lease.
            if len(self._receipts) >= self._capacity - (action != "stop"):
                _fail("receipt_capacity", "Idempotency receipt capacity is full", 503)
            future = Future()
            entry = {"fingerprint": fingerprint, "deadlineMono": self._mono() + remaining,
                "receipt": {"commandId": body["commandId"], "runRecordId": lease["binding"]["runRecordId"],
                    "runId": lease["binding"]["runId"], "status": "pending", "result": None,
                    "code": None, "replayed": False}}
            self._inflight = future
            def guard():
                with self._lock:
                    self._authorized(body["leaseId"], body["fence"], action=action,
                                     recovery_stop=recovery_stop)
                    if self._mono() >= entry["deadlineMono"]:
                        _fail("deadline_expired", "Command expired before the actual provider write")
            def run():
                entered = False
                try:
                    guard()
                    entered = True
                    result = self._provider.execute(binding=deepcopy(body["binding"]), action=action,
                        payload=deepcopy(body["payload"]), guard=guard)
                    _canonical(result)
                    if not isinstance(result, dict) or result.get("state") != target:
                        _fail("invalid_provider_result", "Provider did not confirm the requested state")
                    with self._lock:
                        self._authorized(body["leaseId"], body["fence"], expiry=False, action=action, recovery_stop=recovery_stop)
                        now = self._mono()
                        late = now >= entry["deadlineMono"]
                        remaining_ms = (lease["expiresMono"] - now) * 1000
                        receipt = entry["receipt"]
                        if receipt["status"] == "pending" and not late and remaining_ms > 0:
                            receipt["leaseConfirmation"] = {"leaseId": lease["leaseId"], "fence": lease["fence"],
                                "binding": deepcopy(lease["binding"]), "phase": target, "remainingMs": remaining_ms,
                                "invalidReason": None, "recoveryRequired": False}
                        lease["phase"] = target
                        if recovery_stop:
                            receipt["recovery"] = {"expiredLease": True, "leaseId": lease["leaseId"],
                                "fence": lease["fence"], "restored": True}
                            lease["invalidReason"] = None
                        receipt.update(status="succeeded", result=deepcopy(result), code=None, completedAfterDeadline=late)
                        # This pointer and the successful receipt share the lease lock.
                        # A management restart must not infer steps from wall time.
                        self._last_step = ({"commandId": body["commandId"], "action": action}
                                           if action in ("advance", "step") else None)
                        self._inflight = None
                        if ("leaseConfirmation" not in receipt or result.get("collisionStopRequired") is True
                                or getattr(self._provider, "algorithm_stop_required", False) is True):
                            self._retire_workers()
                        elif action == "advance" and self._idle_deadline is None:
                            self._arm_expiry()
                        future.set_result(deepcopy(receipt))
                except BaseException as exc:
                    # The trusted provider runs on this thread boundary.
                    # SystemExit/KeyboardInterrupt can follow an actual write;
                    # neither proves that the world stayed unchanged.
                    with self._lock:
                        uncertain = entered and not isinstance(exc, ExecutionNotApplied)
                        if entered and action == "initialize" and isinstance(exc, ExecutionRolledBack):
                            try:
                                _canonical(exc.receipt)
                                entry["receipt"]["result"] = {exc.key: deepcopy(exc.receipt)}
                                if exc.dynamics_receipt is not None:
                                    entry["receipt"]["result"]["dynamicsReceipt"] = deepcopy(exc.dynamics_receipt)
                                uncertain = False
                            except ExecutionError:
                                pass
                        entry["receipt"].pop("leaseConfirmation", None)
                        entry["receipt"].update(status="unknown" if uncertain else "rejected",
                            code=exc.code if isinstance(exc, ExecutionError) else "provider_failed")
                        preparation = getattr(exc, "preparation", None)
                        if isinstance(exc, (ExecutionNotApplied, ExecutionRolledBack)) and isinstance(preparation, dict):
                            try:
                                combined = {**(entry["receipt"]["result"] or {}), "preparation": deepcopy(preparation)}
                                _canonical(combined)
                                entry["receipt"]["result"] = combined
                            except ExecutionError:
                                logging.getLogger(__name__).exception("Invalid preparation diagnostic for %s", body["commandId"])
                        if uncertain:
                            lease["phase"] = "UNKNOWN"
                        self._inflight = None
                        self._retire_workers()
                        future.set_result(deepcopy(entry["receipt"]))
            try:
                # The admission lock and _inflight remain the only command
                # slot. Reuse a thread only across successive owned advances.
                if action == "advance":
                    self._advances.submit(run)
                else:
                    self._close_advances()
                    threading.Thread(target=run, daemon=True, name="engine-execution-command").start()
            except Exception:
                entry["receipt"].update(status="rejected", code="worker_unavailable")
                self._inflight = None
                self._retire_workers()
                if action == "stop" and (reserved_stop or len(self._receipts) == self._capacity - 1):
                    _fail("worker_unavailable", "Could not start the reserved stop worker", 503)
                future.set_result(deepcopy(entry["receipt"]))
            # The worker's first guard also takes this lock. Publish before it
            # can write, but never spend the stop reserve on a failed start.
            self._receipts[body["commandId"]] = entry
            if len(self._receipts) == math.ceil(.8 * self._capacity):
                logging.getLogger(__name__).warning("receipt ledger at 80%%: %d/%d fence=%d",
                                                    len(self._receipts), self._capacity, self._fence)
        return self._wait(future, entry)

    async def _wait(self, future, entry, *, replay=None):
        if replay is not None:
            return replay
        wrapped = asyncio.wrap_future(future)
        try:
            return await asyncio.wait_for(asyncio.shield(wrapped), max(0., entry["deadlineMono"] - self._mono()))
        except TimeoutError:
            with self._lock:
                if not future.done():
                    entry["receipt"].update(status="unknown", code="response_deadline")
                    self._close_advances()
                return deepcopy(entry["receipt"])
        except asyncio.CancelledError:
            with self._lock:
                if not future.done():
                    entry["receipt"].update(status="unknown", code="waiter_cancelled")
                    self._close_advances()
            raise

    def observe_clock(self, lease_id, fence):
        with self._lock:
            lease = self._authorized(lease_id, fence)
            session, identity = self._session()
            if identity != {key: lease["binding"][key] for key in ("gatewayId", "source", "sensors")}:
                lease["invalidReason"] = "source_changed"
                self._retire_workers()
                _fail("source_changed", "Clock source changed during local observation")
            clock = session.get("clock") or {}
            frame, sim_time, age = (clock.get(key) for key in ("frame", "simulationTime", "ageMs"))
            status = "missing"
            if _id(frame) and _finite(sim_time) and _finite(age):
                if age > self._max_clock_age:
                    status = "stale"
                elif lease["lastFrame"] is not None and (frame < lease["lastFrame"] or sim_time < lease["lastSimTime"]):
                    status = "regression"
                elif lease["lastFrame"] == frame or lease["lastSimTime"] == sim_time:
                    status = "duplicate"
                else:
                    status = "advanced"
                    lease["lastFrame"], lease["lastSimTime"] = frame, sim_time
                    if lease["startSimTime"] is None:
                        lease["startSimTime"] = sim_time
            return {"status": status, "frame": lease["lastFrame"], "simulationTime": lease["lastSimTime"],
                "elapsedSimulationTime": (lease["lastSimTime"] - lease["startSimTime"]
                                          if lease["startSimTime"] is not None else None)}
