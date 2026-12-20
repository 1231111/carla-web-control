"""Read-only evidence for an explicitly owned manual driving session."""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
from threading import Event, Lock, Thread
from time import monotonic

from .manual_turn_policy import LaneKey, load_turn_policy


log = logging.getLogger(__name__)
MAX_UNMAPPED_DURATION_S = .25
MAX_UNMAPPED_DISTANCE_M = 2.


def lane_key(waypoint) -> LaneKey:
    return waypoint.road_id, waypoint.section_id, waypoint.lane_id


@dataclass(frozen=True)
class StopLine:
    lane: LaneKey
    x: float
    y: float
    z: float
    fwd_x: float
    fwd_y: float
    width: float
    actor: object

    def project(self, sample):
        dx, dy = sample.x - self.x, sample.y - self.y
        return dx * self.fwd_x + dy * self.fwd_y, -dx * self.fwd_y + dy * self.fwd_x


@dataclass(frozen=True)
class Sample:
    frame: int
    time: float
    x: float
    y: float
    z: float
    yaw: float
    lane: LaneKey | None
    junction: int | None
    red: frozenset[int]


def crossed_line(line, previous, current):
    if (previous.lane != line.lane or current.lane is None
            or abs(previous.z - line.z) > 2 or abs(current.z - line.z) > 2):
        return False
    p, lateral_p = line.project(previous)
    q, lateral_q = line.project(current)
    if not p < 0 <= q or q - p > 5:
        return False
    orientation = math.cos(math.radians(previous.yaw)) * line.fwd_x + math.sin(math.radians(previous.yaw)) * line.fwd_y
    lateral = lateral_p + (-p / (q - p)) * (lateral_q - lateral_p)
    return orientation >= .8 and abs(lateral) <= line.width / 2 - .1


class TrafficReview:
    def __init__(self, world_id, ego_id, session_id, policy):
        self.world_id, self.ego_id, self.session_id = str(world_id), ego_id, session_id
        self.policy = policy
        self.events = {}
        self.counts = {"confirmed": 0, "reviewRequired": 0}
        self.previous = self.entry = self._gap_origin = None
        self.covered = 0
        self.observing = False
        self.last_observed_at = 0.

    def break_observation(self):
        self.previous = self.entry = self._gap_origin = None
        self.observing = False

    def _record(self, kind, sample, status, **evidence):
        event_id = f"{self.session_id}/{sample.frame}/{kind}"
        event = {"id": event_id, "kind": kind, "status": status, "worldId": self.world_id,
                 "egoId": self.ego_id, "frame": sample.frame, "simulationTime": sample.time, **evidence}
        self.events[event_id] = event
        self.counts["confirmed" if status == "confirmed" else "reviewRequired"] += 1
        if len(self.events) > 128:
            self.events.pop(next(iter(self.events)))
        return event

    def update(self, sample, lines):
        previous = self.previous
        if previous and sample.frame <= previous.frame:
            return []
        self.previous = sample
        self.observing = sample.lane is not None
        self.last_observed_at = monotonic()
        if not previous or not 0 < sample.time - previous.time <= .3:
            self.entry = self._gap_origin = None
            return []
        changes = []
        if sample.frame == previous.frame + 1:
            crossed = [line for line in lines if crossed_line(line, previous, sample)]
            if len(crossed) == 1:
                line = crossed[0]
                light_id = line.actor.id
                red = None
                if light_id in previous.red and light_id in sample.red:
                    red = self._record("red-stop-line", sample, "review-required", signalId=light_id,
                                       incomingLane=list(line.lane), previousFrame=previous.frame)
                    changes.append(red)
                if self.policy and line.lane in self.policy.incoming_lanes:
                    self.entry = (line.lane, sample, previous.yaw, red, False)
                    self._gap_origin = None
        if self.entry is None:
            return changes
        lane, entry, yaw, red, entered = self.entry
        heading = math.radians(previous.yaw)
        dx, dy = sample.x - previous.x, sample.y - previous.y
        longitudinal = dx * math.cos(heading) + dy * math.sin(heading)
        if (sample.time - entry.time > 25 or longitudinal < -.1 or math.hypot(dx, dy) > 5
                or (sample.junction is not None and sample.junction != self.policy.junction_id)):
            self.entry = self._gap_origin = None
        elif sample.lane is None or self._gap_origin is not None:
            # Native lane lookup can briefly miss the space between two
            # connectors. Resume only on a mapped lane in the same junction.
            origin = self._gap_origin or previous
            distance = math.dist((origin.x, origin.y, origin.z), (sample.x, sample.y, sample.z))
            if (not entered or origin.junction != self.policy.junction_id
                    or sample.frame != previous.frame + 1
                    or sample.time - origin.time > MAX_UNMAPPED_DURATION_S
                    or distance > MAX_UNMAPPED_DISTANCE_M
                    or (sample.lane is not None and sample.junction != self.policy.junction_id)):
                self.entry = self._gap_origin = None
            else:
                self._gap_origin = origin if sample.lane is None else None
        elif sample.junction == self.policy.junction_id:
            self.entry = (lane, entry, yaw, red, True)
        elif entered:
            self.entry = None
            heading_delta = (sample.yaw - yaw + 180) % 360 - 180
            if sample.lane in self.policy.left_exits and -130 <= heading_delta <= -45:
                movement = "left"
            elif sample.lane in self.policy.right_exits and 45 <= heading_delta <= 130:
                movement = "right"
            else:
                return changes
            self.covered += 1
            allowed = self.policy.incoming_lanes[lane]
            if movement != allowed:
                changes.append(self._record("wrong-turn", sample, "confirmed", incomingLane=list(lane),
                               allowed=allowed, movement=movement, exitLane=list(sample.lane), entryFrame=entry.frame,
                               junctionId=self.policy.junction_id))
            if red and (lane, movement) in self.policy.red_light_movements and red["id"] in self.events:
                confirmed = {**red, "status": "confirmed", "exitFrame": sample.frame, "movement": movement,
                             "junctionId": self.policy.junction_id}
                self.events[red["id"]] = confirmed
                self.counts["reviewRequired"] -= 1
                self.counts["confirmed"] += 1
                changes.append(confirmed)
        return changes


