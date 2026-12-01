# AI-STAR CARLA Web Control

本项目提供一个本地 Web 控制台，用浏览器操控 CARLA Server。

## 启动顺序

1. 解压 CARLA 到 `D:\CARLA\CARLA_0.9.16`
2. 运行 `start_carla.bat`
3. 运行 `start_backend.bat`
4. 运行 `start_frontend.bat`
5. 打开 `http://127.0.0.1:5174`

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
