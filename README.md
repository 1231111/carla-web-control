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

## 功能

- 连接 CARLA Server
- 加载地图
- 生成 Tesla Model 3 被控车辆
- 控制油门、转向、制动
- 开启/关闭 autopilot
- 切换天气
- 读取车辆速度、坐标、地图、连接状态
