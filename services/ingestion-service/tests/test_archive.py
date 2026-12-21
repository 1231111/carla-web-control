"""C1 storage tests. Only isolated temporary v1 directories are used."""

import sys as _sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parents[3]
_sys.path.extend([str(_ROOT / 'services/simulation-service'), str(_ROOT / 'services/simulation-service/tests'), str(_ROOT / 'services/simulation-service/tools')])
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT.parents[1]))
sys.path.insert(0, str(PROJECT))
from cluster_runtime.data_http import own_directory
from cluster_runtime.raw_contracts import RAW_SENSOR_SCHEMA, RawPacket, encode_json
from ingestion import application
from ingestion.application import ArchiveIngest
from ingestion.api import create_app
from test_raw_archive_storage import MANIFEST, PACKET as WIRE_PACKET, ROW


CAMERA = {"kind": "camera", "sensorId": 35, "parentId": 27, "generation": 6}
PACKET = RawPacket("camera", 101, 9.05, encode_json({
    "format": "carla-camera-bgra8", "width": 1, "height": 1}), b"BGRA")


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.service = ArchiveIngest(self.root, disk_reserve_bytes=0)
        self.run_id = str(uuid4())
        self.binding = {"runId": self.run_id, "gatewayId": str(uuid4()), "recordId": str(uuid4()),
                        "source": {"worldId": "10810360700293057947", "egoId": 27, "cameraId": 35}}

    def begin(self, **kwargs):
        sensors = kwargs.get("sensors", [{**CAMERA, "everyFrame": True}])
        self.grant = self.service.begin(self.binding, 100, sensors, 0)
        self.auth = self.run_id, self.grant
        self.assertTrue(self.service.exists(self.run_id))
        return self.grant

    def document(self, *samples, status="complete", end=101):
        return {"schemaVersion": RAW_SENSOR_SCHEMA, **deepcopy(self.binding),
                "startFrame": 100, "endFrame": end, "status": status, "sensors": [
                    {**CAMERA, "samples": list(samples), "droppedCount": 0,
                     "missingCount": 0 if samples else 1, "missingFrameRanges": [] if samples else [[101, 101]]}]}

    def publish(self, document):
        digest = self.service.stage_manifest(*self.auth, document)
        self.assertEqual(digest, hashlib.sha256(encode_json(document)).hexdigest())
        self.service.publish_manifest(*self.auth, digest, time.time() + 10)

    def test_tier_and_owner_exclusion_survive_reopen(self):
        with own_directory(self.root, "ingest"):
            with self.assertRaises(OSError), own_directory(self.root, "ingest"):
                self.fail("The same directory was opened twice")
        with own_directory(self.root, "ingest"):
            self.assertTrue(self.root.is_dir())
        with self.assertRaises(ValueError), own_directory(self.root, "archive"):
            self.fail("Reopened an ingest tier as an archive")

    def test_hot_manifest_mutation_is_not_a_valid_replay(self):
        self.begin()
        doc = self.document(self.service.write_packet(*self.auth, PACKET))
        self.publish(doc)
        doc["gatewayId"] = str(uuid4())
        (self.root / self.run_id / "manifest.json").write_bytes(encode_json(doc))
        with self.assertRaisesRegex(OSError, "digest mismatch"):
            self.service.reader.read_sample(self.run_id, "camera", 101)

    def test_monotonic_seal_deadline_rejects_late_request_despite_slow_wall_clock(self):
        self.begin()
        digest = self.service.stage_manifest(*self.auth, self.document(status="partial"))
        with patch.object(application.time, "monotonic", return_value=time.monotonic() + 2):
            with self.assertRaises(TimeoutError):
                self.service.publish_manifest(*self.auth, digest, time.time() + 10, .75)
        with self.assertRaises(FileNotFoundError):
            self.service.reader.manifest(self.run_id)
        with self.assertRaises(FileNotFoundError):
            self.service.receipt(self.run_id)

    def test_receipt_grant_and_sealed_bytes_survive_reader_restart(self):
        self.begin()
        self.assertNotIn(str(self.root), self.grant)
        row = self.service.write_packet(*self.auth, PACKET)
        self.assertEqual(row["sha256"], hashlib.sha256(PACKET.data).hexdigest())
        doc = self.document(row)
        digest = self.service.stage_manifest(*self.auth, doc)
        self.assertEqual(digest, self.service.stage_manifest(*self.auth, doc))
        with self.assertRaises(FileNotFoundError):
            self.service.reader.manifest(self.run_id)
        with self.assertRaises(FileExistsError):
            self.service.discard_packet(*self.auth, "camera", 101)
        with self.assertRaises(FileExistsError):
            self.service.stage_manifest(*self.auth, {**doc, "status": "failed"})
        with self.assertRaises(ValueError):
            self.service.publish_manifest(*self.auth, "0" * 64, time.time() + 10)
        self.service.publish_manifest(*self.auth, digest, time.time() + 10)
        with self.assertRaises(FileNotFoundError):
            self.service.write_packet(*self.auth, replace(PACKET, data=b"swap"))
        with self.assertRaises(FileNotFoundError):
            self.service.discard_packet(*self.auth, "camera", 101)
        restarted = ArchiveIngest(self.root)
        with self.assertRaises(FileExistsError):
            restarted.begin(self.binding, 100, [], 0)
        self.assertEqual(restarted.reader.manifest(self.run_id), doc)
        self.assertEqual(restarted.reader.read_sample(self.run_id, "camera", 101), (row, PACKET.data))

    def test_interrupted_run_and_abandon_cannot_be_resumed(self):
        self.begin()
        restarted = ArchiveIngest(self.root)
        with self.assertRaises(FileNotFoundError):
            restarted.write_packet(*self.auth, PACKET)
        with self.assertRaises(FileExistsError):
            restarted.begin(self.binding, 100, [], 0)
        self.service.abandon(*self.auth)
        with self.assertRaises(FileNotFoundError):
            self.service.reader.manifest(self.run_id)
        with self.assertRaises(FileExistsError):
            self.begin()
        other = {**self.binding, "runId": str(uuid4())}
        new = self.service.begin(other, 100, [], 0)
        self.assertNotEqual(new, self.grant)
        with self.assertRaises(PermissionError):
            self.service.abandon(other["runId"], self.grant)

    def test_unknown_run_wrong_grant_and_stale_binding(self):
        self.begin()
        for operation, args in [(self.service.write_packet, (PACKET,)),
                                (self.service.discard_packet, ("camera", 101)),
                                (self.service.stage_manifest, ({},)),
                                (self.service.publish_manifest, ("0" * 64, time.time() + 1)),
                                (self.service.abandon, ())]:
            with self.subTest(operation=operation.__name__), self.assertRaises(PermissionError):
                operation(self.run_id, "invalid", *args)
            with self.assertRaises(FileNotFoundError):
                operation(str(uuid4()), self.grant, *args)
        with self.assertRaises(FileExistsError):
            self.service.begin({**self.binding, "runId": str(uuid4())}, 100, [], 0)
        with patch.object(application, "_IDLE_SECONDS", 0):
            with self.assertRaises(FileNotFoundError):
                self.service.write_packet(*self.auth, PACKET)
        self.service.begin({**self.binding, "runId": str(uuid4())}, 100, [], 0)
        with self.assertRaises(FileNotFoundError):
            self.service.reader.manifest(self.run_id)

    def test_strict_identity_and_reserve(self):
        sensor = {**CAMERA, "everyFrame": True}
        for field in ("runId", "gatewayId", "recordId"):
            with self.assertRaises(ValueError):
                self.service.begin({**self.binding, field: "../other"}, 100, [], 0)
        for source in [{"worldId": "01"}, {"worldId": str(2**64)}, {"egoId": True}, {"cameraId": 39}]:
            with self.assertRaises(ValueError):
                self.service.begin({**self.binding, "source": {**self.binding["source"], **source}}, 100, [sensor], 0)
        for sensors in [[sensor, sensor], [{**sensor, "generation": False}], [{**sensor, "parentId": 4}],
                        [{**sensor, "kind": "unknown"}], [{**sensor, "everyFrame": 1}]]:
            with self.assertRaises(ValueError):
                self.begin(sensors=sensors)
        with self.assertRaises(ValueError):
            self.service.begin(self.binding, True, [], 0)
        with self.assertRaises(ValueError):
            ArchiveIngest(self.root, disk_reserve_bytes=-1)
        self.assertFalse(self.service.exists(self.run_id))
        with self.assertRaises(OSError):
            ArchiveIngest(self.root, disk_reserve_bytes=2**60).begin(self.binding, 100, [], 0)

    def test_idempotent_packet_cannot_be_mutated_or_replaced(self):
        self.begin()
        with patch.object(self.service._storage, "write_packet", wraps=self.service._storage.write_packet) as write:
            row = self.service.write_packet(*self.auth, PACKET)
            row["metadata"]["width"] = 200
            row = self.service.write_packet(*self.auth, PACKET)
            self.assertEqual(row["metadata"]["width"], 1)
            for other in [replace(PACKET, timestamp=9.06), replace(PACKET, data=b"ABCD"),
                          replace(PACKET, metadata=encode_json({**row["metadata"], "x": 1}))]:
                with self.assertRaises(FileExistsError):
                    self.service.write_packet(*self.auth, other)
            self.assertEqual(write.call_count, 1)
        self.publish(self.document(row))

    def test_invalid_packet_cannot_consume_admission(self):
        self.begin()
        for changes in [{"frame": 100}, {"frame": True}, {"timestamp": float("inf")}, {"kind": "radar"},
                        {"metadata": b"{}"}, {"metadata": b"null"}, {"metadata": b" " * 2049},
                        {"metadata": b'{"format":"carla-camera-bgra8","width":true,"height":1}'},
                        {"data": b""}, {"data": b"123"}, {"data": b"12345678"}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.service.write_packet(*self.auth, replace(PACKET, **changes))
        self.publish(self.document(self.service.write_packet(*self.auth, PACKET)))

    def test_count_bytes_and_discarded_key_stay_bounded(self):
        self.begin()
        self.service.write_packet(*self.auth, PACKET)
        self.service.discard_packet(*self.auth, "camera", 101)
        self.service.discard_packet(*self.auth, "camera", 101)
        with self.assertRaises(FileExistsError):
            self.service.write_packet(*self.auth, PACKET)
        for limit, value in [("_RUN_BYTES", 7), ("MAX_SAMPLES", 1)]:
            with patch.object(application, limit, value), self.assertRaises(ValueError):
                self.service.write_packet(*self.auth, replace(PACKET, frame=102))
        self.publish(self.document(status="partial"))
        with self.assertRaises(FileNotFoundError):
            self.service.reader.read_sample(self.run_id, "camera", 101)

    def test_manifest_must_match_each_receipt_source_and_coverage(self):
        self.begin()
        row = self.service.write_packet(*self.auth, PACKET)
        doc = self.document(row)
        invalid = [self.document(status="partial"), {**doc, "recordId": str(uuid4())},
                   {**doc, "gatewayId": str(uuid4())}, {**doc, "source": {**doc["source"], "egoId": 99}},
                   {**doc, "startFrame": 99}, {**doc, "status": "partial"}, self.document(row, row)]
        for update in [{"generation": 1}, {"missingCount": None, "missingFrameRanges": None},
                       {"missingCount": 1}, {"droppedCount": 1}]:
            invalid.append({**doc, "sensors": [{**doc["sensors"][0], **update}]})
        for change in [{"sha256": "0"*64}, {"timestamp": 9.06}, {"bytes": 8},
                       {"metadata": {**row["metadata"], "flag": True}}]:
            invalid.append(self.document({**row, **change}, status="failed"))
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.service.stage_manifest(*self.auth, item)
        self.publish(doc)

    def test_diagnostic_can_omit_a_lost_receipt_but_never_exposes_it(self):
        self.begin()
        self.service.write_packet(*self.auth, PACKET)
        self.publish(self.document(status="failed"))
        with self.assertRaises(FileNotFoundError):
            self.service.reader.read_sample(self.run_id, "camera", 101)

    def test_storage_fault_blocks_nonfailed_manifest(self):
        self.begin()
        with patch.object(self.service._storage, "write_packet", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.service.write_packet(*self.auth, PACKET)
        with self.assertRaises(ValueError):
            self.service.stage_manifest(*self.auth, self.document(status="partial"))
        self.publish(self.document(status="failed"))

    def test_timeout_quarantines_even_a_valid_staged_document(self):
        self.begin(sensors=[])
        doc = {**self.document(status="partial"), "sensors": []}
        digest = self.service.stage_manifest(*self.auth, doc)
        with self.assertRaises(ValueError):
            self.service.publish_manifest(*self.auth, digest, float("nan"))
        with self.assertRaises(TimeoutError):
            self.service.publish_manifest(*self.auth, digest, time.time() - 1)
        with self.assertRaises(FileNotFoundError):
            self.service.publish_manifest(*self.auth, digest, time.time() + 10)
        with self.assertRaises(FileNotFoundError):
            self.service.reader.manifest(self.run_id)

    def test_slow_stream_empty_native_packet_has_unknown_coverage(self):
        lidar = {**CAMERA, "kind": "lidar", "sensorId": 40}
        self.begin(sensors=[{**lidar, "everyFrame": False}])
        packet = RawPacket("lidar", 101, 9.05, b'{"format":"carla-lidar-xyzi-f32le"}', b"")
        with self.assertRaises(ValueError):
            self.service.write_packet(*self.auth, replace(packet, data=b"1234"))
        row = self.service.write_packet(*self.auth, packet)
        doc = self.document(row, status="partial")
        doc["sensors"][0].update(**lidar, missingCount=None, missingFrameRanges=None)
        self.publish(doc)
        self.assertEqual(self.service.reader.read_sample(self.run_id, "lidar", 101), (row, b""))

    def test_concurrent_independent_keys_and_duplicate_barrier(self):
        self.begin()
        entered, release = Event(), Event()
        write = self.service._storage.write_packet

        def delayed(directory, packet):
            if packet.frame == 101:
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("test release missing")
            return write(directory, packet)

        with patch.object(self.service._storage, "write_packet", side_effect=delayed) as persist, \
                ThreadPoolExecutor(max_workers=3) as pool:
            first = pool.submit(self.service.write_packet, *self.auth, PACKET)
            try:
                self.assertTrue(entered.wait(2))
                duplicate = pool.submit(self.service.write_packet, *self.auth, PACKET)
                second = pool.submit(self.service.write_packet, *self.auth, replace(PACKET, frame=102, timestamp=9.1))
                row2 = second.result(timeout=2)
                with self.assertRaises(FileExistsError):
                    self.service.stage_manifest(*self.auth, self.document(status="failed"))
                with self.assertRaises(FileExistsError):
                    self.service.discard_packet(*self.auth, "camera", 101)
            finally:
                release.set()
            row = first.result(timeout=2)
            self.assertEqual(row, duplicate.result(timeout=2))
            self.assertEqual(persist.call_count, 2)
        self.publish(self.document(row, row2, end=102))

    def test_abandon_during_write_cannot_acknowledge_or_publish_into_next_run(self):
        self.begin()
        entered, release = Event(), Event()
        write = self.service._storage.write_packet

        def delayed(directory, packet):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test release missing")
            return write(directory, packet)

        with patch.object(self.service._storage, "write_packet", side_effect=delayed), ThreadPoolExecutor(1) as pool:
            pending = pool.submit(self.service.write_packet, *self.auth, PACKET)
            try:
                self.assertTrue(entered.wait(2))
                self.service.abandon(*self.auth)
                previous = self.run_id
                self.run_id = self.binding["runId"] = str(uuid4())
                self.begin()
            finally:
                release.set()
            with self.assertRaises(FileNotFoundError):
                pending.result(timeout=2)
        self.publish(self.document(status="partial"))
        with self.assertRaises(FileNotFoundError):
            self.service.reader.manifest(previous)
        with self.assertRaises(FileNotFoundError):
            self.service.reader.read_sample(self.run_id, "camera", 101)


class IngestHttpTests(unittest.IsolatedAsyncioTestCase):
    def test_ingest_rejects_relative_storage(self):
        with self.assertRaisesRegex(ValueError, "absolute"):
            create_app("relative", "a" * 64, "b" * 64)

    async def test_upload_deadline_and_cancellation_release_all_slots(self):
        app = create_app(self.enterContext(TemporaryDirectory()), "a" * 64, "b" * 64)
        path = "/internal/v1/runs/" + json.loads(MANIFEST)["runId"] + "/streams/camera/packets/101"
        headers = [(b"authorization", b"Bearer " + b"a" * 64), (b"x-run-grant", b"fixture"),
                   (b"content-length", str(len(WIRE_PACKET)).encode())]

        async def upload(started=None):
            sent = []

            async def receive():
                if started is not None:
                    if not started.is_set():
                        started.set()
                        return {"type": "http.request", "body": WIRE_PACKET[:3], "more_body": True}
                    await asyncio.Event().wait()
                return {"type": "http.request", "body": WIRE_PACKET, "more_body": False}

            async def send(message):
                sent.append(message)

            await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                       "method": "PUT", "scheme": "https", "path": path, "query_string": b"",
                       "headers": headers}, receive, send)
            return sent[0]["status"]

        app.state.upload_timeout = .05
        self.assertEqual(await asyncio.wait_for(upload(asyncio.Event()), 2), 408)
        app.state.upload_timeout = 1.5
        for _ in range(2):
            started = [asyncio.Event() for _ in range(3)]
            jobs = [asyncio.create_task(upload(event)) for event in started]
            try:
                await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started)), 1)
                self.assertEqual(await upload(), 503)
            finally:
                for job in jobs:
                    job.cancel()
                results = await asyncio.gather(*jobs, return_exceptions=True)
                self.assertTrue(all(isinstance(result, asyncio.CancelledError) for result in results))
        # The fixture has no bound Run. Getting through to its lookup rules
        # out a leaked admission slot without staging any data.
        self.assertEqual(await upload(), 404)

    async def test_v1_auth_corruption_visibility_seal_and_readback(self):
        root = self.enterContext(TemporaryDirectory())
        writer, reader = "a" * 64, "b" * 64
        app = create_app(root, writer, reader, disk_reserve_bytes=0)
        doc = json.loads(MANIFEST)
        run = doc["runId"]

        async def call(method, suffix, token=writer, body=b"", grant=None, extra=()):
            sent, received = [], False

            async def receive():
                nonlocal received
                if received:
                    await asyncio.Event().wait()
                received = True
                return {"type": "http.request", "body": body, "more_body": False}

            async def send(message):
                sent.append(message)

            path = f"/internal/v1/runs/{run}/{suffix}"
            headers = [(b"authorization", ("Bearer " + token).encode()),
                       (b"content-length", str(len(body)).encode())]
            if grant:
                headers.append((b"x-run-grant", grant.encode()))
            headers.extend(extra)
            await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                       "scheme": "https", "http_version": "1.1", "method": method,
                       "path": path, "raw_path": path.encode(), "query_string": b"", "headers": headers,
                       "client": ("127.0.0.1", 1), "server": ("fixture", 18103)}, receive, send)
            return sent[0]["status"], b"".join(event.get("body", b"") for event in sent[1:])

        start = {"binding": {key: doc[key] for key in ("runId", "gatewayId", "recordId", "source")},
                 "startFrame": 100, "sensors": [{**CAMERA, "everyFrame": True}], "diskReserveBytes": 0}
        body = encode_json(start)
        for extra, status in [
            ([(b"x-forwarded-for", b"127.0.0.1")], 403),
            ([(b"content-length", str(len(body)).encode())], 400),
            ([(b"content-type", b"application/json")] * 2, 400),
            ([(b"host", b"fixture")] * 2, 400),
            ([(b"content-encoding", b"gzip")], 415),
            ([(b"transfer-encoding", b"chunked")], 415),
        ]:
            with self.subTest(extra=extra):
                self.assertEqual((await call("POST", "bind-start", writer, body, extra=extra))[0], status)
        self.assertEqual((await call("POST", "bind-start", reader, body))[0], 401)
        self.assertEqual((await call("GET", "watermarks"))[0], 200)
        status, response = await call("POST", "bind-start", writer, body)
        self.assertEqual(status, 200)
        grant = json.loads(response)["grant"]
        sample = "streams/camera/packets/101"
        self.assertEqual((await call("PUT", sample, writer, WIRE_PACKET))[0], 403)
        self.assertEqual((await call("PUT", sample, writer, WIRE_PACKET, "wrong"))[0], 403)
        self.assertEqual((await call("PUT", sample, writer, WIRE_PACKET[:-1] + b"!", grant))[0], 400)
        status, response = await call("PUT", sample, writer, WIRE_PACKET, grant)
        self.assertEqual((status, json.loads(response)), (200, json.loads(ROW)))
        status, response = await call("POST", "raw-stage", writer, MANIFEST, grant)
        digest = hashlib.sha256(MANIFEST).hexdigest()
        self.assertEqual((status, json.loads(response)), (200, {"manifestSha256": digest}))
        self.assertEqual((await call("GET", sample, reader))[0], 404)
        seal = encode_json({"manifestSha256": digest, "deadlineAt": time.time() + 10, "stageBudgetSeconds": 10})
        status, response = await call("POST", "raw-seal", writer, seal, grant)
        self.assertEqual((status, json.loads(response)),
                         (200, {"runId": run, "manifestSha256": digest, "productionAccepted": False}))
        self.assertEqual((await call("GET", sample, writer))[0], 401)
        self.assertEqual(await call("GET", sample, reader), (200, WIRE_PACKET))
        self.assertEqual(await call("GET", "raw-manifest", reader), (200, MANIFEST))
        (Path(root) / run / "camera-0000000000000101.packet").unlink()
        self.assertEqual((await call("GET", sample, reader))[0], 503)
        self.assertEqual((await call("GET", "streams/camera/packets/102", reader))[0], 404)


if __name__ == "__main__":
    unittest.main()
