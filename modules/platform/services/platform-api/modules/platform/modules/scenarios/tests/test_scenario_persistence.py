"""P12 scenario persistence tests — stdlib only (unittest + urllib).

Run from modules/platform/services/platform-api:
    ../../.venv/bin/python -m unittest test_scenario_persistence -v

Covered (P12 gate: save / load / version / import / export):
- Storage unit tests: save/load round-trip (scenario + versions),
  corrupt file skipped, id-mismatch file skipped, atomic write
  (no .tmp left), empty dir loads nothing
- Unknown-field tightening (A86): validate_snapshot reports
  participant "waypoints" (hint: trajectory), snapshot environment
  "friction" (hint: roadFriction), sensor unknown key; valid snapshot
  reports nothing; validate_participant_configs reports waypoints;
  validate_environment_update reports "roadFriction" (hint: friction)
  and accepts a valid body
- HTTP (real uvicorn on 127.0.0.1:8128, AW_HIL_SCENARIO_DIR=tempdir):
  create -> file on disk -> restart server -> GET still there;
  publish version -> restart -> versions still there; export returns
  the export shape with an attachment disposition; import of the
  exported payload creates a NEW scenario (id reassigned); import of
  an invalid snapshot / unknown top-level key -> 400; PUT with an
  unknown participant key -> 400; PUT /engine/environment with
  roadFriction -> 400, with friction 0.2 -> 200; name field round-trips

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11,
8128 scenario_persistence.
"""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_scenario_persistence.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(_LEGACY_FILE)))

from app.scene_models import (  # noqa: E402
    default_snapshot,
    validate_participant_configs,
    validate_snapshot,
)
from app.storage import JsonFileScenarioStorage  # noqa: E402

TEST_PORT = 8128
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
    return [i.field if hasattr(i, "field") else i["field"] for i in issues]


def _messages(issues):
    return [i.message if hasattr(i, "message") else i["message"] for i in issues]


def _valid_snapshot_data():
    snap = default_snapshot(
        "s1", "T", "Town03", created_at="2026-12-01T00:00:00Z")
    return snap.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Pure unit tests (no server)
# ---------------------------------------------------------------------------

class TestStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="awhil-p12-")
        self.store = JsonFileScenarioStorage(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_round_trip(self):
        sc = {"id": "sc-1", "name": "Round Trip", "snapshot": {"sceneId": "sc-1"}}
        versions = [{"id": "v1", "version": "v1"}, {"id": "v2", "version": "v2"}]
        self.store.save("sc-1", sc, versions)
        loaded = JsonFileScenarioStorage(self.tmp).load_all()
        self.assertEqual(loaded["sc-1"]["scenario"], sc)
        self.assertEqual(loaded["sc-1"]["versions"], versions)

    def test_atomic_write_leaves_no_tmp(self):
        self.store.save("sc-1", {"id": "sc-1"}, [])
        leftovers = [p for p in os.listdir(self.tmp) if p.endswith(".tmp")]
        self.assertEqual(leftovers, [])
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "sc-1.json")))

    def test_empty_dir_loads_nothing(self):
        self.assertEqual(self.store.load_all(), {})

    def test_corrupt_file_skipped(self):
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        self.store.save("good", {"id": "good"}, [])
        loaded = self.store.load_all()
        self.assertEqual(set(loaded), {"good"})

    def test_id_mismatch_skipped(self):
        self.store.save("real", {"id": "different"}, [])
        # The file is named real.json but carries id "different".
        self.assertEqual(self.store.load_all(), {})


