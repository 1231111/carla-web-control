"""Focused LiDAR wire-format tests, without starting CARLA/app worker threads.

bootstrap starts a worker at import time, so execute only the actual LiDAR
functions parsed from lidar_processing (decode/sweep/callback) and bootstrap
(points endpoint). The test namespace supplies an isolated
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

import numpy as np
from fastapi.responses import Response

from infrastructure.carla.lidar_decode import decode_xyzi
from infrastructure.serialized_json import json_response


def load_lidar_functions():
    root = Path(__file__).resolve().parents[1]
    source = root / "bootstrap.py"
    selected = []
    for path in (root / "infrastructure/carla/lidar_processing.py", source):
        module = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in module.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id in {"LIDAR_MAX_POINTS", "LIDAR_SWEEP_DEFAULT_PERIOD",
                                                              "LIDAR_WIRE_POINTS", "LIDAR_AZIMUTH_BINS",
                                                              "LIDAR_SWEEP_MAX_WINDOWS"}
                for target in node.targets
            ):
                selected.append(node)
            if isinstance(node, ast.FunctionDef) and node.name in {
                "accumulate_lidar_slice", "decode_lidar_frame", "lidar_pose_matrix",
                "lidar_measurement_metadata", "lidar_callback", "merge_lidar_slices",
                "lidar_points", "lidar_rotation_frequency", "invalidate_lidar_source", "lidar_source_matches",
                "sample_lidar_sweep", "lidar_azimuth_bins", "merge_lidar_sweep_histogram",
                "lidar_even_indices", "lidar_points_response",
            }:
                selected.append(node)
    failures = []
    namespace = {
        "array": array, "sys": sys, "math": math, "time": time,
        "app": SimpleNamespace(get=lambda _path: lambda function: function),
        "actor_snapshot": lambda _actor: None,
        "engine_session_service": SimpleNamespace(gateway_id="fixture-gateway"),
        "Response": Response, "json_response": json_response,
        "log_backend_exception": lambda location, error: failures.append((location, error)),
        "state": SimpleNamespace(
            lidar_points=[], lidar_intensities=[], lidar_raw_count=0,
            lidar_measurement_pose=None, lidar_measurement_timestamp=None,
            lidar_source=(20, 10, 1), lidar_generation=1,
            lidar_lock=threading.Lock(), lidar_updated_at=0.0, lidar_frame=0,
            lidar_sweep_window=None, lidar_sweep_slices=[],
            lidar_sweep_raw_count=0, lidar_sweep_bins=[], lidar_sweep_histogram=None,
            lidar_sweep_pose=None, lidar_sweep_timestamp=None,
            lidar_sweep_azimuth=[], lidar_sweep_windows=0, lidar_sweep_report=None,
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

    def test_scan_cursor_omits_only_an_unchanged_sweep_of_the_same_source(self):
        state = self.namespace["state"]
        state.world = SimpleNamespace(id=27)
        ego = {"id": 10, "location": {"x": 1, "y": 2}, "speed_mps": 0}
        self.namespace["actor_snapshot"] = lambda _: ego
        state.lidar_points, state.lidar_intensities = [[4.75, 1.25, -0.5]], [0.925]
        state.lidar_measurement_pose = {"location": {"x": 1, "y": 2}}
        read = self.namespace["lidar_points_response"]
        first = json.loads(read().body)
        cursor = first["metadata"]["scan_cursor"]
        cached = read(cursor)
        self.assertEqual((cached.status_code, cached.body), (204, b""))
        self.assertEqual(read().status_code, 200)
        self.assertEqual(first["points"], [[4.75, 1.25, -0.5]])
        self.assertEqual(first["intensities"], [0.925])
        ego["location"] = {"x": 15, "y": 2}
        self.assertEqual(read(cursor).status_code, 200)
        ego["location"] = {"x": 1, "y": 2}
        state.world = SimpleNamespace(id=28)
        self.assertEqual(read(cursor).status_code, 200)
        self.assertNotEqual(json.loads(read().body)["metadata"]["scan_cursor"], cursor)
        state.world = SimpleNamespace(id=27)
        state.lidar_frame += 1
        self.assertEqual(read(cursor).status_code, 200)
        state.lidar_frame -= 1
        self.namespace["invalidate_lidar_source"]()
        empty = read(cursor)
        self.assertEqual(empty.status_code, 200)
        self.assertFalse(json.loads(empty.body)["ok"])

    @staticmethod
    def raw_rows(rows):
        """把 (x, y, z, i) 行打包成 CARLA 的 float32 XYZI 字节。"""
        return b"".join(struct.pack("<4f", *row) for row in rows)

    @staticmethod
    def ring(start_deg=0, steps=36, radius=10.0):
        """按 10° 间隔生成回波：steps 个方位各一个点，覆盖整圈扇区。

        每个点取扇区中心（+5°）：正好落在 10° 边界上的点在 2 位小数取整后会被
        atan2 的微小误差推到相邻扇区，导致两个扇区合成一个、覆盖数偏低。
        """
        return [[round(radius * math.cos(math.radians(start_deg + 10 * i + 5)), 2),
                 round(radius * math.sin(math.radians(start_deg + 10 * i + 5)), 2), 0.0, 0.5]
                for i in range(steps)]

    def test_bytes_memoryview_and_float_iterable_preserve_axes_and_intensity(self):
        values = [1.125, 4.5, -2.375, 0.25, -8.75, -3.5, 6.0, 0.875]
        raw = struct.pack("<8f", *values)
        expected = ([[1.12, 4.5, -2.38], [-8.75, -3.5, 6.0]], [0.25, 0.875], 2)
        for payload in (raw, bytearray(raw), memoryview(raw), values):
            with self.subTest(type=type(payload).__name__):
                self.assertScan(self.decode(payload), expected)

    def assertScan(self, actual, expected):
        """逐点契约按 Python 数值比较：向量化路径交回数组，回退路径交回列表。"""
        points, intensities, raw_count = actual
        self.assertEqual(np.asarray(points).tolist(), expected[0])
        self.assertEqual(np.asarray(intensities).tolist(), expected[1])
        self.assertEqual(raw_count, expected[2])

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
            self.assertScan(self.decode(raw), ([], [], 0))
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

    def test_vectorized_decoder_publishes_the_same_wire_contract(self):
        # 生产路径注入向量化解码器：它交回 NumPy 数组，而分片累积/运动补偿/抽样
        # 全部在数组上做，只有发布出口才 tolist。这条组合链原先没有任何用例覆盖
        # （load_lidar_functions 默认不注入 _vectorized_lidar_decode，走的是纯 Python
        # 回退），一旦类型不兼容就是线上第一次真机才炸。
        namespace, failures = load_lidar_functions()
        namespace["_vectorized_lidar_decode"] = decode_xyzi
        callback = namespace["lidar_callback"]
        pose = SimpleNamespace(location=SimpleNamespace(x=0.0, y=0.0, z=2.4),
                               rotation=SimpleNamespace(pitch=0.0, yaw=0.0, roll=0.0))

        def frame(start_deg, timestamp):
            return SimpleNamespace(raw_data=self.raw_rows(self.ring(start_deg, 18)),
                                   timestamp=timestamp, transform=pose)

        callback(frame(0, 5.0), 20, 10, 1)
        callback(frame(180, 5.05), 20, 10, 1)
        callback(frame(0, 5.2), 20, 10, 1)
        result = namespace["lidar_points"]()
        self.assertEqual(failures, [])
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 36)
        self.assertIsInstance(result["points"], list)
        self.assertIsInstance(result["points"][0], list)
        self.assertIsInstance(result["intensities"][0], float)
        self.assertIsNotNone(result["metadata"]["sweep"])
        json.dumps(result, allow_nan=False)

    def test_per_slice_stride_keeps_every_sector_on_the_wire(self):
        # 全局下标抽样会把只有一两个回波的稀疏扇区整段抽掉；按片配额抽稀时每片
        # 至少留一个点，所以 36 个扇区抽样后仍然都在。
        slices = [{"points": [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]], "intensities": [0.5, 0.6], "pose": None}
                  for _ in range(36)]
        points, intensities = self.namespace["merge_lidar_slices"](slices, 36)
        self.assertEqual(len(points), 36)
        self.assertEqual(len(intensities), 36)
        self.assertEqual(intensities[0], 0.5)

    def test_wire_budget_samples_a_revolution_uniformly(self):
        limit = self.namespace["LIDAR_WIRE_POINTS"]
        total = limit * 3
        points = [[index, -index, 0] for index in range(total)]
        intensities = [(index % 8) / 8 for index in range(total)]
        sampled_points, sampled_intensities = self.namespace["sample_lidar_sweep"](points, intensities, limit)
        self.assertEqual(len(sampled_points), limit)
        self.assertEqual(len(sampled_intensities), limit)
        self.assertEqual(sampled_points[0], points[0])
        self.assertTrue(all(point[1] == -point[0] for point in sampled_points))
        self.assertEqual(sampled_intensities, [intensities[int(point[0])] for point in sampled_points])

    def test_published_revolution_never_exceeds_the_wire_budget(self):
        limit = self.namespace["LIDAR_WIRE_POINTS"]
        rows = [[round(10 * math.cos(2 * math.pi * index / (limit * 2)), 3),
                 round(10 * math.sin(2 * math.pi * index / (limit * 2)), 3), 1.0, 0.5]
                for index in range(limit * 2)]
        self.callback(SimpleNamespace(raw_data=self.raw_rows(rows), timestamp=9.0))
        self.callback(SimpleNamespace(raw_data=b"", timestamp=9.1))
        result = self.endpoint()
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], limit)
        self.assertEqual(result["raw_count"], limit * 2)
        self.assertEqual(result["metadata"]["wire_points"], limit)
        # 36 个扇区都扫到了，这一圈可以整圈替换。
        self.assertTrue(result["metadata"]["sweep"]["complete"])
        self.assertEqual(result["metadata"]["sweep"]["covered_bins"], 36)

    def test_valid_empty_scan_publishes_only_when_the_revolution_completes(self):
        self.callback(SimpleNamespace(raw_data=struct.pack("<4f", 10, 2, -2, 0.6)))
        previous = self.endpoint()
        self.assertTrue(previous["ok"])
        # 带测量时钟的分片加入当前圈；未覆盖整圈前，上一个整圈继续留在线上。
        self.callback(SimpleNamespace(raw_data=b"", timestamp=12.3))
        self.assertEqual(self.endpoint(), previous)
        # 空回波永远补不满扇区，所以靠"最多多等一个窗口"兜底发布；
        # 这一圈确实没有任何回波，metadata.sweep 必须如实标注 complete=False。
        self.callback(SimpleNamespace(raw_data=b"", timestamp=12.4))
        self.assertEqual(self.endpoint(), previous)
        self.callback(SimpleNamespace(raw_data=b"", timestamp=12.5))
        result = self.endpoint()
        self.assertFalse(result["ok"])
        self.assertEqual(result["points"], [])
        self.assertEqual(result["intensities"], [])
        self.assertEqual(result["raw_count"], 0)
        self.assertEqual(result["frame"], previous["frame"] + 1)
        self.assertGreaterEqual(result["updated_at"], previous["updated_at"])
        self.assertEqual(result["metadata"]["measurement_timestamp"], 12.4)
        self.assertFalse(result["metadata"]["sweep"]["complete"])
        self.assertEqual(result["metadata"]["sweep"]["covered_bins"], 0)

    def test_per_tick_slices_are_merged_into_one_revolution(self):
        # CARLA 1.0 每个世界 tick 只投一片；三片各 12 个方位，合起来才是一整圈。
        slices = [self.ring(0, 12), self.ring(120, 12), self.ring(240, 12)]
        for index, rows in enumerate(slices):
            self.callback(SimpleNamespace(raw_data=self.raw_rows(rows), timestamp=5.00 + index * 0.03))
        self.assertFalse(self.endpoint()["ok"])
        # 第 4 片落在下一个旋转窗口；此时 36 个扇区已覆盖，发布整圈。
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(350, 12)), timestamp=5.2))
        result = self.endpoint()
        self.assertTrue(result["ok"])
        expected = [row[:3] for rows in slices for row in rows]
        self.assertEqual(result["points"], expected)
        self.assertEqual([round(value, 6) for value in result["intensities"]], [0.5] * 36)
        self.assertEqual(result["raw_count"], 36)
        self.assertEqual(result["count"], 36)
        self.assertEqual(result["metadata"]["measurement_timestamp"], 5.06)
        self.assertTrue(result["metadata"]["sweep"]["complete"])
        self.assertEqual(result["metadata"]["sweep"]["slices"], 3)
        # 边界片开启下一圈，不属于这一圈。
        state = self.namespace["state"]
        self.assertEqual(len(state.lidar_sweep_slices), 1)
        self.assertEqual(state.lidar_sweep_raw_count, 12)
        self.assertEqual(sum(state.lidar_sweep_azimuth), 12)

    def test_half_revolution_is_never_published(self):
        # 时间窗口翻页但方位只扫了一半：必须继续累积，不能把半圈发给前端，
        # 否则 10 Hz 换扇区看起来就是"一直跳闪"。
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(0, 18)), timestamp=6.0))
        self.assertFalse(self.endpoint()["ok"])
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(20, 5)), timestamp=6.1))
        self.assertFalse(self.endpoint()["ok"])
        state = self.namespace["state"]
        self.assertEqual(len(state.lidar_sweep_slices), 2)
        self.assertEqual(sum(state.lidar_sweep_azimuth), 18)
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(180, 18)), timestamp=6.2))
        result = self.endpoint()
        self.assertTrue(result["ok"])
        self.assertTrue(result["metadata"]["sweep"]["complete"])
        self.assertEqual(result["metadata"]["sweep"]["covered_bins"], 36)
        # 发布的是"18 + 5"两片；第三片（180° 起的 18 片）开启下一圈。
        self.assertEqual(result["raw_count"], 23)

    def test_stale_slice_cannot_reset_the_accumulating_revolution(self):
        # 迟到的旧窗口分片属于已经发布出去的圈；丢弃它，不能把当前圈重置成单片。
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(0, 12)), timestamp=7.0))
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(120, 12)), timestamp=7.05))
        state = self.namespace["state"]
        before = (list(state.lidar_sweep_azimuth), len(state.lidar_sweep_slices), state.lidar_sweep_raw_count)
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(0, 4)), timestamp=6.95))
        self.assertEqual((list(state.lidar_sweep_azimuth), len(state.lidar_sweep_slices),
                          state.lidar_sweep_raw_count), before)
        self.assertFalse(self.endpoint()["ok"])

    def test_revolution_merges_slices_into_the_newest_sensor_pose(self):
        # 同一圈的分片是在不同位姿下测的；不补偿就会在车速下拖影。
        def frame(start_deg, x, timestamp):
            return SimpleNamespace(
                raw_data=self.raw_rows(self.ring(start_deg, 18)), timestamp=timestamp,
                transform=SimpleNamespace(location=SimpleNamespace(x=x, y=0, z=0),
                                          rotation=SimpleNamespace(pitch=0, yaw=0, roll=0)),
            )

        self.callback(frame(0, 0.0, 3.0))
        self.callback(frame(180, 1.0, 3.05))
        self.callback(frame(0, 1.0, 3.2))
        result = self.endpoint()
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 36)
        # 前 18 片是在 x=0 测的，整圈搬到 x=1 后每点的 x 都减了 1 m。
        self.assertEqual(result["points"][:18],
                         [[round(row[0] - 1, 2), row[1], row[2]] for row in self.ring(0, 18)])
        self.assertEqual(result["points"][18:], [row[:3] for row in self.ring(180, 18)])

    def test_replacing_the_sensor_discards_a_partial_revolution(self):
        self.callback(SimpleNamespace(raw_data=struct.pack("<4f", 1, 2, 3, 0.5), timestamp=7.0))
        self.namespace["invalidate_lidar_source"]()
        state = self.namespace["state"]
        self.assertIsNone(state.lidar_sweep_window)
        self.assertEqual(state.lidar_sweep_slices, [])
        self.assertEqual(state.lidar_sweep_raw_count, 0)
        self.assertFalse(self.endpoint()["ok"])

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
        self.assertEqual(result["metadata"]["max_points"], self.namespace["LIDAR_MAX_POINTS"])
        self.assertLessEqual(self.namespace["LIDAR_MAX_POINTS"], self.namespace["LIDAR_WIRE_POINTS"])
        self.assertEqual(result["metadata"]["intensity_range"], [0, 1])
        self.assertEqual(result["metadata"]["sensor_id"], 20)
        self.assertEqual(result["metadata"]["parent_actor_id"], 10)

    def test_capture_pose_and_timestamp_are_cached_with_the_same_frame(self):
        transform = SimpleNamespace(
            location=SimpleNamespace(x=50, y=-12, z=4.4),
            rotation=SimpleNamespace(pitch=3, yaw=90, roll=-2),
        )
        self.callback(SimpleNamespace(
            raw_data=self.raw_rows(self.ring(0, 18)),
            transform=transform, timestamp=12.75,
        ))
        # 两片合起来才覆盖 36 个扇区：第二次翻窗口时发布整圈。
        self.callback(SimpleNamespace(raw_data=self.raw_rows(self.ring(180, 18)),
                                      transform=transform, timestamp=12.85))
        metadata = self.endpoint()["metadata"]
        self.assertEqual(metadata["measurement_pose"], {
            "location": {"x": 50, "y": -12, "z": 4.4},
            "rotation": {"pitch": 3, "yaw": 90, "roll": -2},
        })
        # 时间戳与位姿取同一片（圈内最后一片 12.75）的捕获时刻。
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
