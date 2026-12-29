"""The old dynamics URL keeps selecting the same Run evidence after delegation."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from modules.platform.modules.resource_library.application.handlers import bind__dynamics_report_for_run


class DynamicsReportBoundaryTests(unittest.TestCase):
    def runtime(self):
        return SimpleNamespace(
            _task_for_run=lambda _: {}, is_fleet=lambda _: False,
            fleet_runs=SimpleNamespace(load=Mock()),
            replay_store=SimpleNamespace(load=Mock(return_value=None)),
            evaluations={}, build_dynamics_report=Mock(return_value={"derived": True}),
            simulation_snapshot=SimpleNamespace(dynamics_binding=lambda _: {"ego": "binding"}),
            HTTPException=RuntimeError)

    def test_fleet_own_report_precedes_other_sources(self):
        runtime = self.runtime()
        runtime.is_fleet = lambda _: True
        runtime.fleet_runs.load.return_value = {"report": {"dynamicsReport": {"fleet": True}}}
        self.assertEqual({"fleet": True}, bind__dynamics_report_for_run(runtime)("run-1"))
        runtime.replay_store.load.assert_not_called()

    def test_same_run_replay_uses_frozen_binding_and_receipts(self):
        runtime = self.runtime()
        runtime.replay_store.load.return_value = {"simulationSnapshot": {
            "components": {"resources": {"value": [{"id": "profile-1"}]}}},
            "recording": {"dynamicsReceipts": {"massKg": 1850}}}
        self.assertEqual({"derived": True}, bind__dynamics_report_for_run(runtime)("run-1"))
        runtime.build_dynamics_report.assert_called_once_with(
            {"ego": "binding"}, [{"id": "profile-1", "vehicleKey": "ego"}], {"ego": {"massKg": 1850}})

    def test_evaluation_fallback_never_returns_another_runs_report(self):
        runtime = self.runtime()
        runtime.evaluations = {"other": {"runId": "run-2", "dynamicsReport": {"wrong": True}},
                               "own": {"runId": "run-1", "dynamicsReport": {"own": True}}}
        self.assertEqual({"own": True}, bind__dynamics_report_for_run(runtime)("run-1"))
        self.assertIsNone(bind__dynamics_report_for_run(runtime)("unknown"))

    def test_missing_replay_preserves_evaluation_fallback(self):
        runtime = self.runtime()
        runtime.replay_store.load.side_effect = FileNotFoundError()
        runtime.evaluations = {"own": {"runId": "run-1", "dynamicsReport": {"own": True}}}
        self.assertEqual({"own": True}, bind__dynamics_report_for_run(runtime)("run-1"))
