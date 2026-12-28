"""Focused tests for the immutable scene-script evaluation calculator."""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_script_evaluation.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(_LEGACY_FILE)))

from app.script_evaluation import evaluate_scene_script, validate_run_evidence


def frame(number, stamp, *, x=0.0, speed=10.0, accel=None, participants=None):
    ego = {"actorId": "ego", "x": x, "y": 0.0, "speedMps": speed}
    if accel is not None:
        ego["accelerationMps2"] = accel
    return {"runId": "run-1", "frame": number, "simulationTime": stamp, "ego": ego,
            "participants": participants or []}


def event(event_id, kind, number, stamp, run_id="run-1", **payload):
    return {"runId": run_id, "eventId": event_id, "kind": kind, "frame": number,
            "simulationTime": stamp, **payload}


def script(*rules):
    return {"schemaVersion": "aw-hil.scene-script/1", "evaluations": list(rules)}


def rule(metric, threshold, comparison="at-most", **extra):
    return {"id": f"r-{metric}", "metric": metric, "actorId": "ego", "threshold": threshold,
            "comparison": comparison, "required": True, **extra}


class ScriptEvaluationTests(unittest.TestCase):
    def test_self_asserted_collision_zero_or_fixture_watermark_never_qualifies_native_scene(self):
        frames = [frame(10, 0.), frame(11, .05)]
        coverage = []
        for sample in frames:
            number, stamp = sample["frame"], sample["simulationTime"]
            observed = {"status": "observed", "runId": "run-1", "frameId": number, "simTimeSec": stamp,
                "observer": "carla-collision-sensor", "actorId": "ego", "nativeActorId": 31, "sensorId": 47,
                "source": "17", "continuous": True, "droppedCount": 0, "reason": None}
            coverage.append({"runId": "run-1", "frameId": number, "simTimeSec": stamp, "collision": observed})
        data = {"runId": "run-1", "frames": frames, "events": [event("tick", "scenario-tick", 10, 0.)], "observationCoverage": coverage}
        self.assertEqual(evaluate_scene_script(script(rule("collision-count", 0)), data)["verdict"], "inconclusive")
        for item in coverage:
            item["collision"]["receipt"] = {"contractVersion": "aw-hil.safety-observation-receipt/1", "runId": "run-1",
                "vehicleId": "ego", "frameId": item["frameId"], "simTimeSec": item["simTimeSec"],
                "expectedSources": ["fixture:47"], "sources": [{"sourceId": "fixture:47", "kind": "collision", "sensorId": 47,
                    "sourceClass": "fixture", "receivedCount": 0, "sequenceThrough": 0, "drainedThroughFrameId": item["frameId"],
                    "complete": True, "reason": None, "completionProof": {"kind": "fixture-watermark", "frameId": item["frameId"], "receivedCount": 0}}],
                "receivedCount": 0, "missingSources": [], "complete": True, "anomalies": [], "droppedCount": 0, "diagnosticOverflowCount": 0}
        result = evaluate_scene_script(script(rule("collision-count", 0)), data)
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIsNone(result["metrics"][0]["actual"])

    def test_collision_and_red_light_return_event_refs_and_actual_values(self):
        result = evaluate_scene_script(
            script(rule("collision-count", 0), rule("red-light-violations", 0)),
            {"runId": "run-1", "frames": [frame(10, 0.0), frame(11, 0.1)],
             "events": [event("e1", "collision", 10, 0.0, actorId="ego"), event("e2", "red-light-violation", 11, 0.1, actorId="ego")]},
        )
        self.assertEqual(result["verdict"], "failed")
        self.assertEqual([row["actual"] for row in result["metrics"]], [1, 1])
        self.assertEqual(result["metrics"][0]["sourceEventRefs"][0]["eventId"], "e1")

    def test_minimum_gap_and_max_deceleration_are_frame_traceable(self):
        participants = lambda x: [{"actorId": "npc", "x": x, "y": 0.0}]
        result = evaluate_scene_script(
            script(rule("minimum-gap", 4, "at-least", targetId="npc"), rule("maximum-deceleration", 5, "at-most")),
            {"runId": "run-1", "frames": [frame(1, 0.0, x=0, speed=10, accel=-2, participants=participants(5)),
                                                frame(2, 0.1, x=1, speed=9, accel=-6, participants=participants(4))],
             "events": [event("tick", "scenario-tick", 1, 0.0)]},
        )
        self.assertEqual(result["verdict"], "failed")
        gap, decel = result["metrics"]
        self.assertEqual(gap["actual"], 3.0)
        self.assertEqual(gap["sourceFrameRefs"][0]["frame"], 2)
        self.assertEqual(decel["actual"], 6.0)
        self.assertEqual(decel["sourceFrameRefs"][0]["frame"], 2)

    def test_stop_and_overtaking_use_event_payloads(self):
        result = evaluate_scene_script(
            script(rule("stop-before-line", 2), rule("overtaking-time", 4, targetId="npc")),
            {"runId": "run-1", "frames": [frame(4, 1.0), frame(5, 1.5), frame(6, 2.0)],
             "events": [event("stop", "stop-before-line", 5, 1.5, actorId="ego", distanceM=1.4),
                        event("start", "overtaking-start", 4, 1.0, actorId="ego", targetId="npc"),
                        event("done", "overtaking-complete", 6, 2.0, actorId="ego", targetId="npc")]},
        )
        self.assertEqual(result["verdict"], "passed")
        self.assertEqual(result["metrics"][0]["actual"], 1.4)
        self.assertEqual(result["metrics"][1]["actual"], 1.0)
        self.assertEqual(len(result["metrics"][1]["sourceEventRefs"]), 2)

    def test_missing_events_blocks_every_metric_instead_of_defaulting_to_zero(self):
        result = evaluate_scene_script(script(rule("collision-count", 0)),
                                       {"runId": "run-1", "frames": [frame(1, 0.0)], "events": []})
        self.assertEqual(result["verdict"], "blocked")
        self.assertIsNone(result["metrics"][0]["actual"])
        self.assertEqual(result["metrics"][0]["status"], "unavailable")

    def test_cross_run_and_broken_clock_are_blocked(self):
        evidence = {"runId": "run-1", "frames": [frame(1, 0.0), frame(3, 0.2)],
                    "events": [event("e", "collision", 3, 0.2, run_id="run-2")]}
        result = evaluate_scene_script(script(rule("collision-count", 0)), evidence)
        self.assertEqual(result["verdict"], "blocked")
        self.assertTrue(any("different run" in item for item in result["errors"]))
        self.assertTrue(any("broken" in item for item in result["errors"]))

    def test_validate_run_evidence_rejects_event_outside_frames(self):
        check = validate_run_evidence({"runId": "run-1", "frames": [frame(1, 0.0)],
                                       "events": [event("e", "collision", 2, 0.1)]})
        self.assertFalse(check.valid)
        self.assertTrue(any("outside this Run" in item for item in check.errors))

    def test_missing_actor_payload_is_unavailable_not_a_zero_count(self):
        result = evaluate_scene_script(script(rule("collision-count", 0)),
                                       {"runId": "run-1", "frames": [frame(1, 0.0)],
                                        "events": [event("e", "collision", 1, 0.0)]})
        self.assertEqual(result["verdict"], "inconclusive")
        self.assertIsNone(result["metrics"][0]["actual"])
        self.assertIn("missing actorId", result["metrics"][0]["reason"])

    def test_duplicate_event_ids_are_blocked(self):
        evidence = {"runId": "run-1", "frames": [frame(1, 0.0)],
                    "events": [event("e", "scenario-tick", 1, 0.0), event("e", "scenario-tick", 1, 0.0)]}
        result = evaluate_scene_script(script(rule("collision-count", 0)), evidence)
        self.assertEqual(result["verdict"], "blocked")
        self.assertTrue(any("duplicated" in item for item in result["errors"]))


if __name__ == "__main__":
    unittest.main()
