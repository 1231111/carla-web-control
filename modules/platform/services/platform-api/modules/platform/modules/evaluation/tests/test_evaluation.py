"""P17 evaluation tests — stdlib only (unittest + urllib).

Run from modules/platform/services/platform-api:
    ../../.venv/bin/python -m unittest test_evaluation -v

Covered (P17 gate: metrics / rules / results):
- Pure engine: TTC replication (same math as DemoSimulation._update_ttc),
  safety from last frame + history fallback, control smoothness (steer
  rate / jerk / max accel), dynamics yaw-gain ratio + braking-distance
  ratio, trajectory completion, sim rate, completeness check, verdict
  precedence (failed > incomplete > passed), the missing-data iron rule
  (missing/incomplete required -> verdict incomplete, never a pass),
  truncated replay -> replay-derived metrics inconclusive, live-mismatch
  -> scan metrics missing
- Store: JsonFileEvaluationStore save/load/list/delete, corrupt files
  skipped in list and rejected on load
- HTTP + real uvicorn (127.0.0.1:8143, temp dirs for scenarios /
  management / replays / evaluations): metrics CRUD + versioning (PUT
  creates v2, v1 retained), rules CRUD + versioning, a real Demo run to
  COMPLETED auto-evaluates once, manual re-evaluation creates a new
  record, non-terminal 409 / unknown run 404 / unknown rule version 400,
  task evaluation summary via a submitted task, deleting the replay
  archive makes a re-evaluation incomplete (iron rule, live), unknown
  required ids are dropped with a note

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11,
8128 scenario_persistence, 8130 run_control, 8134 realtime_monitoring,
8138 replay, 8141 management, 8143 evaluation.
"""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_evaluation.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import asyncio
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(_LEGACY_FILE)))

import app.main as main_module  # noqa: E402
from app.evaluation import (  # noqa: E402
    DEFAULT_METRICS, DEFAULT_RULE_METRICS, DEFAULT_RULE_REQUIRED,
    check_completeness, compute_control, compute_dynamics,
    compute_safety, compute_sim_rate, compute_trajectory, evaluate, judge,
)
from app.evaluation_store import JsonFileEvaluationStore  # noqa: E402
from native_run_test_fixture import save_native_replay

TEST_PORT = int(os.environ.get("AW_HIL_TEST_EVALUATION_PORT", "8143"))
BASE = f"http://127.0.0.1:{TEST_PORT}"
SEED_SCENARIO = "8816be46-c978-52d7-9afa-9a48a9d7f58a"  # City Intersection Cruise


