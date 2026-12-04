"""P13 Run control tests — stdlib only (unittest + urllib).

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_run_control -v

Covered (P13 gate: state machine / binding / timeout-fail-retry /
manual trigger / demo labelling):
- Transition table (in-process): every legal transition succeeds, every
  illegal transition raises HTTP 409 with a field-level reason
- In-process: precheck failure (CARLA adapter, not connected) returns
  the record to CREATED with all issues; init failure (stub adapter
  whose set_environment raises) moves the record to FAILED; start
  failure (stub whose start_run raises) moves READY -> FAILED
- Binding immutability (in-process): the record pins snapshotHash;
  mutating the scenario snapshot afterwards does not change the record,
  and restart re-applies the BOUND environment, not the edited draft
- HTTP (real uvicorn on 127.0.0.1:8130, AW_HIL_SCENARIO_DIR=tempdir):
  create binds scenario+version (READY, snapshotHash, engine demo);
  unknown scenario/version -> 404; snapshot env + bicycle dynamics
  applied at Run start; snapshot traffic participants bind (READY,
  boundParticipants) and trigger + walk after start (P13 fix
  regression: traffic is a list, not a dict); start/pause/resume/step/stop happy path;
  illegal transitions -> 409 (start from PAUSED, resume from RUNNING,
  step from RUNNING, stop from STOPPED, create while RUNNING, restart
  from READY, retry from RUNNING); restart reuses binding (same id,
  same snapshotHash, new runId); manual trigger (RUNNING + PAUSED ok,
  twice -> 400, unknown id -> 404, after stop -> 409); disconnect
  mid-run -> FAILED with lastSnapshot, retry -> READY; engine/status
  carries runRecord; GET /run/{unknown} -> 404

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11,
8128 scenario_persistence, 8130 run_control.
"""

from __future__ import annotations

import asyncio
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

from fastapi import HTTPException  # noqa: E402

from app.main import (  # noqa: E402
    RUN_TRANSITIONS, EngineManager, _run_illegal,
)
import app.main as main_mod  # noqa: E402
from app.scene_models import default_snapshot  # noqa: E402

TEST_PORT = 8130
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


def manual_ped(pid="ped-1"):
    """A pedestrian that only moves after a manual trigger (P09/A68)."""
    return {
        "id": pid, "kind": "pedestrian", "model": "adult",
        "pose": {"x": 12.0, "y": 3.5, "yaw": 180.0},
        "speedMps": 1.2, "behavior": "crossing",
        "trajectory": [{"x": 12.0, "y": 3.5}, {"x": -12.0, "y": 3.5}],
        "trigger": {"type": "manual"},
    }


def _binding(scenario_id=None):
    return {"scenarioId": scenario_id, "scenarioName": "T",
            "versionId": "v1-id", "version": "v1",
            "snapshotId": "scene-1", "snapshotHash": "abc",
            "snapshot": None, "draftBinding": False}


def _run_cfg():
    return {"npcCount": 0, "seed": 42, "timeScale": 1.0,
            "dynamicsModel": "kinematic", "participants": None,
            "environment": None, "sensorNote": None, "environmentNote": None}


# ---------------------------------------------------------------------------
# In-process: transition table
# ---------------------------------------------------------------------------

class TestTransitionTable(unittest.TestCase):
    def _record(self, state):
        mgr = EngineManager()
        rec = mgr._new_run_record(_binding(), _run_cfg())
        rec["state"] = state
        return mgr, rec

    def test_all_legal_transitions(self):
        for cur, targets in RUN_TRANSITIONS.items():
            for to in targets:
                mgr, rec = self._record(cur)
                mgr._transition(rec, to, "test")
                self.assertEqual(rec["state"], to, f"{cur} -> {to}")
                self.assertEqual(rec["history"][-1]["state"], to)

    def test_all_illegal_transitions_are_409(self):
        states = list(RUN_TRANSITIONS)
        for cur in states:
            for to in states:
                if to in RUN_TRANSITIONS[cur] or to == cur:
                    continue
                mgr, rec = self._record(cur)
                with self.assertRaises(HTTPException) as ctx:
                    mgr._transition(rec, to, "test")
                self.assertEqual(ctx.exception.status_code, 409)
                self.assertIn("state:", str(ctx.exception.detail), f"{cur} -> {to}")
                self.assertEqual(rec["state"], cur, "state unchanged after 409")

    def test_run_illegal_message_names_state_and_expectation(self):
        err = _run_illegal({"state": "PAUSED"}, "start a run", "READY")
        self.assertEqual(err.status_code, 409)
        self.assertIn("PAUSED", str(err.detail))
        self.assertIn("READY", str(err.detail))


