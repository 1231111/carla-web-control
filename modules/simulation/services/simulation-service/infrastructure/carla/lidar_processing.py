"""LiDAR decode/sweep accumulation (extracted verbatim from bootstrap).

Runtime collaborators (state, telemetry, raw recorder, exception logger,
vectorized decoder, pipeline metrics) are injected by bootstrap via bind()
before any sensor callback can fire. bootstrap re-exports every name here;
no behavior change.
"""
from __future__ import annotations

import array
import math
import sys
import time

state = None
_sensor_telemetry = None
_vectorized_lidar_decode = None
_pipeline_metrics = None


def record_raw_sensor(*_args, **_kwargs):  # replaced by bind()
    raise RuntimeError("lidar_processing.bind() not called")


def log_backend_exception(*_args, **_kwargs):  # replaced by bind()
    raise RuntimeError("lidar_processing.bind() not called")


def bind(**collaborators):
    globals().update(collaborators)


# 单次解码（即单个分片）的点数上限，与前端上线预算对齐。解码跑在 CARLA 的
# 传感器回调线程里，耗时随点数线性增长：实测 11k 点 ≈1.6 ms、56k 点 ≈8.2 ms，
# 而窗口只有 ~20 ms。上限放到 60000 时，一个积压帧就能解出 5 万个点，回调超时
# → 下一帧积压更多（正反馈），实测每 tick 只吃下 0.374 片、丢片 62.6%。
# 卡到 16000 后最坏帧也有界，线上点数本来就只发 16000，视觉密度不受影响。
LIDAR_MAX_POINTS = 16000
# 单圈点云发布到前端的抽样预算：一整圈约 3 万个真实回波（≈1.2 MB JSON），
# 10 Hz 下前端来不及消费。均匀抽样到 16000 点（≈570 KB）视觉上已足够 dense，
# raw_count 仍报告真实回波总数，不做任何凭空加点。
LIDAR_WIRE_POINTS = 16000
# CARLA 1.0 按世界 tick 分片投递雷达；传感器未上报 rotation_frequency 时按 10 Hz 一圈估算。
LIDAR_SWEEP_DEFAULT_PERIOD = 0.1
# 整圈判定改为方位覆盖位图（36 × 10°）。实测时间窗口 0.1 s 里经常只有半圈：
# 解码跟不上时 CARLA 会丢分片，窗口里剩 2~3 片（15/36 个扇区），发布出去就是
# 一条只亮一半的扫描，10 Hz 换扇区看起来就是“一直跳闪”。覆盖满才发布，
# 最多多等一个窗口（≤0.2 s），保证每次发布的都是完整一圈。
LIDAR_AZIMUTH_BINS = 36
LIDAR_SWEEP_MAX_WINDOWS = 2


