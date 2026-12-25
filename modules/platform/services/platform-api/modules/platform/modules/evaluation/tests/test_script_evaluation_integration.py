"""Integration coverage for attaching frozen SceneScript results to a Run evaluation."""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_script_evaluation_integration.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import asyncio
import copy
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(_LEGACY_FILE)))

from app import evaluation_execution


def _script():
    return {
        "schemaVersion": "aw-hil.scene-script/1",
        "evaluations": [{
            "id": "collision-rule", "metric": "collision-count", "actorId": "ego",
            "comparison": "at-most", "threshold": 0, "required": True,
        }],
    }


def _snapshot(script=None):
    execution = {}
    if script is not None:
        execution["authoringPlan"] = {"document": {"script": copy.deepcopy(script)}}
    rule = {"id": "rule-1", "version": "v1", "metrics": ["baseline.metric"], "required": []}
    return {
        "sha256": "snapshot-hash", "mode": "single-ai", "capabilityRegistry": {},
        "components": {
            "evaluation": {"value": {"rule": rule, "metrics": {"baseline.metric": {"id": "baseline.metric"}}}},
            "execution": {"value": execution},
            "task": {"value": {}},
        },
    }


def _sources(*, events, script=True):
    return {
        "runId": "run-1", "recordId": "record-1", "liveRecord": None,
        "history": {"runId": "run-1", "runState": "STOPPED"},
        "replay": {
            "runId": "run-1", "simulationSnapshot": {},
            "frames": [
                {"frameId": 10, "simTime": 0.0, "runId": "run-1"},
                {"frameId": 11, "simTime": 0.1, "runId": "run-1"},
            ],
            "events": events,
        },
        "carlaNative": True, "liveMatches": False,
        "nodeInfo": {}, "dynamicsModel": None, "dynamicsParams": None,
    }


def _provider(*, sources, snapshot):
    evaluations = {}
    frozen_rule = snapshot["components"]["evaluation"]["value"]["rule"]
    baseline = {
        "ruleId": "rule-1", "ruleVersion": "v1", "verdict": "passed",
        "metrics": [], "completeness": {"frames": {"status": "complete"}, "events": {}},
        "events": [], "counts": {"passed": 0, "failed": 0, "inconclusive": 0},
    }

    async def gather(_run_id):
        return sources

    def get(name):
        values = {
            "_gather_evaluation_sources": gather,
            "_report_snapshot": lambda value: snapshot,
            "_resolve_rule_for_run": lambda *args: (copy.deepcopy(frozen_rule), [], []),
            "_evaluate_engine": lambda *args: copy.deepcopy(baseline),
            "bound_fault_plan": lambda value: None,
            "_now": lambda: "2026-12-24T00:00:00Z",
            "evaluations": evaluations,
            "test_tasks": {},
            "metric_latest": snapshot["components"]["evaluation"]["value"]["metrics"],
            "_eval_persist": lambda *args: None,
        }
        if name in values:
            return values[name]
        raise AssertionError(f"unexpected provider lookup: {name}")

    return get, evaluations


class ScriptEvaluationIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_frozen_script_is_attached_to_same_run_record(self):
        sources = _sources(events=[{
            "runId": "run-1", "eventId": "collision-1", "kind": "collision",
            "frame": 11, "simulationTime": 0.1, "actorId": "ego",
        }])
        provider, evaluations = _provider(sources=sources, snapshot=_snapshot(_script()))
        with patch.object(evaluation_execution, "_provider", side_effect=provider), \
                patch.object(evaluation_execution.run_traffic, "bound_traffic_plan", return_value=None), \
                patch.object(evaluation_execution, "bound_fault_plan", return_value=None), \
                patch.object(evaluation_execution.emergency_stop, "plan", return_value=None), \
                patch.object(evaluation_execution.simulation_snapshot, "dynamics_binding", return_value=None):
            record = await evaluation_execution._execute_evaluation("run-1", "fixture")
        self.assertIn("scriptEvaluation", record)
        self.assertEqual(record["scriptEvaluation"]["runId"], "run-1")
        self.assertEqual(record["scriptEvaluation"]["verdict"], "failed")
        self.assertEqual(record["scriptEvaluation"]["metrics"][0]["actual"], 1)
        self.assertEqual(record["scriptEvaluation"]["metrics"][0]["sourceEventRefs"][0]["eventId"], "collision-1")
        self.assertIs(evaluations[record["id"]], record)

    async def test_broken_same_run_replay_is_fail_closed_and_persisted(self):
        sources = _sources(events=[])
        sources["replay"]["frames"] = [
            {"frameId": 10, "simTime": 0.0, "runId": "run-1"},
            {"frameId": 12, "simTime": 0.1, "runId": "run-1"},
        ]
        provider, _ = _provider(sources=sources, snapshot=_snapshot(_script()))
        with patch.object(evaluation_execution, "_provider", side_effect=provider), \
                patch.object(evaluation_execution.run_traffic, "bound_traffic_plan", return_value=None), \
                patch.object(evaluation_execution, "bound_fault_plan", return_value=None), \
                patch.object(evaluation_execution.emergency_stop, "plan", return_value=None), \
                patch.object(evaluation_execution.simulation_snapshot, "dynamics_binding", return_value=None):
            record = await evaluation_execution._execute_evaluation("run-1", "fixture")
        self.assertEqual(record["verdict"], "incomplete")
        script_result = record["scriptEvaluation"]
        self.assertEqual(script_result["verdict"], "blocked")
        self.assertIsNone(script_result["metrics"][0]["actual"])
        self.assertTrue(any("broken" in error for error in script_result["errors"]))

    async def test_event_from_another_run_is_not_relabelled(self):
        sources = _sources(events=[{
            "runId": "other-run", "eventId": "collision-other", "kind": "collision",
            "frame": 11, "simulationTime": 0.1, "actorId": "ego",
        }])
        provider, _ = _provider(sources=sources, snapshot=_snapshot(_script()))
        with patch.object(evaluation_execution, "_provider", side_effect=provider), \
                patch.object(evaluation_execution.run_traffic, "bound_traffic_plan", return_value=None), \
                patch.object(evaluation_execution, "bound_fault_plan", return_value=None), \
                patch.object(evaluation_execution.emergency_stop, "plan", return_value=None), \
                patch.object(evaluation_execution.simulation_snapshot, "dynamics_binding", return_value=None):
            record = await evaluation_execution._execute_evaluation("run-1", "fixture")
        script_result = record["scriptEvaluation"]
        self.assertEqual(script_result["verdict"], "blocked")
        self.assertTrue(any("different run" in error for error in script_result["errors"]))

    async def test_runs_without_frozen_script_keep_existing_evaluation_shape(self):
        sources = _sources(events=[])
        provider, _ = _provider(sources=sources, snapshot=_snapshot(None))
        with patch.object(evaluation_execution, "_provider", side_effect=provider), \
                patch.object(evaluation_execution.run_traffic, "bound_traffic_plan", return_value=None), \
                patch.object(evaluation_execution, "bound_fault_plan", return_value=None), \
                patch.object(evaluation_execution.emergency_stop, "plan", return_value=None), \
                patch.object(evaluation_execution.simulation_snapshot, "dynamics_binding", return_value=None), \
                patch.object(evaluation_execution, "evaluate_scene_script") as evaluator:
            record = await evaluation_execution._execute_evaluation("run-1", "fixture")
        self.assertNotIn("scriptEvaluation", record)
        evaluator.assert_not_called()


if __name__ == "__main__":
    unittest.main()
