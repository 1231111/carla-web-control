"""P05 Scene model tests — stdlib only (unittest + urllib).

Run:  cd modules/platform/services/platform-api && ../../.venv/bin/python -m unittest test_scene_model -v

No new dependencies: model tests are pure; HTTP tests start a real
uvicorn subprocess on 127.0.0.1:8124 (port 8123 belongs to
test_precision.py).

Covered:
- validate_snapshot: valid snapshot, and one invalid case per rule
  (schemaVersion, friction bounds, unknown map/weather, duplicate
  entity id, dangling mountEntityId / routeId, sensor frequency,
  speed bounds, route waypoints, obstacle size, non-dict input)
- serialization round-trip (JSON -> model -> JSON identical)
- P08: extended 3-DOF bicycle parameters (full param set, ranges,
  lf+lr == wheelbase cross-field rule, dynamicsModel literal)
- version records are immutable snapshots (later PUT does not change
  a published record)
- seed migration: the 3 seeds keep their ids, carry a full snapshot
  (schemaVersion 1.0) and a v1 version record
- HTTP: list/get/validate/versions endpoints, create with and without
  a snapshot, PUT working draft, publish flow, 404s
"""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_scene_model.py")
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
import urllib.request
import urllib.error
import uuid
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(_LEGACY_FILE).resolve().parent))

from app.scene_models import (  # noqa: E402
    SCHEMA_VERSION,
    SceneSnapshot,
    default_snapshot,
    snapshot_from_json,
    snapshot_to_json,
    validate_snapshot,
)

TEST_PORT = 8124
BASE = f"http://127.0.0.1:{TEST_PORT}"


