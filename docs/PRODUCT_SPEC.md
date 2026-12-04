# 自动驾驶人工智能在环测试平台：Vibe Coding 产品开发规格书
版本：1.0 | 依据：上传的《自动驾驶人工智能在环测试平台技术要求》

> **核心产品要求：虚拟仿真必须是独立显示屏/独立窗口中的全屏工作站，参照用户上传的 AWsim 截图，不得设计成后台管理系统里的普通页面。** 管理端与仿真工作站分离。

## 0. 给 Vibe Coding 工具的项目级指令
你是资深全栈工程师。先阅读仓库和本文档，检查已有代码，不能未经检查覆盖项目。按阶段实现、运行、测试、修复，禁止一次性生成大量未验证代码。禁止无响应按钮、空页面、随机数据冒充真实结果。所有模拟数据必须有醒目的 Demo 标识；真实 CARLA 未接入时，不得宣称真实仿真。每阶段更新 `docs/progress.md`、`docs/assumptions.md`、`docs/requirements-matrix.md`。中文界面。优先交付可验证闭环而不是堆页面。

## 1. 产品目标和闭环
实现：场景配置 → 仿真运行 → 传感器/车辆状态 → AI算法 → 控制指令校验 → CARLA执行 → 环境反馈 → 数据采集 → 指标测评 → 报告/迭代。

```mermaid
flowchart LR
 A[场景和测试任务] --> B[仿真引擎]
 B --> C[传感器和车辆状态]
 C --> D[AI算法]
 D --> E[控制指令校验]
 E --> B
 B --> F[数据记录]
 F --> G[测评与报告]
```

## 2. 技术要求功能映射
- **虚拟仿真环境**：高速、城市、乡村、停车场；道路施工、损坏、积水等异常；机动车、公交、货车、行人、非机动车；随机/违规行为；天气、光照、能见度；道路附着系数0.1–0.9；Camera、LiDAR、Radar、超声波等传感器及故障注入；车辆参数配置；可视化场景编辑；OpenDRIVE/OpenSCENARIO导入能力按引擎版本验证。
- **AI算法接入**：离线包、在线API；支持Python/C++等算法，TCP/UDP、ROS/ROS2等接口按阶段实现；传感器/车辆状态输入，转向/油门/制动/轨迹输出；算法独立启停、多算法并行、参数调试、版本管理、异常检测。
- **闭环控制**：可配置同步模式、控制策略、限幅/平滑、超时策略；显示闭环延迟、数据速率、算法与环境状态；暂停、继续、终止、重启和异常恢复。
- **场景/任务**：场景分类、检索、版本、模板、导入；测试任务创建、批量矩阵、定时、状态监控、失败原因、重跑、报告。
- **测评**：基础性能（延迟、资源、吞吐、精度、召回、漏检、误检、多模型稳定性）；感知；决策规划；鲁棒性（噪声、遮挡、天气、丢帧、负载）；泛化（陌生道路/城市/参与者/边界场景）。
- **云控协同**：至少4辆VUT配置；BSM注入字段/时间戳/坐标/速度控制；记录每辆VUT云控调度指令。只允许指向授权仿真接口，测试网络与生产网络隔离。
- **数据与系统**：数据导出CSV/JSON；图像、点云、日志、录像归档；用户/角色/审计；备份恢复；CPU/GPU/内存/显存/网络/存储监控。

## 3. 产品界面
### 3.1 显示屏分工
- **屏幕A：平台管理端**，管理场景库、车辆、传感器、算法、任务、测评、数据、资源、权限、验收。
- **屏幕B：独立虚拟仿真工作站**，路由 `/sim-workstation`，可通过管理端“打开工作站”新开窗口，用户拖到指定显示屏后全屏。网页不能保证自动定位到物理显示器。工作站不显示管理端侧栏。

