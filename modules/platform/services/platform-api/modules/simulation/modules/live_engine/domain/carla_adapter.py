"""Offline coordinate and sensor codecs for historical CARLA recordings.

The platform never imports a CARLA client. The compatibility adapter cannot
open a connection or mutate a world. Dispatch real operations through the
authenticated simulation-runtime gateway. CARLA +Y south and clockwise yaw
map to platform +Y north and counter-clockwise yaw.
"""

from __future__ import annotations

import math
import os
import struct
import threading

from modules.simulation.api.ports import simulation as _port_simulation_simulation
CARLA_CAPABILITIES = _port_simulation_simulation.CARLA_CAPABILITIES
SimulatorAdapter = _port_simulation_simulation.SimulatorAdapter

# ---------------------------------------------------------------------------
# Pure mapping helpers — unit-tested without a CARLA server.
# ---------------------------------------------------------------------------

CARLA_EGO_BLUEPRINT = "vehicle.tesla.model3"
CARLA_DEFAULT_MAP = "Town03"
CARLA_DEFAULT_PORT = 2000
CARLA_DEFAULT_TM_PORT = 8100

# Standalone LiDAR binary stream protocol. The JSON endpoint remains the
# compatibility path for existing clients; this stream carries the original
# CARLA XYZI float32 records without the adapter's legacy 4000-point sample.
LIDAR_BINARY_MAGIC = 0x314C4841  # ASCII-ish "AHL1", little endian uint32
LIDAR_BINARY_VERSION = 1
LIDAR_BINARY_HEADER = struct.Struct("<4Id6f")  # exactly 48 bytes

# Radar blueprint / mount (current values, unchanged from Phase 5).
# NOTE: no specific commercial radar model is claimed here. These are
# the CARLA blueprint defaults the adapter has always used; real-vehicle
# calibration must replace them with the actual radar datasheet
# (range / FOV / resolution) for the radar under test, per test case.
CARLA_RADAR_BLUEPRINT = "sensor.other.radar"
CARLA_RADAR_ATTRIBUTES = {"horizontal_fov": "30", "vertical_fov": "10",
                          "range": "50", "points_per_second": "10000"}
CARLA_RADAR_MOUNT_X = 2.0  # m forward of the ego origin
CARLA_RADAR_MOUNT_Z = 1.0  # m above the ego origin

# Radar error matching / proposed thresholds (main.py precision report
# uses the same proposed values: radar range 0.30 m, radial velocity
# 0.60 m/s. Bearing 1.0 deg is proposed here. None of these are spec
# values — see docs/assumptions.md A14.
RADAR_ERROR_MATCH_DISTANCE_M = 1.5
RADAR_RANGE_RMSE_THRESHOLD_M = 0.30
RADAR_RADIAL_VELOCITY_RMSE_THRESHOLD_MS = 0.60
RADAR_BEARING_RMSE_THRESHOLD_DEG = 1.0


def norm_deg(deg: float) -> float:
    """Normalise degrees to (-180, 180]."""
    d = (deg + 180.0) % 360.0 - 180.0
    return 180.0 if d == -180.0 else d


def carla_to_sim_xy(cx: float, cy: float) -> tuple[float, float]:
    """CARLA (+X east, +Y south) -> platform (+X east, +Y north)."""
    return cx, -cy


def carla_yaw_to_sim_deg(carla_yaw_deg: float) -> float:
    """CARLA yaw (clockwise from +X) -> platform yaw (CCW from +X)."""
    return norm_deg(-carla_yaw_deg)


def sim_yaw_to_carla_deg(sim_yaw_deg: float) -> float:
    return norm_deg(-sim_yaw_deg)


