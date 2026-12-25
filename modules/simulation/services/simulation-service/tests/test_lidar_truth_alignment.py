"""Truth alignment functions loaded in isolation, without bootstrap startup.

No background worker, CARLA connection, files, world tick or Actor writes.
"""
from __future__ import annotations

import ast
import math
from pathlib import Path
import sys
import threading
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from application.runtime.vehicle_geometry import GeometryReadbackCache
from infrastructure.carla.camera_geometry import CameraGeometry, relative_camera_mount


def vec(x=0, y=0, z=0):
    return NS(x=x, y=y, z=z)


def pose(x=0, y=0, z=0, pitch=0, yaw=0, roll=0):
    return NS(location=vec(x, y, z), rotation=NS(pitch=pitch, yaw=yaw, roll=roll))


def load_functions(namespace):
    root = Path(__file__).resolve().parents[1]
    path = root / "bootstrap.py"
    trees = [ast.parse((root / "infrastructure/carla/snapshots.py").read_text(encoding="utf-8-sig")),
             ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))]
    tree = ast.Module(body=[node for t in trees for node in t.body], type_ignores=[])
    names = {"actor_snapshot", "truth_frame_snapshot", "truth_frame_metadata", "truth_actor_snapshot",
             "camera_geometry_snapshot", "actor_box_geometry", "actor_box_size", "detection_snapshot",
             "status_snapshot", "realtime_status_snapshot", "lidar_road_geometry", "safety_status",
             "manual_collision_takeover_allowed"}
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    for node in nodes:
        node.decorator_list = []
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


class Actor:
    def __init__(self, actor_id, type_id, transform=None, box_center=None, extents=None):
        self.id = actor_id; self.type_id = type_id
        self.transform = transform or pose(900, 900, 900)
        self.box = NS(location=box_center or vec(0, 0, .9), rotation=NS(pitch=0, yaw=0, roll=0), extent=extents or vec(.3, .3, .9))
        self.transform_reads = 0; self.box_reads = 0; self.velocity_reads = 0

    def get_transform(self):
        self.transform_reads += 1
        return self.transform

    def get_velocity(self):
        self.velocity_reads += 1
        return vec(9, 9, 9)

    @property
    def bounding_box(self):
        self.box_reads += 1
        return self.box


class ActorFrame:
    def __init__(self, transform):
        self.transform = transform

    def get_transform(self):
        return self.transform

    def get_velocity(self):
        return vec(1, 0, 0)


class WorldFrame:
    def __init__(self, actors):
        self.actors = actors; self.frame = 123; self.timestamp = NS(elapsed_seconds=4.5)

    def find(self, actor_id):
        return self.actors.get(actor_id)


class World:
    id = 77
    def __init__(self, actors, frame):
        self.actors = actors; self.frame = frame; self.snapshot_reads = 0

    def get_snapshot(self):
        self.snapshot_reads += 1
        return self.frame

    def get_actors(self):
        return self.actors

    def get_map(self):
        return NS(get_crosswalks=lambda: ["real world crossing"])


def namespace():
    ego = Actor(1, "vehicle.test")
    pedestrian = Actor(2, "walker.pedestrian.test", box_center=vec(0, 0, .9))
    frame = WorldFrame({1: ActorFrame(pose(10, 20, 2, yaw=90)),
                        2: ActorFrame(pose(15, 25, 2))})
    world = World([ego, pedestrian], frame)
    state = NS(world=world, client=None, ego=ego, camera=None, camera_anchor=None,
               last_error=None, last_map="Town10HD_Opt", last_maps=["Town10HD_Opt"],
               frame_lock=threading.Lock(), has_frame=True, last_frame=b"test", connected_at=1,
               traffic_manager_port=8100, autopilot_enabled=False, phase="running", phase_detail="",
               operation=None, ai_loop={}, emergency_stop_active=False, emergency_stop_reason="",
               stream_config={"width": 1280, "height": 720, "fov": 86}, encoded_fps=20, h264_codec="")
    failures = []
    ns = {"__name__": "isolated_lidar_truth_test", "Any": object, "math": math, "state": state,
          "_geometry_readback": GeometryReadbackCache(),
          "COLLISION_STOP_PREFIX": "安全停车：被测车辆发生碰撞，目标=",
          "_ACTOR_BOX_CACHE": {}, "_ACTOR_SIZE_LOCK": threading.Lock(), "_camera_geometry": CameraGeometry(),
          "CARLA_HOST": "localhost", "CARLA_PORT": 2000, "CARLA_ROOT": Path("unused"), "carla": object(),
          "runtime_status": lambda: {"running": True, "rpc_port_open": True},
          "clear_runtime_session": lambda: failures.append("unexpected clear"),
          "operation_queue_snapshot": lambda: {}, "platform_snapshot": lambda: {},
          "log_backend_exception": lambda tag, error: failures.append((tag, str(error)))}
    return load_functions(ns), ego, pedestrian, world, failures


