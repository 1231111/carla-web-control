"""Read-only six-object evaluation over verified, sealed exam archive evidence.

The caller must verify archive digests/seal before invoking this pure function.
No native world writes, generated truth, implicit acceptance thresholds or stale
frame substitution occur here. Unavailable measurements never become zero.
"""
from __future__ import annotations

from collections import defaultdict, deque
from copy import deepcopy
import math
from statistics import mean

from cluster_runtime.exam_contracts import (OBJECT_TYPES, canonical_hash, control,
    validate_input_frame, validate_output)
from cluster_runtime.exam_transitions import (effective_objects, object_from_identity, validate_switch_event,
    verify_switch_evidence)
from cluster_runtime.safety_observation import (collision_receipt_complete, validate_safety_receipt,
    validate_safety_terminal, validate_safety_continuity, validate_geometry_observation,
    validate_geometry_observation_v2, geometry_observation_proof, geometric_collision_count,
    event_path_clean, validate_safety_plan, validate_safety_event, recompute_geometry_contacts,
    native_safety_event, event_delivery_anomaly_status, validate_event_delivery_policy,
    SafetyVerdictTrace, validate_safety_verdict_checkpoint)
from .script_evaluation import evaluate_scene_script
from .cloud_conflict_truth import measure_conflict_truth
from modules.platform.modules.scenarios.contracts.official_scene_contract import validate_four_vehicle_routes


COMMON = {"response_rate": ("ratio", ">="), "latency_p95_ms": ("ms", "<="),
          "rejected_count": ("count", "<=")}
SPECIFIC = {
    "perception": {"true_positive": ("count", ">="), "false_positive": ("count", "<="),
        "false_negative": ("count", "<="), "precision": ("ratio", ">="), "recall": ("ratio", ">="),
        "miss_rate": ("ratio", "<="), "false_discovery_rate": ("ratio", "<="),
        "position_rmse_m": ("m", "<="), "velocity_rmse_mps": ("m/s", "<="),
        "heading_mae_rad": ("rad", "<="), "id_switch_count": ("count", "<="),
        "tracking_continuity": ("ratio", ">=")},
    "localization": {"position_rmse_m": ("m", "<="), "velocity_rmse_mps": ("m/s", "<="),
        "heading_mae_rad": ("rad", "<="), "drift_m": ("m", "<="), "recovery_time_s": ("s", "<=")},
    "planning": {"collision_count": ("count", "<="), "red_light_violation_count": ("count", "<="),
        "minimum_gap_m": ("m", ">="), "minimum_center_distance_m": ("m", ">="),
        "max_deceleration_mps2": ("m/s2", "<="), "max_jerk_mps3": ("m/s3", "<="),
        "trajectory_position_rmse_m": ("m", "<=")},
    "control": {"speed_tracking_rmse_mps": ("m/s", "<="), "lateral_tracking_rmse_m": ("m", "<="),
        "heading_tracking_mae_rad": ("rad", "<="), "overshoot_mps": ("m/s", "<="),
        "stop_distance_m": ("m", "<="), "native_apply_delay_frames": ("frame", "<=")},
    "end_to_end": {"collision_count": ("count", "<="), "red_light_violation_count": ("count", "<="),
        "minimum_gap_m": ("m", ">="), "minimum_center_distance_m": ("m", ">="),
        "max_deceleration_mps2": ("m/s2", "<="), "max_jerk_mps3": ("m/s3", "<="),
        "overtaking_time_s": ("s", "<="), "stop_distance_m": ("m", "<="),
        "speed_tracking_rmse_mps": ("m/s", "<="), "trajectory_position_rmse_m": ("m", "<=")},
    "cloud_control": {"command_latency_p95_ms": ("ms", "<="), "ack_rate": ("ratio", ">="),
        "conflict_count": ("count", "<="), "order_violation_count": ("count", "<="),
        "shared_passage_completion_rate": ("ratio", ">=")},
}
PARAMETERS = {"perceptionMaxDistanceM", "perceptionRegion", "localizationRecoveryErrorM",
              "localizationRecoveryStableFrames", "stoppingSpeedMps"}


def metric_catalog():
    return {kind: {key: {"unit": unit, "operator": op} for key, (unit, op) in
                   {**COMMON, **SPECIFIC[kind]}.items()} for kind in OBJECT_TYPES}


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def validate_exam_criteria(value, object_types=None):
    """Validate the exact criteria frozen by Tasks, without choosing thresholds."""
    _need(type(value) is dict and set(value) <= {"contractVersion", "thresholds", "parameters"}
          and {"contractVersion", "thresholds"} <= value.keys()
          and value["contractVersion"] == "aw-hil.exam-criteria/1", "invalid exam criteria version/fields")
    thresholds = value["thresholds"]
    _need(type(thresholds) is dict and bool(thresholds) and set(thresholds) <= set(OBJECT_TYPES), "invalid criteria object types")
    if object_types is not None:
        _need(set(thresholds) == set(object_types), "criteria must cover exactly the frozen object types")
    for kind, criteria in thresholds.items():
        _need(type(criteria) is dict and bool(criteria), "each tested type needs quantitative criteria")
        for key, row in criteria.items():
            spec = metric_catalog()[kind].get(key)
            _need(spec is not None and type(row) is dict and set(row) == {"operator", "value", "unit"}, "unknown metric/threshold fields")
            _need(row["operator"] == spec["operator"] and row["unit"] == spec["unit"]
                  and _finite(row["value"]) and row["value"] >= 0, "invalid metric direction/unit/value")
            if row["unit"] == "ratio":
                _need(row["value"] <= 1, "ratio threshold outside 0..1")
            if row["unit"] in {"count", "frame"}:
                _need(type(row["value"]) is int, "count/frame threshold must be integer")
    parameters = value.get("parameters", {})
    _need(type(parameters) is dict and set(parameters) <= PARAMETERS, "unknown evaluation parameter")
    for key, number in parameters.items():
        if key == "perceptionRegion":
            _need(type(number) is dict and set(number) == {"coordinate", "min", "max", "categories"}
                  and number["coordinate"] == "world", "perception region requires frozen world ENU bounds/categories")
            low, high = _vec(number["min"]), _vec(number["max"])
            _need(all(a < b for a, b in zip(low, high)), "perception region must have positive extent")
            classes = number["categories"]
            _need(type(classes) is list and bool(classes) and len(set(classes)) == len(classes)
                  and set(classes) <= {"vehicle", "pedestrian", "bicycle", "motorcycle", "bus", "truck"},
                  "perception classes outside native vehicle/walker truth scope")
        elif key == "localizationRecoveryStableFrames":
            _need(type(number) is int and 1 <= number <= 12000, "invalid recovery window")
        else:
            _need(_finite(number) and (number >= 0 if key == "stoppingSpeedMps" else number > 0), "invalid evaluation parameter")
    if "perception" in thresholds:
        _need({"perceptionMaxDistanceM", "perceptionRegion"} <= parameters.keys(), "perception requires an explicit matching distance and region")
    if "recovery_time_s" in thresholds.get("localization", {}):
        _need({"localizationRecoveryErrorM", "localizationRecoveryStableFrames"} <= parameters.keys(), "recovery requires error and stable-frame parameters")
    if any("stop_distance_m" in rows for rows in thresholds.values()):
        _need("stoppingSpeedMps" in parameters, "stopping distance requires a frozen stopped-speed criterion")
    return deepcopy(value)


def _vec(value):
    _need(type(value) is dict and set(value) == {"x", "y", "z"}
          and all(_finite(x) and abs(x) <= 1e7 for x in value.values()), "finite bounded ENU vector required")
    return tuple(float(value[k]) for k in ("x", "y", "z"))


def _distance(left, right):
    return math.sqrt(sum((a-b)**2 for a, b in zip(_vec(left), _vec(right))))


def _yaw(value):
    _need(type(value) is dict and set(value) == {"roll", "pitch", "yaw"}
          and all(_finite(x) and -math.pi <= x <= math.pi for x in value.values()), "finite native orientation required")
    return value["yaw"]


def _angle(left, right):
    return abs(math.atan2(math.sin(left-right), math.cos(left-right)))


def _rmse(values):
    return math.sqrt(mean(x*x for x in values)) if values else None


def _p95(values):
    return sorted(values)[math.ceil(.95*len(values))-1] if values else None


def _ref(frame, vehicle):
    return {"runId": frame["runId"], "vehicleId": vehicle, "frameId": frame["frameId"], "simTimeSec": frame["simTimeSec"]}


def _truth_valid(truth, frame, vehicle, *, dual_safety=False):
    _need(type(truth) is dict and truth.get("contractVersion") == "aw-hil.ground-truth/1", "truth contract version")
    for key, expected in (("runId", frame["runId"]), ("vehicleId", vehicle),
                          ("frameId", frame["frameId"]), ("simTimeSec", frame["simTimeSec"])):
        _need(truth.get(key) == expected, "truth identity/clock differs")
    ego = truth["ego"]
    _vec(ego["position"]); _vec(ego["velocity"]); _yaw(ego["orientation"])
    _need(_finite(ego["speedMps"]) and 0 <= ego["speedMps"] <= 1e7, "finite native speed required")
    if "dimensions" in ego:
        _need(all(v > 0 for v in _vec(ego["dimensions"])), "ego extents must be positive")
    _need(type(truth["objects"]) is list and type(truth["trafficLights"]) is list
          and type(truth["collisions"]) is list and type(truth["coverage"]) is dict, "truth lists/coverage required")
    _need(all(type(v) is dict for v in truth["coverage"].values()), "truth coverage rows must be objects")
    seen = set()
    for obj in truth["objects"]:
        _need(type(obj["id"]) is str and obj["id"] not in seen and type(obj["class"]) is str, "unique native object identity/class required")
        seen.add(obj["id"])
        _vec(obj["position"]); _vec(obj["dimensions"]); _vec(obj["velocity"])
        _need(all(v > 0 for v in obj["dimensions"].values()) and _finite(obj["headingRad"])
              and -math.pi <= obj["headingRad"] <= math.pi, "native dimensions/heading invalid")
    for event in truth["collisions"]:
        _need(type(event) is dict and event.get("frameId") == frame["frameId"]
              and event.get("simTimeSec") == frame["simTimeSec"] and type(event.get("otherActorId")) is str,
              "collision event differs from exact native frame")
        _vec(event["impulse"])
        if dual_safety:validate_safety_event(event)
    collision = truth["coverage"].get("collision", {})
    if "receipt" in collision and not dual_safety:
        validate_safety_receipt(collision["receipt"], truth, truth["collisions"])
    # Geometry errors are retained by the dual-path scorer rather than erasing
    # otherwise valid positive callback evidence during envelope validation.


