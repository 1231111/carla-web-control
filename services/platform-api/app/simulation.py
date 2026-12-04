"""AW-HIL virtual-simulation core.

Demo simulation engine for the platform API (Phase 1-3 scope).

Design notes (read before changing behaviour):
- Fixed step ``dt = 0.05`` s. All motion, lights, TTC and collisions are
  computed from real simulated positions/velocities every tick -- nothing
  is synthesised with sin()/cos() time formulas.
- Deterministic: one ``random.Random(seed)`` drives NPC type, desired
  speed and spawn placement. Same seed + same config => same run.
- Collision avoidance is real: same-lane following with a speed-dependent
  safe gap, traffic lights that actually stop vehicles at the stop line,
  and intersection-conflict yielding (a vehicle only enters the
  intersection when no crossing vehicle is closer to the shared conflict
  point). Friction ``mu`` (0.1-0.9) sets the real braking limit
  ``max_decel = mu * 9.81 * 0.8`` and therefore the real stopping
  distance; low friction really does mean longer stopping distances.
- In-memory only in this phase (no Postgres/Redis -- see README). One
  run at a time; the API layer serialises access with an asyncio lock.
- Yaw is reported in **degrees** (CARLA/AWSIM convention, -180..180);
  internally the sim uses radians.
- Everything here is Demo data. It must never be presented as a real
  CARLA run; snapshots carry no real-engine claim and the CARLAAdapter
  below always reports itself unavailable.
"""

from __future__ import annotations

import hashlib
import math
import random
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .dynamics import BicycleModel, BicycleParams, BicycleState

DT = 0.05
GRAVITY = 9.81
INTERSECTION_HALF = 10.0          # intersection box is |x|<10, |y|<10
LANE_OFFSET = 3.5                 # lane centre offset from road centreline
ROAD_END = 80.0                   # NPC lanes run from -80 to +80
EGO_WHEELBASE = 2.8
EGO_LENGTH = 4.62
EGO_WIDTH = 1.86

NPC_TYPES = {
    # type: (length m, width m, colour)
    "sedan": (4.62, 1.86, "#5b9bd5"),
    "suv": (4.75, 1.90, "#ed7d31"),
    "van": (5.10, 2.00, "#a5a5a5"),
    "bus": (9.20, 2.50, "#ffc000"),
}

# Lane definitions. ``axis`` is the coordinate that changes along the lane,
# ``dir`` the travel direction along that axis, ``yaw_deg`` the heading.
LANES = {
    "NB": {"axis": "y", "dir": 1, "yaw_deg": 90.0, "light": "NS", "fixed": ("x", LANE_OFFSET)},
    "SB": {"axis": "y", "dir": -1, "yaw_deg": -90.0, "light": "NS", "fixed": ("x", -LANE_OFFSET)},
    "EB": {"axis": "x", "dir": 1, "yaw_deg": 0.0, "light": "EW", "fixed": ("y", -LANE_OFFSET)},
    "WB": {"axis": "x", "dir": -1, "yaw_deg": 180.0, "light": "EW", "fixed": ("y", LANE_OFFSET)},
}

# Ego route: square loop around the city-intersection block.
# Start (3.5, -70) heading north; left turns at (3.5, 3.5) -> west,
# (-3.5, 3.5) -> south, (-3.5, -3.5) -> east, (3.5, -3.5) -> north,
# then the small square repeats. Segments are cyclic: after the last
# point the route continues to waypoint index 1.
ROUTE_POINTS = [(3.5, -70.0), (3.5, 3.5), (-3.5, 3.5), (-3.5, -3.5), (3.5, -3.5)]
ROUTE_SEGMENTS = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 1)]

WEATHERS = {"clear", "cloudy", "rain", "snow", "fog", "dust", "night", "dawn", "dusk"}
TIMES_OF_DAY = {"day", "night", "dawn", "dusk", "morning", "afternoon", "evening"}
CONTROL_MODES = {"Autonomous", "Local", "Remote", "Stop"}


def _norm_angle(a: float) -> float:
    while a > math.pi:
        a -= 2 * math.pi
    while a < -math.pi:
        a += 2 * math.pi
    return a


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _deg(rad: float) -> float:
    d = math.degrees(rad) % 360.0
    return d - 360.0 if d > 180.0 else d


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Route helpers (pure-pursuit polyline)
# ---------------------------------------------------------------------------

def _segment_lengths():
    out = []
    for a, b in ROUTE_SEGMENTS:
        ax, ay = ROUTE_POINTS[a]
        bx, by = ROUTE_POINTS[b]
        out.append(math.hypot(bx - ax, by - ay))
    return out


_SEG_LENS = _segment_lengths()
_SEG_CUM = [0.0]
for _L in _SEG_LENS:
    _SEG_CUM.append(_SEG_CUM[-1] + _L)
ROUTE_TOTAL = _SEG_CUM[-1]


def _route_point_at(s: float):
    """Point on the cyclic route at arc length ``s``."""
    s = s % ROUTE_TOTAL
    for i, length in enumerate(_SEG_LENS):
        if s <= _SEG_CUM[i + 1] or i == len(_SEG_LENS) - 1:
            a, b = ROUTE_SEGMENTS[i]
            ax, ay = ROUTE_POINTS[a]
            bx, by = ROUTE_POINTS[b]
            t = 0.0 if length == 0 else (s - _SEG_CUM[i]) / length
            return (ax + (bx - ax) * t, ay + (by - ay) * t, i)
    return (*ROUTE_POINTS[0], 0)


def _route_nearest(x: float, y: float):
    """(arc length, segment index, lateral error) of the closest route point."""
    best = None
    for i, (a, b) in enumerate(ROUTE_SEGMENTS):
        ax, ay = ROUTE_POINTS[a]
        bx, by = ROUTE_POINTS[b]
        abx, aby = bx - ax, by - ay
        ab2 = abx * abx + aby * aby
        t = 0.0 if ab2 == 0 else _clamp(((x - ax) * abx + (y - ay) * aby) / ab2, 0.0, 1.0)
        cx, cy = ax + abx * t, ay + aby * t
        d = math.hypot(x - cx, y - cy)
        if best is None or d < best[2]:
            best = (_SEG_CUM[i] + t * _SEG_LENS[i], i, d)
    return best


def _next_corner_distance(s: float) -> float:
    s = s % ROUTE_TOTAL
    for bound in _SEG_CUM[1:]:
        if bound > s + 1e-9:
            return bound - s
    return ROUTE_TOTAL - s + _SEG_CUM[1]


def traffic_light(sim_time: float):
    """24 s cycle: NS green 0-10, NS yellow 10-12, EW green 12-22, EW yellow 22-24."""
    t = sim_time % 24.0
    if t < 10.0:
        return "NS_GREEN", t
    if t < 12.0:
        return "NS_YELLOW", t - 10.0
    if t < 22.0:
        return "EW_GREEN", t - 12.0
    return "EW_YELLOW", t - 22.0


