"""Focused LiDAR wire-format tests, without starting CARLA/app worker threads.

bootstrap starts a worker at import time, so execute only its actual LiDAR
functions from the parsed module. The test namespace supplies an isolated
cache and the endpoint decorator; no service or engine is contacted.
"""
from __future__ import annotations

import array
import ast
import json
import math
from pathlib import Path
import struct
import sys
import threading
import time
from types import SimpleNamespace
import unittest


def load_lidar_functions():
    source = Path(__file__).with_name("bootstrap.py")
    module = ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    selected = []
    for node in module.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "LIDAR_MAX_POINTS"
            for target in node.targets
        ):
            selected.append(node)
        if isinstance(node, ast.FunctionDef) and node.name in {
            "decode_lidar_frame", "lidar_measurement_metadata", "lidar_callback", "lidar_points",
            "invalidate_lidar_source", "lidar_source_matches",
        }:
            selected.append(node)
    failures = []
    namespace = {
        "array": array, "sys": sys, "math": math, "time": time,
        "app": SimpleNamespace(get=lambda _path: lambda function: function),
        "actor_snapshot": lambda _actor: None,
        "log_backend_exception": lambda location, error: failures.append((location, error)),
        "state": SimpleNamespace(
            lidar_points=[], lidar_intensities=[], lidar_raw_count=0,
            lidar_measurement_pose=None, lidar_measurement_timestamp=None,
            lidar_source=(20, 10, 1), lidar_generation=1,
            lidar_lock=threading.Lock(), lidar_updated_at=0.0, lidar_frame=0,
            ego=SimpleNamespace(id=10), sensor_actors={"lidar": SimpleNamespace(id=20)},
        ),
    }
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), "exec"), namespace)
    return namespace, failures


