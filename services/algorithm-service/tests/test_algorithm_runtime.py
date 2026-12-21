"""Offline I1 boundary and gateway arbitration tests, no network or CARLA."""

import sys as _sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parents[3]
# Simulation application package must win over this service's own application package;
# the algorithm service itself is imported by package name with relative imports.
_sys.path[:0] = [str(_ROOT / 'services/simulation-service'), str(_ROOT / 'services/simulation-service/tests'), str(_ROOT / 'services/simulation-service/tools')]
import asyncio
from importlib import import_module
import json
import os
import threading
import time
import unittest
from unittest.mock import Mock, patch

import test_braking_contract as fixture
import test_pid_baseline as pid
from application.runtime.brake_service_client import BrakePluginInvalid, RemoteBrakePlugin
from application.runtime.braking_contract import CLUSTER_BRAKING_PATH, CONTRACT_VERSION, MAX_REPLY_BYTES
from application.runtime.braking_contract import validate_braking_input as gateway_validate
from application.runtime.execution_kernel import ExecutionNotApplied
from application.runtime.pid_baseline import CarlaPIDBaseline
from cluster_runtime.braking_contract import BrakingContractError, validate_braking_input
from cluster_runtime.transport import Endpoint

service = import_module("services.algorithm-service.main")
ORIGIN = "https://i1.example.test:18101"
TOKEN = "isolated-test-token-" * 3


async def post(app, body, *, token=TOKEN, size=None):
    headers = [(b"authorization", ("Bearer " + token).encode()), (b"content-type", b"application/json"),
               (b"content-length", str(len(body) if size is None else size).encode())]
    sent = []
    received = False

    async def receive():
        nonlocal received
        if received:
            await asyncio.Event().wait()
        received = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
               "method": "POST", "scheme": "https", "http_version": "1.1",
               "path": CLUSTER_BRAKING_PATH, "query_string": b"", "headers": headers}, receive, send)
    return sent[0]["status"], json.loads(b"".join(row.get("body", b"") for row in sent))


