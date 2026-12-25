"""State transition validation shared by native Run lifecycle commands."""

from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_run_control.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import unittest

from fastapi import HTTPException

from app.main import EngineManager, RUN_TRANSITIONS, _run_illegal


def _binding(scenario_id=None):
    return {"scenarioId": scenario_id, "scenarioName": "T",
            "versionId": "v1-id", "version": "v1",
            "snapshotId": "scene-1", "snapshotHash": "abc",
            "snapshot": None, "draftBinding": False}


def _run_cfg():
    return {"npcCount": 0, "seed": 42, "timeScale": 1.0,
            "dynamicsModel": "kinematic", "participants": None,
            "environment": None, "sensorNote": None, "environmentNote": None}


# ---------------------------------------------------------------------------
# In-process: transition table
# ---------------------------------------------------------------------------

class TestTransitionTable(unittest.TestCase):
    def _record(self, state):
        mgr = EngineManager()
        rec = mgr._new_run_record(_binding(), _run_cfg())
        rec["state"] = state
        return mgr, rec

    def test_all_legal_transitions(self):
        for cur, targets in RUN_TRANSITIONS.items():
            for to in targets:
                mgr, rec = self._record(cur)
                mgr._transition(rec, to, "test")
                self.assertEqual(rec["state"], to, f"{cur} -> {to}")
                self.assertEqual(rec["history"][-1]["state"], to)

    def test_all_illegal_transitions_are_409(self):
        states = list(RUN_TRANSITIONS)
        for cur in states:
            for to in states:
                if to in RUN_TRANSITIONS[cur] or to == cur:
                    continue
                mgr, rec = self._record(cur)
                with self.assertRaises(HTTPException) as ctx:
                    mgr._transition(rec, to, "test")
                self.assertEqual(ctx.exception.status_code, 409)
                self.assertIn("state:", str(ctx.exception.detail), f"{cur} -> {to}")
                self.assertEqual(rec["state"], cur, "state unchanged after 409")

    def test_run_illegal_message_names_state_and_expectation(self):
        err = _run_illegal({"state": "PAUSED"}, "start a run", "READY")
        self.assertEqual(err.status_code, 409)
        self.assertIn("PAUSED", str(err.detail))
        self.assertIn("READY", str(err.detail))


# ---------------------------------------------------------------------------
# In-process: precheck / init / start failures
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# HTTP: real uvicorn on 8130
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    unittest.main()
