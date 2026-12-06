# CARLA 服务器部署说明（Phase 5）

AW-HIL 平台通过 CARLA Python API（端口 2000）连接 CARLA 服务器。
CARLA 本身（Unreal Engine）是独立服务，需要一台带 NVIDIA GPU 的机器。
**这台 VM 没有 GPU、没有 CARLA 服务器，所以以下步骤都没有在这里跑通过**——
请在带 GPU 的机器上执行，并把结果告诉我。

## 1. 硬件与软件要求

| 项目 | 要求 |
| --- | --- |
| GPU | NVIDIA RTX 3000 及以上；显存 ≥ 12 GB（CARLA 1.0 官方推荐 16 GB，Town03 + 32 线 LiDAR + 摄像头在 12 GB 上可跑，Epic 画质吃紧） |
| 驱动 | Windows ≥ 560（RTX 50 系需 ≥ 570）；Ubuntu ≥ 550 |
| Docker | Docker Engine + NVIDIA Container Toolkit，1.0 镜像使用 CDI（`--device=nvidia.com/gpu=all`） |
| 内存 | ≥ 32 GB |
| 磁盘 | 官方标注 225 GB（含构建缓存）；只跑预编译包时按包体积预留 80 GB 以上 |
| 系统 | Ubuntu 22.04 / 24.04，或 **Windows 11**（1.0 不再支持 Windows 10） |

版本锁定：**CARLA 1.0**（Unreal Engine 5.8）。服务端镜像 `carlasim/carla:1.0`，
客户端必须与服务器同版本。

注意：**PyPI 上的 `carla` 包只到 0.9.16**，那些是 UE4 客户端，连不上 1.0
服务器。因此 `services/platform-api/requirements.txt` 里**不再列出** `carla`，
改由 `deploy/windows/start_all.py` 从 CARLA 包内
`PythonAPI/carla/dist/carla-1.0-cp312-cp312-win_amd64.whl` 安装，版本自动跟随包。

## 2. Docker 方式（推荐）

```bash
# 仓库根目录
docker compose -f deploy/docker-compose.yml \
               -f deploy/carla/docker-compose.carla.yml up --build
```

这会启动三个容器：`carla`（2000-2002）、`platform-api`（8000）、
`sim-workstation`（4173）。等 CARLA 日志出现 `Listening on port 2000`
后再连（首次拉镜像 + 启动约 1-3 分钟）。

### 自动启动

- **容器自动启动**：`carla` 服务设了 `restart: unless-stopped`，
  `docker compose up -d` 会同时拉起 CARLA；机器重启后 Docker 守护进程
  启动时也会自动把它拉起来（Docker Desktop 需设为开机自启）。
- **后端自动连接**：叠加这个 compose 文件后，`platform-api` 带
  `AW_HIL_ADAPTER=carla` 启动，后端会在后台每 10 秒重试连接 CARLA
  （最多约 5 分钟，CARLA 启动要 1-3 分钟），连上后自动切到 CARLA
  适配器，不用手动再点连接。连不上就留在 Demo，不会崩。
- 检查是否已自动连上：

```bash
curl -s http://localhost:8000/api/v1/engine/status | python3 -m json.tool
# 看 "adapter": "carla" 且 "connected": true
docker logs aw-hil-platform-api | grep startup
# 应有 "[startup] auto-connected to CARLA at carla:2000 (Town03)"
```

- 想切回 Demo：调一次 `POST /engine/connect {"adapter": "demo"}` 即可；
  后台的自动重连检测到你已手动选了 Demo 就会停下来，不会再抢回去。
- 不用 Docker Compose 时：后端本机运行，设环境变量
  `AW_HIL_ADAPTER=carla CARLA_HOST=127.0.0.1 CARLA_PORT=2000` 再
  `./run.sh`，同样自动重连。

注意：自动启动只解决“不用手动点连接”，CARLA 本身仍要一台带 NVIDIA
GPU 的机器才能跑（见 §1）。没 GPU 的机器上 `carla` 容器起不来，
后端会一直留在 Demo。

## 3. 连接 CARLA（在工作站里）

打开 http://localhost:4173/sim-workstation，调用连接接口
（工作站的引擎连接面板，或直接 curl）：

