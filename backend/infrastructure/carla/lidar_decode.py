"""Vectorized compatibility decoder for CARLA's original float32 XYZI.

The existing point selection, two-decimal XYZ and unrounded intensity wire
contract are preserved. NumPy operates on full arrays in native code instead
of holding Python's GIL through thousands of per-point math/round calls.
"""
from __future__ import annotations

import numpy as np


def decode_xyzi(raw, *, max_points, histogram=None):
    if isinstance(raw, (bytes, bytearray, memoryview)):
        view = memoryview(raw)
        if view.nbytes % 16:
            raise ValueError("LiDAR buffer must contain complete float32 XYZI records")
        floats = np.frombuffer(view if view.contiguous else bytes(view), dtype='<f4')
    else:
        floats = np.asarray(raw, dtype=np.float32).reshape(-1)
        if floats.size % 4:
            raise ValueError("LiDAR values must contain complete XYZI records")
    count = floats.size // 4
    sampled = min(count, max_points)
    if not sampled:
        return [], [], count
    # The old integer selection spans the entire scan. No new sampling cap.
    indices = np.arange(sampled, dtype=np.int64) * count // sampled
    rows = floats.reshape(-1, 4)[indices]
    valid = np.isfinite(rows).all(axis=1) & (rows[:, 3] >= 0) & (rows[:, 3] <= 1)
    rows = rows[valid]
    xyz = rows[:, :3].astype(np.float64)
    point_list = np.round(xyz, 2).tolist()
    intensities = rows[:, 3].astype(np.float64).tolist()
    maximum = histogram.get('max') if histogram is not None else None
    if maximum is not None and maximum > 0:
        distances = np.sqrt(np.sum(xyz * xyz, axis=1))
        buckets = np.minimum(15, np.floor(distances * (16.0 / maximum))).astype(np.int64)
        counts = np.bincount(buckets, minlength=16).tolist()
        histogram['bins'][:] = [old + increment for old, increment in zip(histogram['bins'], counts)]
    return point_list, intensities, count
