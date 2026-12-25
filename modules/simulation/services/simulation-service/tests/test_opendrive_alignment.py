"""OpenDRIVE/CARLA alignment regression fixtures; no live engine or app import."""
from __future__ import annotations

import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infrastructure.carla.opendrive_geometry import OpenDriveGeometry, RoadMapCache


XODR = """<OpenDRIVE><road id="1" junction="-1" length="30">
 <planView><geometry s="0" x="100" y="100" hdg="0" length="30"><line/></geometry></planView>
 <lanes><laneSection s="0"><center><lane id="0" type="none">
  <roadMark sOffset="0" type="solid" color="yellow" width="0.15"/>
 </lane></center><right><lane id="-1" type="driving">
  <width sOffset="0" a="3.5" b="0" c="0" d="0"/>
  <roadMark sOffset="0" type="solid" color="white" width="0.15"/>
 </lane></right></laneSection></lanes>
 <objects><object id="5" type="crosswalk" s="10" t="0" hdg="0">
  <outline><cornerLocal u="-1.5" v="-8"/><cornerLocal u="1.5" v="-8"/>
   <cornerLocal u="1.5" v="8"/><cornerLocal u="-1.5" v="8"/></outline>
 </object></objects>
</road></OpenDRIVE>"""


def ring(points):
    return [SimpleNamespace(x=x, y=y) for x, y in [*points, points[0]]]


class RoadMapCacheTests(unittest.TestCase):
    def test_parked_and_moving_vehicles_share_only_static_world_geometry(self):
        native = SimpleNamespace(name="TestMap", to_opendrive=Mock(return_value=XODR),
                                 get_crosswalks=Mock(return_value=[]))
        world = SimpleNamespace(id=1, get_map=Mock(return_value=native))
        cache = RoadMapCache()
        first = cache.snapshot(world, 100, -98.25, 0)
        first["frame_id"] = 12
        parked = cache.snapshot(world, 100, -98.25, 0)
        self.assertNotIn("frame_id", parked)
        self.assertIs(parked["surfaces"], first["surfaces"])
        moved = cache.snapshot(world, 103, -98.25, 17)
        oracle = OpenDriveGeometry(XODR, "TestMap").snapshot(103, -98.25, 17,
                    max_ahead=90, max_behind=45, max_lateral=60, crosswalk_world_points=[])
        self.assertEqual(moved, oracle)
        self.assertNotEqual(moved["markings"], first["markings"])
        world.get_map.assert_called_once()
        native.get_crosswalks.assert_called_once()
        native.to_opendrive.assert_called_once()
        # Same name, new world and different map contents.
        world.id = 2
        native.to_opendrive.return_value = XODR.replace('a="3.5"', 'a="7.0"')
        changed = cache.snapshot(world, 103, -98.25, 17)
        self.assertNotEqual(changed["surfaces"], moved["surfaces"])
        self.assertEqual(world.get_map.call_count, 2)
        replaced = SimpleNamespace(id=2, get_map=Mock(return_value=native))
        self.assertEqual(cache.snapshot(replaced, 103, -98.25, 17), changed)
        replaced.get_map.assert_called_once()

    def test_crosswalk_query_failure_is_retried_even_when_parked(self):
        native = SimpleNamespace(name="TestMap", to_opendrive=lambda: XODR,
                                 get_crosswalks=Mock(side_effect=[RuntimeError("busy"), []]))
        world = SimpleNamespace(id=1, get_map=lambda: native)
        cache = RoadMapCache()
        self.assertTrue(cache.snapshot(world, 100, -98.25, 0)["crosswalks"])
        self.assertEqual(cache.snapshot(world, 100, -98.25, 0)["crosswalks"], [])
        self.assertEqual(cache.snapshot(world, 100, -98.25, 0)["crosswalks"], [])
        self.assertEqual(native.get_crosswalks.call_count, 2)