def _light_for_group(phase: str, group: str) -> str:
    """'green' | 'yellow' | 'red' for lane group NS/EW in a given phase."""
    if group == "NS":
        return {"NS_GREEN": "green", "NS_YELLOW": "yellow"}.get(phase, "red")
    return {"EW_GREEN": "green", "EW_YELLOW": "yellow"}.get(phase, "red")


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------

@dataclass
class Npc:
    id: str
    key: int                      # deterministic priority key (spawn order)
    type: str
    lane: str
    s: float                      # position along lane axis
    speed: float = 0.0
    desired_speed: float = 8.0
    length: float = 4.62
    width: float = 1.86
    color: str = "#5b9bd5"

    @property
    def pos(self):
        lane = LANES[self.lane]
        if lane["axis"] == "y":
            return (lane["fixed"][1], self.s)
        return (self.s, lane["fixed"][1])

    @property
    def x(self) -> float:
        return self.pos[0]

    @property
    def y(self) -> float:
        return self.pos[1]

    @property
    def yaw_rad(self) -> float:
        return math.radians(LANES[self.lane]["yaw_deg"])

    @property
    def vel(self):
        lane = LANES[self.lane]
        if lane["axis"] == "y":
            return (0.0, lane["dir"] * self.speed)
        return (lane["dir"] * self.speed, 0.0)

    @property
    def dir_vec(self):
        lane = LANES[self.lane]
        if lane["axis"] == "y":
            return (0.0, float(lane["dir"]))
        return (float(lane["dir"]), 0.0)

    def entry_distance(self) -> float | None:
        """Distance along the lane to the stop line; None once inside."""
        lane = LANES[self.lane]
        stop = -INTERSECTION_HALF if lane["dir"] == 1 else INTERSECTION_HALF
        d = (stop - self.s) * lane["dir"]
        return d if d > 0 else None

    def inside_intersection(self) -> bool:
        return -INTERSECTION_HALF < self.s < INTERSECTION_HALF

    def to_dict(self) -> dict:
        x, y = self.pos
        return {
            "id": self.id, "type": self.type, "x": round(x, 3), "y": round(y, 3),
            "yaw": round(_deg(self.yaw_rad), 2), "speed": round(self.speed, 3),
            "length": self.length, "width": self.width, "color": self.color,
        }


@dataclass
class Ego:
    x: float = 3.5
    y: float = -70.0
    yaw: float = math.pi / 2      # heading north
    speed: float = 0.0
    steer: float = 0.0            # normalised -1..1
    throttle: float = 0.0
    brake: float = 0.0
    accel: float = 0.0
    gear: str = "D"

    @property
    def dir_vec(self):
        return (math.cos(self.yaw), math.sin(self.yaw))

    @property
    def vel(self):
        dx, dy = self.dir_vec
        return (dx * self.speed, dy * self.speed)


# ---------------------------------------------------------------------------
# P09: traffic participants (pedestrians / cyclists) — Demo engine.
#
# A participant waits at its pose until its trigger fires, then walks its
# trajectory at a constant speed (straight segments between waypoints).
# - trigger 'none': moves from run start; 'time': sim_time >= atSeconds;
#   'distance': ego within withinM metres; 'manual': never auto-activates
#   (no trigger action in P09 — see A68).
# - After the last waypoint it stops (loop=False, default) or restarts
#   the trajectory (loop=True). No trajectory = stationary participant.
# ---------------------------------------------------------------------------

@dataclass
class Participant:
    id: str
    kind: str                     # 'pedestrian' | 'cyclist'
    model: str
    waypoints: list[tuple[float, float]] = field(default_factory=list)
    speed: float = 1.2
    behavior: str = "crossing"
    trigger: dict = field(default_factory=dict)
    loop: bool = False
    # runtime state
    x: float = 0.0
    y: float = 0.0
    yaw: float = 0.0              # degrees, CCW from +X
    active: bool = False
    finished: bool = False
    wp_index: int = 0

    @property
    def trigger_type(self) -> str:
        t = (self.trigger or {}).get("type")
        return str(t) if t in ("none", "time", "distance", "manual") else "manual"

    def to_dict(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "model": self.model,
            "x": round(self.x, 3), "y": round(self.y, 3),
            "yaw": round(self.yaw, 2), "speed": round(self.speed, 3),
            "behavior": self.behavior, "active": self.active,
            "finished": self.finished, "waypointIndex": self.wp_index,
            "triggerType": self.trigger_type,
        }


# ---------------------------------------------------------------------------
# Demo simulation
# ---------------------------------------------------------------------------

