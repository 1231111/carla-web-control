"""Deterministic, engine-neutral execution of a published scene-script/1.

This module decides when a scripted event is active.  It never claims that a
CARLA command was applied: consumers must translate the returned command to a
native actor, confirm the write, and record that confirmation with the same
Run frame before the event can be treated as executed evidence.

Positions in :class:`ActorObservation` are metres in the scene's ENU frame.
The runtime adapter is responsible for an explicitly verified CARLA-to-ENU
conversion.  Events are one-shot.  Their active interval is half-open
``[start_time, start_time + duration)``; a dependent event with zero delay may
start on the exact frame where its predecessor completes.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import cos, hypot, isfinite, radians, sin
from typing import Any, Mapping
import re


SCHEMA = "aw-hil.scene-script/1"
TEMPLATES = {"overtaking", "red-light-stop", "cut-in", "pedestrian-crossing", "custom"}
ACTOR_KINDS = {"vehicle", "pedestrian", "cyclist", "traffic-light", "obstacle"}
ROLES = {"ego", "npc", "pedestrian", "traffic-light", "obstacle"}
EVENT_ACTIONS = {"set-speed", "follow-route", "change-lane", "signal-state", "hold"}
TRIGGER_TYPES = {"time", "distance", "distance-to-line", "speed", "after-event"}
SIGNAL_STATES = {"red", "yellow", "green"}
COMPARISONS = {"at-least", "at-most"}
_ID = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")


class SceneScriptRuntimeError(ValueError):
    """Fail-closed validation or frame-order error with a stable reason code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class ActorSpec:
    """Static, frozen actor identity needed to validate script references."""

    kind: str
    role: str
    route_point_count: int = 0


@dataclass(frozen=True)
class ActorObservation:
    """One real frame's actor state in the scene's ENU/metre convention."""

    position_m: tuple[float, float, float]
    speed_mps: float
    heading_deg: float

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any], *, actor_id: str) -> "ActorObservation":
        _object(value, f"observations.{actor_id}")
        if set(value) != {"positionM", "speedMps", "headingDeg"}:
            _fail("observation_shape", f"Actor {actor_id} observation must contain positionM, speedMps and headingDeg only")
        position = value["positionM"]
        _object(position, f"observations.{actor_id}.positionM")
        if set(position) != {"x", "y", "z"}:
            _fail("observation_shape", f"Actor {actor_id} position must contain x, y and z only")
        xyz = tuple(_number(position[key], f"observations.{actor_id}.positionM.{key}") for key in ("x", "y", "z"))
        speed = _number(value["speedMps"], f"observations.{actor_id}.speedMps")
        heading = _number(value["headingDeg"], f"observations.{actor_id}.headingDeg")
        if speed < 0 or not -180 <= heading <= 180:
            _fail("observation_range", f"Actor {actor_id} speed or heading is outside the supported range")
        return cls(xyz, speed, heading)


@dataclass(frozen=True)
class ScriptCommand:
    """A command intent for the provider; this is not an applied-command receipt."""

    event_id: str
    actor_id: str
    action: Mapping[str, Any]
    phase: str
    start_frame: int
    start_time_s: float
    end_time_s: float

    def as_dict(self) -> dict[str, Any]:
        return {"eventId": self.event_id, "actorId": self.actor_id,
                "action": dict(self.action), "phase": self.phase,
                "startFrame": self.start_frame, "startTimeS": self.start_time_s,
                "endTimeS": self.end_time_s}


@dataclass(frozen=True)
class EventReceipt:
    """A deterministic trigger/completion observation, not native write success."""

    event_id: str
    actor_id: str
    state: str
    frame: int
    simulation_time_s: float

    def as_dict(self) -> dict[str, Any]:
        return {"eventId": self.event_id, "actorId": self.actor_id, "state": self.state,
                "frame": self.frame, "simulationTimeS": self.simulation_time_s}


