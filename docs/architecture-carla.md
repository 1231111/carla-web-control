# CARLA + AW-HIL 仿真工作站：完整技术架构与真实引擎接入设计

版本：v1.0（2026-11-30）· 状态：Phase 5 已交付（适配器 + 工作站 CARLA 模式），
端到端实跑待 GPU 机器验证。

## 1. 选型结论

| 层 | 选型 | 理由 |
| --- | --- | --- |
| 三维仿真底座 | **CARLA 0.9.16**（Unreal Engine） | 城市道路、车辆、行人、交通灯、天气、传感器、交通流、Python API 全套现成；MIT 开源；截图中的 RViz 点云 + YOLO 检测框 + Tesla Model 3 都是 CARLA 原生能力 |
| 工作站 UI | Vue 3 + TypeScript + Three.js（已有） | AWSIM 风格操作界面；左驾驶视口、中间控制台、右 LiDAR 视口 |
| 车辆动力学增强 | **Project Chrono（按需，二期）** | Chrono::Vehicle 提供悬架/轮胎/驱动系统建模；一期不融合，见 §8 |
| 后端服务 | FastAPI（已有） | 场景管理、任务、数据接入、精度报告 |

**不做的事**：不从零写三维引擎；不一期就做 CARLA + Chrono 深度融合；
不用 Three.js 在浏览器里“假装”一个城市——CARLA 模式下左视口是 CARLA
真实渲染画面。

## 2. 分层架构

```
┌─────────────────────────────────────────────────────────────────┐
│ AW-HIL 仿真工作站 (Vue 3 + TS, 浏览器)                           │
│  左：驾驶视口 (CARLA 摄像头画面) │ 中：控制台 │ 右：LiDAR 点云视口  │
│  场景配置 / 任务管理 / 精度报告 / 车辆状态 HUD                     │
└──────────────┬───────────────────────┬──────────────────────────┘
               │ REST + WebSocket      │ HTTP 轮询 (开发期)
               │ 状态/控制/事件         │ 摄像头 JPEG / LiDAR 点云
┌──────────────▼───────────────────────▼──────────────────────────┐
│ 仿真平台服务 (FastAPI, services/platform-api)                     │
│  EngineManager: DemoAdapter / CARLAAdapter (同一快照结构)         │
│  任务状态机 / 传感器套件(精度扫描) / BSM 记录 / 精度报告            │
└──────────────┬──────────────────────────────────────────────────┘
               │ CARLA Python API (carla==0.9.16, 同步模式, 0.05s)
┌──────────────▼──────────────────────────────────────────────────┐
│ CARLA 服务器 0.9.16 (Unreal, 独立进程/容器, 需要 NVIDIA GPU)      │
│  Town03 地图 / Tesla Model 3 自车 / TrafficManager NPC / 交通灯   │
│  RGB 摄像头 / 32 线 LiDAR / 毫米波雷达 / GNSS / 碰撞传感器         │
└─────────────────────────────────────────────────────────────────┘
  可选二期: Project Chrono 车辆动力学适配层 (见 §8)
  算法接入: ROS 2 / 自定义 API (见 §7)
```

核心原则：**CARLA 负责真正的仿真计算，工作站负责操作、配置、展示、测评**。
两个适配器（Demo / CARLA）输出同一份快照结构，前端、WebSocket、精度
报告不用改代码，只换 `adapter`。

## 3. 真实引擎接入：CARLAAdapter（已实现）

文件：`services/platform-api/app/carla_adapter.py`；接线：`app/main.py`
（`POST /api/v1/engine/connect {"adapter": "carla", "host", "port", "mapId"}`）。

