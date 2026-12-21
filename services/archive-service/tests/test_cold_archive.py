"""L1 tests use the fixed historical v1 packet, a private temp disk and in-memory HTTP."""

import sys as _sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parents[3]
_sys.path.extend([str(_ROOT / 'services/simulation-service'), str(_ROOT / 'services/simulation-service/tests'), str(_ROOT / 'services/simulation-service/tools')])
import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parents[1])]

from cold_archive import application, infrastructure
from cold_archive.application import ColdArchive
from cold_archive.api import create_app
from cluster_runtime.raw_contracts import encode_json
from cluster_runtime.packet_files import LocalRawArchiveStorage
from test_raw_archive_storage import MANIFEST, PACKET, PIXEL, ROW


RUN = json.loads(MANIFEST)["runId"]
RECEIPT = {"runId": RUN, "manifestSha256": hashlib.sha256(MANIFEST).hexdigest(),
           "productionAccepted": False}
WRITE_TOKEN, READ_TOKEN = "a" * 64, "b" * 64


class ColdArchiveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.archive = ColdArchive(self.root)
        self.packet = self.root / RUN / "camera-0000000000000101.packet"

    def put(self, packet=PACKET):
        return self.archive.put(RUN, "camera", 101, packet)

    def assert_hidden(self):
        with self.assertRaises(FileNotFoundError):
            self.archive.reader.manifest(RUN)
        with self.assertRaises(FileNotFoundError):
            self.archive.reader.read_sample(RUN, "camera", 101)

    def test_interrupted_upload_idempotent_seal_restart_and_exact_bytes(self):
        expected = {"sha256": json.loads(ROW)["sha256"]}
        self.assertEqual(self.put(), expected)
        self.assert_hidden()
        self.archive = ColdArchive(self.root)
        self.assertEqual(self.put(), expected)
        self.assertEqual(self.archive.seal(RUN, MANIFEST), RECEIPT)
        self.archive = ColdArchive(self.root)
        self.assertEqual(self.put(), expected)
        self.assertEqual(self.archive.seal(RUN, MANIFEST), RECEIPT)
        self.assertEqual(self.packet.read_bytes(), PACKET)
        self.assertEqual((self.root / RUN / "manifest.json").read_bytes(), MANIFEST)
        self.assertEqual(self.archive.reader.manifest(RUN), json.loads(MANIFEST))
        self.assertEqual(self.archive.reader.read_sample(RUN, "camera", 101), (json.loads(ROW), PIXEL))

    def test_rejects_bad_packet_identity_digest_and_trailing_bytes(self):
        for body in (PACKET[:3], PACKET + b"!", PACKET[:-1] + b"!", PACKET.replace(b"101", b"102", 1)):
            with self.subTest(length=len(body)), self.assertRaises(ValueError):
                self.put(body)
        self.assertFalse(self.packet.exists())
        self.assert_hidden()

    def test_manifest_must_match_all_stored_objects_and_confirmed_coverage(self):
        with self.assertRaises(FileExistsError):
            self.archive.seal(RUN, MANIFEST)
        self.put()
        with self.assertRaises(FileExistsError):
            self.archive.seal(RUN, MANIFEST.replace(b"9.05", b"9.06"))
        with self.assertRaises(ValueError):
            self.archive.seal(RUN, MANIFEST.replace(b'"complete"', b'"failed"'))
        with self.assertRaises(ValueError):
            self.archive.seal(RUN, MANIFEST.replace(b'"endFrame":101', b'"endFrame":102'))
        self.archive.put(RUN, "camera", 102, PACKET.replace(b'"frame":101', b'"frame":102'))
        with self.assertRaises(FileExistsError):
            self.archive.seal(RUN, MANIFEST)
        self.assert_hidden()

    def test_partial_coverage_remains_partial(self):
        doc = json.loads(MANIFEST)
        doc.update(status="partial", endFrame=103)
        doc["sensors"][0].update(missingCount=2, missingFrameRanges=[[102, 103]])
        self.put()
        self.archive.seal(RUN, encode_json(doc))
        self.assertEqual(self.archive.reader.manifest(RUN), doc)
        with self.assertRaises(FileNotFoundError):
            self.archive.reader.read_sample(RUN, "camera", 102)

    def test_concurrent_conflicting_put_cannot_replace_the_winner(self):
        candidates = [PACKET, PACKET.replace(b"9.05", b"9.06")]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(self.put, candidate) for candidate in candidates]
        self.assertEqual(sum(isinstance(job.exception(), FileExistsError) for job in results), 1)
        winner, = [index for index, job in enumerate(results) if job.exception() is None]
        self.assertEqual(self.packet.read_bytes(), candidates[winner])

    def test_publication_failure_is_invisible_and_retryable(self):
        self.put()
        with patch.object(LocalRawArchiveStorage, "publish_manifest", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.archive.seal(RUN, MANIFEST)
        self.archive = ColdArchive(self.root)
        self.assert_hidden()
        self.assertEqual(self.archive.seal(RUN, MANIFEST), RECEIPT)

    def test_native_byte_limit_survives_restart_and_duplicate_does_not_consume_credit(self):
        self.assertEqual(application.RUN_BYTES, 1024**3)
        second = PACKET.replace(b'"frame":101', b'"frame":102')
        third = PACKET.replace(b'"frame":101', b'"frame":103')
        with patch.object(application, "RUN_BYTES", 2 * len(PIXEL)):
            self.put()
            self.archive = ColdArchive(self.root)
            self.put()
            self.archive.put(RUN, "camera", 102, second)
            self.archive.put(RUN, "camera", 102, second)
            with self.assertRaisesRegex(ValueError, "capacity"):
                self.archive.put(RUN, "camera", 103, third)
            self.archive = ColdArchive(self.root)
            with self.assertRaisesRegex(ValueError, "capacity"):
                self.archive.put(RUN, "camera", 103, third)
        self.assertEqual(len(list(self.packet.parent.glob("*.packet"))), 2)
        self.assert_hidden()

    def test_concurrent_frames_compete_for_the_last_native_bytes(self):
        with patch.object(application, "RUN_BYTES", len(PIXEL)), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.put)
            second = pool.submit(self.archive.put, RUN, "camera", 102, PACKET.replace(b'"frame":101', b'"frame":102'))
            errors = [first.exception(), second.exception()]
        self.assertEqual(errors.count(None), 1)
        self.assertEqual(sum(isinstance(exc, ValueError) for exc in errors), 1)
        self.assertEqual(len(list(self.packet.parent.glob("*.packet"))), 1)

    def test_unconfirmed_rename_recovers_usage_and_releases_reservation(self):
        original = LocalRawArchiveStorage.write_packet

        def lost_receipt(directory, packet):
            original(directory, packet)
            raise OSError("receipt lost after replace")

        with patch.object(application, "RUN_BYTES", len(PIXEL)):
            with patch.object(LocalRawArchiveStorage, "write_packet", side_effect=lost_receipt):
                with self.assertRaisesRegex(OSError, "receipt lost"):
                    self.put()
            self.assertEqual(self.archive.files.reserved, 0)
            self.put()
            with self.assertRaisesRegex(ValueError, "capacity"):
                self.archive.put(RUN, "camera", 102, PACKET.replace(b'"frame":101', b'"frame":102'))

    def test_simultaneous_runs_share_disk_reservations_until_write_finishes(self):
        self.assertEqual(infrastructure.DISK_RESERVE, 256 * 1024**2)
        other = str(uuid4())
        while self.archive._lock(other) is self.archive._lock(RUN):
            other = str(uuid4())
        entered, release = Event(), Event()
        original = LocalRawArchiveStorage.write_packet

        def hold(directory, packet):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("fixture writer not released")
            return original(directory, packet)

        space = SimpleNamespace(free=infrastructure.DISK_RESERVE + len(PACKET) + 1)
        with patch("shutil.disk_usage", return_value=space):
            with patch.object(LocalRawArchiveStorage, "write_packet", side_effect=hold), ThreadPoolExecutor(1) as pool:
                pending = pool.submit(self.put)
                try:
                    self.assertTrue(entered.wait(2))
                    with self.assertRaisesRegex(OSError, "disk reserve"):
                        self.archive.put(other, "camera", 101, PACKET)
                    self.assertFalse((self.root / other).exists())
                finally:
                    release.set()
                pending.result(timeout=3)
            self.archive.put(other, "camera", 101, PACKET)

    def test_full_disk_blocks_new_objects_and_manifest_but_not_verified_retries(self):
        space = SimpleNamespace(free=infrastructure.DISK_RESERVE + len(PACKET))
        with patch("shutil.disk_usage", return_value=space):
            with self.assertRaisesRegex(OSError, "disk reserve"):
                self.put()
            self.assertFalse(self.packet.exists())
            space.free += 1
            self.put()
            space.free = 0
            self.put()
            with self.assertRaisesRegex(OSError, "disk reserve"):
                self.archive.seal(RUN, MANIFEST)
            self.assert_hidden()
            self.assertFalse((self.packet.parent / "manifest.sha256").exists())
            space.free = infrastructure.DISK_RESERVE + len(MANIFEST) + 65
            self.archive.seal(RUN, MANIFEST)
            space.free = 0
            self.assertEqual(self.archive.seal(RUN, MANIFEST), RECEIPT)

    def test_published_run_rejects_additions_and_rebinding(self):
        self.put()
        self.archive.seal(RUN, MANIFEST)
        with self.assertRaises(FileExistsError):
            self.put(PACKET.replace(b"9.05", b"9.06"))
        with self.assertRaises(FileExistsError):
            self.archive.put(RUN, "camera", 102, PACKET.replace(b'"frame":101', b'"frame":102'))
        with self.assertRaises(FileExistsError):
            self.archive.seal(RUN, MANIFEST.replace(b'"generation":6', b'"generation":7'))
        self.assertEqual(self.archive.reader.manifest(RUN), json.loads(MANIFEST))

    def test_disk_corruption_cannot_be_sealed_replayed_or_acknowledged(self):
        self.put()
        self.packet.write_bytes(PACKET[:-1] + b"!")
        with self.assertRaises(FileExistsError):
            self.archive.seal(RUN, MANIFEST)
        self.assert_hidden()
        self.packet.write_bytes(PACKET)
        self.archive.seal(RUN, MANIFEST)
        self.packet.write_bytes(PACKET[:-1] + b"!")
        with self.assertRaises(ValueError):
            self.archive.reader.read_sample(RUN, "camera", 101)
        with self.assertRaises(FileExistsError):
            self.archive.seal(RUN, MANIFEST)
        (self.root / RUN / "manifest.json").write_bytes(MANIFEST.replace(b'"generation":6', b'"generation":7'))
        with self.assertRaises(ValueError):
            self.archive.reader.manifest(RUN)


class ColdArchiveHttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_writer_uploads_and_only_reader_replays_published_bytes(self):
        root = self.enterContext(TemporaryDirectory())
        app = create_app(root, WRITE_TOKEN, READ_TOKEN)

        async def call(method, suffix, token, body=b""):
            sent, received = [], False

            async def receive():
                nonlocal received
                if received:
                    await asyncio.Event().wait()
                received = True
                return {"type": "http.request", "body": body, "more_body": False}

            async def send(message):
                sent.append(message)

            path = f"/internal/v1/runs/{RUN}/{suffix}"
            await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                       "scheme": "https", "http_version": "1.1", "method": method,
                       "path": path, "raw_path": path.encode(), "query_string": b"",
                       "headers": [(b"authorization", f"Bearer {token}".encode()),
                                   (b"content-length", str(len(body)).encode())],
                       "client": ("127.0.0.1", 1), "server": ("fixture", 18106)}, receive, send)
            return sent[0]["status"], b"".join(event.get("body", b"") for event in sent[1:])

        obj, sample = "objects/camera/101", "streams/camera/packets/101"
        self.assertEqual((await call("PUT", obj, READ_TOKEN, PACKET))[0], 401)
        self.assertEqual((await call("GET", "raw-manifest", WRITE_TOKEN))[0], 401)
        status, response = await call("PUT", obj, WRITE_TOKEN, PACKET)
        self.assertEqual((status, json.loads(response)), (200, {"sha256": json.loads(ROW)["sha256"]}))
        self.assertEqual((await call("GET", sample, READ_TOKEN))[0], 404)
        self.assertEqual((await call("POST", "manifests", READ_TOKEN, MANIFEST))[0], 401)
        status, response = await call("POST", "manifests", WRITE_TOKEN, MANIFEST)
        self.assertEqual((status, json.loads(response)), (200, RECEIPT))
        self.assertEqual(await call("GET", sample, READ_TOKEN), (200, PACKET))
        status, response = await call("GET", "raw-manifest", READ_TOKEN)
        self.assertEqual((status, json.loads(response)), (200, json.loads(MANIFEST)))
        self.assertEqual((await call("GET", "streams/camera/packets/102", READ_TOKEN))[0], 404)
        (Path(root) / RUN / "camera-0000000000000101.packet").unlink()
        self.assertEqual((await call("GET", sample, READ_TOKEN))[0], 503)
        self.assertEqual((await call("PUT", obj, WRITE_TOKEN, PACKET))[0], 503)
        self.assertEqual((await call("POST", "manifests", WRITE_TOKEN, MANIFEST))[0], 503)
        (Path(root) / RUN / "manifest.sha256").unlink()
        self.assertEqual((await call("GET", "raw-manifest", READ_TOKEN))[0], 503)
        self.assertEqual((await call("GET", sample, READ_TOKEN))[0], 503)
