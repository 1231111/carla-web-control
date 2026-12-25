"""Generic scene sensor calibration schema validation."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_sensors_p11.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import unittest

from app.scene_models import SensorEntity, default_snapshot, validate_snapshot


def _fields(issues):
    return [issue.field for issue in issues]


class TestCalibrationValidation(unittest.TestCase):
    def test_default_snapshot_valid(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        self.assertEqual(validate_snapshot(snap.model_dump()), [])

    def test_valid_calibration(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].calibration = {
            "focalLengthPx": 1200.0, "principalPointX": 960.0,
            "principalPointY": 540.0, "timeOffsetMs": 5.0,
        }
        snap.sensors[1].calibration = {"channels": 64, "timeOffsetMs": -2.0}
        self.assertEqual(validate_snapshot(snap.model_dump()), [])

    def test_unknown_calibration_key_rejected(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].calibration = {"foo": 1.0}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[0].calibration.foo", fields)

    def test_out_of_range_calibration_rejected(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].calibration = {"focalLengthPx": 50.0}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[0].calibration.focalLengthPx", fields)
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[1].calibration = {"channels": 200}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[1].calibration.channels", fields)
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[2].calibration = {"timeOffsetMs": 2000.0}
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[2].calibration.timeOffsetMs", fields)

    def test_gnss_fov_must_be_null(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[3].fovDeg = 90.0  # gnss
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[3].fovDeg", fields)

    def test_scene_mount_valid_unknown_mount_rejected(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors[0].mountEntityId = "scene"
        self.assertEqual(validate_snapshot(snap.model_dump()), [])
        snap.sensors[0].mountEntityId = "no-such-entity"
        fields = _fields(validate_snapshot(snap.model_dump()))
        self.assertIn("sensors[0].mountEntityId", fields)

    def test_added_imu_ultrasonic_sensors(self):
        snap = default_snapshot("scene-1", "s1", "Town03",
                                created_at="2026-12-01T00:00:00Z")
        snap.sensors.append(SensorEntity(
            id="sensor-imu-ego", type="imu", mountEntityId="ego",
            position={"x": 0.0, "y": 0.0, "z": 1.0},
            frequencyHz=100.0, fovDeg=None, rangeM=None, noiseSigma=0.05,
            calibration={"timeOffsetMs": 0.0}))
        snap.sensors.append(SensorEntity(
            id="sensor-ultra-ego", type="ultrasonic", mountEntityId="ego",
            position={"x": 2.3, "y": 0.0, "z": 0.5},
            frequencyHz=10.0, fovDeg=60.0, rangeM=5.0, noiseSigma=0.02,
            calibration={}))
        self.assertEqual(validate_snapshot(snap.model_dump()), [])
