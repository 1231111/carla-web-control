"""One bounded snapshot collector, independent of HTTP/WebSocket consumers.

Native calls may block. Exactly one daemon owns collection; readers never
wait for it and stop/start cannot create additional blocked collectors.
"""
from __future__ import annotations

from copy import deepcopy
import threading
import time
from typing import Callable


class LatestSnapshotCache:
    def __init__(self, collect: Callable[[], dict], *, interval=2.0, stale_after=3.0,
                 clock=time.time, monotonic=time.monotonic, read_telemetry=None,
                 deduplicate_frame=False, duration_clock=None):
        self._collect = collect
        # Optional callback-only overlay: sensor arrivals have their own clock
        # and must not age behind slower world/Actor RPC collection. This must
        # only read bounded local memory, never call the engine or probe ports.
        self._read_telemetry = read_telemetry
        self._interval = max(0.01, float(interval))
        self._stale_after = max(0.01, float(stale_after))
        self._clock, self._monotonic = clock, monotonic
        self._duration_clock = duration_clock or monotonic
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._enabled = False
        self._generation = 0
        self._snapshot = None
        self._captured = self._completed = self._updated_at = None
        self._collection_ms = None
        self._sequence = 0
        self._in_flight = False
        self._last_error = self._reason = None
        self._deduplicate_frame = bool(deduplicate_frame)
        self._duplicates = self._rejected_frames = 0

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._enabled = True
            self._generation += 1
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(self._stop,),
                                            daemon=True, name="carla-status-collector")
            self._thread.start()
            return True

    def stop(self, join_timeout=0.1):
        with self._lock:
            self._enabled = False
            self._generation += 1
            self._stop.set()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(max(0.0, float(join_timeout)))
        return thread is None or not thread.is_alive()

    def invalidate(self, reason="状态来源已改变"):
        with self._lock:
            self._generation += 1
            self._snapshot = None
            self._captured = self._completed = self._updated_at = None
            self._collection_ms = None
            self._last_error = None
            self._reason = str(reason)

    def _run(self, stop):
        while not stop.is_set():
            started, wall_started = self._monotonic(), self._clock()
            duration_started = self._duration_clock()
            with self._lock:
                if not self._enabled or stop is not self._stop:
                    return
                generation = self._generation
                self._in_flight = True
            try:
                snapshot = self._collect()
                if not isinstance(snapshot, dict):
                    raise TypeError("CARLA status collector must return a dictionary")
                snapshot = deepcopy(snapshot)
                error = None
            except Exception as exc:
                snapshot, error = None, str(exc)
            completed = self._monotonic()
            with self._lock:
                self._in_flight = False
                if stop.is_set() or not self._enabled or stop is not self._stop:
                    return
                if generation == self._generation:
                    self._collection_ms = round(max(0, self._duration_clock() - duration_started) * 1000, 2)
                    self._last_error = error
                    if snapshot is not None:
                        publish = True
                        if self._deduplicate_frame and self._snapshot is not None:
                            identity = lambda value: (value.get("world_id"), (value.get("ego") or {}).get("id"))
                            old_frame, new_frame = self._snapshot.get("frame_id"), snapshot.get("frame_id")
                            same_source = identity(snapshot) == identity(self._snapshot)
                            if same_source and new_frame == old_frame:
                                self._duplicates += 1
                                publish = False
                            if (same_source and isinstance(old_frame, int) and isinstance(new_frame, int)
                                    and new_frame < old_frame):
                                self._rejected_frames += 1
                                publish = False
                        if publish:
                            self._snapshot = snapshot
                            self._captured, self._completed = started, completed
                            self._updated_at = wall_started
                            self._sequence += 1
                            self._reason = None
            stop.wait(max(0.01, self._interval - (completed - started)))

    def revision(self):
        """Opaque, tiny change token; no payload copy or telemetry reader."""
        with self._lock:
            return (self._generation, self._sequence, self._enabled, self._last_error, self._reason)

    def _freshness_locked(self, now):
        age_ms = max(0.0, now - self._captured) * 1000 if self._captured is not None else None
        state = ("stopped" if not self._enabled else "fault" if self._last_error else
                 "waiting" if self._captured is None else "stale"
                 if age_ms >= self._stale_after * 1000 else "live")
        return {"state": state, "age_ms": round(age_ms, 1) if age_ms is not None else None,
                "collection_ms": self._collection_ms, "updated_at": self._updated_at,
                "sequence": self._sequence, "in_flight": self._in_flight,
                "last_error": self._last_error, "message": self._reason}

    def read_freshness(self):
        """Health is O(1) regardless of Actor count, payload size or readers."""
        with self._lock:
            return self._freshness_locked(self._monotonic())

    def diagnostics(self):
        with self._lock:
            return {**self._freshness_locked(self._monotonic()), "duplicates": self._duplicates,
                    "rejected_frames": self._rejected_frames, "interval_ms": self._interval * 1000,
                    "deduplicate_frame": self._deduplicate_frame}

    def read_vehicle(self):
        """Read only the latest vehicle fields without world or sensor work.

        Fast-channel delivery must retain the collector's original timestamps;
        delivering the same observation again does not make it a new sample.
        """
        now = self._monotonic()
        with self._lock:
            source = self._snapshot if self._snapshot is not None else {}
            values = {key: source.get(key) for key in ("ego", "connected", "frame_id", "simulation_time")}
            if "world_id" in source:
                values["world_id"] = source["world_id"]
            snapshot = values
            captured = self._captured
            age_ms = max(0.0, now - captured) * 1000 if captured is not None else None
            if not self._enabled:
                state = "stopped"
            elif self._last_error:
                state = "fault"
            elif captured is None:
                state = "waiting"
            elif age_ms >= self._stale_after * 1000:
                state = "stale"
            else:
                state = "live"
            snapshot["status_freshness"] = {
                "state": state, "age_ms": round(age_ms, 1) if age_ms is not None else None,
                "collection_ms": self._collection_ms, "updated_at": self._updated_at,
                "sequence": self._sequence, "in_flight": self._in_flight,
                "last_error": self._last_error, "message": self._reason}
            snapshot["connection_observation"] = state
        # Publication replaces immutable owned dictionaries. Copy outside the
        # lock so an arbitrarily slow reader cannot delay the next frame.
        return deepcopy(snapshot)

    def read(self):
        now = self._monotonic()
        with self._lock:
            source = self._snapshot
            captured, completed = self._captured, self._completed
            age_ms = max(0.0, now - captured) * 1000 if captured is not None else None
            elapsed_ms = max(0.0, now - completed) * 1000 if completed is not None else 0.0
            if not self._enabled:
                state = "stopped"
            elif self._last_error:
                state = "fault"
            elif captured is None:
                state = "waiting"
            elif age_ms >= self._stale_after * 1000:
                state = "stale"
            else:
                state = "live"
            freshness = {"state": state, "age_ms": round(age_ms, 1) if age_ms is not None else None,
                         "collection_ms": self._collection_ms, "updated_at": self._updated_at,
                         "sequence": self._sequence, "in_flight": self._in_flight,
                         "last_error": self._last_error, "message": self._reason}
        snapshot = deepcopy(source) if source is not None else {}
        if not snapshot:
            snapshot = {"connected": None, "camera_online": False, "has_frame": False,
                        "ego": None, "actors": [], "phase": "等待状态采集"}
        snapshot["status_freshness"] = freshness
        snapshot["connection_observation"] = state
        telemetry = snapshot.get("sensor_telemetry")
        if isinstance(telemetry, dict) and isinstance(telemetry.get("sensors"), dict):
            for item in telemetry["sensors"].values():
                if not isinstance(item, dict):
                    continue
                age = item.get("age_ms")
                if isinstance(age, (float, int)) and not isinstance(age, bool):
                    item["age_ms"] = round(max(0, age) + elapsed_ms, 1)
                    if item.get("status") == "live" and item["age_ms"] >= 3000:
                        item.update(status="stale", message="超过 3 秒未收到新测量")
        health = snapshot.get("connection_health")
        if isinstance(health, dict):
            for key in ("rpc_age_ms", "frame_age_ms"):
                age = health.get(key)
                if isinstance(age, (int, float)) and not isinstance(age, bool):
                    health[key] = round(max(0, age) + elapsed_ms, 1)
            if health.get("frame_age_ms") is not None and health["frame_age_ms"] >= 8000:
                health["frame_progressing"] = False
                if health.get("status") == "healthy":
                    health["status"] = "stalled"
            health["observation_age_ms"] = freshness["age_ms"]
            health["observation_state"] = state
        if self._read_telemetry is not None:
            try:
                latest = self._read_telemetry()
                if not isinstance(latest, dict) or not isinstance(latest.get("sensors"), dict):
                    raise TypeError("Sensor telemetry reader must return a sensor snapshot")
                snapshot["sensor_telemetry"] = deepcopy(latest)
                if isinstance(health, dict):
                    health["sensors"] = {kind: item.get("status") for kind, item in latest["sensors"].items()
                                         if isinstance(item, dict)}
            except Exception as exc:
                snapshot["telemetry_error"] = str(exc)
                for item in (snapshot.get("sensor_telemetry") or {}).get("sensors", {}).values():
                    if isinstance(item, dict) and item.get("status") in {"live", "stale"}:
                        item.update(status="fault", message="传感器摘要读取失败")
        return snapshot
