"""Synthetic, trigger-aligned fixtures. Nothing here is real vehicle evidence."""
import json
import math
import unittest

from scripts.dynamics_metrics import evaluate_case


U = dict(speedRmseMps=.01, accelRmseMps2=.01, stoppingDistanceErrorM=.01,
         pressure10ErrorMs=1., pressure90ErrorMs=1., coastTimeErrorPct=.2,
         roadWheelRmseDeg=.01, yawRateRmseDegS=.01, sideslipRmseDeg=.01, yawGainErrorPct=.1)


def pair(kind="coast", speed=20):
    lateral = kind in ("step", "slalom", "steady")
    case = {"id": "test", "maneuver": kind, "speedKph": 40 if lateral else speed}
    if lateral:
        case.update(direction=1, targetG=.1, releaseS=2.)

    def trace(hz):
        result = []
        v = case["speedKph"] / 3.6
        for i in range((4 if lateral else 2) * hz + 1):
            t = i / hz
            row = {"tS": t, "speedMps": v, "accelMps2": 0.}
            if kind == "acceleration":
                row.update(speedMps=v * t, accelMps2=v)
            if kind == "coast":
                row.update(speedMps=v * (1 - .2 * t), accelMps2=-.2 * v)
            if kind in ("brake", "emergency"):
                elapsed = min(1, t)
                row.update(speedMps=v * (1 - elapsed), distanceM=v * (elapsed - .5 * elapsed ** 2),
                           brakePressureKPa=100 * min(1., 2 * t), accelMps2=-v * (1 - elapsed))
            if lateral:
                angle = min(t, 1., max(0, 3 - t))
                if kind == "slalom":
                    angle *= 1 - t
                row.update(roadWheelDeg=angle, yawRateDegS=2 * angle, sideslipDeg=.3 * angle)
            result.append(row)
        return result
    return case, trace(20), trace(100)