def _coverage(row, key):
    coverage = row["groundTruth"]["coverage"].get(key, {})
    sources = {"objects": "carla-actor-snapshot", "ego": "carla-actor-snapshot", "trafficLights": "carla-native-get-state"}
    return type(coverage) is dict and coverage.get("complete") is True and coverage.get("source") == sources.get(key)


def _exchange_valid(obj, exchange, frame, vehicle):
    _need(exchange.get("algorithmId") == obj["id"] and exchange.get("implementationVersion") == obj["version"]
          and exchange.get("configurationHash") == obj["configurationHash"], "algorithm version/configuration differs")
    request = exchange["input"]
    validate_input_frame(request, obj["type"], obj["selectedInputs"])
    for key in ("runId", "frameId", "simTimeSec"):
        _need(request[key] == frame[key], "algorithm input identity/clock differs")
    _need(request["vehicleId"] == vehicle and request["deadlineMs"] == obj["deadlineMs"], "algorithm vehicle/deadline differs")
    output = exchange.get("output")
    if output is not None:
        validate_output(output, request, obj["type"], obj.get("outputMode"))
    _need(_finite(exchange.get("latencyMs")) and exchange["latencyMs"] >= 0, "measured latency missing")
    _need(exchange.get("status") in {"ok", "rejected"}, "explicit exchange status required")
    ok = output is not None and output["status"] == "ok" and exchange["latencyMs"] <= obj["deadlineMs"]
    _need(exchange["status"] != "ok" or ok, "exchange claimed success without a timely accepted output")
    if not ok or exchange["status"] == "rejected":
        _need(type(exchange.get("reason")) is str and bool(exchange["reason"]), "rejected exchange reason missing")
    return ok and exchange["status"] == "ok"


def _rows(frozen, timeline, events=()):
    """Check all envelope and algorithm identities before doing any arithmetic."""
    _need(type(timeline) is list and bool(timeline), "native timeline missing")
    _need(len(timeline) <= frozen["frameCount"] if frozen.get("contractVersion") == "aw-hil.exam-run/2"
          else len(timeline) == frozen["frameCount"], "frozen frame count not fully observed")
    vehicles = set(frozen.get("testedVehicleIds", [a["id"] for a in frozen["scenario"]["actors"] if a["role"] == "ego"]))
    _need(bool(vehicles), "frozen tested vehicle missing")
    if "vehicleRoutes" in frozen["scenario"]:
        _need(frozen.get("mode") == "cloud-four", "per-vehicle navigation requires frozen cloud-four mode")
        # Validate the full explicit navigation contract before measuring any
        # actor; missing/duplicated VUT routes must never fall back to ego's.
        validate_four_vehicle_routes(frozen["scenario"]["vehicleRoutes"], list(vehicles))
    objects = {o["id"]: o for o in frozen["objects"]}
    _need(len(objects) == len(frozen["objects"]) and bool(objects), "frozen algorithm identities missing/duplicated")
    grouped = defaultdict(list)
    cloud_objects = {identity: o for identity, o in objects.items() if o["type"] == "cloud_control"} if frozen.get("mode") == "cloud-four" else {}
    if cloud_objects:
        _need(len(cloud_objects) == 1 and len(vehicles) == 4 and len(frozen["testedVehicleIds"]) == 4, "cloud mode requires four tested vehicles and one cloud object")
    previous, world = None, None
    previous_truth, safety_sequences = {}, set()
    for frame in timeline:
        _need(type(frame) is dict and frame.get("contractVersion") == "aw-hil.exam-evidence-frame/1"
              and frame.get("runId") == frozen["runId"] and type(frame.get("frameId")) is int
              and frame["frameId"] >= 0 and _finite(frame.get("simTimeSec")) and frame["simTimeSec"] >= 0,
              "native frame identity/clock invalid")
        _need(type(frame.get("worldId")) is str and frame["worldId"].isdigit(), "native world missing")
        world = world or frame["worldId"]
        _need(frame["worldId"] == world, "native world changed within Run")
        if previous:
            _need((frame["frameId"] > previous["frameId"] if frozen.get("contractVersion") == "aw-hil.exam-run/2"
                   else frame["frameId"] == previous["frameId"]+1) and frame["simTimeSec"] > previous["simTimeSec"],
                  "dropped/repeated/nonmonotonic native frame")
        previous = frame
        _need(type(frame.get("vehicles")) is list and len(frame["vehicles"]) == len(vehicles)
              and {v.get("vehicleId") for v in frame["vehicles"]} == vehicles, "frozen vehicle set differs")
        for row in frame["vehicles"]:
            vehicle = row["vehicleId"]
            _truth_valid(row["groundTruth"], frame, vehicle,dual_safety=frozen.get("contractVersion")=="aw-hil.exam-run/2")
            if vehicle in previous_truth:
                if frozen.get("contractVersion")!="aw-hil.exam-run/2":
                    validate_safety_continuity(previous_truth[vehicle], row["groundTruth"])
            previous_truth[vehicle] = row["groundTruth"]
            for event in row["groundTruth"]["collisions"]:
                if "sequence" in event:
                    identity = (vehicle, event.get("sourceId"), event["sequence"])
                    _need(identity not in safety_sequences, "collision receive sequence reused across frames")
                    safety_sequences.add(identity)
            control(row["control"])
            _need(type(row.get("events")) is list and all(type(e) is dict for e in row["events"]), "native event list required")
            _need("controlReadback" not in row or type(row["controlReadback"]) is dict, "native control readback must be an object")
            local_objects = effective_objects(frozen, vehicle, frame["frameId"], events)
            _need(type(row.get("exchanges")) is list and len(row["exchanges"]) == len(local_objects)
                  and {e.get("algorithmId") for e in row["exchanges"]} == local_objects.keys(), "missing/duplicate frozen algorithm exchange")
            for exchange in row["exchanges"]:
                obj = local_objects[exchange["algorithmId"]]
                grouped[(obj["id"], vehicle)].append((frame, row, exchange, _exchange_valid(obj, exchange, frame, vehicle)))
        if cloud_objects:
            obj = next(iter(cloud_objects.values()))
            exchange = frame.get("cloudExchange")
            _need(type(exchange) is dict, "single aggregate cloud exchange required")
            vehicle = frozen["testedVehicleIds"][0]
            coordinator = next(row for row in frame["vehicles"] if row["vehicleId"] == vehicle)
            grouped[(obj["id"], vehicle)].append((frame, coordinator, exchange, _exchange_valid(obj, exchange, frame, vehicle)))
    for event in events:
        validate_switch_event(event, frozen["runId"])
        current = next((f for f in timeline if f["frameId"] == event["frameId"]), None)
        _need(current is not None, "published switch has no actual native effect frame")
        verify_switch_evidence(event, frozen, [f for f in timeline if f["frameId"] < event["frameId"]], current)
    return grouped


def _match(truth, detected, radius):
    """Deterministic maximum-cardinality, category/distance-gated matching.

    Sorted augmenting paths never reuse a detection and preserve maximum TP.
    This is not a global minimum-cost assignment; distances break local ties.
    """
    edges = {i: sorted((j for j, obj in enumerate(detected) if target["class"] == obj["category"]
                       and _distance(target["position"], obj["positionM"]) <= radius),
                      key=lambda j: (_distance(target["position"], detected[j]["positionM"]), detected[j]["id"]))
             for i, target in enumerate(truth)}
    owned, by_truth = {}, {}
    # Iterative augmenting paths also handle the public 1024-target bound;
    # recursive DFS would exceed Python's call stack on a dense valid frame.
    for index in sorted(edges, key=lambda i: truth[i]["id"]):
        pending, seen_truth, parent = deque([index]), {index}, {}
        free = None
        while pending and free is None:
            current = pending.popleft()
            for detected_index in edges[current]:
                if detected_index in parent:
                    continue
                parent[detected_index] = current
                if detected_index not in owned:
                    free = detected_index
                    break
                next_truth = owned[detected_index]
                if next_truth not in seen_truth:
                    seen_truth.add(next_truth)
                    pending.append(next_truth)
        while free is not None:
            current = parent[free]
            previous = by_truth.get(current)
            owned[free], by_truth[current] = current, free
            free = previous
    return sorted((i, j) for j, i in owned.items())


class _Measurements:
    def __init__(self, kind, criteria, base):
        self.kind, self.criteria, self.base = kind, criteria, base
        self.metrics = []

    def add(self, key, value, refs, reason=None, details=None):
        threshold = self.criteria.get(key)
        available = _finite(value)
        passed = None
        if available and threshold:
            passed = value <= threshold["value"] if threshold["operator"] == "<=" else value >= threshold["value"]
        self.metrics.append({**self.base, "metricId": key, "unit": metric_catalog()[self.kind][key]["unit"],
            "value": value if available else None, "status": "measured" if available else "unavailable",
            "passed": passed, "threshold": deepcopy(threshold), "reason": reason if not available else None,
            "frameRefs": deepcopy(refs), "details": deepcopy(details or {})})


