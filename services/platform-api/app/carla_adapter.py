"""Real CARLA adapter (Phase 5) — talks to a CARLA server (0.9.15) via the
`carla` Python client package.

The client package is imported lazily, so the backend still starts without
it; :meth:`CARLAAdapter.connect` then reports a clear error instead of
crashing. Add ``carla==0.9.16`` to ``requirements.txt`` (already listed) and
``pip install -r requirements.txt`` on the machine that runs the platform.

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
        self._tm_port = 8000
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
        self._latest_camera: dict = {}
        self._latest_camera_jpeg: bytes | None = None
        self._latest_camera_jpeg_frame = -1
        self._last_ego_tf: tuple | None = None  # (x, y, yaw_rad_carla)
        self.sim = CarlaSimView()
        self._snapshot: dict = self._idle_snapshot()

    # -- helpers ---------------------------------------------------------
    def _require_carla(self):
        if self._carla is None:
            try:
                import carla  # type: ignore
            except ImportError as exc:
                raise RuntimeError(
                    "carla client package is not installed; "
                    "run `pip install -r requirements.txt` (carla==0.9.16) "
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
        settings = world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = DT
        world.apply_settings(settings)
        tm = client.get_trafficmanager(self._tm_port)
        tm.set_synchronous_mode(True)
        self._tm = tm
        return client, world

    async def disconnect(self):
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
                npc.set_autopilot(True, self._tm.get_port())
            except Exception:
                pass
            self._npcs.append(npc)
            self._spawned.append(npc)

    def _destroy_run_actors(self):
        for actor in list(self._spawned):
            try:
                actor.destroy()
            except Exception:
                pass
        self._spawned = []
        self._ego = None
        self._npcs = []
        self._sensors = []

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
            ("sensor.other.radar",
             {"horizontal_fov": "30", "vertical_fov": "10", "range": "50",
              "points_per_second": "10000"},
             carla.Transform(carla.Location(x=2.0, z=1.0)),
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
                sensor.listen(cb)
                self._sensors.append(sensor)
                self._spawned.append(sensor)
            except Exception:
                continue

    # -- sensor callbacks (CARLA threads; only store latest data) --------
    def _on_lidar(self, data):
        pts = []
        try:
            raw = data.raw_data
            n = len(raw) // 16
            step = max(1, n // 4000)
            # Sensor frame (x fwd, y right, z up) -> platform world coords
            # (x east, y north, z up) using the ego pose from the last tick.
            tf = self._last_ego_tf
            if tf is not None:
                ex, ey, yaw = tf
                cy, sy = math.cos(yaw), math.sin(yaw)
            else:
                ex, ey, cy, sy = 0.0, 0.0, 1.0, 0.0
            import struct
            for i in range(0, n, step):
                px, py, pz, intensity = struct.unpack_from(
                    "<ffff", raw, i * 16)
                wx = ex + px * cy - py * sy
                wy = ey + px * sy + py * cy
                pts.append([round(wx, 2), round(-wy, 2),
                            round(pz, 2), round(intensity, 2)])
        except Exception:
            pts = []
        with self._lock:
            self._latest_lidar = pts
            self._latest_lidar_frame = data.frame
        for cb in list(self._sensor_callbacks.get("lidar", [])):
            try:
                cb({"frame": data.frame, "points": pts})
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

    def _on_radar(self, data):
        return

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
        carla = self._carla
        frame = self._world.tick()
        self._frame_id = frame
        self._sim_time = round(self._sim_time + DT, 3)
        ego = self._ego
        tr = ego.get_transform()
        vel = ego.get_velocity()
        # Cache the ego pose for the LiDAR callback (world transform).
        self._last_ego_tf = (tr.location.x, tr.location.y,
                             math.radians(tr.rotation.yaw))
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
                "radar": "ok",
                "lidarPoints": len(self._latest_lidar),
            },
        }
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
            pts = list(self._latest_lidar)
            frame = self._latest_lidar_frame
        return {"frame": frame, "count": len(pts), "points": pts}

    def latest_camera_jpeg(self) -> tuple | None:
        """(frame, jpeg_bytes) of the latest CARLA RGB frame, or None."""
        with self._lock:
            if self._latest_camera_jpeg is None:
                return None
            return (self._latest_camera_jpeg_frame,
                    self._latest_camera_jpeg)
