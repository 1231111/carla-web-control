"""Connect lifecycle regression without importing bootstrap or using CARLA.

Extract production functions with AST; all worlds, clients and cameras are
isolated test doubles. No worker startup, persistence, network or Actor writes.
"""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock
from backend.application.runtime.mutation_gate import MutationGate
from backend.shared.config import require_carla_version


def load_functions(namespace):
    source = (Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py")
    tree = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                and node.name in {"connect", "connect_sync"}]
    # Keep the production gate decorator on isolated connection functions.
    namespace["mutation_gate"] = MutationGate(lambda: None)
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), "exec"), namespace)
    return namespace


class World:
    def __init__(self, world_id=9):
        self.id = world_id
        self.get_settings = Mock(return_value=NS())
        self.get_map = Mock(return_value=NS(name="/Game/Carla/Maps/Town10HD_Opt"))
        self.spawn_actor = Mock(side_effect=AssertionError("connect must not spawn scene Actors"))


def namespace(connected=True):
    world = World()
    ego, lidar = NS(id=100), NS(id=103)
    camera = NS(id=102, is_alive=True)
    state = NS(client=None, world=world if connected else None, ego=ego,
        camera=camera if connected else None, sensor_actors={"lidar": lidar},
        connection_lock=threading.Lock(), frame_lock=threading.Lock(),
        has_frame=True, last_error="previous warning", connected_at=123.0,
        last_map="Town10HD_Opt", last_maps=["Town10HD_Opt"])
    existing = NS(get_world=Mock(return_value=world),
        get_available_maps=Mock(return_value=["/Game/Carla/Maps/Town10HD_Opt"]),
        set_timeout=Mock(), load_world=Mock(side_effect=AssertionError("connect must not load a map")))
    if connected:
        state.client = existing
    fresh = NS(get_world=Mock(return_value=world),
        get_available_maps=Mock(return_value=["/Game/Carla/Maps/Town10HD_Opt", "/Game/Carla/Maps/Town03"]),
        set_timeout=Mock(), load_world=Mock(side_effect=AssertionError("connect must not load a map")))
    for client in (existing, fresh):
        client.get_client_version = Mock(return_value="1.0")
        client.get_server_version = Mock(return_value="1.0")
    client_factory = Mock(return_value=fresh)
    phases, failures = [], []

    def ensure_camera():
        if state.camera is None:
            state.camera = NS(id=202, is_alive=True)
        return True

    ns = {"__name__": "connection_preservation_fixture", "state": state,
        "require_carla_version": require_carla_version,
        "carla": NS(Client=client_factory), "load_carla_module": Mock(),
        "CARLA_HOST": "127.0.0.1", "CARLA_PORT": 2000, "CARLA_ROOT": "unused",
        "Path": Path, "time": NS(time=Mock(return_value=999.0)),
        "set_phase": lambda *args: phases.append(args),
        "ensure_camera": Mock(side_effect=ensure_camera),
        "apply_sensor_configuration": Mock(),
        "log_backend_exception": lambda location, error: failures.append((location, str(error)))}
    return load_functions(ns), state, world, existing, fresh, phases, failures