class DemoSimulation:
    """Deterministic demo world: ego + NPC traffic on a city intersection."""

    def __init__(self, seed: int = 42, npc_count: int = 8, scenario_id=None,
                 time_scale: float = 1.0, environment: dict | None = None,
                 control_mode: str = "Autonomous", velocity_limit: float = 8.0,
                 dynamics_model: str = "kinematic",
                 participants: list[dict] | None = None,
                 dynamics_params: dict | None = None):
        self.seed = seed
        self.scenario_id = scenario_id
        self.time_scale = time_scale
        self.status = "idle"      # idle | running | paused | stopped
        self.frame_id = 0
        self.sim_time = 0.0
        # Phase 4: ego dynamics model — "kinematic" (default, unchanged
        # behaviour) or "bicycle" (3-DOF bicycle model, 1 ms substeps).
        if dynamics_model not in ("kinematic", "bicycle"):
            raise ValueError("dynamics_model must be 'kinematic' or 'bicycle'")
        self.dynamics_model = dynamics_model
        self.environment = {
            "weather": "clear", "friction": 0.8,
            "timeOfDay": "day", "rain": 0.0, "fog": 0.0,
            # P10: snowfall intensity + road surface state (defaults).
            "snow": 0.0, "roadState": "dry",
        }
        if environment:
            self.environment.update(environment)
        self.control = {
            "steer": 0.0, "throttle": 0.0, "brake": 0.0,
            "targetSpeed": None, "mode": control_mode, "emergency": False,
        }
        self.velocity_limit = float(velocity_limit)
        self.emergency = False
        self.ego = Ego()
        # Phase 4: bicycle-model state mirrors the ego pose.
        # P13/A63: snapshot ego dynamics params (P08) apply at Run
        # start; only known BicycleParams fields are accepted, absent =
        # backend default (a snapshot without tuning behaves as before).
        _params = BicycleParams()
        if dynamics_params:
            known = set(_params.__dataclass_fields__)
            for key, value in dynamics_params.items():
                if key in known:
                    setattr(_params, key, value)
        self.dynamics = BicycleModel(
            _params,
            BicycleState(x=self.ego.x, y=self.ego.y, yaw=self.ego.yaw))
        self.npcs: list[Npc] = []
        self.events: list[dict] = []
        self._event_seq = 0
        # P09: traffic participants (pedestrians / cyclists). Config is
        # validated by the API layer (validate_participant_configs); the
        # constructor only parses it. Empty list = no participants, and
        # the run behaves exactly as before (hash unchanged, see
        # state_hash).
        self.participants: list[Participant] = []
        for cfg_p in participants or []:
            pose = cfg_p.get("pose") or {}
            wp = [(float(w["x"]), float(w["y"]))
                  for w in (cfg_p.get("trajectory") or [])]
            trigger = dict(cfg_p.get("trigger") or {})
            px, py = float(pose.get("x", 0.0)), float(pose.get("y", 0.0))
            p = Participant(
                id=str(cfg_p["id"]), kind=str(cfg_p["kind"]),
                model=str(cfg_p.get("model") or ""),
                waypoints=wp,
                speed=float(cfg_p.get("speedMps", 0) or 0),
                behavior=str(cfg_p.get("behavior", "cruise")),
                trigger=trigger,
                loop=bool(cfg_p.get("loop", False)),
                x=px, y=py,
                yaw=float(pose.get("yaw", 0.0)),
                active=(trigger.get("type") or "manual") == "none",
            )
            # Already standing on the first waypoint: head for the next
            # one instead of spending a step snapping to it.
            if wp and abs(px - wp[0][0]) < 1e-6 and abs(py - wp[0][1]) < 1e-6:
                p.wp_index = 1 if len(wp) > 1 else 0
                if len(wp) == 1:
                    p.finished = True
            self.participants.append(p)
        self.collisions = 0
        self.near_misses = 0
        self._collision_pairs: set[tuple[str, str]] = set()
        self._near_miss_pairs: set[tuple[str, str]] = set()
        self._prev_phase: str | None = None
        self._prev_ego_speed = 0.0
        self.ttc: float | None = None
        self.nearest_npc_distance: float | None = None
        # Phase 4: BSM records (ego + first 4 NPCs = 5 VUTs, spec >= 4),
        # one record per VUT per step; capped to bound memory.
        self.bsm_records: list[dict] = []
        self.bsm_vut_ids: list[str] = []
        # Phase 4: per-step compute-time stats (ms, rolling last 1000).
        self._step_times_ms: list[float] = []
        # Phase 4: command-to-execution latency stats (ms).
        self._control_received_ns: int | None = None
        self._latencies_ms: list[float] = []
        self._spawn_npcs(npc_count)
        self.bsm_vut_ids = ["ego"] + [n.id for n in self.npcs[:4]]

    def note_control_received(self):
        """Call when a vehicle-control command arrives (latency stats)."""
        self._control_received_ns = time.perf_counter_ns()

    def step_time_stats(self) -> dict:
        vals = sorted(self._step_times_ms)
        if not vals:
            return {"count": 0, "meanMs": None, "maxMs": None, "p95Ms": None,
                    "impliedMaxFps": None}
        mean = sum(vals) / len(vals)
        p95 = vals[min(len(vals) - 1, int(0.95 * len(vals)))]
        return {"count": len(vals), "meanMs": round(mean, 3),
                "maxMs": round(vals[-1], 3), "p95Ms": round(p95, 3),
                "impliedMaxFps": round(1000.0 / mean, 1) if mean > 0 else None}

    def latency_stats(self) -> dict:
        vals = sorted(self._latencies_ms)
        if not vals:
            return {"count": 0, "meanMs": None, "maxMs": None}
        return {"count": len(vals),
                "meanMs": round(sum(vals) / len(vals), 3),
                "maxMs": round(vals[-1], 3)}

    def state_hash(self) -> str:
        """SHA-256 over the rounded full state — determinism check."""
        parts = [f"{self.frame_id}:{self.sim_time:.3f}"]
        e = self.ego
        parts.append(f"ego:{e.x:.6f},{e.y:.6f},{e.yaw:.6f},{e.speed:.6f}")
        for n in self.npcs:
            parts.append(f"{n.id}:{n.s:.6f},{n.speed:.6f}")
        # P09: participants only contribute when present, so a run without
        # participants keeps the exact pre-P09 hash (determinism tests).
        for p in self.participants:
            parts.append(f"{p.id}:{p.x:.6f},{p.y:.6f},{p.yaw:.6f},{p.active}")
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]

    def _record_bsm(self):
        """One BSM record per VUT for this frame (spec §2.4: timestamp,
        position, speed precisely controllable — here taken from the sim
        clock and real simulated state)."""
        ego = self.ego
        vuts = {"ego": (ego.x, ego.y, math.degrees(ego.yaw), ego.speed,
                        ego.accel)}
        for npc in self.npcs[:4]:
            vuts[npc.id] = (npc.x, npc.y, npc.yaw_rad * 180.0 / math.pi,
                            npc.speed, 0.0)
        for vid, (x, y, heading, speed, accel) in vuts.items():
            self.bsm_records.append({
                "frameId": self.frame_id, "simTime": round(self.sim_time, 3),
                "vehicleId": vid, "x": round(x, 3), "y": round(y, 3),
                "headingDeg": round(heading, 2), "speed": round(speed, 3),
                "accel": round(accel, 3),
            })
        if len(self.bsm_records) > 50000:
            self.bsm_records = self.bsm_records[-50000:]

    # -- setup -------------------------------------------------------------
    def _spawn_npcs(self, npc_count: int):
        rng = random.Random(self.seed)
        types = list(NPC_TYPES)
        lanes = ["NB", "SB", "EB", "WB"]
        per_lane: dict[str, list[Npc]] = {ln: [] for ln in lanes}
        for i in range(max(0, npc_count)):
            lane = lanes[i % len(lanes)]
            ntype = types[rng.randrange(len(types))]
            length, width, color = NPC_TYPES[ntype]
            desired = round(rng.uniform(7.0, 11.0), 2)
            # Place along the lane in "along" coordinates u = s * dir, where
            # u = -80 is the spawn end and u increases in travel direction.
            # Sorted, spacing >= length + 3 m, never inside the intersection.
            existing = per_lane[lane]
            # NB lane spawns must stay clear of the ego start pose (3.5,-70):
            # keep the first NB spawn at u >= -58 (12 m ahead of the ego).
            spawn_lo = -58.0 if lane == "NB" else -75.0
            spawn_hi = -45.0 if lane == "NB" else -60.0
            if not existing:
                u = rng.uniform(spawn_lo, spawn_hi)
            else:
                last_u = existing[-1].s * LANES[lane]["dir"]
                u = last_u + rng.uniform(18.0, 30.0)
                if -16.0 < u < 16.0:  # keep out of the intersection box
                    u = 16.0 + rng.uniform(0.0, 5.0)
                if u > 70.0:  # lane full: fall back to the approach end
                    u = rng.uniform(spawn_lo, spawn_hi)
            npc = Npc(id=f"npc-{i + 1:02d}", key=i, type=ntype, lane=lane,
                      s=float(u * LANES[lane]["dir"]), speed=0.0,
                      desired_speed=desired, length=length, width=width,
                      color=color)
            per_lane[lane].append(npc)
            self.npcs.append(npc)
        # sort each lane by travel order (leader first)
        for lane in lanes:
            per_lane[lane].sort(key=lambda n: n.s * LANES[lane]["dir"], reverse=True)

    # -- derived quantities --------------------------------------------------
    def max_decel(self) -> float:
        return self.environment["friction"] * GRAVITY * 0.8

    def _stop_speed(self, dist: float) -> float:
        """Fastest speed from which we can still stop within ``dist`` metres."""
        if dist <= 0:
            return 0.0
        return math.sqrt(2.0 * self.max_decel() * dist)

    def _light_state(self) -> tuple[str, float]:
        return traffic_light(self.sim_time)

    def _add_event(self, etype: str, message: str):
        self._event_seq += 1
        self.events.append({
            "id": str(uuid.uuid4()), "seq": self._event_seq,
            "time": round(self.sim_time, 2), "frame": self.frame_id,
            "type": etype, "message": message,
        })
        if len(self.events) > 200:
            self.events = self.events[-200:]

    # -- per-vehicle speed limits -------------------------------------------
    def _light_limit(self, speed: float, group: str, entry_dist: float | None,
                     length: float) -> float:
        """Speed cap imposed by the traffic light (inf = no restriction).

        ``entry_dist`` is centre-to-stop-line; the vehicle must stop with
        its FRONT bumper ~0.5 m before the line, not its centre on it.
        """
        if entry_dist is None:
            return math.inf  # already inside the intersection: continue
        phase, _ = self._light_state()
        state = _light_for_group(phase, group)
        if state == "green":
            return math.inf
        # red / yellow: stop at the line if we still can, otherwise we are
        # committed and continue through.
        front_dist = entry_dist - length / 2
        if front_dist <= 0.5:
            return 0.0 if speed < 1.0 else math.inf
        stopping = speed * speed / (2.0 * self.max_decel())
        if front_dist <= stopping + 2.0:
            return self._stop_speed(front_dist - 0.5)
        return math.inf

    def _follow_limit(self, me_pos, me_dir, me_speed, me_len, leader) -> float:
        """Speed cap from the vehicle directly ahead in the same lane.

        Physically correct car-following: the follower must be able to
        match the leader's speed (not stop dead) within the remaining
        bumper gap, i.e. target = sqrt(v_leader^2 + 2*a*(gap-3.5)). This
        matters at low friction, where the absolute stopping distance
        from 11 m/s at mu=0.3 (~26 m) far exceeds the spec safe gap, so
        braking must start long before the gap itself gets small. The
        3.5 m stop-behind distance keeps same-lane bumper gaps >= 3 m
        in normal running. The spec safe gap
        (leader/2 + own/2 + 3 + speed*0.8) is additionally enforced by
        capping at the leader's speed while inside it.
        """
        if leader is None:
            return math.inf
        lx, ly = leader["pos"]
        dx, dy = lx - me_pos[0], ly - me_pos[1]
        along = dx * me_dir[0] + dy * me_dir[1]
        lateral = abs(dx * -me_dir[1] + dy * me_dir[0])
        if along <= 0 or along > 60.0 or lateral > 2.5:
            return math.inf
        gap_cc = along
        bumper_gap = gap_cc - (leader["length"] + me_len) / 2
        a_max = self.max_decel()
        target = math.sqrt(max(leader["speed"] ** 2
                               + 2.0 * a_max * max(bumper_gap - 3.5, 0.0), 0.0))
        safe = leader["length"] / 2 + me_len / 2 + 3.0 + me_speed * 0.8
        if gap_cc < safe:
            target = min(target, leader["speed"])
        return target

    def _inside_box(self, x: float, y: float, dx: float, dy: float, length: float) -> bool:
        """True if the vehicle's centre or front bumper is inside |x|<10,|y|<10."""
        if abs(x) < INTERSECTION_HALF and abs(y) < INTERSECTION_HALF:
            return True
        fx, fy = x + dx * length / 2, y + dy * length / 2
        return abs(fx) < INTERSECTION_HALF and abs(fy) < INTERSECTION_HALF

    def _conflict_limit(self, me, others) -> float:
        """Speed cap from crossing traffic at the shared conflict point.

        ``me``/others are dicts with pos, dir_vec, speed, length, key, id,
        inside (already in the intersection box) and line_front (front
        bumper distance to its stop line, inf when inside / no line).
        Priority (spec): a vehicle already inside the intersection
        continues; a vehicle outside yields and stops BEFORE its stop
        line while any crossing vehicle is inside. Between two vehicles
        both inside (or both outside), the one farther from the conflict
        point yields; ties are broken deterministically by spawn key
        (ego key -1 wins ties). Distances are measured from the FRONT
        bumper, and a yielding vehicle stops with its front ~2.5 m short
        of the point (a turning vehicle sweeps a wide arc) and never
        past its stop line.
        """
        limit = math.inf
        mx, my = me["pos"]
        mdx, mdy = me["dir_vec"]
        for o in others:
            if o["id"] == me["id"]:
                continue
            odx, ody = o["dir_vec"]
            cross = mdx * ody - mdy * odx
            if abs(cross) < 0.05:
                continue  # parallel / same lane: following rule handles it
            ox, oy = o["pos"]
            rx, ry = ox - mx, oy - my
            t_me = (rx * ody - ry * odx) / cross
            t_o = (rx * mdy - ry * mdx) / cross
            # The other vehicle still occupies the point while its centre
            # is approaching it OR its rear has not cleared it yet (a long
            # vehicle still overlaps the crossing lane after its centre
            # passes the point). Only skip it once fully clear.
            if not (0.0 < t_me < 30.0
                    and -(o["length"] / 2 + 1.5) < t_o < 30.0):
                continue
            if me.get("inside") and not o.get("inside"):
                continue  # I am already inside: continue, other yields to me
            f_me = t_me - me["length"] / 2   # front-bumper distance to point
            f_o = t_o - o["length"] / 2
            if o["speed"] < 0.3 and not o.get("inside") and f_o > 3.0:
                # Stopped outside the box, waiting at/near its stop line:
                # not an imminent threat. It cannot reach the point
                # before I clear it, and once I am inside it must yield
                # to me (inside-priority above). Without this, a vehicle
                # waits forever for crossing traffic that is itself
                # stopped at a red light.
                continue
            must_yield = False
            if o.get("inside") and not me.get("inside"):
                must_yield = True      # crossing traffic is inside: I wait
            elif t_o <= 0.0:
                must_yield = True      # other is still clearing the point
            elif me["speed"] < 0.3 and o["speed"] < 0.3 \
                    and f_me < 10.0 and f_o < 10.0:
                # both stopped near the point: a pure distance comparison
                # can deadlock (each waits for the other). Exactly one
                # proceeds, decided by spawn key (ego key -1 wins).
                must_yield = me["key"] > o["key"]
            elif f_o < f_me - 0.5:
                must_yield = True      # other is closer to the point
            elif abs(f_me - f_o) <= 0.5 and me["key"] > o["key"]:
                must_yield = True      # tie: lower key proceeds
            if must_yield:
                stopping = me["speed"] ** 2 / (2.0 * self.max_decel())
                # stop before the conflict point AND before my stop line
                stop_ahead = min(f_me - 2.5, me.get("line_front", math.inf) - 0.5)
                if f_me <= stopping + 2.0 or stop_ahead <= stopping + 2.0:
                    limit = min(limit, self._stop_speed(max(stop_ahead, 0.0)))
        return limit

    def _npc_leader(self, npc: Npc):
        """Nearest vehicle ahead in the same lane (NPC or ego)."""
        best = None
        best_along = math.inf
        lane = LANES[npc.lane]
        for other in self.npcs:
            if other is npc or other.lane != npc.lane:
                continue
            along = (other.s - npc.s) * lane["dir"]
            if 0 < along < best_along:
                best_along = along
                best = {"pos": other.pos, "length": other.length,
                        "speed": other.speed}
        # the ego counts as a leader when it is ahead in this lane. Use
        # distance to the lane line (not heading alignment): a mid-turn
        # ego is still physically in front of the NPC on this lane.
        ego = self.ego
        lane = LANES[npc.lane]
        if lane["axis"] == "y":
            lateral = abs(ego.x - lane["fixed"][1])
            along = (ego.y - npc.s) * lane["dir"]
        else:
            lateral = abs(ego.y - lane["fixed"][1])
            along = (ego.x - npc.s) * lane["dir"]
        if 0 < along < best_along and lateral < 2.5:
            best_along = along
            best = {"pos": (ego.x, ego.y), "length": EGO_LENGTH,
                    "speed": ego.speed}
        return best

    def _ego_group_and_entry(self):
        """Traffic-light group + stop-line distance for the ego's leg."""
        _, seg_idx, _ = _route_nearest(self.ego.x, self.ego.y)
        group = "NS" if seg_idx in (0, 2, 4) else "EW"
        entry = None
        if seg_idx == 0 and self.ego.y < -INTERSECTION_HALF:
            entry = -INTERSECTION_HALF - self.ego.y
        return group, entry

    def _ego_leader(self):
        ego = self.ego
        best = None
        best_along = math.inf
        for npc in self.npcs:
            ndx, ndy = npc.dir_vec
            edx, edy = ego.dir_vec
            if abs(ndx * edx + ndy * edy) < 0.9:
                continue  # not the same heading: not a leader
            dx, dy = npc.x - ego.x, npc.y - ego.y
            along = dx * edx + dy * edy
            lateral = abs(dx * -edy + dy * edx)
            if 0 < along < best_along and lateral < 2.5:
                best_along = along
                best = npc
        if best is None:
            return None
        return {"pos": best.pos, "length": best.length, "speed": best.speed}

    # -- main tick ------------------------------------------------------------
    def step(self, dt: float = DT):
        _t0 = time.perf_counter_ns()
        if self._control_received_ns is not None:
            # command-to-execution latency: control received -> this step
            self._latencies_ms.append(
                (_t0 - self._control_received_ns) / 1e6)
            if len(self._latencies_ms) > 1000:
                self._latencies_ms = self._latencies_ms[-1000:]
            self._control_received_ns = None
        self.sim_time += dt
        self.frame_id += 1
        phase, _ = self._light_state()
        if self._prev_phase is not None and phase != self._prev_phase:
            self._add_event("traffic_light", f"Traffic light changed to {phase}")
        self._prev_phase = phase

        a_max = self.max_decel()
        ego = self.ego
        emergency = bool(self.control.get("emergency"))
        mode = self.control.get("mode") or "Autonomous"

        # ---- build uniform views for conflict checks ----------------------
        ego_group, ego_entry = self._ego_group_and_entry()
        views = []
        for npc in self.npcs:
            ndx, ndy = npc.dir_vec
            entry = npc.entry_distance()
            views.append({"id": npc.id, "key": npc.key, "pos": npc.pos,
                          "dir_vec": npc.dir_vec, "speed": npc.speed,
                          "length": npc.length,
                          "inside": self._inside_box(npc.x, npc.y, ndx, ndy, npc.length),
                          "line_front": (entry - npc.length / 2
                                         if entry is not None else math.inf)})
        edx, edy = ego.dir_vec
        ego_view = {"id": "ego", "key": -1, "pos": (ego.x, ego.y),
                    "dir_vec": ego.dir_vec, "speed": ego.speed,
                    "length": EGO_LENGTH,
                    "inside": self._inside_box(ego.x, ego.y, edx, edy, EGO_LENGTH),
                    "line_front": (ego_entry - EGO_LENGTH / 2
                                   if ego_entry is not None else math.inf)}
        views.append(ego_view)

        # ---- NPCs ----------------------------------------------------------
        for npc in self.npcs:
            group = LANES[npc.lane]["light"]
            limit = npc.desired_speed
            limit = min(limit, self._light_limit(npc.speed, group, npc.entry_distance(), npc.length))
            leader = self._npc_leader(npc)
            if leader is not None:
                limit = min(limit, self._follow_limit(
                    npc.pos, npc.dir_vec, npc.speed, npc.length, leader))
            me_view = next(v for v in views if v["id"] == npc.id)
            limit = min(limit, self._conflict_limit(me_view, views))
            target = max(0.0, limit)
            if npc.speed < target:
                npc.speed += min(2.0 * dt, target - npc.speed)
            elif npc.speed > target:
                npc.speed -= min(a_max * dt, npc.speed - target)
            npc.speed = max(0.0, npc.speed)
            lane = LANES[npc.lane]
            npc.s += lane["dir"] * npc.speed * dt
            # wrap around at the far end, only when there is room to re-enter
            if npc.s * lane["dir"] > ROAD_END:
                others = [o for o in self.npcs if o.lane == npc.lane and o is not npc]
                min_along = min((o.s * lane["dir"] for o in others), default=math.inf)
                if min_along > -ROAD_END + npc.length + 4.0:
                    npc.s = -ROAD_END * lane["dir"]
                else:
                    npc.s = ROAD_END * lane["dir"]
                    npc.speed = 0.0

        # ---- ego ------------------------------------------------------------
        s_near, seg_idx, _ = _route_nearest(ego.x, ego.y)
        look_ahead = 3.0 + 0.45 * ego.speed
        look_x, look_y, _ = _route_point_at(s_near + look_ahead)
        desired_yaw = math.atan2(look_y - ego.y, look_x - ego.x)
        yaw_diff = _norm_angle(desired_yaw - ego.yaw)
        corner_dist = _next_corner_distance(s_near)

        if mode in ("Local", "Remote"):
            steer_norm = _clamp(float(self.control.get("steer") or 0.0), -1.0, 1.0)
            steer_angle = steer_norm * 0.55
            tgt = self.control.get("targetSpeed")
            target_speed = float(tgt) if tgt is not None else self.velocity_limit
        else:  # Autonomous (and Stop, which just targets 0)
            steer_angle = _clamp(yaw_diff * 1.5, -0.6, 0.6)
            steer_norm = steer_angle / 0.6
            target_speed = min(self.velocity_limit, 8.0)
            if corner_dist < 15.0:
                target_speed = min(target_speed, 3.5)
            if corner_dist < 8.0:
                target_speed = min(target_speed, 2.5)
            if abs(yaw_diff) > 0.6:
                target_speed = min(target_speed, 3.0)

        # safety limits apply in every mode (collision avoidance is mandatory)
        group, entry = ego_group, ego_entry
        allowed = target_speed
        allowed = min(allowed, self._light_limit(ego.speed, group, entry, EGO_LENGTH))
        leader = self._ego_leader()
        if leader is not None:
            allowed = min(allowed, self._follow_limit(
                (ego.x, ego.y), ego.dir_vec, ego.speed, EGO_LENGTH, leader))
        ego_view["speed"] = ego.speed
        allowed = min(allowed, self._conflict_limit(ego_view, views))
        if mode == "Stop" or emergency:
            allowed = 0.0
        allowed = max(0.0, allowed)

        if mode in ("Local", "Remote"):
            # manual pedals, but never above the safety-allowed speed
            throttle = _clamp(float(self.control.get("throttle") or 0.0), 0.0, 1.0)
            brake_in = _clamp(float(self.control.get("brake") or 0.0), 0.0, 1.0)
            prev = ego.speed
            ego.speed += (throttle * 2.5 - brake_in * a_max) * dt
            ego.speed = max(0.0, ego.speed)
            if ego.speed > allowed:  # safety override: brake at max decel
                ego.speed = max(allowed, ego.speed - a_max * dt)
            ego.throttle, ego.brake = throttle, brake_in
            if ego.speed > prev + 1e-9 and ego.speed >= allowed - 1e-9:
                ego.brake = 1.0  # safety braking is active
            ego.accel = (ego.speed - prev) / dt if dt else 0.0
        else:
            prev = ego.speed
            if ego.speed < allowed:
                ego.speed += min(2.2 * dt, allowed - ego.speed)
            elif ego.speed > allowed:
                ego.speed -= min(a_max * dt, ego.speed - allowed)
            ego.speed = max(0.0, ego.speed)
            ego.accel = (ego.speed - prev) / dt if dt else 0.0
            ego.throttle = _clamp((allowed - prev) * 0.5, 0.0, 1.0) if ego.speed > prev else 0.0
            ego.brake = _clamp((prev - allowed) * 0.5, 0.0, 1.0) if ego.speed < prev else 0.0

        ego.steer = steer_norm
        if self.dynamics_model == "bicycle":
            # Phase 4: 3-DOF bicycle model (1 ms substeps inside the
            # 50 ms main step). Longitudinal pedals are derived from the
            # safety-allowed speed so all existing limits still apply.
            if mode in ("Local", "Remote"):
                throttle = _clamp(float(self.control.get("throttle") or 0.0), 0.0, 1.0)
                brake_in = _clamp(float(self.control.get("brake") or 0.0), 0.0, 1.0)
                if self.dynamics.s.speed > allowed:
                    brake_in = 1.0
                    throttle = 0.0
            else:
                cur = self.dynamics.s.speed
                if cur < allowed:
                    throttle = _clamp((allowed - cur) * 0.4, 0.0, 1.0)
                    brake_in = 0.0
                elif cur > allowed:
                    brake_in = _clamp((cur - allowed) * 0.4, 0.0, 1.0)
                    throttle = 0.0
                else:
                    throttle = brake_in = 0.0
            self.dynamics.step(steer_angle, throttle, brake_in, dt,
                               self.environment["friction"])
            ds = self.dynamics.s
            ego.x, ego.y, ego.yaw = ds.x, ds.y, ds.yaw
            ego.speed = ds.speed
            ego.throttle, ego.brake = throttle, brake_in
            ego.accel = ds.accel_long
        elif ego.speed > 1e-6:
            ego.yaw += (ego.speed / EGO_WHEELBASE) * math.tan(steer_angle) * dt
            ego.yaw = _norm_angle(ego.yaw)
            ego.x += ego.speed * math.cos(ego.yaw) * dt
            ego.y += ego.speed * math.sin(ego.yaw) * dt
        ego.gear = "D"

        self._step_participants(dt)
        self._update_ttc()
        self._detect_events()
        self._record_bsm()
        self._step_times_ms.append((time.perf_counter_ns() - _t0) / 1e6)
        if len(self._step_times_ms) > 1000:
            self._step_times_ms = self._step_times_ms[-1000:]
        return self.snapshot()

    # -- P09 participants ------------------------------------------------------
    def _step_participants(self, dt: float):
        """Advance pedestrians / cyclists along their trajectories.

        Waiting participants check their trigger first (time / distance /
        manual). Active ones walk straight segments between waypoints at
        a constant speed, facing the direction of travel. No trajectory
        means the participant stands still even when triggered.
        """
        ego = self.ego
        for p in self.participants:
            if p.finished:
                continue
            if not p.active:
                t = p.trigger_type
                if t == "time":
                    at = p.trigger.get("atSeconds", 0)
                    if self.sim_time >= float(at or 0):
                        p.active = True
                elif t == "distance":
                    within = float(p.trigger.get("withinM", 0) or 0)
                    if math.hypot(ego.x - p.x, ego.y - p.y) <= within:
                        p.active = True
                # 'manual' never auto-activates (no trigger action in P09);
                # 'none' is already active from construction.
                if not p.active:
                    continue
            if not p.waypoints:
                continue
            tx, ty = p.waypoints[p.wp_index]
            dx, dy = tx - p.x, ty - p.y
            dist = math.hypot(dx, dy)
            step_len = p.speed * dt
            if dist <= max(step_len, 0.05):
                p.x, p.y = tx, ty
                if dist > 1e-9:
                    p.yaw = math.degrees(math.atan2(dy, dx))
                p.wp_index += 1
                if p.wp_index >= len(p.waypoints):
                    if p.loop:
                        p.wp_index = 0
                    else:
                        p.finished = True
            else:
                p.x += dx / dist * step_len
                p.y += dy / dist * step_len
                p.yaw = math.degrees(math.atan2(dy, dx))

    def trigger_participant(self, participant_id: str) -> dict:
        """P13: manually trigger a waiting 'manual' participant.

        Returns the participant dict on success. Raises ValueError with
        a field-level reason when the participant cannot be triggered
        (unknown id / not a manual trigger / already active / finished);
        the API layer maps these to 400/404. The trigger is recorded as
        a sim event so P14 can reuse it (no new event channel).
        """
        for p in self.participants:
            if p.id != participant_id:
                continue
            if p.trigger_type != "manual":
                raise ValueError(
                    f"participant {participant_id} trigger is "
                    f"'{p.trigger_type}', not 'manual'")
            if p.finished:
                raise ValueError(
                    f"participant {participant_id} already finished")
            if p.active:
                raise ValueError(
                    f"participant {participant_id} already active")
            p.active = True
            self._add_event(
                "manual_trigger",
                f"Participant {participant_id} manually triggered")
            return p.to_dict()
        raise KeyError(f"participant {participant_id} not found")

    # -- TTC / events ----------------------------------------------------------
    def _update_ttc(self):
        ego = self.ego
        evx, evy = ego.vel
        best = None
        best_dist = math.inf
        for npc in self.npcs:
            dx, dy = npc.x - ego.x, npc.y - ego.y
            dist = math.hypot(dx, dy)
            if dist < best_dist:
                best_dist = dist
                best = (npc, dx, dy, dist)
        if best is None:
            self.ttc = None
            self.nearest_npc_distance = None
            return
        npc, dx, dy, dist = best
        self.nearest_npc_distance = round(dist, 3)
        nvx, nvy = npc.vel
        # closing speed along the ego->NPC line, from REAL velocities
        ux, uy = (dx / dist, dy / dist) if dist > 1e-9 else (0.0, 0.0)
        closing = (evx - nvx) * ux + (evy - nvy) * uy
        self.ttc = round(dist / closing, 3) if closing > 0.1 else None

    def _rects_overlap(self, ax, ay, ayaw, alen, awid, bx, by, byaw, blen, bwid) -> bool:
        """SAT overlap of two rectangles, half-extents shrunk by 0.9."""
        ahl, ahw = alen / 2 * 0.9, awid / 2 * 0.9
        bhl, bhw = blen / 2 * 0.9, bwid / 2 * 0.9
        axes = [
            (math.cos(ayaw), math.sin(ayaw)), (-math.sin(ayaw), math.cos(ayaw)),
            (math.cos(byaw), math.sin(byaw)), (-math.sin(byaw), math.cos(byaw)),
        ]
        dx, dy = bx - ax, by - ay
        for ux, uy in axes:
            proj = abs(dx * ux + dy * uy)
            ra = ahl * abs(math.cos(ayaw) * ux + math.sin(ayaw) * uy) \
                + ahw * abs(-math.sin(ayaw) * ux + math.cos(ayaw) * uy)
            rb = bhl * abs(math.cos(byaw) * ux + math.sin(byaw) * uy) \
                + bhw * abs(-math.sin(byaw) * ux + math.cos(byaw) * uy)
            if proj >= ra + rb:
                return False
        return True

    def _detect_events(self):
        ego = self.ego
        bodies = [("ego", ego.x, ego.y, ego.yaw, EGO_LENGTH, EGO_WIDTH, None)]
        for npc in self.npcs:
            bodies.append((npc.id, npc.x, npc.y, npc.yaw_rad, npc.length, npc.width, npc))
        # P09: participants reuse the same SAT body check (pedestrian
        # 0.5 x 0.5 m, cyclist 1.8 x 0.6 m) — no new collision model.
        for p in self.participants:
            plen, pwid = (0.5, 0.5) if p.kind == "pedestrian" else (1.8, 0.6)
            bodies.append((p.id, p.x, p.y, math.radians(p.yaw), plen, pwid, None))
        # collisions (SAT rectangles)
        for i in range(len(bodies)):
            for j in range(i + 1, len(bodies)):
                a, b = bodies[i], bodies[j]
                key = tuple(sorted((a[0], b[0])))
                overlap = self._rects_overlap(a[1], a[2], a[3], a[4], a[5],
                                              b[1], b[2], b[3], b[4], b[5])
                if overlap and key not in self._collision_pairs:
                    self._collision_pairs.add(key)
                    self.collisions += 1
                    self._add_event("collision",
                                    f"Collision detected between {a[0]} and {b[0]}")
                elif not overlap and key in self._collision_pairs:
                    self._collision_pairs.discard(key)
        # near misses: same-lane bumper gap < 2.5 m (and not a collision)
        pairs = []
        for npc in self.npcs:
            for other in self.npcs:
                if other is npc or other.lane != npc.lane:
                    continue
                lane = LANES[npc.lane]
                along = (other.s - npc.s) * lane["dir"]
                if along <= 0:
                    continue
                bumper = along - (npc.length + other.length) / 2
                pairs.append((tuple(sorted((npc.id, other.id))), bumper))
        for npc in self.npcs:
            edx, edy = ego.dir_vec
            ndx, ndy = npc.dir_vec
            if abs(ndx * edx + ndy * edy) < 0.9:
                continue
            dx, dy = npc.x - ego.x, npc.y - ego.y
            along = dx * edx + dy * edy
            lateral = abs(dx * -edy + dy * edx)
            if along > 0 and lateral < 2.5:
                bumper = along - (EGO_LENGTH + npc.length) / 2
                pairs.append((tuple(sorted(("ego", npc.id))), bumper))
        for key, bumper in pairs:
            if 0.0 < bumper < 2.5 and key not in self._collision_pairs:
                if key not in self._near_miss_pairs:
                    self._near_miss_pairs.add(key)
                    self.near_misses += 1
                    self._add_event("near_miss",
                                    f"Near miss: gap {bumper:.1f} m between {key[0]} and {key[1]}")
            elif bumper >= 4.0 and key in self._near_miss_pairs:
                self._near_miss_pairs.discard(key)

    # -- snapshot --------------------------------------------------------------
    def snapshot(self) -> dict:
        phase, time_in_phase = self._light_state()
        ego = self.ego
        running = self.status == "running" and not self.emergency
        return {
            "runId": getattr(self, "run_id", None),
            "status": self.status,
            "frameId": self.frame_id,
            "simulationTime": round(self.sim_time, 3),
            "timeScale": self.time_scale,
            "ego": {
                "x": round(ego.x, 3), "y": round(ego.y, 3),
                "yaw": round(_deg(ego.yaw), 2), "speed": round(ego.speed, 3),
                "steer": round(ego.steer, 3), "throttle": round(ego.throttle, 3),
                "brake": round(ego.brake, 3), "gear": ego.gear,
                "accel": round(ego.accel, 3),
                # Phase 4 (additive): dynamics model + slip / lateral state.
                "dynamicsModel": self.dynamics_model,
                "slipAngleDeg": round(math.degrees(self.dynamics.s.slip_angle), 3)
                    if self.dynamics_model == "bicycle" else 0.0,
                "lateralAccel": round(self.dynamics.s.accel_lat, 3)
                    if self.dynamics_model == "bicycle" else 0.0,
                "yawRateDeg": round(math.degrees(self.dynamics.s.yaw_rate), 3)
                    if self.dynamics_model == "bicycle" else 0.0,
            },
            "npcs": [n.to_dict() for n in self.npcs],
            # P09: traffic participants (pedestrians / cyclists).
            "participants": [p.to_dict() for p in self.participants],
            "trafficLight": {"phase": phase, "timeInPhase": round(time_in_phase, 2)},
            "ttc": self.ttc,
            "nearestNpcDistance": self.nearest_npc_distance,
            "collisions": self.collisions,
            "nearMisses": self.near_misses,
            "events": self.events[-20:],
            "environment": dict(self.environment),
            "controlMode": self.control.get("mode") or "Autonomous",
            "velocityLimit": self.velocity_limit,
            "emergency": bool(self.control.get("emergency")),
            # Phase 4 (additive): BSM record count for this run.
            "bsmCount": len(self.bsm_records),
            "bsmVutCount": len(self.bsm_vut_ids),
            "algorithm": {"name": "DemoAlgorithm",
                          "status": "running" if running else "stopped"},
            "sensors": {"camera": "ok", "lidar": "ok", "radar": "ok"},
        }


