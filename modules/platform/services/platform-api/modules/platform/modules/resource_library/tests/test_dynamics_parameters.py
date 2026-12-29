"""Pure sparse-parameter contracts; no composition root or business data."""
from copy import deepcopy
import unittest

from modules.platform.modules.resource_library.contracts.dynamics_contract import (
    capability_matrix, expand_params, parameter_meta, validate_profile)


PARAMS = {
    "idleRpm": 700., "engineBrakeEffect": .75, "revDownRate": 700.,
    "differentialType": 1, "frontRearSplit": .6, "changeUpRpm": 5000.,
    "changeDownRpm": 1500., "transmissionEfficiency": .92,
    "chassisWidthM": 1.9, "chassisHeightM": 1.45, "downforceCoefficient": .4,
    "dragAreaM2": 2.6, "inertiaTensorScale": {"x": 1.1, "y": 1.2, "z": .9},
    "sleepThresholdMps": .15, "sleepSlopeLimit": .8,
}


def profile(params, target="1.0"):
    return {"model": "tesla-model3", "nativePhysics": {
        "schemaVersion": "aw-hil.native-dynamics/2", "blueprintId": "vehicle.tesla.model3",
        "source": "isolated API contract fixture", "targetCarlaVersion": target,
        "params": params}}


class AdditionalDynamicsContractsTests(unittest.TestCase):
    def test_new_parameters_are_optional_and_have_explicit_version_support(self):
        validate_profile(profile(deepcopy(PARAMS)))
        validate_profile(profile({"massKg": 1500.}))
        values = {row["key"]: row for row in capability_matrix()["parameters"]}
        for key in PARAMS:
            self.assertEqual(values[key]["versions"]["1.0"]["status"], "supported")
            self.assertEqual(values[key]["versions"]["0.9.16"]["status"], "needs-verification")
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_profile(profile({key: PARAMS[key]}, "0.9.16"))

    def test_extended_parameter_contract_rejects_invalid_and_incoherent_values(self):
        for params in ({"differentialType": True}, {"differentialType": 1.0},
                       {"differentialType": 4}, {"frontRearSplit": 1.01},
                       {"inertiaTensorScale": {"x": 1, "y": 1}},
                       {"inertiaTensorScale": {"x": 1, "y": 1, "z": 0}},
                       {"chassisWidthM": 0}, {"sleepThresholdMps": -1},
                       {"sleepSlopeLimit": 1.01}, {"idleRpm": 6000, "maxRpm": 5000},
                       {"changeDownRpm": 5000, "changeUpRpm": 1000}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_profile(profile(params))

    def test_report_expansion_retains_enum_and_vector_units(self):
        expanded = expand_params(PARAMS)
        self.assertIs(type(expanded["differentialType"]), int)
        self.assertEqual(expanded["inertiaTensorScale.y"], 1.2)
        self.assertEqual(parameter_meta("inertiaTensorScale.y")["unit"], "")
        self.assertIn("Y", parameter_meta("inertiaTensorScale.y")["labelZh"])
        self.assertEqual(parameter_meta("chassisWidthM")["unit"], "m")
        self.assertEqual(parameter_meta("sleepThresholdMps")["unit"], "m/s")


if __name__ == "__main__":
    unittest.main()