class ConnectionPreservationTests(unittest.TestCase):
    def test_gateway_never_decodes_world_with_incompatible_sdk(self):
        for old, new in (("1.0", "0.9.16"), ("0.9.16", "1.0")):
            with self.subTest(old=old):
                ns, state, _, existing, fresh, _, _ = namespace()
                for client in (existing, fresh):
                    client.get_client_version.return_value = old
                    client.get_server_version.return_value = new
                self.assertFalse(ns["connect"]())
                self.assertIn("CARLA SDK", state.last_error)
                existing.get_world.assert_not_called()
                fresh.get_world.assert_not_called()
                ns["ensure_camera"].assert_not_called()

    def test_repeated_connect_keeps_world_ego_camera_lidar_and_session_time(self):
        ns, state, world, existing, _, phases, failures = namespace()
        identities = (state.world, state.ego, state.camera, state.sensor_actors["lidar"])
        for _ in range(3):
            self.assertEqual(ns["connect_sync"](), {"ok": True, "connected": True, "last_error": None})
        self.assertEqual(identities, (state.world, state.ego, state.camera, state.sensor_actors["lidar"]))
        self.assertEqual((state.connected_at, state.last_map, state.last_maps),
                         (123.0, "Town10HD_Opt", ["Town10HD_Opt"]))
        ns["carla"].Client.assert_not_called()
        ns["ensure_camera"].assert_not_called()
        ns["apply_sensor_configuration"].assert_not_called()
        existing.load_world.assert_not_called(); world.spawn_actor.assert_not_called()
        self.assertEqual(phases, []); self.assertEqual(failures, [])

    def test_concurrent_connects_are_serialized_and_do_not_duplicate_sensors(self):
        ns, state, world, _, _, _, _ = namespace()
        with ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(lambda _: ns["connect"](), range(8)))
        self.assertEqual(result, [True] * 8)
        ns["carla"].Client.assert_not_called()
        ns["ensure_camera"].assert_not_called()
        ns["apply_sensor_configuration"].assert_not_called()
        world.spawn_actor.assert_not_called()

    def test_missing_camera_recovers_once_without_replacing_ego_or_lidar(self):
        ns, state, world, _, _, _, _ = namespace()
        ego, lidar = state.ego, state.sensor_actors["lidar"]
        state.camera = None
        self.assertTrue(ns["connect"]())
        self.assertTrue(ns["connect"]())
        ns["ensure_camera"].assert_called_once_with()
        self.assertIs(state.ego, ego); self.assertIs(state.sensor_actors["lidar"], lidar)
        ns["apply_sensor_configuration"].assert_not_called()
        ns["carla"].Client.assert_not_called()
        world.spawn_actor.assert_not_called()

    def test_dead_camera_recovers_without_treating_connection_as_a_new_scene(self):
        ns, state, world, _, _, _, _ = namespace()
        old = state.camera; old.is_alive = False
        self.assertTrue(ns["connect"]())
        self.assertIsNot(state.camera, old)
        self.assertEqual(state.ego.id, 100); self.assertEqual(state.connected_at, 123.0)
        ns["ensure_camera"].assert_called_once_with()
        ns["apply_sensor_configuration"].assert_not_called()

    def test_initial_connection_uses_current_world_without_loading_default_map(self):
        ns, state, world, _, fresh, _, failures = namespace(connected=False)
        ego, lidar = state.ego, state.sensor_actors["lidar"]
        self.assertTrue(ns["connect"](timeout=7))
        ns["carla"].Client.assert_called_once_with("127.0.0.1", 2000)
        fresh.set_timeout.assert_called_once_with(7)
        self.assertIs(state.world, world); self.assertIs(state.ego, ego)
        self.assertIs(state.sensor_actors["lidar"], lidar)
        self.assertEqual(state.last_map, "Town10HD_Opt")
        fresh.load_world.assert_not_called(); world.spawn_actor.assert_not_called()
        ns["ensure_camera"].assert_called_once_with()
        ns["apply_sensor_configuration"].assert_called_once_with("lidar")
        self.assertEqual(failures, [])

    def test_unhealthy_existing_client_uses_real_reconnect_path_without_scene_reset(self):
        ns, state, world, existing, fresh, _, failures = namespace()
        existing.get_world.side_effect = ConnectionError("server unavailable")
        ego = state.ego
        self.assertTrue(ns["connect"]())
        ns["carla"].Client.assert_called_once()
        self.assertIs(state.client, fresh); self.assertIs(state.world, world); self.assertIs(state.ego, ego)
        fresh.load_world.assert_not_called(); world.spawn_actor.assert_not_called()
        ns["apply_sensor_configuration"].assert_called_once_with("lidar")
        self.assertEqual(failures, [])

    def test_reachable_replaced_world_is_not_mistaken_for_old_healthy_session(self):
        ns, state, _, existing, fresh, _, _ = namespace()
        replacement = World(10)
        existing.get_world.return_value = replacement
        fresh.get_world.return_value = replacement
        self.assertTrue(ns["connect"]())
        ns["carla"].Client.assert_called_once()
        self.assertIs(state.world, replacement)
        fresh.load_world.assert_not_called()
        replacement.spawn_actor.assert_not_called()

    def test_real_reconnect_failure_does_not_claim_connected_or_load_a_map(self):
        ns, state, _, existing, fresh, _, failures = namespace()
        existing.get_world.side_effect = ConnectionError("old connection lost")
        fresh.get_world.side_effect = ConnectionError("new connection lost")
        self.assertFalse(ns["connect"]())
        self.assertIsNone(state.client); self.assertIsNone(state.world)
        self.assertIn("new connection lost", state.last_error)
        fresh.load_world.assert_not_called()
        ns["ensure_camera"].assert_not_called()
        ns["apply_sensor_configuration"].assert_not_called()
        self.assertEqual(failures[0][0], "connect")


if __name__ == "__main__":
    unittest.main()