def read_stop_lines(world):
    lines = []
    for actor in world.get_actors().filter("traffic.traffic_light*"):
        for waypoint in actor.get_stop_waypoints():
            pose = waypoint.transform
            location = pose.location
            heading = math.radians(pose.rotation.yaw)
            if not all(math.isfinite(v) for v in (location.x, location.y, location.z, heading, waypoint.lane_width)):
                continue
            row = StopLine(lane_key(waypoint), location.x, location.y, location.z, math.cos(heading),
                           math.sin(heading), waypoint.lane_width, actor)
            if .5 < row.width <= 12 and row not in lines:
                lines.append(row)
    return tuple(lines)


def read_sample(world, native_map, ego, carla, lines, snapshot=None):
    snapshot = world.get_snapshot() if snapshot is None else snapshot
    vehicle = snapshot.find(ego.id)
    if vehicle is None:
        return None
    transform = vehicle.get_transform()
    box = ego.bounding_box
    front = transform.transform(carla.Location(x=box.location.x + box.extent.x,
                                                y=box.location.y, z=box.location.z))
    if not all(math.isfinite(v) for v in (front.x, front.y, front.z, transform.rotation.yaw, snapshot.timestamp.elapsed_seconds)):
        return None
    lane = native_map.get_waypoint(front, project_to_road=False, lane_type=carla.LaneType.Driving)
    nearby = {line.actor.id: line.actor for line in lines if math.hypot(front.x - line.x, front.y - line.y) < 15}
    red = frozenset(actor_id for actor_id, actor in nearby.items() if actor.get_state() == carla.TrafficLightState.Red)
    if world.get_snapshot().frame != snapshot.frame:
        return None
    return Sample(snapshot.frame, snapshot.timestamp.elapsed_seconds, front.x, front.y, front.z,
                  transform.rotation.yaw, lane_key(lane) if lane is not None else None,
                  lane.junction_id if lane is not None and lane.is_junction else None, red)


class ManualTrafficMonitor:
    """Collect outside the sensor and command workers. Never writes into CARLA."""
    def __init__(self, runtime, session, publish):
        self.runtime, self.session, self.publish = runtime, session, publish
        self._stop = Event()
        self._lock = Lock()
        self._thread = None
        self._review = self._key = self._map = self._policy = None
        self._lines = ()

    def start(self):
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = Thread(target=self._watch, name="carla-manual-traffic-review", daemon=True)
            self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=.2)

    def _watch(self):
        while not self._stop.is_set():
            if not self.session() and self._stop.wait(.1):
                break
            try:
                self._poll()
            except Exception as exc:
                with self._lock:
                    if self._review and self._review.observing:
                        log.warning("Manual traffic observation interrupted: %s", type(exc).__name__)
                        self._review.break_observation()
                if self._stop.wait(.2):
                    break

    def _poll(self):
        world, ego, carla = self.runtime()
        session_id = self.session()
        if not session_id or world is None or ego is None or carla is None:
            with self._lock:
                if self._review:
                    self._review.break_observation()
            return
        key = (id(world), str(world.id))
        with self._lock:
            review = self._review
            if review is None or self._key != key or review.ego_id != ego.id or review.session_id != session_id:
                self._review = TrafficReview(world.id, ego.id, session_id, None)
            review = self._review
        if self._key != key:
            native_map = world.get_map()
            lines, policy = read_stop_lines(world), load_turn_policy(native_map)
            self._map, self._lines, self._key, self._policy = native_map, lines, key, policy
        with self._lock:
            review.policy = self._policy
        if not self._lines:
            self._stop.wait(.1)
            return
        frame = world.wait_for_tick(.15)
        sample = read_sample(world, self._map, ego, carla, self._lines, frame)
        current_world, current_ego, _ = self.runtime()
        if self._stop.is_set() or self.session() != session_id or current_world is not world or current_ego is not ego:
            return
        with self._lock:
            if sample is None:
                review.break_observation()
                return
            events = review.update(sample, self._lines)
        for event in events:
            self.publish(event)

    def snapshot(self):
        world, ego, _ = self.runtime()
        world_id, ego_id = (str(world.id) if world is not None else None), getattr(ego, "id", None)
        session_id = self.session()
        with self._lock:
            review = self._review
            match = review and (world_id, ego_id) == (review.world_id, review.ego_id)
            match = match and (session_id is None or session_id == review.session_id)
            events = list(review.events.values()) if match else []
            return {"worldId": world_id, "egoId": ego_id, "active": session_id is not None,
                    "sessionId": review.session_id if match else session_id, "scope": "manual-driving",
                    "turnRuleJunctionId": review.policy.junction_id if match and review.policy else None,
                    "coverage": ("observing" if match and review.observing and monotonic() - review.last_observed_at <= .5
                                 else "unavailable") if session_id else "inactive",
                    "coveredTransitions": review.covered if match else 0, "events": events,
                    "counts": dict(review.counts) if match else {"confirmed": 0, "reviewRequired": 0}}
