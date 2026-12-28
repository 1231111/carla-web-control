"""Pure evaluator protocol fixtures; no CARLA, production or optical proof."""
from copy import deepcopy
import math
from pathlib import Path
import sys
import unittest

SERVICE = next(p for p in Path(__file__).resolve().parents if (p / "app/main.py").is_file())
ROOT = next(p for p in SERVICE.parents if (p / "cluster_runtime").is_dir())
for path in (ROOT, SERVICE):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from cluster_runtime.exam_contracts import canonical_hash, output_header
from cluster_runtime.input_catalog import fixed_check_frame, CATALOG
from modules.platform.modules.evaluation.api.exam import evaluate_exam, metric_catalog, validate_exam_criteria
from modules.platform.modules.evaluation.domain.exam_evaluation import _match


SELECTED = {"perception": ["camera_image"], "localization": ["gnss", "imu"],
    "planning": ["ego_state", "perception_objects", "route_waypoints"],
    "control": ["ego_state", "target_speed"], "end_to_end": ["camera_image", "target_speed"],
    "cloud_control": ["cloud_bsm"]}


def vector(x=0., y=0., z=0.):
    return dict(x=x, y=y, z=z)


def criteria(kind, metric, value, **parameters):
    spec = metric_catalog()[kind][metric]
    if kind == "perception":
        parameters = {"perceptionMaxDistanceM": 2., "perceptionRegion": {"coordinate": "world",
            "min": vector(-20, -20, -5), "max": vector(20, 20, 5), "categories": ["vehicle", "pedestrian"]}, **parameters}
    return {"contractVersion": "aw-hil.exam-criteria/1", "thresholds": {kind: {metric: {**spec, "value": value}}}, "parameters": parameters}


def target(identity="native-1", x=1., category="vehicle", y=0.):
    return {"id": identity, "class": category, "position": vector(x, y), "dimensions": vector(2, 2, 2),
            "headingRad": 0., "velocity": vector()}


def detected(identity="detection-1", x=1., category="vehicle", y=0.):
    return {"id": identity, "category": category, "positionM": vector(x, y), "dimensionsM": vector(2, 2, 2),
            "headingRad": 0., "velocityMps": vector(), "confidence": 1.}


def fixture(kind="perception", count=3, metric="recall", threshold=1., **parameters):
    selection = [dict(inputId=key, frequencyHz=20., required=True) for key in SELECTED[kind]]
    obj = {"id": "algorithm-1", "type": kind, "version": "fixture-version", "configurationHash": "a"*64,
           "selectedInputs": selection, "deadlineMs": 500., "outputMode": "control" if kind in {"end_to_end", "control"} else "trajectory"}
    frozen = {"contractVersion": "aw-hil.exam-run/1", "runId": "run-1", "frameCount": count, "objects": [obj],
        "evaluation": criteria(kind, metric, threshold, **parameters),
        "scenario": {"actors": [{"id": "ego", "role": "ego"}], "route": [vector(), vector(30)]}}
    frames = []
    for index in range(count):
        frame, stamp = 100+index, 5.+index*.05
        request = fixed_check_frame(kind, selection)
        request.update(runId="run-1", vehicleId="ego", frameId=frame, simTimeSec=stamp, deadlineMs=500.)
        for observation in request["inputs"].values():
            observation.update(frameId=frame, simTimeSec=stamp)
        response = output_header(request, kind)
        if kind == "perception":
            response["objects"] = [detected()]
        elif kind == "localization":
            response.update(pose={"positionM": vector(), "orientationRad": vector()}, velocityMps=vector(), confidence=1.)
        elif kind == "planning":
            response.update(behavior="stop", trajectory=[{"timeSec": 0., "positionM": vector(), "headingRad": 0., "speedMps": 0.}], targetSpeedMps=0.)
        elif kind in {"control", "end_to_end"}:
            response["control"] = {"throttle": 0., "brake": 1., "steer": 0.}
        else:
            response["commands"] = [{"vehicleId": v["vehicleId"], "action": "stop", "targetSpeedMps": 0.,
                "targetLane": None, "priority": 0, "validUntilFrame": frame+1} for v in request["inputs"]["cloud_bsm"]["data"]["vehicles"]]
        truth = {"contractVersion": "aw-hil.ground-truth/1", "runId": "run-1", "vehicleId": "ego", "frameId": frame,
            "simTimeSec": stamp, "ego": {"position": vector(), "orientation": {"roll": 0., "pitch": 0., "yaw": 0.},
                "velocity": vector(), "speedMps": 0.}, "objects": [target()], "trafficLights": [], "collisions": [],
            "coverage": {"objects": {"complete": True, "source": "carla-actor-snapshot", "scope": "native-vehicles-and-walkers"},
                "ego": {"complete": True, "source": "carla-actor-snapshot"}, "trafficLights": {"complete": True, "source": "carla-native-get-state"},
                "collision": {"complete": False, "sensorId": 47, "reason": "event callback has no native drain watermark"}}}
        exchange = {"algorithmId": obj["id"], "implementationVersion": obj["version"], "configurationHash": obj["configurationHash"],
            "input": request, "output": response, "latencyMs": 12., "status": "ok", "reason": ""}
        row = {"vehicleId": "ego", "groundTruth": truth, "exchanges": [exchange],
            "control": {"throttle": 0., "brake": 1., "steer": 0.}, "events": []}
        frames.append({"contractVersion": "aw-hil.exam-evidence-frame/1", "runId": "run-1", "frameId": frame,
            "simTimeSec": stamp, "worldId": "17", "vehicles": [row]})
    return frozen, frames