| 能力 | 实现 |
| --- | --- |
| 连接 | `carla.Client(host, port)`，`load_world(Town03)`，同步模式 + `fixed_delta_seconds=0.05`，TrafficManager 同步模式；客户端包懒加载，未装时连接返回明确错误 |
| 自车 | `vehicle.tesla.model3`，随机生成点生成 |
| NPC | `vehicle.*` 蓝图 + TrafficManager autopilot，数量 = 任务 npcCount（0-16） |
| 步进 | 每次 `world.tick()` 前进一步；`step()` 返回与 Demo 相同的快照 |
| 控制 | `VehicleControl(throttle/steer/brake/reverse/hand_brake)`，取值已钳制 |
| 传感器 | 32 线 LiDAR（50 m，10 Hz，降采样 ≤4000 点）、RGB 摄像头 800×600、毫米波雷达、GNSS、碰撞传感器 |
| 交通灯 | 取自车 40 m 内最近交通灯状态 |
| BSM | 每步生成自车 + 前 4 辆 NPC 的记录（与 Phase 4 同一记录格式），上限 50000 |
| 状态 | 自车位姿/速度/档位/加速度、NPC 列表、TTC、最近 NPC 距离、碰撞计数、事件 |
| 清理 | 停止/断开时销毁全部自建 Actor，恢复异步模式 |

坐标换算（CARLA 左手系 +X 东 +Y 南，yaw 顺时针；平台 +X 东 +Y 北，yaw 逆时针）：
`x = cx`，`y = -cy`，`yaw = -cyaw`（归一化到 -180..180）。单元测试
`test_carla_adapter.py` 覆盖全部换算函数（13 个测试，与精度测试共 29 个通过）。

能力上报：连接后 camera/lidar/radar/sync/step/weather/carla 全为 true；
friction 为 false——CARLA 没有全局摩擦系数接口，摩擦仍是 Demo 默认值
0.8 仅作展示，**不声称**是 CARLA 的路面参数。

## 4. 驾驶视口：真实画面链路

```
CARLA RGB 摄像头 (800×600, 附着自车前部)
  → 回调取 raw_data (BGRA)
  → [开发期] 后端编码 JPEG (Pillow, quality 70)
  → GET /api/v1/engine/carla/camera (轮询 ~8Hz, 防缓存)
  → 工作站 <img> 显示
  → [生产] WebRTC (见下)
```

开发期用 JPEG 轮询：实现简单、无额外服务、延迟约 150-300 ms，够开发验证。
无有效帧超过 2 秒时前端自动回退到 Demo 三维视图并提示。

生产路径 WebRTC（设计，未实现）：在平台服务旁部署一个轻量 WebRTC
网关（或直接用 aiortc + CARLA 画面帧），摄像头帧走 RTP，控制/状态仍走
WebSocket；目标延迟 <100 ms、帧率与 CARLA 传感器频率一致。**不要把
高频图像全走普通 WebSocket 文本帧**。

## 5. LiDAR 视口：真实点云链路

```
CARLA LiDAR (32 线, 50m, 10Hz)
  → 回调取点 (传感器系 x 前 y 右 z 上)
  → 用上一步自车位姿换算到平台世界坐标, 降采样 ≤4000 点
  → GET /api/v1/engine/carla/lidar (轮询 2Hz)
  → 工作站 Three.js Points 渲染 (与 Demo 点云同一映射: x→x, y→-z)
```

点云与摄像头联动：同一帧的自车位姿既是点云换算基准，也是 HUD 叠加基准。

## 6. 中间控制台：控制模式与 CARLA 的映射

| 控制项 | 前端行为 | CARLA/平台侧实现 |
| --- | --- | --- |
| AUTO | 算法接管 | 控制指令来自算法接口（§7）；无算法时为 TrafficManager 式的定速跟驰（Demo 行为） |
| LOCAL | 键盘/方向盘 | `VehicleControl` 直接下发（油门/转向/刹车） |
| REMOTE | 远程控制 | 同一控制接口，来源标记为 remote（权限/审计在系统管理层） |
| STOP | 停车 | 油门/刹车归零 + hand_brake，任务保持运行 |
| Routing | 路径配置 | 目标点配置（CARLA 导航点；完整路径规划由算法侧提供） |
| Localization | 定位状态 | GNSS 传感器 + 自车位姿（CARLA 真值；定位算法输出接入后替换） |
| Motion | 运动状态 | 自车速度/加速度/横摆角（快照 ego 字段） |
| MRM | 最小风险状态 | 安全逻辑（本平台实现：紧急制动 + 靠边停车策略，触发后状态机进 MRM） |
| Speed Limit | 速度上限 | 下发 targetSpeed，平台侧钳制（CARLA 侧无硬限速，需控制层执行） |
| Emergency | 紧急制动 | 立即全刹车 + 状态 emergency=true，快照与事件同步上报 |

