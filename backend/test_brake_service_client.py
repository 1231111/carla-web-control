"""Network plugin contract with real loopback HTTP; no CARLA Client or live world."""
from __future__ import annotations

from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.application.runtime.brake_service_client import BrakePluginInvalid, RemoteBrakePlugin
from backend.application.runtime.braking_contract import CONTRACT_VERSION
from backend.application.runtime.execution_kernel import ExecutionNotApplied
from backend.application.runtime.pid_baseline import official_pid_factory
from backend import test_braking_contract as contract_fixture
from backend import test_pid_baseline as pid_fixture
from backend.shared.config import DEFAULT_CARLA_ROOT


class RemoteBrakeHttpTests(unittest.TestCase):
    def setUp(self):
        self.received = []
        self.waiting = threading.Event()
        self.release = threading.Event()
        self.late = None
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                req = json.loads(raw)
                fixture.received.append((self.path, dict(self.headers), req))
                if self.path == "/moved":
                    self.send_response(307)
                    self.send_header("Location", "/brake/v2")
                    self.end_headers()
                    return
                result = {k: deepcopy(req[k]) for k in
                          ("schemaVersion", "requestId", "algorithmVersionId", "source", "frame", "simulationTime")}
                result.update(reason="test-braking", brake=.7 if self.path.endswith("/v2") else .2)
                if self.path == "/late":
                    fixture.late = deepcopy(result)
                    fixture.waiting.set()
                    fixture.release.wait(2.)
                if self.path == "/stale":
                    result = fixture.late
                if self.path == "/wrong-frame":
                    result["frame"] += 1
                if self.path == "/whole-seconds":
                    result["simulationTime"] = int(result["simulationTime"])
                body = json.dumps(result).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.release.set)
        self.origin = "http://127.0.0.1:" + str(server.server_address[1])
        allowed = patch.dict(os.environ, {"AW_HIL_BRAKE_SERVICE_ORIGINS": self.origin})
        allowed.start()
        self.addCleanup(allowed.stop)

    def config(self, path, version=1):
        snapshot = pid_fixture.configuration()
        snapshot.update(id="brake-test", version=version)
        snapshot["params"]["brakePlugin"] = {"contractVersion": CONTRACT_VERSION, "transport": "rest",
                                            "endpoint": self.origin + path}
        return snapshot

    def request(self, *, frame=100, seconds=1.0, version=1):
        value = contract_fixture.request(now=time.time())
        value.update(requestId="request-" + str(frame), algorithmVersionId=f"brake-test@v{version}",
                     frame=frame, simulationTime=frame * .05, deadlineAt=value["observedAt"] + seconds)
        return value

    def test_real_post_routes_json_and_binding_to_two_versioned_plugins(self):
        for version, expected in [(1, .2), (2, .7)]:
            path = f"/brake/v{version}"
            req = self.request(version=version)
            output = RemoteBrakePlugin.from_snapshot(self.config(path, version))(req)
            self.assertEqual(output["brake"], expected)
            received_path, headers, payload = self.received[-1]
            self.assertEqual(received_path, path)
            self.assertEqual(headers["Content-Type"], "application/json")
            self.assertEqual(payload, req)
            self.assertIsInstance(payload["source"]["worldId"], str)
        self.assertEqual(len(self.received), 2)

    def test_redirect_not_followed_wrong_origin_or_unbound_request_never_sent(self):
        plugin = RemoteBrakePlugin.from_snapshot(self.config("/moved"))
        with self.assertRaises(BrakePluginInvalid):
            plugin(self.request())
        self.assertEqual([row[0] for row in self.received], ["/moved"])
        for key in ("gatewayId", "worldId", "runRecordId", "algorithmVersionId"):
            value = self.request()
            (value if key == "algorithmVersionId" else value["source"])[key] = None
            with self.assertRaises(BrakePluginInvalid):
                plugin(value)
        with self.assertRaises(BrakePluginInvalid):
            RemoteBrakePlugin("http://127.0.0.1:1/test", [self.origin])
        self.assertEqual(len(self.received), 1)

    def test_whole_second_json_number_survives_common_cross_language_serializer(self):
        # JavaScript JSON.stringify serializes the numeric value 5.0 as 5.
        output = RemoteBrakePlugin.from_snapshot(self.config("/whole-seconds"))(self.request(frame=100))
        self.assertEqual(output["simulationTime"], 5.)

    def test_deadline_wrong_frame_and_late_previous_reply(self):
        with self.assertRaises(ExecutionNotApplied) as exc:
            RemoteBrakePlugin.from_snapshot(self.config("/wrong-frame"))(self.request())
        self.assertEqual(exc.exception.code, "braking_output_mismatch")
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            RemoteBrakePlugin.from_snapshot(self.config("/late"))(self.request(frame=101, seconds=.15))
        self.assertLess(time.monotonic() - started, .9)
        self.assertTrue(self.waiting.is_set())
        self.release.set()
        # A timed-out worker can finish its socket close asynchronously. Wait for
        # its slot to become available without submitting speculative requests.
        self.assertTrue(RemoteBrakePlugin._inflight.acquire(timeout=1))
        RemoteBrakePlugin._inflight.release()
        with self.assertRaises(ExecutionNotApplied) as stale:
            RemoteBrakePlugin.from_snapshot(self.config("/stale"))(self.request(frame=102))
        self.assertEqual(stale.exception.code, "braking_output_mismatch")
        self.assertEqual([r[0] for r in self.received], ["/wrong-frame", "/late", "/stale"])

    def test_installed_official_pid_and_two_real_http_brake_outputs(self):
        root = Path(os.environ.get("CARLA_ROOT", DEFAULT_CARLA_ROOT))
        if not (root / "PythonAPI/carla/agents/navigation/controller.py").is_file():
            self.skipTest("official CARLA PythonAPI source is unavailable")
        try:
            import carla
        except ImportError:
            self.skipTest("CARLA Python bindings unavailable")
        build = official_pid_factory(root)
        fixture = pid_fixture.BaselineTests()
        fixture.setUp()
        fixture.transform = carla.Transform(carla.Location(x=1., y=2., z=.2), carla.Rotation())
        fixture.target.transform = carla.Transform(carla.Location(x=5., y=2., z=.2), carla.Rotation())
        fixture.ego = SimpleNamespace(id=34, get_transform=lambda: fixture.transform,
            get_velocity=carla.Vector3D, get_world=lambda: fixture.world, get_control=carla.VehicleControl,
            is_at_traffic_light=lambda: False)
        for version, requested in [(1, .2), (2, .7)]:
            baseline = build(fixture.world, fixture.ego, self.config(f"/brake/v{version}", version))
            context = self.request(version=version)
            baseline.bind_execution_context({**context["source"], "source": context["source"],
                                             "algorithmVersionId": context["algorithmVersionId"]})
            step = baseline.step()
            self.assertEqual(step["control"]["brake"], requested)
            self.assertEqual(step["control"]["throttle"], 0.)
            self.assertEqual(step["observation"]["brakePluginPolicy"]["state"], "ok")
            self.assertEqual(step["observation"]["brakePluginOutput"]["algorithmVersionId"], f"brake-test@v{version}")
