"""Management API must not reconnect directly to CARLA or expose retired sensor routes."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_lidar_ws_integration.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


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
from websockets.exceptions import ConnectionClosed, InvalidStatus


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
        env = dict(os.environ, AW_HIL_CARLA_GATEWAY_URL="http://127.0.0.1:1",
                   AW_HIL_ENABLE_GATEWAY_EXECUTION="0", PYTHONUTF8="1")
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
            cwd=Path(_LEGACY_FILE).resolve().parent, env=env,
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

    def test_management_exposes_only_native_gateway_observation(self):
        status, body = http("GET", "/api/v1/engine/status")
        self.assertEqual(status, 200, body)
        self.assertFalse(body["data"]["connected"])
        self.assertEqual(body["data"]["adapter"], "carla-gateway")
        for path in ("lidar", "camera", "radar", "radar/accuracy"):
            with self.subTest(path=path):
                status, _ = http("GET", "/api/v1/engine/carla/" + path)
                self.assertEqual(status, 404)
        status, body = http("GET", "/api/v1/engine/run/state")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["source"], "carla-gateway")
        self.assertIsNone(body["data"]["frameId"])

    def test_direct_host_map_override_and_demo_connect_rejected(self):
        status, body = http("POST", "/api/v1/engine/connect", {"adapter": "demo"})
        self.assertEqual((status, body["code"]), (410, 410))
        status, body = http("POST", "/api/v1/engine/connect",
                            {"adapter": "carla", "host": "127.0.0.1", "port": 2000})
        self.assertEqual((status, body["code"]), (400, 400))

    def test_retired_websocket_routes_never_emit_synthetic_frames(self):
        async def rejected():
            with self.assertRaises(InvalidStatus) as error:
                async with websockets.connect(WS_BASE + "/ws/v1/engine/carla/lidar"):
                    self.fail("retired direct LiDAR websocket accepted")
            self.assertEqual(error.exception.response.status_code, 403)
            async with websockets.connect(WS_BASE + "/ws/v1/run/isolated-run") as ws:
                message = json.loads(await asyncio.wait_for(ws.recv(), timeout=2))
                self.assertEqual(message["type"], "error")
                with self.assertRaises(ConnectionClosed) as closed:
                    await asyncio.wait_for(ws.recv(), timeout=2)
                self.assertEqual(closed.exception.rcvd.code, 4409)

        asyncio.run(rejected())


if __name__ == "__main__":
    unittest.main()
