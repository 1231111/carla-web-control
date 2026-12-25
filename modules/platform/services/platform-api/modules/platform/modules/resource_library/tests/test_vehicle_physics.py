"""Offline schema tests. All numbers and identifiers here are synthetic fixtures."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_vehicle_physics.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import json
import math
import unittest

from app.vehicle_physics import axle_span, check_profile_update, seal_profile, validate_profile


def fixture(*, reference=False):
    source = {"blueprintId": "vehicle.fixture.sedan"}
    if reference:
        source.update(kind="reference", documentId="试验夹具", documentSha256="a" * 64,
                      vehicleVersion="fixture-v1", loadCase="fixture-load", frontAxleLoadKg=800,
                      rearAxleLoadKg=800, tireSpec="fixture", tirePressureKPa=230, tireTemperatureC=20,
                      escEnabled=True, driveCalibrationId="test", brakeSystem="test", steeringSystem="test")
    else:
        source.update(kind="carla-native", engineVersion="1.0", worldId=str(2**63 + 1),
                      gatewayId="11111111-1111-4111-8111-111111111111", actorId=1,
                      frameStart=31, frameEnd=32, observedAt="2026-01-01T00:00:00Z")
    wheels = []
    for i, pos in enumerate(("FL", "FR", "RL", "RR")):
        wheel = dict(position=pos, radiusM=.3, widthM=.2, frictionMultiplier=None if reference else 2,
                     maxBrakeTorqueNm=1200, maxHandbrakeTorqueNm=1500, maxSteerAngleDeg=30 if i < 2 else 0,
                     steeringEnabled=i < 2, brakeEnabled=True, handbrakeEnabled=i >= 2,
                     absEnabled=False, tractionControlEnabled=False)
        if not reference:
            wheel.update(wheelIndex=i, centerWorldM=dict(x=2.8 if i < 2 else 0, y=.8 if i % 2 else -.8, z=.3))
        wheels.append(wheel)
    return dict(schemaVersion="aw-hil.vehicle-physics/1", source=source, wheels=wheels,
                massKg=1600, wheelbaseM=2.8,
                centerOfMassSettingM=None if reference else dict(x=0, y=-0.0, z=.2),
                centerOfMassM=dict(x=1.4, y=0, z=.5) if reference else None)


class VehiclePhysicsTests(unittest.TestCase):
    def test_digest_survives_web_integer_signed_zero_and_key_reordering(self):
        profile = seal_profile(fixture())
        web = json.loads(json.dumps(profile, sort_keys=True))
        web["massKg"] = 1600
        web["centerOfMassSettingM"]["y"] = 0
        self.assertEqual(validate_profile(dict(model="carla-vehicle", physicsProfile=web)), profile)
        self.assertEqual(profile["source"]["worldId"], "9223372036854775809")
        self.assertNotEqual(seal_profile(fixture(reference=True))["sha256"], profile["sha256"])

    def test_digest_covers_source_wheels_and_parameters(self):
        for key in ("frameEnd", "maxBrakeTorqueNm", "massKg"):
            profile = seal_profile(fixture())
            container = next(d for d in (profile, profile["source"], profile["wheels"][0]) if key in d)
            container[key] += 1
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "sha256"):
                validate_profile(dict(model="carla-vehicle", physicsProfile=profile))

    def test_editor_dynamics_model_and_unsealed_profile_are_rejected(self):
        profile = seal_profile(fixture())
        for config in (dict(model="carla-vehicle", dynamics={}, physicsProfile=profile),
                       dict(model="tesla-model3", physicsProfile=profile),
                       dict(model="carla-vehicle", physicsProfile=fixture())):
            with self.assertRaises(ValueError):
                validate_profile(config)

    def test_numbers_must_be_finite_strict_and_in_si_ranges(self):
        for key, values in (("massKg", [False, "1600", 0, -1, 10**400, math.nan, math.inf, -math.inf]),
                            ("wheelbaseM", [280, 2.7]), ("radiusM", [0, 30]), ("widthM", [-.2, 20]),
                            ("frictionMultiplier", [None, -1]), ("maxBrakeTorqueNm", [-1]),
                            ("maxSteerAngleDeg", [91]), ("absEnabled", [0, "false"])):
            for value in values:
                raw = fixture()
                (raw if key in raw else raw["wheels"][0])[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    seal_profile(raw)

    def test_native_identity_and_source_fields_are_mandatory(self):
        for key, value in (("gatewayId", "invalid"), ("worldId", 1), ("worldId", str(2**64)),
                           ("actorId", True), ("engineVersion", "0.9.16"), ("frameEnd", 30),
                           ("frameEnd", 2**53), ("observedAt", "2026-01-01T00:00:00"),
                           ("blueprintId", "walker.test.fixture"), ("documentSha256", "0" * 64)):
            raw = fixture()
            raw["source"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                seal_profile(raw)
        for item in ("centerOfMassSettingM", "centerOfMassM", "observedAt", "wheelIndex",
                     "centerWorldM", "absEnabled", "handbrakeEnabled"):
            raw = fixture()
            del next(d for d in (raw, raw["source"], raw["wheels"][0]) if item in d)[item]
            with self.subTest(missing=item), self.assertRaises(ValueError):
                seal_profile(raw)

    def test_axle_span_uses_three_dimensions_and_rejects_bad_geometry(self):
        self.assertAlmostEqual(axle_span([(0, 0, 1), (1, 0, 1), (0, 3, 0), (1, 3, 0)]), math.sqrt(10))
        for centers in ([(0, 0, 0)] * 4,
                        [(3.6, 0, 0), (2, 0, 0), (.8, 0, 0), (-.8, 0, 0)],
                        [(3, .3, 0), (3, -.3, 0), (0, -.3, 0), (0, .3, 0)]):
            with self.subTest(centers=centers), self.assertRaises(ValueError):
                axle_span(centers)

    def test_distinct_ordered_wheels_and_enabled_controls(self):
        for key, value in (("position", "FL"), ("wheelIndex", 0), ("steeringEnabled", False),
                           ("brakeEnabled", False), ("maxBrakeTorqueNm", 0), ("maxSteerAngleDeg", 0)):
            raw = fixture()
            for wheel in raw["wheels"]:
                wheel[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                seal_profile(raw)

    def test_reference_provenance_and_physical_fields(self):
        reference = seal_profile(fixture(reference=True))
        self.assertEqual(validate_profile(dict(model="carla-vehicle", physicsProfile=reference)), reference)
        for key, value in (("documentId", "  "), ("documentSha256", "z" * 64), ("frontAxleLoadKg", 600),
                           ("centerOfMassM", dict(x=3, y=0, z=.5)), ("centerOfMassM", None),
                           ("tirePressureKPa", 0), ("tireTemperatureC", -274), ("frictionMultiplier", 1),
                           ("wheelIndex", 0), ("centerOfMassSettingM", dict(x=0, y=0, z=.2))):
            raw = fixture(reference=True)
            container = next((d for d in (raw, raw["source"]) if key in d), raw["wheels"][0])
            container[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                seal_profile(raw)
        native = fixture()
        native["centerOfMassM"] = reference["centerOfMassM"]
        with self.assertRaises(ValueError):
            seal_profile(native)

    def test_update_requires_exact_version_and_stable_source(self):
        legacy = dict(model="carla-vehicle")
        current = dict(legacy, physicsProfile=seal_profile(fixture()))
        next_raw = fixture()
        next_raw["source"]["frameEnd"] += 1
        updated = dict(legacy, physicsProfile=seal_profile(next_raw))
        check_profile_update(legacy, legacy, 1, None)
        check_profile_update(legacy, current, 1, 1)
        check_profile_update(current, updated, 1, 1)
        for expected in (None, True, "1", 1.0, 2):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                check_profile_update(current, updated, 1, expected)
        next_raw["source"]["blueprintId"] = "vehicle.fixture.suv"
        for proposed in (legacy, dict(legacy, physicsProfile=seal_profile(next_raw)),
                         dict(legacy, physicsProfile=seal_profile(fixture(reference=True)))):
            with self.assertRaises(ValueError):
                check_profile_update(current, proposed, 1, 1)