def _perception(m, records, parameters):
    refs = [_ref(f, r["vehicleId"]) for f, r, _, _ in records]
    complete = all(ok and _coverage(row, "objects")
                   and row["groundTruth"]["coverage"]["objects"].get("scope") == "native-vehicles-and-walkers"
                   for _, row, _, ok in records)
    if not complete:
        for key in SPECIFIC["perception"]:
            m.add(key, None, refs, "same-frame native vehicle/walker truth or accepted output missing")
        return
    tp = fp = fn = switches = transitions = continuous = 0
    position, velocity, heading, matches_by_frame = [], [], [], []
    region = parameters["perceptionRegion"]
    excluded_truth = excluded_detections = 0
    def inside(position, category):
        return category in region["categories"] and all(region["min"][k] <= position[k] <= region["max"][k] for k in ("x", "y", "z"))
    previous, previous_truth, last_detection = {}, set(), {}
    per_category = defaultdict(lambda: {"truePositive": 0, "falsePositive": 0, "falseNegative": 0})
    for frame, row, exchange, _ in records:
        all_truth, all_output = row["groundTruth"]["objects"], exchange["output"]["objects"]
        truth = [o for o in all_truth if inside(o["position"], o["class"])]
        output = [o for o in all_output if inside(o["positionM"], o["category"])]
        excluded_truth += len(all_truth)-len(truth)
        excluded_detections += len(all_output)-len(output)
        matches = _match(truth, output, parameters["perceptionMaxDistanceM"])
        tp += len(matches); fp += len(output)-len(matches); fn += len(truth)-len(matches)
        current = {truth[i]["id"]: output[j]["id"] for i, j in matches}
        native_ids = {o["id"] for o in truth}
        for native_id in native_ids & previous_truth:
            transitions += 1
            continuous += native_id in current and native_id in previous and current[native_id] == previous[native_id]
        for native_id, detection_id in current.items():
            if native_id in last_detection:
                switches += last_detection[native_id] != detection_id
            last_detection[native_id] = detection_id
        previous, previous_truth = current, native_ids
        matched_truth, matched_output = {i for i, _ in matches}, {j for _, j in matches}
        for i, obj in enumerate(truth):
            per_category[obj["class"]]["truePositive" if i in matched_truth else "falseNegative"] += 1
        for j, obj in enumerate(output):
            if j not in matched_output:
                per_category[obj["category"]]["falsePositive"] += 1
        pairs = []
        for i, j in matches:
            a, b = truth[i], output[j]
            position.append(_distance(a["position"], b["positionM"]))
            velocity.append(_distance(a["velocity"], b["velocityMps"]))
            heading.append(_angle(a["headingRad"], b["headingRad"]))
            pairs.append({"truthId": a["id"], "detectionId": b["id"], "category": a["class"], "distanceM": position[-1]})
        matches_by_frame.append({"frameId": frame["frameId"], "matches": pairs,
            "truePositive": len(matches), "falsePositive": len(output)-len(matches), "falseNegative": len(truth)-len(matches)})
    values = {"true_positive": tp, "false_positive": fp, "false_negative": fn,
        "precision": tp/(tp+fp) if tp+fp else None, "recall": tp/(tp+fn) if tp+fn else None,
        "miss_rate": fn/(tp+fn) if tp+fn else None, "false_discovery_rate": fp/(tp+fp) if tp+fp else None,
        "position_rmse_m": _rmse(position), "velocity_rmse_mps": _rmse(velocity),
        "heading_mae_rad": mean(heading) if heading else None,
        "id_switch_count": switches if transitions else None,
        "tracking_continuity": continuous/transitions if transitions else None}
    for key, value in values.items():
        m.add(key, value, refs, "metric denominator or consecutive matched tracks unavailable",
              {"scope": "native-vehicles-and-walkers", "matching": "deterministic-maximum-cardinality-distance-gated",
               "matchingDistanceM": parameters["perceptionMaxDistanceM"], "frames": matches_by_frame})
        m.metrics[-1]["details"].update(region=deepcopy(region), excludedTruth=excluded_truth,
            excludedDetections=excluded_detections, perCategory=dict(per_category),
            visibility="authored-region; no all-world or optical-visibility claim")


def _localization(m, records, parameters):
    refs = [_ref(f, r["vehicleId"]) for f, r, _, _ in records]
    if not all(ok and _coverage(r, "ego") for _, r, _, ok in records):
        for key in SPECIFIC["localization"]:
            m.add(key, None, refs, "same-frame native ego truth or accepted localization missing")
        return
    position, heading, velocity, displacements = [], [], [], []
    first_truth = records[0][1]["groundTruth"]["ego"]["position"]
    first_estimate = records[0][2]["output"]["pose"]["positionM"]
    for _, row, exchange, _ in records:
        actual, predicted = row["groundTruth"]["ego"], exchange["output"]
        position.append(_distance(actual["position"], predicted["pose"]["positionM"]))
        velocity.append(_distance(actual["velocity"], predicted["velocityMps"]))
        heading.append(_angle(_yaw(actual["orientation"]), predicted["pose"]["orientationRad"]["z"]))
        displacements.append(math.sqrt(sum(((predicted["pose"]["positionM"][axis]-first_estimate[axis])
            -(actual["position"][axis]-first_truth[axis]))**2 for axis in ("x", "y", "z"))))
    recovery = None
    error, window = parameters.get("localizationRecoveryErrorM"), parameters.get("localizationRecoveryStableFrames")
    if error is not None and window is not None:
        lost = next((i for i, distance in enumerate(position) if distance > error), None)
        if lost is not None:
            for i in range(lost+1, len(position)-window+1):
                if all(distance <= error for distance in position[i:i+window]):
                    recovery = records[i+window-1][0]["simTimeSec"]-records[lost][0]["simTimeSec"]
                    break
    for key, value in {"position_rmse_m": _rmse(position), "velocity_rmse_mps": _rmse(velocity),
            "heading_mae_rad": mean(heading), "drift_m": max(displacements) if len(records)>1 else None,
            "recovery_time_s": recovery}.items():
        m.add(key, value, refs, "recovery parameters, initial loss or confirmed stable recovery missing")


def _safety_summary(records, frozen, terminal_safety=()):
    """Evaluate geometric coverage and native callback diagnostics separately."""
    plan = frozen.get("safetyObservation")
    terminal_participants = {source["participantId"] for source in plan.get("expectedSources",[]) if source["kind"]=="collision"} if plan else None
    delivery = plan.get("eventDelivery") if type(plan) is dict else None
    observed, diagnostics = _observed_collisions(records, terminal_safety, terminal_participants, policy=delivery)
    reasons, geometric, geometries, previous, source_identity, previous_truth = [], [], [], None, None, None
    plan_valid=plan is not None
    if plan_valid:
        try:validate_safety_plan(plan,scene_actors=frozen["scenario"]["actors"],
                tested_vehicle_ids=set(frozen.get("testedVehicleIds",[actor["id"]for actor in frozen["scenario"]["actors"]if actor["role"]=="ego"])))
        except (ValueError,KeyError,TypeError) as error:plan_valid=False;reasons.append(str(error))
    if len(records) != frozen["frameCount"]: reasons.append("frozen safety frame count incomplete")
    event_clean, complete_geometry = True, True
    for frame, row, _, _ in records:
        truth = row["groundTruth"]
        coverage = truth.get("coverage", {})
        receipt = coverage.get("collision", {}).get("receipt")
        if previous_truth is not None:
            try:validate_safety_continuity(previous_truth,truth)
            except (ValueError,KeyError,TypeError) as error:reasons.append(str(error))
        previous_truth=truth
        if not event_path_clean(receipt, truth, truth["collisions"], policy=delivery):
            event_clean = False
        if previous is not None and (frame["frameId"] != previous["frameId"]+1
                or not math.isclose(frame["simTimeSec"]-previous["simTimeSec"],.05,abs_tol=1e-6,rel_tol=0)):
            reasons.append("missing/repeated safety frame")
        previous = frame
        geometry = coverage.get("geometry")
        try:
            checked = validate_geometry_observation_v2(geometry, plan, {**truth,"worldId":frame["worldId"]})
            geometries.append(checked)
            if plan is None or not checked["complete"]: complete_geometry = False
            identity = (checked["worldId"], checked["egoBox"]["nativeActorId"],
                tuple((source["sourceId"],source["kind"],source["participantId"],source["sourceClass"],
                       source["observation"].get("nativeActorId"),source["observation"].get("sensorId")) for source in checked["sources"]))
            if source_identity is not None and source_identity != identity: reasons.append("safety source native identity changed")
            source_identity = identity
            source_receipt = receipt.get("sources",[]) if type(receipt) is dict else []
            main_events={canonical_hash(event)for event in truth["collisions"]}
            local_events=set()
            local_source_ids=[]
            for source in checked["sources"]:
                if source["kind"] != "collision" or source["status"] != "observed": continue
                obs=source["observation"];local=obs["callbackReceipt"]
                exact={"runId":truth["runId"],"vehicleId":source["participantId"],"frameId":truth["frameId"],"simTimeSec":truth["simTimeSec"]}
                if not event_path_clean(local,exact,obs.get("events",[]),policy=delivery):event_clean=False
                local_events.update(canonical_hash(event)for event in obs.get("events",[]))
                local_source_ids.extend(local.get("expectedSources",[]))
                if any(entry not in source_receipt for entry in local.get("sources",[])):
                    reasons.append("aggregate/local callback source receipts differ")
            if local_events!=main_events:reasons.append("aggregate/local event payloads differ")
            if type(receipt) is not dict or receipt.get("expectedSources")!=local_source_ids:
                reasons.append("aggregate/local callback source rosters differ")
            for pair in checked["overlaps"]:
                if pair["overlap"]:
                    geometric.append({"frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],"sourceId":pair["sourceId"],
                        "nativeActorIds":sorted((pair["egoBox"]["nativeActorId"],pair["participantBox"]["nativeActorId"]))})
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as error:
            complete_geometry = False
            reasons.append(str(error))
            # A hash/roster mismatch cannot erase an independently reproducible
            # positive OBB contact. It remains a failure plus evidence gap.
            try:
                geometric.extend({"frameId":frame["frameId"],"simTimeSec":frame["simTimeSec"],**contact}
                                 for contact in recompute_geometry_contacts(geometry))
            except (ValueError,KeyError,TypeError,AttributeError,OverflowError): pass
    if not complete_geometry: reasons.append("continuous plan-bound raw OBB geometry unavailable")
    if not event_clean: reasons.append("native event source/diagnostic evidence unavailable or anomalous")
    bad_diagnostics = (any(diagnostics.get(key, 0) for key in ("invalid", "overflow", "missing", "conflictingDuplicates", "graceExceeded", "pending"))
                       if delivery else any(diagnostics.values()))
    if bad_diagnostics: reasons.append("event delivery integrity insufficient" if delivery else "late/duplicate/invalid/overflow/missing event evidence")
    if delivery and diagnostics.get("graceExceeded",0): reasons.append("event delivery grace exceeded")
    if any(summary.get("droppedCount",0) or summary.get("diagnosticOverflowCount",0) or
           any(event_delivery_anomaly_status(anomaly,delivery) not in {"identical-duplicate","late-within-grace"}
               for anomaly in summary.get("pendingAnomalies",[])) if delivery else
           summary.get("droppedCount",0) or summary.get("diagnosticOverflowCount",0) or summary.get("pendingAnomalies")
           for summary in terminal_safety if summary.get("vehicleId") in (terminal_participants or {records[0][1]["vehicleId"]})):
        event_clean = False; reasons.append("terminal event anomalies/loss")
    # Compare contact occurrence by frame and native pair, not callback count:
    # repeated native impulses and one geometric contact are not additive.
    geom_contacts = {(pair["frameId"],tuple(pair["nativeActorIds"])) for pair in geometric}
    event_contacts = set()
    for event in observed:
        try: event_contacts.add((event["frameId"],tuple(sorted((int(event["actorId"]),int(event["otherActorId"]))))))
        except (ValueError,KeyError,TypeError): pass
    agreement = not observed and not geometric or bool(geom_contacts) and event_contacts == geom_contacts
    if (observed or geometric) and not agreement: reasons.append("geometry/event contact occurrence differs")
    complete = bool(plan_valid and complete_geometry and event_clean and not reasons)
    collision_count = max(len(observed),len(geom_contacts))
    return {"vehicleId":records[0][1]["vehicleId"],"complete":complete,
        "geometryComplete":complete_geometry,"eventPathClean":event_clean,"eventDrainRequired":False,
        "collisionCount":collision_count,"observedEventCount":len(observed),"geometryOverlapCount":len(geom_contacts),
        "status":"failed" if collision_count else "passed" if complete else "inconclusive",
        "pathAgreement":agreement,"reasons":list(dict.fromkeys(reasons)),"eventDiagnostics":diagnostics,
        **({"eventDelivery":deepcopy(delivery)} if delivery else {}),
        "geometryOverlapRefs":geometric,"observedEventRefs":[{"frameId":event["frameId"],
            "sourceId":event.get("sourceId"),"otherActorId":event["otherActorId"],"sequence":event.get("sequence")}for event in observed]}