def http(method: str, path: str, payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def make_snapshot(**overrides) -> dict:
    snap = default_snapshot(
        "scene-test", "Test Scene", "Town03",
        created_at="2026-12-01T00:00:00+00:00",
    ).model_dump(mode="json")
    for key, value in overrides.items():
        snap[key] = value
    return snap


def fields(issues) -> list[str]:
    return [i.field for i in issues]


# ---------------------------------------------------------------------------
# Model validation (no server)
# ---------------------------------------------------------------------------

class TestValidateSnapshot(unittest.TestCase):
    def test_valid_default_snapshot(self):
        self.assertEqual(validate_snapshot(make_snapshot()), [])

    def test_schema_version(self):
        bad = make_snapshot(schemaVersion="2.0")
        self.assertIn("schemaVersion", fields(validate_snapshot(bad)))
        missing = make_snapshot()
        del missing["schemaVersion"]
        # Pydantic default fills it (Literal default "1.0") -> still valid.
        self.assertEqual(validate_snapshot(missing), [])

    def test_friction_bounds(self):
        for value in (0.1, 0.9):
            snap = make_snapshot()
            snap["environment"]["roadFriction"] = value
            self.assertEqual(validate_snapshot(snap), [], f"friction {value}")
        for value in (0.05, 0.95):
            snap = make_snapshot()
            snap["environment"]["roadFriction"] = value
            self.assertIn("environment.roadFriction",
                          fields(validate_snapshot(snap)), f"friction {value}")

    def test_unknown_map_and_weather(self):
        snap = make_snapshot()
        snap["map"]["mapId"] = "Town99"
        self.assertIn("map.mapId", fields(validate_snapshot(snap)))
        snap = make_snapshot()
        snap["environment"]["weather"] = "meteor-shower"
        self.assertIn("environment.weather", fields(validate_snapshot(snap)))
        snap = make_snapshot()
        snap["environment"]["timeOfDay"] = "midnight-snack"
        self.assertIn("environment.timeOfDay", fields(validate_snapshot(snap)))

    def test_missing_scene_id(self):
        snap = make_snapshot(sceneId="")
        self.assertIn("sceneId", fields(validate_snapshot(snap)))

    def test_duplicate_entity_id(self):
        snap = make_snapshot()
        snap["traffic"] = [{
            "id": "ego", "kind": "vehicle", "model": "vehicle.audi.a2",
            "pose": {"x": 10.0, "y": 0.0, "z": 0.0, "yaw": 0.0},
            "speedMps": 5.0,
        }]
        self.assertIn("traffic[0].id", fields(validate_snapshot(snap)))

    def test_dangling_mount_entity(self):
        snap = make_snapshot()
        snap["sensors"][0]["mountEntityId"] = "ghost"
        self.assertIn("sensors[0].mountEntityId", fields(validate_snapshot(snap)))

    def test_dangling_route(self):
        snap = make_snapshot()
        snap["traffic"] = [{
            "id": "npc-1", "kind": "vehicle", "model": "vehicle.audi.a2",
            "pose": {"x": 10.0, "y": 0.0, "z": 0.0, "yaw": 0.0},
            "speedMps": 5.0, "routeId": "route-missing",
        }]
        self.assertIn("traffic[0].routeId", fields(validate_snapshot(snap)))

    def test_sensor_frequency_and_speed_bounds(self):
        snap = make_snapshot()
        snap["sensors"][0]["frequencyHz"] = 0
        self.assertIn("sensors[0].frequencyHz", fields(validate_snapshot(snap)))
        snap = make_snapshot()
        snap["sensors"][0]["frequencyHz"] = 500
        self.assertIn("sensors[0].frequencyHz", fields(validate_snapshot(snap)))
        snap = make_snapshot()
        snap["traffic"] = [{
            "id": "npc-1", "kind": "vehicle", "model": "vehicle.audi.a2",
            "pose": {"x": 10.0, "y": 0.0, "z": 0.0, "yaw": 0.0},
            "speedMps": 61.0,
        }]
        self.assertIn("traffic[0].speedMps", fields(validate_snapshot(snap)))

    # P09: per-kind speed limits, trajectory and trigger validation
    # (same rules as the frontend scene.ts validateSnapshot traffic loop).
    def test_participant_speed_limits(self):
        snap = make_snapshot()
        snap["traffic"] = [{
            "id": "ped-1", "kind": "pedestrian", "model": "adult",
            "pose": {"x": 12.0, "y": 3.5, "z": 0.0, "yaw": 180.0},
            "speedMps": 5.0,
        }]
        self.assertIn("traffic[0].speedMps", fields(validate_snapshot(snap)))
        snap["traffic"][0]["speedMps"] = 3.0
        self.assertEqual(validate_snapshot(snap), [])
        snap["traffic"] = [{
            "id": "bike-1", "kind": "cyclist", "model": "standard",
            "pose": {"x": 20.0, "y": -3.5, "z": 0.0, "yaw": 180.0},
            "speedMps": 15.0,
        }]
        self.assertIn("traffic[0].speedMps", fields(validate_snapshot(snap)))

    def test_participant_trigger_and_trajectory(self):
        snap = make_snapshot()
        snap["traffic"] = [{
            "id": "ped-1", "kind": "pedestrian", "model": "adult",
            "pose": {"x": 12.0, "y": 3.5, "z": 0.0, "yaw": 180.0},
            "speedMps": 1.2,
            "trajectory": [{"x": 12.0, "y": 3.5}, {"x": -12.0, "y": 3.5}],
            "trigger": {"type": "time", "atSeconds": 5},
        }]
        self.assertEqual(validate_snapshot(snap), [])
        snap["traffic"][0]["trigger"] = {"type": "voice"}
        self.assertIn("traffic[0].trigger.type", fields(validate_snapshot(snap)))
        snap["traffic"][0]["trigger"] = {"type": "time", "atSeconds": -1}
        self.assertIn("traffic[0].trigger.atSeconds", fields(validate_snapshot(snap)))
        snap["traffic"][0]["trigger"] = {"type": "distance", "withinM": 0}
        self.assertIn("traffic[0].trigger.withinM", fields(validate_snapshot(snap)))
        snap["traffic"][0]["trigger"] = {"type": "time", "atSeconds": 5}
        snap["traffic"][0]["trajectory"] = [{"x": 150.0, "y": 3.5}]
        self.assertIn("traffic[0].trajectory[0]", fields(validate_snapshot(snap)))

    # P08: extended 3-DOF bicycle parameters (frontend/backend must agree).
    def test_dynamics_full_params_valid(self):
        snap = make_snapshot()
        snap["egoVehicle"]["dynamics"] = {
            "massKg": 1500.0, "wheelbaseM": 2.8,
            "lfM": 1.2, "lrM": 1.6,
            "corneringStiffnessFrontNPerRad": 80000.0,
            "corneringStiffnessRearNPerRad": 80000.0,
            "cgHeightM": 0.55, "maxEngineForceN": 8000.0,
            "maxBrakeForceN": 12000.0, "topSpeedMps": 30.0,
            "dynamicsModel": "bicycle",
        }
        self.assertEqual(validate_snapshot(snap), [])

    def test_dynamics_param_ranges(self):
        cases = [
            ("massKg", 0.0, "egoVehicle.dynamics.massKg"),
            ("massKg", 10001.0, "egoVehicle.dynamics.massKg"),
            ("wheelbaseM", 0.5, "egoVehicle.dynamics.wheelbaseM"),
            ("wheelbaseM", 10.1, "egoVehicle.dynamics.wheelbaseM"),
            ("lfM", 0.0, "egoVehicle.dynamics.lfM"),
            ("corneringStiffnessFrontNPerRad", 0.0,
             "egoVehicle.dynamics.corneringStiffnessFrontNPerRad"),
            ("corneringStiffnessRearNPerRad", 500001.0,
             "egoVehicle.dynamics.corneringStiffnessRearNPerRad"),
            ("cgHeightM", 0.01, "egoVehicle.dynamics.cgHeightM"),
            ("cgHeightM", 1.6, "egoVehicle.dynamics.cgHeightM"),
            ("maxEngineForceN", 0.0, "egoVehicle.dynamics.maxEngineForceN"),
            ("topSpeedMps", 61.0, "egoVehicle.dynamics.topSpeedMps"),
            ("dynamicsModel", "rocket", "egoVehicle.dynamics.dynamicsModel"),
        ]
        for key, bad, field in cases:
            snap = make_snapshot()
            snap["egoVehicle"]["dynamics"] = {key: bad}
            self.assertIn(field, fields(validate_snapshot(snap)), key)

    def test_dynamics_axle_sum_must_equal_wheelbase(self):
        snap = make_snapshot()
        snap["egoVehicle"]["dynamics"] = {
            "wheelbaseM": 2.8, "lfM": 1.2, "lrM": 1.7,
        }
        self.assertIn("egoVehicle.dynamics.lrM", fields(validate_snapshot(snap)))
        snap = make_snapshot()
        snap["egoVehicle"]["dynamics"] = {
            "wheelbaseM": 2.8, "lfM": 1.2, "lrM": 1.6,
        }
        self.assertEqual(validate_snapshot(snap), [])

    def test_route_waypoints_and_obstacle_size(self):
        snap = make_snapshot()
        snap["routes"] = [{"id": "route-1", "waypoints": [{"x": 0.0, "y": 0.0}]}]
        self.assertIn("routes[0].waypoints", fields(validate_snapshot(snap)))
        snap = make_snapshot()
        snap["obstacles"] = [{
            "id": "obs-1", "kind": "barrier",
            "pose": {"x": 5.0, "y": 5.0, "z": 0.0, "yaw": 0.0},
            "size": {"x": 0.0, "y": 1.0, "z": 1.0},
        }]
        self.assertIn("obstacles[0].size.x", fields(validate_snapshot(snap)))

    def test_non_dict_input(self):
        issues = validate_snapshot("not-a-snapshot")
        self.assertEqual(fields(issues), ["snapshot"])

    def test_round_trip_json(self):
        snap = default_snapshot(
            "scene-rt", "Round Trip", "Town05",
            created_at="2026-12-01T00:00:00+00:00",
        )
        snap.traffic = []
        raw = snapshot_to_json(snap)
        snap2 = snapshot_from_json(raw)
        self.assertEqual(snap2.model_dump(mode="json"), snap.model_dump(mode="json"))
        self.assertEqual(snap2.schemaVersion, SCHEMA_VERSION)


# ---------------------------------------------------------------------------
# HTTP tests (real uvicorn subprocess)
# ---------------------------------------------------------------------------

class TestHttpScene(unittest.TestCase):
    server_proc = None

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ)
        # P12: keep the test server's scenario files out of the repo
        # data dir (each file gets its own temp dir).
        env["AW_HIL_SCENARIO_DIR"] = tempfile.mkdtemp(prefix="awhil-test-")
        env["AW_HIL_ALGORITHM_CENTER_DIR"] = str(_ModulePath(env["AW_HIL_SCENARIO_DIR"]) / "algorithm-center")
        cls.server_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(_LEGACY_FILE)),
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
            try:
                cls.server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.server_proc.kill()

    def seed_id(self, name: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"aw-hil:scenario:{name}"))

    def test_seed_migration_ids_and_snapshots(self):
        status, body = http("GET", "/api/v1/scenarios")
        self.assertEqual(status, 200)
        scenarios = {s["id"]: s for s in body["data"]["scenarios"]}
        for name in ("urban-001", "highway-001", "parking-001"):
            sid = self.seed_id(name)
            self.assertIn(sid, scenarios, f"seed {name} id changed")
            sc = scenarios[sid]
            self.assertIn("snapshot", sc)
            self.assertEqual(sc["snapshot"]["schemaVersion"], "1.0")
            self.assertEqual(sc["snapshot"]["sceneId"], sid)
            self.assertIsNotNone(sc.get("currentVersionId"))

    def test_seed_validate_and_versions(self):
        sid = self.seed_id("urban-001")
        status, body = http("POST", f"/api/v1/scenarios/{sid}/validate", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["data"]["valid"])
        self.assertEqual(body["data"]["issues"], [])
        status, body = http("GET", f"/api/v1/scenarios/{sid}/versions")
        self.assertEqual(status, 200)
        versions = body["data"]["versions"]
        self.assertEqual(len(versions), 1)
        self.assertEqual(versions[0]["version"], "v1")
        self.assertEqual(versions[0]["validationStatus"], "valid")
        status, body = http(
            "GET", f"/api/v1/scenarios/{sid}/versions/{versions[0]['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["snapshot"]["schemaVersion"], "1.0")

    def test_create_without_snapshot_builds_default(self):
        status, body = http("POST", "/api/v1/scenarios",
                            {"name": "P05 Create Default", "map": {"mapId": "Town01"}})
        self.assertEqual(status, 200)
        sc = body["data"]
        self.assertEqual(sc["snapshot"]["schemaVersion"], "1.0")
        self.assertEqual(sc["snapshot"]["map"]["mapId"], "Town01")
        self.assertEqual(sc["snapshot"]["sceneId"], sc["id"])
        self.assertIsNotNone(sc["currentVersionId"])

    def test_create_with_invalid_snapshot_rejected(self):
        snap = make_snapshot()
        snap["environment"]["roadFriction"] = 0.05
        status, body = http("POST", "/api/v1/scenarios",
                            {"name": "P05 Bad", "snapshot": snap})
        self.assertEqual(status, 400)
        self.assertEqual(body["code"], 400)
        self.assertIn("environment.roadFriction", body["message"])

    def test_put_draft_then_publish_immutable(self):
        status, body = http("POST", "/api/v1/scenarios",
                            {"name": "P05 Publish Flow", "map": {"mapId": "Town03"}})
        sid = body["data"]["id"]
        # PUT a new snapshot: working draft changes, v1 record untouched.
        snap = make_snapshot()
        snap["sceneId"] = sid
        snap["metadata"]["name"] = "P05 Publish Flow"
        snap["environment"]["roadFriction"] = 0.3
        status, body = http("PUT", f"/api/v1/scenarios/{sid}", {"snapshot": snap})
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["snapshot"]["environment"]["roadFriction"], 0.3)
        status, body = http("GET", f"/api/v1/scenarios/{sid}/versions")
        v1 = body["data"]["versions"][0]
        self.assertEqual(v1["snapshot"]["environment"]["roadFriction"], 0.8)
        # Publish: version bumps, new immutable record carries the draft.
        status, body = http("POST", f"/api/v1/scenarios/{sid}/versions", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["version"], 2)
        self.assertEqual(body["data"]["versionRecord"]["version"], "v2")
        self.assertEqual(
            body["data"]["versionRecord"]["snapshot"]["environment"]["roadFriction"], 0.3)
        # Another PUT must not mutate the published v2 record.
        snap["environment"]["roadFriction"] = 0.5
        http("PUT", f"/api/v1/scenarios/{sid}", {"snapshot": snap})
        status, body = http("GET", f"/api/v1/scenarios/{sid}/versions")
        self.assertEqual(len(body["data"]["versions"]), 2)
        v2 = body["data"]["versions"][1]
        self.assertEqual(v2["snapshot"]["environment"]["roadFriction"], 0.3)

    def test_put_invalid_snapshot_rejected(self):
        status, body = http("POST", "/api/v1/scenarios",
                            {"name": "P05 Put Bad", "map": {"mapId": "Town03"}})
        sid = body["data"]["id"]
        snap = make_snapshot()
        snap["sensors"][0]["mountEntityId"] = "ghost"
        status, body = http("PUT", f"/api/v1/scenarios/{sid}", {"snapshot": snap})
        self.assertEqual(status, 400)
        self.assertIn("sensors[0].mountEntityId", body["message"])
        # Working draft unchanged after the rejected PUT.
        status, body = http("GET", f"/api/v1/scenarios/{sid}")
        self.assertEqual(body["data"]["snapshot"]["sensors"][0]["mountEntityId"], "ego")

    def test_validate_and_version_404s(self):
        status, _ = http("POST", "/api/v1/scenarios/nope/validate", {})
        self.assertEqual(status, 404)
        status, _ = http("GET", "/api/v1/scenarios/nope/versions")
        self.assertEqual(status, 404)
        sid = self.seed_id("urban-001")
        status, _ = http("GET", f"/api/v1/scenarios/{sid}/versions/nope")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
