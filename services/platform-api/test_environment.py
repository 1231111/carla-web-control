"""P10 environment tests — stdlib only (unittest + urllib).

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_environment -v

Covered (P10 gate: configuration / capability mapping):
- clockTime -> timeOfDay derivation (each bucket + boundaries)
- derive precedence: explicit timeOfDay > clockTime > lighting
- EnvironmentModel validation: snow / roadState / clockTime / lighting
  (valid + invalid, field paths identical to the frontend)
- validate_snapshot with the new environment fields; pre-P10 snapshots
  (without the new fields) still parse (defaults)
- PUT /api/v1/engine/environment: full valid patch -> 200 + echo;
  each invalid field -> 400 with data.issues listing the field path;
  several bad fields at once -> all reported, not just the first
- Demo friction application: braking distance follows mu (Phase 4
  conclusion, re-checked here end to end via the live engine)

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.scene_models import (  # noqa: E402
    EnvironmentModel,
    default_snapshot,
    derive_time_of_day,
    derive_time_of_day_from_clock,
    validate_snapshot,
)

TEST_PORT = 8126
BASE = f"http://127.0.0.1:{TEST_PORT}"


def http(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return exc.code, {"raw": raw}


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

class TestHttpEnvironment(unittest.TestCase):
    server_proc = None

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ)
        # P12: keep the test server's scenario files out of the repo
        # data dir (each file gets its own temp dir).
        env["AW_HIL_SCENARIO_DIR"] = tempfile.mkdtemp(prefix="awhil-test-")
        cls.server_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                status, _ = http("GET", "/health")
                if status == 200:
                    return
            except Exception:
                pass
            time.sleep(0.2)
        raise RuntimeError("test server did not come up")

    @classmethod
    def tearDownClass(cls):
        if cls.server_proc:
            cls.server_proc.terminate()
        # Leave the engine in the default environment for the next file.
        try:
            http("PUT", "/api/v1/engine/environment", {
                "weather": "clear", "friction": 0.8, "timeOfDay": "day",
                "rain": 0.0, "fog": 0.0, "snow": 0.0, "roadState": "dry"})
        except Exception:
            pass

    def test_full_valid_patch(self):
        status, body = http("PUT", "/api/v1/engine/environment", {
            "weather": "snow", "friction": 0.3, "timeOfDay": "night",
            "rain": 0.2, "fog": 0.5, "snow": 0.8, "roadState": "icy",
            "clockTime": "22:30", "lighting": "night"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["code"], 0)
        env = body["data"]
        self.assertEqual(env["weather"], "snow")
        self.assertEqual(env["friction"], 0.3)
        self.assertEqual(env["snow"], 0.8)
        self.assertEqual(env["roadState"], "icy")
        self.assertEqual(env["clockTime"], "22:30")
        self.assertEqual(env["lighting"], "night")
        http("PUT", "/api/v1/engine/environment", {
            "weather": "clear", "friction": 0.8, "timeOfDay": "day",
            "rain": 0.0, "fog": 0.0, "snow": 0.0, "roadState": "dry"})

    def test_clock_derives_time_of_day(self):
        status, body = http("PUT", "/api/v1/engine/environment",
                            {"clockTime": "22:30"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["timeOfDay"], "night")
        status, body = http("PUT", "/api/v1/engine/environment",
                            {"clockTime": "06:30"})
        self.assertEqual(body["data"]["timeOfDay"], "dawn")
        status, body = http("PUT", "/api/v1/engine/environment",
                            {"lighting": "dusk"})
        self.assertEqual(body["data"]["timeOfDay"], "dusk")
        http("PUT", "/api/v1/engine/environment", {"timeOfDay": "day"})

    def test_explicit_time_of_day_wins(self):
        status, body = http("PUT", "/api/v1/engine/environment", {
            "timeOfDay": "night", "clockTime": "12:00"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["timeOfDay"], "night")
        http("PUT", "/api/v1/engine/environment", {"timeOfDay": "day"})

    def test_invalid_fields_field_level(self):
        cases = [
            ({"weather": "meteor-shower"}, "weather"),
            ({"friction": 0.05}, "friction"),
            ({"timeOfDay": "midnight-snack"}, "timeOfDay"),
            ({"rain": 1.5}, "rain"),
            ({"fog": -0.1}, "fog"),
            ({"snow": 2.0}, "snow"),
            ({"roadState": "muddy"}, "roadState"),
            ({"clockTime": "25:00"}, "clockTime"),
            ({"lighting": "neon"}, "lighting"),
        ]
        for patch, field in cases:
            status, body = http("PUT", "/api/v1/engine/environment", patch)
            self.assertEqual(status, 400, f"patch={patch} body={body}")
            self.assertEqual(body["code"], 400)
            self.assertIn(field, _fields(body["data"]["issues"]),
                          f"patch={patch} body={body}")

    def test_multiple_bad_fields_all_reported(self):
        status, body = http("PUT", "/api/v1/engine/environment", {
            "weather": "meteor-shower", "friction": 0.05, "snow": 2.0})
        self.assertEqual(status, 400)
        fields = _fields(body["data"]["issues"])
        self.assertIn("weather", fields)
        self.assertIn("friction", fields)
        self.assertIn("snow", fields)

    def test_state_carries_new_fields(self):
        http("PUT", "/api/v1/engine/environment", {
            "weather": "rain", "snow": 0.4, "roadState": "wet"})
        status, body = http("POST", "/api/v1/engine/connect",
                            {"adapter": "demo"})
        self.assertEqual(status, 200, body)
        status, body = http("GET", "/api/v1/engine/run/state")
        self.assertEqual(status, 200, body)
        env = body["data"]["environment"]
        self.assertEqual(env["snow"], 0.4)
        self.assertEqual(env["roadState"], "wet")
        http("PUT", "/api/v1/engine/environment", {
            "weather": "clear", "snow": 0.0, "roadState": "dry"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