def _all_collision_complete(records, frozen, terminal_safety=()):
    return _safety_summary(records, frozen, terminal_safety)["complete"]


def _script_records(records, frozen):
    """Only confirmed next-frame receipts; nested trigger intent is not proof."""
    script = frozen["scenario"].get("script", {})
    vehicle = records[0][1]["vehicleId"]
    rules = {r["id"]: r for r in script.get("evaluations", []) if r["actorId"] == vehicle}
    required_lines = {r["stopLineId"] for r in rules.values() if r.get("stopLineId")}
    stop_lines = {s["id"]: s for s in script.get("stopLines", []) if s["id"] in required_lines}
    events, coverage, valid, identities, event_complete = [], [], True, {}, True
    for frame, row, _, _ in records:
        authored = frame.get("authoringFrame", {})
        if type(authored) is not dict:
            valid = event_complete = False
            continue
        envelope = authored.get("sceneScript", {})
        if type(envelope) is not dict:
            valid = event_complete = False
            continue
        confirmed_frame, confirmed_time = authored.get("frame"), authored.get("simulationTime")
        if not (envelope.get("schemaVersion") == "aw-hil.scene-script-frame/2"
                and envelope.get("runId") == frame["runId"] and envelope.get("frameId") == confirmed_frame
                and confirmed_frame == frame["frameId"]+1 and _finite(confirmed_time)
                and math.isclose(confirmed_time, frame["simTimeSec"]+.05, abs_tol=1e-6, rel_tol=0) and envelope.get("simTimeSec") == confirmed_time
                and envelope.get("inputFrameId") == frame["frameId"]):
            valid = False
            event_complete = False
            continue
        if (type(envelope.get("eventReceipts")) is not list or any(type(e) is not dict for e in envelope["eventReceipts"])
                or type(envelope.get("coverage")) is not dict):
            valid = event_complete = False
            continue
        for event in envelope.get("eventReceipts", []):
            if event.get("actorId") != row["vehicleId"]:
                continue
            if event.get("runId") != frame["runId"] or event.get("frame") != confirmed_frame or event.get("simulationTimeS") != confirmed_time:
                valid = False
                event_complete = False
                continue
            if event.get("kind") in {"red-light-violation", "overtaking-start", "overtaking-complete"}:
                rule = rules.get(event.get("ruleId") if event.get("proof") == "native-overtaking-roundtrip/1" else event.get("eventId"), {})
                metric = "red-light-violations" if event["kind"] == "red-light-violation" else "overtaking-time"
                if rule.get("metric") != metric or any(event.get(key) != rule.get(key) for key in ("stopLineId", "targetId")):
                    valid = False
                    event_complete = False
                    continue
                if event.get("state") not in {"triggered", "active", "started", "applied", "completed", "observed"}:
                    valid = event_complete = False
                    continue
            events.append(event)
        red = envelope.get("coverage", {}).get("redLights", [])
        if type(red) is not list or any(type(r) is not dict for r in red):
            valid = False
            continue
        actor_rows = [r for r in red if r.get("actorId") == row["vehicleId"]]
        if not stop_lines or {r.get("stopLineId") for r in actor_rows} != stop_lines.keys() or len(actor_rows) != len(stop_lines):
            valid = False
        for observed in actor_rows:
            stop = stop_lines.get(observed.get("stopLineId"), {})
            if not (observed.get("healthy") is True and observed.get("continuous") is True
                and observed.get("frameId") == confirmed_frame
                and observed.get("simTimeSec") == confirmed_time and observed.get("source") == frame["worldId"]
                and observed.get("observer") == "carla-stop-line-observation" and observed.get("reason") is None
                and observed.get("signalActorId") == stop.get("signalActorId")
                and type(observed.get("nativeSignalActorId")) is int and observed["nativeSignalActorId"] > 0
                and type(observed.get("nativeActorId")) is int and observed["nativeActorId"] > 0
                and observed.get("state") in {"red", "yellow", "green", "off"}
                and _finite(observed.get("signedDistanceM")) and type(observed.get("violated")) is bool):
                valid = False
            identity = (observed.get("nativeActorId"), observed.get("nativeSignalActorId"))
            key = observed.get("stopLineId")
            if key in identities and identities[key] != identity:
                valid = False
            identities[key] = identity
            coverage.append(observed)
    return events, coverage, valid, event_complete


def _observed_collisions(records, terminal_safety, terminal_participants=None, *, policy=None):
    """Return unique observed contacts, including late callback diagnostics.

    This is only a lower bound. A late positive is not lost merely because its
    immutable input-frame receipt was already published.
    """
    if policy is not None:
        return _delivered_collisions(records, terminal_safety, terminal_participants, policy)
    contacts = {}
    frame_ids = {frame["frameId"] for frame, _, _, _ in records}
    anomalies = []
    def retain(event):
        if event["frameId"] not in frame_ids:
            return
        impulse = tuple(event["impulse"][axis] for axis in "xyz")
        contacts.setdefault((event.get("sourceId"), event["frameId"], event["otherActorId"], impulse), event)
    for _, row, _, _ in records:
        for event in row["groundTruth"]["collisions"]:
            retain(event)
        receipt = row["groundTruth"]["coverage"].get("collision", {}).get("receipt", {})
        for anomaly in receipt.get("anomalies", []):
            anomalies.append(anomaly)
            if anomaly.get("event") is not None:
                retain(anomaly["event"])
        geometry=row["groundTruth"]["coverage"].get("geometry")
        try:
            checked=validate_geometry_observation_v2(geometry,None,row["groundTruth"])
            for source in checked["sources"]:
                if source["kind"]!="collision" or source["status"]!="observed":continue
                observation=source["observation"]
                for event in observation.get("events",[]):retain(event)
                for anomaly in observation["callbackReceipt"].get("anomalies",[]):
                    if anomaly not in anomalies:anomalies.append(anomaly)
                    if anomaly.get("event") is not None:retain(anomaly["event"])
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError):pass
    for summary in terminal_safety:
        if summary["vehicleId"] not in (terminal_participants or {records[0][1]["vehicleId"]}):
            continue
        for anomaly in summary["pendingAnomalies"]:
            anomalies.append(anomaly)
            if anomaly.get("event") is not None:
                retain(anomaly["event"])
    return list(contacts.values()), {kind: sum(a["kind"] == kind for a in anomalies)
        for kind in ("late", "duplicate", "invalid", "overflow", "missing")}


