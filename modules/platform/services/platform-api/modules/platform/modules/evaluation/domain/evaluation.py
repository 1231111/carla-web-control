"""P17 evaluation engine — pure functions (no FastAPI, no I/O).

Implements spec §9: metric definitions, rule versions, the judgement
engine and the completeness check. All data comes from real records only:

- replay frames (P15 archive): safety / control / dynamics / trajectory /
  sim rate — the primary per-run source;
- run history entries (P13): collisions / near misses / BSM VUT count /
  sim rate fallback;
- the live sensor scan + step/latency stats: only valid while the live
  run is still the evaluated run (liveMatches); otherwise those metrics
  are inconclusive — a scan taken later belongs to another run and must
  never be attributed to this one;
- node info at evaluation time: point-in-time system metrics.

Iron rule (spec §9): missing or incomplete data for a metric is
"inconclusive", never a pass. A required metric that is inconclusive
makes the overall verdict "incomplete"; a required failure makes it
"failed". A value judged on partial data is inconclusive unless it
already failed (an observed failure stays a failure).

Thresholds: every numeric threshold below is OUR proposal (A14
precedent) unless the note says the requirement book gives the number.
The book gives only: friction 0.1–0.9, >= 4 connected vehicles (BSM),
single-scene >= 60 fps (a hardware requirement; the code-side proxy is
mean step time < 5 ms, A14). Never cite a proposal threshold as a spec
requirement.
"""

from __future__ import annotations

import math

from modules.data_storage.modules.data_center.contracts.carla_raw_sensors import raw_sensor_samples
from modules.simulation.api.ports import carla_collision_evidence as _port_simulation_carla_collision_evidence
native_collision_count = _port_simulation_carla_collision_evidence.native_collision_count
from modules.data_storage.modules.replay.api.ports import carla_run_archive as _port_replay_carla_run_archive
ANGLE_REFERENCE = _port_replay_carla_run_archive.ANGLE_REFERENCE
replay_velocity_angles = _port_replay_carla_run_archive.replay_velocity_angles
from modules.simulation.api.ports import sensor_fault_evidence as _port_simulation_sensor_fault_evidence
fault_coverage = _port_simulation_sensor_fault_evidence.fault_coverage
from modules.simulation.api.ports import run_traffic as _port_simulation_run_traffic
traffic_coverage = _port_simulation_run_traffic.traffic_coverage

GRAVITY = 9.81
# Road-wheel steer angle at full lock (BicycleParams.max_steer_rad default).
MAX_STEER_RAD = 0.55
# Minimum qualifying frames for a statistics-based metric.
MIN_SAMPLE_FRAMES = 10

# ---------------------------------------------------------------------------
# Metric registry (rule v1 seed)
# ---------------------------------------------------------------------------
# rule: "eq" value == threshold | "le" value <= threshold |
#       "ge" value >= threshold | "abs_dev_le" |value - 1| <= threshold.
# type: "count" | "number". validity: "valid" | "deprecated".

