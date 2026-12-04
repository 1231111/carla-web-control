"""P09 traffic-participant tests — stdlib only (unittest + urllib).

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_participants -v
    # or: ../../.venv/bin/python test_participants.py

No new dependencies: the HTTP tests start a real uvicorn subprocess
on 127.0.0.1:8125 (httpx / TestClient are NOT installed in this venv).
Port 8123 belongs to test_precision.py, 8124 to test_scene_model.py.

Covered (P09 gate):
- pedestrian / cyclist constant-speed waypoint walking
- trigger start: time / distance / manual-wait / none
- finish: stop at the last waypoint; loop restarts the trajectory
- no trajectory => stationary even when triggered
- RunState (snapshot) includes participants with live state
- determinism: same seed + participants => identical state hash;
  a run without participants hashes exactly like a pre-P09 run
  (participants only contribute to the hash when present)
- pedestrian collision reuses the SAT body check (no new model)
- run/start validation: kind 'vehicle' rejected, per-kind speed limit,
  bad trigger rejected, >32 participants rejected
- scenario validation rejects a bad participant (speed / trigger /
  trajectory) with a field-level path
"""

from __future__ import annotations

import json
import math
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
    MAX_PARTICIPANTS_PER_RUN, validate_participant_configs,
)
from app.simulation import DemoSimulation  # noqa: E402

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


class TestParticipantMotion(unittest.TestCase):
    def test_constant_speed_waypoint_walk(self):
        """A triggered pedestrian covers speed * time along the segment."""
        sim = DemoSimulation(seed=42, npc_count=0, participants=[ped()])
        sim.status = "running"
        for _ in range(20):  # 1.0 s at 1.2 m/s -> 1.2 m west
            sim.step()
        p = sim.participants[0]
        self.assertTrue(p.active)
        self.assertAlmostEqual(p.x, 12.0 - 1.2, places=2)
        self.assertAlmostEqual(p.y, 3.5, places=2)
        self.assertAlmostEqual(p.yaw, 180.0, places=1)

    def test_time_trigger_waits(self):
        sim = DemoSimulation(seed=42, npc_count=0, participants=[
            ped(trigger={"type": "time", "atSeconds": 5.0})])
        sim.status = "running"
        for _ in range(60):  # 3.0 s < 5.0 s
            sim.step()
        p = sim.participants[0]
        self.assertFalse(p.active)
        self.assertAlmostEqual(p.x, 12.0, places=3)
        for _ in range(60):  # 6.0 s total >= 5.0 s
            sim.step()
        self.assertTrue(p.active)
        self.assertLess(p.x, 12.0)

    def test_distance_trigger_waits_for_ego(self):
        # Pedestrian far ahead on the ego lane; ego drives toward it.
        sim = DemoSimulation(seed=42, npc_count=0, participants=[
            ped(pose={"x": 3.5, "y": -55.0, "yaw": 0.0},
                trajectory=[{"x": 3.5, "y": -55.0}, {"x": 3.5, "y": -40.0}],
                trigger={"type": "distance", "withinM": 5.0})])
        sim.status = "running"
        for _ in range(20):  # ego still > 5 m away
            sim.step()
        self.assertFalse(sim.participants[0].active)
        for _ in range(200):  # ego closes in
            sim.step()
        self.assertTrue(sim.participants[0].active)

    def test_manual_trigger_never_auto_activates(self):
        sim = DemoSimulation(seed=42, npc_count=0, participants=[
            ped(trigger={"type": "manual"})])
        sim.status = "running"
        for _ in range(200):  # 10 s
            sim.step()
        p = sim.participants[0]
        self.assertFalse(p.active)
        self.assertAlmostEqual(p.x, 12.0, places=3)

    def test_finish_stops_at_last_waypoint(self):
        sim = DemoSimulation(seed=42, npc_count=0, participants=[
            ped(speedMps=3.0,
                trajectory=[{"x": 12.0, "y": 3.5}, {"x": 9.0, "y": 3.5}])])
        sim.status = "running"
        for _ in range(100):  # 5 s, far beyond the 1 s walk
            sim.step()
        p = sim.participants[0]
        self.assertTrue(p.finished)
        self.assertAlmostEqual(p.x, 9.0, places=3)
        self.assertAlmostEqual(p.y, 3.5, places=3)

    def test_loop_restarts_trajectory(self):
        sim = DemoSimulation(seed=42, npc_count=0, participants=[
            ped(speedMps=3.0, loop=True,
                trajectory=[{"x": 12.0, "y": 3.5}, {"x": 9.0, "y": 3.5}])])
        sim.status = "running"
        for _ in range(30):  # 1.5 s: 1 s to finish, 0.5 s back toward start
            sim.step()
        p = sim.participants[0]
        self.assertFalse(p.finished)
        self.assertAlmostEqual(p.wp_index, 0)
        self.assertGreater(p.x, 9.0)

    def test_no_trajectory_stays_still(self):
        sim = DemoSimulation(seed=42, npc_count=0, participants=[
            ped(trajectory=[])])
        sim.status = "running"
        for _ in range(100):
            sim.step()
        p = sim.participants[0]
        self.assertTrue(p.active)
        self.assertFalse(p.finished)
        self.assertAlmostEqual(p.x, 12.0, places=3)

    def test_snapshot_includes_participants(self):
        sim = DemoSimulation(seed=42, npc_count=0, participants=[ped(), bike()])
        sim.status = "running"
        snap = sim.snapshot()
        self.assertIn("participants", snap)
        self.assertEqual(len(snap["participants"]), 2)
        first = snap["participants"][0]
        self.assertEqual(first["kind"], "pedestrian")
        self.assertEqual(first["triggerType"], "none")
        self.assertIn("waypointIndex", first)
        self.assertIn("finished", first)

    def test_determinism_with_participants(self):
        def run_hash():
            sim = DemoSimulation(seed=42, npc_count=0, participants=[ped(), bike()])
            sim.status = "running"
            for _ in range(100):
                sim.step()
            return sim.state_hash()
        self.assertEqual(run_hash(), run_hash())

    def test_no_participants_hash_unchanged(self):
        """A participant-free run hashes exactly like a pre-P09 run:
        same seed, same steps, same hash with and without the feature."""
        def run_hash(participants):
            sim = DemoSimulation(seed=42, npc_count=0, participants=participants)
            sim.status = "running"
            for _ in range(100):
                sim.step()
            return sim.state_hash()
        self.assertEqual(run_hash([]), run_hash(None))

    def test_pedestrian_collision_reuses_sat(self):
        # Pedestrian standing on the ego lane; ego drives north into it.
        sim = DemoSimulation(seed=42, npc_count=0, participants=[
            ped(pose={"x": 3.5, "y": -60.0, "yaw": 0.0}, trajectory=[],
                trigger={"type": "none"})])
        sim.status = "running"
        for _ in range(200):  # 10 s
            sim.step()
        self.assertGreaterEqual(sim.collisions, 1)
        kinds = [e["type"] for e in sim.events]
        self.assertIn("collision", kinds)


