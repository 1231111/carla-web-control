"""P14 realtime monitoring tests — stdlib only (unittest + urllib) + websockets.

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_realtime_monitoring -v

Covered (P14 gate: WS / data / events / curves):
- In-process: _validate_duration_sec (None / valid / 0 / 4000 / non-number);
  next_ws_seq is strictly increasing per manager
- HTTP + real WS (real uvicorn on 127.0.0.1:8134, AW_HIL_SCENARIO_DIR=tempdir,
  websockets client): every WS frame carries an integer `sequence` that is
  strictly increasing; snapshot/state messages conform to the WsMessage
  contract (payload: {state: ...}) the frontend client requires; a
  reconnect + resync returns the current runRecord + snapshot, an exact
  missedCount and any missed events (missed STATE frames are counted,
  not replayed); completion: a Run with a small durationSec reaches
  COMPLETED with a "planned duration" reason and a COMPLETED history
  entry, a Run without durationSec stays RUNNING, invalid durationSec
  (0 / 4000) is rejected with 400 at create and at start-override time;
  a failed sensor scan returns 400 and fabricates no data

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11,
8128 scenario_persistence, 8130 run_control, 8134 realtime_monitoring.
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

import websockets  # noqa: E402  (installed in the backend venv, 17.4)
from fastapi import HTTPException  # noqa: E402

from app.main import EngineManager, _validate_duration_sec  # noqa: E402
from app.scene_models import default_snapshot  # noqa: E402

TEST_PORT = 8134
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


# ---------------------------------------------------------------------------
# In-process: duration validation + sequence counter
# ---------------------------------------------------------------------------

class TestDurationValidation(unittest.TestCase):
    def test_none_means_no_auto_completion(self):
        self.assertIsNone(_validate_duration_sec(None))

    def test_valid_values_pass_through_as_float(self):
        self.assertEqual(_validate_duration_sec(5), 5.0)
        self.assertEqual(_validate_duration_sec(1), 1.0)
        self.assertEqual(_validate_duration_sec(3600), 3600.0)

    def test_out_of_range_rejected(self):
        for bad in (0, 0.5, 3601, -10):
            with self.assertRaises(HTTPException) as ctx:
                _validate_duration_sec(bad)
            self.assertEqual(ctx.exception.status_code, 400)

    def test_non_number_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_duration_sec("soon")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_next_ws_seq_is_strictly_increasing(self):
        mgr = EngineManager()
        seqs = [mgr.next_ws_seq() for _ in range(5)]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), 5)
        self.assertTrue(all(isinstance(s, int) for s in seqs))


# ---------------------------------------------------------------------------
# HTTP + real WS: sequence / resync / completion / scan failure
# ---------------------------------------------------------------------------

class TestHttpRealtimeMonitoring(unittest.TestCase):
    server_proc = None
    data_dir = None

    @classmethod
    def setUpClass(cls):
        cls.data_dir = tempfile.mkdtemp(prefix="awhil-p14-")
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

    @classmethod
    def tearDownClass(cls):
        _stop_quietly()
        if cls.server_proc:
            cls.server_proc.terminate()
            cls.server_proc.wait(timeout=10)

    def setUp(self):
        _stop_quietly()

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

    async def _collect_ws(self, run_id: str, count: int, timeout: float = 5.0):
        """Collect `count` WS messages; returns them in arrival order."""
        uri = f"ws://127.0.0.1:{TEST_PORT}/ws/v1/run/{run_id}"
        msgs = []
        async with websockets.connect(uri) as ws:
            while len(msgs) < count:
                raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                msgs.append(json.loads(raw))
        return msgs

    def test_ws_frames_carry_monotonic_sequence_and_state_payload(self):
        rec = self._start_run()
        try:
            msgs = asyncio.run(self._collect_ws(rec["runId"], 4))
        finally:
            _stop_quietly()
        # Every frame carries an integer sequence, strictly increasing.
        seqs = [m["sequence"] for m in msgs]
        self.assertTrue(all(isinstance(s, int) for s in seqs), msgs)
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), len(seqs))
        # The first frame is a snapshot conforming to the WsMessage
        # contract (payload: {state: ...}) the frontend client requires.
        snap = msgs[0]
        self.assertEqual(snap["type"], "snapshot")
        self.assertIn("state", snap["payload"])
        state = snap["payload"]["state"]
        self.assertIn("ego", state)
        self.assertIn("frameId", state)
        self.assertIn("simulationTime", state)
        # State frames carry the same payload shape.
        states = [m for m in msgs if m["type"] == "state"]
        self.assertTrue(states)
        for m in states:
            self.assertIn("state", m["payload"])
            self.assertEqual(m["payload"]["state"]["runId"], rec["runId"])

    def test_resync_after_disconnect_returns_record_and_missed_count(self):
        rec = self._start_run()
        try:
            async def flow():
                uri = f"ws://127.0.0.1:{TEST_PORT}/ws/v1/run/{rec['runId']}"
                # First connection: receive snapshot + 2 state frames.
                async with websockets.connect(uri) as ws1:
                    first = json.loads(await asyncio.wait_for(ws1.recv(), timeout=5))
                    second = json.loads(await asyncio.wait_for(ws1.recv(), timeout=5))
                    third = json.loads(await asyncio.wait_for(ws1.recv(), timeout=5))
                last_seq = third["sequence"]
                last_ev = 0
                # Reconnect and ask for a resync from where we left off.
                async with websockets.connect(uri) as ws2:
                    snap = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5))
                    await ws2.send(json.dumps({
                        "type": "resync",
                        "lastSequence": last_seq, "lastEventSeq": last_ev,
                    }))
                    reply = None
                    deadline = time.time() + 5
                    while time.time() < deadline:
                        msg = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5))
                        if msg["type"] == "resync":
                            reply = msg
                            break
                    return first, second, third, snap, reply
            first, second, third, snap, reply = asyncio.run(flow())
        finally:
            _stop_quietly()
        self.assertEqual(first["type"], "snapshot")
        self.assertEqual(second["type"], "state")
        self.assertEqual(third["type"], "state")
        self.assertIsNotNone(reply, "no resync reply received")
        assert reply is not None
        self.assertEqual(reply["type"], "resync")
        # Current run record + snapshot state.
        self.assertIsNotNone(reply["runRecord"])
        self.assertEqual(reply["runRecord"]["state"], "RUNNING")
        self.assertEqual(reply["runRecord"]["runId"], rec["runId"])
        self.assertIn("state", reply["payload"])
        self.assertEqual(reply["payload"]["state"]["runId"], rec["runId"])
        # The counter froze while no client was connected, so nothing
        # was missed between the disconnect and the new snapshot. (A
        # 1-frame race exists if the server was mid-send when the client
        # closed — the counter advanced for a frame that never arrived —
        # so 0 or 1 is accepted; the count is exact, not fabricated.)
        self.assertIn(reply["missedCount"], (0, 1))
        self.assertIsInstance(reply["missedEvents"], list)

    def test_completion_planned_duration(self):
        rec = self._start_run(duration_sec=1.0)
        try:
            done = _wait_run_state("COMPLETED", timeout=20)
        finally:
            _stop_quietly()
        self.assertEqual(done["id"], rec["id"])
        self.assertIn("planned duration", done["stateReason"])
        self.assertIn("1.0s reached", done["stateReason"])
        history = [h["state"] for h in done["history"]]
        self.assertIn("COMPLETED", history)
        # The completion reason is recorded in history as well.
        completed = [h for h in done["history"] if h["state"] == "COMPLETED"]
        self.assertIn("planned duration", completed[-1]["reason"])

    def test_no_duration_stays_running(self):
        self._start_run()
        try:
            time.sleep(2.0)
            st = _status()
            self.assertEqual(st["runRecord"]["state"], "RUNNING")
        finally:
            _stop_quietly()

    def test_invalid_duration_rejected(self):
        for bad in (0, 4000):
            status, body = http("POST", "/api/v1/engine/run",
                                {"npcCount": 0, "seed": 42, "durationSec": bad})
            self.assertEqual(status, 400, body)
            self.assertIn("durationSec", body.get("message", "") + str(body))
        # Start-override on a READY record validates the same way.
        status, body = http("POST", "/api/v1/engine/run",
                            {"npcCount": 0, "seed": 42})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["state"], "READY")
        status, body = http("POST", "/api/v1/engine/run/start",
                            {"durationSec": 0})
        self.assertEqual(status, 400, body)
        _stop_quietly()

    def test_start_override_applies_duration(self):
        status, body = http("POST", "/api/v1/engine/run",
                            {"npcCount": 0, "seed": 42})
        self.assertEqual(status, 200, body)
        status, body = http("POST", "/api/v1/engine/run/start",
                            {"durationSec": 1.0})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["durationSec"], 1.0)
        try:
            done = _wait_run_state("COMPLETED", timeout=20)
        finally:
            _stop_quietly()
        self.assertIn("planned duration", done["stateReason"])

    def test_scan_failure_returns_error_not_fabricated_data(self):
        status, body = http("POST", "/api/v1/precision/sensors/scan",
                            {"config": {"unknown_sensor": {}}})
        self.assertEqual(status, 400, body)
        # No scan payload is returned at all — nothing to mistake for data.
        self.assertNotIn("lidar", str(body.get("data", body)))


if __name__ == "__main__":
    unittest.main()
