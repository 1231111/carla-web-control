"""Offline checks of the shared per-cycle timing gate, independent of CARLA."""
import json
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend.scripts.loop_timing import meets_realtime_20hz


def batch(**changes):
    return {"state": "stopped", "lastError": None, "checkpointFailures": 0,
            "completedSteps": 2, "maxSteps": 2, "stepWallMs": [40., 50.], "totalWallMs": 100., **changes}


class LoopTimingTests(unittest.TestCase):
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


class VerifierTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(Path(__file__).parent / "scripts"), *sys.path]):
            import verify_opendrive_run
            import verify_sensor_algorithm
        cls.road = verify_opendrive_run
        cls.verifier = verify_sensor_algorithm

    def test_opendrive_can_still_construct_its_shared_legacy_handler(self):
        handler = self.road.ArchiveCheckedAlgorithm().handler()
        self.assertEqual(handler.protocol_version, "HTTP/1.0")
        self.assertFalse(handler.disable_nagle_algorithm)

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
        run = {"runId": "a", "frames": [{"frame": 3}],
               "loop": {"stageTimingsMs": [{"platformConfirmationMs": 1.2}]}}
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "test.log"

            def attach(run_id="a", frame=3, times=stages, copies=1):
                value = {"runId": run_id, "rows": [{"frame": frame, "stagesMs": times}]}
                log.write_text(("CARLA_CHECKPOINT_TIMING " + json.dumps(value) + "\n") * copies, encoding="utf8")
                result = dict(run)
                self.verifier.attach_checkpoint_timings(log, [result])
                return result

            self.assertEqual(attach()["checkpointTimings"][0]["stagesMs"], stages)
            for change in ({"copies": 2}, {"copies": 0}, {"run_id": "b"}, {"frame": 4},
                           {"times": {}}, {"times": dict(stages, fileSync=-.1)},
                           {"times": dict(stages, fileSync=5)}):
                with self.subTest(change=change), self.assertRaises(RuntimeError):
                    attach(**change)