class TestParticipantValidation(unittest.TestCase):
    def test_valid_config_passes(self):
        self.assertEqual(validate_participant_configs([ped(), bike()]), [])

    def test_vehicle_kind_rejected_by_run_start_not_here(self):
        # validate_participant_configs only checks the model layer;
        # the 'vehicle' rejection lives in EngineManager.start_run.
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
        env["PYTHONPATH"] = os.path.dirname(os.path.abspath(__file__))
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(__file__)),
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

    def setUp(self):
        try:
            http("POST", "/api/v1/engine/run/stop", {})
        except Exception:
            pass

    def _start(self, participants):
        return http("POST", "/api/v1/engine/run/start",
                    {"npcCount": 0, "seed": 42, "participants": participants})

    def test_run_with_participants_moves(self):
        status, body = self._start([ped(), bike()])
        self.assertEqual(status, 200, body)
        time.sleep(0.6)
        status, body = http("GET", "/api/v1/engine/run/state")
        self.assertEqual(status, 200, body)
        snap = body["data"]
        self.assertIn("participants", snap)
        self.assertEqual(len(snap["participants"]), 2)
        ped_state = snap["participants"][0]
        self.assertTrue(ped_state["active"])
        self.assertLess(ped_state["x"], 12.0)

    def test_run_start_rejects_vehicle_kind(self):
        status, body = self._start([ped(kind="vehicle")])
        self.assertEqual(status, 400, body)

    def test_run_start_rejects_pedestrian_speed(self):
        status, body = self._start([ped(speedMps=5.0)])
        self.assertEqual(status, 400, body)

    def test_run_start_rejects_bad_trigger(self):
        status, body = self._start([ped(trigger={"type": "voice"})])
        self.assertEqual(status, 400, body)

    def test_run_start_rejects_too_many(self):
        many = [ped(pid=f"ped-{i}") for i in range(33)]
        status, body = self._start(many)
        self.assertEqual(status, 400, body)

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