def _delivered_collisions(records, terminal_safety, terminal_participants, policy):
    """Only accepted deliveries are positives; diagnostic raw payloads are not."""
    diagnostics = {key:0 for key in ("late", "duplicate", "invalid", "overflow", "missing",
        "identicalDuplicates", "conflictingDuplicates", "withinGrace", "graceExceeded", "pending")}
    try: validate_event_delivery_policy(policy)
    except (ValueError,KeyError,TypeError):
        diagnostics["invalid"] += 1
        return [], diagnostics
    frame_ids = {frame["frameId"] for frame,_,_,_ in records}
    contacts, native_payloads, anomalies = {}, {}, {}
    direct_seen, delivery_diagnostics = set(), set()
    def retain(event, *, direct=False):
        try:
            validate_safety_event(event)
            if event["frameId"] not in frame_ids: return
            raw = native_safety_event(event)
            channel = event.get("channelDelivery")
            if channel is not None:
                if channel["graceFrames"] != policy["graceFrames"]:
                    diagnostics["invalid"] += 1
                if channel["disposition"] not in {"delivered", "late"}: return
                if not channel["withinGrace"]:
                    delivery_diagnostics.add((event["sourceId"],event["sequence"],"graceExceeded"))
            elif direct:
                diagnostics["invalid"] += 1
            identity = (event["sourceId"],event["sequence"])
            if identity in native_payloads and native_payloads[identity] != raw:
                diagnostics["conflictingDuplicates"] += 1
                return
            native_payloads[identity] = raw
            contacts.setdefault(identity, event)
        except (ValueError,KeyError,TypeError,OverflowError): diagnostics["invalid"] += 1
    def direct(events):
        for event in events:
            digest=canonical_hash(event)
            if digest not in direct_seen:
                direct_seen.add(digest);retain(event,direct=True)
    def collect_anomalies(rows):
        for anomaly in rows: anomalies.setdefault(canonical_hash(anomaly),anomaly)
    for _,row,_,_ in records:
        truth=row["groundTruth"];direct(truth["collisions"])
        receipt=truth["coverage"].get("collision",{}).get("receipt",{})
        collect_anomalies(receipt.get("anomalies",[]))
        geometry=truth["coverage"].get("geometry",{})
        if type(geometry) is not dict: continue
        for source in geometry.get("sources",[]):
            if source.get("kind")!="collision" or source.get("status")!="observed": continue
            observation=source.get("observation",{})
            direct(observation.get("events",[]))
            collect_anomalies(observation.get("callbackReceipt",{}).get("anomalies",[]))
    for summary in terminal_safety:
        if summary["vehicleId"] in (terminal_participants or {records[0][1]["vehicleId"]}):
            collect_anomalies(summary["pendingAnomalies"])
    for anomaly in anomalies.values():
        kind=anomaly.get("kind")
        if kind in diagnostics: diagnostics[kind]+=1
        status=event_delivery_anomaly_status(anomaly,policy)
        if status=="identical-duplicate":
            raw=native_safety_event(anomaly["event"])
            if native_payloads.get((raw["sourceId"],raw["sequence"])) == raw:
                diagnostics["identicalDuplicates"]+=1
            else:
                diagnostics["conflictingDuplicates"]+=1
        elif status=="conflicting-duplicate":
            diagnostics["conflictingDuplicates"]+=1
        elif status in {"late-within-grace","late-beyond-grace"}:
            delivery_diagnostics.add((anomaly["sourceId"],anomaly["sequence"],
                "withinGrace" if status=="late-within-grace" else "graceExceeded"))
            retain(anomaly["event"])
        elif status=="pending": diagnostics["pending"]+=1
        elif status=="invalid" and kind!="invalid": diagnostics["invalid"]+=1
        # missing/drop, overflow and corrupt payload copies are diagnostics only.
    for _,_,key in delivery_diagnostics: diagnostics[key]+=1
    if not diagnostics["pending"]: diagnostics.pop("pending")
    return list(contacts.values()),diagnostics


def _checkpoint_trace(frozen, timeline):
    """Verify persisted causal checkpoints independently of final scoring."""
    if not any("safetyVerdictCheckpoint" in frame for frame in timeline): return None
    errors, checkpoints, transitions = [], [], []
    trace = SafetyVerdictTrace(frozen)
    for frame in timeline:
        expected = trace.observe(frame)
        checkpoints.append(expected)
        for row in expected["vehicles"]:
            if row["transition"] is not None:
                transitions.append({"vehicleId":row["vehicleId"],**deepcopy(row["transition"])})
        try:
            actual = validate_safety_verdict_checkpoint(frame.get("safetyVerdictCheckpoint"), frame)
            _need(canonical_hash(actual) == canonical_hash(expected), "safety checkpoint differs from native frame replay")
        except (ValueError,KeyError,TypeError,OverflowError) as error:
            errors.append({"frameId":frame["frameId"],"reason":str(error)})
    return {"contractVersion":"aw-hil.safety-verdict-trace/1","runId":frozen["runId"],
        "source":"recomputed-from-archived-native-frames","verified":not errors,
        "checkpoints":checkpoints,"transitionRefs":transitions,"errors":errors}


def _driving(m, records, frozen, terminal_safety=()):
    refs = [_ref(f, r["vehicleId"]) for f, r, _, _ in records]
    safety = _safety_summary(records, frozen, terminal_safety)
    positive_failure = safety["collisionCount"] > 0
    m.add("collision_count", safety["collisionCount"] if safety["complete"] or positive_failure else None, refs,
          "; ".join(safety["reasons"]) or "continuous raw OBB geometry and native event diagnostics unavailable",
          {**safety,"observationComplete":safety["complete"],"geometricOverlapCount":safety["geometryOverlapCount"]})
    if positive_failure:
        m.metrics[-1]["passed"] = False
    events, red, red_complete, event_complete = _script_records(records, frozen)
    red_events = [e for e in events if e.get("kind") == "red-light-violation"]
    red_count = len({(e.get("actorId"), e.get("stopLineId"), e.get("frame")) for e in red_events})
    observed_crossings = {(r.get("actorId"), r.get("stopLineId"), r.get("frameId")) for r in red if r.get("violated") is True}
    receipt_crossings = {(e.get("actorId"), e.get("stopLineId"), e.get("frame")) for e in red_events}
    if observed_crossings-receipt_crossings:
        red_complete = False
    threshold = m.criteria.get("red_light_violation_count")
    positive_failure = red_count and threshold and red_count > threshold["value"]
    m.add("red_light_violation_count", red_count if red_complete or positive_failure else None, refs,
          "continuous same-Run stop-line/light observations unavailable", {"observationComplete": red_complete})
    complete = all(_coverage(row, "objects") and _coverage(row, "ego")
                   and row["groundTruth"]["coverage"]["objects"].get("scope") == "native-vehicles-and-walkers"
                   for _, row, _, _ in records)
    distances, gaps = [], []
    gap_complete = complete
    for _, row, _, _ in records:
        ego = row["groundTruth"]["ego"]
        for other in row["groundTruth"]["objects"]:
            distances.append(_distance(ego["position"], other["position"]))
            if "dimensions" not in ego:
                gap_complete = False
            else:
                # Circumscribed spheres provide a conservative lower bound;
                # negative values mean possible overlap, not collision proof.
                radius = math.sqrt(sum(v*v for v in _vec(ego["dimensions"])))/2
                other_radius = math.sqrt(sum(v*v for v in _vec(other["dimensions"])))/2
                gaps.append(distances[-1]-radius-other_radius)
    m.add("minimum_center_distance_m", min(distances) if complete and distances else None, refs,
          "complete native target coverage or nonempty target set missing")
    m.add("minimum_gap_m", min(gaps) if gap_complete and gaps else None, refs,
            "native ego/target extents unavailable", {"method": "circumscribed-sphere lower bound", "scope": "native-vehicles-and-walkers"})
    accelerations, jerks = [], []
    ego_complete = all(_coverage(row, "ego") for _, row, _, _ in records)
    for previous, current in zip(records, records[1:]):
        dt = current[0]["simTimeSec"]-previous[0]["simTimeSec"]
        acceleration = (current[1]["groundTruth"]["ego"]["speedMps"]-previous[1]["groundTruth"]["ego"]["speedMps"])/dt
        accelerations.append((current[0]["simTimeSec"], acceleration, dt))
    for previous, current in zip(accelerations, accelerations[1:]):
        jerks.append(abs((current[1]-previous[1])/((current[2]+previous[2])/2)))
    m.add("max_deceleration_mps2", max(0., -min(a[1] for a in accelerations)) if ego_complete and accelerations else None,
          refs, "two consecutive complete native ego observations required")
    m.add("max_jerk_mps3", max(jerks) if ego_complete and jerks else None, refs,
          "three consecutive complete native ego observations required")
    if m.kind == "end_to_end":
        starts = [e for e in events if e.get("kind") == "overtaking-start"]
        finishes = [e for e in events if e.get("kind") == "overtaking-complete"]
        durations = []
        for start in starts:
            finish = next((e for e in finishes if e.get("eventId") == start.get("eventId")
                           and e.get("targetId") == start.get("targetId") and e["frame"] > start["frame"]), None)
            if finish:
                durations.append(finish["simulationTimeS"]-start["simulationTimeS"])
        m.add("overtaking_time_s", max(durations) if event_complete and durations and len(durations) == len(starts) else None,
              refs, "native overtaking start/completion pair unavailable")


def _route_error(position, route):
    best = None
    for start, end in zip(route, route[1:]):
        delta = (end["x"]-start["x"], end["y"]-start["y"])
        square = sum(x*x for x in delta)
        if square == 0:
            continue
        fraction = max(0., min(1., ((position["x"]-start["x"])*delta[0]+(position["y"]-start["y"])*delta[1])/square))
        distance = math.hypot(position["x"]-start["x"]-fraction*delta[0], position["y"]-start["y"]-fraction*delta[1])
        if best is None or distance < best[0]:
            best = distance, math.atan2(delta[1], delta[0])
    return best


