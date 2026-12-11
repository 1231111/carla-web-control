"""Real CARLA adapter (Phase 5) — talks to a CARLA 1.0 server via the
`carla` Python client package.

The client package is imported lazily, so the backend still starts without
it; :meth:`CARLAAdapter.connect` then reports a clear error instead of
crashing. The client is deliberately NOT in ``requirements.txt``: it must match
the server release, and only Unreal Engine 4 clients (up to 0.9.16) are on
PyPI. ``deploy/windows/start_all.py`` installs the wheel shipped inside the
CARLA package (``PythonAPI/carla/dist``) so the two always agree.

Coordinate mapping (CARLA -> platform snapshot, same shape as
``DemoSimulation.snapshot`` so the frontend, WebSocket and precision
endpoints work unchanged):
- CARLA world is left-handed: +X east, +Y south, Z up; yaw in degrees,
  0 = +X, positive = clockwise seen from above.
- Platform: x east, y north, yaw in degrees CCW from +X.
  ``x = cx``; ``y = -cy``; ``yaw_deg = -cyaw`` (normalised to -180..180).

Synchronous mode: the server runs with ``fixed_delta_seconds = 0.05``
(the platform tick), and :meth:`CARLAAdapter.step` advances exactly one
``world.tick()``. CARLA's TrafficManager drives the NPCs (autopilot).

What this adapter does NOT do (honest scope):
- No GPU work happens in this process; the CARLA *server* (Unreal) needs
  its own machine with an NVIDIA GPU. This VM has no GPU and no CARLA
  server, so end-to-end runs cannot be verified here — only the mapping
  logic (unit tests) and the clean failure path (no server reachable).
- No ROS bridge: the platform's own REST/WebSocket API is the interface;
  a ROS 2 bridge is a later phase.
- Friction is not exposed by CARLA as a global setting, so the adapter
  reports ``friction: False`` in capabilities and keeps the Demo default
  (0.8) in the snapshot environment for display only.
"""

from __future__ import annotations

import asyncio
import math
import os
import struct
import threading
import time
import uuid

