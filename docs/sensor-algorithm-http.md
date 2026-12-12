# CARLA 原生传感器外部算法 HTTP 契约

## 登记与执行

将算法服务的完整地址加入网关进程的 `AW_HIL_SENSOR_ALGORITHM_ENDPOINTS`，多个地址用逗号分隔。远端使用 HTTPS。本机联调可用数字回环地址和 HTTP。地址须有路径，且不可含凭证、查询串或片段。网关只向完全匹配的地址发请求，不跟随重定向。此配置在启动网关前注入，更新后由已加载新代码的网关进程读取。

在算法管理中登记类型 `control`、协议 `http`，将以下内容填入参数。可单独选择 LiDAR 或雷达，也可同时选用两者。工作站应先启用所选自车传感器。雷达需要设置为 20 Hz 或更高，网关也会核对原生传感器实际 `sensor_tick`。

网关的现有传感器接口 `POST /api/sensor` 接收雷达采样配置 `{"sensor_type":"radar","enabled":true,"fps":20}`。先在未开始 Run 的状态应用配置，待 `GET /api/operations` 确认配置已应用后再捕获场景。修改已有雷达配置时请带上所需噪声和故障参数。

```json
{
  "runtime": "carla-sensor-rest/v1",
  "endpoint": "http://127.0.0.1:9001/infer",
  "sensors": ["lidar", "radar"]
}
```

登记界面的契约 JSON 如下。

```json
{
  "input": {
    "schemaVersion": {"type": "string", "const": "aw-hil.carla-sensor-rest/1"},
    "requestId": {"type": "string"},
    "runId": {"type": "string"},
    "runRecordId": {"type": "string"},
    "algorithmVersionId": {"type": "string"},
    "source": {"type": "object"},
    "frame": {"type": "integer"},
    "simulationTime": {"type": "number"},
    "ego": {"type": "object"},
    "sensors": {"type": "array"}
  },
  "output": {
    "schemaVersion": {"type": "string", "const": "aw-hil.carla-sensor-rest/1"},
    "requestId": {"type": "string"},
    "frame": {"type": "integer"},
    "control": {"type": "object"},
    "plan": {"type": "array"}
  }
}
```

到 CARLA 工作站的「统一运行」捕获场景，从下拉框选择「原生传感器 HTTP」版本，创建、初始化并开始 Run。可点「运行推进一步」，或在页面显示的范围内填写步数并点「连续运行后停车」。新版双服务支持最多 240 步，旧网关上限 60 步。启动时服务会根据实际剩余额度核查请求，并预留停止操作。首步以满制动采样，之后每一步才向服务提交传感器数据。连续运行由管理服务推进，到达上限或确认故障制动后自动停止，可从同一面板暂停或停止。手动推进触发故障制动时，使用「停止并恢复设置」结束本次 Run。停止后可从同一页查看遥测回放和逐帧输入摘要，并显式释放租约。新版本在新 Run 中选择。

## 请求

网关发送 `POST`，`Content-Type` 为 `application/vnd.aw-hil.carla-sensor-frame`。请求体顺序为 4 字节无符号大端 JSON 字节长度、UTF-8 JSON、每个传感器的原始字节。JSON 上限 16 KiB，单个包上限 4 MiB。按头部 `sensors` 顺序及各项的 `bytes` 依次读取载荷。空雷达回波允许零字节，仍须具有该帧有效回调、来源和摘要。

- `source` 含 `gatewayId`、`worldId`、`egoId`、`cameraId`。世界 ID 是十进制字符串。传感器包绑定本 Run 选定的自车和传感器代次。
- `frame` 和 `simulationTime` 来自同一原生 CARLA 快照。`ego` 包含 `actorId`、世界位置 `x/y/z`、姿态 `pitch/yaw/roll`、速度 `vx/vy/vz`、加速度 `ax/ay/az` 和 CARLA 原生角速度 `wx/wy/wz`。线运动单位为米、秒，姿态角为度。
- 每个传感器描述含 `kind`、`sensorId`、`parentId`、`generation`、`frame`、`timestamp`、`metadata`、`bytes`、`sha256`。LiDAR 的 `metadata.format` 为 `carla-lidar-xyzi-f32le`。毫米波雷达为 `carla-radar-velocity-azimuth-altitude-depth-f32le`。每条回波均为 4 个小端 float32，顺序与格式名相同。位置、深度为米，雷达速度为 m/s，方位、仰角为弧度。`metadata` 可提供六分量原生传感器位姿，LiDAR 可提供 `horizontalAngleRad`。

## 响应及确认

网关支持同一 Run 中的 HTTP/1.1 连接复用。服务端应返回唯一、准确的 `Content-Length`，保持连接到下一次请求。网关读完响应并验证请求 ID、帧和决策后才会复用连接。HTTP/1.0、显式 `Connection: close` 或合法分块响应仍可使用，下一次请求另行建连。暂停、停止、故障或更换 Run 时释放连接。服务端若不能持续保活，应显式声明关闭。连接意外断开时按本帧故障处理，不会重新提交同一条 POST。

同一 Run 连续推进时，网关复用命令线程和算法通信线程。租约到期后，即使管理端不再轮询，网关也会关闭空闲线程和连接，保留原租约、回执和恢复要求。已提交的原生调用或尚未退出的网络请求仍占用各自的执行名额。取消等待不会允许并行提交，迟到回包不能用于后续帧。隔离验证的 `--trace-advances` 与 `--trace-checkpoints` 只采集诊断耗时。

返回 HTTP 200 和 UTF-8 JSON，正文上限 16 KiB。回显请求的 `schemaVersion`、`requestId` 和 `frame`。油门与制动取 0–1，且不可同时大于零。转向取 −1 至 1。规划返回 1–32 个自车局部路径点，X 向前、Y 向右，单位为米，坐标取值 −1000 至 1000。各点 `relativeTimeSec` 相对输入帧须严格递增，取值大于零且不超过 10 秒。

```json
{
  "schemaVersion": "aw-hil.carla-sensor-rest/1",
  "requestId": "9a47d9c5-eef9-4bd7-93d8-2fadb854bfb9",
  "frame": 1234,
  "control": {"throttle": 0.2, "steer": 0.0, "brake": 0.0},
  "plan": [{"x": 0.8, "y": 0.0, "relativeTimeSec": 0.5}]
}
```

50 ms 内完成获取同帧数据、封包、等待响应与校验。仅成功提交的控制由现有 Run 租约应用到下一次 CARLA 步进。回执记录输入帧、计划、指令及确认帧，原始载荷另存于原始传感器归档。失败时记录原因和满制动指令，并锁住后续推进。处于故障锁时可停止 Run、恢复设置和释放租约。50 ms 是故障判定预算，整步吞吐还包含 CARLA 推进和持久化。
