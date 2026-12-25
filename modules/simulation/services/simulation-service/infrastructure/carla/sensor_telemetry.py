"""Bounded, callback-fed CARLA sensor measurements; never queries the engine."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import math
import threading
import time


SENSOR_KINDS = ("lidar", "camera", "radar", "gnss", "imu", "ultrasonic")


def sensor_timing(config, fallback_stale=3000.0):
    hz = finite(config.get("configured_hz")) or finite(config.get("rotation_hz"))
    period = 1000.0 / hz if hz is not None and hz > 0 else None
    return {"expected_period_ms": period,
            "delayed_after_ms": max(3 * period, 500.0) if period is not None else None,
            "stale_after_ms": max(10 * period, 1500.0) if period is not None else fallback_stale}


def finite(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def vector(value):
    result = {axis: finite(getattr(value, axis, None)) for axis in ("x", "y", "z")}
    if any(number is None for number in result.values()):
        raise ValueError("Sensor vector contains missing or nonfinite values")
    return result


class SensorTelemetry:
    """One compact frame per type with generation-checked publication.

    Point arrays and images are never retained. Arrival frequency uses at most
    64 monotonic timestamps, independent of HTTP/WS and image encoding rates.
    """

    def __init__(self, *, clock=time.time, monotonic=time.monotonic, stale_after=3.0):
        self._clock = clock
        self._monotonic = monotonic
        self._stale_after = stale_after
        self._lock = threading.Lock()
        self._generation = 0
        self._sources = {}
        self._frames = {}
        self._arrivals = {}
        self._errors = {}

    @staticmethod
    def actor_config(kind, attributes):
        attributes = attributes or {}
        tick = finite(attributes.get("sensor_tick"))
        hz = 1.0 / tick if tick is not None and tick > 0 else None
        names = {
            "lidar": {"channels": "channels", "range_m": "range",
                      "rotation_hz": "rotation_frequency", "points_per_second": "points_per_second"},
            "camera": {"width": "image_size_x", "height": "image_size_y", "fov_deg": "fov"},
            "radar": {"range_m": "range", "horizontal_fov_deg": "horizontal_fov",
                      "vertical_fov_deg": "vertical_fov"},
        }.get(kind, {})
        result = {key: finite(attributes.get(attribute)) for key, attribute in names.items()}
        if kind in {"camera", "radar", "gnss", "imu"}:
            result["configured_hz"] = hz
        return result

    def register(self, kind, sensor_id, parent_id, attributes=None, *, requires_ego=True):
        with self._lock:
            self._generation += 1
            token = (sensor_id, parent_id, self._generation, requires_ego)
            self._sources[kind] = {"token": token, "config": self.actor_config(kind, attributes)}
            self._frames.pop(kind, None)
            self._arrivals.pop(kind, None)
            self._errors.pop(kind, None)
            return token

    def invalidate(self, kind):
        with self._lock:
            self._sources.pop(kind, None)
            self._frames.pop(kind, None)
            self._arrivals.pop(kind, None)
            self._errors.pop(kind, None)

    def clear(self):
        with self._lock:
            self._sources.clear()
            self._frames.clear()
            self._arrivals.clear()
            self._errors.clear()

    def accepts(self, kind, token):
        with self._lock:
            return self._sources.get(kind, {}).get("token") == token

    def mark_error(self, kind, message, token=None):
        with self._lock:
            if token is None or self._sources.get(kind, {}).get("token") == token:
                self._errors[kind] = str(message)

    def lidar_histogram(self, token):
        """The existing XYZI decoder fills these bins in its sampling pass."""
        with self._lock:
            source = self._sources.get("lidar")
            if source is None or source["token"] != token:
                return None
            return {"metric": "range_m", "source": "sampled_returns", "min": 0,
                    "max": source["config"].get("range_m"), "bins": [0] * 16}

    def record(self, kind, token, data, *, points=None, raw_count=None, histogram=None):
        with self._lock:
            registration = self._sources.get(kind)
            if registration is None or registration["token"] != token:
                return False
        try:
            if kind == "lidar":
                if histogram is None:
                    raise ValueError("LiDAR summary requires histogram from the XYZI decoding pass")
                values = {"point_count": raw_count, "displayed_point_count": len(points or ()),
                          "histogram": deepcopy(histogram)}
            elif kind == "camera":
                width, height = finite(getattr(data, "width", None)), finite(getattr(data, "height", None))
                if width is None or height is None or width <= 0 or height <= 0:
                    raise ValueError("Camera measurement has invalid dimensions")
                values = {"width": int(width), "height": int(height)}
            elif kind == "radar":
                returns = []
                count = 0
                for detection in data:
                    count += 1
                    if len(returns) >= 32:
                        continue
                    item = {"depth_m": finite(getattr(detection, "depth", None)),
                            "velocity_mps": finite(getattr(detection, "velocity", None)),
                            "azimuth_rad": finite(getattr(detection, "azimuth", None)),
                            "altitude_rad": finite(getattr(detection, "altitude", None))}
                    if item["depth_m"] is not None and item["depth_m"] >= 0 and item["velocity_mps"] is not None:
                        returns.append(item)
                values = {"detection_count": count, "returns": returns}
            elif kind == "gnss":
                values = {"latitude_deg": finite(getattr(data, "latitude", None)),
                          "longitude_deg": finite(getattr(data, "longitude", None)),
                          "altitude_m": finite(getattr(data, "altitude", None))}
                if any(value is None for value in values.values()):
                    raise ValueError("GNSS measurement contains missing or nonfinite values")
            elif kind == "imu":
                compass = finite(getattr(data, "compass", None))
                if compass is None:
                    raise ValueError("IMU compass is missing or nonfinite")
                values = {"accelerometer_mps2": vector(getattr(data, "accelerometer", None)),
                          "gyroscope_radps": vector(getattr(data, "gyroscope", None)),
                          "compass_rad": compass}
            else:
                return False
            frame = finite(getattr(data, "frame", None))
            measurement_time = finite(getattr(data, "timestamp", None))
        except Exception as exc:
            self.mark_error(kind, str(exc), token)
            return False
        now, monotonic_now = self._clock(), self._monotonic()
        with self._lock:
            if self._sources.get(kind, {}).get("token") != token:
                return False
            previous = self._frames.get(kind)
            if (previous is not None and previous["frame"] is not None and frame is not None
                    and frame < previous["frame"]):
                return False
            arrivals = self._arrivals.setdefault(kind, deque(maxlen=64))
            arrivals.append(monotonic_now)
            while len(arrivals) > 2 and arrivals[0] < monotonic_now - 2.0:
                arrivals.popleft()
            span = arrivals[-1] - arrivals[0]
            hz = (len(arrivals) - 1) / span if len(arrivals) > 1 and span > 0 else None
            self._frames[kind] = {"received_at": now, "_monotonic": monotonic_now,
                                  "frame": int(frame) if frame is not None and frame >= 0 else None,
                                  "measurement_time": measurement_time if measurement_time is not None and measurement_time >= 0 else None,
                                  "measured_hz": round(hz, 2) if hz is not None else None,
                                  "values": values}
            self._errors.pop(kind, None)
            return True

    def snapshot(self, *, configs, actor_ids, ego_id, connected, session_only=False):
        now, monotonic_now = self._clock(), self._monotonic()
        sensors = {}
        with self._lock:
            for kind in SENSOR_KINDS:
                source = self._sources.get(kind)
                token = source["token"] if source else None
                frame = self._frames.get(kind)
                configured = configs.get(kind)
                valid = bool(connected and token and actor_ids.get(kind) == token[0]
                             and (not token[3] or ego_id == token[1]))
                age = max(0.0, monotonic_now - frame["_monotonic"]) if frame and valid else None
                item = {"status": "waiting", "source": "carla" if valid else None,
                        "received_at": None, "age_ms": None, "frame": None,
                        "measurement_time": None, "sensor_id": token[0] if valid else None,
                        "parent_id": token[1] if valid else None,
                        "generation": token[2] if valid else None, "measured_hz": None,
                        "config": source["config"].copy() if valid else {}, "values": {}, "message": None}
                if kind == "ultrasonic" or configured is None:
                    item.update(status="not_connected", message="当前未接入此传感器")
                elif not configured.get("enabled", True):
                    item.update(status="disabled", message="传感器未启用")
                elif not valid:
                    item["message"] = "等待 CARLA 连接或当前车辆传感器挂载"
                    if self._errors.get(kind):
                        item.update(status="fault", message=self._errors[kind])
                else:
                    if frame is not None:
                        if session_only:
                            # Session guards use the frame identity and age, not the displayed returns.
                            item["frame"] = frame["frame"]
                        else:
                            item.update({key: deepcopy(value) for key, value in frame.items() if key != "_monotonic"})
                        item["age_ms"] = round(age * 1000, 1)
                        timing = sensor_timing(item["config"], self._stale_after * 1000)
                        item["timing"] = timing
                        item["status"] = ("stale" if age * 1000 >= timing["stale_after_ms"] else
                                          "delayed" if timing["delayed_after_ms"] is not None and
                                          age * 1000 >= timing["delayed_after_ms"] else "live")
                        if item["status"] == "stale":
                            item["message"] = "测量更新已超过配置周期停更门槛"
                        elif item["status"] == "delayed":
                            item["message"] = "测量更新间隔超过配置周期延迟门槛"
                    else:
                        item["message"] = "传感器已挂载，等待首帧测量"
                    fault = str(configured.get("fault", "none") or "none").lower()
                    if self._errors.get(kind) or fault not in {"none", "not_configured"}:
                        item.update(status="fault", message=self._errors.get(kind) or f"已配置故障注入：{fault}")
                sensors[kind] = item
        return {"received_at": now, "sensors": sensors}