def decode_lidar_frame(raw, histogram=None):
    """Decode CARLA little-endian float32 XYZI without changing sensor axes.

    XYZ remains the legacy three-column payload. Intensity uses the same
    sampled index; invalid XYZI records are omitted together. Sampling spans
    the complete input and never adds points or exceeds LIDAR_MAX_POINTS.

    The vectorized path returns NumPy arrays (float64, already rounded) so a
    callers can merge/sample a revolution without re-materializing per-point
    Python objects; the single `.tolist()` happens at the publish boundary in
    merge_lidar_slices. The pure-Python fallback (no NumPy on the host) still
    returns lists, and every downstream helper accepts both.
    """
    vectorized = globals().get("_vectorized_lidar_decode")
    if vectorized is not None:
        started = time.perf_counter()
        try:
            return vectorized(raw, max_points=LIDAR_MAX_POINTS, histogram=histogram)
        finally:
            metrics = globals().get("_pipeline_metrics")
            if metrics is not None:
                metrics.observe("lidar_decode", time.perf_counter() - started)
    if isinstance(raw, (bytes, bytearray, memoryview)):
        raw_bytes = bytes(raw)
        if len(raw_bytes) % 16:
            raise ValueError("LiDAR buffer must contain complete float32 XYZI records")
        floats = array.array("f")
        floats.frombytes(raw_bytes)
        if sys.byteorder == "big":
            floats.byteswap()
    else:
        floats = array.array("f", [float(value) for value in raw])
        if len(floats) % 4:
            raise ValueError("LiDAR values must contain complete XYZI records")

    raw_count = len(floats) // 4
    sample_count = min(raw_count, LIDAR_MAX_POINTS)
    points = []
    intensities = []
    histogram_range = histogram.get("max") if histogram is not None else None
    histogram_scale = 16.0 / histogram_range if histogram_range is not None and histogram_range > 0 else None
    histogram_bins = histogram["bins"] if histogram_scale is not None else None
    for sample in range(sample_count):
        base = (sample * raw_count // sample_count) * 4
        x, y, z, intensity = floats[base:base + 4]
        if not all(math.isfinite(value) for value in (x, y, z, intensity)):
            continue
        if not 0.0 <= intensity <= 1.0:
            continue
        points.append([round(x, 2), round(y, 2), round(z, 2)])
        # 强度只用于 0..1 配色，三位小数足够，且能把每圈 JSON 载荷减半。
        intensities.append(round(float(intensity), 3))
        if histogram_bins is not None:
            # Reuse this sampling pass; telemetry never loops the cloud again.
            histogram_bins[min(15, int(math.sqrt(x * x + y * y + z * z) * histogram_scale))] += 1
    return points, intensities, raw_count


def lidar_measurement_metadata(data):
    """Read the measurement's local Python fields; never call an actor RPC.

    CARLA provides the sensor world transform at the capture time. Missing
    or nonfinite metadata stays None so consumers can disable accumulation.
    """
    pose = None
    transform = getattr(data, "transform", None)
    if transform is not None:
        try:
            location = {key: float(getattr(transform.location, key)) for key in ("x", "y", "z")}
            rotation = {key: float(getattr(transform.rotation, key)) for key in ("pitch", "yaw", "roll")}
            if all(math.isfinite(value) for value in (*location.values(), *rotation.values())):
                pose = {"location": location, "rotation": rotation}
        except (AttributeError, TypeError, ValueError, OverflowError):
            pass
    try:
        timestamp = float(getattr(data, "timestamp", None))
        if not math.isfinite(timestamp) or timestamp < 0:
            timestamp = None
    except (TypeError, ValueError, OverflowError):
        timestamp = None
    return pose, timestamp


def invalidate_lidar_source():
    """Invalidate queued callbacks before destroying/replacing their sensor."""
    with state.lidar_lock:
        state.lidar_generation += 1
        state.lidar_source = None
        state.lidar_points = []
        state.lidar_intensities = []
        state.lidar_raw_count = 0
        state.lidar_measurement_pose = None
        state.lidar_measurement_timestamp = None
        state.lidar_updated_at = 0.0
        # 未凑满一圈的分片属于被替换前的传感器，必须随缓存一起丢弃。
        state.lidar_sweep_window = None
        state.lidar_sweep_slices = []
        state.lidar_sweep_raw_count = 0
        state.lidar_sweep_bins = []
        state.lidar_sweep_histogram = None
        state.lidar_sweep_pose = None
        state.lidar_sweep_timestamp = None
        state.lidar_sweep_azimuth = []
        state.lidar_sweep_windows = 0
        state.lidar_sweep_first_timestamp = None
        state.lidar_sweep_report = None


def lidar_source_matches(source):
    """Check local actor identities only; callers hold lidar_lock."""
    sensor = state.sensor_actors.get("lidar")
    return (state.lidar_source == source and state.ego is not None
            and state.ego.id == source[1] and sensor is not None
            and sensor.id == source[0])


def lidar_rotation_frequency():
    """雷达每秒旋转圈数。

    CARLA 1.0 的分片投递节奏跟随世界 tick，只有旋转频率能把分片归成圈。
    优先读实际 Actor 属性，缺失或非法时退回 10 Hz（默认配置）。
    """
    sensor = state.sensor_actors.get("lidar")
    attributes = getattr(sensor, "attributes", None) or {}
    try:
        frequency = float(attributes.get("rotation_frequency") or 0.0)
    except (AttributeError, TypeError, ValueError):
        frequency = 0.0
    if not math.isfinite(frequency) or frequency <= 0:
        return 1.0 / LIDAR_SWEEP_DEFAULT_PERIOD
    return frequency


def sample_lidar_sweep(points, intensities, limit):
    """均匀抽样到发布上限，XYZ 与强度逐点对应，不新增任何点。

    走 NumPy 索引而不是 16000 次 Python 循环：这个函数在发布路径上（每圈一次），
    原来是逐点 append，16000 点约 2~3 ms 且全程持 GIL，和传感器回调抢解释器。
    """
    total = len(points)
    if total <= limit:
        return points, intensities
    try:
        import numpy as np
        index = np.arange(limit, dtype=np.int64) * total // limit
        sampled_points = np.asarray(points, dtype=np.float64)[index]
        sampled_intensities = np.asarray(intensities, dtype=np.float64)[index]
        return sampled_points.tolist(), sampled_intensities.tolist()
    except ImportError:  # pragma: no cover - NumPy ships with the backend
        sampled_points = []
        sampled_intensities = []
        for position in range(limit):
            source_index = position * total // limit
            sampled_points.append(points[source_index])
            sampled_intensities.append(intensities[source_index])
        return sampled_points, sampled_intensities


def lidar_pose_matrix(pose):
    """CARLA/UE 传感器位姿 -> 4x4 齐次矩阵（与 carla.Transform.get_matrix 同约定）。"""
    import numpy as np
    location, rotation = pose["location"], pose["rotation"]
    cy, sy = math.cos(math.radians(rotation["yaw"])), math.sin(math.radians(rotation["yaw"]))
    cp, sp = math.cos(math.radians(rotation["pitch"])), math.sin(math.radians(rotation["pitch"]))
    cr, sr = math.cos(math.radians(rotation["roll"])), math.sin(math.radians(rotation["roll"]))
    return np.array([
        [cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr, location["x"]],
        [cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr, location["y"]],
        [-sp, cp * sr, cp * cr, location["z"]],
        [0.0, 0.0, 0.0, 1.0],
    ], dtype=np.float64)


def lidar_even_indices(count, quota):
    """在 0..count-1 里等间隔取 quota 个下标（quota >= count 时返回 None，全取）。"""
    if quota <= 0 or count <= 0:
        return []
    if quota >= count:
        return None
    if quota == 1:
        return [0]
    return [int(round(index * (count - 1) / (quota - 1))) for index in range(quota)]


def merge_lidar_slices(slices, limit=None):
    """把一圈内不同时刻的分片统一到最后一片的传感器位姿（运动补偿）。

    同一圈约 27 片是在不同位姿下测得的，直接把各自的传感器局部坐标拼起来，
    车速下会拖影：50 km/h 走完一圈位移约 1.4 m。这里按每片自己的位姿搬到
    目标位姿下再拼接；任一片缺位姿时原样拼接——宁可保留未补偿的真实测量，
    也不猜测几何。

    limit 给定时按片配额等间隔抽稀（每片至少留一个点，总数贴近 limit）。
    整圈按全局下标抽样会把只有一两个回波的稀疏扇区整段抽掉；按片配额既保住
    每个有回波的片子，也让每圈上线点数稳定，避免密度忽高忽低看起来在闪。
    """
    if not slices:
        return [], []
    counts = [len(entry["points"]) for entry in slices]
    total = sum(counts)
    picks = [None] * len(slices)
    if limit is not None and total > limit and total > 0:
        quotas = [max(1, round(count * limit / total)) for count in counts]
        while sum(quotas) > limit and max(quotas) > 1:
            quotas[quotas.index(max(quotas))] -= 1
        picks = [lidar_even_indices(count, quota) for count, quota in zip(counts, quotas)]
    try:
        import numpy as np
    except ImportError:  # pragma: no cover - numpy ships with the backend
        points, intensities = [], []
        for index, entry in enumerate(slices):
            chosen = picks[index]
            if chosen is None:
                points.extend(entry["points"])
                intensities.extend(entry["intensities"])
            else:
                points.extend([entry["points"][k] for k in chosen])
                intensities.extend([entry["intensities"][k] for k in chosen])
        return points, intensities
    target = slices[-1].get("pose")
    uncompensated = target is None or any(entry.get("pose") is None for entry in slices)
    target_inverse = None if uncompensated else np.linalg.inv(lidar_pose_matrix(target))
    point_parts, intensity_parts = [], []
    for index, entry in enumerate(slices):
        local = np.asarray(entry["points"], dtype=np.float64).reshape(-1, 3)
        intensity = np.asarray(entry["intensities"], dtype=np.float64)
        chosen = picks[index]
        if chosen is not None:
            local = local[chosen]
            intensity = intensity[chosen]
        if target_inverse is not None:
            relative = target_inverse @ lidar_pose_matrix(entry["pose"])
            local = local @ relative[:3, :3].T + relative[:3, 3]
        point_parts.append(local)
        intensity_parts.append(intensity)
    if not point_parts:
        return [], []
    # 整条链路只在发布出口物化一次：分片解码后保持 NumPy，抽稀/补偿/拼接都在
    # 数组上做，最后 round 一次再 tolist，省掉每片各自 tolist 的重复开销。
    points = np.round(np.concatenate(point_parts), 2).tolist()
    intensities = np.concatenate(intensity_parts).tolist()
    return points, intensities


def lidar_azimuth_bins(points, limit=512):
    """把一片回波压成 36 × 10° 的方位覆盖位图（1 = 该扇区有回波）。

    只抽样最多 512 个点：足够判定扇区覆盖，又不给传感器回调线程增加负担。
    方位取传感器局部 x/y（x 前向、y 右向），与点云坐标同一套约定。

    解码器现在直接交回 NumPy 数组，这里用 atan2 一次算完整批而不是逐点
    math.atan2：回调线程上每片省下 ~0.2 ms，也不会因 Python 循环把 GIL
    持有时间拉长。
    """
    covered = [0] * LIDAR_AZIMUTH_BINS
    total = len(points)
    if not total:
        return covered
    step = max(1, total // limit)
    try:
        import numpy as np
        sampled = np.asarray(points, dtype=np.float64)[::step]
        if sampled.ndim == 2 and sampled.shape[1] >= 2:
            angles = np.arctan2(sampled[:, 1], sampled[:, 0]) % (2.0 * math.pi)
            scale = LIDAR_AZIMUTH_BINS / (2.0 * math.pi)
            indices = (angles * scale).astype(np.int64) % LIDAR_AZIMUTH_BINS
            for bin_index in np.unique(indices).tolist():
                covered[int(bin_index)] = 1
            return covered
    except ImportError:  # pragma: no cover - NumPy ships with the backend
        pass
    for index in range(0, total, step):
        point = points[index]
        angle = math.atan2(point[1], point[0]) % (2.0 * math.pi)
        covered[int(angle * (LIDAR_AZIMUTH_BINS / (2.0 * math.pi))) % LIDAR_AZIMUTH_BINS] = 1
    return covered


def merge_lidar_sweep_histogram(histogram):
    """把一片的距离直方图并入当前圈（telemetry 用）。调用方持 lidar_lock。"""
    if histogram is None:
        return
    bins = histogram.get("bins") or ()
    if not state.lidar_sweep_bins:
        state.lidar_sweep_bins = [0] * len(bins)
    if len(state.lidar_sweep_bins) == len(bins):
        for index, value in enumerate(bins):
            state.lidar_sweep_bins[index] += value
        if state.lidar_sweep_histogram is None:
            state.lidar_sweep_histogram = {key: value for key, value in histogram.items() if key != "bins"}


def accumulate_lidar_slice(points, intensities, raw_count, histogram, pose, timestamp, source):
    """把逐 tick 的雷达分片拼成一整圈，返回可发布的整圈快照。

    CARLA 1.0 每个世界 tick 只投一片。只按测量时间戳切 0.1 s 旋转窗口并不可靠：
    解码跟不上 tick 时 CARLA 会丢片，实测一个窗口里经常只剩 2~3 片（15/36 个
    扇区），直接发布就是"半圈扫描"，10 Hz 换扇区看起来正好是用户报的"一直跳闪"。
    所以先按时间戳归窗，再用方位覆盖位图确认整圈真的扫完才发布；覆盖不足就继续
    累积（最多多等 LIDAR_SWEEP_MAX_WINDOWS 个窗口），确保每次发布的都是整圈。
    迟到的旧窗口分片属于已经发布的那圈，直接丢弃，绝不把正在累积的圈重置成半圈。

    传感器没有提供测量时间戳时，无法判定圈的边界，退回旧的「单帧即发布」语义，
    绝不把不同时刻的切片拼成一段未测得的扫描。
    """
    if timestamp is None:
        return {"slices": [{"points": points, "intensities": intensities, "pose": pose}],
                "raw_count": raw_count, "histogram": histogram, "pose": pose, "timestamp": None,
                "azimuth": [], "covered": None, "complete": False}
    window = int(math.floor(timestamp * lidar_rotation_frequency() + 1e-9))
    slice_azimuth = lidar_azimuth_bins(points)
    with state.lidar_lock:
        if not lidar_source_matches(source):
            return None
        current = state.lidar_sweep_window
        record = {"points": points, "intensities": intensities, "pose": pose}
        if current is None:
            state.lidar_sweep_window = window
            state.lidar_sweep_windows = 0
            state.lidar_sweep_first_timestamp = timestamp
            state.lidar_sweep_azimuth = slice_azimuth
            state.lidar_sweep_slices = [record]
            state.lidar_sweep_raw_count = raw_count
            state.lidar_sweep_bins = list((histogram.get("bins") if histogram is not None else None) or ())
            state.lidar_sweep_histogram = ({key: value for key, value in histogram.items() if key != "bins"}
                                           if histogram is not None else None)
            if pose is not None:
                state.lidar_sweep_pose = pose
            state.lidar_sweep_timestamp = timestamp
            return None
        if current == window:
            state.lidar_sweep_slices.append(record)
            state.lidar_sweep_raw_count += raw_count
            if len(state.lidar_sweep_azimuth) == LIDAR_AZIMUTH_BINS:
                state.lidar_sweep_azimuth = [1 if (a or b) else 0
                                             for a, b in zip(state.lidar_sweep_azimuth, slice_azimuth)]
            merge_lidar_sweep_histogram(histogram)
            if pose is not None:
                state.lidar_sweep_pose = pose
            state.lidar_sweep_timestamp = timestamp
            return None
        if window < current:
            # 迟到分片：属于已经发布出去的那一圈，丢弃而不是把当前圈重置成半圈。
            return None
        # 进入下一个旋转窗口：先判定已累积的这部分是否已经覆盖整圈。
        merged = [1 if (a or b) else 0 for a, b in zip(state.lidar_sweep_azimuth, slice_azimuth)]
        covered = sum(merged)
        state.lidar_sweep_windows += 1
        if covered < LIDAR_AZIMUTH_BINS and state.lidar_sweep_windows < LIDAR_SWEEP_MAX_WINDOWS:
            # 还有扇区没扫到：继续累积，绝不把半圈发布出去。
            state.lidar_sweep_window = window
            state.lidar_sweep_azimuth = merged
            state.lidar_sweep_slices.append(record)
            state.lidar_sweep_raw_count += raw_count
            merge_lidar_sweep_histogram(histogram)
            if pose is not None:
                state.lidar_sweep_pose = pose
            state.lidar_sweep_timestamp = timestamp
            return None
        completed = {
            "slices": state.lidar_sweep_slices,
            "raw_count": state.lidar_sweep_raw_count,
            "histogram": (dict(state.lidar_sweep_histogram, bins=list(state.lidar_sweep_bins))
                          if state.lidar_sweep_histogram is not None else None),
            "pose": state.lidar_sweep_pose,
            "timestamp": state.lidar_sweep_timestamp,
            "azimuth": list(state.lidar_sweep_azimuth),
            "covered": covered,
            "complete": covered >= LIDAR_AZIMUTH_BINS,
            "windows": state.lidar_sweep_windows,
            "span_s": (round(timestamp - state.lidar_sweep_first_timestamp, 3)
                       if state.lidar_sweep_first_timestamp is not None else None),
        }
        # 用当前这一片开启下一圈；上面的列表对象此时已只属于 completed。
        state.lidar_sweep_window = window
        state.lidar_sweep_windows = 0
        state.lidar_sweep_first_timestamp = timestamp
        state.lidar_sweep_azimuth = slice_azimuth
        state.lidar_sweep_slices = [record]
        state.lidar_sweep_raw_count = raw_count
        state.lidar_sweep_bins = list((histogram.get("bins") if histogram is not None else None) or ())
        state.lidar_sweep_histogram = ({key: value for key, value in histogram.items() if key != "bins"}
                                       if histogram is not None else None)
        state.lidar_sweep_pose = pose
        state.lidar_sweep_timestamp = timestamp
        return completed


def lidar_callback(data, sensor_id, parent_actor_id, generation, telemetry_source=None):
    """CARLA 激光雷达回调：缓存最新一整圈点云（传感器局部坐标，CARLA 左手系）。

    只做轻量工作：解析原始字节 + 按旋转窗口累积分片 + 均匀抽样到最多 60000 个
    真实回波。回调运行在 CARLA 传感器线程里，绝不能抛异常、不能做重型计算，
    否则会拖慢传感器回调甚至丢帧。

    坐标系约定：CARLA 用的是 UE 坐标系 x 前向、**y 右向**、z 向上，激光雷达点云
    位于 sensor 局部坐标系，方向与车辆坐标系一致。这一点用俯视相机做过实测校验：
    把点云按 `y > 0 → 车身右侧` 叠到自车正上方 45m 的俯视相机画面里，点正好落在
    右侧树冠上，所以 y 本身就是「右向」，**不能取负**。

    数据层保持 CARLA 原始方向，渲染层负责转换至 Three.js 坐标系。
    点的原点是 LiDAR 安装位置，不是地面；现有挂载相对自车 z=2.4m。
    """
    try:
        source = (sensor_id, parent_actor_id, generation)
        with state.lidar_lock:
            if not lidar_source_matches(source):
                return
        raw = getattr(data, "raw_data", None)
        if raw is None:
            raw = getattr(data, "data", None)
        if raw is None:
            return
        if telemetry_source is not None:
            record_raw_sensor("lidar", data, telemetry_source, raw)
        telemetry = globals().get("_sensor_telemetry")
        histogram = telemetry.lidar_histogram(telemetry_source) if telemetry is not None and telemetry_source is not None else None
        points, intensities, raw_count = (decode_lidar_frame(raw, histogram=histogram)
                                         if histogram is not None else decode_lidar_frame(raw))
        measurement_pose, measurement_timestamp = lidar_measurement_metadata(data)
        sweep = accumulate_lidar_slice(points, intensities, raw_count, histogram,
                                      measurement_pose, measurement_timestamp, source)
        if sweep is None:
            return
        limit = min(LIDAR_WIRE_POINTS, LIDAR_MAX_POINTS)
        # 按片配额抽稀：每个有回波的分片至少留一个点，稀疏扇区不会整段被抽没，
        # 每圈上线点数也贴近固定预算，密度不会忽高忽低。
        merged_points, merged_intensities = merge_lidar_slices(sweep["slices"], limit)
        points, intensities = sample_lidar_sweep(merged_points, merged_intensities, limit)
        raw_count = sweep["raw_count"]
        with state.lidar_lock:
            # Parsing can overlap a sensor replacement. Recheck at publication.
            if not lidar_source_matches(source):
                return
            state.lidar_points = points
            state.lidar_intensities = intensities
            state.lidar_raw_count = raw_count
            state.lidar_measurement_pose = sweep["pose"]
            state.lidar_measurement_timestamp = sweep["timestamp"]
            # 把这一圈的完整度一并发布：前端据此判断能否只画最新一圈（整圈替换），
            # 而不是把 2~3 圈近似重复的点叠在一起（那本身就是闪的一部分）。
            state.lidar_sweep_report = {
                "complete": bool(sweep.get("complete")),
                "slices": len(sweep.get("slices") or ()),
                "covered_bins": sweep.get("covered"),
                "bins": LIDAR_AZIMUTH_BINS,
                "windows": sweep.get("windows"),
                "span_s": sweep.get("span_s"),
            }
            state.lidar_updated_at = time.time()
            state.lidar_frame += 1
        telemetry = globals().get("_sensor_telemetry")
        if telemetry is not None and telemetry_source is not None:
            telemetry.record("lidar", telemetry_source, data, points=points, raw_count=raw_count,
                             histogram=sweep["histogram"] if sweep["histogram"] is not None else histogram)
    except Exception as exc:
        telemetry = globals().get("_sensor_telemetry")
        if telemetry is not None and telemetry_source is not None:
            telemetry.mark_error("lidar", str(exc), telemetry_source)
        log_backend_exception("lidar_callback", exc)


