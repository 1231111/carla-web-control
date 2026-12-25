"""Deterministic scene-script runtime tests; no CARLA client or world mutation."""
from __future__ import annotations

import unittest

from application.runtime.scene_script_runtime import (
    ActorObservation, ActorSpec, SceneScriptRuntime, SceneScriptRuntimeError,
)


ACTORS = {
    "ego": ActorSpec("vehicle", "ego", 3),
    "lead": ActorSpec("vehicle", "npc", 3),
    "light": ActorSpec("traffic-light", "traffic-light", 0),
}


def obs(x=0.0, speed=0.0):
    return {key: ActorObservation((x, 0.0, 0.0), speed, 0.0) for key in ACTORS}


def script(events, evaluations=None):
    return {
        "schemaVersion": "aw-hil.scene-script/1", "template": "red-light-stop",
        "stopLines": [{"id": "line", "name": "stop", "signalActorId": "light",
                       "start": {"x": 0, "y": -1, "z": 0},
                       "end": {"x": 0, "y": 1, "z": 0}, "approachYawDeg": 0}],
        "events": events,
        "evaluations": evaluations or [{"id": "collision", "metric": "collision-count",
                                         "actorId": "ego", "comparison": "at-most",
                                         "threshold": 0, "required": True}],
    }


class SceneScriptRuntimeTests(unittest.TestCase):
    def test_time_event_is_one_shot_and_action_remains_active_until_duration(self):
        runtime = SceneScriptRuntime(script([{
            "id": "slow", "name": "slow", "actorId": "lead",
            "trigger": {"type": "time", "value": 1, "comparison": "at-least"},
            "action": {"type": "set-speed", "speedMps": 4, "accelerationMps2": 2}, "durationS": 2,
        }]), 5, ACTORS)
        first = runtime.advance(0, 0, obs())
        self.assertEqual(first.commands, ())
        triggered = runtime.advance(1, 1, obs())
        self.assertEqual(triggered.event_receipts[0].state, "triggered")
        self.assertEqual(triggered.commands[0].phase, "start")
        active = runtime.advance(2, 2.5, obs())
        self.assertEqual(active.commands[0].phase, "active")
        completed = runtime.advance(3, 3.0, obs())
        self.assertEqual([r.state for r in completed.event_receipts], ["completed"])
        self.assertEqual(completed.commands, ())
        self.assertEqual(runtime.advance(4, 4, obs()).event_receipts, ())

    def test_speed_distance_line_and_after_event_triggers_use_current_frame(self):
        runtime = SceneScriptRuntime(script([
            {"id": "speed", "name": "speed", "actorId": "lead",
             "trigger": {"type": "speed", "value": 5, "comparison": "at-least", "actorId": "lead"},
             "action": {"type": "hold"}, "durationS": .05},
            {"id": "gap", "name": "gap", "actorId": "lead",
             "trigger": {"type": "distance", "value": 4, "comparison": "at-most", "actorId": "lead", "targetId": "ego"},
             "action": {"type": "hold"}, "durationS": 1},
            {"id": "line", "name": "line", "actorId": "light",
             "trigger": {"type": "distance-to-line", "value": 0, "comparison": "at-most", "actorId": "lead", "stopLineId": "line"},
             "action": {"type": "signal-state", "signalState": "red"}, "durationS": 1},
        ]), 10, ACTORS)
        start_observations = obs(x=0, speed=0)
        start_observations["lead"] = ActorObservation((-10, 0, 0), 0, 0)
        start = runtime.advance(0, 0, start_observations)
        self.assertEqual(start.event_receipts, ())
        step_observations = obs(x=0, speed=5)
        step_observations["lead"] = ActorObservation((-10, 0, 0), 5, 0)
        step = runtime.advance(1, .1, step_observations)
        self.assertEqual({r.event_id for r in step.event_receipts}, {"speed"})
        self.assertEqual({c.action["type"] for c in step.commands}, {"hold"})
        later_observations = dict(step_observations)
        later_observations["lead"] = ActorObservation((3, 0, 0), 5, 0)
        later = runtime.advance(2, .2, later_observations)
        self.assertEqual({r.event_id for r in later.event_receipts}, {"speed", "gap", "line"})
        self.assertEqual({c.action["type"] for c in later.commands}, {"hold", "signal-state"})

    def test_after_event_waits_for_completion_and_preserves_order(self):
        runtime = SceneScriptRuntime(script([
            {"id": "first", "name": "first", "actorId": "lead",
             "trigger": {"type": "time", "value": 0, "comparison": "at-least"},
             "action": {"type": "hold"}, "durationS": 1},
            {"id": "second", "name": "second", "actorId": "lead",
             "trigger": {"type": "after-event", "value": 0, "comparison": "at-least", "eventId": "first"},
             "action": {"type": "set-speed", "speedMps": 2, "accelerationMps2": 1}, "durationS": 1},
        ]), 5, ACTORS)
        self.assertEqual([r.event_id for r in runtime.advance(0, 0, obs()).event_receipts], ["first"])
        self.assertEqual([r.event_id for r in runtime.advance(1, 1, obs()).event_receipts], ["first", "second"])
        self.assertEqual(runtime.advance(2, 1.5, obs()).commands[0].event_id, "second")

    def test_rejects_ego_control_overlapping_actions_missing_observation_and_bad_order(self):
        with self.assertRaises(SceneScriptRuntimeError) as context:
            SceneScriptRuntime(script([{
                "id": "ego-control", "name": "ego", "actorId": "ego",
                "trigger": {"type": "time", "value": 0, "comparison": "at-least"},
                "action": {"type": "hold"}, "durationS": 1,
            }]), 2, ACTORS)
        self.assertEqual(context.exception.code, "ego_script_control")

        runtime = SceneScriptRuntime(script([{
            "id": "speed", "name": "speed", "actorId": "lead",
            "trigger": {"type": "speed", "value": 2, "comparison": "at-least", "actorId": "lead"},
            "action": {"type": "hold"}, "durationS": 1,
        }]), 2, ACTORS)
        with self.assertRaises(SceneScriptRuntimeError) as context:
            runtime.advance(0, 0, {"ego": obs()["ego"], "light": obs()["light"]})
        self.assertEqual(context.exception.code, "observation_missing")
        runtime.advance(0, 0, obs())
        with self.assertRaises(SceneScriptRuntimeError) as context:
            runtime.advance(2, 0, obs())
        self.assertEqual(context.exception.code, "frame_order")

    def test_rejects_unknown_action_bad_route_and_event_cycle(self):
        with self.assertRaises(SceneScriptRuntimeError) as context:
            SceneScriptRuntime(script([{
                "id": "bad", "name": "bad", "actorId": "lead",
                "trigger": {"type": "time", "value": 0, "comparison": "at-least"},
                "action": {"type": "change-lane", "speedMps": 2, "accelerationMps2": 1,
                            "targetLane": {"roadId": "r", "laneId": 1}}, "durationS": 1,
            }]), 2, {**ACTORS, "lead": ActorSpec("vehicle", "npc", 1)})
        self.assertEqual(context.exception.code, "route_missing")

        events = [
            {"id": "a", "name": "a", "actorId": "lead", "trigger": {"type": "after-event", "value": 0, "comparison": "at-least", "eventId": "b"}, "action": {"type": "hold"}, "durationS": 1},
            {"id": "b", "name": "b", "actorId": "lead", "trigger": {"type": "after-event", "value": 0, "comparison": "at-least", "eventId": "a"}, "action": {"type": "hold"}, "durationS": 1},
        ]
        with self.assertRaises(SceneScriptRuntimeError) as context:
            SceneScriptRuntime(script(events), 2, ACTORS)
        self.assertEqual(context.exception.code, "event_cycle")

    def test_step_shape_is_stable_for_archiving_and_replay(self):
        runtime = SceneScriptRuntime(script([{
            "id": "signal", "name": "signal", "actorId": "light",
            "trigger": {"type": "time", "value": 0, "comparison": "at-least"},
            "action": {"type": "signal-state", "signalState": "red"}, "durationS": 1,
        }]), 2, ACTORS)
        value = runtime.advance(12, .5, obs()).as_dict()
        self.assertEqual(value["schemaVersion"], "aw-hil.scene-script-step/1")
        self.assertEqual(value["commands"][0]["action"], {"type": "signal-state", "signalState": "red"})
        self.assertEqual(value["eventReceipts"][0]["frame"], 12)

    def test_late_trigger_cannot_extend_past_frozen_duration(self):
        runtime = SceneScriptRuntime(script([{
            "id": "late", "name": "late", "actorId": "lead",
            "trigger": {"type": "speed", "value": 1, "comparison": "at-least", "actorId": "lead"},
            "action": {"type": "hold"}, "durationS": 2,
        }]), 3, ACTORS)
        runtime.advance(0, 0, obs())
        with self.assertRaises(SceneScriptRuntimeError) as context:
            runtime.advance(1, 2, {**obs(), "lead": ActorObservation((0, 0, 0), 1, 0)})
        self.assertEqual(context.exception.code, "event_overrun")


if __name__ == "__main__":
    unittest.main()
