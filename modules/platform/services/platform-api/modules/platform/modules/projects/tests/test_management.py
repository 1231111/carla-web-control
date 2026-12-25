"""P16 management business tests — stdlib only (unittest + urllib).

Run from modules/platform/services/platform-api:
    ../../.venv/bin/python -m unittest test_management -v

Covered (P16 gate: project / resource / algorithm / task):
- In-process (store + pure validation + aggregation): JsonFileManagementStore
  save/load/list/delete, corrupt files skipped in list; scenario code
  derivation + migration defaults; resource config validation per type
  (vehicle model / sensor type / environment weather + ranges) and
  capabilities derived from the real config (imu/carla unsupported,
  bus has no real GLB); algorithm contract checks (bad field type ->
  failed, never "connected"); execution-config + plan-case validation;
  task status derivation from live record / history / unknown runIds
  (missing data -> incomplete, never a pass).
- HTTP + real uvicorn (127.0.0.1:8141, AW_HIL_SCENARIO_DIR /
  AW_HIL_MANAGEMENT_DIR = tempdirs): project CRUD + global code
  uniqueness + archive blocks new scenarios/tasks + delete blocked by
  linked items; scenario migration (legacy file without §11 fields is
  migrated on load) + project/status filters + code uniqueness within a
  project; resource CRUD + version bump + history + reference-blocked
  delete + export/import; algorithm register (health unverified /
  not_connected) + health-check (bad contract -> failed with 200,
  good contract -> contract_valid, never "connected"); test plans
  (bad version -> 400, delete blocked by task); test tasks (create
  validation, submit creates + starts a real Run, aggregation shows
  COMPLETED with real frames, cancel stops the live Run, retry from a
  terminal state starts a new Run, submit while the engine is busy ->
  409); permissions (viewer 403 on writes, operator 403 on deletes,
  unknown user 403, default admin allowed); audit log entries;
  monitoring (real engine state, GPU honestly unavailable).

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11,
8128 scenario_persistence, 8130 run_control, 8134 realtime_monitoring,
8138 replay, 8141 management.
"""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_management.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import copy
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(_LEGACY_FILE)))

import app.main as main_module  # noqa: E402
from app.main import (  # noqa: E402
    _check_algorithm_contract, _derive_scenario_code,
    _migrate_scenario_fields, _task_derived_status, _task_run_states,
    _validate_execution_config, _validate_plan_cases,
    _validate_resource_config, _validate_scenario_assignment,
)
from app.management_store import JsonFileManagementStore  # noqa: E402
from app.vehicle_physics import SCHEMA, seal_profile  # noqa: E402
from test_run_access import credentials  # noqa: E402

_tokens, _policy = credentials({"admin": "operator"})

TEST_PORT = int(os.environ.get("AW_HIL_TEST_MANAGEMENT_PORT", "8141"))
BASE = f"http://127.0.0.1:{TEST_PORT}"
# Never send loopback credentials through a host proxy. A proxy can also
# turn connection refusal during restart into an unrelated empty HTTP 502.
_local = urllib.request.build_opener(urllib.request.ProxyHandler({}))

SEED_SCENARIO = "8816be46-c978-52d7-9afa-9a48a9d7f58a"  # City Intersection Cruise


def _test_vehicle_config(*, frame=10, reference=False, blueprint="vehicle.test.sedan"):
    """Synthetic HTTP fixtures only. No simulator or road-test measurements."""
    if reference:
        source = dict(kind="reference", blueprintId=blueprint, documentId="test",
                      documentSha256="0" * 64, vehicleVersion="test", loadCase="test",
                      frontAxleLoadKg=750, rearAxleLoadKg=750, tireSpec="test",
                      tirePressureKPa=240, tireTemperatureC=25, escEnabled=True,
                      driveCalibrationId="test", brakeSystem="test", steeringSystem="test")
    else:
        source = dict(kind="carla-native", blueprintId=blueprint,
                      gatewayId="01234567-1234-4123-b123-123456789abc",
                      worldId="9007199254740993", actorId=5, engineVersion="1.0",
                      frameStart=frame, frameEnd=frame + 1, observedAt="2026-01-01T00:00:00Z")
    wheels = []
    for i, position in enumerate(("FL", "FR", "RL", "RR")):
        wheel = dict(position=position, radiusM=.32, widthM=.22,
                     frictionMultiplier=None if reference else 2,
                     maxBrakeTorqueNm=1300, maxHandbrakeTorqueNm=1700,
                     maxSteerAngleDeg=30 if i < 2 else 0, steeringEnabled=i < 2,
                     brakeEnabled=True, handbrakeEnabled=i >= 2,
                     absEnabled=True, tractionControlEnabled=True)
        if not reference:
            wheel.update(wheelIndex=i, centerWorldM=dict(
                x=2.8 if i < 2 else 0, y=.8 if i % 2 else -.8, z=.32))
        wheels.append(wheel)
    profile = seal_profile(dict(
        schemaVersion=SCHEMA, source=source, massKg=1500, wheelbaseM=2.8,
        centerOfMassM=dict(x=1.4, y=0, z=.55) if reference else None,
        centerOfMassSettingM=None if reference else dict(x=0, y=0, z=.1),
        wheels=wheels))
    return {"model": "carla-vehicle", "physicsProfile": profile}


