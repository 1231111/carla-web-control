"""Offline checks of series integrity. Fixtures never feed the native verifier."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class SeriesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(Path(__file__).parent / "scripts"), *sys.path]):
            import verify_hil_series
        cls.series = verify_hil_series

    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.args = SimpleNamespace(output=Path(directory) / "evidence", port=25800, archive_mode="strict",
                                    client_workers=4, min_free_memory_gib=8, min_free_commit_gib=10, preflight_timeout=0)
        for method, value in (("listener_pids", {}), ("require_available", None), ("_fingerprint", "fixed"),
                              ("_memory", {"physicalBytes": 8 * 2**30, "commitAvailableBytes": 10 * 2**30})):
            self.enterContext(patch.object(self.series, method, return_value=value))

    def batch(self, port, *, late=False):
        def run(count, fault):
            steps = [40.] * count
            if late and not fault:
                steps[0] = 50.001
            loop = dict(state="stopped", completedSteps=count, maxSteps=12 if fault else count,
                        checkpointFailures=0, lastError="algorithm-response-invalid" if fault else None,
                        stageTimingsMs=[{}] * count, stepWallMs=steps, stepP95Ms=40., totalWallMs=10000.)
            proof = dict(frames=count, intervals=count - 1, jerkRmsMps3=2.,
                         metric=dict(metricId="control.accel_smoothness", rule="le", value=2.,
                                     threshold=5., result="passed", dataStatus="complete"))
            return dict(runId=f"run-{port}-{count}", recordId=f"record-{port}-{count}", passed=True,
                        loop=loop, replaySurvivesManagementRestart=True, authenticatedArchiveReadback=True,
                        archiveManifestStatus="complete", frames=[{"frame": i} for i in range(count)],
                        algorithmRequests=[{"staleEcho": fault and i == count - 2} for i in range(count - 1)],
                        sensorAlgorithmCoverage=dict(primingFrames=1, appliedFrames=count-1-int(fault),
                                                     safeStopFrames=int(fault), missingFrames=0),
                        confirmedSensorSamples=dict(lidar=count, radar=count), staleFaultBrake=1. if fault else None,
                        sensorClocks={kind: dict(matched=count, lastFrameMatched=True, maxErrorSec=0.)
                                      for kind in ("lidar", "radar")},
                        realTime20Hz=not (late or fault), effectiveFullLoopHz=count/10,
                        expectedMaxSteps=count, motionEvidence=proof,
                        confirmedStepWallMs=dict(count=count, median=40., p95=40., max=max(steps), over50ms=int(late)))
        gate = dict(checkedBatches=["healthy"], failedBatches=[])
        return dict(stage="complete", engineVersion="1.0", rendering="NullRHI", simulationStepSeconds=.05,
                    ports=list(range(port, port + 6)), algorithmHttp="keep-alive", egoControlFixture="smooth low speed",
                    clientWorkersRequested=4, isolatedPriority=dict(requested="default", atStart=32, atStop=32),
                    resourceGuard={"samples": [{}]}, replaySurvivesManagementRestart=True, passed=not late,
                    realtimeGate=dict(gate, functionalPassed=True, failedBatches=["healthy"] if late else []),
                    smoothnessGate=gate, runs=dict(healthy=run(240, False), staleFrame=run(7, True)))

    def wal_batch(self, port, *, late=False):
        from backend.test_loop_timing import wal_loop
        from verify_sensor_algorithm import wal_batch_evidence
        report = self.batch(port, late=late)
        del report["realtimeGate"]
        report.update(archiveMode="realtime-wal", walTimingGate=dict(
            required=True, functionalPassed=True, healthyWithin50ms=not late, healthyFullBatchAtLeast20Hz=True))
        for name, run in report["runs"].items():
            fault = name == "staleFrame"
            count = len(run["frames"])
            loop = wal_loop(count, late=late and not fault, fault=fault)
            loop["totalWallMs"] = count * 50.
            for key in ("confirmedStepWallMs", "effectiveFullLoopHz"):
                del run[key]
            run.update(archiveMode="realtime-wal", loop=loop, realTime20Hz=False,
                       walSeal=dict(count=count, digest="a" * 64), **wal_batch_evidence(loop, count))
        return report

    def test_wal_plan_separates_confirmation_and_preserves_a_failed_slot(self):
        self.args.archive_mode = "realtime-wal"
        def launch(args, port):
            plan = json.loads((args.output / "plan.json").read_bytes())
            self.assertEqual(plan["archiveMode"], "realtime-wal")
            self.assertIn("--require-wal-timing", plan["flags"])
            self.assertNotIn("--require-realtime", plan["flags"])
            return int(port == 25810), self.wal_batch(port, late=port == 25810)
        with patch.object(self.series, "_run_child", side_effect=launch):
            result = self.series.run_series(self.args)
        self.assertFalse(result["passed"])
        self.assertEqual(result["archiveMode"], "realtime-wal")
        self.assertEqual([b["passed"] for b in result["batches"]], [True, False, True])
        self.assertEqual(result["batches"][1]["lateFrames"], [0])
        self.assertEqual(result["batches"][2]["wal"]["synced"], 240)

    def test_series_rejects_mixed_modes_wrong_drain_or_forged_summary(self):
        with self.assertRaises(ValueError):
            self.series._verify_runs(self.wal_batch(25800), 4, set())
        for change in (lambda b: b["runs"]["staleFrame"].update(archiveMode="strict"),
                       lambda b: b["runs"]["healthy"]["loop"]["wal"].update(pending=1),
                       lambda b: b["runs"]["healthy"]["walSeal"].update(digest=""),
                       lambda b: b["runs"]["healthy"].update(walFullBatchHz=21.),
                       lambda b: b["walTimingGate"].update(healthyFullBatchAtLeast20Hz=False)):
            batch = self.wal_batch(25800)
            change(batch)
            with self.subTest(change=change), self.assertRaises((ValueError, RuntimeError)):
                self.series._verify_runs(batch, 4, set(), "realtime-wal")

    def test_series_is_frozen_before_launch_and_cannot_overwrite_an_attempt(self):
        def launch(args, port):
            plan = json.loads((args.output / "plan.json").read_bytes())
            self.assertEqual(plan["ports"], [25800, 25810, 25820])
            return 0, self.batch(port)
        with patch.object(self.series, "_run_child", side_effect=launch) as child:
            result = self.series.run_series(self.args)
            self.assertTrue(result["passed"])
            with self.assertRaises(FileExistsError):
                self.series.run_series(self.args)
            self.assertEqual(child.call_count, 3)
        for row in result["batches"]:
            payload = self.args.output / f"batch-{row['slot']}.json"
            self.assertEqual(hashlib.sha256(payload.read_bytes()).hexdigest(), row["reportSha256"])

    def test_late_second_batch_stays_failed_after_last_batch(self):
        def launch(_, port):
            return int(port == 25810), self.batch(port, late=port == 25810)
        with patch.object(self.series, "_run_child", side_effect=launch):
            result = self.series.run_series(self.args)
        self.assertFalse(result["passed"])
        self.assertEqual([r["passed"] for r in result["batches"]], [True, False, True])
        self.assertEqual(result["batches"][1]["lateFrames"], [0])

    def test_insufficient_memory_or_source_change_never_starts_engine(self):
        with patch.object(self.series, "_memory", return_value={"physicalBytes": 2**30}), \
                patch.object(self.series, "_run_child") as child:
            result = self.series.run_series(self.args)
            child.assert_not_called()
        self.assertFalse(result["passed"])
        self.assertIn("memory", result["error"])
        self.args.output = self.args.output.with_name("changed")
        with patch.object(self.series, "_fingerprint", side_effect=["a", "b"]), \
                patch.object(self.series, "_run_child") as child:
            self.assertFalse(self.series.run_series(self.args)["passed"])
            child.assert_not_called()

    def test_missing_fault_proof_mutated_configuration_or_duplicate_run_fails(self):
        for change in (lambda b: b.update(clientWorkersRequested=2),
                       lambda b: b["runs"]["staleFrame"].update(staleFaultBrake=True),
                       lambda b: b["runs"]["healthy"].update(advanceTimings=[]),
                       lambda b: b["runs"]["healthy"]["sensorClocks"]["radar"].update(maxErrorSec=2e-6),
                       lambda b: b["runs"]["healthy"]["sensorClocks"]["lidar"].update(lastFrameMatched=False),
                       lambda b: b["runs"]["healthy"].update(replaySurvivesManagementRestart=False),
                       lambda b: b["resourceGuard"].update(aborted="memory"),
                       lambda b: b["runs"]["healthy"]["loop"]["stepWallMs"].pop()):
            batch = self.batch(25800)
            change(batch)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.series._verify_runs(batch, 4, set())
        seen = set()
        self.series._verify_runs(self.batch(25800), 4, seen)
        with self.assertRaises(ValueError):
            self.series._verify_runs(self.batch(25800), 4, seen)

    def test_memory_wait_does_not_restart_a_trial_and_report_replacement_is_detected(self):
        self.args.preflight_timeout = 5
        ready = {"physicalBytes": 8 * 2**30, "commitAvailableBytes": 10 * 2**30}

        def launch(args, port):
            if port == 25820:
                (args.output / "batch-1.json").write_text("{}")
            return 0, self.batch(port)

        with patch.object(self.series, "_memory", side_effect=[{"physicalBytes": 1}, ready, ready, ready]), \
                patch.object(self.series.time, "sleep") as wait, \
                patch.object(self.series, "_run_child", side_effect=launch) as child:
            result = self.series.run_series(self.args)
            wait.assert_called_once()
            self.assertEqual(child.call_count, 3)
            self.assertFalse(result["passed"])
            self.assertIn("recorded trial changed", result["error"])


class ClientAndProfileTests(unittest.TestCase):
    def test_native_worker_request_is_applied_only_after_port_ownership(self):
        with patch.object(sys, "path", [str(Path(__file__).parent / "scripts"), *sys.path]):
            import verify_world_dynamics as verifier
        engine = Mock(pid=77)
        engine.poll.return_value = None
        client = Mock()
        client.get_server_version.return_value = client.get_client_version.return_value = "1.0"
        client.get_world.return_value.get_snapshot.return_value.frame = 10
        for workers in (0, 4):
            carla = Mock()
            carla.Client.return_value = client
            with patch.object(verifier, "listener_pids", return_value={25710: {77}}):
                verifier.wait_for_child(carla, engine, (25710,), 1, client_workers=workers)
            carla.Client.assert_called_once_with("127.0.0.1", 25710, *((workers,) if workers else ()))
        with patch.object(verifier, "listener_pids", return_value={25710: {123}}), self.assertRaises(RuntimeError):
            verifier.wait_for_child(carla, engine, (25710,), 1, client_workers=4)
        self.assertEqual(carla.Client.call_count, 1)

    def test_tick_and_snapshot_cannot_be_duplicated_or_attributed_to_other_frame(self):
        from backend.scripts.advance_profile import AdvanceProfile
        trace = AdvanceProfile()
        native = Mock()
        native.tick.return_value = 11
        native.get_snapshot.return_value = SimpleNamespace(frame=11)
        world = trace.observe_world(native)
        row = trace.active = trace.rows["request"] = dict(
            runId="r", frame=11, nativeWorker=1, settings=[100], received=10, decoded=20, service=30,
            submitted=40, started=50, provider=60, returned=1000, committed=1010, response=1020)
        frames = [{"commandId": "request", "frameId": 11}]
        with patch("backend.scripts.advance_profile.perf_counter_ns", side_effect=[100, 500, 510, 560]):
            world.get_snapshot()
            self.assertEqual(world.tick(), 11)
            self.assertEqual(world.get_snapshot().frame, 11)
        self.assertEqual(native.tick.call_count, 1)
        self.assertEqual(native.get_snapshot.call_count, 2)
        timings = trace.confirmed("r", frames)[0]["stagesMs"]
        self.assertEqual((timings["nativeTick"], timings["postTickSnapshot"]), (.0004, .00005))
        for change in (dict(ticks=[]), dict(ticks=row["ticks"] * 2), dict(postTick=(12, 510, 560)),
                       dict(postTick=(11, 490, 560))):
            with patch.dict(row, change), self.assertRaises(RuntimeError):
                trace.confirmed("r", frames)
