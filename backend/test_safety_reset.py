"""Explicit safety-stop release must keep the vehicle and only drop the latch.

A collision latches the gate: from then on every throttle/reverse write is
refused, so the car stays braked and reads as "stuck". The release path is
extracted with AST and fed doubles, proving it clears platform state *before*
the gate, applies a neutral control instead of a brake, and refuses to touch
anything when no vehicle exists.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace as NS
import threading
import time
import unittest
from unittest.mock import Mock

from backend.application.runtime.collision_evidence import CollisionEvidence
from backend.application.runtime.mutation_gate import MutationGate


def load_clear_function(namespace):
    source = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
    tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    selected = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "clear_ego_safety_stop":
            node.decorator_list = []  # the route/gate decorators are tested elsewhere
            selected.append(node)
    if not selected:
        raise AssertionError("clear_ego_safety_stop is missing from bootstrap.py")
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), "exec"), namespace)
    return namespace["clear_ego_safety_stop"]


def load_collision_callback(namespace):
    source = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
    tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                and node.name in ("ego_collision_callback", "apply_ego_emergency_brake", "record_manual_collision",
                                  "safety_status", "manual_collision_takeover_allowed")]
    if not selected:
        raise AssertionError("ego_collision_callback is missing from bootstrap.py")
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), "exec"), namespace)
    return namespace["ego_collision_callback"]


class VehicleControl:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class Ego:
    def __init__(self):
        self.controls = []

    def apply_control(self, control):
        self.controls.append(control.kwargs)


class SafetyResetTests(unittest.TestCase):
    def setUp(self):
        self.ego = Ego()
        self.events = []
        self.state = NS(ego=self.ego, emergency_stop_active=True,
                        emergency_stop_reason="安全停车：被测车辆发生碰撞，目标=static.car",
                        last_error="安全停车：被测车辆发生碰撞，目标=static.car",
                        emergency_stop_actor=311, collision_release_actor=None,
                        collision_release_until=0.0)
        self.platform = {"active": None, "reason": None}

        def clear_safety():
            # Snapshot the platform state at the moment the gate is released.
            self.platform["active"] = self.state.emergency_stop_active
            self.platform["reason"] = self.state.emergency_stop_reason
            self.released = getattr(self, "released", 0) + 1

        self.namespace = {
            "state": self.state,
            "time": __import__("time"),
            "carla": NS(VehicleControl=VehicleControl),
            "mutation_gate": NS(clear_safety=clear_safety),
            "record_event": lambda kind, message, payload=None: self.events.append((kind, message)),
            "actor_snapshot": lambda actor: {"id": 27, "location": {"x": 0.0}},
        }
        self.released = 0
        self.clear = load_clear_function(self.namespace)

    def test_release_clears_latch_before_gate_and_keeps_vehicle(self):
        result = self.clear()
        self.assertTrue(result["ok"])
        self.assertFalse(self.state.emergency_stop_active)
        self.assertEqual(self.state.emergency_stop_reason, "")
        self.assertIsNone(self.state.last_error)
        self.assertEqual(self.released, 1)
        self.assertIs(self.state.ego, self.ego, "release must not destroy the vehicle")
        self.assertEqual(self.platform, {"active": False, "reason": ""},
                         "gate must be released only after platform state is cleared")

    def test_release_grants_grace_only_for_the_actor_that_caused_the_stop(self):
        self.clear()
        self.assertEqual(self.state.collision_release_actor, 311)
        self.assertGreater(self.state.collision_release_until, __import__("time").monotonic())

    def test_release_applies_neutral_control_not_a_brake(self):
        self.clear()
        self.assertEqual(len(self.ego.controls), 1)
        control = self.ego.controls[0]
        self.assertEqual(control["throttle"], 0.0)
        self.assertEqual(control["steer"], 0.0)
        self.assertEqual(control["brake"], 0.0, "a leftover brake=1 would keep the car stuck")
        self.assertFalse(control["reverse"])
        self.assertFalse(control["hand_brake"])

    def test_release_without_vehicle_refuses_and_leaves_gate_untouched(self):
        self.state.ego = None
        result = self.clear()
        self.assertFalse(result["ok"])
        self.assertTrue(self.state.emergency_stop_active)
        self.assertEqual(self.released, 0)
        self.assertEqual(self.events, [])


class CollisionEdgeTests(unittest.TestCase):
    """持续接触不能把刚解除的车辆再次锁死，换目标仍要立刻锁死。"""

    def setUp(self):
        self.brakes = []
        self.state = NS(emergency_stop_actor=None, collision_release_actor=311,
                        collision_release_until=__import__("time").monotonic() + 6.0)
        namespace = {
            "state": self.state,
            "time": __import__("time"),
            "collision_source": lambda: (1, 2),
            "collision_evidence": CollisionEvidence(),
            "COLLISION_STOP_PREFIX": "安全停车：被测车辆发生碰撞，目标=",
            "log_backend_exception": lambda *args: None,
        }
        self.callback = load_collision_callback(namespace)
        namespace["apply_ego_emergency_brake"] = (
            lambda reason, source=None, actor_id=None, **_: self.brakes.append((reason, actor_id))
        )
        self.event = NS(other_actor=NS(id=311, type_id="static.car"))

    def test_continued_contact_with_the_same_actor_is_not_a_new_stop(self):
        self.callback(self.event, source=(1, 2))
        self.assertEqual(self.brakes, [])

    def test_grace_does_not_hide_a_collision_with_another_actor(self):
        self.callback(self.event, source=(1, 2))
        self.callback(NS(other_actor=NS(id=999, type_id="walker.pedestrian.0001")), source=(1, 2))
        self.assertEqual(len(self.brakes), 1)
        self.assertEqual(self.brakes[0][1], 999, "the new actor must be latched and remembered")

    def test_expired_grace_latches_the_old_actor_again(self):
        self.state.collision_release_until = 0.0
        self.callback(self.event, source=(1, 2))
        self.assertEqual(len(self.brakes), 1)
        self.assertEqual(self.brakes[0][1], 311)

    def test_missing_source_never_touches_the_vehicle(self):
        self.callback(self.event, source=None)
        self.assertEqual(self.brakes, [])

    def test_manual_collision_keeps_reporting_without_braking_and_ignores_old_sources(self):
        source = (1, 2, 3, 77, 27)
        self.state.ego = Ego()
        self.state.state_lock = threading.Lock()
        self.state.last_manual_collision = None
        self.state.autopilot_enabled = False
        self.state.emergency_stop_active = False
        self.state.emergency_stop_reason = ""
        self.state.collision_release_until = 0.0
        events = Mock()
        gate = MutationGate(lambda: source)
        manual = Mock(return_value=True)
        namespace = {"state": self.state, "time": time, "carla": NS(VehicleControl=VehicleControl),
                     "COLLISION_STOP_PREFIX": "安全停车：被测车辆发生碰撞，目标=",
                     "keyboard_control": NS(is_controlling=manual), "mutation_gate": gate,
                     "collision_evidence": CollisionEvidence(),
                     "collision_source": lambda: source, "log_backend_exception": Mock(),
                     "record_event": events, "actor_snapshot": lambda _ego: {}, "logger": Mock()}
        callback = load_collision_callback(namespace)
        self.event.frame = 123
        callback(self.event, source=(9, 2, 3, 77, 27))
        events.assert_not_called()
        callback(self.event, source=source)
        callback(self.event, source=source)
        events.assert_called_once_with("collision", "人工驾驶碰撞：目标=static.car", {
            "world_id": "77", "ego_id": 27, "other_actor_id": 311, "frame_id": 123,
            "control_mode": "manual_takeover"})
        self.assertEqual(self.state.ego.controls, [])
        self.assertFalse(gate.snapshot()["safetyLatched"])
        manual.return_value = False
        callback(self.event, source=source)
        self.assertEqual(self.state.ego.controls[-1]["brake"], 1)
        self.assertTrue(gate.snapshot()["safetyLatched"])


if __name__ == "__main__":
    unittest.main()
