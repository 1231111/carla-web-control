"""One opt-in coordinator for the process mutation gate and execution kernel.

The ledger records admission outcomes, including failures, before replying.
It is bounded and never evicts an ID: a lost response is reconciled by GET.
World tickets are private process objects, never accepted from a client.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import threading
import uuid

from .execution_kernel import ExecutionError, ExecutionKernel, _canonical, _identity
from .mutation_gate import MutationDenied


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


class ExecutionService:
    def __init__(self, read_session, provider, gate, *, enabled=False,
                 ledger_capacity=256, command_capacity=256, kernel_options=None):
        if type(ledger_capacity) is not int or ledger_capacity < 3:
            raise ValueError("Ledger must retain admission and release receipts")
        if type(command_capacity) is not int or command_capacity < 2:
            raise ValueError("Command ledger must reserve one stop receipt")
        self.enabled = enabled is True
        self._session = read_session
        self.provider, self.gate = provider, gate
        self.kernel = ExecutionKernel(read_session, provider, **(kernel_options or {}))
        self._ticket, self._ledger = None, {}
        self._lock, self._capacity = threading.RLock(), ledger_capacity
        self._commands, self._command_capacity = {}, command_capacity

    def read_ticket(self):
        with self._lock:
            return self._ticket

    def capture(self, body):
        """Explicit native read, not a lease or world mutation."""
        self._require_enabled()
        if (not isinstance(body, dict) or set(body) != {"sceneId", "name", "expectedGateway"}
                or not _uuid(body.get("sceneId")) or not isinstance(body.get("name"), str)
                or not 1 <= len(body["name"].strip()) <= 256):
            raise ExecutionError("invalid_capture", "UUID sceneId, name and explicit expectedGateway are required", 400)
        expected = body["expectedGateway"]
        if not isinstance(expected, dict) or not {"gatewayId", "source", "sensors"}.issubset(expected):
            raise ExecutionError("invalid_capture", "Complete expectedGateway identity is required", 400)
        identity = _identity(expected["gatewayId"], expected["source"], expected["sensors"])
        with self.gate.legacy():
            session = self._session()
            actual = _identity(session.get("gatewayId"), session.get("source"), session.get("sensors"))
            if session.get("connected") is not True or identity != actual:
                raise ExecutionError("source_changed", "Capture source differs from the requested gateway binding")
            result = self.provider.capture_scene(body["sceneId"], body["name"].strip())
            after = self._session()
            if (after.get("connected") is not True or identity != _identity(after.get("gatewayId"),
                    after.get("source"), after.get("sensors"))):
                raise ExecutionError("source_changed", "Source changed during native capture")
            _canonical(result)
            return result

    def _require_enabled(self):
        if not self.enabled:
            raise ExecutionError("execution_disabled", "Explicit deployment opt-in is required", 503)

    def _admit(self, action, body, keys, operation):
        self._require_enabled()
        if not isinstance(body, dict) or set(body) != keys or not _uuid(body.get("requestId")):
            raise ExecutionError("invalid_request", "Exact bounded request with UUID requestId required", 400)
        digest = hashlib.sha256(_canonical({"action": action, "body": body})).hexdigest()
        request_id = body["requestId"]
        with self._lock:
            old = self._ledger.get(request_id)
            if old is not None:
                if old["digest"] != digest:
                    raise ExecutionError("idempotency_conflict", "Request ID was used with different content", 409)
                return deepcopy(old["result"])
            # Only the current owner's release may use the final slot.
            lease = self.kernel.snapshot()["lease"]
            owner_release = (action == "release" and lease is not None
                and body.get("leaseId") == lease["leaseId"] and type(body.get("fence")) is int
                and body["fence"] == lease["fence"] and lease["phase"] in {"LEASED", "STOPPED"})
            if len(self._ledger) >= self._capacity - (not owner_release):
                raise ExecutionError("request_capacity", "Admission ledger is full; no IDs were evicted", 503)
            result = {"requestId": request_id, "status": "pending", "lease": None, "code": None}
            self._ledger[request_id] = {"digest": digest, "result": result}
            try:
                lease = operation()
                result.update(status="succeeded", lease=lease)
            except (ExecutionError, MutationDenied) as exc:
                result.update(status="rejected", code=exc.code)
            except BaseException:
                # Retain ownership and an uncertain receipt if an unexpected
                # failure happened during coordination; never auto-reapply.
                result.update(status="unknown", code="coordination_failed")
            return deepcopy(result)

    def lease(self, body):
        def acquire():
            if self._ticket is not None:
                raise ExecutionError("lease_conflict", "Existing ownership must be explicitly released")
            binding = body["binding"]
            if not isinstance(binding, dict):
                raise ExecutionError("invalid_binding", "Complete platform binding required", 400)
            ticket = self.gate.claim(binding.get("runRecordId"))
            self._ticket = ticket
            try:
                return self.kernel.acquire(binding, ttl=body["ttl"])["lease"]
            except BaseException:
                # acquire does no native writes. Roll back only if it did not
                # install a lease; an unexpected installed lease retains gate.
                if self.kernel.snapshot()["lease"] is None:
                    self.gate.release(ticket)
                    self._ticket = None
                raise
        return self._admit("lease", body, {"requestId", "binding", "ttl"}, acquire)

    def renew(self, body):
        def renew():
            self.gate.check(self._ticket)
            return self.kernel.renew(body["leaseId"], body["fence"], ttl=body["ttl"])["lease"]
        return self._admit("renew", body, {"requestId", "leaseId", "fence", "ttl"}, renew)

    def release(self, body):
        def release():
            snapshot = self.kernel.snapshot()
            lease = snapshot["lease"]
            if lease is not None and lease["phase"] not in {"LEASED", "STOPPED"}:
                raise ExecutionError("stop_required", "Confirm stop and settings restoration before release")
            if getattr(self.provider, "has_active_settings", False):
                raise ExecutionError("settings_active", "Original world settings have not been restored")
            self.kernel.release(body["leaseId"], body["fence"],
                release_owner=lambda: self.gate.release(self._ticket))
            self._ticket = None
            return None
        return self._admit("release", body, {"requestId", "leaseId", "fence"}, release)

    def lease_request(self, request_id):
        with self._lock:
            item = self._ledger.get(request_id)
            return deepcopy(item["result"]) if item else None

    async def command(self, body):
        self._require_enabled()
        if not isinstance(body, dict) or not _uuid(body.get("commandId")):
            raise ExecutionError("invalid_request", "UUID commandId is required", 400)
        digest = hashlib.sha256(_canonical(body)).hexdigest()
        command_id = body["commandId"]
        binding = body.get("binding") if isinstance(body.get("binding"), dict) else {}
        with self._lock:
            old = self._commands.get(command_id)
            if old is not None:
                if old["digest"] != digest:
                    raise ExecutionError("idempotency_conflict", "Command ID was already used with different content", 409)
                return {**self._command_receipt(command_id), "replayed": True}
            # Only an admitted stop may use the final slot. A snapshot can
            # race another advance or a deadline. Publish no ID on capacity
            # refusal and never evict a pending or previously rejected ID.
            reserved = None
            if len(self._commands) >= self._command_capacity - 1:
                full = ExecutionError("command_capacity", "Command ledger is full; no IDs were evicted", 503)
                if (len(self._commands) >= self._command_capacity
                        or body.get("action") != "stop" or body.get("payload") != {}):
                    raise full
                try:
                    reserved = self.kernel.submit(body, reserved_stop=True)
                except (ExecutionError, MutationDenied) as exc:
                    raise full from exc
            entry = {"digest": digest, "result": {"commandId": command_id,
                "runRecordId": binding.get("runRecordId"), "runId": binding.get("runId"),
                "status": "pending", "result": None, "code": None, "replayed": False}}
            self._commands[command_id] = entry
        try:
            result = await (reserved if reserved is not None else self.kernel.execute(body))
        except (ExecutionError, MutationDenied) as exc:
            # Admission failures are known not to have called the provider.
            result = {"commandId": body["commandId"], "runRecordId": binding.get("runRecordId"),
                "runId": binding.get("runId"), "status": "rejected", "result": None,
                "code": exc.code, "replayed": False}
        except BaseException:
            with self._lock:
                entry["result"].update(status="unknown", code="command_outcome_unknown")
            raise
        with self._lock:
            entry["result"] = deepcopy(result)
        return result

    def _command_receipt(self, command_id):
        entry = self._commands.get(command_id)
        if entry is None:
            return None
        current = self.kernel.receipt(command_id)
        if current is not None:
            entry["result"] = current
        return deepcopy(entry["result"])

    def receipt(self, command_id):
        with self._lock:
            return self._command_receipt(command_id)

    def capability_status(self):
        """Session observers need capabilities, never a copy of the lease ledger."""
        return {"enabled": self.enabled,
            "providerCapabilities": {**self.provider.capabilities(),
                "algorithmExecution": False, "rawRecording": False, "confirmedCommandLease": True}}

    def status(self):
        return {**self.capability_status(), **self.kernel.snapshot(),
            "mutationGate": self.gate.snapshot(), "controlPolicy": "external-step",
            "requestCount": len(self._ledger), "requestCapacity": self._capacity,
            "commandCount": len(self._commands), "commandCapacity": self._command_capacity}
