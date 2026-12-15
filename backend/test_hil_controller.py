"""Isolated in-memory transport and controllable monotonic time only."""
from __future__ import annotations

from copy import deepcopy
import json
import math
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

if __package__:
    from .application.runtime.hil_controller import HilController, SCHEMA
    from .application.runtime.simulation_runtime import SimulationRuntime, compile_scene
else:
    from application.runtime.hil_controller import HilController, SCHEMA
    from application.runtime.simulation_runtime import SimulationRuntime, compile_scene


MAP = {"speedMps": {"name": "speed", "unit": "km/h"},
       "yawDeg": {"name": "yaw", "unit": "rad"},
       "throttle": {"name": "drive", "unit": "%"},
       "brake": {"name": "brake", "unit": "ratio"},
       "steer": {"name": "wheel", "unit": "%"}}
OBS = {"runId": "fixture-run", "frame": 801, "timestampMs": 12000, "speedMps": 5., "yawDeg": -90.}
NEXT = OBS | {"frame": 802, "timestampMs": 12050}
STOP = {"throttle": 0., "brake": 1., "steer": 0.}
ACTION = {"throttle": .2, "brake": 0., "steer": -.15}


class Fixture:
    isolated = True
    connected = True
    interlock = True

    def __init__(self):
        self.now = self.heartbeat_ns = 1_000_000_000
        self.calls = []
        self.adjust = lambda r: r

    def controller(self, **changes):
        return HilController("fixture-run", **({"transport": self, "clock_ns": lambda: self.now,
            "signal_map": MAP, "timeout_ms": 250, "heartbeat_ms": 500} | changes))

    def exchange(self, request, *, timeout_ms):
        self.calls.append((deepcopy(request), timeout_ms))
        self.now += 1_000_000
        reply = {**request, "interlock": True, "issuedNs": self.now, "heartbeatNs": self.heartbeat_ns,
                 "signals": {"drive": {"unit": "%", "value": 20}, "wheel": {"unit": "%", "value": -15},
                             "brake": {"unit": "ratio", "value": 0}}}
        return self.adjust(reply)


