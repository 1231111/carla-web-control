"""Diagnostic steering eligibility and command isolation, without CARLA I/O."""
from copy import deepcopy
import json
import math
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import dynamics_steering as steering
from scripts.dynamics_protocol import GRAVITY, Inputs, cases_for
from scripts.vehicle_dynamics import HISTORY, make_plan, profiles


ARCHIVES = HISTORY.parent / "vehicle-dynamics-retest-2026-12-14"
# Keep this whitelist independent of the case generator and the fitter.
CALIBRATION_FILES = {"manifest.json", "plan.json"} | {
    f"{kind}-40-{side}-{level}-r{repeat}.json"
    for kind in ("step", "slalom", "steady") for side in ("left", "right")
    for level in (1, 2) for repeat in (1, 2)
}


class FrozenSteeringTests(unittest.TestCase):
    def calibration_folder(self, archive):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        with tarfile.open(ARCHIVES / archive, "r|xz") as source:
            for member in source:
                if member.name not in CALIBRATION_FILES:
                    continue
                self.assertTrue(member.isfile())
                self.assertTrue(0 < member.size < 1024 * 1024)
                with source.extractfile(member) as data, (folder / member.name).open("xb") as out:
                    out.write(data.read())
        self.assertEqual({p.name for p in folder.iterdir()}, CALIBRATION_FILES)
        return folder

    def test_both_frozen_records_reproduce_without_holdouts_or_summaries(self):
        for archive, blueprint in (("original.tar.xz", "vehicle.tesla.model3"),
                                   ("suv-original.tar.xz", "vehicle.nissan.patrol")):
            with self.subTest(blueprint=blueprint):
                folder = self.calibration_folder(archive)
                record = make_plan({"blueprintId": blueprint})["diagnosticSteering"]
                fitted = steering.fit(folder, record["sourceManifestSha256"])
                self.assertEqual(fitted["calibrationTrials"], 24)
                self.assertEqual(fitted, record)

    def test_reject_changed_sample_or_wrong_manifest_digest(self):
        folder = self.calibration_folder("original.tar.xz")
        digest = make_plan({})["diagnosticSteering"]["sourceManifestSha256"]
        with self.assertRaisesRegex(ValueError, "manifest.json"):
            steering.fit(folder, "0" * 64)
        sample = folder / "steady-40-right-2-r2.json"
        entry = json.loads(sample.read_bytes())
        entry["samples"][10]["lateralAccelMps2"] += .3
        sample.write_text(json.dumps(entry), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "source digest mismatch: steady-40-right-2-r2"):
            steering.fit(folder, digest)

    def test_diagnostic_gain_checks_native_settings_without_touching_replay(self):
        folder = self.calibration_folder("original.tar.xz")
        plan = make_plan({})
        reference = {"commands": [dict(tS=0., throttle=.2, brake=0., steer=-.25)]}
        for kind in ("step", "slalom", "steady"):
            entry = json.loads((folder / f"{kind}-40-left-1-r1.json").read_bytes())
            active, case = entry["physics"]["endReadback"], entry["case"]
            self.assertEqual(steering.diagnostic_gain(plan, case, active, None),
                             plan["diagnosticSteering"]["gains"][kind])
            self.assertEqual(steering.diagnostic_gain(plan, case, active, reference), 1.)
            changed = dict(active, massKg=active["massKg"] + 1.)
            with self.assertRaisesRegex(ValueError, "settings changed"):
                steering.diagnostic_gain(plan, case, changed, None)
            gain = steering.diagnostic_gain(plan, case, changed, reference)
            self.assertEqual(gain, 1.)
            inputs = Inputs(case, plan["actuators"], 2.875, 35., reference, gain=gain)
            self.assertEqual(inputs.request(0., 10.), (.2, 0., -.25))

    def test_valid_json_with_modified_table_is_rejected(self):
        with TemporaryDirectory() as directory:
            table = Path(directory) / "diagnostic_steering.json"
            data = json.loads(steering.TABLE.read_bytes())
            data["vehicle.tesla.model3"]["gains"]["step"] += .01
            table.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(steering, "TABLE", table), self.assertRaisesRegex(ValueError, "table mismatch"):
                make_plan({})


