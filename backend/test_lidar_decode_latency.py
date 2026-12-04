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

    def test_full_scan_selection_precision_and_histogram_match_legacy_oracle(self):
        rng = np.random.default_rng(13)
        data = rng.uniform(-100, 100, (126842, 4)).astype('<f4')
        data[:, 3] = rng.random(len(data))
        data[7] = (math.nan, 1, 2, .5)
        data[11] = (1, 2, 3, 1.1)
        raw = data.tobytes()
        a = {'max': 80, 'bins': [1] * 16}
        b = {'max': 80, 'bins': [1] * 16}
        self.assertEqual(decode_xyzi(raw, max_points=60000, histogram=a), self.oracle(raw, histogram=b))
        self.assertEqual(a, b)

    def test_float32_extremes_and_rounding_ties_do_not_change_precision(self):
        rng = np.random.default_rng(71)
        bits = rng.integers(0, 2**32, (35000, 4), dtype=np.uint32)
        data = bits.view('<f4')
        data[:, 3] = .5
        data[:6, 0] = [1.125, -1.125, 2.675, -2.675, 0, -.001]
        raw = data.tobytes()
        self.assertEqual(decode_xyzi(raw, max_points=60000), self.oracle(raw))

    def test_empty_zeros_invalid_and_float_memoryviews_match(self):
        for rows in ([], [1.125, 4.5, -2.375, 0], [1, 2, math.inf, .5], [1, 2, 3, -1]):
            raw = np.asarray(rows, dtype='<f4')
            for payload in (raw, memoryview(raw), raw.tobytes()):
                self.assertEqual(decode_xyzi(payload, max_points=60000), self.oracle(payload))
        for raw in (b'1', [1, 2, 3]):
            with self.assertRaises(ValueError):
                decode_xyzi(raw, max_points=60000)


if __name__ == '__main__':
    unittest.main()