def measurement(result, identity):
    return next(m for m in result["metrics"] if m["metricId"] == identity)


def row(frame):
    return frame["vehicles"][0]


def exchange(frame):
    return row(frame)["exchanges"][0]


def four_different_control_routes():
    frozen, frames = fixture('control', 3, 'lateral_tracking_rmse_m', .1)
    vehicles=['ego','v2','v3','v4']
    routes=[[vector(-20,0),vector(20,0)],[vector(0,-20),vector(0,20)],
            [vector(20,10),vector(-20,10)],[vector(30,20),vector(30,-20)]]
    poses=[lambda i:vector(-10+i,0),lambda i:vector(0,-10+i),
           lambda i:vector(10-i,10),lambda i:vector(30,10-i)]
    frozen.update(mode='cloud-four',testedVehicleIds=vehicles)
    frozen['scenario']['actors']=[{'id':v,'role':'ego' if i==0 else 'traffic'}for i,v in enumerate(vehicles)]
    frozen['scenario']['route']=deepcopy(routes[0])
    frozen['scenario']['vehicleRoutes']={'contractVersion':'aw-hil.cloud-vehicle-routes/1',
        'routes':[{'vehicleId':v,'waypoints':r}for v,r in zip(vehicles,routes)]}
    frozen['evaluation']['thresholds']['control']['heading_tracking_mae_rad']={'operator':'<=','unit':'rad','value':.01}
    for index, frame in enumerate(frames):
        original=deepcopy(row(frame));frame['vehicles']=[]
        for vehicle,pose,yaw in zip(vehicles,poses,(0.,math.pi/2,math.pi,-math.pi/2)):
            item=deepcopy(original);item['vehicleId']=vehicle
            truth=item['groundTruth'];truth['vehicleId']=vehicle
            truth['ego'].update(position=pose(index),orientation={'roll':0.,'pitch':0.,'yaw':yaw})
            e=item['exchanges'][0];e['input']['vehicleId']=e['output']['vehicleId']=vehicle
            e['input']['inputs']['ego_state']['data']=deepcopy(truth['ego'])
            item['controlReadback']={'nativeFrameId':frame['frameId']+1,**item['control']}
            frame['vehicles'].append(item)
    return frozen,frames


