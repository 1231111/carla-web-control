# CARLA 服务器部署说明

8001 网关通过 CARLA Python API（端口 2000）连接独立的 Unreal 引擎。8000 管理服务通过网关观察与编排。Windows 本机已通过部分 CARLA 实测，容器拓扑仍需目标环境验收。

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
服务器。因此 `modules/platform/services/platform-api/requirements.txt` 里**不再列出** `carla`，
改由根 `start_all.bat` 编排，调用只负责依赖准备的 `deploy/windows/carla_gateway.py` helper，从 CARLA 包内
`PythonAPI/carla/dist/carla-1.0-cp312-cp312-win_amd64.whl` 安装，版本自动跟随包。

## 2. Docker 方式

Compose 基线启动管理服务（8000）与工作站（4173）。可叠加 CARLA 引擎容器。需要单独部署与该引擎同版本的 8001 网关，并将 `AW_HIL_CARLA_GATEWAY_URL` 指向容器内可访问的网关 URL。

```bash
docker compose -f deploy/docker-compose.yml -f deploy/carla/docker-compose.carla.yml config
```

## 3. 观察网关

```bash
curl -f http://localhost:8000/api/v1/engine/gateway
curl -f http://localhost:8000/api/v1/engine/status
```

在工作站打开「CARLA 启动与连接」核对当前世界。Run 需要绑定已确认的原生场景和算法版本。

## 4. 不用 Docker：官方预编译包

1. 从 CARLA GitHub Releases（tag `1.0`）下载 Windows 包 `CARLA_1.0.zip`
   （或 Linux `CARLA_1.0.tar.gz`），解压得到一个目录
   `Carla-1.0-Win64-Shipping`（Windows）/ `Carla-1.0-Linux-Shipping`（Linux）。
2. 运行 `CarlaUnreal.exe`（Windows）或 `./CarlaUnreal.sh -RenderOffScreen`（Linux）。
   注意 1.0 把引擎改名了，**不再是 `CarlaUE4.exe`**。
3. 把解压目录设为 `CARLA_ROOT`（默认 `U:\tool\Carla-1.0-Win64-Shipping`），
   然后 `start_all.bat` 即可；它会把包里的 `carla-1.0-*.whl` 装进
   `%LOCALAPPDATA%\AI-STAR\runtime\carla-python\1.0` 的独立 Python 环境，安装后复验包版本。
   0.9.16 使用 `carla-python\0.9`，不在管理服务环境中混装另一个 SDK。
4. 只跑后端时连接 host 填 `127.0.0.1`，port `2000`。

Windows 当前完整启动编排直接位于根 BAT，旧 Python 总入口和独立 PowerShell 重启入口已移除；新入口重构仍待本轮验收。普通启动保留 CARLA 和 Redis；已运行引擎与请求版本不一致时明确阻断并保留原引擎，需先显式停止原引擎再选择目标版本，不使用未实现的 `--switch-version`。版本管理页面调用相同根 BAT，不能视为原生版本切换已经实测通过。详见[本机启动说明](../windows/EXAM_STARTUP.md)。

## 5. 验证清单（在 GPU 机器上）

- [ ] `POST /engine/connect {"adapter": "carla"}` 返回 connected true，version 1.0
- [ ] 开始任务后左视口出现 CARLA 城市画面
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
