"""Raw recording tests use byte fixtures, never a running CARLA session."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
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

    def test_advance_requires_live_run_and_latches_first_rejection(self):
        self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_unavailable")
        self.assertTrue(self.begin())
        try:
            self.assertEqual(self.archive.advance_error(str(uuid.uuid4())), "raw_sensor_archive_unavailable")
            self.assertFalse(self.camera_frame(101, identity=("foreign", 35, 27, 6)))
            self.assertIsNone(self.archive.advance_error(self.run))
            self.assertFalse(self.camera_frame(101, b"bad"))
            self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_invalid_sample")
            self.assertFalse(self.lidar_frame(101, b"bad"))
            self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_invalid_sample")
        finally:
            self.archive.finish()
        self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_unavailable")

    def test_blocked_camera_cannot_stall_other_writes_or_reorder_final_index(self):
        entered, release, out_of_order = Event(), Event(), Event()
        write = self.archive._write_packet

        def intercept(directory, run, packet):
            if packet.kind == "camera" and packet.frame == 101:
                entered.set()
                if not release.wait(5):
                    raise OSError("blocked write not released")
            write(directory, run, packet)
            if packet.kind == "camera" and packet.frame == 102:
                out_of_order.set()

        with patch.object(self.archive, "_write_packet", side_effect=intercept):
            self.assertTrue(self.begin())
            try:
                self.assertTrue(self.camera_frame(101, b"ONE!"))
                self.assertTrue(entered.wait(2))
                self.assertTrue(self.lidar_frame(101))
                self.archive.confirm(101)
                self.assertTrue(self.camera_frame(102, b"TWO!"))
                self.assertTrue(self.lidar_frame(102))
                self.archive.confirm(102)
                self.assertTrue(out_of_order.wait(2), "another writer must progress while frame 101 is blocked")
                self.assertIsNone(self.archive.advance_error(self.run))
                self.assertFalse((self.directory / self.run / "manifest.json").exists())
            finally:
                release.set()
                report = self.archive.finish()
        self.assertEqual(report["status"], "complete")
        for sensor in self.archive.manifest(self.run)["sensors"]:
            self.assertEqual([row["frame"] for row in sensor["samples"]], [101, 102])
        self.assertEqual(self.archive.read_sample(self.run, "camera", 101)[1], b"ONE!")
        self.assertEqual(self.archive.read_sample(self.run, "camera", 102)[1], b"TWO!")

    def bind_radar(self):
        self.binding["sensors"].append({"kind": "radar", "sensorId": 37, "parentId": 27, "generation": 8})

    def three_samples(self, frame):
        self.assertTrue(self.camera_frame(frame))
        self.assertTrue(self.lidar_frame(frame, bytes(16)))
        self.assertTrue(self.archive.ingest("radar", (self.world, 37, 27, 8), frame, 9. + (frame - 100) * .05,
                                            bytes(16), {"format": "carla-radar-f32le"}))
        self.archive.confirm(frame)

    @contextmanager
    def held_writes(self, archive):
        entered = {kind: Event() for kind in ("camera", "lidar", "radar")}
        release = Event()
        original = archive._write_packet

        def hold(directory, run, packet):
            entered[packet.kind].set()
            if not release.wait(8):
                raise OSError("test worker did not receive its release signal")
            original(directory, run, packet)

        with patch.object(archive, "_write_packet", side_effect=hold):
            self.assertTrue(self.begin(archive, sensor_ticks=dict.fromkeys(entered, .05)))
            try:
                yield entered, release
            finally:
                release.set()
                archive.finish()
                with archive._condition:
                    self.assertTrue(archive._condition.wait_for(lambda: archive._run is None, 3))

    def test_three_blocked_writers_share_one_packet_budget_including_in_flight(self):
        self.bind_radar()
        with self.held_writes(self.archive) as (entered, release):
            self.three_samples(101)
            for kind, started in entered.items():
                self.assertTrue(started.wait(2), kind)
            with self.archive._condition:
                run = self.archive._run
                self.assertEqual((len(run.pending), run.pending_count, run.pending_bytes), (0, 3, 36))
            for frame in range(102, 117):
                self.three_samples(frame)
            with self.archive._condition:
                self.assertEqual((len(run.pending), run.pending_count, run.pending_bytes), (45, 48, 576))
            self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_overloaded")
            self.assertFalse(self.camera_frame(117))
            release.set()
            with self.archive._condition:
                self.assertTrue(self.archive._condition.wait_for(lambda: run.pending_count == 0, 4))
                self.assertEqual(run.pending_bytes, 0)
            self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_overloaded")

    def test_byte_limit_still_counts_packets_in_disk_io(self):
        archive = RawSensorArchive(self.directory, disk_reserve_bytes=0, max_queue_bytes=4, tail_timeout=0)
        self.addCleanup(archive.shutdown)
        with self.held_writes(archive) as (entered, _):
            self.assertTrue(self.camera_frame(101, archive=archive))
            self.assertTrue(entered["camera"].wait(2))
            archive.confirm(101)
            self.assertEqual(archive.advance_error(self.run), "raw_sensor_archive_overloaded")
            self.assertFalse(self.camera_frame(102, archive=archive))
            with archive._condition:
                run = archive._run
                self.assertEqual((run.pending_count, run.pending_bytes, run.total_count, run.total_bytes), (1, 4, 1, 4))

    def test_first_queue_rejection_latches_before_byte_budget_is_exhausted(self):
        archive = RawSensorArchive(self.directory, disk_reserve_bytes=0, max_queue_bytes=18, tail_timeout=0)
        self.addCleanup(archive.shutdown)
        with self.held_writes(archive) as (entered, _):
            self.assertTrue(self.camera_frame(101, archive=archive))
            self.assertTrue(entered["camera"].wait(2))
            self.assertIsNone(archive.advance_error(self.run))
            self.assertFalse(self.lidar_frame(101, bytes(16), archive=archive))
            self.assertFalse(self.lidar_frame(101, b"bad", archive=archive))
            self.assertEqual(archive.advance_error(self.run), "raw_sensor_archive_overloaded")
            archive.confirm(101)

    def test_total_archive_limits_are_distinct_from_queue_pressure(self):
        for limits in ({"max_run_bytes": 4}, {"max_samples": 1}, {"max_run_bytes": 4, "max_queue_bytes": 4}):
            with self.subTest(limits=limits):
                self.binding["runId"] = str(uuid.uuid4())
                archive = RawSensorArchive(self.directory, disk_reserve_bytes=0, tail_timeout=0, **limits)
                self.addCleanup(archive.shutdown)
                self.assertTrue(self.begin(archive))
                try:
                    self.assertTrue(self.camera_frame(101, archive=archive))
                    self.assertFalse(self.lidar_frame(101, bytes(16), archive=archive))
                    self.assertEqual(archive.advance_error(self.binding["runId"]), "raw_sensor_archive_capacity")
                    self.assertEqual(archive.advance_error(self.run), "raw_sensor_archive_unavailable")
                    archive.confirm(101)
                finally:
                    archive.finish()

    def test_disk_error_blocks_next_advance_without_poisoning_new_run(self):
        with self.assertLogs("backend.application.runtime.raw_sensor_archive", level="WARNING"), \
                patch.object(self.archive, "_write_packet", side_effect=OSError("write failed")):
            self.assertTrue(self.begin())
            try:
                self.assertTrue(self.camera_frame(101))
                self.archive.confirm(101)
                with self.archive._condition:
                    self.assertTrue(self.archive._condition.wait_for(lambda: self.archive._run.failed, 2))
                self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_write_failed")
            finally:
                report = self.archive.finish()
        self.assertEqual(report["status"], "failed")
        self.binding["runId"] = str(uuid.uuid4())
        self.assertTrue(self.begin())
        try:
            self.assertEqual(self.archive.advance_error(self.run), "raw_sensor_archive_unavailable")
            self.assertIsNone(self.archive.advance_error(self.binding["runId"]))
        finally:
            self.archive.finish()

    def test_parallel_disk_reservations_fail_closed_before_second_write(self):
        # Either payload fits by itself. Together they would consume reserved space.
        size = 1024 * 1024
        archive = RawSensorArchive(self.directory, disk_reserve_bytes=size, tail_timeout=0)
        self.addCleanup(archive.shutdown)
        payload = bytes(size)
        with patch("backend.application.runtime.raw_sensor_archive.shutil.disk_usage",
                   return_value=SimpleNamespace(free=size + size * 3 // 2)), \
                self.assertLogs("backend.application.runtime.raw_sensor_archive", level="WARNING"), \
                self.held_writes(archive) as (entered, _):
            self.assertTrue(archive.ingest("camera", self.camera, 101, 9.05, payload,
                                           {"format": "carla-camera-bgra8", "width": 512, "height": 512}))
            self.assertTrue(entered["camera"].wait(2))
            self.assertTrue(self.lidar_frame(101, payload, archive=archive))
            archive.confirm(101)
            with archive._condition:
                self.assertTrue(archive._condition.wait_for(lambda: archive._run.failed, 2))
            self.assertFalse(entered["lidar"].is_set())
            self.assertEqual(archive.advance_error(self.run), "raw_sensor_archive_write_failed")
        self.assertEqual(archive.manifest(self.run)["status"], "failed")

    def test_three_late_writes_cannot_publish_after_finish_deadline(self):
        self.bind_radar()
        with self.held_writes(self.archive) as (entered, _):
            self.three_samples(101)
            self.assertTrue(all(signal.wait(2) for signal in entered.values()))
            report = self.archive.finish(timeout=0)
            self.assertEqual(report["status"], "failed")
            self.assertEqual([s["sampleCount"] for s in report["sensors"]], [0, 0, 0])
            self.assertFalse(self.archive.begin({**self.binding, "runId": str(uuid.uuid4())}, 101))
        self.assertFalse((self.directory / self.run / "manifest.json").exists())
        with self.assertRaises(FileNotFoundError):
            self.archive.manifest(self.run)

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
