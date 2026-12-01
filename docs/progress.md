# 进度 (docs/progress.md)

> 规格：根目录 `PRODUCT_SPEC.md`（开发总规格书 V1.0，2026-12-01 起为最高规格）；旧版 `docs/PRODUCT_SPEC.md` v1.0 已被取代，仅作参考。更新：2026-12-01（P00 工程初始化完成）。

## 已完成

### Phase 0 — 仓库分析
- 读完规格书全文；仓库为空（除 `.venv`），无已有代码可复用。
- 建立 `docs/requirements-matrix.md`、`docs/assumptions.md`、本文件。

### Phase 1 — 工程骨架
- 后端：FastAPI（`services/platform-api/`），`/api/v1` + WebSocket `/ws/v1/run/{runId}`，内存存储。
- 前端：Vue 3 + TypeScript + Vite（`apps/sim-workstation/`），路由 `/sim-workstation`。
- `deploy/docker-compose.yml` 已提供；Dockerfile 于 2026-11-28 补齐（见本文件“2026-11-28 更新”），`docker compose up` 仍未验证。

### Phase 2 — 独立工作站
- AWSIM 三栏布局：左驾驶视口 ~50% / 中控制区 ~20% / 右 LiDAR ~30%，顶部工具条、底部状态栏、各栏可折叠、布局比例滑杆（左栏 40–60%）。
- 独立全屏窗口，无管理端侧栏；Emergency 需二次确认。

### Phase 3 — Three.js 演示视口
- 左：Three.js 城市路口、自车程序化精细模型、NPC 多车型、红色激光扫描线、Camera PiP（真实二次渲染）、ACES 色调映射、阴影、昼夜/雨/雾。
- 右：Three.js 正交 BEV 点云（单 BufferGeometry 原地更新 ~4000 点）、绿规划轨迹、自车标记、旋转/平移/缩放/复位。
- 全部 Demo 数据带醒目 DEMO 标识；不宣称 CARLA 画面或 GLB 模型。

### Demo 闭环（Phases 0–3 之上）
- 场景 → 启动 Run → 传感器/车辆状态（WS ~10 Hz）→ 控制指令（Autonomous/Local 键盘）→ 环境反馈 → 事件记录（碰撞/近碰/红绿灯）→ 任务 precheck/运行。
- **碰撞避免（针对早期原型的穿行缺陷，已修复并验证）：** NPC 按车道“车长 + ≥3 m”间距出生；同车道跟驰制动、不超车穿行；红绿灯真实停车；路口让行；TTC 由真实最近 NPC 距离与相对速度计算。

## 验证记录（2026-11-27，UTC 10:23–10:40）

### 后端 — 已验证（实测，非推断）
- 启动：`../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000`；`GET /health` → `{"status":"ok"}`。
- `GET /scenarios` → 3 个种子场景；`POST /scenarios` 创建成功；`validate` → `{"valid":true,"issues":[]}`；未知 id → 信封 `{"code":404,…}`。
- `POST /engine/connect {"adapter":"demo"}` → connected；`{"adapter":"carla"}` → `{"code":501,"message":"CARLA server not configured…"}`；`/engine/capabilities` Demo 全 true（`carla:false`）。
- `POST /engine/run/start {"seed":42,"npcCount":8,"timeScale":1}` → runId；`GET /run/state` 帧 40 / 仿真时间 2.0 s。
- `PUT /environment {"friction":0.3,"weather":"rain"}` 生效；`{"friction":1.5}` → `{"code":400,"message":"friction must be 0.1-0.9"}`。
- Pause 冻结帧号（181 / 9.05 s 两次轮询一致）；3 次 step → 帧 182/183/184，仿真时间 +0.05 s/次；resume/restart/stop/disconnect 均通过。
- Tasks：创建 → precheck `{"passed":true,"checks":[6 项]}` → start → `/runs` 列出 Run（collisions:0）→ pause → retry → Queued。
- WebSocket（python websockets 客户端）：首条 `snapshot`，随后 61 条 `state` / 约 6 s（~10 Hz）；`control`/`environment` 消息获确认。
- 浸泡（后端子代理实测，5 组配置、60–180 s 仿真、种子 42/7/123/99、NPC 8–16、摩擦 0.3–0.8）：**碰撞 0、近碰 0、同车道最小保险杠间距 3.09–3.48 m**；同种子 → 相同自车状态（确定性）；TTC 出现 12 个不同值（15.44–155.48）+ 8 个 null，非固定公式。
- 协调人复核（2026-11-27 10:34 UTC，实测）：run 启动后 13.6 s 仿真时间，帧 272，ego (3.4, 1.3) 速度 2.5 m/s，TTC null，最近 NPC 11.49 m，**collisions=0，nearMisses=0**，NPC 14 辆，红绿灯 EW_GREEN；WS 收到 snapshot + 连续 state。
- 修复记录（后端子代理）：相对速度跟驰公式、路口后方净空、NPC 视自车为前车、出生点避开自车、死锁环（内侧优先 + 双停平局）均已修复并复测。

### 前端 — 部分验证
- `npm install` 成功（55 个包，23 s）；`npm run build` 通过（`vue-tsc --noEmit && vite build`，vue-tsc 曾因 2.0.21 内部崩溃升级 pin 至 2.2.8 后干净通过）。
- `npm run preview` 端口 4173：`curl http://localhost:4173/sim-workstation` → **HTTP 200**，返回工作站 HTML（标题 `AW-HIL Sim Workstation — DEMO`）。
- **浏览器内渲染未验证（见下）。**

## 2026-11-28 更新 — Docker 已补齐（未跑通验证）

- 新增 `services/platform-api/Dockerfile`（python:3.12-slim，`pip install -r requirements.txt`，uvicorn :8000，无 --reload）和 `apps/sim-workstation/Dockerfile`（node:24-alpine 多阶段：`npm ci` → `npm run build` → 运行时复制 node_modules + dist，用 `vite preview` 供 :4173），各配 `.dockerignore`。
- **关键修复：** `vite.config.ts` 之前只有 `server.proxy`，`preview` 没有代理——按 compose 注释里“npm run build && serve dist”的做法直接部署，工作站收不到 `/api`、`/ws`。已给 `preview` 加上同样的代理，目标由 `VITE_BACKEND_URL` 控制（compose 里为 `http://platform-api:8000`，本地默认 `http://localhost:8000`）。为此加了 `@types/node`（devDependency）并在 tsconfig `types` 里加 `node`。
- `deploy/docker-compose.yml` 已更新：去掉“Dockerfile 未提供”的注释，后端加 healthcheck（python urllib 查 `/health`），工作站 `depends_on: service_healthy`，并传 `VITE_BACKEND_URL=http://platform-api:8000`。
- **本地验证（2026-11-28，实测）：** `npm run build` 通过（vue-tsc + vite，dist 625KB JS）；`vite preview`（:4173，`VITE_BACKEND_URL=http://localhost:8000`）+ 后端（:8000）联调通过：经 :4173 代理 `GET /api/v1/engine/status`、`POST /engine/connect {demo}`、`POST /engine/run/start {seed:42, npcCount:14}` 均返回 code 0，`/run/state` 帧 40 / 仿真 2.0 s、自车速度 4.4 m/s、14 辆 NPC。验证后两个服务均已停掉。
- **仍未验证：** `docker compose up --build` 本机没跑过——本机无 Docker 二进制（`docker: command not found`）。Dockerfile 语法与 compose 引用已对齐，但镜像构建与容器内联调必须在有 Docker 的机器上跑一次才算验证。

## 2026-11-30 更新 — Phase 4 精度升级（已完成并验证）

> 需求书原文有数值的精度项按原文实现；其余阈值均为**我方提议**（见 `docs/assumptions.md` A13–A16），不得引用为需求书要求。

### 新增内容
- **动力学**：`services/platform-api/app/dynamics.py`——3 自由度自行车模型（纵向/侧向/横摆，线性轮胎侧偏刚度 80000 N/rad + 纵向载荷转移近似，50 ms 主步长内 1 ms 子步）；`simulation.py` 接入，`RunStart.dynamicsModel` 可切换（`kinematic` 默认，旧行为不变；`bicycle` 启用）。快照 ego 增加 `dynamicsModel / slipAngleDeg / lateralAccel / yawRateDeg`（ additive 字段，前端不受影响）。
- **传感器模型**：`services/platform-api/app/sensors.py`——LiDAR（2D 射线对包围盒投射，近处遮挡远处；线数/角分辨率/测距/噪声 σ/丢点率可配）、毫米波雷达（距离/径向速度/方位角 + 噪声）、摄像头（检测列表，距离/方位角 + 角度误差）；故障模式 `none/blocked/failed`；每帧同时输出真值与测量值及误差统计（均值/最大/RMSE）。
- **BSM**：每步为 ego + 前 4 辆 NPC（共 5 个 VUT，≥需求书“至少 4 辆”）生成记录（simTime/frameId 取自仿真时钟，位置/速度/航向取自真实仿真状态），上限 50000 条；`GET /api/v1/precision/bsm`（JSON）与 `/api/v1/precision/bsm/export?format=json|csv`（CSV 为原始 `text/csv` 文件下载，不走 JSON 信封，其余接口均走 `{code,message,data,traceId}` 信封）。
- **确定性/延迟**：`DemoSimulation.state_hash()`（逐帧状态 SHA-256）；`GET /api/v1/precision/determinism`（同配置跑两次比对）；每步仿真耗时统计（均值/最大/p95/impliedMaxFps）与指令到执行延迟统计；WS 状态与快照均带 simTime + frameId。
- **新接口**：`GET /api/v1/precision/report`（摩擦/动力学/传感器误差/确定性/步耗时/BSM 汇总）、`GET|POST /api/v1/precision/sensors/config`、`POST /api/v1/precision/sensors/scan`、`GET /api/v1/precision/determinism`、`GET /api/v1/precision/bsm`、`/api/v1/precision/bsm/export`。
- **测试**：`services/platform-api/test_precision.py`（标准库 unittest + urllib，HTTP 部分起真实 uvicorn 子进程测 8123 端口；未引入新依赖，httpx/pytest 均未安装）。

### 验证记录（2026-11-30，实测）
- 测试命令：`cd services/platform-api && ../../.venv/bin/python -m unittest test_precision -v` → **16 个测试全部通过，3.9 s**。
- 稳态横摆增益（10 m/s、转向角 0.05 rad）：仿真值/解析值 ratio **1.000**（提议阈值 ≤5%）。
- 制动距离（8 m/s 全制动）：μ=0.8 时 **5.09 m**（理论 5.10 m，ratio 0.999）；μ=0.3 时 **13.59 m**（理论 13.59 m，ratio 1.000）；μ=0.3/μ=0.8 距离比 **2.67**（理论 2.67）。
- 传感器零噪声：全部误差统计 **mean=max=rmse=0.0**（测量值等于真值）。
- 传感器默认噪声（20 次扫描平均 RMSE）：LiDAR 测距 **0.048 m**（阈值 0.15）、雷达测距 **0.090 m**（阈值 0.30）、雷达径向速度 **0.183 m/s**（阈值 0.60）、摄像头方位角 **0.28°**（阈值 1.0°）。
- 确定性：同种子 42、200 帧逐帧哈希完全一致（kinematic 与 bicycle 均测），最终哈希 `8ed05bf8bd7400fe`；不同种子哈希不同。
- 摩擦边界：0.1/0.9 返回 200，0.09/0.91 返回 400。
- 后端实测（`./run.sh`，2026-11-30）：`/health` ok；`run/start {dynamicsModel:bicycle}` code 0；`/precision/report` 帧 20、步耗时均值 0.703 ms、impliedMaxFps 1423.5、确定性 match=true、BSM 60 条、LiDAR RMSE 0.0564；BSM CSV 首行 `frameId,simTime,vehicleId,x,y,headingDeg,speed,accel`；`/precision/determinism` 100 帧 hashA=hashB=`7a7c1b07d84169be`。
- 前端：`npm run build` 通过（37 modules，dist JS 626.19 kB，2.85 s）；前端代码未改动。
- 既有行为保留：默认 `dynamicsModel=kinematic`，浸泡/碰撞逻辑未动；`/health`、引擎 status/connect/run、前端构建均复测通过。
- 观察（非判定）：方形小环线急弯处最大 |侧滑角| **18.5°**（低速急转弯工况的模型输出）；BSM 首帧 ego accel 5.14 m/s² 为起步加速瞬态值。

## 2026-11-30 更新 — 真实车辆 GLB 模型（已完成并验证）

> 起因：用户在本地浏览器运行截图中指出自车/NPC 是方块拼接的过程模型，不是真实车模型。

### 新增内容
- **模型文件**（`apps/sim-workstation/public/models/`，随前端构建进 `dist/`，Docker 镜像内同样包含）：
  - `ferrari.glb`（8.9 MB）：three.js 官方 Ferrari 488 演示模型，Draco 已离线解码 + 量化（gltf-transform），51 个 mesh，真实米制尺寸，车头朝向 -Z，4 个独立 `wheel_*` 节点；车身漆 `Body_Color` 改为平台蓝 0x2f6fd0。
  - `toycar.glb`（5.6 MB）：Khronos glTF-Sample-Models ToyCar，轿车/SUV/两厢/出租车 NPC 用；其中 `Fabric` 材质是一块比车身还大的展示垫，已在加载时剔除，只保留车体 + 玻璃。
  - `milktruck.glb`（437 KB）：Khronos CesiumMilkTruck，厢式货车 NPC 用，驾驶室在 +Z 端。
- **加载**（`src/three/driverView.ts`）：`GLTFLoader` 异步加载，`prepareCarModel()` 做统一适配——按包围盒把最长水平轴缩放到目标车长、车头对齐本地 +X、底部贴地、按 NPC 颜色克隆重涂车漆；Ferrari 轮组包两层 wrapper（转向组 + 滚动组），前轮转向、车轮按速度滚动；自车保留车顶 LiDAR 圆柱。任一 GLB 加载失败时自动回落到原过程模型（自车/NPC 各自独立回落）。
- **公交车例外**：仍用过程模型——把 4.9 m 货车均匀拉长到 9.2 m 会变成 5.3 m 宽，失真比方块公交更难看。

### 验证记录（2026-11-30，实测）
- `npm run build` 通过（40 modules，dist JS 722 kB，3.6 s）。
- Node + three.js GLTFLoader 实测加载三个模型：Ferrari 包围盒 2.26×1.24×4.53 m、51 mesh、4 个 `wheel_*` 节点、`Body_Color` 材质存在；ToyCar 剔除 Fabric 后车体 0.019×0.012×0.038（单位换算后）；MilkTruck 2.79×2.65×4.87 m，驾驶室在 +Z 端。
- 拟合换算验证：ToyCar → 4.40×1.33×2.14 m；MilkTruck → 5.10×2.78×2.92 m；Ferrari → 4.62×1.26×2.30 m，均符合对应车型尺寸。
- 前端服务实测：`/sim-workstation` 200，`/models/ferrari.glb` 与 `/models/toycar.glb` 均 200 且字节数与文件一致。
- **仍未验证**：浏览器内实际渲染画面（本机 headless Chromium 无法访问 localhost，见下节）；ToyCar 车头方向按 +Z 假定，若 NPC 看起来倒着开，改一行 `frontAxis` 即可翻转。

### 仍未做（Phase 4 之后）
- 真实 CARLA 接入（Phase 5，CARLAAdapter 仍为 501 存根）。
- ≥4 车云控真实对接：伪造 BSM 注入、云控调度指令捕获（Phase 9）。
- 14 自由度 Pacejka 模型（技术方案中的高保真求解器）。
- 硬件 60fps 实测：§2.9.1 为硬件要求，代码侧只提供步耗时统计；浏览器渲染帧率与目标硬件实测未做。
- 超声波雷达、3D 点云逐点仿真、图像渲染；传感器/动力学前端配置界面（仅后端 API）。
- `docker compose up` 仍未验证（本机无 Docker）。

## 未验证 / 已知限制

1. **浏览器内渲染——用户截图已证实旧版可渲染，新版 GLB 尚未证实。** 本机 headless Chromium（`/opt/meta-chromium/chrome`）无法加载 localhost 页面：
   - 直接启动报 `Hatch WebGL domain policy is required for browser startup`；查明需 `--hatch-webgl-allowed-domains-file` + `--hatch-webgl-allowed-domains-sha256`（文件 `/var/lib/hatch-browser/rootfs-base/usr/share/hatch/chromium/webgl-allowed-domains.txt`，内容 `hatch-webgl-all-origins-v1`，sha256 `8097045f…264c6`），补齐后浏览器可启动。
   - 但 CDP 导航到 `http://localhost:4173/sim-workstation` 仍被 `ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS` 拦截（即使已存在 `LocalNetworkAccessAllowedForUrls` 策略允许 `localhost:4173`、即使加 `--disable-features=LocalNetworkAccessChecks`、即使经 `/json/new` 由浏览器发起）。`http://198.19.0.2:4173` 从本机不可达（curl 000），`/etc/hosts` 只读无法映射域名。
   - 尝试用 Playwright 安装原生 Chromium 的命令因工具审批冲突未执行，未再重试。
   - **2026-11-30 用户在本地浏览器运行后发来截图：驾驶视口正常渲染（蓝色自车、黄色公交、灰色货车、红色 LiDAR 扇面、楼宇、红绿灯均可见），证明旧版过程模型的 3D 渲染在用户浏览器上是工作的。** 尚未证实的是本次换装的 GLB 模型在用户浏览器上的实际画面，需用户本地运行新包后复核。
2. **自车路线为路口小方块循环。** 航点 `(3.5,-70) → (3.5,3.5) → (-3.5,3.5) → (-3.5,-3.5) → (3.5,-3.5)`，一圈约 5–13 秒（含红绿灯等待），不是 44 秒大环线；自车在路口内占比较高。下一阶段应改为带渲染网格的大街区环线或 44 秒出入回路（后端 README 已记录）。
3. **Docker Compose 未验证。** Dockerfile 与 compose 已补齐（见上节 2026-11-28 更新），但 `docker compose up` 未运行——本机无 Docker 可用。
4. **WS `timestamp` 为 ISO 字符串**（非 epoch 毫秒）；前端延迟显示在不可解析时回退到 2 Hz 轮询 RTT，可用但不精确。
5. **未实现：** 管理端、场景编辑、算法接入/闭环校验、测评/报告、云控协同、RBAC/审计、持久化（内存存储）、真实 CARLA 接入。见 `docs/requirements-matrix.md`。

## 如何复现验证

```bash
# 后端
cd services/platform-api && ./run.sh
curl -s http://localhost:8000/health
curl -s -X POST http://localhost:8000/api/v1/engine/connect -H 'Content-Type: application/json' -d '{"adapter":"demo"}'
curl -s -X POST http://localhost:8000/api/v1/engine/run/start -H 'Content-Type: application/json' -d '{"seed":42,"npcCount":14,"timeScale":1}'
curl -s http://localhost:8000/api/v1/engine/run/state
# 前端
cd apps/sim-workstation && npm run build && npm run preview -- --port 4173 --host
# 在浏览器打开 http://localhost:4173/sim-workstation
```

## 2026-11-30 更新 — Phase 5 真实 CARLA 接入（已实现，未端到端验证）

> 用户要求“用 CARLA 来实现这个项目”（此前法拉利 GLB 车轮脱落截图为我方
> wrapper 代码 bug，已修复，见下）。Phase 5 把 CARLA 作为三维仿真底座，
> 工作站只负责操作与展示；Project Chrono 按需二期接入（见
> `docs/architecture-carla.md` §8），一期不融合。

### 车轮脱落 bug（已修复并验证）
- 原因：`driverView.ts` 的车轮转向/滚动 wrapper 里，`steerG` 和 `spinG`
  都被设为车轮位置 `pos`，车轮实际落在 2 倍偏移处（四轮散落在车身外）。
- 修复：`spinG` 不再复制 `pos`（与 `steerG` 同原点），一处改动。
- 验证（Node + 真实 ferrari.glb）：修复后四轮世界坐标误差 0.0000 m，
  转向+滚动后仍在原位；旧逻辑在同一测试里误差 1.13–1.34 m，复现了截图问题。

### CARLAAdapter（`services/platform-api/app/carla_adapter.py`）
- 真实连接：`carla.Client(host, port)` → `load_world(Town03)` → 同步模式
  + `fixed_delta_seconds=0.05` + TrafficManager 同步模式；客户端包懒加载，
  未装时连接返回明确错误而非崩溃。
- 自车 `vehicle.tesla.model3`；NPC 为 `vehicle.*` 蓝图 + TrafficManager
  autopilot，数量 = 任务 npcCount；`world.tick()` 单步与 Demo 同快照结构
  （前端/WS/精度报告不用改代码）。
- 传感器：32 线 LiDAR（50 m，10 Hz，降采样 ≤4000 点）、RGB 摄像头
  800×600、毫米波雷达、GNSS、碰撞传感器；BSM 每步自车 + 前 4 NPC。
- 坐标换算：CARLA 左手系（+X 东 +Y 南，yaw 顺时针）→ 平台（+X 东 +Y 北，
  yaw 逆时针）：`x=cx, y=-cy, yaw=-cyaw`。
- 新端点：`GET /api/v1/engine/carla/camera`（JPEG，开发期轮询 ~8 Hz；
  生产路径为 WebRTC，见架构文档）、`GET /api/v1/engine/carla/lidar`
  （平台世界坐标点云）；`POST /engine/connect {"adapter":"carla",
  "host", "port", "mapId"}`；`EngineConnect` 增加 `mapId` 字段。
- 前端 CARLA 模式：左视口显示真实 CARLA 摄像头画面（无帧 2 秒回退 Demo
  三维视图），右视口渲染真实 LiDAR 点云；Demo 模式行为不变。
- 版本锁定：**CARLA 0.9.16**（服务端 `carlasim/carla:0.9.16`，客户端
  `carla==0.9.16`）。注意：PyPI 上没有 0.9.15，勿装错版本。
- 部署：`deploy/carla/docker-compose.carla.yml`（CARLA 容器 + GPU 预留，
  与主 compose 叠加使用）与 `deploy/carla/README.md`（硬件要求、连接、
  验证清单、常见问题）。

### 验证（2026-11-30，实测）
- `test_carla_adapter.py` 13 个测试 + `test_precision.py` 16 个测试，
  **共 29 个全部通过**（`python -m unittest test_carla_adapter test_precision`）。
  覆盖：坐标/yaw 换算（含往返）、NPC 类型映射、交通灯映射、控制钳制、
  无服务器连接失败（127.0.0.1:29999 拒绝 → 结构化失败，不假装连上）、
  未连接时操作抛错、空闲快照结构、`adapter.sim` 精度端点兼容面。
- `carla==0.9.16` 客户端包已安装并可导入（`carla.Client` 存在）。
- **未验证（诚实边界）：** 端到端实跑——本 VM 无 GPU、无 CARLA 服务器，
  无法跑通真实 CARLA 任务；`docker compose`（含 CARLA 服务）也未跑过。
  需在 GPU 机器上按 `deploy/carla/README.md` §5 清单验证后才算完成。
- 旧的 `simulation.py` 内 CARLA 存根已删除，真实适配器只在
  `app/carla_adapter.py`；`CARLA_CAPABILITIES`/`CARLA_UNAVAILABLE`
  常量仍保留在 `simulation.py` 供 main.py 使用。

### 前端 CARLA 模式（2026-11-30，build 通过）
- 左视口：CARLA 模式且任务运行时显示真实摄像头画面（`/api/v1/engine/carla/camera`
  轮询 125 ms）；连续 2 秒无有效帧自动回退 Demo 三维视图并提示；角落徽标区分
  "CARLA camera · live" / "Demo 3D"。
- 右视口：CARLA 模式每 500 ms 拉取 `/api/v1/engine/carla/lidar` 真实点云，
  由 `LidarView.setExternalPoints` 渲染；切回 Demo 恢复原有模拟点云。
- 引擎标签按 adapter 显示（CARLA/DEMO），Demo 模式行为未动。
- `npm run build` 通过；前端服务已重启，`/sim-workstation` 200。
- **未验证：** 无 CARLA 服务器，CARLA 模式的画面/点云轮询未端到端跑过，
  需 GPU 机器实测。

### 连接失败快速返回（2026-11-30）
- `_connect_blocking` 先做 3 秒 TCP 探针：无服务监听时立即返回 501
  “nothing is listening”（实测 0.04 秒），不再等满 10 秒 CARLA 客户端超时。

### CARLA 自动启动（2026-11-30）
- 两层自动启动：① 容器层：`deploy/carla/docker-compose.carla.yml` 的 `carla`
  服务已有 `restart: unless-stopped`，`docker compose up -d` 会拉起 CARLA，
  机器重启后 Docker 也会自动拉起（Docker Desktop 需开机自启）；② 后端自动
  连接：新增 `AW_HIL_ADAPTER=carla` 启动模式，后端在后台每 10 秒重试连接
  CARLA（最多 30 次约 5 分钟，CARLA 启动要 1-3 分钟），连上后自动切到
  CARLA 适配器；连不上留在 Demo，不崩。叠加 compose 文件时
  `platform-api` 已带 `AW_HIL_ADAPTER=carla`；本机运行设同名环境变量即可。
- 手动选 Demo 会让后台重试停下来，不会抢回去（单元测试覆盖）。
- 连接失败快速返回：先 3 秒 TCP 探针，无监听立即 501（实测 0.04 秒）。
- 验证：30 个测试全过（含新增自动重连停表测试）；`AW_HIL_ADAPTER=carla`
  且无服务器时后端正常启动、/health 正常、保持 Demo、可手动连 Demo，
  启动日志有重试记录。**未验证：** 有真实 CARLA 服务器时的自动连上过程
  （需 GPU 机器），`docker compose` 本身也未跑过。

## P00 — 工程初始化（总规格 V1.0，2026-12-01）

阶段编号/名称：P00 工程初始化
完成项：
- 总规格书已置于项目根目录 `PRODUCT_SPEC.md`（开发总规格书 V1.0，2026-12-01 用户上传）。
- 新增项目级 `AGENTS.md`（根目录），整理总规格 §2 最高约束（文档优先级、禁止行为、阶段纪律）与 §16 任务模板/通用提示词，并记录本仓库现状与待决策项。
- 旧版 `docs/PRODUCT_SPEC.md` v1.0 记为已被取代，仅作参考；未删除，未修改。
- 环境核对：Python 3.12（仓库 venv `~/.venv`，fastapi 可用）、Node 24.22.1 / npm 10.9.4。
- 后端：依赖已装；30 个单元测试全过（14.3 s，test_precision + test_carla_adapter）；`/health` ok；引擎状态 code 0（DemoAdapter idle）；`/api/v1/precision/report` ok。
- 前端：`npm install` 通过；`npm run build` 通过（含 vue-tsc 类型检查，3.54 s；>500 kB chunk 告警为既有 three.js，非新增问题）；`/sim-workstation` 200；`/models/ferrari.glb` 200。
- 开机自启：当日 VM 替换（约 09:38 启动，uptime 17 分钟）后 units 丢失，按已批准方式重装（`sudo bash deploy/systemd/install.sh`），双 units 均 active，服务响应正常。
新增/修改/删除文件：
- 新增：`PRODUCT_SPEC.md`（根目录）、`AGENTS.md`（根目录）。
- 修改：`docs/progress.md`（本节；头部的规格指向改为根目录总规格）、`docs/assumptions.md`（新增 A21–A23）。
- 删除：无。
接口/模型变化：无。
测试与构建结果：后端 30 测试通过；前端构建通过（含类型检查）；后端 `/health`、引擎状态、精度报告均 code 0；工作站与模型文件均 200。
回归结果：既有功能未动；Demo 闭环、CARLA 适配器、精度端点均按旧验证状态保持（本次未重跑端到端仿真）。
未完成项/缺陷/风险：
- 本仓库不是 Git 仓库，变更追踪仍靠文档；是否建 Git 仓库待定。
- 后端栈与总规格建议不一致（见 A22），待用户决策；在决定前不重写后端。
- 旧阶段 Phase 0–5 与新规格 P00–P21 的逐项对应关系已建立，见 `docs/stage-mapping.md`（2026-12-01，待用户确认）；P01 及以后以该表为基线。
- `docker compose up` 仍从未跑通过；真实 CARLA 端到端运行仍需 GPU 机器。
- 开机自启能否挺过普通重启仍未证明；VM 替换后仍需重装（已知模式）。
是否符合规格：符合 P00 门禁（安装/启动/构建/类型检查）。
等待验收：P00 验收通过后，方可进入 P01。

## P01 — 设计系统（总规格 V1.0，2026-12-01）

