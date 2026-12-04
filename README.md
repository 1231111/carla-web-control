# AW-HIL 自动驾驶人工智能在环测试平台

> 当前依据为根目录 `PRODUCT_SPEC.md`、原始招标需求及技术评分设计。按 CARLA、引擎网关、平台服务、算法插件分阶段交付。
> 工作站是独立全屏窗口（`/sim-workstation`），不是管理端里的普通页面。
> **真实工作站读取既有引擎服务8001；管理业务服务8000中的Demo Run单独标识。引擎离线时真实工作站显示未连接，不自动改用演示数据。**

两个端口是同一平台内的职责隔离：8000负责场景/算法版本、Task/Run编排、测评和数据；8001独占CARLA世界、传感器、时钟和车辆控制。这样仿真故障不必同时停止管理服务。用户只访问Vue5173；后端互调不要求打开两个平台页面。当前正收敛历史重复运行逻辑，8000不再通过旧CARLAAdapter认领8001世界。

新建任务可选择 CARLA 网关或 Demo。当前 Windows 启动器启用网关 Run 与同步步进，实际每次运行仍需绑定场景与算法版本并通过来源核验。

## Vue 多页面主平台

- 管理首页为 `http://127.0.0.1:5173/`。Windows 一键启动默认打开 `/sim-workstation`。
- 独立页面：项目、场景库、车辆模型、传感器、道路与环境、算法、测试计划、任务、真实仿真、车辆运行、云控协同、测评结果、指标、规则、报告、数据中心、资源监控、用户审计和技术需求追踪。
- 真实工作站：`http://127.0.0.1:5173/sim-workstation`。原生Vue驾驶图/同帧检测、三维点云、SUV示意、驾驶HUD和六类传感器；无管理侧栏，不依赖旧React页面5174。首页、车辆运行页和工作站共享同一实时store。
- 真实车辆控制：`/closed-loop`，显式手动控制/自动驾驶操作复用既有8001接口；进入或刷新页面只订阅当前会话，不连接/切图/生成车辆/启动Run。
- 场景草稿编辑：`/scenario-editor`；管理服务Demo Run：`/demo-run-control`。两者与当前真实会话分别标识；草稿保存或管理Demo Run不自动改变真实世界，也不自动绑定管理任务/测评。
- 原始招标条款与软件/硬件/交付边界：`/requirements`；来源和实施分解见 `docs/tender/2026-12-03/`。
- 本地权限模式使用现有身份头，不是正式登录认证。ROS/TCP/UDP真实算法执行、云控注入与指令捕获、完整行业标准交换及硬件性能仍按条款登记为未接入/待实测。
- 同源代理：`/api/*`、`/ws/*`到管理服务8000；`/engine-api/*`、`/engine-ws`到既有真实服务8001的`/api/*`、`/ws`。可用`VITE_BACKEND_URL`及`VITE_ENGINE_BACKEND_URL`设置目标，dev和preview都适用。不要调用8000旧真实适配器接管8001当前世界，其连接可能加载地图并改变同步模式。

## 快速开始（本地运行）

Windows 请双击仓库根目录的 `start_all.bat`。下方手工命令供单服务开发使用。

相机检测默认`YOLOX-S/640`、CPU4线程（`AISTAR_CAMERA_MODEL=yolox_s`、`AISTAR_CAMERA_INTRA_THREADS=4`）；可显式选`yolox_nano`基线，缺模型/校验失败不会静默回退。官方权重下载：`.venv312\Scripts\python.exe backend\infrastructure\perception\download_model.py --model yolox_s`。此前用户授权重启后已真实观察到S640检出车前行人；本轮维护停止后的恢复状态需重新核对，不能把历史在线结果当作当前已运行。

模型对照、实测耗时和运行边界见`docs/verification/model-upgrade-2026-12-04/repair-report.md`。微调尚缺审核数据/训练权重/训练环境；离线数据门禁及模板在`backend/infrastructure/perception/training/`，不使用检测预测冒充训练真值。

前置：Python 3.12、Node 24 / npm 10。本仓库已在 `~/workspace/aw-hil/.venv` 建好 Python 虚拟环境（含 fastapi 0.165.0、uvicorn、websockets）。

```bash
# 1) 后端 — 端口 8000
cd services/platform-api
./run.sh
# 或：../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2) 保持既有真实引擎服务8001运行；不要用8000旧适配器重复连接同一世界
# 3) 前端开发服务器 — 端口 5173（管理代理8000，真实引擎代理8001）
cd apps/sim-workstation
npm install        # 首次
npm run dev        # 管理首页 http://localhost:5173/；独立工作站 /sim-workstation

# 或使用已构建产物（端口 4173）
npm run build
npm run preview -- --port 4173 --host
# 打开 http://localhost:4173/；独立工作站 /sim-workstation
```

## 一键启动（Windows）

```bat
start_all.bat
start_all.bat --check
start_all.bat demo
start_all.bat carla-only
```

