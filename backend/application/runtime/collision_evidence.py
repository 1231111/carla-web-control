"""Collect native collision callbacks within one managed CARLA Run."""
from __future__ import annotations

import math
from threading import Lock


SCHEMA = "aw-hil.carla-collision-evidence/1"
CAPACITY = 128


def _native_id(value):
    return type(value) is int and 0 <= value <= (1 << 32) - 1


def _finite(value):
    return type(value) in (float, int) and abs(value) <= 1e308


class CollisionEvidence:
    def __init__(self):
        self._lock = Lock()
        self._active = None
        self._sealed = None

    def begin(self, binding, source, sensor_id, frame, simulation_time, step_seconds):
        with self._lock:
            self._active = {
                "source": source, "header": {
                    "schemaVersion": SCHEMA, "runId": binding["runId"],
                    "recordId": binding["runRecordId"], "gatewayId": binding["gatewayId"],
                    "worldId": binding["source"]["worldId"], "egoId": binding["source"]["egoId"],
                    "sensorId": sensor_id, "startFrame": frame},
                "frame": frame, "startTime": simulation_time, "dt": step_seconds,
                "pendingFrame": None, "events": {}, "droppedCount": 0,
                "latched": False, "stopping": False,
            }

    def stop_required(self):
        with self._lock:
            return self._active is not None and self._active["latched"]

    def admit_tick(self, frame):
        """Take ownership of one pending frame without holding the lock during RPC."""
        with self._lock:
            active = self._active
            if active is None:
                return True
            if active["latched"]:
                return False
            if active["pendingFrame"] is not None or frame != active["frame"] + 1:
                raise RuntimeError("Collision evidence received an unexpected tick admission")
            active["pendingFrame"] = frame
            return True

    def confirm_tick(self, frame):
        with self._lock:
            active = self._active
            if active is None:
                return False
            if active["pendingFrame"] != frame:
                raise RuntimeError("Collision evidence received an unexpected tick confirmation")
            active["pendingFrame"], active["frame"] = None, frame
            return active["latched"]

    def observe(self, event, source):
        """Route a collision to its Run; return false for ordinary safety handling."""
        frame = getattr(event, "frame", None)
        if type(frame) is not int or not 0 <= frame <= (1 << 53) - 1 or source is None:
            return False
        with self._lock:
            # Completed Run callbacks can arrive after an async restore; they
            # cannot mutate a sealed receipt or cause a second stop.
            if self._sealed and self._sealed[0] == source and self._sealed[1] < frame <= self._sealed[2]:
                return True
            active = self._active
            if active is None or active["source"] != source:
                return False
            actor_id = getattr(getattr(event, "actor", None), "id", None)
            if not _native_id(actor_id) or actor_id != active["header"]["egoId"]:
                return False
            if not active["header"]["startFrame"] < frame <= (active["pendingFrame"] or active["frame"]):
                # The restored async world can produce new contacts during the
                # stop RPC. The owned stop already commanded full braking.
                return active["stopping"] and frame > active["frame"]
            active["latched"] = True
            other = getattr(event, "other_actor", None)
            other_id, other_type = getattr(other, "id", None), getattr(other, "type_id", None)
            if _native_id(other_id) and (frame, other_id) in active["events"]:
                return True
            simulation_time = getattr(event, "timestamp", None)
            expected = active["startTime"] + (frame - active["header"]["startFrame"]) * active["dt"]
            vector = getattr(event, "normal_impulse", None)
            impulse = {axis: getattr(vector, axis, None) for axis in "xyz"}
            if (len(active["events"]) >= CAPACITY or not _native_id(other_id) or other_id == actor_id
                    or not isinstance(other_type, str) or not 0 < len(other_type) <= 128
                    or not other_type.isascii() or not other_type.isprintable()
                    or not _finite(simulation_time)
                    or not math.isclose(simulation_time, expected, abs_tol=1e-6, rel_tol=0.)
                    or not all(_finite(value) for value in impulse.values())):
                active["droppedCount"] += 1
                return True
            active["events"][(frame, other_id)] = {
                "frame": frame, "simulationTime": simulation_time, "otherActorId": other_id,
                "otherActorType": other_type, "normalImpulse": impulse,
            }
            return True

    def restore_async(self):
        with self._lock:
            if self._active is not None:
                self._active["stopping"] = True

    def finish(self):
        with self._lock:
            active, self._active = self._active, None
            if active is None:
                return None
            header, end = active["header"], active["frame"]
            self._sealed = (active["source"], header["startFrame"], end)
            return {**header, "endFrame": end, "droppedCount": active["droppedCount"],
                    "events": [value for _, value in sorted(active["events"].items())]}

    def abort(self):
        with self._lock:
            self._active = None