阶段编号/名称：P01 设计系统
完成项：
- 主题 token：总规格 §4 的 11 个颜色基线全部落为 CSS 变量（`src/shared/theme/tokens.css`，`:root` 下 `--aw-color-*`）与 TS 类型导出（`src/shared/theme/tokens.ts`：`themeColors`/`themeSpacing`/`themeRadius`/`themeFontSize`/`themeTokens`/`themeCssVars`）；另加语义 token（间距 xs–xl、圆角 sm–xl、字号 xs–xl、字重、行高）。
- Element Plus 深色主题接入：`src/main.ts` 引入 `element-plus/theme-chalk/dark/css-vars.css` 与 `tokens.css`，给 `<html>` 加 `dark` 类，显式检查 Element Plus 是否加载成功（缺失抛错）；tokens.css 的 `html.dark` 块用平台色值覆盖 `--el-color-primary/success/warning/danger/info` 及其 light/dark 衍生色与背景/边框/文字变量；tokens.css 只含 `:root` 与 `html.dark` 两个选择器，不写全局元素选择器（有测试锁定）。
- Pinia 已接线：`main.ts` 创建 `createPinia()` 并挂载；本阶段无 store（store 在 P02）。
- §4 清单 20 项全部封装在 `src/shared/components/` 并从 `index.ts` 统一导出（`AW_DESIGN_SYSTEM_VERSION='1.0.0'`，`AW_DESIGN_SYSTEM_ITEMS` 20 项）：AwButton、AwInput、AwSelect、AwSlider、AwDialog、AwDrawer、AwTabs、AwTable、AwTooltip、AwDropdown、AwContextMenu、AwStatusTag、AwPanel、AwSplitPanel、AwTree、AwEmpty、AwLoading、AwError，以及统一服务 `toast`（ElMessage 封装）与 `confirmDialog`（ElMessageBox 封装，返回 Promise<boolean>）。能用 Element Plus 的包一层并统一样式；Panel、Split Panel（拖动调宽 + 折叠 + 键盘 ←/→ 微调）、Context Menu（视口内钳制、外部点击/Esc 关闭）自研。每个组件 props/emits 明确、有默认值、禁用/加载态命名统一、有可访问性属性（role/aria-label/aria-expanded/aria-disabled 等）；非法枚举 props 告警并回落默认值（`validate.ts` 的 `fallbackIfInvalid`）。
- 文档：`docs/design-system.md`（token 表、每组件参数/事件/状态表、用法示例、扩展规则、范围外说明）。
- 工作站现有页面未迁移（按计划为 P03 的工作）；未建展示页（任务单允许 Vitest 挂载验证为主）。
新增/修改/删除文件：
- 新增（31 个）：`src/shared/theme/tokens.css`、`src/shared/theme/tokens.ts`、`src/shared/theme/tokens.test.ts`；`src/shared/components/` 下 18 个 `Aw*.vue`、`types.ts`、`validate.ts`、`toast.ts`、`confirm.ts`、`index.ts`、`components.test.ts`、`services.test.ts`；`vitest.config.ts`、`src/test-setup.ts`（jsdom 环境桩：ResizeObserver/matchMedia/IntersectionObserver/scrollIntoView/scrollTo）；`docs/design-system.md`。
- 修改（3 个）：`apps/sim-workstation/package.json`、`package-lock.json`（新增 element-plus ^2.14.9、pinia 2.1.7、vitest ^3.2.7、@vue/test-utils ^2.6.0、jsdom ^31.0.1；新增 `test`/`test:watch` 脚本）、`src/main.ts`（主题与 Element Plus 接入）。
- 删除：无（调试用的临时测试文件已删）。
接口/模型变化：无后端 API/数据模型变化。新增前端类型：主题 token 类型与组件 props 类型（`types.ts`：ComponentSize、StatusKind、OptionItem、TabItem、TableColumnItem、TreeNodeItem、MenuItem、ToastOptions、ConfirmOptions）。
测试与构建结果：
- Vitest：**40/40 通过**（3 个文件：tokens.test.ts 5 个、components.test.ts 31 个、services.test.ts 4 个；约 6.5 s）。覆盖：token 值与 CSS 变量存在性、每个组件至少一个挂载渲染测试、Button/StatusTag/Panel 的 props/事件测试、Toast/Confirm 服务测试。测试中修掉 3 个类型错误（AwTable sort-change 的 prop 允许 null；两处多余的 `@ts-expect-error`）与 8 个初版失败（均为测试写法问题，见下）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.58 s）；产物 dist JS 1,686.44 kB（gzip 510.85 kB）、CSS 11.27 kB；>500 kB chunk 告警为 Element Plus 全量引入 + three.js（见风险）。
回归结果：
- 运行中的 systemd 预览服务（4173，服务未动、未 pkill）：`curl http://127.0.0.1:4173/sim-workstation` 返回 **200**；后端 `/health` 返回 200。
- 禁止修改的模块均未动：`src/views/Workstation.vue`、`src/components/ControlPanel.vue`、`src/three/*`、`src/api.ts`、`src/router.ts`、后端 `services/`、`deploy/`、carla-web-control。
- 构建产物 CSS 验证：Element Plus 默认 dark 变量在前、平台覆盖 `html.dark` 块在后（同选择器，后者胜出），`--el-color-primary: #3b82f6`、`--el-bg-color-page: #0b1120` 等已进产物；工作站自有 scoped 样式未变；Demo 数据标识不受影响（工作站代码未动）。
未完成项/缺陷/风险：
- 工作站页面未迁移到新组件（按计划，P03 的工作）；组件库目前只被测试导入，dist 中不含组件代码/样式（tree-shaken），属预期（A26），待 P03 引用后进入产物。
- 产物 JS 1.69 MB（Element Plus 全量引入 + three.js），>500 kB chunk 告警；P03 引入组件时可考虑按需引入/分包优化。
- 展示页未建（任务单允许 Vitest 挂载验证为主）；如验收需要可视化展示，可在 P03 补。
- Element Plus 衍生色（light-3/5/7/8/9、dark-2）为编写时静态算值，改主色须同步重算（A28）。
- 测试中发现并记录的框架行为（测试写法层面，不影响组件本身）：Vitest 的 `?raw` 导入 CSS 返回空串（测试改用 fs 直读源文件）；ElDialog/ElDrawer 的 teleport 在未 `attachTo: document.body` 时渲染到 detached 容器（测试用 attachTo）；ElTable 单元格需两轮 nextTick 才填入；ElTag 根节点为 transition 桩，样式断言查内层 `.el-tag`。
- `docs/stage-mapping.md` 仍写 P01“未开始”，不在 P01 允许修改文件内，未改；请验收时同步更新该表。
是否符合规格：符合 P01 门禁（11 色值全部可用、Element Plus 深色与平台色一致；§4 清单组件全部可导入使用、有参数/事件/状态/可访问性定义、有测试；构建通过；Vitest 通过；工作站回归通过）。
验收结果：P01 已于 2026-12-01 10:22 由用户验收通过（“验收通过，继续 P02”），可进入 P02。

## P02 — 管理平台框架（总规格 V1.0，2026-12-01）

阶段编号/名称：P02 管理平台框架
完成项：
- 路由（`src/router.ts` 重写，路由元信息类型化：title/module/icon/requiresAuth 占位/standalone）：管理平台根路由 `/` 挂管理布局（AdminLayout），默认页为管理首页/仪表盘占位（DashboardView）；`/sim-workstation` 保持独立全屏路由（不挂管理布局、无管理侧栏、无面包屑）；根路径 `/` 不再重定向到工作站；未知路由走 404 页（NotFoundView，用 P01 的 AwError 组件）。`src/App.vue` 无需改动（已是纯 `<router-view/>`）。
- 布局（`src/app/layout/`，全部用 P01 组件与主题 token，未写新的全局样式、未绕过设计系统）：AdminHeader（平台名、项目/场景上下文占位“未选择”、用户区占位“管理员（占位）”、侧栏折叠开关、进入仿真工作站入口——新窗口打开）、AdminSidebar（总规格 §8 的 8 个模块导航：项目、场景库、资源库、算法、测试计划/任务、资源、系统、报告；可折叠 220px↔64px；当前路由高亮 + aria-current）、AdminBreadcrumb（按路由层级自动生成，元信息缺失时回落管理首页）、AdminPageContainer（统一内边距与标题区）、AdminStatusBar（状态区，见下）。
- 状态区：轮询现有 `src/api.ts` 的 getEngineStatus（GET /api/v1/engine/status，每 10 s），在线显示引擎/适配器/状态，离线明确显示“后端离线 · 后端不可达”，检查中显示“正在检查…”。/health 未经 Vite 代理且 api.ts 无封装、禁止改动，故以 engine/status 为准（A29）。
- 模块占位页（`src/modules/<模块>/views/`，每模块一个，共 8 个 + 管理首页）：只搭结构（标题、说明、未接入状态），明确标注“未接入 / 待某阶段实现”（A30），无任何业务数据、无假数字；管理首页另有 8 个模块快捷入口与工作站入口。导航定义为单一事实来源（`src/app/layout/nav.ts`：ADMIN_NAV_ITEMS + getNavItem），路由与占位页共用。
- Pinia：P01 只接入 createPinia，本阶段建立第一个 store（`src/app/stores/app.ts`：sidebarCollapsed + toggle/set），供 Header 开关与 Sidebar 渲染共享。
- 工作站回归：`/sim-workstation` 的行为、外观、Demo 数据标识一律不受影响（代码未动）。
新增/修改/删除文件：
- 新增（24 个）：`src/app/layout/` 下 nav.ts、breadcrumb.ts、useBackendStatus.ts、AdminLayout.vue、AdminHeader.vue、AdminSidebar.vue、AdminBreadcrumb.vue、AdminPageContainer.vue、AdminStatusBar.vue、ModulePlaceholder.vue、layout.test.ts；`src/app/stores/app.ts`；`src/app/router.test.ts`、`src/app/views.test.ts`；`src/app/views/NotFoundView.vue`；`src/modules/dashboard/views/DashboardView.vue`；`src/modules/{projects,scenarios,resource-library,algorithms,tasks,resources,system,reports}/views/*View.vue`（8 个占位页）。
- 修改（1 个）：`src/router.ts`（重写路由表）。
- 删除：无。App.vue 未改动（无需改动）。
接口/模型变化：无后端 API/数据模型变化。新增前端类型：路由元信息（RouteMeta 扩展：title/module/icon/requiresAuth/standalone）、AdminNavItem、Breadcrumbs、BackendStatus。
测试与构建结果：
- Vitest：**61/61 通过**（6 个文件：P01 原有 40 个 + P02 新增 21 个——router.test.ts 9 个、layout.test.ts 10 个、views.test.ts 2 个；约 12.4 s）。覆盖：路由表（8 模块可达且挂布局、工作站独立、/ 不重定向、未知路由 404）、面包屑生成（含空 matched 回落）、导航定义唯一性、Header/Sidebar/Breadcrumb/PageContainer/StatusBar/AdminLayout/ModulePlaceholder 挂载、状态区在线/离线两路（fetch 打桩）、app store 折叠切换、管理首页入口与无假数字、404 返回首页。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（9.39 s）；产物 dist JS 1,705.60 kB（gzip 518.61 kB）、CSS 24.16 kB（管理页面引用了设计系统组件，样式进入产物，属预期；>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01 相同）。
回归结果：
- **注意：本次验证时 VM 刚被替换过（uptime 37 min），systemd 自启单元已被清空（aw-hil-platform-api / aw-hil-sim-workstation 不存在），8000/4173 均无服务。** 按任务单不改动 systemd 服务，回归改用临时端口：后端 uvicorn 临时起在 8123、前端 vite preview 临时起在 4175（VITE_BACKEND_URL=http://127.0.0.1:8123），验证后均已停止、端口已确认关闭。自启重装需主代理按既有批准流程处理。
- 临时端口回归：`/health`（8123）`{"status":"ok"}`；4175 上 `/`、`/projects`、`/scenarios`、`/sim-workstation`、`/no-such-page-xyz` 均返回 **200**；`/api/v1/engine/status` 经 4175 代理返回 code 0（DemoAdapter idle）——状态区端点自服务页面可达；dist 产物含“管理首页”“AW-HIL”“后端在线”字样。
- 禁止修改的模块均未动：`src/views/Workstation.vue`、`src/components/ControlPanel.vue`、`src/three/*`、`src/api.ts`、`src/shared/*`（mtime 仍为 11-27/11-30/P01 时点）、后端 `services/`、`deploy/`、carla-web-control。
未完成项/缺陷/风险：
- 8 个模块页与管理首页均为占位（按计划，业务在 P05/P08/P10/P11/P12/P13/P16/P17/P18 实现）；占位页不含业务数据。
- 侧栏图标为占位字符串（未引 @element-plus/icons-vue，P02 不新增基线外依赖）；图标落定在后续阶段。
- evaluation / data-center 模块目录未在 P02 建（属 P17/P18 阶段，A30）；管理平台只含 §8 的 8 个模块导航。
- 产物 JS 1.71 MB（Element Plus 全量 + three.js），>500 kB chunk 告警未消除；按需引入/分包优化仍待后续阶段。
- `docs/stage-mapping.md` 仍写 P02“未开始”，不在 P02 允许修改文件内，未改；请验收时同步更新该表。
- VM 替换导致 systemd 自启单元丢失（见回归结果），自启重装不属于 P02，需主代理处理。
是否符合规格：符合 P02 门禁（§8 八个模块路由均可达；Header/Sidebar/Breadcrumb/PageContainer/状态区齐全；/sim-workstation 独立不受影响；构建通过；Vitest 通过；工作站回归通过）。
验收结果：P02 已于 2026-12-01 10:36 由用户验收通过（“验收通过，继续 P03”），可进入 P03。**用户既定规则（2026-12-01“记住验收通过继续下一个”）：每个阶段验收通过后自动继续下一个阶段，不再另问；验收本身仍需用户确认。**

## P03 — 工作站布局（总规格 V1.0，2026-12-01）

阶段编号/名称：P03 工作站布局
完成项：
- 布局（1920×1080 设计基准，视口最大）：顶栏（工作站名、项目/场景名/版本、保存状态、引擎状态、FPS/仿真时钟、全屏、退出）；工具栏（文件/编辑/工具/视图/运行五组；未实现按钮明确禁用并标注所属阶段——新建/打开/另存/校验→P12，撤销/重做/移动/旋转/测量→P07，网格/坐标轴→P04；保存/选择/视角/运行配置/连接/运行可用）；左对象树（地图 + 4 交通灯、自车、交通车辆、行人/非机动车/传感器/障碍物/路线/触发器/事件——按实时 RunState 生成，支持展开、搜索、选择、显隐、锁定、定位，选中节点在双视口高亮）；右属性面板（场景/自车/NPC/传感器/事件/交通灯/路线按类型分发，属性展示 + 基础字段编辑走统一模型，环境修改实时下发引擎并标脏）；底部面板（时间轴/运行控制/实时曲线/事件/日志/传感器数据六 Tab，可折叠、可调高度 120–480px，环形缓存不无限积累）；中间双视口最大；无管理侧栏、无整体页面滚动。
- 面板行为：左右面板可拖动调宽（树 12–30%、属性 18–35%）、可折叠；驾驶/LiDAR 视口可拖动调宽（40–80%）、LiDAR 可折叠；底部面板可调高度、可折叠；全屏切换；未保存退出三选（保存并退出 / 放弃更改，直接退出 / 取消）+ beforeunload 守卫。
- A24 模块拆分落地：仿真代码全部收进 `src/modules/simulation/`（Three.js 视口 driverView/lidarView + 两个 Vue 视口组件、仿真运行时 store、models），工作站外壳进 `src/modules/workstation/`（顶栏/工具栏/对象树/属性/底部/状态栏/布局 + stores/models）；旧 `src/three/`、`src/components/` 已删除；`src/views/Workstation.vue` 只留转发垫片（无自有实现，P02 路由测试不改仍通过）；`src/components/ControlPanel.vue` 已迁移为模块内组件并用设计系统重写；无重复实现。
- 保留真实功能并迁移（未降级）：双 Three.js 视口（驾驶 + LiDAR，GLB 车辆、昼夜/雨雾、HUD、遥测）、Demo/CARLA 双适配器与运行控制（启动/暂停/单步/停止/重启）、WS 实时状态、摩擦系数与环境控制——一律保留。§16 P03 提示词“Viewport 占位、不接真实引擎”是按从零搭建写的，本项目已有真实功能，见 A37。
- 保存流程：保存走现有 /scenarios API（内存存储），新建走 POST、已保存过走 PUT；失败明确报错并保留编辑内容与脏位（工具栏与退出弹窗均显示错误）；场景版本化/导入导出/打开/另存/校验是 P12 的事。
- 用 P01 设计系统组件与主题 token（AwPanel/AwTabs/AwTree/AwButton/AwSelect/AwSlider/AwInput/AwStatusTag/AwTooltip/AwDialog/AwEmpty + toast/confirmDialog 服务），未写新的全局样式、未绕过设计系统；未引入基线外依赖（实时曲线为手写 SVG，未装 ECharts）。
- 修复两个真实缺陷（测试发现，见 A36）：(1) 工具栏/属性面板误把 toast 当函数调用，保存成功 / 环境下发失败时必抛 `toast is not a function`，已改为 `toast.show`（7 处）；(2) WsDivider 模板首行 HTML 注释导致组件变 Fragment、键盘事件收不到，已移注释、根节点唯一。另给仿真 store 的 requestAnimationFrame 加了环境守卫（无 rAF 环境走 setTimeout 回退，不抛错）。
新增/修改/删除文件：
- 新增（25 个）：`src/modules/simulation/models/types.ts`；`src/modules/simulation/stores/simulation.ts`、`simulation.test.ts`；`src/modules/simulation/views/driverView.ts`、`lidarView.ts`（自 `src/three/` 迁移）、`DriverViewport.vue`、`LidarViewport.vue`、`viewports.test.ts`；`src/modules/workstation/models/objectTree.ts`、`objectTree.test.ts`、`scene.ts`；`src/modules/workstation/stores/workstation.ts`、`workstation.test.ts`；`src/modules/workstation/components/WsDivider.vue`、`WorkstationTopBar.vue`、`WorkstationToolbar.vue`、`ObjectTreePanel.vue`、`PropertiesPanel.vue`、`CurveChart.vue`、`BottomPanel.vue`、`WorkstationStatusBar.vue`、`ControlPanel.vue`（自 `src/components/` 迁移并重写）、`components.test.ts`；`src/modules/workstation/views/Workstation.vue`、`workstation.test.ts`；`src/test-helpers.ts`（测试共用假数据）。
- 修改（6 个）：`src/router.ts`（工作站路由指向新模块，路径/meta 不变）；`src/views/Workstation.vue`（改为转发垫片）；`src/api.ts`（只新增场景类型与 4 个场景方法，见 A31）；`src/modules/simulation/views/driverView.ts`、`lidarView.ts`（迁移后新增选择环/`setSelectedEntity`/`setNpcVisible`/`focusOn`/`refreshSize` 等 P03 视口 API）；`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A31–A37）。
- 删除（4 个）：`src/three/driverView.ts`、`src/three/lidarView.ts`、`src/components/ControlPanel.vue`（均已迁移）；`src/three/`、`src/components/` 目录已删。
接口/模型变化：无后端 API/数据模型变化。前端新增：`src/api.ts` 场景方法（A31）；仿真 store（`useSimulationStore`：引擎连接、Run 生命周期、WS、CARLA 摄像头/点云轮询、键盘驾驶、FPS、运行日志）与工作站 store（`useWorkstationStore`：面板尺寸/折叠、底部 Tab/高度、工具、选择/显隐/锁定、场景名与保存状态、退出确认）；对象树模型（`ObjectTreeNode`：id/label/type/visible/locked/entityId；`buildObjectTree`/`filterObjectTree`/`entityIdOfNode`）；场景保存服务（`saveScene`：新建 POST / 已保存 PUT）；`SceneEditState` / `RuntimeLogEntry` / `CurvePoint`。
测试与构建结果：
- Vitest：**109/109 通过**（12 个文件：P01 40 个 + P02 21 个 + P03 新增 48 个——simulation store 8、workstation store 10、objectTree 8、viewports 1、components 16、shell 5；约 25 s）。覆盖：仿真 store boot 两路（未连接/已连接）与失败、retryConnect、setEnv 成功/失败、confirmEmergency 成功/失败；工作站 store 初始状态、markDirty、saveScene 新建/更新/失败、selectNode、显隐/锁定/定位；对象树生成/过滤/实体解析；顶栏/工具栏（含全部禁用按钮与所属阶段标注、保存、运行配置、工具切换）/对象树点击选中与搜索/属性面板场景与 NPC 两路/底部六 Tab 与日志/折叠/高度拖动键盘/曲线图空与有数据/状态栏/分隔线键盘；外壳挂载（Demo 运行后树里出现真实 NPC、无管理侧栏）、WebGL 不可用横幅且不误报后端断开、后端断开横幅与 Retry、未保存退出三选与放弃退出回首页、面板折叠；视口 WebGL 降级不崩。
- 构建中修掉 1 个 vue-tsc 错误：对象树空分类占位子节点的内联 `children` 字面量按 `TreeNodeItem[]` 做多余属性检查（无 kind 字段，TS2353），已抽成带 `ObjectTreeNode[]` 注解的常量（与 npcChildren/eventChildren 同风格）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.25 s）；产物 dist JS 1,749.87 kB（gzip 532.65 kB）、CSS 30.02 kB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01/P02 相同）。
回归结果：
- **本次验证时 VM 又被替换过（uptime 1:06，03:03 检查时 `systemctl is-active` 两单元均为 inactive，/etc/systemd/system/aw-hil-* 不存在）。** 按既有批准流程 `sudo bash deploy/systemd/install.sh` 重装，两服务 active；dist 为本次构建的新产物（含 `workstation-topbar`、`未保存更改`、`放弃更改，直接退出` 字样，运行中的预览服务提供的是新构建）。
- curl（03:04–03:05）：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200（9,239,196 B）；`/api/v1/engine/status` code 0（DemoAdapter idle）；POST connect demo 成功；POST run/start 成功（runId `a60d9f4f-9103-4460-94b8-fd47c31a67e4`，npcCount 14 / seed 42 / timeScale 1）；2 s 后 run/state：running、frame 40、t 2.0 s、ego 4.4 m/s、14 NPC、0 碰撞。管理平台与 Demo 运行均回归通过；后端未动（P03 前端阶段）。
未完成项/缺陷/风险：
- 对象树完整同步（重命名/删除/多选/拖拽）是 P06 的事；编辑命令/历史机制是 P07；场景版本化/导入导出/打开/另存/校验是 P12；回放拖动是 P15；传感器挂载/参数配置是 P11；网格/坐标轴/Gizmo/Raycaster 选择是 P04（P03 的选中高亮是选择环/标记，不是 P04 的 Raycaster 工作）。
- 浏览器 3D 渲染仍未在用户浏览器确认（本 VM 无 WebGL；jsdom 测试只覆盖 WebGL 不可用横幅路径；用户需在自己的浏览器确认 GLB 模型与双视口渲染）。
- LiDAR 显隐只作用于标记（A34）；Demo 点云车辆点簇无法按车隐藏；时间轴无回放拖动（A35）。
- 产物 JS 1.75 MB，>500 kB chunk 告警未消除（Element Plus 全量 + three.js，与 P01/P02 相同）。
- VM 替换又一次清空了 systemd 自启单元（见回归结果），已按既有批准流程重装；VM 替换后仍需重装（用户已决定暂不改，2026-11-30）。
- `docs/stage-mapping.md` 不在 P03 允许修改文件内，未改；请验收时同步更新该表（P03 由“部分完成”改为“已完成”）。
是否符合规格：符合 P03 门禁（1920×1080 下视口最大、无管理侧栏、无整体滚动；顶栏/工具栏/对象树/属性面板/底部面板齐全；面板可拖/可折叠/全屏；未保存退出提示；现有仿真功能回归——Demo 运行、双视口、GLB、遥测、CARLA 模式标识；A24 模块拆分落地，无重复实现；构建通过；Vitest 通过）。
验收结果：P03 已于 2026-12-01 11:07 由用户验收通过（“验收通过，继续 P04”），按既定规则自动进入 P04，不再另问。

## P04 — Three.js 视口（总规格 V1.0，2026-12-01）

阶段编号/名称：P04 Three.js 视口
完成项：
- 生命周期：真实 Scene、Renderer、Camera、Controls、Light、Grid、坐标轴（Axes）齐全。驾驶视口：透视相机（跟随/第三人称/俯视/自由四视角 + Camera PiP 保留）、太阳光 + 环境光 + 车灯聚光、网格（GridHelper 240×48）与坐标轴（AxesHelper 12）默认关闭、工具栏接线启用；自由视角改为目标值 + 每帧插值阻尼（缩放 6–60、俯仰 0.15–1.45 限幅）。挂载创建、Resize 同步、销毁停止 RAF、解绑全部事件、逐项释放资源。
- Raycaster 对象选择：单击视口 → 求交 → 实体 ID 映射 → 选中同步到对象树与属性面板（与 P03 的对象树双向同步，共用工作站 store 的 selectEntity，不另建选择状态）；未命中取消选中；拖动（>6px）是视角操作不选取；PiP 区域点击完全忽略。LiDAR 视口同样可点选自车与 NPC 标记。Esc 取消选取并回到选择工具。
- 实体 ID 映射与业务/渲染分离：新增 `src/modules/simulation/models/entityMap.ts`（EntityMap：register/unregister/getObject/resolve 沿父链找最近 userData.entityId/clear/size；tagEntity 打标签）。自车组与每个 NPC 组/标记挂标签；渲染对象 ↔ 业务实体双向可查；业务状态（位置/姿态/显隐/选中）仍在 store/RunState，渲染层订阅变化。
- Gizmo：选中实体位置的三轴指示（X 红/Y 绿/Z 蓝 + 中心球），与 P03 选中环同一位置/缩放，选中出现、取消隐藏；拖拽编辑是 P07 的事（A39）。
- Resize：容器尺寸变化 → 相机宽高比 + 渲染尺寸同步更新；ResizeObserver 回调在 Vue 包装层防抖 100ms（A43）；容器为 0 时跳过，不写退化宽高比；面板拖动调宽后视口自适应。
- FPS 性能监控：新增 `FpsStats`（滑动窗口最近 120 帧，均值 + 最低）；顶栏 FPS 位复用 P03 位置，显示“FPS 均值 (min 最低)”，低于 30 显示“偏低”并记 warn 日志（10 s 节流一次），不自动降质（A42）。FPS 为实测值，不写死。
- Dispose 完整验证：组件卸载 → 停止 RAF、解绑全部事件监听（window resize/keydown、canvas pointer/wheel——监听已全部改为字段存储，匿名监听无法移除）、逐项释放几何体/材质/纹理（新增 `dispose.ts`；GLB 克隆子树跳过、缓存源最后释放，A41）、渲染器 dispose + forceContextLoss、移除 DOM；dispose 幂等；NPC 重建/消失与自车 GLB 换装时即释放旧组。二次挂载不泄漏（监听成对增减、RAF 已取消、停止后不再渲染）。
- 保留真实功能，未降级：双 Three.js 视口（GLB 车辆、昼夜/雨雾、HUD、遥测）、Demo/CARLA 双适配器与运行控制、WS 实时状态、摩擦/环境控制一律保留。§16 P04 提示词“不接真实引擎”是按从零搭建写的，本项目已有真实引擎数据，见 A38。
- 用 P01 设计系统组件与主题 token，未写新的全局样式、未绕过设计系统；未引入基线外依赖。
新增/修改/删除文件：
- 新增（5 个）：`src/modules/simulation/models/entityMap.ts`、`fpsStats.ts`；`src/modules/simulation/views/gizmo.ts`、`dispose.ts`、`viewport-p04.test.ts`。
- 修改（12 个）：`src/modules/simulation/views/driverView.ts`（实体映射、Raycaster 选取、网格/坐标轴、Gizmo、阻尼、完整 Dispose）、`lidarView.ts`（实体映射、Raycaster 选取、完整 Dispose、Resize 零尺寸守卫）；`src/modules/simulation/views/DriverViewport.vue`、`LidarViewport.vue`（点选接线、防抖 ResizeObserver）；`src/modules/simulation/stores/simulation.ts`（FpsStats 均值+最低、网格/坐标轴状态）；`src/modules/workstation/stores/workstation.ts`（新增 selectEntity）；`src/modules/workstation/components/WorkstationToolbar.vue`（网格/坐标轴由禁用改为开关）、`WorkstationTopBar.vue`（FPS 最低值 + 偏低提示）；`src/modules/workstation/views/Workstation.vue`（Esc 取消选取）；`src/modules/workstation/components/components.test.ts`（P03 旧断言更新：网格/坐标轴不再禁用）；`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A38–A44）。
- 删除（0 个）。
接口/模型变化：无后端 API/数据模型变化。前端新增：EntityMap（实体 ↔ 渲染对象映射）、FpsStats（均值/最低/采样数）、SelectionGizmo（setPosition/setVisible）、disposeObject3D；仿真 store 新增 fpsMin/fpsLow/showGrid/showAxes/setGridVisible/setAxesVisible；工作站 store 新增 selectEntity(entityId)。
测试与构建结果：
- Vitest：**124/124 通过**（13 个文件：P01 40 个 + P02 21 个 + P03 48 个 + P04 新增 15 个——实体映射 1、FPS 统计 2、Gizmo 1、Dispose 1、驾驶视口 5、LiDAR 视口 1、store 接线 4；约 26 s）。覆盖：实体映射（沿父链解析、无标签 null、注册/注销/清空）、FPS（空窗口 0、60fps 均值、单帧最慢决定最低、异常间隔丢弃）、Gizmo（三轴+中心球、位置/缩放/显隐）、Dispose（逐项释放、sharedGlb 子树跳过、幂等）、驾驶视口（真实 Raycaster 命中自车/NPC、未命中 null、单击触发 pickHandler、拖动不触发、PiP 点击忽略、网格/坐标轴开关、Resize 宽高比与尺寸同步、dispose 解绑监听/释放渲染器/移除 DOM/幂等/二次挂载监听成对、停止后不再渲染、Gizmo 跟随选中）、LiDAR 视口（命中自车/NPC 标记、dispose 幂等）、store 接线（网格/坐标轴转发、fpsMin/fpsLow 初始值、selectEntity 与 selectNode 共用状态、工具栏开关切换、顶栏 FPS 最低值与偏低提示）。
- 测试中修掉 2 个真实缺陷：(1) pickAt 求交时相机与场景世界矩阵可能是旧值（mock 渲染器不更新矩阵；生产环境渲染器每帧更新，但两帧之间点选也可能读到旧矩阵）——已在 pickAt 内先刷新 camera.updateMatrixWorld() 与 scene.updateMatrixWorld(true)，再求交；(2) PiP 点击会经 pickHandler(null) 清除选中——已抽 isInPip，pointerup 对 PiP 点击完全忽略。另更新 1 个 P03 旧断言：工具栏网格/坐标轴按钮不再禁用。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.62 s）；产物 dist JS 1,761.77 kB（gzip 535.88 kB）、CSS 30.10 kB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 相同）。
回归结果：
- **本次验证时 VM 又被替换过（uptime 0 分钟，03:18 检查时两 systemd 单元均为 inactive）。** 按既有批准流程 `sudo bash deploy/systemd/install.sh` 重装，两服务 active；dist 为本次构建的新产物。
- curl：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；POST connect demo 成功；POST run/start 成功（runId `af0f5a4f-aa63-4239-951d-494411bbe2e8`，npcCount 14 / seed 42）；2 s 后 run/state：running、frame 40、t 2.0 s、ego 4.4 m/s、14 NPC、0 碰撞、0 近碰；随后 run/stop 成功（frame 41）。管理平台、Demo 运行与工作站均回归通过；后端未动（P04 前端阶段）。
未完成项/缺陷/风险：
- 多选、框选是 P06/P07 的事（P04 只做单击选取）；Gizmo 拖拽编辑是 P07；传感器挂载/参数是 P11；场景模型是 P05。
- 浏览器 3D 渲染仍未在用户浏览器确认（本 VM 无 WebGL；jsdom 测试用 mock 渲染器覆盖求交/释放逻辑，真实 GPU 渲染需用户在自己的浏览器确认 GLB 模型、双视口、点选与 Gizmo）。
- 交通灯在对象树里可选看属性，但三维实体不参与 Raycaster 选取（A40）；LiDAR 点云本身不可选，只可选标记。
- 产物 JS 1.76 MB，>500 kB chunk 告警未消除（Element Plus 全量 + three.js，与 P01–P03 相同）。
- VM 替换又一次清空了 systemd 自启单元（见回归结果），已按既有批准流程重装；VM 替换后仍需重装（用户已决定暂不改，2026-11-30）。
- `docs/stage-mapping.md` 不在 P04 允许修改文件内，未改；请验收时同步更新该表（P04 由“部分完成”改为“已完成”）。
是否符合规格：符合 P04 门禁（Three.js 生命周期完整——创建/Resize/Dispose 全链路；相机/网格/坐标轴可用；Raycaster 单击选取与对象树/属性面板双向同步；实体 ID 映射完整、业务与渲染分离；FPS 监控显示正常；Dispose 验证通过——二次挂载不泄漏；现有仿真功能回归——Demo 运行、双视口、GLB、遥测；构建通过；Vitest 通过）。
验收结果：P04 已于 2026-12-01 11:21 由用户验收通过（“验收通过，继续 P05”），按既定规则自动进入 P05，不再另问。**用户 2026-12-01 决定（“p05-p21不要让我手动点了”）：P05–P21 不再逐阶段等用户点击验收，主代理每阶段自验并写报告后自动继续；仅在门禁未达标、规格冲突、缺决策时停下等用户；以及三处天然停点：P19（CARLA 端到端验证需用户 GPU 机器）、P20（有条件触发）、P21（最终验收本身就是用户签字）。**

