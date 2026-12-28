"""Versioned event diagnostics and reproducible, plan-bound native OBB evidence.

A callback queue is never a native watermark. Continuous complete native
geometry plus clean event diagnostics can prove zero observed safety contacts;
callbacks, overlaps, loss and inconsistent sources retain their own evidence.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math

VERSION = "aw-hil.safety-observation-receipt/1"
EVENT_VERSION = "aw-hil.safety-event/1"
MAX_ROWS = 128


def _need(condition, reason):
    if not condition:
        raise ValueError("safety observation: " + reason)


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value <= 2**53 - 1


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate_safety_event(event, *, source_id=None):
    _need(type(event) is dict and event.get("contractVersion") == EVENT_VERSION, "event contract")
    _need(_integer(event.get("frameId")) and _finite(event.get("simTimeSec")), "event native clock")
    _need(_finite(event.get("nativeTimestampSec")), "event native timestamp missing")
    _need(type(event.get("sourceId")) is str and 0 < len(event["sourceId"]) <= 128, "event source")
    _need(source_id is None or event["sourceId"] == source_id, "event source differs")
    _need(_integer(event.get("sequence"), 1) and event.get("sequenceKind") == "callback-receive-order", "event receive sequence")
    _need(event.get("completeness") == "observed", "observed event does not prove source completeness")
    _need(type(event.get("actorId")) is str and type(event.get("otherActorId")) is str, "event actors")
    impulse = event.get("impulse")
    _need(type(impulse) is dict and set(impulse) == {"x", "y", "z"} and all(_finite(v) for v in impulse.values()), "event impulse")
    if "channelDelivery" in event:
        _validate_channel_delivery(event)
    return deepcopy(event)


def native_safety_event(event):
    """The received native payload, excluding transport diagnostics."""
    return {key: deepcopy(value) for key, value in event.items() if key != "channelDelivery"}


def validate_event_delivery_policy(value):
    fields = {"contractVersion", "graceFrames", "beyondGrace", "identicalDuplicates",
              "conflictingDuplicates", "droppedEvents"}
    _need(type(value) is dict and set(value) == fields
          and value["contractVersion"] == "aw-hil.safety-event-delivery/1", "event delivery policy fields")
    _need(type(value["graceFrames"]) is int and 1 <= value["graceFrames"] <= 60
          and value["beyondGrace"] == "fail-and-insufficient"
          and value["identicalDuplicates"] == "deduplicate"
          and value["conflictingDuplicates"] == "insufficient"
          and value["droppedEvents"] == "insufficient", "event delivery policy semantics")
    return deepcopy(value)


def _validate_channel_delivery(event):
    channel = event["channelDelivery"]
    fields = {"channelEventId", "ingressFrameId", "receivedAtFrameId", "delayFrames", "graceFrames",
              "withinGrace", "payloadSha256", "rawEvent", "disposition"}
    _need(type(channel) is dict and fields <= set(channel)
          and not set(channel) - fields - {"conflictingPayload"}, "event channel fields")
    raw = channel["rawEvent"]
    _need(type(raw) is dict and "channelDelivery" not in raw
          and _canonical_sha(raw) == _canonical_sha(native_safety_event(event)), "channel changed native payload")
    validate_safety_event(raw)
    _need(channel["channelEventId"] == event["sourceId"] + ":" + str(event["sequence"])
          and all(_integer(channel[key]) for key in ("ingressFrameId", "receivedAtFrameId", "delayFrames"))
          and type(channel["graceFrames"]) is int and 1 <= channel["graceFrames"] <= 60,
          "event channel identity/clock")
    lag = max(0, channel["receivedAtFrameId"] - event["frameId"])
    _need(channel["delayFrames"] == lag and type(channel["withinGrace"]) is bool
          and channel["withinGrace"] is (lag <= channel["graceFrames"])
          and channel["payloadSha256"] == _canonical_sha(raw), "event channel hash/grace")
    _need(channel["disposition"] in {"delivered", "late", "duplicate", "conflicting-duplicate", "dropped", "pending"},
          "event channel disposition")
    conflict = channel.get("conflictingPayload")
    _need((conflict is not None) is (channel["disposition"] == "conflicting-duplicate"), "event channel conflict label")
    if conflict is not None:
        _need(type(conflict) is dict and set(conflict) == {"source", "event"}
              and conflict["source"] == "channel-conflict" and type(conflict["event"]) is dict
              and "channelDelivery" not in conflict["event"] and conflict["event"] != raw,
              "conflicting channel copy provenance")
        validate_safety_event(conflict["event"], source_id=event["sourceId"])
        _need(conflict["event"]["sequence"] == event["sequence"], "conflicting channel identity")


def event_delivery_anomaly_status(anomaly, policy):
    """Classify transport evidence without promoting dropped/corrupted copies."""
    validate_event_delivery_policy(policy)
    kind, event = anomaly.get("kind"), anomaly.get("event")
    if kind not in {"late", "duplicate"} or event is None:
        return kind or "invalid"
    try:
        validate_safety_event(event, source_id=anomaly["sourceId"])
        channel = event["channelDelivery"]
        _need(channel["graceFrames"] == policy["graceFrames"]
              and channel["receivedAtFrameId"] == anomaly["receivedAtFrameId"]
              and event["frameId"] == anomaly["eventFrameId"]
              and event["sequence"] == anomaly["sequence"], "channel differs from anomaly/policy")
        if channel["disposition"] == "pending": return "pending"
        if kind == "duplicate":
            if channel["disposition"] == "conflicting-duplicate": return "conflicting-duplicate"
            if (channel["disposition"] == "duplicate"
                    and anomaly.get("reason") == "channel-identical-duplicate-deduplicated"):
                return "identical-duplicate"
            return "conflicting-duplicate"
        _need(channel["disposition"] == "late", "late event channel disposition")
        return "late-within-grace" if channel["withinGrace"] else "late-beyond-grace"
    except (ValueError, KeyError, TypeError, OverflowError):
        return "invalid"


def validate_safety_receipt(receipt, frame, events):
    """Validate exact identity/counts and reject fabricated native completion.

    ``frame`` may be a ground-truth row or an exam frame. Legacy archives without
    this versioned field remain readable; they never acquire completeness.
    """
    fields = {"contractVersion", "runId", "vehicleId", "frameId", "simTimeSec", "expectedSources", "sources",
              "receivedCount", "missingSources", "complete", "anomalies", "droppedCount", "diagnosticOverflowCount"}
    _need(type(receipt) is dict and set(receipt) == fields and receipt["contractVersion"] == VERSION, "receipt contract/fields")
    for key in ("runId", "vehicleId", "frameId", "simTimeSec"):
        _need(receipt[key] == frame.get(key), "receipt " + key + " differs from exact frame")
    _need(_integer(receipt["frameId"]) and _finite(receipt["simTimeSec"]), "receipt clock")
    expected, sources = receipt["expectedSources"], receipt["sources"]
    _need(type(expected) is list and 0 < len(expected) <= MAX_ROWS
          and all(type(v) is str and 0 < len(v) <= 128 for v in expected)
          and len(set(expected)) == len(expected), "expected source identities")
    _need(type(sources) is list and len(sources) == len(expected), "source receipt set")
    _need(type(events) is list and len(events) <= MAX_ROWS, "bounded events")
    counts, seen = {}, set()
    for event in events:
        validate_safety_event(event)
        _need(event["frameId"] == receipt["frameId"] and event["simTimeSec"] == receipt["simTimeSec"], "event frame differs")
        _need(event["sourceId"] in expected and (event["sourceId"], event["sequence"]) not in seen, "duplicate/unexpected event sequence")
        seen.add((event["sourceId"], event["sequence"]))
        counts[event["sourceId"]] = counts.get(event["sourceId"], 0) + 1
    missing, identities = [], []
    for source in sources:
        _need(type(source) is dict and set(source) == {"sourceId", "kind", "sensorId", "sourceClass", "receivedCount",
            "sequenceThrough", "drainedThroughFrameId", "complete", "reason", "completionProof"}, "source receipt fields")
        identity = source["sourceId"]; identities.append(identity)
        _need(identity in expected and source["kind"] == "collision" and source["sourceClass"] in {"carla-event-only", "fixture"}, "source class")
        _need(source["sensorId"] is None or _integer(source["sensorId"], 1), "sensor identity")
        _need(_integer(source["receivedCount"]) and source["receivedCount"] == counts.get(identity, 0), "source event count differs")
        _need(_integer(source["sequenceThrough"]) and all(e["sequence"] <= source["sequenceThrough"] for e in events if e["sourceId"] == identity), "source receive watermark")
        _need(type(source["complete"]) is bool, "source completeness type")
        if source["complete"]:
            proof = source["completionProof"]
            _need(source["sourceClass"] == "fixture" and type(proof) is dict
                  and proof == {"kind": "fixture-watermark", "frameId": receipt["frameId"], "receivedCount": source["receivedCount"]},
                  "native callback API cannot claim an unimplemented completion proof")
            _need(source["drainedThroughFrameId"] == receipt["frameId"] and source["reason"] is None, "fixture completion differs")
        else:
            missing.append(identity)
            _need(source["completionProof"] is None and source["drainedThroughFrameId"] is None
                  and type(source["reason"]) is str and source["reason"], "incomplete source needs reason and no watermark")
    _need(set(identities) == set(expected) and len(set(identities)) == len(expected), "unique expected source receipts")
    _need(receipt["receivedCount"] == len(events) and _integer(receipt["receivedCount"]), "total received count differs")
    _need(receipt["missingSources"] == missing, "missing-source list differs")
    _need(_integer(receipt["droppedCount"]) and _integer(receipt["diagnosticOverflowCount"]), "loss counters")
    anomalies = receipt["anomalies"]
    _need(type(anomalies) is list and len(anomalies) <= MAX_ROWS, "bounded anomaly records")
    for anomaly in anomalies:
        _need(type(anomaly) is dict and set(anomaly) == {"kind", "sourceId", "eventFrameId", "receivedAtFrameId", "sequence", "reason", "event"}, "anomaly fields")
        _need(anomaly["kind"] in {"late", "duplicate", "invalid", "overflow", "missing"}
              and anomaly["sourceId"] in expected and _integer(anomaly["receivedAtFrameId"])
              and (anomaly["eventFrameId"] is None or _integer(anomaly["eventFrameId"]))
              and _integer(anomaly["sequence"]) and type(anomaly["reason"]) is str and anomaly["reason"], "anomaly identity")
        if anomaly["event"] is not None:
            validate_safety_event(anomaly["event"], source_id=anomaly["sourceId"])
            _need(anomaly["eventFrameId"] == anomaly["event"]["frameId"]
                  and anomaly["sequence"] == anomaly["event"]["sequence"]
                  and anomaly["event"]["sequence"] <= next(s["sequenceThrough"] for s in sources if s["sourceId"] == anomaly["sourceId"]), "anomaly event identity/sequence")
    complete = not missing and not receipt["droppedCount"] and not receipt["diagnosticOverflowCount"] and not anomalies
    _need(type(receipt["complete"]) is bool and receipt["complete"] == complete, "receipt complete disagrees with sources/loss")
    return deepcopy(receipt)


def collision_receipt_complete(receipt, frame, events, *, allow_fixture=False):
    """Formal consumers reject fixture provenance even when fixture protocol is complete."""
    try:
        checked = validate_safety_receipt(receipt, frame, events)
    except (ValueError, KeyError, TypeError):
        return False
    return checked["complete"] and (allow_fixture or all(s["sourceClass"] != "fixture" for s in checked["sources"]))


def validate_safety_terminal(value, run_id, vehicle_id):
    fields = {"contractVersion", "runId", "vehicleId", "sourceId", "lastCollectedFrameId", "sequenceThrough",
              "droppedCount", "diagnosticOverflowCount", "pendingAnomalies", "complete", "reason"}
    _need(type(value) is dict and set(value) == fields and value["contractVersion"] == "aw-hil.safety-observation-terminal/1", "terminal receipt contract")
    _need(value["runId"] == run_id and value["vehicleId"] == vehicle_id, "terminal identity differs")
    _need(type(value["sourceId"]) is str and 0 < len(value["sourceId"]) <= 128
          and type(value["lastCollectedFrameId"]) is int and -1 <= value["lastCollectedFrameId"] <= 2**53-1
          and _integer(value["sequenceThrough"]) and _integer(value["droppedCount"])
          and _integer(value["diagnosticOverflowCount"]) and value["complete"] is False
          and value["reason"] == "native-collision-frame-watermark-unavailable", "terminal metadata")
    _need(type(value["pendingAnomalies"]) is list and len(value["pendingAnomalies"]) <= MAX_ROWS, "bounded terminal anomalies")
    for anomaly in value["pendingAnomalies"]:
        _need(type(anomaly) is dict and set(anomaly) == {"kind", "sourceId", "eventFrameId", "receivedAtFrameId", "sequence", "reason", "event"}
              and anomaly["kind"] in {"late", "duplicate", "invalid", "overflow", "missing"}
              and anomaly["sourceId"] == value["sourceId"] and _integer(anomaly["sequence"])
              and anomaly["sequence"] <= value["sequenceThrough"] and _integer(anomaly["receivedAtFrameId"])
              and (anomaly["eventFrameId"] is None or _integer(anomaly["eventFrameId"]))
              and type(anomaly["reason"]) is str and anomaly["reason"], "terminal anomaly metadata")
        if anomaly["event"] is not None:
            validate_safety_event(anomaly["event"], source_id=value["sourceId"])
            _need(anomaly["eventFrameId"] == anomaly["event"]["frameId"] and anomaly["sequence"] == anomaly["event"]["sequence"], "terminal anomaly event identity")
    return deepcopy(value)


def validate_safety_continuity(previous, current):
    """Exact-source continuity is necessary, never sufficient for completeness."""
    old = previous.get("coverage", {}).get("collision", {}).get("receipt")
    new = current.get("coverage", {}).get("collision", {}).get("receipt")
    if old is None and new is None:
        return
    _need(old is not None and new is not None, "versioned receipt cannot disappear mid-Run")
    _need(old["expectedSources"] == new["expectedSources"], "expected safety sources changed mid-Run")
    sources = {source["sourceId"]: source for source in old["sources"]}
    for source in new["sources"]:
        before = sources[source["sourceId"]]
        _need(source["sensorId"] == before["sensorId"] and source["sourceClass"] == before["sourceClass"], "source identity/provenance changed")
        _need(source["sequenceThrough"] >= before["sequenceThrough"], "source receive sequence moved backwards")
    _need(new["droppedCount"] >= old["droppedCount"] and new["diagnosticOverflowCount"] >= old["diagnosticOverflowCount"], "cumulative losses moved backwards")


# Additive gap-2 contract. Version 1 receipts above remain unchanged.
SAFETY_OBSERVATION_VERSION = "aw-hil.safety-observation/2"
GEOMETRY_VERSION = "aw-hil.native-obb/1"
GEOMETRY_OVERLAP_VERSION = "aw-hil.native-obb-overlap/1"
SAFETY_PLAN_VERSION = "aw-hil.safety-plan/2"
DETERMINISM_VERSION = "aw-hil.determinism/2"


def _canonical_sha(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                     allow_nan=False).encode("utf8")
    return hashlib.sha256(raw).hexdigest()


def validate_safety_plan(value, *, scene_actors=None, tested_vehicle_ids=None):
    """Validate the frozen dual-path safety plan without reading the world.

    This is additive to receipt/1 and observation/2.  A plan binds every
    evaluator-only source and every OBB pair; callers must persist its SHA and
    compare it on every frame.
    """
    fields = {"contractVersion", "roster", "expectedSources", "geometry"}
    _need(type(value) is dict and fields <= set(value) and not set(value)-fields-{"eventDelivery"}
          and value["contractVersion"] == SAFETY_PLAN_VERSION,
          "safety plan contract")
    if "eventDelivery" in value: validate_event_delivery_policy(value["eventDelivery"])
    expected = value["expectedSources"]
    _need(type(expected) is list and 1 <= len(expected) <= MAX_ROWS, "safety plan sources")
    roster = value["roster"]
    _need(type(roster) is list and 1 <= len(roster) <= MAX_ROWS, "safety plan participant roster")
    participants = {}
    for row in roster:
        _need(type(row) is dict and set(row) == {"participantId", "role", "kind", "collisionSourceId", "trafficLightSourceId", "scriptTriggerIds"},
              "safety roster fields")
        _need(type(row["participantId"]) is str and row["participantId"] and row["participantId"] not in participants
              and type(row["role"]) is str and type(row["kind"]) is str, "safety roster identity")
        _need(type(row["scriptTriggerIds"]) is list and len(set(row["scriptTriggerIds"])) == len(row["scriptTriggerIds"])
              and all(type(item) is str and item for item in row["scriptTriggerIds"]), "safety trigger roster")
        participants[row["participantId"]] = row
    identities = set()
    classes = {"collision": "carla-event-only", "traffic-light": "native-traffic-light-state", "script-trigger": "native-script-trigger"}
    for source in expected:
        _need(type(source) is dict and {"sourceId", "kind", "participantId", "sourceClass"} <= set(source)
              and set(source) - {"sourceId", "kind", "participantId", "sourceClass", "sensorBlueprintId", "eventId"} == set(),
              "safety plan source fields")
        _need(all(type(source[key]) is str and source[key] for key in ("sourceId", "participantId", "sourceClass")),
              "safety plan source identity")
        _need(source["kind"] in {"collision", "traffic-light", "script-trigger"}, "safety plan source kind")
        _need(source["sourceClass"] == classes[source["kind"]] and source["participantId"] in participants,
              "safety plan source provenance/participant")
        _need(source["sourceId"] not in identities, "duplicate safety plan source")
        identities.add(source["sourceId"])
        if "sensorBlueprintId" in source: _need(type(source["sensorBlueprintId"]) is str and source["sensorBlueprintId"], "sensor blueprint")
        if "eventId" in source: _need(type(source["eventId"]) is str and source["eventId"], "script event identity")
    declared = set()
    for row in roster:
        for key, kind in (("collisionSourceId", "collision"), ("trafficLightSourceId", "traffic-light")):
            identity = row[key]
            _need(identity is None or type(identity) is str and identity, "safety roster source")
            if identity is not None:
                matching = [item for item in expected if item["sourceId"] == identity and item["kind"] == kind
                            and item["participantId"] == row["participantId"]]
                _need(len(matching) == 1 and identity not in declared, "safety source differs from roster")
                declared.add(identity)
        for identity in row["scriptTriggerIds"]:
            matching = [item for item in expected if item["sourceId"] == identity and item["kind"] == "script-trigger"
                        and item["participantId"] == row["participantId"] and item.get("eventId")]
            _need(len(matching) == 1 and identity not in declared, "script source differs from roster")
            declared.add(identity)
    _need(declared == identities, "safety source roster coverage")
    collider_kinds = {"vehicle", "pedestrian", "cyclist", "obstacle"}
    for row in roster:
        _need((row["collisionSourceId"] is not None) is (row["kind"] in collider_kinds)
              and (row["trafficLightSourceId"] is not None) is (row["kind"] == "traffic-light"),
              "safety roster kind/source coverage")
    if scene_actors is not None:
        _need(type(scene_actors) is list and len(scene_actors) == len(roster), "safety/scene participant count")
        scene_by_id = {actor["id"]:actor for actor in scene_actors}
        _need(set(scene_by_id) == set(participants) and len(scene_by_id) == len(scene_actors)
              and all(scene_by_id[row["participantId"]].get("kind") == row["kind"]
                      and scene_by_id[row["participantId"]].get("role") == row["role"] for row in roster),
              "safety roster differs from frozen scene")
    geometry = value["geometry"]
    _need(type(geometry) is dict and set(geometry) == {"source", "metric", "inflationFactor", "overlapToleranceM", "expectedPairs"},
          "safety plan geometry fields")
    _need(geometry["source"] == "actor.bounding_box+snapshot.find" and geometry["metric"] == "oriented-bounding-box-overlap",
          "safety plan geometry source/metric")
    _need(_finite(geometry["inflationFactor"]) and 1 <= geometry["inflationFactor"] <= 10
          and _finite(geometry["overlapToleranceM"]) and 0 <= geometry["overlapToleranceM"] <= .01,
          "safety plan geometry tolerance")
    pairs = geometry["expectedPairs"]
    _need(type(pairs) is list and len(pairs) <= MAX_ROWS, "safety plan geometry pairs")
    pair_ids, actor_pairs = set(), set()
    for pair in pairs:
        _need(type(pair) is dict and set(pair) == {"sourceId", "egoActorId", "participantActorId"}, "safety plan pair fields")
        _need(all(type(pair[key]) is str and pair[key] for key in pair), "safety plan pair identity")
        _need(pair["egoActorId"] != pair["participantActorId"] and pair["sourceId"] not in pair_ids
              and pair["egoActorId"] in participants and pair["participantActorId"] in participants
              and (pair["egoActorId"], pair["participantActorId"]) not in actor_pairs,
              "safety plan pair binding")
        pair_ids.add(pair["sourceId"])
        actor_pairs.add((pair["egoActorId"], pair["participantActorId"]))
    if tested_vehicle_ids is not None:
        _need(type(tested_vehicle_ids) in (list,set) and len(set(tested_vehicle_ids)) == len(tested_vehicle_ids)
              and all(identity in participants and participants[identity]["kind"] == "vehicle" for identity in tested_vehicle_ids),
              "safety tested vehicle roster")
        expected_pairs = {(ego,other) for ego in tested_vehicle_ids for other,row in participants.items()
                          if other != ego and row["kind"] in collider_kinds}
        _need(actor_pairs == expected_pairs, "safety plan omits/unexpected collider pair")
    return deepcopy(value)


def safety_plan_sha256(value):
    return _canonical_sha(validate_safety_plan(value))


def _geometry_vec(value, field):
    _need(type(value) is dict and set(value) == {"x", "y", "z"}
          and all(_finite(value[key]) for key in ("x", "y", "z")), field)
    return tuple(float(value[key]) for key in ("x", "y", "z"))


def _geometry_rotation(rotation):
    pitch, yaw, roll = (math.radians(float(rotation[key])) for key in ("pitch", "yaw", "roll"))
    cp, sp, cy, sy, cr, sr = math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw), math.cos(roll), math.sin(roll)
    return ((cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr),
            (cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr),
            (sp, -cp * sr, cp * cr))


def _geometry_matmul(left, right):
    return tuple(tuple(sum(left[row][k] * right[k][col] for k in range(3))
                       for col in range(3)) for row in range(3))


def _geometry_matvec(matrix, vector):
    return tuple(sum(matrix[row][index] * vector[index] for index in range(3)) for row in range(3))


def _geometry_unit(vector):
    length = math.sqrt(sum(item * item for item in vector))
    _need(length > 1e-10 and math.isfinite(length), "degenerate OBB axis")
    return tuple(item / length for item in vector)


def native_obb(actor_id, snapshot_actor, bounding_box, *, frame_id, sim_time_sec, world_id):
    """Build an ENU OBB from one exact snapshot.find actor state."""
    _need(type(actor_id) is str and actor_id, "actor identity")
    _need(type(frame_id) is int and frame_id >= 0 and _finite(sim_time_sec), "geometry frame/time")
    _need(type(world_id) is str and world_id, "geometry world")
    transform = snapshot_actor.get_transform()
    location = _geometry_vec({axis: getattr(transform.location, axis) for axis in "xyz"}, "actor location")
    actor_rotation = _geometry_rotation({key: getattr(transform.rotation, key) for key in ("pitch", "yaw", "roll")})
    local = _geometry_vec({axis: getattr(bounding_box.location, axis) for axis in "xyz"}, "bbox local center")
    extent = _geometry_vec({axis: getattr(bounding_box.extent, axis) for axis in "xyz"}, "bbox extent")
    _need(all(value > 0 for value in extent), "bbox positive extent")
    box_rotation = _geometry_rotation({key: getattr(bounding_box.rotation, key) for key in ("pitch", "yaw", "roll")})
    center_native = tuple(a + b for a, b in zip(location, _geometry_matvec(actor_rotation, local)))
    total_rotation = _geometry_matmul(actor_rotation, box_rotation)
    axes = []
    for column in range(3):
        axis = _geometry_unit(tuple(total_rotation[row][column] for row in range(3)))
        axes.append({"x": axis[0], "y": -axis[1], "z": axis[2]})
    return {"schemaVersion": GEOMETRY_VERSION, "actorId": actor_id, "nativeActorId": snapshot_actor.id,
            "worldId": world_id, "frameId": frame_id, "simTimeSec": float(sim_time_sec),
            "source": "carla-native-snapshot.find",
            "center": {"x": center_native[0], "y": -center_native[1], "z": center_native[2]},
            "halfExtents": {"x": extent[0], "y": extent[1], "z": extent[2]}, "axes": axes}


def _geometry_dot(left, right):
    return sum(a * b for a, b in zip(left, right))


def _geometry_cross(left, right):
    return (left[1] * right[2] - left[2] * right[1],
            left[2] * right[0] - left[0] * right[2],
            left[0] * right[1] - left[1] * right[0])


def _geometry_obb(value):
    _need(type(value) is dict and value.get("schemaVersion") == GEOMETRY_VERSION, "OBB contract")
    center = _geometry_vec(value.get("center"), "OBB center")
    extents = _geometry_vec(value.get("halfExtents"), "OBB extents")
    _need(all(0 < item <= 1e5 for item in extents) and type(value.get("axes")) is list and len(value["axes"]) == 3, "OBB shape")
    axes = [_geometry_vec(axis, "OBB axis") for axis in value["axes"]]
    _need(all(math.isclose(_geometry_dot(axis, axis), 1., abs_tol=1e-7, rel_tol=0) for axis in axes)
          and all(abs(_geometry_dot(axes[i], axes[j])) <= 1e-7 for i in range(3) for j in range(i+1,3)),
          "OBB axes must be orthonormal")
    return center, extents, axes


def obb_overlap_3d(first, second, *, tolerance=1e-7):
    """3D separating-axis test; no world access or actor discovery."""
    _need(_finite(tolerance) and tolerance >= 0, "OBB tolerance")
    center_a, extent_a, axes_a = _geometry_obb(first)
    center_b, extent_b, axes_b = _geometry_obb(second)
    translation = tuple(center_b[i] - center_a[i] for i in range(3))
    candidates = [(axis, "first", index) for index, axis in enumerate(axes_a)]
    candidates += [(axis, "second", index) for index, axis in enumerate(axes_b)]
    for ai, left in enumerate(axes_a):
        for bi, right in enumerate(axes_b):
            cross = _geometry_cross(left, right)
            if sum(item * item for item in cross) > 1e-10:
                candidates.append((_geometry_unit(cross), "cross", ai * 3 + bi))
    minimum_overlap, separating = math.inf, None
    for axis, kind, index in candidates:
        radius_a = sum(extent_a[i] * abs(_geometry_dot(axis, axes_a[i])) for i in range(3))
        radius_b = sum(extent_b[i] * abs(_geometry_dot(axis, axes_b[i])) for i in range(3))
        overlap = radius_a + radius_b - abs(_geometry_dot(translation, axis))
        minimum_overlap = min(minimum_overlap, overlap)
        if overlap < -tolerance:
            separating = {"axis": dict(zip(("x", "y", "z"), axis)), "kind": kind, "index": index}
    overlap = separating is None
    return {"contractVersion": GEOMETRY_OVERLAP_VERSION, "overlap": overlap,
            "signedGapM": -minimum_overlap,
            "penetrationDepthM": max(0., minimum_overlap) if overlap else 0.,
            "separatingAxis": None if overlap else separating, "toleranceM": float(tolerance)}


def validate_geometry_observation(value, frame=None, *, plan=None):
    """Validate fixed-source geometry rows without inferring expected sources."""
    if type(value) is dict and "egoBox" in value:
        return validate_geometry_observation_v2(value, plan, frame)
    fields = {"contractVersion", "runId", "vehicleId", "frameId", "simTimeSec", "source",
              "complete", "bboxPolicy", "expectedPairs", "overlaps", "missingSources",
              "trafficLights", "scriptTriggers"}
    _need(type(value) is dict and set(value) <= fields | {"safetyPlanSha256"} and fields <= set(value) and value["contractVersion"] == SAFETY_OBSERVATION_VERSION,
          "geometry observation contract")
    if "safetyPlanSha256" in value:
        _need(type(value["safetyPlanSha256"]) is str and len(value["safetyPlanSha256"]) == 64,
              "geometry safety plan digest")
    for key in ("runId", "vehicleId"):
        _need(type(value[key]) is str and value[key], "geometry " + key)
    _need(_integer(value["frameId"]) and _finite(value["simTimeSec"]), "geometry observation clock")
    if frame is not None:
        _need(value["runId"] == frame.get("runId") and value["vehicleId"] == frame.get("vehicleId")
              and value["frameId"] == frame.get("frameId") and value["simTimeSec"] == frame.get("simTimeSec"),
              "geometry observation differs from frame")
    _need(value["source"] == "carla-native-snapshot.find" and type(value["complete"]) is bool, "geometry source/completeness")
    policy = value["bboxPolicy"]
    _need(type(policy) is dict and policy.get("kind") == "3d-obb-sat"
          and policy.get("coordinate") == "enu" and _finite(policy.get("toleranceM")), "bbox policy")
    expected = value["expectedPairs"]
    _need(type(expected) is list and len(expected) <= MAX_ROWS, "expected geometry pairs")
    expected_ids, observed_ids = set(), set()
    for pair in expected:
        _need(type(pair) is dict and set(pair) == {"sourceId", "egoActorId", "participantActorId"},
              "geometry expected pair")
        _need(all(type(pair[key]) is str and pair[key] for key in ("sourceId", "egoActorId", "participantActorId")),
              "geometry pair identity")
        _need(pair["egoActorId"] != pair["participantActorId"], "geometry self pair")
        _need(pair["sourceId"] not in expected_ids, "duplicate geometry source")
        expected_ids.add(pair["sourceId"])
    overlaps = value["overlaps"]
    _need(type(overlaps) is list and len(overlaps) <= MAX_ROWS, "geometry overlaps")
    for row in overlaps:
        _need(type(row) is dict and row.get("sourceId") in expected_ids
              and row.get("status") in {"overlap", "separated"}, "geometry overlap row")
        _need(row.get("frameId") == value["frameId"] and row.get("simTimeSec") == value["simTimeSec"]
              and row.get("source") == value["source"], "geometry overlap clock/source")
        _need(type(row.get("overlap")) is bool and _finite(row.get("signedGapM")), "geometry overlap values")
        _need(row["sourceId"] not in observed_ids and row["overlap"] is (row["status"] == "overlap"),
              "duplicate/inconsistent geometry result")
        observed_ids.add(row["sourceId"])
    missing = value["missingSources"]
    _need(type(missing) is list and len(set(missing)) == len(missing)
          and set(missing) <= expected_ids and set(missing) == expected_ids - observed_ids,
          "geometry missing sources")
    _need(value["complete"] is (not missing and len(observed_ids) == len(expected_ids)), "geometry completeness")
    _need(type(value["trafficLights"]) is dict and type(value["scriptTriggers"]) is dict,
          "geometry auxiliary source rosters")
    return deepcopy(value)


def _validate_geometry_box(value, frame_id, sim_time_sec, *, world_id=None, actor_id=None):
    fields = {"schemaVersion", "actorId", "nativeActorId", "worldId", "frameId", "simTimeSec", "source", "center", "halfExtents", "axes"}
    _need(type(value) is dict and set(value) == fields and value.get("schemaVersion") == GEOMETRY_VERSION, "geometry OBB box")
    _need(value["frameId"] == frame_id and value["simTimeSec"] == sim_time_sec
          and _integer(value["nativeActorId"], 1) and type(value["actorId"]) is str and value["actorId"]
          and type(value["worldId"]) is str and value["worldId"] and value["source"] == "carla-native-snapshot.find",
          "geometry OBB clock/source")
    _need((world_id is None or value["worldId"] == world_id) and (actor_id is None or value["actorId"] == actor_id), "geometry OBB world/actor")
    _geometry_obb(value)
    return value


def _geometry_sources(value, plan=None, *, callbacks_optional=False):
    sources = value["sources"]
    _need(type(sources) is list and len(sources) <= MAX_ROWS, "geometry source receipts")
    expected = plan["expectedSources"] if plan is not None else None
    seen, complete, native_ids, sensor_ids = set(), True, {}, set()
    for item in sources:
        fields = {"sourceId", "kind", "participantId", "sourceClass", "status", "frameId", "simTimeSec", "receivedCount", "reason", "observation"}
        _need(type(item) is dict and fields <= set(item) and not set(item)-fields-{"sequence", "completeness", "eventId", "sensorBlueprintId"}, "geometry source receipt fields")
        _need(type(item["sourceId"]) is str and item["sourceId"] and item["sourceId"] not in seen
              and type(item["participantId"]) is str and item["participantId"], "geometry duplicate/source identity")
        seen.add(item["sourceId"])
        classes = {"collision":"carla-event-only", "traffic-light":"native-traffic-light-state", "script-trigger":"native-script-trigger"}
        _need(item["kind"] in classes and item["sourceClass"] == classes[item["kind"]], "geometry source class")
        if expected is not None:
            match = [source for source in expected if source["sourceId"] == item["sourceId"]]
            _need(len(match) == 1 and all(item[key] == match[0][key] for key in ("kind", "participantId", "sourceClass")), "geometry frozen source differs")
            _need(all(item.get(key) == match[0].get(key) for key in ("eventId", "sensorBlueprintId")), "geometry frozen source metadata differs")
        _need(item["frameId"] == value["frameId"] and item["simTimeSec"] == value["simTimeSec"]
              and _integer(item["receivedCount"]) and item["status"] in {"observed", "unavailable"}, "geometry source clock/status")
        if "sequence" in item: _need(item["sequence"] == value["frameId"] and _integer(item["sequence"]), "geometry source sequence")
        if "completeness" in item: _need(item["completeness"] == ("observed" if item["status"] == "observed" else "missing"), "geometry source completeness")
        obs = item["observation"]
        _need(type(obs) is dict, "geometry source observation")
        if item["status"] == "unavailable":
            _need(type(item["reason"]) is str and item["reason"], "unavailable source needs reason")
            if item["kind"] != "collision" or not callbacks_optional:
                complete = False
            continue
        _need(item["reason"] is None, "observed source reason")
        if item["kind"] == "collision":
            _need({"sensorId", "nativeActorId", "callbackReceipt"} <= set(obs)
                  and _integer(obs["sensorId"], 1) and _integer(obs["nativeActorId"], 1), "collision source binding")
            _need(obs["sensorId"] not in sensor_ids, "collision sensor bound to multiple sources")
            sensor_ids.add(obs["sensorId"])
            callback = obs["callbackReceipt"]
            _need(type(callback) is dict, "callback receipt object")
            # Full per-participant receipts carry event content for independent
            # non-VUT checks. A source-only receipt is readable but incomplete.
            if callback.get("contractVersion") == VERSION:
                events = obs.get("events", [])
                exact = {"runId":value["runId"], "vehicleId":item["participantId"],
                         "frameId":value["frameId"], "simTimeSec":value["simTimeSec"]}
                checked = validate_safety_receipt(callback, exact, events)
                _need(item["receivedCount"] == checked["receivedCount"]
                      and len(checked["sources"]) == 1 and checked["sources"][0]["sensorId"] == obs["sensorId"], "callback count/sensor differs")
                _need(all(event["actorId"] == str(obs["nativeActorId"]) for event in events), "callback native actor differs")
                _need(all(source["sourceClass"] == "carla-event-only" for source in checked["sources"]), "callback native provenance")
            else:
                _need(callback.get("sensorId") == obs["sensorId"] and callback.get("sourceClass") == "carla-event-only"
                      and callback.get("receivedCount") == item["receivedCount"], "callback source differs")
                if not callbacks_optional: complete = False
        elif item["kind"] == "traffic-light":
            _need(set(obs) == {"nativeActorId", "state"} and _integer(obs["nativeActorId"], 1)
                  and obs["state"] in {"red", "yellow", "green", "off", "unknown"}
                  and item["receivedCount"] == 1, "native traffic light observation")
        else:
            _need({"eventId", "state", "trigger", "sampledAtFrameId"} <= set(obs)
                  and type(obs["eventId"]) is str and obs["eventId"]
                  and type(obs["state"]) is str and obs["state"] and type(obs["trigger"]) is dict
                  and obs["sampledAtFrameId"] == value["frameId"] and item["receivedCount"] == 1,
                  "native trigger receipt")
            if expected is not None:
                _need(obs["eventId"] == match[0].get("eventId"), "frozen trigger event differs")
        native = obs.get("nativeActorId")
        if native is not None:
            if item["participantId"] in native_ids: _need(native_ids[item["participantId"]] == native, "participant native identity differs across sources")
            native_ids[item["participantId"]] = native
    if expected is not None: _need(seen == {row["sourceId"] for row in expected}, "frozen source receipt coverage")
    return complete, native_ids


def validate_geometry_observation_v2(value, plan=None, frame=None):
    """Recompute archived raw OBB SAT; formal proof also binds frozen rosters.

    Without ``plan`` this validates readable structure and arithmetic only.
    Legacy observations without raw boxes never gain completeness by migration.
    """
    if plan is not None: plan = validate_safety_plan(plan)
    fields = {"contractVersion", "runId", "vehicleId", "worldId", "frameId", "simTimeSec", "source",
              "safetyPlanSha256", "egoBox", "sources", "complete", "bboxPolicy", "expectedPairs", "overlaps",
              "missingSources", "trafficLights", "scriptTriggers", "frameReceipt"}
    _need(type(value) is dict and set(value) == fields and value["contractVersion"] == SAFETY_OBSERVATION_VERSION, "v2 geometry observation fields")
    _need(all(type(value[key]) is str and value[key] for key in ("runId", "vehicleId", "worldId"))
          and _integer(value["frameId"]) and _finite(value["simTimeSec"]) and value["simTimeSec"] >= 0, "v2 geometry identity/clock")
    if frame is not None:
        _need(all(value[key] == frame.get(key) for key in ("runId", "vehicleId", "frameId", "simTimeSec"))
              and ("worldId" not in frame or value["worldId"] == frame["worldId"]), "v2 geometry differs from frame")
    _need(type(value["safetyPlanSha256"]) is str and len(value["safetyPlanSha256"]) == 64
          and all(c in "0123456789abcdef" for c in value["safetyPlanSha256"]), "safety plan digest")
    if plan is not None: _need(value["safetyPlanSha256"] == safety_plan_sha256(plan), "safety plan hash differs")
    _need(value["source"] == "carla-native-snapshot.find" and type(value["complete"]) is bool, "v2 geometry source")
    policy = value["bboxPolicy"]
    _need(type(policy) is dict and set(policy) == {"source", "metric", "inflationFactor", "overlapToleranceM"}
          and policy["source"] == "actor.bounding_box+snapshot.find" and policy["metric"] == "oriented-bounding-box-overlap"
          and _finite(policy["inflationFactor"]) and 1 <= policy["inflationFactor"] <= 10
          and _finite(policy["overlapToleranceM"]) and 0 <= policy["overlapToleranceM"] <= .01, "v2 geometry policy")
    expected = value["expectedPairs"]
    _need(type(expected) is list and len(expected) <= MAX_ROWS, "v2 expected pairs")
    if plan is not None:
        _need(policy == {key:item for key,item in plan["geometry"].items() if key != "expectedPairs"}, "v2 policy differs from frozen plan")
        _need(expected == [pair for pair in plan["geometry"]["expectedPairs"] if pair["egoActorId"] == value["vehicleId"]], "v2 expected pairs differ from frozen plan")
    expected_by_id, actor_pairs = {}, set()
    for pair in expected:
        _need(type(pair) is dict and set(pair) == {"sourceId", "egoActorId", "participantActorId"}
              and all(type(pair[key]) is str and pair[key] for key in pair)
              and pair["egoActorId"] == value["vehicleId"] and pair["egoActorId"] != pair["participantActorId"]
              and pair["sourceId"] not in expected_by_id and pair["participantActorId"] not in actor_pairs, "v2 pair identity/duplicate")
        expected_by_id[pair["sourceId"]] = pair; actor_pairs.add(pair["participantActorId"])
    ego = _validate_geometry_box(value["egoBox"], value["frameId"], value["simTimeSec"], world_id=value["worldId"], actor_id=value["vehicleId"])
    callbacks_optional = bool((plan or {}).get("eventDelivery"))
    if plan is None:
        synchronous_ids = [source.get("sourceId") for source in value["sources"] if source.get("kind") != "collision"]
        callbacks_optional = value["frameReceipt"].get("expectedSources") == synchronous_ids+[pair["sourceId"] for pair in expected]
    sources_complete, native_ids = _geometry_sources(value, plan, callbacks_optional=callbacks_optional)
    if value["vehicleId"] in native_ids: _need(ego["nativeActorId"] == native_ids[value["vehicleId"]], "ego OBB/source native identity differs")
    overlaps, observed, boxes = value["overlaps"], set(), {ego["actorId"]:ego}
    _need(type(overlaps) is list and len(overlaps) <= MAX_ROWS, "v2 overlap rows")
    for row in overlaps:
        fields = {"sourceId", "egoActorId", "participantActorId", "frameId", "simTimeSec", "egoBox", "participantBox",
                  "overlap", "status", "signedGapM", "penetrationDepthM", "separatingAxis", "source"}
        _need(type(row) is dict and set(row) == fields and row["sourceId"] in expected_by_id and row["sourceId"] not in observed, "v2 overlap fields/duplicate")
        pair = expected_by_id[row["sourceId"]]
        _need(all(row[key] == pair[key] for key in ("egoActorId", "participantActorId"))
              and row["frameId"] == value["frameId"] and row["simTimeSec"] == value["simTimeSec"] and row["source"] == value["source"], "v2 overlap clock/source")
        _need(row["egoBox"] == ego, "pair ego OBB differs from frame ego box")
        other = _validate_geometry_box(row["participantBox"], value["frameId"], value["simTimeSec"], world_id=value["worldId"], actor_id=pair["participantActorId"])
        if other["actorId"] in boxes: _need(boxes[other["actorId"]] == other, "participant box differs across pairs")
        boxes[other["actorId"]] = other
        if other["actorId"] in native_ids: _need(other["nativeActorId"] == native_ids[other["actorId"]], "participant OBB/source native identity differs")
        _need(other["nativeActorId"] != ego["nativeActorId"], "distinct actors share native identity")
        scaled = []
        for raw in (ego, other):
            copy = deepcopy(raw);copy["halfExtents"] = {key:item*policy["inflationFactor"] for key,item in raw["halfExtents"].items()};scaled.append(copy)
        result = obb_overlap_3d(*scaled, tolerance=policy["overlapToleranceM"])
        _need(type(row["overlap"]) is bool and row["overlap"] == result["overlap"] and row["status"] == ("overlap" if result["overlap"] else "separated")
              and all(_finite(row[key]) and math.isclose(row[key],result[key],abs_tol=1e-7,rel_tol=0) for key in ("signedGapM","penetrationDepthM"))
              and row["separatingAxis"] == result["separatingAxis"], "v2 SAT result differs from raw OBBs")
        observed.add(row["sourceId"])
    missing = value["missingSources"]
    _need(type(missing) is list and all(type(item) is str for item in missing) and len(set(missing)) == len(missing)
          and set(missing) == set(expected_by_id)-observed, "v2 missing geometry sources")
    for key,kind in (("trafficLights","traffic-light"),("scriptTriggers","script-trigger")):
        aux = value[key]
        _need(type(aux) is dict and set(aux) == {"expectedSources","observations","missingSources","complete"}, "v2 auxiliary receipt fields")
        expected_aux = [source for source in plan["expectedSources"] if source["kind"] == kind] if plan is not None else aux["expectedSources"]
        _need(aux["expectedSources"] == expected_aux and type(aux["observations"]) is list
              and aux["observations"] == [source for source in value["sources"] if source["kind"] == kind], "v2 auxiliary roster/receipts differ")
        missing_aux = [source["sourceId"] for source in aux["observations"] if source["status"] != "observed"]
        _need(aux["missingSources"] == missing_aux and aux["complete"] is (not missing_aux), "v2 auxiliary completeness")
    complete = not missing and sources_complete and all(value[key]["complete"] for key in ("trafficLights","scriptTriggers"))
    _need(value["complete"] is complete, "v2 geometry complete disagrees with raw sources")
    receipt=value["frameReceipt"]
    _need(type(receipt) is dict and set(receipt)=={"contractVersion","runId","vehicleId","frameId","simTimeSec","expectedSources","receivedCount","missingSources","complete"}
          and receipt["contractVersion"]=="aw-hil.safety-frame-receipt/2"
          and all(receipt[key]==value[key]for key in ("runId","vehicleId","frameId","simTimeSec")), "v2 frame receipt identity")
    declared_sources = plan["expectedSources"] if plan is not None else value["sources"]
    synchronous = [source for source in declared_sources if source["kind"] != "collision"]
    policy_enabled = bool((plan or {}).get("eventDelivery"))
    if plan is None:
        # Readers accept either historical denominator. Without a frozen plan
        # this structural check never qualifies a formal zero result.
        policy_enabled = receipt["expectedSources"] == [source["sourceId"] for source in synchronous]+[pair["sourceId"] for pair in expected]
    mandatory = synchronous if policy_enabled else declared_sources
    expected_source_ids=[source["sourceId"]for source in mandatory]
    expected_source_ids += [pair["sourceId"]for pair in expected]
    mandatory_ids = {source["sourceId"] for source in mandatory}
    mandatory_receipts = [source for source in value["sources"] if source["sourceId"] in mandatory_ids]
    missing_source_ids=[source["sourceId"]for source in mandatory_receipts if source["status"]!="observed"]+missing
    _need(receipt["expectedSources"]==expected_source_ids and receipt["missingSources"]==missing_source_ids
          and _integer(receipt["receivedCount"]) and receipt["receivedCount"]==sum(source["status"]=="observed"for source in mandatory_receipts)+len(overlaps)
          and receipt["complete"] is complete, "v2 frame receipt source counts/completeness")
    return deepcopy(value)


def geometry_observation_proof(value, plan=None, frame=None):
    try:
        return plan is not None and validate_geometry_observation_v2(value, plan, frame)["complete"]
    except (ValueError,KeyError,TypeError,OverflowError): return False


def recompute_geometry_contacts(value):
    """Retain positive raw-OBB evidence even if a reported SAT label is wrong.

    This does not qualify zero or repair any inconsistent receipt. Only exact
    native box identities/clock and reproducible positive SAT are retained.
    """
    _need(type(value) is dict and value.get("source")=="carla-native-snapshot.find", "raw contact source")
    ego=_validate_geometry_box(value["egoBox"],value["frameId"],value["simTimeSec"],
                               world_id=value["worldId"],actor_id=value["vehicleId"])
    policy=value["bboxPolicy"]
    _need(_finite(policy["inflationFactor"]) and 1<=policy["inflationFactor"]<=10
          and _finite(policy["overlapToleranceM"]) and 0<=policy["overlapToleranceM"]<=.01,"raw contact policy")
    contacts={}
    _need(type(value["overlaps"]) is list and len(value["overlaps"])<=MAX_ROWS,"raw contact rows")
    for row in value["overlaps"]:
        _need(row["egoBox"]==ego and row["egoActorId"]==ego["actorId"]
              and row["frameId"]==value["frameId"] and row["simTimeSec"]==value["simTimeSec"]
              and row["source"]==value["source"],"raw contact row identity")
        other=_validate_geometry_box(row["participantBox"],value["frameId"],value["simTimeSec"],
                                      world_id=value["worldId"],actor_id=row["participantActorId"])
        _need(other["nativeActorId"]!=ego["nativeActorId"],"raw contact self actor")
        boxes=[]
        for raw in (ego,other):
            box=deepcopy(raw);box["halfExtents"]={key:item*policy["inflationFactor"]for key,item in raw["halfExtents"].items()};boxes.append(box)
        if obb_overlap_3d(*boxes,tolerance=policy["overlapToleranceM"])["overlap"]:
            native_ids=tuple(sorted((ego["nativeActorId"],other["nativeActorId"])))
            contacts[native_ids]={"sourceId":row["sourceId"],"nativeActorIds":list(native_ids)}
    return list(contacts.values())


def event_path_clean(receipt, frame, events, *, policy=None):
    """Native path integrity; frozen grace/identical-duplicate rules are additive."""
    try: checked = validate_safety_receipt(receipt, frame, events)
    except (ValueError,KeyError,TypeError,OverflowError): return False
    benign = {"identical-duplicate", "late-within-grace"}
    anomalies_clean = (not checked["anomalies"] if policy is None else
                       all(event_delivery_anomaly_status(anomaly, policy) in benign for anomaly in checked["anomalies"]))
    if policy is not None:
        try:
            validate_event_delivery_policy(policy)
            anomalies_clean = anomalies_clean and all(
                event["channelDelivery"]["graceFrames"] == policy["graceFrames"]
                and event["channelDelivery"]["disposition"] in {"delivered", "late"}
                and event["channelDelivery"]["withinGrace"] for event in events)
        except (ValueError,KeyError,TypeError): return False
    return (all(source["sourceClass"] == "carla-event-only" and source["sensorId"] is not None
                and (source["complete"] or source["reason"] == "native-collision-frame-watermark-unavailable") for source in checked["sources"])
            and anomalies_clean and checked["droppedCount"] == 0 and checked["diagnosticOverflowCount"] == 0)


def geometric_collision_count(value):
    validate_geometry_observation(value)
    return sum(row["status"] == "overlap" for row in value["overlaps"])


def dual_path_collision_status(event_receipt, geometry, *, plan=None, frame=None, events=None):
    """No native event drain required for continuous complete OBB zero proof."""
    checked = validate_geometry_observation(geometry, frame, plan=plan)
    exact = frame or checked
    events = [] if events is None else events
    event_count = len(events) if events else int((event_receipt or {}).get("receivedCount",0))
    event_clean = event_path_clean(event_receipt, exact, events, policy=(plan or {}).get("eventDelivery"))
    geometry_count = sum(row["overlap"] for row in checked["overlaps"])
    geometry_complete = geometry_observation_proof(geometry,plan,frame)
    status = "collision-observed" if event_count or geometry_count else "clear" if geometry_complete and event_clean else "inconclusive"
    return {"contractVersion": SAFETY_OBSERVATION_VERSION, "status": status,
            "eventCount": event_count, "geometryOverlapCount": geometry_count,
            "eventPathClean":event_clean,"eventComplete":collision_receipt_complete(event_receipt,exact,events),
            "eventDrainRequired":False,"geometryComplete":geometry_complete,
            "complete":geometry_complete and event_clean,
            "evidenceInsufficient":not geometry_complete or not event_clean or bool(event_count) != bool(geometry_count)}


SAFETY_CHECKPOINT_VERSION = "aw-hil.safety-verdict-checkpoint/1"


def validate_safety_verdict_checkpoint(value, frame=None):
    """Strict local checkpoint shape; cumulative truth requires Trace replay."""
    fields = {"contractVersion", "runId", "frameId", "simTimeSec", "final", "vehicles"}
    _need(type(value) is dict and set(value) == fields
          and value["contractVersion"] == SAFETY_CHECKPOINT_VERSION and value["final"] is False,
          "safety checkpoint fields/finality")
    _need(type(value["runId"]) is str and value["runId"] and _integer(value["frameId"])
          and _finite(value["simTimeSec"]) and type(value["vehicles"]) is list
          and 1 <= len(value["vehicles"]) <= MAX_ROWS, "safety checkpoint identity/clock")
    if frame is not None:
        _need(all(value[key] == frame.get(key) for key in ("runId", "frameId", "simTimeSec")), "checkpoint differs from frame")
    seen = set()
    for row in value["vehicles"]:
        fields = {"vehicleId", "collisionVerdict", "evidenceStatus", "observedEventCount", "geometryContactCount",
                  "eventRefs", "geometryRefs", "transition", "evidenceReasons"}
        _need(type(row) is dict and set(row) == fields and type(row["vehicleId"]) is str
              and row["vehicleId"] and row["vehicleId"] not in seen, "checkpoint vehicle fields/identity")
        seen.add(row["vehicleId"])
        _need(row["collisionVerdict"] in {"no-collision-observed", "failed"}
              and row["evidenceStatus"] in {"provisional-complete", "pending", "insufficient"}
              and _integer(row["observedEventCount"]) and _integer(row["geometryContactCount"]), "checkpoint verdict/counts")
        _need(type(row["evidenceReasons"]) is list and len(row["evidenceReasons"]) <= MAX_ROWS
              and all(type(reason) is str and reason for reason in row["evidenceReasons"])
              and len(set(row["evidenceReasons"])) == len(row["evidenceReasons"]), "checkpoint evidence reasons")
        _need(type(row["eventRefs"]) is list and len(row["eventRefs"]) <= MAX_ROWS
              and type(row["geometryRefs"]) is list and len(row["geometryRefs"]) <= MAX_ROWS,
              "checkpoint bounded references")
        for ref in row["eventRefs"]:
            fields = {"sourceId", "sequence", "actorId", "otherActorId", "eventFrameId", "eventSimTimeSec",
                      "windowStartFrameId", "windowStartSimTimeSec", "graceThroughFrameId", "graceThroughSimTimeSec",
                      "receivedAtFrameId", "receivedAtSimTimeSec", "withinGrace"}
            _need(type(ref) is dict and set(ref) == fields
                  and all(type(ref[key]) is str for key in ("sourceId", "actorId", "otherActorId"))
                  and _integer(ref["sequence"], 1)
                  and all(_integer(ref[key]) for key in ("eventFrameId", "windowStartFrameId", "graceThroughFrameId", "receivedAtFrameId"))
                  and all(_finite(ref[key]) for key in ("eventSimTimeSec", "windowStartSimTimeSec", "graceThroughSimTimeSec", "receivedAtSimTimeSec")),
                  "checkpoint event reference")
            grace = ref["graceThroughFrameId"] - ref["eventFrameId"]
            _need(1 <= grace <= 60 and ref["windowStartFrameId"] == ref["eventFrameId"]
                  and ref["windowStartSimTimeSec"] == ref["eventSimTimeSec"]
                  and math.isclose(ref["graceThroughSimTimeSec"], ref["eventSimTimeSec"] + .05*grace, abs_tol=1e-8, rel_tol=0)
                  and ref["receivedAtFrameId"] == value["frameId"]
                  and ref["receivedAtSimTimeSec"] == value["simTimeSec"]
                  and type(ref["withinGrace"]) is bool
                  and ref["withinGrace"] is (max(0,ref["receivedAtFrameId"]-ref["eventFrameId"]) <= grace), "checkpoint event window")
        for ref in row["geometryRefs"]:
            _need(type(ref) is dict and set(ref) == {"sourceId", "frameId", "nativeActorIds"}
                  and type(ref["sourceId"]) is str and ref["frameId"] == value["frameId"]
                  and type(ref["nativeActorIds"]) is list and len(ref["nativeActorIds"]) == 2
                  and all(_integer(item, 1) for item in ref["nativeActorIds"])
                  and ref["nativeActorIds"] == sorted(set(ref["nativeActorIds"])), "checkpoint geometry reference")
        _need(row["observedEventCount"] >= len(row["eventRefs"])
              and row["geometryContactCount"] >= len(row["geometryRefs"]), "checkpoint cumulative counts")
        transition = row["transition"]
        if transition is not None:
            _need(type(transition) is dict and set(transition) == {"from", "to", "frameId", "simTimeSec", "eventRefs", "geometryRefs"}
                  and transition["from"] == "no-collision-observed" and transition["to"] == "failed"
                  and transition["frameId"] == value["frameId"] and transition["simTimeSec"] == value["simTimeSec"]
                  and transition["eventRefs"] == row["eventRefs"] and transition["geometryRefs"] == row["geometryRefs"]
                  and bool(row["eventRefs"] or row["geometryRefs"]) and row["collisionVerdict"] == "failed", "checkpoint transition")
    if frame is not None and "vehicles" in frame:
        _need(seen == {row["vehicleId"] for row in frame["vehicles"]}, "checkpoint vehicle roster differs")
    return deepcopy(value)


class SafetyVerdictTrace:
    """Causal evaluator-only checkpoints from already collected native frames.

    No world calls, prediction, provisional pass, event backfill or truth sent
    to algorithms. A later callback changes only its actual delivery checkpoint.
    """

    def __init__(self, plan):
        self.plan = deepcopy(plan)
        self.safety = validate_safety_plan(plan["safetyObservation"])
        self.policy = validate_event_delivery_policy(self.safety["eventDelivery"])
        self.run_id = plan["runId"]
        self.vehicles = list(plan.get("testedVehicleIds", [actor["id"] for actor in plan["scenario"]["actors"] if actor["role"] == "ego"]))
        self.sources = {source["sourceId"] for source in self.safety["expectedSources"] if source["kind"] == "collision"}
        self.states = {vehicle:{"events":{}, "geometry":{}, "geometryContacts":set(), "pending":set(),
                                "reasons":set(), "failed":False, "bindings":None}
                       for vehicle in self.vehicles}
        self.previous = None
        self.first_frame_id = None

    def observe(self, frame):
        _need(frame.get("runId") == self.run_id and _integer(frame.get("frameId")) and _finite(frame.get("simTimeSec")),
              "trace exact Run/frame identity")
        _need(type(frame.get("vehicles")) is list
              and {row["vehicleId"] for row in frame["vehicles"]} == set(self.vehicles)
              and len(frame["vehicles"]) == len(self.vehicles), "trace tested vehicle roster")
        if self.first_frame_id is None: self.first_frame_id = frame["frameId"]
        rows = []
        for vehicle in self.vehicles:
            state = self.states[vehicle]
            if self.previous is not None and (frame["frameId"] != self.previous["frameId"]+1
                    or not math.isclose(frame["simTimeSec"]-self.previous["simTimeSec"], .05, abs_tol=1e-6, rel_tol=0)):
                state["reasons"].add("missing/repeated safety frame")
            row = next(row for row in frame["vehicles"] if row["vehicleId"] == vehicle)
            truth = row["groundTruth"]; coverage = truth.get("coverage", {})
            geometry, receipt = coverage.get("geometry"), coverage.get("collision", {}).get("receipt")
            new_geometry, new_events, anomalies = [], [], {}
            bindings = {}
            try:
                checked = validate_geometry_observation_v2(geometry, self.safety, {**truth,"worldId":frame["worldId"]})
                if not checked["complete"]: state["reasons"].add("continuous plan-bound raw OBB geometry unavailable")
                for source in checked["sources"]:
                    if source["kind"] == "collision" and source["status"] == "observed":
                        bindings[source["sourceId"]] = source["observation"].get("nativeActorId")
                current_bindings = tuple((source["sourceId"],source["observation"].get("nativeActorId"),
                    source["observation"].get("sensorId")) for source in checked["sources"] if source["kind"] == "collision")
                if state["bindings"] is not None and state["bindings"] != current_bindings:
                    state["reasons"].add("safety source native identity changed")
                state["bindings"] = current_bindings
            except (ValueError,KeyError,TypeError,OverflowError):
                state["reasons"].add("continuous plan-bound raw OBB geometry unavailable")
            try:
                contacts = recompute_geometry_contacts(geometry)
                for contact in contacts:
                    ref = {"sourceId":contact["sourceId"],"frameId":frame["frameId"],"nativeActorIds":contact["nativeActorIds"]}
                    key = (ref["frameId"],ref["sourceId"])
                    if key not in state["geometry"]:
                        state["geometry"][key] = ref; new_geometry.append(ref)
                        state["geometryContacts"].add((ref["frameId"],tuple(ref["nativeActorIds"])))
            except (ValueError,KeyError,TypeError,OverflowError): pass

            def add_anomalies(values):
                for anomaly in values: anomalies.setdefault(_canonical_sha(anomaly),anomaly)

            delivered = list(truth.get("collisions", []))
            try:
                checked_receipt = validate_safety_receipt(receipt, truth, truth.get("collisions", []))
                if set(checked_receipt["expectedSources"]) != self.sources:
                    state["reasons"].add("native event source roster differs")
                add_anomalies(checked_receipt["anomalies"])
                if checked_receipt["droppedCount"] or checked_receipt["diagnosticOverflowCount"]:
                    state["reasons"].add("event delivery loss/overflow")
                if any(source["sourceClass"] != "carla-event-only" or source["sensorId"] is None for source in checked_receipt["sources"]):
                    state["reasons"].add("native event source unavailable")
            except (ValueError,KeyError,TypeError,OverflowError): state["reasons"].add("invalid native event receipt")
            if type(geometry) is dict:
                for source in geometry.get("sources", []):
                    if source.get("kind") != "collision": continue
                    if source.get("status") != "observed": state["reasons"].add("native event source unavailable"); continue
                    observation = source.get("observation", {})
                    delivered.extend(observation.get("events", []))
                    add_anomalies(observation.get("callbackReceipt", {}).get("anomalies", []))
            for anomaly in anomalies.values():
                status = event_delivery_anomaly_status(anomaly, self.policy)
                key = (anomaly.get("sourceId"),anomaly.get("sequence"))
                if status == "pending": state["pending"].add(key)
                elif status in {"late-within-grace", "late-beyond-grace"}:
                    delivered.append(anomaly["event"])
                    if status == "late-beyond-grace": state["reasons"].add("event delivery grace exceeded")
                elif status == "identical-duplicate":
                    event = anomaly["event"]
                    # Original may be in this frame's direct list; verify below.
                    if not any((event.get("sourceId"),event.get("sequence")) == (item.get("sourceId"),item.get("sequence"))
                               and native_safety_event(event) == native_safety_event(item) for item in delivered):
                        if state["events"].get(key) != native_safety_event(event): state["reasons"].add("conflicting duplicate event evidence")
                else: state["reasons"].add("event delivery integrity insufficient: " + str(status))
            seen = set()
            for event in delivered:
                try:
                    validate_safety_event(event)
                    raw = native_safety_event(event); channel = event["channelDelivery"]
                    key = (event["sourceId"],event["sequence"])
                    _need(event["sourceId"] in self.sources and bindings.get(event["sourceId"]) == int(event["actorId"]), "trace native event binding")
                    _need(channel["graceFrames"] == self.policy["graceFrames"]
                          and channel["receivedAtFrameId"] == frame["frameId"]
                          and event["frameId"] <= frame["frameId"], "trace actual event delivery")
                    if event["frameId"] < self.first_frame_id:
                        state["reasons"].add("event occurred outside formal timeline")
                        continue
                    expected_time = frame["simTimeSec"] - .05*(frame["frameId"]-event["frameId"])
                    _need(math.isclose(event["simTimeSec"], expected_time, abs_tol=1e-6, rel_tol=0)
                          and math.isclose(event["nativeTimestampSec"], event["simTimeSec"], abs_tol=1e-6, rel_tol=0),
                          "trace native event time differs from fixed-step frame")
                    if channel["disposition"] not in {"delivered", "late"}:
                        if channel["disposition"] == "pending": state["pending"].add(key)
                        else: state["reasons"].add("non-delivered event in observation array")
                        continue
                    if key in seen:
                        if state["events"].get(key) != raw: state["reasons"].add("conflicting duplicate event evidence")
                        continue
                    seen.add(key)
                    if key in state["events"]:
                        if state["events"][key] != raw: state["reasons"].add("conflicting duplicate event evidence")
                        continue
                    state["events"][key] = raw; state["pending"].discard(key)
                    native_pair = tuple(sorted((int(event["actorId"]),int(event["otherActorId"]))))
                    if (event["frameId"],native_pair) not in state["geometryContacts"]:
                        state["reasons"].add("geometry/event contact occurrence differs")
                    if not channel["withinGrace"]: state["reasons"].add("event delivery grace exceeded")
                    new_events.append({"sourceId":event["sourceId"],"sequence":event["sequence"],"actorId":event["actorId"],
                        "otherActorId":event["otherActorId"],"eventFrameId":event["frameId"],"eventSimTimeSec":event["simTimeSec"],
                        "windowStartFrameId":event["frameId"],"windowStartSimTimeSec":event["simTimeSec"],
                        "graceThroughFrameId":event["frameId"]+self.policy["graceFrames"],
                        "graceThroughSimTimeSec":event["simTimeSec"]+.05*self.policy["graceFrames"],
                        "receivedAtFrameId":frame["frameId"],"receivedAtSimTimeSec":frame["simTimeSec"],
                        "withinGrace":channel["withinGrace"]})
                except (ValueError,KeyError,TypeError,OverflowError): state["reasons"].add("invalid native event delivery")
            failed = bool(state["events"] or state["geometry"])
            transition = ({"from":"no-collision-observed","to":"failed","frameId":frame["frameId"],
                "simTimeSec":frame["simTimeSec"],"eventRefs":new_events,"geometryRefs":new_geometry}
                if failed and not state["failed"] else None)
            state["failed"] = failed
            rows.append({"vehicleId":vehicle,"collisionVerdict":"failed" if failed else "no-collision-observed",
                "evidenceStatus":"insufficient" if state["reasons"] else "pending" if state["pending"] else "provisional-complete",
                "observedEventCount":len(state["events"]),"geometryContactCount":len(state["geometry"]),
                "eventRefs":new_events,"geometryRefs":new_geometry,"transition":transition,
                "evidenceReasons":sorted(state["reasons"])})
        checkpoint = {"contractVersion":SAFETY_CHECKPOINT_VERSION,"runId":self.run_id,
            "frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],"final":False,"vehicles":rows}
        self.previous = {key:frame[key] for key in ("frameId","simTimeSec")}
        return validate_safety_verdict_checkpoint(checkpoint, frame)