class OpenDriveCoordinateTests(unittest.TestCase):
    def setUp(self):
        self.geometry = OpenDriveGeometry(XODR, "AlignmentFixture")

    def test_carla_negative_y_selects_positive_y_opendrive_road(self):
        # XODR right lane centre (100,98.25) is CARLA (100,-98.25).
        data = self.geometry.snapshot(100, -98.25, 0, max_ahead=35, max_behind=2, max_lateral=5)
        self.assertEqual(len(data["surfaces"]), 1)
        surface = data["surfaces"][0]
        self.assertEqual(surface["left"][0], [0, -1.75])
        self.assertEqual(surface["right"][0], [0, 1.75])
        self.assertEqual(surface["left"][-1], [30, -1.75])
        self.assertEqual(surface["right"][-1], [30, 1.75])
        self.assertEqual([mark["points"][0] for mark in data["markings"]], [[0, -1.75], [0, 1.75]])

    def test_opposite_side_carla_ego_does_not_select_mirrored_road(self):
        data = self.geometry.snapshot(100, 98.25, 0, max_ahead=35, max_behind=2, max_lateral=5)
        self.assertEqual(data["surfaces"], [])
        self.assertEqual(data["markings"], [])
        self.assertEqual(data["crosswalks"], [])

    def test_three_right_lanes_keep_full_10_5m_surface_width(self):
        extra_lanes = """<lane id="-2" type="driving"><width sOffset="0" a="3.5"/></lane>
          <lane id="-3" type="driving"><width sOffset="0" a="3.5"/></lane>"""
        geometry = OpenDriveGeometry(XODR.replace("</right>", extra_lanes + "</right>"), "ThreeLaneFixture")
        surface = geometry.snapshot(100, -98.25, 0)["surfaces"][0]
        self.assertEqual(surface["left"][0], [0, -1.75])
        self.assertEqual(surface["right"][0], [0, 8.75])
        self.assertEqual(surface["right"][0][1] - surface["left"][0][1], 10.5)

    def test_carla_yaw_rotation_is_applied_after_coordinate_conversion(self):
        data = self.geometry.snapshot(100, -98.25, 90, max_ahead=35, max_behind=35, max_lateral=35)
        surface = data["surfaces"][0]
        self.assertEqual(surface["left"][0], [-1.75, 0])
        self.assertEqual(surface["right"][0], [1.75, 0])
        self.assertEqual(surface["left"][-1], [-1.75, -30])

    def test_opendrive_crosswalk_fallback_uses_the_same_y_conversion(self):
        data = self.geometry.snapshot(100, -98.25, 0, max_ahead=35, max_behind=2, max_lateral=10)
        polygon = data["crosswalks"][0]["polygon"]
        self.assertEqual(polygon, [[8.5, 6.25], [11.5, 6.25], [11.5, -9.75], [8.5, -9.75]])

    def test_native_turn_objects_follow_ego_axis_and_keep_left_and_right(self):
        objects = '''<object id="101" name="Stencil_ArrowType4L" type="-1" s="10" t="1.75" hdg="3.141592653589793" length="2.5" width="1.9"/>
          <object id="102" name="Stencil_ArrowType4R" type="-1" s="14" t="-1.75" hdg="0" length="2.5" width="1.9"/>
          <object id="103" name="Stencil_ArrowUnknown" type="-1" s="14" t="-1.75" hdg="0" length="2.5" width="1.9"/>
          <object id="104" name="Stencil_ArrowType4R" type="-1" s="14" t="nan" hdg="0" length="2.5" width="1.9"/>'''
        geometry = OpenDriveGeometry(XODR.replace('</objects>', objects + '</objects>'), 'TurnFixture')
        arrows = geometry.snapshot(100, -100, 0)['direction_arrows']
        self.assertEqual([(a['id'], a['direction'], a['center']) for a in arrows],
                         [('101', 'left', [10., -1.75]), ('102', 'right', [14., 1.75])])
        self.assertAlmostEqual(arrows[0]['forward'][0], -1.)
        self.assertAlmostEqual(arrows[1]['forward'][0], 1.)
        rotated = geometry.snapshot(100, -100, 90)['direction_arrows']
        self.assertAlmostEqual(rotated[0]['center'][1], -10.)
        self.assertAlmostEqual(rotated[0]['forward'][1], 1.)
        self.assertEqual(geometry.snapshot(100, 100, 0)['direction_arrows'], [])

    def test_native_carla_crosswalk_is_not_y_flipped_again(self):
        points = [(110, -107), (113, -107), (113, -87), (110, -87)]
        data = self.geometry.snapshot(100, -98.25, 0, crosswalk_world_points=ring(points))
        self.assertEqual(data["crosswalks"], [{"polygon": [[10, -8.75], [13, -8.75], [13, 11.25], [10, 11.25]]}])

    def test_successful_empty_or_out_of_range_native_query_is_authoritative(self):
        for points in ([], ring([(900, 900), (903, 900), (903, 920), (900, 920)])):
            with self.subTest(points=points):
                data = self.geometry.snapshot(100, -98.25, 0, crosswalk_world_points=points)
                self.assertEqual(data["crosswalks"], [])


