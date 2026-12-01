# AI-STAR CARLA Web Control

本项目提供一个本地 Web 控制台，用浏览器操控 CARLA Server。

## 启动：一个脚本

1. 解压 CARLA 到 `D:\CARLA\CARLA_0.9.16`（已解压可跳过）
2. 双击 `start_all.bat`，它会自动完成：检查 CARLA → 启动后端（后端自动拉起 CARLA 并连接）→ 启动前端 → 打开 `http://127.0.0.1:5174`

脚本会等后端 8001 与前端 5174 就绪后再开浏览器；三个服务各开一个独立窗口，关闭对应窗口即停止该服务；已经在运行的服务会自动跳过，不会重复启动。CARLA 不在默认位置时，设置 `CARLA_ROOT` 环境变量再运行即可。

### 手动启动（备用）

1. 运行 `start_carla.bat`
2. 运行 `start_backend.bat`
3. 运行 `start_frontend.bat`
4. 打开 `http://127.0.0.1:5174`

### CARLA 画质档位

- 一键启动 / `start_carla.bat`：Epic + 离屏渲染（默认，清晰度不降；离屏只是不渲染没人看的主窗口，传感器画面不受影响）
- `start_carla_performance.bat`：Low + 离屏 1600×1000（弱显卡兜底，画质会下降，仅在 Epic 离屏仍卡时用）
- `start_carla_balanced.bat`：Epic + 窗口 1920×1200（需要独立显卡，且想看服务器窗口时用）
- `start_carla_sharp.bat`：Epic + 窗口 2560×1600（需要高端独立显卡）

> 注意：不要在核显 / Intel Arc 等弱显卡上用 Epic 窗口模式跑 CARLA，主窗口渲染会把 GPU 占满导致整机卡死；用默认的一键启动（Epic 离屏）即可。

### 高清流畅说明（不降清晰度）

卡顿从编码与播放链路解决，不靠降分辨率、不靠加显卡：

- **硬件编码自动探测**：后端按 Intel QSV → NVIDIA NVENC → AMD AMF 的顺序选硬件编码器，都没有才回退 libx264 软编；码率随分辨率缩放（720p 约 4.6Mbps，2K 约 14Mbps）。当前编码器显示在状态接口的 `stream.codec` 里（`h264_nvenc` / `h264_qsv` / `h264_amf` 为硬编，`libx264` 为软编）。
- **浏览器硬解播放**：Chrome/Edge/Firefox 原生播不了 MPEG-TS，以前是静默失败再回落到 MJPEG——卡的那路正是 MJPEG。现在前端用 mpegts.js 解 TS 走 MSE，浏览器硬解 H.264；播不起来（后端无编码器 / 流中断）5 秒内自动降级 MJPEG。
- **按需编码**：没人看视频流时不编码；重建相机时关闭旧编码器。
- 右屏 RViz 点云视图只在数据变化时重绘，不再 60fps 空转。

## 端口

- CARLA RPC: `127.0.0.1:2000`
- 后端 API: `127.0.0.1:8001`
- Web 前端: `127.0.0.1:5174`

## 界面：AWSIM + RViz 双屏

主界面为左右双屏（顶部状态栏 + 底部遥测条）：

- **左屏 AWSIM · Camera**：CARLA 摄像头实时画面（H.264，失败时降级 MJPEG），叠加车辆信息卡（速度 / 控制模式 / 安全状态）与方向盘仪表（随转向旋转，中间显示速度）。场景编辑器拖拽、快捷 dock 保留在左屏。
- **右屏 RViz · LiDAR / BEV**：激光雷达俯视图（2D canvas，不依赖 WebGL）：自车居中、朝上为前方；点云按高度着色；场景 actor（行人 / NPC / 障碍物 / 红绿灯）画带朝向的检测框并标距离；自车轨迹拖尾；10/20/40/80m 距离圆环。未连接 CARLA 时显示模拟点云并明确标注 **Demo**，不冒充真实数据。
- 两屏之间有可拖动的分隔条（默认左屏 55%，可在 30%–75% 之间调整）；窄屏（<980px）时上下堆叠。

## 接口：激光雷达

- `GET /api/lidar`：返回最新一帧激光雷达点云（传感器局部坐标：x 前向、y 横向、z 向上，最多 4000 点）。
  - 有数据：`{"ok": true, "points": [[x, y, z], ...], "count": N, "updated_at": 秒时间戳, "frame": 帧号, "ego": {...}}`
  - 无数据：`{"ok": false, "error": "暂无激光雷达数据", "points": [], ...}`（不返回 500）
- 激光雷达默认已启用（32 线、80m、10Hz），连接 CARLA 后自动创建；场景运行时随自车重新挂载。
- `/api/legacy/status` 与 WebSocket 状态中新增 `actors` 字段：当前场景 actor 快照列表（id / 类型 / 位置 / 朝向 / 速度），供右屏检测框使用。

## 功能

- 连接 CARLA Server
- 加载地图
- 生成 Tesla Model 3 被控车辆
- 控制油门、转向、制动
- 开启/关闭 autopilot
- 切换天气
- 读取车辆速度、坐标、地图、连接状态