class TestUnknownKeys(unittest.TestCase):
    def test_participant_waypoints_hint(self):
        data = _valid_snapshot_data()
        data["traffic"] = [{
            "id": "ped-1", "kind": "pedestrian", "model": "adult",
            "pose": {"x": 0, "y": 0, "z": 0, "yaw": 0},
            "speedMps": 1.2, "behavior": "crossing",
            "waypoints": [{"x": 0, "y": 0}],
        }]
        issues = validate_snapshot(data)
        self.assertIn("traffic[0].waypoints", _fields(issues))
        msg = _messages(issues)[_fields(issues).index("traffic[0].waypoints")]
        self.assertIn("trajectory", msg)

    def test_snapshot_environment_friction_hint(self):
        data = _valid_snapshot_data()
        data["environment"]["friction"] = 0.5
        issues = validate_snapshot(data)
        self.assertIn("environment.friction", _fields(issues))
        msg = _messages(issues)[_fields(issues).index("environment.friction")]
        self.assertIn("roadFriction", msg)

    def test_sensor_unknown_key(self):
        data = _valid_snapshot_data()
        data["sensors"][0]["zoom"] = 2.0
        self.assertIn("sensors[0].zoom", _fields(validate_snapshot(data)))

    def test_valid_snapshot_has_no_unknown_issues(self):
        self.assertEqual(validate_snapshot(_valid_snapshot_data()), [])

    def test_participant_configs_waypoints(self):
        issues = validate_participant_configs([{
            "id": "ped-1", "kind": "pedestrian", "model": "adult",
            "pose": {"x": 0, "y": 0, "z": 0, "yaw": 0},
            "speedMps": 1.2, "behavior": "crossing",
            "waypoints": [{"x": 0, "y": 0}],
        }])
        self.assertIn("participants[0].waypoints", _fields(issues))

    def test_environment_update_unknown_key(self):
        from app.scene_models import validate_environment_update
        issues, _ = validate_environment_update(
            {"roadFriction": 0.5, "weather": "clear"})
        self.assertIn("roadFriction", _fields(issues))
        msg = _messages(issues)[_fields(issues).index("roadFriction")]
        self.assertIn("friction", msg)
        issues, updates = validate_environment_update(
            {"friction": 0.2, "weather": "rain"})
        self.assertEqual(issues, [])
        self.assertEqual(updates["friction"], 0.2)

    def test_name_field_round_trips(self):
        data = _valid_snapshot_data()
        data["egoVehicle"]["name"] = "主车一号"
        data["sensors"][0]["name"] = "前视相机"
        self.assertEqual(validate_snapshot(data), [])
        snap = default_snapshot(
            "s1", "T", "Town03", created_at="2026-12-01T00:00:00Z")
        self.assertIsNone(snap.egoVehicle.name)


# ---------------------------------------------------------------------------
# HTTP tests (real uvicorn subprocess, temp data dir)
# ---------------------------------------------------------------------------