class TruthAlignmentTests(unittest.TestCase):
    def test_signal_state_is_live_metadata_while_local_box_remains_cached(self):
        ns, _, actor, world, _ = namespace()
        actor.type_id = "traffic.traffic_light"
        lamp = NS(value="Red")
        actor.get_state = lambda: lamp.value
        first = ns["realtime_status_snapshot"]()["actors"][0]
        lamp.value = "Green"
        second = ns["realtime_status_snapshot"]()["actors"][0]
        self.assertEqual((first["traffic_light_state"], second["traffic_light_state"]), ("Red", "Green"))
        self.assertEqual(actor.box_reads, 1)

    def test_road_frame_missing_ego_cannot_mix_in_a_later_rpc_pose(self):
        ns, ego, _, world, _ = namespace()
        world.frame.actors.pop(ego.id)
        result = ns["lidar_road_geometry"]()
        self.assertFalse(result["ok"])
        self.assertEqual(result["surfaces"], [])
        self.assertEqual(ego.transform_reads, 0)

    def test_status_and_realtime_share_one_frame_for_ego_actor_and_metadata(self):
        for name in ("status_snapshot", "realtime_status_snapshot"):
            with self.subTest(function=name):
                ns, ego, pedestrian, world, failures = namespace()
                result = ns[name](False) if name == "status_snapshot" else ns[name]()
                self.assertEqual(world.snapshot_reads, 1)
                self.assertEqual(result["ego"]["location"], {"x": 10, "y": 20, "z": 2})
                self.assertIsNone(result["ego"]["geometry"])  # This fixture has no physics readback.
                self.assertEqual(result["actors"][0]["location"], {"x": 15, "y": 25, "z": 2})
                self.assertEqual((result["frame_id"], result["simulation_time"]), (123, 4.5))
                self.assertEqual(ego.transform_reads + pedestrian.transform_reads, 0)
                self.assertEqual(ego.velocity_reads + pedestrian.velocity_reads, 0)
                self.assertIsNone(result["camera_geometry"])
                self.assertEqual(failures, [])

    def test_available_frame_missing_actor_does_not_mix_live_rpc_into_same_response(self):
        ns, ego, pedestrian, world, _ = namespace()
        world.frame.actors.pop(2)
        result = ns["realtime_status_snapshot"]()
        self.assertEqual(result["actors"], [])
        self.assertEqual(pedestrian.transform_reads, 0)
        world.frame.actors.pop(1)
        result = ns["realtime_status_snapshot"]()
        self.assertIsNone(result["ego"])
        self.assertEqual(result["actors"], [])
        self.assertEqual(ego.transform_reads, 0)

    def test_local_boxes_keep_center_rotation_extent_and_do_not_rpc_every_frame(self):
        ns, _, pedestrian, world, _ = namespace()
        pedestrian.box.rotation.yaw = 12
        first = ns["realtime_status_snapshot"]()["actors"][0]
        second = ns["realtime_status_snapshot"]()["actors"][0]
        self.assertEqual(first["bounding_box"], {"location": {"x": 0, "y": 0, "z": .9},
             "rotation": {"pitch": 0, "yaw": 12, "roll": 0}, "extent": {"x": .3, "y": .3, "z": .9}})
        self.assertEqual(first["size"], {"length": .6, "width": .6, "height": 1.8})
        self.assertEqual(second["bounding_box"], first["bounding_box"])
        self.assertEqual(pedestrian.box_reads, 1)
        world.id = 78; ns["realtime_status_snapshot"]()
        self.assertEqual(pedestrian.box_reads, 2)

    def test_road_geometry_anchor_is_the_same_captured_ego_and_uses_real_light_heads(self):
        ns, ego, _, world, failures = namespace()
        captures = []
        geometry = NS(snapshot=lambda *args, **kwargs: captures.append((args, kwargs)) or {"map": "Town10HD_Opt"})
        lights = NS(snapshot=lambda received_world, received_pose: captures.append((received_world, received_pose)) or [{"id": "4:1", "up": 5.1}])
        ns.update({"_road_map_cache": geometry, "_traffic_light_geometry": lights})
        result = ns["lidar_road_geometry"]()
        self.assertTrue(result["ok"])
        self.assertEqual(captures[0][0], (world, 10, 20, 90))
        self.assertIs(captures[1][0], world)
        self.assertIs(captures[1][1], world.frame.actors[1].transform)
        self.assertEqual(result["ego"]["location"], {"x": 10, "y": 20, "z": 2})
        self.assertEqual(result["traffic_lights"], [{"id": "4:1", "up": 5.1}])
        self.assertEqual(result["frame_id"], 123)
        self.assertEqual(ego.transform_reads, 0)
        self.assertEqual(failures, [])

    def test_source_replaced_while_projecting_road_discards_snapshot(self):
        ns, _, _, world, _ = namespace()
        def replace_world(*_):
            ns["state"].world = None
            return {"surfaces": ["old"]}
        ns["_road_map_cache"] = NS(snapshot=replace_world)
        ns["_traffic_light_geometry"] = NS(snapshot=lambda *_: [])
        result = ns["lidar_road_geometry"]()
        self.assertFalse(result["ok"])
        self.assertEqual(result["surfaces"], [])

    def test_box_centers_are_cached_per_actor_not_type(self):
        ns, _, pedestrian, world, _ = namespace()
        other = Actor(3, pedestrian.type_id, box_center=vec(1, 2, 3))
        world.actors.append(other); world.frame.actors[3] = ActorFrame(pose(12, 22, 2))
        actors = ns["realtime_status_snapshot"]()["actors"]
        self.assertEqual([a["bounding_box"]["location"]["z"] for a in actors], [.9, 3])