def _target(exchange):
    inputs = exchange["input"]["inputs"]
    observation = inputs.get("target_speed") or inputs.get("planning_trajectory")
    if observation is None or observation.get("health") != "healthy":
        return None
    value = observation["data"]
    return value if _finite(value) else value.get("targetSpeedMps") if type(value) is dict else None


def _tracking(m, records, frozen, parameters):
    refs = [_ref(f, r["vehicleId"]) for f, r, _, _ in records]
    targets = [_target(e) for _, _, e, _ in records]
    complete = all(ok and _coverage(r, "ego") and _finite(target) for (_, r, _, ok), target in zip(records, targets))
    errors = [r["groundTruth"]["ego"]["speedMps"]-target for (_, r, _, _), target in zip(records, targets) if _finite(target)]
    m.add("speed_tracking_rmse_mps", _rmse(errors) if complete else None, refs,
          "same-frame selected target speed, ego truth or accepted output unavailable")
    if "overshoot_mps" in SPECIFIC[m.kind]:
        m.add("overshoot_mps", max(0., max(errors)) if complete and errors else None, refs, "speed tracking evidence incomplete")
    stop_distance = None
    stopped = parameters.get("stoppingSpeedMps")
    if complete and stopped is not None:
        first = next((i for i, speed in enumerate(targets) if speed <= stopped), None)
        if first is not None:
            end = next((i for i in range(first, len(records)) if records[i][1]["groundTruth"]["ego"]["speedMps"] <= stopped), None)
            if end is not None:
                stop_distance = sum(_distance(records[i-1][1]["groundTruth"]["ego"]["position"],
                    records[i][1]["groundTruth"]["ego"]["position"]) for i in range(first+1, end+1))
    m.add("stop_distance_m", stop_distance, refs, "stop request and subsequent observed stop unavailable")
    if m.kind != "control":
        return
    vehicle_routes = frozen["scenario"].get("vehicleRoutes")
    route = (next(row["waypoints"] for row in vehicle_routes["routes"] if row["vehicleId"] == m.base["vehicleId"])
             if vehicle_routes is not None else frozen["scenario"].get("route", []))
    route_details = {"routeSource": "scenario.vehicleRoutes" if vehicle_routes is not None else "scenario.route",
                     "vehicleId": m.base["vehicleId"]}
    deviations, headings = [], []
    for _, row, _, ok in records:
        if not ok or not _coverage(row, "ego"):
            break
        ego = row["groundTruth"]["ego"]
        nearest = _route_error(ego["position"], route)
        if nearest:
            deviations.append(nearest[0]); headings.append(_angle(_yaw(ego["orientation"]), nearest[1]))
    m.add("lateral_tracking_rmse_m", _rmse(deviations) if len(deviations) == len(records) else None, refs, "frozen route or ego truth unavailable", route_details)
    m.add("heading_tracking_mae_rad", mean(headings) if len(headings) == len(records) else None, refs, "frozen route or ego truth unavailable", route_details)
    applied = _native_control_complete(records)
    m.add("native_apply_delay_frames", 1 if applied else None, refs, "validated control lacks exact next-native-frame readback")


def _native_control_complete(records):
    for frame, row, exchange, ok in records:
        readback = row.get("controlReadback", {})
        expected = exchange.get("output", {}).get("control", {}) if exchange.get("output") else {}
        if not (ok and set(expected) == {"throttle", "brake", "steer"}
                and readback.get("nativeFrameId") == frame["frameId"]+1
                and all(_finite(readback.get(k)) and abs(readback[k]-v) <= 1e-5 for k, v in expected.items())):
            return False
    return True


def _trajectory(m, records):
    refs = [_ref(f, r["vehicleId"]) for f, r, _, _ in records]
    errors = []
    complete = True
    for frame, _, exchange, ok in records:
        trajectory = (exchange.get("output") or {}).get("trajectory")
        if not ok or not trajectory:
            complete = False
            continue
        matched = 0
        for point in trajectory:
            stamp = frame["simTimeSec"]+point["timeSec"]
            future = next((r for f, r, _, _ in records if math.isclose(f["simTimeSec"], stamp, abs_tol=1e-6, rel_tol=0)), None)
            if future and _coverage(future, "ego"):
                errors.append(_distance(future["groundTruth"]["ego"]["position"], point["positionM"]))
                matched += 1
        # Horizons extending beyond the archive cannot be called fully checked.
        complete = complete and matched == len(trajectory)
    m.add("trajectory_position_rmse_m", _rmse(errors) if complete else None, refs,
          "every predicted trajectory timestamp needs an exact native ego observation",
          {"matchedPointCount": len(errors), "partialRmseM": _rmse(errors)})


def _cloud(m, records, frozen):
    refs = [_ref(f, r["vehicleId"]) for f, r, _, _ in records]
    expected = accepted = 0
    ack_observed = 0
    frozen_vehicles = set(frozen.get("testedVehicleIds", [a["id"] for a in frozen["scenario"]["actors"] if a["role"] == "ego"]))
    for frame, row, exchange, ok in records:
        output = exchange.get("output") or {}
        commands = output.get("commands", [])
        expected += 4
        bsm = exchange["input"]["inputs"].get("cloud_bsm", {}).get("data", {})
        if (not ok or len(frozen_vehicles) != 4 or len(commands) != 4
                or {c["vehicleId"] for c in commands} != frozen_vehicles
                or {v["vehicleId"] for v in bsm.get("vehicles", [])} != frozen_vehicles):
            continue
        # Software stage ACKs from composition are not a native vehicle ACK.
        acks = row.get("events", [])
        if frozen.get("mode") == "cloud-four":
            constraint_ack = exchange.get("constraintAck", {})
            native_ack = exchange.get("nativeAck", {})
            bound = frozen.get("cloudBinding", {})
            receipt = exchange.get("serviceReceipt", {})
            service_bound = (type(receipt) is dict and receipt.get("contractVersion") == "aw-hil.cloud-exam-run/1"
                and receipt.get("runId") == frame["runId"] and receipt.get("frameId") == frame["frameId"]
                and receipt.get("simTimeSec") == frame["simTimeSec"] and receipt.get("binding") == bound
                and receipt.get("commands") == commands and receipt.get("state") == "awaiting-constraint-ack"
                and type(receipt.get("auditHash")) is str and len(receipt["auditHash"]) == 64)
            def ack_request(envelope, stage):
                if type(envelope) is not dict:
                    return None
                request, received = envelope.get("request", {}), envelope.get("receipt", {})
                if not (type(request) is dict and type(received) is dict and type(received.get("acks")) is dict
                    and request.get("contractVersion") == "aw-hil.cloud-command-acks/1" and request.get("runId") == frame["runId"]
                    and request.get("frameId") == frame["frameId"] and request.get("simTimeSec") == frame["simTimeSec"]
                    and request.get("stage") == stage and type(request.get("acks")) is list and len(request["acks"]) == 4
                    and all(type(a) is dict for a in request["acks"])
                    and {a.get("vehicleId") for a in request["acks"]} == frozen_vehicles
                    and received.get("contractVersion") == "aw-hil.cloud-exam-run/1" and received.get("runId") == frame["runId"]
                    and received.get("frameId") == frame["frameId"] and received.get("simTimeSec") == frame["simTimeSec"]
                    and received.get("binding") == bound and received.get("acks", {}).get(stage) == request
                    and received.get("state") in ({"awaiting-native-ack", "degraded"} if stage == "constraint-applied" else {"ready", "degraded"})):
                    return None
                return request
            applied = ack_request(constraint_ack, "constraint-applied")
            native = ack_request(native_ack, "native-readback")
            if not service_bound or applied is None or native is None:
                acks = []
            else:
                applied_valid = all(a.get("commandHash") == canonical_hash(next(c for c in commands if c["vehicleId"] == a["vehicleId"]))
                    and a.get("accepted") is True and a.get("nativeFrameId") is None and a.get("source") == "vehicle-constraint-router"
                    for a in applied["acks"])
                # Verify every reported native ACK against the corresponding
                # archived vehicle's own validated controller/readback pair.
                acks = []
                if applied_valid:
                    for ack in native["acks"]:
                        vehicle_row = next(r for r in frame["vehicles"] if r["vehicleId"] == ack["vehicleId"])
                        controllers = [e for e in vehicle_row["exchanges"] if (e.get("output") or {}).get("type") == "control"]
                        actual_applied = len(controllers) == 1 and _native_control_complete([(frame, vehicle_row, controllers[0], controllers[0].get("status") == "ok")])
                        if actual_applied:
                            acks.append({**ack, "kind": "cloud-native-ack", "runId": frame["runId"],
                                "frameId": frame["frameId"], "simTimeSec": frame["simTimeSec"]})
        for command in commands:
            matches = [a for a in acks if a.get("kind") == "cloud-native-ack" and a.get("runId") == frame["runId"]
                   and a.get("vehicleId") == command["vehicleId"] and a.get("frameId") == frame["frameId"]
                   and a.get("simTimeSec") == frame["simTimeSec"] and type(a.get("accepted")) is bool
                   and a.get("commandHash") == canonical_hash(command) and a.get("source") == "carla-control-readback"
                   and a.get("nativeFrameId") == frame["frameId"]+1]
            if len(matches) == 1:
                ack_observed += 1
                accepted += matches[0]["accepted"]
    m.add("command_latency_p95_ms", _p95([e["latencyMs"] for _, _, e, ok in records if ok]), refs,
          "accepted measured cloud exchange unavailable")
    m.add("ack_rate", accepted/expected if expected and ack_observed == expected else None, refs,
          "every command requires native applied-control ACK; software composition ACK insufficient",
          {"nativeAccepted": accepted, "nativeObserved": ack_observed, "expected": expected})
    observation=measure_conflict_truth([frame for frame, _, _, _ in records],frozen_vehicles,
        frozen.get('cloudBinding',{}).get('constraints'))
    truth_refs=[_ref(frame,vehicle)for frame, _, _, _ in records for vehicle in sorted(frozen_vehicles)]
    details={'source':'archived-native-ego-centre-samples','coordinate':'world-ENU-xy','boundary':'included',
        'semantics':'per-zone vehicle-pair sampled occupancy episodes; not collision or swept-volume proof',
        'samplePeriodSec':.05,'zones':observation['zones']}
    m.add('conflict_count',observation['conflictCount'],truth_refs,observation['reason'],details)
    m.add('order_violation_count',observation['orderViolationCount'],truth_refs,observation['reason'],details)
    m.add('shared_passage_completion_rate',observation['sharedPassageCompletionRate'],truth_refs,
          'one shared zone needs all four observed outside-entry-exit passages; approach zones cannot substitute',details)


