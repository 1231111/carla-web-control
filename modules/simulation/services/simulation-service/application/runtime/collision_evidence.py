"""Collect native collision callbacks within one managed CARLA Run."""
from __future__ import annotations

import math
import hashlib
import json
from copy import deepcopy
from threading import Lock

from cluster_runtime.safety_observation import EVENT_VERSION, VERSION as RECEIPT_VERSION, validate_safety_receipt


SCHEMA = "aw-hil.carla-collision-evidence/1"
CAPACITY = 128


class CollisionFrameObservations:
    """Bounded native callback ledger, with explicit absence of native drain proof.

    Sequence numbers describe callback receive order, not an engine-generated
    sequence. Consequently they can expose duplicates/late arrivals and local
    loss, but cannot prove that CARLA delivered every event.
    """
    def __init__(self, run_id, vehicle_id, actor_id, sensor_id, *, capacity=CAPACITY,
                 expected_source_id=None):
        self.run_id, self.vehicle_id = run_id, vehicle_id
        self.actor_id, self.sensor_id = str(actor_id), sensor_id
        generated_source = "carla-collision:" + str(sensor_id) if sensor_id is not None else "carla-collision:missing"
        if expected_source_id is not None and (type(expected_source_id) is not str or not expected_source_id):
            raise ValueError("frozen collision source identity required")
        self.source_id = expected_source_id or generated_source
        self.capacity = min(CAPACITY, capacity)
        if self.capacity < 1:
            raise ValueError("positive collision observation capacity required")
        self._lock = Lock()
        self._events, self._seen, self._anomalies = {}, {}, []
        self._sequence, self._floor = 0, -1
        self._dropped = self._diagnostic_overflow = 0
        self._last_time = 0.
        self._fault = None
        self._fault_applied = False
        self._deferred = []
        self._delivery = None
        self._fault_delay = 1
        self._fault_conflicting = False
        self._fault_occurrence = "first"
        self._fault_count = 0
        self._ingress = {}
        self._native_by_signature = {}

    def configure_delivery(self, policy):
        """Apply a frozen evaluator-channel policy without changing native data."""
        expected = {"contractVersion", "graceFrames", "beyondGrace", "identicalDuplicates", "conflictingDuplicates", "droppedEvents"}
        if (type(policy) is not dict or set(policy) != expected
                or policy["contractVersion"] != "aw-hil.safety-event-delivery/1"
                or type(policy["graceFrames"]) is not int or not 1 <= policy["graceFrames"] <= 60
                or policy["beyondGrace"] != "fail-and-insufficient"
                or policy["identicalDuplicates"] != "deduplicate"
                or policy["conflictingDuplicates"] != "insufficient" or policy["droppedEvents"] != "insufficient"):
            raise ValueError("invalid frozen collision event-delivery policy")
        with self._lock:
            if self._sequence or self._floor >= 0:
                raise ValueError("event-delivery policy must be frozen before collection")
            self._delivery = deepcopy(policy)

    def configure_fault(self, kind, *, delay_frames=1, conflicting=False, occurrence="first"):
        if kind not in {"late", "drop", "duplicate"}:
            raise ValueError("unsupported frozen observation fault")
        if (type(delay_frames) is not int or not 1 <= delay_frames <= 60 or type(conflicting) is not bool
                or type(occurrence) is not str or occurrence not in {"first", "all"}):
            raise ValueError("invalid frozen collision delivery fault")
        with self._lock:
            self._fault = kind
            self._fault_delay, self._fault_conflicting = delay_frames, conflicting
            self._fault_occurrence = occurrence

    def fault_evidence(self):
        with self._lock:
            value = {"kind":self._fault,"sourceId":self.source_id,"applied":self._fault_applied,
                "nativeCallbacksOnly":True}
            if self._delivery is not None:
                value.update(policy=deepcopy(self._delivery), delayFrames=self._fault_delay,
                    conflicting=self._fault_conflicting, channel="native-callback-to-evaluator")
            if self._fault_occurrence == "all":
                value.update(occurrence="all", injectedEventCount=self._fault_count)
            return value

    def _channel_event(self, event, received_frame, disposition, *, conflicting=None):
        if self._delivery is None:
            return deepcopy(event)
        raw = {key:deepcopy(value) for key,value in event.items() if key != "channelDelivery"}
        received_frame = max(received_frame, raw["frameId"])
        ingress = self._ingress.get(raw["sequence"], raw["frameId"])
        lag = max(0, received_frame - raw["frameId"])
        metadata = {"channelEventId":self.source_id+":"+str(raw["sequence"]),
            "ingressFrameId":ingress,"receivedAtFrameId":received_frame,"delayFrames":lag,
            "graceFrames":self._delivery["graceFrames"],"withinGrace":lag <= self._delivery["graceFrames"],
            "payloadSha256":hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(",",":"),
                ensure_ascii=False,allow_nan=False).encode("utf8")).hexdigest(),
            "rawEvent":deepcopy(raw),"disposition":disposition}
        if conflicting is not None:
            metadata["conflictingPayload"]={"source":"channel-conflict","event":deepcopy(conflicting)}
        return {**raw,"channelDelivery":metadata}

    def _anomaly(self, kind, frame, reason, event=None):
        if len(self._anomalies) >= self.capacity:
            self._diagnostic_overflow += 1
            return
        received_frame = event.get("channelDelivery", {}).get("receivedAtFrameId", max(0, self._floor)) if event is not None else max(0,self._floor)
        self._anomalies.append({"kind": kind, "sourceId": self.source_id, "eventFrameId": frame,
            "receivedAtFrameId": received_frame, "sequence": event["sequence"] if event is not None else self._sequence, "reason": reason,
            "event": deepcopy(event)})

    def observe(self, data):
        with self._lock:
            self._sequence += 1
            frame = getattr(data, "frame", None)
            stamp = getattr(data, "timestamp", None)
            impulse = {axis: getattr(getattr(data, "normal_impulse", None), axis, None) for axis in "xyz"}
            other = getattr(getattr(data, "other_actor", None), "id", None)
            if (type(frame) is not int or frame < 0 or frame > 2**53-1 or not _finite(stamp)
                    or not _native_id(other) or not all(_finite(value) for value in impulse.values())):
                self._dropped += 1
                self._anomaly("invalid", frame if type(frame) is int and 0 <= frame <= 2**53-1 else None, "invalid-native-collision-event")
                return
            event = {"contractVersion": EVENT_VERSION, "frameId": frame, "simTimeSec": stamp, "nativeTimestampSec": stamp,
                "sourceId": self.source_id, "sequence": self._sequence, "sequenceKind": "callback-receive-order",
                "completeness": "observed", "actorId": self.actor_id, "otherActorId": str(other),
                "impulse": {"x": float(impulse["x"]), "y": -float(impulse["y"]), "z": float(impulse["z"])}}
            signature = (frame, other, stamp, impulse["x"], impulse["y"], impulse["z"])
            if signature in self._seen:
                if self._delivery is None:
                    self._anomaly("duplicate", frame, "identical-native-callback-received-again", event)
                else:
                    original = self._native_by_signature[signature]
                    self._anomaly("duplicate", frame, "channel-identical-duplicate-deduplicated",
                        self._channel_event(original, max(frame,self._floor), "duplicate"))
                return
            self._seen[signature] = frame
            if self._delivery is not None:
                self._native_by_signature[signature] = deepcopy(event)
                self._ingress[event["sequence"]] = max(frame, self._floor)
                # Per-event ingress diagnostics are bounded independently of
                # native callback count; a long contact episode must not grow
                # this channel's identity cache without limit.
                if len(self._ingress) > self.capacity * 2:
                    self._ingress.pop(next(iter(self._ingress)))
            # Retain only the bounded recently collected frame signatures.
            if len(self._seen) > self.capacity * 2:
                oldest = next(iter(self._seen))
                self._seen.pop(oldest)
                self._native_by_signature.pop(oldest, None)
            if frame <= self._floor and self._fault_occurrence != "all":
                if self._delivery is None:
                    self._anomaly("late", frame, "callback-after-frame-receipt", event)
                else:
                    self._deferred.append({"event":event,"releaseFrameId":self._floor+1})
                return
            if self._fault is not None and (not self._fault_applied or self._fault_occurrence == "all"):
                self._fault_applied = True
                self._fault_count += 1
                if self._fault == "late":
                    if self._fault_occurrence == "all" and len(self._deferred) >= self.capacity:
                        self._dropped += 1
                        self._anomaly("overflow", frame, "bounded-delayed-collision-buffer-full", event)
                        return
                    self._deferred.append({"event":event,"releaseFrameId":frame+self._fault_delay} if self._delivery else event)
                    return
                if self._fault == "drop":
                    self._dropped += 1
                    self._anomaly("missing", frame, "frozen-observation-fault:drop-native-callback",
                        self._channel_event(event, max(frame, self._floor), "dropped"))
                    return
                if self._fault == "duplicate":
                    if self._delivery is None:
                        self._sequence += 1
                        self._anomaly("duplicate", frame, "frozen-observation-fault:repeat-native-callback",
                            {**event,"sequence":self._sequence})
                    elif self._fault_conflicting:
                        conflicting = deepcopy(event)
                        original_x = conflicting["impulse"]["x"]
                        conflicting["impulse"]["x"] = -original_x if original_x != 0. else 1.
                        self._anomaly("duplicate", frame, "frozen-observation-fault:conflicting-duplicate",
                            self._channel_event(event, max(frame, self._floor), "conflicting-duplicate", conflicting=conflicting))
                    else:
                        self._anomaly("duplicate", frame, "channel-identical-duplicate-deduplicated",
                            self._channel_event(event, max(frame, self._floor), "duplicate"))
            if frame <= self._floor:
                if self._delivery is None:
                    self._anomaly("late", frame, "callback-after-frame-receipt", event)
                else:
                    self._deferred.append({"event":event,"releaseFrameId":self._floor+1})
                return
            if sum(len(rows) for rows in self._events.values()) >= self.capacity:
                self._dropped += 1
                self._anomaly("overflow", frame, "bounded-collision-buffer-full", event)
                return
            self._events.setdefault(frame, []).append(event)

    def frame(self, frame, simulation_time):
        with self._lock:
            if frame <= self._floor:
                raise ValueError("collision frame receipt must advance monotonically")
            remaining = []
            for pending in self._deferred:
                event = pending["event"] if self._delivery else pending
                ready = frame >= pending["releaseFrameId"] if self._delivery else event["frameId"] < frame
                if ready:
                    if self._delivery is None:
                        self._anomaly("late",event["frameId"],"frozen-observation-fault:delayed-native-callback",event)
                    else:
                        delivered = self._channel_event(event, frame, "late")
                        reason = "native-collision-callback-within-grace" if delivered["channelDelivery"]["withinGrace"] else "native-collision-callback-grace-exceeded"
                        self._anomaly("late",event["frameId"],reason,delivered)
                else:
                    remaining.append(pending)
            self._deferred = remaining
            for old in sorted(key for key in self._events if key < frame):
                for event in self._events.pop(old):
                    delivered = self._channel_event(event,frame,"late")
                    reason = "event-frame-not-collected-before-next-frame" if self._delivery is None else (
                        "native-collision-callback-within-grace" if delivered["channelDelivery"]["withinGrace"] else "native-collision-callback-grace-exceeded")
                    self._anomaly("late", old, reason, delivered)
            events = self._events.pop(frame, [])
            valid = []
            for event in events:
                if not math.isclose(event["simTimeSec"], simulation_time, rel_tol=0, abs_tol=1e-6):
                    self._dropped += 1
                    self._anomaly("invalid", frame, "collision-timestamp-differs-from-native-frame", event)
                else:
                    valid.append(self._channel_event({**event, "simTimeSec": simulation_time},frame,"delivered"))
            self._floor, self._last_time = frame, simulation_time
            reason = "native-collision-frame-watermark-unavailable" if self.sensor_id is not None else "native-collision-sensor-missing"
            anomalies, self._anomalies = self._anomalies, []
            # A missing source is a real diagnostic, not an inferred zero count.
            if self.sensor_id is None and len(anomalies) < self.capacity:
                anomalies.append({"kind": "missing", "sourceId": self.source_id, "eventFrameId": frame,
                    "receivedAtFrameId": frame, "sequence": self._sequence, "reason": reason, "event": None})
            receipt = {"contractVersion": RECEIPT_VERSION, "runId": self.run_id, "vehicleId": self.vehicle_id,
                "frameId": frame, "simTimeSec": simulation_time, "expectedSources": [self.source_id],
                "sources": [{"sourceId": self.source_id, "kind": "collision", "sensorId": self.sensor_id,
                    "sourceClass": "carla-event-only", "receivedCount": len(valid), "sequenceThrough": self._sequence,
                    "drainedThroughFrameId": None, "complete": False, "reason": reason, "completionProof": None}],
                "receivedCount": len(valid), "missingSources": [self.source_id], "complete": False,
                "anomalies": anomalies, "droppedCount": self._dropped, "diagnosticOverflowCount": self._diagnostic_overflow}
            validate_safety_receipt(receipt, receipt, valid)
            return deepcopy(valid), receipt

    def summary(self):
        with self._lock:
            pending = deepcopy(self._anomalies)
            terminal_overflow = self._diagnostic_overflow
            buffered = deepcopy(self._events)
            for pending_event in self._deferred:
                event = pending_event["event"] if self._delivery else pending_event
                buffered.setdefault(event["frameId"], []).append(event)
            for frame, events in sorted(buffered.items()):
                for event in events:
                    if len(pending) < self.capacity:
                        disposition = "pending" if self._delivery is not None else "late"
                        diagnostic = self._channel_event(event, max(frame, self._floor), disposition)
                        pending.append({"kind": "late", "sourceId": self.source_id, "eventFrameId": frame,
                            "receivedAtFrameId": diagnostic.get("channelDelivery", {}).get("receivedAtFrameId", max(0,self._floor)), "sequence": event["sequence"],
                            "reason": "event-delivery-pending-without-collected-frame" if self._delivery is not None else "callback-without-collected-formal-frame",
                            "event": diagnostic})
                    else:
                        terminal_overflow += 1
            return {"contractVersion": "aw-hil.safety-observation-terminal/1", "runId": self.run_id,
                "vehicleId": self.vehicle_id, "sourceId": self.source_id, "lastCollectedFrameId": self._floor,
                "sequenceThrough": self._sequence, "droppedCount": self._dropped,
                "diagnosticOverflowCount": terminal_overflow, "pendingAnomalies": pending,
                "complete": False, "reason": "native-collision-frame-watermark-unavailable"}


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

    def frame_observations(self, run_id, frame, simulation_time):
        """Return actual callbacks only; event-only sensors have no drain watermark.

        CARLA's collision callback API has no per-frame empty-message receipt.
        Listening and a confirmed physics tick therefore cannot prove zero
        collisions. Late callbacks remain available in the terminal receipt.
        """
        with self._lock:
            active = self._active
            if active is None or active["header"]["runId"] != run_id:
                return None
            header = active["header"]
            return {"sensorId":header["sensorId"],"nativeActorId":header["egoId"],
                "droppedCount":active["droppedCount"],"continuous":False,
                "status":"unavailable","reason":"native-collision-frame-watermark-unavailable",
                "events":[dict(row) for (observed_frame,_),row in sorted(active["events"].items())
                          if observed_frame==frame and math.isclose(row["simulationTime"],simulation_time,abs_tol=1e-6)]}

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