def npc_type_from_blueprint(blueprint_id: str, length_m: float) -> str:
    """Map a CARLA vehicle blueprint id to a platform NPC type."""
    bid = blueprint_id.lower()
    if "bus" in bid:
        return "bus"
    if ("truck" in bid or "van" in bid or "cybertruck" in bid
            or "sprinter" in bid or "ambulance" in bid
            or "firetruck" in bid or bid.endswith(".t2")
            or "carlacola" in bid):
        return "van"
    if "mini" in bid or "microlino" in bid:
        return "hatchback"
    if length_m >= 5.0:
        return "suv"
    return "sedan"


def traffic_light_phase(state_name: str) -> str:
    """CARLA TrafficLightState name -> platform phase string."""
    s = state_name.lower()
    if "red" in s:
        return "red"
    if "yellow" in s or "amber" in s:
        return "yellow"
    return "green"


def control_to_carla(control: dict) -> dict:
    """Normalise a platform control dict to CARLA VehicleControl fields."""
    def _clamp(v, lo, hi):
        try:
            return max(lo, min(hi, float(v)))
        except (TypeError, ValueError):
            return 0.0
    return {
        "throttle": _clamp(control.get("throttle", 0.0), 0.0, 1.0),
        "steer": _clamp(control.get("steer", 0.0), -1.0, 1.0),
        "brake": _clamp(control.get("brake", 0.0), 0.0, 1.0),
        "reverse": bool(control.get("reverse", False)),
        "hand_brake": bool(control.get("handBrake", False)),
    }


# ---------------------------------------------------------------------------
# Sim-compatible view
# ---------------------------------------------------------------------------

class _DynamicsStub:
    """Only exists so precision_report can read sim.dynamics.* safely."""

    def steady_state_yaw_gain(self, speed: float) -> float:
        return 0.0


class CarlaSimView:
    """Historical snapshot format. Idle defaults provide no live measurement evidence."""

    def __init__(self):
        self.bsm_records: list = []
        self.bsm_vut_ids: list = []
        self.events: list = []
        self.environment: dict = {
            "timeOfDay": "day", "weather": "clear", "rain": 0.0, "fog": 0.0,
            "friction": 0.8, "trafficDensity": 0.5,
        }
        self.dynamics_model = "carla"
        self.dynamics = _DynamicsStub()
        self._step_ms: list = []
        self._latency_ms: list = []
        self._seq = 0

    def note_event(self, kind: str, message: str, sim_time: float):
        self._seq += 1
        self.events.append({"seq": self._seq, "type": kind,
                            "message": message, "time": round(sim_time, 3)})
        self.events = self.events[-200:]

    def note_step_ms(self, ms: float):
        self._step_ms.append(ms)
        self._step_ms = self._step_ms[-300:]

    def note_latency_ms(self, ms: float):
        self._latency_ms.append(ms)
        self._latency_ms = self._latency_ms[-300:]

    def step_time_stats(self) -> dict:
        return _stats(self._step_ms)

    def latency_stats(self) -> dict:
        return _stats(self._latency_ms)


def _stats(values: list) -> dict:
    if not values:
        return {"count": 0, "meanMs": 0.0, "maxMs": 0.0, "p95Ms": 0.0,
                "impliedMaxFps": 0.0}
    s = sorted(values)
    mean = sum(values) / len(values)
    p95 = s[min(len(s) - 1, int(0.95 * len(s)))]
    return {"count": len(values), "meanMs": round(mean, 3),
            "maxMs": round(max(values), 3), "p95Ms": round(p95, 3),
            "impliedMaxFps": round(1000.0 / mean, 1) if mean > 0 else 0.0}


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------

