"""Real HTTP/WebSocket routing smoke for the isolated LiDAR stream.

Uses existing uvicorn + websockets dependencies on 127.0.0.1:8149. Every
storage directory is temporary and the server is forced to Demo mode; no
request selects or connects CARLA. Production modules are not monkeypatched.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

import websockets
from websockets.exceptions import ConnectionClosed


TEST_PORT = 8149
BASE = f"http://127.0.0.1:{TEST_PORT}"
WS_BASE = f"ws://127.0.0.1:{TEST_PORT}"


def http(method, path, body=None):
    request = urllib.request.Request(
        BASE + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


class TestLidarWireRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Refuse to accidentally run assertions against an existing service.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", TEST_PORT))
        cls.temporary = tempfile.TemporaryDirectory(prefix="awhil-lidar-wire-")
        cls.addClassCleanup(cls.temporary.cleanup)
        env = dict(os.environ, AW_HIL_ADAPTER="demo", PYTHONUTF8="1")
        for variable, directory in (
            ("AW_HIL_SCENARIO_DIR", "scenarios"),
            ("AW_HIL_MANAGEMENT_DIR", "management"),
            ("AW_HIL_REPLAY_DIR", "replay"),
            ("AW_HIL_EVALUATION_DIR", "evaluation"),
            ("AW_HIL_DATA_CENTER_DIR", "data-center"),
        ):
            env[variable] = str(Path(cls.temporary.name) / directory)
        cls.log = tempfile.TemporaryFile(mode="w+b")
        cls.addClassCleanup(cls.log.close)
        cls.server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host",
             "127.0.0.1", "--port", str(TEST_PORT)],
            cwd=Path(__file__).resolve().parent, env=env,
            stdout=cls.log, stderr=cls.log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        cls.addClassCleanup(cls._stop_server)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and cls.server.poll() is None:
            try:
                status, _ = http("GET", "/health")
                if status == 200:
                    return
            except (OSError, ValueError):
                pass
            time.sleep(.05)
        cls.log.seek(0)
        raise RuntimeError("temporary test server did not start: " +
                           cls.log.read().decode("utf-8", errors="replace"))

    @classmethod
    def _stop_server(cls):
        if cls.server.poll() is None:
            cls.server.terminate()
            try:
                cls.server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.server.kill()
                cls.server.wait(timeout=5)

    def setUp(self):
        status, body = http("POST", "/api/v1/engine/disconnect")
        self.assertEqual((status, body["code"]), (200, 0), body)

    def tearDown(self):
        http("POST", "/api/v1/engine/disconnect")

    def assert_legacy_unavailable(self):
        status, body = http("GET", "/api/v1/engine/carla/lidar")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["code"], 501, body)
        self.assertEqual(body["data"], {})
        self.assertIsInstance(body["message"], str)
        self.assertTrue(body["traceId"])

    async def assert_lidar_unavailable(self):
        async with websockets.connect(WS_BASE + "/ws/v1/engine/carla/lidar") as ws:
            raw = await asyncio.wait_for(ws.recv(), timeout=2)
            self.assertIsInstance(raw, str, "unavailable route must not send binary")
            message = json.loads(raw)
            self.assertEqual(message["type"], "lidar_status", message)
            self.assertEqual(message["status"], "unavailable", message)
            self.assertTrue(message["reason"])
            with self.assertRaises(ConnectionClosed) as closed:
                # A second data message (including binary) is a failure.
                await asyncio.wait_for(ws.recv(), timeout=2)
            self.assertEqual(closed.exception.rcvd.code, 1008)

    def test_unconnected_lidar_closes_without_binary_and_json_stays_501(self):
        status, body = http("GET", "/api/v1/engine/status")
        self.assertEqual(status, 200, body)
        self.assertFalse(body["data"]["connected"])
        self.assertEqual(body["data"]["adapter"], "demo")
        asyncio.run(self.assert_lidar_unavailable())
        self.assert_legacy_unavailable()

    def test_connected_demo_lidar_closes_without_binary_and_json_stays_501(self):
        status, body = http("POST", "/api/v1/engine/connect", {"adapter": "demo"})
        self.assertEqual((status, body["code"]), (200, 0), body)
        self.assertTrue(body["data"]["connected"])
        self.assertEqual(body["data"]["adapter"], "demo")
        asyncio.run(self.assert_lidar_unavailable())
        self.assert_legacy_unavailable()

    def test_rejected_lidar_connections_do_not_block_run_state_socket(self):
        status, body = http("POST", "/api/v1/engine/run/start",
                            {"npcCount": 0, "seed": 42, "timeScale": 1})
        self.assertEqual((status, body["code"]), (200, 0), body)
        self.assertEqual(body["data"]["state"], "RUNNING", body)
        self.assertEqual(body["data"]["engine"], "demo", body)
        run_id = body["data"]["runId"]

        async def flow():
            async with websockets.connect(WS_BASE + f"/ws/v1/run/{run_id}") as ws:
                first = json.loads(await asyncio.wait_for(ws.recv(), timeout=2))
                self.assertEqual(first["type"], "snapshot", first)
                # Keep the existing state socket open while LiDAR connections
                # are rejected, then verify its independent state stream.
                await asyncio.gather(*(self.assert_lidar_unavailable() for _ in range(3)))
                messages = [first]
                while len(messages) < 4:
                    raw = await asyncio.wait_for(ws.recv(), timeout=2)
                    self.assertIsInstance(raw, str)
                    messages.append(json.loads(raw))
                return messages

        messages = asyncio.run(flow())
        sequences = [message["sequence"] for message in messages]
        self.assertEqual(sequences, sorted(set(sequences)))
        self.assertTrue(any(message["type"] == "state" for message in messages))
        for message in messages:
            self.assertIn(message["type"], ("snapshot", "state"))
            state = message["payload"]["state"]
            self.assertEqual(state["runId"], run_id)
            self.assertIn("ego", state)
            self.assertIn("simulationTime", state)
        self.assertGreater(messages[-1]["frameId"], messages[0]["frameId"])
        status, body = http("GET", "/api/v1/engine/status")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["adapter"], "demo")


if __name__ == "__main__":
    unittest.main()
