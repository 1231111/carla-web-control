"""Baseline calculation with isolated world handles; no client/world writes."""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest

from backend.application.runtime.execution_kernel import ExecutionNotApplied
from backend.application.runtime.pid_baseline import CarlaPIDBaseline


def configuration():
    return {"type": "control", "protocol": "none", "params": {"runtime": "carla-pid-baseline/v1",
        "targetSpeedKmh": 5., "lookaheadM": 4., "maxSteps": 2}}


def braking_configuration(**overrides):
    return {"enabled": True, "minimumDistanceM": 12., "reactionTimeSec": 1.,
        "comfortableDecelMps2": 3., "lateralMarginM": 2., "brakeStrength": .5, **overrides}


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.frame, self.sim = 100, 25.
        self.transform = NS(location=NS(x=1., y=2., z=.2), rotation=NS(yaw=0.))
        self.actors, self.calls = [], []
        self.target = NS(transform=NS(location=NS(x=5., y=2., z=.2)), road_id=1, lane_id=-1)
        self.waypoint = NS(next=lambda distance: [self.target], transform=NS(rotation=NS(yaw=0.)))
        actor = NS(get_transform=lambda: self.transform, get_velocity=lambda: NS(x=0., y=0., z=0.))
        self.world = NS(get_snapshot=lambda: NS(frame=self.frame, timestamp=NS(elapsed_seconds=self.sim), find=lambda actor_id: actor),
            get_map=lambda: NS(get_waypoint=lambda location, **kwargs: self.waypoint), get_actors=lambda: self.actors)
        self.ego = NS(id=34, is_at_traffic_light=lambda: False)
        def factory(ego, **settings):
            self.settings = settings
            def run(speed, waypoint):
                self.calls.append((speed, waypoint))
                return NS(throttle=.2, steer=.01, brake=0.)
            return NS(run_step=run)
        self.factory = factory
        self.baseline = CarlaPIDBaseline(self.world, self.ego, configuration(), controller_factory=factory)

    def test_actual_observation_and_pid_output_no_tick_or_control_write(self):
        result = self.baseline.step()
        self.assertEqual(result["observation"]["frame"], 100)
        self.assertEqual(result["observation"]["simulationTime"], 25.)
        self.assertEqual(result["control"], {"throttle": .2, "steer": .01, "brake": 0.})
        self.assertEqual(self.calls, [(5., self.target)])
        self.assertEqual(self.settings["args_longitudinal"]["dt"], .05)
        self.assertEqual((self.frame, self.sim), (100, 25.))

    def test_native_participant_ahead_forces_brake_and_is_not_claimed_perception(self):
        self.actors = [NS(id=88, type_id="walker.pedestrian.0001", get_location=lambda: NS(x=4., y=2., z=.2))]
        result = self.baseline.step()
        self.assertEqual(result["control"]["brake"], 1.)
        self.assertEqual(result["control"]["throttle"], 0.)
        self.assertEqual(result["observation"]["hazard"]["actorId"], 88)
        self.assertEqual(self.calls[0][0], 0.)
        self.assertIn("ground-truth", result["observation"]["inputSource"])

    def test_red_light_brakes_using_actual_signal(self):
        self.ego.is_at_traffic_light = lambda: True
        self.ego.get_traffic_light = lambda: NS(get_state=lambda: "TrafficLightState.Red")
        self.assertEqual(self.baseline.step()["control"]["brake"], 1.)

    def test_mandatory_signal_brake_does_not_depend_on_an_optional_actor_scan(self):
        self.ego.is_at_traffic_light = lambda: True
        self.ego.get_traffic_light = lambda: NS(get_state=lambda: "TrafficLightState.Red")
        self.world.get_actors = lambda: self.fail("signal stop must not wait for actor scan")
        self.assertEqual(self.baseline.step()["control"]["brake"], 1.)

    def configured(self, **overrides):
        config = configuration()
        config["params"]["braking"] = braking_configuration(**overrides)
        return CarlaPIDBaseline(self.world, self.ego, config, controller_factory=self.factory)

    def test_early_configuration_changes_actual_pid_command_and_evidence(self):
        self.actors = [NS(id=88, type_id="vehicle.tesla.model3", get_location=lambda: NS(x=11., y=2., z=.2))]
        unchanged = self.baseline.step()
        early = self.configured(minimumDistanceM=12., brakeStrength=.4).step()
        shorter = self.configured(minimumDistanceM=8.).step()
        self.assertEqual(unchanged["control"]["throttle"], .2)
        self.assertEqual(shorter["control"]["throttle"], .2)
        self.assertEqual(early["control"], {"throttle": 0., "steer": .01, "brake": .4})
        self.assertEqual(early["observation"]["hazard"]["policy"], "configured-early")
        self.assertEqual(early["observation"]["braking"]["configuration"]["minimumDistanceM"], 12.)
        self.assertTrue(early["observation"]["braking"]["mandatorySafetyProtection"])
        disabled = self.configured(enabled=False).step()
        self.assertEqual(disabled["control"]["throttle"], .2)

    def test_disabled_or_weak_config_cannot_disable_red_light_or_near_walker_stop(self):
        for enabled in (True, False):
            self.actors = [NS(id=88, type_id="walker.pedestrian.0001", get_location=lambda: NS(x=4., y=2., z=.2))]
            near = self.configured(enabled=enabled, brakeStrength=.1, lateralMarginM=.5).step()
            self.assertEqual(near["control"]["brake"], 1.)
            self.assertEqual(near["observation"]["hazard"]["policy"], "mandatory-safety")
            self.ego.is_at_traffic_light = lambda: True
            self.ego.get_traffic_light = lambda: NS(get_state=lambda: "TrafficLightState.Red")
            self.assertEqual(self.configured(enabled=enabled, brakeStrength=.1).step()["control"]["brake"], 1.)
            self.ego.is_at_traffic_light = lambda: False

    def test_early_actor_iteration_cannot_hide_a_later_emergency(self):
        self.actors = [NS(id=77, type_id="vehicle.tesla.model3", get_location=lambda: NS(x=11., y=2., z=.2)),
            NS(id=88, type_id="walker.pedestrian.0001", get_location=lambda: NS(x=4., y=2., z=.2))]
        result = self.configured(brakeStrength=.1).step()
        self.assertEqual(result["control"]["brake"], 1.)
        self.assertEqual(result["observation"]["hazard"]["actorId"], 88)

    def test_invalid_braking_configuration_rejects_before_pid_construction(self):
        for field, value in (("enabled", 1), ("minimumDistanceM", 5), ("minimumDistanceM", 31),
                ("reactionTimeSec", -1), ("reactionTimeSec", 4), ("comfortableDecelMps2", 0),
                ("comfortableDecelMps2", 7), ("lateralMarginM", .4), ("lateralMarginM", 6),
                ("brakeStrength", 0), ("brakeStrength", 1.1), ("minimumDistanceM", True),
                ("brakeStrength", float("nan")), ("reactionTimeSec", float("inf"))):
            config = configuration(); config["params"]["braking"] = braking_configuration(**{field: value})
            with self.assertRaises(ExecutionNotApplied) as caught:
                CarlaPIDBaseline(self.world, self.ego, config, controller_factory=lambda *args, **kwargs: self.fail("invalid config reached PID"))
            self.assertEqual(caught.exception.code, "invalid_baseline_configuration")
        for value in (None, {}, {**braking_configuration(), "unknown": 1}):
            config = configuration(); config["params"]["braking"] = value
            with self.assertRaises(ExecutionNotApplied):
                CarlaPIDBaseline(self.world, self.ego, config, controller_factory=self.factory)

    def test_configuration_snapshot_does_not_change_with_mutated_registry(self):
        config = configuration(); config["params"]["braking"] = braking_configuration()
        instance = CarlaPIDBaseline(self.world, self.ego, config, controller_factory=self.factory)
        config["params"]["braking"]["minimumDistanceM"] = 6.
        self.actors = [NS(id=88, type_id="vehicle.tesla.model3", get_location=lambda: NS(x=11., y=2., z=.2))]
        self.assertEqual(instance.step()["control"]["brake"], .5)

    def test_ambiguous_or_missing_route_rejects_without_invented_plan(self):
        for next_waypoints in ([], [self.target, self.target]):
            self.waypoint.next = lambda distance: next_waypoints
            with self.assertRaises(ExecutionNotApplied) as caught:
                self.baseline.step()
            self.assertEqual(caught.exception.code, "baseline_route_ambiguous")
        self.assertEqual(self.calls, [])

    def test_bound_step_limit_rejects_instead_of_indefinite_execution(self):
        self.baseline.step(); self.baseline.step()
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.baseline.step()
        self.assertEqual(caught.exception.code, "baseline_step_limit")
        self.assertEqual(len(self.calls), 2)

    def test_reverse_lane_alignment_or_behind_target_rejected_before_pid(self):
        self.waypoint.transform.rotation.yaw = 180.
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.baseline.step()
        self.assertEqual(caught.exception.code, "baseline_route_misaligned")
        self.waypoint.transform.rotation.yaw = 0.
        self.target.transform.location.x = -5.
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.baseline.step()
        self.assertEqual(caught.exception.code, "baseline_target_behind")
        self.assertEqual(self.calls, [])

    def test_invalid_configuration_rejected_before_controller_construction(self):
        for key, value in (("targetSpeedKmh", 100), ("lookaheadM", 0), ("maxSteps", 61), ("maxSteps", True), ("runtime", "unknown")):
            config = configuration(); config["params"][key] = value
            with self.assertRaises(ExecutionNotApplied):
                CarlaPIDBaseline(self.world, self.ego, config, controller_factory=self.factory)

    def test_external_tick_during_computation_rejected(self):
        original = self.baseline._controller.run_step
        def advances(speed, waypoint):
            self.frame += 1
            return original(speed, waypoint)
        self.baseline._controller.run_step = advances
        with self.assertRaises(ExecutionNotApplied) as caught:
            self.baseline.step()
        self.assertEqual(caught.exception.code, "baseline_input_changed")


if __name__ == "__main__":
    unittest.main()
