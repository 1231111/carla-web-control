"""P1: complete-expansion hash + per-parameter receipt rows (目标/回读/误差/容差/判定)."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_dynamics_receipt.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
import math
import struct
import unittest

from app.dynamics_contract import (expand_params, expanded_dict_hash,
                                   expanded_params_hash, parameter_meta,
                                   profile_expanded_params_hash,
                                   verify_expanded_params_hash)
from app.dynamics_evidence import (build_parameter_receipts,
                                   build_receipt_evidence, float32_step,
                                   parameter_tolerance, verify_receipt_evidence)


PARAMS = {
    "wheels": [{"position": "RR", "absEnabled": True, "frictionMultiplier": 1.1},
               {"position": "FL", "frictionMultiplier": 1.2, "radiusM": 0.34}],
    "torqueCurve": [[0, 100.0], [5000, 500.0]],
    "forwardGearRatios": [3.5, 2.1],
    "centerOfMassM": {"z": 0.17, "x": 0.1},
    "massKg": 1900,
    "useAutomaticGears": True,
}


def profile(params=None):
    return {"model": "tesla-model3",
            "nativePhysics": {"schemaVersion": "aw-hil.native-dynamics/2",
                              "blueprintId": "vehicle.tesla.model3",
                              "source": "fixture", "params": params or deepcopy(PARAMS)}}


class ExpansionTests(unittest.TestCase):
    def test_expand_flattens_every_positional_leaf_in_canonical_order(self):
        expanded = expand_params(PARAMS)
        self.assertEqual(list(expanded), [
            "massKg", "centerOfMassM.x", "centerOfMassM.z",
            "torqueCurve[0][0]", "torqueCurve[0][1]",
            "torqueCurve[1][0]", "torqueCurve[1][1]",
            "forwardGearRatios[0]", "forwardGearRatios[1]",
            "useAutomaticGears",
            "wheels.FL.frictionMultiplier", "wheels.FL.radiusM",
            "wheels.RR.frictionMultiplier", "wheels.RR.absEnabled"])
        self.assertEqual(expanded["wheels.RR.absEnabled"], True)
        self.assertEqual(expand_params({}), {})

    def test_expand_rejects_malformed_shapes(self):
        for bad in (None, [], {"massKg": float("nan")}, {"massKg": "1900"},
                    {"centerOfMassM": {}}, {"forwardGearRatios": []},
                    {"wheels": [{"position": "FL"}]},
                    {"wheels": [{"position": "XX", "radiusM": 0.3}]},
                    {"wheels": [{"position": "FL", "radiusM": 0.3},
                                {"position": "FL", "radiusM": 0.31}]}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                expand_params(bad)

    def test_expanded_parameter_meta_chinese_name_and_unit(self):
        self.assertEqual(parameter_meta("centerOfMassM.x"),
                         {"labelZh": "重心位置 X 轴", "unit": "m"})
        self.assertEqual(parameter_meta("wheels.FL.radiusM"),
                         {"labelZh": "左前轮车轮半径", "unit": "m"})
        self.assertEqual(parameter_meta("forwardGearRatios[1]"),
                         {"labelZh": "前进挡齿比 第2挡", "unit": ""})
        self.assertEqual(parameter_meta("torqueCurve[1][0]"),
                         {"labelZh": "扭矩曲线 第2点转速", "unit": "r/min"})
        self.assertEqual(parameter_meta("torqueCurve[1][1]"),
                         {"labelZh": "扭矩曲线 第2点扭矩", "unit": "N·m"})
        self.assertEqual(parameter_meta("steeringCurve[0][1]"),
                         {"labelZh": "转向曲线 第1点转向倍率", "unit": ""})


class HashTests(unittest.TestCase):
    def test_hash_deterministic_across_order_and_int_float_spelling(self):
        reordered = {
            "useAutomaticGears": True, "massKg": 1900.0,
            "centerOfMassM": {"x": 0.1, "z": 0.17},
            "forwardGearRatios": [3.5, 2.1],
            "torqueCurve": [[0.0, 100], [5000.0, 500]],
            "wheels": [{"position": "FL", "radiusM": 0.34, "frictionMultiplier": 1.2},
                       {"position": "RR", "frictionMultiplier": 1.1, "absEnabled": True}],
        }
        self.assertEqual(expanded_params_hash(PARAMS), expanded_params_hash(reordered))
        self.assertEqual(expanded_params_hash(PARAMS),
                         expanded_dict_hash(expand_params(PARAMS)))
        self.assertEqual(len(expanded_params_hash(PARAMS)), 64)

    def test_hash_changes_with_value_position_and_bool_vs_number(self):
        base = expanded_params_hash(PARAMS)
        changed = deepcopy(PARAMS)
        changed["wheels"][0]["frictionMultiplier"] = 1.100001
        self.assertNotEqual(base, expanded_params_hash(changed))
        # Same field values but attached to different wheel positions.
        swapped = {"wheels": [{"position": "FL", "absEnabled": True, "frictionMultiplier": 1.1},
                              {"position": "RR", "frictionMultiplier": 1.2, "radiusM": 0.34}]}
        self.assertNotEqual(expanded_params_hash({"wheels": PARAMS["wheels"]}),
                            expanded_params_hash(swapped))
        self.assertNotEqual(expanded_params_hash({"useAutomaticGears": True}),
                            expanded_params_hash({"useAutomaticGears": 1}))
        self.assertEqual(expanded_params_hash({"dragCoefficient": -0.0}),
                         expanded_params_hash({"dragCoefficient": 0}))

    def test_verify_hash(self):
        digest = expanded_params_hash(PARAMS)
        self.assertTrue(verify_expanded_params_hash(deepcopy(PARAMS), digest))
        self.assertTrue(verify_expanded_params_hash(PARAMS, digest.upper()))
        tampered = deepcopy(PARAMS)
        tampered["massKg"] = 1901
        self.assertFalse(verify_expanded_params_hash(tampered, digest))
        for bad in (None, "", "zz" * 32, digest[:-1], 123):
            self.assertFalse(verify_expanded_params_hash(PARAMS, bad))
        self.assertFalse(verify_expanded_params_hash({"massKg": float("inf")}, digest))

    def test_profile_hash_uses_effective_params(self):
        # A complete torque curve supersedes maxTorqueNm in the gateway, so
        # the declared hash must not include the superseded peak value.
        with_peak = profile({**deepcopy(PARAMS), "maxTorqueNm": 600.0})
        self.assertEqual(profile_expanded_params_hash(with_peak["nativePhysics"]),
                         expanded_params_hash(PARAMS))


class ToleranceTests(unittest.TestCase):
    def test_tolerance_is_max_of_point_one_percent_and_float32_step(self):
        self.assertAlmostEqual(parameter_tolerance(1900.0), 1.9)
        self.assertAlmostEqual(parameter_tolerance(-0.28), 0.00028)
        self.assertEqual(float32_step(1.0), 2 ** -23)
        self.assertEqual(float32_step(1900.0),
                         abs(struct.unpack("<f", struct.pack("<f", 1900.0))[0]
                             - struct.unpack("<f", struct.pack(
                                 "<I", struct.unpack("<I", struct.pack("<f", 1900.0))[0] + 1))[0]))
        # At zero the float32 step keeps the tolerance non-zero.
        self.assertEqual(parameter_tolerance(0.0), 2 ** -149)
        self.assertIsNone(parameter_tolerance(True))
        with self.assertRaises(ValueError):
            parameter_tolerance(float("nan"))


class ParameterReceiptTests(unittest.TestCase):
    def setUp(self):
        self.original = {"massKg": 1847.0, "dragCoefficient": 0.28,
                         "centerOfMassM": {"x": 0.0, "y": 0.02, "z": 0.15},
                         "wheels": [{"position": "FL", "frictionMultiplier": 1.0,
                                     "absEnabled": False}]}
        self.target = {"massKg": 1900.0, "dragCoefficient": 0.3,
                       "centerOfMassM": {"x": 0.1, "z": 0.17},
                       "wheels": [{"position": "FL", "frictionMultiplier": 1.2,
                                   "absEnabled": True}]}
        self.readback = deepcopy(self.target)
        self.readback["centerOfMassM"] = {"x": 0.1, "y": 0.02, "z": 0.17}
        self.readback["massKg"] = 1900.95  # +0.05%: verdict pass, strict fail
        self.restored = deepcopy(self.original)

    def rows(self, **overrides):
        args = {"original_params": self.original, "target_params": self.target,
                "readback_params": self.readback, "restored_params": self.restored,
                "applied_names": ["massKg", "dragCoefficient", "centerOfMassM",
                                  "wheels.FL.frictionMultiplier", "wheels.FL.absEnabled"]}
        args.update(overrides)
        return {row["key"]: row for row in build_parameter_receipts(**args)}

    def test_rows_carry_original_target_readback_restored_error_tolerance_verdict(self):
        rows = self.rows()
        mass = rows["massKg"]
        self.assertEqual((mass["labelZh"], mass["unit"]), ("整车质量", "kg"))
        self.assertEqual((mass["original"], mass["target"], mass["readback"],
                          mass["restored"]), (1847.0, 1900.0, 1900.95, 1847.0))
        self.assertAlmostEqual(mass["error"], 0.95)
        self.assertAlmostEqual(mass["relativeError"], 0.0005)
        self.assertAlmostEqual(mass["tolerance"], 1.9)
        self.assertEqual((mass["verdict"], mass["verdictZh"]), ("pass", "通过"))
        # 0.1% verdict caliber does not replace the strict 1e-6 evidence check.
        self.assertFalse(mass["strictReadbackMatched"])
        self.assertTrue(mass["strictRestoredMatched"])
        self.assertTrue(mass["applied"])
        self.assertEqual(mass["restoredVerdict"], "pass")
        self.assertEqual(rows["wheels.FL.absEnabled"]["verdict"], "pass")
        self.assertIsNone(rows["wheels.FL.absEnabled"]["tolerance"])
        self.assertEqual(rows["wheels.FL.frictionMultiplier"]["labelZh"],
                         "左前轮轮胎摩擦倍率")

    def test_sparse_center_of_mass_completed_from_baseline_and_marked(self):
        rows = self.rows()
        y_axis = rows["centerOfMassM.y"]
        self.assertEqual((y_axis["original"], y_axis["target"], y_axis["readback"]),
                         (0.02, 0.02, 0.02))
        self.assertEqual(y_axis["targetSource"], "baseline-completed")
        self.assertEqual(rows["centerOfMassM.x"]["targetSource"], "profile")

    def test_fail_missing_and_unexpected_verdicts(self):
        readback = deepcopy(self.readback)
        readback["dragCoefficient"] = 0.31  # +3.3% > 0.1% tolerance
        readback["finalRatio"] = 3.9        # not in target
        del readback["massKg"]
        rows = self.rows(readback_params=readback, restored_params=None)
        self.assertEqual(rows["dragCoefficient"]["verdict"], "fail")
        self.assertEqual(rows["finalRatio"]["verdict"], "unexpected")
        self.assertIsNone(rows["finalRatio"]["target"])
        self.assertEqual(rows["massKg"]["verdict"], "missing")
        self.assertEqual(rows["massKg"]["restoredVerdict"], "missing")
        self.assertIsNone(rows["massKg"]["strictReadbackMatched"])

    def test_bool_mismatch_fails_and_applied_unknown_without_names(self):
        readback = deepcopy(self.readback)
        readback["wheels"][0]["absEnabled"] = False
        rows = self.rows(readback_params=readback, applied_names=None)
        self.assertEqual(rows["wheels.FL.absEnabled"]["verdict"], "fail")
        self.assertIsNone(rows["massKg"]["applied"])


class ReceiptEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.config = profile({"massKg": 1900.0, "centerOfMassM": {"x": 0.1, "z": 0.17},
                               "wheels": [{"position": "FL", "frictionMultiplier": 1.2}]})
        self.before = {"massKg": 1847.0, "centerOfMassM": {"x": 0.0, "y": 0.02, "z": 0.15},
                       "wheels": [{"position": "FL", "frictionMultiplier": 1.0}]}
        self.applied = {"massKg": 1900.0,
                        "centerOfMassM": {"x": 0.1, "y": 0.02, "z": 0.17},
                        "wheels": [{"position": "FL", "frictionMultiplier": 1.2}]}
        self.initialize = {"state": "applied", "beforeMassKg": 1847.0,
                           "targetMassKg": 1900.0, "readbackMassKg": 1900.0,
                           "beforeParams": deepcopy(self.before),
                           "readbackParams": deepcopy(self.applied),
                           "paramsApplied": ["massKg", "centerOfMassM",
                                             "wheels.FL.frictionMultiplier"]}
        self.stop = {"state": "restored", "beforeMassKg": 1847.0,
                     "targetMassKg": 1900.0, "readbackMassKg": 1847.0,
                     "beforeParams": deepcopy(self.before),
                     "readbackParams": deepcopy(self.before),
                     "paramsApplied": self.initialize["paramsApplied"]}

    def test_build_and_verify_evidence(self):
        evidence = build_receipt_evidence(self.config, self.initialize, self.stop)
        self.assertEqual(evidence["summary"]["verdict"], "pass")
        self.assertEqual(evidence["summary"]["parameterCount"], 5)
        self.assertEqual(evidence["targetCompletedFromBaseline"], ["centerOfMassM.y"])
        self.assertNotIn("centerOfMassM.y", evidence["declaredExpandedParams"])
        self.assertEqual(evidence["expandedParams"]["centerOfMassM.y"], 0.02)
        self.assertNotEqual(evidence["declaredExpandedParamsSha256"],
                            evidence["expandedParamsSha256"])
        self.assertTrue(evidence["restoredHashMatchesOriginal"])
        self.assertFalse(evidence["productionAccepted"])
        self.assertTrue(verify_receipt_evidence(self.config, evidence))

    def test_verify_detects_tampering(self):
        evidence = build_receipt_evidence(self.config, self.initialize, self.stop)
        for mutate in (
                lambda e: e["expandedParams"].update(massKg=1901.0),
                lambda e: e.update(declaredExpandedParamsSha256="0" * 64),
                lambda e: e["parameters"][0].update(target=1.0),
                lambda e: e["parameters"].pop(),
                lambda e: e.update(schemaVersion="other")):
            damaged = deepcopy(evidence)
            mutate(damaged)
            self.assertFalse(verify_receipt_evidence(self.config, damaged))
        other = profile({"massKg": 2000.0})
        self.assertFalse(verify_receipt_evidence(other, evidence))
        self.assertFalse(verify_receipt_evidence(self.config, None))

    def test_bound_not_applied_and_legacy_mass_only(self):
        evidence = build_receipt_evidence(self.config)
        self.assertEqual(evidence["summary"]["verdict"], "incomplete")
        self.assertIsNone(evidence["originalExpandedParamsSha256"])
        self.assertTrue(all(row["verdict"] == "missing"
                            for row in evidence["parameters"]))
        legacy_config = {"model": "tesla-model3",
                         "nativePhysics": {"schemaVersion": "aw-hil.native-mass/1",
                                           "blueprintId": "vehicle.tesla.model3",
                                           "massKg": 1900.0, "source": "fixture"}}
        legacy = build_receipt_evidence(
            legacy_config,
            {"beforeMassKg": 1847.0, "readbackMassKg": 1900.0},
            {"readbackMassKg": 1847.0})
        self.assertEqual(legacy["summary"]["verdict"], "pass")
        self.assertEqual([row["key"] for row in legacy["parameters"]], ["massKg"])
        self.assertIsNone(legacy["parameters"][0]["applied"])

    def test_failed_readback_summary(self):
        initialize = deepcopy(self.initialize)
        initialize["readbackParams"]["massKg"] = 1950.0
        evidence = build_receipt_evidence(self.config, initialize, self.stop)
        self.assertEqual(evidence["summary"]["verdict"], "fail")
        self.assertEqual(evidence["summary"]["readback"]["fail"], 1)
        self.assertTrue(math.isclose(
            next(r for r in evidence["parameters"] if r["key"] == "massKg")["error"], 50.0))


if __name__ == "__main__":
    unittest.main()
