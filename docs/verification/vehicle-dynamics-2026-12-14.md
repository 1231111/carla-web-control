# P1-1 车辆动力学自动化专项验证记录

2026-12-14 · V1.2.37 · [总规格 §74.4](../../PRODUCT_SPEC.md) · [工程判据 §4](hil-production-baseline-v1.md) · [使用与格式](../vehicle-dynamics.md)

**软件回归通过。原生新批次未启动，实车精度和生产交付阻塞。** 原生试验、历史复读、合成测试和独立测量分别记录。未改动现场服务、用户车辆、原归档、引擎安装及系统设置。

## 六项交付

| 项目 | 已验证软件行为 | 仍需实物或原生取证 |
| --- | --- | --- |
| 参数设置与回读 | 同蓝图原生档案和逐轮覆盖，核对质量、重心设置、轮胎、制动、转向，异常也尝试回滚并复核。CARLA 1.0 SDK 离线构造四轮控制并回读，字段差异 0 项。 | 尚未在新车实跑写入、稳定回读及恢复。原生记录只证明配置值。轮宽无运行时写接口，重心覆盖或偏移量不证明真实重心。 |
| 纵向 | 20、40、60 km/h 各加速、滑行、常规制动、紧急制动。覆盖初速检查、滑行到 80%、停车持续时间与停车距离。 | 诊断恒定油门不保证匀加速。缺独立实车输入和相应原生轨迹。 |
| 横向 | 40 km/h 左右阶跃、蛇形、稳态转向，0.1 g 和 0.2 g。校验输入方向、回正窗口和命令时钟。 | 激励幅值由轴距和转角估算，需实跑核对横加速度、轮角、横摆增益和稳定性。 |
| 执行器 | 延迟、建压和泄压、速率、饱和、反向、短脉冲积分、复位与故障回归。 | 采用可配置的诊断值，缺实际压力、转向延迟及响应曲线标定。 |
| 曲线 | 输出可筛选、逐点查看的 HTML 和 CSV。支持速度、纵向加速度、制动距离、横摆角速度、质心侧偏角等 12 组图。缺测留空，缺帧断线。 | 真实历史可复读速度和投影距离。其余通道只核对过合成夹具。原生标准接口缺少可用于验收的质心侧偏角和真实压力。 |
| 误差与验收 | 逐次核对配对资料、时钟、原指令和重复，计算 RMSE、分位数、峰值、超限时刻及帧、事件误差、不确定度和组内离散度。缺失、失败和数值达标分开。 | 原件摘要不证明仪器校准、独立采集或冻结时间。外部仿真数值符合限值时仍需核对来源与实物证据。 |

## 现场预检

[冻结计划](vehicle-dynamics-2026-12-14/run/plan.json)使用 [Model 3 原生档案](vehicle-physics-model3-2026-12-14.json)，未加示例覆盖值。每批 24 组 × 5 次，48 次标定、72 次留出。本批为原生载荷诊断，目标干路，未附实测参考。120 次均未执行，未报告新车的任何精度结果。

| 核对项目 | 结果 |
| --- | --- |
| 平台 | Windows，Python 3.12，CARLA 1.0 cp312。离线解析 [OpenDRIVE](vehicle-dynamics-2026-12-14/run/test-pad.xodr) 找到道路 7 车道 −1，s=20 m。SDK 提示未指定地理投影，用本地平面坐标，不验证地图地理精度。 |
| 资源 | 可用物理内存 7,253,245,952 字节，约 6.76 GiB，低于 8 GiB。可用提交额度 10,785,710,080 字节，约 10.04 GiB，达到 10 GiB。保留 2 GiB 运行保护。 |
| 结果 | [预检报告](vehicle-dynamics-2026-12-14/run/report.html)及[机器记录](vehicle-dynamics-2026-12-14/run/report.json)为 `blocked`，退出 2。没有启动子进程。27920–27922 无占用，2000、8000、8001、5173 前后归属相同。 |
| 冻结计划 SHA-256 | `959f87a9ee7ae755ed9f68476467007075098149778ea985634789599c235315` |
| [预检清单](vehicle-dynamics-2026-12-14/run/manifest.json) SHA-256 | `77cebcc1e21bcfa898b278a58537209cb93dd6f089514c99f8c6393e767cb984` |
| [历史清单](vehicle-dynamics-2026-12-14/history/manifest.json) SHA-256 | `1d11825d98cdc4be109d604206380db59d01c86c7fe8a198af1f8eaa58f1c537` |

