"""Versioned, read-only view of the gateway's existing local caches.

No CARLA proxy or runtime operation is a dependency of this service. A request
does not recollect the world, renew a cached measurement, or create a Run.
"""
from __future__ import annotations

import math
import re
import time
from typing import Callable
import uuid


class EngineSessionUnavailable(RuntimeError):
    """The local cache dependency failed; callers must expose a fault."""


JS_SAFE_INTEGER = (1 << 53) - 1
UINT64_MAX = (1 << 64) - 1


def _object(value):
    return value if isinstance(value, dict) else {}


def _integer(value):
    return value if (isinstance(value, int) and not isinstance(value, bool)
                     and 0 <= value <= JS_SAFE_INTEGER) else None


def _number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return value if math.isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


def _text(value):
    return value if isinstance(value, str) and value else None


def _world_id(value):
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= UINT64_MAX:
        return str(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        canonical = value.lstrip("0") or "0"
        maximum = str(UINT64_MAX)
        if len(canonical) < len(maximum) or len(canonical) == len(maximum) and canonical <= maximum:
            return canonical
    return None


class EngineSessionService:
    def __init__(self, read_channel: Callable[[], dict], *, clock=time.time, gateway_id=None,
                 execution_status: Callable[[], dict] | None = None):
        self._read_channel = read_channel
        self._clock = clock
        self.gateway_id = gateway_id if gateway_id is not None else str(uuid.uuid4())
        self._execution_status = execution_status

    def snapshot(self):
        try:
            channel = self._read_channel()
            if not isinstance(channel, dict):
                raise TypeError("Local sensor channel must return an object")
            observed_at = _number(self._clock())
            if observed_at is None:
                raise ValueError("Gateway observation clock is invalid")
        except Exception as exc:
            raise EngineSessionUnavailable("Local engine session observation failed") from exc

        session = _object(channel.get("sensor_session"))
        health = _object(channel.get("engine_health"))
        world_id = _world_id(session.get("world_id"))
        ego_id, camera_id = _integer(session.get("ego_id")), _integer(session.get("camera_id"))
        connected = bool(session.get("active") is True and health.get("connected") is True
                         and world_id is not None and ego_id is not None
                         and _world_id(health.get("world_id")) == world_id)
        source = {"worldId": world_id, "egoId": ego_id, "cameraId": camera_id}
        limitations = [
            "当前仅启用现有CARLA会话观察；统一Run生命周期和控制权租约须显式部署启用。",
            "同步单步和暂停尚未启用；20Hz外部算法闭环尚未验收。",
            "未提供按Run原始传感器数据归档；已有实时显示不代表归档完整。",
            "近距射线测距属于超声近似，不是已验证的声学物理仿真。",
        ]
        if not connected:
            limitations.append("当前真实连接或来源未确认；不发布旧时钟和传感器测量为当前值。")

        vehicle = _object(channel.get("vehicle_status"))
        freshness = _object(vehicle.get("status_freshness"))
        age = _number(freshness.get("age_ms"))
        vehicle_matches = bool(connected and vehicle.get("connected") is True
            and _world_id(vehicle.get("world_id")) == world_id
            and _integer(_object(vehicle.get("ego")).get("id")) == ego_id)
        sample_current = bool(vehicle_matches and age is not None
                              and freshness.get("state") in {"live", "stale"})
        clock = {"frame": _integer(vehicle.get("frame_id")) if sample_current else None,
                 "simulationTime": _number(vehicle.get("simulation_time")) if sample_current else None,
                 "ageMs": age if sample_current else None}
        if connected and not sample_current:
            limitations.append("等待与当前world/ego匹配且具有真实缓存年龄的车辆时钟；不影响独立传感器新鲜度。")
        elif freshness.get("state") == "stale":
            limitations.append("车辆时钟为当前来源的过期缓存，ageMs保持原测量年龄。")

        raw_sensors = _object(_object(channel.get("sensor_telemetry")).get("sensors"))
        sensors = []
        for kind, raw in sorted(raw_sensors.items(), key=lambda item: str(item[0])):
            if not isinstance(kind, str) or not kind:
                continue
            item, identity = _object(raw), _object(_object(raw).get("source_identity"))
            sensor_id = _integer(item.get("sensor_id"))
            parent_id = _integer(item.get("parent_id"))
            generation = _integer(item.get("generation", identity.get("generation")))
            explicit_world = _world_id(identity.get("world_id"))
            source_matches = bool(connected and parent_id == ego_id
                and generation is not None and ("world_id" not in identity or explicit_world == world_id)
                and ("parent_id" not in identity or _integer(identity.get("parent_id")) == ego_id)
                and ("generation" not in identity or _integer(identity.get("generation")) == generation)
                and (kind != "camera" or (camera_id is not None and sensor_id == camera_id)))
            status = _text(item.get("status")) or "unknown"
            if not source_matches:
                status = (status if status in {"disabled", "fault", "not_connected", "waiting"}
                          else "not_connected" if not connected else "waiting")
            elif (status in {"live", "delayed", "stale"}
                  and (_integer(item.get("frame")) is None or _number(item.get("age_ms")) is None)):
                status = "waiting"
            sensors.append({"kind": kind, "sensorId": sensor_id if source_matches else None,
                "parentId": parent_id if source_matches else None,
                "generation": generation if source_matches else None,
                "frame": _integer(item.get("frame")) if source_matches else None,
                "ageMs": _number(item.get("age_ms")) if source_matches else None,
                "status": status})

        detector = _object(channel.get("camera_detection"))
        camera_sensor = next((item for item in sensors if item["kind"] == "camera"), None)
        detector_matches = bool(connected and camera_id is not None
            and _integer(detector.get("camera_id")) == camera_id
            and _integer(detector.get("parent_id")) == ego_id
            and camera_sensor is not None and camera_sensor["generation"] is not None
            and _integer(detector.get("generation")) == camera_sensor["generation"])
        width, height = _integer(detector.get("input_width")), _integer(detector.get("input_height"))
        threshold = _number(detector.get("confidence_threshold"))
        capabilities = {"observe": True, "runLifecycle": False, "synchronousStep": False,
            "pause": False, "rawRecording": False, "algorithmExecution": False}
        if self._execution_status is not None:
            try:
                execution = self._execution_status()
                if not isinstance(execution, dict):
                    raise ValueError("Execution status must be an object")
                if execution.get("enabled") is True:
                    provider = _object(execution.get("providerCapabilities"))
                    for key in ("runLifecycle", "synchronousStep", "pause"):
                        capabilities[key] = provider.get(key) is True
                    limitations[:2] = ["已接入显式external-step生命周期；同步步进仅由显式命令或有界基准循环触发。",
                        "可使用明确登记的CARLA PID功能基准；外部AI及20Hz性能尚未验收，部署开关不是验收证据。"]
            except Exception as exc:
                raise EngineSessionUnavailable("Execution capability observation failed") from exc
        return {"schemaVersion": "1.0", "gatewayId": self.gateway_id, "engine": "carla",
            "connected": connected, "observedAt": observed_at, "source": source, "clock": clock,
            "sensors": sensors,
            "detector": {"model": _text(detector.get("model")), "modelId": _text(detector.get("model_id")),
                "inputWidth": width if width else None, "inputHeight": height if height else None,
                "confidenceThreshold": threshold if threshold is not None and threshold <= 1 else None,
                "inferenceMs": _number(detector.get("inference_ms")) if detector_matches else None,
                "measuredHz": _number(detector.get("measured_hz")) if detector_matches else None},
            "capabilities": capabilities,
            "limitations": limitations}
