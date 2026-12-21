import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from application.runtime.sensor_overrides import (  # noqa: E402
    overrides_hash, validate_overrides, verify_readback)


class SensorOverridesTest(unittest.TestCase):
    def test_validate_canonical_and_rejects(self):
        rows = validate_overrides([{"kind": "lidar", "frequencyHz": 20, "rangeM": 60}])
        self.assertEqual(rows, [{"kind": "lidar", "frequencyHz": 20.0, "rangeM": 60.0}])
        self.assertEqual(len(overrides_hash(rows)), 64)
        for bad in ([], [{"kind": "gnss", "fovDeg": 90}], [{"kind": "camera", "frequencyHz": 0}],
                    [{"kind": "camera"}, {"kind": "camera", "fovDeg": 60}],
                    [{"kind": "camera", "fovDeg": 60}, {"kind": "camera", "fovDeg": 70}]):
            with self.assertRaises(ValueError):
                validate_overrides(bad)

    def test_readback_pass_and_mismatch(self):
        sensors = {
            "camera": SimpleNamespace(id=11, attributes={"fov": "70.0", "sensor_tick": "0.05"}),
            "lidar": SimpleNamespace(id=12, attributes={
                "rotation_frequency": "20.0", "range": "60.0", "noise_stddev": "0.1"}),
        }
        receipt = verify_readback(sensors, [
            {"kind": "camera", "frequencyHz": 20, "fovDeg": 70, "rangeM": 50},
            {"kind": "lidar", "frequencyHz": 20, "rangeM": 60, "noiseSigma": 0.1}])
        self.assertTrue(receipt["applied"])
        self.assertEqual(receipt["sensors"][0]["notApplied"], ["rangeM"])
        with self.assertRaises(ValueError):
            verify_readback(sensors, [{"kind": "camera", "fovDeg": 90}])
        with self.assertRaises(ValueError):
            verify_readback({}, [{"kind": "radar", "rangeM": 80}])


if __name__ == "__main__":
    unittest.main()