class LidarPayloadTests(unittest.TestCase):
    def setUp(self):
        self.namespace, self.failures = load_lidar_functions()
        self.decode = self.namespace["decode_lidar_frame"]
        self.callback = lambda data: self.namespace["lidar_callback"](data, 20, 10, 1)
        self.endpoint = self.namespace["lidar_points"]

    def test_bytes_memoryview_and_float_iterable_preserve_axes_and_intensity(self):
        values = [1.125, 4.5, -2.375, 0.25, -8.75, -3.5, 6.0, 0.875]
        raw = struct.pack("<8f", *values)
        expected = ([[1.12, 4.5, -2.38], [-8.75, -3.5, 6.0]], [0.25, 0.875], 2)
        for payload in (raw, bytearray(raw), memoryview(raw), values):
            with self.subTest(type=type(payload).__name__):
                self.assertEqual(self.decode(payload), expected)

    def test_nonfinite_coordinates_or_invalid_intensity_are_omitted_together(self):
        rows = [
            (1, 2, 3, 0), (4, 5, 6, 1),
            (math.nan, 1, 2, 0.5), (1, math.inf, 2, 0.5),
            (1, 2, -math.inf, 0.5), (1, 2, 3, math.nan),
            (1, 2, 3, -0.1), (1, 2, 3, 1.1),
            (7, 8, 9, 0.625),
        ]
        raw = b"".join(struct.pack("<4f", *row) for row in rows)
        self.callback(SimpleNamespace(raw_data=raw))
        result = self.endpoint()
        self.assertEqual(result["points"], [[1, 2, 3], [4, 5, 6], [7, 8, 9]])
        self.assertEqual(result["intensities"], [0, 1, 0.625])
        self.assertEqual(result["raw_count"], 9)
        self.assertEqual(result["count"], 3)
        json.dumps(result, allow_nan=False)

    def test_limits_cover_full_scan_and_keep_xyzi_pairing(self):
        limit = self.namespace["LIDAR_MAX_POINTS"]
        for count in (limit - 1, limit, limit + 1, limit * 2 + 13):
            with self.subTest(count=count):
                source = array.array("f")
                for index in range(count):
                    source.extend((index, -index, 2, (index % 8) / 8))
                points, intensities, raw_count = self.decode(source)
                self.assertEqual(raw_count, count)
                self.assertEqual(len(points), min(count, limit))
                self.assertEqual(len(points), len(intensities))
                self.assertEqual(points[0][0], 0)
                self.assertGreaterEqual(points[-1][0], count - math.ceil(count / limit))
                for point, intensity in zip(points, intensities):
                    self.assertEqual(point[1], -point[0])
                    self.assertEqual(intensity, (int(point[0]) % 8) / 8)

    def test_incomplete_records_are_rejected_without_corrupting_cached_frame(self):
        self.callback(SimpleNamespace(raw_data=struct.pack("<4f", 1, 2, 3, 0.75)))
        previous = self.endpoint()
        for invalid in (b"\x00", struct.pack("<3f", 1, 2, 3), [1, 2, 3]):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    self.decode(invalid)
                self.callback(SimpleNamespace(raw_data=invalid))
                self.assertEqual(self.endpoint(), previous)
        self.assertEqual(len(self.failures), 3)

    def test_empty_missing_and_all_invalid_frames_do_not_invent_data(self):
        for raw in (b"", [], memoryview(b"")):
            self.assertEqual(self.decode(raw), ([], [], 0))
            self.callback(SimpleNamespace(raw_data=raw))
        self.callback(SimpleNamespace())
        result = self.endpoint()
        self.assertFalse(result["ok"])
        self.assertEqual(result["points"], [])
        self.assertEqual(result["intensities"], [])
        self.assertEqual(result["frame"], 3)
        self.callback(SimpleNamespace(raw_data=struct.pack("<4f", 1, 2, 3, math.nan)))
        self.assertFalse(self.endpoint()["ok"])
        self.assertEqual(self.endpoint()["raw_count"], 1)
        self.assertEqual(self.failures, [])

    def test_valid_empty_scan_replaces_previous_returns_and_advances_frame(self):
        self.callback(SimpleNamespace(raw_data=struct.pack("<4f", 10, 2, -2, 0.6)))
        previous = self.endpoint()
        self.assertTrue(previous["ok"])
        self.callback(SimpleNamespace(raw_data=b"", timestamp=12.3))
        result = self.endpoint()
        self.assertFalse(result["ok"])
        self.assertEqual(result["points"], [])
        self.assertEqual(result["intensities"], [])
        self.assertEqual(result["raw_count"], 0)
        self.assertEqual(result["frame"], previous["frame"] + 1)
        self.assertGreaterEqual(result["updated_at"], previous["updated_at"])
        self.assertEqual(result["metadata"]["measurement_timestamp"], 12.3)

    def test_endpoint_is_backward_compatible_and_declares_sensor_origin(self):
        self.callback(SimpleNamespace(data=struct.pack("<4f", 8, 5, -2.4, 0.5)))
        result = self.endpoint()
        self.assertTrue(result["ok"])
        self.assertEqual(result["points"], [[8, 5, -2.4]])
        self.assertEqual(result["intensities"], [0.5])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["frame"], 1)
        self.assertGreater(result["updated_at"], 0)
        self.assertEqual(result["metadata"]["coordinate_frame"], "sensor")
        self.assertEqual(result["metadata"]["axes"], {"x": "forward", "y": "right", "z": "up"})
        self.assertEqual(result["metadata"]["sensor_mount"]["z"], 2.4)
        self.assertEqual(result["metadata"]["max_points"], 60000)
        self.assertEqual(result["metadata"]["intensity_range"], [0, 1])
        self.assertEqual(result["metadata"]["sensor_id"], 20)
        self.assertEqual(result["metadata"]["parent_actor_id"], 10)

    def test_capture_pose_and_timestamp_are_cached_with_the_same_frame(self):
        transform = SimpleNamespace(
            location=SimpleNamespace(x=50, y=-12, z=4.4),
            rotation=SimpleNamespace(pitch=3, yaw=90, roll=-2),
        )
        self.callback(SimpleNamespace(
            raw_data=struct.pack("<4f", 8, 5, -2.4, 0.5),
            transform=transform, timestamp=12.75,
        ))
        metadata = self.endpoint()["metadata"]
        self.assertEqual(metadata["measurement_pose"], {
            "location": {"x": 50, "y": -12, "z": 4.4},
            "rotation": {"pitch": 3, "yaw": 90, "roll": -2},
        })
        self.assertEqual(metadata["measurement_timestamp"], 12.75)
        # A later frame lacking pose must not inherit the previous capture pose.
        self.callback(SimpleNamespace(raw_data=struct.pack("<4f", 1, 2, 3, 0.25)))
        self.assertIsNone(self.endpoint()["metadata"]["measurement_pose"])
        self.assertIsNone(self.endpoint()["metadata"]["measurement_timestamp"])

    def test_invalid_capture_metadata_cannot_break_a_valid_cloud(self):
        bad_transform = SimpleNamespace(
            location=SimpleNamespace(x=math.nan, y=0, z=0),
            rotation=SimpleNamespace(pitch=0, yaw=0, roll=0),
        )
        for transform in (bad_transform, SimpleNamespace(), None):
            for timestamp in (math.nan, math.inf, -1, "invalid", None):
                with self.subTest(transform=transform, timestamp=timestamp):
                    self.callback(SimpleNamespace(
                        raw_data=struct.pack("<4f", 1, 2, 3, 0.25),
                        transform=transform, timestamp=timestamp,
                    ))
                    result = self.endpoint()
                    self.assertTrue(result["ok"])
                    self.assertIsNone(result["metadata"]["measurement_pose"])
                    self.assertIsNone(result["metadata"]["measurement_timestamp"])
                    json.dumps(result, allow_nan=False)
        self.assertEqual(self.failures, [])


if __name__ == "__main__":
    unittest.main()
