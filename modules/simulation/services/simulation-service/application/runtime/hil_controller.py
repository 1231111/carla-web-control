"""Isolated controller port. Never connects to a bus or owns an actor or clock step.

An injected fixture exposes plain isolated/connected/interlock/heartbeat_ns fields
and exchange(request, *, timeout_ms). Its heartbeat and response timestamps use
the supplied monotonic clock domain. timestampMs is the observation's simulation
time. A fault latches a full-brake action for the rest of this controller's life.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re
import secrets
import threading
import time
from typing import Protocol


SCHEMA = "aw-hil.isolated-controller/1"
_INPUTS = ("speedMps", "yawDeg")
_OUTPUTS = ("throttle", "brake", "steer")
_UNIT_FACTORS = {
    "speedMps": {"m/s": 1., "km/h": 3.6},
    "yawDeg": {"deg": 1., "rad": math.pi / 180},
    **{key: {"ratio": 1., "%": 100.} for key in _OUTPUTS},
}


class IsolatedTransport(Protocol):
    isolated: bool
    connected: bool
    interlock: bool
    heartbeat_ns: int

    def exchange(self, request: dict, *, timeout_ms: int) -> dict: ...


def _stop():
    return {"throttle": 0., "brake": 1., "steer": 0.}


def _integer(v, high=2**63 - 1):
    return type(v) is int and 0 <= v <= high


def _number(v, low, high):
    return type(v) in (int, float) and low <= v <= high and math.isfinite(v)


def _validate_map(mapping):
    if type(mapping) is not dict or set(mapping) != set(_UNIT_FACTORS):
        raise ValueError("A complete HIL signal map is required")
    names = set()
    for key, row in mapping.items():
        if (type(row) is not dict or set(row) != {"name", "unit"} or type(row["name"]) is not str
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,63}", row["name"])
                or row["name"] in names or type(row["unit"]) is not str
                or row["unit"] not in _UNIT_FACTORS[key]):
            raise ValueError("Invalid HIL signal identity or incompatible physical unit")
        names.add(row["name"])
    return hashlib.sha256(json.dumps(mapping, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class _Fault(Exception):
    pass


class HilController:
    """One Run, one outstanding exchange, no reset or replay of uncertain results."""

    def __init__(self, run_id, *, transport: IsolatedTransport | None = None,
                 clock_ns=time.monotonic_ns, signal_map=None, timeout_ms=20, heartbeat_ms=100):
        if (type(run_id) is not str or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}", run_id)
                or not _integer(timeout_ms, 1000) or not timeout_ms
                or not _integer(heartbeat_ms, 10000) or not heartbeat_ms or not callable(clock_ns)):
            raise ValueError("Invalid Run or controller clock limits")
        self._run = run_id
        self._transport = transport
        self._clock = clock_ns
        self._mapping = deepcopy(signal_map)
        self._map_hash = None if signal_map is None else _validate_map(self._mapping)
        self._timeout_ms = timeout_ms
        self._heartbeat_limit = heartbeat_ms * 1_000_000
        self._frame = self._stamp = None
        self._last_clock = self._last_heartbeat = 0
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._busy = False
        self._isolated = False
        self._reason = "disconnected" if transport is None else "missing_signal_map" if signal_map is None else ""
        self.status()

    def _trip(self, reason):
        self._reason = self._reason or reason
        self._wake.set()
        return _stop()

    def _health(self):
        link = self._transport
        self._isolated = getattr(link, "isolated", None) is True
        if not self._isolated:
            raise _Fault("isolation_required")
        if link.connected is not True:
            raise _Fault("disconnected")
        if link.interlock is not True:
            raise _Fault("interlock_open")
        now = self._clock()
        if not _integer(now) or now < self._last_clock:
            raise _Fault("invalid_clock")
        beat = link.heartbeat_ns
        if not _integer(beat) or beat < self._last_heartbeat or not 0 <= now - beat < self._heartbeat_limit:
            raise _Fault("stale_heartbeat")
        self._last_clock, self._last_heartbeat = now, beat
        return now

    def admits(self, run_id, signal_map_hash):
        state = self.status()
        return (self._run == run_id and state["ready"] and state["isolated"]
                and state["signalMapHash"] is not None and state["signalMapHash"] == signal_map_hash)

    def status(self):
        with self._lock:
            if not self._reason:
                try:
                    self._health()
                except _Fault as exc:
                    self._trip(str(exc))
                except Exception:
                    self._trip("health_unavailable")
            return {"mode": "hil", "ready": not self._reason and not self._busy,
                    "locked": bool(self._reason), "reason": self._reason,
                    "frame": self._frame, "signalMapHash": self._map_hash,
                    "isolated": self._isolated, "productionAccepted": False}

    def close(self):
        """Permanently invalidate outstanding work. The injected fixture owns its lifetime."""
        with self._lock:
            self._trip("closed")

    def _request(self, observation, now):
        if (type(observation) is not dict or set(observation) != {"runId", "frame", "timestampMs", *_INPUTS}
                or observation["runId"] != self._run
                or not _integer(observation["frame"], 2**53 - 1)
                or not _integer(observation["timestampMs"], 2**53 - 1)
                or not _number(observation["speedMps"], 0, 200)
                or not _number(observation["yawDeg"], -360, 360)):
            raise _Fault("invalid_observation")
        if self._frame is not None and (observation["frame"] != self._frame + 1
                                        or observation["timestampMs"] <= self._stamp):
            raise _Fault("out_of_order")
        self._frame, self._stamp = observation["frame"], observation["timestampMs"]
        binding = {"schemaVersion": SCHEMA, "runId": self._run, "frame": self._frame,
                   "timestampMs": self._stamp, "nonce": secrets.token_hex(16), "signalMapHash": self._map_hash,
                   "sentNs": now, "deadlineNs": now + self._timeout_ms * 1_000_000}
        signals = {}
        for key in _INPUTS:
            mapping = self._mapping[key]
            unit = mapping["unit"]
            signals[mapping["name"]] = {"unit": unit, "value": observation[key] * _UNIT_FACTORS[key][unit]}
        return binding, signals

    def _decode(self, reply, binding, now, earliest_beat):
        if (type(reply) is not dict
                or set(reply) != {*binding, "issuedNs", "heartbeatNs", "interlock", "signals"}
                or any(type(reply[k]) is not type(value) or reply[k] != value for k, value in binding.items())):
            raise _Fault("reply_binding_mismatch")
        if reply["interlock"] is not True:
            raise _Fault("interlock_open")
        issued, beat = reply["issuedNs"], reply["heartbeatNs"]
        if not _integer(issued) or not binding["sentNs"] <= issued <= now:
            raise _Fault("stale_reply")
        if not _integer(beat) or not earliest_beat <= beat <= issued or now - beat >= self._heartbeat_limit:
            raise _Fault("stale_heartbeat")
        values = reply["signals"]
        if type(values) is not dict or set(values) != {self._mapping[k]["name"] for k in _OUTPUTS}:
            raise _Fault("invalid_signals")
        action = {}
        for key in _OUTPUTS:
            mapping = self._mapping[key]
            signal, unit = values[mapping["name"]], mapping["unit"]
            factor = _UNIT_FACTORS[key][unit]
            if (type(signal) is not dict or set(signal) != {"unit", "value"} or signal["unit"] != unit
                    or not _number(signal["value"], -factor if key == "steer" else 0., factor)):
                raise _Fault("invalid_signals")
            action[key] = signal["value"] / factor
        if action["throttle"] and action["brake"]:
            raise _Fault("conflicting_pedals")
        self._last_heartbeat = max(self._last_heartbeat, beat)
        return action

    def action(self, observation):
        """Return a normalized action only. A late exchange can never publish a second result."""
        deadline = time.monotonic_ns() + self._timeout_ms * 1_000_000
        with self._lock:
            if self._reason:
                return _stop()
            if self._busy:
                return self._trip("concurrent_exchange")
            try:
                binding, signals = self._request(observation, self._health())
                earliest_beat = self._last_heartbeat
            except _Fault as exc:
                return self._trip(str(exc))
            except Exception:
                return self._trip("health_unavailable")
            self._busy = True
            self._wake.clear()

        # A fixture may ignore its timeout. Bound the caller independently, latch on
        # expiry, and leave a late worker no access to future decisions.
        responses = []

        def exchange():
            try:
                if time.monotonic_ns() < deadline and not self._wake.is_set():
                    result = self._transport.exchange({**binding, "signals": signals}, timeout_ms=self._timeout_ms)
                    responses.append(deepcopy(result))
            except Exception:
                pass  # Never expose transport exception text or credentials.
            finally:
                self._wake.set()

        try:
            threading.Thread(target=exchange, daemon=True, name="isolated-hil-exchange").start()
            signaled = self._wake.wait(max(0., (deadline - time.monotonic_ns()) / 1e9))
            with self._lock:
                if self._reason:
                    return _stop()
                now = self._health()
                # On Windows the timed wait may expire before the next monotonic
                # clock sample reaches the requested nanosecond. A response arriving
                # after that wait is already late, even if the worker appended it.
                if not signaled or now >= binding["deadlineNs"] or time.monotonic_ns() >= deadline:
                    return self._trip("deadline_expired")
                if not responses:
                    return self._trip("transport_failure")
                return self._decode(responses[0], binding, now, earliest_beat)
        except _Fault as exc:
            with self._lock:
                return self._trip(str(exc))
        except Exception:
            with self._lock:
                return self._trip("transport_failure")
        finally:
            with self._lock:
                self._busy = False