## 历史低速制动复读

[历史交互曲线](vehicle-dynamics-2026-12-14/history/report.html) · [逐帧 CSV](vehicle-dynamics-2026-12-14/history/traces.csv) · [原始档案](native-wheel-grip-2026-12-11.json) · [旧试验方法](../../backend/scripts/verify_native_road_grip.py)

| CARLA 蓝图 | 四轮倍率 | 初速 km/h | 旧停止时刻 s | 车道投影距离 m |
| --- | ---: | ---: | ---: | ---: |
| Tesla Model 3 | 0.1 | 21.488 | 6.05 | 25.168 |
| Tesla Model 3 | 0.9 | 20.745 | 1.25 | 3.585 |
| Nissan Patrol | 0.9 | 20.942 | 1.30 | 3.703 |
| Nissan Patrol | 0.1 | 21.487 | 5.95 | 24.956 |

旧试验给定初速度，按连续三帧 ≤0.15 m/s 取首帧。新试验要求从受控初速开始，制动到连续 0.5 s 低于 0.1 m/s。旧轨迹均在 20±0.5 km/h 之外，不补入新试验。轮胎倍率不代表路面 μ。

## 构建、回归与变更

- `compileall` 通过。管理端 `unittest` 567 项通过，网关 `unittest` 738 项通过，其中新增专项 80 项。通过合成 SDK 覆盖 24 个单次工况、下发与下一帧回读、未达事件、失效轨迹、参数超时恢复、异常停车和清理、台架复算及篡改检测。测试夹具不计为物理验证。
- Chromium 147.0.7727.15 验证 1920×1080 和 380×820 两档。四条原始轨迹分别切换，核对两个图、逐点帧号和旧停止数值，无脚本报错或横向页面溢出。预检页面没有生成虚构曲线。另用合成 120 项数据验证筛选和切换。两份原始清单均通过 `verify` 回读。
- [命令入口](../../backend/scripts/vehicle_dynamics.py)及同目录 `actuator_models.py`、`dynamics_physics.py`、`dynamics_native.py`、`dynamics_protocol.py`、`dynamics_reference.py`、`dynamics_capture.py`、`dynamics_metrics.py`、`dynamics_report.py`，对应 `backend/test_*.py` 九份测试。新增说明、[示例](../vehicle-dynamics.example.json)、专项报告与证据目录，更新规格、进度、假设、需求矩阵及工程基线索引。新数据格式只用于独立专项文件，原场景、Run、平台测评、应用 API 和前端布局不变。
- 固定 CARLA 源码提交 `3ea166118d2c3c094b13b15c5b7a66a9a279998d`。[世界快照](https://github.com/carla-simulator/carla/blob/3ea166118d2c3c094b13b15c5b7a66a9a279998d/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Sensor/WorldObserver.cpp#L273-L287)调用 `GetPhysicsAngularVelocityInDegrees`，EpisodeState 与 Snapshot 直接透传。随包 Python 文档的 rad/s 标注与实现不一致，暂按源码 °/s 保存，须用航向差分复核。[轮角接口](https://github.com/carla-simulator/carla/blob/3ea166118d2c3c094b13b15c5b7a66a9a279998d/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Vehicle/CarlaWheeledVehicle.cpp#L1288-L1395)可能回退到轮姿。左右前轮 API 值和车身原点侧偏估计均保留来源限制。

## 放行条件

先在资源满足要求的专用主机以同版本重跑，验证试验场碰撞面、车辆生成、初速和传感器时钟，核对写入及回滚。再按实车档案、轮胎及轴荷、独立测摩擦资料冻结各组合，采集 ≥100 Hz 输入与真值并复算。当前实车档案 0/4，[分段附着](road-adhesion-town10-2026-12-14.md) 0/6，缺[真实逐轮力与接触材料](chaos-wheels-2026-12-14.md)。不得用天气湿度填补。未触发 Chrono 选型。严格闭环系列仍为 0/3，P0-2、实物 ECU、长稳和最终签署未放行。