class DiagnosticSteeringTests(unittest.TestCase):
    def test_dry_native_plans_bind_distinct_evidence_and_gains(self):
        sedan = make_plan({})["diagnosticSteering"]
        suv = make_plan({"blueprintId": "vehicle.nissan.patrol"})["diagnosticSteering"]
        for evidence in (sedan, suv):
            for key in ("sourceManifestSha256", "physicsSha256"):
                self.assertRegex(evidence[key], r"^[0-9a-f]{64}$")
            self.assertEqual(set(evidence["gains"]), {"step", "slalom", "steady"})
            for gain in evidence["gains"].values():
                self.assertIsInstance(gain, float)
                self.assertTrue(math.isfinite(gain) and gain > 0)
        for key in ("sourceManifestSha256", "physicsSha256", "gains"):
            self.assertNotEqual(sedan[key], suv[key])
        another = make_plan({})["diagnosticSteering"]
        self.assertEqual(another, sedan)
        self.assertIsNot(another["gains"], sedan["gains"])
        with self.assertRaises(ValueError):
            make_plan({"diagnosticSteering": suv})

    def test_changed_conditions_disable_the_diagnostic_correction(self):
        for blueprint in ("vehicle.tesla.model3", "vehicle.nissan.patrol"):
            for settings in (
                {"surface": "wet"}, {"loadCase": "loaded"},
                {"overrides": {"massKg": 1950.}},
                {"overrides": {"wheels": [{"position": "FL", "maxSteerAngleDeg": 33.}]}},
                {"actuators": {"steer": {"delayMs": 60.}}},
                {"actuators": {"brake": {"riseMs": 130.}}},
            ):
                with self.subTest(blueprint=blueprint, settings=settings):
                    plan = make_plan(dict(settings, blueprintId=blueprint))
                    self.assertIsNone(plan["diagnosticSteering"])

    def test_explicit_profile_requires_matching_calibration_identity(self):
        profile = profiles.verify(HISTORY.with_name("vehicle-physics-model3-2026-12-14.json"))
        selected = make_plan({}, profile)["diagnosticSteering"]
        self.assertEqual(selected["gains"], make_plan({})["diagnosticSteering"]["gains"])
        variant = {k: v for k, v in profile.items() if k != "sha256"}
        variant["massKg"] += 10.
        changed = profiles.seal_profile(variant)
        self.assertNotEqual(profile["sha256"], changed["sha256"])
        self.assertIsNone(make_plan({}, changed)["diagnosticSteering"])

    def test_gain_scales_only_diagnostic_steering_before_actuation(self):
        speed, span, angle, gain = 40 / 3.6, 2.875, 35., 1.6
        for case in cases_for(1, ["step", "slalom", "steady"], [40]):
            with self.subTest(case=case["id"]):
                original = Inputs(case, None, span, angle)
                corrected = Inputs(case, None, span, angle, gain=gain)
                expected = math.degrees(math.atan(span * case["targetG"] * GRAVITY / speed**2))
                expected *= case["direction"] * gain / angle
                self.assertAlmostEqual(corrected.amplitude, expected)
                t = {"step": 0., "slalom": .5, "steady": 1.5}[case["maneuver"]]
                self.assertEqual(original.request(t, speed)[:2], corrected.request(t, speed)[:2])
                item = corrected.step(t, speed)
                self.assertAlmostEqual(item["requestedSteer"], expected)
                self.assertEqual(item["appliedSteer"], 0.)
                if case["maneuver"] == "slalom":
                    self.assertAlmostEqual(corrected.request(1.5, speed)[2], -expected)
                self.assertEqual(corrected.request(case["releaseS"], speed)[2], 0.)

    def test_gain_limits_both_directions_without_changing_pedals(self):
        for case in cases_for(1, ["step"], [40]):
            # The base command fits. Only the compensated command needs clipping.
            angle = 1.6 if case["targetG"] == .1 else 3.2
            self.assertLess(abs(Inputs(case, None, 2.875, angle).amplitude), 1.)
            corrected = Inputs(case, None, 2.875, angle, gain=1.6)
            self.assertEqual(corrected.request(0., 10.)[2], case["direction"])
        for case in cases_for(1, ["acceleration", "coast", "brake", "emergency"], [40]):
            original = Inputs(case, None, 2.875, 35.)
            corrected = Inputs(case, None, 2.875, 35., gain=1.6)
            for t in (0., .05, .2):
                self.assertEqual(corrected.step(t, 10.), original.step(t, 10.))

    def test_replay_preserves_measured_requests_and_between_tick_commands(self):
        case = cases_for(1, ["slalom"], [40])[0]
        reference = {"commands": [
            dict(tS=0., throttle=.14, brake=0., steer=-.8),
            dict(tS=.02, throttle=0., brake=.4, steer=.9),
            dict(tS=.05, throttle=.1, brake=0., steer=-.03),
            dict(tS=.2, throttle=.12, brake=0., steer=.2),
        ]}
        baseline = Inputs(case, None, 2.8, 35., deepcopy(reference))
        replay = Inputs(case, None, 2.8, 35., reference, gain=1.6)
        self.assertEqual(replay.amplitude, baseline.amplitude)
        self.assertEqual(replay.request(0., 10.), (.14, 0., -.8))
        self.assertEqual(replay.request(.02, 10.), (0., .4, .9))
        for t in (0., .05, .1, .15, .2):
            self.assertEqual(replay.step(t, 10.), baseline.step(t, 10.))

    def test_invalid_gain_is_rejected_before_issuing_a_request(self):
        case = cases_for(1, ["step"], [40])[0]
        self.assertLess(Inputs(case, None, 2.8, 35., gain=4.).amplitude, 0.)
        for value in (False, True, "1.6", 0., -1., 4.01, math.inf, math.nan):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Inputs(case, None, 2.8, 35., gain=value)