@dataclass(frozen=True)
class ScriptStep:
    frame: int
    simulation_time_s: float
    commands: tuple[ScriptCommand, ...]
    event_receipts: tuple[EventReceipt, ...]

    def as_dict(self) -> dict[str, Any]:
        return {"schemaVersion": "aw-hil.scene-script-step/1", "frame": self.frame,
                "simulationTimeS": self.simulation_time_s,
                "commands": [item.as_dict() for item in self.commands],
                "eventReceipts": [item.as_dict() for item in self.event_receipts]}


def _fail(code: str, message: str):
    raise SceneScriptRuntimeError(code, message)


def _object(value: Any, path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        _fail("invalid_script", f"{path} must be an object")
    return value


def _keys(value: Mapping[str, Any], required: set[str], allowed: set[str], path: str):
    if required - value.keys() or value.keys() - allowed:
        _fail("invalid_script", f"{path} has missing or unsupported fields")


def _identifier(value: Any, path: str) -> str:
    if type(value) is not str or not _ID.fullmatch(value):
        _fail("invalid_script", f"{path} is not a valid identifier")
    return value


def _number(value: Any, path: str, *, minimum: float = 0, maximum: float = 1_000_000) -> float:
    if type(value) not in (int, float) or not isfinite(value) or not minimum <= value <= maximum:
        _fail("invalid_script", f"{path} must be a finite number in [{minimum}, {maximum}]")
    return float(value)


def _actor_specs(values: Mapping[str, ActorSpec | Mapping[str, Any]]) -> dict[str, ActorSpec]:
    _object(values, "actors")
    result: dict[str, ActorSpec] = {}
    for raw_id, raw in values.items():
        actor_id = _identifier(raw_id, "actors key")
        if isinstance(raw, ActorSpec):
            spec = raw
        else:
            _object(raw, f"actors.{actor_id}")
            _keys(raw, {"kind", "role", "routePointCount"}, {"kind", "role", "routePointCount"}, f"actors.{actor_id}")
            spec = ActorSpec(raw["kind"], raw["role"], raw["routePointCount"])
        if spec.kind not in ACTOR_KINDS or spec.role not in ROLES or type(spec.route_point_count) is not int or spec.route_point_count < 0:
            _fail("invalid_actor", f"Actor {actor_id} has invalid kind, role or route count")
        result[actor_id] = spec
    if not result:
        _fail("invalid_actor", "At least one frozen actor identity is required")
    return result


def _lane(value: Any, path: str) -> dict[str, Any]:
    lane = _object(value, path)
    _keys(lane, {"roadId", "laneId"}, {"roadId", "laneId"}, path)
    road_id = _identifier(lane["roadId"], path + ".roadId")
    lane_id = lane["laneId"]
    if type(lane_id) is not int or lane_id == 0 or abs(lane_id) > 1000:
        _fail("invalid_script", f"{path}.laneId must be a nonzero integer")
    return {"roadId": road_id, "laneId": lane_id}


def _normalize_script(script: Any, duration_s: float, actors: Mapping[str, ActorSpec]) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    root = _object(script, "script")
    _keys(root, {"schemaVersion", "template", "stopLines", "events", "evaluations"},
          {"schemaVersion", "template", "stopLines", "events", "evaluations"}, "script")
    if root["schemaVersion"] != SCHEMA or root["template"] not in TEMPLATES:
        _fail("unsupported_script", "Only the published aw-hil.scene-script/1 contract is supported")
    if type(root["stopLines"]) is not list or type(root["events"]) is not list or type(root["evaluations"]) is not list:
        _fail("invalid_script", "script stopLines, events and evaluations must be arrays")
    if len(root["stopLines"]) > 256 or len(root["events"]) > 1024 or len(root["evaluations"]) > 256:
        _fail("invalid_script", "script list exceeds the published bounded size")

    stop_lines: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(root["stopLines"]):
        path = f"script.stopLines[{index}]"
        line = _object(raw, path)
        _keys(line, {"id", "name", "signalActorId", "start", "end", "approachYawDeg"},
              {"id", "name", "signalActorId", "start", "end", "approachYawDeg"}, path)
        line_id = _identifier(line["id"], path + ".id")
        if line_id in stop_lines:
            _fail("duplicate_id", f"Stop line {line_id} is duplicated")
        signal_actor = _identifier(line["signalActorId"], path + ".signalActorId")
        if signal_actor not in actors or actors[signal_actor].kind != "traffic-light":
            _fail("unknown_actor", f"Stop line {line_id} must reference a frozen traffic-light actor")
        start = _point(line["start"], path + ".start")
        end = _point(line["end"], path + ".end")
        if hypot(end[0] - start[0], end[1] - start[1]) < .1:
            _fail("invalid_script", f"Stop line {line_id} is degenerate")
        yaw = _number(line["approachYawDeg"], path + ".approachYawDeg", minimum=-180, maximum=180)
        stop_lines[line_id] = {"start": start, "end": end, "yaw": yaw, "signalActorId": signal_actor}

    events: dict[str, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for index, raw in enumerate(root["events"]):
        path = f"script.events[{index}]"
        event = _object(raw, path)
        _keys(event, {"id", "name", "actorId", "trigger", "action", "durationS"},
              {"id", "name", "actorId", "trigger", "action", "durationS"}, path)
        event_id = _identifier(event["id"], path + ".id")
        if event_id in events:
            _fail("duplicate_id", f"Script event {event_id} is duplicated")
        actor_id = _identifier(event["actorId"], path + ".actorId")
        spec = actors.get(actor_id)
        if spec is None:
            _fail("unknown_actor", f"Script event {event_id} references unknown actor {actor_id}")
        if spec.role == "ego":
            _fail("ego_script_control", "The tested ego vehicle must remain under algorithm control")
        duration = _number(event["durationS"], path + ".durationS", minimum=1e-12, maximum=86_400)
        if duration > duration_s:
            _fail("invalid_script", f"Event {event_id} duration exceeds the frozen scenario duration")
        trigger = _normalize_trigger(event["trigger"], path + ".trigger", duration_s, actors, stop_lines)
        action = _normalize_action(event["action"], path + ".action", spec)
        normalized = {"id": event_id, "actorId": actor_id, "trigger": trigger,
                      "action": action, "durationS": duration}
        events[event_id] = normalized
        ordered.append(normalized)

    for event in ordered:
        trigger = event["trigger"]
        if trigger["type"] == "after-event" and trigger["eventId"] not in events:
            _fail("unknown_event", f"Event {event['id']} depends on unknown event {trigger['eventId']}")
        if trigger["type"] == "after-event" and trigger["eventId"] == event["id"]:
            _fail("event_cycle", f"Event {event['id']} cannot depend on itself")
        if trigger["type"] == "time" and trigger["comparison"] == "at-least" and trigger["value"] + event["durationS"] > duration_s:
            _fail("invalid_script", f"Timed event {event['id']} finishes after the frozen scenario duration")
    _validate_dependencies(events)

    if not root["evaluations"]:
        _fail("invalid_script", "At least one frozen scene evaluation rule is required")
    return ({"schemaVersion": SCHEMA, "template": root["template"], "stopLines": root["stopLines"],
             "events": ordered, "evaluations": root["evaluations"]}, events, stop_lines)


def _point(value: Any, path: str) -> tuple[float, float, float]:
    point = _object(value, path)
    _keys(point, {"x", "y", "z"}, {"x", "y", "z"}, path)
    return tuple(_number(point[key], path + "." + key, minimum=-1_000_000, maximum=1_000_000)
                 for key in ("x", "y", "z"))


def _normalize_trigger(value: Any, path: str, duration_s: float, actors: Mapping[str, ActorSpec],
                       lines: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    trigger = _object(value, path)
    allowed = {"type", "value", "comparison", "actorId", "targetId", "stopLineId", "eventId"}
    _keys(trigger, {"type", "value", "comparison"}, allowed, path)
    kind = trigger["type"]
    comparison = trigger["comparison"]
    if kind not in TRIGGER_TYPES or comparison not in COMPARISONS:
        _fail("invalid_script", f"{path} uses an unsupported trigger or comparison")
    expected_refs = {"time": set(), "distance": {"actorId", "targetId"},
                     "distance-to-line": {"actorId", "stopLineId"}, "speed": {"actorId"},
                     "after-event": {"eventId"}}[kind]
    present_refs = {key for key in ("actorId", "targetId", "stopLineId", "eventId") if trigger.get(key) is not None}
    if present_refs != expected_refs:
        _fail("invalid_script", f"{path} has missing or inapplicable references")
    maximum = 60 if kind == "speed" else duration_s if kind in {"time", "after-event"} else 1_000_000
    threshold = _number(trigger["value"], path + ".value", maximum=maximum)
    normalized = {"type": kind, "value": threshold, "comparison": comparison}
    for key in sorted(expected_refs):
        normalized[key] = _identifier(trigger[key], path + "." + key)
    if kind == "distance" and normalized["actorId"] == normalized["targetId"]:
        _fail("invalid_script", f"{path} distance trigger cannot reference the same actor twice")
    if kind == "after-event" and comparison != "at-least":
        _fail("invalid_script", f"{path} dependency delay must use at-least")
    for key in ("actorId", "targetId"):
        if key in normalized and normalized[key] not in actors:
            _fail("unknown_actor", f"{path} references unknown actor {normalized[key]}")
    if kind == "distance-to-line" and normalized["stopLineId"] not in lines:
        _fail("unknown_stop_line", f"{path} references unknown stop line {normalized['stopLineId']}")
    return normalized


def _normalize_action(value: Any, path: str, actor: ActorSpec) -> dict[str, Any]:
    action = _object(value, path)
    allowed = {"type", "speedMps", "accelerationMps2", "targetLane", "signalState"}
    _keys(action, {"type"}, allowed, path)
    kind = action["type"]
    if kind not in EVENT_ACTIONS:
        _fail("unsupported_action", f"{path} uses an unsupported scripted action")
    fields = {"set-speed": {"speedMps", "accelerationMps2"},
              "follow-route": {"speedMps", "accelerationMps2"},
              "change-lane": {"speedMps", "accelerationMps2", "targetLane"},
              "signal-state": {"signalState"}, "hold": set()}[kind]
    if set(action) - {"type"} != fields:
        _fail("invalid_script", f"{path} has missing or inapplicable action parameters")
    if kind in {"follow-route", "change-lane"} and actor.route_point_count < 2:
        _fail("route_missing", f"{path} requires at least two frozen route points")
    if kind in {"set-speed", "follow-route", "change-lane"}:
        speed = _number(action["speedMps"], path + ".speedMps", maximum=60)
        limit = 3 if actor.kind == "pedestrian" else 10 if actor.kind == "cyclist" else 60
        if speed > limit:
            _fail("invalid_script", f"{path} speed exceeds the frozen actor-kind limit")
        acceleration = _number(action["accelerationMps2"], path + ".accelerationMps2", minimum=1e-12, maximum=30)
        result: dict[str, Any] = {"type": kind, "speedMps": speed, "accelerationMps2": acceleration}
        if kind == "change-lane":
            result["targetLane"] = _lane(action["targetLane"], path + ".targetLane")
        return result
    if kind == "signal-state":
        if actor.kind != "traffic-light" or action["signalState"] not in SIGNAL_STATES:
            _fail("invalid_signal_action", f"{path} signal-state requires a real traffic-light actor and red/yellow/green")
        return {"type": kind, "signalState": action["signalState"]}
    if actor.kind == "obstacle" and kind != "hold":
        _fail("invalid_script", f"{path} obstacle actors may only hold position")
    if actor.kind == "traffic-light":
        _fail("invalid_script", f"{path} traffic-light actors only accept native signal-state commands")
    return {"type": "hold"}


def _validate_dependencies(events: Mapping[str, Mapping[str, Any]]):
    for event_id in events:
        chain: set[str] = set()
        current = event_id
        while events[current]["trigger"]["type"] == "after-event":
            current = events[current]["trigger"]["eventId"]
            if current in chain or current == event_id:
                _fail("event_cycle", f"Scene script event dependency contains a cycle at {event_id}")
            chain.add(current)


def _observation_map(values: Mapping[str, ActorObservation | Mapping[str, Any]], actors: Mapping[str, ActorSpec]) -> dict[str, ActorObservation]:
    _object(values, "observations")
    result: dict[str, ActorObservation] = {}
    for actor_id, value in values.items():
        if actor_id not in actors:
            _fail("unknown_actor", f"Frame observation references unknown actor {actor_id}")
        result[actor_id] = value if isinstance(value, ActorObservation) else ActorObservation.from_mapping(value, actor_id=actor_id)
        obs = result[actor_id]
        if any(type(coord) not in (int, float) or not isfinite(coord) for coord in obs.position_m):
            _fail("invalid_observation", f"Actor {actor_id} position must contain finite coordinates")
        if type(obs.speed_mps) not in (int, float) or not isfinite(obs.speed_mps) or obs.speed_mps < 0:
            _fail("invalid_observation", f"Actor {actor_id} speed must be finite and nonnegative")
        if type(obs.heading_deg) not in (int, float) or not isfinite(obs.heading_deg) or not -180 <= obs.heading_deg <= 180:
            _fail("invalid_observation", f"Actor {actor_id} heading must be finite and in [-180, 180]")
    return result


class SceneScriptRuntime:
    """Single-Run deterministic event evaluator for the published scene script.

    Create one instance from the immutable script snapshot for one Run.  Call
    :meth:`advance` exactly once per CARLA frame in frame order, passing only
    that frame's observed ENU positions/speeds/headings.  The returned command
    intents never imply that a native actor accepted the write.
    """

    def __init__(self, script: Mapping[str, Any], duration_s: float,
                 actors: Mapping[str, ActorSpec | Mapping[str, Any]]):
        self.duration_s = _number(duration_s, "scenario.durationS", minimum=1e-12, maximum=86_400)
        self.actors = _actor_specs(actors)
        self.script, self.events, self.stop_lines = _normalize_script(script, self.duration_s, self.actors)
        self._states: dict[str, dict[str, Any]] = {}
        self._completed_at: dict[str, float] = {}
        self._last_frame: int | None = None
        self._last_time_s: float | None = None

    def confirm_native_completion(self, event_id: str, frame: int, simulation_time_s: float):
        """Complete a lane action only after the owner's native pose confirmation."""
        state = self._states.get(event_id)
        if (event_id not in self.events or self.events[event_id]["action"]["type"] != "change-lane"
                or state is None or state["state"] != "active" or self._last_frame is None
                or frame != self._last_frame + 1 or simulation_time_s < self._last_time_s):
            _fail("native_completion_invalid", "Lane completion must follow the current issued native frame")
        state["state"] = "completed"
        self._completed_at[event_id] = simulation_time_s

    def advance(self, frame: int, simulation_time_s: float,
                observations: Mapping[str, ActorObservation | Mapping[str, Any]]) -> ScriptStep:
        if type(frame) is not int or frame < 0 or self._last_frame is not None and frame != self._last_frame + 1:
            _fail("frame_order", "Scene script must advance through consecutive nonnegative CARLA frame numbers")
        now = _number(simulation_time_s, "simulationTimeS", maximum=self.duration_s)
        if self._last_time_s is not None and now < self._last_time_s:
            _fail("time_order", "CARLA simulation time cannot move backwards")
        observed = _observation_map(observations, self.actors)

        completed: list[EventReceipt] = []
        for event_id, state in self._states.items():
            if state["state"] == "active" and now >= state["endTimeS"]:
                if self.events[event_id]["action"]["type"] == "change-lane":
                    _fail("lane_change_deadline", "Lane change deadline elapsed without native completion")
                state["state"] = "completed"
                self._completed_at[event_id] = now
                event = self.events[event_id]
                completed.append(EventReceipt(event_id, event["actorId"], "completed", frame, now))

        candidates: list[dict[str, Any]] = []
        for event in self.script["events"]:
            if event["id"] not in self._states and self._triggered(event["trigger"], now, observed):
                candidates.append(event)

        active_by_actor: dict[str, list[str]] = {}
        for event_id, state in self._states.items():
            if state["state"] == "active":
                active_by_actor.setdefault(self.events[event_id]["actorId"], []).append(event_id)
        for event in candidates:
            active_by_actor.setdefault(event["actorId"], []).append(event["id"])
        conflicts = {actor_id: event_ids for actor_id, event_ids in active_by_actor.items() if len(event_ids) > 1}
        if conflicts:
            actor_id, event_ids = sorted(conflicts.items())[0]
            _fail("action_conflict", f"Actor {actor_id} has overlapping scripted events: {', '.join(event_ids)}")

        started: list[EventReceipt] = []
        candidate_ends: dict[str, float] = {}
        for event in candidates:
            end_time = now + event["durationS"]
            if end_time > self.duration_s:
                _fail("event_overrun", f"Event {event['id']} would remain active past the frozen scenario duration")
            candidate_ends[event["id"]] = end_time
        for event in candidates:
            end_time = candidate_ends[event["id"]]
            self._states[event["id"]] = {"state": "active", "startFrame": frame,
                                          "startTimeS": now, "endTimeS": end_time}
            started.append(EventReceipt(event["id"], event["actorId"], "triggered", frame, now))

        commands: list[ScriptCommand] = []
        for event in self.script["events"]:
            state = self._states.get(event["id"])
            if state and state["state"] == "active":
                commands.append(ScriptCommand(event["id"], event["actorId"], dict(event["action"]),
                    "start" if state["startFrame"] == frame else "active",
                    state["startFrame"], state["startTimeS"], state["endTimeS"]))

        self._last_frame, self._last_time_s = frame, now
        return ScriptStep(frame, now, tuple(commands), tuple(completed + started))

    def _triggered(self, trigger: Mapping[str, Any], now: float,
                   observations: Mapping[str, ActorObservation]) -> bool:
        kind = trigger["type"]
        if kind == "time":
            actual = now
        elif kind == "speed":
            actor_id = trigger["actorId"]
            actual = _required_observation(actor_id, observations).speed_mps
        elif kind == "distance":
            left = _required_observation(trigger["actorId"], observations)
            right = _required_observation(trigger["targetId"], observations)
            actual = hypot(*(left.position_m[index] - right.position_m[index] for index in range(3)))
        elif kind == "distance-to-line":
            actor_id = trigger["actorId"]
            observation = _required_observation(actor_id, observations)
            line = self.stop_lines[trigger["stopLineId"]]
            mid_x = (line["start"][0] + line["end"][0]) / 2
            mid_y = (line["start"][1] + line["end"][1]) / 2
            yaw = radians(line["yaw"])
            actual = (mid_x - observation.position_m[0]) * cos(yaw) + (mid_y - observation.position_m[1]) * sin(yaw)
        elif kind == "after-event":
            completed = self._completed_at.get(trigger["eventId"])
            return completed is not None and now - completed >= trigger["value"]
        else:
            _fail("unsupported_trigger", f"Unknown trigger type {kind}")
        return actual >= trigger["value"] if trigger["comparison"] == "at-least" else actual <= trigger["value"]


def _required_observation(actor_id: str, observations: Mapping[str, ActorObservation]) -> ActorObservation:
    observation = observations.get(actor_id)
    if observation is None:
        _fail("observation_missing", f"Required current-frame observation for actor {actor_id} is missing")
    return observation