双击或指定 `carla` 会依次检查并补起 CARLA 引擎（2000）、执行网关（8001）、管理服务（8000）和 Vue 工作站（5173）。两条同源 API 路由通过后打开工作站。重复运行会复用健康服务。管理服务与工作站也可在引擎启动失败时单独启动，终端会显示失败项。空地图就绪后可在工作站创建自车。启动器不会创建 Run。

`--check` 只显示就绪情况和占用进程。`--no-browser` 跳过打开浏览器。`demo` 只启动业务服务和工作站并打开管理首页，`carla-only` 仅启动或复用引擎。

本地需要 Windows、Python 3.12、Node.js 及 CARLA 0.9.16。默认引擎目录为 `D:\CARLA\CARLA_0.9.16`，可通过 `CARLA_ROOT` 指定。每项服务的日志位于 `%LOCALAPPDATA%\AI-STAR\runtime\logs`。启动器在本地运行目录维护服务间凭证和会话恢复清单，可恢复已记录的世界、自车和传感器。遇到身份无法确认的端口占用，控制台会显示占用进程和失败项。

## Docker 运行（2026-11-28 新增）

```bash
# 从仓库根目录
docker compose -f deploy/docker-compose.yml up --build
# 打开 http://localhost:4173/；独立工作站 /sim-workstation（后端 :8000）
```

`vite preview`配置与dev相同的代理：管理目标由`VITE_BACKEND_URL`指定，真实服务目标由`VITE_ENGINE_BACKEND_URL`指定。容器必须把真实目标设置为可达的既有8001服务，容器内127.0.0.1不是Windows宿主。现有compose尚未验证完整真实链路，不能把本机Vue验证当成Docker部署通过。

## 打开工作站

- 开发：`http://localhost:5173/sim-workstation`
- 预览构建：`http://localhost:4173/sim-workstation`
- 打开后仅GET现有状态并订阅WebSocket，不重建世界、车辆、相机或其它传感器。
- 左侧真实驾驶图与同帧检测，右侧真实点云及真值辅助，底部六卡可折叠；详细点云设置、俯视/复位/相机标定入口可用。
- 点击“车辆运行控制”可在工作站内绑定场景、选择算法并启动 Run。

## CARLA 工作站与功能基准（R02d 历史记录）

