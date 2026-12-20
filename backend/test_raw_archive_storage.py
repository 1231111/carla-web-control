"""Offline compatibility checks against a fixed v1 archive, independent of the writer."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.application.runtime.raw_archive_contracts import RawPacket
from backend.infrastructure.raw_archive_storage import LocalRawArchiveStorage, RawArchiveReader


# The v1 packet starts with a big-endian uint32, then the 180-byte JSON row and raw BGRA.
PIXEL = b"\x00\x7f\x80\xff"
ROW = (b'{"bytes":4,"frame":101,"metadata":{"format":"carla-camera-bgra8","height":1,"width":1},'
       b'"sha256":"89273d2f70b93285bb7ddb4bcee86a5347ca7159352e3cbdd20c23e9d1e507d3","timestamp":9.05}')
PACKET = b"\x00\x00\x00\xb4" + ROW + PIXEL
IDENTITY = (b'"gatewayId":"33333333-3333-4333-8333-333333333333",'
            b'"recordId":"22222222-2222-4222-8222-222222222222",'
            b'"runId":"11111111-1111-4111-8111-111111111111","schemaVersion":"aw-hil.carla-raw-sensors/1",')
SOURCE = b'"source":{"cameraId":35,"egoId":27,"worldId":"10810360700293057947"},"startFrame":100'
PENDING = b'{' + IDENTITY + SOURCE + b'}'
MANIFEST = (b'{"endFrame":101,' + IDENTITY +
            b'"sensors":[{"droppedCount":0,"generation":6,"kind":"camera","missingCount":0,'
            b'"missingFrameRanges":[],"parentId":27,"samples":[' + ROW + b'],"sensorId":35}],' +
            SOURCE + b',"status":"complete"}')


class RawArchiveStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.run_id = json.loads(PENDING)["runId"]
        self.directory = self.root / self.run_id
        self.packet = self.directory / "camera-0000000000000101.packet"

    def install_v1_archive(self):
        self.directory.mkdir()
        (self.directory / "pending.json").write_bytes(PENDING)
        self.packet.write_bytes(PACKET)
        (self.directory / "manifest.json").write_bytes(MANIFEST)

    def test_reader_opens_existing_v1_directory_without_a_writer(self):
        self.install_v1_archive()
        reader = RawArchiveReader(self.root)
        self.assertEqual(reader.manifest(self.run_id), json.loads(MANIFEST))
        self.assertEqual(reader.read_sample(self.run_id, "camera", 101), (json.loads(ROW), PIXEL))
        for operation in ("begin", "write_packet", "discard_packet", "stage_manifest", "publish_manifest"):
            self.assertFalse(hasattr(reader, operation), operation)

    def test_writer_matches_v1_bytes_and_reader_waits_for_publication(self):
        storage = LocalRawArchiveStorage(self.root)
        self.assertIsInstance(storage.reader, RawArchiveReader)
        binding = json.loads(PENDING)
        del binding["schemaVersion"], binding["startFrame"]
        directory = storage.begin(binding, 100, disk_reserve_bytes=0)
        self.assertEqual(directory, self.directory)
        self.assertEqual((directory / "pending.json").read_bytes(), PENDING)
        metadata = b'{"width":1,"height":1,"format":"carla-camera-bgra8"}'
        row = storage.write_packet(directory, RawPacket("camera", 101, 9.05, metadata, PIXEL))
        self.assertEqual(row, json.loads(ROW))
        self.assertEqual(self.packet.read_bytes(), PACKET)
        storage.write_packet(directory, RawPacket("camera", 102, 9.1, metadata, PIXEL))
        self.assertTrue((directory / "camera-0000000000000102.packet").is_file())
        storage.discard_packet(directory, "camera", 102)
        self.assertFalse((directory / "camera-0000000000000102.packet").exists())
        storage.stage_manifest(directory, json.loads(MANIFEST))
        self.assertEqual((directory / ".manifest.json").read_bytes(), MANIFEST)
        with self.assertRaises(FileNotFoundError):
            storage.reader.manifest(self.run_id)
        with self.assertRaises(FileNotFoundError):
            storage.reader.read_sample(self.run_id, "camera", 101)
        storage.publish_manifest(directory)
        self.assertFalse((directory / ".manifest.json").exists())
        self.assertEqual((directory / "manifest.json").read_bytes(), MANIFEST)
        self.assertEqual(storage.reader.read_sample(self.run_id, "camera", 101), (row, PIXEL))

    def test_reader_rejects_damaged_packet_or_mismatched_header(self):
        self.install_v1_archive()
        reader = RawArchiveReader(self.root)
        for reason, damaged in (
            ("short prefix", PACKET[:3]),
            ("oversized header", b"\xff" * 4 + PACKET[4:]),
            ("wrong timestamp", PACKET.replace(b"9.05", b"9.06")),
            ("truncated payload", PACKET[:-1]),
            ("trailing byte", PACKET + b"\x00"),
            ("wrong digest", PACKET[:-1] + b"\x00"),
        ):
            with self.subTest(reason=reason):
                self.packet.write_bytes(damaged)
                with self.assertRaises(ValueError):
                    reader.read_sample(self.run_id, "camera", 101)
