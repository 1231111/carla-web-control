"""Environment scene-schema validation."""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_environment.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import unittest

from app.scene_models import (
    EnvironmentModel,
    default_snapshot,
    derive_time_of_day,
    derive_time_of_day_from_clock,
    validate_environment_update,
    validate_snapshot,
)


def _fields(issues):
    # validate_snapshot returns ValidationIssue models; the HTTP endpoint
    # returns plain dicts. Accept both.
    return [i.field if hasattr(i, "field") else i["field"] for i in issues]


# ---------------------------------------------------------------------------
# Pure unit tests (no server)
# ---------------------------------------------------------------------------

class TestClockDerivation(unittest.TestCase):
    def test_buckets(self):
        cases = [
            ("00:00", "night"), ("04:59", "night"), ("05:00", "dawn"),
            ("07:59", "dawn"), ("08:00", "day"), ("12:00", "day"),
            ("16:59", "day"), ("17:00", "dusk"), ("18:59", "dusk"),
            ("19:00", "night"), ("23:59", "night"),
        ]
        for clock, want in cases:
            self.assertEqual(
                derive_time_of_day_from_clock(clock), want, f"clock={clock}")

    def test_precedence(self):
        # clockTime wins over lighting; explicit timeOfDay is handled by
        # the endpoint (it never calls the helper when set).
        self.assertEqual(
            derive_time_of_day(lighting="night", clock="12:00"), "day")
        self.assertEqual(
            derive_time_of_day(lighting="dusk"), "dusk")
        self.assertIsNone(derive_time_of_day())


class TestEnvironmentModel(unittest.TestCase):
    def test_defaults(self):
        env = EnvironmentModel()
        self.assertEqual(env.snow, 0.0)
        self.assertEqual(env.roadState, "dry")
        self.assertIsNone(env.clockTime)
        self.assertIsNone(env.lighting)

    def test_valid_values(self):
        env = EnvironmentModel(
            weather="snow", roadFriction=0.3, timeOfDay="night",
            rain=0.2, fog=0.5, snow=0.8, roadState="icy",
            clockTime="22:30", lighting="night")
        self.assertEqual(env.snow, 0.8)
        self.assertEqual(env.roadState, "icy")
        self.assertEqual(env.clockTime, "22:30")

    def test_invalid_snow(self):
        with self.assertRaises(Exception) as ctx:
            EnvironmentModel(snow=1.5)
        self.assertIn("snow", str(ctx.exception))

    def test_invalid_road_state(self):
        with self.assertRaises(Exception) as ctx:
            EnvironmentModel(roadState="muddy")
        self.assertIn("roadState", str(ctx.exception))

    def test_invalid_clock_time(self):
        for bad in ("24:00", "9:30", "12:60", "noon", "12:3"):
            with self.assertRaises(Exception, msg=f"clockTime={bad}"):
                EnvironmentModel(clockTime=bad)

    def test_invalid_lighting(self):
        with self.assertRaises(Exception) as ctx:
            EnvironmentModel(lighting="neon")
        self.assertIn("lighting", str(ctx.exception))


class TestSnapshotEnvironment(unittest.TestCase):
    def test_new_fields_validate(self):
        snap = default_snapshot(
            "s1", "T", "Town03", created_at="2026-12-01T00:00:00Z")
        data = snap.model_dump()
        data["environment"]["snow"] = 1.2
        self.assertIn("environment.snow", _fields(validate_snapshot(data)))
        data["environment"]["snow"] = 0.4
        data["environment"]["roadState"] = "muddy"
        self.assertIn("environment.roadState", _fields(validate_snapshot(data)))
        data["environment"]["roadState"] = "icy"
        data["environment"]["clockTime"] = "25:00"
        self.assertIn("environment.clockTime", _fields(validate_snapshot(data)))
        data["environment"]["clockTime"] = "06:30"
        data["environment"]["lighting"] = "neon"
        self.assertIn("environment.lighting", _fields(validate_snapshot(data)))
        data["environment"]["lighting"] = "dusk"
        self.assertEqual(validate_snapshot(data), [])

    def test_pre_p10_snapshot_still_parses(self):
        # A snapshot without the P10 fields must still validate: the new
        # fields all have safe defaults (snow 0.0, roadState dry).
        snap = default_snapshot(
            "s1", "T", "Town03", created_at="2026-12-01T00:00:00Z")
        data = snap.model_dump()
        for key in ("snow", "roadState", "clockTime", "lighting"):
            data["environment"].pop(key, None)
        self.assertEqual(validate_snapshot(data), [])


# ---------------------------------------------------------------------------
# HTTP tests (real uvicorn subprocess)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    unittest.main(verbosity=2)