CARLA控制留在[工作站](http://127.0.0.1:5173/sim-workstation)页内，顶栏“车辆运行控制”展开可收起面板，提供引擎连接、车辆控制及统一Run/有界PID功能基准，不再跳回管理平台。所有操作显式触发；PID使用道路/Actor真值，非被测AI。

8001已实际恢复原CARLA世界与S640；新原生场景捕获/70项准备在现场只读通过。8000启动及8001加载后续R02d代码的重载被工具审批拒绝，当前健康8001仍为首次恢复的观察版本，正式闭环未完成加载。具体命令见[恢复说明](docs/technical-design/2026-12-04/manual-recovery.md)，实现与证据见[R02d报告](docs/technical-design/2026-12-04/r02d-report.md)。不能把隔离PID闭环当现场执行、外部AI、20Hz或实物HIL验收。

## 技术设计重构 R02c（历史切片，2026-12-04）

业务8000与CARLA网关8001继续隔离，Vue5173为统一入口。代码已接入共享世界写入门禁、不可变Run绑定、显式初始化/启动/暂停/单步/停止/释放及未知响应只读对账；真实目标不走Demo计时、录制或测评。

执行默认关闭。本轮只做代码和进程内验证，8000/8001尚未恢复监听；此前自动审批拒绝新版后台启动（仅返回`blocked by policy`），未重试。手动恢复见[恢复说明](docs/technical-design/2026-12-04/manual-recovery.md)。

**真实场景准备尚未通过。** 当前Town10HD_Opt及部分原生动力学、环境、噪声/传感器字段尚无完整映射，准备阶段会明确拒绝；隔离profile正例不代表现有场景已可执行。外部算法闭环、20Hz性能、原始归档和实物HIL仍未完成。接口、部署开关及限制见[R02c协议](docs/technical-design/2026-12-04/r02c-interface.md)和[阶段报告](docs/technical-design/2026-12-04/r02c-report.md)。

## 验证方法

```bash
# 后端冒烟
curl -s http://localhost:8000/health
curl -s http://localhost:8000/api/v1/engine/status
curl -s -X POST http://localhost:8000/api/v1/engine/connect \
  -H 'Content-Type: application/json' -d '{"adapter":"demo"}'
curl -s -X POST http://localhost:8000/api/v1/engine/run/start \
  -H 'Content-Type: application/json' -d '{"seed":42,"npcCount":14,"timeScale":1}'
curl -s http://localhost:8000/api/v1/engine/run/state
# 预期：status=running，frameId 递增，collisions=0，nearMisses=0，
# TTC 为真实数值或 null（随最近 NPC 变化），不是固定值。
```

WebSocket：`ws://localhost:8000/ws/v1/run/{runId}`，连接后先收到 `snapshot`，随后约 10 Hz 的 `state` 消息。

完整验证记录见 `docs/progress.md`。

## 目录结构

```text
aw-hil/
  apps/sim-workstation/      # Vue 3 + TS + Vite 工作站（/sim-workstation）
    src/api.ts               # REST + WebSocket 客户端
    src/views/Workstation.vue
    src/three/driverView.ts  # 左：Three.js 驾驶视口
    src/three/lidarView.ts   # 右：Three.js LiDAR BEV 点云
    src/components/ControlPanel.vue  # 中：Autoware 控制区
  services/platform-api/     # FastAPI 后端
    app/main.py              # /api/v1 + /ws/v1/run/{runId} + /api/v1/precision/*
    app/simulation.py        # SimulatorAdapter / DemoAdapter / DemoSimulation
    app/carla_adapter.py     # Phase 5: 真实 CARLA 适配器 (carla 0.9.16)
    app/dynamics.py          # Phase 4: 3 自由度自行车模型（1 ms 子步）
    app/sensors.py           # Phase 4: LiDAR/雷达/摄像头模型 + 误差统计
    app/models.py
    test_precision.py        # Phase 4 测试（标准库 unittest，16 个测试）
    test_carla_adapter.py    # Phase 5 测试（标准库 unittest，14 个测试）
  docs/                      # PRODUCT_SPEC.md / progress.md / assumptions.md / requirements-matrix.md / architecture-carla.md
  deploy/docker-compose.yml  # Dockerfiles 已提供（2026-11-28）；`docker compose up` 本机未验证（本机无 Docker），见 docs/progress.md
  deploy/carla/              # Phase 5: CARLA 服务器 compose + 部署说明（需 GPU 机器）
```

## Phase 4 — 精度升级（2026-11-30）

- **动力学**：自车可切换为 3 自由度自行车模型（`POST /engine/run/start {"dynamicsModel":"bicycle"}`，默认 `kinematic` 保持旧行为）；稳态横摆增益与解析值偏差 0.0%，制动距离符合 v²/(2·μ·g·0.8)（μ=0.8 时 5.09 m，μ=0.3 时 13.59 m）。
- **传感器**：`POST /api/v1/precision/sensors/config` 配置 LiDAR/雷达/摄像头参数与故障；`POST /api/v1/precision/sensors/scan` 输出真值、测量值与误差统计；零噪声时误差全为 0。
- **精度报告**：`GET /api/v1/precision/report`（摩擦/动力学/传感器误差/确定性/步耗时/BSM）；`GET /api/v1/precision/determinism`（同种子两次运行逐帧哈希比对）；BSM 导出 `GET /api/v1/precision/bsm/export?format=json|csv`（每步 5 个 VUT）。
- **验证**：`cd services/platform-api && ../../.venv/bin/python -m unittest test_precision -v`（16 测试通过）。精度阈值除需求书原文数值（摩擦 0.1–0.9、≥4 VUT、60fps 为硬件要求）外均为我方提议，见 `docs/assumptions.md` A13–A16。

## 关键实现（Demo 闭环）

- **固定步长仿真**：后端 `dt=0.05 s`，种子可复现；自车沿城市路口航向跟随（北向进路口左转），NPC 四车道。
- **真实碰撞避免**（针对早期原型的穿行缺陷）：NPC 按车道以“车长 + ≥3 m”间距出生；同车道跟驰制动、不超车穿行；红绿灯（24 s 周期）真实停车；路口按相位/到达时间让行；TTC 由真实最近 NPC 距离与相对速度计算；碰撞/近碰记为事件。
- **摩擦**：路面附着系数 0.1–0.9，最大减速度 = μ·9.81·0.8，低附着制动距离显著变长。
- **CARLA**：真实适配器已实现（`app/carla_adapter.py`，Phase 5）：同步模式 0.05 s、Tesla Model 3 自车、TrafficManager NPC、32 线 LiDAR/摄像头/雷达/GNSS/碰撞传感器、BSM、坐标换算；`POST /engine/connect {"adapter": "carla", "host", "port", "mapId"}`。版本锁定 0.9.16。**端到端实跑待 GPU 机器验证**（本 VM 无 GPU、无 CARLA 服务器），部署与验证清单见 `deploy/carla/README.md`，架构见 `docs/architecture-carla.md`。

## 已知限制（详见 docs/progress.md）

- 自车路线为路口小方块循环（约 5–13 秒/圈，取决于红绿灯等待），不是 44 秒大环线；下一阶段应改为带渲染网格的大街区环线或 44 秒出入回路。
- 内存存储（无 Postgres/Redis/MinIO）、无登录/RBAC、无 ROS/ROS 2。Docker 镜像定义已提供（Dockerfile + compose），但 `docker compose up` 尚未在有 Docker 的机器上跑过；CARLA 服务同样未跑过（需 GPU 机器）。
- 本机 headless Chromium 因 Hatch WebGL 域策略无法启动，未能做浏览器内截图验证（见 progress.md）。