class AlgorithmRuntimeTests(unittest.TestCase):
    def test_gateway_exception_adapter_preserves_contract_error_codes(self):
        for value in (fixture.request(now=99.), {**fixture.request(), "braking": {}},
                      {**fixture.request(), "frame": -1}):
            with self.assertRaises(BrakingContractError) as contract:
                validate_braking_input(value, now=100.)
            with self.assertRaises(ExecutionNotApplied) as gateway:
                gateway_validate(value, now=100.)
            self.assertEqual(gateway.exception.code, contract.exception.code)
            self.assertEqual(str(gateway.exception), str(contract.exception))
            self.assertEqual(gateway.exception.status, 409)

    def test_native_observation_and_contract(self):
        app = service.create_app(TOKEN)
        with patch("time.time", return_value=100.):
            payload = fixture.request()
            for distance, expected in [(20., 0.), (10., .4), (3., 1.)]:
                payload["braking"] = pid.braking_configuration(brakeStrength=.4)
                payload["participants"][0]["forwardM"] = distance
                status, result = asyncio.run(post(app, json.dumps(payload).encode()))
                self.assertEqual((status, result["brake"]), (200, expected))
                for key in ("requestId", "algorithmVersionId", "source", "frame", "simulationTime"):
                    self.assertEqual(result[key], payload[key])
            self.assertEqual(service.decide({**fixture.request(), "trafficLightState": "Red"})["brake"], 1.)
            self.assertEqual(service.decide({**fixture.request(), "mandatoryBrake": True})["brake"], 1.)
            self.assertEqual(asyncio.run(post(app, b"{}", token="wrong"))[0], 401)
            self.assertEqual(asyncio.run(post(app, b'{"a":1,"a":2}'))[0], 400)
            self.assertEqual(asyncio.run(post(app, b"{}", size=1024**2 + 1))[0], 413)
            self.assertEqual(asyncio.run(post(app, json.dumps(fixture.request(now=99.)).encode()))[0], 422)
            with self.assertRaises(ValueError):
                service.decide({**payload, "algorithmVersionId": None})

    def setUp(self):
        self.config = pid.configuration()
        self.config["params"]["brakePlugin"] = {"transport": "rest", "contractVersion": CONTRACT_VERSION,
                                                "endpoint": ORIGIN + CLUSTER_BRAKING_PATH}
        self.remote = Mock(origin=ORIGIN)
        self.remote.json.side_effect = lambda method, path, body, **kw: service.decide(json.loads(body))
        env = {"AW_HIL_ALGORITHM_URL": ORIGIN, "AW_HIL_BRAKE_SERVICE_ORIGINS": ORIGIN}
        self.enterContext(patch.dict(os.environ, env))
        self.enterContext(patch.object(Endpoint, "from_env", return_value=self.remote))

    def plugin(self):
        plugin = RemoteBrakePlugin.from_snapshot(self.config)
        self.addCleanup(plugin.close)
        return plugin

    def test_real_gateway_call_validates_bound_reply_and_reuses_transport(self):
        plugin = self.plugin()
        for _ in range(2):
            self.assertEqual(plugin(fixture.request(time.time()))["brake"], 0.)
        self.remote.verify.assert_called_once()
        self.assertEqual(self.remote.verify.call_args.args[0], "algorithm-runtime")
        self.assertEqual(self.remote.json.call_count, 2)
        call = self.remote.json.call_args
        self.assertEqual(call.args[:2], ("POST", CLUSTER_BRAKING_PATH))
        self.assertEqual(call.kwargs["max_bytes"], MAX_REPLY_BYTES)
        self.assertTrue(0 < call.kwargs["timeout"] <= .050001)
        self.remote.json.side_effect = lambda *a, **k: {**service.decide(json.loads(a[2])), "frame": 1}
        with self.assertRaises(ExecutionNotApplied):
            plugin(fixture.request(time.time()))

    def test_role_not_ready_and_mismatched_target_never_send_a_frame(self):
        self.remote.verify.side_effect = OSError("wrong role")
        with self.assertRaises(OSError):
            self.plugin()(fixture.request(time.time()))
        self.remote.json.assert_not_called()
        self.config["params"]["brakePlugin"]["endpoint"] = ORIGIN + "/wrong"
        with self.assertRaises(BrakePluginInvalid):
            self.plugin()
        with patch.dict(os.environ, {"AW_HIL_BRAKE_SERVICE_ORIGINS": "https://elsewhere.test:18101"}):
            with self.assertRaises(BrakePluginInvalid):
                self.plugin()

    def test_deadline_holds_the_physical_slot_and_closes_on_its_worker(self):
        plugin = self.plugin()
        started, release, closed = threading.Event(), threading.Event(), threading.Event()
        threads = []
        def delayed(*args, **kwargs):
            threads.append(threading.get_ident())
            started.set()
            release.wait(1)
            raise TimeoutError()
        def close():
            threads.append(threading.get_ident())
            closed.set()
        self.remote.json.side_effect = delayed
        self.remote.close.side_effect = close
        try:
            with self.assertRaises(TimeoutError):
                plugin(fixture.request(time.time()))
            self.assertTrue(started.is_set())
            with self.assertRaises(TimeoutError):
                plugin(fixture.request(time.time()))
            self.remote.json.assert_called_once()
            plugin.close()
        finally:
            release.set()
        self.assertTrue(closed.wait(1))
        self.assertEqual(threads[0], threads[1])

    def test_failure_goes_to_existing_safe_stop_without_retry_or_local_transport(self):
        baseline = pid.BaselineTests()
        baseline.setUp()
        plugin = self.plugin()
        driver = CarlaPIDBaseline(baseline.world, baseline.ego, self.config,
                                  controller_factory=baseline.factory, brake_plugin=plugin)
        record = fixture.request()
        driver.bind_execution_context({**record["source"], "source": record["source"],
                                       "algorithmVersionId": record["algorithmVersionId"]})
        self.remote.json.side_effect = OSError("peer unavailable")
        with patch.object(RemoteBrakePlugin, "_post") as legacy:
            result = driver.step()
            legacy.assert_not_called()
        self.remote.json.assert_called_once()
        self.assertEqual(result["control"]["brake"], 1.)
        self.assertEqual(result["observation"]["brakePluginPolicy"]["state"], "safe-stop")


if __name__ == "__main__":
    unittest.main()
