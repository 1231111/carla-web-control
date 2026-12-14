"""Synthetic maneuver requests, replay clocks and coverage screens. No CARLA I/O."""
from collections import Counter
import math
import unittest

from scripts.dynamics_protocol import GRAVITY, Inputs, cases_for, disqualifications, steering_wave


def _case(kind):
    return cases_for(1, [kind], [40])[0]


class DynamicsProtocolTests(unittest.TestCase):
    def test_full_matrix_and_holdout_order(self):
        plan = cases_for()
        self.assertEqual(plan, cases_for())
        self.assertEqual(len(plan), 120)
        self.assertEqual(len({c["id"] for c in plan}), len(plan))
        self.assertEqual([c["split"] for c in plan], ["calibration"] * 48 + ["holdout"] * 72)
        counts = Counter((c["maneuver"], c["speedKph"], c["direction"], c["targetG"]) for c in plan)
        expected = {(kind, speed, 0, 0) for speed in (20, 40, 60)
                    for kind in ("acceleration", "coast", "brake", "emergency")}
        expected.update((kind, 40, sign, g) for sign in (-1, 1) for g in (.1, .2)
                        for kind in ("step", "slalom", "steady"))
        self.assertEqual(counts, Counter({condition: 5 for condition in expected}))
        for repeat in range(1, 6):
            self.assertEqual(sum(c["repeat"] == repeat for c in plan), 24)

    def test_filters_and_invalid_plans(self):
        plan = cases_for(3, ("coast", "emergency"), (60, 20))
        self.assertEqual(len(plan), 12)
        self.assertEqual([c["speedKph"] for c in plan[:4]], [60, 20, 60, 20])
        for options in (dict(repeats=0), dict(repeats=6), dict(repeats=True), dict(repeats=2.),
                        dict(maneuvers=[]), dict(maneuvers=["step", "step"]), dict(maneuvers=["unknown"]),
                        dict(maneuvers=42), dict(maneuvers=[["coast"]]), dict(maneuvers="step"),
                        dict(speeds=[]), dict(speeds=[40.]), dict(speeds=[True]), dict(speeds=[20, 20]),
                        dict(speeds=[["20"]]), dict(speeds=40), dict(speeds=[50]), dict(speeds=["20"]),
                        dict(maneuvers=["slalom"], speeds=[20, 60])):
            with self.subTest(options=options), self.assertRaises(ValueError):
                cases_for(**options)

    def test_longitudinal_requests_and_independent_actuator_state(self):
        for kind, request in (("acceleration", (.7, 0., 0.)), ("coast", (0., 0., 0.)),
                              ("brake", (0., .35, 0.)), ("emergency", (0., 1., 0.))):
            inputs = Inputs(_case(kind), None, 2.8, 35.)
            self.assertEqual(inputs.request(0., 0.), request)
            first = inputs.step(0., 0.)
            self.assertEqual(first["requestedBrake"], request[1])
            self.assertEqual(first["appliedBrake"], 0.)
            self.assertEqual(first["appliedThrottle"], request[0])
            last = inputs.step(.5, 0.)
            if request[1]:
                self.assertGreater(last["appliedBrake"], 0.)
                self.assertLessEqual(last["appliedBrake"], request[1])
                self.assertGreater(last["modelPressureKPa"], 0.)

    def test_lateral_waveforms_return_and_limits(self):
        step, steady, slalom = map(_case, ("step", "steady", "slalom"))
        self.assertEqual(steering_wave(step, 0.), 1.)
        self.assertEqual(steering_wave(steady, 0.), 0.)
        self.assertAlmostEqual(steering_wave(steady, .75), .5)
        self.assertEqual(steering_wave(steady, 1.5), 1.)
        for phase in range(6):
            self.assertAlmostEqual(steering_wave(slalom, phase + .5), (-1.) ** phase)
        for case in (step, steady, slalom):
            self.assertEqual(steering_wave(case, case["releaseS"]), 0.)
            self.assertEqual(steering_wave(case, case["releaseS"] + 2.), 0.)
        for span, angle in ((.5, 35), (11, 35), (2.8, 0), (2.8, 91), (math.nan, 35)):
            with self.subTest(span=span, angle=angle), self.assertRaises(ValueError):
                Inputs(step, None, span, angle)
        left, right = (Inputs(dict(step, direction=s), None, 2.8, 35.) for s in (-1, 1))
        self.assertLess(left.amplitude, 0.)
        self.assertEqual(left.amplitude, -right.amplitude)
        self.assertAlmostEqual(right.amplitude, math.degrees(math.atan(2.8 * .1 * GRAVITY / (40/3.6)**2)) / 35)
        self.assertEqual(Inputs(step, None, 2.8, .01).amplitude, -1.)
        self.assertEqual(left.request(0, 0)[0], .65)
        self.assertEqual(left.request(0, 40)[0], 0.)

    def test_causal_replay_and_no_extrapolation(self):
        reference = {"commands": [
            {"tS": 0., "throttle": .12, "brake": 0., "steer": .01},
            {"tS": .01, "throttle": 0., "brake": .71, "steer": -.1},
            {"tS": .5, "throttle": .1, "brake": 0., "steer": -.2},
        ]}
        replay = Inputs(_case("step"), None, 2.8, 35., reference)
        self.assertEqual(replay.request(.009, 0.), (.12, 0., .01))
        self.assertEqual(replay.request(.01, 0.), (0., .71, -.1))
        self.assertEqual(replay.request(.499, 0.), (0., .71, -.1))
        self.assertEqual(replay.request(.5, 0.), (.1, 0., -.2))
        for stamp in (-.1, math.nan, .501):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                replay.request(stamp, 0.)
        replay.step(0., 0.)
        replay.step(.05, 0.)
        change = replay.step(.5, 0.)
        self.assertEqual(change["requestedThrottle"], .1)
        self.assertGreater(change["appliedBrake"], 0.)
        self.assertEqual(change["appliedThrottle"], 0.)

    def test_coverage_is_directional_and_rejects_bad_measurements(self):
        slalom = _case("slalom")
        step = _case("step")
        coast = _case("coast")
        self.assertTrue(disqualifications(coast, []))
        self.assertFalse(disqualifications(coast, [{}]))
        left = {"lateralAccelMps2": -.1 * GRAVITY}
        right = {"lateralAccelMps2": .1 * GRAVITY}
        self.assertFalse(disqualifications(step, [left]))
        self.assertTrue(disqualifications(step, [right]))
        self.assertTrue(disqualifications(step, [{"lateralAccelMps2": -.112 * GRAVITY}]))
        self.assertFalse(disqualifications(slalom, [left, right]))
        self.assertTrue(disqualifications(slalom, [left]))
        for invalid in (None, False, math.nan, math.inf):
            with self.subTest(value=invalid):
                self.assertTrue(disqualifications(slalom, [left, {"lateralAccelMps2": invalid}, right]))

    def test_between_tick_actuator_pulses_are_integrated_without_looking_ahead(self):
        data = {"commands": [dict(tS=i/100, throttle=0., brake=float(i == 2), steer=float(i == 2))
                             for i in range(12)]}
        replay = Inputs(_case("brake"), None, 2.9, 35., data)
        for t in (0., .05):
            item = replay.step(t, 0.)
            self.assertEqual(item["appliedBrake"], 0.)
            self.assertEqual(item["appliedSteer"], 0.)
        changed = replay.step(.1, 0.)
        self.assertEqual(changed["requestedBrake"], 0.)
        self.assertEqual(changed["sourceCommandTimeS"], .1)
        self.assertGreater(changed["appliedBrake"], 0.)
        self.assertGreater(changed["appliedSteer"], 0.)