# ---------------------------------------------------------------------------
# Adapters (spec section 9)
# ---------------------------------------------------------------------------

DEMO_CAPABILITIES = {
    "camera": True, "lidar": True, "radar": True, "sync": True,
    "step": True, "friction": True, "weather": True, "carla": False,
    "source": "demo",
}

CARLA_CAPABILITIES = {
    "camera": False, "lidar": False, "radar": False, "sync": False,
    "step": False, "friction": False, "weather": False, "carla": False,
    "available": False,
    "reason": "CARLA not connected",
}

CARLA_UNAVAILABLE = "CARLA server not configured / not connected — DemoAdapter in use"


class SimulatorAdapter(ABC):
    """Engine-adapter interface (spec section 9)."""

    @abstractmethod
    async def get_status(self): ...

    @abstractmethod
    async def connect(self, config): ...

    @abstractmethod
    async def disconnect(self): ...

    @abstractmethod
    async def get_capabilities(self): ...

    @abstractmethod
    async def load_map(self, map_id): ...

    @abstractmethod
    async def load_scenario(self, scenario): ...

    @abstractmethod
    async def spawn_actor(self, config): ...

    @abstractmethod
    async def destroy_actor(self, actor_id): ...

    @abstractmethod
    async def set_environment(self, config): ...

    @abstractmethod
    async def start_run(self, config): ...

    async def pause_run(self): ...

    @abstractmethod
    async def resume_run(self): ...

    @abstractmethod
    async def stop_run(self): ...

    @abstractmethod
    async def step(self): ...

    @abstractmethod
    async def apply_vehicle_control(self, control): ...

    @abstractmethod
    async def subscribe_state(self, callback): ...

    @abstractmethod
    async def subscribe_sensor(self, sensor_id, callback): ...


