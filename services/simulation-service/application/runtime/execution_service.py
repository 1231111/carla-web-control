"""One opt-in coordinator for the process mutation gate and execution kernel.

Receipts survive release until the next acquisition. Older lease-bound
writes cannot pass the fence. Ordered UUIDv7 admission IDs additionally
allow a bounded renewal window without ever re-executing an expired ID.
World tickets are private process objects, never accepted from a client.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import hashlib
import json
import logging
import math
import os
import threading
import uuid

from .execution_kernel import ExecutionError, ExecutionKernel, _binding, _canonical, _identity
from .mutation_gate import MutationDenied
from .authoring_inputs import AuthoringInputs, AuthoringInputError


def _uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _ordered(value):
    return uuid.UUID(value).version == 7


class ExecutionService:
    def __init__(self, read_session, provider, gate, *, enabled=False,
                 ledger_capacity=None, command_capacity=256, kernel_options=None, owner_file=None,
                 read_preparation_session=None, capture_preparation_source=None):
        if ledger_capacity is None:
            ledger_capacity = command_capacity
        if type(ledger_capacity) is not int or ledger_capacity < 3:
            raise ValueError("Ledger must retain admission and release receipts")
        if type(command_capacity) is not int or command_capacity < 2:
            raise ValueError("Command ledger must reserve one stop receipt")
        self.enabled = enabled is True
        self._session = read_session
        self.provider, self.gate = provider, gate
        self.kernel = ExecutionKernel(read_session, provider, **{**(kernel_options or {}),
            "read_preparation_session": read_preparation_session, "source_handoff": self._handoff_source,
            "read_authoring_inputs": self._read_authoring_inputs})
        self._read_preparation_session = read_preparation_session
        self._capture_preparation_source = capture_preparation_source
        self._authoring_inputs = None
        self._ticket, self._ledger = None, {}
        self._lock, self._capacity = threading.RLock(), ledger_capacity
        self._commands, self._command_capacity = {}, command_capacity
        self._reclaimable = deque()
        self._retired_id = ""
        self._retired_fence = 0
        self._last_release = None
        self._stop = None
        self._request_evictions = self._command_evictions = 0
        # An opaque acquire ID has neither a fence nor a sortable prefix.
        # Never forget it and silently acquire again. Legacy clients have a
        # fixed migration budget, independent of ordered requests and exit.
        self._legacy_claims = set()
        self._owner_file, self._owner_bytes = owner_file, None
        self.unreconciled_owner = None
        if owner_file is not None and owner_file.exists():
            # A restart cannot reconstruct provider handles, in-flight RPCs
            # or driving authority. Claim the same gate as all legacy writes.
            self.gate.claim("execution-reconciliation-required")
            try:
                with owner_file.open("rb") as stream:
                    saved = json.loads(stream.read(65537))
                if (not isinstance(saved, dict) or set(saved) not in ({"requestId", "leaseId", "fence", "binding"},
                        {"requestId", "leaseId", "fence", "binding", "authoring"})
                        or not _uuid(saved["requestId"]) or not _uuid(saved["leaseId"])
                        or type(saved["fence"]) is not int or saved["fence"] < 1
                        or _binding(saved["binding"]) != saved["binding"]):
                    raise ValueError("Invalid execution ownership record")
                self.unreconciled_owner = saved
            except (OSError, ValueError, RecursionError, ExecutionError):
                logging.getLogger(__name__).exception("Cannot verify prior execution owner")
                self.unreconciled_owner = {"code": "invalid_owner_record"}
            logging.getLogger(__name__).error("Execution locked for read-only reconciliation: %s", owner_file)

    def _record_owner(self):
        self._owner_file.parent.mkdir(parents=True, exist_ok=True)
        with self._owner_file.open("xb") as stream:
            stream.write(self._owner_bytes)
            stream.flush()
            os.fsync(stream.fileno())

    def _replace_owner(self, authoring):
        if self._owner_file is None:
            return
        with self._owner_file.open("rb") as stream:
            current = stream.read(65537)
        if current != self._owner_bytes:
            raise ExecutionError("owner_record_changed", "Preparation ownership record changed")
        record = json.loads(current)
        record["authoring"] = deepcopy(authoring)
        updated = _canonical(record)
        temporary = self._owner_file.with_name(self._owner_file.name + "." + str(uuid.uuid4()) + ".tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(updated)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._owner_file)
            self._owner_bytes = updated
            with self._owner_file.open("rb") as stream:
                confirmed = stream.read(65537)
            if confirmed != updated:
                raise ExecutionError("owner_record_changed", "Preparation ownership publication did not read back")
        finally:
            if temporary.exists():
                temporary.unlink()

    def _handoff_source(self, token, stage, after_identity, adopt_local):
        with self._lock:
            return self.kernel.handoff_source(token, stage, after_identity, adopt_local, self._commit_gate_handoff)

    def _commit_gate_handoff(self, proof, adopt_local):
        # Called under Service -> Kernel locks. Both callbacks below are local
        # handle operations; no native RPC is permitted while these locks hold.
        existing = self.kernel.snapshot()["lease"]["sourceHandoffs"]
        cleanup = proof["stage"] == "actors-cleaned"
        intent = {"planHash": proof["planHash"], "runtimeIdentity": proof["before"],
                  "sourceHandoffs": existing, "pendingHandoff": proof}
        self._replace_owner(intent)
        def verify():
            _session, observed = self.kernel._session(authoring=True)
            if observed != proof["after"]:
                raise ExecutionError("handoff_source_mismatch", "Adopted preparation source differs from its exact proof")
        updated = self.gate.handoff(self._ticket, adopt_local, verify)
        self._ticket = updated
        try:
            self._replace_owner({"planHash": proof["planHash"], "runtimeIdentity": proof["after"],
                                 "sourceHandoffs": existing if cleanup else [*existing, proof], "pendingHandoff": None,
                                 **({"cleanupHandoff": proof} if cleanup else {})})
        except BaseException:
            # Preserve known custody for diagnosis, but a missing durable
            # confirmation cannot grant the next preparation or drive action.
            self.kernel._lease["runtimeIdentity"] = deepcopy(proof["after"])
            raise

    def stage_authoring_input(self, lease_id, fence, digest, kind, raw):
        self._require_enabled()
        with self._lock:
            binding = self.kernel.authoring_input_binding(lease_id, fence)
            self.gate.check(self._ticket)
            if self._authoring_inputs is None or self._authoring_inputs.plan_hash != binding["authoringPlanHash"]:
                raise ExecutionError("authoring_inputs_unavailable", "Current lease has no input staging owner")
            try:
                return self._authoring_inputs.stage(digest, kind, raw)
            except AuthoringInputError as exc:
                raise ExecutionError("authoring_input_rejected", str(exc), 422) from exc

    def _read_authoring_inputs(self, token):
        with self._lock:
            self.kernel.check_authoring_input_reader(token)
            if self._authoring_inputs is None:
                raise ExecutionError("authoring_inputs_unavailable", "Preparation inputs have not been staged")
            try:
                return self._authoring_inputs.read()
            except AuthoringInputError as exc:
                from .execution_kernel import ExecutionNotApplied
                raise ExecutionNotApplied("authoring_inputs_incomplete", str(exc)) from exc

    def _release_owner(self):
        # Called only after the kernel confirms no native work remains and
        # the provider confirms that the original settings are restored.
        if self._owner_file is not None:
            try:
                with self._owner_file.open("rb") as stream:
                    if stream.read(65537) != self._owner_bytes:
                        raise ExecutionError("owner_record_changed", "Execution owner file changed")
                self._owner_file.unlink()
            except OSError as exc:
                raise ExecutionError("owner_record_unavailable", "Check the execution owner file") from exc
        try:
            self.gate.release(self._ticket)
        except MutationDenied:
            if self._owner_file is not None:
                self._record_owner()
            raise

    def read_ticket(self):
        with self._lock:
            return self._ticket

    def preparation_source(self, body):
        """Explicit SDK observation under the existing read/gate boundary."""
        self._require_enabled()
        if type(body) is not dict or body:
            raise ExecutionError("invalid_preparation_source", "Preparation observation accepts an empty object only", 400)
        if not callable(self._capture_preparation_source):
            raise ExecutionError("preparation_source_unavailable", "Native preparation observation is not installed", 501)
        with self._lock:
            status = self.kernel.snapshot()
            if self._ticket is not None or status["lease"] is not None or status["inFlight"]:
                raise ExecutionError("mutation_busy", "Preparation observation cannot replace an owned execution source")
        with self.gate.legacy() as ticket:
            self.gate.check_legacy(ticket)
            result = self._capture_preparation_source()
            self.gate.check_legacy(ticket)
            if (type(result) is not dict or result.get("schemaVersion") != "aw-hil.authoring-preparation-source/1"
                    or result.get("worldConnected") is not True):
                raise ExecutionError("preparation_source_unavailable", "Native world observation was not confirmed", 503)
            actual = _identity(result.get("gatewayId"), result.get("source"), result.get("sensors"), allow_missing_ego=True)
            _cached, cached_identity = self.kernel._session(authoring=True)
            if actual != cached_identity:
                raise ExecutionError("source_changed", "Preparation observation differs from the local source cache")
            _canonical(result)
            return deepcopy(result)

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
        if self.unreconciled_owner is not None:
            raise ExecutionError("reconciliation_required", "Verify interrupted execution ownership before writing")

    def _retire_generation(self):
        """Called only while unowned, never on expiry or an uncertain write."""
        if any(e["result"]["status"] in {"pending", "unknown"} for e in self._ledger.values()):
            raise ExecutionError("reconciliation_required", "Resolve prior admission before acquiring")
        if self._last_release:
            self._retired_fence = self._last_release[1]
            self._last_release = None
        for key in self._ledger:
            if _ordered(key):
                self._retired_id = max(self._retired_id, key)
        self._request_evictions += len(self._ledger)
        self._command_evictions += len(self._commands)
        self._stop = None
        self._reclaimable.clear()
        self._ledger.clear()
        self._commands.clear()

    def _expired(self, request_id):
        return request_id in self._legacy_claims or (request_id <= self._retired_id and _ordered(request_id))

    def _make_room(self, request_id, owner_release, owner_renew):
        limit = self._capacity - (not owner_release)
        if len(self._ledger) < limit:
            return
        # Only settled ordered renewals and a failed attempt at using
        # the reserved release slot may slide out of the active window.
        # Refuse out-of-order writes below the retired high-water mark.
        if self._reclaimable and (owner_release or owner_renew) and len(self._ledger) == limit:
            retiring = self._reclaimable[0]
            if _ordered(retiring):
                if _ordered(request_id) and request_id <= retiring:
                    raise ExecutionError("receipt_expired", "Admission ID predates the retained window")
                self._retired_id = max(self._retired_id, retiring)
            else:
                if len(self._legacy_claims) >= self._capacity:
                    raise ExecutionError("request_capacity", "Legacy replay budget exhausted", 503)
                self._legacy_claims.add(retiring)
            self._reclaimable.popleft()
            del self._ledger[retiring]
            self._request_evictions += 1
        if len(self._ledger) >= limit:
            raise ExecutionError("request_capacity", "No reclaimable admission slot", 503)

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
            parsed = uuid.UUID(request_id)
            ordered = parsed.version == 7
            if ordered:
                self.kernel.check_request_time((parsed.int >> 80) / 1000.)
            lease = self.kernel.admission_owner()
            if action == "lease" and lease is None and self._ticket is None:
                self._retire_generation()
            fence = body.get("fence")
            if (self._expired(request_id) or type(fence) is int and 0 < fence <= self._retired_fence):
                raise ExecutionError("receipt_expired", "Retired request ID or lease generation")
            if action == "lease" and not ordered and len(self._legacy_claims) >= self._capacity:
                raise ExecutionError("request_capacity", "Legacy acquire history full; use ordered UUIDv7 IDs", 503)
            if (action == "release" and type(fence) is int
                    and self._last_release == (body["leaseId"], fence)):
                if len(self._ledger) >= self._capacity:
                    raise ExecutionError("request_capacity", "Use the original release receipt", 503)
                result = {"requestId": request_id, "status": "succeeded", "lease": None, "code": None}
                self._ledger[request_id] = {"digest": digest, "result": result}
                return deepcopy(result)
            owner = (lease is not None and body.get("leaseId") == lease[0]
                     and type(fence) is int and fence == lease[1])
            owner_release = owner and action == "release" and lease[2] in {"LEASED", "STOPPED"}
            self._make_room(request_id, owner_release, owner and action == "renew")
            result = {"requestId": request_id, "status": "pending", "lease": None, "code": None}
            self._ledger[request_id] = {"digest": digest, "result": result}
            if action == "lease" and not ordered:
                self._legacy_claims.add(request_id)
            if len(self._ledger) == math.ceil(.8 * self._capacity):
                logging.getLogger(__name__).warning("request ledger at 80%%: %d/%d fence=%s",
                                                     len(self._ledger), self._capacity, fence)
            try:
                lease = operation()
                result.update(status="succeeded", lease=lease)
            except (ExecutionError, MutationDenied) as exc:
                result.update(status="rejected", code=exc.code)
                # A slot reserved for release cannot be spent by an attempt
                # rejected before the gate actually relinquished ownership.
                if owner_release and len(self._ledger) == self._capacity:
                    self._reclaimable.appendleft(request_id)
            except BaseException:
                # Retain ownership and an uncertain receipt if an unexpected
                # failure happened during coordination; never auto-reapply.
                logging.getLogger(__name__).exception("Admission outcome unknown id=%s fence=%s", request_id, fence)
                result.update(status="unknown", code="coordination_failed")
            if action == "renew" and ordered and result["status"] == "succeeded":
                self._reclaimable.append(request_id)
            return deepcopy(result)

    def lease(self, body):
        def acquire():
            if self._ticket is not None:
                raise ExecutionError("lease_conflict", "Existing ownership must be explicitly released")
            binding = _binding(body["binding"])
            ticket = self.gate.claim(binding["runRecordId"])
            self._ticket = ticket
            try:
                lease = self.kernel.acquire(binding, ttl=body["ttl"])["lease"]
                if "authoringPlanHash" in binding:
                    self._authoring_inputs = AuthoringInputs(binding["authoringPlanHash"])
                if self._owner_file is not None:
                    owner = {"requestId": body["requestId"], "leaseId": lease["leaseId"],
                             "fence": lease["fence"], "binding": lease["binding"]}
                    try:
                        self._owner_bytes = _canonical(owner)
                        self._record_owner()
                    except (OSError, ExecutionError) as exc:
                        self.unreconciled_owner = {"code": "owner_record_unavailable"}
                        self.kernel.release(lease["leaseId"], lease["fence"])
                        raise ExecutionError("owner_record_unavailable", "Cannot reserve exclusive execution") from exc
                return lease
            except BaseException:
                # acquire does no native writes. Roll back only if it did not
                # install a lease; an unexpected installed lease retains gate.
                if self.kernel.snapshot()["lease"] is None and self.unreconciled_owner is None:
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
            self.kernel.release(body["leaseId"], body["fence"], release_owner=self._release_owner)
            self._authoring_inputs = None
            self._ticket = None
            self._last_release = (body["leaseId"], body["fence"])
            return None
        return self._admit("release", body, {"requestId", "leaseId", "fence"}, release)

    def lease_request(self, request_id):
        with self._lock:
            item = self._ledger.get(request_id)
            return deepcopy(item["result"]) if item else None

    def _stop_envelope(self, body):
        """Atomically establish non-admission before submitting a stop.

        GET never creates tombstones. A late renewal cannot pass between
        this check and kernel.submit under the service lock. The kernel
        rejects renewal while the stop is in flight or after it commits.
        The original request, including this proof, remains fingerprinted.
        """
        payload = body.get("payload")
        if body.get("action") != "stop" or not isinstance(payload, dict) or "reconcileRenewId" not in payload:
            return body
        request_id = payload["reconcileRenewId"]
        if set(payload) != {"reconcileRenewId"} or not _uuid(request_id):
            raise ExecutionError("invalid_request", "Expected one renewal UUID", 400)
        lease = self.kernel.snapshot()["lease"]
        if (not lease or body.get("leaseId") != lease["leaseId"] or type(body.get("fence")) is not int
                or body["fence"] != lease["fence"] or body.get("binding") != lease["binding"]):
            raise ExecutionError("binding_mismatch", "Recovery must match the active holder and generation")
        if request_id in self._ledger:
            raise ExecutionError("renew_receipt_exists", "Read the admitted renewal receipt before stopping")
        if self._expired(request_id):
            raise ExecutionError("receipt_expired", "Cannot prove non-admission below the retained window")
        return {**body, "payload": {}}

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
            if body.get("action") == "stop" and self._stop and body.get("payload") == {}:
                previous = self._command_receipt(self._stop["commandId"])
                if (previous["status"] == "succeeded" and self.kernel.same_stop(self._stop, body)):
                    # Different intent ID, same confirmed terminal state. The
                    # original command ID remains available for auditing.
                    if len(self._commands) >= self._command_capacity:
                        raise ExecutionError("command_capacity", "Use the original stop receipt", 503)
                    result = {**previous, "commandId": command_id, "replayed": True,
                              "originalCommandId": previous["commandId"]}
                    self._commands[command_id] = {"digest": digest, "result": result}
                    return deepcopy(result)
            # Only an admitted stop may use the final slot. A snapshot can
            # race another advance or a deadline. Publish no ID on capacity
            # refusal and never evict a pending or previously rejected ID.
            reserved = len(self._commands) >= self._command_capacity - 1
            entry = {"digest": digest, "result": {"commandId": command_id,
                "runRecordId": binding.get("runRecordId"), "runId": binding.get("runId"),
                "status": "pending", "result": None, "code": None, "replayed": False}}
            try:
                if type(body.get("fence")) is int and 0 < body["fence"] <= self._retired_fence:
                    raise ExecutionError("receipt_expired", "Command belongs to a retired lease generation")
                envelope = self._stop_envelope(body)
                if reserved and (len(self._commands) >= self._command_capacity
                        or envelope.get("action") != "stop" or envelope.get("payload") != {}):
                    raise ExecutionError("command_capacity", "No free command slot", 503)
                waiter = self.kernel.submit(envelope, reserved_stop=reserved)
                if envelope["action"] == "stop":
                    self._stop = deepcopy(envelope)
            except (ExecutionError, MutationDenied) as exc:
                if reserved and exc.code in {"renew_receipt_exists", "receipt_expired"}:
                    # No admission. A proof failure must remain distinguishable
                    # from a capacity refusal even in the reserved exit slot.
                    return {**entry["result"], "status": "rejected", "code": exc.code}
                if reserved:
                    raise ExecutionError("command_capacity", "No free command slot", 503) from exc
                entry["result"].update(status="rejected", code=exc.code)
                waiter = None
            self._commands[command_id] = entry
            if len(self._commands) == math.ceil(.8 * self._command_capacity):
                logging.getLogger(__name__).warning("command ledger at 80%%: %d/%d fence=%s",
                                                     len(self._commands), self._command_capacity, body.get("fence"))
            if waiter is None:
                return deepcopy(entry["result"])
        try:
            result = await waiter
        except BaseException:
            with self._lock:
                current = self.kernel.receipt(command_id)
                if "authoringPlanHash" in binding and body.get("action") in {
                        "initialize", "stop", "mount-content-pack", "verify-content-pack", "unmount-content-pack"} and current is not None:
                    # The HTTP waiter has no authority to change a native
                    # preparation outcome. Original-ID GET observes the same
                    # still-owned pending command and its actual deadline.
                    entry["result"] = current
                else:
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

    def content_pack_observation(self, body):
        """An authenticated, idle read using the provider's existing SDK handles."""
        self._require_enabled()
        if type(body) is not dict or body:
            raise ExecutionError("invalid_content_pack_observation", "Observation accepts an empty object only", 400)
        observer = getattr(self.provider, "observe_content_packs", None)
        if not callable(observer):
            raise ExecutionError("content_pack_api_unavailable", "Content pack observation is unavailable", 501)
        with self._lock:
            status = self.kernel.snapshot()
            if self._ticket is not None or status["lease"] is not None or status["inFlight"]:
                raise ExecutionError("mutation_busy", "Use the original receipt while an execution owner exists")
        with self.gate.legacy() as ticket:
            self.gate.check_legacy(ticket)
            result = observer()
            self.gate.check_legacy(ticket)
            return result

    def content_pack_receipt(self, command_id):
        self._require_enabled()
        reader = getattr(self.provider, "content_pack_receipt", None)
        if not callable(reader):
            raise ExecutionError("content_pack_api_unavailable", "Durable content pack receipts are unavailable", 501)
        return reader(command_id)

    def capability_status(self):
        """Session observers need capabilities, never a copy of the lease ledger."""
        return {"enabled": self.enabled and self.unreconciled_owner is None,
            "providerCapabilities": {**self.provider.capabilities(),
                "algorithmExecution": False, "rawRecording": False, "confirmedCommandLease": True}}

    def status(self):
        with self._lock:
            return {**self.capability_status(), **self.kernel.snapshot(),
                "mutationGate": self.gate.snapshot(), "controlPolicy": "external-step",
                "unreconciledOwner": deepcopy(self.unreconciled_owner),
                "requestCount": len(self._ledger), "requestCapacity": self._capacity,
                "requestEvictions": self._request_evictions, "legacyAcquireCount": len(self._legacy_claims),
                "renewalHighWater": self._retired_id or None,
                "commandCount": len(self._commands), "commandCapacity": self._command_capacity,
                "commandEvictions": self._command_evictions}
