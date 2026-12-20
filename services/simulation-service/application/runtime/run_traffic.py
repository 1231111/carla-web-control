"""Owned, step-driven CARLA participants for a shared single-ego or four-VUT Run.

The provider owns the clock and the world lease. Preparation and cleanup ticks
are supplied by the provider; business ticks happen between before_step and
observe. No native actor is teleported or handed to an autonomous controller.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import math

from .actor_scheduler import ActorScheduler


BLUEPRINTS = {
    "sedan": "vehicle.tesla.model3", "suv": "vehicle.nissan.patrol",
    "truck": "vehicle.carlacola.actors", "bus": "vehicle.fuso.mitsubishi",
    "bicycle": "vehicle.bh.crossbike", "pedestrian": "walker.pedestrian.0015",
}
_FIELDS = {"id", "category", "blueprint", "behavior", "distanceM", "speedMps",
           "triggerStep", "durationSteps", "probabilityPct"}
_BRAKE = {"throttle": 0., "steer": 0., "brake": 1.}


def _integer(value, low=0, high=2**53 - 1):
    return type(value) is int and low <= value <= high


def _finite(value, low=-(2**53), high=2**53):
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def validate_plan(plan):
    if (type(plan) is not dict or set(plan) != {"schemaVersion", "seed", "actors"}
            or plan["schemaVersion"] != "aw-hil.run-traffic/1" or not _integer(plan["seed"], 0, 2**32 - 1)
            or type(plan["actors"]) is not list or not 1 <= len(plan["actors"]) <= 4):
        raise ValueError("Invalid traffic plan version, seed or actor count")
    prior = None
    for i, spec in enumerate(plan["actors"], 1):
        if (type(spec) is not dict or set(spec) != _FIELDS or spec["id"] != f"npc-{i}"
                or type(spec["category"]) is not str or spec["category"] not in BLUEPRINTS
                or spec["blueprint"] != BLUEPRINTS[spec["category"]]):
            raise ValueError("Participant identity or native blueprint is not supported")
        speed_cap = {"pedestrian": 2.5, "bicycle": 5}.get(spec["category"], 8)
        allowed = ("cross",) if spec["category"] == "pedestrian" else ("cruise", "lead-brake", "wrong-way")
        if (spec["behavior"] not in allowed or not _finite(spec["distanceM"], 8, 100)
                or prior is not None and spec["distanceM"] - prior < 12
                or not _finite(spec["speedMps"], .5, speed_cap)
                or not _integer(spec["triggerStep"], 1, 1200) or not _integer(spec["durationSteps"], 1, 1200)
                or not _integer(spec["probabilityPct"], 0, 100)
                or spec["behavior"] == "cruise" and (spec["triggerStep"] != 1 or spec["probabilityPct"] != 100)):
            raise ValueError("Invalid participant motion, spacing, probability or trigger")
        prior = spec["distanceM"]
    return deepcopy(plan)


def _state(snapshot, actor_id):
    actor = snapshot.find(actor_id)
    if actor is None or actor.id != actor_id:
        raise RuntimeError("Missing participant in the confirmed CARLA frame")
    pose, velocity = actor.get_transform(), actor.get_velocity()
    location = pose.location
    if not all(_finite(value) for value in (location.x, location.y, location.z, pose.rotation.yaw,
                                             velocity.x, velocity.y, velocity.z)):
        raise RuntimeError("Non-finite native participant state")
    return {"x": location.x, "y": location.y, "z": location.z, "yawDeg": pose.rotation.yaw,
            "speedMps": math.hypot(velocity.x, velocity.y)}, abs(velocity.z)


def _distance(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def _ahead(origin, distance, backwards=False):
    options = origin.previous(distance) if backwards else origin.next(distance)
    if len(options) != 1 or options[0].is_junction:
        raise ValueError("Participant route requires one unambiguous driving lane")
    return options[0]


class RunTraffic:
    def __init__(self, plan, world, ego, carla, run_id, *, guard, apply_batch=None, owned_vuts=(), scheduler=None):
        self.plan = validate_plan(plan)
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("Run identity is required")
        self.world, self.ego, self.carla = world, ego, carla
        vehicles = (ego, *tuple(owned_vuts))
        self._protected = {vehicle.id: vehicle.type_id for vehicle in vehicles}
        if (len(vehicles) not in (1, 4) or len(self._protected) != len(vehicles)
                or not all(_integer(key, 1) and name.startswith("vehicle.") for key, name in self._protected.items())):
            raise ValueError("Expected one ego or four distinct native VUTs")
        self.guard = guard
        self.scheduler = scheduler or ActorScheduler(guard, carla, apply_batch)
        self._role = "aw-hil-" + hashlib.sha256(run_id.encode()).hexdigest()[:20]
        self._items = []
        self._frame, self._step = None, 0
        self._ready = self._attempted = self._failed = False
        self._unknown_tick = self._unknown_spawn = False
        self._pending = self._close = self._stops = self._emergency = None

    def _lane(self, location):
        lane = self._road.get_waypoint(location, project_to_road=False)
        if lane is None or lane.is_junction or not _finite(lane.lane_width, 1.5, 12):
            raise ValueError("A supported unambiguous driving lane is required")
        return lane

    def _targets(self, snapshot):
        self._road = self.world.get_map()
        ego = snapshot.find(self.ego.id)
        if ego is None or ego.id != self.ego.id:
            raise RuntimeError("Ego missing from the preparation frame")
        origin = self._lane(ego.get_transform().location)
        existing = []
        self._reserved = set(self._protected)
        present = set()
        for actor in self.world.get_actors():
            self._reserved.add(actor.id)
            if actor.type_id.startswith(("vehicle.", "walker.")):
                if actor.type_id != self._protected.get(actor.id) or actor.id in present:
                    raise ValueError("Unbound traffic is already present in this world")
                present.add(actor.id)
                observed = snapshot.find(actor.id)
                if observed is None:
                    raise RuntimeError("Cannot confirm existing traffic occupancy")
                existing.append((observed.get_transform().location, actor.bounding_box.extent.x))
        if present != self._protected.keys():
            raise RuntimeError("Cannot confirm every protected VUT in the world")
        library, targets = self.world.get_blueprint_library(), []
        for spec in self.plan["actors"]:
            bp = library.find(spec["blueprint"])
            if bp is None or bp.id != spec["blueprint"] or not bp.has_attribute("role_name"):
                raise ValueError("Exact role-bound traffic blueprint is unavailable")
            lane = _ahead(origin, spec["distanceM"])
            road = lane.transform
            walk, reverse = spec["behavior"] == "cross", spec["behavior"] == "wrong-way"
            angle = math.radians(road.rotation.yaw)
            right = {"x": -math.sin(angle), "y": math.cos(angle), "z": 0.}
            lateral = -lane.lane_width / 2 + .4 if walk else 0.
            p = road.location
            pos = self.carla.Location(x=p.x + right["x"] * lateral, y=p.y + right["y"] * lateral,
                                      z=p.z + (1. if walk else .5))
            heading = road.rotation.yaw + (90 if walk else 180 if reverse else 0)
            rot = self.carla.Rotation(pitch=0. if walk else road.rotation.pitch * (-1 if reverse else 1),
                                      yaw=math.remainder(heading, 360.),
                                      roll=0. if walk else road.rotation.roll * (-1 if reverse else 1))
            projected = self._lane(pos)
            if (lane.road_id, lane.lane_id) != (projected.road_id, projected.lane_id):
                raise ValueError("Participant target projects onto a different lane")
            if (any(abs(pos.z - point.z) < 4 and _distance(pos, point) < max(6., half_length + 5.)
                    for point, half_length in existing)
                    or any(_distance(pos, old["pose"].location) < 10. for old in targets)):
                raise ValueError("Occupied or overlapping participant spawn corridor")
            draw = int(hashlib.sha256(f"{self.plan['seed']}:{spec['id']}".encode()).hexdigest()[:8], 16) % 100
            targets.append({"spec": spec, "bp": bp, "role": self._role + "-" + spec["id"],
                            "pose": self.carla.Transform(pos, rot), "lane": lane, "right": right,
                            "draw": draw, "selected": draw < spec["probabilityPct"]})
        return targets

    def _actor(self, item):
        actor = item["actor"]
        native = self.world.get_actor(actor.id)
        if (actor.id in self._reserved or native is None or native.id != actor.id or not native.is_alive
                or native.type_id != item["spec"]["blueprint"] or native.attributes.get("role_name") != item["role"]):
            raise RuntimeError("Traffic actor identity changed")
        return actor

    def _request(self, item, active, snapshot, stop=False):
        spec = item["spec"]
        if spec["behavior"] == "cross":
            return {"speed": float(spec["speedMps"]) if active and not stop else 0.,
                    "direction": item["right"], "jump": False}
        if stop or (active if spec["behavior"] == "lead-brake" else not active):
            return dict(_BRAKE)
        state, _ = _state(snapshot, item["actor"].id)
        location = self.carla.Location(x=state["x"], y=state["y"], z=state["z"])
        lane = self._lane(location)
        aim = _ahead(lane, max(4., state["speedMps"] * 1.25),
                     backwards=spec["behavior"] == "wrong-way").transform.location
        desired = math.atan2(aim.y - location.y, aim.x - location.x)
        heading = math.remainder(desired - math.radians(state["yawDeg"]), 2 * math.pi)
        error = spec["speedMps"] - state["speedMps"]
        return {"throttle": min(.55, max(0., .25 * error)), "steer": max(-.55, min(.55, heading * 1.25)),
                "brake": min(1., max(0., -.35 * error))}

    def _send(self, rows, *, just_spawned=False, defer=False):
        controls = []
        for item, values in rows:
            actor = item["actor"] if just_spawned else self._actor(item)
            walker = item["spec"]["behavior"] == "cross"
            if walker:
                control = self.carla.WalkerControl(speed=values["speed"], jump=False,
                                                   direction=self.carla.Vector3D(**values["direction"]))
            else:
                control = self.carla.VehicleControl(**values)
            controls.append((actor, control, walker))
        if defer:
            return controls
        self.scheduler.dispatch((), controls)

    def _control(self, item, expected):
        native = self._actor(item).get_control()
        if item["spec"]["behavior"] == "cross":
            direction = {k: getattr(native.direction, k) for k in ("x", "y", "z")}
            if (native.jump or not _finite(native.speed, 0, 2.5001) or abs(native.speed - expected["speed"]) > 1e-4
                    or any(not _finite(v) or native.speed > 0 and abs(expected["direction"][k] - v) > 1e-4
                           for k, v in direction.items())):
                raise RuntimeError("Native walking control was not confirmed")
            return {"speed": native.speed, "direction": direction, "jump": False}
        control = {k: getattr(native, k) for k in _BRAKE}
        if (native.hand_brake or native.reverse or any(not _finite(v) or abs(v - expected[k]) > 1e-4
                                                       for k, v in control.items())):
            raise RuntimeError("Native traffic control was not confirmed")
        return control

    def _advance(self, tick):
        if self._unknown_tick:
            raise RuntimeError("Previous traffic clock result is unknown")
        if self.world.get_snapshot().frame != self._frame:
            raise RuntimeError("Traffic clock changed before an owned tick")
        self.guard()
        self._unknown_tick = True
        snapshot = tick()
        if not _integer(snapshot.frame) or snapshot.frame != self._frame + 1:
            raise RuntimeError("Traffic preparation or cleanup tick not confirmed")
        self._unknown_tick = False
        self._frame = snapshot.frame
        return snapshot

    def _row(self, item, snap, expected):
        state, vertical = _state(snap, item["actor"].id)
        identity = {k: item["spec"][k] for k in ("id", "blueprint", "category", "behavior")}
        return {**identity, "actorId": item["actor"].id, **state,
                "control": self._control(item, expected)}, vertical

    def prepare(self, tick):
        if self._attempted or self._close is not None:
            raise RuntimeError("Participant preparation cannot be repeated")
        self._attempted = True
        try:
            self.guard()
            snapshot = self.world.get_snapshot()
            if not _integer(snapshot.frame):
                raise RuntimeError("Missing native frame")
            self._frame = first = snapshot.frame
            targets = self._targets(snapshot)
            for item in targets:
                item["bp"].set_attribute("role_name", item["role"])
                self.guard()
                self._unknown_spawn = True
                actor = self.world.try_spawn_actor(item["bp"], item["pose"])
                if actor is None:
                    self._unknown_spawn = False
                    raise RuntimeError("Participant spawn rejected")
                if (not _integer(actor.id, 1) or actor.id in self._reserved
                        or any(actor.id == old["actor"].id for old in self._items)):
                    raise RuntimeError("Unconfirmed native traffic actor ID")
                item.update(actor=actor)
                self._items.append(item)
                self._unknown_spawn = False
                item["brake"] = self._request(item, False, snapshot, True)
                self._send([(item, item["brake"])], just_spawned=True)
            stable = 0
            for _ in range(30):
                snapshot = self._advance(tick)
                states = [_state(snapshot, item["actor"].id) for item in self._items]
                stable = stable + 1 if all(s["speedMps"] < .15 and vz < .15 for s, vz in states) else 0
                if snapshot.frame - first >= 5 and stable >= 3:
                    break
            else:
                raise RuntimeError("Participants did not settle at their spawn positions")
            result = []
            for item in self._items:
                row, _ = self._row(item, snapshot, item["brake"])
                p = self.carla.Location(x=row["x"], y=row["y"], z=row["z"])
                actual, expected = self._lane(p), item["lane"]
                if ((actual.road_id, actual.lane_id) != (expected.road_id, expected.lane_id)
                        or _distance(p, item["pose"].location) > 1.
                        or item["actor"].bounding_box.extent.y * 2 > actual.lane_width):
                    raise RuntimeError("Native placement differs from the planned lane")
                result.append({**row, "draw": item["draw"], "selected": item["selected"]})
            self._ready = True
            return {"frame": self._frame, "preparationTicks": self._frame - first, "actors": result}
        except Exception:
            self._failed = True
            self._brake()
            raise

    def before_step(self, step, *, defer=False):
        if not self._ready or self._failed or self._pending is not None or self._close is not None:
            raise RuntimeError("Participant control not available")
        try:
            snapshot = self.world.get_snapshot()
            if not _integer(step, 1) or step != self._step + 1 or snapshot.frame != self._frame:
                raise RuntimeError("Participant step or native frame changed")
            rows = []
            for item in self._items:
                spec = item["spec"]
                active = item["selected"] and spec["triggerStep"] <= step < spec["triggerStep"] + spec["durationSteps"]
                rows.append((item, self._request(item, active, snapshot), active))
            self._pending = rows
            return self._send([(item, request) for item, request, _ in rows], defer=defer)
        except Exception:
            self._failed = True
            self._brake()
            raise

    def observe(self, snapshot, step):
        if self._pending is None or self._failed or self._close is not None:
            raise RuntimeError("No pending participant step")
        try:
            if (not _integer(step, 1) or step != self._step + 1 or not _integer(snapshot.frame)
                    or snapshot.frame != self._frame + 1 or self.world.get_snapshot().frame != snapshot.frame):
                raise RuntimeError("Participant frame did not match the confirmed step")
            self._frame = snapshot.frame
            actors = [{**self._row(item, snapshot, request)[0], "active": active}
                      for item, request, active in self._pending]
            self._step, self._pending = step, None
            return {"step": step, "frame": self._frame, "actors": actors}
        except Exception:
            self._failed = True
            self._brake()
            raise

    def _brake(self):
        if self._stops is not None:
            return
        self._stops = []
        for item in self._items:
            try:
                # Only the initial brake may use a just-created handle. Even
                # emergency writes must recheck current role and ownership.
                self._send([(item, item["brake"])])
                self._stops.append(item)
            except Exception:
                continue

    def emergency_brake(self):
        """Terminal, best-effort safety commands only. Never tick or retry.

        A returned batch receipt is not proof the actor stopped. A later close
        cannot promote this emergency to a confirmed normal shutdown.
        """
        if self._emergency is None:
            self._failed = True
            self._brake()
            sent = [item["actor"].id for item in self._stops]
            self._emergency = {
                "brakeConfirmed": False, "submittedActorIds": sent,
                "unconfirmedActorIds": [item["actor"].id for item in self._items
                                        if item["actor"].id not in sent],
            }
        return deepcopy(self._emergency)

    def _remaining(self, snap, ids):
        remaining = []
        for actor_id in ids:
            proxy = self.world.get_actor(actor_id)
            if snap.find(actor_id) is not None or (proxy is not None and proxy.is_alive is not False):
                remaining.append(actor_id)
        return {"frame": snap.frame, "remaining": remaining}

    def close(self, tick):
        """No clock callback means an emergency close with no advancement."""
        if self._close is not None:
            return deepcopy(self._close)
        if tick is None:
            self.emergency_brake()
        else:
            self._brake()
        result = self._close = {"restored": False, "destroyedActorIds": [], "brakeConfirmed": not self._items,
                                "brakeTicks": 0, "cleanupChecks": [], "errors": [], "frame": self._frame}
        errors = result["errors"]
        if self._unknown_spawn or self._unknown_tick:
            errors.append("unknown-native-write")
        if self._emergency is not None or len(self._stops) != len(self._items):
            errors.append("brake-unconfirmed")
        if self._stops and not errors:
            try:
                for _ in range(32):
                    snap = self._advance(tick)
                    result["brakeTicks"] += 1
                    speeds = [self._row(item, snap, item["brake"])[0]["speedMps"] for item in self._stops]
                    if max(speeds) < .15:
                        result["brakeConfirmed"] = len(self._items) == len(self._stops)
                        break
                else:
                    errors.append("brake-not-settled")
            except Exception:
                errors.append("brake-readback")
        for item in reversed(self._items):
            try:
                actor = self._actor(item)
                actor_id = actor.id
                self.guard()
                if actor.destroy() is not True:
                    errors.append("destroy-unconfirmed")
                else:
                    result["destroyedActorIds"].append(actor_id)
            except Exception:
                errors.append("destroy-failed")
        if self._items and not errors:
            try:
                consecutive = 0
                for _ in range(8):
                    snap = self._advance(tick)
                    check = self._remaining(snap, result["destroyedActorIds"])
                    result["cleanupChecks"].append(check)
                    consecutive = 0 if check["remaining"] else consecutive + 1
                    if consecutive == 2:
                        break
                else:
                    errors.append("removal-unconfirmed")
            except Exception:
                errors.append("cleanup-readback")
        if errors:
            # No additional tick. This view is diagnostic only and cannot
            # replace the two consecutive clean frames required for release.
            result["emergencyBrake"] = self.emergency_brake()
            try:
                self.guard()
                result["passiveObservation"] = self._remaining(
                    self.world.get_snapshot(), [item["actor"].id for item in self._items])
            except Exception:
                errors.append("passive-observation-unavailable")
        result.update(frame=self._frame, restored=not errors and result["brakeConfirmed"])
        return deepcopy(result)
