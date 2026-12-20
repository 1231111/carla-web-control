"""Recorder/storage boundary tests. No CARLA instance or filesystem is involved."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, get_ident
import unittest
from unittest.mock import create_autospec
import uuid

from backend.application.runtime.raw_archive_contracts import RawArchiveStorage
from backend.application.runtime.raw_sensor_archive import RawSensorRecorder


class RawRecorderTests(unittest.TestCase):
    def setUp(self):
        self.storage = create_autospec(RawArchiveStorage, instance=True, spec_set=True)
        self.storage.exists.return_value = False
        self.handle = object()  # Cannot be used as a path or a file.
        self.storage.begin.return_value = self.handle
        self.binding = {
            "runId": str(uuid.uuid4()), "runRecordId": str(uuid.uuid4()), "gatewayId": str(uuid.uuid4()),
            "source": {"worldId": "123", "egoId": 9, "cameraId": 11},
            "sensors": [{"kind": "camera", "sensorId": 11, "parentId": 9, "generation": 2}],
        }
        self.recorder = RawSensorRecorder(self.storage, disk_reserve_bytes=1024, tail_timeout=0)
        self.addCleanup(self.recorder.shutdown)

    def admit(self):
        self.assertTrue(self.recorder.begin(self.binding, 100, step_seconds=.05, sensor_ticks={"camera": .05}))
        self.assertTrue(self.recorder.ingest("camera", ("123", 11, 9, 2), 101, 5.05,
                                             b"BGRA", {"format": "carla-camera-bgra8"}))
        self.recorder.confirm(101, simulation_time=5.05)

    def test_writer_owns_durable_io_and_publishes_only_after_staging(self):
        writers = []

        def persist(handle, packet):
            writers.append(get_ident())
            return {"frame": packet.frame, "timestamp": packet.timestamp, "bytes": len(packet.data)}

        self.storage.write_packet.side_effect = persist
        self.admit()
        self.assertEqual(self.recorder.finish()["status"], "complete")
        self.assertEqual(len(writers), 1)
        self.assertNotEqual(writers[0], get_ident())
        self.assertEqual([call[0] for call in self.storage.method_calls],
                         ["exists", "begin", "require_space", "write_packet", "stage_manifest", "publish_manifest"])
        self.assertEqual(self.storage.write_packet.call_args.args[0], self.handle)
        self.assertEqual(self.storage.write_packet.call_args.args[1].data, b"BGRA")
        handle, document = self.storage.stage_manifest.call_args.args
        self.assertIs(handle, self.handle)
        self.assertEqual(document["sensors"][0]["samples"], [{"frame": 101, "timestamp": 5.05, "bytes": 4}])
        self.storage.publish_manifest.assert_called_once_with(self.handle)

    def test_failure_to_stage_never_publishes_or_exposes_samples(self):
        self.storage.write_packet.return_value = {"frame": 101, "timestamp": 5.05}
        self.storage.stage_manifest.side_effect = OSError("storage unavailable")
        with self.assertLogs("backend.application.runtime.raw_sensor_archive", level="WARNING"):
            self.admit()
            result = self.recorder.finish()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["sensors"][0]["sampleCount"], 0)
        self.storage.publish_manifest.assert_not_called()

    def test_finish_timeout_during_staging_cannot_publish_late(self):
        entered, release = Event(), Event()

        def stage(handle, document):
            entered.set()
            release.wait(2)

        self.storage.write_packet.return_value = {"frame": 101, "timestamp": 5.05}
        self.storage.stage_manifest.side_effect = stage
        self.admit()
        try:
            result = self.recorder.finish(timeout=0)
            self.assertEqual(result["status"], "failed")
            self.assertTrue(entered.wait(2))
        finally:
            release.set()
        with self.recorder._condition:
            self.assertTrue(self.recorder._condition.wait_for(lambda: self.recorder._run is None, 2))
        self.storage.publish_manifest.assert_not_called()

    def test_abort_during_staging_cannot_publish_stale_success(self):
        entered, release = Event(), Event()

        def stage(handle, document):
            self.assertEqual(document["status"], "complete")
            entered.set()
            release.wait(2)

        self.storage.write_packet.return_value = {"frame": 101, "timestamp": 5.05}
        self.storage.stage_manifest.side_effect = stage
        self.admit()
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(self.recorder.finish)
            try:
                self.assertTrue(entered.wait(2))
                self.recorder.abort()
            finally:
                release.set()
            self.assertEqual(result.result(timeout=2)["status"], "failed")
        self.storage.publish_manifest.assert_not_called()
