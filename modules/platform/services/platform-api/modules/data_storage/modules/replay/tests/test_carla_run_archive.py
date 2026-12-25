from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_carla_run_archive.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


from copy import deepcopy
import json
import os
import subprocess
import sys
import threading
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import carla_run_archive, main
from app.carla_collision_evidence import COLLISION_SCHEMA, validate_collision_evidence
from app.carla_raw_sensors import RAW_SENSOR_SCHEMA, validate_raw_sensor_summary
from app.carla_run_archive import FRAME_SCHEMA, MAX_JSON_BYTES, CarlaRunArchive, recover_carla_archives, write_replay_json
from app.data_center import build_archive_record, build_catalog, build_lineage
from app.replay_store import JsonFileReplayStore
from app.sensor_rest_contract import SENSOR_FORMATS, SENSOR_REST_RUNTIME


def run_fixture(frame=100, simulation_time=500.0):
    return {
        "id": str(uuid.uuid4()), "runId": str(uuid.uuid4()), "scenarioName": "Native fixture",
        "executionTarget": "carla-gateway", "state": "STOPPED",
        "executionBinding": {
            "scene": {"versionId": str(uuid.uuid4())},
            "algorithm": {"reference": "brake-test@v3", "snapshotHash": "a" * 64},
            "gateway": {"gatewayId": str(uuid.uuid4()), "source": {
                "worldId": "10810360700293057947", "egoId": 27, "cameraId": 35}, "sensors": []},
        },
    }, {"frame": frame, "simulationTime": simulation_time}


def step_receipt(record, frame=101, simulation_time=500.05):
    ego = {"actorId": 27, "x": 8., "y": 2., "z": 1., "yaw": 90., "pitch": 0., "roll": 0.,
           "vx": 0., "vy": 3., "vz": 0., "ax": 0., "ay": -2., "az": 0., "wx": 0., "wy": 0., "wz": 4.}
    return {
        "runId": record["runId"], "runRecordId": record["id"], "commandId": str(uuid.uuid4()),
        "status": "succeeded", "result": {
            "frame": frame, "simulationTime": simulation_time, "recordedFrame": {
                "schemaVersion": FRAME_SCHEMA, "frame": frame, "simulationTime": simulation_time,
                "wallStepMs": 10., "ego": ego,
                "control": {"source": "external", "throttle": 0., "steer": 0., "brake": .3}},
        },
    }


def sensor_step_receipt(record, frame, simulation_time, state):
    receipt = step_receipt(record, frame, simulation_time)
    result = receipt["result"]
    result["recordedFrame"]["ego"]["actorId"] = record["executionBinding"]["gateway"]["source"]["egoId"]
    command = {"throttle": 0., "steer": 0., "brake": 1.}
    sensor_evidence = {"state": state}
    input_time = simulation_time - .05
    if state == "applied":
        bindings = record["executionBinding"]["gateway"]["sensors"]
        sensor_evidence.update(requestId=str(uuid.uuid4()), plan=[{"x": 1., "y": .2, "relativeTimeSec": .1}],
            inputSensors=[{**row, "frame": frame - 1, "timestamp": input_time, "bytes": 256, "sha256": "a" * 64,
                           "metadata": {"format": SENSOR_FORMATS[row["kind"]]}}
                          for row in sorted(bindings, key=lambda row: row["kind"]) if row["kind"] in SENSOR_FORMATS])
        command = {"throttle": .1, "steer": .2, "brake": 0.}
    if state == "safe-stop":
        sensor_evidence["reason"] = "algorithm-response-invalid"
    result["recordedFrame"]["control"] = {"source": "algorithm", **command}
    result["algorithmStep"] = {"control": command,
        "observation": {"frame": frame - 1, "simulationTime": input_time, "sensorAlgorithm": sensor_evidence},
        "timing": dict.fromkeys(("acquisitionMs", "requestBuildMs", "transportMs", "validationMs", "decisionMs", "totalMs"), 1.)}
    return receipt


def raw_sensor_summary(record, start=100, end=101, status="partial"):
    gateway = record["executionBinding"]["gateway"]
    return {"schemaVersion": RAW_SENSOR_SCHEMA, "runId": record["runId"], "recordId": record["id"],
            "gatewayId": gateway["gatewayId"], "source": deepcopy(gateway["source"]),
            "startFrame": start, "endFrame": end, "status": status,
            "sensors": [{**bound, "sampleCount": 1, "droppedCount": 0, "missingCount": None}
                        for bound in gateway["sensors"]]}


def collision_summary(record, *, start=100, end=101, sensor_id=45, events=None):
    gateway = record["executionBinding"]["gateway"]
    return {"schemaVersion": COLLISION_SCHEMA, "runId": record["runId"], "recordId": record["id"],
            "gatewayId": gateway["gatewayId"], "worldId": gateway["source"]["worldId"],
            "egoId": gateway["source"]["egoId"], "sensorId": sensor_id, "startFrame": start,
            "endFrame": end, "droppedCount": 0, "events": [] if events is None else events}


def collision_event(frame=101, simulation_time=500.05):
    return {"frame": frame, "simulationTime": simulation_time, "otherActorId": 88,
            "otherActorType": "vehicle.test.sedan", "normalImpulse": {"x": 20., "y": 0., "z": -3.}}


class CarlaRunArchiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.store = JsonFileReplayStore(directory.name)
        self.record, self.start = run_fixture()
        self.archive = CarlaRunArchive(self.store, self.record, self.start)

    def test_checkpoint_bytes_match_replay_json_and_frame_is_durable_before_publication(self):
        self.bind_sensor_algorithm()
        self.archive.append(sensor_step_receipt(self.record, 101, 500.05, "priming"))
        receipt = sensor_step_receipt(self.record, 102, 500.10, "applied")
        row = {"commandId": receipt["commandId"], "recordedFrame": receipt["result"]["recordedFrame"],
               "algorithmStep": receipt["result"]["algorithmStep"]}
        expected = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        target = self.archive.directory / "frame-0000000000000102.json"
        order = []
        sync, replace = os.fsync, os.replace

        def synced(fd):
            sync(fd)
            order.append("sync")

        def publish(tmp, path):
            self.assertEqual(Path(tmp).read_bytes(), expected)
            self.assertEqual(path, target)
            replace(tmp, path)
            order.append("replace")

        with patch("app.replay_store.os.fsync", side_effect=synced), patch("app.replay_store.os.replace", side_effect=publish):
            self.archive.append(receipt)
        self.assertEqual(order, ["sync", "replace"] + ([] if os.name == "nt" else ["sync"]))
        self.assertEqual(target.read_bytes(), expected)
        self.assertEqual(self.archive.frames_written, 2)

    def test_failed_frame_sync_or_replace_does_not_advance_checkpoint_or_leave_temporary_files(self):
        self.archive.append(step_receipt(self.record))
        before = {path: path.read_bytes() for path in self.archive.directory.iterdir()}
        for operation in ("fsync", "replace"):
            with self.subTest(operation=operation), patch("app.replay_store.os." + operation, side_effect=OSError(operation)):
                with self.assertRaisesRegex(OSError, operation):
                    self.archive.append(step_receipt(self.record, 102, 500.10))
                self.assertEqual(self.archive.frames_written, 1)
                self.assertEqual({path: path.read_bytes() for path in self.archive.directory.iterdir()}, before)

    def test_subsequent_frames_do_not_probe_or_create_the_parent_directory(self):
        self.archive.append(step_receipt(self.record))
        with patch.object(Path, "is_dir", side_effect=AssertionError("unexpected directory probe")), \
                patch.object(Path, "mkdir", side_effect=AssertionError("unexpected directory creation")):
            self.archive.append(step_receipt(self.record, 102, 500.10))
        self.assertEqual(self.archive.frames_written, 2)
        replay = self.archive.finish("stop", "2026-12-14T00:00:00Z")
        self.assertEqual([row["frameId"] for row in replay["frames"]], [101, 102])

    def test_missing_bound_directory_fails_checkpoint_and_stop_without_recreating_a_journal(self):
        self.archive.append(step_receipt(self.record))
        directory = self.archive.directory
        (directory / "manifest.json").unlink()
        (directory / "frame-0000000000000101.json").unlink()
        directory.rmdir()
        with self.assertRaises(FileNotFoundError):
            self.archive.append(step_receipt(self.record, 102, 500.10))
        self.assertEqual(self.archive.frames_written, 1)
        self.assertFalse(directory.exists())
        with self.assertRaises(FileNotFoundError):
            self.archive.finish("stop", "2026-12-14T00:00:00Z")
        self.assertFalse(directory.exists())
        self.assertEqual(self.store.list(), [])

    def test_directory_lost_after_manifest_commit_is_not_recreated_even_before_first_frame(self):
        def lose_directory(path, payload):
            write_replay_json(path, payload)
            if path.name == "manifest.json":
                path.unlink()
                path.parent.rmdir()

        with patch.object(carla_run_archive, "write_replay_json", side_effect=lose_directory), \
                self.assertRaises(FileNotFoundError):
            self.archive.append(step_receipt(self.record))
        with self.assertRaises(FileNotFoundError):
            self.archive.append(step_receipt(self.record, 102, 500.10))
        with self.assertRaises(FileNotFoundError):
            self.archive.finish("stop", "2026-12-14T00:00:00Z", raw_sensor_archive_error="raw_sensor_begin_failed")
        self.assertEqual(self.archive.frames_written, 0)
        self.assertFalse(self.archive.directory.exists())
        self.assertEqual(self.store.list(), [])

    def test_checkpoint_limit_counts_utf8_bytes_and_does_not_limit_whole_replays(self):
        path = self.archive.directory / "manifest.json"
        write_replay_json(path, {"name": "车辆\n回放"})
        before = path.read_bytes()
        self.assertEqual(before, '{"name":"车辆\\n回放"}'.encode("utf-8"))
        label = "车" * (MAX_JSON_BYTES // 2)
        for invalid in (label, float("nan")):
            with self.assertRaises(ValueError):
                write_replay_json(path, {"name": invalid})
            self.assertEqual(path.read_bytes(), before)
        self.store.save({"runId": self.record["runId"], "scenarioName": label})
        self.assertEqual(self.store.load(self.record["runId"])["scenarioName"], label)

    async def test_native_collision_evidence_recovers_and_fails_zero_collision_gate_even_without_renderable_ego(self):
        self.archive = CarlaRunArchive(self.store, self.record, {**self.start, "collisionSensorId": 45})
        receipt = step_receipt(self.record)
        receipt["result"]["recordedFrame"]["ego"] = None
        self.archive.append(receipt)
        evidence = collision_summary(self.record, events=[collision_event()])
        with patch.object(self.store, "save", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.archive.finish("provider stop", "2026-12-10T00:00:00Z", collision_evidence=evidence)
        restarted = JsonFileReplayStore(self.directory)
        recover_carla_archives(restarted)
        run_id = self.record["runId"]
        with patch.object(main, "replay_store", restarted), patch.object(main, "evaluations", {}), \
                patch.object(main, "_eval_persist"):
            page = (await main.get_replay(run_id, fromFrame=0, toFrame=0))["data"]
            self.assertEqual(page["frames"], [])
            self.assertTrue(page["recording"]["collisionEvents"])
            self.assertEqual(page["recording"]["collisionEvidence"], {"schemaVersion": COLLISION_SCHEMA,
                "sensorId": 45, "sampleCount": 1, "droppedCount": 0, "unverifiedCount": 0, "coverage": "sparse"})
            event, = page["events"]
            self.assertEqual({key: event[key] for key in collision_event()}, collision_event())
            self.assertEqual((event["type"], event["source"], event["time"]), ("collision", "carla-collision-sensor", .05))
            await main._auto_evaluate_run(self.record)
            result, = main.evaluations.values()
            metric = next(item for item in result["metrics"] if item["metricId"] == "safety.collisions")
            self.assertEqual((metric["value"], metric["result"], metric["dataStatus"]), (1, "failed", "incomplete"))
            self.assertEqual(result["verdict"], "failed")
        ctx = {"replays": restarted.list(), "replay_loader": restarted.load}
        event, = (item for item in build_catalog(ctx) if item["category"] == "Event")
        self.assertEqual((event["count"], event["completeness"]), (1, "partial"))
        lineage = {item["key"]: item for item in build_lineage(run_id, ctx)["links"]}
        self.assertEqual(lineage["events"]["status"], "present")

    async def test_native_collision_without_matching_confirmed_clock_is_inconclusive(self):
        self.archive = CarlaRunArchive(self.store, self.record, {**self.start, "collisionSensorId": 45})
        self.archive.append(step_receipt(self.record))
        self.archive.append(step_receipt(self.record, frame=102, simulation_time=500.1))
        evidence = collision_summary(self.record, end=102, events=[collision_event(simulation_time=500.06)])
        replay = self.archive.finish("provider stop", "2026-12-10T00:00:00Z", collision_evidence=evidence)
        self.assertEqual(replay["recording"]["collisionEvidence"]["unverifiedCount"], 1)
        self.assertEqual(replay["recording"]["collisionEvidence"]["sampleCount"], 0)
        self.assertEqual(replay["events"], [])
        with patch.object(main, "replay_store", self.store), patch.object(main, "evaluations", {}), \
                patch.object(main, "_eval_persist"):
            await main._auto_evaluate_run(self.record)
            result, = main.evaluations.values()
            metric = next(item for item in result["metrics"] if item["metricId"] == "safety.collisions")
            self.assertEqual((metric["value"], metric["result"]), (None, "inconclusive"))

    async def test_wrong_native_collision_sensor_in_restart_marker_discards_only_events(self):
        self.archive = CarlaRunArchive(self.store, self.record, {**self.start, "collisionSensorId": 45})
        self.archive.append(step_receipt(self.record))
        evidence = collision_summary(self.record, events=[collision_event()])
        with patch.object(self.store, "save", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.archive.finish("provider stop", "2026-12-10T00:00:00Z", collision_evidence=evidence)
        path = self.archive.directory / "stop.json"
        marker = json.loads(path.read_text(encoding="utf-8"))
        marker["collisionEvidence"]["sensorId"] = 46
        path.write_text(json.dumps(marker), encoding="utf-8")
        restarted = JsonFileReplayStore(self.directory)
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(restarted)
        replay = restarted.load(self.record["runId"])
        self.assertEqual(replay["frameCount"], 1)
        self.assertEqual(replay["events"], [])
        self.assertEqual(replay["recording"]["collisionEvidenceError"], "invalid_summary")

    async def test_empty_native_collision_evidence_remains_sparse_and_inconclusive(self):
        self.archive = CarlaRunArchive(self.store, self.record, {**self.start, "collisionSensorId": 45})
        replay = self.archive.finish("provider stop", "2026-12-10T00:00:00Z",
            collision_evidence=collision_summary(self.record, end=100))
        self.assertEqual(replay["recording"]["collisionEvidence"]["sampleCount"], 0)
        self.assertEqual(replay["recording"]["collisionEvidence"]["coverage"], "sparse")
        self.assertFalse(replay["recording"]["collisionEvents"])
        with patch.object(main, "replay_store", self.store), patch.object(main, "evaluations", {}), \
                patch.object(main, "_eval_persist"):
            await main._auto_evaluate_run(self.record)
            result, = main.evaluations.values()
            metric = next(item for item in result["metrics"] if item["metricId"] == "safety.collisions")
            self.assertEqual((metric["value"], metric["result"]), (None, "inconclusive"))
            self.assertEqual(result["verdict"], "incomplete")

    def test_collision_wire_rejects_cross_run_out_of_range_duplicate_and_malformed_events(self):
        self.archive = CarlaRunArchive(self.store, self.record, {**self.start, "collisionSensorId": 45})
        evidence = collision_summary(self.record, events=[collision_event()])
        end = {"frame": 101, "simulationTime": 500.05}
        for mutate in (
            lambda value: value.update(recordId=str(uuid.uuid4())),
            lambda value: value.update(worldId="1"),
            lambda value: value.update(endFrame=102),
            lambda value: value.update(droppedCount=True),
            lambda value: value["events"].append(collision_event()),
            lambda value: value["events"][0].update(frame=100),
            lambda value: value["events"][0].update(simulationTime=float("nan")),
            lambda value: value["events"][0].update(otherActorId=27),
            lambda value: value["events"][0].update(normalImpulse={"x": 1, "y": 0}),
        ):
            bad = deepcopy(evidence)
            mutate(bad)
            with self.assertRaises(ValueError):
                validate_collision_evidence(bad, self.archive.header, end)

    async def test_stop_publishes_only_bound_frames_and_evaluates_without_demo(self):
        receipt = step_receipt(self.record)
        self.archive.append(receipt)
        self.archive.append(receipt)
        self.assertEqual(self.store.list(), [])
        replay = self.archive.finish("stop", "2026-12-10T00:00:00Z")
        self.assertEqual(self.archive.finish("retry", "2026-12-10T00:02:00Z"), replay)
        self.assertEqual(replay["frameCount"], 1)
        self.assertEqual(replay["recordId"], self.record["id"])
        self.assertEqual(replay["frames"][0]["simTime"], .05)
        self.assertEqual(replay["frames"][0]["ego"]["y"], -2.)
        self.assertEqual(replay["frames"][0]["ego"]["yaw"], -90.)
        self.assertAlmostEqual(replay["frames"][0]["ego"]["speed"], 3.)
        self.assertAlmostEqual(replay["frames"][0]["ego"]["accel"], -2.)
        self.assertIsNone(replay["frames"][0]["collisions"])
        self.assertFalse(replay["recording"]["rawSensors"])
        self.assertEqual(replay["recording"]["algorithmVersionId"], "brake-test@v3")
        self.assertEqual(replay["recording"]["observedFrames"], 1)
        self.assertFalse(self.archive.directory.exists())
        with patch.object(main, "replay_store", self.store), patch.object(main, "evaluations", {}), \
                patch.object(main, "_eval_persist"), patch.object(main, "_node_info", side_effect=AssertionError):
            await main._auto_evaluate_run(self.record)
            await main._auto_evaluate_run(self.record)
            evaluation, = main.evaluations.values()
            self.assertEqual(evaluation["recordId"], self.record["id"])
            self.assertEqual(evaluation["verdict"], "incomplete")
            self.assertEqual(evaluation["completeness"]["events"]["status"], "missing")
            by_id = {metric["metricId"]: metric for metric in evaluation["metrics"]}
            self.assertEqual(by_id["execution.sim_rate_hz"]["value"], 20)
            self.assertEqual(by_id["execution.step_time_mean_ms"]["result"], "inconclusive")
            self.assertIsNone(by_id["safety.collisions"]["value"])
            self.assertIsNone(by_id["sensor.lidar_completeness"]["value"])
            page = (await main.get_replay(self.record["runId"], fromFrame=0, toFrame=3))["data"]
            self.assertFalse(page["recording"]["rawSensors"])

    async def test_reports_gaps_for_invalid_or_missing_ego_and_missing_final_frame(self):
        self.archive.append(step_receipt(self.record))
        receipt = step_receipt(self.record, frame=102, simulation_time=500.1)
        receipt["result"]["recordedFrame"]["ego"] = None
        self.archive.append(receipt)
        mismatched = step_receipt(self.record, frame=103, simulation_time=500.15)
        mismatched["result"]["recordedFrame"]["ego"]["actorId"] = 4
        with self.assertRaises(ValueError):
            self.archive.append(mismatched)
        replay = self.archive.finish("stop", "2026-12-10T00:00:00Z")
        self.assertEqual(replay["frameCount"], 1)
        self.assertEqual(replay["gaps"][0]["fromFrameId"], 102)
        self.assertEqual(replay["gaps"][0]["toFrameId"], 103)
        self.assertEqual(replay["durationSec"], .15)
        self.assertEqual(replay["recording"]["missingEgoFrames"], 1)
        self.assertEqual(replay["unrenderableFrames"][0]["recordedFrame"]["frame"], 102)

    async def test_failed_final_write_recovers_from_stop_marker_without_reexecuting(self):
        self.archive.append(step_receipt(self.record))
        with patch.object(self.store, "save", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.archive.finish("stop", "2026-12-10T00:00:00Z")
        self.assertTrue((self.archive.directory / "stop.json").exists())
        reopened = JsonFileReplayStore(self.directory)
        recover_carla_archives(reopened)
        recover_carla_archives(reopened)
        self.assertEqual(len(reopened.list()), 1)
        replay = reopened.load(self.record["runId"])
        self.assertEqual(replay["frames"][0]["frameId"], 101)
        self.assertFalse(self.archive.directory.exists())

    def test_ignored_save_or_different_public_readback_retains_stop_and_frames(self):
        self.archive.append(step_receipt(self.record))
        marker = self.archive.directory / "stop.json"
        with patch.object(self.store, "save", return_value=None), self.assertRaises(FileNotFoundError):
            self.archive.finish("stop", "2026-12-12T00:00:00Z")
        self.assertTrue(marker.exists())
        with patch.object(self.store, "load", side_effect=[FileNotFoundError(), {}]), self.assertRaises(ValueError):
            self.archive.finish("stop", "2026-12-12T00:00:00Z")
        self.assertTrue(marker.exists())
        self.assertEqual(len(list(self.archive.directory.glob("frame-*.json"))), 1)
        recover_carla_archives(self.store)
        self.assertFalse(marker.exists())
        self.assertEqual(self.store.load(self.archive.run_id)["frameCount"], 1)

    def test_invalid_existing_replay_does_not_hide_receipt_corruption_or_block_other_runs(self):
        self.bind_sensor_algorithm()
        self.archive.append(sensor_step_receipt(self.record, 101, 500.05, "priming"))
        self.archive.append(sensor_step_receipt(self.record, 102, 500.1, "applied"))
        with patch.object(Path, "unlink", side_effect=OSError("cleanup failed")), \
                self.assertLogs("app.carla_run_archive", level="WARNING"):
            original = self.archive.finish("stop", "2026-12-12T00:00:00Z")
        other, start = run_fixture()
        pending = CarlaRunArchive(self.store, other, start)
        pending.append(step_receipt(other))
        with patch.object(self.store, "save", side_effect=OSError("offline")), self.assertRaises(OSError):
            pending.finish("stop", "2026-12-12T00:00:00Z")
        for mutate in (
            lambda r: r.update(recording=["malformed"]),
            lambda r: r["frames"].__setitem__(1, r["frames"][0]),
            lambda r: r["frames"].reverse(),
            lambda r: r["frames"][1]["recordedFrame"].update(simulationTime=500.09),
            lambda r: r["frames"][1]["ego"].update(brake=1.),
            lambda r: r["frames"][1]["algorithmStep"]["control"].update(steer=-.3),
        ):
            broken = deepcopy(original)
            mutate(broken)
            with self.assertRaises(ValueError):
                self.archive.verify_sensor_loop_replay(broken)
            self.store.save(broken)
            with self.assertLogs("app.carla_run_archive", level="WARNING"):
                recover_carla_archives(self.store)
            self.assertTrue((self.archive.directory / "stop.json").exists())
            self.assertEqual(self.store.load(other["runId"])["frameCount"], 1)
        broken = deepcopy(original)
        broken["recording"]["rawSensorArchiveError"] = "raw_sensor_finish_failed"
        self.store.save(broken)
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        self.assertTrue((self.archive.directory / "stop.json").exists())
        broken = deepcopy(original)
        broken["frames"][1]["commandId"] = str(uuid.uuid4())
        self.store.save(broken)
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        self.assertEqual(len(list(self.archive.directory.glob("frame-*.json"))), 2)
        # The first frame was already cleaned when the process stopped.
        self.store.save(original)
        next(self.archive.directory.glob("frame-*101.json")).unlink()
        recover_carla_archives(self.store)
        self.assertFalse(self.archive.directory.exists())
        self.assertEqual(self.store.load(self.archive.run_id), original)

    def test_sealed_reads_overlap_but_validation_and_replay_stay_in_frame_order(self):
        self.bind_sensor_algorithm()
        frames = list(range(101, 141))
        for i, frame in enumerate(frames):
            self.archive.append(sensor_step_receipt(self.record, frame, 500 + (i + 1) * .05,
                                                    "applied" if i else "priming"))
        read, later = carla_run_archive._read, threading.Event()
        workers = set()
        lock = threading.Lock()

        def reordered(path):
            if path.name.startswith("frame-"):
                with lock:
                    workers.add(threading.current_thread())
                if path.name.endswith("101.json"):
                    self.assertTrue(later.wait(2.))
                if path.name.endswith("102.json"):
                    later.set()
            return read(path)

        with patch.object(carla_run_archive, "_read", side_effect=reordered):
            result = self.archive.finish("stop", "2026-12-12T00:00:00Z")
        self.assertTrue(2 <= len(workers) <= carla_run_archive._READERS)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertEqual([frame["frameId"] for frame in result["frames"]], frames)
        self.archive.verify_sensor_loop_replay(result)
        self.assertEqual(self.store.load(self.record["runId"]), result)

    def test_read_failure_closes_pool_and_preserves_whole_journal_for_recovery(self):
        for frame in range(101, 113):
            self.archive.append(step_receipt(self.record, frame, 500 + (frame - 100) * .05))
        location = self.archive.directory
        target = location / "frame-0000000000000103.json"
        original = target.read_bytes()
        damaged = json.loads(original)
        damaged["recordedFrame"]["frame"] = 104
        for content in (b"x" * (MAX_JSON_BYTES + 1), json.dumps(damaged).encode()):
            target.write_bytes(content)
            with self.assertRaises(ValueError):
                self.archive.finish("stop", "2026-12-12T00:00:00Z")
            self.assertEqual(len(list(location.glob("frame-*.json"))), 12)
            self.assertTrue((location / "stop.json").exists())
            self.assertEqual(self.store.list(), [])
        target.write_bytes(original)
        with patch("threading.Thread.start", side_effect=RuntimeError("no thread")), self.assertRaises(OSError):
            self.archive.finish("stop", "2026-12-12T00:00:00Z")
        self.assertTrue((location / "stop.json").exists())
        recover_carla_archives(self.store)
        self.assertEqual(self.store.load(self.record["runId"])["frameCount"], 12)
        self.assertFalse(location.exists())

    def test_sensor_evidence_checks_bound_inputs_independently_of_a_slow_camera(self):
        self.bind_sensor_algorithm()
        gateway = self.record["executionBinding"]["gateway"]
        gateway["sensors"].append({"kind": "camera", "sensorId": 35, "parentId": 27, "generation": 5})
        self.archive = CarlaRunArchive(self.store, self.record, {**self.start, "rawSensorArchiveArmed": True})
        self.archive.append(sensor_step_receipt(self.record, 101, 500.05, "priming"))
        self.archive.append(sensor_step_receipt(self.record, 102, 500.10, "applied"))
        raw = raw_sensor_summary(self.record, end=102)
        raw["sensors"][0].update(sampleCount=2, missingCount=0)
        replay = self.archive.finish("stop", "2026-12-12T00:00:00Z", raw_sensor_archive=raw)
        self.archive.verify_sensor_loop_replay(replay)
        for change in ({"missingCount": None}, {"sampleCount": 1}, {"droppedCount": 1}, {"generation": 10}):
            broken = deepcopy(replay)
            broken["recording"]["rawSensorArchive"]["sensors"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.archive.verify_sensor_loop_replay(broken)
        replay["recording"].pop("rawSensorArchive")
        with self.assertRaises(ValueError):
            self.archive.verify_sensor_loop_replay(replay)

    async def test_recorder_never_turns_open_checkpoint_into_terminal_archive(self):
        self.archive.append(step_receipt(self.record))
        recover_carla_archives(JsonFileReplayStore(self.directory))
        self.assertEqual(self.store.list(), [])
        files = list(self.archive.directory.glob("frame-*.json"))
        self.assertEqual(len(files), 1)
        self.assertEqual(json.loads(files[0].read_text("utf-8"))["recordedFrame"]["frame"], 101)

    async def test_native_lineage_does_not_label_unrecorded_events_or_sensors_complete(self):
        self.archive.append(step_receipt(self.record))
        self.archive.finish("stop", "2026-12-10T00:00:00Z")
        run_id = self.record["runId"]
        ctx = {"replays": self.store.list(), "replay_loader": self.store.load}
        lineage = build_lineage(run_id, ctx)
        links = {link["key"]: link for link in lineage["links"]}
        self.assertEqual(links["algorithmVersion"]["id"], "brake-test@v3")
        self.assertEqual(links["vehicles"]["id"], "27")
        self.assertEqual(links["events"]["status"], "missing")
        self.assertEqual(links["sensors"]["status"], "missing")
        entries = {item["category"]: item for item in build_catalog(ctx)}
        self.assertEqual(entries["Control"]["count"], 1)
        self.assertEqual(entries["Trajectory"]["completeness"], "partial")
        self.assertNotIn("Event", entries)
        manifest = build_archive_record(run_id, None, ctx, "2026-12-10T00:00:00Z")
        self.assertEqual([entry["category"] for entry in manifest["items"]], ["Control", "Trajectory"])

    def bind_raw_sensor(self):
        self.record["executionBinding"]["gateway"]["sensors"] = [
            {"kind": "camera", "sensorId": 35, "parentId": 27, "generation": 5}]
        self.archive = CarlaRunArchive(self.store, self.record, self.start)

    def bind_sensor_algorithm(self):
        binding = self.record["executionBinding"]
        binding["gateway"]["sensors"] = [{"kind": "lidar", "sensorId": 44, "parentId": 27, "generation": 4}]
        binding["algorithm"]["snapshot"] = {"params": {"runtime": SENSOR_REST_RUNTIME, "sensors": ["lidar"]}}
        self.archive = CarlaRunArchive(self.store, self.record, self.start)

    def prepare_wal(self, *, expect_failure=False):
        self.bind_sensor_algorithm()
        self.archive.bind_mode("realtime-wal")
        if expect_failure:
            self.addCleanup(self.assertRaises, OSError, self.archive.wal.close)
        else:
            self.addCleanup(self.archive.wal.close)
        self.archive.append(sensor_step_receipt(self.record, 101, 500.05, "priming"))
        self.archive.append(sensor_step_receipt(self.record, 102, 500.1, "applied"))
        return self.archive.directory

    def test_wal_stop_marker_survives_publication_failure_and_restarts_idempotently(self):
        directory = self.prepare_wal()
        self.assertFalse(list(directory.glob("frame-*.json")))
        with patch.object(self.store, "save", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.archive.finish("stop", "2026-12-14T00:00:00Z")
        marker = json.loads((directory / "stop.json").read_bytes())
        self.assertEqual(marker["walSeal"], self.archive.wal.seal())
        self.assertEqual(self.archive.wal.stats()["synced"], 2)
        recover_carla_archives(self.store)
        recover_carla_archives(self.store)
        replay = self.store.load(self.record["runId"])
        self.assertEqual(replay["recording"]["archiveMode"], "realtime-wal")
        self.assertEqual(replay["recording"]["walSeal"], marker["walSeal"])
        self.archive.verify_sensor_loop_replay(replay)
        self.assertFalse(directory.exists())

    def test_process_exit_with_unsynced_receipts_before_and_after_stop_marker(self):
        # Exercise the actual archive and restart reader in separate processes.
        # Hold off the timer so the child can prove both receipts are unsynced.
        script = """
import json, os, sys
from app.carla_run_archive import CarlaRunArchive
from app.replay_store import JsonFileReplayStore
record, start, receipts, stopped = json.load(sys.stdin)
archive = CarlaRunArchive(JsonFileReplayStore(sys.argv[1]), record, start)
archive.bind_mode("realtime-wal")
archive.wal._interval = 60
for receipt in receipts:
    archive.check_advance()
    archive.append(receipt)
def crash():
    os._exit(7 if archive.wal.stats()["pending"] == 2 else 8)
if stopped:
    archive.wal.close = crash
    archive.finish("stop", "2026-12-14T00:00:00Z")
else:
    crash()
"""
        self.bind_sensor_algorithm()
        receipts = [sensor_step_receipt(self.record, 101, 500.05, "priming"),
                    sensor_step_receipt(self.record, 102, 500.1, "applied")]
        for stopped in (False, True):
            with self.subTest(stopped=stopped), TemporaryDirectory() as root:
                child = subprocess.run([sys.executable, "-c", script, root], cwd=Path(_LEGACY_FILE).resolve().parent,
                    input=json.dumps([self.record, self.start, receipts, stopped]).encode(), timeout=15)
                self.assertEqual(child.returncode, 7)
                store = JsonFileReplayStore(root)
                directory = store.directory / ".carla-pending" / self.record["runId"]
                self.assertEqual((directory / "stop.json").exists(), stopped)
                if stopped:
                    recover_carla_archives(store)
                    replay = store.load(self.record["runId"])
                    rows = replay["frames"]
                    self.assertEqual(replay["recording"]["walSeal"]["count"], 2)
                    self.assertFalse(directory.exists())
                else:
                    with self.assertLogs("app.carla_run_archive", level="WARNING"):
                        recover_carla_archives(store)
                    self.assertEqual(store.list(), [])
                    recovered = json.loads((directory / "recovered.json").read_bytes())
                    self.assertEqual(recovered["status"], "stop-unconfirmed")
                    rows = recovered["rows"]
                for row, receipt in zip(rows, receipts, strict=True):
                    self.assertEqual(row["commandId"], receipt["commandId"])
                    for key in ("recordedFrame", "algorithmStep"):
                        self.assertEqual(row[key], receipt["result"][key])

    def test_published_wal_cleanup_interruption_rechecks_the_public_file(self):
        directory = self.prepare_wal()
        unlink = Path.unlink
        def interrupt(path, *args, **kwargs):
            if path == directory / "frames.wal":
                raise OSError("cleanup interrupted")
            return unlink(path, *args, **kwargs)
        with patch.object(Path, "unlink", interrupt), self.assertLogs("app.carla_run_archive", level="WARNING"):
            published = self.archive.finish("stop", "2026-12-14T00:00:00Z")
        self.assertFalse((directory / "stop.json").exists())
        self.assertTrue((directory / "frames.wal").exists())
        conflict = deepcopy(published)
        conflict["frames"][0]["commandId"] = str(uuid.uuid4())
        self.store.save(conflict)
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        self.assertTrue((directory / "frames.wal").exists())
        self.assertFalse((directory / "recovered.json").exists())
        self.store.save(published)
        with patch.object(self.store, "save") as save:
            recover_carla_archives(self.store)
            save.assert_not_called()
        self.assertFalse(directory.exists())
        self.assertEqual(self.store.load(self.record["runId"]), published)

    def test_wal_stop_before_failed_sync_only_publishes_after_recovery_sync(self):
        directory = self.prepare_wal(expect_failure=True)
        wal = self.archive.wal
        wal.drain()
        # Fail the real worker's final sync without affecting stop.json fsync.
        sync = os.fsync
        def fail_worker(fd):
            if threading.current_thread() is wal._worker:
                raise OSError("sync failed")
            sync(fd)
        with patch.object(os, "fsync", side_effect=fail_worker):
            wal.check_ready()
            self.archive.append(sensor_step_receipt(self.record, 103, 500.15, "applied"))
            with self.assertRaises(OSError):
                self.archive.finish("stop", "2026-12-14T00:00:00Z")
        self.assertTrue((directory / "stop.json").exists())
        self.assertTrue(wal.stats()["failed"])
        with patch.object(os, "fsync", side_effect=OSError("still offline")), \
                self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        self.assertEqual(self.store.list(), [])
        recover_carla_archives(self.store)
        self.assertEqual(self.store.load(self.record["runId"])["frameCount"], 3)

    def test_open_wal_recovers_complete_prefix_without_a_public_replay_or_stop(self):
        previous = carla_run_archive.pending_journals(self.store)
        directory = self.prepare_wal()
        recover_carla_archives(self.store, previous)
        self.assertFalse((directory / "recovered.json").exists())
        self.archive.wal.close()
        with (directory / "frames.wal").open("ab") as stream:
            stream.write(b'{"seq":3')
        original = (directory / "frames.wal").read_bytes()
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        recovered = json.loads((directory / "recovered.json").read_bytes())
        self.assertEqual(recovered["status"], "stop-unconfirmed")
        self.assertEqual(recovered["last"], self.archive.last_step)
        self.assertEqual([row["recordedFrame"]["frame"] for row in recovered["rows"]], [101, 102])
        self.assertEqual((directory / "frames.wal").read_bytes(), original)
        self.assertFalse((directory / "stop.json").exists())
        self.assertEqual(self.store.list(), [])

    def test_sealed_wal_refuses_missing_and_conflicting_records(self):
        directory = self.prepare_wal()
        with patch.object(self.store, "save", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.archive.finish("stop", "2026-12-14T00:00:00Z")
        path = directory / "frames.wal"
        original = path.read_bytes()
        marker = json.loads((directory / "stop.json").read_bytes())
        for bad in (original[:-1], original.splitlines(keepends=True)[0], original + b'{}\n'):
            path.write_bytes(bad)
            with self.assertLogs("app.carla_run_archive", level="WARNING"):
                recover_carla_archives(self.store)
            self.assertEqual(self.store.list(), [])
            self.assertTrue((directory / "stop.json").exists())
        path.write_bytes(original)
        for change in ({"end": self.start}, {"walSeal": None}, {"walSeal": {"count": 2, "digest": "0" * 64}}):
            write_replay_json(directory / "stop.json", {**marker, **change})
            with self.assertLogs("app.carla_run_archive", level="WARNING"):
                recover_carla_archives(self.store)
            self.assertEqual(self.store.list(), [])
        write_replay_json(directory / "stop.json", marker)
        write_replay_json(directory / "frame-0000000000000101.json", {})
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            recover_carla_archives(self.store)
        self.assertEqual(self.store.list(), [])

    async def test_recovered_sensor_algorithm_evidence_rejects_wrong_frame_without_discarding_telemetry(self):
        self.bind_sensor_algorithm()
        self.archive.append(sensor_step_receipt(self.record, 101, 500.05, "priming"))
        applied = sensor_step_receipt(self.record, 102, 500.10, "applied")
        self.archive.append(applied)
        self.archive.append(applied)  # The same receipt is idempotent.
        wrong_actor = sensor_step_receipt(self.record, 103, 500.15, "applied")
        wrong_actor["result"]["algorithmStep"]["observation"]["sensorAlgorithm"]["inputSensors"][0]["generation"] += 1
        self.archive.append(wrong_actor)
        self.archive.append(sensor_step_receipt(self.record, 104, 500.20, "safe-stop"))
        with patch.object(self.store, "save", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.archive.finish("stop", "2026-12-10T00:00:00Z")
        # Inject evidence for the wrong CARLA actor into the restart journal.
        path = next(self.archive.directory.glob("frame-*103.json"))
        row = json.loads(path.read_text("utf-8"))
        self.assertNotIn("algorithmStep", row)
        row["algorithmStep"] = wrong_actor["result"]["algorithmStep"]
        path.write_text(json.dumps(row), encoding="utf-8")
        restarted = JsonFileReplayStore(self.directory)
        recover_carla_archives(restarted)
        with patch.object(main, "replay_store", restarted), patch.object(main, "evaluations", {}), \
                patch.object(main, "_eval_persist"):
            page = (await main.get_replay(self.record["runId"], fromFrame=0, toFrame=5))["data"]
            self.assertEqual(len(page["frames"]), 4)
            self.assertEqual(page["frames"][1]["algorithmStep"], applied["result"]["algorithmStep"])
            self.assertNotIn("algorithmStep", page["frames"][2])
            self.assertEqual(page["recording"]["sensorAlgorithmCoverage"],
                {"primingFrames": 1, "appliedFrames": 1, "safeStopFrames": 1, "missingFrames": 1})
            await main._auto_evaluate_run(self.record)
            evaluation, = main.evaluations.values()
            self.assertEqual(evaluation["verdict"], "incomplete")
            self.assertEqual(evaluation["completeness"]["sensorAlgorithm"]["status"], "incomplete")

    async def test_raw_summary_survives_restart_and_keeps_sensor_metrics_inconclusive(self):
        self.bind_raw_sensor()
        self.archive.append(step_receipt(self.record))
        raw = raw_sensor_summary(self.record)
        with patch.object(self.store, "save", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.archive.finish("stop", "2026-12-10T00:00:00Z", raw_sensor_archive=raw)
        restarted = JsonFileReplayStore(self.directory)
        recover_carla_archives(restarted)
        run_id = self.record["runId"]
        self.assertEqual(restarted.load(run_id)["recording"]["rawSensorArchive"], raw)
        ctx = {"replays": restarted.list(), "replay_loader": restarted.load}
        entries = {item["category"]: item for item in build_catalog(ctx)}
        self.assertEqual(entries["Sensor"]["count"], 1)
        self.assertEqual(entries["Sensor"]["completeness"], "partial")
        lineage = {item["key"]: item for item in build_lineage(run_id, ctx)["links"]}
        self.assertEqual(lineage["sensors"]["status"], "present")
        self.assertEqual(lineage["events"]["status"], "missing")
        manifest = build_archive_record(run_id, None, ctx, "2026-12-10T00:00:00Z")
        sensor, = (item for item in manifest["items"] if item["category"] == "Sensor")
        self.assertEqual(sensor["sampleCount"], 1)
        with patch.object(main, "replay_store", restarted), patch.object(main, "evaluations", {}), \
                patch.object(main, "_eval_persist"):
            page = (await main.get_replay(run_id, fromFrame=0, toFrame=3))["data"]
            self.assertTrue(page["recording"]["rawSensors"])
            self.assertEqual(page["recording"]["rawSensorArchive"], raw)
            await main._auto_evaluate_run(self.record)
            evaluation, = main.evaluations.values()
            self.assertEqual(evaluation["verdict"], "incomplete")
            by_id = {metric["metricId"]: metric for metric in evaluation["metrics"]}
            self.assertIsNone(by_id["sensor.lidar_completeness"]["value"])
            self.assertIn("已归档 1 份原始样本", evaluation["completeness"]["liveScan"]["detail"])

    async def test_wrong_source_summary_does_not_discard_telemetry(self):
        self.bind_raw_sensor()
        self.archive.append(step_receipt(self.record))
        summary = raw_sensor_summary(self.record)
        summary["sensors"][0]["generation"] += 1
        with self.assertLogs("app.carla_run_archive", level="WARNING"):
            replay = self.archive.finish("stop", "2026-12-10T00:00:00Z", raw_sensor_archive=summary)
        self.assertEqual(replay["frameCount"], 1)
        self.assertFalse(replay["recording"]["rawSensors"])
        self.assertNotIn("rawSensorArchive", replay["recording"])
        self.assertEqual(replay["recording"]["rawSensorArchiveError"], "invalid_summary")

    async def test_early_recorder_failure_is_published_without_claiming_samples(self):
        self.bind_raw_sensor()
        replay = self.archive.finish("stop", "2026-12-10T00:00:00Z",
            raw_sensor_archive_error="raw_sensor_begin_failed")
        recording = self.store.load(self.record["runId"])["recording"]
        self.assertEqual(replay["frameCount"], 0)
        self.assertEqual(recording["rawSensorArchiveError"], "raw_sensor_begin_failed")
        self.assertEqual(recording["rawSensorCoverage"], "failed")
        self.assertFalse(recording["rawSensors"])

    async def test_reported_recorder_error_reduces_otherwise_complete_sample_coverage(self):
        self.bind_raw_sensor()
        self.archive.append(step_receipt(self.record))
        summary = raw_sensor_summary(self.record, status="complete")
        summary["sensors"][0]["missingCount"] = 0
        replay = self.archive.finish("stop", "2026-12-10T00:00:00Z", raw_sensor_archive=summary,
            raw_sensor_archive_error="raw_sensor_confirm_failed")
        self.assertEqual(replay["recording"]["rawSensorArchive"], summary)
        self.assertEqual(replay["recording"]["rawSensorCoverage"], "partial")
        self.assertTrue(replay["recording"]["rawSensors"])

    async def test_raw_coverage_is_persisted_even_when_ego_checkpoint_is_missing(self):
        self.bind_raw_sensor()
        receipt = step_receipt(self.record)
        del receipt["result"]["recordedFrame"]
        self.archive.append(receipt)
        summary = raw_sensor_summary(self.record, status="failed")
        summary["sensors"][0]["sampleCount"] = 0
        replay = self.archive.finish("stop", "2026-12-10T00:00:00Z", raw_sensor_archive=summary)
        self.assertEqual(replay["frameCount"], 0)
        self.assertFalse(replay["recording"]["rawSensors"])
        self.assertEqual(replay["recording"]["rawSensorArchive"]["status"], "failed")
        self.assertEqual(replay["gaps"][0]["fromFrameId"], 101)
        self.assertEqual(replay["gaps"][0]["toFrameId"], 101)
        self.assertEqual(self.archive.finish("retry", "2026-12-10T00:01:00Z",
                                             raw_sensor_archive=summary), replay)

    async def test_failed_archive_keeps_verified_samples_available_without_claiming_a_pass(self):
        self.bind_raw_sensor()
        self.archive.append(step_receipt(self.record))
        replay = self.archive.finish("stop", "2026-12-10T00:00:00Z",
            raw_sensor_archive=raw_sensor_summary(self.record, status="failed"))
        recording = replay["recording"]
        self.assertEqual(recording["rawSensorCoverage"], "failed")
        self.assertTrue(recording["rawSensors"])
        run_id = self.record["runId"]
        ctx = {"replays": self.store.list(), "replay_loader": self.store.load}
        sensor, = (item for item in build_catalog(ctx) if item["category"] == "Sensor")
        self.assertEqual(sensor["count"], 1)
        self.assertEqual(sensor["completeness"], "partial")
        lineage = {item["key"]: item for item in build_lineage(run_id, ctx)["links"]}
        self.assertIn("归档失败", lineage["sensors"]["detail"])
        manifest = build_archive_record(run_id, None, ctx, "2026-12-10T00:00:00Z")
        sensor, = (item for item in manifest["items"] if item["category"] == "Sensor")
        self.assertEqual(sensor["archiveStatus"], "failed")

    async def test_coverage_contract_rejects_unbound_ranges_duplicates_and_unproven_complete(self):
        self.bind_raw_sensor()
        valid = raw_sensor_summary(self.record, status="complete")
        valid["sensors"][0]["missingCount"] = 0
        gateway = self.record["executionBinding"]["gateway"]
        def validate(summary):
            return validate_raw_sensor_summary(summary, run_id=self.record["runId"], record_id=self.record["id"],
                gateway=gateway, start_frame=100, end_frame=101)
        self.assertEqual(validate(valid), valid)
        incomplete_span = deepcopy(valid)
        incomplete_span["endFrame"] = 102
        with self.assertRaises(ValueError):
            validate_raw_sensor_summary(incomplete_span, run_id=self.record["runId"], record_id=self.record["id"],
                gateway=gateway, start_frame=100, end_frame=102)
        for transform in (
            lambda summary: summary.update(runId=str(uuid.uuid4())),
            lambda summary: summary.update(endFrame=102),
            lambda summary: summary["source"].update(worldId="55"),
            lambda summary: summary["sensors"][0].update(sensorId=99),
            lambda summary: summary["sensors"][0].update(sampleCount=True),
            lambda summary: summary["sensors"][0].update(sampleCount=2),
            lambda summary: summary["sensors"][0].update(droppedCount=1),
            lambda summary: summary["sensors"][0].update(missingCount=None),
            lambda summary: summary["sensors"].append(deepcopy(summary["sensors"][0])),
            lambda summary: summary["sensors"].clear(),
        ):
            mutated = deepcopy(valid)
            transform(mutated)
            with self.assertRaises(ValueError):
                validate(mutated)