def http(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def frame(fid, t, ego_x=0.0, ego_y=0.0, ego_yaw=0.0, speed=0.0,
          steer=0.0, accel=0.0, brake=0.0, npcs=None, participants=None,
          collisions=0, near_misses=0, friction=0.8):
    return {
        "frameId": fid, "simTime": t,
        "ego": {"x": ego_x, "y": ego_y, "yaw": ego_yaw, "speed": speed,
                "steer": steer, "throttle": 0.0, "brake": brake,
                "gear": 1, "accel": accel},
        "npcs": npcs or [], "participants": participants or [],
        "trafficLight": {"phase": "green", "timeInPhase": 0.0},
        "collisions": collisions, "nearMisses": near_misses,
        "environment": {"weather": "clear", "friction": friction,
                        "timeOfDay": "day", "rain": 0.0, "fog": 0.0,
                        "snow": 0.0, "roadState": "dry",
                        "clockTime": None, "lighting": "day"},
    }


def npc(nid, x, y, yaw=0.0, speed=0.0):
    return {"id": nid, "type": "sedan", "x": x, "y": y, "yaw": yaw,
            "speed": speed, "length": 4.62, "width": 1.86, "color": "red"}


def sources_for(frames, history=None, replay=None, live_matches=True,
                scan=None, step=None, latency=None, node=None,
                model="bicycle", params=None):
    return {
        "runId": "run-1", "recordId": "rec-1", "history": history,
        "liveRecord": None, "replay": replay, "liveMatches": live_matches,
        "scan": scan, "stepStats": step, "latencyStats": latency,
        "nodeInfo": node, "dynamicsModel": model, "dynamicsParams": params,
    }


def clean_run_frames(n=40, duration=2.0):
    """A clean cruise: ego accelerates 0 -> 8 m/s, one slower NPC far ahead."""
    frames = []
    dt = duration / n
    for i in range(1, n + 1):
        t = round(i * dt, 3)
        speed = min(8.0, i * dt * 4.0)
        frames.append(frame(
            i, t, ego_x=round(speed * t / 2, 3), ego_y=0.0, ego_yaw=0.0,
            speed=round(speed, 3), steer=0.0, accel=0.0,
            npcs=[npc("npc-1", 50.0 + 5.0 * t, 0.0, yaw=0.0, speed=5.0)],
            collisions=0, near_misses=0))
    return frames


def metric_defs():
    return {m["id"]: dict(m, version=1) for m in DEFAULT_METRICS}


def required_rule(metrics=None, required=None):
    return {"id": "rule-1", "version": "v1",
            "metrics": metrics if metrics is not None else list(DEFAULT_RULE_METRICS),
            "required": required if required is not None else list(DEFAULT_RULE_REQUIRED)}


# ---------------------------------------------------------------------------
# Pure engine
# ---------------------------------------------------------------------------

class TestTtcComputation(unittest.TestCase):
    def test_closing_npc_ttc(self):
        frames = [frame(1, 0.05, speed=10.0,
                        npcs=[npc("n1", 20.0, 0.0, yaw=0.0, speed=5.0)])]
        out = compute_safety(frames, None)
        self.assertEqual(out["safety.min_ttc"][0], 4.0)
        self.assertEqual(out["safety.min_nearest_distance"][0], 20.0)

    def test_receding_npc_has_no_ttc(self):
        frames = [frame(1, 0.05, speed=5.0,
                        npcs=[npc("n1", 20.0, 0.0, yaw=0.0, speed=15.0)])]
        out = compute_safety(frames, None)
        self.assertIsNone(out["safety.min_ttc"][0])
        self.assertEqual(out["safety.min_ttc"][1], "incomplete")
        self.assertEqual(out["safety.min_nearest_distance"][0], 20.0)

    def test_no_npcs(self):
        frames = [frame(1, 0.05, speed=8.0)]
        out = compute_safety(frames, None)
        self.assertIsNone(out["safety.min_ttc"][0])
        self.assertIsNone(out["safety.min_nearest_distance"][0])


class TestSafetyComputation(unittest.TestCase):
    def test_last_frame_counts(self):
        frames = [frame(1, 0.05, collisions=0, near_misses=0),
                  frame(2, 0.10, collisions=2, near_misses=1)]
        out = compute_safety(frames, None)
        self.assertEqual(out["safety.collisions"][0], 2)
        self.assertEqual(out["safety.near_misses"][0], 1)

    def test_history_fallback_without_replay(self):
        out = compute_safety([], {"collisions": 1, "nearMisses": 0})
        self.assertEqual(out["safety.collisions"][0], 1)
        self.assertEqual(out["safety.collisions"][1], "complete")
        self.assertIn("Run 历史", out["safety.collisions"][2])

    def test_nothing_at_all_is_missing(self):
        out = compute_safety([], None)
        self.assertIsNone(out["safety.collisions"][0])
        self.assertEqual(out["safety.collisions"][1], "missing")


class TestControlComputation(unittest.TestCase):
    def test_jerk_and_max_accel(self):
        # accel ramps 0 -> 2.0 in 0.1 steps at dt 0.05: jerk = 2.0 const.
        frames = [frame(i + 1, round((i + 1) * 0.05, 3),
                        accel=round(i * 0.1, 3)) for i in range(21)]
        out = compute_control(frames)
        self.assertAlmostEqual(out["control.accel_smoothness"][0], 2.0, places=2)
        self.assertAlmostEqual(out["control.max_accel"][0], 2.0, places=2)
        self.assertAlmostEqual(out["control.steer_smoothness"][0], 0.0, places=2)

    def test_peak_deceleration_at_first_valid_sample_counts_towards_max_accel(self):
        metric = metric_defs()["control.max_accel"]
        for samples in ((-7.,), (-7., 0., 2.), (None, -7., -1.)):
            with self.subTest(samples=samples):
                frames = [frame(i, i * .05, accel=a) for i, a in enumerate(samples, 1)]
                value, status, _ = compute_control(frames)["control.max_accel"]
                self.assertEqual((value, status), (7., "complete"))
                self.assertFalse(judge(value, metric["threshold"], metric["rule"]))

    def test_steer_rate_uses_road_wheel_angle(self):
        # steer_norm ramps 0 -> 0.5 over 1 s: 0.5 * 0.55 rad/s = 15.75 deg/s.
        frames = [frame(i + 1, round((i + 1) * 0.05, 3),
                        steer=round(i * 0.025, 4)) for i in range(21)]
        out = compute_control(frames)
        expected = 0.5 * 0.55 * 180.0 / math.pi
        self.assertAlmostEqual(out["control.steer_smoothness"][0],
                               expected, places=1)

    def test_too_few_frames_is_incomplete(self):
        out = compute_control([frame(1, 0.05, accel=1.0)])
        self.assertIsNone(out["control.accel_smoothness"][0])
        self.assertEqual(out["control.accel_smoothness"][1], "incomplete")


class TestDynamicsComputation(unittest.TestCase):
    def _theory_gain(self, vx, mass=1500.0, wheelbase=2.8, lf=1.2, lr=1.6,
                     cf=80000.0, cr=80000.0):
        w = mass * 9.81
        wf, wr = w * lr / wheelbase, w * lf / wheelbase
        k_us = wf / cf - wr / cr
        return (vx / wheelbase) / (1.0 + k_us * vx * vx / (9.81 * wheelbase))

    def test_yaw_gain_ratio_near_one_for_matching_yaw_rate(self):
        # Constant speed 8, constant steer 0.2, yaw rate = theory * steer.
        steer_rad = 0.2 * 0.55
        yaw_rate_deg = math.degrees(self._theory_gain(8.0) * steer_rad)
        frames = []
        for i in range(21):
            t = round((i + 1) * 0.05, 3)
            frames.append(frame(i + 1, t, ego_yaw=round(i * yaw_rate_deg * 0.05, 4),
                                speed=8.0, steer=0.2))
        out = compute_dynamics(frames, None, "bicycle")
        value, status, _ = out["dynamics.yaw_gain_ratio"]
        self.assertEqual(status, "complete")
        self.assertAlmostEqual(value, 1.0, places=2)

    def test_kinematic_model_has_no_yaw_gain(self):
        frames = clean_run_frames()
        out = compute_dynamics(frames, None, "kinematic")
        self.assertIsNone(out["dynamics.yaw_gain_ratio"][0])
        self.assertEqual(out["dynamics.yaw_gain_ratio"][1], "incomplete")

    def test_braking_distance_ratio(self):
        # 8 -> 0 m/s in 1 s at brake 1.0, mu 0.8: ~4 m vs theory 5.10 m.
        frames = []
        for i in range(21):
            t = round((i + 1) * 0.05, 3)
            speed = max(0.0, 8.0 - i * 0.4)
            frames.append(frame(i + 1, t, speed=round(speed, 3), brake=1.0))
        out = compute_dynamics(frames, None, "bicycle")
        value, status, _ = out["dynamics.braking_distance"]
        self.assertEqual(status, "complete")
        theory = 8.0 ** 2 / (2.0 * 0.8 * 9.81 * 0.8)
        self.assertAlmostEqual(value, 3.99 / theory, places=2)

    def test_no_braking_segment_is_incomplete(self):
        out = compute_dynamics(clean_run_frames(), None, "bicycle")
        self.assertIsNone(out["dynamics.braking_distance"][0])
        self.assertEqual(out["dynamics.braking_distance"][1], "incomplete")


class TestTrajectoryAndRate(unittest.TestCase):
    def test_participants_finished_ratio(self):
        frames = [
            frame(1, 0.05, participants=[
                {"id": "p1", "kind": "pedestrian", "active": True,
                 "finished": False}]),
            frame(2, 0.10, participants=[
                {"id": "p1", "kind": "pedestrian", "active": True,
                 "finished": True},
                {"id": "p2", "kind": "cyclist", "active": True,
                 "finished": False}]),
        ]
        out = compute_trajectory(frames)
        self.assertEqual(out["trajectory.participants_finished_ratio"][0], 0.5)

    def test_no_triggered_participants_is_incomplete(self):
        out = compute_trajectory([frame(1, 0.05)])
        self.assertIsNone(out["trajectory.participants_finished_ratio"][0])
        self.assertEqual(
            out["trajectory.participants_finished_ratio"][1], "incomplete")

    def test_sim_rate_is_frames_over_duration(self):
        frames = clean_run_frames(40, 2.0)
        out = compute_sim_rate(frames, None)
        self.assertAlmostEqual(out["execution.sim_rate_hz"][0], 20.0, places=2)

    def test_sim_rate_history_fallback(self):
        out = compute_sim_rate([], {"frames": 40, "simulationTime": 2.0})
        self.assertEqual(out["execution.sim_rate_hz"][0], 20.0)


class TestJudge(unittest.TestCase):
    def test_rules(self):
        self.assertTrue(judge(0, 0, "eq"))
        self.assertFalse(judge(1, 0, "eq"))
        self.assertTrue(judge(1.5, 2.0, "le"))
        self.assertTrue(judge(2.5, 2.0, "ge"))
        self.assertTrue(judge(1.04, 0.05, "abs_dev_le"))
        self.assertFalse(judge(1.06, 0.05, "abs_dev_le"))
        self.assertIsNone(judge(None, 1.0, "le"))
        self.assertIsNone(judge(1.0, 1.0, "bogus"))


class TestVerdictAndCompleteness(unittest.TestCase):
    def _replay(self, frames, truncated=False, gaps=None, events=None):
        return {"runId": "run-1", "recordId": "rec-1", "frameCount": len(frames),
                "durationSec": frames[-1]["simTime"] if frames else 0,
                "truncated": truncated, "gaps": gaps or [],
                "events": events or [], "frames": frames}

    def test_clean_run_passes(self):
        frames = clean_run_frames()
        src = sources_for(
            frames, history={"frames": 40, "simulationTime": 2.0,
                             "collisions": 0, "nearMisses": 0, "bsmVutCount": 5},
            replay=self._replay(frames), live_matches=True,
            scan={"errorStats": {"lidarRange": {"rmse": 0.05, "count": 10},
                                 "radarRange": {"rmse": 0.1, "count": 5},
                                 "radarRadialVelocity": {"rmse": 0.2, "count": 5},
                                 "cameraBearingDeg": {"rmse": 0.5, "count": 5},
                                 "gnssPosition": {"rmse": 0.2, "count": 1},
                                 "imuAccel": {"rmse": 0.1, "count": 1},
                                 "ultrasonicRange": {"rmse": 0.05, "count": 1}},
                  "lidar": {"status": "ok", "points": [{"range": 1.0}]},
                  "radar": {"status": "ok", "detections": [{"range": 1.0}]},
                  "camera": {"status": "ok", "detections": [{"range": 1.0}]},
                  "gnss": {"status": "ok", "position": [0.0, 0.0]},
                  "imu": {"status": "ok", "accel": [0.0, 0.0]},
                  "ultrasonic": {"status": "ok", "distance": 1.0}},
            step={"count": 40, "meanMs": 0.5},
            latency={"count": 10, "meanMs": 1.0},
            node={"cpuCount": 4, "memTotalMB": 6000, "memAvailableMB": 3000,
                  "load1Min": 1.0})
        body = evaluate(metric_defs(), required_rule(), src)
        self.assertEqual(body["verdict"], "passed", body["counts"])
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["safety.collisions"]["result"], "passed")
        self.assertEqual(by_id["safety.min_ttc"]["result"], "passed")
        self.assertEqual(by_id["perception.lidar_range_rmse"]["result"], "passed")
        self.assertEqual(by_id["execution.bsm_vut_count"]["result"], "passed")
        self.assertEqual(body["completeness"]["frames"]["status"], "complete")
        self.assertEqual(body["completeness"]["bsm"]["status"], "complete")

    def test_required_failure_dominates(self):
        frames = clean_run_frames()
        frames[-1] = dict(frames[-1], collisions=1)
        src = sources_for(frames, history={"frames": 40, "simulationTime": 2.0,
                                            "collisions": 1, "nearMisses": 0,
                                            "bsmVutCount": 5},
                          replay=self._replay(frames), live_matches=False)
        body = evaluate(metric_defs(), required_rule(), src)
        self.assertEqual(body["verdict"], "failed")
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["safety.collisions"]["result"], "failed")

    def test_missing_data_never_defaults_to_pass(self):
        # No replay, no history, no live match: every required metric is
        # inconclusive -> verdict incomplete, never passed.
        src = sources_for([], live_matches=False)
        body = evaluate(metric_defs(), required_rule(), src)
        self.assertEqual(body["verdict"], "incomplete")
        self.assertEqual(body["counts"]["passed"], 0)
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["safety.min_ttc"]["dataStatus"], "missing")
        self.assertEqual(by_id["execution.sim_rate_hz"]["dataStatus"], "missing")

    def test_history_backs_collisions_without_replay(self):
        src = sources_for(
            [], history={"frames": 40, "simulationTime": 2.0,
                         "collisions": 0, "nearMisses": 0, "bsmVutCount": 5},
            live_matches=False)
        body = evaluate(metric_defs(), required_rule(), src)
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["safety.collisions"]["result"], "passed")
        self.assertEqual(by_id["execution.sim_rate_hz"]["result"], "passed")
        # But replay-derived required metrics are still inconclusive.
        self.assertEqual(body["verdict"], "incomplete")

    def test_truncated_replay_makes_replay_metrics_inconclusive(self):
        frames = clean_run_frames()
        src = sources_for(
            frames, history={"frames": 3600, "simulationTime": 180.0,
                             "collisions": 0, "nearMisses": 0, "bsmVutCount": 5},
            replay=self._replay(frames, truncated=True,
                                gaps=[{"fromFrameId": 41, "toFrameId": 3600}]),
            live_matches=False)
        body = evaluate(metric_defs(), required_rule(), src)
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["safety.min_ttc"]["result"], "inconclusive")
        self.assertEqual(by_id["safety.min_ttc"]["dataStatus"], "incomplete")
        self.assertEqual(by_id["safety.collisions"]["result"], "passed")
        self.assertEqual(body["verdict"], "incomplete")
        self.assertEqual(body["completeness"]["frames"]["status"], "incomplete")

    def test_live_mismatch_only_affects_live_metrics(self):
        frames = clean_run_frames()
        src = sources_for(
            frames, history={"frames": 40, "simulationTime": 2.0,
                             "collisions": 0, "nearMisses": 0, "bsmVutCount": 5},
            replay=self._replay(frames), live_matches=False)
        body = evaluate(metric_defs(), required_rule(), src)
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["perception.lidar_range_rmse"]["dataStatus"],
                         "missing")
        self.assertEqual(by_id["execution.step_time_mean_ms"]["dataStatus"],
                         "missing")
        # Scan metrics are optional: the verdict still passes.
        self.assertEqual(body["verdict"], "passed")

    def test_bsm_below_four_is_incomplete(self):
        src = sources_for(
            [], history={"frames": 40, "simulationTime": 2.0,
                         "collisions": 0, "nearMisses": 0, "bsmVutCount": 2},
            live_matches=False)
        body = evaluate(metric_defs(), required_rule(), src)
        self.assertEqual(body["completeness"]["bsm"]["status"], "incomplete")
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["execution.bsm_vut_count"]["result"], "failed")

    def test_partial_data_pass_is_inconclusive_unless_failed(self):
        # A value that would pass on partial data must not count as passed.
        frames = clean_run_frames()
        src = sources_for(
            frames, history={"frames": 40, "simulationTime": 2.0,
                             "collisions": 0, "nearMisses": 0, "bsmVutCount": 5},
            replay=self._replay(frames, truncated=True),
            live_matches=False)
        body = evaluate(metric_defs(), required_rule(), src)
        by_id = {m["metricId"]: m for m in body["metrics"]}
        self.assertEqual(by_id["control.max_accel"]["result"], "inconclusive")
        self.assertEqual(by_id["control.max_accel"]["value"], 0.0)


