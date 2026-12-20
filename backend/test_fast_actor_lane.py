"""Fast Actor lane contract without importing bootstrap or contacting CARLA.

The Actor boxes used to ride the two-second world snapshot, so a moving lead
vehicle stayed a full two seconds behind. `actors_snapshot` is extracted with
AST and fed isolated doubles: one cached frame per read, the same-frame vehicle
pose, an honest empty frame when the ego is missing, and a hard failure when the
session changes mid-collection.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest


def load_actors_snapshot(namespace):
    source = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
    tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                and node.name == "actors_snapshot"]
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), "exec"), namespace)
    return namespace["actors_snapshot"]


class Frame:
    def __init__(self, frame_id=120, elapsed=6.0):
        self.frame = frame_id
        self.timestamp = NS(elapsed_seconds=elapsed)
        self.poses = {101: object(), 202: object()}

    def find(self, actor_id):
        return self.poses.get(actor_id)


class ActorLaneTests(unittest.TestCase):
    def setUp(self):
        self.world = NS(id=7)
        self.ego = NS(id=101)
        self.frame = Frame()
        self.reads = []
        self.actor_reads = []
        self.namespace = {
            "state": NS(world=self.world, ego=self.ego),
            "time": __import__("time"),
            "truth_frame_snapshot": lambda: self.frame,
            "truth_frame_metadata": lambda frame: {"frame_id": frame.frame,
                "simulation_time": float(frame.timestamp.elapsed_seconds)},
            "truth_actor_snapshot": lambda actor, frame: (
                ({"id": actor.id, "location": {"x": 1.5}, "rotation": {"yaw": 90.0}}, object())
                if frame.find(actor.id) is not None else (None, None)),
            "detection_snapshot": self.detection,
        }
        self.snapshot = load_actors_snapshot(self.namespace)

    def detection(self, **kwargs):
        self.actor_reads.append(kwargs)
        return [{"id": 202, "location": {"x": 9.0}, "bounding_box": {"extent": {"x": 2.3}}}]

    def test_one_cached_frame_supplies_every_actor_and_the_same_frame_ego(self):
        result = self.snapshot()
        self.assertEqual(result["world_id"], "7")
        self.assertEqual(result["ego_id"], 101)
        self.assertEqual(result["frame_id"], 120)
        self.assertEqual(result["simulation_time"], 6.0)
        self.assertEqual(result["ego"]["id"], 101)
        self.assertEqual([item["id"] for item in result["actors"]], [202])
        self.assertEqual(len(self.actor_reads), 1)
        # The Actor list is derived from the very frame whose poses it reports.
        self.assertIs(self.actor_reads[0]["frame_snapshot"], self.frame)
        self.assertIsNotNone(self.actor_reads[0]["ego_transform"])

    def test_a_frame_without_the_current_ego_yields_no_boxes(self):
        self.frame.poses.pop(self.ego.id)
        result = self.snapshot()
        self.assertEqual(result["frame_id"], 120)
        self.assertIsNone(result["ego"])
        self.assertEqual(result["actors"], [])
        self.assertEqual(self.actor_reads, [], "an unanchored frame must not be filled with stale boxes")

    def test_missing_world_or_frame_reports_an_empty_lane(self):
        self.namespace["state"].world = None
        self.assertIsNone(self.snapshot()["frame_id"])
        self.namespace["state"].world = self.world
        self.namespace["truth_frame_snapshot"] = lambda: None
        empty = self.snapshot()
        self.assertEqual(empty["actors"], [])
        self.assertIsNone(empty["frame_id"])
        self.assertEqual(self.actor_reads, [])

    def test_a_session_switch_during_collection_fails_instead_of_mixing_identities(self):
        def detection(**kwargs):
            self.actor_reads.append(kwargs)
            self.namespace["state"].ego = NS(id=999)
            return []
        self.namespace["detection_snapshot"] = detection
        with self.assertRaises(ValueError):
            self.snapshot()

    def test_collection_cost_is_measured_on_its_own_stage(self):
        stages = []
        self.namespace["_pipeline_metrics"] = NS(observe=lambda name, seconds: stages.append(name))
        self.snapshot()
        self.assertEqual(stages, ["actors_collection"])


if __name__ == "__main__":
    unittest.main()