### 3.2 工作站严格参照AWsim布局
深色专业工作站，视口优先，控制面板紧凑、可折叠，布局比例（1920×1080参考）：左侧驾驶视口约50%、中央控制区约20%、右侧LiDAR约30%，宽度可调整并保存。

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ AW-HIL / 场景 / Engine / FPS / 仿真时钟 / RUN-PAUSE-STOP / Fullscreen         │
├──────────────────────────────┬──────────────────┬───────────────────────────┤
│                              │                  │                           │
│   DRIVER / CAMERA VIEWPORT   │   CONTROL PANEL  │      3D LIDAR VIEW        │
│   城市道路、自车、交通参与者  │ Auto/Local/Remote│      Point Cloud          │
│                              │ Routing/定位      │ 坐标系、目标、道路         │
│ HUD: Camera、车辆信息、       │ Motion/MRM        │ 相机操作/复位              │
│ Traffic、Time scale、控制模式 │ 速度限值/Emergency│                           │
├──────────────────────────────┴──────────────────┴───────────────────────────┤
│ 车速 / 档位 / 仿真时间 / FPS / 算法状态 / 传感器状态 / 延迟 / 事件           │
└──────────────────────────────────────────────────────────────────────────────┘
```

### 3.3 顶部工具条
场景名/版本、引擎连接状态、Connect/Disconnect、保存、Undo/Redo、Select、Move Camera、Focus、Measure、2D Pose Estimate、2D Goal Pose、Actor创建、视角预设、全屏、FPS/仿真时间。尚未实现的工具不得显示为可用按钮。

### 3.4 左侧驾驶视口
真实模式显示CARLA相机流；Demo模式显示明确标识的模拟画面。视角：Follow、Third Person、Top、Free Camera、Sensor Camera（根据实现能力）。HUD可隐藏，包含相机、车辆信息、输入状态、车速、转向、加速度、档位、危险状态、Traffic Settings、NPC数量、随机种子、Follow Camera、Time Scale、Control Mode（Autonomous/Local/Remote/Stop）、输入设备（Keyboard/Joystick等，真实设备能力按实现标记）。支持截图。

### 3.5 中央控制区
状态卡：算法/自动驾驶控制状态、Auto/Local/Remote/Stop、Routing/路线状态、Localization、Motion、MRM State、MRM Behavior、速度上限、Emergency。操作必须做前置校验、确认、审计；未连接引擎时只允许Demo演示。MRM若无真实安全策略只显示模拟状态，不宣称安全功能已实现。

### 3.6 右侧点云视口
Three.js独立场景；点云来自CARLA LiDAR或Demo provider；支持旋转/平移/缩放/复位、点大小、颜色（距离/高度/强度）、范围过滤、坐标系、车辆/Actor叠加、帧率和延迟显示。使用BufferGeometry复用内存，避免每帧创建大量对象。数据源明确标记。

### 3.7 视口联动和编辑
选择Actor后视口聚焦并同步对象树/属性；传感器显示坐标系；摄像头与点云可同步选择自车；保存布局预设。场景编辑支持道路/地图选择、自车、生成点、Actor、行为/路线/触发器、天气/路面、传感器挂载和参数、故障注入、事件时间线、模板、草稿/发布版本、校验、JSON导入导出及版本比较。

### 3.8 环境、交通、车辆、传感器配置
- **环境**：晴/阴/雨/雪/雾/沙尘/夜间/黎明/黄昏；云量、雨量、雾、光照、能见度、路面状态、附着系数0.1–0.9。引擎不支持的参数明确提示；运行中不可改的参数禁用并解释。
- **交通Actor**：轿车、SUV、货车、公交、摩托、自行车、电动车、行人、障碍物、交通灯；数量、模型、位置、朝向、速度、行为、路线、触发条件、随机种子；跟车、变道、超车、停车、横穿、随机、违规行为。能力不足标记需扩展/模拟。
- **车辆模型**：质量、轴距、轮距、质心、悬架、轮胎、驱动、动力、制动、转向（按车型/引擎能力）；参数版本和来源。不得把CARLA简化模型说成高精度轮胎/悬架模型。
- **传感器**：Camera、LiDAR、Radar、IMU、GNSS、Ultrasonic；安装位置、朝向、频率、分辨率、范围、噪声、故障；按引擎能力配置，支持预览和状态。传感器参数不受引擎支持时标为限制。

### 3.9 时间轴
Run/Pause/Resume/Stop/Step/Restart、速度倍率、仿真时间/帧号、事件标记（碰撞、异常、控制事件）、数据回放、事件跳转、回放速度。能力不支持的操作明确禁用。

## 4. 工程建议
### 4.1 技术栈（开源依赖，许可证交付时复核）
- 前端：Vue3、TypeScript、Vite、Vue Router、Pinia、Element Plus、Three.js、ECharts、WebSocket、WebRTC（视频）、Vitest、Playwright。
- 服务：FastAPI（仿真编排/CARLA Python API方便），若现有Java业务服务则复用，不强制替换。
- PostgreSQL业务数据、Redis缓存/状态、MinIO媒体/点云/场景包、WebSocket状态/事件、WebRTC媒体、Docker Compose。
- CARLA独立服务；Chrono作为可选车辆动力学适配器，第一期不强制深度集成。ROS/ROS2按算法接入需要。
- 指标/日志可按阶段使用Prometheus/Grafana及结构化日志。

### 4.2 推荐目录
```text
aw-hil/
 apps/web-admin/ apps/sim-workstation/
 services/platform-api/ services/simulator-adapter/ services/algorithm-gateway/
 services/evaluation-service/ services/media-service/
 packages/api-client/ packages/protocol/ packages/scenario-schema/ packages/ui-components/
 deploy/docker-compose.yml docs/ README.md
