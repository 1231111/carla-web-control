# 需求映射表 (docs/requirements-matrix.md)

> 依据：`docs/PRODUCT_SPEC.md`。状态：✅ 已实现并验证 / 🟡 部分实现 / ❌ 未实现（后续阶段）。
> “证据”指本次交付中可复现的检查点；Demo 数据一律标注 DEMO，不得作为真实测试结果。

## 规格 §3 — 产品界面

| 规格条款 | 模块 | 状态 | 说明 / 证据 |
|---|---|---|---|
| §3.1 屏幕分工：管理端与工作站分离 | apps/sim-workstation | ✅ | 工作站为独立 Vue 应用，路由 `/sim-workstation`，无管理端侧栏；管理端（Screen A）不在本次范围 |
| §3.2 工作站严格参照 AWsim 布局：左驾驶视口 ~50%、中控制区 ~20%、右 LiDAR ~30%，宽度可调并保存 | Workstation.vue | ✅ | 三栏网格 + 顶部布局比例滑杆（左栏 40–60%）；各栏可折叠；布局保存未实现（刷新后恢复默认）🟡 |
| §3.3 顶部工具条：场景/引擎状态/Connect/Disconnect/保存/Undo/Redo/视角/全屏/FPS/仿真时间 | Workstation.vue | 🟡 | 场景名、引擎状态、Connect/Disconnect、Run/Pause/Step/Stop/Restart、全屏、FPS、仿真时间已实现并接后端；Undo/Redo、2D Pose/Goal、Actor 创建、Measure 未实现——按规格要求未显示为可用按钮 |
| §3.4 左侧驾驶视口：Demo 画面明确标识；视角 Follow/Third/Top/Free；HUD 可隐藏；Camera、车辆信息、Traffic、Time scale、控制模式、输入设备；截图 | driverView.ts | ✅ | Three.js 城市路口 + 程序化自车/NPC + 红色激光线 + Camera PiP（真实二次渲染）；HUD 含车辆信息/Time scale/Traffic/控制模式；键盘输入（Local 模式）；截图按钮；DEMO 标识 |
| §3.5 中央控制区：Auto/Local/Remote/Stop、Routing、Localization、Motion、MRM、速度上限、Emergency（确认+审计） | ControlPanel.vue | ✅ | 全部状态行已实现并接后端；Emergency 需确认，触发后 MRM Active；审计日志为后端事件列表（未做独立审计表）🟡 |
| §3.6 右侧点云视口：Three.js 独立场景；旋转/平移/缩放/复位；点大小/颜色；坐标系/车辆叠加；帧率/延迟；BufferGeometry 复用；数据源标记 | lidarView.ts | ✅ | 正交 BEV、单 BufferGeometry 原地更新 ~4000 点、绿规划轨迹、自车标记、拖拽旋转/平移、滚轮缩放、复位、点大小/颜色模式；“DEMO LiDAR”标记 |
| §3.7 视口联动和编辑 | — | ❌ | 对象树/属性同步、场景编辑、JSON 导入导出为 Phase 4，未实现 |
| §3.8 环境/交通/车辆/传感器配置 | 后端 + 前端 HUD | ✅ | 环境（天气/雨/雾/昼夜/摩擦 0.1–0.9）可配置并生效；交通数量/种子可配；Phase 4：传感器参数（LiDAR 线数/测距/噪声/故障、雷达/摄像头）可配并生效，车辆动力学参数（质量/轴距/轮胎刚度）可在 `BicycleParams` 中配置；前端配置界面未做（仅 API）🟡 |
| §3.9 时间轴：Run/Pause/Resume/Stop/Step/Restart、倍率、仿真时间/帧号、事件标记、回放 | 后端 + 前端 | 🟡 | 运行控制与事件标记已实现；数据回放/事件跳转未实现 |

## 规格 §5 — 数据模型

| 条款 | 状态 | 说明 |
|---|---|---|
| Scenario / Actor / Sensor / Algorithm / Task-Run 模型 | 🟡 | 后端内存模型覆盖 Scenario、Task、Run、Actor（NPC）、环境；Sensor/Algorithm 为最小字段（DemoAlgorithm、camera/lidar/radar 状态）；无数据库持久化 |

## 规格 §6 — 算法接口和闭环

| 条款 | 状态 | 说明 |
|---|---|---|
| Run 状态机 CREATED→PRECHECK→READY→RUNNING→PAUSED→STOPPING→COMPLETED/ERROR | 🟡 | 后端实现 idle/running/paused/stopped + precheck；ERROR/RECOVERING 未实现 |
| 预检查（引擎/地图/场景/Actor/传感器/算法/存储/资源） | 🟡 | `/tasks/{id}/precheck` 返回 6 项检查；失败逐项解释，未实现资源/存储检查 |
| 固定步长/同步、延迟记录 | ✅ | dt=0.05 s；延迟以 WS/轮询 RTT 近似显示，未做分阶段延迟测量 |
| 指令校验（范围/频率/超时/NaN/过期） | ❌ | Phase 6，未实现 |

## 规格 §9 — API 规范