```bash
curl -X POST http://localhost:8000/api/v1/engine/connect \
  -H 'Content-Type: application/json' \
  -d '{"adapter": "carla", "host": "127.0.0.1", "port": 2000, "mapId": "Town03"}'
# Docker compose 方式：host 用 "carla"（容器名），平台容器内解析；
# 本机直跑后端时 host 用 127.0.0.1。
```

成功返回 `{"code": 0, "data": {"connected": true, "adapter": "carla",
"server": {"host": ..., "port": 2000, "map": "Town03", "version": "1.0"}}}`。
失败时 `code` 为 501，`message` 写明原因（服务器连不上 / 客户端包未装），
不会假装连上。

然后正常开始任务（Start run）：自车为 Tesla Model 3，NPC 由 CARLA
TrafficManager 自动驾驶，左视口显示 CARLA 真实摄像头画面，右视口显示
真实 LiDAR 点云。

## 4. 不用 Docker：官方预编译包

1. 从 CARLA GitHub Releases（tag `1.0`）下载 Windows 包 `CARLA_1.0.zip`
   （或 Linux `CARLA_1.0.tar.gz`），解压得到一个目录
   `Carla-1.0-Win64-Shipping`（Windows）/ `Carla-1.0-Linux-Shipping`（Linux）。
2. 运行 `CarlaUnreal.exe`（Windows）或 `./CarlaUnreal.sh -RenderOffScreen`（Linux）。
   注意 1.0 把引擎改名了，**不再是 `CarlaUE4.exe`**。
3. 把解压目录设为 `CARLA_ROOT`（默认 `U:\tool\Carla-1.0-Win64-Shipping`），
   然后 `start_all.bat` 即可；它会把包里的 `carla-1.0-*.whl` 装进
   `.venv312`，客户端与服务器版本自动一致。
4. 只跑后端时连接 host 填 `127.0.0.1`，port `2000`。

## 5. 验证清单（在 GPU 机器上）

- [ ] `POST /engine/connect {"adapter": "carla"}` 返回 connected true，version 1.0
- [ ] 开始任务后左视口出现 CARLA 城市画面（不是 Demo 三维拼装）
- [ ] 右视口点云随车辆移动实时更新，点数约 4000/帧
- [ ] NPC 车辆在 Town03 道路上行驶、不穿模
- [ ] 键盘/控制面板的油门、转向、刹车能控制自车
- [ ] `GET /api/v1/precision/report` 正常返回（source 为 carla 时 BSM 来自真实位姿）
- [ ] 停止任务后再次开始任务能正常重建车辆

## 6. 常见问题

- **连不上 2000 端口**：CARLA 还没启动完（等日志 `Listening`）；或防火墙；
  或 Docker 里 host 填错（容器间用 `carla`，宿主机用 `127.0.0.1`）。
- **黑屏 / 画面不动**：确认 `-RenderOffScreen` 且容器拿到了 GPU
  （`nvidia-smi` 能看到进程）；`quality-level=Low` 只是降画质，不会导致黑屏。
- **帧率低**：降 LiDAR 线数/点数、降摄像头分辨率（改 `app/carla_adapter.py`
  里的传感器参数）；或换更高显存的 GPU。需求书 §2.9.1 单场景 ≥60fps 是硬件
  要求，以目标机器实测为准。
- **版本报错（API 不匹配）**：服务端与客户端版本不一致。客户端必须是 CARLA 包内
  的 `carla-1.0-*.whl`（`pip install <CARLA_ROOT>\PythonAPI\carla\dist\carla-1.0-cp312-*.whl`），
  不要从 PyPI 装 `carla`——那里最新只有 0.9.16 的 UE4 客户端。
- **点云/画面延迟大**：开发期用 JPEG 轮询（约 8Hz）是够用的；生产用
  WebRTC，见 `docs/architecture-carla.md` §视频传输。

## 7. 与 Demo 模式的关系

Demo 适配器一直保留：没 GPU 的机器（包括这台 VM）继续用 Demo 跑全流程；
有 GPU 的机器切到 CARLA。两个适配器输出同一份快照结构，前端、WebSocket、
精度报告都不用改代码，只换 `adapter`。
