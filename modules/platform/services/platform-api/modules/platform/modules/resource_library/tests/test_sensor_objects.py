"""Offline integration of the native packet writer and the immutable Run catalogue.

No startup hooks, gateway, sockets or live sensor data. Every payload is a test fixture.
"""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_sensor_objects.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))



import sys as _sys
from pathlib import Path as _Path
_ROOT = _REPOSITORY_ROOT
_sys.path.extend([str(_ROOT / 'modules/simulation/services/simulation-service'), str(_ROOT / 'modules/simulation/services/simulation-service/tests'), str(_ROOT / 'modules/simulation/services/simulation-service/tools')])
from copy import deepcopy
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
from struct import pack
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from app.execution_preflight import content_hash
from app.replay_store import JsonFileReplayStore
from app.run_repository import RunRepository

with patch.object(sys, "path", [str(_REPOSITORY_ROOT), *sys.path]):
    from application.runtime.raw_sensor_archive import RawSensorArchive
    from index_run_sensors import publish


TYPES = {"camera": "sensor.camera.rgb", "lidar": "sensor.lidar.ray_cast", "radar": "sensor.other.radar"}


def packet(kind, frame):
    if kind == "camera":
        return bytes([frame, 1, 2, 255]), {"format": "carla-camera-bgra8", "width": 1, "height": 1}
    if kind == "lidar":
        # An empty native scan is a valid sample and must survive byte-for-byte.
        data = b"" if frame == 102 else pack("<4f", frame * .1, .1, .2, .3)
        return data, {"format": "carla-lidar-xyzi-f32le", "horizontalAngleRad": .5}
    return pack("<4f", 2., .1, .2, float(frame)), {"format": "carla-radar-velocity-azimuth-altitude-depth-f32le"}


