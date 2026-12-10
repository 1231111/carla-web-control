"""Isolated keyboard command, source and timeout tests, with no CARLA process."""

import math
from types import SimpleNamespace as NS
import threading
import unittest
from unittest.mock import Mock

from backend.test_mutation_gate import load
from application.runtime.keyboard_control import KeyboardControl, STOP
from application.runtime.mutation_gate import MutationDenied, MutationGate
from domain.simulation_entity.models import ManualEgoVehicleControlCommand
from interfaces.http import ego_vehicle_controller
from interfaces.http.ego_vehicle_controller import KeyboardControlRequest


class KeyboardControlTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.source = ("100000000000000001", 27, 1500., 11, 12)
        self.set_output = Mock()
        self.can_drive = True
        self.gate = MutationGate(lambda: self.source, keyboard_active=lambda: self.service.active)
        self.service = KeyboardControl(
            self.gate, lambda: self.source, self.set_output,
            can_drive=lambda: self.can_drive, clock=lambda: self.now,
        )

    def send(self, seq, command=STOP, *, release=False, session_id="session-first", expected=None):
        return self.service.submit(expected or self.source[:3], session_id, seq, command, release=release)

    def test_open_heartbeat_release_and_replay(self):
        forward = ManualEgoVehicleControlCommand(.25, .45, 0)
        with self.assertRaisesRegex(MutationDenied, "停车"):
            self.send(1, forward)
        self.assertEqual(self.send(1), {"ok": True, "seq": 1, "active": True})
        self.assertEqual(self.send(2, forward), {"ok": True, "seq": 2, "active": True})
        with self.assertRaises(MutationDenied):
            self.send(2, forward)
        with self.assertRaises(MutationDenied):
            self.send(1, session_id="session-second")
        self.assertEqual(self.send(3, forward, release=True), {"ok": True, "seq": 3, "active": False})
        self.assertEqual([call.args[0] for call in self.set_output.call_args_list], [STOP, forward, STOP])
        with self.assertRaises(MutationDenied):
            self.send(1)
        new = self.send(1, session_id="session-second")
        self.assertTrue(new["active"])

    def test_idle_timeout_stops_and_does_not_replay_positive_input(self):
        self.send(1)
        self.now += .7
        self.send(2, ManualEgoVehicleControlCommand(.25, 0, 0))
        self.set_output.reset_mock()
        self.now += .5
        self.service._stop_if_due()
        self.set_output.assert_not_called()
        self.now += .5
        with self.assertRaises(MutationDenied):
            self.send(3, ManualEgoVehicleControlCommand(.25, 0, 0))
        self.set_output.assert_called_once_with(STOP)
        self.assertFalse(self.service.active)

    def test_reject_wrong_source_and_expired_source_never_mutates_replacement(self):
        with self.assertRaises(MutationDenied):
            self.send(1, expected=("wrong", 27, 1500.))
        self.set_output.assert_not_called()
        self.send(1)
        old = self.source
        self.source = (self.source[0], 33, 1500., 11, 13)
        self.set_output.reset_mock()
        self.now += 1
        self.service._stop_if_due()
        self.assertFalse(self.service.active)
        with self.assertRaises(MutationDenied):
            self.send(2, expected=old[:3], release=True)
        self.set_output.assert_not_called()

    def test_scope_excludes_run_legacy_and_algorithm_control(self):
        lease = self.gate.claim("run")
        with self.assertRaises(MutationDenied):
            self.send(1)
        self.gate.release(lease)
        self.can_drive = False
        with self.assertRaises(MutationDenied):
            self.send(1)
        self.set_output.assert_not_called()
        self.can_drive = True
        self.send(1)
        with self.assertRaises(MutationDenied):
            self.gate.claim("run")
        with self.assertRaises(MutationDenied):
            with self.gate.legacy():
                self.fail("Ordinary vehicle operations must not race an active keyboard")
        self.send(2, release=True)
        self.gate.release(self.gate.claim("run"))

    def test_collision_takes_priority_without_keyboard_writes(self):
        self.send(1)
        with self.gate.safety(self.source):
            with self.assertRaises(MutationDenied):
                self.send(2)
        self.set_output.reset_mock()
        self.service._stop_if_due()
        self.assertFalse(self.service.active)
        self.set_output.assert_not_called()
        with self.assertRaises(MutationDenied):
            self.send(1, session_id="session-second")

    def test_manual_takeover_preserves_existing_collision_latch_for_automatic_controls(self):
        collision_latched = False
        self.gate._keyboard_collision_override = lambda: collision_latched
        forward = ManualEgoVehicleControlCommand(.25, 0, 0)
        with self.gate.safety(self.source, keep_manual_control=self.service.is_controlling) as brake:
            self.assertTrue(brake)
            collision_latched = True
        self.assertTrue(self.send(1)["active"])
        with self.gate.safety(self.source, keep_manual_control=self.service.is_controlling) as brake:
            self.assertFalse(brake)
        self.send(2, forward)
        self.now += 1
        self.service._stop_if_due()
        self.assertEqual([call.args[0] for call in self.set_output.call_args_list], [STOP, forward, STOP])
        self.assertFalse(self.service.active)
        self.assertTrue(self.gate.snapshot()["safetyLatched"])
        with self.assertRaisesRegex(MutationDenied, "Safety stop"):
            self.gate.claim("run")
        with self.assertRaisesRegex(MutationDenied, "Safety stop"):
            with self.gate.legacy():
                self.fail("Automatic driving must remain blocked")

    def test_unexpired_manual_takeover_does_not_trigger_a_collision_latch(self):
        self.send(1)
        with self.gate.safety(self.source, keep_manual_control=self.service.is_controlling) as brake:
            self.assertFalse(brake)
        self.assertFalse(self.gate.snapshot()["safetyLatched"])
        self.now += 1
        with self.gate.safety(self.source, keep_manual_control=self.service.is_controlling) as brake:
            self.assertTrue(brake)
        self.assertTrue(self.gate.snapshot()["safetyLatched"])

    def test_independent_safety_stop_cannot_be_bypassed_by_manual_takeover(self):
        self.send(1)
        with self.gate.safety(self.source) as brake:
            self.assertTrue(brake)
        # A later collision report cannot turn an independent latch into a manual exception.
        self.gate._keyboard_collision_override = lambda: True
        with self.gate.safety(self.source, keep_manual_control=self.service.is_controlling) as brake:
            self.assertTrue(brake)
        with self.assertRaisesRegex(MutationDenied, "Safety stop"):
            self.send(2)

    def test_failed_native_control_still_expires_to_brake(self):
        self.send(1)
        self.set_output.side_effect = RuntimeError("native call result unknown")
        with self.assertRaises(RuntimeError):
            self.send(2, ManualEgoVehicleControlCommand(.25, 0, 0))
        self.set_output.reset_mock(side_effect=True)
        self.now += 1
        self.service._stop_if_due()
        self.set_output.assert_called_once_with(STOP)

    def test_keep_an_unconfirmed_timeout_brake_but_allow_verified_world_recovery(self):
        self.send(1)
        self.set_output.side_effect = RuntimeError("native call result unknown")
        self.now += 1
        with self.assertRaises(RuntimeError):
            self.service._stop_if_due()
        self.assertTrue(self.service.active)
        self.service._source_replaced = lambda source: source == self.source
        self.service._stop_if_due()
        self.assertFalse(self.service.active)

    def test_background_watchdog_wakes_and_brakes_without_browser(self):
        stopped = threading.Event()
        self.service.start()
        self.addCleanup(self.service.close)
        self.send(1)
        self.send(2, ManualEgoVehicleControlCommand(.25, 0, 0))
        self.set_output.side_effect = lambda value: stopped.set() if value == STOP else None
        self.now += 1
        self.assertTrue(stopped.wait(1))

    def test_http_request_preserves_64bit_world_id_as_text(self):
        fields = dict(world_id=self.source[0], ego_id=27, connected_at=1500.,
                      session_id="session-first", seq=1, throttle=0, brake=1)
        self.assertEqual(KeyboardControlRequest(**fields).world_id, self.source[0])
        for key, invalid in (("world_id", 42), ("ego_id", True), ("seq", "1"), ("connected_at", float("inf"))):
            with self.subTest(key=key), self.assertRaises(ValueError):
                KeyboardControlRequest(**{**fields, key: invalid})

    def test_http_keyboard_route_reuses_gate_and_returns_release_receipt(self):
        controller = ego_vehicle_controller
        previous = controller.ego_vehicle_controller_dependencies
        self.addCleanup(controller.configure_dependencies, previous)
        controller.configure_dependencies(NS(submit_keyboard=self.service.submit))
        request = dict(world_id=self.source[0], ego_id=self.source[1], connected_at=self.source[2],
                       session_id="session-route", throttle=0, brake=1)
        open_reply = controller.control_keyboard(KeyboardControlRequest(**request, seq=1))
        self.assertEqual(open_reply, {"ok": True, "seq": 1, "active": True})
        with self.assertRaises(MutationDenied):
            controller.control_keyboard(KeyboardControlRequest(**request, seq=1))
        released = controller.control_keyboard(KeyboardControlRequest(**request, seq=2, release=True))
        self.assertEqual(released, {"ok": True, "seq": 2, "active": False})

    def test_native_gear_change_brakes_until_direction_can_switch(self):
        # The latest brake command may have reported forward gear while the
        # vehicle was still rolling backwards along its rotated heading.
        ego = NS(id=27, get_control=Mock(return_value=NS(reverse=False)))
        sample = NS(get_velocity=Mock(return_value=NS(x=0, y=-2, z=0)),
                    get_transform=lambda: NS(get_forward_vector=lambda: NS(x=0, y=1, z=0)))
        frame = Mock(return_value=NS(find=lambda _id: sample))
        output = Mock(return_value=NS(ok=True))
        isolated = load({"apply_keyboard_control"}, dict(
            state=NS(ego=ego), keyboard_source=lambda: self.source, carla=object(), math=math,
            MutationDenied=MutationDenied, ManualEgoVehicleControlCommand=ManualEgoVehicleControlCommand,
            mutation_gate=self.gate, ego_vehicle_control_service=NS(apply_manual_ego_vehicle_control=output),
            truth_frame_snapshot=frame,
        ))
        forward = ManualEgoVehicleControlCommand(.25, .45, 0)
        reverse = ManualEgoVehicleControlCommand(.25, -.45, 0, reverse=True)
        apply = isolated["apply_keyboard_control"]
        apply(forward)
        self.assertEqual(output.call_args.args[0], ManualEgoVehicleControlCommand(0, .45, 1, reverse=True))
        # Releasing an opposing input must coast in the actual rolling direction.
        apply(ManualEgoVehicleControlCommand(0, .45, 0))
        self.assertEqual(output.call_args.args[0], ManualEgoVehicleControlCommand(0, .45, 0, reverse=True))
        sample.get_velocity.return_value = NS(x=0, y=2, z=0)
        apply(reverse)
        self.assertEqual(output.call_args.args[0], ManualEgoVehicleControlCommand(0, -.45, 1))
        sample.get_velocity.return_value = NS(x=2, y=-.1, z=0)
        apply(reverse)
        self.assertEqual(output.call_args.args[0], reverse)
        frame.return_value = None
        apply(forward)
        self.assertEqual(output.call_args.args[0], ManualEgoVehicleControlCommand(0, .45, 1))
        frame.reset_mock()
        steer_only = ManualEgoVehicleControlCommand(0, -.45, 1)
        apply(steer_only)
        self.assertEqual(output.call_args.args[0], steer_only)
        frame.assert_not_called()
        ego.get_control.assert_not_called()
