"""Offline checks of the shared per-cycle timing gate, independent of CARLA."""
import json
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend.scripts.loop_timing import (
    WAL_MODE, meets_realtime_20hz, timing_stats, verified_realtime_batch, wal_confirmation_stats,
)


def batch(**changes):
    return {"state": "stopped", "lastError": None, "checkpointFailures": 0,
            "completedSteps": 2, "maxSteps": 2, "stepWallMs": [40., 50.], "totalWallMs": 100., **changes}


def wal_loop(steps, *, paused=False, prior=0, late=False, fault=False):
    provider = dict.fromkeys(("admissionAndSettingsMs", "inputSnapshotMs", "algorithmMs", "preWriteChecksMs",
                              "applyControlAndGuardMs", "beforeTickMs", "tickAndSnapshotMs", "resultMs", "totalMs"), 1.)
    stage = dict(observationMs=1., leaseMs=1., commandMs=9., confirmationMs=1.,
                 platformConfirmationMs=2., totalMs=14., provider=provider)
    intervals = [50.001 if late else 50.] + [40.] * (steps - 1)
    return batch(archiveMode=WAL_MODE, state="paused" if paused else "stopped", maxSteps=12 if fault else steps,
                 lastError="algorithm-response-invalid" if fault else None, completedSteps=steps,
                 stepWallMs=[], walStepWallMs=intervals, stepP95Ms=timing_stats(intervals)["p95"],
                 totalWallMs=steps * 50. + 100., stageTimingsMs=[stage] * steps,
                 wal=dict(accepted=prior + steps, synced=prior + steps, pending=0, peakPending=2,
                          capacity=8, syncBatches=(prior + steps + 1) // 2, failed=False, published=not paused))


class LoopTimingTests(unittest.TestCase):
    def test_wal_evidence_is_never_a_strict_timing_pass(self):
        for change in ({"archiveMode": WAL_MODE}, {"wal": {}}, {"walStepWallMs": [40., 50.]}):
            with self.subTest(change=change):
                self.assertFalse(meets_realtime_20hz(batch(**change), expected_steps=2, functional_completion=True))
        self.assertFalse(verified_realtime_batch(dict(successful_batch(2), archiveMode=WAL_MODE), 2))

    def test_wal_requires_full_drains_and_run_wide_progress_on_resume(self):
        paused = wal_loop(4, paused=True)
        stats = wal_confirmation_stats(paused, expected_steps=4, paused=True)
        self.assertEqual((stats["mean"], stats["p99"], stats["over50ms"]), (42.5, 50., 0))
        resumed = wal_loop(8, prior=4, late=True)
        stats = wal_confirmation_stats(resumed, expected_steps=8, previous=paused["wal"])
        self.assertEqual((stats["max"], stats["over50ms"], stats["over50msRate"]), (50.001, 1, .125))
        for change in (dict(pending=1), dict(synced=11), dict(accepted=8, synced=8), dict(capacity=9),
                       dict(peakPending=1), dict(peakPending=9), dict(failed=True), dict(failed=0), dict(published=False),
                       dict(syncBatches=True), dict(syncBatches=2), dict(syncBatches=11)):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                wal_confirmation_stats(dict(resumed, wal=dict(resumed["wal"], **change)),
                                       expected_steps=8, previous=paused["wal"])
        with self.assertRaises(RuntimeError):
            wal_confirmation_stats(dict(paused, wal=dict(paused["wal"], published=True)), expected_steps=4, paused=True)

    def test_wal_rejects_missing_mixed_or_bad_duration_evidence(self):
        loop = wal_loop(2)
        for change in (dict(archiveMode="strict"), dict(stepWallMs=[40., 50.]), dict(walStepWallMs=[]),
                       dict(walStepWallMs=[0., 50.]), dict(walStepWallMs=[float("nan"), 50.]),
                       dict(stepP95Ms=40.), dict(totalWallMs=89.), dict(wal={}), dict(checkpointFailures=True)):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                wal_confirmation_stats(dict(loop, **change), expected_steps=2)

    def test_exact_budget_including_stop_is_accepted(self):
        self.assertTrue(meets_realtime_20hz(batch(), expected_steps=2, functional_completion=True))

    def test_one_late_step_fails_even_when_mean_and_p95_are_fast(self):
        fast = batch(completedSteps=240, maxSteps=240, stepWallMs=[30.] * 239 + [258.419],
                     stepP95Ms=30., totalWallMs=10797.531)
        self.assertFalse(meets_realtime_20hz(fast, expected_steps=240, functional_completion=True))

    def test_batch_wall_clock_includes_stop_and_cannot_be_shorter_than_steps(self):
        for wall in [100.001, 89., None, False, "100", 0, -1, float("nan"), float("inf")]:
            with self.subTest(wall=wall):
                self.assertFalse(meets_realtime_20hz(batch(totalWallMs=wall), expected_steps=2, functional_completion=True))

    def test_missing_invalid_or_late_steps_cannot_pass(self):
        for times in [None, [], [40.], [30., 30., 30.], [40., 50.001], [40., "12"], [True, 40.],
                      [40., None], [0., 40.], [-1., 40.], [40., float("nan")], [40., float("inf")]]:
            with self.subTest(times=times):
                self.assertFalse(meets_realtime_20hz(batch(stepWallMs=times), expected_steps=2, functional_completion=True))

    def test_fault_or_incomplete_execution_cannot_pass(self):
        self.assertFalse(meets_realtime_20hz(batch(), expected_steps=2, functional_completion=False))
        for change in [{"state": "paused"}, {"state": "running"}, {"lastError": "algorithm-response-invalid"},
                       {"checkpointFailures": 1}, {"completedSteps": 1}, {"maxSteps": 3}]:
            with self.subTest(change=change):
                self.assertFalse(meets_realtime_20hz(batch(**change), expected_steps=2, functional_completion=True))

    def test_missing_evidence_is_not_a_pass(self):
        for key in batch():
            with self.subTest(missing=key):
                incomplete = batch()
                del incomplete[key]
                self.assertFalse(meets_realtime_20hz(incomplete, expected_steps=2, functional_completion=True))


def successful_batch(steps):
    loop = batch(completedSteps=steps, maxSteps=steps, stepWallMs=[40.] * steps,
                 stepP95Ms=40., totalWallMs=50. * steps)
    return {"loop": loop, "passed": True, "realTime20Hz": True, "effectiveFullLoopHz": 20.,
            "confirmedStepWallMs": timing_stats(loop["stepWallMs"]), "expectedMaxSteps": steps,
            "replaySurvivesManagementRestart": True}


def smooth_run(steps):
    proof = {"frames": steps, "intervals": steps - 1, "jerkRmsMps3": 5.,
             "metric": {"metricId": "control.accel_smoothness", "value": 5., "threshold": 5.,
                        "rule": "le", "dataStatus": "complete", "result": "passed"}}
    return dict(successful_batch(steps), motionEvidence=proof)


class RealtimeCLITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(Path(__file__).parent / "scripts"), *sys.path]):
            import verify_opendrive_world
            import verify_sensor_algorithm
        cls.road = verify_opendrive_world
        cls.sensor = verify_sensor_algorithm
        cls.sensor_args = ["--continuous", "--continuous-steps", "240"]
        cls.road_args = ["--managed", "--verify-gateway-spawn", "--verify-managed-loop", "2"]

    def invoke(self, module, args, result):
        with patch.object(sys, "argv", ["verify", "--carla-root", "unused", *args]), \
                patch.object(module, "verify", side_effect=lambda _, report: report.update(result)), \
                redirect_stdout(StringIO()) as output:
            status = module.main()
        return status, json.loads(output.getvalue())

    def continuous(self):
        return {"passed": True, "runs": {"healthy": successful_batch(240),
                "staleFrame": {"passed": True, "realTime20Hz": False, "replaySurvivesManagementRestart": True}}}

    def wal_evidence(self, late=False):
        def run(steps, fault=False):
            loop = wal_loop(steps, fault=fault, late=late or fault)
            return {"loop": loop, "passed": True, "archiveMode": WAL_MODE, "realTime20Hz": False,
                    "walSeal": {"count": steps, "digest": "f" * 64}, "expectedMaxSteps": loop["maxSteps"],
                    "replaySurvivesManagementRestart": True, **self.sensor.wal_batch_evidence(loop, steps)}
        return {"passed": True, "runs": {"healthy": run(240), "staleFrame": run(7, fault=True)}}

    def test_archive_mode_request_and_replay_seal_must_match(self):
        for mode in ("strict", WAL_MODE):
            expected = {"maxSteps": 8}
            if mode == WAL_MODE:
                expected["archiveMode"] = WAL_MODE
            with patch.object(self.sensor, "http", return_value={"algorithmLoop": expected}) as call:
                self.sensor.start_loop(1, "/algorithm-loop", 8, mode)
                call.assert_called_once_with(1, "/algorithm-loop", expected)
                with self.assertRaises(RuntimeError):
                    self.sensor.start_loop(1, "/algorithm-loop", 8, "strict" if mode == WAL_MODE else WAL_MODE)
        seal = {"count": 8, "digest": "a" * 64}
        replay = {"recording": {"archiveMode": WAL_MODE, "walSeal": seal}}
        self.assertEqual(self.sensor.check_replay_mode(replay, WAL_MODE, 8), seal)
        for bad in (None, dict(seal, count=7), dict(seal, digest="z" * 64), dict(seal, digest="")):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                self.sensor.check_replay_mode({"recording": dict(replay["recording"], walSeal=bad)}, WAL_MODE, 8)
        with self.assertRaises(RuntimeError):
            self.sensor.check_replay_mode(replay, "strict", 8)

    def test_wal_incompatible_flags_are_rejected_before_engine_start(self):
        wal = ["--archive-mode", WAL_MODE]
        for args in (wal, ["--continuous", "--require-wal-timing"], [*wal, "--pause-resume", "--require-wal-timing"],
                     [*wal, "--continuous", "--require-realtime"], [*wal, "--continuous", "--trace-checkpoints"],
                     [*wal, "--continuous", "--compare-confirmation"]):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                self.invoke(self.sensor, args, {})
            self.assertEqual(exc.exception.code, 2)
        self.assertEqual(self.invoke(self.sensor, [*wal, "--pause-resume"], {"passed": True})[0], 0)

    def test_wal_timing_is_separate_from_strict_throughput_and_fault_samples(self):
        args = [*self.sensor_args, "--archive-mode", WAL_MODE]
        for late in (False, True):
            evidence = self.wal_evidence(late)
            status, report = self.invoke(self.sensor, args, evidence)
            self.assertEqual(status, 0, report.get("error"))
            self.assertNotIn("realtimeGate", report)
            self.assertLess(report["runs"]["healthy"]["walFullBatchHz"], 20.)
            self.assertIs(report["walTimingGate"]["healthyWithin50ms"], not late)
            self.assertFalse(report["walTimingGate"]["healthyFullBatchAtLeast20Hz"])
            self.assertIs(report["runs"]["healthy"]["realTime20Hz"], False)
            self.assertEqual(self.invoke(self.sensor, args + ["--require-wal-timing"], evidence)[0], 1)
            healthy = evidence["runs"]["healthy"]
            healthy["loop"]["totalWallMs"] = 240 * 50.
            healthy.update(self.sensor.wal_batch_evidence(healthy["loop"], 240))
            status, report = self.invoke(self.sensor, args + ["--require-wal-timing"], evidence)
            self.assertTrue(report["walTimingGate"]["healthyFullBatchAtLeast20Hz"])
            self.assertEqual(status, int(late))
        for case in ("healthy", "staleFrame"):
            for change in (dict(replaySurvivesManagementRestart=False), dict(realTime20Hz=True), dict(walSeal={}),
                           dict(walFullBatchHz=20.), dict(passed=False), dict(archiveMode="strict")):
                evidence = self.wal_evidence()
                evidence["runs"][case].update(change)
                with self.subTest(case=case, change=change):
                    self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 1)

    def test_wal_stage_evidence_is_complete_and_fits_inside_confirmation(self):
        for change in ({"totalMs": 53.}, {"platformConfirmationMs": 15.}, {"leaseMs": True}):
            loop = wal_loop(2)
            loop["stageTimingsMs"][0].update(change)
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                self.sensor.wal_batch_evidence(loop, 2)

    def test_option_requires_continuous_mode_before_engine_start(self):
        for module, args in ((self.sensor, []), (self.sensor, ["--pause-resume"]), (self.road, []),
                             (self.road, ["--managed", "--verify-gateway-spawn", "--verify-managed-run"])):
            with self.subTest(args=args), redirect_stderr(StringIO()) as errors, self.assertRaises(SystemExit) as exc:
                self.invoke(module, [*args, "--require-realtime"], {})
            self.assertEqual(exc.exception.code, 2)
            self.assertIn("--require-realtime requires", errors.getvalue())

    def test_fault_case_still_must_pass_functionally_but_is_not_a_timing_sample(self):
        evidence = self.continuous()
        args = self.sensor_args + ["--require-realtime"]
        status, report = self.invoke(self.sensor, args, evidence)
        self.assertEqual(status, 0)
        self.assertEqual(report["realtimeGate"]["checkedBatches"], ["healthy"])
        evidence["runs"]["staleFrame"]["passed"] = False
        self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 1)
        del evidence["runs"]["staleFrame"]
        self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 1)

    def test_smooth_controller_and_gate_are_independent_opt_ins_for_loops_only(self):
        for module in (self.sensor, self.road):
            for option in ("--smooth-control", "--require-smoothness"):
                with self.subTest(option=option), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                    self.invoke(module, [option], {})
                self.assertEqual(exc.exception.code, 2)
        evidence = self.continuous()
        self.assertEqual(self.invoke(self.sensor, self.sensor_args + ["--smooth-control"], evidence)[0], 0)
        args = self.sensor_args + ["--require-smoothness"]
        self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 1)
        run = evidence["runs"]["healthy"] = smooth_run(240)
        run["loop"]["stepWallMs"][0] = 51.
        self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 0)
        status, report = self.invoke(self.sensor, args + ["--require-realtime"], evidence)
        self.assertEqual(status, 1)
        self.assertEqual(report["realtimeGate"]["failedBatches"], ["healthy"])
        self.assertEqual(report["smoothnessGate"]["failedBatches"], [])
        evidence["runs"]["staleFrame"]["passed"] = False
        self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 1)

    def test_jerk_gate_rejects_missing_incomplete_failed_or_inconsistent_comparisons(self):
        evidence = self.continuous()
        evidence["runs"]["healthy"] = smooth_run(240)
        groups = evidence["confirmationComparison"] = {"legacy": smooth_run(35), "embedded": smooth_run(35)}
        args = self.sensor_args + ["--require-realtime", "--require-smoothness", "--compare-confirmation"]
        self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 0)
        for change in ({"dataStatus": "incomplete"}, {"result": "failed"}, {"rule": "ge"}, {"threshold": 6.},
                       {"metricId": "other"}, {"value": 4.999}, {"value": True}, {"value": None}):
            with self.subTest(change=change):
                groups["legacy"] = smooth_run(35)
                groups["legacy"]["motionEvidence"]["metric"].update(change)
                status, report = self.invoke(self.sensor, args, evidence)
                self.assertEqual(status, 1)
                self.assertEqual(report["realtimeGate"]["failedBatches"], [])
                self.assertEqual(report["smoothnessGate"]["failedBatches"], ["legacy"])
        del groups["legacy"]
        groups["embedded"]["motionEvidence"]["intervals"] = 35
        report = self.invoke(self.sensor, args, evidence)[1]
        self.assertEqual(report["smoothnessGate"]["failedBatches"], ["legacy", "embedded"])

    def test_road_smoothness_requires_a_normal_recovered_run_and_enough_intervals(self):
        for steps in (10, 11):
            run = dict(smooth_run(steps), requestedSteps=steps, confirmedSteps=steps, runState="STOPPED",
                       replayAfterManagementRestart=True, safeStopVerified=False)
            args = [*self.road_args[:-1], str(steps), "--smooth-control", "--require-smoothness"]
            evidence = {"passed": True, "managedLoop": run}
            self.assertEqual(self.invoke(self.road, args, evidence)[0], 0 if steps == 11 else 1)
        for change in ({"safeStopVerified": True}, {"replayAfterManagementRestart": False},
                       {"loop": dict(run["loop"], lastError="fault")}, {"loop": dict(run["loop"], checkpointFailures=1)}):
            with self.subTest(change=change):
                evidence["managedLoop"] = dict(run, **change)
                self.assertEqual(self.invoke(self.road, args, evidence)[0], 1)

    def test_comparison_requires_both_normal_batches_at_their_own_step_bound(self):
        evidence = self.continuous()
        comparison = evidence["confirmationComparison"] = {"legacy": successful_batch(35), "embedded": successful_batch(35)}
        args = self.sensor_args + ["--compare-confirmation", "--require-realtime"]
        self.assertEqual(self.invoke(self.sensor, args, evidence)[0], 0)
        comparison["legacy"]["loop"]["totalWallMs"] += .001
        comparison["embedded"]["loop"]["stepWallMs"][0] = 50.001
        status, report = self.invoke(self.sensor, args, evidence)
        self.assertEqual(status, 1)
        self.assertEqual(report["realtimeGate"]["failedBatches"], ["legacy", "embedded"])
        comparison["legacy"] = successful_batch(240)
        del comparison["embedded"]
        self.assertEqual(self.invoke(self.sensor, args, evidence)[1]["realtimeGate"]["failedBatches"], ["legacy", "embedded"])

    def test_slow_healthy_batch_only_changes_strict_exit_and_preserves_evidence(self):
        evidence = self.continuous()
        run = evidence["runs"]["healthy"]
        run.update(realTime20Hz=False, effectiveFullLoopHz=19.2)
        run["loop"]["totalWallMs"] = 12500.
        status, report = self.invoke(self.sensor, self.sensor_args, evidence)
        self.assertEqual(status, 0)
        self.assertNotIn("realtimeGate", report)
        status, report = self.invoke(self.sensor, self.sensor_args + ["--require-realtime"], evidence)
        self.assertEqual(status, 1)
        self.assertIs(report["passed"], False)
        self.assertIs(report["realtimeGate"]["functionalPassed"], True)
        self.assertEqual(report["realtimeGate"]["failedBatches"], ["healthy"])
        self.assertEqual(report["runs"], evidence["runs"])

    def test_raw_samples_and_summaries_must_be_complete_and_consistent(self):
        run = successful_batch(2)
        for key in ("loop", "passed", "realTime20Hz", "effectiveFullLoopHz", "confirmedStepWallMs"):
            with self.subTest(key=key):
                self.assertFalse(verified_realtime_batch({k: v for k, v in run.items() if k != key}, 2))
        for change in ({"realTime20Hz": 1}, {"passed": 1}, {"effectiveFullLoopHz": 20.1},
                       {"confirmedStepWallMs": dict(run["confirmedStepWallMs"], over50ms=False)},
                       {"loop": dict(run["loop"], stepP95Ms=30.)}, {"loop": dict(run["loop"], stepWallMs=[True, 40.])}):
            with self.subTest(change=change):
                self.assertFalse(verified_realtime_batch(dict(run, **change), 2))

    def test_managed_loop_preserves_default_exit_and_rejects_fault_or_contradictory_report(self):
        run = dict(successful_batch(2), requestedSteps=2, confirmedSteps=2, runState="STOPPED",
                   loopState="stopped", loopError=None, totalWallMs=100., deadlineMisses=0,
                   checkpointFailures=0, safeStopVerified=False, replayAfterManagementRestart=True)
        args = self.road_args + ["--require-realtime"]
        evidence = {"passed": True, "managedLoop": run}
        self.assertEqual(self.invoke(self.road, args, evidence)[0], 0)
        self.assertEqual(self.invoke(self.road, args, {"passed": True})[0], 1)
        self.assertEqual(self.invoke(self.road, args, dict(evidence, passed=False))[0], 1)
        for change in ({"safeStopVerified": True}, {"totalWallMs": 99.}, {"confirmedSteps": 1},
                       {"replayAfterManagementRestart": False}, {"loop": dict(run["loop"], totalWallMs=100.001)}):
            with self.subTest(change=change):
                altered = dict(evidence, managedLoop=dict(run, **change))
                self.assertEqual(self.invoke(self.road, self.road_args, altered)[0], 0)
                status, report = self.invoke(self.road, args, altered)
                self.assertEqual(status, 1)
                self.assertEqual(report["realtimeGate"]["failedBatches"], ["managedLoop"])


class VerifierTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(Path(__file__).parent / "scripts"), *sys.path]):
            import verify_opendrive_run
            import verify_sensor_algorithm
        cls.road = verify_opendrive_run
        cls.verifier = verify_sensor_algorithm

    def test_wal_resource_guard_rejects_low_memory_before_engine_start(self):
        for physical, commit in ((8, 10), (7, 10), (8, 9)):
            sample = {"physicalBytes": physical * 2**30, "commitAvailableBytes": commit * 2**30}
            report = {}
            with patch.object(self.verifier, "available_memory", return_value=sample):
                if physical == 8 and commit == 10:
                    self.verifier.wal_preflight(report)
                else:
                    with self.assertRaisesRegex(RuntimeError, "engine not started"):
                        self.verifier.wal_preflight(report)
            self.assertEqual(report["memoryPreflight"]["physicalBytes"], sample["physicalBytes"])
            self.assertEqual(report["stage"], "memory-preflight")

    def test_opendrive_can_still_construct_its_shared_legacy_handler(self):
        handler = self.road.ArchiveCheckedAlgorithm().handler()
        self.assertEqual(handler.protocol_version, "HTTP/1.0")
        self.assertFalse(handler.disable_nagle_algorithm)

    def test_sparse_camera_rejects_mistimed_tail_before_fetching_binary_data(self):
        camera = {"kind": "camera", "sensorId": 8}
        source = {"sensors": [camera], "source": {"cameraId": 8}}
        summary = {"sensors": [dict(camera, sampleCount=3)], "runId": "r", "source": source["source"]}
        clocks = [{"frame": i, "simulationTime": 100. + .05 * i} for i in range(5)]
        samples = [{"frame": i, "timestamp": clocks[i]["simulationTime"]} for i in (0, 2, 4)]
        samples[-1]["timestamp"] += .000002
        index = {"runId": "r", "kind": "camera", "samples": samples, "total": 3}
        with patch.object(self.road, "http", return_value=index), patch.object(self.road.OPENER, "open") as get:
            with self.assertRaisesRegex(ValueError, "timestamp differs"):
                self.road.verify_camera_archive(1, "key", "r", source, clocks, summary)
            get.assert_not_called()

    def test_movement_comes_from_confirmed_native_replay_endpoints_only(self):
        def row(x, y):
            return {"recordedFrame": {"ego": {"x": x, "y": y, "z": 1.}}}

        replay = {"frames": [row(8, 9), row(11, 13)]}
        self.assertEqual(self.verifier.confirmed_movement(replay), 5.)
        replay["frames"].append(row(8, 9))
        self.assertEqual(self.verifier.confirmed_movement(replay), 0.)
        for invalid in (True, float("nan"), float("inf")):
            replay["frames"][-1] = row(invalid, 9)
            with self.assertRaises(RuntimeError):
                self.verifier.confirmed_movement(replay)

    def test_advance_profile_requires_settings_and_transport_for_each_inference(self):
        from backend.scripts.advance_profile import AdvanceProfile
        trace = AdvanceProfile()
        first = dict(runId="expected", frame=11, nativeWorker=1, settings=[100],
                     received=10, decoded=20, service=30, submitted=40, started=50, provider=60,
                     returned=1000, committed=1010, response=1020)
        second = dict(first, frame=12, settings=[150, 200], send=310, posting=380, posted=620,
                      resumed=680, httpWorker=2)
        trace.rows.update(a=first, b=second)
        frames = [{"commandId": "a", "frameId": 11}, {"commandId": "b", "frameId": 12}]
        evidence = trace.confirmed("expected", frames)
        self.assertNotIn("inputSettings", evidence[0]["stagesMs"])
        self.assertEqual(evidence[1]["stagesMs"]["preWriteSettings"], .0002)
        self.assertEqual(evidence[1]["stagesMs"]["httpExchange"], .00024)
        with self.assertRaises(RuntimeError):
            trace.confirmed("expected", frames[:1])
        for change in ({"frame": 15}, {"runId": "another"}, {"settings": [10]},
                       {"posting": 200}, {"resumed": 1100}, {"submitted": 51}):
            with self.subTest(change=change), patch.dict(second, change), self.assertRaises(RuntimeError):
                trace.confirmed("expected", frames)

    def test_late_transport_cannot_record_times_against_a_new_command(self):
        from backend.scripts.advance_profile import AdvanceProfile

        class Transport:
            def _send(self, parts, deadline, generation):
                raise TimeoutError()

            def _post(self, parts, deadline, sockets, generation):
                return "original"

        trace, algorithm, parts = AdvanceProfile(), Transport(), (b"packet",)
        with ExitStack() as stack:
            trace.watch_transport(stack, algorithm)
            trace.active = {}
            with self.assertRaises(TimeoutError):
                algorithm._send(parts, 1, 1)
            trace.active = {}
            self.assertEqual(algorithm._post(parts, 1, [], 1), "original")
            self.assertEqual(trace.active, {})

    def test_checkpoint_profile_requires_unique_matching_run_frame_and_bounded_stages(self):
        stages = dict.fromkeys(("dispatchAndValidation", "workerQueue", "archivePreparation", "encode",
                                "openTemp", "writeFlush", "fileSync", "closeTemp", "replace",
                                "appendComplete", "resume", "complete"), .1)
        stop = dict.fromkeys(("gatewayStop", "archiveDispatch", "stopMarker", "assembleReplay",
                              "saveReplay", "journalCleanup", "archiveResume", "autoEvaluate", "verifyReplay"), .1)
        run = {"runId": "a", "frames": [{"frame": 3}],
               "loop": {"stageTimingsMs": [{"platformConfirmationMs": 1.2}], "stepWallMs": [2.], "totalWallMs": 2.9}}
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "test.log"

            def attach(run_id="a", frame=3, times=stages, copies=1, finish=stop):
                value = {"runId": run_id, "rows": [{"frame": frame, "stagesMs": times}], "stopMs": finish}
                log.write_text(("CARLA_CHECKPOINT_TIMING " + json.dumps(value) + "\n") * copies, encoding="utf8")
                result = dict(run)
                self.verifier.attach_checkpoint_timings(log, [result])
                return result

            self.assertEqual(attach()["checkpointTimings"][0]["stagesMs"], stages)
            self.assertEqual(attach()["stopTimingsMs"], stop)
            fault_stop = {k: v for k, v in stop.items() if k != "verifyReplay"}
            with self.assertRaises(RuntimeError):
                attach(finish=fault_stop)
            with patch.dict(run, staleFaultBrake=1.):
                self.assertEqual(attach(finish=fault_stop)["stopTimingsMs"], fault_stop)
            for change in ({"copies": 2}, {"copies": 0}, {"run_id": "b"}, {"frame": 4},
                           {"finish": {}}, {"finish": dict(stop, gatewayStop=True)}, {"finish": dict(stop, saveReplay=2)},
                           {"finish": dict(stop, stopMarker=-.1)}, {"finish": dict(stop, archiveDispatch=float("nan"))},
                           {"times": {}}, {"times": dict(stages, fileSync=-.1)},
                           {"times": dict(stages, fileSync=5)}):
                with self.subTest(change=change), self.assertRaises(RuntimeError):
                    attach(**change)