def _merge_script_collision_failures(frozen, timeline, terminal_safety, result):
    """Merge same-input-frame dual safety observations into collision rules.

    Separated OBB rows are observations, not collision events. A zero requires
    continuous plan-bound raw boxes plus clean callback diagnostics; no event
    drain watermark is required. Positive contacts fail regardless of threshold.
    """
    script = frozen["scenario"].get("script", {})
    if script.get("schemaVersion") != "aw-hil.scene-script/1": return result
    updated, all_proved = False, True
    for rule in script.get("evaluations", []):
        if type(rule) is not dict or rule.get("metric") != "collision-count": continue
        vehicle = rule.get("actorId")
        records=[]
        for frame in timeline:
            rows=[row for row in frame["vehicles"] if row["vehicleId"]==vehicle]
            if len(rows)==1: records.append((frame,rows[0],{},True))
        if len(records)!=len(timeline): all_proved=False;continue
        safety=_safety_summary(records,frozen,terminal_safety)
        participant_ids={source["participantId"]for source in frozen.get("safetyObservation",{}).get("expectedSources",[])if source["kind"]=="collision"}
        observed,_=_observed_collisions(records,terminal_safety,participant_ids or None,
            policy=frozen.get("safetyObservation",{}).get("eventDelivery"))
        native=[]
        for event in observed:
            frame,row,_,_=next(record for record in records if record[0]["frameId"]==event["frameId"])
            receipt=row["groundTruth"]["coverage"].get("collision",{}).get("receipt",{})
            sources=[source for source in receipt.get("sources",[]) if source.get("sourceId")==event.get("sourceId")
                     and source.get("sourceClass")=="carla-event-only" and source.get("sensorId") is not None]
            identities=[actor.get("nativeActorId") for actor in frame.get("authoringFrame",{}).get("actors",[]) if actor.get("actorId")==vehicle]
            if (event.get("contractVersion")=="aw-hil.safety-event/1" and len(sources)==1
                    and (bool(frozen.get("safetyObservation")) or len(identities)==1 and event.get("actorId")==str(identities[0]))
                    and math.isclose(event.get("nativeTimestampSec",-1),frame["simTimeSec"],abs_tol=1e-6,rel_tol=0)):
                native.append({**event,"simTimeSec":frame["simTimeSec"]})
        geometry=safety["geometryOverlapRefs"]
        positive=bool(native or geometry)
        if not positive and not safety["complete"]: all_proved=False;continue
        metric={"id":rule.get("id"),"metric":"collision-count","required":rule.get("required")is True,
            "comparison":rule.get("comparison"),"threshold":rule.get("threshold"),
            "actual":max(len(native),safety["geometryOverlapCount"]) if positive else 0,
            "passed":False if positive else True,"status":"available",
            "reason":"observed native collision or geometric overlap is a safety failure" if positive else None,
            "runId":frozen["runId"],"observationComplete":safety["complete"],
            "semantics":"observed-lower-bound" if positive else "continuous-plan-bound-native-obb-and-clean-events",
            "sourceFrameRefs":[{"runId":frozen["runId"],"vehicleId":vehicle,"frame":frame["frameId"],"simulationTime":frame["simTimeSec"]}
                for frame,_,_,_ in records] if not positive else [{"runId":frozen["runId"],"vehicleId":vehicle,"frame":event["frameId"],"simulationTime":event["simTimeSec"]}for event in [*native,*geometry]],
            "sourceEventRefs":[{"runId":frozen["runId"],"vehicleId":vehicle,"eventId":event["sourceId"]+":"+str(event["sequence"]),
                "frame":event["frameId"],"simulationTime":event["simTimeSec"],"sourceId":event["sourceId"],"sequence":event["sequence"],
                "nativeTimestampSec":event["nativeTimestampSec"],"source":"archived-native-collision-callback"}for event in native],
            "geometryOverlapRefs":geometry,"eventDiagnostics":safety["eventDiagnostics"],"safetyEvidenceGaps":safety["reasons"],"eventDrainRequired":False}
        metrics=result.setdefault("metrics",[]);index=next((i for i,item in enumerate(metrics)if item.get("id")==rule.get("id")),None)
        if index is None:metrics.append(metric)
        else:metrics[index]=metric
        updated=True;all_proved=all_proved and safety["complete"]
    if updated:
        if all_proved and all(rule.get("metric")=="collision-count" for rule in script.get("evaluations",[])):
            result["errors"]=[error for error in result.get("errors",[]) if error!="event evidence is missing; zero events cannot prove a result"]
        metrics=result["metrics"]
        result["verdict"]="failed" if any(item.get("passed")is False for item in metrics) else "blocked" if result.get("errors") else "inconclusive" if any(item.get("status")!="available" for item in metrics) else "passed"
        result["status"]="complete" if all(item.get("status")=="available" for item in metrics) and not result.get("errors") else "incomplete"
    return result


def _evaluate_frozen_script(frozen, timeline):
    """Project confirmed v2 frames into the existing published script scorer."""
    script = frozen["scenario"].get("script")
    if not script:
        return None
    frames, events, coverage = [], [], []
    for recorded in timeline:
        authored = recorded.get("authoringFrame", {})
        envelope = authored.get("sceneScript", {})
        frame, stamp = authored.get("frame"), authored.get("simulationTime")
        valid = (type(envelope) is dict and envelope.get("schemaVersion") == "aw-hil.scene-script-frame/2"
            and envelope.get("runId") == frozen["runId"] and envelope.get("inputFrameId") == recorded["frameId"]
            and frame == recorded["frameId"]+1 and envelope.get("frameId") == frame
            and _finite(stamp) and envelope.get("simTimeSec") == stamp
            and math.isclose(stamp, recorded["simTimeSec"]+.05, abs_tol=1e-6, rel_tol=0))
        if not valid:
            return {"schemaVersion": "aw-hil.scene-script-evaluation/1", "runId": frozen["runId"],
                "verdict": "blocked", "status": "blocked", "metrics": [], "errors": ["missing or mismatched native-confirmed v2 sceneScript frame"]}
        frame_row = {"runId": frozen["runId"], "worldId": recorded["worldId"], "frame": frame, "simulationTime": stamp,
            "participants": deepcopy(authored.get("actors", []))}
        frames.append(frame_row)
        observed = envelope.get("coverage", {})
        coverage.append({"runId": frozen["runId"], "frameId": frame, "simTimeSec": stamp, **deepcopy(observed)})
        receipts = envelope.get("eventReceipts", [])
        if type(receipts) is not list:
            return {"verdict": "blocked", "status": "blocked", "metrics": [], "errors": ["native receipt list invalid"]}
        for index, receipt in enumerate(receipts):
            if (type(receipt) is not dict or receipt.get("runId") != frozen["runId"] or receipt.get("frame") != frame
                or receipt.get("simulationTimeS") != stamp or type(receipt.get("eventId")) is not str):
                return {"verdict": "blocked", "status": "blocked", "metrics": [], "errors": ["native receipt Run/frame/time invalid"]}
            events.append({**deepcopy(receipt), "sourceEventId": receipt["eventId"],
                "eventId": f"{receipt['eventId']}:{receipt.get('kind')}:{frame}:{index}", "simulationTime": stamp, "nativeConfirmed": True})
    return evaluate_scene_script(script, {"runId": frozen["runId"], "archiveRunId": frozen["runId"],
        "frames": frames, "events": events, "observationCoverage": coverage})