from .simulation import (
    CARLA_CAPABILITIES,
    CARLA_UNAVAILABLE,
    DT,
    SimulatorAdapter,
)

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
    """The ``adapter.sim`` surface the precision endpoints and the WebSocket
    read (``bsm_records``, ``events``, ``environment``, step/latency stats).
    Updated by the adapter on every tick; all values come from the real
    CARLA run, never from the Demo simulation."""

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
    """Real CARLA adapter. Requires a reachable CARLA server + the ``carla``
    client package. Without either, every operation reports the reason
    instead of pretending to be connected."""

    def __init__(self):
        self.connected = False
        self.map_id = CARLA_DEFAULT_MAP
        self._carla = None          # lazily imported carla module
        self._client = None
        self._world = None
        self._tm = None
        try:
            self._tm_port = int(os.environ.get("CARLA_TM_PORT", str(CARLA_DEFAULT_TM_PORT)))
        except (TypeError, ValueError):
            raise ValueError("CARLA_TM_PORT must be an integer TCP port; platform ports 8000/8001 are reserved") from None
        if not 1 <= self._tm_port <= 65535 or self._tm_port in {8000, 8001}:
            raise ValueError("CARLA_TM_PORT must be a valid dedicated TCP port; platform ports 8000/8001 are reserved")
        self._ego = None
        self._sensors: list = []
        self._npcs: list = []
        self._spawned: list = []    # every actor we created, for cleanup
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
    def _require_carla(self):
        if self._carla is None:
            try:
                import carla  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "carla client package is not installed; install the wheel from "
                    "<CARLA_ROOT>\\PythonAPI\\carla\\dist (it must match the server release) "
                    "on the platform machine") from exc
            self._carla = carla
        return self._carla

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
        caps = dict(CARLA_CAPABILITIES)
        if self.connected:
            caps.update({"camera": True, "lidar": True, "radar": True,
                         "sync": True, "step": True, "weather": True,
                         "carla": True, "available": True})
            caps.pop("reason", None)
        return {"connected": self.connected, "adapter": "carla",
                "engine": "CARLAAdapter", "status": self._status,
                "capabilities": caps, "mapId": self.map_id,
                "server": getattr(self, "_server_info", None)}

    async def connect(self, config=None):
        self._clear_lidar_source()
        self._clear_radar_source()
        cfg = config or {}
        host = cfg.get("host") or "127.0.0.1"
        port = int(cfg.get("port") or CARLA_DEFAULT_PORT)
        map_id = cfg.get("mapId") or cfg.get("map") or CARLA_DEFAULT_MAP
        timeout = float(cfg.get("timeout", 10.0))
        try:
            carla = self._require_carla()
        except RuntimeError as exc:
            return {"connected": False, "reason": str(exc)}
        try:
            client, world = await asyncio.to_thread(
                self._connect_blocking, carla, host, port, map_id, timeout)
        except Exception as exc:  # server unreachable / wrong version / timeout
            return {"connected": False,
                    "reason": f"cannot reach CARLA server at {host}:{port}: {exc}"}
        self._client, self._world = client, world
        self._server_info = {"host": host, "port": port, "map": map_id,
                             "version": client.get_server_version()}
        self.map_id = map_id
        self.connected = True
        self._status = "idle"
        return {"connected": True, "adapter": "carla",
                "engine": "CARLAAdapter", "server": self._server_info}

    def _connect_blocking(self, carla, host, port, map_id, timeout):
        # Fail fast when nothing listens: the CARLA client otherwise waits
        # out its full timeout (10 s) before reporting the server missing.
        import socket
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.settimeout(3.0)
        try:
            probe.connect((host, port))
        except OSError as exc:
            raise RuntimeError(
                f"nothing is listening on {host}:{port} ({exc})") from exc
        finally:
            probe.close()
        client = carla.Client(host, port)
        client.set_timeout(timeout)
        try:
            world = client.load_world(map_id)
        except Exception:
            world = client.get_world()
        tm = client.get_trafficmanager(self._tm_port)
        tm.set_hybrid_physics_mode(False)
        settings = world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = DT
        world.apply_settings(settings)
        tm.set_synchronous_mode(True)
        self._tm = tm
        return client, world

    async def disconnect(self):
        self._clear_lidar_source()
        self._clear_radar_source()
        if self._world is not None:
            try:
                await asyncio.to_thread(self._disconnect_blocking)
            except Exception:
                pass
        self._client = self._world = self._tm = None
        self._ego = None
        self._sensors = []
        self._npcs = []
        self._spawned = []
        with self._lock:
            self._latest_lidar = []
            self._latest_lidar_frame = -1
            self._latest_lidar_raw = None
            self._latest_lidar_packet = None
            self._latest_lidar_raw_frame = -1
        self.connected = False
        self._status = "idle"
        self.run_id = None
        return {"connected": False}

    def _disconnect_blocking(self):
        for actor in list(self._spawned):
            try:
                actor.destroy()
            except Exception:
                pass
        self._spawned = []
        try:
            settings = self._world.get_settings()
            settings.synchronous_mode = False
            settings.fixed_delta_seconds = None
            self._world.apply_settings(settings)
        except Exception:
            pass

    async def get_capabilities(self):
        return (await self.get_status())["capabilities"]

    # -- maps / scenarios / actors ---------------------------------------
    async def load_map(self, map_id):
        if not self.connected:
            raise RuntimeError(CARLA_UNAVAILABLE)
        self._clear_lidar_source()
        self._clear_radar_source()
        def _load():
            world = self._client.load_world(map_id)
            settings = world.get_settings()
            settings.synchronous_mode = True
            settings.fixed_delta_seconds = DT
            world.apply_settings(settings)
            return world
        self._world = await asyncio.to_thread(_load)
        self.map_id = map_id
        return {"mapId": map_id}

    async def load_scenario(self, scenario):
        return {"loaded": True, "scenarioId": (scenario or {}).get("id"),
                "note": "CARLA runs use the live map + TrafficManager; "
                        "scenario files are not interpreted yet"}

    async def spawn_actor(self, config):
        if not self.connected:
            raise RuntimeError(CARLA_UNAVAILABLE)
        cfg = config or {}
        actor = await asyncio.to_thread(
            self._spawn_vehicle_blocking,
            cfg.get("blueprint", "vehicle.audi.a2"),
            cfg.get("x"), cfg.get("y"), cfg.get("yawDeg"))
        self._spawned.append(actor)
        return {"spawned": True, "actorId": actor.id,
                "blueprint": cfg.get("blueprint")}

    def _spawn_vehicle_blocking(self, blueprint_id, x, y, yaw_deg):
        carla = self._carla
        lib = self._world.get_blueprint_library()
        bp = lib.find(blueprint_id)
        points = self._world.get_map().get_spawn_points()
        if x is None or y is None:
            import random
            spawn = random.choice(points)
        else:
            spawn = carla.Transform(
                carla.Location(x=x, y=-y, z=0.5),
                carla.Rotation(yaw=sim_yaw_to_carla_deg(yaw_deg or 0.0)))
        actor = self._world.spawn_actor(bp, spawn)
        return actor

    async def destroy_actor(self, actor_id):
        for actor in list(self._spawned):
            if actor.id == actor_id:
                await asyncio.to_thread(actor.destroy)
                self._spawned.remove(actor)
                return {"destroyed": True, "actorId": actor_id}
        return {"destroyed": False, "reason": f"actor {actor_id} not found"}

    async def set_environment(self, config):
        if not self.connected:
            raise RuntimeError(CARLA_UNAVAILABLE)
        cfg = config or {}
        weather = str(cfg.get("weather", "clear")).lower()
        preset = {"clear": "ClearNoon", "rain": "HardRainNoon",
                  "fog": "FoggyNoon", "night": "ClearNight",
                  "cloudy": "CloudyNoon"}.get(weather, "ClearNoon")
        def _set():
            carla = self._carla
            self._world.set_weather(
                getattr(carla.WeatherParameters, preset))
            w = self._world.get_weather()
            return {"precipitation": w.precipitation,
                    "fogDensity": w.fog_density,
                    "sunAltitude": w.sun_altitude_angle}
        vals = await asyncio.to_thread(_set)
        env = self.sim.environment
        env["weather"] = weather
        env["rain"] = float(vals["precipitation"]) / 100.0
        env["fog"] = float(vals["fogDensity"]) / 100.0
        env["timeOfDay"] = ("night" if vals["sunAltitude"] <= 0 else "day")
        return dict(env)

    # -- run lifecycle ---------------------------------------------------
    async def start_run(self, config=None):
        if not self.connected:
            raise RuntimeError(CARLA_UNAVAILABLE)
        cfg = config or {}
        npc_count = int(cfg.get("npcCount", 8))
        seed = int(cfg.get("seed", 42))
        await asyncio.to_thread(self._start_run_blocking, npc_count, seed)
        self.run_id = str(uuid.uuid4())
        self._frame_id = 0
        self._sim_time = 0.0
        self._collisions = 0
        self._near_misses = 0
        self._status = "running"
        self.sim.note_event("run_start",
                            f"CARLA run started on {self.map_id} "
                            f"with {npc_count} NPCs", 0.0)
        return {"runId": self.run_id, "status": "running"}

    def _start_run_blocking(self, npc_count, seed):
        carla = self._carla
        self._destroy_run_actors()
        if self._tm is not None:
            self._tm.set_random_device_seed(seed)
        lib = self._world.get_blueprint_library()
        points = self._world.get_map().get_spawn_points()
        import random
        rng = random.Random(seed)
        ego_bp = lib.find(CARLA_EGO_BLUEPRINT)
        ego_bp.set_attribute("role_name", "ego_vehicle")
        self._ego = self._world.spawn_actor(
            ego_bp, rng.choice(points))
        self._spawned.append(self._ego)
        self._attach_sensors()
        # NPCs on autopilot via TrafficManager.
        candidates = [b for b in lib.filter("vehicle.*")
                      if b.id != CARLA_EGO_BLUEPRINT
                      and int(b.get_attribute("number_of_wheels") or 4) == 4]
        rng.shuffle(candidates)
        self._npcs = []
        for i in range(max(0, npc_count)):
            bp = candidates[i % len(candidates)]
            try:
                npc = self._world.spawn_actor(
                    bp, points[(i + 1) % len(points)])
            except Exception:
                continue
            try:
                npc.set_autopilot(True, self._tm_port)
            except Exception:
                pass
            self._npcs.append(npc)
            self._spawned.append(npc)

    def _destroy_run_actors(self):
        self._clear_lidar_source()
        self._clear_radar_source()
        for actor in list(self._spawned):
            try:
                actor.destroy()
            except Exception:
                pass
        self._spawned = []
        self._ego = None
        self._npcs = []
        self._sensors = []
        with self._lock:
            self._latest_lidar = []
            self._latest_lidar_frame = -1
            self._latest_lidar_raw = None
            self._latest_lidar_packet = None
            self._latest_lidar_raw_frame = -1

    def _attach_sensors(self):
        carla = self._carla
        lib = self._world.get_blueprint_library()
        ego = self._ego
        specs = [
            ("sensor.lidar.ray_cast",
             {"channels": "32", "range": "50",
              "points_per_second": "500000", "rotation_frequency": "10",
              "upper_fov": "10", "lower_fov": "-30"},
             carla.Transform(carla.Location(x=0.0, z=2.4)),
             self._on_lidar),
            ("sensor.camera.rgb",
             {"image_size_x": "800", "image_size_y": "600", "fov": "90"},
             carla.Transform(carla.Location(x=1.8, z=1.4)),
             self._on_camera),
            (CARLA_RADAR_BLUEPRINT,
             dict(CARLA_RADAR_ATTRIBUTES),
             carla.Transform(carla.Location(x=CARLA_RADAR_MOUNT_X,
                                            z=CARLA_RADAR_MOUNT_Z)),
             self._on_radar),
            ("sensor.other.gnss", {},
             carla.Transform(carla.Location(z=1.5)), self._on_gnss),
            ("sensor.other.collision", {},
             carla.Transform(), self._on_collision),
        ]
        for bp_id, attrs, transform, cb in specs:
            try:
                bp = lib.find(bp_id)
                for k, v in attrs.items():
                    bp.set_attribute(k, v)
                sensor = self._world.spawn_actor(bp, transform, attach_to=ego)
                if bp_id == "sensor.lidar.ray_cast":
                    generation = self._lidar_epoch
                    sensor.listen(lambda data, generation=generation: self._on_lidar(data, generation))
                elif bp_id == CARLA_RADAR_BLUEPRINT:
                    generation = self._radar_epoch
                    sensor.listen(lambda data, generation=generation: self._on_radar(data, generation))
                else:
                    sensor.listen(cb)
                self._sensors.append(sensor)
                self._spawned.append(sensor)
            except Exception:
                continue

    # -- sensor callbacks (CARLA threads; only store latest data) --------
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

    # -- stepping / control / state --------------------------------------
    async def pause_run(self):
        if self._status == "running":
            self._status = "paused"
        return {"runId": self.run_id, "status": self._status}

    async def resume_run(self):
        if self._status == "paused":
            self._status = "running"
        return {"runId": self.run_id, "status": self._status}

    async def stop_run(self):
        if self._status in ("running", "paused"):
            await asyncio.to_thread(self._destroy_run_actors)
            self._status = "stopped"
        return {"runId": self.run_id, "status": self._status}

    async def step(self):
        if not self.connected or self._world is None:
            raise RuntimeError(CARLA_UNAVAILABLE)
        if self._status == "paused" or self._ego is None:
            return self._snapshot
        t0 = time.monotonic()
        snap = await asyncio.to_thread(self._tick_blocking)
        self.sim.note_step_ms((time.monotonic() - t0) * 1000.0)
        if self._control_received_at is not None:
            # Command latency: control arrival -> next executed tick.
            self.sim.note_latency_ms(
                (time.monotonic() - self._control_received_at) * 1000.0)
            self._control_received_at = None
        for cb in list(self._state_callbacks):
            try:
                cb(snap)
            except Exception:
                pass
        return snap

    def _tick_blocking(self) -> dict:
        world = self._world
        with self._lock:
            radar_epoch = self._radar_epoch
        frame = world.tick()
        # get_snapshot returns CARLA's cached world state. Its elapsed time
        # is in the sensor clock domain, unlike the local Run counter.
        try:
            native_snapshot = world.get_snapshot()
            timestamp = float(native_snapshot.timestamp.elapsed_seconds)
            radar_clock = ((frame, timestamp) if native_snapshot.frame == frame
                           and math.isfinite(timestamp) and timestamp >= 0 else None)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            radar_clock = None
        self._frame_id = frame
        self._sim_time = round(self._sim_time + DT, 3)
        ego = self._ego
        tr = ego.get_transform()
        vel = ego.get_velocity()
        speed = math.sqrt(vel.x ** 2 + vel.y ** 2 + vel.z ** 2)
        accel = (speed - self._last_speed) / DT if DT else 0.0
        self._last_speed = speed
        # Forward speed (signed) via the heading direction.
        yaw_rad = math.radians(carla_yaw_to_sim_deg(tr.rotation.yaw))
        fwd_speed = vel.x * math.cos(yaw_rad) + (-vel.y) * math.sin(yaw_rad)
        x, y = carla_to_sim_xy(tr.location.x, tr.location.y)
        c = self._last_control
        ego_state = {
            "x": round(x, 3), "y": round(y, 3),
            "yaw": round(carla_yaw_to_sim_deg(tr.rotation.yaw), 2),
            "speed": round(abs(fwd_speed), 3),
            "steer": round(c["steer"], 3),
            "throttle": round(c["throttle"], 3),
            "brake": round(c["brake"], 3),
            "gear": "R" if c.get("reverse") else "D",
            "accel": round(accel, 3),
            "dynamicsModel": "carla",
            "slipAngleDeg": 0.0, "lateralAccel": 0.0, "yawRateDeg": 0.0,
        }
        npcs = []
        for actor in list(self._npcs):
            try:
                npcs.append(self._npc_state(actor))
            except Exception:
                continue
        # Nearest NPC + simple TTC (same definition as the Demo sim).
        nearest = None
        ttc = None
        for n in npcs:
            dx, dy = n["x"] - x, n["y"] - y
            dist = math.hypot(dx, dy)
            if nearest is None or dist < nearest:
                nearest = dist
            ahead = dx * math.cos(yaw_rad) + dy * math.sin(yaw_rad)
            if ahead > 0:
                rel = (n["speed"] * math.cos(
                    math.radians(n["yaw"] - ego_state["yaw"]))) - fwd_speed
                closing = -rel
                if closing > 0.1:
                    cand = dist / closing
                    ttc = cand if ttc is None else min(ttc, cand)
        # Traffic light nearest the ego.
        phase = self._nearest_traffic_light(x, y)
        # BSM records for ego + first 4 NPCs (same record shape as Phase 4).
        vuts = [("ego", ego_state)] + [
            (n["id"], n) for n in npcs[:4]]
        self.sim.bsm_vut_ids = [v[0] for v in vuts]
        for vid, st in vuts:
            self.sim.bsm_records.append({
                "frameId": frame, "simTime": self._sim_time,
                "vehicleId": vid, "x": st["x"], "y": st["y"],
                "headingDeg": st["yaw"], "speed": st["speed"],
                "accel": st.get("accel", 0.0)})
        self.sim.bsm_records = self.sim.bsm_records[-50000:]
        snap = {
            "runId": self.run_id, "status": self._status,
            "frameId": frame, "simulationTime": self._sim_time,
            "timeScale": 1.0, "ego": ego_state, "npcs": npcs,
            "trafficLight": {"phase": phase, "timeInPhase": 0.0},
            "ttc": round(ttc, 2) if ttc is not None else None,
            "nearestNpcDistance": (round(nearest, 2)
                                  if nearest is not None else None),
            "collisions": self._collisions,
            "nearMisses": self._near_misses,
            "events": self.sim.events[-20:],
            "environment": dict(self.sim.environment),
            "controlMode": "Autonomous", "velocityLimit": 15.0,
            "emergency": False,
            "bsmCount": len(self.sim.bsm_records),
            "bsmVutCount": len(self.sim.bsm_vut_ids),
            "algorithm": {"name": "CARLA",
                          "status": "running"
                          if self._status == "running" else "stopped"},
            "sensors": {
                "camera": ("ok" if self._latest_camera else "unavailable"),
                "lidar": ("ok" if self._latest_lidar_frame >= 0
                          else "unavailable"),
                "lidarPoints": len(self._latest_lidar_raw or b"") // 16,
            },
        }
        with self._lock:
            if radar_epoch == self._radar_epoch and world is self._world:
                self._radar_world_clock = radar_clock
            snap["sensors"].update(radar=self._radar_status(), radarDetections=len(self._latest_radar))
            self._snapshot = snap
        return snap

    def _npc_state(self, actor) -> dict:
        tr = actor.get_transform()
        vel = actor.get_velocity()
        speed = math.sqrt(vel.x ** 2 + vel.y ** 2)
        bb = actor.bounding_box
        # CARLA extents are in the actor frame: x = forward (length),
        # y = lateral (width). max/min guards against swapped axes.
        length = round(bb.extent.x * 2, 2)
        width = round(bb.extent.y * 2, 2)
        length, width = max(length, width), min(length, width)
        x, y = carla_to_sim_xy(tr.location.x, tr.location.y)
        color = "#888888"
        try:
            color = actor.attributes.get("color") or color
            if isinstance(color, str) and not color.startswith("#"):
                color = "#" + color
        except Exception:
            pass
        return {
            "id": str(actor.id), "type": npc_type_from_blueprint(
                actor.type_id, length),
            "x": round(x, 3), "y": round(y, 3),
            "yaw": round(carla_yaw_to_sim_deg(tr.rotation.yaw), 2),
            "speed": round(speed, 3), "length": length, "width": width,
            "color": color,
        }

    def _nearest_traffic_light(self, x: float, y: float) -> str:
        try:
            lights = self._world.get_actors().filter(
                "traffic.traffic_light*")
            best, best_d = None, 40.0
            for light in lights:
                loc = light.get_transform().location
                lx, ly = carla_to_sim_xy(loc.x, loc.y)
                d = math.hypot(lx - x, ly - y)
                if d < best_d:
                    best, best_d = light, d
            if best is not None:
                return traffic_light_phase(str(best.get_state()))
        except Exception:
            pass
        return "green"

    async def apply_vehicle_control(self, control):
        if not control:
            return dict(self._last_control)
        self._control_received_at = time.monotonic()
        mapped = control_to_carla(control)
        self._last_control = mapped
        if self.connected and self._ego is not None:
            def _apply():
                carla = self._carla
                self._ego.apply_control(carla.VehicleControl(
                    throttle=mapped["throttle"], steer=mapped["steer"],
                    brake=mapped["brake"], reverse=mapped["reverse"],
                    hand_brake=mapped["hand_brake"]))
            await asyncio.to_thread(_apply)
        return dict(self._last_control)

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