DEFAULT_METRICS: list[dict] = [
    {
        "id": "safety.collisions", "category": "safety", "name": "碰撞总数",
        "type": "count",
        "description": "Run 全程累计碰撞次数（回放末帧累计值，缺回放时取 Run 历史）。",
        "dataSource": "回放帧 collisions / Run 历史",
        "formula": "末帧 collisions",
        "unit": "次", "threshold": 0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "safety.near_misses", "category": "safety", "name": "近碰总数",
        "type": "count",
        "description": "Run 全程累计近碰次数（回放末帧累计值，缺回放时取 Run 历史）。",
        "dataSource": "回放帧 nearMisses / Run 历史",
        "formula": "末帧 nearMisses",
        "unit": "次", "threshold": 0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "safety.min_ttc", "category": "safety", "name": "最小碰撞时间",
        "type": "number",
        "description": "全程最小 TTC：逐帧按最近 NPC 的接近速度计算，"
                       "与仿真 _update_ttc 同法（速度由位姿速度与偏航角还原）。"
                       "无接近 encounter 时无法判定。",
        "dataSource": "回放帧（自车与 NPC 位姿/速度）",
        "formula": "min(dist / closing)，closing > 0.1 m/s 的帧",
        "unit": "s", "threshold": 2.0, "rule": "ge", "validity": "valid",
    },
    {
        "id": "safety.min_nearest_distance", "category": "safety",
        "name": "最近 NPC 最小距离",
        "type": "number",
        "description": "全程自车与最近 NPC 的最小距离。",
        "dataSource": "回放帧（自车与 NPC 位姿）",
        "formula": "min(最近 NPC 距离)",
        "unit": "m", "threshold": 2.0, "rule": "ge", "validity": "valid",
    },
    {
        "id": "trajectory.participants_finished_ratio",
        "category": "trajectory", "name": "参与者轨迹完成率",
        "type": "number",
        "description": "已触发参与者中走完轨迹（finished）的比例；"
                       "无已触发参与者时无法判定。",
        "dataSource": "回放帧（参与者 active/finished）",
        "formula": "finished 数 / 已触发数",
        "unit": "比率", "threshold": 1.0, "rule": "ge", "validity": "valid",
    },
    {
        "id": "control.steer_smoothness", "category": "control",
        "name": "转向角速度均方根",
        "type": "number",
        "description": "前轮转角变化率的均方根（回放 steer 为归一化值，"
                       "×0.55 rad 换算为前轮转角）。",
        "dataSource": "回放帧（ego.steer）",
        "formula": "RMS(d(steerDeg)/dt)",
        "unit": "°/s", "threshold": 60.0, "rule": "le", "validity": "valid",
    },
    {
        "id": "control.accel_smoothness", "category": "control",
        "name": "加加速度均方根",
        "type": "number",
        "description": "纵向加速度变化率（jerk）的均方根。",
        "dataSource": "回放帧（ego.accel）",
        "formula": "RMS(d(accel)/dt)",
        "unit": "m/s³", "threshold": 5.0, "rule": "le", "validity": "valid",
    },
    {
        "id": "control.max_accel", "category": "control",
        "name": "最大加速度幅值",
        "type": "number",
        "description": "全程 |加速度| 的最大值。",
        "dataSource": "回放帧（ego.accel）",
        "formula": "max(|accel|)",
        "unit": "m/s²", "threshold": 3.5, "rule": "le", "validity": "valid",
    },
    {
        "id": "dynamics.yaw_gain_ratio", "category": "dynamics",
        "name": "横摆增益比（实测/理论）",
        "type": "number",
        "description": "稳态段实测横摆增益（偏航角速度/前轮转角）中位数"
                       "与线性自行车模型理论稳态增益之比；阈值沿用 A14"
                       "（偏差 ≤5%，10 m/s 工况）——此处按每帧速度逐帧"
                       "算理论值。运动学模型或稳态样本不足时无法判定。",
        "dataSource": "回放帧（偏航角/速度/转向）+ Run 绑定动力学参数",
        "formula": "median(实测增益 / 理论增益)",
        "unit": "比率", "threshold": 0.05, "rule": "abs_dev_le",
        "validity": "valid",
    },
    {
        "id": "dynamics.braking_distance", "category": "dynamics",
        "name": "制动距离比（实测/理论）",
        "type": "number",
        "description": "制动到停的制动段实测距离与理论值 v0²/(2·μ·g·0.8)"
                       "之比，阈值沿用 A14（偏差 ≤10%）。无制动到停的"
                       "制动段时无法判定。",
        "dataSource": "回放帧（速度/制动/摩擦系数）",
        "formula": "实测距离 / 理论距离",
        "unit": "比率", "threshold": 0.10, "rule": "abs_dev_le",
        "validity": "valid",
    },
    {
        "id": "perception.lidar_range_rmse", "category": "perception",
        "name": "LiDAR 测距 RMSE",
        "type": "number",
        "description": "终态时刻实时扫描的 LiDAR 测距误差统计；"
                       "阈值沿用 A14（≤0.15 m）。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 errorStats.lidarRange",
        "formula": "扫描 RMSE",
        "unit": "m", "threshold": 0.15, "rule": "le", "validity": "valid",
    },
    {
        "id": "perception.radar_range_rmse", "category": "perception",
        "name": "雷达测距 RMSE",
        "type": "number",
        "description": "终态时刻实时扫描的雷达测距误差统计；阈值沿用 A14（≤0.30 m）。"
                       "仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 errorStats.radarRange",
        "formula": "扫描 RMSE",
        "unit": "m", "threshold": 0.30, "rule": "le", "validity": "valid",
    },
    {
        "id": "perception.radar_velocity_rmse", "category": "perception",
        "name": "雷达径向速度 RMSE",
        "type": "number",
        "description": "终态时刻实时扫描的雷达径向速度误差统计；"
                       "阈值沿用 A14（≤0.60 m/s）。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 errorStats.radarRadialVelocity",
        "formula": "扫描 RMSE",
        "unit": "m/s", "threshold": 0.60, "rule": "le", "validity": "valid",
    },
    {
        "id": "perception.camera_bearing_rmse", "category": "perception",
        "name": "摄像头方位角 RMSE",
        "type": "number",
        "description": "终态时刻实时扫描的摄像头方位角误差统计；"
                       "阈值沿用 A14（≤1.0°）。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 errorStats.cameraBearingDeg",
        "formula": "扫描 RMSE",
        "unit": "°", "threshold": 1.0, "rule": "le", "validity": "valid",
    },
    {
        "id": "localization.gnss_position_rmse", "category": "localization",
        "name": "GNSS 定位 RMSE",
        "type": "number",
        "description": "终态时刻实时扫描的 GNSS 位置误差统计；"
                       "仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 errorStats.gnssPosition",
        "formula": "扫描 RMSE",
        "unit": "m", "threshold": 0.5, "rule": "le", "validity": "valid",
    },
    {
        "id": "localization.imu_accel_rmse", "category": "localization",
        "name": "IMU 加速度 RMSE",
        "type": "number",
        "description": "终态时刻实时扫描的 IMU 加速度误差统计；"
                       "仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 errorStats.imuAccel",
        "formula": "扫描 RMSE",
        "unit": "m/s²", "threshold": 0.5, "rule": "le", "validity": "valid",
    },
    {
        "id": "localization.ultrasonic_range_rmse", "category": "localization",
        "name": "超声波测距 RMSE",
        "type": "number",
        "description": "终态时刻实时扫描的超声波测距误差统计；"
                       "仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 errorStats.ultrasonicRange",
        "formula": "扫描 RMSE",
        "unit": "m", "threshold": 0.15, "rule": "le", "validity": "valid",
    },
    {
        "id": "execution.sim_rate_hz", "category": "execution",
        "name": "仿真帧率",
        "type": "number",
        "description": "回放帧数 / 时长；缺回放时取 Run 历史 frames / simulationTime。"
                       "标称 20 Hz，允许定时抖动。",
        "dataSource": "回放帧 / Run 历史",
        "formula": "帧数 / 仿真时长",
        "unit": "Hz", "threshold": 19.0, "rule": "ge", "validity": "valid",
    },
    {
        "id": "execution.step_time_mean_ms", "category": "execution",
        "name": "平均单步耗时",
        "type": "number",
        "description": "实时步耗时统计均值；阈值沿用 A14（<5 ms，即 impliedMaxFps >60，"
                       "为 §2.9.1 单场景 ≥60fps 的代码侧代理指标）。统计窗口"
                       "为最近 1000 步（跨 Run 共享），仅当实时状态仍属本 Run 时有效。",
        "dataSource": "实时步耗时统计 step_time_stats",
        "formula": "最近 1000 步耗时均值",
        "unit": "ms", "threshold": 5.0, "rule": "le", "validity": "valid",
    },
    {
        "id": "execution.closed_loop_latency_ms", "category": "execution",
        "name": "闭环指令延迟均值",
        "type": "number",
        "description": "实时闭环指令延迟统计均值；仅当实时状态仍属本 Run 时有效。",
        "dataSource": "实时延迟统计 latency_stats",
        "formula": "最近 1000 条延迟均值",
        "unit": "ms", "threshold": 10.0, "rule": "le", "validity": "valid",
    },
    {
        "id": "execution.bsm_vut_count", "category": "execution",
        "name": "BSM 网联车辆数",
        "type": "count",
        "description": "参与 BSM 生成的网联车辆数；阈值 4 为需求书 §2.4 原文"
                       "（至少 4 辆网联车）。",
        "dataSource": "Run 历史 bsmVutCount",
        "formula": "bsmVutCount",
        "unit": "辆", "threshold": 4, "rule": "ge", "validity": "valid",
    },
    {
        "id": "sensor.lidar_completeness", "category": "sensor",
        "name": "LiDAR 数据完整率",
        "type": "number",
        "description": "终态时刻实时扫描的 LiDAR 分区有数据且状态正常为 1，"
                       "否则为 0。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 lidar 分区",
        "formula": "有数据且 ok ? 1 : 0",
        "unit": "比率", "threshold": 1.0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "sensor.radar_completeness", "category": "sensor",
        "name": "雷达数据完整率",
        "type": "number",
        "description": "终态时刻实时扫描的雷达分区有数据且状态正常为 1，"
                       "否则为 0。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 radar 分区",
        "formula": "有数据且 ok ? 1 : 0",
        "unit": "比率", "threshold": 1.0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "sensor.camera_completeness", "category": "sensor",
        "name": "摄像头数据完整率",
        "type": "number",
        "description": "终态时刻实时扫描的摄像头分区有数据且状态正常为 1，"
                       "否则为 0。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 camera 分区",
        "formula": "有数据且 ok ? 1 : 0",
        "unit": "比率", "threshold": 1.0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "sensor.gnss_completeness", "category": "sensor",
        "name": "GNSS 数据完整率",
        "type": "number",
        "description": "终态时刻实时扫描的 GNSS 分区有数据且状态正常为 1，"
                       "否则为 0。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 gnss 分区",
        "formula": "有数据且 ok ? 1 : 0",
        "unit": "比率", "threshold": 1.0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "sensor.imu_completeness", "category": "sensor",
        "name": "IMU 数据完整率",
        "type": "number",
        "description": "终态时刻实时扫描的 IMU 分区有数据且状态正常为 1，"
                       "否则为 0。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 imu 分区",
        "formula": "有数据且 ok ? 1 : 0",
        "unit": "比率", "threshold": 1.0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "sensor.ultrasonic_completeness", "category": "sensor",
        "name": "超声波数据完整率",
        "type": "number",
        "description": "终态时刻实时扫描的超声波分区有数据且状态正常为 1，"
                       "否则为 0。仅当实时状态仍属本 Run 时有效。",
        "dataSource": "终态时刻实时传感器扫描 ultrasonic 分区",
        "formula": "有数据且 ok ? 1 : 0",
        "unit": "比率", "threshold": 1.0, "rule": "eq", "validity": "valid",
    },
    {
        "id": "system.memory_usage_pct", "category": "system",
        "name": "内存占用率",
        "type": "number",
        "description": "测评时刻节点内存占用率（/proc/meminfo）；"
                       "为测评时刻的节点快照，非 Run 全程统计。读不到时无法判定。",
        "dataSource": "测评时刻节点信息",
        "formula": "(MemTotal - MemAvailable) / MemTotal × 100",
        "unit": "%", "threshold": 90.0, "rule": "le", "validity": "valid",
    },
    {
        "id": "system.cpu_load_ratio", "category": "system",
        "name": "CPU 负载比",
        "type": "number",
        "description": "测评时刻 1 分钟平均负载 / CPU 核数；"
                       "为测评时刻的节点快照，非 Run 全程统计。读不到时无法判定。",
        "dataSource": "测评时刻节点信息",
        "formula": "loadavg(1min) / cpuCount",
        "unit": "比率", "threshold": 1.0, "rule": "le", "validity": "valid",
    },
]