class ControllerTests(unittest.TestCase):
    def assert_latched(self, port, link, count=1):
        self.assertTrue(port.status()["locked"])
        self.assertFalse(port.status()["ready"])
        self.assertFalse(port.status()["productionAccepted"])
        link.connected = link.interlock = link.isolated = True
        link.heartbeat_ns = link.now
        self.assertEqual(port.action(NEXT), STOP)
        self.assertEqual(len(link.calls), count)

    def test_blocked_by_default_and_no_real_transport_fallback(self):
        self.assertEqual(HilController("fixture-run").action(OBS), STOP)
        for change in ({"isolated": False}, {"isolated": 1}, {"connected": False},
                       {"interlock": False}, {"heartbeat_ns": -1}, {"heartbeat_ns": 1_000_000_001}):
            with self.subTest(change=change):
                link = Fixture()
                vars(link).update(change)
                port = link.controller()
                self.assertEqual(port.action(OBS), STOP)
                self.assert_latched(port, link, 0)
        link = Fixture()
        self.assert_latched(link.controller(signal_map=None), link, 0)

    def test_runtime_requires_exact_run_mapping_and_interlock_before_dispatch(self):
        link = Fixture()
        port = link.controller()
        run = OBS["runId"]
        digest = port.status()["signalMapHash"]
        for name, sha, channel in ((run, digest, None), (run, "a" * 64, port), ("other", digest, port)):
            with self.assertRaises(ValueError):
                compile_scene("hil", name, None, signal_map_hash=sha, hil=channel)
        plan = compile_scene("hil", run, None, signal_map_hash=digest, hil=port)
        writes = []
        actor = NS(id=55, apply_control=writes.append)
        runtime = SimulationRuntime(plan, NS(), lambda: None, carla=NS(VehicleControl=dict), hil=port)
        with self.assertRaises(ValueError):
            runtime.dispatch([(actor, ACTION)], observation=OBS)
        runtime.dispatch([(actor, None)], observation=OBS)
        self.assertEqual(writes, [ACTION])
        link.interlock = False
        with self.assertRaisesRegex(RuntimeError, "stop submitted"):
            runtime.dispatch([(actor, None)], observation=NEXT)
        self.assertEqual(writes, [ACTION, STOP])
        self.assertEqual(len(link.calls), 1)
        runtime.cleanup(None)
        self.assertTrue(port.status()["locked"])

    def test_exact_signal_units_nonce_and_frozen_mapping(self):
        link = Fixture()
        mapping = deepcopy(MAP)
        port = link.controller(signal_map=mapping)
        mapping["throttle"]["name"] = "tampered"
        self.assertTrue(port.status()["ready"])
        self.assertEqual(port.action(OBS), ACTION)
        self.assertEqual(port.action(NEXT), ACTION)
        request, limit = link.calls[0]
        self.assertEqual(limit, 250)
        self.assertEqual(request["schemaVersion"], SCHEMA)
        self.assertEqual(request["runId"], OBS["runId"])
        self.assertEqual(request["signalMapHash"], port.status()["signalMapHash"])
        self.assertEqual(request["signals"]["speed"], {"unit": "km/h", "value": 18.})
        self.assertAlmostEqual(request["signals"]["yaw"]["value"], -math.pi / 2)
        self.assertEqual(request["deadlineNs"] - request["sentNs"], 250_000_000)
        self.assertNotEqual(request["nonce"], link.calls[1][0]["nonce"])
        self.assertFalse(port.status()["productionAccepted"])
        port.close()
        self.assert_latched(port, link, 2)

    def test_map_constraints(self):
        link = Fixture()
        for key, change in (("throttle", {"name": "speed"}), ("steer", {"unit": "deg"}),
                            ("speedMps", {"unit": "mph"}), ("brake", {"extra": True})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                link.controller(signal_map=MAP | {key: MAP[key] | change})
        for value in (True, 0, -1, float("inf"), 1001):
            with self.assertRaises(ValueError):
                link.controller(timeout_ms=value)
        self.assertFalse(link.calls)

    def test_invalid_observation_or_clock_cannot_reach_transport(self):
        for update in ({"frame": 801}, {"frame": 803}, {"timestampMs": OBS["timestampMs"]},
                       {"frame": True}, {"runId": "foreign"}, {"speedMps": math.nan}, {"extra": 3}):
            with self.subTest(update=update):
                link = Fixture()
                port = link.controller()
                self.assertEqual(port.action(OBS), ACTION)
                self.assertEqual(port.action(NEXT | update), STOP)
                self.assert_latched(port, link)
        link = Fixture()
        port = link.controller()
        link.now -= 1
        self.assertEqual(port.action(OBS), STOP)
        self.assert_latched(port, link, 0)

    def test_unbound_stale_and_interlock_responses_lock_without_retry(self):
        for update in ({"frame": 800}, {"frame": 801.0}, {"runId": "other"}, {"timestampMs": 0},
                       {"nonce": "replay"}, {"signalMapHash": "bad"}, {"schemaVersion": "unsupported"},
                       {"deadlineNs": 10**10}, {"sentNs": 0}, {"extra": 0}, {"interlock": 1},
                       {"issuedNs": 999_999_999}, {"issuedNs": 1_000_000_000_000},
                       {"heartbeatNs": 0}, {"heartbeatNs": 1_002_000_000}):
            with self.subTest(update=update):
                link = Fixture()
                link.adjust = lambda row: row | update
                port = link.controller()
                self.assertEqual(port.action(OBS), STOP)
                self.assert_latched(port, link)

    def test_invalid_signal_range_unit_or_pedal_conflict_is_not_clamped(self):
        for key, update in (("drive", {"unit": "ratio"}), ("brake", {"value": .8}),
                            ("drive", {"value": False}), ("drive", {"value": float("nan")}),
                            ("wheel", {"value": -101}), ("brake", {"unexpected": True})):
            with self.subTest(key=key, update=update):
                link = Fixture()
                def adjust(row):
                    row["signals"][key].update(update)
                    return row
                link.adjust = adjust
                port = link.controller()
                self.assertEqual(port.action(OBS), STOP)
                self.assert_latched(port, link)

    def test_expiry_link_loss_or_interlock_change_during_exchange(self):
        for update in ({"connected": False}, {"interlock": False}, {"isolated": False},
                       {"now": 1_250_000_000}, {"heartbeat_ns": 0}):
            with self.subTest(update=update):
                link = Fixture()
                def adjust(row):
                    vars(link).update(update)
                    return row
                link.adjust = adjust
                port = link.controller()
                self.assertEqual(port.action(OBS), STOP)
                self.assert_latched(port, link)
        link = Fixture()
        port = link.controller()
        link.now += 500_000_000
        self.assertEqual(port.status()["reason"], "stale_heartbeat")
        self.assert_latched(port, link, 0)

    def test_expired_wait_wins_over_a_late_reply_before_next_clock_sample(self):
        link = Fixture()
        port = link.controller()
        # Force the result to be visible just as the OS reports a timed-out
        # wait, while the source clock still lies inside the decision budget.
        wait = port._wake.wait
        def timed_out(timeout):
            self.assertTrue(wait(timeout))
            return False
        with patch.object(port._wake, "wait", timed_out):
            self.assertEqual(port.action(OBS), STOP)
        self.assertEqual(port.status()["reason"], "deadline_expired")
        self.assert_latched(port, link)

    def test_blocking_fixture_has_an_independent_deadline_and_late_result_is_discarded(self):
        link = Fixture()
        unlock, done = threading.Event(), threading.Event()

        def hold(row):
            unlock.wait(2)
            done.set()
            return row

        link.adjust = hold
        port = link.controller(timeout_ms=100)
        try:
            self.assertEqual(port.action(OBS), STOP)
            self.assertEqual(port.status()["reason"], "deadline_expired")
            self.assertFalse(done.is_set())
        finally:
            unlock.set()
        self.assertTrue(done.wait(1))
        self.assert_latched(port, link)

    def test_close_or_concurrent_frame_wakes_outstanding_action(self):
        for close in (False, True):
            with self.subTest(close=close):
                link = Fixture()
                entered, release = threading.Event(), threading.Event()

                def hold(row):
                    entered.set()
                    release.wait(2)
                    return row

                link.adjust = hold
                port = link.controller(timeout_ms=1000)
                result = []
                caller = threading.Thread(target=lambda: result.append(port.action(OBS)))
                caller.start()
                try:
                    self.assertTrue(entered.wait(1))
                    if close:
                        port.close()
                    else:
                        self.assertEqual(port.action(NEXT), STOP)
                    caller.join(.5)
                    self.assertEqual(result, [STOP])
                finally:
                    release.set()
                    caller.join(2)
                self.assert_latched(port, link)

    def test_does_not_expose_transport_errors(self):
        link = Fixture()
        def fail(row):
            raise OSError("private-fixture")
        link.adjust = fail
        port = link.controller()
        self.assertEqual(port.action(OBS), STOP)
        self.assertNotIn("private-fixture", json.dumps(port.status()))
        self.assert_latched(port, link)