class CARLAAdapter(SimulatorAdapter):
    """Disconnected compatibility view for offline measurements."""

    def __init__(self):
        self.connected = False
        self.map_id = CARLA_DEFAULT_MAP
        try:
            self._tm_port = int(os.environ.get("CARLA_TM_PORT", str(CARLA_DEFAULT_TM_PORT)))
        except (TypeError, ValueError):
            raise ValueError("CARLA_TM_PORT must be an integer TCP port; platform ports 8000/8001 are reserved") from None
        if not 1 <= self._tm_port <= 65535 or self._tm_port in {8000, 8001}:
            raise ValueError("CARLA_TM_PORT must be a valid dedicated TCP port; platform ports 8000/8001 are reserved")
        self._lock = threading.Lock()
        self._state_callbacks: list = []
        self._sensor_callbacks: dict = {}
        self._status = "idle"
        self.run_id: str | None = None
        self._frame_id = 0
        self._sim_time = 0.0
        self._last_speed = 0.0
        self._last_control = {"throttle": 0.0, "steer": 0.0, "brake": 0.0}
        self._control_received_at: float | None = None
        self._collisions = 0
        self._near_misses = 0
        self._latest_lidar: list = []   # downsampled platform world pts
        self._latest_lidar_frame = -1
        self._latest_lidar_raw: bytes | None = None
        self._latest_lidar_packet: bytes | None = None
        self._latest_lidar_raw_frame = -1
        self._lidar_measurement_sequence = 0
        self._lidar_epoch = 0
        self._lidar_error: str | None = None
        self._latest_lidar_timestamp = 0.0
        self._latest_lidar_transform = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self._latest_radar: list = []  # platform world detections
        self._latest_radar_frame = -1
        self._latest_radar_timestamp = 0.0
        self._latest_radar_origin: tuple[float, float] | None = None
        self._radar_epoch = 0
        self._radar_world_clock: tuple[int, float] | None = None
        self._latest_camera: dict = {}
        self._latest_camera_jpeg: bytes | None = None
        self._latest_camera_jpeg_frame = -1
        self.sim = CarlaSimView()
        self._snapshot: dict = self._idle_snapshot()

    # -- helpers ---------------------------------------------------------
    def _idle_snapshot(self) -> dict:
        return {
            "runId": None, "status": "idle", "frameId": 0,
            "simulationTime": 0.0, "timeScale": 1.0,
            "ego": {"x": 0.0, "y": 0.0, "yaw": 0.0, "speed": 0.0,
                    "steer": 0.0, "throttle": 0.0, "brake": 0.0,
                    "gear": "D", "accel": 0.0, "dynamicsModel": "carla",
                    "slipAngleDeg": 0.0, "lateralAccel": 0.0,
                    "yawRateDeg": 0.0},
            "npcs": [],
            "trafficLight": {"phase": "green", "timeInPhase": 0.0},
            "ttc": None, "nearestNpcDistance": None,
            "collisions": 0, "nearMisses": 0, "events": [],
            "environment": dict(self.sim.environment),
            "controlMode": "Autonomous", "velocityLimit": 15.0,
            "emergency": False, "bsmCount": 0, "bsmVutCount": 0,
            "algorithm": {"name": "CARLA", "status": "stopped"},
            "sensors": {"camera": "unavailable", "lidar": "unavailable",
                        "radar": "unavailable"},
        }

    # -- connection ------------------------------------------------------
    async def get_status(self):
        return {"connected": False, "adapter": "carla", "engine": "CARLAAdapter",
                "status": "idle", "capabilities": await self.get_capabilities(),
                "mapId": self.map_id, "server": None}

    async def connect(self, config=None):
        self._clear_lidar_source()
        self._clear_radar_source()
        cfg = config or {}
        host, port = cfg.get("host") or "127.0.0.1", cfg.get("port") or CARLA_DEFAULT_PORT
        return {"connected": False,
                "reason": f"Direct CARLA access at {host}:{port} is disabled. Use simulation-runtime."}

    async def disconnect(self):
        self._clear_lidar_source()
        self._clear_radar_source()
        return {"connected": False}

    async def get_capabilities(self):
        return dict(CARLA_CAPABILITIES, reason="Native operations belong to simulation-runtime")

    async def _runtime_only(self, *args, **kwargs):
        raise RuntimeError("Native operations belong to simulation-runtime")

    load_map = load_scenario = spawn_actor = destroy_actor = set_environment = _runtime_only
    start_run = pause_run = resume_run = stop_run = step = apply_vehicle_control = _runtime_only

    def observe_clock(self, frame, snapshot):
        """Only consume the confirmed clock of the matching native frame."""
        with self._lock:
            self._radar_world_clock = None
            try:
                seconds = snapshot.timestamp.elapsed_seconds
                if (type(frame) is int and frame >= 0 and type(snapshot.frame) is int and snapshot.frame == frame
                        and type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0):
                    self._radar_world_clock = (frame, seconds)
            except (AttributeError, RuntimeError, ValueError, OverflowError):
                return

    def _clear_lidar_source(self):
        """Invalidate any pending callbacks before destroying/replacing sensors."""
        with self._lock:
            self._lidar_epoch += 1
            self._latest_lidar = []
            self._latest_lidar_frame = -1
            self._latest_lidar_raw = None
            self._latest_lidar_packet = None
            self._latest_lidar_raw_frame = -1
            self._lidar_error = None

    def _clear_radar_source(self):
        """Invalidate callbacks and observations from the previous sensor."""
        with self._lock:
            self._radar_epoch += 1
            self._latest_radar = []
            self._latest_radar_frame = -1
            self._latest_radar_timestamp = 0.0
            self._latest_radar_origin = None
            self._radar_world_clock = None
            self._snapshot["sensors"].update(radar="unavailable", radarDetections=0)

    def _radar_status(self) -> str:
        return "ok" if self._latest_radar_frame >= 0 else "unavailable"

    def _on_lidar(self, data, generation=None):
        # Exactly one owned byte snapshot; no point arrays or colour work in
        # the sensor callback. The legacy JSON adapter decodes only on request.
        try:
            with self._lock:
                current_epoch = self._lidar_epoch
            if generation is not None and generation != current_epoch:
                return
            raw_bytes = bytes(data.raw_data)
            if len(raw_bytes) % 16:
                return
            timestamp = float(data.timestamp)
            transform = getattr(data, "transform", None)
            location = getattr(transform, "location", None)
            rotation = getattr(transform, "rotation", None)
            if location is not None and rotation is not None:
                measurement_transform = (
                    float(location.x), float(location.y), float(location.z),
                    float(rotation.pitch), float(rotation.yaw), float(rotation.roll),
                )
            else:
                with self._lock:
                    if self._lidar_epoch == current_epoch:
                        self._lidar_error = "LiDAR measurement has no capture-time sensor world transform"
                        self._latest_lidar_packet = None
                return
            if not all(math.isfinite(value) for value in (timestamp, *measurement_transform)):
                return
        except Exception:
            return
        with self._lock:
            if self._lidar_epoch != current_epoch:
                return
            self._latest_lidar_frame = data.frame
            self._lidar_error = None
            self._lidar_measurement_sequence += 1
            measurement_sequence = self._lidar_measurement_sequence
            self._latest_lidar_raw = raw_bytes
            self._latest_lidar_raw_frame = measurement_sequence
            self._latest_lidar_timestamp = timestamp
            self._latest_lidar_transform = measurement_transform
            packet = self.pack_lidar_binary(raw_bytes, measurement_sequence,
                                            timestamp, measurement_transform)
            self._latest_lidar_packet = packet
        for cb in list(self._sensor_callbacks.get("lidar", [])):
            try:
                cb({"frame": data.frame, "count": len(raw_bytes) // 16,
                    "sequence": measurement_sequence, "binary": packet})
            except Exception:
                pass

    def _on_camera(self, data):
        # Dev-grade video path: encode the latest RGB frame as JPEG so the
        # workstation can poll it over plain HTTP. Production path is
        # WebRTC (see docs/architecture-carla.md); JPEG polling at ~8 Hz
        # is a development bridge, not the final transport.
        jpeg = None
        try:
            from PIL import Image
            import io as _io
            img = Image.frombytes("RGBA", (data.width, data.height),
                                  data.raw_data)
            buf = _io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=70)
            jpeg = buf.getvalue()
        except Exception:
            jpeg = None
        with self._lock:
            self._latest_camera = {"frame": data.frame,
                                   "width": data.width,
                                   "height": data.height}
            if jpeg is not None:
                self._latest_camera_jpeg = jpeg
                self._latest_camera_jpeg_frame = data.frame
        for cb in list(self._sensor_callbacks.get("camera", [])):
            try:
                cb(dict(self._latest_camera))
            except Exception:
                pass

    def _on_radar(self, data, generation=None):
        """Convert CARLA radar returns with the measurement's world transform."""
        with self._lock:
            epoch = self._radar_epoch
        if generation is not None and generation != epoch:
            return
        try:
            timestamp = float(data.timestamp)
            frame = int(data.frame)
            matrix = data.transform.get_matrix()[:3]
            if (frame < 0 or not math.isfinite(timestamp) or timestamp < 0
                    or len(matrix) != 3 or any(len(row) != 4 for row in matrix)
                    or not all(math.isfinite(value) for row in matrix for value in row)):
                return
            detections = []
            for det in data:
                depth = float(det.depth)
                azimuth = float(det.azimuth)
                altitude = float(det.altitude)
                velocity = float(det.velocity)
                if depth <= 0 or not all(math.isfinite(v) for v in
                                         (depth, azimuth, altitude, velocity)):
                    continue
                lx = depth * math.cos(altitude) * math.cos(azimuth)
                ly = depth * math.cos(altitude) * math.sin(azimuth)
                lz = depth * math.sin(altitude)
                wx, wy, wz = (a * lx + b * ly + c * lz + offset
                              for a, b, c, offset in matrix)
                px, py = carla_to_sim_xy(wx, wy)
                detections.append({
                    "range": round(depth, 3),
                    "azimuthDeg": round(math.degrees(azimuth), 2),
                    "altitudeDeg": round(math.degrees(altitude), 2),
                    "velocity": round(velocity, 3),
                    "x": round(px, 2), "y": round(py, 2),
                    "z": round(wz, 2),
                })
        except Exception:
            return
        with self._lock:
            if (epoch != self._radar_epoch or frame <= self._latest_radar_frame
                    or timestamp < self._latest_radar_timestamp):
                return
            self._latest_radar = detections
            self._latest_radar_frame = frame
            self._latest_radar_timestamp = timestamp
            self._latest_radar_origin = carla_to_sim_xy(matrix[0][3], matrix[1][3])
            self._snapshot["sensors"].update(radar="ok", radarDetections=len(detections))
        for cb in list(self._sensor_callbacks.get("radar", [])):
            try:
                cb({"frame": frame, "count": len(detections),
                    "timestamp": timestamp, "generation": epoch})
            except Exception:
                pass

    def _on_gnss(self, data):
        with self._lock:
            self._latest_gnss = {"latitude": data.latitude,
                                 "longitude": data.longitude,
                                 "altitude": data.altitude}

    def _on_collision(self, event):
        self._collisions += 1
        self.sim.note_event(
            "collision",
            f"CARLA collision with {event.other_actor.type_id}",
            self._sim_time)

    # -- historical observations ----------------------------------------
    async def subscribe_state(self, callback):
        self._state_callbacks.append(callback)
        return {"subscribed": True}

    async def subscribe_sensor(self, sensor_id, callback):
        self._sensor_callbacks.setdefault(sensor_id, []).append(callback)
        return {"subscribed": True, "sensorId": sensor_id}

    def snapshot(self) -> dict:
        return self._snapshot

    def events_since(self, seq: int):
        return [e for e in self.sim.events if e["seq"] > seq]

    def latest_lidar(self) -> dict:
        """Latest downsampled LiDAR points in platform world coords
        (x east, y north, z up, intensity)."""
        with self._lock:
            raw = self._latest_lidar_raw
            frame = self._latest_lidar_frame
            transform = self._latest_lidar_transform
        pts = []
        if raw:
            ex, carla_y, _sensor_z, _pitch, carla_yaw_deg, _roll = transform
            ey = -carla_y
            yaw = -math.radians(carla_yaw_deg)
            cy, sy = math.cos(yaw), math.sin(yaw)
            count = len(raw) // 16
            step = max(1, math.ceil(count / 4000))
            for i in range(0, count, step):
                px, py, pz, intensity = struct.unpack_from("<4f", raw, i * 16)
                wx = ex + px * cy + py * sy
                wy = ey + px * sy - py * cy
                pts.append([round(wx, 2), round(wy, 2), round(pz, 2), round(intensity, 2)])
        return {"frame": frame, "count": len(pts), "points": pts}

    def latest_radar(self) -> dict:
        """Latest CARLA radar detections in platform world coords.

        Each detection carries range (m), azimuthDeg / altitudeDeg
        (sensor frame, y right), radial velocity (m/s, as reported by
        CARLA) and x/y/z in platform coords (x east, y north, z up).
        ``measurementAgeS`` uses the confirmed CARLA world clock and is
        null when that clock cannot establish the age of a measurement.
        """
        with self._lock:
            detections = [dict(d) for d in self._latest_radar]
            frame = self._latest_radar_frame
            timestamp = self._latest_radar_timestamp
            world_clock = self._radar_world_clock
        age = None
        if frame >= 0 and world_clock is not None:
            world_frame, world_time = world_clock
            if world_frame >= frame and world_time >= timestamp:
                age = round(world_time - timestamp, 3)
        return {"frame": frame, "timestamp": round(timestamp, 3),
                "measurementAgeS": age,
                "count": len(detections), "detections": detections}

    def radar_error_stats(self, snapshot=None) -> dict:
        """Diagnostic comparison with same-frame NPC centers in the ground plane."""
        thresholds = {
            "radarRangeRmseM": RADAR_RANGE_RMSE_THRESHOLD_M,
            "radarRadialVelocityRmseMs":
                RADAR_RADIAL_VELOCITY_RMSE_THRESHOLD_MS,
            "radarBearingRmseDeg": RADAR_BEARING_RMSE_THRESHOLD_DEG}
        with self._lock:
            snap = self._snapshot if snapshot is None else snapshot
            frame = self._latest_radar_frame
            timestamp = self._latest_radar_timestamp
            origin = self._latest_radar_origin
            detections = self._latest_radar
            world_clock = self._radar_world_clock
        truth_frame = snap.get("frameId")
        result = {"count": 0, "rangeRmseM": None, "bearingRmseDeg": None,
                  "radialVelocityRmseMs": None, "thresholdsProposed": thresholds,
                  "quality": "unavailable", "measurementFrame": frame if frame >= 0 else None,
                  "truthFrame": truth_frame, "detectionCount": len(detections), "matchCoverage": None,
                  "method": "same-frame planar returns versus nearest NPC centers; velocity from heading and speed"}
        if frame < 0 or origin is None:
            return dict(result, reason="no_radar_measurement")
        if (truth_frame != frame or world_clock is None or world_clock[0] != frame
                or not math.isclose(world_clock[1], timestamp, abs_tol=0.001, rel_tol=0.0)):
            return dict(result, reason="radar_and_truth_frame_mismatch")

        def actor_values(actor):
            values = tuple(float(actor[key]) for key in ("x", "y", "yaw", "speed"))
            if all(math.isfinite(value) for value in values):
                return values
            raise ValueError("Nonfinite native vehicle data")

        try:
            _, _, ego_yaw, ego_speed = actor_values(snap.get("ego") or {})
        except (KeyError, TypeError, ValueError):
            return dict(result, reason="invalid_ego_state")
        # The ordinary platform snapshot stores scalar forward speed.
        if snap["ego"].get("gear") == "R":
            ego_speed = -ego_speed
        evx = ego_speed * math.cos(math.radians(ego_yaw))
        evy = ego_speed * math.sin(math.radians(ego_yaw))
        targets = []
        for npc in snap.get("npcs") or []:
            try:
                nx, ny, yaw, speed = actor_values(npc)
            except (KeyError, TypeError, ValueError):
                continue
            targets.append((nx, ny, speed * math.cos(math.radians(yaw)) - evx,
                            speed * math.sin(math.radians(yaw)) - evy))

        ex, ey = origin
        range_errs, bearing_errs, vel_errs = [], [], []
        for det in detections:
            best, best_d = None, RADAR_ERROR_MATCH_DISTANCE_M
            for target in targets:
                d = math.hypot(det["x"] - target[0], det["y"] - target[1])
                if d <= best_d:
                    best, best_d = target, d
            if best is None:
                continue
            nx, ny, rvx, rvy = best
            dx, dy = nx - ex, ny - ey
            truth_range = math.hypot(dx, dy)
            dxd, dyd = det["x"] - ex, det["y"] - ey
            measured_range = math.hypot(dxd, dyd)
            if min(measured_range, truth_range) < 1e-9:
                continue
            truth_bearing = math.degrees(math.atan2(dy, dx))
            meas_bearing = math.degrees(math.atan2(dyd, dxd))
            # Project relative motion onto the observed planar return ray.
            truth_radial = (rvx * dxd + rvy * dyd) / measured_range
            range_errs.append(measured_range - truth_range)
            bearing_errs.append(norm_deg(meas_bearing - truth_bearing))
            vel_errs.append(det["velocity"] - truth_radial)

        if not range_errs:
            return dict(result, reason="no_matched_npc_centers",
                        matchCoverage=0.0 if detections else None)

        def rmse(values):
            return round(math.sqrt(sum(v * v for v in values) / len(values)), 4)

        return dict(result, count=len(range_errs), quality="approximate",
                    matchCoverage=round(len(range_errs) / len(detections), 3),
                    rangeRmseM=rmse(range_errs), bearingRmseDeg=rmse(bearing_errs),
                    radialVelocityRmseMs=rmse(vel_errs))

    @staticmethod
    def pack_lidar_binary(raw: bytes, frame: int, timestamp: float,
                          transform: tuple[float, float, float, float, float, float]) -> bytes:
        """Pack one original CARLA XYZI frame using the v1 48-byte header."""
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise TypeError("raw LiDAR frame must be bytes-like")
        raw_bytes = bytes(raw)
        if len(raw_bytes) % 16:
            raise ValueError("raw LiDAR frame must contain complete XYZI records")
        if len(transform) != 6:
            raise ValueError("LiDAR measurement transform must contain 6 values")
        count = len(raw_bytes) // 16
        header = LIDAR_BINARY_HEADER.pack(
            LIDAR_BINARY_MAGIC, LIDAR_BINARY_VERSION, int(frame), count,
            float(timestamp), *(float(value) for value in transform),
        )
        return header + raw_bytes

    def latest_lidar_binary(self) -> tuple[int, bytes] | None:
        """Return the latest raw frame and its frame id without copying queues."""
        with self._lock:
            if self._latest_lidar_packet is None or self._latest_lidar_raw_frame < 0:
                return None
            return self._latest_lidar_raw_frame, self._latest_lidar_packet

    def lidar_stream_snapshot(self) -> dict:
        with self._lock:
            latest = None if self._latest_lidar_packet is None else (
                self._latest_lidar_raw_frame, self._latest_lidar_packet)
            return {"epoch": self._lidar_epoch, "runId": self.run_id,
                    "latest": latest, "error": self._lidar_error}

    def latest_camera_jpeg(self) -> tuple | None:
        """(frame, jpeg_bytes) of the latest CARLA RGB frame, or None."""
        with self._lock:
            if self._latest_camera_jpeg is None:
                return None
            return (self._latest_camera_jpeg_frame,
                    self._latest_camera_jpeg)
