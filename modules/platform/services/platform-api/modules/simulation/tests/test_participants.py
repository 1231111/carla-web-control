"""Traffic participant schema and scenario HTTP validation."""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_participants.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from app.scene_models import MAX_PARTICIPANTS_PER_RUN, validate_participant_configs


TEST_PORT = 8125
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


def ped(pid="ped-1", **kw):
    """One pedestrian crossing the road, trigger 'none' by default."""
    cfg = {
        "id": pid, "kind": "pedestrian", "model": "adult",
        "pose": {"x": 12.0, "y": 3.5, "yaw": 180.0},
        "speedMps": 1.2, "behavior": "crossing",
        "trajectory": [{"x": 12.0, "y": 3.5}, {"x": -12.0, "y": 3.5}],
        "trigger": {"type": "none"},
    }
    cfg.update(kw)
    return cfg


def bike(pid="bike-1", **kw):
    cfg = {
        "id": pid, "kind": "cyclist", "model": "standard",
        "pose": {"x": 20.0, "y": -3.5, "yaw": 180.0},
        "speedMps": 3.0, "behavior": "cruise",
        "trajectory": [{"x": 20.0, "y": -3.5}, {"x": -20.0, "y": -3.5}],
        "trigger": {"type": "none"},
    }
    cfg.update(kw)
    return cfg


class TestParticipantValidation(unittest.TestCase):
    def test_valid_config_passes(self):
        self.assertEqual(validate_participant_configs([ped(), bike()]), [])

    def test_generic_participant_schema_supports_vehicle_kind(self):
        issues = validate_participant_configs([ped(kind="vehicle")])
        self.assertEqual(issues, [])

    def test_pedestrian_speed_over_limit(self):
        issues = validate_participant_configs([ped(speedMps=5.0)])
        self.assertTrue(any(i.field == "participants[0].speedMps"
                            for i in issues))

    def test_cyclist_speed_over_limit(self):
        issues = validate_participant_configs([bike(speedMps=15.0)])
        self.assertTrue(any(i.field == "participants[0].speedMps"
                            for i in issues))

    def test_bad_trigger_type(self):
        issues = validate_participant_configs(
            [ped(trigger={"type": "voice"})])
        self.assertTrue(any(i.field == "participants[0].trigger.type"
                            for i in issues))

    def test_time_trigger_negative(self):
        issues = validate_participant_configs(
            [ped(trigger={"type": "time", "atSeconds": -1})])
        self.assertTrue(any(i.field == "participants[0].trigger.atSeconds"
                            for i in issues))

    def test_distance_trigger_zero(self):
        issues = validate_participant_configs(
            [ped(trigger={"type": "distance", "withinM": 0})])
        self.assertTrue(any(i.field == "participants[0].trigger.withinM"
                            for i in issues))

    def test_waypoint_out_of_bounds(self):
        issues = validate_participant_configs(
            [ped(trajectory=[{"x": 150.0, "y": 3.5}])])
        self.assertTrue(any("trajectory[0]" in i.field for i in issues))

    def test_max_participants_constant(self):
        self.assertEqual(MAX_PARTICIPANTS_PER_RUN, 32)


class TestParticipantHttp(unittest.TestCase):
    proc = None

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ)
        # P12: keep the test server's scenario files out of the repo
        # data dir (each file gets its own temp dir).
        env["AW_HIL_SCENARIO_DIR"] = tempfile.mkdtemp(prefix="awhil-test-")
        env["AW_HIL_ALGORITHM_CENTER_DIR"] = str(_ModulePath(env["AW_HIL_SCENARIO_DIR"]) / "algorithm-center")
        env["PYTHONPATH"] = os.path.dirname(os.path.abspath(_LEGACY_FILE))
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(_LEGACY_FILE)),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                status, _ = http("GET", "/health")
                if status == 200:
                    break
            except Exception:
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError("test server did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.proc:
            cls.proc.terminate()
            cls.proc.wait(timeout=10)

    def test_scenario_validation_rejects_bad_participant(self):
        # P05 POST /scenarios with a bad participant -> 400, field-level.
        status, body = http("POST", "/api/v1/scenarios", {
            "name": "p09-bad", "category": "test", "engine": "CARLA",
            "map": {"mapId": "Town03"},
            "snapshot": {
                "sceneId": "p09-bad", "map": {"mapId": "Town03"},
                "egoVehicle": {
                    "id": "ego", "kind": "vehicle", "model": "ferrari-488",
                    "pose": {"x": 0, "y": 0, "yaw": 0}, "speedMps": 0,
                    "behavior": "cruise"},
                "traffic": [ped(speedMps=5.0)],
                "metadata": {"name": "p09-bad"},
            }})
        self.assertEqual(status, 400, body)
        msg = json.dumps(body)
        self.assertIn("traffic[0].speedMps", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
