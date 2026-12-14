"""Synthetic commands for the isolated, uncalibrated actuator models."""
import json
import math
import unittest
from unittest.mock import patch

from scripts import actuator_models
from scripts.actuator_models import Actuators


class ActuatorsTests(unittest.TestCase):
    def test_fractional_delay_build_and_release(self):
        a = Actuators({"brake": {"delayMs": 35, "riseMs": 100, "fallMs": 45, "ratePerS": 100},
                       "maxPressureKPa": 7000})
        self.assertEqual(a.step(0, .8, 0)["modelPressureKPa"], 0)
        self.assertEqual(a.step(.035, .8, 0)["appliedBrake"], 0)
        at_50 = a.step(.05, 0, 0)
        self.assertAlmostEqual(at_50["appliedBrake"], .8 * (1 - math.exp(-.015 / .1)))
        self.assertAlmostEqual(at_50["modelPressureKPa"], 7000 * at_50["appliedBrake"])
        self.assertNotIn("brakePressureKPa", at_50)
        # Pulse goes low at .085 even when no sample falls on that boundary.
        self.assertAlmostEqual(a.step(.13, 0, 0)["appliedBrake"],
                               .8 * (1 - math.exp(-.05 / .1)) * math.exp(-1))

    def test_multiple_scheduled_steps_within_one_interval(self):
        a = Actuators({"brake": {"delayMs": 100, "riseMs": 100, "fallMs": 100, "ratePerS": 100}})
        for i, level in enumerate([1, .5, .25]):
            self.assertEqual(a.step(i * .02, level, 0)["appliedBrake"], 0)
        level = 1 - math.exp(-.2)
        level = .5 + (level - .5) * math.exp(-.2)
        level = .25 + (level - .25) * math.exp(-.2)
        self.assertAlmostEqual(a.step(.16, .25, 0)["appliedBrake"], level)

    def test_saturation_slew_and_transition(self):
        a = Actuators({"brake": {"delayMs": 0, "riseMs": 100, "saturation": .7, "ratePerS": 2}})
        self.assertEqual(a.step(0, 1, 0)["requestedBrake"], 1)
        self.assertAlmostEqual(a.step(.1, 1, 0)["appliedBrake"], .2)
        self.assertAlmostEqual(a.step(.35, 1, 0)["appliedBrake"], .7 - .2 / math.e)
        final = a.step(10, 1, 0)
        self.assertEqual(final["appliedBrake"], .7)
        self.assertEqual(final["modelPressureKPa"], 7000)
        self.assertEqual(Actuators({"brake": {"saturation": 0}}).step(0, 1, 0)["appliedBrake"], 0)

    def test_steer_independent_delay_signed_saturation(self):
        a = Actuators({"steer": {"delayMs": 75, "saturation": .6, "ratePerS": 3}})
        a.step(0, 1, -1)
        self.assertEqual(a.step(.07, 1, -1)["appliedSteer"], 0)
        value = a.step(.1, 1, -1)
        self.assertAlmostEqual(value["appliedSteer"], -.075)
        self.assertEqual(value["requestedSteer"], -1)
        self.assertGreater(value["appliedBrake"], 0)
        self.assertEqual(a.step(10, 0, -1)["appliedSteer"], -.6)

    def test_reversal_is_stable_with_coarse_or_fine_sampling(self):
        config = {"steer": {"delayMs": 0, "riseMs": 140, "fallMs": 65, "ratePerS": 1.5}}
        for target in (-1, -.03):
            a = Actuators(config)
            b = Actuators(config)
            for model in [a, b]:
                model.step(0, 0, 1)
                model.step(1, 0, target)
            single = a.step(2, 0, target)["appliedSteer"]
            for i in range(100):
                fine = b.step(1 + (i + 1) * .01, 0, target)["appliedSteer"]
            self.assertAlmostEqual(single, fine)
            self.assertLess(single, 0)
            self.assertGreaterEqual(single, target)

    def test_reset_reproducible_and_no_config_aliasing(self):
        config = {"steer": {"delayMs": 20}}
        model = Actuators(config)
        config["steer"]["delayMs"] = 0
        self.assertEqual(model.spec["steer"]["delayMs"], 20)
        first = [model.step(i / 20, 1, .3) for i in range(6)]
        old = model.snapshot()
        self.assertFalse(old["calibrationVerified"])
        self.assertEqual(old, json.loads(json.dumps(old, allow_nan=False)))
        old["spec"]["steer"]["delayMs"] = 500
        old["last"]["appliedSteer"] = -1
        self.assertNotEqual(old, model.snapshot())
        model.reset()
        self.assertIsNone(model.snapshot()["tS"])
        self.assertEqual(first, [model.step(i / 20, 1, .3) for i in range(6)])

    def test_faults_never_advance_time_or_one_channel(self):
        a = Actuators()
        a.step(.1, 1, 1)
        expected = a.snapshot()
        for args in ((.1, 0, 0), (.09, 1, 0), (math.nan, 1, 0), (.2, True, 0),
                     (.2, -.1, 0), (.2, 1.1, 0), (.2, 0, -1.01), (.2, 0, 1.01),
                     (.2, 0, None), (.2, 1, math.inf), (.2, 0, math.nan)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                a.step(*args)
            self.assertEqual(expected, a.snapshot())

    def test_invalid_spec(self):
        for spec in ([], {"foo": 3}, {"maxPressureKPa": True}, {"maxPressureKPa": -1},
                     {"brake": None}, {"steer": {"unknown": 1}},
                     {"brake": {"delayMs": -1}}, {"steer": {"riseMs": 0}},
                     {"brake": {"fallMs": "100"}}, {"steer": {"saturation": 1.1}},
                     {"brake": {"ratePerS": math.inf}}, {"steer": {"ratePerS": 0}}):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                Actuators(spec)

    def test_queue_bound_rejects_overload_without_silent_loss(self):
        a = Actuators()
        with patch.object(actuator_models, "_MAX_PENDING", 1):
            a.step(0, 0, .3)
            expected = a.snapshot()
            with self.assertRaises(ValueError):
                a.step(.01, 1, -.3)
            self.assertEqual(a.snapshot(), expected)
            a.step(.05, 1, -.3)
            self.assertEqual(len(a.snapshot()["steer"]["pending"]), 1)