class TestDynamicsMapping(unittest.TestCase):
    """P13/A63: snapshot DynamicsParams -> BicycleParams overrides."""

    def test_full_mapping(self):
        from app.main import _snapshot_dynamics_to_params
        out = _snapshot_dynamics_to_params({
            "massKg": 1800.0, "wheelbaseM": 3.0, "lfM": 1.4, "lrM": 1.6,
            "corneringStiffnessFrontNPerRad": 90000.0,
            "corneringStiffnessRearNPerRad": 70000.0,
            "cgHeightM": 0.6, "maxEngineForceN": 9000.0,
            "maxBrakeForceN": 15000.0, "topSpeedMps": 25.0,
            "dynamicsModel": "bicycle"})
        self.assertEqual(out, {
            "mass": 1800.0, "wheelbase": 3.0, "lf": 1.4, "lr": 1.6,
            "cornering_front": 90000.0, "cornering_rear": 70000.0,
            "cg_height": 0.6, "max_engine_force": 9000.0,
            "max_brake_force": 15000.0, "top_speed": 25.0})

    def test_single_stiffness_applies_to_both_axles(self):
        from app.main import _snapshot_dynamics_to_params
        out = _snapshot_dynamics_to_params(
            {"corneringStiffnessNPerRad": 85000.0})
        self.assertEqual(out, {"cornering_front": 85000.0,
                               "cornering_rear": 85000.0})

    def test_max_decel_maps_to_brake_force(self):
        from app.main import _snapshot_dynamics_to_params
        out = _snapshot_dynamics_to_params(
            {"massKg": 1500.0, "maxDecelMps2": 8.0})
        self.assertEqual(out, {"mass": 1500.0, "max_brake_force": 12000.0})

    def test_empty_dynamics_maps_to_nothing(self):
        from app.main import _snapshot_dynamics_to_params
        self.assertEqual(_snapshot_dynamics_to_params({}), {})
        self.assertEqual(_snapshot_dynamics_to_params(
            {"massKg": 1500.0, "wheelbaseM": 2.8}), {
                "mass": 1500.0, "wheelbase": 2.8})

    def test_env_mapping_renames_road_friction(self):
        from app.main import _snapshot_env_to_engine_env
        out = _snapshot_env_to_engine_env({
            "weather": "rain", "roadFriction": 0.3, "timeOfDay": "night",
            "rain": 0.8, "fog": 0.1, "snow": 0.0, "roadState": "wet",
            "lighting": "night", "clockTime": "23:00"})
        self.assertEqual(out, {
            "weather": "rain", "friction": 0.3, "timeOfDay": "night",
            "rain": 0.8, "fog": 0.1, "snow": 0.0, "roadState": "wet"})
        self.assertNotIn("roadFriction", out)
        self.assertNotIn("lighting", out)
        self.assertNotIn("clockTime", out)


# ---------------------------------------------------------------------------
# In-process: precheck / init / start failures
# ---------------------------------------------------------------------------

