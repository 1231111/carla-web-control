# 车辆动力学专项 2 · 分段路面只读预检

2026-12-14 · 总规格 §74.2 · **车道和轮心定位可用，实际附着变更与物理回读受阻。** [输入计划](road-adhesion-town10-plan.json) · [原始观测](road-adhesion-town10-2026-12-14.json) · [预检工具](../../backend/scripts/road_adhesion_preflight.py)。

## 观测

复用[车辆取证](vehicle-physics-2026-12-14.md)的原生身份和静态检查。CARLA 1.0 的 Town10HD_Opt，世界 1816596778279081787，自车 27，帧 5074799–5074801。只读取地图和车辆，不生成触发器、不移动自车、不改变天气或车轮配置。地图名和 OpenDRIVE 原始字符串 UTF-8 摘要须与计划相同。

选择道路 20、车道段 0、车道 5，按 OpenDRIVE s 递增方向切分。使用当前停车位置检查前后轴跨段，区间长度只供静态几何检查，不适合制动距离试验。未把车身中心所在段分配给所有轮子。

| 车轮 | s (m) | 归属 | 干/湿请求 μ | 接触材质、Fx、Fz、实测 μ |
| --- | ---: | --- | --- | --- |
| 左前 | 4.246928 | 试验段 [1, 6) | 0.80 / 0.50 | 缺测 |
| 右前 | 4.247634 | 试验段 [1, 6) | 0.80 / 0.50 | 缺测 |
| 左后 | 7.121749 | 对照段 [6, 11) | 不请求更改 | 缺测 |
| 右后 | 7.122371 | 对照段 [6, 11) | 不请求更改 | 缺测 |

两档为独立计划值，现场没有切换。区间必须属于同一非路口行驶车道段。采用左闭右开区间，`lower-s` 选择前一个区间，`higher-s` 选择后一个。未开启最近车道吸附。轮心只是几何投影，不能确认轮胎是否接地或接触哪种物理材质。

## 为什么阻塞

原生蓝图库确有 `static.trigger.friction`。[触发器源码](https://github.com/carla-simulator/carla/blob/3ea166118d2c3c094b13b15c5b7a66a9a279998d/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Trigger/FrictionTrigger.cpp#L45-L103)和[车辆实现](https://github.com/carla-simulator/carla/blob/3ea166118d2c3c094b13b15c5b7a66a9a279998d/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Vehicle/CarlaWheeledVehicle.cpp#L770-L805)表明它作用于整车轮胎倍率。本次前后轴跨段时，整车改倍率会同时影响应保持原样的后轴。[原有车轮倍率试验](native-wheel-grip-2026-12-11.json)的停车差异不能证明道路物理材料变更。

现场 SDK 的 `WheelTelemetryData` 只公开 `lat_slip`、`long_slip` 和 `omega`。[原生遥测实现](https://github.com/carla-simulator/carla/blob/3ea166118d2c3c094b13b15c5b7a66a9a279998d/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Vehicle/CarlaWheeledVehicle.cpp#L1154-L1202)未提供本次验收需要的逐轮纵向力和法向力。当前只有已编译的 CARLA 1.0 发行包和对应 Python 客户端可供现场核查。现有管理端、Run、原生适配和用户正在使用的世界均未增设写入逻辑。

## 复验与下一门槛

复用[采集环境](../vehicle-physics.md)。使用新的输出文件名。退出 1 表示输入、来源、观测或文件有错。退出 2 表示预检完成且物理证据不足，本工具不签发通过。实际执行返回 2，报告中 `applied=false`、`physicsVerified=false`。Python 编译和网关 649 项回归通过，其中 4 项检查分界、反向选择、越界、换源、拒绝最近车道吸附和缺测阻断。此步未更改工作站或管理端。

```powershell
.venv312\Scripts\python.exe backend/scripts/road_adhesion_preflight.py docs/verification/road-adhesion-town10-plan.json --out road-check.json
```

下一步需要可构建的匹配版本 CARLA/Unreal 隔离环境或提供等价信号的经验证引擎。按轮胎实际接触点选取路段材料，读回材料 ID、接地标志、物理子步时间、轮速、滑移率和力。覆盖跨界、反向、并发车辆、切换、销毁和异常恢复，核对未更改车轮、相邻路段及下一轮试验的基准状态。不能将空载或无接地时的力比计为有效。

按[生产基线第 4 节](hil-production-baseline-v1.md)固定车型、载荷、轮胎、速度和滑移率定义，用独立测摩擦设备核验峰值 |Fx|/Fz。0.1、0.3、0.5、0.7、0.8、0.9 六点每点绝对误差 ≤0.05、对照段变化 ≤0.03，计入测量不确定度。当前满足物理证据的点数为 0/6，尚无可计算的误差。不得据此启动实车标定签署或判定需要 Chrono。
