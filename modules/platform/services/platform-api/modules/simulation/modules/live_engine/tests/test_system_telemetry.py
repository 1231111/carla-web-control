"""Cross-platform evaluation resource probes; no server or engine mutations."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_system_telemetry.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import main as main_module
from app.evaluation import DEFAULT_METRICS, compute_system_metrics, evaluate


class EvaluationSystemTelemetryTests(unittest.IsolatedAsyncioTestCase):
    async def gather(self, os_api):
        # Read the actual gather pipeline, but isolate archived-source I/O
        # and OS probes. The memory sample must survive load probe failure.
        with patch.object(main_module, "os", os_api), \
                patch.object(main_module, "_find_terminal_run", return_value=(None, None)), \
                patch.object(main_module.replay_store, "load", side_effect=FileNotFoundError), \
                patch.object(main_module, "_node_info", return_value={
                    "cpuCount": 8, "memTotalMB": 16000, "memAvailableMB": 6000}):
            return await main_module._gather_evaluation_sources("archived-run-test")

    def assert_missing_cpu_keeps_memory(self, sources, status):
        node = sources["nodeInfo"]
        self.assertIsNone(node["load1Min"])
        self.assertEqual(node["load1MinStatus"], status)
        self.assertTrue(node["load1MinReason"])
        metrics = compute_system_metrics(node)
        self.assertEqual(metrics["system.memory_usage_pct"], (62.5, "complete", ""))
        self.assertEqual(metrics["system.cpu_load_ratio"][0:2], (None, "missing"))
        # Missing CPU evidence must become inconclusive, never a fabricated
        # zero-load pass or a made-up 100% load failure.
        cpu = next(m for m in DEFAULT_METRICS if m["id"] == "system.cpu_load_ratio")
        result = evaluate({cpu["id"]: cpu}, {
            "id": "cpu-required", "version": "v1", "metrics": [cpu["id"]], "required": [cpu["id"]]}, sources)
        self.assertEqual(result["metrics"][0]["result"], "inconclusive")
        self.assertEqual(result["verdict"], "incomplete")
        json.dumps(sources, allow_nan=False)

    async def test_windows_missing_getloadavg_is_unsupported_not_error(self):
        sources = await self.gather(SimpleNamespace())
        self.assert_missing_cpu_keeps_memory(sources, "unsupported")

    async def test_non_callable_getloadavg_is_unsupported(self):
        sources = await self.gather(SimpleNamespace(getloadavg=None))
        self.assert_missing_cpu_keeps_memory(sources, "unsupported")

    async def test_os_exposes_probe_but_reports_unsupported(self):
        for error in (AttributeError("not exposed"), NotImplementedError("unsupported")):
            with self.subTest(error=type(error).__name__):
                sources = await self.gather(SimpleNamespace(getloadavg=Mock(side_effect=error)))
                self.assert_missing_cpu_keeps_memory(sources, "unsupported")

    async def test_transient_os_failure_is_unavailable_not_zero(self):
        sources = await self.gather(SimpleNamespace(getloadavg=Mock(side_effect=OSError("probe failed"))))
        self.assert_missing_cpu_keeps_memory(sources, "unavailable")

    async def test_nonfinite_negative_and_malformed_load_do_not_leak_to_json(self):
        samples = [(float("nan"), 1, 2), (float("inf"), 1, 2), (-1, 1, 2),
                   (True, 1, 2), ("0.5", 1, 2), (None, 1, 2), (), None]
        for value in samples:
            with self.subTest(value=value):
                sources = await self.gather(SimpleNamespace(getloadavg=Mock(return_value=value)))
                self.assert_missing_cpu_keeps_memory(sources, "invalid")

    async def test_real_finite_load_is_normalized_without_overwriting_memory(self):
        sources = await self.gather(SimpleNamespace(getloadavg=Mock(return_value=(2.34567, 2, 3))))
        node = sources["nodeInfo"]
        self.assertEqual(node["load1Min"], 2.346)
        self.assertEqual(node["load1MinStatus"], "available")
        self.assertIsNone(node["load1MinReason"])
        self.assertEqual(node["memAvailableMB"], 6000)
        self.assertEqual(compute_system_metrics(node)["system.cpu_load_ratio"], (0.293, "complete", ""))

    async def test_measured_zero_is_valid_and_distinct_from_missing(self):
        sources = await self.gather(SimpleNamespace(getloadavg=Mock(return_value=(0, 0, 0))))
        self.assertEqual(sources["nodeInfo"]["load1Min"], 0)
        self.assertEqual(sources["nodeInfo"]["load1MinStatus"], "available")
        self.assertEqual(compute_system_metrics(sources["nodeInfo"])["system.cpu_load_ratio"], (0, "complete", ""))


if __name__ == "__main__":
    unittest.main()