class TestTaskEvaluationVerdict(unittest.TestCase):
    """Task summary must consider every bound Run (P0 regression)."""

    def verdict(self, *verdicts):
        return main_module._task_evaluation_verdict(
            [{"verdict": v} for v in verdicts])

    def test_passed_plus_not_evaluated_is_incomplete(self):
        self.assertEqual(self.verdict("passed", "not_evaluated"),
                         "incomplete")

    def test_all_passed_is_passed(self):
        self.assertEqual(self.verdict("passed", "passed"), "passed")

    def test_any_failed_fails_task(self):
        self.assertEqual(self.verdict("passed", "failed"), "failed")
        self.assertEqual(self.verdict("failed", "not_evaluated"), "failed")

    def test_insufficient_evidence_is_incomplete(self):
        self.assertEqual(self.verdict("passed", "incomplete"),
                         "incomplete")
        self.assertEqual(self.verdict("incomplete", "not_evaluated"),
                         "incomplete")

    def test_nothing_evaluated(self):
        self.assertEqual(self.verdict("not_evaluated", "not_evaluated"),
                         "not_evaluated")
        self.assertEqual(self.verdict(), "not_evaluated")


class TestEvaluationStore(unittest.TestCase):
    def test_save_load_list_delete(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileEvaluationStore(d)
            rec = {"id": "m1", "metricId": "safety.collisions", "version": 1}
            store.save("metrics", rec)
            self.assertEqual(store.load("metrics", "m1"), rec)
            self.assertEqual(len(store.list("metrics")), 1)
            self.assertTrue(store.delete("metrics", "m1"))
            self.assertFalse(store.delete("metrics", "m1"))
            with self.assertRaises(FileNotFoundError):
                store.load("metrics", "m1")

    def test_corrupt_file_skipped_in_list_rejected_on_load(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileEvaluationStore(d)
            store.save("evaluations", {"id": "e1", "verdict": "passed"})
            bad = os.path.join(d, "evaluations", "bad.json")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            self.assertEqual([r["id"] for r in store.list("evaluations")], ["e1"])
            with self.assertRaises(ValueError):
                store.load("evaluations", "bad")


# ---------------------------------------------------------------------------
# HTTP end-to-end (real uvicorn)
# ---------------------------------------------------------------------------

class TestHttpEvaluation(unittest.TestCase):
    saved_run_id = None
    scen_dir = mgmt_dir = replay_dir = eval_dir = proc = None
    project_id = version_id = None

    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(cls._cleanup_server)
        with socket.socket() as port_check:
            port_check.bind(("127.0.0.1", TEST_PORT))
        cls.scen_dir = tempfile.TemporaryDirectory()
        cls.mgmt_dir = tempfile.TemporaryDirectory()
        cls.replay_dir = tempfile.TemporaryDirectory()
        cls.eval_dir = tempfile.TemporaryDirectory()
        cls.saved_run_id = save_native_replay(cls.replay_dir.name, scenario_id=SEED_SCENARIO)["runId"]
        env = dict(os.environ,
                   AW_HIL_SCENARIO_DIR=cls.scen_dir.name,
                   AW_HIL_MANAGEMENT_DIR=cls.mgmt_dir.name,
                   AW_HIL_REPLAY_DIR=cls.replay_dir.name,
                   AW_HIL_EVALUATION_DIR=cls.eval_dir.name)
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--port", str(TEST_PORT), "--host", "127.0.0.1"],
            cwd=os.path.dirname(os.path.abspath(_LEGACY_FILE)),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 30
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                raise RuntimeError(f"evaluation test server could not bind 127.0.0.1:{TEST_PORT}")
            try:
                code, _ = http("GET", "/health")
                if code == 200:
                    break
            except OSError:
                pass
            time.sleep(0.3)
        else:
            raise RuntimeError("test server did not start")
        code, proj = http("POST", "/api/v1/projects",
                          {"code": "proj-eval", "name": "Eval Project"})
        assert code == 200, proj
        cls.project_id = proj["data"]["id"]
        code, sc = http("GET", f"/api/v1/scenarios/{SEED_SCENARIO}")
        assert code == 200, sc
        cls.version_id = sc["data"]["currentVersionId"]
        assert cls.version_id, sc["data"]

    @classmethod
    def _cleanup_server(cls):
        if cls.proc is not None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        for d in (cls.scen_dir, cls.mgmt_dir, cls.replay_dir, cls.eval_dir):
            if d is not None:
                d.cleanup()

    # -- helpers ---------------------------------------------------------
    def _save_replay(self):
        return save_native_replay(self.replay_dir.name, scenario_id=SEED_SCENARIO,
                                  version_id=self.version_id)["runId"]


    # -- metrics ---------------------------------------------------------
    def test_metrics_list_and_versioning(self):
        code, lst = http("GET", "/api/v1/metrics")
        self.assertEqual(code, 200, lst)
        self.assertEqual(len(lst["data"]["metrics"]), 29)
        ids = {m["id"] for m in lst["data"]["metrics"]}
        self.assertIn("safety.collisions", ids)
        self.assertIn("dynamics.yaw_gain_ratio", ids)
        code, created = http("POST", "/api/v1/metrics",
                             {"id": "custom.smoke", "category": "execution",
                              "name": "冒烟指标", "type": "number",
                              "description": "测试用", "dataSource": "测试",
                              "formula": "1", "unit": "个", "threshold": 1,
                              "rule": "le"})
        self.assertEqual(code, 200, created)
        self.assertEqual(created["data"]["version"], 1)
        code, dup = http("POST", "/api/v1/metrics",
                         {"id": "custom.smoke", "category": "execution",
                          "name": "重复", "type": "number", "threshold": 1,
                          "rule": "le"})
        self.assertEqual(code, 400, dup)
        code, bad = http("POST", "/api/v1/metrics",
                         {"id": "custom.bad", "category": "execution",
                          "name": "坏规则", "type": "number", "threshold": 1,
                          "rule": "bogus"})
        self.assertEqual(code, 400, bad)
        code, v2 = http("PUT", "/api/v1/metrics/custom.smoke",
                        {"threshold": 2})
        self.assertEqual(code, 200, v2)
        self.assertEqual(v2["data"]["version"], 2)
        self.assertEqual(v2["data"]["threshold"], 2)
        code, v1 = http("GET", "/api/v1/metrics/custom.smoke?version=1")
        self.assertEqual(code, 200, v1)
        self.assertEqual(v1["data"]["threshold"], 1)
        code, nochg = http("PUT", "/api/v1/metrics/custom.smoke",
                           {"threshold": 2})
        self.assertEqual(code, 400, nochg)
        code, missing = http("GET", "/api/v1/metrics/no.such.metric")
        self.assertEqual(code, 404, missing)

    # -- rules -----------------------------------------------------------
    def test_rules_create_and_versioning(self):
        code, bad = http("POST", "/api/v1/evaluation-rules",
                         {"metrics": ["no.such.metric"], "required": []})
        self.assertEqual(code, 400, bad)
        code, bad2 = http("POST", "/api/v1/evaluation-rules",
                          {"metrics": ["safety.collisions"],
                           "required": ["safety.min_ttc"]})
        self.assertEqual(code, 400, bad2)
        code, rule = http("POST", "/api/v1/evaluation-rules",
                          {"metrics": ["safety.collisions",
                                       "safety.near_misses"],
                           "required": ["safety.collisions"],
                           "note": "冒烟规则"})
        self.assertEqual(code, 200, rule)
        self.assertEqual(rule["data"]["version"], "v2")
        code, got = http("GET", f"/api/v1/evaluation-rules/{rule['data']['id']}")
        self.assertEqual(code, 200, got)
        code, lst = http("GET", "/api/v1/evaluation-rules")
        self.assertEqual(code, 200, lst)
        self.assertGreaterEqual(len(lst["data"]["evaluationRules"]), 2)
        code, missing = http("GET", "/api/v1/evaluation-rules/nope")
        self.assertEqual(code, 404, missing)

    # -- evaluate a real run ---------------------------------------------
    def test_recovered_native_run_auto_evaluates_and_manual_reevaluates(self):
        run_id = self.saved_run_id
        code, lst = http("GET", f"/api/v1/evaluations?runId={run_id}")
        self.assertEqual(code, 200, lst)
        self.assertGreaterEqual(len(lst["data"]["evaluations"]), 1,
                                "终态 Run 应自动测评一次")
        auto = lst["data"]["evaluations"][0]
        self.assertEqual(auto["ruleVersion"], "v1")
        self.assertIn(auto["verdict"], ("passed", "failed", "incomplete"))
        self.assertEqual(sum(auto["counts"].values()), 29)
        by_id = {m["metricId"]: m for m in auto["metrics"]}
        self.assertEqual(auto["verdict"], "incomplete")
        self.assertIsNone(by_id["safety.collisions"]["value"])
        self.assertEqual(by_id["safety.collisions"]["result"], "inconclusive")
        self.assertEqual(by_id["execution.sim_rate_hz"]["result"], "passed")
        self.assertAlmostEqual(by_id["execution.sim_rate_hz"]["value"], 20.0, delta=1.0)
        self.assertEqual(by_id["perception.lidar_range_rmse"]["dataStatus"], "missing")
        self.assertIsNone(by_id["perception.lidar_range_rmse"]["value"])
        # Manual re-evaluation creates a NEW record, never overwrites.
        code, manual = http("POST", f"/api/v1/runs/{run_id}/evaluate", {})
        self.assertEqual(code, 200, manual)
        self.assertNotEqual(manual["data"]["id"], auto["id"])
        self.assertEqual(manual["data"]["runId"], run_id)
        code, got = http("GET", f"/api/v1/evaluations/{manual['data']['id']}")
        self.assertEqual(code, 200, got)
        code, lst2 = http("GET", f"/api/v1/evaluations?runId={run_id}")
        self.assertGreaterEqual(len(lst2["data"]["evaluations"]), 2)

    def test_evaluate_nonterminal_409_unknown_404_bad_rule_400(self):
        code, res = http("POST", "/api/v1/runs/does-not-exist/evaluate", {})
        self.assertEqual(code, 404, res)
        live = {"state": "RUNNING", "runId": "native-eval-live", "executionTarget": "carla-gateway"}
        with patch.object(main_module.manager, "run_record", live), patch.object(main_module, "_require_perm"):
            with self.assertRaises(main_module.HTTPException) as error:
                asyncio.run(main_module.evaluate_run_endpoint(None, live["runId"], main_module.EvaluateRequest()))
        self.assertEqual(error.exception.status_code, 409)
        run_id = self._save_replay()
        code, res = http("POST", f"/api/v1/runs/{run_id}/evaluate",
                         {"ruleVersion": "v999"})
        self.assertEqual(code, 400, res)
        code, res = http("POST", f"/api/v1/runs/{run_id}/evaluate",
                         {"required": ["safety.collisions", "nope.metric"]})
        self.assertEqual(code, 200, res)
        self.assertTrue(any("nope.metric" in note for note in res["data"]["configNotes"]))

    def test_missing_replay_makes_reevaluation_incomplete(self):
        history = {"runId": "native-eval-no-replay", "runRecordId": "native-eval-record",
                   "runState": "STOPPED", "executionTarget": "carla-gateway"}
        with patch.object(main_module, "run_history", [history]), \
             patch.object(main_module, "_require_perm", return_value={"id": "fixture"}), \
             patch.object(main_module, "evaluations", {}), patch.object(main_module, "_eval_persist"), \
             patch.object(main_module, "_audit"):
            manual = asyncio.run(main_module.evaluate_run_endpoint(None, history["runId"], main_module.EvaluateRequest()))
        self.assertEqual(manual["data"]["verdict"], "incomplete")
        by_id = {metric["metricId"]: metric for metric in manual["data"]["metrics"]}
        self.assertEqual(by_id["safety.min_ttc"]["dataStatus"], "missing")
        self.assertEqual(by_id["safety.min_ttc"]["result"], "inconclusive")
        self.assertEqual(by_id["safety.collisions"]["result"], "inconclusive")
        self.assertEqual(manual["data"]["completeness"]["frames"]["status"], "missing")

    # -- task summary ------------------------------------------------------
    def test_task_evaluation_summary(self):
        run_id = self._save_replay()
        code, evaluated = http("POST", f"/api/v1/runs/{run_id}/evaluate", {})
        self.assertEqual(code, 200, evaluated)
        task = {"id": "native-task", "runIds": [run_id], "status": "submitted"}
        with patch.dict(main_module.test_tasks, {task["id"]: task}), \
             patch.dict(main_module.evaluations, {evaluated["data"]["id"]: evaluated["data"]}):
            summary = asyncio.run(main_module.get_task_evaluation(task["id"]))
        data = summary["data"]
        self.assertEqual(data["evaluatedRuns"], 1)
        self.assertEqual(data["totalRuns"], 1)
        self.assertEqual(data["verdict"], "incomplete")
        self.assertEqual(data["runs"][0]["runId"], run_id)
        self.assertEqual(data["runs"][0]["verdict"], "incomplete")


if __name__ == "__main__":
    unittest.main()