| 条款 | 状态 | 证据 |
|---|---|---|
| 统一前缀 `/api/v1`，响应 `{code,message,data,traceId}` | ✅ | 全部端点同信封；错误同信封 code≠0（404/400/501 已验证） |
| Scenarios 列表/创建/详情/更新/校验/发布/导入 | 🟡 | 列表/创建/详情/校验/发布已验证；导入为占位（未实现文件解析） |
| Engine 状态/连接/断开/地图/加载地图 | ✅ | 已验证；Demo 连接通过；CARLA 连接在无服务器时返回 501 结构化失败（test_carla_adapter） |
| Run start/pause/resume/stop/step/restart | ✅ | Demo 已验证；CARLA 适配器实现同接口，端到端待 GPU 机器验证 |
| Actors 创建/删除 | ❌ | 未实现（NPC 由 run/start 的 npcCount/seed 生成） |
| Environment / Vehicle control | ✅ | 已验证；摩擦越界返回 400 |
| Algorithms 列表/配置/上传/启停/健康/日志 | ❌ | 仅返回 DemoAlgorithm 占位信息；Phase 6 |
| Tasks 列表/创建/precheck/start/pause/stop/retry/runs | ✅ | 已验证 precheck/start/runs/pause/retry |
| WebSocket `/ws/v1/run/{runId}`（snapshot、~10 Hz state、event、重连） | ✅ | 已验证 snapshot + 61 条 state/6 s；重连退避在前端实现 |

## 规格 §10 — Demo 与真实引擎隔离

| 条款 | 状态 | 证据 |
|---|---|---|
| Demo Adapter 固定可复现数据，全部标 DEMO | ✅ | 种子 42 默认；界面多处 DEMO 标识；后端 `source:"demo"` |
| CARLA Adapter 能力矩阵、版本/地址配置、断连重连 | 🟡 | Phase 5 已实现：真实连接（同步模式 0.05 s）、Tesla Model 3 自车、TrafficManager NPC、LiDAR/摄像头/雷达/GNSS/碰撞传感器、BSM、坐标换算、断连清理；`carla==0.9.16` 客户端已装；13 个单元测试通过；**端到端实跑待 GPU 机器验证**，见 `deploy/carla/README.md` |

## 规格 §2 / §7 / §8 / §11 — 其余

| 条款 | 状态 | 说明 |
|---|---|---|
| 测评指标、报告、数据导出 | 🟡 | Phase 4：精度报告 `/api/v1/precision/report`、BSM JSON/CSV 导出已实现；通用测评/报告仍为 Phase 8 |
| 云控协同（4 VUT、BSM 注入） | 🟡 | Phase 4：BSM 生成与记录（ego + 前 4 NPC，共 5 VUT，每步记录）已实现；真实云控对接、BSM 注入、调度指令捕获未实现（Phase 9） |
| 资源监控、RBAC、审计、备份恢复 | ❌ | Phase 10 |
| 部署与验收文档 | 🟡 | README + Compose + 两份 Dockerfile（2026-11-28）；`docker compose up` 仍未验证（本机无 Docker） |

## Phase 4 — 精度升级（2026-11-30，需求书 §2.1.2 / §2.4 / §2.6 / §2.9.1）

“来源”列区分：**原文** = 需求书原文有数值或明确要求；**我方提议** = 需求书只定性要求、阈值为我方设定（见 assumptions.md A13–A16），不得引用为需求书要求。

| 需求书条款 | 精度项 | 来源 | 状态 | 说明 / 证据 |
|---|---|---|---|---|
| §2.4 路面摩擦系数 0.1–0.9 可调 | 摩擦边界 0.1/0.9 接受、越界 400 | 原文 | ✅ | `PUT /engine/environment`；测试覆盖 0.1/0.9 通过、0.09/0.91 返回 400 |
| §2.4 传感器参数可配置（分辨率/帧率/测距/噪声），支持故障遮挡/失灵 | LiDAR/雷达/摄像头配置接口 + 故障模式 | 原文（定性） | ✅ | `POST /api/v1/precision/sensors/config`；fault=blocked/failed 时零回波；配置越界返回 400 |
| §2.4 至少 4 辆网联车，BSM 时间戳/坐标/速度可精确控制，可捕获云控调度指令 | BSM 生成与记录、JSON/CSV 导出 | 原文（部分） | 🟡 | 每步 5 个 VUT（ego + 4 NPC）记录，时间戳取仿真时钟；真实云控对接与指令捕获未实现 |
| §2.9.1 单场景仿真帧率 ≥60fps | 步耗时统计接口（impliedMaxFps） | 原文（硬件要求） | 🟡 | 代码侧提供单步耗时统计；浏览器渲染帧率与目标硬件实测未做 |
| §2.6 闭环延迟、数据传输速率实时监控 | 步耗时 + 指令到执行延迟统计 | 原文（定性） | 🟡 | `/api/v1/precision/report` 含 stepComputeMs 与 commandLatencyMs；WS 状态带 simTime/frameId；传输速率未单独统计 |
| §2.4 精准模拟加速/制动/转向/侧滑 | 3 自由度自行车模型（1 ms 子步），可切换回运动学模型 | 我方提议 | ✅ | 稳态横摆增益与解析值偏差 0.0%（实测 ratio 1.000）；制动距离与理论值偏差 ≤0.1%（μ=0.8/0.3）；侧滑角可输出 |
| §2.1.2 感知距离/速度/航向角估测 | 传感器模型 + 真值/测量值 + 误差统计 | 我方提议 | ✅ | 零噪声时误差全为 0；默认噪声下 20 次扫描平均 RMSE：LiDAR 0.048 m、雷达测距 0.090 m、雷达径向速度 0.183 m/s、摄像头方位角 0.28°，均在提议阈值内 |
| 确定性/可复现（规格隐含） | 同种子同配置逐帧状态哈希一致 | 我方提议 | ✅ | 200 帧逐帧哈希一致（kinematic 与 bicycle 均测）；`/api/v1/precision/determinism` 接口 |
