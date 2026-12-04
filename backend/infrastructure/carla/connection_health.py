"""Small, read-only health state and bounded reconnect admission.

No CARLA imports or engine calls. A reachable port is transport evidence only;
RPC probes, frame progress and sensor freshness are independent observations.
"""
from __future__ import annotations

import threading
import time


class ConnectionHealth:
    def __init__(self, *, clock=time.monotonic, failure_threshold=3,
                 rpc_stale_after=30.0, frame_stale_after=8.0, cooldown=15.0):
        self._clock = clock
        self._lock = threading.Lock()
        self.failure_threshold = failure_threshold
        self.rpc_stale_after = rpc_stale_after
        self.frame_stale_after = frame_stale_after
        self.cooldown = cooldown
        self._last_rpc = None
        self._last_success = None
        self._failures = 0
        self._error = None
        self._world_id = None
        self._frame = None
        self._frame_world = None
        self._frame_at = None
        self._inflight = False
        self._retry_at = 0.0
        self._rpc_observation_sequence = 0
        self._last_rpc_ok = None

    def observe_rpc(self, healthy, *, world_id=None, error=None):
        now = self._clock()
        with self._lock:
            self._last_rpc = now
            self._rpc_observation_sequence += 1
            self._last_rpc_ok = bool(healthy)
            if healthy:
                self._last_success = now
                self._failures = 0
                self._error = None
                self._world_id = world_id
            else:
                self._failures += 1
                self._error = str(error or "CARLA RPC probe failed")

    def observe_frame(self, frame, *, world_id=None):
        if not isinstance(frame, int) or isinstance(frame, bool) or frame < 0:
            return
        with self._lock:
            if world_id != self._frame_world or self._frame is None or frame > self._frame:
                self._frame_world, self._frame = world_id, frame
                self._frame_at = self._clock()

    def begin_reconnect(self):
        with self._lock:
            if (self._inflight or self._failures < self.failure_threshold
                    or self._clock() < self._retry_at):
                return False
            self._inflight = True
            return True

    def finish_reconnect(self):
        with self._lock:
            self._inflight = False
            self._retry_at = self._clock() + self.cooldown

    def clear(self):
        """Clear measurements without releasing a currently running reconnect."""
        with self._lock:
            self._last_rpc = self._last_success = None
            self._failures = 0
            self._error = None
            self._world_id = self._frame_world = self._frame = self._frame_at = None
            self._last_rpc_ok = None

    def snapshot(self, *, transport_open, world_id=None, session_present=False,
                 sensor_statuses=None):
        now = self._clock()
        with self._lock:
            rpc_age = None if self._last_success is None else max(0.0, now - self._last_success)
            frame_age = None if self._frame_at is None else max(0.0, now - self._frame_at)
            world_matches = self._world_id == world_id and session_present
            verified = (transport_open and world_matches and rpc_age is not None
                        and rpc_age < self.rpc_stale_after and self._failures < self.failure_threshold)
            if not transport_open or not session_present:
                status = "disconnected"
            elif self._last_success is None:
                status = "waiting"
            elif not verified:
                status = "unhealthy"
            elif self._failures:
                status = "degraded"
            elif frame_age is None:
                status = "waiting_frame"
            elif self._frame_world != world_id or frame_age >= self.frame_stale_after:
                status = "stalled"
            else:
                status = "healthy"
            return {
                "status": status, "connected": bool(verified),
                "transport_open": bool(transport_open),
                "rpc_status": "healthy" if verified and not self._failures else "suspect" if verified else "unverified",
                "rpc_age_ms": None if rpc_age is None else round(rpc_age * 1000, 1),
                "consecutive_failures": self._failures,
                "failure_threshold": self.failure_threshold,
                "rpc_observation_sequence": self._rpc_observation_sequence,
                "last_rpc_ok": self._last_rpc_ok,
                "rpc_stale_after_ms": self.rpc_stale_after * 1000,
                "frame_stale_after_ms": self.frame_stale_after * 1000,
                "frame": self._frame if self._frame_world == world_id else None,
                "frame_age_ms": None if frame_age is None else round(frame_age * 1000, 1),
                "frame_progressing": bool(self._frame_world == world_id and frame_age is not None and frame_age < self.frame_stale_after),
                "reconnecting": self._inflight, "last_error": self._error,
                "sensors": dict(sensor_statuses or {}),
            }
