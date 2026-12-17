"""Four native CARLA VUTs. The caller owns the gate, fixed-step clock and archive.

No map/settings writes. A failed operation is terminal. close() is idempotent;
unknown native writes are reported and must keep the external lease blocked.
"""
from __future__ import annotations

from copy import deepcopy
import math

from .native_dynamics import prepare_fleet_dynamics
from .simulation_runtime import SimulationRuntime, compile_scene
from .cloud_fleet_client import CloudClient, CLOUD, IDS, POLICY


_TYPES = ("vehicle.tesla.model3", "vehicle.nissan.patrol")
_SAFE = 2**53 - 1
_STOP = {"throttle": 0., "brake": 1., "steer": 0.}


def _number(value, low=-_SAFE, high=_SAFE):
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def _integer(value, low=0, high=_SAFE):
    return type(value) is int and low <= value <= high


def validate_config(config):
    keys = {"cloudVersion", "policyVersion", "steps", "blueprints", "injection"}
    if (not isinstance(config, dict) or set(config) != keys or config["cloudVersion"] != CLOUD
            or config["policyVersion"] != POLICY or not _integer(config["steps"], 12, 240)
            or not isinstance(config["blueprints"], list) or len(config["blueprints"]) != len(IDS)
            or any(item not in _TYPES for item in config["blueprints"])):
        raise ValueError("Four exact VUT blueprints, bounded steps and supported cloud versions are required")
    plan = config["injection"]
    if plan is not None:
        if (not isinstance(plan, dict) or set(plan) != {"kind", "step", "vutId", "value"}
                or plan["vutId"] not in IDS or not _integer(plan["step"], 3, config["steps"] - 3)):
            raise ValueError("Invalid isolated injection channel or step")
        kind, value = plan["kind"], plan["value"]
        if not (kind in ("position", "positionY") and _number(value, -1e6, 1e6)
                or kind == "speed" and _number(value, -1000, 1000)
                or kind == "timestamp" and _integer(value)
                or kind == "delay" and _integer(value, 1, 60000)
                or kind in ("duplicate", "drop", "reorder", "disconnect", "conflict") and _number(value, 0, 0)):
            raise ValueError("Unsupported isolated injection or out-of-range value")
    return deepcopy(config)


def _clock(snapshot):
    frame, seconds = snapshot.frame, snapshot.timestamp.elapsed_seconds
    if not _integer(frame) or not _number(seconds, 0, _SAFE / 1000):
        raise RuntimeError("Invalid native CARLA clock")
    return frame, seconds


def _observe(snapshot, actor_id):
    row = snapshot.find(actor_id)
    if row is None or row.id != actor_id:
        raise RuntimeError("VUT is missing from the native CARLA frame")
    pose, velocity = row.get_transform(), row.get_velocity()
    p = pose.location
    values = {"x": p.x, "y": p.y, "z": p.z, "yawDeg": pose.rotation.yaw,
              "vx": velocity.x, "vy": velocity.y, "vz": velocity.z}
    if not all(_number(value) for value in values.values()):
        raise RuntimeError("Non-finite native vehicle observation")
    return {**values, "speedMps": math.hypot(velocity.x, velocity.y)}


