"""Actual ASGI boundaries over isolated preparation service/kernel/gate."""
import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import uuid

from fastapi import FastAPI

from application.runtime.execution_service import ExecutionService
from application.runtime.mutation_gate import MutationGate
from interfaces.http import engine_execution_controller as controller
from test_authoring_inputs import PLAN, PLAN_HASH, PLAN_RAW, ROAD

KEY = "isolated-authoring-execution-credential-32-chars"
PREFIX = "/api/engine/execution"


async def asgi(app, method, url, *, raw=b"", chunks=None, headers=None, receive_override=None):
    messages, consumed = [], []
    parts = list(chunks) if chunks is not None else [raw]
    sequence = iter(enumerate(parts))
    async def receive():
        if receive_override:
            return await receive_override()
        index, part = next(sequence)
        consumed.append(len(part))
        return {"type": "http.request", "body": part, "more_body": index + 1 < len(parts)}
    async def send(message): messages.append(message)
    location = urlsplit(url)
    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
               "scheme": "http", "path": location.path, "raw_path": location.path.encode(),
               "query_string": location.query.encode(), "root_path": "", "headers": headers or [],
               "client": ("isolated", 1), "server": ("isolated", 80)}, receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    body = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return start["status"], json.loads(body), consumed


class Provider:
    def capabilities(self):
        return {"runLifecycle": True, "authoringPreparation": True}
    def capture_scene(self, scene_id, name):
        return {"sceneId": scene_id, "name": name}


class AuthoringHttpTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.source = {"schemaVersion": "aw-hil.authoring-preparation-source/1", "worldConnected": True,
                       "gatewayId": str(uuid.uuid4()), "source": {"worldId": "1", "egoId": None, "cameraId": None},
                       "sensors": [], "capabilities": {"runLifecycle": True}, "clock": {"frame": 1, "simulationTime": 0.0, "ageMs": 0}}
        self.gate = MutationGate(lambda: self.source["source"])
        self.native_reads = []
        self.capture = lambda: self.native_reads.append("sdk-read") or deepcopy(self.source)
        self.service = ExecutionService(lambda: {"connected": False}, Provider(), self.gate, enabled=True,
            read_preparation_session=lambda: self.source, capture_preparation_source=lambda: self.capture())
        self.app = FastAPI()
        self.app.include_router(controller.create_engine_execution_router(self.service, execution_key=KEY, enabled=True))
        self.binding = {"runRecordId": "record", "runId": "run", "scenarioVersionId": "v", "sceneSnapshotHash": "a" * 64,
                        "algorithmVersionId": "algo@1", "algorithmSnapshotHash": "b" * 64,
                        **{key: deepcopy(self.source[key]) for key in ("gatewayId", "source", "sensors")}, "authoringPlanHash": PLAN_HASH}

    def headers(self, media=None):
        return [(b"x-aistar-execution-key", KEY.encode())] + ([(b"content-type", media.encode())] if media else [])

    def acquire(self):
        result = self.service.lease({"requestId": str(uuid.uuid4()), "binding": self.binding, "ttl": 30})
        self.assertEqual("succeeded", result["status"], result)
        self.lease = result["lease"]

    def input_url(self, kind="plan", digest=PLAN_HASH, fence=None, lease_id=None):
        return (PREFIX + f"/authoring-inputs/{lease_id or self.lease['leaseId']}/{fence or self.lease['fence']}/{digest}"
                + "?kind=" + kind)

    async def test_preparation_source_requires_empty_object_and_does_not_claim_lease(self):
        status, result, _ = await asgi(self.app, "POST", PREFIX + "/preparation-source", raw=b"{}", headers=self.headers())
        self.assertEqual(200, status); self.assertEqual(self.source, result)
        self.assertEqual(["sdk-read"], self.native_reads)
        self.assertIsNone(self.service.status()["lease"]); self.assertFalse(self.gate.snapshot()["owned"])
        for raw in (b'{"spawn":true}', b'{"x":1,"x":2}', b'[]', b'{"x":NaN}'):
            status, _result, _ = await asgi(self.app, "POST", PREFIX + "/preparation-source", raw=raw, headers=self.headers())
            self.assertEqual(400, status)
        self.assertEqual(["sdk-read"], self.native_reads)
        self.acquire()
        status, result, _ = await asgi(self.app, "POST", PREFIX + "/preparation-source", raw=b"{}", headers=self.headers())
        self.assertEqual((409, "mutation_busy"), (status, result["code"]))

    async def test_credential_is_required_and_duplicate_headers_are_ambiguous(self):
        self.acquire()
        for url, method, media, raw in ((PREFIX + "/preparation-source", "POST", None, b"{}"),
                                       (self.input_url(), "PUT", "application/json", PLAN_RAW)):
            candidates = [[], [(b"x-aistar-execution-key", b"wrong")],
                          [(b"x-aistar-execution-key", KEY.encode()), (b"x-aistar-execution-key", b"wrong")]]
            for headers in candidates:
                if media: headers = [*headers, (b"content-type", media.encode())]
                status, result, consumed = await asgi(self.app, method, url, raw=raw, headers=headers)
                self.assertEqual((401, "unauthorized"), (status, result["code"]))
                self.assertEqual([], consumed)

    async def test_disabled_execution_never_observes_or_receives_large_inputs(self):
        self.acquire()
        disabled = FastAPI()
        disabled.include_router(controller.create_engine_execution_router(self.service, execution_key=KEY, enabled=False))
        for method, url, media in (("POST", PREFIX + "/preparation-source", None),
                                   ("PUT", self.input_url(), "application/json")):
            status, result, consumed = await asgi(disabled, method, url, raw=PLAN_RAW, headers=self.headers(media))
            self.assertEqual((503, "execution_disabled"), (status, result["code"]))
            self.assertEqual([], consumed)
        self.assertEqual([], self.native_reads)

    async def test_inputs_are_exact_staged_readbacks_and_repeated_bytes_do_not_write_world(self):
        self.acquire()
        for digest, kind, raw, media in ((PLAN_HASH, "plan", PLAN_RAW, "application/json"),
                                        (PLAN["road"]["fileSha256"], "road", ROAD, "application/xml")):
            status, result, _ = await asgi(self.app, "PUT", self.input_url(kind, digest), chunks=[raw[:3], raw[3:]], headers=self.headers(media))
            self.assertEqual(200, status); self.assertTrue(result["stored"]); self.assertFalse(result["replayed"])
            status, repeated, _ = await asgi(self.app, "PUT", self.input_url(kind, digest), raw=raw, headers=self.headers(media))
            self.assertEqual(200, status); self.assertTrue(repeated["replayed"])
        self.assertEqual([], self.native_reads)
        self.assertEqual(ROAD, self.service._authoring_inputs.read()["road"])

    async def test_wrong_kind_media_digest_lease_and_fence_cannot_stage(self):
        self.acquire()
        for url, media, raw, expected in ((self.input_url() + "&kind=road", "application/json", PLAN_RAW, 400),
                                         (self.input_url("unknown"), "application/json", PLAN_RAW, 400),
                                         (self.input_url(), "application/xml", PLAN_RAW, 415),
                                         (self.input_url(digest="c" * 64), "application/json", PLAN_RAW, 422),
                                         (self.input_url(fence=99), "application/json", PLAN_RAW, 409),
                                         (self.input_url(lease_id=str(uuid.uuid4())), "application/json", PLAN_RAW, 409)):
            status, _result, _ = await asgi(self.app, "PUT", url, raw=raw, headers=self.headers(media))
            self.assertEqual(expected, status, url)
        self.assertIsNone(self.service._authoring_inputs._plan)

    async def test_stream_limits_reject_on_crossing_chunk_without_reading_tail(self):
        self.acquire()
        for kind, maximum, media in (("plan", 4 * 1024 * 1024, "application/json"), ("road", 2 * 1024 * 1024, "application/xml")):
            chunks = [b"x" * maximum, b"x", b"must-not-read"]
            status, result, consumed = await asgi(self.app, "PUT", self.input_url(kind), chunks=chunks, headers=self.headers(media))
            self.assertEqual((413, "authoring_input_too_large"), (status, result["code"]))
            self.assertEqual([maximum, 1], consumed)
        self.assertIsNone(self.service._authoring_inputs._plan)

    async def test_exact_plan_and_road_budgets_are_not_reduced(self):
        road = b"x" * (2 * 1024 * 1024)
        plan = {**deepcopy(PLAN), "road": {"fileSha256": sha256(road).hexdigest(), "bytes": len(road)}, "padding": ""}
        from application.runtime.authoring_inputs import canonical
        base = canonical(plan); plan["padding"] = "x" * (4 * 1024 * 1024 - len(base))
        raw = canonical(plan)
        self.assertEqual(4 * 1024 * 1024, len(raw))
        self.binding["authoringPlanHash"] = sha256(raw).hexdigest(); self.acquire()
        status, result, _ = await asgi(self.app, "PUT", self.input_url(digest=self.binding["authoringPlanHash"]), raw=raw, headers=self.headers("application/json"))
        self.assertEqual(200, status, result)
        status, result, _ = await asgi(self.app, "PUT", self.input_url("road", sha256(road).hexdigest()), raw=road, headers=self.headers("application/xml"))
        self.assertEqual(200, status, result)

    async def test_stream_timeout_is_bounded_without_staging_partial_bytes(self):
        self.acquire()
        async def stalled(): await asyncio.Event().wait()
        original_timeout = asyncio.timeout
        # Inject time in the test, preserving the product's original 15s budget.
        with patch.object(controller.asyncio, "timeout", side_effect=lambda _seconds: original_timeout(.01)):
            status, result, _ = await asgi(self.app, "PUT", self.input_url(), headers=self.headers("application/json"), receive_override=stalled)
        self.assertEqual((408, "authoring_input_timeout"), (status, result["code"]))
        self.assertIsNone(self.service._authoring_inputs._plan)

    async def test_cancelled_native_observer_keeps_slot_and_blocks_lease_until_actual_read_finishes(self):
        entered, release = threading.Event(), threading.Event()
        def blocked():
            entered.set()
            if not release.wait(2): raise RuntimeError("test did not release native reader")
            return deepcopy(self.source)
        self.capture = blocked
        task = asyncio.create_task(asgi(self.app, "POST", PREFIX + "/preparation-source", raw=b"{}", headers=self.headers()))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
            status, result, _ = await asgi(self.app, "POST", PREFIX + "/preparation-source", raw=b"{}", headers=self.headers())
            self.assertEqual((409, "native_capture_busy"), (status, result["code"]))
            status, _result, _ = await asgi(self.app, "GET", PREFIX + "/status", headers=self.headers())
            self.assertEqual(200, status)
            claim = self.service.lease({"requestId": str(uuid.uuid4()), "binding": self.binding, "ttl": 30})
            self.assertEqual(("rejected", "mutation_busy"), (claim["status"], claim["code"]))
        finally:
            release.set()
            async with asyncio.timeout(1):
                while self.gate.snapshot()["legacyInFlight"]:
                    await asyncio.sleep(.001)

    async def test_native_response_timeout_keeps_reader_slot_until_actual_completion(self):
        entered, release = threading.Event(), threading.Event()
        def blocked():
            entered.set()
            if not release.wait(2): raise RuntimeError("test did not release native reader")
            return deepcopy(self.source)
        self.capture = blocked
        original_wait = asyncio.wait_for
        async def short_response(awaitable, timeout):
            return await original_wait(awaitable, min(timeout, .02))
        try:
            with patch.object(controller.asyncio, "wait_for", side_effect=short_response):
                status, result, _ = await asgi(self.app, "POST", PREFIX + "/preparation-source", raw=b"{}", headers=self.headers())
            self.assertTrue(entered.is_set())
            self.assertEqual((503, "native_capture_timeout"), (status, result["code"]))
            status, result, _ = await asgi(self.app, "POST", PREFIX + "/preparation-source", raw=b"{}", headers=self.headers())
            self.assertEqual((409, "native_capture_busy"), (status, result["code"]))
        finally:
            release.set()
            async with asyncio.timeout(1):
                while self.gate.snapshot()["legacyInFlight"]:
                    await asyncio.sleep(.001)


if __name__ == "__main__": unittest.main()
