"""Native replay archive and paginated business endpoint regressions."""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_replay.py")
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

sys.path.insert(0, os.path.dirname(os.path.abspath(_LEGACY_FILE)))

from app.main import _compute_replay_gaps
from native_run_test_fixture import save_native_replay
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


# ---------------------------------------------------------------------------
# In-process: pure functions
# ---------------------------------------------------------------------------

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
            "terminalState": "STOPPED", "terminalReason": "done",
            "sampleRateHz": 20.0, "frameCount": 2, "durationSec": 0.1,
            "truncated": False, "gaps": [],
            "events": [], "frames": [{"frameId": 1, "simTime": 0.05}],
            "createdAt": "2026-12-01T00:00:00Z",
        }

    def test_save_load_roundtrip(self):
        self.store.save(self._record())
        loaded = self.store.load("run-a")
        self.assertEqual(loaded["runId"], "run-a")
        self.assertEqual(loaded["terminalState"], "STOPPED")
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
        env["AW_HIL_ALGORITHM_CENTER_DIR"] = str(_ModulePath(cls.data_dir) / "algorithm-center")
        cls.server_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--host", "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=os.path.dirname(os.path.abspath(_LEGACY_FILE)),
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
        if cls.server_proc:
            cls.server_proc.terminate()
            cls.server_proc.wait(timeout=10)

    def setUp(self):
        # Clean the replay dir between tests (files are per-run).
        from pathlib import Path
        for record_file in Path(self.replay_dir).glob("*.json"):
            record_file.unlink()

    def _save_replay(self):
        return save_native_replay(self.replay_dir, frame_count=20)

    def _list_replays(self):
        status, resp = http("GET", "/api/v1/replays")
        self.assertEqual(status, 200, resp)
        return resp["data"]["replays"]

    def test_native_replay_list_preserves_run_identity(self):
        rec = self._save_replay()
        replays = self._list_replays()
        self.assertEqual(len(replays), 1, replays)
        entry = replays[0]
        self.assertEqual(entry["runId"], rec["runId"])
        self.assertEqual(entry["terminalState"], "STOPPED")
        self.assertEqual(entry["scenarioId"], rec["scenarioId"])
        self.assertEqual(entry["version"], rec["version"])
        self.assertFalse(entry["truncated"])
        self.assertEqual(entry["gapCount"], 0)
        # Twenty confirmed protocol steps represent 1 s of simulation time.
        self.assertEqual(entry["frameCount"], 20)
        self.assertEqual(entry["durationSec"], 1.0)
        self.assertEqual(entry["recording"]["source"], "carla-gateway")

    def test_get_paged_frames(self):
        rec = self._save_replay()
        status, resp = http("GET", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 200, resp)
        data = resp["data"]
        self.assertEqual(data["runId"], rec["runId"])
        self.assertEqual(data["totalFrames"], data["frameCount"])
        self.assertEqual(data["fromFrame"], 0)
        frames = data["frames"]
        self.assertTrue(frames)
        # Preserve the first confirmed native frame after the starting clock.
        self.assertEqual(frames[0]["frameId"], 101)
        self.assertEqual(frames[0]["simTime"], 0.05)
        frame = frames[0]
        for key in ("frameId", "simTime", "ego", "recordedFrame", "commandId"):
            self.assertIn(key, frame)
        for key in ("x", "y", "yaw", "speed", "steer", "throttle", "brake",
                    "accel"):
            self.assertIn(key, frame["ego"])
        # Frame ids are consecutive (no gaps in a clean short run).
        ids = [f["frameId"] for f in frames]
        self.assertEqual(ids, list(range(101, 101 + len(frames))))
        # Paged: single frame.
        status, resp = http(
            "GET", f"/api/v1/replays/{rec['runId']}?fromFrame=0&toFrame=0")
        self.assertEqual(status, 200, resp)
        self.assertEqual(len(resp["data"]["frames"]), 1)
        self.assertEqual(resp["data"]["frames"][0]["frameId"], 101)
        # Paged: middle slice.
        status, resp = http(
            "GET", f"/api/v1/replays/{rec['runId']}?fromFrame=5&toFrame=7")
        self.assertEqual(status, 200, resp)
        self.assertEqual(
            [f["frameId"] for f in resp["data"]["frames"]], [106, 107, 108])

    def test_get_errors(self):
        status, resp = http("GET", "/api/v1/replays/no-such-run")
        self.assertEqual(status, 404, resp)
        rec = self._save_replay()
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
        rec = self._save_replay()
        self.assertEqual(len(self._list_replays()), 1)
        path = os.path.join(self.replay_dir, f"{rec['runId']}.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{broken")
        status, resp = http("GET", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 400, resp)
        # The corrupt file is skipped in the list, not a 500.
        self.assertEqual(self._list_replays(), [])

    def test_delete_removes_only_the_record_file(self):
        rec = self._save_replay()
        status, resp = http("DELETE", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["data"]["deleted"], rec["runId"])
        status, _ = http("GET", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 404)
        self.assertEqual(self._list_replays(), [])
        status, _ = http("DELETE", f"/api/v1/replays/{rec['runId']}")
        self.assertEqual(status, 404)

if __name__ == "__main__":
    unittest.main()