class DynamicsMetricsTests(unittest.TestCase):
    def score(self, inputs, want, uncertainty=U):
        result = evaluate_case(*inputs, uncertainty=uncertainty)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["status"], want, result)
        self.assertFalse(result["productionAccepted"])
        self.assertEqual(result["referenceSource"], "missing" if len(inputs) < 3 or inputs[2] is None
                         else "unverified")
        return result

    def test_all_maneuvers_and_speeds(self):
        for speed in (20, 40, 60):
            for kind in ("acceleration", "coast", "brake", "emergency"):
                with self.subTest(kind=kind, speed=speed):
                    self.score(pair(kind, speed), "pass")
        for kind in ("step", "slalom", "steady"):
            with self.subTest(kind=kind):
                result = self.score(pair(kind), "pass")
                self.assertEqual(result["metrics"]["roadWheelRmseDeg"]["sampleCount"], 401)

    def test_duplicate_gap_offset_and_too_short_reference(self):
        for fault in ("sim_clock", "duplicate", "missing", "late", "truncated", "nan", "bool"):
            case, sim, ref = pair()
            if fault == "sim_clock":
                del sim[7]
            elif fault == "duplicate":
                ref[10]["tS"] = ref[9]["tS"]
            elif fault == "missing":
                del ref[15]
            elif fault == "late":
                ref[0]["tS"] = .001
            elif fault == "truncated":
                ref.pop()
            elif fault == "nan":
                sim[3]["tS"] = math.nan
            else:
                sim[0]["tS"] = False
            with self.subTest(fault=fault):
                self.score((case, sim, ref), "blocked")

    def test_interpolation_respects_original_trigger_and_between_tick_error(self):
        case, sim, ref = pair("acceleration")
        for i, row in enumerate(sim):
            row["frame"] = 1000 + i
        ref[21]["accelMps2"] += 10  # Missed if compared only at the 20 Hz times.
        metric = self.score((case, sim, ref), "fail")["metrics"]["accelRmseMps2"]
        self.assertAlmostEqual(metric["value"], 10 / math.sqrt(201))
        self.assertEqual(metric["aboveLimitAtS"], [.21])
        self.assertEqual(metric["aboveLimitFrames"], [[1004, 1005]])
        self.assertEqual(metric["p99Abs"], 0)
        self.assertEqual(metric["maxAbs"], 10)

    def test_missing_or_inadequate_uncertainty_blocks_and_no_rounding(self):
        for u in (None, {}, dict(U, speedRmseMps=True), dict(U, accelRmseMps2=-1.),
                  dict(U, speedRmseMps=.17), dict(U, speedRmseMps=math.inf)):
            with self.subTest(u=u):
                self.score(pair(), "blocked", u)
        case, sim, ref = pair()
        for row in sim:
            row["accelMps2"] = 0.
        for row in ref:
            row["accelMps2"] = .375
        u = dict(U, accelRmseMps2=.125)
        self.score((case, sim, ref), "pass", u)
        for row in ref:
            row["accelMps2"] += 1.e-8
        metric = self.score((case, sim, ref), "fail", u)["metrics"]["accelRmseMps2"]
        self.assertLess(metric["value"], .5)
        self.assertGreater(metric["guardedValue"], .5)

    def test_simulation_alone_and_missing_fields_are_not_truth(self):
        case, sim, ref = pair("brake")
        report = self.score((case, sim), "blocked")
        self.assertAlmostEqual(report["simulation"]["stopTimeS"], 1.)
        self.assertIsNone(report["metrics"]["stoppingDistanceErrorM"]["value"])
        sim[3]["modelPressureKPa"] = sim[3].pop("brakePressureKPa")
        result = self.score((case, sim, ref), "blocked")
        self.assertIsNone(result["metrics"]["pressure10ErrorMs"]["value"])
        self.assertEqual(result["metrics"]["stoppingDistanceErrorM"]["status"], "pass")
        for row in sim:
            row["distanceM"] *= 2
        measured = self.score((case, sim, ref), "fail", {})["metrics"]["stoppingDistanceErrorM"]
        self.assertEqual(measured["status"], "fail")
        self.assertEqual(measured["limit"], .5)

    def test_continuous_stop_and_initial_trigger(self):
        case, sim, ref = pair("emergency", 60)
        for row in sim[2:12]:
            row["speedMps"] = 0.  # 0.45 seconds only.
        result = self.score((case, sim, ref), "fail")
        self.assertEqual(result["simulation"]["stopTimeS"], 1.)
        self.assertAlmostEqual(result["metrics"]["stoppingDistanceErrorM"]["limit"], 60 / 3.6 * .05)
        case, sim, ref = pair("brake")
        for row in sim[-10:]:
            row["speedMps"] = .1
        sim[29]["speedMps"] = .1
        result = self.score((case, sim, ref), "blocked")
        self.assertNotIn("stopTimeS", result["simulation"])
        case, sim, ref = pair("brake")
        ref[1]["distanceM"] = -1
        self.score((case, sim, ref), "blocked")

    def test_pressure_is_not_realigned(self):
        case, sim, ref = pair("brake")
        for row in sim:
            row["brakePressureKPa"] = min(100, 200 * max(0., row["tS"] - .15))
        result = self.score((case, sim, ref), "fail")
        for name in ("pressure10ErrorMs", "pressure90ErrorMs"):
            self.assertAlmostEqual(result["metrics"][name]["value"], 150.)
        sim[-1]["brakePressureKPa"] = 0
        self.score((case, sim, ref), "blocked")

    def test_coasting_time_and_unreached_target(self):
        case, sim, ref = pair()
        for row in sim:
            row["speedMps"] = 20 / 3.6 * (1 - .2 * row["tS"] / 1.2)
        result = self.score((case, sim, ref), "fail")
        self.assertAlmostEqual(result["metrics"]["coastTimeErrorPct"]["value"], 20.)
        case, sim, ref = pair("acceleration")
        for row in sim + ref:
            row["speedMps"] = 0.
        self.score((case, sim, ref), "blocked")

    def test_short_reference_preserves_independent_event_failure(self):
        case, sim, ref = pair("emergency")
        for row in sim:
            row["distanceM"] *= 2
        result = self.score((case, sim, ref[:-1]), "fail")
        self.assertEqual(result["metrics"]["speedRmseMps"]["status"], "blocked")
        self.assertEqual(result["metrics"]["stoppingDistanceErrorM"]["status"], "fail")

    def test_zero_yaw_denominator_and_initial_speed_gate(self):
        case, sim, ref = pair("steady")
        for row in sim + ref:
            row["yawRateDegS"] = 0.
        result = self.score((case, sim, ref), "blocked")
        self.assertIsNone(result["metrics"]["yawGainErrorPct"]["value"])
        case, sim, ref = pair("brake")
        ref[0]["speedMps"] += .2
        self.score((case, sim, ref), "blocked")

    def test_pairs_cannot_pass_with_the_wrong_direction_or_missing_channels(self):
        for kind in ("steady", "step", "slalom"):
            case, sim, ref = pair(kind)
            case["direction"] = -1
            result = self.score((case, sim, ref), "blocked")
            self.assertIn("方向不符", str(result["reasons"]))
        case, sim, ref = pair("brake")
        sim[1]["brakePressureKPa"] = None
        result = self.score((case, sim, ref), "blocked")
        self.assertEqual(result["simulation"]["missing"]["brakePressureKPa"], 1)

    def test_steady_gain_final_second_and_return_window(self):
        case, sim, ref = pair("steady")
        for row in sim:
            if 1 <= row["tS"] < 2:
                row["yawRateDegS"] *= 1.06
        report = self.score((case, sim, ref), "fail")
        self.assertAlmostEqual(report["metrics"]["yawGainErrorPct"]["value"], 6.)
        self.assertEqual(report["metrics"]["yawRateRmseDegS"]["status"], "pass")
        case, sim, ref = pair("step")
        self.score((case, sim[:-1], ref), "blocked")
        sim[3]["estimatedSideslipDeg"] = sim[3].pop("sideslipDeg")
        self.score((case, sim, ref), "blocked")
        self.score((dict(case, maneuver="slalom"), *pair("step")[1:]), "blocked")

    def test_malformed_signal_and_header(self):
        for bad in (True, math.inf, 10**400, -1., None, "0.5", 1.e308):
            case, sim, ref = pair()
            sim[0]["speedMps"] = bad
            with self.subTest(bad=bad):
                result = self.score((case, sim, ref), "blocked")
                self.assertTrue(result["reasons"])
        self.score(({}, [], None), "blocked")
        self.score((None, [], None), "blocked")
