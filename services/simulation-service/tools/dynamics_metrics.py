"""Numerical checks for one P1-1 experiment (HIL baseline §4).

All times are seconds from the original request. A pair passing these checks
does not establish provenance, independent holdout coverage or road calibration.
"""
from __future__ import annotations

from bisect import bisect_left
import math


LATERAL = ("step", "slalom", "steady")
LONGITUDINAL = ("acceleration", "coast", "brake", "emergency")
_EPS_S = 1e-9  # Decimal timestamp representation only, never a metric tolerance.


def _finite(x):
    try:
        return type(x) in (float, int) and math.isfinite(x)
    except OverflowError:
        return False


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


class _Trace:
    def __init__(self, samples, native):
        _require(isinstance(samples, list) and len(samples) >= 2, "轨迹缺失或样本不足")
        self.samples = samples
        self.times = []
        for index, row in enumerate(samples):
            _require(isinstance(row, dict) and _finite(row.get("tS")), f"时钟无效 {index}")
            t = row["tS"]
            if not index:
                _require(t == 0, "轨迹必须从已登记触发时刻 tS=0 开始")
            else:
                dt = t - self.times[-1]
                _require(dt > 0, f"时钟不递增 {index}")
                if native:
                    _require(abs(t - .05 * index) <= 1e-6, f"仿真时钟不符合 20 Hz 固定步长 {index}")
                else:
                    _require(dt <= .01 + _EPS_S, f"参考轨迹低于 100 Hz 或缺少样本 {index}")
            self.times.append(t)

    def signal(self, key):
        values = [row.get(key) for row in self.samples]
        missing = sum(not _finite(x) for x in values)
        _require(not missing, f"{key} 缺少 {missing} 个有效样本")
        if key in ("speedMps", "distanceM", "brakePressureKPa"):
            _require(min(values) >= 0, f"{key} 不能为负")
        return values

    def at(self, values, t):
        """Piecewise linear alignment, no phase search or extrapolation."""
        i = bisect_left(self.times, t)
        if i < len(values) and self.times[i] == t:
            return values[i]
        if i == len(values) and t - self.times[-1] <= _EPS_S:
            return values[-1]
        _require(0 < i < len(values), f"轨迹未覆盖 tS={t:g}")
        fraction = (t - self.times[i - 1]) / (self.times[i] - self.times[i - 1])
        return values[i - 1] + (values[i] - values[i - 1]) * fraction

    def crossing(self, values, target, rising=True):
        for i, (a, b) in enumerate(zip(values, values[1:])):
            crossed = a < target <= b if rising else a > target >= b
            if crossed:
                dt = self.times[i + 1] - self.times[i]
                return self.times[i] + dt * ((target - a) / (b - a))
        raise ValueError(f"记录内未达到目标值 {target:g}")

    def stop(self):
        speed, distance = self.signal("speedMps"), self.signal("distanceM")
        _require(distance[0] == 0 and all(x <= y for x, y in zip(distance, distance[1:])),
                 "距离必须从零开始并累计递增")
        first = None
        for i, value in enumerate(speed):
            if value >= .1:
                first = None
            elif first is None:
                first = i
            elif self.times[i] - self.times[first] >= .5 - _EPS_S:
                _require(distance[first] > 0, "停车距离无效")
                return {"stopTimeS": self.times[first], "stoppingDistanceM": distance[first]}
        raise ValueError("没有连续 0.5 秒低于 0.1 m/s")

    def pressure(self):
        p = self.signal("brakePressureKPa")
        start = self.times[-1] - .5
        _require(start > 0, "制动压力轨迹不含 0.5 秒稳态区间")
        # Time-weighted mean over the last half second, including both endpoints.
        i = bisect_left(self.times, start)
        times = [start, *self.times[i:]]
        values = [self.at(p, start), *p[i:]]
        integral = math.fsum((b - a) * (v + u) / 2
                             for a, b, u, v in zip(times, times[1:], values, values[1:]))
        steady = integral / .5
        _require(_finite(steady) and steady > 0 and p[0] < .1 * steady and min(values) >= .9 * steady,
                 "制动初压不低于稳态值的 10% 或末段未持续达到稳态值的 90%")
        return {"steadyPressureKPa": steady,
                "pressure10Ms": self.crossing(p, .1 * steady) * 1000,
                "pressure90Ms": self.crossing(p, .9 * steady) * 1000}

    def gain(self, release):
        wheel, yaw = self.signal("roadWheelDeg"), self.signal("yawRateDegS")
        _require(release >= 1 and self.times[-1] >= release, "缺少稳态转向结束前最后一秒")
        valid = [i for i, t in enumerate(self.times) if release - 1 <= t < release and wheel[i] != 0]
        _require(valid and all(wheel[i] * wheel[valid[0]] > 0 for i in valid),
                 "稳态窗口没有一致的非零路轮转角方向")
        # The two means have the same sample count.
        gain = math.fsum(yaw[i] for i in valid) / math.fsum(wheel[i] for i in valid)
        _require(_finite(gain), "横摆增益无效")
        return gain