# Rule v1: all metrics, required subset (safety / control / sim rate).
# Required metrics decide the verdict; optional ones are reported but do
# not drag the verdict down (A117).
DEFAULT_RULE_METRICS: list[str] = [m["id"] for m in DEFAULT_METRICS]
DEFAULT_RULE_REQUIRED: list[str] = [
    "safety.collisions",
    "safety.near_misses",
    "safety.min_ttc",
    "safety.min_nearest_distance",
    "control.steer_smoothness",
    "control.accel_smoothness",
    "control.max_accel",
    "execution.sim_rate_hz",
]

# Planning metrics are NOT defined in v1: the Demo algorithm exposes no
# planner output (no plan / trajectory reference), so there is no honest
# data source. They can be added by a later rule version (A117).


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def _num(value) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _frames_sorted(frames: list[dict] | None) -> list[dict]:
    if not frames:
        return []
    return sorted(frames, key=lambda f: f.get("frameId") or 0)


def _vel_xy(speed, yaw_deg) -> tuple[float, float]:
    yaw = math.radians(yaw_deg or 0.0)
    return (speed or 0.0) * math.cos(yaw), (speed or 0.0) * math.sin(yaw)


def _ttc_for_frame(frame: dict) -> tuple[float | None, float | None]:
    """Replicate DemoSimulation._update_ttc from one replay frame.

    Returns (ttc seconds or None, nearest NPC distance or None).
    NPC/ego velocities are reconstructed from speed + yaw (degrees).
    """
    ego = frame.get("ego") or {}
    ex, ey = _num(ego.get("x")), _num(ego.get("y"))
    if ex is None or ey is None:
        return None, None
    evx, evy = _vel_xy(_num(ego.get("speed")), _num(ego.get("yaw")))
    best = None
    best_dist = math.inf
    for npc in frame.get("npcs") or []:
        nx, ny = _num(npc.get("x")), _num(npc.get("y"))
        if nx is None or ny is None:
            continue
        dist = math.hypot(nx - ex, ny - ey)
        if dist < best_dist:
            best_dist = dist
            best = (npc, nx - ex, ny - ey, dist)
    if best is None:
        return None, None
    npc, dx, dy, dist = best
    nvx, nvy = _vel_xy(_num(npc.get("speed")), _num(npc.get("yaw")))
    if dist < 1e-9:
        return None, dist
    ux, uy = dx / dist, dy / dist
    closing = (evx - nvx) * ux + (evy - nvy) * uy
    ttc = dist / closing if closing > 0.1 else None
    return ttc, dist


def _theory_yaw_gain(vx: float, params: dict) -> float | None:
    """Steady-state yaw gain r_ss/delta (1/s) for the linear bicycle model.

    Same formula as BicycleModel.steady_state_yaw_gain (dynamics.py):
    (vx / L) / (1 + k_us * vx^2 / (g * L)), k_us = wf/Cf - wr/Cr.
    params are BicycleParams field names (bound run params override the
    defaults); unknown keys are ignored.
    """
    mass = _num(params.get("mass")) or 1500.0
    wheelbase = _num(params.get("wheelbase")) or 2.8
    lf = _num(params.get("lf")) or 1.2
    lr = _num(params.get("lr")) or 1.6
    cf = _num(params.get("cornering_front")) or 80000.0
    cr = _num(params.get("cornering_rear")) or 80000.0
    if wheelbase <= 0 or cf <= 0 or cr <= 0:
        return None
    w = mass * GRAVITY
    wf = w * lr / wheelbase
    wr = w * lf / wheelbase
    k_us = wf / cf - wr / cr
    return (vx / wheelbase) / (1.0 + k_us * vx * vx / (GRAVITY * wheelbase))


def judge(value: float | None, threshold, rule: str) -> bool | None:
    """Judge one measured value against a threshold. None value -> None."""
    if value is None or threshold is None:
        return None
    if rule == "eq":
        return value == threshold
    if rule == "le":
        return value <= threshold
    if rule == "ge":
        return value >= threshold
    if rule == "abs_dev_le":
        return abs(value - 1.0) <= threshold
    return None


