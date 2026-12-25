"""I1 algorithm HTTP and decision contract; only own code and public fixtures."""
import asyncio
from importlib import import_module
import json
import unittest
from unittest.mock import patch

from cluster_runtime import testing as fixture
from cluster_runtime.braking_contract import CLUSTER_BRAKING_PATH
from cluster_runtime.testing import version_headers

import importlib.util
import sys
from pathlib import Path
_PROJECT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("_aw_hil_algorithm_main", _PROJECT / "main.py")
service = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(service)
TOKEN = "isolated-test-token-" * 3


async def post(app, body, *, token=TOKEN, size=None, version=None):
    headers = version_headers() if version is None else version_headers(version)
    headers += [(b"authorization", ("Bearer " + token).encode()), (b"content-type", b"application/json"),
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
    def test_native_observation_and_contract(self):
        app = service.create_app(TOKEN)
        with patch("time.time", return_value=100.):
            payload = fixture.braking_request()
            for distance, expected in [(20., 0.), (10., .4), (3., 1.)]:
                payload["braking"] = fixture.braking_configuration(brakeStrength=.4)
                payload["participants"][0]["forwardM"] = distance
                status, result = asyncio.run(post(app, json.dumps(payload).encode()))
                self.assertEqual((status, result["brake"]), (200, expected))
                for key in ("requestId", "algorithmVersionId", "source", "frame", "simulationTime"):
                    self.assertEqual(result[key], payload[key])
            self.assertEqual(service.decide({**fixture.braking_request(), "trafficLightState": "Red"})["brake"], 1.)
            self.assertEqual(service.decide({**fixture.braking_request(), "mandatoryBrake": True})["brake"], 1.)
            self.assertEqual(asyncio.run(post(app, b"{}", version="wrong"))[0], 400)
            self.assertEqual(asyncio.run(post(app, b"{}", token="wrong"))[0], 401)
            self.assertEqual(asyncio.run(post(app, b'{"a":1,"a":2}'))[0], 400)
            self.assertEqual(asyncio.run(post(app, b"{}", size=1024**2 + 1))[0], 413)
            self.assertEqual(asyncio.run(post(app, json.dumps(fixture.braking_request(now=99.)).encode()))[0], 422)
            with self.assertRaises(ValueError):
                service.decide({**payload, "algorithmVersionId": None})