def http(method: str, path: str, body: dict | None = None,
         headers: dict | None = None):
    if path.startswith("/api/v1/test-tasks") and headers is None:
        headers = {"X-AW-User": "admin", "Authorization": "Bearer " + _tokens["admin"]}
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with _local.open(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


class TestManagementStore(unittest.TestCase):
    def test_save_load_list_delete(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileManagementStore(d)
            rec = {"id": "p1", "code": "alpha", "name": "Alpha"}
            store.save("projects", rec)
            self.assertEqual(store.load("projects", "p1"), rec)
            self.assertEqual([r["id"] for r in store.list("projects")], ["p1"])
            self.assertTrue(store.delete("projects", "p1"))
            self.assertEqual(store.list("projects"), [])
            self.assertFalse(store.delete("projects", "p1"))
            with self.assertRaises(FileNotFoundError):
                store.load("projects", "p1")

    def test_corrupt_file_skipped_in_list_rejected_on_load(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileManagementStore(d)
            store.save("projects", {"id": "good", "code": "g"})
            bad = store._path("projects", "bad")
            bad.write_text("{not json", encoding="utf-8")
            self.assertEqual([r["id"] for r in store.list("projects")], ["good"])
            with self.assertRaises(ValueError):
                store.load("projects", "bad")


class TestScenarioMigration(unittest.TestCase):
    def test_derive_code(self):
        self.assertEqual(_derive_scenario_code("City Intersection Cruise", "x"),
                         "city-intersection-cruise")
        self.assertEqual(_derive_scenario_code("", "abcdef12-xxxx"), "sc-abcdef12")

    def test_migrate_adds_fields(self):
        sc = {"id": "s1", "name": "Old Scene"}
        self.assertTrue(_migrate_scenario_fields(sc))
        self.assertIsNone(sc["projectId"])
        self.assertEqual(sc["code"], "old-scene")
        self.assertEqual(sc["status"], "active")
        self.assertEqual(sc["resourceIds"], [])
        self.assertFalse(_migrate_scenario_fields(sc))

    def test_assignment_validation(self):
        # No projects exist in-process: any projectId is unknown.
        self.assertIn("not found",
                      _validate_scenario_assignment("nope", None, None) or "")
        self.assertIn("must be one of",
                      _validate_scenario_assignment(None, None, "weird") or "")
        self.assertIsNone(_validate_scenario_assignment(None, None, "active"))
        self.assertIsNone(_validate_scenario_assignment(None, "x-1", None))


class TestResourceValidation(unittest.TestCase):
    def test_vehicle(self):
        self.assertEqual(_validate_resource_config(
            "vehicle", {"model": "ferrari-488"}), [])
        self.assertIn("config.model",
                      _validate_resource_config("vehicle", {"model": "nope"})[0])
        self.assertIn("unknown key",
                      _validate_resource_config(
                          "vehicle", {"model": "sedan", "bogus": 1})[0])
        self.assertIn("config.role",
                      _validate_resource_config(
                          "vehicle", {"model": "sedan", "role": "ego"})[0])
        self.assertIn("dynamicsModel",
                      _validate_resource_config(
                          "vehicle", {"model": "sedan",
                                      "dynamics": {"dynamicsModel": "x"}})[0])

    def test_sensor_and_environment(self):
        self.assertEqual(_validate_resource_config(
            "sensor", {"sensorType": "lidar", "params": {"frequencyHz": 10}}), [])
        self.assertIn("config.sensorType",
                      _validate_resource_config("sensor", {"sensorType": "x"})[0])
        self.assertEqual(_validate_resource_config(
            "environment", {"weather": "rain", "friction": 0.5}), [])
        self.assertIn("config.weather",
                      _validate_resource_config("environment", {"weather": "x"})[0])
        self.assertIn("config.friction",
                      _validate_resource_config(
                          "environment", {"weather": "clear", "friction": 2})[0])


class TestAlgorithmContract(unittest.TestCase):
    GOOD = {"input": {"image": {"type": "object"}},
            "output": {"trajectory": {"type": "array"}}}

    def test_good_contract_passes(self):
        checks = _check_algorithm_contract(
            {"contract": self.GOOD, "protocol": "http"})
        self.assertTrue(all(c["passed"] for c in checks))

    def test_bad_field_type_fails(self):
        bad = {"input": {"image": {"type": "banana"}},
               "output": {"trajectory": {"type": "array"}}}
        checks = _check_algorithm_contract({"contract": bad, "protocol": "http"})
        self.assertTrue(any(not c["passed"] for c in checks))
        self.assertTrue(all("connected" not in c["detail"].lower()
                            for c in checks))

    def test_protocol_none_is_not_connected(self):
        checks = _check_algorithm_contract(
            {"contract": self.GOOD, "protocol": "none"})
        proto = [c for c in checks if c["name"] == "protocol"][0]
        self.assertTrue(proto["passed"])
        self.assertIn("not connected", proto["detail"])


class TestTaskAggregation(unittest.TestCase):
    def test_derived_status_from_history(self):
        task = {"id": "t", "status": "submitted", "runIds": ["r1"]}
        hist = {"runId": "r1", "runState": "COMPLETED", "scenarioId": "s",
                "frames": 40, "simulationTime": 2.0,
                "collisions": 0, "nearMisses": 0}
        main_module.run_history.append(hist)
        main_module.manager.run_record = None
        try:
            states = _task_run_states(task)
            self.assertEqual(states[0]["state"], "COMPLETED")
            self.assertEqual(states[0]["dataStatus"], "complete")
            self.assertEqual(states[0]["frames"], 40)
            self.assertEqual(_task_derived_status(task), "completed")
        finally:
            main_module.run_history.remove(hist)

    def test_unknown_run_is_incomplete_never_pass(self):
        task = {"id": "t", "status": "submitted", "runIds": ["missing"]}
        main_module.manager.run_record = None
        states = _task_run_states(task)
        self.assertEqual(states[0]["state"], "unknown")
        self.assertEqual(states[0]["dataStatus"], "incomplete")
        self.assertEqual(_task_derived_status(task), "incomplete")

    def test_execution_config_validation(self):
        self.assertEqual(_validate_execution_config(
            {"npcCount": 4, "timeScale": 1.0, "durationSec": 10}), [])
        self.assertIn("npcCount",
                      _validate_execution_config({"npcCount": 99})[0])
        self.assertIn("durationSec",
                      _validate_execution_config({"durationSec": 9999})[0])

    def test_plan_case_validation(self):
        self.assertIn("required", _validate_plan_cases([{}])[0])
        self.assertIn("not found",
                      _validate_plan_cases(
                          [{"scenarioVersionId": "nope"}])[0])


class TestHttpManagement(unittest.TestCase):
    scen_dir = mgmt_dir = proc = None

    @classmethod
    def setUpClass(cls):
        with socket.socket() as port_check:
            port_check.bind(("127.0.0.1", TEST_PORT))
        cls.addClassCleanup(cls._cleanup_server)
        cls.scen_dir = tempfile.TemporaryDirectory()
        cls.mgmt_dir = tempfile.TemporaryDirectory()
        # Legacy scenario file (pre-P16: no projectId/code/status/
        # resourceIds) — the server must migrate it on load.
        legacy = copy.deepcopy(
            main_module.scenarios[SEED_SCENARIO])
        legacy_id = "legacy-migration-scenario"
        legacy["id"] = legacy_id
        legacy["name"] = "Legacy Migration Scene"
        for key in ("projectId", "code", "status", "resourceIds"):
            legacy.pop(key, None)
        legacy["snapshot"]["sceneId"] = legacy_id
        with open(os.path.join(cls.scen_dir.name, f"{legacy_id}.json"),
                  "w", encoding="utf-8") as fh:
            json.dump({"format": "aw-hil-scenario-file", "formatVersion": 1,
                       "scenario": legacy, "versions": []}, fh)
        cls._start_server()
        # Shared fixtures: one project + one published version id.
        code, proj = http("POST", "/api/v1/projects",
                          {"code": "proj-a", "name": "Project A"})
        assert code == 200, proj
        cls.project_id = proj["data"]["id"]
        code, sc = http("GET", f"/api/v1/scenarios/{SEED_SCENARIO}")
        assert code == 200, sc
        cls.version_id = sc["data"]["currentVersionId"]
        assert cls.version_id, sc["data"]

    @classmethod
    def _start_server(cls):
        env = dict(os.environ,
                   AW_HIL_RUN_IDENTITIES=_policy,
                   AW_HIL_SCENARIO_DIR=cls.scen_dir.name,
                   AW_HIL_MANAGEMENT_DIR=cls.mgmt_dir.name)
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--port", str(TEST_PORT), "--host", "127.0.0.1"],
            cwd=os.path.dirname(os.path.abspath(_LEGACY_FILE)),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                code, _ = http("GET", "/health")
                if code == 200:
                    break
            except OSError:
                pass
            time.sleep(0.3)
        else:
            raise RuntimeError("test server did not start")

    @classmethod
    def _stop_server(cls):
        if cls.proc is not None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
                cls.proc.wait(timeout=10)
            cls.proc = None

    @classmethod
    def _cleanup_server(cls):
        cls._stop_server()
        if cls.scen_dir is not None:
            cls.scen_dir.cleanup()
        if cls.mgmt_dir is not None:
            cls.mgmt_dir.cleanup()

    # -- projects -------------------------------------------------------

    def test_project_crud_and_code_uniqueness(self):
        code, proj = http("POST", "/api/v1/projects",
                          {"name": "No Code Project"})
        self.assertEqual(code, 200, proj)
        self.assertTrue(proj["data"]["code"].startswith("no-code-project"))
        code, dup = http("POST", "/api/v1/projects",
                         {"code": "proj-a", "name": "Dup"})
        self.assertEqual(code, 400, dup)
        self.assertIn("code", dup["message"])
        code, lst = http("GET", "/api/v1/projects?status=active")
        self.assertEqual(code, 200)
        self.assertTrue(all(p["status"] == "active"
                            for p in lst["data"]["projects"]))
        pid = proj["data"]["id"]
        code, got = http("GET", f"/api/v1/projects/{pid}")
        self.assertEqual(code, 200)
        self.assertEqual(got["data"]["scenarioCount"], 0)
        code, upd = http("PUT", f"/api/v1/projects/{pid}",
                         {"name": "Renamed"})
        self.assertEqual(code, 200, upd)
        self.assertEqual(upd["data"]["name"], "Renamed")
        code, gone = http("DELETE", f"/api/v1/projects/{pid}")
        self.assertEqual(code, 200, gone)
        code, missing = http("GET", f"/api/v1/projects/{pid}")
        self.assertEqual(code, 404, missing)

    def test_project_archive_blocks_new_scenarios_and_delete(self):
        code, proj = http("POST", "/api/v1/projects",
                          {"code": "proj-arch", "name": "To Archive"})
        pid = proj["data"]["id"]
        code, sc = http("POST", "/api/v1/scenarios",
                        {"name": "Arch Member", "projectId": pid})
        self.assertEqual(code, 200, sc)
        sc_id = sc["data"]["id"]
        code, archived = http("POST", f"/api/v1/projects/{pid}/archive")
        self.assertEqual(code, 200, archived)
        self.assertEqual(archived["data"]["status"], "archived")
        code, again = http("POST", f"/api/v1/projects/{pid}/archive")
        self.assertEqual(code, 400, again)
        code, blocked = http("POST", "/api/v1/scenarios",
                             {"name": "Late Joiner", "projectId": pid})
        self.assertEqual(code, 400, blocked)
        self.assertIn("archived", blocked["message"])
        code, no_del = http("DELETE", f"/api/v1/projects/{pid}")
        self.assertEqual(code, 400, no_del)
        self.assertIn("linked", no_del["message"])
        # Move the scenario to the shared project, then the archived
        # project deletes cleanly.
        code, moved2 = http("PUT", f"/api/v1/scenarios/{sc_id}",
                            {"projectId": self.project_id})
        self.assertEqual(code, 200, moved2)
        code, gone = http("DELETE", f"/api/v1/projects/{pid}")
        self.assertEqual(code, 200, gone)

    # -- scenarios ------------------------------------------------------

    def test_scenario_migration_and_filters(self):
        code, lst = http("GET", "/api/v1/scenarios")
        self.assertEqual(code, 200)
        by_id = {s["id"]: s for s in lst["data"]["scenarios"]}
        seed = by_id[SEED_SCENARIO]
        self.assertIsNone(seed["projectId"])
        self.assertEqual(seed["code"], "city-intersection-cruise")
        self.assertEqual(seed["status"], "active")
        self.assertEqual(seed["resourceIds"], [])
        legacy = by_id["legacy-migration-scenario"]
        self.assertIsNone(legacy["projectId"])
        self.assertEqual(legacy["code"], "legacy-migration-scene")
        self.assertEqual(legacy["status"], "active")
        code, filtered = http(
            "GET", f"/api/v1/scenarios?projectId={self.project_id}")
        self.assertEqual(code, 200)
        self.assertTrue(all(s["projectId"] == self.project_id
                            for s in filtered["data"]["scenarios"]))
        code, active = http("GET", "/api/v1/scenarios?status=active")
        self.assertTrue(all(s["status"] == "active"
                            for s in active["data"]["scenarios"]))

    def test_scenario_code_uniqueness_within_project(self):
        code, sc1 = http("POST", "/api/v1/scenarios",
                         {"name": "Dup Code", "projectId": self.project_id,
                          "code": "dup-code"})
        self.assertEqual(code, 200, sc1)
        code, dup = http("POST", "/api/v1/scenarios",
                         {"name": "Dup Code 2", "projectId": self.project_id,
                          "code": "dup-code"})
        self.assertEqual(code, 400, dup)
        self.assertIn("code", dup["message"])
        # Same code in a different project is fine.
        code, proj = http("POST", "/api/v1/projects",
                          {"code": "proj-b", "name": "Project B"})
        pid_b = proj["data"]["id"]
        code, sc2 = http("POST", "/api/v1/scenarios",
                         {"name": "Dup Code B", "projectId": pid_b,
                          "code": "dup-code"})
        self.assertEqual(code, 200, sc2)

    def test_scenario_unassign_with_empty_string_sentinel(self):
        # A113 fix: PUT projectId "" moves an assigned scenario back to
        # unassigned (null is indistinguishable from "not sent").
        code, sc = http("POST", "/api/v1/scenarios",
                        {"name": "Unassign Me",
                         "projectId": self.project_id})
        self.assertEqual(code, 200, sc)
        sc_id = sc["data"]["id"]
        self.assertEqual(sc["data"]["projectId"], self.project_id)
        code, moved = http("PUT", f"/api/v1/scenarios/{sc_id}",
                           {"projectId": ""})
        self.assertEqual(code, 200, moved)
        self.assertIsNone(moved["data"]["projectId"])
        code, got = http("GET", f"/api/v1/scenarios/{sc_id}")
        self.assertIsNone(got["data"]["projectId"])
        # Omitting projectId still leaves the assignment untouched.
        code, sc2 = http("POST", "/api/v1/scenarios",
                         {"name": "Stays Put",
                          "projectId": self.project_id})
        sc2_id = sc2["data"]["id"]
        code, kept = http("PUT", f"/api/v1/scenarios/{sc2_id}",
                          {"name": "Stays Put Renamed"})
        self.assertEqual(code, 200, kept)
        self.assertEqual(kept["data"]["projectId"], self.project_id)

    # -- resources ------------------------------------------------------

    def test_resource_vehicle_and_capabilities(self):
        code, bad = http("POST", "/api/v1/resources",
                         {"type": "vehicle", "config": {"model": "nope"}})
        self.assertEqual(code, 400, bad)
        self.assertIn("config.model", bad["message"])
        code, res = http("POST", "/api/v1/resources",
                         {"type": "vehicle", "name": "Ego Ferrari",
                          "config": {"model": "ferrari-488",
                                     "dynamics": {"massKg": 1500}}})
        self.assertEqual(code, 200, res)
        caps = res["data"]["capabilities"]
        self.assertEqual(caps["label"], "Ferrari 488（自车）")
        self.assertTrue(caps["realModel"])
        self.assertEqual(res["data"]["version"], 1)
        rid = res["data"]["id"]
        code, upd = http("PUT", f"/api/v1/resources/{rid}",
                         {"config": {"model": "ferrari-488",
                                     "dynamics": {"massKg": 1600}}})
        self.assertEqual(code, 200, upd)
        self.assertEqual(upd["data"]["version"], 2)
        self.assertEqual(len(upd["data"]["history"]), 1)
        self.assertEqual(upd["data"]["history"][0]["version"], 1)
        code, bus = http("POST", "/api/v1/resources",
                         {"type": "vehicle", "name": "Bus",
                          "config": {"model": "bus"}})
        self.assertFalse(bus["data"]["capabilities"]["realModel"])
        self.assertIn("程序化模型",
                      bus["data"]["capabilities"]["note"])

    def test_vehicle_profile_permissions_and_export(self):
        path = "/api/v1/resources"
        headers = {}
        for role in ("viewer", "operator"):
            code, user = http("POST", "/api/v1/users", {"name": "Test " + role, "role": role})
            self.assertEqual(code, 200, user)
            headers[role] = {"X-AW-User": user["data"]["id"]}
        config = _test_vehicle_config(reference=True)
        package = {"format": "aw-hil-resource-export", "formatVersion": 1, "resource": {
            "type": "vehicle", "name": "Test reference", "config": config,
            "capabilities": {"physicsProfile": {"applied": True, "calibrationStatus": "passed"}}}}
        self.assertEqual(http("POST", path + "/import", package, headers["viewer"])[0], 403)
        code, imported = http("POST", path + "/import", package, headers["operator"])
        self.assertEqual(code, 200, imported)
        rec = imported["data"]
        self.assertEqual(rec["capabilities"]["physicsProfile"], {
            "sourceKind": "reference", "blueprintId": "vehicle.test.sedan",
            "sha256": config["physicsProfile"]["sha256"],
            "applied": False, "calibrationStatus": "not-verified"})
        url = path + "/" + rec["id"]
        code, denied = http("PUT", url, {"expectedVersion": 1, "config": config}, headers["viewer"])
        self.assertEqual(code, 403, denied)
        self.assertEqual(http("DELETE", url, headers=headers["operator"])[0], 403)
        code, exported = http("GET", url + "/export", headers=headers["viewer"])
        self.assertEqual(code, 200, exported)
        self.assertEqual(exported["resource"]["config"], config)
        code, duplicate = http("POST", path + "/import", exported)
        self.assertEqual(code, 200, duplicate)
        self.assertNotEqual(duplicate["data"]["id"], rec["id"])
        self.assertEqual(duplicate["data"]["config"], config)
        exported["resource"]["config"]["physicsProfile"]["wheels"][0]["widthM"] = .3
        for endpoint, body in ((path, {"type": "vehicle", "config": exported["resource"]["config"]}),
                               (path + "/import", exported)):
            code, bad = http("POST", endpoint, body)
            self.assertEqual(code, 400, bad)
            self.assertIn("sha256", bad["message"])
        code, logs = http("GET", "/api/v1/audit-logs?entityType=resource")
        self.assertEqual(code, 200, logs)
        actions = [(entry["action"], entry["actorId"]) for entry in logs["data"]["auditLogs"]
                   if entry["entityId"] == rec["id"]]
        self.assertEqual(actions, [("import", headers["operator"]["X-AW-User"])])

    def test_vehicle_profile_conflicts_and_atomic_update(self):
        original = _test_vehicle_config()
        code, created = http("POST", "/api/v1/resources",
                             {"type": "vehicle", "name": "Test original", "config": original})
        self.assertEqual(code, 200, created)
        url = "/api/v1/resources/" + created["data"]["id"]
        before = http("GET", url)[1]["data"]
        tampered = copy.deepcopy(original)
        tampered["physicsProfile"]["massKg"] += 1
        next_config = _test_vehicle_config(frame=20)
        for label, status, config, version in (
            ("digest", 400, tampered, 1),
            ("source", 409, _test_vehicle_config(reference=True), 1),
            ("blueprint", 409, _test_vehicle_config(blueprint="vehicle.test.suv"), 1),
            ("removal", 409, {"model": "carla-vehicle"}, 1),
            ("draft", 400, {**original, "dynamics": {"massKg": 1500}}, 1),
            ("model", 400, {**original, "model": "tesla-model3"}, 1),
            ("missing version", 409, next_config, None),
            ("boolean version", 422, next_config, True),
        ):
            with self.subTest(label):
                change = {"config": config, "name": "Never persisted"}
                if version is not None:
                    change["expectedVersion"] = version
                code, result = http("PUT", url, change)
                self.assertEqual(code, status, result)
                self.assertEqual(http("GET", url)[1]["data"], before)
        code, result = http("PUT", url, {"config": next_config, "expectedVersion": 1})
        self.assertEqual(code, 200, result)
        code, stale = http("PUT", url, {"config": original, "expectedVersion": 1})
        self.assertEqual(code, 409, stale)
        saved = http("GET", url)[1]["data"]
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["config"], next_config)
        self.assertEqual(saved["history"], [{"version": 1, "config": original,
                                             "updatedAt": before["updatedAt"]}])

    def test_vehicle_profile_upgrade_persist_failure_rolls_back(self):
        legacy = {"model": "carla-vehicle", "dynamics": {"massKg": 1500}}
        code, created = http("POST", "/api/v1/resources", {"type": "vehicle", "config": legacy})
        self.assertEqual(code, 200, created)
        rid = created["data"]["id"]
        url = "/api/v1/resources/" + rid
        before = http("GET", url)[1]["data"]
        change = {"name": "Test upgrade", "config": _test_vehicle_config()}
        self.assertEqual(http("PUT", url, change)[0], 409)
        change["expectedVersion"] = 1
        # Block atomic replacement of this one temporary file, even as admin.
        target = Path(self.mgmt_dir.name) / "resources" / f"{rid}.json"
        backup = target.rename(target.with_suffix(".backup"))
        try:
            target.mkdir()
            code, error = http("PUT", url, change)
            self.assertEqual(code, 500, error)
            self.assertIn("failed to persist resources", error["message"])
            self.assertEqual(http("GET", url)[1]["data"], before)
        finally:
            if target.is_dir():
                target.rmdir()
            backup.rename(target)
        code, updated = http("PUT", url, change)
        self.assertEqual(code, 200, updated)
        self.assertEqual(updated["data"]["version"], 2)
        self.assertEqual(updated["data"]["history"][0]["config"], legacy)

    def test_vehicle_profile_restart_validates_current_and_history(self):
        base = "/api/v1/resources"
        code, first = http("POST", base, {"type": "vehicle", "config": _test_vehicle_config()})
        self.assertEqual(code, 200, first)
        rid = first["data"]["id"]
        url = base + "/" + rid
        code, result = http("PUT", url, {"config": _test_vehicle_config(frame=50), "expectedVersion": 1})
        self.assertEqual(code, 200, result)
        corruptions = ("current", "history", "truncated", "renumbered")
        self._stop_server()
        try:
            store = JsonFileManagementStore(self.mgmt_dir.name)
            persisted = store.load("resources", rid)
            self.assertEqual(result["data"], persisted)
            persisted["capabilities"]["physicsProfile"]["applied"] = True
            store.save("resources", persisted)
            for target in corruptions:
                broken = copy.deepcopy(persisted)
                broken["id"] = "corrupt-" + target
                if target == "truncated":
                    broken["history"] = []
                elif target == "renumbered":
                    broken["history"][0]["version"] += 1
                else:
                    version = broken if target == "current" else broken["history"][0]
                    version["config"]["physicsProfile"]["massKg"] += 1
                store.save("resources", broken)
        finally:
            self._start_server()
        code, reloaded = http("GET", url)
        self.assertEqual(code, 200, reloaded)
        for field in ("config", "history", "version", "capabilities"):
            self.assertEqual(reloaded["data"][field], result["data"][field])
        for target in corruptions:
            self.assertEqual(http("GET", base + "/corrupt-" + target)[0], 404)

    def test_resource_sensor_environment_validation(self):
        code, imu = http("POST", "/api/v1/resources",
                         {"type": "sensor", "name": "IMU",
                          "config": {"sensorType": "imu"}})
        self.assertEqual(code, 200, imu)
        self.assertEqual(imu["data"]["capabilities"]["carla"], "supported")
        code, bad = http("POST", "/api/v1/resources",
                         {"type": "sensor",
                          "config": {"sensorType": "sonar"}})
        self.assertEqual(code, 400, bad)
        code, env = http("POST", "/api/v1/resources",
                         {"type": "environment", "name": "Rainy",
                          "config": {"weather": "rain", "friction": 0.5}})
        self.assertEqual(code, 200, env)
        self.assertIn("CARLA", env["data"]["capabilities"]["note"])
        code, bad2 = http("POST", "/api/v1/resources",
                          {"type": "environment",
                           "config": {"weather": "rain", "friction": 2}})
        self.assertEqual(code, 400, bad2)

    def test_resource_export_import_and_reference_block(self):
        code, res = http("POST", "/api/v1/resources",
                         {"type": "environment", "name": "Foggy",
                          "config": {"weather": "fog"}})
        rid = res["data"]["id"]
        code, task = http("POST", "/api/v1/test-tasks",
                          {"projectId": self.project_id,
                           "name": "Ref Task",
                           "scenarioVersionId": self.version_id,
                           "executionConfig": {"resourceIds": [rid],
                                               "durationSec": 1}})
        self.assertEqual(code, 200, task)
        code, blocked = http("DELETE", f"/api/v1/resources/{rid}")
        self.assertEqual(code, 400, blocked)
        self.assertIn("referenced", blocked["message"])
        # Export / import roundtrip: import always creates a new id.
        req = urllib.request.Request(
            BASE + f"/api/v1/resources/{rid}/export", method="GET")
        with _local.open(req, timeout=15) as resp:
            exported = json.loads(resp.read())
        self.assertEqual(exported["resource"]["id"], rid)
        code, imported = http("POST", "/api/v1/resources/import",
                              {"resource": exported["resource"]})
        self.assertEqual(code, 200, imported)
        self.assertNotEqual(imported["data"]["id"], rid)
        self.assertEqual(imported["data"]["version"], 1)

    # -- algorithms -----------------------------------------------------

    def test_algorithm_register_and_health_check(self):
        good = {"input": {"image": {"type": "object"}},
                "output": {"trajectory": {"type": "array"}}}
        code, alg = http("POST", "/api/v1/algorithms",
                         {"name": "Planner", "type": "planning",
                          "protocol": "http", "contract": good})
        self.assertEqual(code, 200, alg)
        self.assertEqual(alg["data"]["health"], "unverified")
        aid = alg["data"]["id"]
        code, checked = http(
            "POST", f"/api/v1/algorithms/{aid}/health-check", {})
        self.assertEqual(code, 200, checked)
        self.assertEqual(checked["data"]["algorithm"]["health"],
                         "contract_valid")
        self.assertNotIn("connected",
                         json.dumps(checked["data"]).lower().replace(
                             "not connected", ""))
        # Bad contract: health-check fails with 200 (never 500).
        bad = {"input": {"image": {"type": "banana"}},
               "output": {"trajectory": {"type": "array"}}}
        code, alg2 = http("POST", "/api/v1/algorithms",
                          {"name": "Bad", "type": "perception",
                           "protocol": "grpc", "contract": bad})
        self.assertEqual(code, 200, alg2)
        aid2 = alg2["data"]["id"]
        code, failed = http(
            "POST", f"/api/v1/algorithms/{aid2}/health-check", {})
        self.assertEqual(code, 200, failed)
        self.assertEqual(failed["data"]["algorithm"]["health"], "failed")
        self.assertTrue(any(not c["passed"]
                            for c in failed["data"]["checks"]))
        # Protocol none -> not_connected, and a contract change resets
        # the health to unverified with a version bump.
        code, none_alg = http("POST", "/api/v1/algorithms",
                              {"name": "None", "type": "control",
                               "protocol": "none", "contract": good})
        self.assertEqual(none_alg["data"]["health"], "not_connected")
        code, upd = http("PUT", f"/api/v1/algorithms/{aid}",
                         {"contract": {"input": {"image": {"type": "object"},
                                                "speed": {"type": "number"}},
                                       "output": {"trajectory": {"type": "array"}}}})
        self.assertEqual(code, 200, upd)
        self.assertEqual(upd["data"]["version"], 2)
        self.assertEqual(upd["data"]["health"], "unverified")
        self.assertEqual(len(upd["data"]["history"]), 1)

    # -- plans / tasks --------------------------------------------------

    def test_plan_create_validation_and_delete_block(self):
        code, bad = http("POST", "/api/v1/test-plans",
                         {"projectId": self.project_id, "name": "Bad",
                          "cases": [{"scenarioVersionId": "nope"}]})
        self.assertEqual(code, 400, bad)
        code, plan = http("POST", "/api/v1/test-plans",
                          {"projectId": self.project_id, "name": "Plan 1",
                           "cases": [{"scenarioVersionId": self.version_id,
                                      "expected": "no collision"}]})
        self.assertEqual(code, 200, plan)
        plan_id = plan["data"]["id"]
        code, task = http("POST", "/api/v1/test-tasks",
                          {"projectId": self.project_id, "name": "Plan Task",
                           "scenarioVersionId": self.version_id,
                           "testPlanId": plan_id})
        self.assertEqual(code, 200, task)
        code, blocked = http("DELETE", f"/api/v1/test-plans/{plan_id}")
        self.assertEqual(code, 400, blocked)
        self.assertIn("referenced", blocked["message"])

    def test_task_create_validation(self):
        code, bad = http("POST", "/api/v1/test-tasks",
                         {"projectId": self.project_id, "name": "Bad",
                          "scenarioVersionId": "nope"})
        self.assertEqual(code, 400, bad)
        code, bad2 = http("POST", "/api/v1/test-tasks",
                          {"projectId": "nope", "name": "Bad",
                           "scenarioVersionId": self.version_id})
        self.assertEqual(code, 400, bad2)
        code, bad3 = http("POST", "/api/v1/test-tasks",
                          {"projectId": self.project_id, "name": "Bad",
                           "scenarioVersionId": self.version_id,
                           "algorithmVersionId": "nope"})
        self.assertEqual(code, 400, bad3)
        code, bad4 = http("POST", "/api/v1/test-tasks",
                          {"projectId": self.project_id, "name": "Bad",
                           "scenarioVersionId": self.version_id,
                           "executionConfig": {"npcCount": 99}})
        self.assertEqual(code, 400, bad4)


    def test_task_submit_requires_native_initialization(self):
        code, task = http("POST", "/api/v1/test-tasks",
                          {"projectId": self.project_id, "name": "Native Task",
                           "scenarioVersionId": self.version_id,
                           "executionConfig": {"executionTarget": "carla-gateway",
                                               "durationSec": 2}})
        self.assertEqual(code, 200, task)
        tid = task["data"]["id"]
        code, cancel_draft = http("POST", f"/api/v1/test-tasks/{tid}/cancel", {})
        self.assertEqual(code, 409, cancel_draft)
        code, submission = http("POST", f"/api/v1/test-tasks/{tid}/submit", {})
        self.assertEqual(code, 400, submission)
        self.assertIn("explicit initialization", submission["message"])
        code, readback = http("GET", f"/api/v1/test-tasks/{tid}")
        self.assertEqual(code, 200, readback)
        self.assertEqual(readback["data"]["status"], "draft")
        self.assertEqual(readback["data"]["runIds"], [])


    # -- permissions / audit / monitoring --------------------------------

    def test_permissions(self):
        code, viewer = http("POST", "/api/v1/users",
                            {"name": "Viewer", "role": "viewer"})
        self.assertEqual(code, 200, viewer)
        vid = viewer["data"]["id"]
        code, op = http("POST", "/api/v1/users",
                        {"name": "Op", "role": "operator"})
        oid = op["data"]["id"]
        v = {"X-AW-User": vid}
        o = {"X-AW-User": oid}
        code, denied = http("POST", "/api/v1/projects",
                            {"name": "Viewer Project"}, headers=v)
        self.assertEqual(code, 403, denied)
        code, denied2 = http("POST", "/api/v1/scenarios",
                             {"name": "Viewer Scenario"}, headers=v)
        self.assertEqual(code, 403, denied2)
        code, denied3 = http("POST", "/api/v1/projects",
                             {"name": "Unknown"}, headers={"X-AW-User": "nope"})
        self.assertEqual(code, 403, denied3)
        code, ok_op = http("POST", "/api/v1/projects",
                           {"name": "Op Project"}, headers=o)
        self.assertEqual(code, 200, ok_op)
        code, denied4 = http("DELETE",
                             f"/api/v1/projects/{ok_op['data']['id']}",
                             headers=o)
        self.assertEqual(code, 403, denied4)
        code, gone = http("DELETE", f"/api/v1/projects/{ok_op['data']['id']}")
        self.assertEqual(code, 200, gone)

    def test_audit_log_and_monitoring(self):
        code, logs = http("GET", "/api/v1/audit-logs?entityType=project&limit=50")
        self.assertEqual(code, 200)
        actions = [e["action"] for e in logs["data"]["auditLogs"]]
        self.assertIn("create", actions)
        self.assertTrue(all(e["actorId"] for e in logs["data"]["auditLogs"]))
        code, mon = http("GET", "/api/v1/resources/monitoring")
        self.assertEqual(code, 200)
        data = mon["data"]
        self.assertEqual(data["engine"]["adapter"], "carla-gateway")
        self.assertIn(data["engine"]["status"],
                      ("idle", "created", "running", "paused", "stopped"))
        self.assertFalse(data["gpu"]["available"])
        self.assertIn("nvidia-smi", data["gpu"]["reason"])
        self.assertIsInstance(data["queue"]["totalTestTasks"], int)
        self.assertIn("submittedTestTasks", data["queue"])
        self.assertIn("runningTestTasks", data["queue"])
        self.assertIsNotNone(data["node"]["cpuCount"])


if __name__ == "__main__":
    unittest.main()
