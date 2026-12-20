"""LiDAR mounting/source regression checks with isolated CARLA fakes.

Only actual function definitions are loaded from bootstrap: importing that
module starts a worker and writes persistent state, which these tests avoid.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from pathlib import Path
import struct
import time
import threading
from types import SimpleNamespace
import unittest
from functools import wraps
import inspect

from backend.application.runtime.mutation_gate import MutationGate

from backend.test_lidar_payload import load_lidar_functions


def load_functions(path, names, namespace):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    # Exercise the actual gate wrapper; app route registration remains absent.
    namespace.setdefault("mutation_gate", MutationGate(lambda: None))
    if path.name == "task_controller.py":
        nodes.insert(0, next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_world_mutation"))
        namespace.update(wraps=wraps, inspect=inspect)
        dependency = namespace["require_task_controller_dependencies"]()
        dependency.mutation_gate = namespace["mutation_gate"]
    for node in nodes:
        node.decorator_list = [item for item in node.decorator_list
            if not (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
                    and isinstance(item.func.value, ast.Name) and item.func.value.id == "app")]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), namespace)


FRAME = SimpleNamespace(raw_data=struct.pack("<4f", 12, 3, -2.4, 0.75), timestamp=2.0)
# CARLA 1.0 每个世界 tick 只投一片。只有一片无法覆盖整圈，所以要跨过两个旋转
# 窗口才会按现有覆盖兜底发布；这两帧分别落在第 1、第 2 个窗口边界上。
CLOSE_REVOLUTION = (SimpleNamespace(raw_data=b"", timestamp=2.1),
                    SimpleNamespace(raw_data=b"", timestamp=2.2))


class FakeSensor:
    def __init__(self, actor_id, parent):
        self.id = actor_id
        self.type_id = "sensor.lidar.ray_cast"
        self.parent = parent
        self.destroyed = False
        self.callback = None

    def listen(self, callback):
        self.callback = callback
        callback(FRAME)  # Immediate delivery exercises registration order.

    def destroy(self):
        self.destroyed = True


class FakeWorld:
    def __init__(self):
        self.spawned = []

    def get_blueprint_library(self):
        return SimpleNamespace(find=lambda _name: object())

    def spawn_actor(self, blueprint, transform, attach_to=None):
        sensor = FakeSensor(100 + len(self.spawned), attach_to)
        self.spawned.append(sensor)
        return sensor


class LidarMountingTests(unittest.TestCase):
    def setUp(self):
        self.ns, self.failures = load_lidar_functions()
        self.state = self.ns["state"]
        self.state.actors = []
        self.state.sensors = {
            "camera": {"sensor_type": "camera", "enabled": True},
            "lidar": {"sensor_type": "lidar", "enabled": True, "channels": 64,
                      "range": 120, "points_per_second": 224000, "fps": 12,
                      "noise": 0.03, "dropout": 0.1, "fault": "none"},
            "radar": {"sensor_type": "radar", "enabled": False},
        }
        self.state.last_error = None
        self.world = FakeWorld()
        self.configured = []
        self.ns.update({
            "ensure_world": lambda: self.world, "carla": object(),
            "sensor_blueprint_id": lambda sensor_type: "sensor." + sensor_type,
            "sensor_mount_transform": lambda _sensor_type: object(),
            "configure_sensor_blueprint": lambda _bp, sensor_type, config:
                self.configured.append((sensor_type, deepcopy(config))),
            "spawn_camera": lambda **_kwargs: self.fail("mount helper must not rebuild camera"),
        })
        load_functions((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py"), {
            "apply_sensor_configuration", "reattach_runtime_sensors",
            "cleanup_actor", "cleanup_sensor_actor", "cleanup_sensor_actors",
        }, self.ns)

    def test_connect_before_ego_defers_lidar_and_clears_previous_cache(self):
        self.ns["lidar_callback"](FRAME, 20, 10, 1)
        for frame in CLOSE_REVOLUTION:
            self.ns["lidar_callback"](frame, 20, 10, 1)
        self.assertTrue(self.ns["lidar_points"]()["ok"])
        self.state.ego = None
        result = self.ns["apply_sensor_configuration"]("lidar")
        self.assertTrue(result["pending"])
        self.assertEqual(self.world.spawned, [])
        self.assertIsNone(self.state.lidar_source)
        self.assertEqual(self.state.lidar_points, [])

    def test_reattach_preserves_entire_config_skips_camera_and_disabled_sensor(self):
        previous_config = deepcopy(self.state.sensors)
        self.ns["reattach_runtime_sensors"]()
        self.assertEqual(len(self.world.spawned), 1)
        current = self.world.spawned[0]
        self.assertIs(current.parent, self.state.ego)
        self.assertEqual(self.configured, [("lidar", previous_config["lidar"])])
        self.assertEqual(self.state.sensors, previous_config)
        for frame in CLOSE_REVOLUTION:
            current.callback(frame)
        result = self.ns["lidar_points"]()
        self.assertEqual(result["metadata"]["sensor_id"], current.id)
        self.assertEqual(result["metadata"]["parent_actor_id"], self.state.ego.id)
        self.assertEqual(result["points"], [[12, 3, -2.4]])

    def test_replacement_destroys_old_sensor_and_rejects_late_callback(self):
        self.ns["reattach_runtime_sensors"]()
        old = self.world.spawned[-1]
        self.state.ego = SimpleNamespace(id=11)
        self.ns["reattach_runtime_sensors"]()
        current = self.world.spawned[-1]
        self.assertTrue(old.destroyed)
        self.assertFalse(current.destroyed)
        self.assertEqual(sum(not sensor.destroyed for sensor in self.world.spawned), 1)
        before = deepcopy(self.ns["lidar_points"]())
        old.callback(SimpleNamespace(raw_data=struct.pack("<4f", 999, 999, 999, 1)))
        self.assertEqual(self.ns["lidar_points"](), before)
        self.assertEqual(before["metadata"]["parent_actor_id"], 11)

    def test_unset_or_changed_ego_rejects_callback_and_none_does_not_rebuild(self):
        self.ns["reattach_runtime_sensors"]()
        current = self.world.spawned[-1]
        previous_frame = self.state.lidar_frame
        self.state.ego = SimpleNamespace(id=999)
        current.callback(FRAME)
        self.assertEqual(self.state.lidar_frame, previous_frame)
        self.assertFalse(self.ns["lidar_points"]()["ok"])
        self.assertEqual(self.ns["lidar_points"]()["points"], [])
        self.state.ego = None
        self.ns["reattach_runtime_sensors"]()
        self.assertEqual(len(self.world.spawned), 1)
        current.callback(FRAME)
        self.assertEqual(self.state.lidar_frame, previous_frame)

    def test_replacement_during_decode_cannot_publish_old_frame(self):
        decode = self.ns["decode_lidar_frame"]

        def replace_during_decode(raw):
            result = decode(raw)
            self.ns["invalidate_lidar_source"]()
            return result

        self.ns["decode_lidar_frame"] = replace_during_decode
        self.ns["lidar_callback"](FRAME, 20, 10, 1)
        self.assertEqual(self.state.lidar_points, [])
        self.assertEqual(self.state.lidar_frame, 0)

    def test_cleanup_suite_invalidates_source_before_old_callback(self):
        self.ns["reattach_runtime_sensors"]()
        current = self.world.spawned[-1]
        self.ns["cleanup_sensor_actors"]()
        self.assertTrue(current.destroyed)
        self.assertEqual(self.state.sensor_actors, {})
        self.assertIsNone(self.state.lidar_source)
        current.callback(FRAME)
        self.assertEqual(self.state.lidar_points, [])


class SpawnEntryWiringTests(unittest.TestCase):
    def test_conditional_spawn_rejects_wrong_world_existing_ego_and_concurrent_mutations(self):
        from fastapi import HTTPException
        from backend.application.runtime.mutation_gate import MutationDenied

        entered, release = threading.Event(), threading.Event()
        actors = []
        current = SimpleNamespace(ego=None, autopilot=None)
        world = SimpleNamespace(id=123, get_actors=lambda: SimpleNamespace(filter=lambda _: actors))
        deps = SimpleNamespace(current_world=lambda: world, get_ego_vehicle=lambda: current.ego,
            set_ego_vehicle=lambda ego: setattr(current, "ego", ego),
            set_autopilot_enabled=lambda enabled: setattr(current, "autopilot", enabled),
            append_actor=actors.append, attach_ego_collision_sensor=lambda: True, reattach_runtime_sensors=lambda: None,
            spawn_camera=lambda attached: attached, set_last_error=lambda _: None, record_event=lambda *_: None,
            checkpoint_session=lambda: None)
        blueprint = SimpleNamespace(id="vehicle.tesla.model3", set_attribute=lambda *_: None)
        def spawn(bp, point):
            entered.set()
            if not release.wait(3):
                raise TimeoutError("test did not release native operation")
            return SimpleNamespace(id=42, type_id=bp.id)
        world.try_spawn_actor = spawn
        ns = {"router": SimpleNamespace(post=lambda _: lambda fn: fn), "SpawnInEmptyWorldRequest": SimpleNamespace,
              "SpawnEgoVehicleRequest": SimpleNamespace, "HTTPException": HTTPException,
              "require_task_controller_dependencies": lambda: deps,
              "_receipt_lock": threading.Lock(), "_receipts": {}, "_publish": lambda _: None,
              "_empty_world": lambda *_: ({"connectedAt": 100}, blueprint, [1]),
              "_read_spawn": lambda deps, world, before, ego, model: ({"id": ego.id}, {})}
        load_functions(Path(__file__).resolve().parents[1] / "services/simulation-service/interfaces/http/task_controller.py",
                       {"spawn_in_empty_world", "_spawn_transaction"}, ns)
        create = ns["spawn_in_empty_world"]
        request = SimpleNamespace(expected_world_id="123", operation_id="op")
        with self.assertRaises(HTTPException):
            create(SimpleNamespace(expected_world_id="456"))
        actors.append(SimpleNamespace(attributes={"role_name": "hero"}))
        with self.assertRaises(HTTPException):
            create(request)
        actors.clear()
        result = []
        def begin():
            receipt = create(request)
            result.append({"ok": receipt["ok"], "ego": receipt["ego"], "autopilot": current.autopilot})
        worker = threading.Thread(target=begin)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaises(MutationDenied):
                create(request)
            with self.assertRaises(MutationDenied), deps.mutation_gate.legacy():
                pass
        finally:
            release.set()
            worker.join(5)
        self.assertEqual(result, [{"ok": True, "ego": {"id": 42}, "autopilot": False}])
        with self.assertRaises(HTTPException):
            create(request)

    def test_modular_spawn_reattaches_after_set_ego_before_camera(self):
        events = []
        ego = SimpleNamespace(id=700)
        current = SimpleNamespace(ego=None)
        blueprint = SimpleNamespace(id="vehicle.tesla.model3", has_attribute=lambda _key: False)
        world = SimpleNamespace(
            get_blueprint_library=lambda: SimpleNamespace(filter=lambda _value: [blueprint]),
            get_map=lambda: SimpleNamespace(get_spawn_points=lambda: [object()]),
            try_spawn_actor=lambda _bp, _pose: ego,
        )

        def set_ego(value):
            current.ego = value
            events.append("ego" if value else "clear")

        def reattach():
            self.assertIs(current.ego, ego)
            events.append("sensors")

        deps = SimpleNamespace(
            ensure_world=lambda: world, get_carla_module=lambda: object(),
            get_ego_vehicle=lambda: current.ego, cleanup_actor=lambda _actor: None,
            set_ego_vehicle=set_ego, set_autopilot_enabled=lambda _enabled: None,
            append_actor=lambda _actor: None, attach_ego_collision_sensor=lambda: events.append("collision"),
            reattach_runtime_sensors=reattach, spawn_camera=lambda _attached: events.append("camera"),
            set_last_error=lambda _message: None, build_actor_snapshot=lambda actor: {"id": actor.id},
        )
        ns = {
            "router": SimpleNamespace(post=lambda _path: lambda function: function),
            "SpawnEgoVehicleRequest": SimpleNamespace,
            "require_task_controller_dependencies": lambda: deps, "time": time,
            "require_settled_spawn": lambda _world: None,
        }
        load_functions(Path(__file__).resolve().parents[1] / "services/simulation-service/interfaces/http/task_controller.py", {"spawn_ego_vehicle"}, ns)
        result = ns["spawn_ego_vehicle"](SimpleNamespace(blueprint_filter="vehicle.tesla.model3", autopilot=False))
        self.assertTrue(result["ok"])
        self.assertEqual(events, ["clear", "ego", "collision", "sensors", "camera"])

    def test_legacy_spawn_reattaches_after_set_ego_before_camera(self):
        events = []
        ego = SimpleNamespace(id=701)
        state = SimpleNamespace(ego=None, actors=[], last_error=None)
        blueprint = SimpleNamespace(id="vehicle.tesla.model3", has_attribute=lambda _key: False)
        world = SimpleNamespace(
            get_blueprint_library=lambda: SimpleNamespace(filter=lambda _value: [blueprint]),
            get_map=lambda: SimpleNamespace(get_spawn_points=lambda: [object()]),
            try_spawn_actor=lambda _bp, _pose: ego,
        )

        def reattach():
            self.assertIs(state.ego, ego)
            events.append("sensors")

        ns = {
            "app": SimpleNamespace(post=lambda _path: lambda function: function),
            "LegacySpawnEgoVehicleRequest": SimpleNamespace, "state": state, "carla": object(),
            "task_controller": SimpleNamespace(require_settled_spawn=lambda _world: None),
            "ensure_world": lambda: world, "cleanup_actor": lambda _actor: None,
            "_pick_best_spawn_point": lambda _world, _poses: object(),
            "attach_ego_collision_sensor": lambda: events.append("collision"),
            "reattach_runtime_sensors": reattach,
            "spawn_camera": lambda **_kwargs: events.append("camera"),
            "actor_snapshot": lambda actor: {"id": actor.id},
        }
        load_functions((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py"), {"spawn_vehicle"}, ns)
        result = ns["spawn_vehicle"](SimpleNamespace(blueprint_filter="vehicle.tesla.model3", autopilot=False))
        self.assertTrue(result["ok"])
        self.assertEqual(events, ["collision", "sensors", "camera"])


if __name__ == "__main__":
    unittest.main()