class SensorObjectTests(TestCase):
    @classmethod
    def setUpClass(cls):
        # The existing fixture imports app.main. Isolate its import-time storage reads
        # even when this module runs alone from modules/platform/services/platform-api.
        root = Path(cls.enterClassContext(TemporaryDirectory()))
        dirs = {f"AW_HIL_{name}_DIR": str(root / name)
                for name in ("MANAGEMENT", "EVALUATION", "SCENARIO", "DATA_CENTER", "REPLAY")}
        with patch.dict("os.environ", dirs), patch.object(sys, "path", sys.path.copy()):
            import test_run_traffic
        cls.traffic = test_run_traffic

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repo = RunRepository(self.root / "repository")
        self.prepare_run()

    def prepare_run(self, missing=None):
        store = JsonFileReplayStore(self.root / "replays")
        scene = self.traffic.native_snapshot()
        gateway = scene["identity"]
        gateway["source"]["cameraId"] = 41
        for ident, (kind, type_id) in enumerate(TYPES.items(), 41):
            sensor = {"kind": kind, "sensorId": ident, "parentId": gateway["source"]["egoId"], "generation": 1}
            gateway["sensors"].append(sensor)
            scene["nativeSensors"].append({**sensor, "typeId": type_id, "attributes": {},
                "attributesHash": content_hash({}), "mountPolicy": "preserve-existing"})
        with patch.object(self.traffic, "native_snapshot", return_value=scene):
            archive, cleanup, task = self.traffic.journal(store, self.traffic.plan())
        self.run = archive.header["runId"]
        self.binding = {**archive.header["gateway"], "runId": self.run, "runRecordId": archive.header["recordId"]}
        self.reader, summary = self.seal(missing=missing)
        self.replay = archive.finish("stop", "2026-12-01T00:00:00Z", raw_sensor_archive=summary,
                                     traffic_cleanup=cleanup)
        self.assertEqual(self.replay["recording"]["rawSensorArchive"], summary)
        self.repo.ingest_single(self.replay, task=task)
        self.document = self.reader.manifest(self.run)
        self.directory = self.reader.directory / self.run

    def seal(self, *, clock_offset=0., change_payload=False, missing=None):
        directory = self.root / str(uuid4())
        writer = RawSensorArchive(directory, tail_timeout=0)
        self.addCleanup(writer.shutdown)
        self.assertTrue(writer.begin(self.binding, 100, step_seconds=.05, sensor_ticks=dict.fromkeys(TYPES, .05)))
        for frame in range(101, 104):
            timestamp = 500. + (frame - 100) * .05 + clock_offset
            for row in self.binding["sensors"]:
                if (row["kind"], frame) == missing:
                    continue
                identity = (self.binding["source"]["worldId"], row["sensorId"], row["parentId"], row["generation"])
                data, metadata = packet(row["kind"], frame)
                if change_payload and row["kind"] == "camera" and frame == 103:
                    data = b"BGRA"
                self.assertTrue(writer.ingest(row["kind"], identity, frame, timestamp, data, metadata))
            writer.confirm(frame, simulation_time=timestamp)
        summary = writer.finish(timeout=5)
        self.assertEqual(summary["status"], "partial" if missing else "complete")
        # Reopen the sealed files. Ingestion may only use the public reader contract.
        return RawSensorArchive(directory), summary

    def test_frozen_sensor_binding_and_native_packet_roundtrip(self):
        original = {file: file.read_bytes() for file in self.directory.iterdir()}
        receipt = publish(self.repo.directory, self.reader.directory, self.run)
        self.assertEqual(receipt["status"], "complete")
        self.assertEqual(receipt["runId"], self.run)
        self.assertEqual(receipt["sampleCount"], 9)
        self.assertIs(receipt["productionAccepted"], False)
        self.assertEqual(receipt["manifestSha256"], content_hash(self.document))
        self.assertEqual(receipt, self.repo.ingest_sensors(self.run, self.reader))
        self.assertEqual(original, {file: file.read_bytes() for file in self.directory.iterdir()})
        self.assertEqual(self.repo.archive(self.run), self.replay)
        self.directory.rename(self.root / "disconnected")
        reopened = RunRepository(self.repo.directory)
        for sensor in self.document["sensors"]:
            self.assertEqual(len(sensor["samples"]), 3)
            for row in sensor["samples"]:
                raw = packet(sensor["kind"], row["frame"])[0]
                self.assertEqual(reopened.sensor_sample(self.run, sensor["kind"], row["frame"]), (row, raw))
                self.assertEqual(row["sha256"], hashlib.sha256(raw).hexdigest())

    def test_offline_publication_attaches_only_the_selected_frames_sensor_metadata(self):
        before, original = self.repo.frame_evidence(self.run, 102)
        self.assertNotIn("sensorSamples", before)
        publish(self.repo.directory, self.reader.directory, self.run)
        identity, row = self.repo.frame_evidence(self.run, 102)
        self.assertEqual(row, original)
        self.assertEqual(row, self.replay["frames"][1])
        expected = []
        for kind in sorted(TYPES):
            sample, payload = self.reader.read_sample(self.run, kind, 102)
            expected.append({"kind": kind, "timestamp": sample["timestamp"], "bytes": len(payload),
                             "format": sample["metadata"]["format"], "sha256": hashlib.sha256(payload).hexdigest()})
        self.assertEqual(identity, before | {"sensorSamples": expected})

    def test_missing_run_or_sample_and_invalid_lookup(self):
        with self.assertRaises(KeyError):
            self.repo.ingest_sensors(str(uuid4()), self.reader)
        with self.assertRaises(KeyError):
            self.repo.sensor_sample(self.run, "camera", 101)
        self.repo.ingest_sensors(self.run, self.reader)
        for frame in (100, 104):
            with self.assertRaises(KeyError):
                self.repo.sensor_sample(self.run, "camera", frame)
        for kind, frame in (("gnss", 101), ("radar", True), ("camera", -1), ("lidar", 101.0)):
            with self.assertRaises(ValueError):
                self.repo.sensor_sample(self.run, kind, frame)

    def test_ownership_frame_sequence_and_coverage_must_match_the_run(self):
        path = self.directory / "manifest.json"
        for change in (
            lambda d: d.update(recordId=str(uuid4())),
            lambda d: d.update(gatewayId=str(uuid4())),
            lambda d: d["source"].update(worldId="123"),
            lambda d: d["sensors"][0].update(sensorId=89),
            lambda d: d["sensors"][0].update(generation=True),
            lambda d: d["sensors"][0].update(missingFrameRanges=[[101, 102]]),
            lambda d: d["sensors"][0]["samples"][1].update(frame=101),
            lambda d: d["sensors"][0]["samples"].pop(),
            lambda d: d["sensors"].pop(),
        ):
            with self.subTest(line=change.__code__.co_firstlineno):
                doc = deepcopy(self.document)
                change(doc)
                path.write_text(json.dumps(doc), encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.repo.ingest_sensors(self.run, self.reader)
                with self.assertRaises(KeyError):
                    self.repo.sensor_sample(self.run, "camera", 101)

    def test_valid_packets_must_use_the_actual_recorded_frame_clock(self):
        # These packets and their headers agree with each other. Only the Run clock differs.
        shifted, _ = self.seal(clock_offset=2e-6)
        with self.assertRaises(ValueError):
            self.repo.ingest_sensors(self.run, shifted)
        with self.assertRaises(KeyError):
            self.repo.sensor_sample(self.run, "radar", 101)
        aligned, _ = self.seal(clock_offset=.5e-6)
        self.assertEqual(self.repo.ingest_sensors(self.run, aligned)["sampleCount"], 9)

    def test_last_packet_missing_or_corrupt_never_publishes_a_partial_import(self):
        path = self.directory / "radar-0000000000000103.packet"
        raw = path.read_bytes()
        path.unlink()
        for payload in (None, raw[:-1], raw[:-1] + bytes([raw[-1] ^ 1])):
            if payload is not None:
                path.write_bytes(payload)
            with self.assertRaises(ValueError):
                self.repo.ingest_sensors(self.run, self.reader)
            with self.assertRaises(KeyError):
                self.repo.sensor_sample(self.run, "camera", 101)
        path.write_bytes(raw)
        self.assertEqual(self.repo.ingest_sensors(self.run, self.reader)["sampleCount"], 9)

    def test_a_different_valid_archive_cannot_overwrite_a_published_manifest(self):
        receipt = self.repo.ingest_sensors(self.run, self.reader)
        replacement, _ = self.seal(change_payload=True)
        with self.assertRaises(ValueError):
            self.repo.ingest_sensors(self.run, replacement)
        self.assertEqual(self.repo.ingest_sensors(self.run, self.reader), receipt)
        self.assertEqual(self.repo.sensor_sample(self.run, "camera", 103),
                         self.reader.read_sample(self.run, "camera", 103))

    def test_declared_gap_remains_partial_and_never_returns_a_neighbouring_scan(self):
        self.prepare_run(missing=("radar", 102))
        radar = next(s for s in self.document["sensors"] if s["kind"] == "radar")
        self.assertEqual(radar["missingFrameRanges"], [[102, 102]])
        receipt = self.repo.ingest_sensors(self.run, self.reader)
        self.assertEqual(receipt["status"], "partial")
        self.assertEqual(receipt["sampleCount"], 8)
        identity, _ = self.repo.frame_evidence(self.run, 102)
        self.assertEqual([s["kind"] for s in identity["sensorSamples"]], ["camera", "lidar"])
        with self.assertRaises(KeyError):
            self.repo.sensor_sample(self.run, "radar", 102)
        for kind, frame in (("radar", 101), ("radar", 103), ("lidar", 102)):
            self.assertEqual(self.repo.sensor_sample(self.run, kind, frame), self.reader.read_sample(self.run, kind, frame))

    def test_manifest_changed_between_first_and_last_read_is_not_published(self):
        read = self.reader.read_sample

        def change_after_last_packet(run, kind, frame):
            result = read(run, kind, frame)
            if (kind, frame) == ("radar", 103):
                changed = self.document | {"recordId": str(uuid4())}
                (self.directory / "manifest.json").write_text(json.dumps(changed), encoding="utf-8")
            return result

        with patch.object(self.reader, "read_sample", side_effect=change_after_last_packet):
            with self.assertRaises(ValueError):
                self.repo.ingest_sensors(self.run, self.reader)
        with self.assertRaises(KeyError):
            self.repo.sensor_sample(self.run, "camera", 101)

    def test_corrupt_copied_object_and_manifest_are_rejected(self):
        receipt = self.repo.ingest_sensors(self.run, self.reader)
        row, raw = self.reader.read_sample(self.run, "camera", 102)
        binary = self.repo.binary.path(row["sha256"])
        binary.write_bytes(b"BGRA")
        with self.assertRaises(ValueError):
            self.repo.sensor_sample(self.run, "camera", 102)
        with self.assertRaises(ValueError):
            self.repo.frame_evidence(self.run, 102)
        with self.assertRaises(ValueError):
            self.repo.ingest_sensors(self.run, self.reader)
        self.assertEqual(binary.read_bytes(), b"BGRA")
        binary.write_bytes(raw)
        self.repo.objects.path(receipt["manifestSha256"]).write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.repo.sensor_sample(self.run, "camera", 102)

    def test_repointed_index_is_not_trusted_even_when_both_objects_exist(self):
        self.repo.ingest_sensors(self.run, self.reader)
        other, _ = self.reader.read_sample(self.run, "camera", 103)
        with closing(sqlite3.connect(self.repo.database)) as db:
            db.execute("UPDATE sensor_samples SET object_sha=? WHERE kind='camera' AND frame=102", (other["sha256"],))
            db.commit()
        with self.assertRaises(ValueError):
            self.repo.sensor_sample(self.run, "camera", 102)
        with self.assertRaises(ValueError):
            self.repo.frame_evidence(self.run, 102)
        with self.assertRaises(ValueError):
            self.repo.ingest_sensors(self.run, self.reader)
