"""Offline P1-1/P1-2. Physical stop, trial completion and rule verdict have distinct meanings."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_brake_outcome.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app import carla_run_archive, data_center, emergency_stop as trial, gateway_execution, main


def fixture():
    # Bounded protocol fixture, not a vehicle accuracy or a real-time test.
    parts = {"task": {"value": {"executionConfig": {"brakeTest": {"baselineRunId": None}}}},
             "evaluation": {"sha256": "rules", "value": {"rule": {"metrics": []}, "metrics": {"a": {}}}},
             "scene": {"value": {"ego": {"physics": {}, "typeId": trial.MODEL},
                                 "nativeSensors": [], "nativeWeather": {}, "map": {}}},
             "dynamics": {"value": {"massKg": 1850}}}
    replay = {"runId": "run", "simulationSnapshot": {"components": parts, "sha256": "hash",
              "capabilityRegistry": {}, "mode": "single-ai"}, "frames": [],
              "recording": {"start": {"frame": 0, "simulationTime": 0.}}}
    speeds = [0.] + [60 / 3.6] * 11 + [6.] + [0.] * 11
    for i, speed in enumerate(speeds):
        braking = i >= 11
        control = {"brake": float(braking), "steer": 0., "throttle": 0. if braking else .8}
        point = {"phase": "stopped" if i == 23 else "brake" if braking else "accelerate",
                 "clientVersion": "1.0", "serverVersion": "1.0", "triggerFrame": 11, "stopFrame": 13,
                 "requestedBrake": float(braking), "speedMps": speed, "longitudinalAccelerationMps2": -8.,
                 "brakeDistanceM": 2., "triggerSpeedMps": 60 / 3.6, "distanceM": min(i, 13),
                 "x": 20 + min(i, 13), "y": .5, "z": 0., "yaw": 0., "reason": None, "confirmedControl": control}
        replay["frames"].append({
            "algorithmStep": {"control": control, "observation": {
                "frame": i, "simulationTime": .05 * i, "emergencyStop": point}},
            "recordedFrame": {"frame": i + 1, "simulationTime": .05 * (i + 1),
                              "control": dict(control, source="algorithm"),
                              "ego": {"x": 20 + min(i + 1, 13), "y": .5, "z": 0.,
                                      "vx": speeds[i + 1] if i < 23 else 0., "vy": 0., "vz": 0.}}})
    return replay


class BrakeOutcomeTests(unittest.IsolatedAsyncioTestCase):
    def test_brake_step_at_deadline_and_one_nanosecond_over_are_distinct(self):
        loop = {"timingSchemaVersion": "1.0", "completedSteps": 0, "stepWallMs": []}
        with patch.object(main, "perf_counter_ns", side_effect=[50_000_000, 100_000_001]):
            for anchor in (0, 50_000_000):
                main.EngineManager._record_gateway_loop_step(loop, {}, anchor, 0., external=False)
        self.assertEqual(loop["stepWallMs"], [50., 50.001])

    def test_brake_timing_only_accepts_consistent_optional_provider_stages(self):
        parts = dict.fromkeys(("admissionAndSettingsMs", "inputSnapshotMs", "algorithmMs",
            "preWriteChecksMs", "applyControlAndGuardMs", "beforeTickMs", "tickAndSnapshotMs",
            "sensorConfirmationMs", "readbackMs", "resultMs"), .1)
        valid = dict(parts, totalMs=1.)
        for sample, status in ((valid, "available"), (dict(valid, totalMs=1.005), "available"),
                (None, "missing"), ([], "invalid"), ({}, "invalid"), (parts, "invalid"),
                (dict(valid, unexpected=1), "invalid"), (dict(valid, totalMs=1.007), "invalid"),
                (dict(valid, totalMs=float("inf")), "invalid"), (dict(valid, resultMs=True), "invalid"),
                (dict(valid, resultMs=float("nan")), "invalid"), (dict(valid, algorithmMs=-1), "invalid"),
                (dict(valid, tickAndSnapshotMs=10**500), "invalid"), (dict(valid, algorithmMs=10., totalMs=10.9), "invalid")):
            with self.subTest(sample=sample):
                row = {"commandMs": 2.}
                gateway_execution.add_brake_provider_timing(row, sample)
                self.assertEqual(row["providerStatus"], status)
                if status == "available":
                    self.assertEqual(row["provider"], sample)
                    self.assertAlmostEqual(row["transferWaitMs"] + sample["totalMs"], 2.)
                else:
                    self.assertNotIn("provider", row)
                    self.assertNotIn("transferWaitMs", row)

    def test_p1_2_export_and_lineage_do_not_label_reference_as_trial_result(self):
        report = {"id": "ev", "runId": "run", "verdict": "failed", "emergencyStop": {
            "runId": "run", "status": "completed", "productionAccepted": False}}
        ctx = {"evaluations": {"ev": report}}
        pdf = data_center.build_export({"runId": "run"}, "pdf", ctx, "trace")[2]
        self.assertIn(b"Emergency stop: completed", pdf)
        self.assertIn(b"General rules, reference only: failed", pdf)
        lineage = data_center.build_lineage("run", ctx)
        detail = next(link["detail"] for link in lineage["links"] if link["key"] == "report")
        self.assertIn("制动专项", detail)
        self.assertIn("completed", detail)
        self.assertIn("failed", detail)

    async def test_p1_1_confirmed_stop_does_not_force_cancellation(self):
        for reason, operator, expected, task_status in (
                (None, False, "COMPLETED", "completed"),
                (None, True, "STOPPED", "cancelled"),
                ("起步自检失败", False, "FAILED", "failed")):
            with self.subTest(expected=expected):
                manager = main.EngineManager()
                manager._gateway_loop_requested_action = "stop" if operator or reason else None
                replay = fixture()
                record = {"state": "RUNNING", "id": "r", "runId": "run", "history": [],
                          "simulationSnapshot": replay["simulationSnapshot"], "gatewayExecution": {},
                          "brakeLoop": {"lastError": reason}, "brakeProgress": {"phase": "stopped"}}
                archive = manager._gateway_archive = Mock(wal=None)
                def publish(*args, **kwargs):
                    replay["recording"]["brakeTermination"] = kwargs.get("brake_termination")
                    replay["terminalState"] = (trial.terminal_state(replay, {"collisions": 0, "dataStatus": "complete"})
                                               if kwargs.get("brake_termination") else "STOPPED")
                    return replay
                archive.finish.side_effect = publish
                with patch.object(main, "_auto_evaluate_run", new_callable=AsyncMock), \
                        patch.object(main.run_repository, "ingest_single"), \
                        patch.object(main.simulation_snapshot, "dynamics_binding", return_value=None):
                    await manager._apply_gateway_confirmation(record, {"action": "stop"})
                    await manager._apply_gateway_confirmation(record, {"action": "stop", "idempotent": True})
                self.assertEqual(record["state"], expected)
                archive.finish.assert_called_once()
                self.assertEqual(replay["terminalState"], expected)
                self.assertEqual(main._task_derived_status({"status": "submitted"},
                    [{"state": expected, "dataStatus": "complete"}]), task_status)
                self.assertEqual([h["state"] for h in record["history"] if h["state"] in main.RUN_TERMINAL], [expected])
                if reason:
                    self.assertIn(reason, record["failureReport"]["reason"])
                    self.assertFalse(record["failureReport"]["productionAccepted"])

    async def test_p1_1_failed_publication_cannot_become_cancelled_or_completed(self):
        manager = main.EngineManager()
        manager._gateway_archive = Mock(wal=None)
        manager._gateway_archive.finish.side_effect = OSError("disk full")
        record = {"state": "RUNNING", "history": [], "gatewayExecution": {},
                  "simulationSnapshot": fixture()["simulationSnapshot"],
                  "brakeLoop": {"lastError": None}, "brakeProgress": {"phase": "stopped"}}
        with self.assertLogs("app.main", level="WARNING"):
            await manager._apply_gateway_confirmation(record, {"action": "stop"})
        self.assertEqual(record["state"], "FAILED")
        self.assertFalse(record["failureReport"]["recoveryRequired"])

    def test_p1_1_terminal_evidence_requires_valid_frames_and_explicit_cancellation(self):
        replay = fixture()
        marker = replay["recording"]["brakeTermination"] = {"intent": "finish", "reason": None}
        complete = {"collisions": 0, "dataStatus": "complete"}
        with patch.object(main.simulation_snapshot, "dynamics_binding", return_value=None):
            self.assertEqual(trial.terminal_state(replay, complete), "COMPLETED")
            for summary in [dict(complete, collisions=1), dict(complete, dataStatus="incomplete")]:
                self.assertEqual(trial.terminal_state(replay, summary), "FAILED")
            replay["frames"].pop()
            self.assertEqual(trial.terminal_state(replay, complete), "FAILED")
            marker.update(intent="abort", reason="操作员中止")
            self.assertEqual(trial.terminal_state(replay, complete), "STOPPED")
            marker.update(intent="failure", reason="起步自检失败")
            self.assertEqual(trial.terminal_state(replay, complete), "FAILED")

    def test_p1_1_reloaded_outcome_is_immutable_and_rejects_conflicting_archive(self):
        summary = {"collisions": 0, "dataStatus": "complete"}
        with patch.object(main.simulation_snapshot, "dynamics_binding", return_value=None):
            for intent, status, state in (("finish", "completed", "COMPLETED"),
                                          ("failure", "failed", "FAILED"),
                                          ("abort", "cancelled", "STOPPED")):
                replay = fixture()
                replay["recording"]["brakeTermination"] = {"intent": intent,
                    "reason": None if intent == "finish" else "原因已记录"}
                replay["terminalState"] = trial.terminal_state(replay, summary)
                restored = json.loads(json.dumps(replay))
                self.assertEqual(restored["terminalState"], state)
                self.assertFalse(main.RUN_TRANSITIONS[state])
                with patch.object(carla_run_archive, "_evidence_summary", return_value=dict(summary, state=state)):
                    self.assertEqual(trial.report(restored)["status"], status)
                with patch.object(carla_run_archive, "_evidence_summary", return_value=dict(summary, state="RUNNING")):
                    with self.assertRaisesRegex(ValueError, "brake terminal state"):
                        carla_run_archive.task_replay_summary(restored)

    async def test_p1_1_recovery_never_turns_a_failure_into_cancellation(self):
        manager = main.EngineManager()
        record = {"state": "RUNNING", "history": [], "gatewayExecution": {"recoveryOnly": True}}
        await manager._apply_gateway_confirmation(record, {"action": "stop"})
        self.assertEqual(record["state"], "FAILED")
        self.assertEqual(record["failureReport"]["recoveryStatus"], "restored")
        after = deepcopy(record)
        await manager._apply_gateway_confirmation(record, {"action": "stop", "idempotent": True})
        self.assertEqual(record, after)

    async def test_p1_2_specialist_and_rule_verdict_are_distinct_and_persisted(self):
        replay = fixture()
        snap = replay["simulationSnapshot"]
        metric = {"metricId": "control.max_accel", "name": "最大加速度", "result": "failed",
                  "rule": "le", "threshold": 3.5, "unit": "m/s²", "value": 8.698}
        body = {"metrics": [metric], "ruleId": "rule", "ruleVersion": "v1", "counts": {},
                "verdict": "failed", "events": [], "completeness": {}}
        task = {"id": "task", "runIds": ["run"]}
        for special in [False, True]:
            with self.subTest(special=special), patch.dict(main.evaluations, {}, clear=True), \
                    patch.dict(main.test_tasks, {"task": task}), \
                    patch.object(main, "_gather_evaluation_sources", AsyncMock(return_value={"replay": replay})), \
                    patch.object(main, "_report_snapshot", return_value=snap if special else None), \
                    patch.object(main, "_resolve_rule_for_run", return_value=({"metrics": []}, [], [])), \
                    patch.object(main, "_evaluate_engine", return_value=deepcopy(body)), \
                    patch.object(main.simulation_snapshot, "dynamics_binding", return_value=None), \
                    patch.object(main, "bound_fault_plan", return_value=None), \
                    patch.object(main.run_traffic, "bound_traffic_plan", return_value=None), \
                    patch.object(main.run_repository, "ingest_single"), patch.object(main, "_eval_persist") as persist, \
                    patch.object(trial, "report", return_value={"status": "completed", "runId": "run"}):
                result = await main._execute_evaluation("run", "system")
                summary = (await main.get_task_evaluation("task"))["data"]
                self.assertEqual(summary["verdict"], result["verdict"])
                self.assertEqual(result["verdict"], "failed")
                self.assertEqual(result["metrics"], [metric])
                persist.assert_called_once()
                if special:
                    report = result["emergencyStop"]
                    self.assertEqual(report["status"], "completed")
                    self.assertEqual(report["generalAssessment"]["verdict"], "failed")
                    self.assertEqual(report["generalAssessment"]["applicability"], "reference-only")
                    self.assertEqual(report["generalAssessment"]["violations"], [metric])
                    self.assertEqual(summary["runs"][0]["brakeStatus"], "completed")
                else:
                    self.assertNotIn("emergencyStop", result)
                    self.assertNotIn("brakeStatus", summary["runs"][0])