```
若工具不擅长monorepo，先单Vue应用，独立工作站入口和模块边界必须保留。

## 5. 数据模型
### Scenario
```json
{
 "id":"uuid","name":"场景名","category":"urban","tags":[],"version":1,
 "engine":"CARLA","map":{"mapId":"Town03"},
 "egoVehicle":{"vehicleModelId":"id","spawnPose":{"x":0,"y":0,"z":0,"yaw":0}},
 "actors":[],"environment":{"weather":"clear","visibilityMeters":1000,"roadFriction":0.8},
 "sensors":[],"timeline":[],"createdAt":"","updatedAt":""
}
```
### Actor
```json
{"id":"uuid","type":"vehicle|pedestrian|cyclist|traffic_light|obstacle","model":"","pose":{"x":0,"y":0,"z":0,"yaw":0},"behavior":{"type":"waypoint|speed|lane_change|crossing|rule_violation","parameters":{}},"schedule":{"startTime":0,"trigger":null}}
```
### Sensor
```json
{"id":"uuid","type":"camera|lidar|radar|imu|gnss|ultrasonic","parentActorId":"ego","transform":{"x":0,"y":0,"z":0,"roll":0,"pitch":0,"yaw":0},"parameters":{},"faults":[]}
```
### Algorithm
```json
{"id":"uuid","name":"","type":"perception|prediction|planning|control|fusion|full_stack","mode":"offline|online","version":"1.0","entry":{},"protocol":"tcp|udp|http|websocket|ros|ros2","inputMapping":[],"outputMapping":[],"parameters":{},"resourceLimits":{},"status":"configured"}
```
### Task/Run
任务包含场景版本、算法版本、参数矩阵、重复次数、随机种子、计划时间、评测条件、状态；Run保存配置快照、引擎版本、frame、仿真时间、系统时间、车速/姿态/加速度、算法状态、传感器状态、闭环延迟、事件和数据引用。

## 6. 算法接口和闭环
### 输入
包含timestamp/frameId、场景ID、自车位置/航向/速度/加速度/转向、传感器数据引用（图像/点云不直接塞入普通API payload）。
### 输出
包含timestamp/frameId、转向、油门、制动、目标速度、轨迹、来源和状态。
校验格式、时间戳、frameId、范围、频率、超时、NaN/Inf、指令冲突和过期数据。异常记录原始数据、报警并按配置暂停闭环。

### Run状态机
```mermaid
stateDiagram-v2
[*] --> CREATED
CREATED --> PRECHECK
PRECHECK --> READY:通过
PRECHECK --> FAILED:失败
READY --> RUNNING
RUNNING --> PAUSED
PAUSED --> RUNNING
RUNNING --> STOPPING
PAUSED --> STOPPING
RUNNING --> ERROR
ERROR --> RECOVERING
RECOVERING --> RUNNING
RECOVERING --> FAILED
STOPPING --> COMPLETED
```

### 预检查
引擎、地图、场景、Actor、传感器、算法健康、接口映射、闭环配置、存储空间、资源。失败逐项解释，不允许开始。

同步规则：固定步长/同步模式、传感器频率和frameId/time定义必须文档化；不得按消息到达顺序直接推断仿真时间。记录sensor采集、传输、推理、校验、执行各阶段延迟。真实性能需实际测量。

## 7. 云控协同
至少4个VUT配置、车辆状态/路径/算法状态；BSM注入字段（时间戳、坐标、速度、航向、ID等按协议）、注入时间/周期/次数/目标、发送记录、接收状态、云控调度指令捕获接口。只对授权仿真端执行，绝不默认连接生产云控。

## 8. 任务、评测和数据
任务流程：选择场景/版本→算法/版本→参数矩阵→重复次数/随机种子→指标阈值→预检查→排队/执行→采集→评测→报告/归档。矩阵支持天气、能见度、附着系数、行为、故障、算法版本；预览组合数和并发限制。
任务状态：Draft/Queued/Precheck/Running/Paused/Completed/Failed/Cancelled。失败重跑保留原Run配置快照。

指标：推理均值/P95/P99（数据充分时）、资源占用、FPS、吞吐；感知TP/FP/FN、Precision/Recall/F1、漏检/误检、距离/速度/航向误差；决策规划轨迹偏差、完成率、违规/碰撞/近碰、接管/降级、目标速度误差、加速度/横向冲击；鲁棒性故障下性能变化、失败率、恢复时间；泛化按地图、路况、参与者和未见场景分组。每项指标必须记录公式、单位、数据来源、真值依赖、阈值、版本和缺失处理。没有数据不生成虚假评分。

数据中心管理场景、标准文件、算法包、图像/视频、点云、雷达、车辆状态、控制、轨迹、事件、测评和报告；采集配置、Run索引、容量估计、存储失败、保留策略、导出CSV/JSON和媒体。

## 9. API规范
统一前缀 `/api/v1`，响应：
```json
{"code":0,"message":"success","data":{},"traceId":"trace"}
```

### 主要API
| 方法 | 路径 | 功能 |
|---|---|---|
| GET/POST | `/scenarios` | 列表/创建 |
| GET/PUT | `/scenarios/{id}` | 详情/更新 |
| POST | `/scenarios/{id}/validate` | 校验 |
| POST | `/scenarios/{id}/versions` | 发布 |
| POST | `/scenarios/import` | 导入 |
| GET | `/engine/status` | 状态/能力 |
| POST | `/engine/connect` `/disconnect` | 连接 |
| GET | `/engine/maps` | 地图 |
| POST | `/engine/maps/load` | 加载地图 |
| POST | `/engine/run/start|pause|resume|stop|step|restart` | 控制 |
| POST | `/engine/actors` | 创建Actor |
| DELETE | `/engine/actors/{id}` | 删除Actor |
| PUT | `/engine/environment` | 环境设置 |
| PUT | `/engine/vehicle/control` | 控制 |
| GET/POST | `/algorithms` | 算法列表/配置 |
| POST | `/algorithms/upload` | 上传包 |
| POST | `/algorithms/{id}/start|stop|validate` | 管理算法 |
| GET | `/algorithms/{id}/health|logs` | 状态/日志 |
| GET/POST | `/tasks` | 任务列表/创建 |
| POST | `/tasks/{id}/precheck|start|pause|stop|retry` | 任务控制 |
| GET | `/tasks/{id}/runs` | 子Run |

WebSocket `/ws/v1/run/{runId}`事件包含type、runId、frameId、simulationTime、timestamp、payload。支持退避重连、序列检测、断线标记、重连后状态快照。高频视频/点云采用独立数据通道或媒体流，WebSocket用于控制与轻量状态。

### Engine Adapter接口
```python
class SimulatorAdapter:
 async def get_status(self): ...
 async def connect(self, config): ...
 async def disconnect(self): ...
 async def get_capabilities(self): ...
 async def load_map(self, map_id): ...
 async def load_scenario(self, scenario): ...
 async def spawn_actor(self, config): ...
 async def destroy_actor(self, actor_id): ...
 async def set_environment(self, config): ...
 async def start_run(self, config): ...
 async def pause_run(self): ...
 async def resume_run(self): ...
 async def stop_run(self): ...
 async def step(self): ...
 async def apply_vehicle_control(self, control): ...
 async def subscribe_state(self, callback): ...
 async def subscribe_sensor(self, sensor_id, callback): ...