class _FailingEnvAdapter:
    """Demo-shaped stub whose set_environment raises (init failure)."""
    connected = True

    async def connect(self, cfg): return {"connected": True}
    async def disconnect(self): return {"connected": False}
    async def set_environment(self, cfg):
        raise RuntimeError("simulated env apply failure")
    async def load_scenario(self, scenario): return {}
    async def start_run(self, cfg): return {"runId": "stub-run", "status": "running"}
    async def stop_run(self): return {"runId": "stub-run", "status": "stopped"}
    async def pause_run(self): return {"status": "paused"}
    async def resume_run(self): return {"status": "running"}
    async def step(self): return {"frameId": 1, "simulationTime": 0.05}
    def snapshot(self):
        return {"frameId": 0, "simulationTime": 0.0, "collisions": 0,
                "nearMisses": 0}


class _FailingStartAdapter(_FailingEnvAdapter):
    async def set_environment(self, cfg): return {}
    async def start_run(self, cfg):
        raise RuntimeError("simulated start failure")


class TestRunFailures(unittest.IsolatedAsyncioTestCase):
    """In-process failure paths. _precheck reads the module-global
    manager, so these tests drive main_mod.manager and restore it."""

    def setUp(self):
        self._saved = {
            "adapter": main_mod.manager.adapter,
            "adapter_name": main_mod.manager.adapter_name,
            "connected": main_mod.manager.connected,
            "status": main_mod.manager.status,
            "run_id": main_mod.manager.run_id,
            "run_config": main_mod.manager.run_config,
            "run_record": main_mod.manager.run_record,
            "_stop_during_init": main_mod.manager._stop_during_init,
        }

    def tearDown(self):
        mgr = main_mod.manager
        task = mgr._loop_task
        if task is not None and not task.done():
            task.cancel()
        mgr._loop_task = None
        for key, value in self._saved.items():
            setattr(mgr, key, value)

    async def test_precheck_failure_returns_to_created_with_issues(self):
        # CARLA adapter, engine not connected: engine_connected fails.
        mgr = main_mod.manager
        mgr.adapter_name = "carla"
        mgr.connected = False
        rec = await mgr.create_run({})
        self.assertEqual(rec["state"], "CREATED")
        self.assertFalse(rec["precheck"]["passed"])
        failed = [c["name"] for c in rec["precheck"]["checks"] if not c["passed"]]
        self.assertIn("engine_connected", failed)
        self.assertIn("engine_connected", rec["stateReason"])

    async def test_init_failure_moves_to_failed(self):
        mgr = main_mod.manager
        mgr.adapter = _FailingEnvAdapter()
        mgr.connected = True
        rec = await mgr.create_run(
            {"scenarioId": None, "participants": None,
             "dynamicsModel": "kinematic"})
        # No snapshot environment -> set_environment is never called.
        self.assertEqual(rec["state"], "READY")
        # With a snapshot environment, the failing adapter fails init.
        rec2 = mgr._new_run_record(_binding(), _run_cfg())
        mgr.run_record = rec2
        rec2 = await mgr._validate_and_init(
            rec2, {**_run_cfg(), "environment": {"weather": "rain"}})
        self.assertEqual(rec2["state"], "FAILED")
        self.assertIn("simulated env apply failure", rec2["stateReason"])

    async def test_start_failure_moves_ready_to_failed(self):
        mgr = main_mod.manager
        mgr.adapter = _FailingStartAdapter()
        mgr.connected = True
        rec = await mgr.create_run({})
        self.assertEqual(rec["state"], "READY")
        with self.assertRaises(HTTPException) as ctx:
            await mgr.start_run({})
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(mgr.run_record["state"], "FAILED")
        self.assertIn("simulated start failure",
                      mgr.run_record["stateReason"])

    async def test_binding_hash_pinned_after_scenario_mutation(self):
        # The record pins the snapshot hash; editing the scenario draft
        # afterwards must not change the record, and restart must
        # re-apply the BOUND environment (not the edited draft).
        mgr = main_mod.manager
        mgr.connected = True
        snap = default_snapshot(
            "s-bind", "Bind", "Town03",
            created_at="2026-12-01T00:00:00Z").model_dump(mode="json")
        snap["environment"]["weather"] = "rain"
        sc_id = "sc-bind"
        main_mod.scenarios[sc_id] = {
            "id": sc_id, "name": "Bind", "snapshot": snap, "versions": []}
        try:
            rec = await mgr.create_run({"scenarioId": sc_id})
            self.assertEqual(rec["state"], "READY")
            pinned_hash = rec["snapshotHash"]
            self.assertEqual(rec["boundEnvironment"]["weather"], "rain")
            # Mutate the draft: the record must not follow.
            main_mod.scenarios[sc_id]["snapshot"]["environment"]["weather"] = "snow"
            self.assertEqual(rec["snapshotHash"], pinned_hash)
            self.assertEqual(rec["boundEnvironment"]["weather"], "rain")
            # Restart re-applies the bound (rain) environment.
            rec = await mgr.start_run({})
            self.assertEqual(rec["state"], "RUNNING")
            self.assertEqual(rec["snapshotHash"], pinned_hash)
            await mgr.stop_run()
            rec = await mgr.restart_run()
            self.assertEqual(rec["state"], "RUNNING")
            self.assertEqual(rec["boundEnvironment"]["weather"], "rain")
            await mgr.stop_run()
        finally:
            main_mod.scenarios.pop(sc_id, None)