# ---------------------------------------------------------------------------
# Per-category computation from replay frames
# ---------------------------------------------------------------------------

def compute_safety(frames: list[dict], history: dict | None) -> dict:
    """collisions / near misses (last frame, history fallback), min TTC,
    min nearest distance. Returns {metric_id: (value, data_status, detail)}.
    """
    frames = _frames_sorted(frames)
    out: dict[str, tuple] = {}
    if frames:
        last = frames[-1]
        out["safety.collisions"] = (
            _num(last.get("collisions")), "complete", "")
        out["safety.near_misses"] = (
            _num(last.get("nearMisses")), "complete", "")
    elif history is not None:
        out["safety.collisions"] = (
            _num(history.get("collisions")), "complete",
            "无回放，取自 Run 历史")
        out["safety.near_misses"] = (
            _num(history.get("nearMisses")), "complete",
            "无回放，取自 Run 历史")
    else:
        out["safety.collisions"] = (None, "missing", "无回放且无 Run 历史")
        out["safety.near_misses"] = (None, "missing", "无回放且无 Run 历史")
    if not frames:
        out["safety.min_ttc"] = (None, "missing", "无回放帧")
        out["safety.min_nearest_distance"] = (None, "missing", "无回放帧")
        return out
    ttcs: list[float] = []
    dists: list[float] = []
    for frame in frames:
        ttc, dist = _ttc_for_frame(frame)
        if ttc is not None:
            ttcs.append(ttc)
        if dist is not None:
            dists.append(dist)
    if dists:
        out["safety.min_nearest_distance"] = (
            round(min(dists), 3), "complete", "")
    else:
        out["safety.min_nearest_distance"] = (
            None, "incomplete", "运行中无 NPC")
    if ttcs:
        out["safety.min_ttc"] = (round(min(ttcs), 3), "complete", "")
    else:
        out["safety.min_ttc"] = (
            None, "incomplete",
            "运行中无接近 encounter（无 NPC 或无接近速度）")
    return out


def compute_control(frames: list[dict]) -> dict:
    """Steer-rate RMS (deg/s), jerk RMS (m/s^3), max |accel| (m/s^2)."""
    frames = _frames_sorted(frames)
    if not frames:
        return {
            "control.steer_smoothness": (None, "missing", "无回放帧"),
            "control.accel_smoothness": (None, "missing", "无回放帧"),
            "control.max_accel": (None, "missing", "无回放帧"),
        }
    steer_rates: list[float] = []
    jerks: list[float] = []
    max_accel: float | None = None
    prev = None
    for frame in frames:
        ego = frame.get("ego") or {}
        steer = _num(ego.get("steer"))
        accel = _num(ego.get("accel"))
        sim_time = _num(frame.get("simTime"))
        if accel is not None:
            max_accel = abs(accel) if max_accel is None else max(max_accel, abs(accel))
        if prev is not None:
            p_ego, p_time = prev
            dt = None
            if sim_time is not None and p_time is not None and sim_time > p_time:
                dt = sim_time - p_time
            if dt:
                p_steer = _num(p_ego.get("steer"))
                p_accel = _num(p_ego.get("accel"))
                if steer is not None and p_steer is not None:
                    steer_deg = (steer - p_steer) * MAX_STEER_RAD * 180.0 / math.pi
                    steer_rates.append(abs(steer_deg) / dt)
                if accel is not None and p_accel is not None:
                    jerks.append(abs(accel - p_accel) / dt)
        prev = (ego, sim_time)
    out: dict[str, tuple] = {}
    if len(steer_rates) >= MIN_SAMPLE_FRAMES:
        rms = math.sqrt(sum(v * v for v in steer_rates) / len(steer_rates))
        out["control.steer_smoothness"] = (round(rms, 3), "complete", "")
    else:
        out["control.steer_smoothness"] = (
            None, "incomplete",
            f"有效转向样本仅 {len(steer_rates)} 帧（需 ≥{MIN_SAMPLE_FRAMES}）")
    if len(jerks) >= MIN_SAMPLE_FRAMES:
        rms = math.sqrt(sum(v * v for v in jerks) / len(jerks))
        out["control.accel_smoothness"] = (round(rms, 3), "complete", "")
    else:
        out["control.accel_smoothness"] = (
            None, "incomplete",
            f"有效加速度样本仅 {len(jerks)} 帧（需 ≥{MIN_SAMPLE_FRAMES}）")
    if max_accel is not None:
        out["control.max_accel"] = (round(max_accel, 3), "complete", "")
    else:
        out["control.max_accel"] = (None, "incomplete", "回放帧缺加速度字段")
    return out