class ExamEvaluatorTests(unittest.TestCase):
    def test_perception_numbers_category_distance_matching_and_frame_trace(self):
        frozen, frames = fixture(count=1, metric="recall", threshold=1.)
        row(frames[0])["groundTruth"]["objects"] = [target("one", 0), target("two", 4), target("walker", 8, "pedestrian")]
        exchange(frames[0])["output"]["objects"] = [detected("a", .5), detected("b", 4.5), detected("c", 8, "vehicle")]
        result = evaluate_exam(frozen, frames)
        self.assertEqual(measurement(result, "true_positive")["value"], 2)
        self.assertEqual(measurement(result, "false_positive")["value"], 1)
        self.assertEqual(measurement(result, "false_negative")["value"], 1)
        self.assertAlmostEqual(measurement(result, "position_rmse_m")["value"], .5)
        self.assertEqual(result["verdict"], "failed")
        self.assertEqual(measurement(result, "recall")["frameRefs"][0]["frameId"], 100)
        self.assertFalse(result["productionAccepted"])

    def test_maximum_matching_does_not_reuse_nearest_detection(self):
        frozen, frames = fixture(count=1)
        # Greedy nearest-only consumes x=1 for target0; augmenting must reassign.
        row(frames[0])["groundTruth"]["objects"] = [target("t0", 0), target("t1", 2.5)]
        exchange(frames[0])["output"]["objects"] = [detected("a", 1), detected("b", -1.5)]
        self.assertEqual(measurement(evaluate_exam(frozen, frames), "true_positive")["value"], 2)

    def test_iterative_assignment_handles_dense_augmenting_paths_without_call_stack_limit(self):
        # Force a low call-stack limit to expose recursive implementations with
        # a modest meaningful frame; the public wire permits up to1024 objects.
        truth = [target("t"+str(i), 0.) for i in range(96)]
        detections = [detected("d"+str(i), 0.) for i in range(96)]
        previous = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(80)
            matches = _match(truth, detections, 1.)
        finally:
            sys.setrecursionlimit(previous)
        self.assertEqual(len(matches), 96)
        self.assertEqual(len({j for _, j in matches}), 96)

    def test_roi_excludes_distant_native_world_and_other_categories(self):
        frozen, frames = fixture(count=1)
        row(frames[0])["groundTruth"]["objects"] += [target("outside", 200), target("bike", 2, "bicycle")]
        result = evaluate_exam(frozen, frames)
        self.assertEqual(measurement(result, "false_negative")["value"], 0)
        self.assertEqual(measurement(result, "recall")["details"]["excludedTruth"], 2)
        self.assertEqual(result["verdict"], "passed")

    def test_missing_truth_coverage_never_passes_and_empty_denominator_undefined(self):
        frozen, frames = fixture()
        row(frames[1])["groundTruth"]["coverage"]["objects"]["complete"] = False
        self.assertEqual(evaluate_exam(frozen, frames)["verdict"], "inconclusive")
        for frame in frames:
            row(frame)["groundTruth"]["coverage"]["objects"]["complete"] = True
            row(frame)["groundTruth"]["objects"] = []
            exchange(frame)["output"]["objects"] = []
        result = evaluate_exam(frozen, frames)
        self.assertIsNone(measurement(result, "recall")["value"])
        self.assertEqual(measurement(result, "false_positive")["value"], 0)

    def test_tracking_id_switch_and_missed_frame_reduce_continuity(self):
        frozen, frames = fixture(count=3, metric="tracking_continuity", threshold=1.)
        exchange(frames[1])["output"]["objects"] = []
        exchange(frames[2])["output"]["objects"][0]["id"] = "changed"
        result = evaluate_exam(frozen, frames)
        self.assertEqual(measurement(result, "tracking_continuity")["value"], 0.)
        self.assertEqual(measurement(result, "id_switch_count")["value"], 1)

    def test_localization_wrapped_heading_drift_and_stable_recovery(self):
        frozen, frames = fixture("localization", 4, "recovery_time_s", 1.,
            localizationRecoveryErrorM=.5, localizationRecoveryStableFrames=2)
        for index, frame in enumerate(frames):
            row(frame)["groundTruth"]["ego"]["orientation"]["yaw"] = math.pi-.1
            out = exchange(frame)["output"]
            out["pose"]["orientationRad"]["z"] = -math.pi+.1
            out["pose"]["positionM"]["x"] = [0., 2., .1, .2][index]
        result = evaluate_exam(frozen, frames)
        self.assertAlmostEqual(measurement(result, "heading_mae_rad")["value"], .2)
        self.assertEqual(measurement(result, "drift_m")["value"], 2.)
        self.assertAlmostEqual(measurement(result, "recovery_time_s")["value"], .1)
        self.assertEqual(result["verdict"], "passed")

    def test_collision_listener_without_watermark_inconclusive_positive_event_fails(self):
        frozen, frames = fixture("planning", 3, "collision_count", 0)
        result = evaluate_exam(frozen, frames)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIsNone(measurement(result, "collision_count")["value"])
        f = frames[1]
        row(f)["groundTruth"]["collisions"] = [{"frameId": f["frameId"], "simTimeSec": f["simTimeSec"],
            "otherActorId": "35", "impulse": vector(1)}]
        result = evaluate_exam(frozen, frames)
        self.assertEqual(result["verdict"], "failed")
        self.assertEqual(measurement(result, "collision_count")["value"], 1)
        # A positive collision is a safety failure even while the second path
        # remains incomplete; the result keeps evidence-integrity diagnostics.
        frozen["evaluation"]["thresholds"]["planning"]["collision_count"]["value"] = 2
        result = evaluate_exam(frozen, frames)
        self.assertEqual(measurement(result, "collision_count")["value"], 1)
        self.assertEqual(result["verdict"], "failed")

    def test_native_red_light_v2_coverage_uses_confirmed_next_frame_and_fails_tamper(self):
        frozen, frames = fixture("planning", 3, "red_light_violation_count", 0)
        frozen["scenario"]["script"] = {"stopLines": [{"id": "line", "signalActorId": "signal"}],
            "evaluations": [{"id": "red-rule", "actorId": "ego", "stopLineId": "line", "metric": "red-light-violations"}]}
        for frame in frames:
            confirmed, stamp = frame["frameId"]+1, frame["simTimeSec"]+.05
            frame["authoringFrame"] = {"frame": confirmed, "simulationTime": stamp, "sceneScript": {
                "schemaVersion": "aw-hil.scene-script-frame/2", "runId": "run-1", "frameId": confirmed,
                "simTimeSec": stamp, "inputFrameId": frame["frameId"], "eventReceipts": [], "coverage": {"redLights": [{
                    "actorId": "ego", "nativeActorId": 32, "signalActorId": "signal", "nativeSignalActorId": 45,
                    "stopLineId": "line", "healthy": True, "continuous": True, "frameId": confirmed, "simTimeSec": stamp,
                    "state": "red", "signedDistanceM": -3., "violated": False,
                    "source": "17", "observer": "carla-stop-line-observation", "reason": None}]}}}
        result = evaluate_exam(frozen, frames)
        self.assertEqual(measurement(result, "red_light_violation_count")["value"], 0)
        # Collision is still unavailable, so driving as a whole is inconclusive.
        self.assertEqual(result["verdict"], "inconclusive")
        for edit in [lambda f: f[1]["authoringFrame"]["sceneScript"].update(runId="other"),
            lambda f: f[1]["authoringFrame"]["sceneScript"]["coverage"]["redLights"][0].update(nativeSignalActorId=46),
            lambda f: f[1]["authoringFrame"]["sceneScript"]["coverage"]["redLights"][0].update(healthy=False),
            lambda f: f[1]["authoringFrame"]["sceneScript"]["coverage"]["redLights"][0].update(violated=True)]:
            with self.subTest(edit=edit):
                bad = deepcopy(frames); edit(bad)
                self.assertIsNone(measurement(evaluate_exam(frozen, bad), "red_light_violation_count")["value"])
        e = frames[1]["authoringFrame"]["sceneScript"]
        e["eventReceipts"] = [{"eventId": "red-rule", "actorId": "ego", "runId": "run-1", "kind": "red-light-violation",
            "stopLineId": "line", "state": "observed", "frame": e["frameId"], "simulationTimeS": e["simTimeSec"]}]
        e["coverage"]["redLights"][0]["violated"] = True
        self.assertEqual(evaluate_exam(frozen, frames)["verdict"], "failed")

    def test_complete_collision_coverage_must_bind_run_sensor_frame_and_drain(self):
        frozen, frames = fixture("planning", 3, "collision_count", 0)
        for frame in frames:
            row(frame)["groundTruth"]["coverage"]["collision"] = {"complete": True, "source": "carla-collision-sensor",
                "runId": "run-1", "vehicleId": "ego", "frameId": frame["frameId"], "simTimeSec": frame["simTimeSec"],
                "sensorId": 47, "continuous": True, "droppedCount": 0, "reason": None, "drainedThroughFrameId": frame["frameId"]}
        # A self-asserted legacy drainedThroughFrameId is no native receipt.
        self.assertEqual(evaluate_exam(frozen, frames)["verdict"], "inconclusive")
        row(frames[1])["groundTruth"]["coverage"]["collision"]["runId"] = "other"
        self.assertEqual(evaluate_exam(frozen, frames)["verdict"], "inconclusive")

    def test_fixture_complete_collision_receipt_cannot_qualify_formal_zero_collision(self):
        from cluster_runtime.safety_observation import collision_receipt_complete
        frozen, frames = fixture("planning", 3, "collision_count", 0)
        for frame in frames:
            truth = row(frame)["groundTruth"]
            source = "fixture-collision:47"
            receipt = {"contractVersion": "aw-hil.safety-observation-receipt/1", **{k: truth[k] for k in ("runId", "vehicleId", "frameId", "simTimeSec")},
                "expectedSources": [source], "sources": [{"sourceId": source, "kind": "collision", "sensorId": 47,
                    "sourceClass": "fixture", "receivedCount": 0, "sequenceThrough": 0,
                    "drainedThroughFrameId": frame["frameId"], "complete": True, "reason": None,
                    "completionProof": {"kind": "fixture-watermark", "frameId": frame["frameId"], "receivedCount": 0}}],
                "receivedCount": 0, "missingSources": [], "complete": True, "anomalies": [],
                "droppedCount": 0, "diagnosticOverflowCount": 0}
            truth["coverage"]["collision"]["receipt"] = receipt
            self.assertTrue(collision_receipt_complete(receipt, truth, [], allow_fixture=True))
        result = evaluate_exam(frozen, frames)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIsNone(measurement(result, "collision_count")["value"])
        receipt["sources"][0]["sourceClass"] = "carla-event-only"
        bad = evaluate_exam(frozen, frames)
        self.assertEqual(bad["verdict"], "inconclusive")
        self.assertEqual(bad["gaps"][0]["code"], "invalid-or-incomplete-evidence")

    def test_late_collision_is_a_failure_lower_bound_and_duplicate_is_not_counted_twice(self):
        from cluster_runtime.safety_observation import EVENT_VERSION
        frozen, frames = fixture("planning", 3, "collision_count", 0)
        original, reporting = frames[0], frames[1]
        event = {"contractVersion": EVENT_VERSION, "frameId": original["frameId"], "simTimeSec": original["simTimeSec"],
            "nativeTimestampSec": original["simTimeSec"], "sourceId": "carla-collision:47", "sequence": 1,
            "sequenceKind": "callback-receive-order", "completeness": "observed", "actorId": "32", "otherActorId": "35", "impulse": vector(1)}
        source = event["sourceId"]
        anomaly = {"kind": "late", "sourceId": source, "eventFrameId": original["frameId"],
            "receivedAtFrameId": original["frameId"], "sequence": 1, "reason": "callback-after-frame-receipt", "event": event}
        truth = row(reporting)["groundTruth"]
        receipt = {"contractVersion": "aw-hil.safety-observation-receipt/1",
            **{k: truth[k] for k in ("runId", "vehicleId", "frameId", "simTimeSec")},
            "expectedSources": [source], "sources": [{"sourceId": source, "kind": "collision", "sensorId": 47,
                "sourceClass": "carla-event-only", "receivedCount": 0, "sequenceThrough": 1,
                "drainedThroughFrameId": None, "complete": False, "reason": "native-collision-frame-watermark-unavailable", "completionProof": None}],
            "receivedCount": 0, "missingSources": [source], "complete": False, "anomalies": [anomaly],
            "droppedCount": 0, "diagnosticOverflowCount": 0}
        for value in frames:
            observed_truth = row(value)["groundTruth"]
            candidate = deepcopy(receipt)
            candidate.update(frameId=value["frameId"], simTimeSec=value["simTimeSec"])
            if value is not reporting: candidate["anomalies"] = []
            if value is original: candidate["sources"][0]["sequenceThrough"] = 0
            observed_truth["coverage"]["collision"]["receipt"] = candidate
        result = evaluate_exam(frozen, frames)
        metric = measurement(result, "collision_count")
        self.assertEqual(result["verdict"], "failed")
        self.assertEqual(metric["value"], 1)
        self.assertEqual(metric["details"]["eventDiagnostics"]["late"], 1)
        duplicate = deepcopy(anomaly); duplicate.update(kind="duplicate", sequence=2)
        duplicate["event"]["sequence"] = 2
        truth["coverage"]["collision"]["receipt"]["anomalies"].append(duplicate)
        for value in frames[1:]: row(value)["groundTruth"]["coverage"]["collision"]["receipt"]["sources"][0]["sequenceThrough"] = 2
        self.assertEqual(measurement(evaluate_exam(frozen, frames), "collision_count")["value"], 1)

    def test_last_frame_late_collision_terminal_receipt_is_used_in_same_run_evaluation(self):
        frozen, frames = fixture("planning", 3, "collision_count", 0)
        frame = frames[-1]
        event = {"contractVersion": "aw-hil.safety-event/1", "frameId": frame["frameId"], "simTimeSec": frame["simTimeSec"],
            "nativeTimestampSec": frame["simTimeSec"], "sourceId": "carla-collision:47", "sequence": 1,
            "sequenceKind": "callback-receive-order", "completeness": "observed", "actorId": "32", "otherActorId": "35", "impulse": vector(1)}
        terminal = {"contractVersion": "aw-hil.safety-observation-terminal/1", "runId": "run-1", "vehicleId": "ego",
            "sourceId": "carla-collision:47", "lastCollectedFrameId": frame["frameId"], "sequenceThrough": 1,
            "droppedCount": 0, "diagnosticOverflowCount": 0, "pendingAnomalies": [{"kind": "late", "sourceId": "carla-collision:47",
                "eventFrameId": frame["frameId"], "receivedAtFrameId": frame["frameId"], "sequence": 1,
                "reason": "callback-after-frame-receipt", "event": event}], "complete": False,
            "reason": "native-collision-frame-watermark-unavailable"}
        incident = {"runId": "run-1", "vehicleId": "ego", "reason": "terminal-safety-observation-diagnostics", "safetyObservationTerminal": terminal}
        result = evaluate_exam(frozen, frames, incidents=[incident])
        self.assertEqual(result["verdict"], "failed")
        self.assertEqual(measurement(result, "collision_count")["value"], 1)
        incident["runId"] = "other"
        self.assertEqual(evaluate_exam(frozen, frames, incidents=[incident])["verdict"], "inconclusive")

    def test_control_tracking_stop_path_and_native_readback(self):
        frozen, frames = fixture("control", 3, "stop_distance_m", 5., stoppingSpeedMps=.1)
        for index, frame in enumerate(frames):
            ego = row(frame)["groundTruth"]["ego"]
            ego["position"] = vector(index, 1.)
            ego["speedMps"] = [2., 1., 0.][index]
            exchange(frame)["input"]["inputs"]["target_speed"]["data"] = 0.
            row(frame)["controlReadback"] = {"nativeFrameId": frame["frameId"]+1, "throttle": 0., "brake": 1., "steer": 0.}
        result = evaluate_exam(frozen, frames)
        self.assertEqual(measurement(result, "stop_distance_m")["value"], 2.)
        self.assertEqual(measurement(result, "lateral_tracking_rmse_m")["value"], 1.)
        self.assertEqual(measurement(result, "native_apply_delay_frames")["value"], 1)
        self.assertAlmostEqual(measurement(result, "speed_tracking_rmse_mps")["value"], math.sqrt(5/3))
        row(frames[1])["controlReadback"]["nativeFrameId"] += 1
        result = evaluate_exam(frozen, frames)
        self.assertIsNone(measurement(result, "native_apply_delay_frames")["value"])
        self.assertEqual(result["verdict"], "inconclusive")

    def test_latency_only_cannot_pass_unobserved_driving_or_unapplied_controls(self):
        for kind in ("planning", "end_to_end", "control", "cloud_control"):
            with self.subTest(kind=kind):
                frozen, frames = fixture(kind, 2, "latency_p95_ms", 100.)
                result = evaluate_exam(frozen, frames)
                self.assertTrue(measurement(result, "latency_p95_ms")["passed"])
                self.assertEqual(result["verdict"], "inconclusive")

    def test_four_control_routes_score_own_positions_headings_and_detect_swapped_vehicle_navigation(self):
        frozen,frames=four_different_control_routes()
        result=evaluate_exam(frozen,frames)
        self.assertEqual(result['verdict'],'passed',result['gaps'])
        tracking=[m for m in result['metrics']if m['metricId']in {'lateral_tracking_rmse_m','heading_tracking_mae_rad'}]
        self.assertEqual(len(tracking),8)
        self.assertTrue(all(m['value']<1e-9 and m['passed'] for m in tracking))
        self.assertTrue(all(m['details']['routeSource']=='scenario.vehicleRoutes'for m in tracking))
        # These two native vehicles are 30m apart and drive opposite headings.
        # Swapping their frozen navigation must fail; ego's common route cannot
        # hide the wrong per-VUT route association.
        wrong=deepcopy(frozen)
        rows=wrong['scenario']['vehicleRoutes']['routes']
        rows[1]['waypoints'],rows[3]['waypoints']=rows[3]['waypoints'],rows[1]['waypoints']
        failed=evaluate_exam(wrong,frames)
        self.assertEqual(failed['verdict'],'failed')
        bad=[m for m in failed['metrics']if m['vehicleId']in {'v2','v4'}and m['metricId']=='lateral_tracking_rmse_m']
        self.assertTrue(all(m['value']==30. and m['passed'] is False for m in bad))
        headings=[m for m in failed['metrics']if m['vehicleId']in {'v2','v4'}and m['metricId']=='heading_tracking_mae_rad']
        self.assertTrue(all(abs(m['value']-math.pi)<1e-9 for m in headings))

    def test_explicit_missing_duplicate_or_malformed_vut_route_rejects_evidence_without_global_fallback(self):
        frozen,frames=four_different_control_routes()
        for change in (lambda f:f['scenario']['vehicleRoutes']['routes'].pop(),
                       lambda f:f['scenario']['vehicleRoutes']['routes'][1].update(vehicleId='ego'),
                       lambda f:f['scenario'].update(vehicleRoutes=None)):
            bad=deepcopy(frozen);change(bad)
            with self.subTest(routes=bad['scenario']['vehicleRoutes']):
                result=evaluate_exam(bad,frames)
                self.assertEqual(result['verdict'],'inconclusive')
                self.assertEqual(result['metrics'],[])
                self.assertEqual(result['gaps'][0]['code'],'invalid-or-incomplete-evidence')
        # Historical cloud tasks without the explicit contract keep their
        # original common-route interpretation and expose its real deviation.
        legacy=deepcopy(frozen);legacy['scenario'].pop('vehicleRoutes')
        old=evaluate_exam(legacy,frames)
        self.assertEqual(old['verdict'],'failed')
        self.assertTrue(all(m['details']['routeSource']=='scenario.route'for m in old['metrics']
                            if m['metricId']=='lateral_tracking_rmse_m'))

    def test_end_to_end_trajectory_missing_future_not_extrapolated(self):
        frozen, frames = fixture("end_to_end", 2, "trajectory_position_rmse_m", 1.)
        frozen["objects"][0]["outputMode"] = "trajectory"
        for frame in frames:
            out = exchange(frame)["output"]
            out.pop("control")
            out.update(trajectory=[{"timeSec": 1., "positionM": vector(), "headingRad": 0., "speedMps": 0.}], targetSpeedMps=0.)
        result = evaluate_exam(frozen, frames)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIsNone(measurement(result, "trajectory_position_rmse_m")["value"])

    def test_cloud_software_composition_ack_not_native_coverage(self):
        frozen, frames = fixture("cloud_control", 2, "ack_rate", 1.)
        for frame in frames:
            exchange(frame)["receipts"] = [{"accepted": True, "frameId": frame["frameId"]}]*4
        result = evaluate_exam(frozen, frames)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIsNone(measurement(result, "conflict_count")["value"])
        self.assertEqual(measurement(result, "ack_rate")["details"]["expected"], 8)

    def test_cloud_aggregate_once_four_native_control_readbacks_and_ack_binding(self):
        frozen, frames = fixture("control", 2, "native_apply_delay_frames", 1)
        cloud_frozen, cloud_frames = fixture("cloud_control", 2, "ack_rate", 1.)
        cloud_object = cloud_frozen["objects"][0]
        cloud_object["id"] = "cloud-algorithm"
        vehicles = ["ego", "v2", "v3", "v4"]
        frozen.update(mode="cloud-four", testedVehicleIds=vehicles, cloudBinding={"contractVersion": "aw-hil.cloud-exam-run/1",
            "runId": "run-1", "vehicleIds": vehicles})
        frozen["objects"].insert(0, cloud_object)
        frozen["scenario"]["actors"] = [{"id": v, "role": "ego" if i == 0 else "traffic"} for i, v in enumerate(vehicles)]
        frozen["evaluation"]["thresholds"].update(cloud_control=cloud_frozen["evaluation"]["thresholds"]["cloud_control"])
        for frame, cloud_frame in zip(frames, cloud_frames):
            original = deepcopy(row(frame))
            frame["vehicles"] = []
            for vehicle in vehicles:
                vehicle_row = deepcopy(original)
                vehicle_row["vehicleId"] = vehicle
                vehicle_row["groundTruth"]["vehicleId"] = vehicle
                for e in vehicle_row["exchanges"]:
                    e["input"]["vehicleId"] = e["output"]["vehicleId"] = vehicle
                vehicle_row["controlReadback"] = {"nativeFrameId": frame["frameId"]+1, "throttle": 0., "brake": 1., "steer": 0.}
                frame["vehicles"].append(vehicle_row)
            cloud = deepcopy(exchange(cloud_frame))
            cloud["algorithmId"] = cloud_object["id"]
            bsm = cloud["input"]["inputs"]["cloud_bsm"]["data"]
            for bsm_vehicle, command, vehicle in zip(bsm["vehicles"], cloud["output"]["commands"], vehicles):
                bsm_vehicle["vehicleId"] = command["vehicleId"] = vehicle
            request_base = {"contractVersion": "aw-hil.cloud-command-acks/1", "runId": "run-1", "frameId": frame["frameId"], "simTimeSec": frame["simTimeSec"]}
            def ack(stage):
                native = stage == "native-readback"
                return {**request_base, "stage": stage, "acks": [{"vehicleId": c["vehicleId"], "commandHash": canonical_hash(c),
                    "accepted": True, "reason": "", "nativeFrameId": frame["frameId"]+1 if native else None,
                    "source": "carla-control-readback" if native else "vehicle-constraint-router"} for c in cloud["output"]["commands"]]}
            constraint, native = ack("constraint-applied"), ack("native-readback")
            receipt_base = {"contractVersion": "aw-hil.cloud-exam-run/1", "runId": "run-1", "frameId": frame["frameId"],
                "simTimeSec": frame["simTimeSec"], "binding": frozen["cloudBinding"], "commands": cloud["output"]["commands"], "auditHash": "a"*64}
            cloud.update(serviceReceipt={**receipt_base, "state": "awaiting-constraint-ack"},
                constraintAck={"request": constraint, "receipt": {**receipt_base, "state": "awaiting-native-ack", "acks": {"constraint-applied": constraint}}},
                nativeAck={"request": native, "receipt": {**receipt_base, "state": "ready", "acks": {"constraint-applied": constraint, "native-readback": native}}})
            frame["cloudExchange"] = cloud
        result = evaluate_exam(frozen, frames)
        self.assertEqual(measurement(result, "ack_rate")["value"], 1.)
        self.assertEqual(len(result["types"]["cloud_control"]), 1)
        self.assertEqual(len(result["types"]["control"]), 4)
        self.assertEqual(result["verdict"], "inconclusive")  # native conflict/order observer still absent
        frames[1]["vehicles"][2]["controlReadback"]["nativeFrameId"] += 1
        result = evaluate_exam(frozen, frames)
        self.assertIsNone(measurement(result, "ack_rate")["value"])

    def test_single_planning_validates_support_perception_but_scores_only_tested_stage(self):
        frozen, frames = fixture("planning", 3, "latency_p95_ms", 100.)
        support_plan, support_frames = fixture("perception", 3)
        support = support_plan["objects"][0]
        support["id"] = "support-perception"
        frozen["objects"].insert(0, support)
        frozen["testedAlgorithmIds"] = ["algorithm-1"]
        for frame, support_frame in zip(frames, support_frames):
            entry = deepcopy(exchange(support_frame))
            entry["algorithmId"] = support["id"]
            row(frame)["exchanges"].insert(0, entry)
        result = evaluate_exam(frozen, frames)
        self.assertEqual(set(result["types"]), {"planning"})
        self.assertEqual(result["testedAlgorithmIds"], ["algorithm-1"])
        self.assertEqual(result["supportStages"][0]["algorithmId"], "support-perception")
        self.assertFalse(result["supportStages"][0]["tested"])
        self.assertEqual(result["supportStages"][0]["acceptedFrames"], 3)
        self.assertTrue(all(m["type"] == "planning" for m in result["metrics"]))
        # Bad support remains a fatal evidence error, even when unscored.
        row(frames[1])["exchanges"][0]["output"]["frameId"] -= 1
        invalid = evaluate_exam(frozen, frames)
        self.assertEqual(invalid["metrics"], [])
        self.assertEqual(invalid["verdict"], "inconclusive")

    def test_rejected_unscored_support_cannot_make_tested_controller_pass(self):
        frozen, frames = fixture("control", 3, "latency_p95_ms", 100.)
        support_plan, support_frames = fixture("perception", 3)
        support = support_plan["objects"][0]; support["id"] = "support-perception"
        frozen["objects"].insert(0, support); frozen["testedAlgorithmIds"] = ["algorithm-1"]
        for frame, support_frame in zip(frames, support_frames):
            entry = deepcopy(exchange(support_frame)); entry["algorithmId"] = support["id"]
            row(frame)["exchanges"].insert(0, entry)
            row(frame)["controlReadback"] = {"nativeFrameId": frame["frameId"]+1, "throttle": 0., "brake": 1., "steer": 0.}
        self.assertEqual(evaluate_exam(frozen, frames)["verdict"], "passed")
        entry = row(frames[1])["exchanges"][0]
        entry.update(status="rejected", output=None, reason="support-timeout", latencyMs=501.)
        result = evaluate_exam(frozen, frames)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertTrue(any(g["code"] == "support-stage-rejected" for g in result["gaps"]))
        frozen["testedAlgorithmIds"] = ["absent"]
        with self.assertRaises(ValueError): evaluate_exam(frozen, frames)

    def test_required_script_stop_distance_failure_overrides_latency_pass(self):
        frozen, frames = fixture("control", 2, "latency_p95_ms", 100.)
        frozen["scenario"]["script"] = {"schemaVersion": "aw-hil.scene-script/1", "evaluations": [{
            "id": "stop-before", "metric": "stop-before-line", "actorId": "ego", "stopLineId": "line",
            "comparison": "at-most", "threshold": 8., "required": True}]}
        for frame in frames:
            row(frame)["controlReadback"] = {"nativeFrameId": frame["frameId"]+1, "throttle": 0., "brake": 1., "steer": 0.}
            confirmed, stamp = frame["frameId"]+1, frame["simTimeSec"]+.05
            frame["authoringFrame"] = {"frame": confirmed, "simulationTime": stamp, "actors": [], "sceneScript": {
                "schemaVersion": "aw-hil.scene-script-frame/2", "runId": "run-1", "inputFrameId": frame["frameId"],
                "frameId": confirmed, "simTimeSec": stamp, "coverage": {}, "eventReceipts": [{
                    "runId": "run-1", "eventId": "stop-before", "actorId": "ego", "kind": "stop-before-line",
                    "state": "observed", "frame": confirmed, "simulationTimeS": stamp, "stopLineId": "line", "distanceM": 9.213}]}}
        failed = evaluate_exam(frozen, frames)
        self.assertEqual(failed["verdict"], "failed")
        rule = failed["scriptEvaluation"]["metrics"][0]
        self.assertEqual(rule["actual"], 9.213);self.assertFalse(rule["passed"])
        self.assertEqual(rule["sourceEventRefs"][0]["frame"], frames[0]["frameId"]+1)
        frozen["scenario"]["script"]["evaluations"][0]["threshold"] = 10.
        self.assertEqual(evaluate_exam(frozen, frames)["verdict"], "passed")
        for frame in frames: frame["authoringFrame"]["sceneScript"]["eventReceipts"] = []
        missing = evaluate_exam(frozen, frames)
        self.assertEqual(missing["verdict"], "inconclusive")
        self.assertIsNone(missing["scriptEvaluation"]["metrics"][0]["actual"])

    def test_missing_rejected_timeout_and_stale_outputs_preserve_failure(self):
        frozen, frames = fixture()
        e = exchange(frames[1])
        e.update(status="rejected", reason="timeout", output=None, latencyMs=501., safety={"status": "safe-stop"})
        result = evaluate_exam(frozen, frames)
        self.assertEqual(result["verdict"], "inconclusive")
        gap = next(g for g in result["gaps"] if g["code"] == "algorithm-rejected")
        self.assertEqual(gap["receipts"][0]["reason"], "timeout")
        e["status"] = "ok"
        self.assertEqual(evaluate_exam(frozen, frames)["metrics"], [])

    def test_cross_run_version_hash_nan_dropped_clock_and_groundtruth_input_fail_closed(self):
        edits = [lambda f: f[1].update(runId="other"),
            lambda f: f[1].update(frameId=150), lambda f: f[1].update(simTimeSec=4.),
            lambda f: exchange(f[1]).update(configurationHash="b"*64),
            lambda f: exchange(f[1])["output"].update(frameId=100),
            lambda f: exchange(f[1])["input"]["inputs"].update(gt_objects=[]),
            lambda f: row(f[1])["groundTruth"]["ego"]["position"].update(x=float("nan")),
            lambda f: row(f[1])["groundTruth"].update(runId="other")]
        for edit in edits:
            with self.subTest(edit=edit):
                frozen, frames = fixture()
                edit(frames)
                result = evaluate_exam(frozen, frames)
                self.assertEqual(result["status"], "insufficient-evidence")
                self.assertEqual(result["metrics"], [])

    def test_threshold_schema_units_direction_unknown_fields_and_override_rejected(self):
        frozen, frames = fixture()
        for edit in [lambda c: c["thresholds"]["perception"]["recall"].update(unit="m"),
            lambda c: c["thresholds"]["perception"]["recall"].update(operator="<="),
            lambda c: c["thresholds"]["perception"]["recall"].update(value=1.01),
            lambda c: c["parameters"].pop("perceptionRegion"),
            lambda c: c.update(version="unversioned"),
            lambda c: c["thresholds"]["perception"].update(invented={"value": 0})]:
            bad = deepcopy(frozen["evaluation"]); edit(bad)
            with self.assertRaises(ValueError):
                validate_exam_criteria(bad, {"perception"})
        with self.assertRaises(ValueError):
            evaluate_exam(frozen, frames, thresholds={})


if __name__ == "__main__":
    unittest.main()
