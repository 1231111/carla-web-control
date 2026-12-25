"""Regression for module assembly, route precedence and shared contracts."""
from __future__ import annotations

import asyncio
import importlib
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

ROOT = next(parent for parent in Path(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file() or (parent / 'app/main.py').is_file())
for directory in (ROOT, ROOT / "modules/platform/services/platform-api"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))


class CompositionTests(unittest.TestCase):
    def test_monitoring_static_route_is_not_intercepted_by_resource_detail(self):
        from httpx import ASGITransport, AsyncClient
        with TemporaryDirectory() as private:
            env = {"AW_HIL_CARLA_GATEWAY_URL": "http://127.0.0.1:1"}
            for name in ("MANAGEMENT", "SCENARIO", "REPLAY", "EVALUATION", "DATA_CENTER", "RUN"):
                env["AW_HIL_" + name + "_DIR"] = str(Path(private) / name)
            already_loaded = "app.main" in sys.modules
            with patch.dict(os.environ, env):
                main = importlib.import_module("app.main")
                try:
                    async def check():
                        with patch.object(main, "_engine_view", AsyncMock(return_value=(False, None, "test disconnected"))), \
                                patch.object(main, "_gpu_info", return_value={"available": False}), \
                                patch.object(main, "_node_info", return_value={"cpuCount": None}), \
                                patch.object(main, "test_tasks", {}):
                            async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
                                response = await client.get("/api/v1/resources/monitoring")
                            self.assertEqual(response.status_code, 200)
                            self.assertFalse(response.json()["data"]["engine"]["connected"])
                            self.assertEqual(response.json()["data"]["engine"]["reason"], "test disconnected")
                    asyncio.run(check())
                finally:
                    if not already_loaded:
                        main.algorithm_catalog.repository.close()

    def test_algorithm_legacy_request_names_are_the_published_contract(self):
        from modules.algorithm_center.contracts.requests import AlgorithmCreate, AlgorithmUpdate
        from modules.algorithm_center.contracts import v1
        self.assertIs(AlgorithmCreate, v1.AlgorithmCreate)
        self.assertIs(AlgorithmUpdate, v1.AlgorithmUpdate)

    def test_simulation_legacy_domain_name_keeps_the_contract_identity(self):
        from app import simulation
        from modules.simulation.contracts import engine
        from modules.simulation.domain import simulation as old_domain
        self.assertIs(simulation, engine)
        self.assertIs(old_domain, engine)