def _distance(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def _placements(road, carla):
    """Prefer four same-lane points, nose first. Never teleport after spawning."""
    points = road.get_spawn_points()
    fallback = []
    for point in points[:128]:
        origin = road.get_waypoint(point.location)
        if origin is None or origin.is_junction:
            continue
        if all(_distance(point.location, old.location) >= 20 for old in fallback) and len(fallback) < 4:
            fallback.append(point)
        poses = [point]
        previous = origin
        for _ in range(3):
            options = [item for item in previous.next(20.) if not item.is_junction]
            if not options:
                break
            previous = min(options, key=lambda item: abs(math.remainder(
                item.transform.rotation.yaw - previous.transform.rotation.yaw, 360)))
            target = previous.transform
            if any(_distance(target.location, old.location) < 16 for old in poses):
                break
            p = target.location
            poses.append(carla.Transform(carla.Location(x=p.x, y=p.y, z=p.z + .5), target.rotation))
        if len(poses) == 4:
            return list(reversed(poses)), "same-lane"
    if len(fallback) == 4:
        return fallback, "separated-map-spawn-points"
    raise RuntimeError("No four separated drivable VUT spawn points were available")


def _schedule(reply, frame, timestamp, messages, plan):
    rows = reply.get("commands")
    alerts = reply.get("alerts")
    if (reply.get("frame") != frame or type(reply.get("timestampMs")) is not int or reply["timestampMs"] != timestamp
            or reply.get("status") not in ("normal", "degraded") or not isinstance(rows, list) or len(rows) != len(IDS)
            or not isinstance(alerts, list) or len(alerts) > 128
            or any(not isinstance(a, str) or not 0 < len(a) <= 512 for a in alerts)
            or (reply["status"] == "degraded") != bool(alerts)
            or (plan is not None and not alerts) or "injection" not in reply):
        raise RuntimeError("Malformed cloud scheduling receipt")
    event = reply["injection"]
    markers = [a for a in alerts if ".isolated_" in a]
    if markers != ([f"{plan['vutId']}.isolated_{plan['kind']}"] if plan else []):
        raise RuntimeError("Unconfirmed or unplanned isolated cloud alert")
    if plan is None:
        if event is not None:
            raise RuntimeError("Unexpected injection outside the bound plan")
    elif (not isinstance(event, dict) or set(event) != set(plan) | {"before", "after"}
          or any(event[key] != value for key, value in plan.items())
          or event["before"] != messages[IDS.index(plan["vutId"])]
          or (event["after"] is not None and not isinstance(event["after"], dict))):
        raise RuntimeError("Cloud service did not confirm the requested isolated injection")
    commands = {}
    ids = set()
    fields = {"commandId", "vutId", "frame", "priority", "action", "targetSpeedMps", "followingDistanceM",
              "routeOffsetM", "reason"}
    for row in rows:
        if (not isinstance(row, dict) or set(row) != fields or row.get("vutId") not in IDS or row["vutId"] in commands
                or not isinstance(row.get("commandId"), str) or not 0 < len(row["commandId"]) <= 128
                or row["commandId"] != f"{reply['runId']}.{frame}.{row['vutId']}"
                or row["commandId"] in ids or not _integer(row.get("frame"), frame, frame)
                or row.get("action") not in ("proceed", "follow", "stop", "yield")
                or not _integer(row.get("priority"), 1, 4) or not _number(row.get("targetSpeedMps"), 0, 6)
                or not _number(row.get("followingDistanceM"), 6, 30) or not _number(row.get("routeOffsetM"), -.5, .5)
                or not isinstance(row.get("reason"), str) or not 0 < len(row["reason"]) <= 512
                or reply["status"] == "degraded" and row["action"] != "stop"
                or row["action"] == "stop" and (row["targetSpeedMps"] != 0 or row["routeOffsetM"] != 0)):
            raise RuntimeError("Unsafe or ambiguous per-VUT command")
        ids.add(row["commandId"])
        commands[row["vutId"]] = {**row, "id": row["commandId"]}
    return commands


def _control(road, carla, actor, state, command, others):
    """Lane-relative waypoint steering plus bounded longitudinal tracking."""
    target = command["targetSpeedMps"]
    if target <= 0:
        return dict(_STOP), 0.
    point = carla.Location(x=state["x"], y=state["y"], z=state["z"])
    origin = road.get_waypoint(point, project_to_road=False)
    if origin is None:
        raise RuntimeError("VUT left its drivable lane")
    lookahead = max(5., state["speedMps"] * 1.5)
    options = origin.next(lookahead)
    if not options:
        raise RuntimeError("No drivable VUT waypoint ahead")
    waypoint = min(options, key=lambda item: abs(math.remainder(item.transform.rotation.yaw - state["yawDeg"], 360)))
    aim = waypoint.transform
    limit = max(0., min(waypoint.lane_width, origin.lane_width) / 2 - actor.bounding_box.extent.y - .15)
    offset = max(-limit, min(limit, command["routeOffsetM"]))
    angle = math.radians(aim.rotation.yaw)
    dx, dy = aim.location.x - math.sin(angle) * offset - point.x, aim.location.y + math.cos(angle) * offset - point.y
    yaw = math.radians(state["yawDeg"])
    steer = max(-.55, min(.55, math.remainder(math.atan2(dy, dx) - yaw, 2 * math.pi) * 1.25))
    # The cloud may be exercising a false BSM. Physical separation always uses the native frame.
    for other in others:
        if other is state:
            continue
        x, y = other["x"] - point.x, other["y"] - point.y
        forward = x * math.cos(yaw) + y * math.sin(yaw)
        if 0 < forward < command["followingDistanceM"] and abs(y * math.cos(yaw) - x * math.sin(yaw)) < 2.6:
            return dict(_STOP), 0.
    error = target - state["speedMps"]
    return {"throttle": min(.45, max(0., .17 * error)), "steer": steer,
            "brake": min(1., max(0., -.3 * error))}, offset


class CloudFleet:
    def __init__(self, world, carla, config, run_id, *, check_owner, client=None, apply_batch=None,
                 simulation=None, dynamics_resources=None, server_version=None):
        # Per-vehicle frozen dynamics profiles (V1-V4). Formal fleet Runs
        # always carry them; None only for legacy unit fixtures.
        if dynamics_resources is not None and (
                [row.get("vehicleKey") for row in dynamics_resources] != list(IDS)):
            raise ValueError("四车动力学档案必须按 V1-V4 逐车绑定")
        self._dynamics_resources = deepcopy(dynamics_resources)
        self._server_version = server_version
        self._dynamics = {}          # vut -> NativeDynamics transaction
        self._dynamics_applied = []  # initialize receipts with vehicleKey
        self._dynamics_restored = []
        self.world, self.carla, self.config = world, carla, validate_config(config)
        self._batch = apply_batch
        self._simulation = simulation or SimulationRuntime(compile_scene("multi-vut", run_id, None), world,
                                                          check_owner, carla=carla, apply_batch=apply_batch)
        self.run_id, self._guard = run_id, check_owner
        self._cloud = CloudClient(run_id) if client is None else client
        self._actors, self._roles, self._previous = {}, {}, {}
        self._prepared = self._attempted = self._failed = False
        self._unknown_spawn = self._unknown_tick = False
        self._cleanup = self._last_clock = self._stopped = None
        self._pending = None
        self._step = 0

    def _snapshot(self):
        snap = self.world.get_snapshot()
        clock = _clock(snap)
        if self._last_clock is not None and self._last_clock != clock:
            raise RuntimeError("A foreign client advanced the isolated VUT world")
        self._last_clock = clock
        return snap

    def _tick(self):
        if self._unknown_tick:
            raise RuntimeError("Previous native tick outcome is unknown")
        before, elapsed = _clock(self._snapshot())
        self._guard()
        self._unknown_tick = True
        snapshot = self._simulation.clock.advance(before, elapsed)
        advanced = snapshot.frame
        frame, seconds = _clock(snapshot)
        if advanced != frame or frame != before + 1 or abs(seconds - elapsed - .05) > 1e-6:
            raise RuntimeError("CARLA did not confirm one fixed 50 ms step")
        self._unknown_tick = False
        self._last_clock = frame, seconds
        return snapshot

    def _alive(self, vut):
        actor = self._actors[vut]
        native = self.world.get_actor(actor.id)
        if (native is None or native.id != actor.id or not native.is_alive
                or native.type_id != self.config["blueprints"][IDS.index(vut)]
                or native.attributes.get("role_name") != self._roles[vut]):
            raise RuntimeError("Native VUT identity changed")
        return actor

    def _apply(self, actor, request):
        control = self.carla.VehicleControl(**request)
        self._simulation.scheduler.dispatch([(actor, control)])

    def _read_control(self, vut, expected):
        actual = self._alive(vut).get_control()
        values = {k: getattr(actual, k) for k in _STOP}
        if (actual.reverse or actual.hand_brake or any(not _number(v) or abs(v - expected[k]) > 1e-4
                                                       for k, v in values.items())):
            raise RuntimeError(f"Native VUT control readback did not match the command: {vut} {expected} -> {values}")
        return values

    def _dynamics_advance(self):
        for actor in self._actors.values():
            self._apply(actor, _STOP)
        snapshot = self._tick()
        return snapshot.frame, snapshot.timestamp.elapsed_seconds

    def _apply_dynamics(self):
        """Apply each vehicle's frozen profile; roll back on any failure."""
        applied = []
        try:
            for vut, row in zip(IDS, self._dynamics_resources):
                actor = self._alive(vut)
                txn = prepare_fleet_dynamics(
                    row, actor, self.config["blueprints"][IDS.index(vut)], self._server_version)
                self._dynamics[vut] = txn
                receipt = txn.apply(actor, self._guard, self._dynamics_advance)
                applied.append(vut)
                self._dynamics_applied.append({"vehicleKey": vut, **receipt})
        except Exception:
            for vut in reversed(applied):
                try:
                    self._dynamics[vut].restore(self._actors[vut], self._guard,
                                                 self._dynamics_advance, rollback=True)
                except Exception:
                    pass
            self._dynamics_applied = []
            raise

    def _restore_dynamics(self, errors):
        for vut in reversed(list(self._dynamics)):
            txn = self._dynamics[vut]
            if txn.original is None or any(r["vehicleKey"] == vut for r in self._dynamics_restored):
                continue
            try:
                receipt = txn.restore(self._actors[vut], self._guard, self._dynamics_advance)
                self._dynamics_restored.append({"vehicleKey": vut, **receipt})
            except Exception:
                errors.append(vut + "-dynamics-restore-unconfirmed")
        self._dynamics_restored.sort(key=lambda r: IDS.index(r["vehicleKey"]))

    def prepare(self):
        if self._attempted or self._cleanup is not None:
            raise RuntimeError("Fleet preparation cannot be replayed")
        self._attempted = True
        try:
            self._guard()
            self._cloud.verify()
            settings = self.world.get_settings()
            if (settings.synchronous_mode is not True or not _number(settings.fixed_delta_seconds)
                    or abs(settings.fixed_delta_seconds - .05) > 1e-7
                    or any(a.type_id.startswith(("vehicle.", "walker.", "sensor.", "controller."))
                           for a in self.world.get_actors())):
                raise RuntimeError("An empty isolated CARLA world at 20 Hz is required")
            self._road = self.world.get_map()
            poses, layout = _placements(self._road, self.carla)
            library = self.world.get_blueprint_library()
            blueprints = [library.find(name) for name in self.config["blueprints"]]
            for bp, expected in zip(blueprints, self.config["blueprints"]):
                if bp is None or bp.id != expected or not bp.has_attribute("role_name"):
                    raise RuntimeError("Requested native VUT blueprint is unavailable")
            start, _ = _clock(self._snapshot())
            for vut, bp, pose in zip(IDS, blueprints, poses):
                self._roles[vut] = "aw-hil-" + self.run_id + "-" + vut
                bp.set_attribute("role_name", self._roles[vut])
                self._guard()
                self._unknown_spawn = True
                actor = self.world.try_spawn_actor(bp, pose)
                if actor is None:
                    self._unknown_spawn = False
                    raise RuntimeError("Native VUT placement was rejected")
                if not _integer(actor.id, 1) or any(other.id == actor.id for other in self._actors.values()):
                    raise RuntimeError("Ambiguous VUT actor ID")
                self._actors[vut] = actor
                self._unknown_spawn = False
                self._apply(actor, _STOP)
            stable = 0
            for _ in range(30):
                snapshot = self._tick()
                states = {v: _observe(snapshot, a.id) for v, a in self._actors.items()}
                settled = all(abs(s["vz"]) < .1 and s["speedMps"] < .1 for s in states.values())
                stable = stable + 1 if settled else 0
                if stable >= 3 and snapshot.frame - start >= 5:
                    break
            else:
                raise RuntimeError("The four braked VUTs did not settle on the road")
            if {a.id for a in self.world.get_actors() if a.type_id.startswith("vehicle.")} != {
                    a.id for a in self._actors.values()}:
                raise RuntimeError("Unexpected vehicle in the isolated world")
            if self._dynamics_resources:
                self._apply_dynamics()
                snapshot = self._snapshot()
                states = {v: _observe(snapshot, a.id) for v, a in self._actors.items()}
            traffic = self._simulation.prepare_actors(list(self._actors.values()), self._tick)
            if traffic:
                snapshot = self._snapshot()
                states = {v: _observe(snapshot, a.id) for v, a in self._actors.items()}
            vehicles = [{"vutId": v, "actorId": a.id, "blueprint": a.type_id, **states[v],
                         "control": self._read_control(v, _STOP)} for v, a in self._actors.items()]
            self._prepared = True
            return {**traffic, "vehicles": vehicles, "layout": layout, "frame": snapshot.frame,
                    **({"dynamicsReceipts": deepcopy(self._dynamics_applied)}
                       if self._dynamics_resources else {}),
                    "simulationTime": snapshot.timestamp.elapsed_seconds, "preparationTicks": snapshot.frame - start,
                    "coordinates": "CARLA world metres; +x forward, +y right at zero yaw; clockwise degrees",
                    "speed": "horizontal m/s", "productionAccepted": False}
        except Exception:
            self._failed = True
            self._stop()
            raise

    def step(self):
        if (not self._prepared or self._failed or self._cleanup is not None
                or self._step >= self.config["steps"]):
            raise RuntimeError("VUT Run is not available for another step")
        self._pending = {"step": self._step + 1, "stage": "observe", "ackState": "notSent"}
        try:
            result = self._advance()
            self._pending = None
            return result
        except Exception:
            self._failed = True
            self._stop()
            raise

    def _advance(self):
        self._guard()
        snapshot = self._snapshot()
        frame, seconds = _clock(snapshot)
        timestamp = round(seconds * 1000)
        self._step += 1
        states = {v: _observe(snapshot, self._alive(v).id) for v in IDS}
        bsm = [{"vutId": v, "seq": self._step, "frame": frame, "timestampMs": timestamp,
                **{key: states[v][key] for key in ("x", "y", "speedMps", "yawDeg")}} for v in IDS]
        plan = self.config["injection"]
        injection = plan if plan and plan["step"] == self._step else None
        self._pending.update(stage="schedule", inputFrame=frame, bsm=bsm)
        response = self._cloud.schedule(frame, timestamp, bsm, injection)
        if response.get("runId") != self.run_id:
            raise RuntimeError("Cloud schedule belongs to another Run")
        commands = _schedule(response, frame, timestamp, bsm, injection)
        if injection:
            self._verify_injection(injection, response["injection"], bsm)
        self._pending.update(stage="calculate", commands=list(commands.values()), injection=response["injection"])
        controls = {v: _control(self._road, self.carla, self._actors[v], states[v], commands[v], states.values())
                    for v in IDS}
        self._snapshot()
        self._pending.update(stage="control", submitted=[])
        if self._batch is not None or self._simulation.traffic:
            # All four controls must reach the server before the one owned tick.
            self._pending["batchRequested"] = {v: controls[v][0] for v in IDS}
            self._simulation.dispatch([(self._alive(v), self.carla.VehicleControl(**controls[v][0])) for v in IDS])
            self._pending["submitted"] = [{"vutId": v, "requestedControl": controls[v][0]} for v in IDS]
        else:
            for v in IDS:
                self._pending["vutId"] = v
                self._apply(self._alive(v), controls[v][0])
                self._pending["submitted"].append({"vutId": v, "requestedControl": controls[v][0]})
            self._pending.pop("vutId")
        self._pending["stage"] = "tick"
        current = self._tick()
        self._pending["frame"] = current.frame
        traffic = self._simulation.observe(current)
        vehicles, acks = [], []
        self._pending.update(stage="readback", frame=current.frame, vehicles=vehicles)
        for v, message in zip(IDS, bsm):
            actor, command = self._actors[v], commands[v]
            state = _observe(current, actor.id)
            requested, offset = controls[v]
            control = self._read_control(v, requested)
            ack = {"commandId": command["id"], "vutId": v, "frame": frame, "applied": True,
                   "speedMps": state["speedMps"]}
            acks.append(ack)
            vehicles.append({"vutId": v, "actorId": actor.id, **state, "bsm": message, "command": command,
                             "requestedControl": requested, "control": control, "requestedLaneOffsetM": offset,
                             "speedErrorMps": state["speedMps"] - command["targetSpeedMps"], "ack": ack})
        self._guard()
        self._snapshot()
        self._pending.update(stage="ack", ackState="unknown")
        self._cloud.acknowledge(frame, acks)
        self._previous = {row["vutId"]: row for row in bsm}
        for vehicle in vehicles:
            vehicle["acknowledged"] = True
        return {**traffic, "step": self._step, "inputFrame": frame, "frame": current.frame,
                "simulationTime": current.timestamp.elapsed_seconds, "vehicles": vehicles,
                "status": response["status"], "alerts": response["alerts"], "injection": response["injection"]}

    def _verify_injection(self, plan, event, messages):
        who, kind, value = plan["vutId"], plan["kind"], plan["value"]
        expected = dict(event["before"])
        if kind in ("position", "positionY", "speed", "timestamp"):
            field = {"position": "x", "positionY": "y", "speed": "speedMps", "timestamp": "timestampMs"}[kind]
            expected[field] = value
        elif kind == "delay":
            expected["timestampMs"] -= value
        elif kind == "conflict":
            peer = next(row for row in messages if row["vutId"] != who)
            expected.update(x=peer["x"], y=peer["y"])
        elif kind == "duplicate":
            expected = self._previous[who]
        elif kind == "reorder":
            expected["seq"] -= 2
        elif kind in ("drop", "disconnect"):
            expected = None
        if event["after"] != expected:
            raise RuntimeError("Unconfirmed injected BSM content")

    def _stop(self):
        """Brake owned actors independently. Never replay an uncertain tick."""
        if self._stopped is not None:
            return
        self._stopped = {"brakeConfirmed": not self._actors, "brakeTicks": 0, "vehicles": []}
        if not self._actors:
            return
        traffic = self._simulation.traffic
        sent = []
        for v, actor in self._actors.items():
            try:
                if self._prepared or traffic:
                    self._alive(v)
                self._apply(actor, _STOP)
                sent.append(v)
            except Exception:
                continue
        uncertain_group = self._pending and self._pending["stage"] in ("control", "tick")
        if traffic and (self._unknown_tick or len(sent) != len(self._actors) or uncertain_group):
            # A mixed batch may have reached the server before its receipt
            # disappeared. Stop each still-owned NPC once. No further clock
            # admission, even if every destroy call returns True.
            self._stopped.update(self._simulation.cleanup(None))
            return
        if not sent or self._unknown_tick:
            return
        try:
            # Stop all VUTs before the shared scheduler drains its NPCs. Never
            # advance the world for cleanup when a VUT brake write is uncertain.
            if traffic:
                self._stopped.update(self._simulation.cleanup(self._tick))
                if not self._stopped["trafficCleanup"]["restored"]:
                    return
            for _ in range(28):
                snapshot = self._tick()
                self._stopped["brakeTicks"] += 1
                rows = [{"vutId": v, "actorId": self._actors[v].id, "control": self._read_control(v, _STOP),
                         "speedMps": _observe(snapshot, self._actors[v].id)["speedMps"]} for v in sent]
                self._stopped.update(vehicles=rows, frame=snapshot.frame)
                if all(row["speedMps"] < .1 for row in rows):
                    self._stopped["brakeConfirmed"] = len(sent) == len(self._actors)
                    return
        except Exception:
            return

    def close(self):
        if self._cleanup is not None:
            return deepcopy(self._cleanup)
        self._stop()
        result = self._cleanup = {"restored": False, "destroyedActorIds": [], "cleanupChecks": [],
                                  "cleanupErrors": [], **self._stopped}
        if self._pending is not None:
            result["failedStep"] = self._pending
        errors = result["cleanupErrors"]
        if self._unknown_spawn or self._unknown_tick:
            errors.append("unknown-native-write")
        if self._simulation.traffic and not result.get("trafficCleanup", {}).get("restored"):
            errors.append("traffic-restore-unconfirmed")
        try:
            self._cloud.close()
        except Exception as exc:
            errors.append("cloud-close-" + type(exc).__name__)
        if self._dynamics:
            # Traffic is already cleaned and VUTs braked by _stop; restore
            # each profile and read back before destroying the actors.
            self._restore_dynamics(errors)
            if self._dynamics_restored:
                result["dynamicsReceipts"] = deepcopy(self._dynamics_restored)
                result["frame"] = self._dynamics_restored[-1]["preparationFrames"][-1]["frame"]
        for v, actor in reversed(self._actors.items()):
            try:
                actor_id = self._alive(v).id
                self._guard()
                if actor.destroy() is not True:
                    errors.append(v + "-destroy-unconfirmed")
                else:
                    result["destroyedActorIds"].append(actor_id)
            except Exception as exc:
                errors.append(v + "-destroy-" + type(exc).__name__)
        try:
            # Actor removal can be published after the destroy RPC returns. Only
            # observe confirmed deletions, never repeat a destroy or unknown tick.
            if self._actors and not errors:
                consecutive = 0
                ids = result["destroyedActorIds"]
                for _ in range(8):
                    snap = self._tick()
                    result["cleanupFrame"] = snap.frame
                    # CARLA 1.0 can retain a dead proxy in the client's ID cache.
                    proxies = {i: self.world.get_actor(i) for i in ids}
                    check = {"frame": snap.frame,
                             "inSnapshot": [i for i in ids if snap.find(i) is not None],
                             "inRegistry": [i for i, a in proxies.items() if a is not None],
                             "liveActors": [i for i, a in proxies.items() if a is not None and a.is_alive is not False],
                             "vehicles": [a.id for a in self.world.get_actors() if a.type_id.startswith("vehicle.")]}
                    result["cleanupChecks"].append(check)
                    if check["inSnapshot"] or check["liveActors"] or check["vehicles"]:
                        consecutive = 0
                    else:
                        consecutive += 1
                        if consecutive == 2:
                            break
                else:
                    errors.append("native-removal-unconfirmed")
            self._guard()
        except Exception as exc:
            errors.append("cleanup-readback-" + type(exc).__name__)
        result["restored"] = not errors and result["brakeConfirmed"]
        return deepcopy(result)
