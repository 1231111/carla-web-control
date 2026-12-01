"""P15 replay tests — stdlib only (unittest + urllib).

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_replay -v

Covered (P15 gate: timeline / sync / integrity):
- In-process (pure functions + store + recorder): _frame_from_snapshot
  trims a Demo snapshot (and tolerates a CARLA-shaped snapshot without
  participants); _compute_replay_gaps finds missing-frame ranges and
  returns [] for consecutive frames; JsonFileReplayStore save/load/list/
  delete, corrupt files are rejected on load and skipped in list;
  the EngineManager recorder samples one frame per step, truncates at
  MAX_REPLAY_FRAMES with the truncated flag, and _archive_replay writes
  the record (frames + events + gaps) and is a no-op without a recorder
- HTTP + real uvicorn (127.0.0.1:8138, AW_HIL_SCENARIO_DIR/AW_HIL_REPLAY_DIR
  = tempdirs): a COMPLETED run is archived and listed with frameCount /
  terminalState / integrity; GET /replays/{runId} returns paged frames
  (default page, fromFrame/toFrame, 400 on out-of-range / too-large page,
  404 on unknown id); a corrupt record file is rejected with 400 and
  skipped in the list; DELETE removes only the record file; a STOPPED
  run is archived; a never-started (READY) run is not archived

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11,
8128 scenario_persistence, 8130 run_control, 8134 realtime_monitoring,
8138 replay.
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

import app.main as main_module  # noqa: E402
from app.main import (  # noqa: E402
    MAX_REPLAY_FRAMES, EngineManager, _compute_replay_gaps,
    _frame_from_snapshot,
)
from app.replay_store import JsonFileReplayStore  # noqa: E402

TEST_PORT = 8138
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


def _status():
    status, body = http("GET", "/api/v1/engine/status")
    assert status == 200, body
    return body["data"]


def _wait_run_state(want: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = _status().get("runRecord") or {}
        if last.get("state") == want:
            return last
        time.sleep(0.2)
    raise AssertionError(f"run did not reach {want} in {timeout}s (last={last})")


def _stop_quietly():
    try:
        http("POST", "/api/v1/engine/run/stop")
    except Exception:
        pass


def _demo_snapshot(frame_id: int = 1, sim_time: float = 0.05) -> dict:
    return {
        "runId": "run-stub", "status": "running", "frameId": frame_id,
        "simulationTime": sim_time, "timeScale": 1.0,
        "ego": {"x": 1.0, "y": 2.0, "yaw": 0.5, "speed": 6.5, "steer": 0.1,
                "throttle": 0.4, "brake": 0.0, "gear": "D", "accel": 0.8},
        "npcs": [{"id": "npc-1", "type": "sedan", "x": 10.0, "y": 2.0,
                  "yaw": 0.1, "speed": 5.0, "length": 4.4, "width": 1.9,
                  "color": "#ff0000"}],
        "participants": [{"id": "p-1", "kind": "pedestrian", "model": "walk",
                          "x": 3.0, "y": 4.0, "yaw": 90.0, "speed": 1.2,
                          "behavior": "walk", "active": True, "finished": False,
                          "waypointIndex": 1, "triggerType": "auto"}],
        "trafficLight": {"phase": "EW_GREEN", "timeInPhase": 3.2},
        "ttc": 4.2, "nearestNpcDistance": 6.6, "collisions": 0,
        "nearMisses": 1,
        "events": [{"id": "ev-1", "time": 2.0, "frame": 40,
                    "type": "near_miss", "message": "near miss"}],
        "environment": {"weather": "clear", "friction": 0.8,
                        "timeOfDay": "day", "rain": 0, "fog": 0},
        "controlMode": "Autonomous", "velocityLimit": 15.0,
        "emergency": False, "bsmCount": 12,
        "algorithm": {"name": "demo", "status": "running"},
        "sensors": {"camera": "ok", "lidar": "ok", "radar": "ok"},
    }


# ---------------------------------------------------------------------------
# In-process: pure functions
# ---------------------------------------------------------------------------

class TestFrameFromSnapshot(unittest.TestCase):
    def test_demo_snapshot_trimmed_to_frame(self):
        frame = _frame_from_snapshot(_demo_snapshot(frame_id=7, sim_time=0.35))
        self.assertEqual(frame["frameId"], 7)
        self.assertEqual(frame["simTime"], 0.35)
        self.assertEqual(frame["ego"]["speed"], 6.5)
        self.assertEqual(frame["ego"]["accel"], 0.8)
        self.assertEqual(len(frame["npcs"]), 1)
        self.assertEqual(frame["npcs"][0]["id"], "npc-1")
        self.assertEqual(len(frame["participants"]), 1)
        self.assertEqual(frame["participants"][0]["kind"], "pedestrian")
        self.assertEqual(frame["trafficLight"]["phase"], "EW_GREEN")
        self.assertEqual(frame["environment"]["friction"], 0.8)
        # Snapshot-only fields must not leak into the frame.
        self.assertNotIn("events", frame)
        self.assertNotIn("algorithm", frame)
        self.assertNotIn("sensors", frame)
        self.assertNotIn("bsmCount", frame)
        self.assertNotIn("ttc", frame)

    def test_carla_shaped_snapshot_without_participants(self):
        snap = _demo_snapshot()
        del snap["participants"]
        frame = _frame_from_snapshot(snap)
        self.assertEqual(frame["participants"], [])
        self.assertEqual(frame["ego"]["x"], 1.0)

    def test_missing_fields_do_not_crash(self):
        frame = _frame_from_snapshot({})
        self.assertIsNone(frame["frameId"])
        self.assertEqual(frame["npcs"], [])
        self.assertEqual(frame["participants"], [])
        self.assertEqual(frame["ego"]["speed"], None)


class TestComputeReplayGaps(unittest.TestCase):
    def _frames(self, ids):
        return [{"frameId": i, "simTime": i * 0.05} for i in ids]

    def test_consecutive_frames_no_gaps(self):
        self.assertEqual(_compute_replay_gaps(self._frames([1, 2, 3, 4])), [])

    def test_single_gap(self):
        gaps = _compute_replay_gaps(self._frames([1, 2, 5, 6]))
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["fromFrameId"], 3)
        self.assertEqual(gaps[0]["toFrameId"], 4)
        self.assertEqual(gaps[0]["fromSimTime"], 0.1)
        self.assertEqual(gaps[0]["toSimTime"], 0.25)

    def test_multiple_gaps(self):
        gaps = _compute_replay_gaps(self._frames([1, 4, 5, 9]))
        self.assertEqual([g["fromFrameId"] for g in gaps], [2, 6])
        self.assertEqual([g["toFrameId"] for g in gaps], [3, 8])

    def test_empty_and_single_frame(self):
        self.assertEqual(_compute_replay_gaps([]), [])
        self.assertEqual(_compute_replay_gaps(self._frames([3])), [])


# ---------------------------------------------------------------------------
# In-process: replay store
# ---------------------------------------------------------------------------

class TestReplayStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="awhil-replay-store-")
        self.store = JsonFileReplayStore(self.tmp)

    def _record(self, run_id="run-a"):
        return {
            "formatVersion": 1, "runId": run_id, "recordId": "rec-1",
            "scenarioId": "sc-1", "scenarioName": "Urban Intersection",
            "version": "v2", "snapshotHash": "x" * 64, "engine": "demo",
            "terminalState": "COMPLETED", "terminalReason": "done",
            "sampleRateHz": 20.0, "frameCount": 2, "durationSec": 0.1,
            "truncated": False, "gaps": [],
            "events": [], "frames": [_frame_from_snapshot(_demo_snapshot())],
            "createdAt": "2026-12-01T00:00:00Z",
        }

    def test_save_load_roundtrip(self):
        self.store.save(self._record())
        loaded = self.store.load("run-a")
        self.assertEqual(loaded["runId"], "run-a")
        self.assertEqual(loaded["terminalState"], "COMPLETED")
        self.assertEqual(len(loaded["frames"]), 1)

    def test_list_returns_summaries_without_frames(self):
        self.store.save(self._record("run-a"))
        self.store.save(self._record("run-b"))
        summaries = self.store.list()
        self.assertEqual(len(summaries), 2)
        self.assertEqual({s["runId"] for s in summaries}, {"run-a", "run-b"})
        for s in summaries:
            self.assertNotIn("frames", s)
            self.assertNotIn("events", s)
            self.assertEqual(s["frameCount"], 1)

    def test_delete_removes_only_that_file(self):
        self.store.save(self._record("run-a"))
        self.store.save(self._record("run-b"))
        self.assertTrue(self.store.delete("run-a"))
        self.assertFalse(self.store.delete("run-a"))
        with self.assertRaises(FileNotFoundError):
            self.store.load("run-a")
        self.assertEqual(len(self.store.list()), 1)

    def test_load_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.store.load("no-such-run")

    def test_corrupt_file_rejected_on_load_and_skipped_in_list(self):
        bad = os.path.join(self.tmp, "run-bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        with self.assertRaises(ValueError):
            self.store.load("run-bad")
        self.store.save(self._record("run-a"))
        self.assertEqual([s["runId"] for s in self.store.list()], ["run-a"])

    def test_wrong_format_rejected(self):
        bad = os.path.join(self.tmp, "run-bad.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump({"format": "other", "record": {"runId": "run-bad"}}, fh)
        with self.assertRaises(ValueError):
            self.store.load("run-bad")


# ---------------------------------------------------------------------------
# In-process: recorder (stub adapter, no server)
# ---------------------------------------------------------------------------

class _StubAdapter:
    """Adapter stub: step() advances one frame; snapshot() is a pure read
    (mirrors the real adapters: frameId only moves on step)."""

    def __init__(self):
        self.frame_id = 0
        self.sim = type("Sim", (), {"events": [
            {"id": "ev-1", "seq": 1, "time": 0.1, "frame": 2,
             "type": "near_miss", "message": "near miss"}]})()

    def step(self):
        self.frame_id += 1

    def snapshot(self):
        return _demo_snapshot(frame_id=self.frame_id,
                              sim_time=self.frame_id * 0.05)


class TestRecorder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="awhil-replay-rec-")
        self.orig_store = main_module.replay_store
        main_module.replay_store = JsonFileReplayStore(self.tmp)
        self.mgr = EngineManager()
        self.mgr.adapter = _StubAdapter()
        self.record = {"id": "rec-1", "scenarioId": "sc-1",
                       "scenarioName": "Urban Intersection", "version": "v2",
                       "snapshotHash": "h" * 64, "engine": "demo",
                       "state": "RUNNING", "stateReason": "run started"}

    def tearDown(self):
        main_module.replay_store = self.orig_store

    def test_record_and_archive(self):
        self.mgr.run_id = "run-stub"
        self.mgr._start_recording(self.record)
        for _ in range(3):
            self.mgr.adapter.step()
            self.mgr._record_frame()
        self.assertEqual(len(self.mgr._recorder["frames"]), 3)
        self.record["state"] = "COMPLETED"
        self.record["stateReason"] = "planned duration 1s reached (simTime 0.2s)"
        archived = self.mgr._archive_replay(self.record)
        self.assertIsNotNone(archived)
        assert archived is not None
        self.assertEqual(archived["runId"], "run-stub")
        self.assertEqual(archived["terminalState"], "COMPLETED")
        self.assertEqual(archived["frameCount"], 3)
        self.assertEqual(archived["sampleRateHz"], 20.0)
        self.assertEqual(archived["gaps"], [])
        self.assertFalse(archived["truncated"])
        self.assertEqual(len(archived["events"]), 1)
        self.assertIsNone(self.mgr._recorder)
        # The file is on disk and reloadable.
        loaded = main_module.replay_store.load("run-stub")
        self.assertEqual(loaded["frames"][0]["frameId"], 1)
        self.assertEqual(loaded["frames"][-1]["frameId"], 3)

    def test_archive_without_recorder_is_noop(self):
        self.assertIsNone(self.mgr._archive_replay(self.record))

    def test_archive_with_zero_frames_is_noop(self):
        self.mgr.run_id = "run-stub"
        self.mgr._start_recording(self.record)
        self.assertIsNone(self.mgr._archive_replay(self.record))
        self.assertEqual(main_module.replay_store.list(), [])

    def test_truncation_marks_and_keeps_first_max_frames(self):
        orig_max = main_module.MAX_REPLAY_FRAMES
        main_module.MAX_REPLAY_FRAMES = 5
        try:
            self.mgr.run_id = "run-stub"
            self.mgr._start_recording(self.record)
            for _ in range(8):
                self.mgr.adapter.step()
                self.mgr._record_frame()
            rec = self.mgr._recorder
            assert rec is not None
            self.assertEqual(len(rec["frames"]), 5)
            self.assertTrue(rec["truncated"])
            self.record["state"] = "STOPPED"
            self.record["stateReason"] = "run stopped"
            archived = self.mgr._archive_replay(self.record)
            assert archived is not None
            self.assertTrue(archived["truncated"])
            self.assertEqual(archived["frameCount"], 5)
            # Tail gap: frames 6..8 were dropped by the cap.
            self.assertEqual(len(archived["gaps"]), 1)
            self.assertEqual(archived["gaps"][0]["fromFrameId"], 6)
            self.assertEqual(archived["gaps"][0]["toFrameId"], 8)
        finally:
            main_module.MAX_REPLAY_FRAMES = orig_max


# ---------------------------------------------------------------------------
# HTTP: real uvicorn — archive / list / paged get / delete
# ---------------------------------------------------------------------------

class TestHttpReplay(unittest.TestCase):
    server_proc = None
    data_dir = None
    replay_dir = None

    @classmethod
    def setUpClass(cls):
        cls.data_dir = tempfile.mkdtemp(prefix="awhil-p15-scen-")
        cls.replay_dir = tempfile.mkdtemp(prefix="awhil-p15-replay-")
        env = dict(os.environ)
        env["AW_HIL_SCENARIO_DIR"] = cls.data_dir
        env["AW_HIL_REPLAY_DIR"] = cls.replay_dir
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

    @classmethod
    def tearDownClass(cls):
        _stop_quietly()
        if cls.server_proc:
            cls.server_proc.terminate()
            cls.server_proc.wait(timeout=10)

    def setUp(self):
        _stop_quietly()
        # Clean the replay dir between tests (files are per-run).
        for name in os.listdir(self.replay_dir):
            os.unlink(os.path.join(self.replay_dir, name))

    def _start_run(self, duration_sec=None):
        body: dict = {"npcCount": 0, "seed": 42, "timeScale": 1}
        if duration_sec is not None:
            body["durationSec"] = duration_sec
        status, resp = http("POST", "/api/v1/engine/run/start", body)
        self.assertEqual(status, 200, resp)
        rec = resp["data"]
        self.assertEqual(rec["state"], "RUNNING", rec)
        self.assertTrue(rec["runId"])
        return rec

    def _list_replays(self):
        status, resp = http("GET", "/api/v1/replays")
        self.assertEqual(status, 200, resp)
        return resp["data"]["replays"]

    def test_completed_run_archived_and_listed(self):
        rec = self._start_run(duration_sec=1)
        try:
            done = _wait_run_state("COMPLETED", timeout=20)
        finally:
            _stop_quietly()
        self.assertEqual(done["runId"], rec["runId"])
        replays = self._list_replays()
        self.assertEqual(len(replays), 1, replays)
        entry = replays[0]
        self.assertEqual(entry["runId"], rec["runId"])
        self.assertEqual(entry["terminalState"], "COMPLETED")
        self.assertEqual(entry["scenarioId"], rec["scenarioId"])
        self.assertEqual(entry["version"], rec["version"])
        self.assertFalse(entry["truncated"])
        self.assertEqual(entry["gapCount"], 0)
        # 1 s at 20 Hz: ~20 frames (allow scheduler slack).
        self.assertGreaterEqual(entry["frameCount"], 10)
        self.assertLessEqual(entry["frameCount"], 30)
        self.assertGreater(entry["durationSec"], 0)

    def test_get_paged_frames(self):
        rec = self._start_run(duration_sec=1)
        try:
            _wait_run_state("COMPLETED", timeout=20)
        finally:
            _stop_quietly()
        status, resp = http("GET", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 200, resp)
        data = resp["data"]
        self.assertEqual(data["runId"], rec["runId"])
        self.assertEqual(data["totalFrames"], data["frameCount"])
        self.assertEqual(data["fromFrame"], 0)
        frames = data["frames"]
        self.assertTrue(frames)
        # First recorded frame is the first simulated step (frameId 1).
        self.assertEqual(frames[0]["frameId"], 1)
        self.assertEqual(frames[0]["simTime"], 0.05)
        frame = frames[0]
        for key in ("frameId", "simTime", "ego", "npcs", "participants",
                    "trafficLight", "collisions", "nearMisses", "environment"):
            self.assertIn(key, frame)
        for key in ("x", "y", "yaw", "speed", "steer", "throttle", "brake",
                    "accel"):
            self.assertIn(key, frame["ego"])
        # Frame ids are consecutive (no gaps in a clean short run).
        ids = [f["frameId"] for f in frames]
        self.assertEqual(ids, list(range(1, len(frames) + 1)))
        # Paged: single frame.
        status, resp = http(
            "GET", f"/api/v1/replays/{rec['runId']}?fromFrame=0&toFrame=0")
        self.assertEqual(status, 200, resp)
        self.assertEqual(len(resp["data"]["frames"]), 1)
        self.assertEqual(resp["data"]["frames"][0]["frameId"], 1)
        # Paged: middle slice.
        status, resp = http(
            "GET", f"/api/v1/replays/{rec['runId']}?fromFrame=5&toFrame=7")
        self.assertEqual(status, 200, resp)
        self.assertEqual(
            [f["frameId"] for f in resp["data"]["frames"]], [6, 7, 8])

    def test_get_errors(self):
        status, resp = http("GET", "/api/v1/replays/no-such-run")
        self.assertEqual(status, 404, resp)
        rec = self._start_run(duration_sec=1)
        try:
            _wait_run_state("COMPLETED", timeout=20)
        finally:
            _stop_quietly()
        # fromFrame beyond the total.
        status, resp = http(
            "GET", f"/api/v1/replays/{rec['runId']}?fromFrame=9999")
        self.assertEqual(status, 400, resp)
        # toFrame < fromFrame.
        status, resp = http(
            "GET", f"/api/v1/replays/{rec['runId']}?fromFrame=5&toFrame=2")
        self.assertEqual(status, 400, resp)
        # Page larger than the cap (500).
        status, resp = http(
            "GET", f"/api/v1/replays/{rec['runId']}?fromFrame=0&toFrame=600")
        self.assertEqual(status, 400, resp)

    def test_corrupt_record_rejected_and_skipped_in_list(self):
        rec = self._start_run(duration_sec=1)
        try:
            _wait_run_state("COMPLETED", timeout=20)
        finally:
            _stop_quietly()
        self.assertEqual(len(self._list_replays()), 1)
        path = os.path.join(self.replay_dir, f"{rec['runId']}.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{broken")
        status, resp = http("GET", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 400, resp)
        # The corrupt file is skipped in the list, not a 500.
        self.assertEqual(self._list_replays(), [])

    def test_delete_removes_only_the_record_file(self):
        rec = self._start_run(duration_sec=1)
        try:
            _wait_run_state("COMPLETED", timeout=20)
        finally:
            _stop_quietly()
        status, resp = http("DELETE", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["data"]["deleted"], rec["runId"])
        status, _ = http("GET", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 404)
        self.assertEqual(self._list_replays(), [])
        status, _ = http("DELETE", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 404)

    def test_stopped_run_archived(self):
        rec = self._start_run()
        try:
            time.sleep(0.6)
            status, resp = http("POST", "/api/v1/engine/run/stop")
            self.assertEqual(status, 200, resp)
            _wait_run_state("STOPPED", timeout=10)
        finally:
            _stop_quietly()
        replays = self._list_replays()
        self.assertEqual(len(replays), 1, replays)
        self.assertEqual(replays[0]["runId"], rec["runId"])
        self.assertEqual(replays[0]["terminalState"], "STOPPED")
        self.assertGreaterEqual(replays[0]["frameCount"], 5)

    def test_unstarted_run_not_archived(self):
        status, resp = http("POST", "/api/v1/engine/run",
                            {"npcCount": 0, "seed": 42})
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["data"]["state"], "READY", resp)
        self.assertEqual(self._list_replays(), [])
        _stop_quietly()


if __name__ == "__main__":
    unittest.main()
