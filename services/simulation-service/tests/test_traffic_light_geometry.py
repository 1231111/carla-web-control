"""Pure traffic-light head truth tests. Fixture geometry is never product data."""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infrastructure.carla.traffic_light_geometry import TrafficLightGeometry


def vec(x=0, y=0, z=0):
    return NS(x=x, y=y, z=z)


def transform(x=0, y=0, z=0, yaw=0):
    return NS(location=vec(x, y, z), rotation=NS(pitch=0, yaw=yaw, roll=0))


def box(x, y, z, ex=.2, ey=.1, ez=.6, yaw=0):
    return NS(location=vec(x, y, z), rotation=NS(pitch=0, yaw=yaw, roll=0), extent=vec(ex, ey, ez))


class Light:
    def __init__(self, actor_id=7, pose=None, boxes=None):
        self.id = actor_id
        self.pose = pose or transform(100, 20, .25, 180)
        self.boxes = boxes if boxes is not None else [box(109.3, 20.43, 5.15, yaw=180)]
        self.state = "Red"
        self.box_reads = 0
        self.fail = False

    def get_transform(self):
        return self.pose

    def get_state(self):
        return self.state

    def get_light_boxes(self):
        self.box_reads += 1
        if self.fail:
            raise RuntimeError("streaming unavailable")
        return self.boxes


class Actors(list):
    def filter(self, pattern):
        assert pattern == "traffic.traffic_light*"
        return self


class World:
    def __init__(self, *actors, world_id=1):
        self.actors = Actors(actors)
        self.id = world_id

    def get_actors(self):
        return self.actors


class TestTrafficLightGeometry(unittest.TestCase):
    def setUp(self):
        self.geometry = TrafficLightGeometry()

    def test_world_box_does_not_receive_actor_transform_twice_and_uses_relative_height(self):
        actor = Light()
        result = self.geometry.snapshot(World(actor), transform(99.3, 10.43, 1.15, 90))
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0]["fwd"], result[0]["right"], result[0]["up"]), (10, -10, 4))
        self.assertEqual(result[0]["position_source"], "carla_light_box")
        self.assertEqual(result[0]["world_location"], {"x": 109.3, "y": 20.43, "z": 5.15})
        self.assertEqual(result[0]["size"], {"length": .4, "width": .2, "height": 1.2})
        self.assertEqual(result[0]["yaw"], 90)

    def test_multiple_real_heads_share_live_state_but_not_a_guessed_pole_position(self):
        actor = Light(boxes=[box(1, 20, 5), box(5, 20, 5), box(10, 20, 4)])
        rows = self.geometry.snapshot(World(actor), transform())
        self.assertEqual(len(rows), 3)
        self.assertEqual({row["id"] for row in rows}, {"7:0", "7:1", "7:2"})
        self.assertEqual({row["up"] for row in rows}, {4, 5})
        self.assertEqual({row["color"] for row in rows}, {"red"})

    def test_geometry_is_cached_but_current_color_is_read_for_every_snapshot(self):
        actor = Light(); world = World(actor)
        first = self.geometry.snapshot(world, transform())
        actor.state = "Yellow"
        second = self.geometry.snapshot(world, transform())
        self.assertEqual(actor.box_reads, 1)
        self.assertEqual(first[0]["color"], "red")
        self.assertEqual(second[0]["color"], "yellow")
        actor.state = "Green"
        self.assertEqual(self.geometry.snapshot(world, transform())[0]["color"], "green")

    def test_world_or_actor_pose_change_invalidates_cached_static_geometry(self):
        actor = Light(); world = World(actor)
        self.geometry.snapshot(world, transform())
        world.id = 2; self.geometry.snapshot(world, transform())
        actor.pose = transform(101, 20, .25, 180)
        self.geometry.snapshot(world, transform())
        self.assertEqual(actor.box_reads, 3)

    def test_unavailable_capability_is_explicit_origin_without_invented_size(self):
        actor = Light(); actor.get_light_boxes = None
        result = self.geometry.snapshot(World(actor), transform(0, 0, .1))[0]
        self.assertEqual(result["id"], "7:origin")
        self.assertEqual(result["position_source"], "actor_origin")
        self.assertEqual(result["up"], .15)
        self.assertIsNone(result["size"])

    def test_rpc_failure_can_recover_on_the_next_request(self):
        actor = Light(); actor.fail = True; world = World(actor)
        self.assertEqual(self.geometry.snapshot(world, transform())[0]["position_source"], "actor_origin")
        actor.fail = False
        self.assertEqual(self.geometry.snapshot(world, transform())[0]["position_source"], "carla_light_box")
        self.assertEqual(actor.box_reads, 2)

    def test_range_is_checked_at_head_not_pole_and_invalid_box_is_ignored(self):
        actor = Light(pose=transform(200, 0), boxes=[box(10, 1, 5), box(1000, 0, 5), box(math.nan, 0, 5)])
        result = self.geometry.snapshot(World(actor), transform(), max_ahead=80, max_lateral=60)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["fwd"], 10)

    def test_unknown_state_is_off_and_invalid_ego_does_not_fabricate_origin(self):
        actor = Light(); actor.state = "Off"
        self.assertEqual(self.geometry.snapshot(World(actor), transform())[0]["color"], "off")
        self.assertEqual(self.geometry.snapshot(World(actor), transform(math.nan)), [])

    def test_one_malformed_box_does_not_discard_other_real_heads(self):
        actor = Light(boxes=[NS(), box(10, 1, 5)])
        rows = self.geometry.snapshot(World(actor), transform())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "7:1")
        self.assertEqual(rows[0]["position_source"], "carla_light_box")


if __name__ == "__main__":
    unittest.main()