class NativeCrosswalkRingTests(unittest.TestCase):
    def setUp(self):
        self.geometry = OpenDriveGeometry(XODR, "AlignmentFixture")

    def quads(self, points, in_range=lambda f, r: True):
        return self.geometry._crosswalk_quads(points, lambda x, y: (x, y), in_range)

    def test_adjacent_closed_rings_keep_original_corners_without_cross_pairing(self):
        a = [(0, 0), (2.5, 0), (2.5, 20), (0, 20)]
        b = [(3.5, 0), (6, 0), (6, 20), (3.5, 20)]
        result = self.quads(ring(a) + ring(b))
        self.assertEqual([q["polygon"] for q in result], [[list(p) for p in polygon] for polygon in (a, b)])

    def test_town10hd_ordered_corners_keep_two_actual_rings(self):
        # Coordinates copied from a read-only get_crosswalks() query. The first
        # point repeats after every four corners; no heuristic pairing needed.
        a = [(113.610, 0.910), (113.593, 3.410), (94.902, 3.106), (95.548, 0.616)]
        b = [(86.406, 9.136), (88.912, 8.620), (88.662, 32.886), (86.164, 32.673)]
        result = self.quads(ring(a) + ring(b))
        expected = [[[round(x, 2), round(y, 2)] for x, y in polygon] for polygon in (a, b)]
        self.assertEqual([q["polygon"] for q in result], expected)

    def test_range_filter_runs_after_ring_split_without_rejoining_surviving_corners(self):
        a = [(0, 0), (2.5, 0), (2.5, 20), (0, 20)]
        b = [(30, 0), (32.5, 0), (32.5, 20), (30, 20)]
        result = self.quads(ring(a) + ring(b), lambda f, r: f < 5)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["polygon"], [[0, 0], [2.5, 0], [2.5, 20], [0, 20]])

    def test_legacy_unclosed_consecutive_block_is_supported_without_global_matching(self):
        block = [(0, 0), (2.5, 0), (2.5, 20), (0, 20)]
        self.assertEqual(self.quads(block), [{"polygon": [[0, 0], [2.5, 0], [2.5, 20], [0, 20]]}])
        # Missing one corner must not borrow a distant point from another ring.
        self.assertEqual(self.quads(block[:3] + [(70, 80)]), [])

    def test_invalid_self_crossing_or_incomplete_ring_does_not_invent_polygon(self):
        bow_tie = [(0, 0), (2.5, 20), (2.5, 0), (0, 20)]
        self.assertEqual(self.quads(ring(bow_tie)), [])
        self.assertEqual(self.quads([(0, 0), (2.5, 0), (2.5, 20)]), [])
        self.assertEqual(self.quads([(0, 0), (math.nan, 0), (2.5, 20)]), [])


if __name__ == "__main__":
    unittest.main()