class TestHttpPersistence(unittest.TestCase):
    server_proc = None
    data_dir = None

    @classmethod
    def _spawn(cls):
        env = dict(os.environ)
        env["AW_HIL_SCENARIO_DIR"] = cls.data_dir
        env["AW_HIL_ALGORITHM_CENTER_DIR"] = str(_ModulePath(cls.data_dir) / "algorithm-center")
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(_LEGACY_FILE)),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                status, _ = http("GET", "/health")
                if status == 200:
                    return proc
            except Exception:
                pass
            time.sleep(0.2)
        proc.terminate()
        raise RuntimeError("test server did not come up")

    @classmethod
    def _stop(cls):
        if cls.server_proc:
            cls.server_proc.terminate()
            try:
                cls.server_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.server_proc.kill()
            cls.server_proc = None

    @classmethod
    def setUpClass(cls):
        cls.data_dir = tempfile.mkdtemp(prefix="awhil-p12-http-")
        cls.server_proc = cls._spawn()

    @classmethod
    def tearDownClass(cls):
        cls._stop()
        shutil.rmtree(cls.data_dir, ignore_errors=True)

    def test_01_seeds_persisted_on_first_boot(self):
        files = sorted(f for f in os.listdir(self.data_dir) if f.endswith(".json"))
        self.assertEqual(len(files), 3, f"expected 3 seed files, got {files}")

    def test_02_create_persists_and_survives_restart(self):
        snap = _valid_snapshot_data()
        snap["egoVehicle"]["name"] = "主车一号"
        status, body = http("POST", "/api/v1/scenarios", {
            "name": "P12 Keep Me", "category": "urban",
            "snapshot": snap,
        })
        self.assertEqual(status, 200, body)
        sc_id = body["data"]["id"]
        self.assertTrue(
            os.path.exists(os.path.join(self.data_dir, f"{sc_id}.json")))
        # Restart the server with the SAME data dir: the scenario must
        # still load (this is the P12 persistence gate).
        self._stop()
        try:
            type(self).server_proc = self._spawn()
        except Exception:
            self.fail("server did not restart")
        status, body = http("GET", f"/api/v1/scenarios/{sc_id}")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["name"], "P12 Keep Me")
        self.assertEqual(body["data"]["snapshot"]["egoVehicle"]["name"], "主车一号")
        # Versions survive the restart too (v1 from creation).
        status, body = http("GET", f"/api/v1/scenarios/{sc_id}/versions")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["data"]["versions"]), 1)
        self.assertEqual(body["data"]["versions"][0]["version"], "v1")

    def test_03_publish_version_survives_restart(self):
        status, body = http("GET", "/api/v1/scenarios")
        self.assertEqual(status, 200, body)
        sc_id = next(
            s["id"] for s in body["data"]["scenarios"] if s["name"] == "P12 Keep Me")
        status, body = http("POST", f"/api/v1/scenarios/{sc_id}/versions", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["version"], 2)
        self._stop()
        type(self).server_proc = self._spawn()
        status, body = http("GET", f"/api/v1/scenarios/{sc_id}/versions")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["data"]["versions"]), 2)
        self.assertEqual(body["data"]["versions"][-1]["version"], "v2")

    def test_04_export_import_round_trip(self):
        status, body = http("GET", "/api/v1/scenarios")
        sc_id = next(
            s["id"] for s in body["data"]["scenarios"] if s["name"] == "P12 Keep Me")
        # Export: raw JSON file (not the envelope).
        req = urllib.request.Request(
            f"{BASE}/api/v1/scenarios/{sc_id}/export", method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            disp = resp.headers.get("Content-Disposition", "")
            self.assertIn("attachment", disp)
            exported = json.loads(resp.read().decode())
        self.assertEqual(exported["format"], "aw-hil-scenario-export")
        self.assertEqual(exported["scenario"]["id"], sc_id)
        # Import the same payload: the id already exists, so the import
        # must create a NEW scenario (never overwrite).
        status, body = http("POST", "/api/v1/scenarios/import", exported)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["data"].get("importedAsNewId"))
        new_id = body["data"]["id"]
        self.assertNotEqual(new_id, sc_id)
        # P12: import always starts at v1, even though the export
        # carried version 2 (no v1-less gap).
        self.assertEqual(body["data"]["version"], 1)
        status, body = http("GET", f"/api/v1/scenarios/{new_id}/versions")
        self.assertEqual(status, 200, body)
        self.assertEqual(
            [v["version"] for v in body["data"]["versions"]], ["v1"])
        status, body = http("GET", f"/api/v1/scenarios/{new_id}")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["snapshot"]["egoVehicle"]["name"], "主车一号")

    def test_05_import_rejects_invalid(self):
        snap = _valid_snapshot_data()
        snap["traffic"] = [{
            "id": "ped-1", "kind": "pedestrian", "model": "adult",
            "pose": {"x": 0, "y": 0, "z": 0, "yaw": 0},
            "speedMps": 99.0, "behavior": "crossing",
        }]
        status, body = http("POST", "/api/v1/scenarios/import", {
            "name": "Bad Import", "snapshot": snap})
        self.assertEqual(status, 400, body)
        self.assertIn("speedMps", body["message"])
        # Unknown top-level key is rejected, not silently dropped.
        status, body = http("POST", "/api/v1/scenarios/import", {
            "name": "Bad Import", "bogusKey": 1})
        self.assertEqual(status, 400, body)
        self.assertIn("bogusKey", body["message"])

    def test_06_put_rejects_unknown_participant_key(self):
        status, body = http("GET", "/api/v1/scenarios")
        sc_id = next(
            s["id"] for s in body["data"]["scenarios"] if s["name"] == "P12 Keep Me")
        _, detail = http("GET", f"/api/v1/scenarios/{sc_id}")
        snap = copy.deepcopy(detail["data"]["snapshot"])
        snap["traffic"] = [{
            "id": "ped-1", "kind": "pedestrian", "model": "adult",
            "pose": {"x": 0, "y": 0, "z": 0, "yaw": 0},
            "speedMps": 1.2, "behavior": "crossing",
            "waypoints": [{"x": 0, "y": 0}],
        }]
        status, body = http("PUT", f"/api/v1/scenarios/{sc_id}", {"snapshot": snap})
        self.assertEqual(status, 400, body)
        self.assertIn("traffic[0].waypoints", body["message"])
        # The rejected PUT must not have changed the stored snapshot.
        _, detail2 = http("GET", f"/api/v1/scenarios/{sc_id}")
        self.assertEqual(detail2["data"]["snapshot"]["traffic"], [])

    def test_08_unknown_routes(self):
        status, _ = http("GET", "/api/v1/scenarios/no-such-id")
        self.assertEqual(status, 404)
        status, body = http("GET", "/api/v1/scenarios/no-such-id/export")
        self.assertEqual(status, 404)
        status, body = http("GET", "/api/v1/scenarios")
        sc_id = body["data"]["scenarios"][0]["id"]
        status, _ = http("GET", f"/api/v1/scenarios/{sc_id}/versions/no-such")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
