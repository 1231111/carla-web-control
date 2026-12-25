"""Vectorized compatibility decoder for CARLA's original float32 XYZI.

The existing point selection, two-decimal XYZ and three-decimal intensity wire
contract are preserved. NumPy operates on full arrays in native code instead
of holding Python's GIL through thousands of per-point math/round calls.

Returns NumPy arrays rather than Python lists: `.tolist()` allocates one Python
object per coordinate (a 56k-return scan made ~224k of them and cost 7.07 ms of
the 8.20 ms decode, measured on the gateway host). Callers stay in NumPy while
merging/sampling a revolution and convert once, at the single publish boundary,
so the same bytes are not turned into Python objects and back several times.

Intensity is display-only (0..1 colour ramp). Three decimals keep 1/1000 of the
range and halve the wire size versus full float32->float64 precision.
"""
from __future__ import annotations

import numpy as np

# 空扫描的返回类型与正常路径一致，调用方无需再做 list/ndarray 分叉。
_EMPTY_XYZ = np.empty((0, 3), dtype=np.float64)
_EMPTY_INTENSITY = np.empty((0,), dtype=np.float64)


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
        return _EMPTY_XYZ.copy(), _EMPTY_INTENSITY.copy(), count
    # The old integer selection spans the entire scan. No new sampling cap.
    indices = np.arange(sampled, dtype=np.int64) * count // sampled
    rows = floats.reshape(-1, 4)[indices]
    valid = np.isfinite(rows).all(axis=1) & (rows[:, 3] >= 0) & (rows[:, 3] <= 1)
    rows = rows[valid]
    # 取整必须在 float64 上做：float32 的 1.12 展开成 Python float 是
    # 1.1200000047683716，会让每个 JSON 数字回到 17 位有效数字的老问题。
    # 距离直方图仍用未取整的坐标，和原来的 Python 参考实现逐点一致。
    unrounded = rows[:, :3].astype(np.float64)
    xyz = np.round(unrounded, 2)
    intensities = np.round(rows[:, 3].astype(np.float64), 3)
    maximum = histogram.get('max') if histogram is not None else None
    if maximum is not None and maximum > 0:
        distances = np.sqrt(np.sum(unrounded * unrounded, axis=1))
        buckets = np.minimum(15, np.floor(distances * (16.0 / maximum))).astype(np.int64)
        counts = np.bincount(buckets, minlength=16).tolist()
        histogram['bins'][:] = [old + increment for old, increment in zip(histogram['bins'], counts)]
    return xyz, intensities, count

