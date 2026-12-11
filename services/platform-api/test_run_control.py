"""State transition validation shared by native Run lifecycle commands."""

from __future__ import annotations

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