class DemoAdapter(SimulatorAdapter):
    """Deterministic in-process demo engine. All data is Demo data."""

    def __init__(self):
        self.connected = False
        self.map_id = "Town03"
        self.scenario = None
        self.sim = DemoSimulation()
        self.sim.run_id = None
        self.run_id: str | None = None
        self._state_callbacks: list = []

    async def get_status(self):
        return {"connected": self.connected, "adapter": "demo",
                "engine": "DemoAdapter", "status": self.sim.status,
                "capabilities": dict(DEMO_CAPABILITIES),
                "mapId": self.map_id}

    async def connect(self, config=None):
        self.connected = True
        return {"connected": True, "adapter": "demo", "engine": "DemoAdapter"}

    async def disconnect(self):
        await self.stop_run()
        self.connected = False
        return {"connected": False}

    async def get_capabilities(self):
        return dict(DEMO_CAPABILITIES)

    async def load_map(self, map_id):
        self.map_id = map_id
        return {"mapId": map_id}

    async def load_scenario(self, scenario):
        self.scenario = scenario
        return {"loaded": True, "scenarioId": (scenario or {}).get("id")}

    async def spawn_actor(self, config):
        return {"spawned": False,
                "reason": "DemoAdapter actor spawning is fixed at run start (npcCount)"}

    async def destroy_actor(self, actor_id):
        return {"destroyed": False,
                "reason": "DemoAdapter actors are fixed for the run"}

    async def set_environment(self, config):
        self.sim.environment.update({k: v for k, v in (config or {}).items()
                                     if v is not None})
        return dict(self.sim.environment)

    async def start_run(self, config=None):
        cfg = config or {}
        env = dict(self.sim.environment)
        mode = self.sim.control.get("mode") or "Autonomous"
        velocity_limit = self.sim.velocity_limit
        self.sim = DemoSimulation(
            seed=int(cfg.get("seed", 42)),
            npc_count=int(cfg.get("npcCount", 8)),
            scenario_id=cfg.get("scenarioId"),
            time_scale=float(cfg.get("timeScale", 1.0)),
            environment=env, control_mode=mode,
            velocity_limit=velocity_limit,
            dynamics_model=str(cfg.get("dynamicsModel", "kinematic")),
            # P13/A63: snapshot ego dynamics params (P08).
            dynamics_params=cfg.get("dynamicsParams"),
            # P09: traffic participants (pedestrians / cyclists).
            participants=cfg.get("participants"))
        self.run_id = str(uuid.uuid4())
        self.sim.run_id = self.run_id
        self.sim.status = "running"
        return {"runId": self.run_id, "status": "running"}

    async def trigger_participant(self, participant_id: str) -> dict:
        """P13: manually trigger a waiting 'manual' participant.

        Demo-only (participants do not exist on the CARLA adapter; the
        API layer rejects the call there before reaching this method).
        ValueError/KeyError from the sim are mapped by the caller.
        """
        return self.sim.trigger_participant(participant_id)

    async def pause_run(self):
        if self.sim.status == "running":
            self.sim.status = "paused"
        return {"runId": self.run_id, "status": self.sim.status}

    async def resume_run(self):
        if self.sim.status == "paused":
            self.sim.status = "running"
        return {"runId": self.run_id, "status": self.sim.status}

    async def stop_run(self):
        if self.sim.status in ("running", "paused"):
            self.sim.status = "stopped"
        return {"runId": self.run_id, "status": self.sim.status}

    async def step(self):
        """Advance exactly one fixed tick (dt=0.05 s)."""
        if self.sim.status in ("running", "paused"):
            snap = self.sim.step()
            for cb in list(self._state_callbacks):
                try:
                    cb(snap)
                except Exception:
                    pass
            return snap
        return self.sim.snapshot()

    async def apply_vehicle_control(self, control):
        if not control:
            return dict(self.sim.control)
        # Phase 4: record command-arrival time for latency stats.
        self.sim.note_control_received()
        for key in ("steer", "throttle", "brake", "targetSpeed", "mode", "emergency"):
            if key in control and control[key] is not None:
                self.sim.control[key] = control[key]
        if self.sim.control.get("targetSpeed") is not None:
            self.sim.velocity_limit = float(self.sim.control["targetSpeed"])
        if self.sim.control.get("emergency") is not None:
            self.sim.emergency = bool(self.sim.control["emergency"])
        return dict(self.sim.control)

    async def subscribe_state(self, callback):
        self._state_callbacks.append(callback)
        return {"subscribed": True}

    async def subscribe_sensor(self, sensor_id, callback):
        return {"subscribed": False,
                "reason": "DemoAdapter streams sensor state via the run WebSocket, "
                          "not per-sensor subscriptions"}

    def snapshot(self) -> dict:
        return self.sim.snapshot()

    def events_since(self, seq: int):
        return [e for e in self.sim.events if e["seq"] > seq]


# NOTE: the real CARLA adapter lives in app/carla_adapter.py
# (CARLAAdapter, Phase 5). It is imported by app/main.py; simulation.py
# keeps only the shared constants (CARLA_CAPABILITIES, CARLA_UNAVAILABLE)
# so the backend still starts when the `carla` package is absent.