def evaluate_exam(frozen, timeline, *, thresholds=None, events=None, incidents=None):
    """Evaluate a verified archive, retaining unavailable metrics and frame refs.

    ``thresholds`` exists only for API compatibility: callers cannot override a
    frozen Run's criteria. Its value, when supplied, must equal frozen criteria.
    """
    _need(type(frozen) is dict and frozen.get("contractVersion") in {"aw-hil.exam-run/1","aw-hil.exam-run/2"}, "invalid frozen exam contract")
    original_objects = {o["id"]: o for o in frozen["objects"]}
    tested_ids = frozen.get("testedAlgorithmIds", list(original_objects))
    _need(type(tested_ids) is list and bool(tested_ids) and len(set(tested_ids)) == len(tested_ids)
        and set(tested_ids) <= original_objects.keys(), "tested algorithm set must be a nonempty exact object subset")
    kinds = {original_objects[identity]["type"] for identity in tested_ids}
    criteria = validate_exam_criteria(frozen["evaluation"], kinds)
    _need(thresholds is None or thresholds == criteria, "cannot override immutable Run criteria")
    result = {"contractVersion": "aw-hil.exam-evaluation/1", "runId": frozen["runId"],
        "status": "insufficient-evidence", "verdict": "inconclusive", "types": {}, "metrics": [],
        "frameRefs": [], "gaps": [], "productionAccepted": False}
    try:
        events = [] if events is None else events
        _need(type(events) is list, "immutable switch ledger must be a list")
        grouped = _rows(frozen, timeline, events)
        incidents = [] if incidents is None else incidents
        _need(type(incidents) is list, "same-Run incident list required")
        terminal_safety = []
        vehicles = set(frozen.get("testedVehicleIds", [a["id"] for a in frozen["scenario"]["actors"] if a["role"] == "ego"]))
        safety_participants = {source["participantId"] for source in frozen.get("safetyObservation",{}).get("expectedSources",[]) if source["kind"]=="collision"} or vehicles
        for incident in incidents:
            _need(type(incident) is dict and incident.get("runId") == frozen["runId"], "incident Run differs")
            if "safetyObservationTerminal" in incident:
                _need(incident.get("vehicleId") in safety_participants, "terminal safety vehicle differs")
                terminal_safety.append(validate_safety_terminal(incident["safetyObservationTerminal"], frozen["runId"], incident["vehicleId"]))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as error:
        result["gaps"].append({"code": "invalid-or-incomplete-evidence", "reason": str(error)})
        return result
    all_objects = {o["id"]: o for o in frozen["objects"]}
    tested_versions = set(tested_ids)
    for event in events:
        candidate = object_from_identity(event["frozenShadow"]["candidate"])
        if candidate["id"] in all_objects and all_objects[candidate["id"]] != candidate:
            result["gaps"].append({"code": "invalid-switch-ledger", "reason": "replacement identity reused with another version"})
            return result
        all_objects[candidate["id"]] = candidate
        if event["frozenShadow"]["active"]["algorithmId"] in tested_versions:
            tested_versions.add(candidate["id"])
    result["events"] = deepcopy(events)
    result["testedAlgorithmIds"] = deepcopy(tested_ids)
    result["supportStages"] = []
    support_failed = False
    for (identity, vehicle), records in grouped.items():
        if identity in tested_versions:
            continue
        obj = all_objects[identity]
        accepted = sum(ok for _, _, _, ok in records)
        result["supportStages"].append({"algorithmId": identity, "implementationVersion": obj["version"],
            "configurationHash": obj["configurationHash"], "type": obj["type"], "vehicleId": vehicle,
            "tested": False, "acceptedFrames": accepted, "expectedFrames": len(records),
            "frameRefs": [_ref(f, vehicle) for f, _, _, _ in records]})
        if accepted != len(records):
            support_failed = True
            result["gaps"].append({"code": "support-stage-rejected", "algorithmId": identity, "vehicleId": vehicle,
                "reason": "a required same-frame support output was rejected; downstream score cannot pass"})
    for obj in all_objects.values():
        if obj["id"] not in tested_versions:
            continue
        kind = obj["type"]
        for (identity, vehicle), records in grouped.items():
            if identity != obj["id"]:
                continue
            base = {"algorithmId": identity, "implementationVersion": obj["version"],
                    "configurationHash": obj["configurationHash"], "vehicleId": vehicle, "type": kind}
            measurements = _Measurements(kind, criteria["thresholds"][kind], base)
            refs = [_ref(f, vehicle) for f, _, _, _ in records]
            accepted = sum(ok for _, _, _, ok in records)
            measurements.add("response_rate", accepted/len(records), refs)
            measurements.add("rejected_count", len(records)-accepted, refs)
            measurements.add("latency_p95_ms", _p95([e["latencyMs"] for _, _, e, _ in records]), refs)
            parameters = criteria.get("parameters", {})
            if kind == "perception":
                _perception(measurements, records, parameters)
            elif kind == "localization":
                _localization(measurements, records, parameters)
            elif kind in {"planning", "end_to_end"}:
                _driving(measurements, records, frozen, terminal_safety)
                _trajectory(measurements, records)
                if kind == "end_to_end":
                    _tracking(measurements, records, frozen, parameters)
            elif kind == "control":
                _tracking(measurements, records, frozen, parameters)
            else:
                _cloud(measurements, records, frozen)
            result["metrics"].extend(measurements.metrics)
            result["frameRefs"].extend(refs)
            selected = [m for m in measurements.metrics if m["threshold"] is not None]
            missing = [m for m in selected if m["status"] == "unavailable"]
            failed = [m for m in selected if m["passed"] is False]
            safety_gaps = []
            if kind == "perception" and not all(ok and _coverage(r, "objects")
                    and r["groundTruth"]["coverage"]["objects"].get("scope") == "native-vehicles-and-walkers"
                    for _, r, _, ok in records):
                safety_gaps.append("complete same-frame native vehicle/walker truth unavailable")
            if kind in {"localization", "control", "planning", "end_to_end"} and not all(_coverage(r, "ego") for _, r, _, _ in records):
                safety_gaps.append("complete same-frame native ego truth unavailable")
            if kind in {"planning", "end_to_end"} and not _all_collision_complete(records, frozen, terminal_safety):
                safety_gaps.append("continuous plan-bound geometry or native event diagnostics incomplete")
            if kind in {"planning", "end_to_end"} and any(r.get("metric") == "red-light-violations"
                    and r.get("actorId") == vehicle for r in frozen["scenario"].get("script", {}).get("evaluations", [])):
                if not _script_records(records, frozen)[2]:
                    safety_gaps.append("continuous native red-light/stop-line coverage unavailable")
            if kind == "control" or kind == "end_to_end" and obj.get("outputMode") == "control":
                if not _native_control_complete(records):
                    safety_gaps.append("accepted output has no matching next-native-frame control readback")
            if kind == "cloud_control":
                for key in ("ack_rate", "conflict_count", "order_violation_count"):
                    if next(item for item in measurements.metrics if item["metricId"] == key)["status"] == "unavailable":
                        safety_gaps.append("cloud native ACK/conflict/order observation incomplete: "+key)
            verdict = "failed" if failed else "inconclusive" if missing or safety_gaps or accepted != len(records) else "passed"
            result["types"].setdefault(kind, []).append({**base, "verdict": verdict,
                "metricIds": [m["metricId"] for m in selected], "acceptedFrames": accepted, "expectedFrames": len(records)})
            for item in missing:
                result["gaps"].append({**base, "code": "metric-unavailable", "metricId": item["metricId"], "reason": item["reason"]})
            for reason in safety_gaps:
                result["gaps"].append({**base, "code": "safety-coverage-unavailable", "reason": reason})
            if accepted != len(records):
                result["gaps"].append({**base, "code": "algorithm-rejected", "reason": "one or more same-frame outputs rejected",
                    "receipts": [{"frameId": f["frameId"], "reason": e.get("reason"), "safety": deepcopy(e.get("safety"))} for f, _, e, ok in records if not ok]})
    verdicts = [v["verdict"] for entries in result["types"].values() for v in entries]
    result["verdict"] = "failed" if "failed" in verdicts else "inconclusive" if support_failed or "inconclusive" in verdicts else "passed"
    if any(metric.get("metricId") == "collision_count" and metric.get("value", 0) not in (None, 0)
           for metric in result.get("metrics", [])):
        result["verdict"] = "failed"
    if frozen.get("contractVersion") == "aw-hil.exam-run/2":
        # Safety is independent of selected quality metrics and centre-zone
        # occupancy. Any participant event/OBB contact fails the formal Run.
        safety_results=[]
        for vehicle in sorted(vehicles):
            records=[(frame,next(row for row in frame["vehicles"] if row["vehicleId"]==vehicle),{},True) for frame in timeline]
            summary=_safety_summary(records,frozen,terminal_safety);safety_results.append(summary)
            if not summary["complete"]:
                result["gaps"].append({"code":"safety-evidence-incomplete","vehicleId":vehicle,
                    "reason":"; ".join(summary["reasons"]),"eventDiagnostics":summary["eventDiagnostics"]})
        result["safetyObservation"]={"contractVersion":"aw-hil.safety-evaluation/2","vehicles":safety_results,
            "complete":all(item["complete"] for item in safety_results),"eventDrainRequired":False}
        if any(item["collisionCount"] for item in safety_results):result["verdict"]="failed"
        elif any(not item["complete"] for item in safety_results) and result["verdict"]!="failed":result["verdict"]="inconclusive"
    result["algorithmVerdict"] = result["verdict"]
    script_result = _evaluate_frozen_script(frozen, timeline)
    if script_result is not None:
        script_result = _merge_script_collision_failures(frozen, timeline, terminal_safety, script_result)
        result["scriptEvaluation"] = script_result
        result["sceneVerdict"] = script_result["verdict"]
        if script_result["verdict"] == "failed":
            result["verdict"] = "failed"
        elif script_result["verdict"] != "passed":
            if result["verdict"] != "failed":
                result["verdict"] = "inconclusive"
            result["gaps"].append({"code": "script-evidence-unavailable", "reason": "frozen script rules lack complete native observations",
                "errors": script_result.get("errors", [])})
    if any("safetyVerdictCheckpoint" in frame for frame in timeline):
        try:
            trace_result = _checkpoint_trace(frozen, timeline)
            result["safetyVerdictTrace"] = trace_result
            if not trace_result["verified"]:
                result["gaps"].append({"code":"safety-checkpoint-invalid","reason":"persisted checkpoints differ from native evidence replay",
                    "frames":trace_result["errors"]})
                if result["verdict"] != "failed": result["verdict"] = "inconclusive"
        except (ValueError,KeyError,TypeError,OverflowError) as error:
            result["gaps"].append({"code":"safety-checkpoint-invalid","reason":str(error)})
            if result["verdict"] != "failed": result["verdict"] = "inconclusive"
    result["status"] = "failed" if result["verdict"] == "failed" else "insufficient-evidence" if result["gaps"] else "complete"
    # Common frame refs are unique; per-metric refs retain exact provenance.
    result["frameRefs"] = list({(r["vehicleId"], r["frameId"]): r for r in result["frameRefs"]}.values())
    return result
