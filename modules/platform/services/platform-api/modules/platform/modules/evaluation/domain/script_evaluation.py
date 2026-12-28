"""Read-only evaluation of a published ``aw-hil.scene-script/1`` run.

This module deliberately has no storage, CARLA client, or platform imports.  It
consumes one immutable run evidence object and returns metric results with the
frame/event references used for each value.  Missing evidence is never treated
as zero: the result is ``blocked`` or ``unavailable`` until the caller supplies
the complete evidence for the same Run.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping, Sequence
from cluster_runtime.safety_observation import collision_receipt_complete


SCRIPT_SCHEMA = "aw-hil.scene-script/1"
EVALUATION_SCHEMA = "aw-hil.scene-script-evaluation/1"
METRICS = frozenset({
    "collision-count",
    "red-light-violations",
    "stop-before-line",
    "minimum-gap",
    "maximum-deceleration",
    "overtaking-time",
})


@dataclass(frozen=True)
class EvidenceCheck:
    """Validation result for the immutable evidence envelope."""

    run_id: str | None
    frames: tuple[Mapping[str, Any], ...]
    events: tuple[Mapping[str, Any], ...]
    errors: tuple[str, ...]
    coverage: tuple[Mapping[str, Any], ...] = ()

    @property
    def valid(self) -> bool:
        return not self.errors


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _number(value: Any) -> float | None:
    return float(value) if _is_number(value) else None


def _frame_number(row: Mapping[str, Any]) -> int | None:
    value = row.get("frame", row.get("frameId"))
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _frame_time(row: Mapping[str, Any]) -> float | None:
    return _number(row.get("simulationTime", row.get("simTime")))


def _event_value(event: Mapping[str, Any], key: str) -> Any:
    if key in event:
        return event[key]
    payload = event.get("payload")
    return payload.get(key) if isinstance(payload, Mapping) else None


def _event_kind(event: Mapping[str, Any]) -> str:
    value = _event_value(event, "kind") or _event_value(event, "type") or _event_value(event, "eventType")
    return str(value).strip().lower() if value is not None else ""


def validate_run_evidence(evidence: Mapping[str, Any]) -> EvidenceCheck:
    """Validate Run identity, monotonic native clocks and event references.

    ``runId`` on individual rows is optional for old CARLA archive rows, but if
    present it must match the envelope.  This permits verified archive frames
    while still rejecting a row explicitly copied from another Run.
    """

    errors: list[str] = []
    if not isinstance(evidence, Mapping):
        return EvidenceCheck(None, (), (), ("evidence must be an object",))
    run_id = _text(evidence.get("runId"))
    if run_id is None:
        errors.append("runId is required")
    if evidence.get("archiveRunId", run_id) != run_id:
        errors.append("archive belongs to a different run")
    raw_frames = evidence.get("frames")
    raw_events = evidence.get("events")
    frames = tuple(row for row in raw_frames if isinstance(row, Mapping)) if isinstance(raw_frames, Sequence) and not isinstance(raw_frames, (str, bytes, bytearray)) else ()
    events = tuple(row for row in raw_events if isinstance(row, Mapping)) if isinstance(raw_events, Sequence) and not isinstance(raw_events, (str, bytes, bytearray)) else ()
    if not isinstance(raw_frames, Sequence) or isinstance(raw_frames, (str, bytes, bytearray)) or len(frames) != len(raw_frames):
        errors.append("frames must be a list of objects")
    if not frames:
        errors.append("frames are missing")
    if not isinstance(raw_events, Sequence) or isinstance(raw_events, (str, bytes, bytearray)) or len(events) != len(raw_events):
        errors.append("events must be a list of objects")
    if not events:
        errors.append("event evidence is missing; zero events cannot prove a result")

    frame_ids: list[int] = []
    frame_times: list[float] = []
    for index, row in enumerate(frames):
        row_run = _text(row.get("runId"))
        if row_run is not None and row_run != run_id:
            errors.append(f"frames[{index}] belongs to a different run")
        frame = _frame_number(row)
        stamp = _frame_time(row)
        if frame is None or stamp is None:
            errors.append(f"frames[{index}] has no valid native frame/time")
            continue
        frame_ids.append(frame)
        frame_times.append(stamp)
    if frame_ids:
        for previous, current in zip(frame_ids, frame_ids[1:]):
            if current != previous + 1:
                errors.append("frame sequence is broken")
                break
        if any(current <= previous for previous, current in zip(frame_times, frame_times[1:])):
            errors.append("simulation time is not strictly increasing")
    frame_set = set(frame_ids)
    event_ids: set[str] = set()
    for index, event in enumerate(events):
        row_run = _text(event.get("runId"))
        if row_run is not None and row_run != run_id:
            errors.append(f"events[{index}] belongs to a different run")
        event_id = _text(_event_value(event, "eventId") or _event_value(event, "id"))
        if event_id is None:
            errors.append(f"events[{index}] has no eventId")
        elif event_id in event_ids:
            errors.append(f"eventId {event_id!r} is duplicated")
        else:
            event_ids.add(event_id)
        event_frame = _event_value(event, "frame")
        if event_frame is None:
            event_frame = _event_value(event, "frameId")
        if not isinstance(event_frame, int) or event_frame not in frame_set:
            errors.append(f"events[{index}] references a frame outside this Run")
        if _number(_event_value(event, "simulationTime")) is None:
            errors.append(f"events[{index}] has no valid simulationTime")
        elif event_frame in frame_set:
            expected_stamp = next(_frame_time(row) for row in frames if _frame_number(row) == event_frame)
            if not math.isclose(float(_event_value(event, "simulationTime")), expected_stamp, abs_tol=1e-8, rel_tol=0):
                errors.append(f"events[{index}] time differs from its native frame")
    raw_coverage = evidence.get("observationCoverage", [])
    coverage = tuple(raw_coverage) if isinstance(raw_coverage, list) and all(isinstance(row, Mapping) for row in raw_coverage) else ()
    if raw_coverage and not coverage:
        errors.append("observation coverage must be a list of objects")
    return EvidenceCheck(run_id, frames, events, tuple(dict.fromkeys(errors)), coverage)


def _ref(run_id: str, frame: Mapping[str, Any]) -> dict[str, Any]:
    return {"runId": run_id, "frame": _frame_number(frame), "simulationTime": _frame_time(frame)}


def _event_ref(run_id: str, event: Mapping[str, Any]) -> dict[str, Any]:
    frame = _event_value(event, "frame")
    if frame is None:
        frame = _event_value(event, "frameId")
    stamp = _event_value(event, "simulationTime")
    return {"runId": run_id, "eventId": _event_value(event, "eventId") or _event_value(event, "id"),
            "frame": frame, "simulationTime": stamp}


def _unavailable(rule: Mapping[str, Any], reason: str, *, run_id: str | None = None) -> dict[str, Any]:
    return {"id": rule.get("id"), "metric": rule.get("metric"), "required": rule.get("required") is True,
            "comparison": rule.get("comparison"), "threshold": rule.get("threshold"), "actual": None,
            "passed": None, "status": "unavailable", "reason": reason,
            "sourceFrameRefs": [], "sourceEventRefs": [], **({"runId": run_id} if run_id else {})}


def _actor_state(frame: Mapping[str, Any], actor_id: str) -> Mapping[str, Any] | None:
    ego = frame.get("ego")
    if actor_id in {"ego", "vut", "egoVehicle"} and isinstance(ego, Mapping):
        return ego
    if isinstance(ego, Mapping) and str(ego.get("actorId", ego.get("id", ""))) == actor_id:
        return ego
    participants = frame.get("participants")
    if isinstance(participants, Mapping):
        participants = tuple(value for value in participants.values() if isinstance(value, Mapping))
    elif not isinstance(participants, Sequence) or isinstance(participants, (str, bytes, bytearray)):
        traffic = frame.get("trafficFrame")
        participants = traffic.get("actors") if isinstance(traffic, Mapping) else ()
    if isinstance(participants, Mapping):
        participants = tuple(value for value in participants.values() if isinstance(value, Mapping))
    if isinstance(participants, Sequence) and not isinstance(participants, (str, bytes, bytearray)):
        for row in participants:
            if not isinstance(row, Mapping):
                continue
            if str(row.get("actorId", row.get("id", row.get("vutId", "")))) == actor_id:
                return row
    return None


def _position(state: Mapping[str, Any]) -> tuple[float, float] | None:
    position = state.get("position")
    x, y = (position.get("x"), position.get("y")) if isinstance(position, Mapping) else (state.get("x"), state.get("y"))
    x, y = _number(x), _number(y)
    return (x, y) if x is not None and y is not None else None


def _speed(state: Mapping[str, Any]) -> float | None:
    for key in ("speedMps", "speed", "longitudinalSpeedMps"):
        value = _number(state.get(key))
        if value is not None:
            return value
    velocity = state.get("velocity")
    if isinstance(velocity, Mapping):
        values = [_number(velocity.get(k)) for k in ("x", "y", "z")]
        if all(v is not None for v in values):
            return math.sqrt(sum(v * v for v in values if v is not None))
    return None


def _event_matches(event: Mapping[str, Any], kind: set[str], rule: Mapping[str, Any]) -> bool:
    if _event_kind(event) not in kind:
        return False
    actor = _event_value(event, "actorId") or _event_value(event, "vutId")
    target = rule.get("actorId")
    if target is not None and (actor is None or str(actor) != str(target)):
        return False
    stop_line = rule.get("stopLineId")
    event_stop_line = _event_value(event, "stopLineId")
    return stop_line is None or (event_stop_line is not None and str(event_stop_line) == str(stop_line))


def _negative_event_coverage(rule: Mapping[str, Any], check: EvidenceCheck, *, red_light=False):
    """Absence is a value only with continuous, identity-bound observations."""
    rows = check.coverage
    if len(rows) != len(check.frames):
        return [], "missing continuous same-Run observation coverage"
    by_frame = {}
    for row in rows:
        number = row.get("frameId")
        if number in by_frame:
            return [], "duplicate observation coverage frame"
        by_frame[number] = row
    refs, previous_identity, previous_lines = [], None, None
    for frame in check.frames:
        number, stamp = _frame_number(frame), _frame_time(frame)
        row = by_frame.get(number)
        if (not isinstance(row, Mapping) or row.get("runId") != check.run_id
                or type(row.get("frameId")) is not int or row["frameId"] != number
                or _number(row.get("simTimeSec")) != stamp):
            return [], "observation coverage Run/frame/time mismatch"
        if not red_light:
            observed = row.get("collision")
            if (not isinstance(observed, Mapping) or observed.get("status") != "observed"
                    or observed.get("runId") != check.run_id or observed.get("frameId") != number
                    or _number(observed.get("simTimeSec")) != stamp
                    or observed.get("observer") != "carla-collision-sensor"
                    or observed.get("actorId") != rule.get("actorId")
                    or type(observed.get("nativeActorId")) is not int or observed["nativeActorId"] <= 0
                    or type(observed.get("sensorId")) is not int or observed["sensorId"] <= 0
                    or not _text(observed.get("source")) or observed.get("continuous") is not True
                    or type(observed.get("droppedCount")) is not int or observed["droppedCount"] != 0
                    or observed.get("reason") is not None):
                return [], "collision observer lacks verified same-frame continuous coverage/watermark"
            receipt = observed.get("receipt")
            exact_frame = {"runId": check.run_id, "vehicleId": rule.get("actorId"), "frameId": number, "simTimeSec": stamp}
            if not collision_receipt_complete(receipt, exact_frame, []):
                return [], "collision zero requires a verified native versioned completion receipt"
            identity = observed["source"], observed["nativeActorId"], observed["sensorId"]
        else:
            observations = row.get("redLights")
            if not isinstance(observations, list):
                return [], "missing stop-line and native signal observations"
            observations = [item for item in observations if isinstance(item, Mapping)
                            and item.get("actorId") == rule.get("actorId")
                            and (rule.get("stopLineId") is None or item.get("stopLineId") == rule.get("stopLineId"))]
            if not observations or len({item.get("stopLineId") for item in observations}) != len(observations):
                return [], "missing or duplicate stop-line coverage"
            identities = []
            for item in observations:
                if (item.get("frameId") != number or type(item.get("frameId")) is not int
                        or _number(item.get("simTimeSec")) != stamp
                        or item.get("observer") != "carla-stop-line-observation" or not _text(item.get("source"))
                        or type(item.get("nativeActorId")) is not int or item["nativeActorId"] <= 0
                        or type(item.get("nativeSignalActorId")) is not int or item["nativeSignalActorId"] <= 0
                        or not _text(item.get("signalActorId")) or not _text(item.get("stopLineId"))
                        or item.get("state") not in {"red", "yellow", "green", "off"}
                        or item.get("continuous") is not True or item.get("healthy") is not True
                        or item.get("reason") is not None or _number(item.get("signedDistanceM")) is None
                        or item.get("violated") is not False):
                    return [], "red-light observer lacks healthy same-frame continuous stop-line coverage"
                identities.append((item["source"], item["nativeActorId"], item["stopLineId"], item["nativeSignalActorId"]))
            identity = tuple(sorted(identities))
            if previous_lines is not None and set(item[2] for item in identity) != previous_lines:
                return [], "stop-line observation set changed during Run"
            previous_lines = set(item[2] for item in identity)
        if previous_identity is not None and identity != previous_identity:
            return [], "native observation identity changed during Run"
        previous_identity = identity
        refs.append(_ref(check.run_id, frame))
    return refs, None


def _roundtrip_interval(rule, check, start, end, *, failed=False):
    start_frame, end_frame = _frame_number(start), _frame_number(end)
    if start_frame is None or end_frame is None or end_frame <= start_frame:
        return [], "overtaking interval identity is invalid"
    coverage_by_frame = {}
    for coverage in check.coverage:
        number = coverage.get("frameId")
        if number in coverage_by_frame:
            return [], "duplicate native overtaking coverage frame"
        coverage_by_frame[number] = coverage
    observed, identity = [], None
    measured_length = None
    origin = _event_value(start, "originLane")
    target = rule["overtaking"]["targetLane"]
    if not isinstance(origin, Mapping) or set(origin) != {"roadId", "laneId"} or origin == target:
        return [], "native origin lane differs from required manoeuvre"
    for frame in check.frames:
        number, stamp = _frame_number(frame), _frame_time(frame)
        if number is None or not start_frame <= number <= end_frame:
            continue
        coverage = coverage_by_frame.get(number, {})
        rows = coverage.get("overtaking", []) if isinstance(coverage, Mapping) else []
        candidates = [row for row in rows if isinstance(row, Mapping) and row.get("ruleId") == rule["id"]]
        if len(candidates) != 1:
            return [], "missing or duplicate overtaking rule coverage"
        row = candidates[0]
        current_identity = row.get("source"), row.get("nativeActorId"), row.get("nativeTargetActorId")
        if (coverage.get("runId") != check.run_id or type(coverage.get("frameId")) is not int or coverage.get("simTimeSec") != stamp
                or row.get("runId") != check.run_id or type(row.get("frameId")) is not int or row.get("frameId") != number or row.get("simTimeSec") != stamp
                or row.get("actorId") != rule.get("actorId") or row.get("targetId") != rule.get("targetId")
                or row.get("observer") != "native-overtaking-roundtrip/1" or row.get("healthy") is not True
                or not _text(row.get("source")) or row.get("source") != frame.get("worldId")
                or any(type(row.get(key)) is not int or row[key] <= 0 for key in ("nativeActorId", "nativeTargetActorId"))
                or row["nativeActorId"] == row["nativeTargetActorId"]
                or row.get("originLane") != origin or row.get("targetLane") != target
                or not isinstance(row.get("lane"), Mapping) or set(row["lane"]) != {"roadId", "laneId"}
                or row.get("phase") not in {"approaching", "passing", "returning", "completed", "aborted", "abandoned", "invalid"}
                or row.get("startFrameId") != start_frame
                or not all(_is_number(row.get(key)) for key in ("lateralDisplacementM", "longitudinalDistanceM", "netGapM", "combinedHalfLengthM"))
                or row["combinedHalfLengthM"] <= 0
                or measured_length is not None and row["combinedHalfLengthM"] != measured_length
                or not math.isclose(row["netGapM"], row["longitudinalDistanceM"]-row["combinedHalfLengthM"], abs_tol=1e-6, rel_tol=0)
                or type(row.get("centred")) is not bool
                or any(type(row.get(key)) is not int or row[key] < 0 for key in ("targetStableFrames", "returnStableFrames"))
                or identity is not None and identity != current_identity):
            return [], "continuous native overtaking source/geometry observations are incomplete"
        identity = current_identity
        measured_length = row["combinedHalfLengthM"]
        observed.append((frame, row))
    if len(observed) != end_frame-start_frame+1:
        return [], "overtaking confirmation interval is incomplete"
    phases = [row["phase"] for _, row in observed]
    final = observed[-1][1]
    if failed:
        expected = _event_kind(end).removeprefix("overtaking-")
        if final.get("phase") != expected:
            return [], "failure event does not match native observer phase"
        if expected == "abandoned" and any(row.get("laneChangeStartFrameId") is not None for _, row in observed):
            return [], "abandonment cannot follow an observed lane change"
        return observed, None
    if phases[0] != "approaching" or phases[-1] != "completed":
        return [], "native manoeuvre phase sequence is incomplete"
    phase_order = {"approaching": 0, "passing": 1, "returning": 2, "completed": 3}
    if any(phase not in phase_order for phase in phases) or any(phase_order[b] < phase_order[a] for a, b in zip(phases, phases[1:])):
        return [], "native manoeuvre phases moved backwards or contain failure"
    stage_keys = ("laneChangeStartFrameId", "laneChangeEndFrameId", "passFrameId", "returnStartFrameId")
    stage_frames = [final.get(key) for key in stage_keys]
    if (any(type(value) is not int for value in stage_frames)
            or not start_frame < stage_frames[0] <= stage_frames[1] <= stage_frames[2] < stage_frames[3] <= end_frame
            or stage_frames[1]-stage_frames[0] < 2 or end_frame-stage_frames[3] < 2):
        return [], "native lane-change/pass/return frame order is incomplete"
    by_frame = {_frame_number(frame): row for frame, row in observed}
    if by_frame[stage_frames[1]]["phase"] != "passing" or by_frame[stage_frames[2]]["phase"] != "returning":
        return [], "native pass/return stage differs from observer phase"
    for number in range(stage_frames[1]-2, stage_frames[1]+1):
        sample = by_frame[number]
        if sample["lane"] != target or not sample["centred"]:
            return [], "target lane lacks three native stable frames"
    if by_frame[stage_frames[1]]["targetStableFrames"] < 3 or not any(abs(row["lateralDisplacementM"]) > .1 for _, row in observed):
        return [], "native lateral movement was not observed"
    if by_frame[stage_frames[2]]["netGapM"] < rule["overtaking"]["completionGapM"]:
        return [], "native target passing gap does not meet frozen rule"
    for number in range(end_frame-2, end_frame+1):
        sample = by_frame[number]
        if sample["lane"] != origin or not sample["centred"] or sample["netGapM"] < rule["overtaking"]["completionGapM"]:
            return [], "origin lane lacks three stable safe-gap return frames"
    if final["returnStableFrames"] != 3:
        return [], "native return stability count differs"
    if _event_value(end, "startFrameId") != start_frame or any(_event_value(end, key) != final.get(key) for key in stage_keys[:3]):
        return [], "completion event differs from native stage frames"
    return observed, None


def _compute(rule: Mapping[str, Any], check: EvidenceCheck) -> tuple[Any, list[dict[str, Any]], list[dict[str, Any]], str | None]:
    metric = rule.get("metric")
    run_id = check.run_id
    if not check.valid or run_id is None:
        return None, [], [], "; ".join(check.errors) or "evidence is invalid"
    frames, events = check.frames, check.events
    frame_by_id = {_frame_number(row): row for row in frames}
    if metric == "collision-count":
        candidates = [e for e in events if _event_kind(e) in {"collision", "collision-event", "carla-collision"}]
        if rule.get("actorId") is not None and any((_event_value(e, "actorId") or _event_value(e, "vutId")) is None for e in candidates):
            return None, [], [], "collision event is missing actorId"
        matches = [e for e in candidates if _event_matches(e, {"collision", "collision-event", "carla-collision"}, rule)]
        if matches:
            return len(matches), [], [_event_ref(run_id, e) for e in matches], None
        refs, error = _negative_event_coverage(rule, check)
        return (None, [], [], error) if error else (0, refs, [], None)
    if metric == "red-light-violations":
        kinds = {"red-light-violation", "red_light_violation", "traffic-light-violation", "ran-red"}
        candidates = [e for e in events if _event_kind(e) in kinds]
        if rule.get("actorId") is not None and any((_event_value(e, "actorId") or _event_value(e, "vutId")) is None for e in candidates):
            return None, [], [], "red-light event is missing actorId"
        matches = [e for e in candidates if _event_matches(e, kinds, rule)]
        if matches:
            return len(matches), [], [_event_ref(run_id, e) for e in matches], None
        refs, error = _negative_event_coverage(rule, check, red_light=True)
        return (None, [], [], error) if error else (0, refs, [], None)
    if metric == "stop-before-line":
        kinds = {"stop-before-line", "stop_before_line", "stop-at-line"}
        candidates = [e for e in events if _event_kind(e) in kinds]
        if rule.get("actorId") is not None and any((_event_value(e, "actorId") or _event_value(e, "vutId")) is None for e in candidates):
            return None, [], [], "stop-before-line event is missing actorId"
        matches = [e for e in candidates if _event_matches(e, kinds, rule)]
        values = []
        for event in matches:
            distance = _event_value(event, "distanceM")
            if distance is None:
                distance = _event_value(event, "distanceToLineM")
            if distance is None:
                distance = _event_value(event, "distance")
            values.append((_number(distance), event))
        values = [(value, event) for value, event in values if value is not None]
        if not values:
            return None, [], [], "no stop-before-line distance evidence"
        value, event = min(values, key=lambda item: item[0])
        return value, [], [_event_ref(run_id, event)], None
    if metric == "minimum-gap":
        target_id = _text(rule.get("targetId"))
        actor_id = _text(rule.get("actorId"))
        if not actor_id or not target_id:
            return None, [], [], "minimum-gap requires actorId and targetId"
        values: list[tuple[float, Mapping[str, Any]]] = []
        for frame in frames:
            first, second = _actor_state(frame, actor_id), _actor_state(frame, target_id)
            p1, p2 = _position(first) if first else None, _position(second) if second else None
            if p1 is not None and p2 is not None:
                values.append((math.hypot(p1[0] - p2[0], p1[1] - p2[1]), frame))
        if not values:
            return None, [], [], "no same-frame positions for minimum-gap actors"
        value, frame = min(values, key=lambda item: item[0])
        return value, [_ref(run_id, frame)], [], None
    if metric == "maximum-deceleration":
        actor_id = _text(rule.get("actorId"))
        if not actor_id:
            return None, [], [], "maximum-deceleration requires actorId"
        values: list[tuple[float, Mapping[str, Any]]] = []
        previous_speed: float | None = None
        previous_time: float | None = None
        for frame in frames:
            state = _actor_state(frame, actor_id)
            if state is None:
                continue
            explicit = next((_number(state.get(key)) for key in ("accelerationMps2", "longitudinalAccelerationMps2", "longitudinalAcceleration", "accelMps2", "accel") if _number(state.get(key)) is not None), None)
            speed, stamp = _speed(state), _frame_time(frame)
            acceleration = explicit
            if acceleration is None and speed is not None and previous_speed is not None and stamp is not None and previous_time is not None and stamp > previous_time:
                acceleration = (speed - previous_speed) / (stamp - previous_time)
            if acceleration is not None:
                values.append((max(0.0, -acceleration), frame))
            if speed is not None:
                previous_speed, previous_time = speed, stamp
        if not values:
            return None, [], [], "no longitudinal acceleration evidence"
        value, frame = max(values, key=lambda item: item[0])
        return value, [_ref(run_id, frame)], [], None
    if metric == "overtaking-time":
        actor_id, target_id = _text(rule.get("actorId")), _text(rule.get("targetId"))
        roundtrip = isinstance(rule.get("overtaking"), Mapping) and rule["overtaking"].get("returnToOriginLane") is True
        starts, completes = [], []
        failures = []
        for event in events:
            event_actor = _event_value(event, "actorId") or _event_value(event, "vutId")
            event_target = _event_value(event, "targetId")
            if actor_id and (event_actor is None or str(event_actor) != actor_id):
                continue
            if target_id and (event_target is None or str(event_target) != target_id):
                continue
            kind = _event_kind(event)
            if roundtrip:
                if _event_value(event, "ruleId") != rule.get("id") or _event_value(event, "proof") != "native-overtaking-roundtrip/1":
                    continue
                if kind in {"overtaking-aborted", "overtaking-abandoned", "overtaking-invalid"}:
                    failures.append(event)
            if kind in {"overtaking-start", "overtaking_start", "overtake-start", "overtake_start"}:
                starts.append(event)
            elif kind in {"overtaking-complete", "overtaking_complete", "overtake-complete", "overtake_complete"}:
                completes.append(event)
        if roundtrip and failures and starts:
            failure = failures[0]
            duration = _number(_event_value(failure, "durationS"))
            if len(starts) != 1 or len(failures) != 1 or completes:
                return None, [], [], "ambiguous native overtaking terminal events"
            observed, error = _roundtrip_interval(rule, check, starts[0], failure, failed=True)
            if error:
                return None, [], [], error
            if duration is None or duration < 0 or not math.isclose(duration, _frame_time(failure)-_frame_time(starts[0]), abs_tol=1e-6, rel_tol=0):
                return None, [], [], "overtaking failure has no measured duration"
            return duration, [_ref(run_id, frame) for frame, _ in observed], [_event_ref(run_id, starts[0]), _event_ref(run_id, failure)], None
        if not starts or not completes:
            return None, [], [], "overtaking start and completion events are required"
        start, end = starts[0], completes[0]
        if roundtrip:
            if len(starts) != 1 or len(completes) != 1 or failures:
                return None, [], [], "ambiguous native overtaking terminal events"
            if _event_value(end, "returnCompleted") is not True or _event_value(end, "stableFrames") != 3:
                return None, [], [], "native stable return-to-origin-lane proof is required"
            observed, error = _roundtrip_interval(rule, check, start, end)
            if error:
                return None, [], [], error
        start_time = _number(_event_value(start, "simulationTime"))
        end_time = _number(_event_value(end, "simulationTime"))
        duration = _number(_event_value(end, "durationS"))
        if duration is None:
            duration = _number(_event_value(end, "duration"))
        if duration is None and start_time is not None and end_time is not None:
            duration = end_time - start_time
        if duration is None or duration < 0:
            return None, [], [], "overtaking events have no valid duration"
        if roundtrip and not math.isclose(duration, end_time-start_time, abs_tol=1e-6, rel_tol=0):
            return None, [], [], "overtaking duration differs from native interval"
        return duration, [_ref(run_id, frame) for frame, _ in observed] if roundtrip else [], [_event_ref(run_id, start), _event_ref(run_id, end)], None
    return None, [], [], f"unsupported metric: {metric!r}"


def evaluate_scene_script(script: Mapping[str, Any], evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Evaluate all rules in one script against one immutable Run evidence.

    The function is deterministic and side-effect free.  ``verdict=blocked``
    means identity/clock/schema validation failed; ``inconclusive`` means the
    envelope is valid but an individual rule lacks the required observation.
    """

    check = validate_run_evidence(evidence)
    rules = script.get("evaluations") if isinstance(script, Mapping) else None
    script_errors: list[str] = []
    if not isinstance(script, Mapping) or script.get("schemaVersion") != SCRIPT_SCHEMA:
        script_errors.append("script schemaVersion must be aw-hil.scene-script/1")
    if not isinstance(rules, Sequence) or isinstance(rules, (str, bytes, bytearray)):
        script_errors.append("script evaluations must be a list")
        rules = []
    elif not rules:
        script_errors.append("script evaluations cannot be empty")
    metrics: list[dict[str, Any]] = []
    for rule in rules:
        if not isinstance(rule, Mapping):
            script_errors.append("evaluation rule must be an object")
            metrics.append(_unavailable({}, "evaluation rule must be an object"))
            continue
        if not _text(rule.get("id")):
            script_errors.append("evaluation rule id is required")
        if not isinstance(rule.get("required"), bool):
            script_errors.append(f"evaluation rule {rule.get('id')!r} required must be boolean")
        if rule.get("metric") not in METRICS:
            script_errors.append(f"unsupported metric: {rule.get('metric')!r}")
            metrics.append(_unavailable(rule, f"unsupported metric: {rule.get('metric')!r}", run_id=check.run_id))
            continue
        if not _is_number(rule.get("threshold")) or rule.get("comparison") not in {"at-least", "at-most"}:
            metrics.append(_unavailable(rule, "threshold and comparison are required", run_id=check.run_id))
            continue
        actual, frame_refs, event_refs, reason = _compute(rule, check)
        item = {"id": rule.get("id"), "metric": rule.get("metric"), "required": rule.get("required") is True,
                "comparison": rule.get("comparison"), "threshold": rule.get("threshold"), "actual": actual,
                "passed": None if actual is None else (actual >= rule["threshold"] if rule["comparison"] == "at-least" else actual <= rule["threshold"]),
                "status": "available" if actual is not None and reason is None else "unavailable",
                "reason": reason, "sourceFrameRefs": frame_refs, "sourceEventRefs": event_refs}
        if check.run_id:
            item["runId"] = check.run_id
        if (rule.get("metric") == "overtaking-time" and isinstance(rule.get("overtaking"), Mapping)
                and rule["overtaking"].get("returnToOriginLane") is True):
            failures = [event for event in check.events
                if _event_value(event, "ruleId") == rule.get("id")
                and _event_value(event, "actorId") == rule.get("actorId")
                and _event_value(event, "targetId") == rule.get("targetId")
                and _event_value(event, "proof") == "native-overtaking-roundtrip/1"
                and _event_kind(event) in {"overtaking-aborted", "overtaking-abandoned", "overtaking-invalid"}]
            if failures and actual is not None:
                item.update(passed=False, outcome=_event_kind(failures[0]),
                            reason=_event_value(failures[0], "reason") or "candidate did not complete overtaking")
            elif actual is not None:
                item["outcome"] = "completed-and-returned"
        metrics.append(item)
    errors = tuple(dict.fromkeys([*script_errors, *check.errors]))
    blocked = bool(errors)
    if blocked:
        for item in metrics:
            item.update(actual=None, passed=None, status="unavailable", reason="; ".join(errors), sourceFrameRefs=[], sourceEventRefs=[])
    required = [item for item in metrics if item["required"]]
    if blocked:
        verdict = "blocked"
    elif any(item["passed"] is False for item in required):
        verdict = "failed"
    elif any(item["status"] != "available" for item in required):
        verdict = "inconclusive"
    elif any(item["passed"] is False for item in metrics):
        verdict = "failed"
    elif any(item["status"] != "available" for item in metrics):
        verdict = "inconclusive"
    else:
        verdict = "passed"
    return {"schemaVersion": EVALUATION_SCHEMA, "runId": check.run_id, "verdict": verdict,
            "status": "blocked" if blocked else "complete" if all(item["status"] == "available" for item in metrics) else "incomplete",
            "errors": list(errors), "evidence": {"frameCount": len(check.frames), "eventCount": len(check.events),
                                                   "framesValid": not any("frame" in error or "simulation time" in error for error in check.errors),
                                                   "eventsValid": not any("event" in error for error in check.errors)},
            "metrics": metrics}