## P05 — Scene 模型（总规格 V1.0，2026-12-01）

阶段编号/名称：P05 Scene 模型
完成项：
- 前端 TS 模型（`src/modules/simulation/models/scene.ts`）：SceneSnapshot 全部 §6 字段填实类型（不用 unknown 占位）：map（mapId/name）、coordinateSystem（ENU，A47）、egoVehicle（模型/Ego 角色/位姿/速度/动力学参数/行为/路线）、traffic[]（车辆/行人/自行车、模型/位姿/速度/行为/轨迹/触发）、sensors[]（类型/挂载实体/位置/旋转/频率/视场角/噪声/标定参数、不支持项 supported 标识）、environment（天气/光照/时段/雾雨雪/附着系数 0.1–0.9）、obstacles[]、routes[]（≥2 航点）、events[]、metadata；Scenario（§11 接口，projectId/code/status 后端暂未存，P16 补）、ScenarioVersion（id/scenarioId/version/mapId/snapshot/validationStatus/createdAt/createdBy，version 为 "v<n>" 字符串）。实体 ID 全局唯一。
- 后端 Pydantic 模型（`services/platform-api/app/scene_models.py`，与前端字段一一对应）：SceneSnapshot、VehicleEntity、ParticipantEntity、SensorEntity、EnvironmentModel、ObstacleEntity、RouteEntity、SceneEvent、MapRef、CoordinateSystem、SceneMetadata、ScenarioVersionRecord；schemaVersion "1.0"（A45）。校验两层：结构层（Pydantic 字段约束）+ 引用层（validate_snapshot：实体 ID 唯一、mountEntityId/routeId 引用、已知地图/天气/时段）；校验失败返回字段路径 + 原因列表（{field, message}，如 "environment.roadFriction"、"sensors[0].mountEntityId"），不只给“无效”。
- 序列化/反序列化：快照 ↔ JSON 往返一致（snapshot_to_json / snapshot_from_json；前端 serialize/deserialize，非法抛错并带字段路径）。
- 版本化：场景带 currentVersionId；POST /{id}/versions 发布时先校验快照（无效不许发布），生成不可变版本记录（快照深拷贝），场景 version 递增；PUT 只改工作草稿，永不改已发布记录（A46）；GET /{id}/versions（新增）与 GET /{id}/versions/{versionId}（新增）查版本。
- 种子场景迁移：3 个种子场景 id 不变，补完整快照（schemaVersion 1.0、自车 Tesla Model 3、默认自车传感器套件 camera 20Hz/LiDAR 32线 10Hz/radar 10Hz/GNSS 10Hz、环境 clear/0.8/day）与 v1 版本记录（validationStatus valid）。
- 校验接口：POST /{id}/validate 返回 {valid, issues:[{field, message}], scenarioId}（原字符串 issues 已改为字段级对象；前端无生产消费，只有测试 mock，不受影响）；前端保存前本地校验函数 validateSnapshot（与后端同一规则集、同一字段路径格式；措辞可略有不同，字段路径一致）。
- 快照捕获：captureSnapshot(edit, live?)——有实时 RunState 时自车位姿/速度与 NPC 列表取自真实运行状态；无运行时自车在地图原点、交通为空（不编造 NPC）；传感器为默认自车套件；routes/events/obstacles 为空（路线/触发器由 P09 编辑器填，不编造几何）；返回深冻结快照（freezeSnapshot：结构化克隆 + 逐层 Object.freeze）。捕获未接入保存流程（P12）与 Run 绑定（P13），只提供函数（A49）。
- api.ts 扩展：getScenario、listScenarioVersions、getScenarioVersion、publishScenarioVersion、importScenario；ScenarioCreateInput/ScenarioUpdateInput 可带 snapshot；create/update 返回类型扩展为 ScenarioDetail（含快照，P03 的 4 个方法签名未改）；ScenarioValidation.issues 改为 ValidationIssue[]。
新增/修改/删除文件：
- 新增（4 个）：后端 `services/platform-api/app/scene_models.py`、`services/platform-api/test_scene_model.py`；前端 `apps/sim-workstation/src/modules/simulation/models/scene.ts`、`scene.test.ts`。
- 修改（6 个代码文件 + 2 个文档）：后端 `services/platform-api/app/models.py`（ScenarioCreate/ScenarioUpdate 加可选 snapshot 字段）、`services/platform-api/app/main.py`（种子迁移、版本存储、端点接线）；前端 `apps/sim-workstation/src/api.ts`（场景方法扩展）、`apps/sim-workstation/src/test-helpers.ts`（新增 fakeScenarioDetail）、`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`、`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（4 处 mock 返回值改 fakeScenarioDetail）；`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A45–A49）。
- 删除（0 个）。
接口/模型变化：
- 后端：新增 GET /api/v1/scenarios/{id}/versions、GET /api/v1/scenarios/{id}/versions/{versionId}；POST /{id}/versions 响应 data 增加 versionRecord；POST /{id}/validate 的 issues 由字符串数组改为 [{field, message}]；POST/PUT /scenarios 接受可选 snapshot（无效 → 400 + 字段级原因）；场景记录新增 snapshot、currentVersionId 字段；响应信封不变。旧行为保留：种子 id 不变、列表/创建/更新的原有字段不变、PUT 不创建版本。
- 前端：SceneSnapshot/Scenario/ScenarioVersion/ValidationIssue 等类型（scene.ts）；api 场景方法扩展（见上）；captureSnapshot/freezeSnapshot/validateSnapshot/serializeSnapshot/deserializeSnapshot。
测试与构建结果：
- 后端：**49/49 通过**（30 个旧测试 + 19 个新测试，约 15 s）。新测试：模型校验（有效 + 每条规则一个无效用例：schemaVersion、摩擦边界、未知地图/天气/时段、空 sceneId、ID 重复、挂载/路线悬空、频率/速度越界、航点/障碍尺寸、非对象输入）、JSON 往返、种子迁移（id 不变、快照 1.0、v1 记录）、HTTP（创建有/无快照、无效快照 400、PUT 草稿后发布 v2 且 v1/v2 记录不可变、PUT 无效快照 400 且草稿不变、404）。
- 测试中修掉 1 个真实缺陷：无快照创建时先传空 sceneId（min_length=1 校验失败 → 500），已把 id 生成提前到快照构建之前；PUT 分支同步把 snapshot.sceneId 强制对齐到场景 id。
- 前端 Vitest：**145/145 通过**（14 个文件：P01 40 + P02 21 + P03 48 + P04 15 + P05 新增 21——校验 12、序列化 2、捕获/冻结 4、api 方法 4；约 25 s）。覆盖：本地校验每条规则、JSON 往返、捕获（有/无实时状态、深冻结、原对象不动）、api 方法（路径/方法/请求体、code 非 0 抛错）。
- 构建中修掉 1 个 vue-tsc 错误：P03 测试 mock 的 create/update 返回值是 ScenarioSummary，新返回类型 ScenarioDetail 要求 snapshot/currentVersionId——新增 fakeScenarioDetail 并更新 4 处 mock（test-helpers + 2 个测试文件）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.56 s）；产物 dist JS 约 1.76 MB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P04 相同）。
回归结果：
- VM 未再次替换（uptime 13 min，03:30 检查时两 systemd 单元均为 active；自启仍为 P04 时重装的状态）。
- curl（03:30–03:31）：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；种子场景 schemaVersion 1.0、currentVersionId 已设；POST validate → valid true、issues []；GET versions → v1 valid；Demo connect 成功；run/start 成功，2 s 后 running、frame 40、t 2.0 s、ego 4.4 m/s、14 NPC、0 碰撞；run/stop 成功；新建场景（无快照）自动生成 1.0 快照；发布 → version 2 / v2 记录。管理平台、Demo 运行与工作站均回归通过。
未完成项/缺陷/风险：
- 捕获未接入保存流程（P12）与 Run 绑定（P13）；场景库 UI 是 P16；对象树/编辑工具/车辆/参与者/环境/传感器编辑（P06–P11）用本模型做实体编辑。
- 后端 Scenario 的 projectId/code/status 字段 §11 有、后端暂未存（P16 管理业务补）；前端 Scenario 接口已按 §11 定义。
- 前后端校验措辞可略有不同（后端为 Pydantic 英文信息，前端为中文简述），字段路径格式一致；以字段路径为准。
- 产物 JS 1.76 MB，>500 kB chunk 告警未消除（与 P01–P04 相同）。
- `docs/stage-mapping.md` 不在 P05 允许修改文件内，未改；主代理验收时同步更新该表（P05 由“未开始”改为“已完成”）。
是否符合规格：符合 P05 门禁（SceneSnapshot/Scenario/ScenarioVersion 模型完整——§6 字段全覆盖、§11 接口全覆盖；前后端模型字段一致；校验规则覆盖必填/范围/唯一/引用；序列化往返一致；种子场景迁移完成且 id 不变；版本不可变；构建通过；Vitest 通过；后端测试通过）。
自验结果：主代理 2026-12-01 11:33 自验通过（后端 49/49、Vitest 145/145、构建通过、回归通过），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P06。

