"""Test-only engine observations; these fixtures never claim live CARLA data."""
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.platform.modules.resources.api.router import build_router
from modules.platform.modules.resources.application.handlers import bind__gpu_info, bind__node_info


class TestMonitoringRouterFactory(unittest.TestCase):
    def test_unconnected_engine_and_missing_gpu_remain_explicit_in_http_result(self):
        engine = AsyncMock(return_value=(False, None, "test gateway unavailable"))
        context = SimpleNamespace(
            _engine_view=engine, test_tasks={"a": {"status": "submitted"},
                "b": {"status": "paused"}, "c": {"status": "completed"}},
            _task_derived_status=lambda task: task["status"],
            _node_info=lambda: {"cpuCount": None, "memTotalMB": None, "memAvailableMB": None},
            _gpu_info=lambda: {"available": False, "reason": "test GPU probe unavailable"},
            manager=SimpleNamespace(status="disconnected", run_record=None),
            ok=lambda data: {"code": 0, "data": data},
        )
        app = FastAPI()
        router = build_router(context)
        app.include_router(router)
        with TestClient(app) as client:
            response = client.get("/api/v1/resources/monitoring")
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertFalse(data["engine"]["connected"])
        self.assertEqual(data["engine"]["reason"], "test gateway unavailable")
        self.assertIsNone(data["engine"]["runState"])
        self.assertFalse(data["gpu"]["available"])
        self.assertEqual(data["queue"], {"submittedTestTasks": 1, "runningTestTasks": 1,
                                       "totalTestTasks": 3, "legacyTasks": 0})
        engine.assert_awaited_once()

    def test_missing_or_timed_out_probe_does_not_report_an_available_gpu(self):
        for problem in (FileNotFoundError("test missing probe"),
                        subprocess.TimeoutExpired("nvidia-smi", 5)):
            with self.subTest(problem=type(problem).__name__):
                runner = Mock(side_effect=problem)
                result = bind__gpu_info(SimpleNamespace(subprocess=SimpleNamespace(
                    run=runner, TimeoutExpired=subprocess.TimeoutExpired)))()
                self.assertFalse(result["available"])
                self.assertTrue(result["reason"])
                self.assertEqual(runner.call_args.kwargs["timeout"], 5)

    def test_bad_probe_output_is_explicitly_unavailable(self):
        for output in ("", "test GPU, unavailable, invalid, unknown"):
            with self.subTest(output=output):
                runner = Mock(return_value=SimpleNamespace(returncode=0, stdout=output))
                result = bind__gpu_info(SimpleNamespace(subprocess=SimpleNamespace(
                    run=runner, TimeoutExpired=subprocess.TimeoutExpired)))()
                self.assertEqual(result["available"], False)
                self.assertNotIn("memoryTotalMB", result)

    def test_valid_probe_parses_measurements_without_generating_defaults(self):
        runner = Mock(return_value=SimpleNamespace(returncode=0, stdout="test GPU, 8192, 1024, 17\n"))
        result = bind__gpu_info(SimpleNamespace(subprocess=SimpleNamespace(
            run=runner, TimeoutExpired=subprocess.TimeoutExpired)))()
        self.assertEqual(result, {"available": True, "name": "test GPU", "memoryTotalMB": 8192.0,
                                  "memoryUsedMB": 1024.0, "utilizationPct": 17.0})

    def test_missing_platform_memory_source_stays_null(self):
        context = SimpleNamespace(os=SimpleNamespace(cpu_count=lambda: 4))
        with patch("builtins.open", side_effect=FileNotFoundError("test non-Linux host")):
            self.assertEqual(bind__node_info(context)(),
                             {"cpuCount": 4, "memTotalMB": None, "memAvailableMB": None})