class CameraGeometryTests(unittest.TestCase):
    def test_existing_camera_uses_actual_intrinsics_and_caches_recovered_mount(self):
        ego = Actor(1, "vehicle.test", pose(10, 20, 2, yaw=90))
        camera = Actor(2, "sensor.camera.rgb", pose(10, 13.5, 4.8, pitch=-14, yaw=90))
        camera.parent = ego; camera.attributes = {"image_size_x": "2560", "image_size_y": "1440", "fov": "90"}
        geometry = CameraGeometry()
        profile = geometry.profile(camera, ego, 77)
        self.assertEqual((profile["width"], profile["height"], profile["fov"]), (2560, 1440, 90))
        for key, expected in (("x", -6.5), ("y", 0), ("z", 2.8)):
            self.assertAlmostEqual(profile["mount"]["location"][key], expected)
        self.assertAlmostEqual(profile["mount"]["rotation"]["pitch"], -14)
        geometry.profile(camera, ego, 77)
        self.assertEqual((camera.transform_reads, ego.transform_reads), (1, 1))

    def test_registered_spawn_mount_does_not_read_live_transforms(self):
        ego = Actor(1, "vehicle.test"); camera = Actor(2, "sensor.camera.rgb")
        camera.parent = ego; camera.attributes = {"image_size_x": "1280", "image_size_y": "720", "fov": "86"}
        geometry = CameraGeometry(); geometry.register_mount(camera, ego, pose(-6.5, 0, 2.8, pitch=-14), 77)
        result = geometry.profile(camera, ego, 77)
        self.assertEqual(result["mount_source"], "spawn_actor_mount")
        self.assertEqual(camera.transform_reads + ego.transform_reads, 0)

    def test_wrong_parent_or_missing_intrinsics_returns_null_without_guessed_defaults(self):
        ego = Actor(1, "vehicle.test"); camera = Actor(2, "sensor.camera.rgb")
        camera.parent = NS(id=9); camera.attributes = {}
        geometry = CameraGeometry()
        self.assertIsNone(geometry.profile(camera, ego, 77))
        camera.parent = ego
        self.assertIsNone(geometry.profile(camera, ego, 77))

    def test_full_pitch_roll_rotation_composition_recovers_mount(self):
        # A camera with the same full world orientation as ego has identity
        # relative rotation, including nonzero pitch and roll.
        ego = pose(1, 2, 3, pitch=17, yaw=123, roll=-21)
        result = relative_camera_mount(pose(1, 2, 3, pitch=17, yaw=123, roll=-21), ego)
        for value in result["rotation"].values():
            self.assertAlmostEqual(value, 0)
        self.assertEqual(result["location"], {"x": 0, "y": 0, "z": 0})


if __name__ == "__main__":
    unittest.main()