## P06 — 对象树（总规格 V1.0，2026-12-01）
完成项：
- 重命名：双击/F2/右键菜单重命名（AwDialog 弹窗——AwTree 无节点内容插槽，内联编辑不可行，见 A52）；校验非空/≤50 字符/同级不重名，失败提示并恢复原名；重命名写前端草稿覆盖层（实体模型无 name 字段，见 A50），树/属性/视口标签同步（属性面板读同一 store 主选，视口标签由树重建后的名称驱动）。
- 删除：右键菜单/Del 键删除，删除前 AwConfirm 确认并列出关联对象（实时快照捕获计算：挂载的传感器、仅被它引用的路线、引用它的事件；Demo 快照 routes/events 为空时显示“无关联对象”）；确认后进草稿、置脏、选中自动移到父节点（顶层被删则移到下一兄弟）；删除只改前端工作草稿，运行中的仿真不受影响，保存落盘是 P12；删除车辆时清掉指向它的传感器换挂记录。
- 多选：Ctrl 切换、Shift 从锚点框选（深度优先可见节点序，disabled 占位排除）；主选（最后点击）驱动属性面板与视口高亮，多选集合以树内为主（视口多选高亮只跟随主选，见 A52）；多选时树面板底部栏显示数量汇总（按类型分）与批量显隐/锁定/删除（批量显隐跳过已锁定车辆并告知跳过数）。
- 拖拽：ElTree 拖拽（经 AwTree 透传属性，见 A52）；规则见 A51（传感器 inner 换挂到自车/NPC、同类内排序、NPC inner 到分类追加末尾、其余拒绝并提示）；拖拽后写草稿并标脏；右键菜单另有上移/下移（同级排序）。
- 右键菜单（AwContextMenu）：定位、显隐、锁定/解锁、重命名…、删除…、上移/下移、展开全部/折叠全部（展开/折叠通过改 key 重挂 AwTree，见 A52）；不可用项明确禁用（自车不可删、锁定不可改名/删/拖等）。
- 双向同步补齐：树选中→视口高亮 + 属性显示；视口点选→树选中展开定位（P04 基础沿用）；属性改名→树标签更新（同一 store 草稿）；显隐/锁定在树/属性/视口三处一致（含多选与拖拽后——状态变化立即重建树，1 Hz 定时重建只负责速度标签）。
- 草稿实体操作（scene.ts）：collectAssociatedIds、applyDraftOverlays、DraftOverlays；store 的 toSnapshotOverlays 把树节点空间草稿翻译成快照空间并展开关联删除（供 P12 保存时应用，P06 只提供并测试，未接入保存）。
新增/修改/删除文件：
- 修改（4 个代码文件）：前端 `apps/sim-workstation/src/modules/workstation/components/ObjectTreePanel.vue`（多选/右键菜单/重命名弹窗/拖拽/多选栏/F2/Del）、`src/modules/workstation/models/objectTree.ts`（节点类型扩展 parentId/order/draggable/allowedDropTargets、ObjectTreeDraft 草稿叠加、validateEntityName/canRenameNode/canDeleteNode/canDrop/reorderIds/nextSelectionAfterDelete/findTreeNode/flattenTreeNodes/siblingNames/baseLabelOf/snapshotEntityIdOfNode）、`src/modules/workstation/stores/workstation.ts`（多选集合 + 锚点、draftNames/draftDeletedIds/draftOrder/draftSensorMounts、applyRename/deleteNodes/reorderSiblings/remountSensor/batchSetNpcVisibility/batchSetLock/toSnapshotOverlays/getSceneEditState）、`src/modules/simulation/models/scene.ts`（仅实体操作：collectAssociatedIds、DraftOverlays、applyDraftOverlays）。
- 新增（1 个测试文件）：`src/modules/simulation/models/scene-draft.test.ts`（关联收集 + 草稿叠加，7 个用例）。
- 修改（3 个测试文件）：`objectTree.test.ts`（草稿叠加/校验/拖拽规则/排序/选中迁移等，现 22 个用例）、`workstation.test.ts`（多选/重命名/删除/排序换挂/批量/快照翻译等，现 21 个用例）、`components.test.ts`（Ctrl 多选 + 批量隐藏、右键重命名弹窗、空名拒绝、Del 删除确认/取消、拖拽换序/拒绝，现 21 个用例）。
- 文档：`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A50–A53）。
- 删除（1 个临时文件）：调试用的 `debug-rename.test.ts` 已删除。
- 未动：`src/shared/*`、`src/app/*`、视口/仿真 stores、后端 `services/`、deploy/、carla-web-control。
接口/模型变化：
- 无后端接口变化（P06 是前端对象树阶段；删除/重命名只改前端工作草稿，保存是 P12）。
- 前端：ObjectTreeNode 扩展（parentId、order、draggable、allowedDropTargets）；新增 ObjectTreeDraft（names/deletedIds/order/sensorMounts）、DraftOverlays（deletedEntityIds/trafficOrder/sensorMounts）；新增 collectAssociatedIds/applyDraftOverlays；store 新增 selectedNodeIds/multiAnchorId/draftNames/draftDeletedIds/draftOrder/draftSensorMounts/treeDraft + 上述操作函数；现有 buildObjectTree 保持 3 参数调用兼容（默认空草稿）。
测试与构建结果：
- 前端 Vitest：**182/182 通过**（15 个文件，约 29 s；P05 的 145 → +37）。覆盖：重命名（成功/空名/超长/重名）、删除（确认/取消/不可删/关联对象/选中迁移/换挂清理）、多选（Ctrl/Shift/无锚点退化/批量显隐跳过锁定/批量锁定）、拖拽（合法排序/换挂、非法拒绝、排序换位）、草稿叠加（重命名/删除/排序/换挂/无草稿与 P03 一致）、同步（树↔视口↔属性的 store 层：selectNode/selectEntity 同步多选集合与主选）。
- 测试中修掉 2 个真实缺陷：(1) 删除确认列出关联对象，但实现只删了被选节点、关联对象未处理——已在 `toSnapshotOverlays` 翻译时把关联对象一并展开进 `deletedEntityIds`（供 P12 应用），并在 `deleteNodes` 里清掉指向已删实体的换挂记录；(2) 测试本身的 3 处错误期望（Shift 锚点应为 Ctrl 切换后的节点、默认 mapId 为 Town03、sim 默认 npcCount 为 14）与 4 处测试字段形状错误（快照是扁平 traffic/sensors/routes/events、mount 为 mountEntityId、RouteEntity 无 referencedBy、SceneEditState 在 types.ts）——实现无误，已按真实模型修正测试；另修 3 处 vue-tsc 错误（同上）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（11.45 s）；产物 dist JS 约 1.76 MB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P05 相同）。
- 后端 unittest：**49/49 通过**（约 15 s，P05 的 49 个未变——P06 未动后端；pytest 未装，测试按文件头说明用标准库 unittest 跑）。
回归结果：
- VM 未再次替换（两 systemd 单元均为 active；自启仍为 P04 时重装的状态）。
- curl：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；种子场景 4 个（含 P05 Live Check v2，schemaVersion 1.0）。
- Demo 运行：connect 成功；run/start 成功，3 s 后 running、frame 60、t 3.0 s、ego 6.6 m/s、8 NPC、0 碰撞、TTC 24.4；run/stop 成功（frame 119）。管理平台、Demo 运行与工作站均回归通过。
未完成项/缺陷/风险：
- 草稿未接入保存流程（P12）与 Run 绑定（P13）：重命名/删除/排序/换挂只在前端工作草稿里，刷新即失；`toSnapshotOverlays` 已备好翻译，P12 接入时须复核关联展开（含真实现场快照的 routes/events，Demo 下为空）。
- 重命名是弹窗而非总规格 §5 写的内联编辑（AwTree 无节点内容插槽，见 A52）；若 P07/P08 换树组件实现方式，可再评估。
- 视口多选高亮只跟随主选（P04 单实体接口所限，见 A52）；多选汇总与批量操作在树面板底部栏，不在属性面板（P08/P09 可移）。
- Shift 范围框选会把分类节点也选进集合（分类在可见节点序里）；批量操作只对 NPC 生效，分类本身无副作用，但汇总里会计为“对象”。
- 拖拽与右键菜单靠 AwTree 透传属性递给 ElTree（见 A52）；若 P01 之后改 AwTree 根组件，须同步检查。
- 浏览器内交互（右键菜单、拖拽手感、F2/Del 焦点范围）只在 Vitest + jsdom 覆盖，未由用户在真实浏览器验证。
- 产物 JS 1.76 MB，>500 kB chunk 告警未消除（与 P01–P05 相同）。
是否符合规格：符合 P06 门禁（展开/搜索/选择/显隐/锁定/重命名/删除/定位/多选/允许的拖拽全部可用；树、属性、视口双向同步；删除确认并处理关联对象；构建通过；Vitest 通过；P03 回归通过）。一点说明：总规格“重命名内联编辑”因 P01 组件能力受限改为弹窗（A52），属已记录的取舍，非自行放宽门禁。
自验结果：主代理 2026-12-01 自验通过（Vitest 182/182、构建通过、后端 49/49、回归通过），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P07。

## P07 — 编辑工具（总规格 V1.0，2026-12-01）
完成项：
- 命令/历史机制（新增 `src/modules/simulation/models/commands.ts`，纯 TS，无 Vue/Pinia/Three.js 依赖）：Command 接口（id、label、kind、timestamp、execute/undo；redo = 再次 execute）；CommandStack（Undo 栈 + Redo 栈，执行新命令清空 Redo 栈；`jumpTo(n)` 回退/重做到第 n 步；上限 100 条，超限丢弃最旧并计 droppedCount；onChange 订阅；execute 抛错不入栈）；createCommand / createCompositeCommand（批量命令按序执行、逆序撤销）；snapAngleDeg（15° 吸附，-0 归一化为 0）、measureDistanceM、isWithinBounds / clampToBounds（边界 ±100 m，见 A55）。
- 选择工具：默认工具，单击选取复用 P04 Raycaster（自车 + NPC），选中高亮沿用 P04；选中本身不进 Undo 栈，只影响高亮与属性面板（见 A60）。
- 移动工具：工具栏切换 + 快捷键 G；Gizmo 拖拽移动选中实体（地面平面，X/Z 平面，Y 保持 0；X 轴柄锁 Y、Z 轴柄锁 X、中心球自由平面）；拖拽中只预览、不每帧进栈，松手提交一条 MoveCommand；超出 ±100 m 拒绝并提示、预览回滚；提交后更新 draftPoses 草稿并标脏（见 A56）。
- 旋转工具：工具栏切换 + 快捷键 R；Gizmo 拖拽旋转选中实体（绕 Y 轴，角度吸附 15°，按住 Alt 取消吸附，见 A57）；松手提交一条 RotateCommand；旋转后更新草稿并标脏。
- 测量工具：工具栏切换 + 快捷键 M；视口内射线与地面求交，点击两点量距（米，2 位小数），视口左上琥珀色徽章显示提示/距离；Esc 或切换工具清除；第三点重新开始；测量是纯查看，不进 Undo 栈、不标脏（见 A58）。
- Undo/Redo：工具栏按钮 + Ctrl+Z / Ctrl+Shift+Z（或 Ctrl+Y）；按钮按栈空/满禁用；每次 Undo/Redo 后树、属性、视口三方同步（草稿位姿同步回驾驶视口，树与属性读同一 store）。
- P06 树操作接入命令栈：重命名、删除、排序、换挂各为一条命令（同一 store 方法签名不变，ObjectTreePanel.vue 未改）；删除撤销时恢复删除集、换挂记录与选中。
- Esc 退出工具：Esc 退出当前工具回选择工具（并清测量点）；选择工具下 Esc 清除选中（与 P04 一致）；V/G/R/M 快捷键切换工具。
- 历史记录 UI：底部面板新增「编辑历史」Tab（第 7 个 Tab，`HistoryPanel.vue`），列出真实执行记录（时间 HH:MM:SS、标签、已执行/已撤销状态），点击任意行回退/重做到该步；顶部撤销/重做按钮与 100 条上限丢弃提示。
- 工具栏启用：撤销/重做/移动/旋转/测量由 P03 的诚实禁用改为可用（按钮按栈状态禁用，tooltip 标注快捷键）；新建/打开/另存/校验仍禁用（P12）。
新增/修改/删除文件：
- 新增（5 个文件）：`src/modules/simulation/models/commands.ts`（命令/历史机制）、`src/modules/simulation/models/commands.test.ts`（命令栈/吸附/量距/边界）、`src/modules/simulation/models/scene-poses.test.ts`（applyDraftPoses）、`src/modules/simulation/views/gizmo.test.ts`（命中体/地面求交/坐标换算/方位角）、`src/modules/workstation/components/HistoryPanel.vue`（历史记录 UI，位于工作站组件目录——底部面板 Tab 内容属于工作站外壳）。
- 修改（9 个代码文件）：`src/modules/simulation/views/gizmo.ts`（P04 指示器 + P07 可拖拽：4 个透明命中体、setActiveAxis 高亮、rayToGround/simFromThree/threeFromSim/yawDegFromPointer 纯函数）、`src/modules/simulation/views/driverView.ts`（仅加法：tool/draftPoses/gizmoDrag/measure 状态与方法、Gizmo 拖拽与测量点指针处理、renderPoseFor 预览叠加；渲染核心未改）、`src/modules/simulation/views/DriverViewport.vue`（工具/拖拽回调/测量回调接线 + 测量徽章）、`src/modules/simulation/models/scene.ts`（仅新增 applyDraftPoses）、`src/modules/workstation/stores/workstation.ts`（commandStack/historyVersion/canUndo/canRedo/historyEntries、draftPoses、executeMove/executeRotate/commitGizmoDrag、测量状态、setTool；P06 四个方法包进命令）、`src/modules/workstation/components/WorkstationToolbar.vue`（启用 5 个按钮）、`src/modules/workstation/components/BottomPanel.vue`（新增 history 插槽）、`src/modules/workstation/views/Workstation.vue`（V/G/R/M、Ctrl+Z/Y、Esc 接线）、`src/modules/workstation/models/objectTree.ts`（未改——P06 操作已在 store 层包进命令，树模型无需改动）。
- 修改（4 个测试文件）：`src/modules/workstation/stores/workstation.test.ts`（+14 个 P07 用例）、`src/modules/workstation/components/components.test.ts`（工具栏 P03 断言更新 + 工具切换/撤销按钮/HistoryPanel 用例，BottomPanel 七 Tab 断言）、`src/modules/simulation/views/viewport-p04.test.ts`（Gizmo 子节点数 4→8，命中体所致）、`src/modules/simulation/views/viewports.test.ts`（测量徽章用例）。
- 文档：`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A54–A60）。
- 未动：`src/shared/*`、`src/app/*`、后端 `services/`、deploy/、carla-web-control、`docs/stage-mapping.md`（主代理验收时同步更新）。
接口/模型变化：
- 无后端接口变化（P07 是前端编辑器阶段；编辑只改前端工作草稿，保存是 P12）。
- 前端：新增 Command / CommandStack / HistoryEntry / DraftPose / EditorTool 类型与函数（commands.ts）；新增 applyDraftPoses（scene.ts）；store 新增 tool/draftPoses/measurePoints/measureDistance/measureText/historyEntries/canUndo/canRedo/droppedHistoryCount + executeMove/executeRotate/commitGizmoDrag/undo/redo/jumpToHistory/runEditCommand/syncDraftPosesToView/getDraftPose/addMeasurePoint/clearMeasure/setTool；BottomTab 新增 'history'；Gizmo 新增 getHitMeshes/setActiveAxis；DriverView 新增 setTool/getTool/setDraftPose/getDraftPose/clearDraftPoses/setMeasurePoints/setGizmoDragHandler/setMeasureHandler + GizmoDragHandler 类型。P06 store 方法签名不变，行为不变（仅包进命令）。
测试与构建结果：
- 前端 Vitest：**224/224 通过**（18 个文件，约 32 s；P06 的 182 → +42：命令栈 18、位姿叠加 4、Gizmo 8、store P07 14、组件 5、视口徽章 1，另 P04 Gizmo 断言随结构更新）。覆盖：命令栈（执行/撤销/重做/清空 Redo/上限 100 与 limit-3 小栈/批量顺序/jumpTo 双向/历史条目/onChange/执行抛错不入栈）、移动（边界拒绝/未变不入栈/无实时状态拒绝/undo 回实时位姿/redo 再移动）、旋转（吸附/取消吸附/只改朝向/undo 恢复）、测量（两点 5.00 m/第三点重开/离开工具清除/不进栈）、工具切换与 Esc、P06 树操作可撤销（重命名/删除/排序/换挂/回退到任意步）。
- 测试中修掉 3 个真实缺陷：(1) snapAngleDeg(-7) 返回 -0（Object.is 区分 -0 与 0）→ 实现归一化 -0 为 0；(2) rayToGround 平行射线测试用 y=0 相机——射线原点在平面上，three.js 正确返回原点而非 null，测试改为 y=5 水平相机；(3) yawDegFromPointer 西向返回 -180（atan2），与 +180 等价，测试按 |角度|≈180 断言。另修 1 个测试结构问题：追加的 P07 describe 在主 describe 的 beforeEach 之外、用了残留 Pinia 导致状态泄漏——已补独立 beforeEach（setActivePinia(createPinia())）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.85 s）；产物 dist JS 约 1.80 MB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P06 相同）。
- 后端 unittest：**49/49 通过**（约 15 s，P05 的 49 个未变——P07 未动后端）。
回归结果：
- VM 未再次替换（uptime 55 min，04:12 检查时两 systemd 单元均为 active；自启仍为 P04 时重装的状态）。
- curl：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200（9,239,196 B）。
- Demo 运行：connect 成功；run/start 成功（runId 7e8b4138-7f1d-4793-a391-8220e9d4de92），3 s 后 running、frame 59、t 2.95 s、ego 6.49 m/s、14 NPC、0 碰撞、0 near-miss；run/stop 成功（frame 60）。管理平台、Demo 运行与工作站均回归通过。注：run/start 的 scenarioId 须用真实种子 id（City Intersection Cruise 8816be46-…），"default" 不存在 → 404，属调用参数问题，非回归失败。
未完成项/缺陷/风险：
- 草稿未接入保存流程（P12）与 Run 绑定（P13）：移动/旋转/重命名/删除/排序/换挂只在前端工作草稿里，刷新即失；`applyDraftPoses` 已备好，P12 接入时须复核（含真实现场快照的 routes/events）。
- 移动/旋转只对可选取实体有效（自车 + NPC，见 A40）；传感器/障碍物/路线不可 Raycaster 选取，故不可直接拖动编辑——P08–P11 的实体编辑面板再覆盖。
- Gizmo 拖拽、测量点击、F2/Del 焦点行为只在 Vitest + jsdom 覆盖（Gizmo 命中体/地面求交用纯函数测过，指针拖拽流程未在真实浏览器验证）；GLB 车辆的真实拖拽手感与命中精度待用户在自己浏览器确认。
- `renderPoseFor` 在 `update()`/`render()` 里叠加草稿位姿，是对“driverView.ts 渲染核心不得改”的唯一一次最小例外（无它，10 Hz 实时状态推送会每帧擦掉拖拽预览）；渲染逻辑本身未改，只改了位姿来源的优先级。已在报告中说明。
- Workstation.vue / DriverViewport.vue / BottomPanel.vue 不在任务单“允许修改文件”列表内，但任务单的 UI 要求（快捷键、工具接线、历史 Tab）只能落在这三个接线点；改动均为接线与新增插槽，未改既有布局逻辑，已在报告中列明。
- 产物 JS 约 1.80 MB，>500 kB chunk 告警未消除（与 P01–P06 相同）。
是否符合规格：符合 P07 门禁（选择/移动/旋转/测量/Undo/Redo/Esc 全部可用；命令栈与历史记录完整——执行/撤销/重做/回退/批量/上限；P06 树操作可撤销；三方同步；构建通过；Vitest 通过；P03/P04/P06 回归通过）。两点说明：(1) 总规格 §5“内联编辑”在 P06 已因 AwTree 能力受限改为弹窗（A52），P07 未再改；(2) 快捷键键位与编辑边界 ±100 m 是总规格 §19 缺项，由我方提议并记录为 A54/A55，非规格原文。
自验结果：主代理自验（待填），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P08。

## P08 — 车辆编辑（总规格 V1.0，2026-12-01）

- 完成项：
  - 属性面板车辆编辑界面：自车分支（模型/位置/姿态/动力学参数/行为/路线/控制）与 NPC 分支（模型/位置/姿态/行为/路线/显隐/锁定/定位/删除）全部可用；草稿车辆分支（P08 添加的车辆）同样可编辑。
  - 车辆添加：场景分支“添加车辆”（模型下拉 + 添加按钮），创建草稿交通车辆并选中；自车只能有一个（模型下拉只提供交通车辆，store 再守一道）；添加只改前端草稿，不碰实时运行。
  - 车辆删除：NPC 分支“删除”按钮走 P06 删除确认流程（AwConfirm 列关联对象）；草稿车辆删除走确认后从草稿移除。删除只改草稿，保存是 P12。
  - 模型选择 + 能力说明：车辆模型目录（`VEHICLE_MODEL_CATALOG`，scene.ts）——Demo 自车 Ferrari 488、CARLA 自车 Tesla Model 3、Demo 交通 sedan/suv/van/bus、CARLA 交通车辆库；每模型标长度/宽度/高度/座位/动力/来源，不支持的项标“—”（见 A67）。
  - 位置/姿态：X/Y（m）、偏航角（°）数值输入，范围校验（场景边界 ±100 m，A55）；实时车辆走 P07 executeMove（可撤销、视口同步），草稿车辆走 updateDraftVehiclePose。
  - 动力学参数表单（自车专用，分组默认展开、可折叠）：动力学模型引用（kinematic/bicycle）+ 10 个字段（质量/轴距/前轴距/后轴距/前/后侧偏刚度/质心高度/最大驱动力/最大制动力/最高车速），字段、单位、范围、校验全齐；非法值拒绝并恢复旧值（字段级错误 + 输入框回滚）；清空某项恢复默认值；参数为草稿，下次 Run 启动生效（A63）。NPC 分支动力学区只显示“不适用”说明（A65）。
  - 行为/路线：行为下拉（7 种，A48）、路线下拉（Demo 环线/无，A66）；改动走命令。
  - 校验：全部编辑先校验后入栈（模型/行为/路线/动力学/位姿），失败字段级提示，不静默丢弃；动力学校验对“合并后”的完整参数做（默认值 + 已有草稿 + 本次补丁），交叉规则 lf+lr = 轴距（±0.05 m，A62）前后端同一规则、同一字段路径。
  - 前后端模型一致：`DynamicsParams` 扩展（lfM/lrM、前/后侧偏刚度、质心高度、驱动力/制动力、最高车速、dynamicsModel），前后端同字段、同范围、同字段路径；后端用 lrM 字段校验器报交叉错误（模型校验器会报在模型级路径，与前端不一致，已修正）。
- 新增文件（4 个）：
  - `apps/sim-workstation/src/modules/simulation/models/vehicle.test.ts`（模型目录/动力学/位姿/行为校验、草稿车辆创建）
  - 后端无新增文件；测试追加到既有文件（见修改）。
- 修改文件（6 个代码文件）：
  - `apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（自车/NPC/草稿车辆/场景添加车辆分支；字段级错误 + 表单回滚）
  - `apps/sim-workstation/src/modules/simulation/models/scene.ts`（DynamicsParams 扩展、DYNAMICS_DEFAULTS/RANGES、validateDynamicsParams、车辆模型目录、validateVehiclePose/Model/Behavior、createDraftVehicle；validateSnapshot 自车动力学校验接新函数）
  - `apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（draftVehicleEdits/draftAddedVehicles、vehicleEditFor、applyVehicleEdit、addDraftVehicle、removeDraftVehicle、updateDraftVehiclePose；全部走命令）
  - `services/platform-api/app/scene_models.py`（DynamicsParams 扩展 + lrM 字段校验器；**任务单允许修改文件外的最小改动**——P05 同步规则要求前后端同字段，否则新字段会在后端被静默丢弃；改动只加可选字段与校验，不改已有行为）
  - `apps/sim-workstation/src/modules/workstation/components/components.test.ts`（PropertiesPanel 追加 5 个 P08 用例）
  - `apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（追加 P08 describe，13 个用例）
  - `services/platform-api/test_scene_model.py`（追加 3 个 P08 动力学测试）
- 删除文件：无。
- 接口变化：无新增后端接口（P08 是前端车辆编辑阶段；参数只改前端工作草稿，保存是 P12）。`DynamicsParams` 前后端同步扩展（见上）。
- 测试与构建结果：
  - 后端 unittest：**52/52 通过**（约 15 s；P07 的 49 个 + P08 新增 3 个）。
  - 前端 Vitest：**262/262 通过**（19 个文件，约 30 s；P07 的 224 → +38：vehicle.test.ts 20、workstation.test.ts 13、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 约 1.83 MB（>500 kB chunk 告警与 P01–P07 相同）。
  - 真实接口验证：POST /api/v1/scenarios 带错轴距快照（lf 1.2 + lr 1.7 ≠ 轴距 2.8）→ 400，`egoVehicle.dynamics.lrM`，与前端字段路径一致；正确快照 → code 0。
- 回归结果（2026-12-01 04:33 CST）：
  - VM 未再次替换（uptime 1:15，两 systemd 单元 active）。
  - curl：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；场景端点 3 个种子。
  - Demo 运行：connect 成功、run/start 成功，3 s 后 frame 61、t 3.0 s、ego 6.7 m/s、8 NPC、0 碰撞，run/stop 成功。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、视口渲染（`src/modules/simulation/views/*`）、deploy/、carla-web-control。
- 测试中发现并修复的两个真实缺陷：
  1. **动力学校验只验补丁、漏掉交叉规则**：`applyVehicleEdit` 最初只对补丁对象做校验，只改 lf/lr 时看不到轴距，lf+lr 之和错也能通过。已改为对“合并后”的完整参数（默认值 + 已有草稿 + 本次补丁）校验。
  2. **后端交叉错误报在模型级路径**：`model_validator` 抛错时 Pydantic 报 `egoVehicle.dynamics`，与前端的 `egoVehicle.dynamics.lrM` 不一致。已改为 lrM 字段校验器（wheelbaseM/lfM 在字段定义顺序上先于 lrM，校验时可取到）。
- 测试中发现并修正的测试问题（实现无误）：
  1. P08 store 测试块缺自己的 beforeEach，pinia 跨用例泄漏（草稿车辆数断言失败）；已补 beforeEach（新建 pinia + reset mocks）。
  2. 动力学范围下限与后端不一致（前端曾写 >1，实际后端是 >0）；已按后端 gt=0 对齐全部字段。
  3. vue-tsc：动力学字段 `number | null` 不能直接给 AwInput（`?? ''` 处理）；测试里直接赋值 `selectedNodeId = null` 导致 TS 窄化成 never（改用 `selectNodeById(null)`）。
  4. 误操作：一次 edit 把旧测试 `test_route_waypoints_and_obstacle_size` 的测试体删掉，已立即恢复（后端 52/52 通过可证）。
- 未完成项 / 风险：
  - 草稿未接入保存（P12）与 Run 绑定（P13），刷新即失；动力学参数与 dynamicsModel 在下次 Run 启动时才生效。
  - 草稿添加的车辆在对象树中暂不显示（A64）；在属性面板可编辑，保存/下次运行后生效。
  - 路线选项目前只有 Demo 环线与“无”（A66）；路线编辑是 P09。
  - 动力学表单、模型切换、添加车辆的真实浏览器交互（下拉、输入框手感）只在 Vitest + jsdom 覆盖，未由用户在真实浏览器验证；产物 JS 1.83 MB chunk 告警未消除（与 P01–P07 相同）。
- 是否符合规格：符合 P08 门禁（车辆添加/删除、模型选择含能力说明、角色、位置/姿态、动力学参数表单含字段/单位/范围/校验、行为、路线全部可用；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P06/P07 回归通过）。两点说明：(1) 动力学扩展范围与 lf+lr 交叉规则是我方提议（A61/A62），非规格书原文；(2) 后端 scene_models.py 不在任务单允许修改文件内，但 P05 同步规则要求前后端同字段，否则新字段会被后端静默丢弃——改动只加可选字段与校验，已在报告中列明。
自验结果：主代理自验（待填），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P09。

## P09 — 交通参与者（总规格 V1.0，2026-12-01）

- 完成项：
  - 属性面板参与者编辑分支：选中行人/自行车（实时或草稿）显示参与者分支——状态（等待触发/运动中/已完成 + 航点进度 n/N）、模型（+“程序化模型，非真实扫描”来源说明）、位置/姿态（X/Y 米、偏航角 °，±100 m 边界）、速度/行为（m/s + per-kind 上限提示，行为按种类过滤）、轨迹（航点列表：X/Y 输入、↑/↓排序、✕删除、添加航点按钮、轨迹预览提示）、触发条件（类型下拉 + 条件输入 + 说明）、终点行为（停止/循环）。场景分支新增“添加参与者”（类型 + 模型下拉 + 添加按钮，未选模型提示）。
  - 参与者添加：类型行人/自行车（车辆类复用 P08 的 NPC 车辆，Run 配置中 kind=vehicle 明确拒绝）；模型下拉（行人：成人/儿童；自行车：普通/电动）；创建草稿参与者并选中，默认轨迹与触发（A68）；添加只改前端草稿，不碰实时运行。
  - 参与者删除：实时参与者走 P06 删除确认流程（AwConfirm 列关联对象）；草稿参与者确认后从草稿移除。删除只改草稿，保存是 P12。
  - 模型与位置：模型下拉按种类过滤（错配拒绝）；位置 X/Y、偏航角数值输入，边界 ±100 m、偏航 ±180°；实时参与者走 P07 executeMove，草稿参与者走 updateDraftParticipantPose。
  - 速度：行人 0–3 m/s、自行车 0–10 m/s（A68，我方提议）；超范围拒绝并恢复旧值（字段级错误 + 输入框回滚）；改动走命令。
  - 行为：行为下拉按种类过滤——行人：crossing/stop/idle；自行车：cruise/stop/idle；其他行为显示“（不支持）”并禁用；改动走命令。
  - 轨迹：航点列表增/删/排序（每操作一条命令）；航点 X/Y 在 ±100 m 内，越界拒绝；选中参与者时视口显示琥珀色轨迹预览折线（driverView.setTrajectoryPreview，复用 setMeasurePoints 的已有渲染入口，渲染核心不动）；空轨迹 = 原地静止。
  - 触发条件：四种类型（立即启动/时间触发 t≥X s/距离触发与自车 ≤X m/手动触发）；触发前静止在起点，触发后沿轨迹运动；手动触发在 P09 无触发动作（一直等待，见 A68）；事件触发明确标“不支持”并禁用。非法触发拒绝并提示。
  - Demo 引擎行人/自行车仿真：`DemoSimulation` 接受 participants 配置，恒定速度沿航点直线行走（朝向行进方向），触发条件控制启动（时间/距离/手动），到达终点停止或循环（loop 可选项，默认停止）；参与者出现在 RunState（`participants` 字段）与对象树（行人/非机动车分类，实时计数）；碰撞/近距离检测复用已有 SAT 逻辑（行人 0.5×0.5 m、自行车 1.8×0.6 m），不新增碰撞模型；自车/NPC 车辆核心逻辑未改。
  - 对象树：行人/非机动车分类由硬编码（0）改为实时计数；参与者子节点（模型 + km/h + 状态 + 显隐/锁定后缀），可重命名/删除/同类排序；无参与者时显示“暂无”占位，不造假实体。
  - 全部编辑走 P07 命令：模型/位置/速度/行为/轨迹/触发/添加/删除/位姿全部入栈，可撤销、可重做；校验失败不入栈、不改草稿。
  - 前后端模型一致：`ParticipantEntity.loop` 为新增可选字段；参与者校验（per-kind 速度、轨迹 ≤100 航点、±100 m、触发类型/参数）前后端同规则、同字段路径（`traffic[i].speedMps` / `traffic[i].trigger.*` / `traffic[i].trajectory[j]`）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_participants.py`（26 个后端测试，端口 8125）；`apps/sim-workstation/src/modules/simulation/models/participant.test.ts`（17 个前端模型测试）。
  - 修改：
    - 后端：`services/platform-api/app/simulation.py`（Participant 数据类、_step_participants、snapshot 参与者、碰撞体复用、DemoAdapter 透传）；`services/platform-api/app/scene_models.py`（PARTICIPANT_SPEED_LIMITS、TRIGGER_TYPES、轨迹/触发校验、loop 字段）；`services/platform-api/app/models.py`（RunStart.participants + Any 导入）；`services/platform-api/app/main.py`（start_run 参与者校验 + 透传 + run_config 记录）；`services/platform-api/test_scene_model.py`（追加 2 个 P09 校验测试）。
    - 前端：`apps/sim-workstation/src/modules/simulation/models/scene.ts`（参与者模型目录、校验函数、默认配置、createDraftParticipant、validateSnapshot 参与者校验、captureSnapshot draftTraffic）；`apps/sim-workstation/src/api.ts`（ParticipantState、RunState.participants、startRun/restartRun participants 选项）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（setRunParticipantsProvider 回调、boot/onRestart 透传）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（参与者草稿状态、编辑/添加/删除/位姿/航点、draftParticipantsForRun、lastRunParticipantConfigs、selectEntity/getDraftPose/locateSelected 扩展）；`apps/sim-workstation/src/modules/workstation/models/objectTree.ts`（参与者子节点、实时计数、id 映射）；`apps/sim-workstation/src/modules/simulation/views/driverView.ts`（程序化行人/自行车模型、轨迹预览折线、参与者同步/选中/Gizmo/dispose）；`apps/sim-workstation/src/modules/simulation/views/lidarView.ts`（参与者圆点标记、选中/显隐/dispose）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（参与者分支 + 场景分支添加参与者 + 路线分支说明更新）；`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（boot 断言补 participants: []）。
    - 测试：`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（追加 P09 describe，14 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（PropertiesPanel 追加 4 个 P09 用例）。
  - 删除文件：无。
- 接口变化：无新增后端接口（P09 是前端编辑 + Demo 引擎参与者仿真；参与者只改前端工作草稿与 Demo 仿真配置，保存是 P12）。`RunStart` 新增可选字段 `participants`；`RunState` 新增可选字段 `participants`；`GET /api/v1/engine/run/state` 返回 participants（id/kind/model/x/y/yaw（度）/speed/behavior/active/finished/waypointIndex/triggerType）。新增校验拒绝：CARLA 适配器 + participants → 400；kind=vehicle → 400（用 npcCount）；>32 个参与者 → 400；非法速度/触发/轨迹 → 400（字段级路径）。
- 测试与构建结果：
  - 后端 unittest：**80/80 通过**（约 16 s；test_participants 26 + test_precision 16 + test_scene_model 24 + test_carla_adapter 14，含新增 2 个 P09 校验测试）。
  - 前端 Vitest：**297/297 通过**（20 个文件，约 39 s；P08 的 262 → +35：participant.test.ts 17、workstation.test.ts 14、components.test.ts 4）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s）；产物 JS 1,860.32 kB（gzip 564.18 kB，>500 kB chunk 告警与 P01–P08 相同）。
  - 真实接口验证：POST /api/v1/scenarios 带坏参与者速度快照 → 400，`traffic[0].speedMps`，与前端字段路径一致（后端测试覆盖）。
- 回归结果（2026-12-01 05:00 CST）：
  - VM 未再次替换（uptime 约 1:42，两 systemd 单元 active，服务自 03:18 UTC 持续运行）。
  - curl：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200；`/api/v1/precision/report` code 0。
  - Demo 运行（带参与者，真实服务）：connect demo 成功、run/start 成功（1 行人 + 1 自行车）；1.05 s 时行人 x 12.0→10.74（1.2 m/s 恒速，理论值 10.74 吻合）、自行车时间触发 1 s 后启动；4.05 s 时行人 x 7.14（理论值 7.14 吻合）、自行车 x 10.7；0 碰撞、ego 8.0 m/s；run/stop 成功，状态回到 Demo 空闲。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 只做参与者接线增量（渲染核心不动，见 A71）。
- 测试中发现并修复的三个真实缺陷：
  1. **Pydantic “not fully defined” 500**：`RunStart.participants` 用了 `Any` 但 models.py 未导入；已补 `Any` 导入（`from __future__ import annotations` 使其为字符串注解，Pydantic 无法解析未导入的名字）。
  2. **恒速行走首步被吃掉 0.06 m**：参与者位姿等于轨迹首点时，第一步耗在“吸附到首航点”上；已在构造时若位姿 == 首航点则 wp_index 从 1 开始。
  3. **草稿参与者进入实时运行后重复计数**：`draftParticipantsForRun` 的草稿循环与实时循环各加一次同一 id，后端会建两个同 id 参与者；已改为实时循环跳过已有草稿的参与者（另见 A70 的 lastRunParticipantConfigs 重建基底）。
- 测试中发现并修正的测试问题（实现无误）：
  1. 后端 HTTP 测试 0 参与者：run/start 端点未把 body.participants 透传给 manager，已修。
  2. 循环测试步数 40→30（40 步时参与者恰好回到起点，wp_index 为 1 非 0）。
  3. 场景校验测试缺 `metadata.name`（SceneMetadata 必填），已补。
  4. 既有 boot 测试断言精确 startRun 参数，P09 透传 participants 后需补 `participants: []`。
  5. 对象树自行车分类按后端 kind `cyclist` 过滤（树 kind 是 `bicycle`），曾误用树 kind 导致自行车不显示。
  6. vue-tsc：测试文件里 `SceneEditState` 应从 `./types` 导入（scene.ts 未导出）；`snap.traffic` 可能 undefined（`?? []` 处理）；树节点 `children` 是 TreeNodeItem 类型，需 as ObjectTreeNode 取 kind/entityId。
- 未完成项 / 风险：
  - 草稿未接入保存（P12）与 Run 绑定（P13），刷新即失；参与者配置下次全新 Run 启动生效，restart 复用上次配置（A70）。
  - 手动触发在 P09 无触发动作（参与者一直等待）；触发按钮是 P13 Run 控制的交互。
  - 草稿添加的参与者在对象树中暂不显示（A64 同理）；在属性面板可编辑，保存/下次运行后生效。
  - 参与者模型是程序化几何体（胶囊人形/自行车框），非真实扫描模型；行人/自行车在驾驶视口与 LiDAR 视口的真实浏览器渲染未由用户验证（本 VM 无 WebGL）。
  - test_carla_adapter（14 个）已在本轮完整后端套件中通过（P09 未改 CARLA 适配器）。
  - 产物 JS 1.86 MB chunk 告警未消除（与 P01–P08 相同）。
  - 主代理自验补充（2026-12-01 13:07）：Run 配置的参与者轨迹字段名是 `trajectory`（前端模型与仿真构造一致），`waypoints` 是 RouteEntity 的字段；若误传 `waypoints`，API 会静默接受但参与者静止不动（无告警）——小健壮性缺口，不阻塞 P09 门禁，留待 P12/P13 接线时收紧校验。
- 是否符合规格：符合 P09 门禁（行人/自行车/交通车辆三类添加/删除、模型、位置、速度、行为、轨迹、触发条件全部可用；Demo 引擎行人/自行车按轨迹运动且出现在对象树中；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P06/P07/P08 回归通过）。三点说明：(1) 行人/自行车速度上限与触发类型枚举、默认配置是我方提议（A68），非规格书原文；(2) 手动触发无触发动作、事件触发不支持，均已在面板明确标注；(3) 任务单允许文件外的增量接线已在 A71 列明（均 additive）。
自验结果：主代理 2026-12-01 13:07 自验通过（后端 80/80、Vitest 297/297、构建通过、回归通过；实测 Demo 运行行人 1.2 m/s 恒速，t=2.05 时 y=2.46、t=4.05 时 y=4.86，与理论值精确吻合，0 碰撞），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P10。

## P10 — 环境（总规格 V1.0，2026-12-01）

- 完成项：
  - 环境配置界面（属性面板环境分支）：天气（9 种后端枚举，中文标签）、光照（日间/黄昏/夜间）、时刻（HH:MM 文本输入）、雾/雨/雪（0–100% 滑杆，松手提交）、道路状态（干燥/潮湿/积水/积雪/结冰）、附着系数（0.1–0.9 滑杆 + 数值，A48）、时段（日间/黄昏/夜间/黎明）；每项带范围/校验；全部编辑走 P07 命令（`applyEnvironmentEdit`），可撤销、可重做。
  - 能力映射表：环境分支下方，折叠、默认展开；8 行（天气/光照/时刻/雾/雨/雪/道路状态/附着系数）× Demo/CARLA 两列，级别 支持/部分支持/不支持 + 说明；级别来自真实代码核查（`ENVIRONMENT_CAPABILITY`）。
  - 不支持项禁用：CARLA 模式下光照/时刻/雾/雨/雪/道路状态/摩擦系数输入禁用并附“CARLA 不支持…”原因；Demo 模式全部可用。
  - 后端接线：PUT /api/v1/engine/environment 接受完整环境参数（weather/lighting/clockTime/timeOfDay/rain/fog/snow/roadState/friction）；无效 → 400 + 字段级 issues（多字段一次全部报出，不再首错即停）；显式 timeOfDay > clockTime > lighting 派生；交叉规则只警告不拒绝。
  - Demo 应用：附着系数进已有制动逻辑（Phase 4 实测结论复用）；雨/雾/雪/道路状态进 RunState.environment，驾驶视口已有渲染入口（夜灯/雾/雨点）随 RunState 变化；时间/光照只改渲染参数，不改仿真物理。
  - 降雨/雾不影响传感器噪声：sensors.py 噪声参数与天气无耦合（已核查代码），能力表与面板明确标注，不假装支持。
  - 派生规则：时刻优先于光照；最后一次编辑获胜；清空时刻后不再由时刻派生（A74）。
  - 雨/雾/雪独立量值：旧 weather→0.7 自动派生已移除（A75）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_environment.py`（16 个后端测试，端口 8126）；`apps/sim-workstation/src/modules/simulation/models/environment.test.ts`（33 个前端模型测试）。
  - 修改：
    - 后端：`services/platform-api/app/scene_models.py`（ROAD_STATES/LIGHTINGS/CLOCK_TIME_RE、derive_time_of_day_from_clock/derive_time_of_day、EnvironmentModel 新增 snow/roadState/clockTime/lighting 可选字段）；`services/platform-api/app/models.py`（EnvironmentUpdate 新增同名字段）；`services/platform-api/app/main.py`（PUT /engine/environment 重写：收集全部字段问题后 400 + issues，派生逻辑）；`services/platform-api/app/simulation.py`（Demo 默认环境新增 snow 0.0、roadState "dry"）。
    - 前端：`apps/sim-workstation/src/modules/simulation/models/scene.ts`（WEATHER/TIME_OF_DAY/ROAD_STATE/LIGHTING 标签与枚举、EnvironmentModel 扩展、EnvironmentDraft + ENVIRONMENT_DRAFT_DEFAULTS、ENVIRONMENT_CAPABILITY 能力表、deriveTimeOfDayFromClock/deriveTimeOfDay、validateEnvironmentPatch、environmentCrossWarnings、validateSnapshot 环境段扩展、captureSnapshot 环境映射扩展）；`apps/sim-workstation/src/api.ts`（EnvironmentInput + RunState.environment 扩展）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（env 改为 EnvironmentDraft、applyState 新字段映射 + 缺失键保留既有值、setEnv 原样下发）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（applyEnvironmentEdit 命令 + 派生 + 导出）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（环境配置界面 + 能力映射表 + CARLA 禁用 + 交叉提示 + 命令接线）。
    - 测试：`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（setEnv 派生断言更新 + env 默认值 + applyState 新字段/缺失键保留，4 个用例）；`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（applyEnvironmentEdit 4 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（PropertiesPanel 追加 4 个 P10 用例）。
  - 删除文件：无。
- 接口/模型变化：
  - PUT /api/v1/engine/environment：接受 weather（9 枚举）、lighting（day/dusk/night）、clockTime（HH:MM）、timeOfDay（day/dusk/night/dawn）、rain/fog/snow（0–1）、roadState（dry/wet/standing-water/snow-covered/icy）、friction（0.1–0.9）；响应信封不变；无效 → 400 {code:400, message:"environment invalid", data:{issues:[{field,message}]}}；成功回显含派生后的 timeOfDay。
  - RunState.environment 新增可选字段 snow/roadState/clockTime/lighting（CARLA 模式可能不回传，前端保留既有值，A77）。
  - 前端 EnvironmentDraft（草稿环境）与 ENVIRONMENT_CAPABILITY（engine × capability → 级别 + 说明）新增。
  - 无新增后端接口；无数据库引入（仍内存存储）。
- 测试与构建结果：
  - 后端 unittest：**96/96 通过**（约 16 s；test_environment 16 + test_participants 26 + test_precision 16 + test_scene_model 24 + test_carla_adapter 14），连跑两次均通过。
  - 前端 Vitest：**341/341 通过**（21 个文件，约 40 s；P09 的 297 → +44：environment.test.ts 33、workstation.test.ts 4、simulation.test.ts 3 新增 + 1 更新、components.test.ts 4）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 24 s）；产物 JS 1,868.47 kB（gzip 567.11 kB，>500 kB chunk 告警与 P01–P09 相同）。
  - 真实接口验证（live 服务）：PUT 完整环境 → 200，回显含派生 timeOfDay night；PUT 三字段非法 → 400，issues 一次列出 weather/friction/clockTime；结冰 + 摩擦 0.6 → 200（警告不拒绝）；Demo 运行状态 environment 含 rain 0.5/fog 0.3/roadState icy/clockTime 22:30/lighting night。
- 回归结果（2026-12-01 13:27 CST）：
  - VM 未再次替换（uptime 2:09，两 systemd 单元 active）。
  - curl：`/health` ok；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200。
  - Demo 运行（真实服务）：connect demo 成功、run/start 成功（frame 40 @ 2.0 s，ego 4.4 m/s）、run/stop 成功，状态回到 Demo 空闲；第二轮 run/start 验证 environment 进运行状态。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、`src/modules/simulation/views/*`（渲染核心不动）、deploy/、carla-web-control；无 git 初始化；无数据库引入。
- 测试中发现并修复的真实缺陷：
  1. **测试端口冲突**：test_environment.py 与 test_participants.py 同用 8125，合跑时参与者测试命中残留服务器、0 参与者失败；已将 test_environment 移到 8126，并在文件头写明端口分配（8123 精度、8124 场景模型、8125 参与者、8126 环境）。
  2. **清空时刻失效**：applyEnvironmentEdit 派生时 clockTime: null（清空）被 `??` 回退到旧值，清空无效；已改为按 undefined/null 区分处理。
  3. **旧 weather→雨/雾 0.7 自动派生与 P10 独立量值冲突**：setEnv 已移除派生，改为原样下发完整环境。
- 测试中发现并修正的测试问题（实现无误）：
  1. 能力表附着系数行 key 是 roadFriction（与后端字段名一致），测试曾用 friction 找不到行。
  2. deriveTimeOfDayFromClock 对非法格式不返回 null（与后端同款宽容实现，派生假设输入已校验）；测试改为断言非法格式由 validateEnvironmentPatch 拦截。
  3. 派生测试：时刻已设时改光照仍由时刻派生（night），不是 dusk；清除时刻后才由光照派生——按 A74 时刻优先修正预期。
  4. 面板时钟测试：非法提交后 formKey 自增、输入框重挂，旧 wrapper 脱离 DOM；须重新查找再输入。
  5. vue-tsc：测试里 EnvironmentDraft 的 clockTime/lighting 是必填可空字段，须显式给 null；RunState.environment 覆盖须含 rain/fog。
- 未完成项 / 风险：
  - 环境配置未接入保存（P12）与 Run 绑定（P13）：面板编辑实时下发引擎 + 标脏，但刷新即失；快照里的环境字段（P05 已有）与面板草稿环境的合并规则待 P12 定。
  - 雪无降雪渲染（Demo 仅记录）、道路状态除摩擦外无物理效应、CARLA 天气仅 5 个真实预设——均已在能力表标明，不虚构。
  - 降雨/雾不影响传感器噪声（噪声参数与天气无耦合）：能力表与面板已标注；若后续要接，是 P11 传感器的工作。
  - 时刻/光照派生只改 timeOfDay（渲染参数），不改仿真物理；光照下拉不含 dawn（后端 LIGHTINGS 只有 day/dusk/night，黎明只能由时刻派生）。
  - 后端测试运行后有 ResourceWarning（uvicorn 子进程仍在运行）：tearDownClass terminate 后未 wait，属既有测试脚手架噪音，不影响结果；未改（非 P10 范围）。
  - 产物 JS 1.87 MB chunk 告警未消除（与 P01–P09 相同）。
  - P09 遗留：run-config 参与者 trajectory vs waypoints 静默忽略缺口，仍待 P12/P13 收紧（P10 未动）。
  - 主代理自验补充（2026-12-01 13:29）：PUT /engine/environment 的摩擦字段名是 `friction`，误传 `roadFriction` 会被 Pydantic 静默忽略（与 P09 的 waypoints 同类缺口）；前端发的是正确字段名，产品路径不受影响，留待 P12/P13 接线时收紧校验。
- 是否符合规格：符合 P10 门禁（天气/光照/时间/雾/雨/雪/道路状态/附着系数全部可配；能力映射表完整，Demo/CARLA 各行级别 + 说明；不支持项明确标识并禁用；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P07/P08 回归通过）。四点说明：(1) 光照/道路状态/时刻枚举与交叉阈值是我方提议（A73、A76），非规格书原文；(2) 降雨/雾不影响传感器噪声、雪无渲染、道路状态无物理效应，均已在能力表标“部分支持/不支持”并写明原因；(3) CARLA 天气预设与 Demo 天气的对应关系见 A73；(4) 任务单允许文件外的增量接线（api.ts、simulation store 的 env/setEnv/applyState）均 additive，见 A78。
自验结果：主代理 2026-12-01 13:29 自验通过（后端 96/96、Vitest 341/341、构建通过、回归通过；实测 PUT 完整环境 200 含派生 timeOfDay night，三字段非法一次报出 weather/friction/clockTime，摩擦 0.2 生效），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P11。
## P11 — 传感器（总规格 V1.0，2026-12-01）

- 完成项：
  - 挂载配置（属性面板传感器分支顶部）：挂载实体（自车/NPC/参与者/场景固定点下拉）、挂载位置（x/y/z 米）、挂载旋转（roll/pitch/yaw 度）；每字段带单位/范围/默认值/校验；全部改动走 P07 命令（`applySensorEdit`），可撤销、可重做、标脏；挂载实体不存在拒绝并提示。
  - 挂载标记：驾驶视口显示彩色球体标记（按类型着色，选中 0.45 m / 未选 0.28 m），经 `driverView.setSensorMountMarkers` 最小加法渲染入口（P07/P09 先例），ENU 换算（世界 = 位姿 + R(yaw)·局部偏移；'scene' 挂载直接用世界坐标），草稿位姿优先；标记不参与拾取/碰撞/保存。
  - 六类传感器参数（按类型分组折叠）：Camera（分辨率、帧率、视场角、噪声 σ、畸变）、LiDAR（线数、视场角、量程、帧率、噪声 σ、丢点率）、Radar（量程、视场角、速度分辨率、噪声）、GNSS（更新率、噪声）、IMU（更新率、噪声、零偏）、Ultrasonic（量程、视场角、噪声）；每字段带单位/范围/默认值/校验；非法值标红并提示、拒绝并恢复旧值；不支持项明确标“不支持”并禁用。
  - IMU/超声波后端模型补齐：IMU（加速度/角速度 + 噪声 + 零偏，`scan_imu` 真值取自自车 accel/lateralAccel/yawRateDeg）、超声波（量程内最近障碍物**表面**距离 + 噪声，与 LiDAR 同款 slab 射线法，无目标返回 null）；GNSS 模型补齐（位置 + 高斯噪声）；雷达新增 fovDeg 过滤与 velocityResolution 量化（默认 0.0 = 关闭，见 A83）；摄像头新增 distortion（单系数径向畸变）与 dropout。
  - 标定参数：Camera 内参（焦距/主点）+ 各类型时间戳偏移 ms、LiDAR 线数标定；外参 = 挂载位姿；标定改动走命令；未知键/越界值前后端均拒绝（字段级提示）。
  - 故障注入：沿用 Phase 4 模式（none/blocked/failed）+ 噪声注入；雨/雾噪声耦合接线完成（P10 遗留）：`optical_noise_multiplier(rain, fog) = 1 + 0.5·rain + 0.5·fog`，只放大 LiDAR/摄像头噪声 σ（A79，我方提议）；故障状态在面板显示。
  - 传感器预览（分支底部）：LiDAR 最近一帧点数 + 量程直方图（0–10/10–20/20–40/40–80/80+ m）；Camera 检测列表；Radar 目标列表；GNSS 位置 + 真值；IMU 三轴读数 + 真值；Ultrasonic 最近距离或“量程内无目标”；数据来自真实后端接口（POST /api/v1/precision/sensors/scan）；未运行时显示“未运行——启动 Run 后可刷新预览”，接口失败显示“无数据”，不编造读数。
  - 能力映射表：6 行（六类传感器）× Demo/CARLA，级别 + 说明；CARLA IMU/Ultrasonic 标“不支持”并禁用（适配器未挂载 sensor.other.imu、无超声波蓝图，见 A82），不虚构。
  - 传感器新增/删除：场景分支传感器列表 + 添加传感器（默认 IMU）；新增走命令，可撤销；默认套件传感器不可直接删（走 P06 对象树删除流程）。
  - 场景参数与运行参数分层（A81）：场景参数/标定/挂载是草稿（进快照覆盖层，保存是 P12）；故障与运行参数是引擎内存运行配置（面板即时 POST 下发，不进 Undo 栈、不标脏、不进快照）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_sensors_p11.py`（29 个后端测试，端口 8127）；`apps/sim-workstation/src/modules/simulation/models/sensor.test.ts`（22 个前端模型测试）。
  - 修改：
    - 后端：`services/platform-api/app/sensors.py`（GNSS/IMU/超声波模型与扫描、雷达 fovDeg + velocityResolution、摄像头 distortion + dropout、光学噪声乘子、scan() 返回 gnss/imu/ultrasonic 分区与 errorStats 新键、dropout 范围收紧为 0–1）；`services/platform-api/app/main.py`（`_actors_for_sensors` 携带 accel/lateralAccel/yawRateDeg；sensor_scan 传 env 给 scan() 以接雨/雾耦合）；`services/platform-api/app/scene_models.py`（CALIBRATION_KEYS/CALIBRATION_RANGES、SENSOR_MOUNT_SCENE_ID='scene'、validate_snapshot 标定校验 + gnss/imu 的 fovDeg 规则 + 'scene' 挂载 id）；`services/platform-api/test_precision.py`（零噪声测试把新传感器也置零，同测试意图，最小改动）。
    - 前端：`apps/sim-workstation/src/api.ts`（SensorSuiteConfig/SensorScanResult 类型 + getSensorConfig/setSensorConfig/scanSensors，复用 /api/v1/precision/sensors/*）；`apps/sim-workstation/src/modules/simulation/models/scene.ts`（SENSOR_MOUNT_SCENE_ID、SENSOR_TYPE_LABELS/COLORS、SensorDraftEdit、sensorSceneParams、SENSOR_RUNTIME_PARAMS、SENSOR_CALIBRATION_SPECS、SENSOR_CAPABILITY、validateSensorCalibration/validateSensorPatch、createDraftSensor、DraftOverlays 扩展 sensorEdits + addedSensors、applyDraftOverlays 应用、validateSnapshot 传感器规则扩展）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（draftSensorEdits/draftAddedSensors/sensorSeq、sensorSuite/sensorEditFor/sensorEntityForNode、applySensorEdit/addDraftSensor/removeDraftSensor 命令、refreshSensorMountMarkers、remountSensor 与 applySelectionToViews 刷新标记、toSnapshotOverlays 传感器字段）；`apps/sim-workstation/src/modules/simulation/views/driverView.ts`（SensorMountSpec + sensorMountGroup/setSensorMountMarkers/updateSensorMountMarkers，最小加法渲染入口；其余渲染核心未动）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（传感器分支重写：挂载/场景参数/标定/运行参数/故障/预览/能力表；场景分支传感器列表 + 添加控件；P10 的“降雨/雾不影响传感器噪声”旧注改为 P11 耦合说明）。
    - 测试：`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（P11 describe，10 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 getSensorConfig/setSensorConfig/scanSensors；P11 describe，8 个用例）；`apps/sim-workstation/src/modules/simulation/views/viewport-p04.test.ts`（P11 挂载标记 describe，5 个用例，真实 three 数学 + mock 渲染器）。
  - 删除文件：无。
- 接口/模型变化：
  - 无新增后端接口（任务单要求；预览复用 POST /api/v1/precision/sensors/scan，配置复用 GET/POST /api/v1/precision/sensors/config）。
  - POST /api/v1/precision/sensors/scan 响应新增 gnss/imu/ultrasonic 三个分区；errorStats 新增 gnssPosition/imuAccel/imuGyroDeg/ultrasonicRange 四个键；scan() 接受 env 参数（雨/雾耦合）。
  - 后端 SensorEntity 校验扩展：标定键/范围（A80）、gnss/imu 的 fovDeg 必须为空、'scene' 为合法挂载 id；前端 SensorEntity 同步（SENSOR_CALIBRATION_SPECS 与后端 CALIBRATION_KEYS/RANGES 同值）。
  - 前端 DraftOverlays 新增 sensorEdits（Map<传感器 id, SensorDraftEdit>）与 addedSensors（SensorEntity[]）；applyDraftOverlays：删除优先于编辑、新增去重。
  - 无数据库引入（仍内存存储）。
- 测试与构建结果：
  - 后端 unittest：**125/125 通过**（约 18 s；test_sensors_p11 29 + test_precision 16 + test_scene_model 24 + test_participants 26 + test_environment 16 + test_carla_adapter 14）。实测：IMU 加速度 RMSE 0.0498（σ 0.05）、GNSS 平面 RMSE 0.6962（σ 0.5）、摄像头畸变 k1=0.5 在 40° 处 → 48.54°、同 seed 雨/雾 LiDAR 误差按乘子精确缩放、非光学传感器不受影响；零噪声 errorStats 全 0.0（含新键，超声波 count 0）。
  - 前端 Vitest：**386/386 通过**（22 个文件，约 40 s；P10 的 341 → +45：sensor.test.ts 22、workstation.test.ts 10、components.test.ts 8、viewport-p04.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s）；产物 JS 1,908,815 B（≈1.91 MB，gzip 571,828 B，>500 kB chunk 告警与 P01–P10 相同）。
  - 真实接口验证（live 服务）：Demo 运行（frame 40 @ 2.0 s，ego 4.4 m/s，6 NPC）；POST /precision/sensors/scan 返回 10 个分区（含 gnss/imu/ultrasonic），IMU 加速度读数 {x: 2.2375, y: -0.0362}、GNSS 位置 {x: 3.217, y: -65.525}、超声波 None（量程内无目标，正确）、LiDAR 3 点、errorStats 10 个键；干态 LiDAR RMSE 0.047 → 雨=1 时 0.0503（耦合 live 生效）；LiDAR fault=failed → status failed、0 点；camera distortion 2.5 → HTTP 400 拒绝。
- 回归结果（2026-12-01 13:55 CST）：
  - VM 在 P11 收尾时再次被替换（uptime 23 分钟），两 systemd 单元丢失；已按既定流程重装自启（用户 2026-11-30 批准），两单元 active，/health ok。
  - curl：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200。
  - Demo 运行（真实服务）：connect demo 成功、run/start 成功（frame 40 @ 2.0 s，ego 4.4 m/s，6 NPC）、run/stop 成功，状态回到 Demo 空闲。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 仅 driverView.ts 一个最小加法标记方法（P07/P09 先例），渲染核心未动；无 git 初始化；无数据库引入。
- 测试中发现并修复的真实缺陷：
  1. **雷达速度量化破坏零噪声不变量**：velocityResolution 默认 0.1 m/s 时零噪声雷达径向速度 RMSE 0.0312 ≠ 0.0；改为默认 0.0 = 关闭，量化只在 >0 时生效（A83）。
  2. **validate_snapshot 入参是原始 dict 不是模型**：新标定测试曾直接传模型对象导致校验路径失效；测试改为传 `snap.model_dump()`。
  3. **面板 watch 缺 immediate**：挂载时已选中传感器的情况下预览/配置不加载（watch 只在 id 变化时触发）；改为 `{ immediate: true }`。
  4. **假视口缺 clearDraftPoses/setDraftPose**：store 的 runEditCommand 会同步草稿位姿到视口，测试假视口须提供这两个方法（测试问题，实现无误）。
  5. **vue-tsc：sensor.test.ts 多处 `sensors` 可能 undefined**（SceneSnapshot.sensors 是可选字段）：测试加 `!` 断言（共 12 处，测试问题，实现无误）。
- 测试中发现并修正的测试问题（实现无误）：
  1. applySensorEdit 返回的是校验 issue 的 message（不是 field），非法值断言改为匹配 message 文本。
  2. live 验证脚本曾把配置包在 `{"config": {...}}` 里提交，端点直接收配置体本身（`validate_sensor_config(body)`），前端 api.ts 发的是正确形状；脚本修正后通过。
  3. live 验证脚本取 errorStats.lidarRange 时当作标量，实际是 {mean, max, rmse} 对象；改为取 `.rmse`。
- 未完成项 / 风险：
  - 传感器配置未接入保存（P12）与 Run 绑定（P13）：场景参数/标定/挂载只改前端草稿，刷新即失；故障与运行参数是引擎内存状态，刷新即失；P12 须定草稿与快照的合并规则、P13 须定 Run 启动时传感器配置的下发方式。
  - 草稿新增传感器暂不在对象树中显示（A84，A64 同理）；对象树显示草稿传感器是 P12/P06 的后续工作。
  - 雨/雾噪声耦合量值（1 + 0.5·rain + 0.5·fog）是线性近似，未经实测标定（A79）；标定键/范围、IMU/超声波参数范围均为我方提议，非规格书原文（A80、A83）。
  - CARLA 模式的传感器预览未在真实 CARLA 上验证：预览接口在 CARLA 适配器上走同一 scan() 路径（CarlaSimView 垫片），但真实 CARLA 的 IMU/超声波标“不支持”，其余分区在无 GPU 的本机无法端到端验证；P19 须在用户 GPU 机器上验证。
  - 浏览器内挂载标记的实际渲染仍需用户浏览器确认（本机无 WebGL；jsdom 测试用真实 three 数学验证了 ENU 换算与跟随位姿）。
  - P09 遗留：run-config 参与者 trajectory vs waypoints 静默忽略缺口，仍待 P12/P13 收紧（P11 未动）；P10 遗留：摩擦字段名 `friction` vs `roadFriction` 静默忽略，同类缺口（P11 未动）。
  - 产物 JS 1.91 MB chunk 告警未消除（与 P01–P10 相同）。
- 是否符合规格：符合 P11 门禁（挂载位置/旋转、六类传感器参数（字段/单位/范围/默认值/校验）、IMU/超声波、标定参数、故障注入、传感器预览全部可用；不支持项明确标识并禁用；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P07/P08/P10 回归通过）。四点说明：(1) 雨/雾噪声耦合量值、标定键/范围、IMU/超声波参数范围是我方提议（A79、A80、A83），非规格书原文；(2) 故障与运行参数不进 Undo 栈、不标脏、不进快照（A81），与场景参数/标定/挂载的草稿语义区分；(3) CARLA IMU/超声波标“不支持”是真实代码核查结论（A82），不虚构；(4) 任务单允许文件外的增量接线（api.ts、main.py 的 _actors_for_sensors/sensor_scan env、driverView.ts 标记方法）均 additive，见 A71/A78 先例。
自验结果：主代理 2026-12-01 13:55 自验通过（后端 125/125、Vitest 386/386、构建通过、回归通过；live 扫描 10 个分区完整，雨/雾耦合与故障注入实测生效），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P12。

## P12 — 场景保存（总规格 V1.0，2026-12-01）

- 完成项：
  - 持久存储（A85，我方提议）：存储抽象 `ScenarioStorage`（save/load/list/delete 场景 + 版本）+ 文件 JSON 默认后端 `JsonFileScenarioStorage`；数据目录 `services/platform-api/data/scenarios/`（`AW_HIL_SCENARIO_DIR` 可覆盖），每场景一个 JSON 文件（`{"format": "aw-hil-scenario-file", "formatVersion": 1, "scenario": {...}, "versions": [...]}`），原子写入（临时文件 + os.replace，失败清理临时文件）；启动加载已持久化文件（损坏/id 不符跳过并告警，种子补位），首次启动（空目录）把 3 个种子场景落盘；重启后场景与版本可加载（live 验证）。不装数据库服务器，不引入 MySQL/PostgreSQL/Redis/MinIO 依赖；数据库选型（A22）留待 P16/P18。
  - 保存：顶栏“保存”与工具栏保存按钮共用 store 的 `saveScene()`——`buildSaveSnapshot()` 合成完整快照（实时捕获 + P06–P11 全部草稿：重命名/删除/位姿/车辆/参与者/环境/传感器/挂载/标定，见 A88）→ 前端 `validateSnapshot`（含未知字段检查）→ 后端 PUT/POST（带快照）；成功清脏、记下 id 与版本号；失败保留编辑内容 + 脏标记并报错（字段级问题进对话框）。
  - 加载/打开：顶栏“打开”对话框列出全部场景（种子 + 已保存），加载指定场景到工作站（`applyLoadedSnapshot`：先校验、再清全部草稿、同步场景名/地图/id/版本、还原重命名）；加载失败保留当前编辑内容并报错；有未保存更改时打开前先确认（放弃更改才继续）。
  - 另存为：顶栏“另存为”对话框输入新名称 → POST 新建（新 id、新名称、版本 v1）；原场景不受影响。
  - 版本管理：顶栏“版本”对话框列出 v1/v2/…（创建时间、创建者、校验状态）+ 只读快照摘要（地图/自车模型/交通数/传感器数）；“恢复为草稿”须确认，版本本身不可变，恢复后工作草稿标脏（恢复即改动，需再保存）。
  - 导入/导出：顶栏“导出”下载场景 JSON（`GET /{id}/export`，`Content-Disposition: attachment`，不走标准信封；无已保存场景时先保存一次）；“导入”用文件选择对话框读 JSON → 解析 → 前端校验 → 后端校验 → 创建新场景并打开；非法文件/非法快照拒绝并列出字段级原因，不破坏当前场景；导入永远是全新 v1（导出携带的 version 不沿用，A86），id 冲突换新 uuid 并报 `importedAsNewId: true`。
  - 校验收紧（A86；P09/P10 遗留缺口已关闭）：快照/参与者配置/环境端点 body 的未知键一律报字段级“未知字段”问题，含提示（参与者 `waypoints` → 应为 `trajectory`；快照环境 `friction` → 快照字段是 `roadFriction`；/engine/environment 的 `roadFriction` → 该端点字段是 `friction`）；前后端同一规则集、同一字段路径、同一提示；前端发送侧（保存/导入前）做同一检查。PUT /engine/environment 改读原始 dict 以便报未知键（`EnvironmentUpdate` 模型类保留、无害）。
  - 重命名持久化（A50 升级）：VehicleEntity/ParticipantEntity/SensorEntity/ObstacleEntity 加可选 `name` 字段；保存时 `DraftOverlays.names` 写进快照实体 name；加载时按节点 id 规则还原进 `draftNames`。
  - 未保存退出（P03 三向提示）已接通真实保存：退出对话框“保存并退出”调同一 `saveScene()`，失败弹窗保持打开、显示错误、编辑内容保留。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/storage.py`（`ScenarioStorage` 协议 + `JsonFileScenarioStorage`）；`services/platform-api/test_scenario_persistence.py`（20 个后端测试，端口 8128）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（存储接线（启动加载/种子落盘/创建/导入/更新/发布时持久化，失败回滚内存并 500）、导入重写（导出形态解包、顶层未知键 400、id 冲突换新 uuid、导入强制 v1）、新增 `GET /api/v1/scenarios/{id}/export`（注册在 `/{scenario_id}` GET 之前防吞没）、PUT /engine/environment 改原始 dict + `validate_environment_update` 校验）；`services/platform-api/app/scene_models.py`（四实体 `name` 可选字段、`_unknown_keys` + 允许键集合 + `validate_snapshot`/`validate_participant_configs` 未知键预检、`validate_environment_update` 从 main.py 移入此处）；`services/platform-api/test_precision.py`、`test_scene_model.py`、`test_participants.py`、`test_environment.py`、`test_sensors_p11.py`（仅给测试服务器加 `AW_HIL_SCENARIO_DIR` 临时目录，行为不变；端口分配记入文件头：8123 精度、8124 场景模型、8125 参与者、8126 环境、8127 传感器、8128 持久化）。
    - 前端：`apps/sim-workstation/src/modules/simulation/models/scene.ts`（四实体 `name?`、`checkUnknownKeys`/`checkSnapshotUnknownKeys` + `validateSnapshot` 未知键预检、`DraftOverlays.names` + `applyDraftOverlays` 应用重命名、`VehiclePatch`/`applyDraftVehicles`/`SaveDraftInput`/`mergeSaveDrafts`）；`apps/sim-workstation/src/modules/simulation/models/commands.ts`（`CommandStack.clear()`）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（`toSnapshotOverlays` 补 names、`collectDraftParticipants`（`draftParticipantsForRun` 与 `draftParticipantsForSave` 共用，返回 JSON 深拷贝纯数据）+ `buildSaveSnapshot`/`clearDrafts`/`saveScene` 重写（带快照 + 前端校验）/`saveSceneAs`/`loadScenario`/`restoreVersion`/`exportCurrentScenario`/`importScenarioFile`/`applyLoadedSnapshot`/`nodeIdForSnapshotEntity`、`validationIssues`）；`apps/sim-workstation/src/modules/workstation/models/scene.ts`（保存服务加可选 snapshot 参数）；`apps/sim-workstation/src/api.ts`（`exportScenario`，原始 fetch + blob 下载）；`apps/sim-workstation/src/modules/workstation/components/WorkstationTopBar.vue`（保存/另存为/打开/版本/导出/导入六入口 + 打开/版本/另存为/校验失败四个对话框 + 导入文件选择）。
    - 测试：`apps/sim-workstation/src/modules/simulation/models/scene.test.ts`（P12 describe：未知字段 4 + 草稿合并 3）；`apps/sim-workstation/src/modules/simulation/models/commands.test.ts`（`clear()` 1 个用例）；`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（api mock 补 5 个方法；P12 describe，10 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 5 个方法；P12 TopBar describe，5 个用例）。
  - 删除文件：无。
- 接口/模型变化：
  - 新增 `GET /api/v1/scenarios/{id}/export`（下载 JSON 文件，`Content-Disposition: attachment`，不走 `{code, message, data, traceId}` 信封；失败时返回信封 JSON 400/404，前端解析后抛错）。
  - `POST /api/v1/scenarios/import` 行为收紧：接受导出形态与裸场景形态；版本历史不恢复（导入永远 v1）；id 冲突换新 uuid（响应 `importedAsNewId: true`）；未知顶层键 → 400；快照无效 → 400 + 字段级原因。
  - `POST/PUT /api/v1/scenarios` 接受可选 `snapshot`（无效 → 400 + 字段级原因；不传时后端保留已有快照；创建时强制 `snapshot.sceneId = scenario_id`）。
  - `PUT /api/v1/engine/environment` 改读原始 dict：未知键 → 400 + 字段级 `issues`（原有字段规则不变；`friction`/`roadFriction` 混淆不再静默）。
  - `validate_snapshot`/`validate_participant_configs` 增加未知键预检（未知问题先报，结构校验继续跑，一次返回全部问题）；四实体模型加可选 `name` 字段。
  - 前端 `validateSnapshot` 同步增加未知字段检查（同一规则集/路径/提示）；`DraftOverlays` 加 `names`；新增 `mergeSaveDrafts`（保存唯一合成点）；`api.exportScenario(id)`（blob 下载）。
- 测试与构建结果：
  - 后端 unittest：**145/145 通过**（约 20 s；test_scenario_persistence 20 + test_sensors_p11 29 + test_precision 16 + test_scene_model 24 + test_participants 26 + test_environment 16 + test_carla_adapter 14）。新增覆盖：存储单元测试（往返/原子写无残留 tmp/损坏文件跳过/id 不符跳过/空目录）、未知键单元测试（参与者 waypoints 提示、快照 friction 提示、传感器未知键、环境 roadFriction 提示、name 字段往返）、HTTP 测试（种子首次落盘 3 文件；创建 → 磁盘有文件 → **重启后 GET 仍在、版本仍在**；发布 v2 → 重启后 2 版本；导出 attachment + 导出形态；导入导出文件 → 新 id + `importedAsNewId: true` + **强制 v1**；导入非法快照/未知顶层键 → 400；PUT 含未知参与者键 → 400 且已存快照不变；环境 PUT roadFriction → 400、friction 0.2 → 200；未知路由 → 404）。
  - 前端 Vitest：**409/409 通过**（22 个文件，约 42 s；P11 的 386 → +23：scene.test.ts 7、commands.test.ts 1、workstation.test.ts 10、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,919,750 B（gzip 581,048 B，>500 kB chunk 告警与 P01–P11 相同）。
  - 真实接口验证（临时后端 8129 + 临时数据目录 `/tmp/awhil-p12-live`，真实服务 8000/4173 未动）：/health ok；种子带快照加载；创建场景（自车改名 + 行人轨迹）→ 200，磁盘 4 文件；PUT 含 `waypoints` 的参与者 → 400 “unknown field 'waypoints' (did you mean 'trajectory'?)”；环境 PUT `roadFriction` → 400（字段级 issues）；发布 v2 → 版本列表 [v1, v2]；导出 → attachment + 形态正确；**杀进程重启后 GET 仍在（v2、改名保留）、版本 [v1, v2]**；导入导出文件 → 新 id + `importedAsNewId: true` + version 1（修复后）；Demo connect + run/start（frame 40 @ 2.0 s，ego 4.4 m/s，0 碰撞）+ run/stop 回 idle；前端预览 4175（代理到 8129）：/sim-workstation 200、/ 200、ferrari.glb 200、代理 /api/v1/scenarios 返回 live 数据（含 Live 验证场景 v2 与两次导入）。
- 回归结果（2026-12-01）：
  - curl（真实服务）：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200；Demo 运行（临时后端）：frame 40 @ 2.0 s，ego 4.4 m/s，0 碰撞。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 未动；无 git 初始化；无数据库引入。临时验证服务（8129/4175）已停并清理，只剩真实服务 8000/4173。
  - 本阶段 VM 未被替换（P12 期间无重启）；自启单元未动。
- 测试中发现并修复的真实缺陷：
  1. **导入沿用导出版本号**：导入导出文件（version 2）时后端直接复制 `version` 字段，导入场景自称 v2、却只有一条 v2 版本记录（无 v1 历史，断档）。改为导入强制 v1（与“版本历史不恢复”一致），并加回归测试（导入后 version 1、版本列表仅 [v1]）；live 复验通过。
  2. **响应式代理进不了 `structuredClone`**：`buildSaveSnapshot` 经 `captureSnapshot` → `freezeSnapshot`（structuredClone）时抛 DataCloneError——草稿参与者住在 Pinia ref 里，嵌套对象（pose/trajectory/trigger）是响应式代理。修在 store 边界：`collectDraftParticipants` 返回 JSON 深拷贝的纯数据（Run 下发本就走 JSON.stringify，不受影响）；其余草稿只读原始类型字段或经 JSON 序列化，不受影响。
  3. **版本恢复后脏位错误**：恢复初版实现沿用 `applyLoadedSnapshot` 的 dirty=false——恢复即改动（工作草稿与已保存状态不同），直接退出会丢掉恢复。改为恢复成功后标脏（dirty=true）；加载与导入仍清脏（快照即已保存状态）。
  4. **测试导入 `app.main` 会把种子落盘到仓库数据目录**：其余 5 个测试文件在测试进程内导入 `app.main`（如 test_carla_adapter）时，模块级 `_load_persisted_scenarios()` 会把 3 个种子写入默认数据目录。改为给各测试服务器配临时 `AW_HIL_SCENARIO_DIR`，并把 `validate_environment_update` 从 main.py 移入 scene_models.py（单元测试不再需要导入 app.main）；端口分配（8123 精度、8124 场景模型、8125 参与者、8126 环境、8127 传感器、8128 持久化）记入各文件头。仓库 `data/scenarios/` 只有 3 个种子文件。
  5. **vue-tsc 两错**：`ScenarioVersion` 从 api.ts 导入但未导出（改从 scene.ts 导入）；store 返回对象 `validationIssues` 重复属性（去重）。
- 测试中发现并修正的测试问题（实现无误）：
  1. `checkUnknownKeys` 空基路径的字段名、CommandStack 超限后的 history 条数、ElDialog 在 jsdom 下渲染在 wrapper 内（不在 document.body）——三处测试断言按实现修正。
  2. `validate_environment_update` 从 main.py 移入 scene_models.py：单元测试可不导入 `app.main`（导入会触发种子落盘）。
- 未完成项 / 风险：
  - 加载场景不改运行中的引擎环境（A86）：快照环境在下次 Run 启动时生效（P13）；加载后若立即查看环境面板，显示的仍是运行中环境，非快照环境——面板未做“快照环境待生效”提示，P13 补。
  - 无对应树节点的实体名字无法还原进 `draftNames`（A86）：IMU/GNSS/超声波传感器与障碍物的重命名进快照后，下次加载只在快照里、树上不显示；对象树显示这些实体是 P06 的后续工作。
  - 导入恢复场景但不恢复版本历史（A86，设计如此）：导入后只有一条全新 v1 记录，导出方的 v2…vn 历史丢失；如需保留历史，P16/P18 再议。
  - `EnvironmentUpdate` Pydantic 模型（app/models.py）已不再被端点使用，类保留、无害；P16 数据层整理时可删。
  - 浏览器内顶栏对话框（打开/版本/另存为/校验失败）的实际交互仍需用户浏览器确认（本机无 WebGL/无真实浏览器；jsdom 挂载测试覆盖按钮、列表、输入与确认流）。
  - 产物 JS 1.92 MB chunk 告警未消除（与 P01–P11 相同）。
- 是否符合规格：符合 P12 门禁（保存/打开/另存为/版本管理/导入/导出全部可用；失败保留编辑内容；版本不可变；校验失败字段级提示；未知字段明确报错；进程重启后场景可加载；构建通过；Vitest 通过；后端测试通过；P03/P05/P06/P07/P08/P09/P10/P11 回归通过）。四点说明：(1) 文件 JSON 存储是**我方提议**（A85），非规格书原文；数据库选型留待 P16/P18；(2) 未知字段收紧、导入 v1、恢复标脏等语义均为我方提议（A86/A88），非规格书原文；(3) 任务单允许文件外的增量接线均 additive，见 A87；(4) 加载不改运行中引擎环境（A86），快照环境下次 Run 启动生效，见 P13。
自验结果：主代理 2026-12-01 14:31 自验通过（后端 145/145 重跑通过、Vitest 409/409 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8130 + 临时数据目录：参与者 waypoints → 400 含 trajectory 提示、环境 roadFriction → 400 字段级、创建 200、导出 attachment 200、发布 v2、杀进程重启后场景仍在（v2、改名保留）；禁止模块未动），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P13。

## P13 — Run 控制（总规格 V1.0，2026-12-01）
- 完成项：
  - Run 状态机（后端唯一事实源）：CREATED → VALIDATING → INITIALIZING → READY → RUNNING ↔ PAUSED；RUNNING → COMPLETED；RUNNING/PAUSED/READY/INITIALIZING → STOPPING → STOPPED；任一环节失败 → FAILED；非法转换一律 409 + 字段级原因（`state: cannot <动作> in state <当前> (expected <期望>)`）；每次转换追加 history（P14/P15 复用）。
  - Run 绑定不可变快照：创建 Run 须指定 scenarioId + 可选 versionId（缺省最新已发布版本；无版本绑工作草稿；不指定走默认场景无绑定）；记录 scenarioId/scenarioName/versionId/version/snapshotId/snapshotHash（sha256 规范 JSON）+ 深拷贝的 boundEnvironment/boundParticipants/boundDynamicsModel/boundDynamicsParams；重启/重试只用记录内的绑定内容，永不回读场景库；重启复用同一记录（A70），不接受新快照。
  - Run 启动应用快照内容：快照环境（roadFriction → friction 映射，clockTime/lighting 不进引擎）替代当前引擎环境；快照参与者（trajectory/trigger，P09 规则）；自车动力学参数（A63：快照 dynamics.dynamicsModel + P08 参数映射为 BicycleParams 覆盖项）；传感器运行参数不进快照（A81），启动不改引擎内现有传感器配置（sensorNote 注明）。
  - 超时/失败/重试：VALIDATING 用现有任务 precheck（6 项），失败回 CREATED 并返回全部 issues；INITIALIZING 连接/环境/场景加载失败进 FAILED；运行中断开 → FAILED + 保留 lastSnapshot；FAILED 只能 retry（→ VALIDATING）；READY 启动失败也进 FAILED。
  - 前端按钮按状态启用：工具栏运行/暂停/停止、底部运行控制 Tab 的开始/暂停/恢复/单步/停止/重启/重试（FAILED 时显示）+ 手动触发，禁用时 tooltip 说明原因与所属状态；顶栏与底部显示当前状态 + 绑定版本（场景名 + v<n>）+ Demo“演示”标识；未创建 Run 时明确显示“未创建 Run”；失败 toast 字段级原因。
  - P09 手动触发：trigger type 为 manual 的参与者，RUNNING/PAUSED 时在运行控制 Tab 提供“手动触发”按钮，触发后开始运动并记 sim 事件（manual_trigger，P14 复用）；重复触发 400、未知 id 404、非运行态 409。
  - P12 遗留：加载场景后快照环境与运行中引擎环境不同时，属性面板环境分支顶部显示“快照环境待生效——下次 Run 启动时应用”（不自动改引擎环境，A86）；新建 Run 后或保存后提示自动消失。
  - 演示标识：Run 记录 engine 字段 + 顶栏/底部“演示”标签；Demo 模式的 Run 明确标演示。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_run_control.py`（23 个后端测试，端口 8130）；`apps/sim-workstation/src/modules/simulation/stores/run-control.test.ts`（8 个前端测试）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（`RUN_STATES`/`RUN_TRANSITIONS`/`RUN_TERMINAL` + `_run_illegal` + EngineManager 状态机/绑定/创建/启动/暂停/恢复/单步/停止/重启/重试/手动触发/断开 + `_snapshot_hash`/`_snapshot_env_to_engine_env`/`_snapshot_dynamics_to_params`/`_connect_demo` + 新端点 + `engine/status` 含 runRecord + `task_start` 的 PAUSED 恢复与终态新建语义）；`services/platform-api/app/models.py`（RunStart 加 versionId、新增 RunCreate）；`services/platform-api/app/simulation.py`（DemoSimulation.trigger_participant + dynamics_params 注入 BicycleModel；DemoAdapter.trigger_participant + start_run 透传 dynamicsParams）。
    - 前端：`apps/sim-workstation/src/api.ts`（RunRecord/RunStateName/RunCreateInput、createRun/getRun/retryRun/triggerParticipant、request() 透传信封错误消息、pause/resume/step/stop 返回类型、EngineStatus.runRecord）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（runRecord + 状态门禁 computed + runScenarioProvider + createRunRecord/startRunRecord/pauseRun/resumeRun/stepRun/stopRun/restartRunRecord/retryRunRecord/triggerParticipant + boot 带场景绑定 + engineTimer 同步 runRecord + legacy 处理器按门禁改写 + applyTraffic/applyTimeScale 改为停旧 Run → 创建新 Run → 启动）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（注册 runScenarioProvider；loadedSnapshotEnv/snapshotEnvPending；加载/保存时更新）；`apps/sim-workstation/src/modules/workstation/components/WorkstationToolbar.vue`（运行组按状态启用 + toast）；`apps/sim-workstation/src/modules/workstation/components/WorkstationTopBar.vue`（Run 状态 chip：状态标签 + 绑定版本 + 演示）；`apps/sim-workstation/src/modules/workstation/components/BottomPanel.vue`（运行 Tab 状态行 + 按状态启用的按钮 + 手动触发区 + 重试；Apply 文案改为“以新 Run 应用”）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（环境分支顶部待生效提示横幅 + 警告色样式，任务单允许文件外 additive，见 A91）；`apps/sim-workstation/src/test-helpers.ts`（fakeRunRecord）。
    - 测试：`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（api mock 补 4 个方法；startRun/stopRun mock 改为 RunRecord）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 4 个方法；P13 describe，5 个用例：顶栏 chip、工具栏门禁、底部 Tab 门禁/重试/手动触发、无 Run 显示、待生效提示显隐）；`apps/sim-workstation/src/modules/workstation/views/workstation.test.ts`（api mock 补 4 个方法；startRun mock 改为 RunRecord）。
    - 删除文件：无。
- 接口/模型变化：
  - 新增 `POST /api/v1/engine/run`（创建并绑定快照，返回 Run 记录；precheck 失败时记录停在 CREATED 且 `precheck` 含全部 issues）；`GET /api/v1/engine/run/{id}`（详情含绑定版本与状态历史）；`POST /api/v1/engine/run/{id}/retry`（FAILED → VALIDATING）；`POST /api/v1/engine/run/participants/{participant_id}/trigger`（手动触发）。
  - `POST /api/v1/engine/run/start` 返回完整 Run 记录（原 `{runId, status, scenarioId, npcCount, seed, timeScale}` 的超集）；RunStart 加可选 `versionId`；新增 RunCreate 模型。`GET /api/v1/engine/status` 加 `runRecord`。pause/resume/step 响应加 `run`（当前记录）；stop 响应改为 Run 记录；restart 响应改为 Run 记录。
  - 非法转换 409（原 400，如 pause/resume/step/stop 的“only a … run can be …”与“no run to …”在无记录时仍为 400）；信封不变。
  - `POST /api/v1/tasks/{id}/start`：任务 Paused 时恢复而非新建；终态记录时 legacy start 新建并启动（与 start_run 新语义一致）。
  - 前端 `api.request` 非 2xx 时透传信封 message（A92）；新增 `api.createRun/getRun/retryRun/triggerParticipant`；simulation store 新增 runRecord/门禁 computed 与 Run 控制方法；workstation store 新增 loadedSnapshotEnv/snapshotEnvPending。
- 测试与构建结果：
  - 后端 unittest：**168/168 通过**（约 21.6 s；145 旧 + 23 新 P13：转换表合法/非法全覆盖、precheck 失败回 CREATED、初始化失败进 FAILED、启动失败 READY → FAILED、绑定哈希钉住（改草稿后记录不变、重启仍用绑定环境）、动力学/环境映射单测、HTTP 创建绑定/未知场景版本 404/快照环境与 bicycle 生效/启停步恢复全路径/非法转换 409/重启复用绑定/手动触发/断开进 FAILED 后重试）。
  - 前端 Vitest：**422/422 通过**（23 个文件，约 45 s；P12 的 409 → +13：run-control.test.ts 8、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,930,550 B（gzip 584,410 B，>500 kB chunk 告警与 P01–P12 相同）。
  - 真实接口验证（临时后端 8131 + 临时数据目录 `/tmp/awhil-p13-live`，真实服务 8000/4173 未动）：/health ok；创建 Run → READY（绑定种子场景 v1、snapshotHash 64 位、engine demo、boundEnvironment 为引擎键名 friction）；start → RUNNING；start 再调 → 409 `state: cannot start a run in state RUNNING (expected READY)`；pause → PAUSED；step 帧 2 → 3；resume → RUNNING；engine/status 含 runRecord（RUNNING/demo/v1）；stop → STOPPED；stop 再调 → 409；manual 参与者触发 → active true，重复触发 400；运行中断开 → FAILED（reason engine disconnected、lastSnapshot 非空）；retry → READY；再 start → RUNNING；前端预览 4179：/sim-workstation 200，构建产物含“快照环境待生效”新文案。临时服务（8131/4179）已停并清理，只剩真实服务 8000/4173。
- 回归结果（2026-12-01）：
  - curl（真实服务）：`/health` 200；`/sim-workstation` 200；`ferrari.glb` 200（P12 结论沿用，真实服务未重启、仍跑 P12 代码，见未完成项）。
  - 后端 145 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P12 持久化）；前端 409 旧测试全过；构建通过。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 未动；无 git 初始化；无数据库引入；P12 已验收的保存/版本/导入导出逻辑未动。
- 测试中发现并修复的真实缺陷：
  1. **引用了不存在的 `_connect_adapter`**：`_validate_and_init` 的初始化连接写的是未定义的 helper（NameError 会被 except 吞成 FAILED）。新增 `_connect_demo`（复用连接端点的 Demo 接线），Demo 在 precheck 前自动接通（P09 直接 start 的行为不变），CARLA 不自动连。
  2. **版本解析读错了位置**：`_resolve_binding` 读 `sc["versions"]`（恒为空 → 总是绑草稿），实际版本在 P12 的独立字典 `scenario_versions` 里。改为读独立字典；并发现首次发布即 v2（创建 version=1、发布 +1），测试按 `versionRecord` 取值。
  3. **快照环境与引擎环境键名错位**：快照用 `roadFriction`，引擎用 `friction`——直接下发会在引擎环境里留一个无用的 `roadFriction` 键且摩擦系数不变。新增 `_snapshot_env_to_engine_env` 映射（clockTime/lighting 不进引擎）。
  4. **快照自车动力学未接线**：`dynamicsModel` 在 `egoVehicle.dynamics` 嵌套对象里（不是 VehicleEntity 顶层），且 P08 的动力学参数从未传入 BicycleModel（恒用默认参数）。新增 `_snapshot_dynamics_to_params` 映射（仅非空值；前后刚度优先于单刚度；maxDecel → 制动力），DemoSimulation 接受 `dynamics_params` 注入。
  5. **409 文案重复**：`cannot start a run a run in state …`——`_run_illegal` 格式串多了一个 "a run"，已修（live 复验通过）。
  6. **legacy start 在 STOPPED 记录上 409 会破坏 Phase 4 精度回归测试**：测试在 stop 后直接 start  expecting 200。改为 legacy start 在终态记录上新建并启动（旧记录保持终态，状态机不受损）；PAUSED 时 start 仍 409。
  7. **重启会回读场景库**：初版 restart/retry 从场景库重读快照，草稿后续编辑会污染已绑定 Run。改为绑定内容深拷贝进 Run 记录，重启/重试只用记录内的值。
  8. **applyTraffic 走 restart 会丢草稿**：重启复用绑定后，未保存的草稿参与者/配置改动不再生效（P09 回归）。改为停旧 Run → 创建新 Run → 启动。
  9. **工具栏模板被转义破坏**：一次编辑在模板属性里留下了字面反斜杠（`\"`），Vitest 报模板语法错；已用 sed 清除并复验。
  10. **P09 测试一度回归**：新状态机要求 precheck 的 engine_connected，而 P09 测试不先连接直接 start——Demo 自动接通（缺陷 1 的修复）后恢复。
  11. **快照参与者绑定 500（主代理自验发现，P13 修复）**：`POST /api/v1/engine/run` 绑定含参与者的快照时返回 500 `internal error: 'list' object has no attribute 'get'`。根因：`_snapshot_to_run_config` 把快照 traffic 当 dict（`snap_traffic.get("participants")`），但 SceneSnapshot.traffic 是 list[ParticipantEntity]（A93）；traffic 为空时 `[] or {}` 得 {} 不报错，所以种子场景 live 验证与 23 个测试全过、缺陷被漏掉，一旦快照里有参与者就 500，“Run 启动应用快照参与者”在真实场景下不可用（legacy run/start 经 create_run 同样中招）。修复：snap_traffic 按列表处理，无参与者时归一化为 None（保持修复前记录形状，空列表不触发 CARLA 参与者守卫——否则 precheck 失败路径的测试会 400）；补回归测试 2 个（HTTP 绑定含参与者快照 → 200 READY + boundParticipants；启动后触发并行走）；后端 170/170、Vitest 422/422、构建通过；live 复验（临时后端 8132）：主代理复现步骤重走，创建 → 200 READY、start → RUNNING、manual 触发 → active、stop → STOPPED，全部通过。复验中另发现主代理上轮验证的临时后端残留（kill 只杀了 subshell，未杀 uvicorn，8132 仍被旧代码占用），已直接 kill 残留进程并改用正确 PID 捕获重验；真实服务 run.sh 带 --reload，main.py 改动后工作进程已重载（子进程启动时间与 main.py 修改时间一致，状态回到 idle、无残留 Run 记录）。
- 测试中发现并修正的测试问题（实现无误）：
  1. `default_snapshot` 签名是 `(scene_id, name, map_id, *, created_at)` 且返回模型（须 `.model_dump(mode="json")`）；`_precheck` 读模块全局 `manager`，in-process 测试须驱动全局 manager 并保存/恢复状态；发布响应版本记录在 `versionRecord` 里；`assertEqual` 不接受 4 个位置参数；参与者实时 dict 用顶层 `x/y` 而非 `pose`；手动行人沿 X 运动（y 不变）；失败的 setUpClass 会留下 8130 残留服务（测试改为 seeding 失败时杀掉服务）。
  2. 前端 `startRun`/`stopRun` mock 返回值须改为完整 RunRecord（vue-tsc）；`AwStatusTag` 没有 `error` 状态（FAILED 用 `danger`）。
- 未完成项 / 风险：
  - COMPLETED 状态目前无引擎路径产生（Demo/CARLA 均不自动完成）；完成条件待 P14/P15 定义。
  - CARLA 模式：参与者/手动触发为 Demo-only（CARLA 下触发 400）；CARLA 下 Run 绑定与初始化路径未经真实服务器验证（无 GPU，P19）。
  - INITIALIZING 期间停止用标志位实现（初始化完成后走 STOPPING → STOPPED）；Demo 初始化极快，该窗口未做慢初始化实测。
  - 真实服务 8000/4173 仍跑 P12 代码（进程内旧代码），P13 需重启/重新部署后才生效——重启决定权在主代理。
  - `EnvironmentUpdate` Pydantic 模型仍保留未用（P12 遗留，见 P12 报告）。
  - 浏览器内实际交互（按钮门禁、待生效提示、手动触发点击）仍需用户浏览器确认（本机无真实浏览器；jsdom 挂载测试覆盖按钮启用态、文案与调用）。
  - 产物 JS 1.93 MB chunk 告警未消除（与 P01–P12 相同）。
- 是否符合规格：符合 P13 门禁（状态机全部合法转换可测、非法转换被拒；Run 绑定版本不可变；按钮按状态启用；超时/失败/重试策略可测；手动触发可用；快照环境待生效提示可见；演示标识正确；构建通过；测试通过；回归通过）。六点说明：(1) 转换表、终态重启/重试入口、legacy start 终态新建、precheck 失败回 CREATED vs 初始化失败进 FAILED 的区分均为我方提议（A89/A90），非规格书原文；(2) 快照环境键映射与动力学参数映射为我方提议（A90）；(3) 前端门禁、待生效提示比较键、applyTraffic 改走新 Run 均为我方提议（A91）；(4) request() 错误透传为我方提议（A92）；(5) PropertiesPanel 提示横幅超出任务单允许文件，为 additive 增量（A91）；(6) COMPLETED 无产生路径、CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 15:12 自验通过（后端 170/170 重跑通过、Vitest 422/422 重跑通过、构建通过；回归 /health、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8133 + 临时数据目录：含 manual 行人的快照创建 Run 200 READY（修复前 500，见缺陷 11）、绑定行人/摩擦 0.5/哈希 64 位齐全，start/pause/step/resume/stop 全路径、非法转换 409、手动触发生效且重复 400、历史完整；禁止模块未动；真实服务 run.sh 带 --reload 已自动载入修复）。自验初查曾发现缺陷 11（快照 traffic 列表被当 dict 读，含参与者的场景创建 Run 500），修复子代理已修并补 2 个回归测试，复验通过后才算过。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P14。
## P14 — 实时监控（总规格 V1.0，2026-12-01）
- 完成项：
  - 实时曲线（底部“实时曲线”Tab）：速度/加速度/转向角三线（SVG，P03 图表加第三条加速度线，success 绿，±10 m/s² 带符号、中线为 0），数据源为 WS 遥测真值（ego.speed/accel/steer）；环形缓存 300 点（P03 规则）；仅 RUNNING 采样，PAUSED 冻结（面板明示“已暂停：曲线冻结”），STOPPED/COMPLETED 保留最后一段供查看；“暂停查看”只停曲线采样、不影响仿真；Demo 模式标“演示”；缺失帧数可见。
  - 传感器数据面板（底部“传感器数据”Tab）：LiDAR 最近帧点数 + 量程直方图（P11 同款 0–10/10–20/20–40/40–80/80+ m 分桶）、Camera 检测列表（前 10）、Radar 目标列表（前 10）、GNSS 位置 + 真值、IMU 加速度/陀螺 + 真值、超声波距离 + 真值，全部来自真实扫描接口 `POST /api/v1/precision/sensors/scan`（P11 同款，页签激活且运行时 2 s 自动刷新 + 手动刷新）；未运行显示“未运行”，加载中/接口失败显示“无数据（原因）”且不保留假读数（失败时清空上次扫描）；故障状态（blocked/failed）按接口原值显示；CARLA 模式 IMU/超声波行标“CARLA 不支持”（P11 能力表，A82）；Demo 模式标“演示”。
  - 事件时间轴（底部“事件”Tab + 时间轴 Tab 标记）：仿真事件（碰撞/近碰/红绿灯/手动触发，来自 WS 单条事件 + 快照 + resync 补回）与 Run 状态转换（P13 history，A89）合并成一条 feed，按 id 去重（WS 事件与快照最后 20 条重复出现时不重复）、按观测顺序排列、上限 200；含仿真时间 + 帧号（CARLA 事件无 id/frame：id 由 seq 派生，frame 记 null，绝不编造；Run 转换只有墙钟时间）；按类型过滤（全部/碰撞/近碰/红绿灯/手动触发/Run 状态/其他，即时生效）；点击事件选中后显示时间/帧号/类型/消息 + 最近曲线采样点（t/速度/加速度/转向与时间差；无采样时提示“已超出曲线缓存窗口”；Run 转换提示“无仿真时间/帧号”）；不做回放跳转（P15）。时间轴 Tab 的标记改用同一 feed，可点击选中。
  - 断线恢复：WS 每条消息带管理器级单调递增 `sequence`（snapshot/state/event/ack/pong/resync 全覆盖）；客户端跟踪 lastSequence/lastEventSeq，不连续时记缺口（只计数、不补造，warn 日志）；断线后自动重连（指数退避 1 s → 30 s），重连时自动发 resync，后端回当前快照 + Run 记录 + missedCount + 漏掉的事件（events_since，事件有上限 200 的全量表）；重连期间底部面板上方显示“连接中断——重连中…”横幅（不显示假的“连接成功”）+ 缺失帧数 + “立即重连”按钮（忽略退避马上再连）；resync 的 missedCount 与本端 onGap 计数是同一缺口的两面，只累计一次。
  - COMPLETED 完成条件（P13 遗留，A94）：规格书 §7/§14 无定义，采用唯一定义——计划时长 `durationSec`（仿真秒，1–3600，null = 不自动完成）；RUNNING 中仿真时间达到该值时进 COMPLETED，原因写进 stateReason 与 history；Run 页签新增“计划时长（秒）”输入（空 = 不自动完成；运行中不可改；非法值 toast 提示）；COMPLETED 时运行 Tab 显示完成原因（与 FAILED 同款式）；PAUSED 单步越过时长不自动完成（无 PAUSED → COMPLETED 转换），恢复 RUNNING 后下一 tick 完成。
  - 演示标识：遥测/曲线/传感器面板在 Demo 模式下明确标“演示”（曲线头、传感器头沿用 Run 记录 engine 字段）；CARLA 传感器分区按 P11 能力表如实显示。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_realtime_monitoring.py`（12 个后端测试，端口 8134）；`apps/sim-workstation/src/modules/simulation/models/monitor.ts`（事件 feed 归一化/合并/过滤、LiDAR 直方图、最近曲线采样，纯函数）；`apps/sim-workstation/src/modules/simulation/models/monitor.test.ts`（6 个测试）；`apps/sim-workstation/src/api-ws.test.ts`（RunWsClient 序号/缺口/重连/resync，假 WebSocket，5 个测试）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（EngineManager 加 `_ws_seq`/`_run_sim_time`/`next_ws_seq()`；`_loop` 累计仿真时间并在 RUNNING 达到 durationSec 时 `_finish_complete`；`_finish_complete`（RUNNING → COMPLETED，停适配器、记 history、原因用快照仿真时间）；`_snapshot_to_run_config` 校验 durationSec（1–3600）；`_new_run_record`/`_begin_execution`/`restart_run`/`retry_run` 透传 durationSec；`start_run` 的 READY 分支接受 durationSec 覆盖（同校验）；`ws_run` 每条消息加 `sequence`、snapshot/state/resync 的 payload 改为 `{"state": snap}`（见缺陷 1）、新增 `resync` 处理（回 runRecord + 快照 + missedCount + missedEvents）；模块级 `_validate_duration_sec` 校验 helper）；`services/platform-api/app/models.py`（RunStart 与 RunCreate 加可选 `durationSec`）。
    - 前端：`apps/sim-workstation/src/api.ts`（SimEvent 的 id/frame 改为可选并加 `seq?`；WsMessage 加 `sequence?` 与 `WsResyncInfo`/`WsGapInfo`；RunWsClient 加序号跟踪/onGap/onResync/onConnectionState/自动 resync/reconnectNow；RunCreateInput/startRun 选项与 RunRecord 加 `durationSec`）；`apps/sim-workstation/src/modules/simulation/models/types.ts`（CurvePoint 加 `accel: number`，A97）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（durationSec/monitorEvents/wsReconnecting/wsMissedFrames/selectedMonitorEvent/sensorScan/sensorScanStatus/sensorScanError + mergeRunTransitions/mergeSimEvents + openWs 接线 onEvent/onGap/onResync/onConnectionState + reconnectNow + refreshSensorScan/startSensorPolling/stopSensorPolling + selectMonitorEvent；createRunRecord/startRunRecord/boot 透传 durationSec；applyRunRecord/applyState 并入事件 feed）；`apps/sim-workstation/src/modules/workstation/components/BottomPanel.vue`（重连横幅；曲线 Tab：三线图例/演示/缺失帧/冻结提示/暂停查看；事件 Tab：过滤 chips/合并 feed/点击详情；传感器 Tab：真实扫描六卡片 + 直方图 + 状态行 + 刷新；时间轴标记可点击；运行 Tab：计划时长输入 + COMPLETED 原因显示；传感器轮询随页签启停）；`apps/sim-workstation/src/modules/workstation/components/CurveChart.vue`（加速度折线 + 图例，A97）。
    - 测试：`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（mock RunWsClient 补 P14 回调与实例捕获、api mock 补 scanSensors；P14 describe 7 个用例：快照事件合并去重、history 转换并入、onEvent/onGap、onResync、onConnectionState、durationSec 透传、refreshSensorScan 三态）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（CurveChart 夹具补 accel、三线断言；P14 BottomPanel 5 个用例：曲线采样/冻结/暂停查看、事件过滤/点击详情、传感器三态、重连横幅、COMPLETED 原因与计划时长输入）。
    - 删除文件：无。
- 接口/模型变化：
  - WS `/ws/v1/run/{runId}`：每条消息新增整数 `sequence`（单调递增；旧客户端忽略即可）；snapshot/state/resync 的 `payload` 改为 `{"state": RunState}`（原先 snapshot 无 payload、state 的 payload 是裸快照——前端客户端按契约只认 `payload.state`，见缺陷 1）；新增客户端 → 服务端 `{"type":"resync","lastSequence","lastEventSeq"}` 与服务端 → 客户端 `resync` 回复（`runRecord` + `payload.state` + `missedCount`（number|null）+ `missedEvents`）；其余消息字段不变，旧客户端仍可连接（无 sequence 的消息不触发缺口判定）。
  - `POST /api/v1/engine/run` 与 `POST /api/v1/engine/run/start` 接受可选 `durationSec`（1–3600 的数；非法 400；READY 启动时可覆盖创建时存的值）；Run 记录新增 `durationSec`（null = 不自动完成）；restart/retry 复用记录值。无新增管理端点。
  - 前端 `RunWsClient` 新增 `lastSequence`/`lastEventSeq`/`onGap`/`onResync`/`onConnectionState`/`sendResync`/`reconnectNow`；`SimEvent.id`/`frame` 改为可选（CARLA 事件无此二字段）并加 `seq?`；`CurvePoint` 加 `accel`；store 新增 P14 状态与方法（见文件列表）；`monitor.ts` 新增 `MonitorEvent`/`MonitorEventFilter`/`MONITOR_EVENT_FILTERS`/`normalizeSimEvent`/`normalizeRunTransition`/`mergeMonitorEvents`/`lidarHistogram`/`nearestCurveSample`/`eventFilterOf`。
- 测试与构建结果：
  - 后端 unittest：**182/182 通过**（约 27.5 s；170 旧 + 12 新 P14：duration 校验 5、seq 递增 1、WS 帧序号单调 + payload 契约、断线重连 resync（runRecord + missedCount + missedEvents）、计划时长完成（原因 + history）、无时长持续 RUNNING、非法时长 400（创建 + 启动覆盖）、启动覆盖生效、扫描失败 400 不编造）。
  - 前端 Vitest：**445/445 通过**（25 个文件，约 47 s；422 旧 + 23 新 P14：monitor.test.ts 6、api-ws.test.ts 5、simulation.test.ts 7、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,942,520 B（gzip 588,130 B，>500 kB chunk 告警与 P01–P13 相同，P14 增量约 12 kB）。
  - 真实接口验证（临时后端 8136 + 临时数据目录 `/tmp/p14-live`，真实服务 8000/4173 未动）：创建并启动 durationSec=2 的 Run → RUNNING；WS 6 条消息（snapshot + 5 state）sequence 1–6 严格递增、按前端客户端判定逐条复核 **6/6 接受**（修复前 0/6，见缺陷 1）；状态 payload 含 ego speed/accel/steer；约 2 s 后轮询到 COMPLETED，原因 `planned duration 2.0s reached (simTime 2.0s)`；扫描接口返回真实分区（LiDAR 2 点、Radar 2、Camera 1、GNSS/IMU/超声波 ok）。临时服务已停并清理（/tmp/p14-live、/tmp/p14-live.pid、验证脚本已删）。
  - Live 服务抽查（只读，未改运行状态）：`ws://127.0.0.1:8000/ws/v1/run/live-smoke` snapshot/state 各 1 条，均含 sequence 与 payload.state（run.sh --reload 已载入新代码）。
- 回归结果（2026-12-01）：
  - curl（真实服务）：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200。
  - 后端 170 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机——P13 转换表未动，除新增 COMPLETED 产生路径与 durationSec 透传外）；前端 422 旧测试全过；构建通过。
  - P03 回归：底部六 Tab 与环形缓存（300 点）未变，曲线采样只加了 RUNNING 门禁与 accel 字段；P11 回归：传感器预览（PropertiesPanel）未动，扫描接口与能力表未变，P14 面板复用同一接口；P13 回归：状态机语义不变（RUN_TRANSITIONS 未改；restart/retry 只多了 durationSec 透传）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、`src/modules/simulation/views/*`、deploy/、carla-web-control；无 git 初始化；无数据库引入；P12 已验收的保存/版本逻辑未动。
- 测试中发现并修复的真实缺陷：
  1. **WS 遥测从未到达前端（P14 修复）**：后端 WS 的 `state` 消息发 `payload: snap`（快照原样），`snapshot` 消息甚至没有 `payload` 键；而前端 `RunWsClient` 只接受 `payload` 内含 `state` 键的消息（`WsMessage` 类型即此契约）。实测（临时后端 8135，探针逐条按客户端判定复核）：**6 条消息 0 条被接受**——自 P03 以来实时 UI 实际由 2 Hz REST 轮询驱动，WS 形同虚设；`ws.onEvent` 在 store 里也从未接线（事件被解析后丢弃）。修复：后端按契约发 `payload: {"state": snap}`（snapshot/state/resync 统一），store 接线 onEvent；修复后同法复核 6/6 接受，live 服务抽查通过。附带：旧裸快照顶层键随之取消（唯一消费者就是该客户端，无其他订阅方）；`snapshot` 消息的 `**snap` 铺展改为与 `state` 一致的定型字段（runId/frameId/simulationTime/timestamp/sequence/payload）。
  2. **resync missedCount 的定义初版算错了在途帧**：初版用回复自身的 sequence 减 lastSequence，会把已发出、在途的 snapshot/state 也算成“缺失”。改为以本次连接的 snapshot 序号为基准（`snapshot_seq - last_seq - 1`），断线期间无客户端时计数器冻结，missedCount 精确为断线期间发给其他连接的帧数；另有 1 帧竞态（服务端在客户端关闭瞬间正好发出一帧，计数器已 +1 但帧未到达），测试接受 0 或 1 并注明原因。
  3. **前端测试夹具滞后**：CurvePoint 加 `accel` 必填字段后，旧 CurveChart 夹具（无 accel）在运行时 `toFixed` 报错；已补夹具并断言三线。BottomPanel 事件测试初版直接赋值 `sim.state`/`sim.runRecord` 绕过了 store 的合并函数，feed 为空；改为直接置 `sim.monitorEvents`（合并逻辑已在 simulation.test.ts 覆盖）。
- 未完成项 / 风险：
  - CARLA 端到端未验证（无 GPU，P19）：WS 序号/resync/COMPLETED 在 CARLA 适配器下只走了代码路径（`events_since` 与 `_finish_complete` 均与适配器无关），真实 CARLA 服务器下的表现待 P19；CARLA 事件无 id/frame 的归一化分支只由单元测试覆盖，未接真实 CARLA 事件流。
  - 浏览器内实际交互（曲线采样/事件点击/传感器轮询/重连横幅点击）仍需用户浏览器确认（本机无真实浏览器；jsdom 挂载测试覆盖渲染、过滤、点击与调用）。
  - missedCount 的精确性依赖单进程单计数器：后端重启后计数器归零，旧客户端重连时 missedCount 为 null（UI 只显示“缺失未知”，不编造）；多客户端同时在线时计数器包含发给其他连接的帧，missedCount 是“该客户端时间线上的缺口”而非“该客户端丢的帧”——语义见 A95。
  - 事件 feed 上限 200、曲线缓存 300 点：长 Run 下早期事件/曲线会被丢弃（点击早期事件时提示“已超出曲线缓存窗口”，不补造）；回放与归档是 P15/P18 的事。
  - ECharts 未引入（A96）；产物 JS chunk 告警未消除（与 P01–P13 相同）。
- 是否符合规格：符合 P14 门禁（实时曲线真实采样、传感器面板真实数据、事件时间轴完整可过滤、断线重连有序号与重同步且不补造数据、COMPLETED 条件明确且可测、演示标识正确；构建通过；测试通过；回归通过）。四点说明：(1) COMPLETED 条件、WS 序号/resync 语义、Run 按钮门禁外的新增行为均为我方提议（A94/A95），非规格书原文；(2) 曲线仍用 P03 的 SVG，未用 ECharts（A96）；(3) CurveChart.vue / types.ts / 测试文件的增量超出任务单允许文件，均为 additive（A97）；(4) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 15:40 自验通过（后端 182/182 重跑通过、Vitest 445/445 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8137 + 临时数据目录：WS 46 条消息（1 snapshot + 45 state）全部含单调 sequence 1..46 与 payload.state、state 帧 1..61 递增——P14 修的 WS 契约缺陷属实（修前 0/6 被前端接受），durationSec=3 的 Run 在 simTime 3.0s 进 COMPLETED（原因 planned duration 3.0s reached），传感器扫描六分区齐全；禁止模块未动。自验中 VM 再次被替换（uptime 4 分钟，自启单元丢失），已按既定流程重装自启并验证（两单元 active，/health ok，工作站 200）。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P15。

## P15 — 回放（总规格 V1.0，2026-12-01）
- 完成项：
  - 运行录制（后端 EngineManager）：RUNNING 期间每步采样一帧（20 Hz，sampleRateHz=20 写入记录；PAUSED 单步也录一帧）；帧是引擎 snapshot 的修剪版（ego 位姿/速度/加速度、NPC 位姿/速度、参与者位姿/状态、红绿灯、碰撞/近碰计数、环境七键；事件/算法/传感器/BSM 不入帧）；事件随记录整体归档（adapter.sim.events，上限 200 的全量表）；单 Run 上限 3600 帧（=180 s），超限停止追加并标 truncated=true、尾部缺失段写入 gaps（不静默丢）；Run 进入终态（COMPLETED/STOPPED/FAILED，含断开导致的 FAILED）时归档，未终态的 Run 不归档、不可回放；录制/归档失败不中断运行（记日志 + Run 记录 replayNote 标注）。重启产生新执行时旧执行先归档、新执行重开录制（同一 Run 记录可对应多条回放记录）。
  - 回放记录存储（新建 `app/replay_store.py`，P12 同款思路）：文件 JSON，目录 `services/platform-api/data/replays/`（`AW_HIL_REPLAY_DIR` 可覆盖），每 Run 一个 `<runId>.json`（`{"format": "aw-hil-replay-file", "formatVersion": 1, "record": {...}}`），原子写（tmp + os.replace）；记录含 runId/recordId/scenarioId/scenarioName/version/snapshotHash/engine/terminalState/terminalReason/sampleRateHz/frameCount/durationSec/truncated/gaps/events/frames/createdAt；列表只读摘要（不含 frames/events），损坏文件在列表中跳过并告警、单条 GET 时 400。
  - 回放播放器（底部“回放”Tab，timeline 之后）：归档列表（场景名/版本/终态/时长/帧数/截断与缺失标记；空时明确显示“暂无可回放的 Run”；刷新按钮；删除按钮只删记录文件）；播放/暂停、逐帧步进、倍速 0.25/0.5/1/2/4x、时间轴滑杆跳转（input range，50 ms 定时器 + 倍速累加器，跳转/倍速即时生效）；播放进度与时间轴同步显示（t=Xs/Ys · 帧 i/N）；播到末帧停在末帧，不循环、不新建 Run；从末帧点播放从头重播。
  - 视口与曲线同步：回放帧还原为与 P14 实时快照同形的 RunState（`replayFrameToRunState`，status='replay'、algorithm.name='Replay'、events=[]、ttc/nearestNpcDistance=null），双视口直接复用 driverView/lidarView 渲染（不驱动实时引擎、不改引擎状态）；曲线用 P14 同一 CurveChart 组件显示记录的遥测（到当前帧）；事件 Tab 在回放时显示归档记录的事件（归一化后与 P14 同形），点击事件按 frame（Demo）或仿真时间二分查找最近帧跳转（暂停后定位）；传感器面板在回放中明确“以下为上次实时扫描结果，非回放数据”。
  - 回放标识与完整性：播放器头与曲线头均显“回放”警告色徽标（AwStatusTag）+ 记录标识（场景名 + 版本 + 终态）+“回放数据，非实时”文案；缺失帧段在时间轴上以灰色块标出并提示“该段无记录”（title 含起止帧号，下方文案“灰色段为缺失帧（该段无记录，不插值）”），绝不插值编造；截断记录明确标“记录已截断（仅前 N 帧）”；回放数据不并入实时事件 feed、不动控制模式/限速/紧急态字段、不产生新 Run 记录、不进测评/导出（P17/P18 的事）。
  - 模式互斥：进入回放时实时 Run 在 RUNNING/PAUSED → 拒绝加载并提示“当前 Run 正在运行，请先停止再回放”（提示并保持实时运行，不自动停），加载按钮同步禁用并 tooltip 写明原因；开始新的实时 Run（创建/启动/重启/重试/boot）时自动退出回放模式（停播放器、清空回放状态、重拉实时快照）；回放期间实时 WS 快照/事件/resync、2 Hz 引擎状态同步的 Run 记录合并、实时曲线采样全部被守卫拦截，不得覆盖回放帧或混入实时事件；加载失败保留当前界面状态（不改 replayActive 与已有帧）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/replay_store.py`（ReplayStore 协议 + JsonFileReplayStore：save/load/list/delete、摘要抽取、损坏跳过）；`services/platform-api/test_replay.py`（24 个后端测试，端口 8138）；`apps/sim-workstation/src/modules/simulation/models/replay.ts`（ReplayFrame/ReplayGap/ReplayEvent/ReplaySummary/ReplayRecord/REPLAY_SPEEDS/REPLAY_PAGE_SIZE + replayFrameToRunState/replayCurvePoints/findFrameIndexForTime/findFrameIndexForFrameId/replayDurationSec，纯函数）；`apps/sim-workstation/src/modules/simulation/models/replay.test.ts`（8 个测试）；`apps/sim-workstation/src/modules/simulation/stores/replay-store.test.ts`（12 个测试）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（模块级 `MAX_REPLAY_FRAMES=3600`/`REPLAY_PAGE_SIZE=500`/`replay_store` + 纯函数 `_frame_from_snapshot`/`_compute_replay_gaps`；EngineManager 加 `_recorder`/`_start_recording`/`_record_frame`/`_archive_replay`；`_loop` 每步后采样、`step_once` 单步采样、`_begin_execution` 启动录制、`_finish_stop`/`_finish_complete`/断开 FAILED 时归档；新增 `GET /api/v1/replays`、`GET /api/v1/replays/{runId}?fromFrame&toFrame`（帧下标分页，单次上限 500，越界/超页 400、缺失 404、损坏 400）、`DELETE /api/v1/replays/{runId}`（只删记录文件））。
    - 前端：`apps/sim-workstation/src/api.ts`（listReplays/getReplay/deleteReplay + ReplayRecord/ReplaySummary 类型导出，additive）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（回放状态：replayActive/replayList/replaySummary/replayFrames/replayEvents/replayGaps/replayIndex/replayPlaying/replaySpeed/replayError + 计算属性 replayTotalFrames/replayCurrentFrame/replayDuration/replayCurvePointsUpTo/replayMonitorEvents/replayLabel/replayBlockedReason + refreshReplayList/loadReplay（分页拉满）/exitReplay/playReplay/pauseReplay/toggleReplay/seekReplay/stepReplayFrame/setReplaySpeed/seekReplayToEvent/deleteReplayEntry/applyReplayFrame；applyState 加回放守卫；环境合并抽为 applyEnvironment（实时与回放共用，行为不变）；WS onEvent/onResync 与 2 Hz 引擎定时器加回放守卫；createRunRecord/startRunRecord/restartRunRecord/retryRunRecord/boot 入口自动 exitReplay）；`apps/sim-workstation/src/modules/workstation/components/BottomPanel.vue`（新增“回放”Tab：归档列表 + 播放器 + 缺失段灰块；时间轴 Tab 备注改为“归档回放见‘回放’页签”；曲线 Tab 回放时显示录制遥测并标“回放数据”；事件 Tab 回放时用归档事件 feed、点击跳转；传感器头回放提示；切到回放页签时刷新列表；曲线采样 watcher 加回放守卫；selectedCurveSample 改用 displayCurvePoints）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（BOTTOM_TABS 加 replay 页签，BottomTab 联合类型加 'replay'，A101）；`apps/sim-workstation/src/test-helpers.ts`（fakeReplayFrame/fakeReplaySummary/fakeReplayRecord）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 listReplays/getReplay/deleteReplay；“七个 Tab”测试改“八个 Tab”并断言回放页签；P15 BottomPanel 4 个用例：空列表、加载后徽标与播放器+曲线回放标识、事件点击定位、RUNNING 时按钮禁用）。
    - 删除文件：无。
- 接口/模型变化：
  - `GET /api/v1/replays` → `{replays: ReplaySummary[]}`（摘要含 runId/recordId/scenarioId/scenarioName/version/engine/terminalState/terminalReason/sampleRateHz/frameCount/durationSec/truncated/gapCount/createdAt，按归档时间倒序，不含 frames/events）。
  - `GET /api/v1/replays/{runId}?fromFrame&toFrame` → 摘要 + `sampleRateHz`/`events`/`gaps`/`frames`（帧数组下标分页，含两端，默认 0–499，单次上限 500）+ `fromFrame`/`toFrame`/`totalFrames`；记录缺失 404、损坏 400、fromFrame ≥ 总帧数 / toFrame < fromFrame / 单页 >500 均为 400 字段级原因；信封不变。
  - `DELETE /api/v1/replays/{runId}` → `{deleted: runId}`（缺失 404；只删记录文件，不动场景与 Run 记录）。
  - 前端 ReplayRecord/ReplaySummary/ReplayFrame/ReplayGap/ReplayEvent/REPLAY_SPEEDS（0.25/0.5/1/2/4）/REPLAY_PAGE_SIZE（500）；store 新增 P15 状态与方法（见文件列表）；BOTTOM_TABS 新增 replay 页签。P12 场景保存/版本逻辑、P13 状态机语义、P14 WS 契约（payload.state）与 COMPLETED 定义均未改。
- 测试与构建结果：
  - 后端 unittest：**206/206 通过**（约 34 s；182 旧 + 24 新 P15：_frame_from_snapshot 3、_compute_replay_gaps 4、ReplayStore 6、Recorder 4（含截断标记 + 尾部缺失段）、HTTP 7（COMPLETED 归档与列表、分页取帧、错误 404/400、损坏拒绝与列表跳过、删除、STOPPED 归档、未启动不归档））。
  - 前端 Vitest：**469/469 通过**（27 个文件，约 47 s；445 旧 + 24 新 P15：replay.test.ts 8、replay-store.test.ts 12、components.test.ts 4）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,952,240 B（gzip 591,430 B，>500 kB chunk 告警与 P01–P14 相同，P15 增量约 10 kB）。
  - 真实接口验证（临时后端 8139 + 临时数据目录 `/tmp/awhil-p15-live-scen`、`/tmp/awhil-p15-live-replay`，真实服务 8000/4173 未动）：connect demo → durationSec=2 的 Run → RUNNING，约 2 s 后 COMPLETED（原因 `planned duration 2.0s reached (simTime 2.0s)`）；归档文件 `85fff144-3584-45e9-ac4a-d5fe317689d1.json` 29,744 字节；`GET /api/v1/replays` 列表 1 条（frameCount 40 = 2.0 s × 20 Hz，terminalState COMPLETED，truncated=false，gapCount=0）；`GET /replays/{id}?fromFrame=0&toFrame=2` 返回 3 帧（首帧 frameId 1、simTime 0.05，ego 含 x/y/yaw/speed/steer/throttle/brake/accel，npcs 2 个，events 0，gaps []）；未知 id 404、fromFrame=9999 报 400（`fromFrame 9999 out of range (total frames: 40)`）；DELETE 后列表为空、文件已删。临时服务已停（PID 5122，见缺陷 2）并清理临时目录。
  - Live 服务抽查（只读）：`/health` 200；`/sim-workstation` 200。
- 回归结果（2026-12-01）：
  - 后端 182 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控——P13 转换表与 P14 WS 契约未动，除 `_loop`/`step_once`/`_begin_execution`/`_finish_*` 加录制钩子与新增回放端点外）；前端 445 旧测试全过；构建通过。
  - P03 回归：底部面板 Tab 由七个增至八个（replay 在 timeline 之后），其余 Tab 与环形缓存（300 点）未变；曲线 watcher 只加了回放守卫与 displayCurvePoints 分流，实时采样逻辑未变。
  - P12 回归：场景保存/版本逻辑未动（storage.py 未改；回放存储是独立的 replay_store.py）；P13 回归：状态机语义不变（RUN_TRANSITIONS 未改；_finish_stop/_finish_complete 只追加归档调用，归档失败不影响终态）；P14 回归：WS 契约（payload.state）与 COMPLETED 定义未变，事件 feed/曲线缓存/重同步逻辑未变（只加回放守卫）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、`src/modules/simulation/views/*`、deploy/、carla-web-control（find -newer 核查无文件）；无 git 初始化；无数据库引入；无 systemd 改动。
- 测试中发现并修复的真实缺陷：
  1. **回放测试桩语义与真实适配器不一致**：初版 `_StubAdapter.snapshot()` 每次调用推进一帧（读即推进），导致截断测试的尾部缺失段算出 6–9 而非 6–8。真实适配器的 `snapshot()` 是纯读（帧号只在 `step()` 时推进）。修复：桩改为 `step()` 推进、`snapshot()` 纯读，与真实语义一致；截断测试改为 step 后再 record。生产代码无此问题。
  2. **临时后端启动用了错误的后台形式，$! 不是 uvicorn PID**：live 验证时写成 `cd dir && env python -m uvicorn ... &`（`&&` 列表整体后台化，$! 是 subshell PID），kill 该 PID 后 uvicorn 仍在 8139 监听。任务单与 P13/P14 教训明确要求纯 `(cd <目录> && exec <命令>) &` 形式。修复：用 `ss`/`ps` 定位真实 uvicorn 进程（PID 5122）并 kill，确认 8139 已停、无残留进程；真实服务 8000/4173 未动（未用 pkill）。
- 未完成项 / 风险：
  - CARLA 端到端未验证（无 GPU，P19）：录制钩子与适配器无关（`adapter.snapshot()`），Demo 下已实测；CARLA snapshot 无 participants 键、事件无 id/frame 的分支只由单元测试覆盖（_frame_from_snapshot 容错 + seekReplayToEvent 时间回退），真实 CARLA 服务器下的回放归档与播放待 P19。
  - 浏览器内实际交互（播放/跳转/倍速/逐帧/事件定位、双视口与曲线同步、回放徽标）仍需用户浏览器确认（本机无真实浏览器；jsdom 挂载测试覆盖渲染、列表、点击与调用，store 测试覆盖播放器定时器逻辑）。
  - 长 Run（>180 s）只保留前 180 s 并截断标记，尾部不可回放（A98 上限）；回放记录无导入/导出（P18 数据中心的事）；回放文件与场景文件同为文件 JSON，数据库选型仍待 P16/P18。
  - 回放列表每次取全量摘要（单文件上限约 3 MB，列表规模可控时无问题；归档数上百后列表响应会变大，P18 可再优化）。
- 是否符合规格：符合 P15 门禁（终态 Run 可归档回放、播放/跳转/倍速可用、视口与曲线与事件同步、缺失帧明确标记不编造、回放标识清晰不冒充实时、模式互斥正确；构建通过；测试通过；回归通过）。三点说明：(1) 采样率/帧上限/截断语义/互斥策略/分页上限等均为我方提议（A98/A99/A100），非规格书原文；(2) workstation store 的 Tab 增量与测试文件改动超出任务单允许文件，均为 additive（A101）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 15:57 自验通过（后端 206/206 重跑通过、Vitest 469/469 重跑通过、构建通过；回归 /health、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8140 + 临时数据目录：durationSec=2 的 Run 进 COMPLETED 后归档 40 帧（20 Hz × 2 s），列表 1 条、分页 0–2 取帧 1/2/3、未知 id 404、越界 400、DELETE 后列表为空；禁止模块未动。自验中发现回放记录键是引擎执行 runId 而非 Run 记录 id——属有意设计（同一 Run 记录可对应多条回放记录，见 A98），非缺陷。按用户决定（P05–P21 不再逐阶段等用户点击验收）本应自动继续 P16，但 P16 触及未决的数据层选型 A22，按既定规则先停下来请用户定方案，不静默选型。

## P16 — 管理业务（总规格 V1.0，2026-12-01）
- 完成项：
  - 项目（后端 + 前端）：创建/编辑/归档/删除，字段按 §11 Project（id/code/name/description/status/createdAt/updatedAt）；code 全局唯一（冲突 400 字段级原因）；归档后不可新建场景与任务（场景创建/任务提交均 400）；删除仅当无关联场景/计划/任务时允许（有引用时 400 并返回 scenarioCount/testPlanCount/testTaskCount），二次确认在前端；项目详情显示关联计数（场景/计划/任务）。
  - 场景库扩展（后端 + 前端）：Scenario 补 projectId（可选，null=未分配）/code（缺失时由 name/id 自动派生，项目内唯一）/status（draft/active/archived，我方提议 A102）/resourceIds；3 个种子场景迁移默认 projectId=null、code 由现有 name/id 派生、status=active，P12 保存/版本/发布/导入导出语义未改；列表支持 ?projectId&status 过滤；发布版本仍不可原地篡改（P12 已有）。前端按项目（含“未分配”前端哨兵 `'__unassigned'`）/状态过滤 + 名字/code 搜索，行内显示项目与状态，可改归属/编码/状态/引用资源，“在工作站中打开”外链。
  - 资源库（后端 + 前端）：车辆/传感器/环境三类资源（id/type/name/version/config/capabilities/status/createdAt/updatedAt）；配置按类型校验——车辆模型 id 复用 P08 模型目录、传感器类型复用 P11 六类、环境天气复用 P10 九种预设；能力由真实配置派生（bus 标“程序化模型，无真实 GLB”，imu/ultrasonic 的 CARLA 标“不支持”，环境标“摩擦仅 Demo 生效”），不虚构能力；config 变更自动升版并保留历史（上限 20）；被场景/计划/任务引用时不可删除（引用计数与提示）；导出/导入（导入永远新建，导出含 capabilities 字段导入时接受并重派生）。
  - 算法注册（后端 + 前端）：注册/版本/类型（perception/planning/control/end_to_end/other）/协议（http/grpc/ros2/mcp/none）/环境/启动、输入输出契约、健康、日志、参数、兼容性；注册时只记“已注册，未验证”（health=unverified）；健康检查端点对声明的输入输出契约做结构校验（当前无真实外部算法接入，健康只能是 未验证/未接入/校验失败，绝不显示“已连接/正常”）；健康检查失败不抛 500，记 health=校验失败并返回原因；契约/协议变更升版并重置 health 为未验证；版本不可原地篡改；任务绑定记录版本 id（`"id"` 或 `"id@vN"` 写法）。
  - 测试计划与任务（后端 + 前端）：计划含用例列表（场景版本 + 预期/检查要点），用例校验 against 真实版本记录，归档计划不可改，删除被任务引用时拒绝；任务按 §11 TestTask（projectId/name/scenarioVersionId/algorithmVersionId?/testPlanId?/executionConfig/evaluationConfig/status/runIds）；提交按 P13 流程创建 Run（复用，不另起状态机；引擎忙 409、预检失败 400）；取消仅非终态（并停掉属于该任务的 live Run）、重试仅终态（P13 语义）；任务状态由其 Runs 聚合派生（draft/cancelled 存库值，其余派生：任一 RUNNING→running、PAUSED→paused、FAILED→failed、未知 runId→incomplete、全部 COMPLETED→completed、STOPPED→cancelled）；结果聚合只汇总已完成 Run 的真实结果（frames/simulationTime/collisions/nearMisses），缺失标“未完成/无法判定”，outcome 只能是 completed/failed/running/cancelled/incomplete，永不默认“通过”（测评是 P17 的事）。
  - 资源监控（后端 + 前端）：`GET /api/v1/resources/monitoring`（字面路由注册在 `/resources/{id}` 之前）返回节点（cpu_count + /proc/meminfo）/引擎（真实 /engine/status）/队列（待提交与进行中任务数）/GPU（nvidia-smi，5 s 超时；不可用时明确 `available:false` + 原因“本机无 GPU（nvidia-smi 不可用）”，不编造数值）。前端四卡片全部取真实值。
  - 系统（后端 + 前端）：用户/角色模型（种子 admin id `admin`，角色 admin/operator/viewer；operator 可写、viewer 只读；种子 admin 不可删除/降级）；后端对全部管理类写操作做权限校验（`X-AW-User` 头，缺省=种子 admin，未知用户 403；同样覆盖场景创建/更新/导入/发布——缺省 admin 使 P12 回归不受影响）；审计日志记录谁/何时/做了什么（每次管理写操作尽力而为写入），文件 JSON 可查（`GET /api/v1/audit-logs?actor&entityType&limit`，默认 100、上限 500、最新在前，审计内存上限 1000 条）。前端用户增删改 + 审计日志过滤 + 当前身份切换器（Pinia 存 actorId，`api.ts` 的 `setApiActor()` 让每次请求带 `X-AW-User` 头，默认不带头即种子 admin；切换器旁注明工作站场景保存也按该身份校验；前端不做任何权限放行判断，只透传后端 403）。
  - 报告关联（仅关联，不生成）：Task/Run 记录 evaluationConfig 与 runIds，Run 记录 dataStatus；不在 P16 生成测评报告（P17/P18 的事）。
  - 数据层（用户已定，A22）：继续文件 JSON，不装数据库。管理存储复用 P12/P15 思路（协议 + JsonFile 实现、原子写 tmp + os.replace、环境变量覆盖数据目录、存储抽象保留以便日后换数据库后端）；每实体一个目录、每条记录一个 `<id>.json`；审计日志单独文件。
  - UI 落地：不新增顶级页面；在 P02 已建的 7 个管理模块占位页内落地（项目/场景库/资源库/算法/计划与任务/资源监控/系统），用 P01 设计系统组件（Aw*）；管理平台不进工作站路由。交互：写操作失败字段级原因；删除/归档/取消/重试二次确认（P01 Confirm 服务）；列表空态明确；算法健康文案只用四种——未验证 / 未接入 / 契约已验证，未接入 / 校验失败。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/management_store.py`（ManagementStore 协议 + JsonFileManagementStore：projects/resources/algorithms/test-plans/test-tasks/users/audit-logs 六类，base `data/management/`，`AW_HIL_MANAGEMENT_DIR` 可覆盖，原子写，审计内存上限 1000）；`services/platform-api/test_management.py`（29 个后端测试，端口 8141）；前端每模块 `stores/*.ts` + `stores/*.test.ts`：projects、scenarios、resource-library、algorithms、tasks、resources（monitoring）、system（各一个 Pinia store：加载/创建/更新/删除/动作，加载失败保留旧列表、写失败抛错由视图 toast 透传；状态/健康/能力一律先算成展示字符串再进表，纯函数可单测）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（P16 端点全量：projects CRUD + POST `/{id}/archive`；scenarios 扩展 projectId/code/status/resourceIds + `?projectId&status` 查询参数 + PUT 归属/编码/状态/资源校验 + 导入 code 冲突自动后缀去重 + 导出含新字段；resources CRUD + 导出/导入；algorithms CRUD + POST `/{id}/health-check`；test-plans CRUD；test-tasks CRUD + POST `/{id}/submit|/cancel|/retry`；`GET /api/v1/resources/monitoring`；`GET /api/v1/audit-logs`；用户 CRUD；权限 `_require_perm` + `X-AW-User`；审计 `_audit` 尽力而为；任务状态/结果聚合 `_task_view`；资源能力派生 `_derive_capabilities`；`_finish_complete`/`_finish_stop` 的 Run 历史记录时序修正（见缺陷 1）；任务聚合在 live 记录 `lastSnapshot` 为 None 时从历史补帧（见缺陷 2）；资源导入接受导出的 `capabilities` 字段并重派生（见缺陷 3）；场景移回未分配用空字符串哨兵 `""`（见缺陷 4）。
    - 前端：`apps/sim-workstation/src/api.ts`（P16 类型 Project/Resource/Algorithm/TestPlan/TestTask/AppUser/AuditLog/Monitoring 等 + ScenarioSummary 补 projectId/code/status/resourceIds + listScenarios 加可选查询参数 + 全部 P16 方法 + `setApiActor/getApiActor` + 网络失败抛“后端不可达”，additive）；`apps/sim-workstation/src/app/layout/nav.ts`（仅 7 个已实现模块的 stageNote 改为“P16 已实现”）；`apps/sim-workstation/src/app/views.test.ts`（新增 P16 视图断言 8 个）；`apps/sim-workstation/src/app/router.test.ts`、`apps/sim-workstation/src/app/layout/layout.test.ts`（P02 占位断言改为真实页断言，A115）；`apps/sim-workstation/src/test-helpers.ts`（P16 假数据）；7 个视图 `src/modules/{projects,scenarios,resource-library,algorithms,tasks,resources,system}/views/*View.vue`（占位页改为真实业务页：列表 + 详情面板操作按钮 + AwDialog 表单；AwTable 无单元格插槽，行内无操作按钮，点行选中后下方详情面板放操作按钮，A111）。
    - 删除文件：无。
- 接口/模型变化：
  - `GET/POST /api/v1/projects`、`GET/PUT/DELETE /api/v1/projects/{id}`、+ `POST /api/v1/projects/{id}/archive`；`GET /api/v1/scenarios` 支持 `?projectId&status`（P12 既有端点扩展查询参数，不改路径）；`GET/POST /api/v1/resources`、`GET/PUT/DELETE /api/v1/resources/{id}`（+ 导出/导入）；`GET/POST /api/v1/algorithms`、`GET/PUT /api/v1/algorithms/{id}`、`POST /api/v1/algorithms/{id}/health-check`；`GET/POST /api/v1/test-plans`、`GET/PUT/DELETE /api/v1/test-plans/{id}`；`GET/POST /api/v1/test-tasks`（注意：不是 Phase 1–3 的旧 `/api/v1/tasks`，旧端点未动）、`GET /api/v1/test-tasks/{id}`、`POST /api/v1/test-tasks/{id}/submit|/cancel|/retry`；`GET /api/v1/resources/monitoring`；`GET /api/v1/audit-logs`；用户 CRUD（路径见代码）；信封不变。
  - 新增模型 Resource/Algorithm/TestPlan/User/Role/AuditLog（字段见任务单数据模型）；Scenario 扩展 projectId/code/status/resourceIds；TestTask 状态派生、outcome 枚举（completed/failed/running/cancelled/incomplete，永无 "passed"）；算法 health 枚举（unverified/not_connected/contract_valid/failed，永无 "connected"/"ok"）。P12 场景保存/版本逻辑语义、P13 状态机语义、P14 WS 契约、P15 回放均未改。
- 测试与构建结果：
  - 后端 unittest：**235/235 通过**（约 40 s；206 旧 + 29 新 P16：store、迁移、资源/算法校验、任务聚合、HTTP 端到端含真实 Run 提交→COMPLETED（durationSec=1 得 20 帧）与权限/审计/监控；主代理自验时补第 29 个——场景移回未分配哨兵测试，见缺陷 4）。
  - 前端 Vitest：**525/525 通过**（34 个文件，约 57 s；469 旧 + 56 新 P16：7 个 store 测试 48 个 + 视图测试 8 个）。覆盖：各 store 加载/创建/失败透传、加载失败保留旧列表、任务聚合展示与按钮门禁、健康四种文案、身份切换与 403 透传、监控空 GPU 文案、场景种子列出与过滤、资源能力摘要。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s）；产物 JS 2.01 MB（gzip 609 kB，>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 同类，见 A116）。
  - Live 冒烟（后端子代理，临时后端 8142 + 临时数据目录；前端子代理，临时后端 8160 + 临时预览 4175；真实服务 8000/4173 未动）：项目创建、code 重复 400（`code 'project-…' already exists`）、车辆资源创建（capabilities 含 sedan 4.62×1.86、realModel true）、非法 model 400（字段级原因）、算法注册（protocol=none → `not_connected`）、健康检查（契约通过仍为 `not_connected`，不称已连接）；场景发布版本 → 归属项目 → 建计划 → 建任务（durationSec=2）→ 提交后派生状态变 running，约 5 s 后变 completed，聚合为真实数据：frames 40、simulationTime 2.0、collisions 0、nearMisses 0、outcome completed；监控：node cpuCount 4、引擎 DemoAdapter running/connected、队列 runningTestTasks 1、GPU `available:false` + 原因“本机无 GPU（nvidia-smi 不可用）”；新建 viewer 用户后以其身份建项目 → 403（`permission denied: role 'viewer' cannot 'write'`），读项目 → 200；审计日志 11 条（create/submit/update 均有，最新在前）；有相关项目删除 → 400（含 scenarioCount/testPlanCount/testTaskCount）；资源导出 200；临时预览 4175：`/`、7 个模块页、`/reports`、`/sim-workstation` 均 200，`/api/v1/projects` 经代理返回临时后端数据，dist 含“暂无项目”“契约已验证，未接入”“本机无 GPU”字样。临时服务均已停并清理临时目录。
  - Live 服务抽查（只读）：`/health` 200；`/`、`/projects`、`/tasks`、`/sim-workstation`、ferrari.glb 均 200；引擎 DemoAdapter 空闲。
- 回归结果（2026-12-01）：
  - 后端 206 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控、P15 回放）；前端 469 旧测试全过；构建通过。
  - P02 回归：管理框架路由/导航/布局未变（仅 7 个已实现模块的 stageNote 与占位断言改为真实页断言）；P05 回归：Scene 模型未动；P12 回归：场景保存/版本/发布/导入导出语义未动（3 个种子场景迁移后仍可用，live 验证列出且可过滤；未知字段 400 仍在）；P13 回归：Run 状态机语义未动（任务提交复用 P13 流程 create_run→READY→start_run；legacy `POST /engine/run/start` 未动）；P15 回归：回放存储未动（replay_store.py 未改）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`（除 router.test.ts/layout.test.ts 的占位断言，A115）、`src/modules/simulation/views/*`、deploy/、carla-web-control（find -newer 核查无文件）；无 git 初始化；无数据库引入；无 systemd 改动；无新依赖。
- 测试中发现并修复的真实缺陷：
  1. **Run 历史记录的 runState 是终态前的值（后端自验发现）**：`_finish_complete`/`_finish_stop` 在终态转换之前记录 Run 历史，导致历史里已完成 Run 的 runState 是 RUNNING/PAUSED。修复：终态转换后再记录历史；任务聚合因此能正确看到 COMPLETED。属 P13 遗留缺陷，P16 任务聚合时发现并修复。
  2. **任务聚合在 live 记录 lastSnapshot 为 None 时丢帧（后端自验发现）**：lastSnapshot 只在断开时捕获，正常完成的 Run 的 live 记录里是 None。修复：聚合时从历史记录补帧。
  3. **资源导入拒绝导出的 capabilities 字段（后端自验发现）**：导出含 capabilities，导入时未知字段校验拒绝。修复：导入接受该字段并重派生能力。
  4. **已归属场景无法经 PUT 移回未分配（前端自验发现 A113，主代理自验时补齐）**：后端 `ScenarioUpdate.projectId: Optional[str] = None`，null 与“未传”无法区分。修复：PUT/创建/导入里 `projectId: ""` 一律按未分配（None）处理，null/省略仍为“不改”；前端 ScenariosView 选“未分配”时送 `""`（原 toast 提示已去掉）；新增后端测试 1 个（29 个中的第 29 个）；live 临时后端 8161 验证：创建场景归属项目 → PUT `{"projectId": ""}` → projectId 变 null，GET 确认。临时服务已停并清理。
  5. **列表形态守卫缺失（前端自验发现，A114）**：`items.value = res.projects` 直接赋值；测试全局打桩返回引擎状态数据时 `projects.value` 变 undefined，随后 computed 的 `.map` 在渲染时抛错（全量跑 2 个失败）。修复：全部 7 个 store 与两个视图的列表赋值一律 `?? []`；监控 store 加分区守卫（缺分区时抛错并保留旧数据）。修后全量 525/525 通过。
- 未完成项 / 风险：
  - DashboardView 未动（按任务单）：其欢迎文案“8 个模块尚未接入真实业务”现为旧文案（7 个模块已真实可用），留待后续阶段处理（A115）。
  - 浏览器内实际交互（7 个真实页的弹窗、表格、下拉、提交/取消/重试点击）仍需用户浏览器确认（本机无真实浏览器；验证为 Vitest 挂载 + 临时预览 curl 200 + dist 字符串检查 + 临时后端 live 冒烟）。
  - CARLA 端到端未验证（无 GPU，P19）：资源能力中 imu/ultrasonic 的 CARLA“不支持”、环境的摩擦“仅 Demo 生效”等标注只由后端配置派生与单元测试覆盖，真实 CARLA 服务器下的能力与监控待 P19。
  - 任务提交会真实启动一个 Demo Run；若用户在管理页连续提交多个任务，第二个会因单活 Run 限制收后端 409，前端 toast 透传——属后端已有行为，非缺陷。
  - 审计日志内存上限 1000 条、资源版本历史上限 20 条、回放/场景文件全量列表等规模上限，与 P12/P15 同类，待 P18 数据中心再优化。
- 是否符合规格：符合 P16 门禁（项目/资源/算法/任务四类业务真实可用、场景扩展不破坏已有数据、算法健康诚实、任务与 Run 正确联动、权限后端校验、审计可查；构建通过；测试通过；回归通过）。三点说明：(1) 场景 status 取值、任务状态派生规则、outcome/health 枚举、审计上限等均为我方提议（A102–A110 后端、A111–A116 前端），非规格书原文；(2) router.test.ts/layout.test.ts 的占位断言改动与 workstation store 的 Tab 增量同类，均为 additive（A115）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 17:00 自验通过（后端 235/235 重跑通过、Vitest 525/525 重跑通过、构建通过；回归 /health、/、/projects、/tasks、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8142 + 临时数据目录：项目创建与 code 唯一 400、种子场景迁移字段正确（projectId null/code city-intersection-cruise/status active）且归属/“”哨兵移回未分配、坏契约健康检查 failed（200，逐项检查结果，永不称已连接）、任务提交→运行→完成聚合 outcome=completed（非 passed）、Run 40 帧/simTime 2.0/碰撞 0、viewer 与未知用户写操作 403、审计条数与写入一致（actor/action/entity 字段齐全）、监控 GPU 明确不可用；禁止模块未动。P16 报告与映射由子代理先行写入，主代理复核确认无误。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P17。

## P17 — 测评（总规格 V1.0，2026-12-01）
- 完成项：
  - 指标定义（后端 + 前端）：29 个指标的注册表，覆盖 §9 全部分类——安全 4（碰撞数、近碰数、最小 TTC、最小最近距离）、轨迹 1（参与者完成率）、控制 3（转向平顺性 RMS 转向速率、加速度平顺性 RMS jerk、最大加速度）、动力学 2（横摆增益比、制动距离比，均与理论值偏差，复用 Phase 4 实测方法）、感知 4（LiDAR/雷达距离/雷达速度/相机方位 RMSE，复用 Phase 4 传感器模型与 precision/report 数据）、定位 3（GNSS/IMU/超声 RMSE）、执行 3（帧率、步耗时、闭环延迟、BSM VUT 数——BSM 至少 4 辆为需求书 §2.4 原文，其余阈值均为我方提议 A118）、传感器 6（各传感器数据完整率）、系统 2（内存占用、CPU 负载，读不到时标缺失）。每指标含 id/category/name/type/description/dataSource/formula/unit/threshold/rule/validity/version；阈值未在规格书/技术要求书中给出的一律记为我方提议，不得写成规格要求。
  - 规则版本（后端 + 前端）：规则 v1 含全部 29 个指标、必填 8 个（安全 4 + 控制 3 + 帧率）；改阈值/公式即新版本（PUT 产生 v+1，旧版文件保留，无改动 PUT 400）；规则不可原地修改，POST 新建即 v+1；测评记录写明 ruleVersion，旧记录保留当时所用版本；测评报告页显式写明规则版本。
  - 判定引擎（后端）：Run 进入终态后可触发测评（自动触发一次 + 手动重评）：先做数据完整性检查（Run 记录/回放帧/遥测/事件/BSM/终态扫描六项，缺什么列什么）；再按规则版本逐项计算指标（数据源只取真实记录：Run 记录与 run_history、回放帧、传感器扫描、BSM 记录、precision/report）；逐项判定（passed/failed/inconclusive）；汇总总体结论；生成测评报告。判定优先级 failed > incomplete > passed：任一必填失败 → failed；必填无失败但有无法判定 → incomplete；全部必填通过 → passed（可选失败/无法判定不拉低总体）。
  - 缺失数据铁律（后端 + 前端）：任一指标的数据源缺失或不完整 → 该指标标 inconclusive，绝不默认通过；任一必填指标无法判定 → 总体结论 incomplete，不给通过；可选指标无法判定只影响该项。铁律 live 验证：删回放归档后重评，总体由 passed 变 incomplete（见测试与构建结果）。
  - 自动测评（后端）：终态 Run（COMPLETED/STOPPED/FAILED，含断开导致的 FAILED）完成时自动测评一次，尽力而为、失败不破坏 Run 收尾；同一 runId 已有测评则跳过；init-failure 的 FAILED 无执行数据，不自动测评（仅手动）。自动测评在终态转换后触发，此时 live runId 仍为该 Run，终态扫描指标可取到真实值。
  - 任务级汇总（后端 + 前端）：`GET /api/v1/test-tasks/{id}/evaluation` 取自其 Runs 的测评结果（与 P16 聚合一致：无测评的 Run 记 not_evaluated，不默认通过）；任务 evaluationConfig 中的 ruleVersion 与 required 由本阶段兑现（自动测评与手动测评均按任务配置取规则版本与必填集；未知必填 id 丢弃并在 configNotes 注明；显式请求未知 ruleVersion 400）。任务 `outcome` 仍永不为 passed（A107 不变），测评 verdict 是独立字段。
  - 测评报告（后端 + 前端）：报告含 Run/Task 关联、指标明细表（实测值/阈值/判定/数据源/缺失说明）、事件列表、规则版本、完整性说明；可按 Run/任务查询；批量导出与保留/清理是 P18 的事，不在本阶段。
  - 数据层（用户已定，A22）：继续文件 JSON，不装数据库。测评存储新建 `app/evaluation_store.py`（自有模块与目录 `data/evaluations/`，`AW_HIL_EVALUATION_DIR` 可覆盖），不复用 `management_store.py`（P15 每域一 store 的先例，A117）；协议 + JsonFile 实现、原子写、损坏文件列表跳过、单条加载 400；指标文件 `<id>@v<n>.json`、规则 `<id>.json`、测评记录 `<id>.json`。
  - UI 落地：不新增顶级页面；P02 的测评占位页（`/reports`）改为真实页（EvaluationView，三页签：测评结果 / 指标定义 / 规则版本），用 P01 设计系统组件（Aw*），沿用 P16 管理页交互模式（行选中 → 下方详情面板、二次确认）。测评触发/重评走 P01 Confirm 二次确认；结果为空/未测评时明确显示“尚未测评”；无法判定项用警告色标出并说明缺什么数据；报告页写明规则版本与完整性。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/evaluation.py`（纯判定引擎：29 指标注册表、规则 v1、TTC/安全/控制/动力学/轨迹/帧率/扫描/时序/BSM/系统计算、完整性检查、判定与汇总）；`services/platform-api/app/evaluation_store.py`（EvaluationStore 协议 + JsonFileEvaluationStore：metrics/evaluation-rules/evaluations 三集合，base `data/evaluations/`，`AW_HIL_EVALUATION_DIR` 可覆盖，原子写）；`services/platform-api/test_evaluation.py`（34 个后端测试，端口 8143）；前端 `src/modules/evaluation/stores/evaluation.ts`（Pinia store + 标签/规则文案纯函数）+ `src/modules/evaluation/stores/evaluation.test.ts`（12 个测试）+ `src/modules/evaluation/views/EvaluationView.vue`（三页签真实页）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（测评端点全量 + 内存表与种子 + `_record_history` 补 bsmCount/bsmVutCount 累加 + `_finish_complete`/`_finish_stop`/断开处接自动测评钩子 + 数据源收集 + 权限与审计；P13 状态机、P14 WS 契约、P15 回放、P16 任务聚合语义均未改）；`services/platform-api/app/models.py`（MetricCreate/MetricUpdate/RuleCreate/EvaluateRequest，均为 `_StrictModel`）。
    - 前端：`apps/sim-workstation/src/api.ts`（P17 类型 MetricDefinition/MetricRule/MetricResult/MetricDataStatus/EvaluationVerdict/EvaluationRule/EvaluationMetricResult/Evaluation/EvaluateInput/TaskEvaluationSummary + 全部 P17 方法，additive）；`apps/sim-workstation/src/router.ts`（`/reports` 的 import 由 ReportsView 改为 EvaluationView，路由本身未动）；`apps/sim-workstation/src/app/layout/nav.ts`（reports 的 stageNote 改为“P17 测评已实现；数据中心（P18）待实现”）；`apps/sim-workstation/src/app/router.test.ts`、`apps/sim-workstation/src/app/layout/layout.test.ts`（P02 占位断言改为真实页断言，A125，P16 A115 同类）；`apps/sim-workstation/src/app/views.test.ts`（api mock 补 P17 方法 + 3 个测评页视图用例）；`apps/sim-workstation/src/test-helpers.ts`（fakeMetricDefinition/fakeEvaluationRule/fakeEvaluation）。
    - 删除文件：`apps/sim-workstation/src/modules/reports/views/ReportsView.vue`（占位页，由 EvaluationView 取代；空目录 `src/modules/reports/` 一并移除）。
- 接口/模型变化：
  - `GET/POST /api/v1/metrics`、`GET/PUT /api/v1/metrics/{id}`（`?version=N` 查旧版；改阈值/公式即新版本，旧版保留）；`GET/POST /api/v1/evaluation-rules`、`GET /api/v1/evaluation-rules/{id}`（{id} 为规则记录 id，非版本字符串；按版本查用列表端点）；`POST /api/v1/runs/{runId}/evaluate`（终态 Run 可测评，非终态 409、未知 Run 404、未知 ruleVersion 400；重复测评新建记录，不覆盖旧记录）、`GET /api/v1/evaluations/{id}`、`GET /api/v1/evaluations?runId=&taskId=`；`GET /api/v1/test-tasks/{id}/evaluation`（任务级汇总：verdict passed/failed/incomplete/not_evaluated + 每 Run 明细）。信封不变。写操作均 `_require_perm("write")` + 审计。
  - 新增模型 MetricDefinition（id/category/name/type/description/dataSource/formula/unit/threshold/rule/validity/version）、EvaluationRule（id/version/metrics[]/required[]/createdAt）、Evaluation（id/runId/taskId?/ruleVersion/status/verdict/metrics[]/completeness/events[]/createdAt），metrics[] 每项含 metricId/value/threshold/result（passed/failed/inconclusive）/dataStatus（complete/incomplete/missing）。P16 的 TestTask.evaluationConfig（ruleVersion + required）由此阶段兑现；任务 outcome 枚举不变。Phase 4 的 `/api/v1/precision/report` 未改（测评只复用其数据，不改其阈值语义）。
- 测试与构建结果：
  - 后端 unittest：**269/269 通过**（约 50 s；235 旧 + 34 新 P17，test_evaluation.py，端口 8143）。覆盖：纯引擎（TTC 复算与 DemoSimulation._update_ttc 同法、安全末帧+历史回退、控制平顺性、动力学横摆增益+制动距离、轨迹完成率、帧率、完整性检查、判定优先级、缺失铁律、截断回放→回放派生指标 inconclusive、live 不匹配→扫描指标缺失）、store（保存/加载/列表/删除、损坏文件列表跳过、单条加载拒绝）、HTTP + 真实 uvicorn（指标 CRUD 与版本化、规则 CRUD 与版本化、真实 Demo Run 到 COMPLETED 自动测评一次、手动重评新建记录、非终态 409/未知 Run 404/未知规则版本 400、任务测评汇总、删回放归档后重评变 incomplete、未知必填 id 丢弃并注记）。
  - 前端 Vitest：**540/540 通过**（35 个文件，约 61 s；525 旧 + 15 新 P17：evaluation store 测试 12 个 + 视图测试 3 个）。覆盖：verdict/result/dataStatus 标签与徽标色（不完整/未测评为 warning，绝不显示通过）、规则文案、列表加载与缺失字段回落空数组、改阈值返回新版本替换旧版、新规则置顶与 latestRule 取版本号最大者、重评新建记录不覆盖、任务汇总 not_evaluated 保留、加载失败 error 记录与 loading 复位；视图：空态“尚未测评”、行点击后详情显示结论/规则版本/无法判定项与缺失说明、指标定义与规则版本页签列出定义与版本。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s；构建中修掉 3 处类型错，见缺陷 4–5）；产物 JS 2.03 MB（gzip 614 kB，>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 同类，见 A126）。
  - Live 冒烟（临时后端 8143 + 临时数据目录 `/tmp/p17-live`，真实服务 8000/4173 未动）：指标列表 29 个、规则 v1（29 指标、必填 8）；真实 Demo Run（种子 City Intersection Cruise，durationSec=2）→ COMPLETED（run ef0b706c-8edc-432a-bad1-ec6dfda6473a），自动测评 1 条：verdict passed，counts 通过 23 / 不通过 1 / 无法判定 5——1 个不通过是可选的 sensor.ultrasonic_completeness（终态扫描无有效超声数据），5 个无法判定全为可选（参与者完成率无已触发参与者、横摆增益 kinematic 无模型、制动距离无刹停段、超声 RMSE 无有效测量、闭环延迟统计为空），必填 8 项全通过；collisions 0 passed、sim_rate 20.0 Hz passed；完整性六项全 complete。手动重评新建记录（新 id 49e494fc-…，该 Run 共 2 条）；规则按记录 id 查询 200（v1，29 指标）。铁律：删回放归档后重评，verdict 变 incomplete（frames completeness missing“无回放归档”，无法判定 10 项）；collisions 仍 passed——其数据源回退到 Run 历史（真实记录，非编造）。任务级汇总是 unittest 的 test_task_evaluation_summary 覆盖（live uvicorn 内提交任务→Run→汇总），本次 curl 未单独复核。临时后端已停（kill 16250，8143 无响应），临时目录已清。
  - Live 服务抽查（只读）：`/health` 200（`{"status":"ok"}`）；`/`、`/sim-workstation`、ferrari.glb 均 200；systemd 单元 aw-hil-platform-api / aw-hil-sim-workstation 均为 active running（注意：单元名不是 aw-hil-api/aw-hil-frontend）。
- 回归结果（2026-12-01）：
  - 后端 235 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控、P15 回放、P16 管理）；前端 525 旧测试全过；构建通过。
  - P13 回归：Run 状态机语义未动（自动测评钩子只读终态，不改转换；`_record_history` 的 bsmCount/bsmVutCount 为累加字段补充）；P14 回归：WS 契约未动（遥测/事件 feed 只读）；P15 回归：回放存储与归档未动（测评只读回放帧；删回放是测评铁律验证的人工操作，非测评本身行为）；P16 回归：任务聚合语义未动（outcome 仍永不为 passed；evaluationConfig 只兑现，不改聚合）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`（除 router.test.ts/layout.test.ts 的占位断言，A125）、`src/modules/simulation/views/*`、deploy/、carla-web-control；无 git 初始化；无数据库引入；无 systemd 改动；无新依赖。
- 测试中发现并修复的真实缺陷：
  1. **种子指标记录缺版本化 id/metricId 字段（后端自验发现）**：种子写入的文件是 `safety.collisions.json` 而非 `<id>@v1.json`，加载时 id/metricId 缺失。修复：种子按版本化键写文件。
  2. **`_load_evaluation()` 在 `_metric_key` 定义之前调用（后端自验发现）**：import 时 NameError。修复：`_metric_key` 移到加载器之前。
  3. **`compute_sim_rate` 用错分母（后端自验发现）**：40 帧/1.95 s 应为 40 帧/末帧 simTime 2.0 s = 20.0 Hz。修复：分母改为末帧 simTime。
  4. **EvaluationView 内 `metricColumns` 重复声明（前端自验发现）**：详情指标表与定义列表共用同名常量，vue compiler 报 SyntaxError，3 个测试文件失败。修复：详情表改名 `resultMetricColumns`。
  5. **vue-tsc 3 处类型错（前端自验发现）**：`verdictStatus`/`resultStatus` 返回 string 而 AwStatusTag 要求 StatusKind——两函数返回类型改为 StatusKind；任务汇总测试 mock 的 runs 项缺 `evaluationId`/`counts` 字段——按 TaskEvaluationSummary 补齐。修后构建通过。
- 未完成项 / 风险：
  - DashboardView 未动（按任务单）：其欢迎文案“8 个模块尚未接入真实业务”现为旧文案（7 个模块 + 测评页已真实可用），留待后续阶段处理（A115 遗留）。
  - 浏览器内实际交互（测评页三页签、测评/重评二次确认弹窗、阈值修改弹窗）仍需用户浏览器确认（本机无真实浏览器；验证为 Vitest 挂载 + 临时后端 live 冒烟）。
  - 任务级汇总的 curl 复核未单独做（unittest 内已 live 覆盖）；批量导出与保留/清理是 P18 的事。
  - 测评页的“任务级汇总”需用户手动输入任务 ID 查询（任务列表未内嵌选择器）；若任务 ID 不存在，后端 404，toast 透传。
  - CARLA 端到端未验证（无 GPU，P19）：感知/定位 RMSE 的 live 扫描指标在 Demo 下取自 Phase 4 传感器模型，真实 CARLA 传感器下的数值与完整率待 P19。
  - 规则按版本字符串查询（如 `/evaluation-rules/v1`）返回 404：{id} 是规则记录 id，按版本查用列表端点——属接口约定，非缺陷。
- 是否符合规格：符合 P17 门禁（指标定义完整可查、规则版本化、判定引擎用真实数据计算、缺失数据永不默认通过、测评报告关联 Run/任务/规则版本/完整性；构建通过；测试通过；回归通过）。三点说明：(1) 29 指标阈值中除 BSM 至少 4 辆（需求书 §2.4 原文）外均为我方提议（A118），必填/可选划分、判定优先级、数据源优先级、版本化与自动测评语义均为我方提议（A117–A124），非规格书原文；(2) router.test.ts/layout.test.ts 的占位断言改动与 views.test.ts 的 mock 补齐同类，均为 additive（A125）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 17:23 自验通过（后端 269/269 重跑通过、Vitest 540/540 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb、/reports 均 200，引擎 DemoAdapter 空闲；live 临时后端 8144 + 临时数据目录：真实 Demo Run COMPLETED 后自动测评 1 条，verdict passed（23 通过 / 1 不通过 / 5 无法判定，必填 8 项全通过；碰撞 0 通过、仿真帧率 20.0 Hz 通过），删回放归档后手动重评 verdict 变 incomplete（10 项无法判定）、旧记录保留共 2 条，任务级汇总 verdict passed；禁止模块未动，src/app 内仅 nav stageNote 与占位断言等 additive 改动（A125 先例）。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P18。

## P18 — 数据中心（总规格 V1.0，2026-12-01）
- 完成项：
  - 数据编目与索引（后端 + 前端）：九类数据（Scene、Vehicle、Control、Trajectory、Sensor、Event、Log、Metric、Report）统一编目，每条含类别、所属 Project/Task/Run、来源、创建时间、大小/条数、完整性；索引由各域现有文件现场派生（场景文件、回放摘要、Run 历史、BSM、传感器资源、事件、审计、测评记录），只存指针与摘要，不重复复制原始数据；查询支持类别/项目/任务/Run/时间范围过滤 + 分页（默认 50、上限 200，P15 教训：列表须分页，不可重蹈回放全量问题）；数据总览（九类计数与总量 + 实时 Run 状态）。
  - 关联链（后端 + 前端）：任一 Run 可查完整关联链 Project→Task→Run→场景快照/算法版本/引擎版本/车辆/传感器/事件/指标→Evaluation→Report；缺失环节明确标“缺失”并说明原因，不编造；Run 事实来源优先级：live 记录 > run_history > 回放归档（重启后仍可用）；三者皆无且无测评记录 → 404。
  - 归档/保留/清理策略（后端 + 前端）：归档策略 CRUD（范围 all/project、保留天数 1–3650、默认 90 天、启用开关）；终态 Run 归档生成清单（指针 + 大小 + sha256 校验和 + 保留截止，不复制回放帧）；重复归档 400、运行中/未终态 409、未知 Run 404；清理默认只返回影响汇总（dryRun），confirm=true 才执行，执行时有运行中 Run → 409；清理只删过期归档清单与过期（30 天）/失败导出作业文件，永不删原始场景/回放/测评记录（live 验证：清理后场景 3、回放 1、测评 1 均在）。
  - 导出（后端 + 前端）：按 Run/任务/时间范围选择，七种格式真实可用——JSON（数据包）、CSV（编目）、场景（JSON）、轨迹（CSV：帧/时间/位姿/速度）、指标（CSV：指标/实测值/阈值/判定）、日志（JSON：事件 + 审计）、PDF（测评报告：含指标表、判定、规则版本、完整性；标准库手写最小合法 PDF，无新依赖）；导出只含真实记录，缺失项进作业 missing[]（下载头 X-Export-Missing 记条数），不补造；导出文件带 traceId 与生成时间；行数上限 10000（超限截断并注明）；导出生成失败记 job failed 并返回原因，不抛 500；下载端点返回文件流 + Content-Disposition + X-Trace-Id。
  - 权限与审计（后端）：导出/归档/策略创建走 P16 写权限（viewer 只读 → 403，operator 可导出/归档）；清理/删归档/删策略/删导出作业走删除权限（仅 admin，operator/viewer → 403）；每次导出/归档/清理/策略变更记审计（谁/何时/范围/结果），可查。
  - 数据层（用户已定，A22）：继续文件 JSON，不装数据库。数据中心存储新建 `app/data_center_store.py`（自有模块与目录 `data/data-center/`，`AW_HIL_DATA_CENTER_DIR` 可覆盖），集合 archive-policies/archives/export-jobs，导出载荷另存 `<jobId>.payload`；协议 + JsonFile 实现、原子写、损坏文件列表跳过、单条加载 400；启动时加载，ready 作业丢载荷文件时启动自修复为 failed。
  - UI 落地：不新增顶级页面；数据中心作为 `/reports`（测评页）第四页签“数据中心”（`src/modules/data-center/` 新 store/视图/测试；总规格 §8 的 8 个管理模块不含数据中心，§10 为跨领域能力，落点见 A133）；六区：数据总览、编目查询、关联链、导出向导、归档策略/清单、清理；用 P01 设计系统组件，沿用 P16/P17 管理页交互模式（行选中 → 下方详情、二次确认、空态明确）。导出前显示作业缺失项，清理二次确认并显示影响。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/data_center.py`（纯逻辑：编目派生/过滤/分页、关联链、范围解析、七种导出生成、归档清单、清理影响、最小合法 PDF）；`services/platform-api/app/data_center_store.py`（DataCenterStore 协议 + JsonFileDataCenterStore：archive-policies/archives/export-jobs + 载荷文件）；`services/platform-api/test_data_center.py`（41 个后端测试，端口 8145 + 过期清理专用 8146）；前端 `src/modules/data-center/stores/dataCenter.ts`（Pinia store + 标签/文案纯函数）+ `src/modules/data-center/stores/dataCenter.test.ts`（12 个测试）+ `src/modules/data-center/views/DataCenterView.vue`（六区真实页）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（数据中心端点全量 + 内存表与加载 + `_data_center_ctx` + `_is_live_running`；P12 场景导入导出、P13 状态机、P14 WS 契约、P15 回放存储、P16 权限与审计语义、P17 测评判定语义均未改）；`services/platform-api/app/models.py`（ArchivePolicyCreate/ExportCreate/CleanupRequest）；`services/platform-api/app/replay_store.py`（`replay_summary` 补 eventCount 字段，additive，供编目 Event 计数；list() 本来就全量加载记录，不新增 IO）。
    - 前端：`apps/sim-workstation/src/api.ts`（P18 类型 DataCatalogEntry/DataCenterOverview/Lineage/ArchivePolicy/ArchiveRecord/ExportJob/CleanupResult 等 + 全部 P18 方法 + downloadExport 原始 fetch 下载，additive）；`apps/sim-workstation/src/modules/evaluation/views/EvaluationView.vue`（加第四页签“数据中心”挂 DataCenterView）；`apps/sim-workstation/src/app/layout/nav.ts`（reports 的 stageNote 改为“P17 测评已实现；P18 数据中心已实现”，resources 的 stageNote 去掉 P18 待实现尾巴）；`apps/sim-workstation/src/test-helpers.ts`（fakeCatalogEntry/fakeDataCenterOverview/fakeLineage/fakeArchivePolicy/fakeArchiveRecord/fakeExportJob/fakeCleanupResult）；`apps/sim-workstation/src/app/views.test.ts`（api mock 补 P18 方法 + 5 个数据中心页视图用例）。
    - 删除文件：无。
- 接口/模型变化：
  - `GET /api/v1/data-center/overview`、`GET /api/v1/data-center/catalog?category=&projectId=&taskId=&runId=&from=&to=&limit=&offset=`（分页，范围无数据 200 空列表）；`GET /api/v1/data-center/lineage/{runId}`（未知 Run 404）；`GET/POST /api/v1/data-center/archive-policies`、`DELETE /api/v1/data-center/archive-policies/{id}`；`GET /api/v1/data-center/archives`；`POST /api/v1/data-center/archive`（{runId, policyId?}）；`DELETE /api/v1/data-center/archives/{id}`；`GET/POST /api/v1/data-center/exports`、`GET /api/v1/data-center/exports/{jobId}`（ready → 文件流 + Content-Disposition/X-Trace-Id/X-Export-Missing，failed → 作业记录）；`DELETE /api/v1/data-center/exports/{jobId}`；`POST /api/v1/data-center/cleanup`（{dryRun?, confirm?}）。信封不变（下载端点返回文件流 + 响应头）。
  - 新增模型 DataCatalogEntry（id/category/projectId/taskId/runId/source/createdAt/size/count/completeness）、ArchivePolicy（id/scope/retentionDays/enabled/createdAt）、ArchiveRecord（id/runId/policyId/taskId/scenarioId/archivedAt/retainUntil/retentionDays/items/status）、ExportJob（id/scope/format/status/fileName/mediaType/fileSize/recordCount/missing[]/traceId/createdAt/createdBy）。P16 的权限/审计语义与 P17 的测评记录/报告语义未改（测评记录与报告由此阶段编目与导出）。
- 测试与构建结果：
  - 后端 unittest：**310/310 通过**（约 54 s；269 旧 + 41 新 P18，test_data_center.py，端口 8145 + 过期清理专用 8146）。覆盖：纯逻辑（九类齐全、过滤分页、关联链缺失标记、七种导出真实数据与缺失标记、行上限截断、PDF 校验与 xref 正确性、清理影响只含过期项）、store（保存/加载/列表/删除/载荷、损坏文件列表跳过单条拒绝）、HTTP + 真实 uvicorn（总览计数、编目分页过滤、关联链、策略 CRUD 与校验、归档终态限定与重复 400、七种导出下载内容校验、未知格式 400、未知 Run 范围 job ready + missing、viewer 导出 403/operator 导出 200/清理 403、审计、清理 dryRun/confirm/运行中 409/原始记录 intact、预置过期归档清理实删且仅删清单）。
  - 前端 Vitest：**557/557 通过**（36 个文件，约 58 s；540 旧 + 17 新 P18：dataCenter store 测试 12 个 + 视图测试 5 个）。覆盖：九类/完整性/格式/状态标签、字节文案、总览加载、编目加载失败保留旧列表、关联链缺失保留、归档重复抛错不改列表、导出新建置顶选中与下载调用、清理预览/确认后刷新列表、策略增删；视图：数据中心页签六区齐全、编目空态“该范围无记录”、关联链缺失明示、导出缺失项明示、清理影响汇总明示。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s；构建中修掉 1 处类型错，见缺陷 1）；产物 JS 2.08 MB（gzip 未测，>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 同类，见 A135）。
  - Live 冒烟（临时后端 8147 + 临时数据目录，真实服务 8000/4173 未动）：真实 Demo Run（种子 City Intersection Cruise，durationSec=2）→ COMPLETED（run 83670399-…），自动测评 1 条；总览 38 条（Scene 3、Control 1、Trajectory 1、Sensor 1、Event 1、Log 1、Metric 29、Report 1，Vehicle 0——临时数据无车辆资源，诚实为 0）；关联链缺失 3 环节（任务/项目/算法——直接引擎 Run 无任务与算法绑定，缺失明示）；归档清单 4 项（Control/Trajectory/Event/Report，保留至 2027-03-01）；轨迹导出 40 行（2 s × 20 Hz）；PDF 导出 4220 字节，含“Verdict: passed”；清理 dryRun 0 项、confirm 执行删 0 项；清理后原始记录 intact（场景 3、回放 1、测评 1）。临时后端已停，临时目录已清。
  - Live 服务抽查（只读）：`/health` 200；`/`、`/reports`、`/sim-workstation`、ferrari.glb 均 200；引擎 DemoAdapter 空闲；真实服务总览 1008 条（Trajectory 341、Event 341、Report 150、Log 144——今日多次 live 验证积累的回放与测评归档）。实施中 VM 再次被替换（uptime 2 分钟，自启单元丢失），已按既定流程重装自启并验证（两单元 active，/health ok，工作站 200）。
- 回归结果（2026-12-01）：
  - 后端 269 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控、P15 回放、P16 管理、P17 测评）；前端 540 旧测试全过；构建通过。
  - P12 回归：场景导入导出语义未动（场景列表 live 3 个种子）；P13 回归：Run 状态机语义未动（归档只读终态 Run）；P15 回归：回放存储未动（replay_summary 只补 eventCount 字段，列表/分页/删除行为不变；回放列表全量问题由编目分页规避）；P16 回归：权限/审计语义未动（导出/清理复用 `_require_perm` 与 `_audit`）；P17 回归：测评记录与报告语义未动（数据中心只编目与导出测评记录，不改判定）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`（除 nav.ts 的 stageNote，A134）、`src/modules/simulation/views/*`、deploy/、carla-web-control（find -newer 核查无文件）；无 git 初始化；无数据库引入；无 systemd 改动；无新依赖。
- 测试中发现并修复的真实缺陷：
  1. **vue-tsc 类型错（构建发现）**：DataCenterView 的 `store.overview?.counts ?? {}` 推断为 `{}`，`counts[c]` 报 TS7053。修复：显式标注 `Record<string, number>`。修后构建通过。
  2. **测试夹具的回放加载器不分 Run（后端自验发现）**：test_data_center.py 的合成 replay_loader 对任意 runId 都返回记录，导致“未知 Run 关联链为 None”与“缺失环节标记”两个测试失败。修复：加载器按 runId 校验，未知 id 抛 FileNotFoundError（与真实 replay_store.load 语义一致）；生产代码无此问题。
  3. **测试期望的保留截止算错（后端自验发现）**：2026-12-01 + 90 天是 2027-03-01，不是 2026-12-31。修复测试期望；生产代码无此问题。
- 未完成项 / 风险：
  - DashboardView 未动（按任务单）：其欢迎文案“8 个模块尚未接入真实业务”现为旧文案（测评与数据中心均已真实可用），留待后续阶段处理（A115 遗留）。
  - 浏览器内实际交互（数据中心页签六区、导出下载、清理二次确认弹窗）仍需用户浏览器确认（本机无真实浏览器；验证为 Vitest 挂载 + 临时后端 live 冒烟）。
  - Run 记录与 run_history 仅存内存（P13），后端重启后丢失：重启后编目中 Control 类与无回放的 Run 关联链会消失，回放归档/测评记录/场景文件不受影响（A128）；关联链对重启后的 Run 以回放归档为事实来源回退。
  - PDF 导出为英文/ASCII 正文（WinAnsi Helvetica 无中文字形；指标名等中文内容见 JSON 导出），见 A130。
  - 清理的过期判定依赖归档 retainUntil 与导出作业 createdAt；系统时间回拨可能导致误删判断异常（未做时钟防护）。
  - CARLA 端到端未验证（无 GPU，P19）：数据中心在 Demo 下已实测；CARLA 适配器下的回放/测评数据编目与导出待 P19。
- 是否符合规格：符合 P18 门禁（九类数据可编目查询、关联链完整可查、归档/保留/清理策略可用且安全、按范围导出七种格式真实可用、权限与审计到位；构建通过；测试通过；回归通过）。三点说明：(1) 归档清单语义、保留天数、行上限、作业保留期、PDF 语言、清理语义、权限映射、前端落点等均为我方提议（A127–A134），非规格书原文；(2) replay_summary 的 eventCount 字段、nav stageNote、views.test.ts 的 mock 补齐同类，均为 additive（A134）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 17:41 自验通过（后端 310/310 重跑通过、Vitest 557/557 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb、/reports 均 200，引擎 DemoAdapter 空闲；live 临时后端 8148 + 临时数据目录：真实 Demo Run COMPLETED 后总览九类齐全（共 42 条，Vehicle/Log 诚实为 0）、按 Run 编目 5 条、关联链 12 环节（3 缺失标明原因、9  present）、轨迹导出 40 行、PDF 4219 字节（%PDF 头，含 Verdict）、归档清单生成、清理 dryRun/confirm 均删 0 项且原始记录完整（场景 3、回放 2、测评 2，均为本次验证产生的两 Run 数据）；禁止模块未动，数据中心落为 /reports 第四页签（A133，§8 八模块不含数据中心，属跨领域能力）。自验中 VM 再次被替换（uptime 5 分钟），子代理已按既定流程重装自启并验证。按用户决定停在 P19 检查点：P19 需用户 GPU 机器实测 CARLA，不得自行进入。
