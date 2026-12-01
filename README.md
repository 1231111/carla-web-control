# AW-HIL 自动驾驶人工智能在环测试平台 — 虚拟仿真工作站（可运行 Demo 闭环）

> 依据：`docs/PRODUCT_SPEC.md`（规格书 v1.0）。本次交付：**Phases 0–5 + Demo 闭环**（Phase 4 为精度升级，Phase 5 为真实 CARLA 接入，见 `docs/progress.md`）。
> 工作站是独立全屏窗口（`/sim-workstation`），不是管理端里的普通页面。
> **Demo 模式下所有仿真数据均为 DEMO 数据，未接入真实 CARLA，不得作为真实测试结果。CARLA 模式需在带 GPU 的机器上接通 CARLA 服务器后才有真实数据。**

## 快速开始（本地运行）

前置：Python 3.12、Node 24 / npm 10。本仓库已在 `~/workspace/aw-hil/.venv` 建好 Python 虚拟环境（含 fastapi 0.165.0、uvicorn、websockets）。

```bash
# 1) 后端 — 端口 8000
cd services/platform-api
./run.sh
# 或：../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2) 前端开发服务器 — 端口 5173（Vite 代理 /api、/ws 到 8000）
cd apps/sim-workstation
npm install        # 首次
npm run dev        # 打开 http://localhost:5173/sim-workstation

# 或使用已构建产物（端口 4173）
npm run build
npm run preview -- --port 4173 --host
# 打开 http://localhost:4173/sim-workstation
```

## 一键启动（Windows）

```bat
start_all.bat        :: Demo 模式（默认，不用 GPU）
start_all.bat carla  :: CARLA 模式（先起本机 CARLA 0.9.16，再起后端自动连接）
```

双击即用：自动检查 Python 3.12 / Node 24，首次自动建虚拟环境、装后端依赖和前端依赖；后端 :8000、前端 :5173 各开一个窗口，跑起来后自动打开浏览器。CARLA 模式默认找 `D:\CARLA\CARLA_0.9.16\CarlaUE4.exe`（可用 `CARLA_ROOT` 环境变量改位置）。停止请关闭对应的窗口。

## Docker 运行（2026-11-28 新增）

```bash
# 从仓库根目录
docker compose -f deploy/docker-compose.yml up --build
# 打开 http://localhost:4173/sim-workstation（后端 :8000）
```

注意：`vite preview` 之前没有代理，容器里的工作站（:4173）收不到 `/api`、`/ws`——这次补了 `preview.proxy`，由环境变量 `VITE_BACKEND_URL`（compose 里设为 `http://platform-api:8000`）指向后端容器。本地 `npm run preview` 不受影响，仍默认 `http://localhost:8000`。**本机没有 Docker，所以 `docker compose up` 还没跑过**，在一台有 Docker 的机器上跑通后请把结果记到 `docs/progress.md`。

## 打开工作站

- 开发：`http://localhost:5173/sim-workstation`
- 预览构建：`http://localhost:4173/sim-workstation`
- 打开后工作站自动：连接 DemoAdapter → 启动 Run（默认 14 辆 NPC、种子 42）→ 打开 WebSocket 接收状态。
- 顶部工具条可 Run / Pause / Step / Stop / Restart、Connect / Disconnect、全屏；左/中/右三栏均可折叠，布局比例可在顶部调节（左栏 40–60%）。
- **Set Emergency 需二次确认**；确认后进入紧急停车（MRM Active），用控制区的 Reset/Clear 恢复。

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