def _curve(sim, ref, key, end, limit):
    _require(ref.times[-1] >= end - _EPS_S and sim.times[-1] >= end - _EPS_S,
             f"{key} 未覆盖完整评估窗口")
    x, y = sim.signal(key), ref.signal(key)
    times = [t for t in ref.times if t <= end]
    if end - times[-1] > _EPS_S:
        times.append(end)
    errors = [abs(sim.at(x, t) - ref.at(y, t)) for t in times]
    ordered = sorted(errors)
    n = len(ordered)
    rmse = math.sqrt(math.fsum(d * d for d in errors) / n)
    _require(_finite(rmse), f"误差无法表示 {key}")
    above = [t for t, d in zip(times, errors) if d > limit]
    # Keep the actual bracketing frames for off-tick errors. Do not assign
    # a point between two ticks to a single physical frame.
    def frames(t):
        end_index = min(len(sim.times) - 1, bisect_left(sim.times, t))
        start_index = end_index if abs(sim.times[end_index] - t) < _EPS_S else end_index - 1
        return [sim.samples[i].get("frame") for i in range(start_index, end_index + 1)]
    # Pointwise exceedances are diagnostics only. The registered limit is on RMSE.
    return rmse, {"sampleCount": n, "meanAbs": math.fsum(errors) / n,
                  "p95Abs": ordered[math.ceil(n * .95) - 1], "p99Abs": ordered[math.ceil(n * .99) - 1],
                  "maxAbs": ordered[-1], "worstAtS": times[errors.index(ordered[-1])],
                  "aboveLimitCount": len(above), "aboveLimitAtS": above,
                  "aboveLimitFrames": [frames(t) for t in above]}


