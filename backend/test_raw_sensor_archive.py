"""Raw recording tests use byte fixtures, never a running CARLA session."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import hashlib
import unittest
from unittest.mock import patch
import uuid

from backend.application.runtime.raw_sensor_archive import RawSensorArchive, RAW_SENSOR_SCHEMA


class RawSensorArchiveTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.archive = RawSensorArchive(self.directory, tail_timeout=.2, disk_reserve_bytes=0)
        self.addCleanup(self.archive.shutdown)
        self.world = "10810360700293057947"
        self.binding = {"runId": str(uuid.uuid4()), "runRecordId": str(uuid.uuid4()),
                        "gatewayId": str(uuid.uuid4()),
                        "source": {"worldId": self.world, "egoId": 27, "cameraId": 35},
                        "sensors": [
                            {"kind": "camera", "sensorId": 35, "parentId": 27, "generation": 6},
                            {"kind": "lidar", "sensorId": 36, "parentId": 27, "generation": 7},
                            {"kind": "ultrasonic", "sensorId": None, "parentId": 27, "generation": None},
                        ]}
        self.camera = (self.world, 35, 27, 6)
        self.lidar = (self.world, 36, 27, 7)
        self.run = self.binding["runId"]

    def begin(self, archive=None, **kwargs):
        archive = archive if archive is not None else self.archive
        return archive.begin(self.binding, 100, step_seconds=.05,
                             sensor_ticks=kwargs.pop("sensor_ticks", {"camera": "0.05", "lidar": 0}), **kwargs)

    def camera_frame(self, frame, data=b"BGRA", *, archive=None, identity=None):
        archive = archive if archive is not None else self.archive
        return archive.ingest("camera", identity or self.camera, frame, 9. + (frame - 100) * .05,
                              data, {"format": "carla-camera-bgra8", "width": 1, "height": 1})

    def lidar_frame(self, frame, data=b"", *, archive=None):
        archive = archive if archive is not None else self.archive
        return archive.ingest("lidar", self.lidar, frame, 9. + (frame - 100) * .05,
                              data, {"format": "carla-lidar-xyzi-f32le"})

    def test_native_bytes_and_coverage_round_trip_with_fresh_recorder(self):
        self.assertFalse(self.archive.active)
        self.assertTrue(self.begin())
        self.assertTrue(self.archive.active)
        self.assertTrue(self.camera_frame(101))
        self.assertTrue(self.lidar_frame(101, b"0123456789ABCDEF"))
        self.archive.confirm(101)
        summary = self.archive.finish()
        self.assertEqual(summary["schemaVersion"], RAW_SENSOR_SCHEMA)
        self.assertEqual(summary["recordId"], self.binding["runRecordId"])
        self.assertEqual((summary["startFrame"], summary["endFrame"], summary["status"]),
                         (100, 101, "complete"))
        self.assertEqual(summary["sensors"][0], {"kind": "camera", "sensorId": 35,
            "parentId": 27, "generation": 6, "sampleCount": 1, "droppedCount": 0, "missingCount": 0})
        self.assertFalse(self.archive.active)
        self.assertFalse(self.begin())
        reader = RawSensorArchive(self.directory)
        manifest = reader.manifest(self.run)
        self.assertEqual(len(manifest["sensors"]), 2)
        row, payload = reader.read_sample(self.run, "camera", 101)
        self.assertEqual(payload, b"BGRA")
        self.assertEqual(row, {"frame": 101, "timestamp": 9.05, "bytes": 4,
            "sha256": hashlib.sha256(b"BGRA").hexdigest(),
            "metadata": {"format": "carla-camera-bgra8", "width": 1, "height": 1}})

    def test_only_exact_binding_confirmed_frames_and_nonduplicate_payload_accepted(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.camera_frame(100))
        self.assertFalse(self.camera_frame(102))
        self.assertFalse(self.camera_frame(101, identity=(self.world, 35, 27, 5)))
        self.assertFalse(self.camera_frame(101, identity=("99", 35, 27, 6)))
        self.assertTrue(self.camera_frame(101))
        self.assertFalse(self.camera_frame(101, b"DIFF"))
        self.assertTrue(self.lidar_frame(101))
        self.archive.confirm(101)
        self.assertTrue(self.camera_frame(102))
        summary = self.archive.finish()
        self.assertEqual(summary["endFrame"], 101)
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(self.archive.read_sample(self.run, "lidar", 101)[1], b"")
        with self.assertRaises(FileNotFoundError):
            self.archive.read_sample(self.run, "camera", 102)
        with self.assertRaises(ValueError):
            self.archive.read_sample("../outside", "camera", 101)
        with self.assertRaises(ValueError):
            self.archive.read_sample(self.run, "../outside", 101)

    def test_partial_declares_gaps_and_unknown_slow_cadence_without_invention(self):
        self.assertTrue(self.begin(sensor_ticks={"camera": .1, "lidar": 0}))
        self.archive.confirm(101)
        self.assertTrue(self.camera_frame(102))
        self.assertTrue(self.lidar_frame(102))
        self.archive.confirm(102)
        self.archive.confirm(103)
        summary = self.archive.finish()
        self.assertEqual(summary["status"], "partial")
        camera, lidar = summary["sensors"]
        self.assertIsNone(camera["missingCount"])
        self.assertEqual(lidar["missingCount"], 2)
        self.assertEqual(self.archive.manifest(self.run)["sensors"][1]["missingFrameRanges"],
                         [[101, 101], [103, 103]])

    def test_finish_accepts_delayed_callback_for_final_confirmed_frame(self):
        self.assertTrue(self.begin())
        self.archive.confirm(101)
        entered = Event()
        original = self.archive._awaiting_tail
        results = []

        def awaiting_tail(run):
            entered.set()
            return original(run)

        with patch.object(self.archive, "_awaiting_tail", side_effect=awaiting_tail):
            worker = Thread(target=lambda: results.append(self.archive.finish()), daemon=True)
            worker.start()
            self.assertTrue(entered.wait(1))
            self.assertFalse(self.camera_frame(102))
            self.assertTrue(self.camera_frame(101))
            self.assertTrue(self.lidar_frame(101))
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0]["status"], "complete")

    def test_tick_times_reject_wrong_early_and_delayed_samples_including_last_frame(self):
        self.assertTrue(self.begin())
        self.assertTrue(self.camera_frame(101))
        self.assertTrue(self.archive.ingest("lidar", self.lidar, 101, 9., b"", {"format": "carla-lidar-xyzi-f32le"}))
        self.archive.confirm(101, simulation_time=9.05)
        self.archive.confirm(102, simulation_time=9.10)
        self.archive.confirm(103, simulation_time=9.15)
        self.assertTrue(self.lidar_frame(102))
        self.assertTrue(self.camera_frame(102))
        self.assertTrue(self.camera_frame(103))
        # Stop waits for the last sensor callback. The final frame is never
        # consumed by a subsequent control request and needs its own check.
        waiting = Event()
        original = self.archive._awaiting_tail
        results = []

        def awaiting_tail(run):
            waiting.set()
            return original(run)

        with patch.object(self.archive, "_awaiting_tail", side_effect=awaiting_tail):
            worker = Thread(target=lambda: results.append(self.archive.finish()), daemon=True)
            worker.start()
            self.assertTrue(waiting.wait(1))
            self.assertTrue(self.archive.ingest("lidar", self.lidar, 103, 9.150002, b"",
                                                {"format": "carla-lidar-xyzi-f32le"}))
            worker.join(2)
        self.assertFalse(worker.is_alive())
        summary, = results
        self.assertEqual(summary["status"], "partial")
        camera, lidar = summary["sensors"]
        self.assertEqual((camera["sampleCount"], camera["missingCount"], camera["droppedCount"]), (3, 0, 0))
        self.assertEqual((lidar["sampleCount"], lidar["missingCount"], lidar["droppedCount"]), (1, 2, 2))
        manifest = self.archive.manifest(self.run)
        self.assertEqual(manifest["sensors"][1]["missingFrameRanges"], [[101, 101], [103, 103]])
        self.assertEqual(self.archive.read_sample(self.run, "lidar", 102)[1], b"")
        for frame in (101, 103):
            with self.assertRaises(FileNotFoundError):
                self.archive.read_sample(self.run, "lidar", frame)
            self.assertFalse((self.directory / self.run / f"lidar-{frame:016d}.packet").exists())

    def test_confirmed_clock_tolerance_and_partial_slow_camera_are_independent(self):
        self.assertTrue(self.begin(sensor_ticks={"camera": .1, "lidar": 0}))
        self.assertTrue(self.camera_frame(101))
        self.assertTrue(self.lidar_frame(101))
        self.archive.confirm(101, simulation_time=9.0500006)
        self.archive.confirm(102, simulation_time=9.1000012)
        self.assertTrue(self.archive.ingest("lidar", self.lidar, 102, 9.1000012, b"",
                                            {"format": "carla-lidar-xyzi-f32le"}))
        summary = self.archive.finish()
        self.assertEqual(summary["status"], "partial")
        camera, lidar = summary["sensors"]
        self.assertEqual((camera["sampleCount"], camera["missingCount"], camera["droppedCount"]), (1, None, 0))
        self.assertEqual((lidar["sampleCount"], lidar["missingCount"], lidar["droppedCount"]), (2, 0, 0))
        self.assertEqual(self.archive.read_sample(self.run, "lidar", 101)[0]["timestamp"], 9.05)

    def test_wrong_time_is_unreadable_even_if_packet_removal_failed(self):
        self.assertTrue(self.begin())
        self.assertTrue(self.camera_frame(101))
        self.assertTrue(self.lidar_frame(101))
        self.archive.confirm(101, simulation_time=9.10)
        with patch.object(Path, "unlink", side_effect=OSError("file busy")), \
                self.assertLogs("backend.application.runtime.raw_sensor_archive", level="WARNING"):
            report = self.archive.finish()
        self.assertEqual(report["status"], "partial")
        reader = RawSensorArchive(self.directory)
        for kind in ("lidar", "camera"):
            self.assertTrue((self.directory / self.run / f"{kind}-{101:016d}.packet").exists())
            with self.assertRaises(FileNotFoundError):
                reader.read_sample(self.run, kind, 101)

    def test_invalid_or_mixed_confirmation_clocks_fail_closed(self):
        for stamp in (9.05, 9.04):
            with self.subTest(non_increasing=stamp):
                self.binding["runId"] = str(uuid.uuid4())
                self.assertTrue(self.begin())
                self.archive.confirm(101, simulation_time=9.05)
                self.archive.confirm(102, simulation_time=stamp)
                self.assertEqual(self.archive.finish()["status"], "failed")
        for invalid in (None, True, float("nan"), float("inf"), -1., "9.05"):
            with self.subTest(invalid=invalid):
                self.binding["runId"] = str(uuid.uuid4())
                self.assertTrue(self.begin())
                self.archive.confirm(101, simulation_time=invalid)
                self.assertEqual(self.archive.finish()["status"], "failed")
        for timed_first in (True, False):
            self.binding["runId"] = str(uuid.uuid4())
            self.assertTrue(self.begin())
            self.archive.confirm(101, **({"simulation_time": 9.05} if timed_first else {}))
            self.archive.confirm(102, **({} if timed_first else {"simulation_time": 9.10}))
            self.assertEqual(self.archive.finish()["status"], "failed")

    def test_admission_limit_and_invalid_payload_count_as_partial(self):
        archive = RawSensorArchive(self.directory, max_queue_bytes=4, max_run_bytes=4,
                                   disk_reserve_bytes=0, tail_timeout=0)
        self.addCleanup(archive.shutdown)
        self.assertTrue(self.begin(archive))
        self.assertTrue(self.camera_frame(101, archive=archive))
        self.assertFalse(self.lidar_frame(101, b"not a native point", archive=archive))
        archive.confirm(101)
        self.assertFalse(self.camera_frame(102, archive=archive))
        archive.confirm(102)
        summary = archive.finish()
        self.assertEqual(summary["status"], "partial")
        self.assertEqual([(row["sampleCount"], row["droppedCount"], row["missingCount"])
                          for row in summary["sensors"]], [(1, 1, 1), (0, 1, 2)])

    def test_file_corruption_is_not_returned(self):
        self.assertTrue(self.begin())
        self.assertTrue(self.camera_frame(101))
        self.archive.confirm(101)
        self.archive.finish()
        packet = self.directory / self.run / f"camera-{101:016d}.packet"
        with packet.open("r+b") as handle:
            handle.seek(-1, 2)
            handle.write(b"!")
        with self.assertRaisesRegex(ValueError, "payload failed integrity"):
            self.archive.read_sample(self.run, "camera", 101)

    def test_camera_dimensions_and_native_byte_count_are_checked(self):
        self.assertTrue(self.begin())
        self.assertFalse(self.archive.ingest("camera", self.camera, 101, 9.05, b"BGRA",
            {"format": "carla-camera-bgra8", "width": 2, "height": 1}))
        self.archive.confirm(101)
        report = self.archive.finish()
        self.assertEqual(report["sensors"][0]["droppedCount"], 1)
        self.assertEqual(report["status"], "partial")

    def test_failed_but_sealed_samples_can_be_verified_individually(self):
        self.assertTrue(self.begin())
        original = self.archive._write_packet

        def fail_lidar(directory, run, packet):
            if packet.kind == "lidar":
                raise OSError("simulated disk failure")
            original(directory, run, packet)

        with self.assertLogs("backend.application.runtime.raw_sensor_archive", level="WARNING"), \
                patch.object(self.archive, "_write_packet", side_effect=fail_lidar):
            self.assertTrue(self.camera_frame(101))
            self.assertTrue(self.lidar_frame(101))
            self.archive.confirm(101)
            report = self.archive.finish()
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["sensors"][0]["sampleCount"], 1)
        self.assertEqual(report["sensors"][1]["droppedCount"], 1)
        self.assertEqual(self.archive.read_sample(self.run, "camera", 101)[1], b"BGRA")
        with self.assertRaises(FileNotFoundError):
            self.archive.read_sample(self.run, "lidar", 101)

    def test_disk_failure_before_first_sample_remains_failed_and_bound(self):
        archive = RawSensorArchive(self.directory, disk_reserve_bytes=2**63)
        self.addCleanup(archive.shutdown)
        self.assertTrue(self.begin(archive))
        archive.confirm(101)
        with self.assertLogs("backend.application.runtime.raw_sensor_archive", level="WARNING"):
            report = archive.finish()
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["endFrame"], 101)
        with self.assertRaises(FileNotFoundError):
            archive.manifest(self.run)

    def test_abort_only_exposes_failed_binding_and_unconfirmed_payload_is_unreadable(self):
        self.assertTrue(self.begin())
        self.assertTrue(self.camera_frame(101))
        self.archive.abort()
        result = self.archive.finish()
        if result is not None:
            self.assertEqual(result["status"], "failed")
        manifest = self.archive.manifest(self.run)
        self.assertEqual((manifest["endFrame"], manifest["status"]), (100, "failed"))
        with self.assertRaises(FileNotFoundError):
            self.archive.read_sample(self.run, "camera", 101)

    def test_timed_out_finalization_does_not_publish_later_or_replace_another_run(self):
        original = self.archive._write_packet
        writing, release = Event(), Event()

        def blocked_write(directory, run, packet):
            writing.set()
            if not release.wait(2):
                raise OSError("test packet was not released")
            original(directory, run, packet)

        with patch.object(self.archive, "_write_packet", side_effect=blocked_write):
            self.assertTrue(self.begin())
            self.assertTrue(self.camera_frame(101))
            self.assertTrue(writing.wait(1))
            self.archive.confirm(101)
            result = self.archive.finish(timeout=.02)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["sensors"][0]["sampleCount"], 0)
            next_binding = {**self.binding, "runId": str(uuid.uuid4())}
            self.assertFalse(self.archive.begin(next_binding, 101))
            release.set()
            with self.archive._condition:
                self.assertTrue(self.archive._condition.wait_for(lambda: self.archive._run is None, 1))
        with self.assertRaises(FileNotFoundError):
            self.archive.manifest(self.run)
        self.assertTrue(self.archive.begin(next_binding, 101))
        self.assertFalse(self.camera_frame(101))
        result = self.archive.finish()
        self.assertEqual(result["runId"], next_binding["runId"])
        self.assertEqual(result["status"], "partial")


if __name__ == "__main__":
    unittest.main()
