"""Port isolation regression; no real socket, TrafficManager or CARLA client."""
from __future__ import annotations

import ast
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend.infrastructure.carla.traffic_manager_adapter import CarlaTrafficManagerAdapter
from backend.shared.config import load_carla_settings
from shared.errors import TrafficManagerBindError


class TrafficManagerPortTests(unittest.TestCase):
    def test_settings_default_and_explicit_ports_keep_http_ports_reserved(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(load_carla_settings().traffic_manager_port, 8100)
        with patch.dict(os.environ, {"CARLA_TM_PORT": "8111"}):
            self.assertEqual(load_carla_settings().traffic_manager_port, 8111)
        for value in ("8000", "8001", "0", "65536", "invalid"):
            with self.subTest(value=value), patch.dict(os.environ, {"CARLA_TM_PORT": value}):
                with self.assertRaises(ValueError):
                    load_carla_settings()

    def test_port_search_never_uses_business_ports_even_when_they_are_free(self):
        adapter = CarlaTrafficManagerAdapter(NS(host="127.0.0.1", traffic_manager_port=7999))
        adapter._is_port_open = lambda port: port == 7999
        manager = Mock()
        client = NS(get_trafficmanager=Mock(return_value=manager))
        handle = adapter.get_or_create(client, port_span=5)
        self.assertEqual(handle.port, 8002)
        self.assertIs(adapter.get_or_create(client), handle)
        client.get_trafficmanager.assert_called_once_with(8002)
        manager.set_hybrid_physics_mode.assert_called_once_with(False)

    def test_connection_and_npc_autopilot_use_the_same_explicit_dedicated_port(self):
        # This check belongs to the runtime now that management has no native client.
        from backend.test_participant_plans import World, Ego, carla, CarlaParticipantAdapter
        adapter = CarlaTrafficManagerAdapter(NS(host="127.0.0.1", traffic_manager_port=8110))
        adapter._is_port_open = Mock(return_value=False)
        manager = Mock()
        client = NS(get_trafficmanager=Mock(return_value=manager))
        handle = adapter.get_or_create(client)
        driver = CarlaParticipantAdapter(carla, lambda: handle.manager, lambda: handle.port)
        plan = NS(blueprint="vehicle.audi.a2", kind="traffic", count=1, distanceM=10., spacingM=5., speedKmh=20.)
        batch = NS(command=NS(plan=plan), world=World(), ego=Ego(), actors=[], spawned=0)
        driver.spawn(batch, lambda: None)
        client.get_trafficmanager.assert_called_once_with(8110)
        manager.set_hybrid_physics_mode.assert_called_once_with(False)
        self.assertEqual(batch.actors[0].autopilot, [(True, 8110)])
        manager.get_port.assert_not_called()

    def test_manager_with_unconfirmed_physics_policy_is_not_published(self):
        adapter = CarlaTrafficManagerAdapter(NS(host="127.0.0.1", traffic_manager_port=8100))
        adapter._is_port_open = Mock(return_value=False)
        manager = Mock()
        manager.set_hybrid_physics_mode.side_effect = RuntimeError("engine rejected policy")
        client = NS(get_trafficmanager=Mock(return_value=manager))
        with self.assertRaisesRegex(TrafficManagerBindError, "could not disable hybrid physics"):
            adapter.get_or_create(client)
        self.assertIsNone(adapter.handle)
        client.get_trafficmanager.assert_called_once_with(8100)

    def test_all_native_autopilot_calls_declare_the_explicit_traffic_manager_port(self):
        root = Path(__file__).resolve().parent
        paths = [root / "bootstrap.py", root / "application" / "ego_vehicle_control_service.py",
                 root / "interfaces" / "http" / "task_controller.py"]
        for path in paths:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "set_autopilot":
                    with self.subTest(path=path.name, line=node.lineno):
                        self.assertTrue(len(node.args) >= 2 or any(item.arg == "tm_port" for item in node.keywords),
                            "Default CARLA TM port 8000 conflicts with the business HTTP service")


if __name__ == "__main__":
    unittest.main()