def compute_dynamics(frames: list[dict], params: dict | None,
                     dynamics_model: str | None) -> dict:
    """Yaw-gain ratio (median measured/theory) and braking-distance ratio.
    Only meaningful for the bicycle model with enough qualifying frames.
    """
    frames = _frames_sorted(frames)
    out: dict[str, tuple] = {}
    if dynamics_model not in (None, "bicycle"):
        # kinematic runs have no yaw-rate model: the ratio is not defined.
        out["dynamics.yaw_gain_ratio"] = (
            None, "incomplete",
            f"动力学模型为 {dynamics_model}，无横摆增益模型")
    elif not frames:
        out["dynamics.yaw_gain_ratio"] = (None, "missing", "无回放帧")
    else:
        params = params or {}
        max_steer = _num(params.get("max_steer_rad")) or MAX_STEER_RAD
        ratios: list[float] = []
        prev = None
        for frame in frames:
            ego = frame.get("ego") or {}
            speed = _num(ego.get("speed"))
            steer = _num(ego.get("steer"))
            yaw = _num(ego.get("yaw"))
            sim_time = _num(frame.get("simTime"))
            if prev is not None:
                p_ego, p_time = prev
                p_yaw = _num(p_ego.get("yaw"))
                p_speed = _num(p_ego.get("speed"))
                p_steer = _num(p_ego.get("steer"))
                if (speed is not None and p_speed is not None
                        and yaw is not None and p_yaw is not None
                        and sim_time is not None and p_time is not None
                        and sim_time > p_time):
                    dt = sim_time - p_time
                    yaw_rate_rad = math.radians(yaw - p_yaw) / dt
                    steer_rad = (steer or 0.0) * max_steer
                    v = (speed + p_speed) / 2.0
                    if v >= 4.0 and abs(steer_rad) >= 0.03:
                        theory = _theory_yaw_gain(v, params)
                        if theory:
                            ratios.append((yaw_rate_rad / steer_rad) / theory)
            prev = (ego, sim_time)
        if len(ratios) >= MIN_SAMPLE_FRAMES:
            ratios.sort()
            median = ratios[len(ratios) // 2]
            out["dynamics.yaw_gain_ratio"] = (round(median, 4), "complete", "")
        else:
            out["dynamics.yaw_gain_ratio"] = (
                None, "incomplete",
                f"稳态样本仅 {len(ratios)} 帧（需 ≥{MIN_SAMPLE_FRAMES}，"
                "速度 ≥4 m/s 且有转向）")
    if not frames:
        out["dynamics.braking_distance"] = (None, "missing", "无回放帧")
    else:
        # Braking segment: brake > 0.05 while speed falls from >= 5 m/s
        # to <= 0.5 m/s. Distance = path length over the segment.
        segments: list[float] = []
        seg_start_speed: float | None = None
        seg_dist = 0.0
        seg_mu: list[float] = []
        prev = None
        for frame in frames:
            ego = frame.get("ego") or {}
            speed = _num(ego.get("speed"))
            brake = _num(ego.get("brake"))
            env = frame.get("environment") or {}
            mu = _num(env.get("friction"))
            sim_time = _num(frame.get("simTime"))
            if prev is not None and speed is not None:
                p_ego, p_time = prev
                p_speed = _num(p_ego.get("speed"))
                if (p_speed is not None and sim_time is not None
                        and p_time is not None and sim_time > p_time):
                    seg_dist += (speed + p_speed) / 2.0 * (sim_time - p_time)
            if seg_start_speed is None:
                if brake is not None and brake > 0.05 and speed is not None and speed >= 5.0:
                    seg_start_speed = speed
                    seg_dist = 0.0
                    seg_mu = [mu] if mu is not None else []
            else:
                if mu is not None:
                    seg_mu.append(mu)
                if speed is not None and speed <= 0.5:
                    v0 = seg_start_speed
                    mu_mean = sum(seg_mu) / len(seg_mu) if seg_mu else 0.8
                    theory = v0 * v0 / (2.0 * mu_mean * GRAVITY * 0.8)
                    if theory > 0:
                        segments.append(seg_dist / theory)
                    seg_start_speed = None
                elif brake is not None and brake <= 0.05:
                    seg_start_speed = None
            prev = (ego, sim_time)
        if segments:
            out["dynamics.braking_distance"] = (
                round(segments[0], 4), "complete",
                f"共 {len(segments)} 个制动到停段，取首段")
        else:
            out["dynamics.braking_distance"] = (
                None, "incomplete", "未观测到制动到停的制动段（需从 ≥5 m/s 刹停）")
    return out


def compute_trajectory(frames: list[dict]) -> dict:
    """Triggered-participant trajectory completion ratio."""
    frames = _frames_sorted(frames)
    if not frames:
        return {"trajectory.participants_finished_ratio":
                (None, "missing", "无回放帧")}
    triggered: set[str] = set()
    finished: set[str] = set()
    for frame in frames:
        for p in frame.get("participants") or []:
            pid = p.get("id")
            if pid is None:
                continue
            if p.get("active"):
                triggered.add(pid)
            if p.get("finished"):
                finished.add(pid)
    if not triggered:
        return {"trajectory.participants_finished_ratio":
                (None, "incomplete", "运行中无已触发参与者")}
    ratio = len(finished & triggered) / len(triggered)
    return {"trajectory.participants_finished_ratio":
            (round(ratio, 4), "complete",
             f"{len(finished & triggered)}/{len(triggered)} 已触发参与者走完轨迹")}


def compute_sim_rate(frames: list[dict], history: dict | None) -> dict:
    """Frames / duration from replay, or history frames / simulationTime.

    Duration is the last frame's simTime (frames cover (0, duration]),
    so a 20 Hz run of 2.0 s gives exactly 40 / 2.0 = 20.0 Hz.
    """
    frames = _frames_sorted(frames)
    if frames:
        t1 = _num(frames[-1].get("simTime"))
        if t1 is not None and t1 > 0:
            return {"execution.sim_rate_hz": (
                round(len(frames) / t1, 3), "complete", "")}
        return {"execution.sim_rate_hz": (
            None, "incomplete", "回放帧缺仿真时间")}
    if history is not None:
        f, t = _num(history.get("frames")), _num(history.get("simulationTime"))
        if f is not None and t:
            return {"execution.sim_rate_hz": (
                round(f / t, 3), "complete", "无回放，取自 Run 历史")}
    return {"execution.sim_rate_hz": (None, "missing", "无回放且无 Run 历史")}


# ---------------------------------------------------------------------------
# Live-scan / timing / node metrics
# ---------------------------------------------------------------------------

def compute_scan_metrics(scan: dict | None, live_matches: bool) -> dict:
    """Perception / localization RMSE + per-sensor completeness from the
    terminal-time live scan. Only valid while the live run is the
    evaluated run; otherwise every item is missing (never attribute
    another run's scan to this run)."""
    rmse_ids = {
        "perception.lidar_range_rmse": "lidarRange",
        "perception.radar_range_rmse": "radarRange",
        "perception.radar_velocity_rmse": "radarRadialVelocity",
        "perception.camera_bearing_rmse": "cameraBearingDeg",
        "localization.gnss_position_rmse": "gnssPosition",
        "localization.imu_accel_rmse": "imuAccel",
        "localization.ultrasonic_range_rmse": "ultrasonicRange",
    }
    completeness_ids = {
        "sensor.lidar_completeness": ("lidar", "points"),
        "sensor.radar_completeness": ("radar", "detections"),
        "sensor.camera_completeness": ("camera", "detections"),
        "sensor.gnss_completeness": ("gnss", "position"),
        "sensor.imu_completeness": ("imu", "accel"),
        "sensor.ultrasonic_completeness": ("ultrasonic", "distance"),
    }
    out: dict[str, tuple] = {}
    if not live_matches:
        for mid in list(rmse_ids) + list(completeness_ids):
            out[mid] = (None, "missing", "实时状态已属于另一 Run，扫描无法归因于本 Run")
        return out
    if scan is None:
        for mid in list(rmse_ids) + list(completeness_ids):
            out[mid] = (None, "missing", "终态时刻扫描不可用")
        return out
    stats = (scan.get("errorStats") or {}) if isinstance(scan, dict) else {}
    for mid, stat_key in rmse_ids.items():
        entry = stats.get(stat_key) or {}
        rmse = _num(entry.get("rmse"))
        if rmse is not None:
            out[mid] = (rmse, "complete", "")
        elif (entry.get("count") or 0) == 0:
            out[mid] = (None, "incomplete", "该次扫描无有效测量")
        else:
            out[mid] = (None, "incomplete", "误差统计缺 RMSE")
    for mid, (part, data_key) in completeness_ids.items():
        section = scan.get(part) or {}
        status = section.get("status")
        has_data = section.get(data_key) is not None
        if isinstance(section.get(data_key), list):
            has_data = len(section[data_key]) > 0
        value = 1.0 if (status == "ok" and has_data) else 0.0
        detail = "" if value == 1.0 else (
            f"{part} 分区状态 {status}，无有效数据" if not has_data
            else f"{part} 分区状态 {status}")
        out[mid] = (value, "complete", detail)
    return out


def compute_timing_metrics(step_stats: dict | None,
                           latency_stats: dict | None,
                           live_matches: bool) -> dict:
    """Mean step time / closed-loop latency from the live rolling stats
    (last 1000 steps, shared across runs — see the metric description)."""
    out: dict[str, tuple] = {}
    if not live_matches:
        out["execution.step_time_mean_ms"] = (
            None, "missing", "实时状态已属于另一 Run，步耗时无法归因于本 Run")
        out["execution.closed_loop_latency_ms"] = (
            None, "missing", "实时状态已属于另一 Run，延迟无法归因于本 Run")
        return out
    mean_ms = _num((step_stats or {}).get("meanMs"))
    count = (step_stats or {}).get("count") or 0
    if mean_ms is not None and count > 0:
        out["execution.step_time_mean_ms"] = (mean_ms, "complete", "")
    else:
        out["execution.step_time_mean_ms"] = (
            None, "incomplete", "步耗时统计为空")
    lat_mean = _num((latency_stats or {}).get("meanMs"))
    lat_count = (latency_stats or {}).get("count") or 0
    if lat_mean is not None and lat_count > 0:
        out["execution.closed_loop_latency_ms"] = (lat_mean, "complete", "")
    else:
        out["execution.closed_loop_latency_ms"] = (
            None, "incomplete", "延迟统计为空")
    return out


def compute_bsm_metric(history: dict | None) -> dict:
    """BSM VUT count from the run history (P17 additive field)."""
    if history is None:
        return {"execution.bsm_vut_count": (None, "missing", "无 Run 历史")}
    vuts = _num(history.get("bsmVutCount"))
    if vuts is None:
        return {"execution.bsm_vut_count":
                (None, "incomplete", "Run 历史缺 BSM 车辆数（旧记录）")}
    return {"execution.bsm_vut_count": (vuts, "complete", "")}


def compute_system_metrics(node_info: dict | None) -> dict:
    """Point-in-time node stats at evaluation time."""
    out: dict[str, tuple] = {}
    if not node_info:
        out["system.memory_usage_pct"] = (None, "missing", "节点信息不可用")
        out["system.cpu_load_ratio"] = (None, "missing", "节点信息不可用")
        return out
    total = _num(node_info.get("memTotalMB"))
    avail = _num(node_info.get("memAvailableMB"))
    if total and avail is not None:
        pct = round((total - avail) / total * 100.0, 2)
        out["system.memory_usage_pct"] = (pct, "complete", "")
    else:
        out["system.memory_usage_pct"] = (None, "missing", "内存信息读不到")
    load = node_info.get("load1Min")
    cpu_count = _num(node_info.get("cpuCount"))
    if load is not None and cpu_count:
        out["system.cpu_load_ratio"] = (
            round(float(load) / cpu_count, 3), "complete", "")
    else:
        out["system.cpu_load_ratio"] = (None, "missing", "负载信息读不到")
    return out


# ---------------------------------------------------------------------------
# Completeness check + full evaluation
# ---------------------------------------------------------------------------

def check_completeness(sources: dict) -> dict:
    """Data-integrity check for one run. Each entry: status
    complete / incomplete / missing + detail (+ counts where useful)."""
    replay = sources.get("replay")
    history = sources.get("history")
    frames = (replay or {}).get("frames") or []
    gaps = (replay or {}).get("gaps") or []
    truncated = bool((replay or {}).get("truncated"))
    out: dict[str, dict] = {}
    if history is not None or sources.get("liveRecord") is not None:
        out["runRecord"] = {"status": "complete", "detail": "终态 Run 记录已找到"}
    else:
        out["runRecord"] = {"status": "missing", "detail": "Run 记录与历史均未找到"}
    if replay is None:
        out["frames"] = {"status": "missing", "detail": "无回放归档", "frameCount": 0}
    elif not frames:
        out["frames"] = {"status": "missing", "detail": "回放归档无帧", "frameCount": 0}
    elif truncated or gaps:
        detail = []
        if truncated:
            detail.append(f"记录已截断（仅前 {len(frames)} 帧）")
        if gaps:
            detail.append(f"{len(gaps)} 段缺失帧")
        out["frames"] = {"status": "incomplete", "detail": "；".join(detail),
                         "frameCount": len(frames)}
    else:
        out["frames"] = {"status": "complete", "detail": "",
                         "frameCount": len(frames)}
    if not frames:
        out["telemetry"] = {"status": "missing", "detail": "无回放帧"}
    else:
        bad = sum(1 for f in frames
                  if _num((f.get("ego") or {}).get("speed")) is None
                  or _num((f.get("ego") or {}).get("accel")) is None)
        if bad == 0:
            out["telemetry"] = {"status": "complete", "detail": ""}
        else:
            out["telemetry"] = {
                "status": "incomplete",
                "detail": f"{bad}/{len(frames)} 帧缺速度/加速度"}
    if replay is None:
        out["events"] = {"status": "missing", "detail": "无回放归档"}
    else:
        events = replay.get("events") or []
        out["events"] = {"status": "complete", "detail": "",
                         "eventCount": len(events)}
    if history is None:
        out["bsm"] = {"status": "missing", "detail": "无 Run 历史"}
    else:
        vuts = _num(history.get("bsmVutCount"))
        if vuts is None:
            out["bsm"] = {"status": "incomplete",
                          "detail": "Run 历史缺 BSM 车辆数（旧记录）"}
        elif vuts >= 4:
            out["bsm"] = {"status": "complete", "detail": "",
                          "vutCount": vuts}
        else:
            out["bsm"] = {"status": "incomplete",
                          "detail": f"仅 {vuts} 辆网联车（需求至少 4 辆）",
                          "vutCount": vuts}
    if not sources.get("liveMatches"):
        out["liveScan"] = {"status": "missing",
                           "detail": "实时状态已属于另一 Run，终态扫描无法归因"}
    elif sources.get("scan") is None:
        out["liveScan"] = {"status": "missing", "detail": "终态时刻扫描不可用"}
    else:
        out["liveScan"] = {"status": "complete", "detail": ""}
    if sources.get("carlaNative"):
        recording = (replay or {}).get("recording") or {}
        collision_count = native_collision_count(recording, (replay or {}).get("events", []))
        if collision_count is None:
            out["events"] = {"status": "missing", "detail": "此 CARLA Run 缺可核验的原生碰撞证据"}
        else:
            out["events"] = {"status": "incomplete", "eventCount": collision_count,
                "detail": f"已确认 {collision_count} 条原生碰撞事件；稀疏事件不能证明全程无碰撞"}
        out["bsm"] = {"status": "missing", "detail": "此 CARLA Run 无按车归档的 BSM"}
        samples = raw_sensor_samples(recording)
        detail = (f"已归档 {samples} 份原始样本，尚未关联算法输出及测评真值"
                  if samples else "此 CARLA Run 未归档可读的原始传感器帧")
        external = recording.get("sensorAlgorithmCoverage")
        if external is not None:
            detail = "此 CARLA Run 尚未建立原始传感器、完整算法输出与独立测评真值的关联"
            algorithm_detail = (f"预热 {external['primingFrames']} 帧，已应用 {external['appliedFrames']} 帧，"
                                f"安全停车 {external['safeStopFrames']} 帧，证据缺失 {external['missingFrames']} 帧")
            out["sensorAlgorithm"] = {
                "status": "complete" if (external["appliedFrames"] > 0
                    and not external["safeStopFrames"] and not external["missingFrames"]) else "incomplete",
                "detail": algorithm_detail,
            }
        out["liveScan"] = {"status": "missing", "detail": detail}
    return out


def summarize_body_velocity(replay, run_id):
    """Forward samples only. This diagnostic has no threshold and cannot change a verdict."""
    summary = {**ANGLE_REFERENCE, "status": "unavailable", "expectedFrames": None,
               "forwardFrames": 0, "reverseFrames": 0, "stationaryFrames": 0,
               "lowLongitudinalFrames": 0, "missingFrames": None, "invalidFrames": 0,
               "peakAbsDeg": None, "peakFrame": None, "rmsDeg": None}
    recording = replay.get("recording") or {}
    expected = recording.get("expectedFrames")
    rows = replay.get("frames") or []
    start, end = recording.get("start") or {}, recording.get("end") or {}
    if (not run_id or replay.get("runId") != run_id or recording.get("source") != "carla-gateway"
            or type(expected) is not int or expected < len(rows)
            or type(start.get("frame")) is not int or type(end.get("frame")) is not int
            or end["frame"] - start["frame"] != expected):
        return summary
    summary.update(expectedFrames=expected, missingFrames=expected - len(rows))
    by_state = {"forward": "forwardFrames", "reverse": "reverseFrames", "stationary": "stationaryFrames",
                "low-longitudinal": "lowLongitudinalFrames", "missing": "missingFrames", "invalid": "invalidFrames"}
    previous, previous_time = start["frame"], start.get("simulationTime")
    squares = []
    for sample in replay_velocity_angles(replay, rows):
        if sample["status"] == "invalid":
            summary["invalidFrames"] += 1
            continue
        if sample["frame"] <= previous or (sample["simulationTime"] is not None and sample["simulationTime"] <= previous_time):
            # Ambiguous ordering or duplicates invalidate the aggregate, including earlier values.
            summary["invalidFrames"] = len(rows)
            for key in ("forwardFrames", "reverseFrames", "stationaryFrames", "lowLongitudinalFrames"):
                summary[key] = 0
            summary.update(peakAbsDeg=None, peakFrame=None, missingFrames=expected - len(rows))
            return summary
        previous = sample["frame"]
        if sample["simulationTime"] is not None:
            previous_time = sample["simulationTime"]
        summary[by_state[sample["status"]]] += 1
        if sample["status"] == "forward":
            angle = abs(sample["angleDeg"])
            squares.append(angle * angle)
            if summary["peakAbsDeg"] is None or angle > summary["peakAbsDeg"]:
                summary.update(peakAbsDeg=angle, peakFrame=sample["frame"])
    if squares:
        summary["rmsDeg"] = math.sqrt(math.fsum(squares) / len(squares))
        summary["status"] = ("partial" if replay.get("truncated") or replay.get("gaps")
                             or summary["missingFrames"] or summary["invalidFrames"] else "available")
    return summary


def evaluate(metric_defs: dict[str, dict], rule: dict,
             sources: dict) -> dict:
    """Run the judgement engine for one run.

    metric_defs: id -> latest definition. rule: {id, version, metrics,
    required}. sources: see module docstring. Returns the evaluation
    body (id / createdAt are added by the caller):
    {ruleId, ruleVersion, verdict, metrics[], completeness, events[],
     counts{passed, failed, inconclusive}}.
    """
    replay = sources.get("replay") or {}
    frames = replay.get("frames") or []
    history = sources.get("history")
    completeness = check_completeness(sources)
    faults = fault_coverage(replay) if sources.get("carlaNative") and replay else None
    traffic = traffic_coverage(replay) if sources.get("carlaNative") and replay else None
    if traffic:
        if replay.get("runId") != sources.get("runId"):
            raise ValueError("traffic report and replay have different Run identities")
        completeness["traffic"] = {
            "status": "complete" if traffic["status"] == "verified" else "incomplete",
            "detail": (f"原生参与者 {traffic['actorCount']}，选中 {traffic['selectedCount']}，"
                       f"回读 {traffic['observedFrames']}/{traffic['expectedFrames']} 帧，"
                       f"行为激活 {traffic['activeFrames']} 帧"),
        }
    if faults:
        if replay.get("runId") != sources.get("runId"):
            raise ValueError("sensor fault report and replay have different Run identities")
        detail = {"verified": "注入回执与计划一致", "not-reached": "停止前未到注入步",
                  "partial": "仅部分步骤有生效证据", "no-effect": "未观察到预期变化",
                  "unverified": "未取得有效注入回执"}[faults["status"]]
        completeness["sensorFault"] = {
            "status": "complete" if faults["status"] == "verified" else "incomplete",
            "detail": f"{detail}，计划 {faults['scheduledSteps']} 步，已核验 {faults['observedSteps']} 份回执",
        }
    # Replay is partial (truncated / gaps) -> replay-derived values are
    # lower bounds, not full evidence; they stay inconclusive unless
    # they already failed.
    replay_partial = completeness["frames"]["status"] == "incomplete"
    replay_missing = completeness["frames"]["status"] == "missing"

    values: dict[str, tuple] = {}
    values.update(compute_safety(frames, history))
    values.update(compute_control(frames))
    values.update(compute_dynamics(
        frames, sources.get("dynamicsParams"),
        sources.get("dynamicsModel")))
    values.update(compute_trajectory(frames))
    values.update(compute_sim_rate(frames, history))
    values.update(compute_scan_metrics(
        sources.get("scan"), bool(sources.get("liveMatches"))))
    values.update(compute_timing_metrics(
        sources.get("stepStats"), sources.get("latencyStats"),
        bool(sources.get("liveMatches"))))
    values.update(compute_bsm_metric(history))
    values.update(compute_system_metrics(sources.get("nodeInfo")))
    if sources.get("carlaNative"):
        # Native replay does not have CARLA's per-wheel steering angle or
        # a matched scenario model; never use the Demo angle/road defaults.
        values["control.steer_smoothness"] = (None, "missing", "未记录实际车轮转角")
        values["dynamics.braking_distance"] = (None, "missing", "缺对应车型制动基线和路面附着数据")
        collision_count = completeness["events"].get("eventCount")
        values["safety.collisions"] = (collision_count or None, completeness["events"]["status"],
                                       completeness["events"]["detail"])
        values["safety.near_misses"] = (None, "missing", "未按本次 CARLA Run 归档险情事件")
        for metric_id in ("safety.min_ttc", "safety.min_nearest_distance", "trajectory.participants_finished_ratio"):
            values[metric_id] = (None, "missing", "未归档本次 CARLA Run 的同帧交通参与者")
        if traffic:
            nearest = min((math.hypot(actor["x"] - frame["recordedFrame"]["ego"]["x"],
                                      actor["y"] - frame["recordedFrame"]["ego"]["y"])
                           for frame in frames for actor in frame["trafficFrame"]["actors"]), default=None)
            values["safety.min_nearest_distance"] = (
                round(nearest, 3) if nearest is not None else None,
                "complete" if nearest is not None and traffic["status"] == "verified" else "incomplete",
                "同帧自车与计划参与者的原生坐标原点水平距离，未扣除车身尺寸")
            values["safety.min_ttc"] = (None, "missing", "缺参与者同帧原生速度矢量")
            values["trajectory.participants_finished_ratio"] = (None, "missing", "行为窗口覆盖无法证明轨迹终点到达")
        for metric_id in values.keys():
            if metric_id.startswith(("sensor.", "perception.", "localization.")):
                values[metric_id] = (None, "missing", "缺少同帧原始传感器、算法输出及测评真值的关联")
        duration = _num(replay.get("durationSec"))
        if frames and duration and duration > 0:
            sim_rate = round(len(frames) / duration, 3)
            values["execution.sim_rate_hz"] = (sim_rate, "incomplete" if replay_partial else "complete",
                "归档帧数/仿真时长，仅反映仿真时间采样率")
        timings = [_num((f.get("recordedFrame") or {}).get("wallStepMs")) for f in frames]
        timings = [value for value in timings if value is not None]
        if timings:
            values["execution.step_time_mean_ms"] = (round(sum(timings) / len(timings), 3), "incomplete",
                "仅含已归档 CARLA tick 与快照读取，不含算法、数据采集和闭环传输")
        values["execution.closed_loop_latency_ms"] = (None, "missing", "未测量本次 CARLA Run 的端到端闭环耗时")

    replay_ids = {
        "safety.collisions", "safety.near_misses", "safety.min_ttc",
        "safety.min_nearest_distance", "trajectory.participants_finished_ratio",
        "control.steer_smoothness", "control.accel_smoothness",
        "control.max_accel", "dynamics.yaw_gain_ratio",
        "dynamics.braking_distance",
    }
    # safety.collisions / near_misses / sim_rate have a history fallback:
    # they are complete even without a replay when history supplied them.
    history_backed = {"safety.collisions", "safety.near_misses",
                      "execution.sim_rate_hz"}

    results: list[dict] = []
    required = list(rule.get("required") or [])
    for metric_id in rule.get("metrics") or []:
        definition = metric_defs.get(metric_id)
        if definition is None:
            continue
        value, data_status, detail = values.get(
            metric_id, (None, "missing", "指标未实现"))
        if replay_partial and metric_id in replay_ids \
                and metric_id not in history_backed:
            data_status = "incomplete"
            detail = (detail + "；" if detail else "") + "回放记录不完整（截断/缺失帧）"
        if replay_missing and metric_id in replay_ids \
                and metric_id not in history_backed:
            data_status = "missing"
        passed = judge(value, definition.get("threshold"),
                       definition.get("rule") or "")
        # A confirmed native contact violates the zero-collision rule even
        # when sparse evidence cannot establish a complete collision count.
        violates_zero_collisions = (metric_id == "safety.collisions" and value is not None and value > 0
            and definition.get("rule") in {"le", "eq"} and definition.get("threshold") == 0)
        if passed is False and (not sources.get("carlaNative") or data_status == "complete" or violates_zero_collisions):
            result = "failed"
        elif passed is True and data_status == "complete":
            result = "passed"
        else:
            result = "inconclusive"
        results.append({
            "metricId": metric_id,
            "metricVersion": definition.get("version", 1),
            "name": definition.get("name"),
            "category": definition.get("category"),
            "value": value,
            "unit": definition.get("unit"),
            "threshold": definition.get("threshold"),
            "rule": definition.get("rule"),
            "result": result,
            "dataStatus": data_status,
            "detail": detail,
            "dataSource": definition.get("dataSource"),
        })

    by_id = {r["metricId"]: r for r in results}
    failed_required = [m for m in required
                       if by_id.get(m, {}).get("result") == "failed"]
    inconclusive_required = [m for m in required
                             if by_id.get(m, {}).get("result") != "passed"
                             and m not in failed_required]
    if failed_required:
        verdict = "failed"
    elif inconclusive_required:
        # Missing/inconclusive required metrics never pass. A native
        # CARLA source alone is not incompleteness: when every required
        # metric passed on complete data the verdict is passed.
        verdict = "incomplete"
    else:
        verdict = "passed"
    counts = {
        "passed": sum(1 for r in results if r["result"] == "passed"),
        "failed": sum(1 for r in results if r["result"] == "failed"),
        "inconclusive": sum(1 for r in results if r["result"] == "inconclusive"),
    }
    events = list((replay.get("events") or []))
    return {
        "ruleId": rule.get("id"),
        "ruleVersion": rule.get("version"),
        "verdict": verdict,
        "metrics": results,
        "completeness": completeness,
        "events": events,
        "counts": counts,
        **({"sensorFaultCoverage": faults} if faults else {}),
        **({"trafficCoverage": traffic} if traffic else {}),
        **({"bodyVelocityAngle": summarize_body_velocity(replay, sources.get("runId"))}
           if sources.get("carlaNative") else {}),
    }