```
实现Demo Adapter和CARLA Adapter；Chrono可选。能力通过get_capabilities声明，前端据此启用功能。

## 10. Demo与真实引擎隔离
Demo Adapter使用固定可复现数据；能演示编辑、运行、暂停、事件、点云和状态；所有数据标Demo source，Demo结果不能混入真实测试报告除非报告明确标识。CARLA Adapter须支持版本/地址配置、状态、地图、Actor、传感器、摄像头、LiDAR、车辆状态、环境、控制、同步模式、断连重连。CARLA API随版本变化，不能凭假设实现，应验证目标版本。能力矩阵示例：camera、lidar、radar、runtime weather、friction、OpenDRIVE、OpenSCENARIO、sync、step、multi-vehicle。

## 11. 安全、权限、稳定性
RBAC：管理员、测试人员、算法开发人员、只读角色。审计：删改、发布、启动/停止闭环、Emergency、数据导出、权限变更。上传校验、大小限制、哈希、容器隔离执行未知算法包、资源限制、网络隔离、凭证加密、禁止秘密写日志、备份恢复。健康检查、Run持久化、断线重连、数据写入失败告警、恢复策略、关联Run ID日志。

## 12. Vibe Coding开发阶段
### Phase 0：仓库分析
检查现状；建立需求映射、假设、计划、进度文档；不要大量编码。
### Phase 1：工程骨架
Vue、路由、Pinia、UI、FastAPI、数据库迁移、Redis/MinIO、Compose、登录/RBAC基础；前后端可运行。
### Phase 2：独立工作站
独立窗口、AWsim三栏布局、全屏、HUD、控制区、顶部工具、底部状态、面板折叠/调整；1920×1080验收。
### Phase 3：Three.js演示视口
点云、Actor、坐标、视角控制、真实FPS、Demo标签、资源释放。
### Phase 4：场景编辑
对象树、Actor属性、环境/传感器、校验、保存、版本、JSON导入导出。
### Phase 5：CARLA接入
Adapter、连接、地图、Actor、自车、Camera/LiDAR、状态、控制、环境、同步、断连恢复；至少运行一个真实场景。
### Phase 6：算法和闭环
在线connector、输入输出映射、指令校验、超时、告警、暂停、健康、Run持久化。
### Phase 7：场景库和任务
分类、检索、版本、任务矩阵、预检查、状态机、批量、失败重跑。
### Phase 8：测评与数据
事件、采集、指标、曲线、检索、报告、CSV/JSON导出。
### Phase 9：云控协同
4VUT配置、BSM注入、记录、云控命令采集接口、网络隔离。
### Phase 10：资源/系统/安全
资源监控、权限、审计、备份恢复、稳定性。
### Phase 11：部署和验收
部署脚本、手册、测试报告、需求映射、API文档、故障排查、许可证清单。
每阶段执行测试、修复、更新progress、需求映射和测试记录后再进入下一阶段。

## 13. 验收测试
- UI：独立窗口、全屏、布局、HUD、视口操作、对象编辑、保存、模式、急停确认、状态、断线恢复、Demo标识。
- 引擎：连接/断开、地图、Actor、传感器、Camera/LiDAR、环境、控制、start/pause/resume/stop/step、同步、恢复。
- 算法：接入、失败、超时、心跳、非法指令、越界、过期帧、错序、多模块并行、独立停止。
- 任务：创建、预检查失败/通过、运行、暂停、终止、失败、重跑、批量、报告。
- 性能：在目标硬件、固定版本、地图、传感器、Actor数、算法和模式下测量；记录硬件、版本、场景、时间、帧率/延迟分布、资源、异常。不能用UI显示或模拟数据声称满足60fps/低延迟。
- 需求映射表包含原条款、模块、状态、说明、验收方法、证据路径、限制。

## 14. Vibe Coding启动提示词
把本文保存为 `docs/PRODUCT_SPEC.md` 后，在工具中粘贴：

```text
请完整阅读 docs/PRODUCT_SPEC.md 和当前仓库。先只执行Phase 0：检查仓库、运行环境、已有技术栈和代码；输出开发计划、架构、风险；创建/更新 docs/requirements-matrix.md、docs/assumptions.md、docs/progress.md。不要立即大量编码。完成后等待我确认Phase 1。每阶段都必须编码、运行、测试、修复并记录。未实现或模拟功能必须明确标识。虚拟仿真工作站必须独立窗口/全屏，严格参考AWsim截图的驾驶视口约50%、控制面板约20%、LiDAR约30%三栏布局，不能做成后台普通页面。
```

阶段推进提示词：
```text
请按PRODUCT_SPEC.md和progress.md开发下一阶段。先确认范围与依赖，然后直接实现。完成后运行项目和相关测试，修复问题，更新进度、需求映射和测试记录。未完成、模拟、引擎未接入项必须列明。不要只输出代码片段或方案。
```

## 15. 最终交付
源代码、前后端、部署配置、迁移、env示例、运行说明、API文档、引擎接入、算法接入、场景配置、工作站操作、测试方案/报告、需求映射、架构、数据字典、故障排查、安全、许可证清单、Demo/真实能力差异、已知限制。

**完成定义：** 管理端主要流程可用；独立AWsim风格工作站可交互；Demo闭环可完整演示且标识清楚；CARLA连接和已实现功能可验证；场景/Actor/环境/传感器可配置保存；算法与闭环有实际执行路径；任务、数据和报告可追踪；权限/日志/部署文档和测试证据齐全。不要以“页面生成”作为完成标准。
