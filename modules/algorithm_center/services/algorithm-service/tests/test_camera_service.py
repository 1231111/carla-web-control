"""I1 process ownership, model binding and bounded HTTPS admission, without live inputs."""
import asyncio
from importlib import import_module
import threading
import time
import unittest
from unittest.mock import Mock, patch

from cluster_runtime.camera_profiles import get_model_profile
from cluster_runtime.camera_wire import INFER_PATH, MAX_REQUEST_BYTES, MEDIA_TYPE, READY_PATH
from cluster_runtime.transport import service_app
from cluster_runtime.testing import version_headers

import importlib.util
import sys
from pathlib import Path
_PROJECT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("_aw_hil_algorithm_main", _PROJECT / "main.py")
service = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(service)
camera = import_module("_aw_hil_algorithm_service.application.inference.camera")
process = import_module("_aw_hil_algorithm_service.infrastructure.camera_process")
TOKEN = "i1-camera-isolated-test"


async def call(app, path, body=b"", *, token=TOKEN, size=None, media=MEDIA_TYPE, extra=()):
    headers = version_headers() + [(b"authorization", ("Bearer " + token).encode()),
               (b"content-type", media.encode()),
               (b"content-length", str(len(body) if size is None else size).encode()), *extra]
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
               "method": "POST" if path == INFER_PATH else "GET",
               "scheme": "https", "http_version": "1.1", "path": path,
               "query_string": b"", "headers": headers}, receive, send)
    return sent[0]["status"], b"".join(row.get("body", b"") for row in sent)


class CameraAdmissionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = service_app("algorithm-runtime", TOKEN)
        self.camera = Mock()
        self.camera.ready.return_value = {"type": "ready"}
        self.camera.infer.return_value = b"response"
        service.add_camera_routes(self.app, self.camera)

    async def test_authorization_and_length_checks_precede_worker_access(self):
        self.assertEqual((await call(self.app, READY_PATH, token="wrong"))[0], 401)
        self.camera.ready.assert_not_called()
        for expected, params in [
                (415, {"media": "image/png"}), (413, {"size": MAX_REQUEST_BYTES + 1}),
                (400, {"extra": [(b"content-length", b"2")]}),
                (415, {"extra": [(b"content-encoding", b"gzip")]}),
                (400, {"size": 3}), (413, {"size": 1})]:
            with self.subTest(params=params):
                self.assertEqual((await call(self.app, INFER_PATH, b"ab", **params))[0], expected)
        self.camera.infer.assert_not_called()
        self.assertEqual(await call(self.app, INFER_PATH, b"ab"), (200, b"response"))

    async def test_one_outstanding_frame_does_not_block_loop_or_queue_a_second(self):
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def delayed(*_):
            loop.call_soon_threadsafe(started.set)
            if not release.wait(2):
                raise TimeoutError()
            return b"response"

        self.camera.infer.side_effect = delayed
        async with self.app.router.lifespan_context(self.app):
            first = asyncio.create_task(call(self.app, INFER_PATH, b"a"))
            try:
                await asyncio.wait_for(started.wait(), 1)
                self.assertEqual((await call(self.app, INFER_PATH, b"b"))[0], 503)
                self.assertEqual((await call(self.app, READY_PATH))[0], 503)
                self.assertEqual((await call(self.app, "/internal/v1/capabilities"))[0], 200)
                self.camera.infer.assert_called_once()
            finally:
                release.set()
                self.assertEqual(await first, (200, b"response"))
        self.camera.close.assert_called_once()

    async def test_unavailable_model_returns_no_partial_frame_and_allows_renewed_handshake(self):
        self.camera.infer.side_effect = RuntimeError("private engine details")
        status, body = await call(self.app, INFER_PATH, b"a")
        self.assertEqual(status, 503)
        self.assertNotIn(b"private", body)
        self.assertEqual((await call(self.app, READY_PATH))[0], 200)


class CameraWorkerTests(unittest.TestCase):
    def test_request_cannot_choose_another_model_and_worker_errors_invalidate_session(self):
        profile = get_model_profile("yolox_s")
        worker = Mock(profile=profile, threads=4)
        inference = camera.CameraInference(worker)
        deadline = time.monotonic() + 10
        header = {"request_id": "id", "model_profile": profile.metadata(intra_op_threads=1)}
        with patch.object(camera, "decode_request", return_value=(header, b"pixels")):
            with self.assertRaises(ValueError):
                inference.infer(b"request", deadline)
            worker.exchange.assert_not_called()
            header["model_profile"] = profile.metadata(intra_op_threads=4)
            worker.exchange.return_value = ({"type": "result"}, b"jpeg")
            with patch.object(camera, "encode_result", return_value=b"ok") as encode:
                self.assertEqual(inference.infer(b"request", deadline), b"ok")
                encode.assert_called_once_with({"type": "result", **header}, b"jpeg")
            worker.exchange.side_effect = EOFError()
            with self.assertRaises(RuntimeError):
                inference.infer(b"request", deadline)
            worker.close.assert_called_once()

    def test_lazy_worker_must_handshake_and_is_reused_and_reaped(self):
        profile = get_model_profile("yolox_nano")
        worker = process.CameraProcess(profile, 1)
        deadline = time.monotonic() + 20
        handshake = {"type": "ready", **profile.metadata(intra_op_threads=1)}
        with patch.object(process.subprocess, "Popen") as launch, \
                patch.object(process, "_receive_packet", return_value=(handshake, b"")) as receive:
            child = launch.return_value
            child.poll.return_value = None
            with self.assertRaises(RuntimeError):
                worker.exchange({}, b"", deadline)
            launch.assert_not_called()
            self.assertEqual(worker.ready(deadline), handshake)
            self.assertEqual(worker.ready(deadline), handshake)
            launch.assert_called_once()
            receive.assert_called_once()
            worker.close()
            worker.close()
            child.terminate.assert_called_once()
            child.wait.assert_called_once()
            child.stdin.close.assert_called_once()
            child.stdout.close.assert_called_once()
