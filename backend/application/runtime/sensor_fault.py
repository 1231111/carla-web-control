"""Isolated deterministic perturbations of a copy of an exact native observation."""
from dataclasses import replace
import math
import os
import time

from .execution_kernel import ExecutionNotApplied
from .native_scene import NATIVE_SCHEMA, _hash


def prepare_fault(binding, payload, kinds):
    plan = payload.get("sensorFault")
    if "sensorFaultHash" not in binding and "sensorFault" not in payload:
        return None
    try:
        if (not isinstance(plan, dict) or not isinstance(binding["sensorFaultHash"], str)
                or _hash(plan) != binding["sensorFaultHash"]
                or os.environ.get("AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS") != "1"
                or payload["snapshot"]["schemaVersion"] != NATIVE_SCHEMA
                or not payload["snapshot"]["map"]["opendriveSha256"]):
            raise ValueError
        fields = {"schemaVersion", "kind", "effect", "startStep", "length"}
        effect = plan["effect"]
        if effect == "delay":
            fields.add("delayMs")
            if type(plan["delayMs"]) is not int or not 1 <= plan["delayMs"] <= 40:
                raise ValueError
        elif effect == "distortion":
            fields.add("rangeScale")
            if type(plan["rangeScale"]) not in (float, int) or not .5 <= plan["rangeScale"] <= 1.5 or plan["rangeScale"] == 1:
                raise ValueError
        elif effect == "soiling":
            fields.add("transmission")
            if (plan["kind"] != "lidar" or type(plan["transmission"]) not in (float, int)
                    or not 0 <= plan["transmission"] < 1):
                raise ValueError
        elif effect in ("range", "occlusion"):
            key, limit = ("maxRangeM", 1000) if effect == "range" else ("halfAngleDeg", 180)
            fields.add(key)
            if type(plan[key]) not in (int, float) or not 0 < plan[key] <= limit:
                raise ValueError
        if (set(plan) != fields or plan["schemaVersion"] != "aw-hil.sensor-fault/1"
                or plan["kind"] not in ("lidar", "radar") or plan["kind"] not in kinds
                or effect not in ("failure", "drop", "range", "occlusion", "delay", "freeze", "distortion", "soiling")
                or type(plan["startStep"]) is not int or not 1 <= plan["startStep"] <= 239
                or effect == "freeze" and plan["startStep"] < 2
                or type(plan["length"]) is not int or not 1 <= plan["length"] <= 240 - plan["startStep"]
                or effect in ("failure", "drop") and plan["length"] != 1):
            raise ValueError
        return SensorFault(plan, binding["sensorFaultHash"])
    except (TypeError, KeyError, ValueError, ImportError) as error:
        raise ExecutionNotApplied("invalid_sensor_fault", "Expected an enabled isolated Run and bound native channel") from error


class SensorFault:
    def __init__(self, plan, digest):
        self.plan, self.digest = dict(plan), digest
        self.origin = None
        self.held = None
        if plan["effect"] in ("range", "occlusion", "distortion", "soiling"):
            # Load the existing decoder dependency before any world write, never on first injection.
            import numpy
            self.np = numpy

    def _filter(self, packet):
        np = self.np
        points = np.frombuffer(packet.payload, dtype="<f4").reshape(-1, 4)
        if not np.isfinite(points).all():
            raise ValueError("non-finite native observation")
        radar = packet.kind == "radar"
        if radar and ((points[:, 3] < 0).any() or (np.abs(points[:, 1]) > math.pi).any()):
            raise ValueError("invalid native radar polar coordinate")
        # Sensor-local coordinates: CARLA radar uses radians and depth in m.
        if self.plan["effect"] in ("distortion", "soiling"):
            # Synthetic radial scale or optical transmission error. Preserve the other columns.
            output = points.copy()
            with np.errstate(over="raise", invalid="raise"):
                if self.plan["effect"] == "soiling":
                    output[:, 3] *= self.plan["transmission"]
                elif radar:
                    output[:, 3] *= self.plan["rangeScale"]
                else:
                    output[:, :3] *= self.plan["rangeScale"]
            return replace(packet, payload=output.tobytes())
        if self.plan["effect"] == "range":
            if radar:
                keep = points[:, 3] <= self.plan["maxRangeM"]
            else:
                xyz = points[:, :3]
                keep = np.einsum("ij,ij->i", xyz, xyz, dtype=np.float64) <= self.plan["maxRangeM"] ** 2
        else:
            angle = points[:, 1] if radar else np.arctan2(points[:, 1], points[:, 0])
            keep = np.abs(angle) > math.radians(self.plan["halfAngleDeg"])
        return replace(packet, payload=points[keep].tobytes())

    def inject(self, frame, packets, *, deadline):
        if self.origin is None or frame <= self.origin or os.environ.get("AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS") != "1":
            raise ValueError("fault isolation or Run clock unavailable")
        step = frame - self.origin
        start = self.plan["startStep"]
        kind, effect = self.plan["kind"], self.plan["effect"]
        if effect == "freeze" and step == start - 1:
            self.held, = (packet for packet in packets if packet.kind == kind)
        if not start <= step < start + self.plan["length"]:
            if step >= start + self.plan["length"]:
                self.held = None
            return packets, None
        original, = (packet for packet in packets if packet.kind == kind)
        detail = {}
        if effect == "delay":
            # Delay the synchronized dispatch, never extend its absolute deadline.
            began = time.perf_counter()
            until = min(deadline, began + self.plan["delayMs"] / 1000)
            while (remaining := until - time.perf_counter()) > 0:
                time.sleep(remaining)
            detail["actualDelayMs"] = (time.perf_counter() - began) * 1000
            filtered = original
        elif effect == "freeze":
            if (self.held is None or self.held.identity != original.identity
                    or self.held.frame != self.origin + start - 1 or self.held.timestamp >= original.timestamp):
                raise ValueError("missing pre-freeze observation")
            # The measurement is held, not the sequence counter. Preserve both clocks as evidence.
            detail["source"] = self.held.descriptor()
            filtered = replace(original, payload=self.held.payload, metadata=self.held.metadata)
        else:
            filtered = None if effect in ("failure", "drop") else self._filter(original)
        event = {"planSha256": self.digest, "kind": kind, "effect": effect, "step": step,
                 "original": original.descriptor(), "injected": filtered.descriptor() if filtered else None, **detail}
        return tuple(filtered if packet is original else packet for packet in packets if packet is not original or filtered), event
