"""One shared admission gate for actual legacy and leased world operations.

Tickets stay in process, never come from HTTP. A native call retains its slot
until the owning context really exits; cancelling its waiter cannot free it.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import wraps
import inspect
import threading
import time


class MutationDenied(RuntimeError):
    status = 409

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _freeze(value):
    if isinstance(value, dict):
        return tuple(sorted((key, _freeze(item)) for key, item in value.items()))
    if isinstance(value, (tuple, list)):
        return tuple(_freeze(item) for item in value)
    return value


@dataclass(frozen=True)
class _Ticket:
    nonce: object
    epoch: int
    source: object
    owner: str | None = None
    deadline: float | None = None


class MutationGate:
    def __init__(self, read_source, *, persistent_control=lambda: False, safety_state=lambda: False,
                 keyboard_active=lambda: False, keyboard_collision_override=lambda: False,
                 monotonic=time.monotonic, queue_ttl=5., admission_guard=lambda owner: None):
        if not isinstance(queue_ttl, (int, float)) or isinstance(queue_ttl, bool) or not 0 < queue_ttl <= 60:
            raise ValueError("Queue TTL must be within (0, 60] seconds")
        self._source, self._persistent, self._safety_state = read_source, persistent_control, safety_state
        self._keyboard_active = keyboard_active
        self._keyboard_collision_override = keyboard_collision_override
        self._admission_guard = admission_guard
        self._clock, self._queue_ttl = monotonic, queue_ttl
        self._lock, self._local = threading.RLock(), threading.local()
        self._owner, self._epoch = None, 0
        self._nonce = object()
        self._legacy, self._execution, self._safety_active = 0, 0, 0
        self._exclusive_legacy = False
        self._safety_latched = False
        self._collision_latched = False

    def _read_source(self):
        return _freeze(self._source())

    def _external_admission(self, owner):
        # Network/storage probes must never hold the short metadata lock used
        # by independent emergency braking. Recheck identity/epoch afterwards.
        with self._lock:
            observed = self._epoch, self._read_source()
        self._admission_guard(owner)
        return observed

    def _verify_admission(self, observed):
        if observed != (self._epoch, self._read_source()):
            self._deny("admission_source_changed", "Safety state or native source changed during admission")

    def source(self):
        """Capture a local identity for source-bound callbacks; no engine RPC."""
        with self._lock:
            return self._read_source()

    def check_legacy(self, ticket):
        with self._lock:
            current = getattr(self._local, "context", None)
            if not current or current[0] != "legacy" or current[1] is not ticket:
                self._deny("invalid_owner", "Legacy ticket is not held by this operation")
            if ticket.epoch != self._epoch or ticket.source != self._read_source():
                self._deny("source_changed", "Legacy response belongs to an old source/epoch")
            if self._latched() and not (current[2] or self.manual_collision_override()):
                self._deny("safety_latched", "Safety stop blocks legacy writes")

    def check_legacy_owner(self):
        current = getattr(self._local, "context", None)
        self.check_legacy(current[1] if current else None)

    def cancel_legacy_loop(self, callback):
        """Cancel intent may interrupt a legacy REST wait, but cannot claim a lease."""
        with self._lock:
            if self._owner is not None or self._execution:
                self._deny("mutation_busy", "Execution owner controls loop state")
            callback()

    def _deny(self, code, message):
        raise MutationDenied(code, message)

    def _latched(self):
        return self._safety_latched or bool(self._safety_state())

    def manual_collision_override(self):
        with self._lock:
            current = getattr(self._local, "context", None)
            return bool(current and current[0] == "legacy" and current[3] and self._allows_collision_override())

    def _allows_collision_override(self):
        return (not self._safety_latched or self._collision_latched) and self._keyboard_collision_override()

    def keyboard_safety_blocked(self):
        with self._lock:
            return self._latched() and not self._allows_collision_override()

    def claim(self, owner_id):
        if not isinstance(owner_id, str) or not 0 < len(owner_id) <= 256:
            raise ValueError("An existing execution owner ID is required")
        admission = self._external_admission(owner_id)
        with self._lock:
            self._verify_admission(admission)
            if self._owner is not None or self._legacy or self._execution or self._safety_active:
                self._deny("mutation_busy", "Another operation still owns world mutation")
            if self._keyboard_active():
                self._deny("keyboard_active", "Keyboard control must be released before claiming execution")
            if self._persistent():
                self._deny("persistent_control", "Stop and confirm legacy autopilot/AI control before claiming execution")
            if self._latched():
                self._deny("safety_latched", "Safety stop requires explicit reconciliation before execution")
            self._epoch += 1
            self._owner = _Ticket(self._nonce, self._epoch, self._read_source(), owner_id)
            return self._owner

    def check(self, ticket):
        with self._lock:
            if ticket is not self._owner or ticket is None:
                self._deny("invalid_owner", "World execution ticket is no longer current")
            if ticket.epoch != self._epoch or ticket.source != self._read_source():
                self._deny("source_changed", "World identity or ownership epoch changed")
            if self._latched():
                self._deny("safety_latched", "Safety stop blocks further execution writes")

    def handoff(self, ticket, adopt_local, verify_after):
        """Replace a ticket only inside its owning native thread's execution.

        Callbacks only adopt/read local handles. SDK writes must have already
        completed under the old guard. Failure retains isolation; old tickets
        never become valid again merely because a later source happens to match.
        """
        with self._lock:
            self.check(ticket)
            context = getattr(self._local, "context", None)
            if context != ("execution", ticket) or self._execution != 1:
                self._deny("invalid_handoff_owner", "Only the active execution thread may hand off its source")
            if not callable(adopt_local) or not callable(verify_after):
                self._deny("invalid_handoff", "Local adoption and identity verification are required")
            try:
                adopt_local()
                verify_after()
                updated = replace(ticket, source=self._read_source())
                self._owner = updated
                self._local.context = ("execution", updated)
                return updated
            except BaseException:
                # A partial adoption can follow a native world change. Never
                # restore the old ticket or grant a new control context.
                self._epoch += 1
                raise

    def release(self, ticket):
        with self._lock:
            if ticket is not self._owner or ticket is None:
                self._deny("invalid_owner", "No matching execution ownership to release")
            if self._execution or self._legacy or self._safety_active:
                self._deny("mutation_busy", "Native mutation has not actually finished")
            self._owner = None
            self._epoch += 1

    @contextmanager
    def execution(self, ticket):
        with self._lock:
            self.check(ticket)
            current = getattr(self._local, "context", None)
            if current is not None:
                if current[0] != "execution" or current[1] is not ticket:
                    self._deny("invalid_owner", "Cannot cross legacy and execution authority")
                nested = True
            else:
                if self._execution or self._legacy or self._safety_active:
                    self._deny("mutation_busy", "A native mutation is already in flight")
                self._execution += 1
                self._local.context = ("execution", ticket)
                nested = False
        try:
            yield ticket
        finally:
            if not nested:
                with self._lock:
                    self._local.context = None
                    self._execution -= 1

    @contextmanager
    def legacy(self, *, allow_safety=False, exclusive=False, keyboard=False, _queued_ticket=None):
        local = getattr(self._local, "context", None)
        admission = self._external_admission(None) if local is None else None
        with self._lock:
            if admission is not None:
                self._verify_admission(admission)
            if _queued_ticket is not None:
                self._verify_queued(_queued_ticket)
            current = getattr(self._local, "context", None)
            if current is not None:
                if current[0] != "legacy" or current[1].epoch != self._epoch:
                    self._deny("invalid_owner", "Legacy mutation cannot run inside execution or an invalidated operation")
                if self._latched() and not (allow_safety or current[2] or self.manual_collision_override()):
                    self._deny("safety_latched", "Safety stop blocks ordinary legacy control")
                ticket, nested = current[1], True
            else:
                if self._owner is not None or self._execution or self._safety_active or self._exclusive_legacy or (exclusive and self._legacy):
                    self._deny("mutation_busy", "World is owned or a native legacy operation is still in flight")
                if self._latched() and not (allow_safety or (keyboard and self._allows_collision_override())):
                    self._deny("safety_latched", "Safety stop requires an explicit reset")
                if self._keyboard_active() and not keyboard:
                    self._deny("keyboard_active", "Keyboard control must be released before another vehicle operation")
                ticket = _Ticket(self._nonce, self._epoch, self._read_source())
                self._local.context = ("legacy", ticket, allow_safety, keyboard)
                self._exclusive_legacy = exclusive
                self._legacy += 1
                nested = False
        try:
            yield ticket
        finally:
            if not nested:
                with self._lock:
                    self._local.context = None
                    self._legacy -= 1
                    if exclusive:
                        self._exclusive_legacy = False
                    if ticket.source != self._read_source():
                        self._epoch += 1

    def reserve(self, *, require_idle=False):
        admission = self._external_admission(None)
        with self._lock:
            self._verify_admission(admission)
            if self._owner is not None or self._execution:
                self._deny("mutation_busy", "Leased world cannot accept legacy queued work")
            if require_idle and (self._legacy or self._safety_active or self._latched()
                    or self._persistent() or self._keyboard_active()):
                self._deny("opendrive_world_busy", "Stop active world controls before loading OpenDRIVE")
            return _Ticket(self._nonce, self._epoch, self._read_source(), deadline=self._clock() + self._queue_ttl)

    @contextmanager
    def queued(self, ticket, *, exclusive=False):
        with self.legacy(exclusive=exclusive, _queued_ticket=ticket):
            yield ticket

    def _verify_queued(self, ticket):
        if (not isinstance(ticket, _Ticket) or ticket.nonce is not self._nonce or ticket.owner is not None or ticket.deadline is None
                or ticket.epoch != self._epoch or ticket.source != self._read_source()):
            self._deny("queued_source_changed", "Queued operation belongs to an old world/ownership epoch")
        if self._clock() >= ticket.deadline:
            self._deny("queued_expired", "Queued operation expired before it could execute")

    @contextmanager
    def safety(self, source, *, read_source=None, keep_manual_control=None):
        with self._lock:
            current_source = _freeze(read_source()) if read_source is not None else self._read_source()
            if _freeze(source) != current_source:
                self._deny("safety_source_changed", "Old collision source cannot stop the current vehicle")
            independent_stop = (self._safety_latched and not self._collision_latched
                                or self._safety_state() and not self._keyboard_collision_override())
            brake = independent_stop or not (keep_manual_control and keep_manual_control())
            if brake:
                self._collision_latched = keep_manual_control is not None and not independent_stop
                self._safety_latched = True
                self._epoch += 1
                self._safety_active += 1
        try:
            yield brake
        finally:
            if brake:
                with self._lock:
                    self._safety_active -= 1

    def clear_safety(self):
        """Only explicit unleased reset may clear a safety latch, never claim."""
        with self._lock:
            current = getattr(self._local, "context", None)
            if self._owner is not None or self._execution or self._safety_active or not current or current[0] != "legacy" or not current[2]:
                self._deny("reset_required", "Clear safety only inside a completed explicit legacy reset")
            if self._safety_state():
                self._deny("safety_latched", "Platform safety state has not been reset")
            self._safety_latched = False
            self._collision_latched = False

    def protect(self, callback=None, *, allow_safety=False):
        def decorate(function):
            @wraps(function)
            def wrapped(*args, **kwargs):
                with self.legacy(allow_safety=allow_safety):
                    return function(*args, **kwargs)
            wrapped.__signature__ = inspect.signature(function, eval_str=True)
            return wrapped
        return decorate(callback) if callback is not None else decorate

    def snapshot(self):
        with self._lock:
            return {"owned": self._owner is not None, "ownerId": self._owner.owner if self._owner else None,
                "legacyInFlight": self._legacy + self._safety_active, "executionInFlight": self._execution,
                "epoch": self._epoch, "safetyLatched": self._latched()}