# ---------------------------------------------------------------------------
# HTTP: real uvicorn on 8130
# ---------------------------------------------------------------------------

class TestHttpRunControl(unittest.TestCase):
    server_proc = None
    data_dir = None
    sc_id = None
    version_id = None
    sc2_id = None
    version2_id = None

    @classmethod
    def setUpClass(cls):
        cls.data_dir = tempfile.mkdtemp(prefix="awhil-p13-")
        env = dict(os.environ)
        env["AW_HIL_SCENARIO_DIR"] = cls.data_dir
        cls.server_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                status, _ = http("GET", "/health")
                if status == 200:
                    break
            except Exception:
                pass
            time.sleep(0.2)
        else:
            cls.server_proc.terminate()
            raise RuntimeError("test server did not come up")
        try:
            # Seed a scenario with a rain snapshot + bicycle dynamics, then
            # publish v1 so the Run can bind to a version.
            snap = default_snapshot(
                "s-p13", "P13 Run", "Town03",
                created_at="2026-12-01T00:00:00Z").model_dump(mode="json")
            snap["environment"]["weather"] = "rain"
            snap["egoVehicle"]["dynamics"]["dynamicsModel"] = "bicycle"
            snap["egoVehicle"]["dynamics"]["massKg"] = 1800.0
            snap["egoVehicle"]["dynamics"]["lfM"] = 1.4
            snap["egoVehicle"]["dynamics"]["lrM"] = 1.4
            status, body = http("POST", "/api/v1/scenarios",
                                {"name": "P13 Run", "snapshot": snap})
            assert status == 200, body
            cls.sc_id = body["data"]["id"]
            status, body = http(
                "POST", f"/api/v1/scenarios/{cls.sc_id}/versions", {})
            assert status == 200, body
            # Publish bumps sc["version"] 1 -> 2, so the first published
            # version is "v2"; the record lives under versionRecord.
            cls.version_id = body["data"]["versionRecord"]["id"]
            cls.version_label = body["data"]["versionRecord"]["version"]
            # Second scenario: snapshot traffic carries a manual pedestrian
            # (P13 fix regression — a bound snapshot with participants
            # must create a Run, not 500).
            snap2 = default_snapshot(
                "s-p13-ped", "P13 Run Ped", "Town03",
                created_at="2026-12-01T00:00:00Z").model_dump(mode="json")
            snap2["traffic"] = [manual_ped()]
            status, body = http("POST", "/api/v1/scenarios",
                                {"name": "P13 Run Ped", "snapshot": snap2})
            assert status == 200, body
            cls.sc2_id = body["data"]["id"]
            status, body = http(
                "POST", f"/api/v1/scenarios/{cls.sc2_id}/versions", {})
            assert status == 200, body
            cls.version2_id = body["data"]["versionRecord"]["id"]
        except Exception:
            # Seeding failed: do not leave a stale server on the port.
            cls.server_proc.terminate()
            cls.server_proc.wait(timeout=10)
            raise

    @classmethod
    def tearDownClass(cls):
        if cls.server_proc:
            cls.server_proc.terminate()
            cls.server_proc.wait(timeout=10)

    def setUp(self):
        # Best-effort stop so each test starts from a terminal record.
        try:
            http("POST", "/api/v1/engine/run/stop", {})
        except Exception:
            pass

    # -- helpers ---------------------------------------------------------
    def _create(self, **kw):
        body = {"scenarioId": self.sc_id}
        body.update(kw)
        return http("POST", "/api/v1/engine/run", body)

    def _create_and_start(self, **kw):
        status, body = self._create(**kw)
        self.assertEqual(status, 200, body)
        rec = body["data"]
        self.assertEqual(rec["state"], "READY", body)
        status, body = http("POST", "/api/v1/engine/run/start", {})
        self.assertEqual(status, 200, body)
        return body["data"]

    # -- create / binding ------------------------------------------------
    def test_create_binds_version_and_labels_demo(self):
        status, body = self._create()
        self.assertEqual(status, 200, body)
        rec = body["data"]
        self.assertEqual(rec["state"], "READY")
        self.assertEqual(rec["scenarioId"], self.sc_id)
        self.assertEqual(rec["versionId"], self.version_id)
        self.assertEqual(rec["version"], self.version_label)
        self.assertEqual(rec["snapshotId"], self.sc_id)
        self.assertEqual(rec["engine"], "demo")
        self.assertEqual(len(rec["snapshotHash"]), 64)
        # P13/A63: snapshot dynamicsModel reference + P08 params apply.
        self.assertEqual(rec["dynamicsModel"], "bicycle")
        self.assertEqual(rec["boundDynamicsParams"],
                         {"mass": 1800.0, "wheelbase": 2.8,
                          "lf": 1.4, "lr": 1.4})
        self.assertIn("CREATED", [h["state"] for h in rec["history"]])
        self.assertIn("READY", [h["state"] for h in rec["history"]])
        # Detail + status carry the same record.
        status, body = http("GET", f"/api/v1/engine/run/{rec['id']}")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["snapshotHash"], rec["snapshotHash"])
        status, body = http("GET", "/api/v1/engine/status")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["runRecord"]["id"], rec["id"])
        self.assertEqual(body["data"]["runRecord"]["state"], "READY")

    def test_create_unknown_scenario_or_version(self):
        status, body = http("POST", "/api/v1/engine/run",
                            {"scenarioId": "no-such-scenario"})
        self.assertEqual(status, 404, body)
        status, body = http("POST", "/api/v1/engine/run",
                            {"scenarioId": self.sc_id,
                             "versionId": "no-such-version"})
        self.assertEqual(status, 404, body)

    def test_get_run_unknown(self):
        status, body = http("GET", "/api/v1/engine/run/no-such-run")
        self.assertEqual(status, 404, body)

    def test_create_applies_snapshot_env(self):
        status, body = self._create()
        self.assertEqual(status, 200, body)
        status, body = http("GET", "/api/v1/engine/run/state")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["environment"]["weather"], "rain")

    def test_create_binds_snapshot_participants(self):
        # P13 fix regression: a snapshot whose traffic carries a
        # participant must create a Run (was HTTP 500: 'list' object has
        # no attribute 'get' — snapshot traffic is a list, not a dict).
        status, body = http("POST", "/api/v1/engine/run",
                            {"scenarioId": self.sc2_id,
                             "versionId": self.version2_id})
        self.assertEqual(status, 200, body)
        rec = body["data"]
        self.assertEqual(rec["state"], "READY")
        bound = rec["boundParticipants"]
        self.assertEqual(len(bound), 1)
        self.assertEqual(bound[0]["id"], "ped-1")
        self.assertEqual(bound[0]["trigger"]["type"], "manual")

    def test_snapshot_participant_triggers_and_moves(self):
        # Same binding, end to end: start, trigger, the pedestrian walks.
        status, body = http("POST", "/api/v1/engine/run",
                            {"scenarioId": self.sc2_id,
                             "versionId": self.version2_id})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "READY")
        status, body = http("POST", "/api/v1/engine/run/start", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "RUNNING")
        status, body = http("GET", "/api/v1/engine/run/state")
        self.assertEqual(status, 200, body)
        before = next(p for p in body["data"]["participants"]
                      if p["id"] == "ped-1")
        self.assertFalse(before["active"])
        x_before = before["x"]
        status, body = http(
            "POST", "/api/v1/engine/run/participants/ped-1/trigger", {})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["data"]["participant"]["active"])
        time.sleep(0.6)
        status, body = http("GET", "/api/v1/engine/run/state")
        after = next(p for p in body["data"]["participants"]
                     if p["id"] == "ped-1")
        self.assertTrue(after["active"])
        self.assertLess(after["x"], x_before)
        http("POST", "/api/v1/engine/run/stop", {})

    # -- happy path + illegal transitions ---------------------------------
    def test_start_pause_resume_step_stop(self):
        rec = self._create_and_start()
        self.assertEqual(rec["state"], "RUNNING")
        # Step from RUNNING is illegal.
        status, body = http("POST", "/api/v1/engine/run/step", {})
        self.assertEqual(status, 409, body)
        self.assertIn("state:", body["message"])
        # Pause / resume.
        status, body = http("POST", "/api/v1/engine/run/pause", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["run"]["state"], "PAUSED")
        # Start from PAUSED is illegal.
        status, body = http("POST", "/api/v1/engine/run/start", {})
        self.assertEqual(status, 409, body)
        # Pause from PAUSED is illegal.
        status, body = http("POST", "/api/v1/engine/run/pause", {})
        self.assertEqual(status, 409, body)
        # Step from PAUSED advances one frame.
        status, body = http("GET", "/api/v1/engine/run/state")
        frame_before = body["data"]["frameId"]
        status, body = http("POST", "/api/v1/engine/run/step", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["frameId"], frame_before + 1)
        status, body = http("POST", "/api/v1/engine/run/resume", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["run"]["state"], "RUNNING")
        # Resume from RUNNING is illegal.
        status, body = http("POST", "/api/v1/engine/run/resume", {})
        self.assertEqual(status, 409, body)
        # Create while RUNNING is illegal.
        status, body = self._create()
        self.assertEqual(status, 409, body)
        # Stop -> STOPPED; pause/resume/step/stop are then illegal.
        status, body = http("POST", "/api/v1/engine/run/stop", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "STOPPED")
        stopped_id = body["data"]["id"]
        for action in ("pause", "resume", "step", "stop"):
            status, body = http("POST", f"/api/v1/engine/run/{action}", {})
            self.assertEqual(status, 409, f"{action}: {body}")
        # Legacy start after STOPPED creates a FRESH Run (the stopped
        # record keeps its terminal state) and starts it.
        status, body = http("POST", "/api/v1/engine/run/start", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "RUNNING")
        self.assertNotEqual(body["data"]["id"], stopped_id)
        status, body = http("POST", "/api/v1/engine/run/stop", {})
        self.assertEqual(status, 200, body)

    def test_restart_from_ready_is_illegal(self):
        status, body = self._create()
        self.assertEqual(status, 200, body)
        status, body = http("POST", "/api/v1/engine/run/restart", {})
        self.assertEqual(status, 409, body)

    def test_restart_reuses_binding(self):
        rec = self._create_and_start()
        first_id, first_hash, first_run_id = (
            rec["id"], rec["snapshotHash"], rec["runId"])
        status, body = http("POST", "/api/v1/engine/run/stop", {})
        self.assertEqual(status, 200, body)
        status, body = http("POST", "/api/v1/engine/run/restart", {})
        self.assertEqual(status, 200, body)
        rec = body["data"]
        self.assertEqual(rec["state"], "RUNNING")
        self.assertEqual(rec["id"], first_id, "restart reuses the record")
        self.assertEqual(rec["snapshotHash"], first_hash)
        self.assertEqual(rec["scenarioId"], self.sc_id)
        self.assertEqual(rec["version"], self.version_label)
        self.assertNotEqual(rec["runId"], first_run_id, "new execution id")
        status, body = http("POST", "/api/v1/engine/run/stop", {})
        self.assertEqual(status, 200, body)

    def test_retry_from_running_is_illegal(self):
        rec = self._create_and_start()
        status, body = http(
            "POST", f"/api/v1/engine/run/{rec['id']}/retry", {})
        self.assertEqual(status, 409, body)
        http("POST", "/api/v1/engine/run/stop", {})

    # -- manual trigger ----------------------------------------------------
    def test_manual_trigger(self):
        rec = self._create_and_start(participants=[manual_ped()])
        # Trigger while RUNNING.
        status, body = http(
            "POST", "/api/v1/engine/run/participants/ped-1/trigger", {})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["data"]["participant"]["active"])
        # Twice -> 400 (already active).
        status, body = http(
            "POST", "/api/v1/engine/run/participants/ped-1/trigger", {})
        self.assertEqual(status, 400, body)
        # Unknown participant -> 404.
        status, body = http(
            "POST", "/api/v1/engine/run/participants/nope/trigger", {})
        self.assertEqual(status, 404, body)
        # Pause, then trigger a second manual participant (PAUSED ok).
        status, body = http("POST", "/api/v1/engine/run/pause", {})
        self.assertEqual(status, 200, body)
        status, body = http(
            "POST", "/api/v1/engine/run/participants/ped-1/trigger", {})
        self.assertEqual(status, 400, f"already active even when paused: {body}")
        # Stop -> trigger is illegal (409).
        status, body = http("POST", "/api/v1/engine/run/stop", {})
        self.assertEqual(status, 200, body)
        status, body = http(
            "POST", "/api/v1/engine/run/participants/ped-1/trigger", {})
        self.assertEqual(status, 409, body)

    def test_manual_trigger_participant_moves_after_trigger(self):
        rec = self._create_and_start(participants=[manual_ped()])
        status, body = http("GET", "/api/v1/engine/run/state")
        before = next(p for p in body["data"]["participants"]
                      if p["id"] == "ped-1")
        self.assertFalse(before["active"])
        # The manual ped walks from x=12 towards x=-12 (y stays 3.5).
        x_before = before["x"]
        status, body = http(
            "POST", "/api/v1/engine/run/participants/ped-1/trigger", {})
        self.assertEqual(status, 200, body)
        time.sleep(0.6)
        status, body = http("GET", "/api/v1/engine/run/state")
        after = next(p for p in body["data"]["participants"]
                     if p["id"] == "ped-1")
        self.assertTrue(after["active"])
        self.assertLess(after["x"], x_before)
        http("POST", "/api/v1/engine/run/stop", {})

    # -- disconnect / retry --------------------------------------------------
    def test_disconnect_mid_run_fails_run_then_retry(self):
        rec = self._create_and_start()
        run_id = rec["id"]
        status, body = http("POST", "/api/v1/engine/disconnect", {})
        self.assertEqual(status, 200, body)
        status, body = http("GET", f"/api/v1/engine/run/{run_id}")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "FAILED")
        self.assertIn("engine disconnected", body["data"]["stateReason"])
        self.assertIsNotNone(body["data"]["lastSnapshot"])
        # Retry re-enters VALIDATING (Demo auto-connects) -> READY.
        status, body = http("POST", f"/api/v1/engine/run/{run_id}/retry", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "READY")
        self.assertEqual(body["data"]["id"], run_id)
        # Start it again, then stop to leave a clean terminal record.
        status, body = http("POST", "/api/v1/engine/run/start", {})
        self.assertEqual(status, 200, body)
        status, body = http("POST", "/api/v1/engine/run/stop", {})
        self.assertEqual(status, 200, body)


if __name__ == "__main__":
    unittest.main()
