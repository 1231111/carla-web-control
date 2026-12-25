"""Source-bound, time-limited keyboard driving for the CARLA workstation."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import logging
import threading
import time

from application.runtime.mutation_gate import MutationDenied
from domain.simulation_entity.models import ManualEgoVehicleControlCommand


logger = logging.getLogger("aistar.backend.keyboard_control")
STOP = ManualEgoVehicleControlCommand(throttle=0, steer=0, brake=1, reverse=False, hand_brake=False)


@dataclass(frozen=True)
class KeyboardLease:
    source: tuple
    session_id: str
    seq: int
    deadline: float


class KeyboardControl:
    def __init__(self, gate, read_source, apply, *, can_drive=lambda: True,
                 source_replaced=lambda _source: False, clock=time.monotonic, ttl=.9):
        self._gate, self._read_source, self._apply = gate, read_source, apply
        self._can_drive, self._source_replaced, self._clock, self._ttl = can_drive, source_replaced, clock, ttl
        self._lease: KeyboardLease | None = None
        self._retired = deque(maxlen=128)
        self._shutdown = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._stop_error = False

    @property
    def active(self):
        # Gate callers must not acquire a second lock while holding its lock.
        return self._lease is not None

    def is_controlling(self):
        lease = self._lease
        return bool(lease and self._clock() < lease.deadline and lease.source == self._read_source()
                    and self._can_drive())

    def observation_session(self):
        lease = self._lease
        return lease.session_id if lease and self.is_controlling() and self._lease is lease else None

    def _retire(self):
        if self._lease is not None:
            self._retired.append((self._lease.source, self._lease.session_id))
            self._lease = None
        self._stop_error = False

    def _stale(self):
        lease = self._lease
        if lease is None:
            return False
        if lease.source != self._read_source() or self._gate.keyboard_safety_blocked():
            return True
        return False

    def _stop_if_due(self, *, force=False):
        lease = self._lease
        if lease is None or (not force and self._clock() < lease.deadline and not self._stale()):
            return
        with self._gate.legacy(exclusive=True, keyboard=True, allow_safety=True):
            if self._lease is not lease:
                return
            if self._stale():
                # An independent safety stop owns its brake. A replacement source
                # must never receive packets (including stops) from the old one.
                self._retire()
                return
            if force or self._clock() >= lease.deadline:
                try:
                    self._apply(STOP)
                except Exception:
                    if not self._source_replaced(lease.source):
                        raise
                self._retire()

    def submit(self, expected_source, session_id, seq, command, *, release=False):
        with self._gate.legacy(exclusive=True, keyboard=True) as ticket:
            current = self._read_source()
            if current is None or current[:3] != expected_source:
                raise MutationDenied("source_changed", "键盘控制的车辆或连接已变化，请重新启用。")
            self._stop_if_due()
            lease = self._lease
            if lease is not None and lease.session_id != session_id:
                raise MutationDenied("keyboard_active", "另一键盘会话正在控制车辆。")
            if lease is not None and seq <= lease.seq:
                raise MutationDenied("keyboard_sequence", "键盘指令已过期，请重新启用。")
            if lease is None and (current, session_id) in self._retired:
                raise MutationDenied("keyboard_expired", "键盘控制已停止，请重新启用。")
            if release and lease is None:
                raise MutationDenied("keyboard_expired", "键盘控制会话已结束。")
            if lease is None and (seq != 1 or command.throttle != 0 or command.steer != 0 or command.brake != 1):
                raise MutationDenied("keyboard_sequence", "必须先发送键盘停车指令才能启用。")
            if not self._can_drive():
                raise MutationDenied("keyboard_active", "请先结束算法控制再启用键盘。")
            self._gate.check_legacy(ticket)
            # A call which times out may still have applied. Activate the
            # stop timer before the native call so failure also leads to braking.
            deadline = self._clock() + (0 if release else self._ttl)
            self._lease = KeyboardLease(current, session_id, seq, deadline)
            self._wake.set()
            self._apply(STOP if release else command)
            self._gate.check_legacy(ticket)
            if release:
                self._retire()
            return {"ok": True, "seq": seq, "active": not release}

    def _watch(self):
        while not self._shutdown.is_set():
            self._wake.wait(.05 if self.active else None)
            self._wake.clear()
            try:
                self._stop_if_due()
            except MutationDenied:
                continue
            except Exception:
                if not self._stop_error:
                    logger.exception("Could not apply keyboard timeout brake")
                    self._stop_error = True

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._shutdown.clear()
        self._thread = threading.Thread(target=self._watch, name="carla-keyboard-timeout", daemon=True)
        self._thread.start()

    def close(self):
        self._shutdown.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=.2)
        try:
            self._stop_if_due(force=True)
        except Exception:
            logger.exception("Could not apply keyboard brake during gateway shutdown")
