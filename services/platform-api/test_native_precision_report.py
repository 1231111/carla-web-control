"""Native precision endpoints must not fall back to synthetic Demo truth."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import HTTPException  # noqa: E402

from app import main  # noqa: E402


class NativePrecisionReportTests(unittest.TestCase):
    def setUp(self):
        manager = patch.object(main, "manager", main.EngineManager())
        manager.start()
        self.addCleanup(manager.stop)
    def test_removed_synthetic_scan_rejects_requests(self):
        with self.assertRaises(HTTPException) as context:
            asyncio.run(main.sensor_scan({"config": {"radar": {"rangeSigma": 1}}}))
        self.assertEqual(context.exception.status_code, 410)

    def test_gateway_run_report_uses_only_frozen_gateway_run_evidence(self):
        main.manager.run_record = {
            "executionTarget": "carla-gateway", "runId": "native-run",
            "gatewayExecution": {"clock": {"frame": 760, "simulationTime": 8.2}},
            "rawSensorArchive": {"status": "partial"},
        }
        with patch.object(main.gateway_client, "observe", new=AsyncMock(side_effect=AssertionError("live gateway called"))):
            data = asyncio.run(main.precision_report())["data"]
        self.assertEqual((data["source"], data["runId"], data["frameId"]), ("carla-gateway", "native-run", 760))
        self.assertEqual(data["observation"]["scope"], "run_receipt")
        self.assertEqual(data["sensors"]["archiveCoverage"], "partial")
        self.assertIsNone(data["sensors"]["errorStats"])
        main.manager.run_record["gatewayOutcomeUnknown"] = True
        data = asyncio.run(main.precision_report())["data"]
        self.assertEqual(data["observation"]["status"], "unknown")
        self.assertIsNone(data["frameId"])

    def test_explicit_gateway_report_labels_live_and_stale_observations(self):
        session = {
            "connected": True, "gatewayId": "state-owner", "source": {"worldId": "123", "egoId": 27, "cameraId": 33},
            "clock": {"frame": 789, "simulationTime": 19.25, "ageMs": 20},
            "sensors": [{"kind": "radar", "status": "stale"}],
        }
        with patch.object(main.gateway_client, "observe", new=AsyncMock(return_value={"session": session})):
            live = asyncio.run(main.precision_report("carla-gateway"))["data"]
            session["clock"]["ageMs"] = 1501
            stale = asyncio.run(main.precision_report("carla-gateway"))["data"]
            session["connected"] = False
            disconnected = asyncio.run(main.precision_report("carla-gateway"))["data"]
        self.assertEqual(live["observation"]["status"], "live")
        self.assertEqual(live["observation"]["sensors"][0]["status"], "stale")
        self.assertEqual(live["frameId"], 789)
        self.assertIsNone(live["runId"])
        self.assertEqual(stale["observation"]["status"], "stale")
        self.assertIsNone(stale["frameId"])
        self.assertEqual(disconnected["observation"]["status"], "unavailable")
        self.assertIsNone(disconnected["frameId"])

    def test_explicit_gateway_report_remains_native_when_gateway_unavailable(self):
        failure = main.EngineGatewayError("gateway_timeout", "hard deadline reached")
        with patch.object(main.gateway_client, "observe", new=AsyncMock(side_effect=failure)):
            data = asyncio.run(main.precision_report("carla-gateway"))["data"]
        self.assertEqual(data["source"], "carla-gateway")
        self.assertEqual(data["observation"]["status"], "unavailable")
        self.assertEqual(data["observation"]["reason"], "gateway_timeout")
        self.assertIsNone(data["frameId"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