def evaluate_case(case, samples, reference=None, uncertainty=None):
    """Score one trace pair. Uncertainties are keyed by metric, in its own unit."""
    metrics, reasons = {}, []
    result = {"status": "blocked", "reasons": reasons, "metrics": metrics,
              "simulation": {}, "reference": {}, "productionAccepted": False,
              "referenceSource": "missing" if reference is None else "unverified"}
    kind = case.get("maneuver") if isinstance(case, dict) else None
    if kind not in LONGITUDINAL + LATERAL or case.get("speedKph") not in (20, 40, 60):
        reasons.append("动作或速度不符合试验计划")
        return result
    speed = case["speedKph"]
    release = case.get("releaseS")
    if kind in LATERAL and (speed != 40 or not _finite(release) or release <= 0):
        reasons.append("横向工况必须为 40 km/h 且 releaseS 为正")
        return result
    traces = {}
    for label, rows in (("simulation", samples), ("reference", reference)):
        source = "仿真" if label == "simulation" else "参考"
        summary = result[label]
        try:
            trace = _Trace(rows, native=label == "simulation")
            traces[label] = trace
            summary.update(sampleCount=len(rows), durationS=trace.times[-1])
            fields = ["speedMps"]
            if kind in LONGITUDINAL:
                fields.append("accelMps2")
            if kind in ("brake", "emergency"):
                fields.extend(("distanceM", "brakePressureKPa"))
            if kind in LATERAL:
                fields.extend(("roadWheelDeg", "yawRateDegS", "sideslipDeg", "lateralAccelMps2"))
            summary["missing"] = {k: sum(not _finite(r.get(k)) for r in rows) for k in fields}
        except ValueError as error:
            reasons.append(f"{source} · {error}")
            continue
        try:
            velocities = trace.signal("speedMps")
            expected = 0 if kind == "acceleration" else speed
            initial_speed = velocities[0] * 3.6
            _require(_finite(initial_speed), "初速不是有限值")
            summary["initialSpeedKph"] = initial_speed
            _require(abs(summary["initialSpeedKph"] - expected) <= .5, "初速超出 ±0.5 km/h")
            if kind == "acceleration":
                summary["accelerationTimeS"] = trace.crossing(velocities, speed / 3.6)
            elif kind == "coast":
                summary["coastTimeS"] = trace.crossing(velocities, speed / 3.6 * .8, rising=False)
            elif kind in ("brake", "emergency"):
                summary.update(trace.stop())
        except (ValueError, ArithmeticError) as error:
            reasons.append(f"{source} · {error}")
        try:
            if kind in ("brake", "emergency"):
                summary.update(trace.pressure())
            elif kind in LATERAL:
                angle = trace.signal("roadWheelDeg")
                _require(any(angle), "没有观测到路轮转角")
                first = next(value for value in angle if value)
                _require(case.get("direction") in (-1, 1) and first * case["direction"] > 0,
                         "路轮首次非零转角与工况方向不符")
                if kind == "slalom":
                    _require(min(angle) < 0 < max(angle), "蛇形工况缺少转向方向变化")
                if kind == "steady":
                    summary["yawGain"] = trace.gain(release)
        except (ValueError, ArithmeticError) as error:
            reasons.append(f"{source} · {error}")

    def record(name, unit, limit, *, signal=None, event=None, relative=False):
        u = uncertainty.get(name) if isinstance(uncertainty, dict) else None
        metric = metrics[name] = {"unit": unit, "limit": limit, "value": None, "status": "blocked",
                                   "uncertainty": u if _finite(u) else None}
        try:
            _require(len(traces) == 2, "缺少有效的仿真与参考配对")
            if signal:
                sim, ref = traces["simulation"], traces["reference"]
                end = release + 2 if kind in LATERAL else sim.times[-1]
                value, stats = _curve(sim, ref, signal, end, limit)
                metric.update(stats)
            else:
                a, b = result["simulation"].get(event), result["reference"].get(event)
                _require(a is not None and b is not None, f"缺少有效的 {event}")
                value = abs(a - b)
                if relative:
                    _require(b != 0, "参考值为零，无法计算相对误差")
                    value = 100 * value / abs(b)
            _require(_finite(value), "误差不是有限值")
            metric["value"] = value
            if value > limit:
                metric["status"] = "fail"
                reasons.append(f"{name} · 原始误差超过限值")
            _require(_finite(u) and 0 <= u <= limit / 3, "不确定度缺失、无效或超过限值三分之一")
            guarded = value + u
            metric["guardedValue"] = guarded
            if guarded > limit and value <= limit:
                reasons.append(f"{name} · 误差加不确定度超过限值")
            metric["status"] = "pass" if guarded <= limit else "fail"
        except (ValueError, ArithmeticError) as error:
            reasons.append(f"{name} · {error}")

    if kind in LONGITUDINAL:
        record("speedRmseMps", "m/s", .5, signal="speedMps")
        record("accelRmseMps2", "m/s²", .5, signal="accelMps2")
        if kind == "coast":
            record("coastTimeErrorPct", "%", 10., event="coastTimeS", relative=True)
        if kind in ("brake", "emergency"):
            distance = result["reference"].get("stoppingDistanceM")
            limit = max(.5, .1 * distance) if distance is not None else None
            record("stoppingDistanceErrorM", "m", limit, event="stoppingDistanceM")
            record("pressure10ErrorMs", "ms", 50., event="pressure10Ms")
            record("pressure90ErrorMs", "ms", 50., event="pressure90Ms")
    else:
        record("roadWheelRmseDeg", "°", .5, signal="roadWheelDeg")
        record("yawRateRmseDegS", "°/s", 1., signal="yawRateDegS")
        record("sideslipRmseDeg", "°", .5, signal="sideslipDeg")
        if kind == "steady":
            record("yawGainErrorPct", "%", 5., event="yawGain", relative=True)
    if any(metric["status"] == "fail" for metric in metrics.values()):
        result["status"] = "fail"
    elif not reasons:
        result["status"] = "pass"
    return result
