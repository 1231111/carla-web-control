"""Read-only ego control contract; bootstrap functions are AST-loaded only."""
from __future__ import annotations

from types import SimpleNamespace as NS
import unittest

from backend.test_lidar_truth_alignment import namespace
from backend.infrastructure.carla.realtime_snapshot_cache import LatestSnapshotCache


def control(steer=.4, throttle=.3, brake=0., reverse=False, hand_brake=False):
    return NS(steer=steer, throttle=throttle, brake=brake, reverse=reverse, hand_brake=hand_brake)


class EgoControlTests(unittest.TestCase):
    def test_both_status_paths_publish_only_ego_cached_control(self):
        for name in ("status_snapshot", "realtime_status_snapshot"):
            with self.subTest(path=name):
                ns, ego, other, world, failures = namespace()
                calls = []
                ego.get_control = lambda: calls.append("ego cached getter") or control(steer=-.375)
                other.type_id = "vehicle.other"
                def forbidden():
                    raise AssertionError("surrounding Actor controls must not be queried")
                other.get_control = forbidden
                ego.get_physics_control = forbidden
                ego.apply_control = forbidden
                result = ns[name](False) if name == "status_snapshot" else ns[name]()
                self.assertEqual(result["ego"]["control"], {
                    "steer": -.375, "throttle": .3, "brake": 0., "reverse": False, "hand_brake": False})
                self.assertEqual(result["ego"]["control_source"], "carla_vehicle_control")
                self.assertNotIn("control", result["actors"][0])
                self.assertEqual(calls, ["ego cached getter"])
                self.assertEqual(world.snapshot_reads, 1)
                self.assertEqual(ego.transform_reads + ego.velocity_reads, 0)
                self.assertEqual(failures, [])

    def test_valid_zero_boundaries_flags_and_changes_are_not_faked_or_rounded(self):
        ns, ego, _, _, _ = namespace()
        current = [control()]
        ego.get_control = lambda: current[0]
        for value in (control(0., 0., 0.), control(-1., 1., 1., True, True), control(1., .5, .75),
                      control(.00001, .00002, .00003)):
            current[0] = value
            result = ns["realtime_status_snapshot"]()["ego"]
            self.assertEqual(result["control"], vars(value))
            self.assertEqual(result["control_source"], "carla_vehicle_control")

    def test_invalid_controls_are_null_without_clamping_or_losing_ego_pose(self):
        invalid = [control(steer=float("nan")), control(steer=float("inf")), control(steer=1.001),
                   control(steer=-1.001), control(steer=True), control(steer="0"),
                   control(throttle=1.01), control(brake=-.01), control(brake=float("nan")),
                   control(reverse=0), control(hand_brake=None), NS(steer=.1), None]
        ns, ego, _, _, failures = namespace()
        for value in invalid:
            with self.subTest(value=value):
                ego.get_control = lambda value=value: value
                result = ns["realtime_status_snapshot"]()["ego"]
                self.assertEqual(result["location"], {"x": 10, "y": 20, "z": 2})
                self.assertIsNone(result["control"])
                self.assertIsNone(result["control_source"])
        self.assertEqual(failures, [])

    def test_missing_or_throwing_getter_is_null_and_missing_ego_remains_absent(self):
        ns, ego, _, world, _ = namespace()
        result = ns["realtime_status_snapshot"]()["ego"]
        self.assertIsNone(result["control"])
        def fail():
            raise RuntimeError("cached actor unavailable")
        ego.get_control = fail
        result = ns["realtime_status_snapshot"]()["ego"]
        self.assertIsNone(result["control"])
        self.assertIsNone(result["control_source"])
        world.frame.actors.pop(ego.id)
        self.assertIsNone(ns["realtime_status_snapshot"]()["ego"])

    def test_fast_vehicle_read_keeps_control_source_without_new_getter_or_mutation(self):
        ns, ego, _, _, _ = namespace()
        calls = []
        ego.get_control = lambda: calls.append(1) or control(steer=.25)
        snapshot = ns["realtime_status_snapshot"]()
        cache = LatestSnapshotCache(lambda: snapshot, monotonic=lambda: 10.)
        with cache._lock:
            cache._enabled = True
            cache._snapshot = snapshot
            cache._captured = cache._completed = 9.
            cache._updated_at = 100.
            cache._sequence = 7
        fast = cache.read_vehicle()
        self.assertEqual(fast["ego"]["control"]["steer"], .25)
        self.assertEqual(fast["ego"]["control_source"], "carla_vehicle_control")
        self.assertEqual(fast["status_freshness"]["age_ms"], 1000.)
        fast["ego"]["control"]["steer"] = -.9
        self.assertEqual(cache.read_vehicle()["ego"]["control"]["steer"], .25)
        self.assertEqual(calls, [1])


if __name__ == "__main__":
    unittest.main()
