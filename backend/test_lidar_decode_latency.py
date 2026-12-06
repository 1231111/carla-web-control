"""Vectorized decoding must preserve the existing wire selection/precision."""
import math
import struct
import unittest
import numpy as np

from backend.infrastructure.carla.lidar_decode import decode_xyzi
from backend.test_lidar_payload import load_lidar_functions


class LidarDecodeParityTests(unittest.TestCase):
    def setUp(self):
        ns, _ = load_lidar_functions()
        self.oracle = ns['decode_lidar_frame']
        self.limit = ns['LIDAR_MAX_POINTS']

    def assertSameScan(self, actual, expected):
        """两边都返回 NumPy 数组；逐点契约仍按 Python 数值比较。"""
        a_points, a_intensities, a_count = actual
        e_points, e_intensities, e_count = expected
        self.assertEqual(a_count, e_count)
        self.assertEqual(np.asarray(a_points).tolist(), np.asarray(e_points).tolist())
        self.assertEqual(np.asarray(a_intensities).tolist(), np.asarray(e_intensities).tolist())

    def test_vectorized_decoder_returns_arrays_and_defers_materialization(self):
        # 逐点 tolist 是解码的主成本（56k 点实测 7.07 ms / 8.20 ms）：向量化路径必须
        # 交回数组，让调用方在 NumPy 上抽稀/补偿，只在发布出口物化一次。
        raw = np.asarray([1.125, 4.5, -2.375, .25], dtype='<f4').tobytes()
        points, intensities, count = decode_xyzi(raw, max_points=self.limit)
        self.assertEqual(count, 1)
        self.assertIsInstance(points, np.ndarray)
        self.assertIsInstance(intensities, np.ndarray)
        self.assertEqual((points.dtype, points.shape), (np.float64, (1, 3)))
        self.assertEqual(points.tolist(), [[1.12, 4.5, -2.38]])
        self.assertEqual(intensities.tolist(), [0.25])
        empty_points, empty_intensities, empty_count = decode_xyzi(b'', max_points=self.limit)
        self.assertEqual(empty_count, 0)
        self.assertEqual(empty_points.shape, (0, 3))
        self.assertEqual(empty_intensities.shape, (0,))

    def test_full_scan_selection_precision_and_histogram_match_legacy_oracle(self):
        rng = np.random.default_rng(13)
        data = rng.uniform(-100, 100, (126842, 4)).astype('<f4')
        data[:, 3] = rng.random(len(data))
        data[7] = (math.nan, 1, 2, .5)
        data[11] = (1, 2, 3, 1.1)
        raw = data.tobytes()
        a = {'max': 80, 'bins': [1] * 16}
        b = {'max': 80, 'bins': [1] * 16}
        self.assertSameScan(decode_xyzi(raw, max_points=self.limit, histogram=a), self.oracle(raw, histogram=b))
        self.assertEqual(a, b)

    def test_float32_extremes_and_rounding_ties_do_not_change_precision(self):
        rng = np.random.default_rng(71)
        bits = rng.integers(0, 2**32, (35000, 4), dtype=np.uint32)
        data = bits.view('<f4')
        data[:, 3] = .5
        data[:6, 0] = [1.125, -1.125, 2.675, -2.675, 0, -.001]
        raw = data.tobytes()
        self.assertSameScan(decode_xyzi(raw, max_points=self.limit), self.oracle(raw))

    def test_empty_zeros_invalid_and_float_memoryviews_match(self):
        for rows in ([], [1.125, 4.5, -2.375, 0], [1, 2, math.inf, .5], [1, 2, 3, -1]):
            raw = np.asarray(rows, dtype='<f4')
            for payload in (raw, memoryview(raw), raw.tobytes()):
                self.assertSameScan(decode_xyzi(payload, max_points=self.limit), self.oracle(payload))
        for raw in (b'1', [1, 2, 3]):
            with self.assertRaises(ValueError):
                decode_xyzi(raw, max_points=self.limit)


if __name__ == '__main__':
    unittest.main()
