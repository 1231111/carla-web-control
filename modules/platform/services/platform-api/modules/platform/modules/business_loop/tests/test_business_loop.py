"""Business-loop head/tail: requirement -> case -> task -> defect ->
remediation -> retest -> acceptance. Pure logic + HTTP routes."""
from __future__ import annotations

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import os
import sys
import tempfile
import unittest

sys.path.insert(0, str(_PLATFORM_ROOT))
os.environ.setdefault("AW_HIL_MANAGEMENT_DIR",
                      tempfile.mkdtemp(prefix="aw-mgmt-loop-"))
os.environ.setdefault("AW_HIL_SCENARIO_DIR",
                      tempfile.mkdtemp(prefix="aw-scene-loop-"))

from app import business_loop  # noqa: E402
import app.main as main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class PureLoopTest(unittest.TestCase):
    def test_normalize_preserves_identity_and_expectations(self):
        cases, issues = business_loop.normalize_plan_cases([
            {"caseId": "c1", "name": "制动", "scenarioVersionId": "v1",
             "requirementIds": ["r1"], "expected": {"brakeDistanceMaxM": 20},
             "checkpoints": [{"at": "stop"}]},
            {"name": "无身份", "scenarioVersionId": "v1"}])
        self.assertEqual(issues, [])
        self.assertEqual(cases[0]["caseId"], "c1")
        self.assertEqual(cases[0]["expected"], {"brakeDistanceMaxM": 20})
        self.assertEqual(cases[0]["checkpoints"], [{"at": "stop"}])
        self.assertTrue(cases[1]["caseId"])

    def test_duplicate_case_identity_rejected(self):
        _, issues = business_loop.normalize_plan_cases(
            [{"caseId": "c1"}, {"caseId": "c1"}])
        self.assertTrue(any("duplicate" in i for i in issues))

    def test_defect_close_requires_retest_pass(self):
        self.assertIsNotNone(business_loop.defect_transition("retesting", "closed"))
        self.assertIsNone(business_loop.defect_transition(
            "retesting", "closed", retest_verdict="passed"))
        self.assertIsNotNone(business_loop.defect_transition("open", "closed",
                                                             retest_verdict="passed"))

    def test_acceptance_gate(self):
        blockers = business_loop.acceptance_blockers(
            [{"id": "r1", "code": "R1", "status": "approved"}],
            [{"id": "d1", "title": "x", "severity": "major", "status": "open"}])
        self.assertEqual(len(blockers), 2)
        self.assertEqual(business_loop.acceptance_blockers(
            [{"id": "r1", "status": "verified"}],
            [{"id": "d1", "status": "closed"}]), [])


class LoopApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app, raise_server_exceptions=False)
        main.projects["p-loop"] = {"id": "p-loop", "name": "闭环项目",
                                   "status": "active"}

    def call(self, method, path, body=None):
        resp = (self.client.get(path) if method == "get"
                else getattr(self.client, method)(path, json=body))
        return resp.status_code, resp.json()

    def test_full_loop(self):
        status, body = self.call("post", "/api/v1/requirements", {
            "projectId": "p-loop", "code": "REQ-1", "title": "制动距离达标",
            "status": "approved"})
        self.assertEqual(status, 200, body)
        req = body["data"]
        # acceptance blocked: requirement not verified
        status, body = self.call("post", "/api/v1/acceptances", {
            "projectId": "p-loop", "signer": "张三"})
        self.assertEqual(status, 409, body)
        # defect lifecycle with remediation + retest gate
        status, body = self.call("post", "/api/v1/defects", {
            "projectId": "p-loop", "title": "制动距离超标", "severity": "major",
            "requirementIds": [req["id"]]})
        self.assertEqual(status, 200, body)
        defect = body["data"]
        status, _ = self.call("put", f"/api/v1/defects/{defect['id']}",
                              {"status": "closed", "retestVerdict": "passed"})
        self.assertEqual(status, 409)
        for payload in ({"status": "fixing", "owner": "李四"},
                        {"status": "fixed", "remediation": "调整制动力矩标定"},
                        {"status": "retesting"},
                        {"status": "closed", "retestVerdict": "passed"}):
            status, body = self.call("put", f"/api/v1/defects/{defect['id']}", payload)
            self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["status"], "closed")
        self.assertEqual(len(body["data"]["history"]), 5)
        # traceability links requirement to defect
        status, body = self.call(
            "get", f"/api/v1/requirements/{req['id']}/traceability")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(body["data"]["defects"]), 1)
        # verify requirement, then acceptance signs
        status, _ = self.call("put", f"/api/v1/requirements/{req['id']}",
                              {"status": "verified"})
        self.assertEqual(status, 200)
        status, body = self.call("post", "/api/v1/acceptances", {
            "projectId": "p-loop", "signer": "张三", "name": "阶段验收"})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["data"]["status"], "signed")
        self.assertEqual(body["data"]["requirementIds"], [req["id"]])


if __name__ == "__main__":
    unittest.main()


class PreflightReadyTest(unittest.IsolatedAsyncioTestCase):
    async def test_ready_when_all_gating_checks_pass(self):
        from unittest.mock import AsyncMock, Mock
        from app.execution_preflight import preflight
        from modules.simulation.modules.live_engine.tests.test_engine_gateway import descriptor
        session = descriptor()
        session["capabilities"]["runLifecycle"] = True
        gateway = Mock(observe=AsyncMock(return_value={
            "status": "available", "session": session}))
        algorithm = {"id": "a1", "version": 1, "type": "control",
                     "protocol": "http",
                     "contract": {"input": {"ego": {"type": "object"}},
                                  "output": {"control": {"type": "object"}}},
                     "params": {}, "environment": {}}
        report = await preflight(
            {"executionTarget": "carla-gateway", "scenarioId": "s1",
             "versionId": "v1", "algorithmVersionId": "a1@v1"},
            resolve_scene=lambda sid, vid: {"snapshot": {"map": "Town03"}},
            resolve_algorithm=lambda ref: algorithm,
            gateway=gateway, transport_enabled=True)
        gating = [c for c in report["checks"] if c["gating"]]
        self.assertTrue(all(c["passed"] for c in gating), report["checks"])
        self.assertTrue(report["executionReady"])



class NativeEvaluationPassTest(unittest.TestCase):
    def test_native_run_can_pass(self):
        from app.evaluation import evaluate
        from modules.platform.modules.evaluation.tests.test_evaluation import clean_run_frames, metric_defs, sources_for
        frames = clean_run_frames()
        replay = {"runId": "run-1", "recordId": "rec-1",
                  "frameCount": len(frames), "durationSec": 2.0,
                  "truncated": False, "gaps": [], "events": [],
                  "frames": frames}
        src = sources_for(frames, history={"frames": 40, "simulationTime": 2.0,
                                           "collisions": 0, "nearMisses": 0},
                          replay=replay)
        src["carlaNative"] = True
        rule = {"id": "r-native", "version": 1,
                "metrics": ["execution.sim_rate_hz"],
                "required": ["execution.sim_rate_hz"]}
        body = evaluate(metric_defs(), rule, src)
        self.assertEqual(body["verdict"], "passed", body["metrics"])
        # missing required metric definition still never passes
        rule2 = {"id": "r2", "version": 1, "metrics": [],
                 "required": ["execution.sim_rate_hz"]}
        self.assertEqual(evaluate(metric_defs(), rule2, src)["verdict"],
                         "incomplete")