## 7. 算法接入（AI 在环的“AI”）

CARLA 是仿真环境，不是自动驾驶算法。算法来源：自研规划/控制、ROS 2
组件、Autoware、外部算法服务。接入方式（按优先级）：

1. **平台 API**：算法作为外部服务，通过 WebSocket 控制帧
  （`{type: "control", steer, throttle, brake}`）+ REST 状态读取接入；
   与 Demo/ CARLA 无关，换引擎不用改算法。
2. **ROS 2 桥**（二期）：`carla-ros-bridge` 把 CARLA 话题转 ROS 2，
   Autoware 可直接跑通；平台侧再提供 ROS 2 控制回注。
3. **容器内算法**：算法与平台同机部署，走同一 WebSocket。

## 8. Project Chrono：分阶段，不是一期融合

一期（现在）：CARLA 独立运行。CARLA 原生车辆动力学（Unreal Chaos
车辆模型）满足城市仿真、传感器验证、算法在环。

二期（触发条件：CARLA 原生动力学无法满足某项精度要求时）：接入
Chrono::Vehicle，建立车辆动力学适配层——Chrono 计算自车动力学状态，
每步同步给 CARLA（只同步位姿/速度，不由 CARLA 再算动力学），
传感器仍由 CARLA 出。必须解决的接口点：

- 时间同步：同一 0.05 s 主时钟，Chrono 内部 1 ms 子步；
- 坐标系：Chrono（右手系，Z 上）↔ CARLA（左手系）换算，与 §3 同一约定；
- 控制交接：油门/转向/制动 → Chrono 轮胎力/悬架 → 位姿回注 CARLA；
- 碰撞协调：碰撞检测以 CARLA 为准，Chrono 不再算接触；
- 版本：CARLA-CHRONO 集成历史上有版本与构建条件限制，选型时按
  0.9.16 + 对应 Chrono 版本实测，不假定“装上就能融”。

三期：对轮胎、悬架、转向、制动、极限工况做模型标定与验证（ISO 3888-2 /
ISO 4138 实车对照，见技术方案 §3.4 的验证方法）。

## 9. 部署拓扑

```
GPU 机器 (Linux + NVIDIA 驱动 + Docker + nvidia-container-toolkit)
 ├─ carla:0.9.16            :2000-2002  (Unreal, -RenderOffScreen)
 ├─ platform-api            :8000       (FastAPI, CARLA_HOST=carla)
 └─ sim-workstation         :4173       (Vite preview, 代理 /api /ws)
启动：docker compose -f deploy/docker-compose.yml \
                     -f deploy/carla/docker-compose.carla.yml up --build
无 GPU 的机器：只起后两个容器，用 Demo 适配器（全部流程可跑）。
```

## 10. 验收标准（GPU 机器实测）

- 连接返回 version 0.9.16；左视口为 CARLA 城市实景；右视口点云实时更新；
- NPC 在 Town03 正常行驶、不穿模；控制面板能控车；精度报告正常；
- 停止后重开任务能重建车辆；Demo/CARLA 切换不需要改前端代码。

## 11. 已知未实现 / 诚实边界

- 端到端实跑未验证（本 VM 无 GPU、无 CARLA 服务器）；适配器逻辑由
  单元测试 + 无服务器失败路径测试覆盖，见 `test_carla_adapter.py`。
- 视频生产路径 WebRTC 未实现（开发期 JPEG 轮询）。
- ROS 2 桥、Autoware 接入未实现；OpenSCENARIO 场景文件未解释执行
  （场景仍以地图 + TrafficManager + 任务参数表达）。
- Chrono 融合未开始（按 §8 分阶段）。
- CARLA 摩擦系数不可全局设置；需求书 §2.4 的 μ 0.1-0.9 在 CARLA 模式
  下不生效（Demo 模式下生效），已在 `docs/assumptions.md` 记录。
