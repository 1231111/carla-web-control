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

### 归档确认模式

管理端 `POST /api/v1/engine/run/{run_id}/algorithm-loop` 使用运行记录 ID。请求体示例为 `{"maxSteps":240,"archiveMode":"realtime-wal"}`。省略 `archiveMode` 时按 `strict` 请求。仅绑定外部传感器算法的全新 Run 可选实时模式。连续运行首次准入绑定模式，此后手动推进沿用绑定。暂停再启动连续批次时须再次传入同一模式。非法取值返回 400，模式冲突、已有严格帧再申请实时模式或日志不可用返回 409。算法服务收发的二进制与 JSON 契约保持不变。

| `algorithmLoop.archiveMode` | 逐步确认条件 | 本批次连续确认间隔 |
| --- | --- | --- |
| `strict` | 逐帧写临时文件、刷盘并原子替换。沿用 §64–65、§73–73.5。 | `stepWallMs` |
| `realtime-wal` | 按 §73.6 将校验后的遥测、控制回执和算法证据完整追加到该 Run 的 `frames.wal`，写至操作系统文件缓存。 | `walStepWallMs`，此时 `stepWallMs` 为空数组 |

两组间隔都从上一确认时刻连续计时，首步从准入完成、任务排队前起算。实时模式的间隔包括调度、推理、推进、回执校验和日志追加。两种模式的 `stepP95Ms` 各按本批对应的间隔计算，`totalWallMs` 包含本批收尾。

实时模式在 `algorithmLoop.wal` 返回整个 Run 的累计状态。已追加 `accepted` 减去已同步 `synced` 为待同步 `pending`，含正在刷盘的记录。另有峰值 `peakPending`、上限 `capacity`、已完成同步批数 `syncBatches`、日志故障 `failed` 和回放发布状态 `published`。后台默认攒满 8 条或最老记录等待 100 ms 时触发 `fsync`。该时间是触发条件，实际同步完成仍取决于负载和设备。待同步达到 32 条、写入或同步失败均阻止后续推进。每 Run 最多 3,600 条，每条记录正文最多 65,536 字节，原有批次和租约限制仍适用。

暂停须排空待同步记录。确认停车后，`stop.json` 记录末帧与 `walSeal`（条数和末条摘要）。仅当全部同步、回读和边界核对通过后才可发布回放并生成报告。重启时核对冻结清单、命令 ID、序号、帧号、仿真时间和 SHA-256 摘要链。未确认停车时仅保留可校验的记录供核对，未写完的尾行留在原文件中，不续驾。损坏或与停车边界不符的日志不能发布。

**恢复边界**限于管理进程崩溃前已完整追加的管理端记录。断电或操作系统故障可能丢失尚未刷盘的记录。未送达管理端的回执、网关原始传感器载荷须独立核对。命令结果未知时只读对账，不重发控制或停车指令。

## 隔离验证与时序判定

验证机使用与 CARLA 1.0 匹配的 Python 客户端，设置 `$carlaRoot` 为引擎根目录。确认资源和连续空闲端口后，每次只运行一条命令。

```powershell
python backend/scripts/verify_sensor_algorithm.py --carla-root $carlaRoot --port 25510 --continuous --continuous-steps 240 --algorithm-http keep-alive --require-realtime
python backend/scripts/verify_opendrive_world.py --carla-root $carlaRoot --port 25560 --managed --rendered --verify-gateway-spawn --verify-managed-loop 35 --require-realtime
```

默认退出码沿用功能验证语义。启用 `--require-realtime` 后，退出码 0 要求功能检查、正常批次时序和管理进程重启后的回放核对全部通过。验证失败返回 1，命令参数错误返回 2。完整执行后可查看 `realtimeGate.functionalPassed` 和 `failedBatches`。若在执行中途出错，检查 `stage` 和 `error`，不得将缺失的时序结果判为通过。

每个正常批次须满足请求步数、无故障、每步确认不超过 50 ms、含停车与归档的整批吞吐至少 20 Hz。原生脚本的故意错帧用例单独核对满制动和回放。启用 `--compare-confirmation` 时，两个 35 步对照组均纳入时序判定。`--trace-checkpoints` 的 `stopTimingsMs` 提供停机分段，`saveReplay` 包含发布和文件回读。暂停前的帧也要计入同一 Run 的完整性核对。停车已确认但回放证据不完整时，保留停车状态并在 `algorithmLoop.lastError` 标明错误，不重发停车指令。驾驶测评、生产精度及实物台架仍需各自验收。

### 平顺性对照与原生时钟

`--smooth-control` 只切换隔离脚本的低速测试控制器。普通步按车速误差调节，每 50 ms 油门最多上升 0.085、下降 0.11。超速时直接收油制动。首帧采集与错帧停车仍由网关发出满制动。原生脚本目标速度 1.5 m/s，OpenDRIVE 脚本 0.65 m/s。命令不改变键盘接管、外部算法和现场配置。

`--require-smoothness` 独立于控制器选项。逐批核对同一 Run 与记录 ID、原生帧、时间、三轴加速度和车身朝向，复算纵向加加速度均方根。沿用平台 `control.accel_smoothness` 的三位小数、至少 10 个有效差分和 ≤5.0 m/s³ 规则。正常批次和启用的两个对照组都须通过，缺样或未完成时退出 1。查看 `motionEvidence`、`smoothnessGate.failedBatches` 和 `evaluationVerdict` 分别判断单项、批次和整体测评。故障组必须完成停车和重启回读，单列其运动数据。

网关按已确认的原生时钟核对每个原始样本，含未用于下一步推理的尾帧。误差超过 1 µs 的样本从索引排除并计为丢弃。低频流只检查实际记录的时刻，不能据此推断帧间无缺失。原生验证脚本在 `sensorClocks` 记录匹配数、最大时间差和末帧匹配情况。

```powershell
python backend/scripts/verify_sensor_algorithm.py --carla-root $carlaRoot --port 25620 --continuous --continuous-steps 240 --algorithm-http keep-alive --smooth-control --require-realtime --require-smoothness
python backend/scripts/verify_opendrive_world.py --carla-root $carlaRoot --port 25680 --managed --verify-gateway-spawn --rendered --defer-rendering --min-free-memory-gib 15 --verify-managed-loop 35 --smooth-control --require-realtime --require-smoothness
```

原策略对照在第一条命令中移除 `--smooth-control`，保留两个判定选项。第二条命令中的 15 GiB 是本机切图试验预留值。内存不足时在 `memory-preflight` 阶段退出，不启动临时引擎。`--defer-rendering` 限受管的离屏验证，切图后只读确认新世界已恢复渲染再创建自车，后续仍须读取真实相机图像。需要单独验证相机原始归档时同时使用 `--verify-managed-run`。详见[复验记录](verification/hil-smoothness-clocks-2026-12-14.md)。

### 连续确认与候选系列

管理端以准入完成、创建推进任务前的单调时钟为起点。严格模式每次耐久确认结束就是下一步计时的起点。首轮调度、步间处理和等待都在限时内。原生 `wallStepMs`、算法耗时、确认间隔和含收尾的吞吐分别统计。单步超过 50 ms 或整批超过对应预算的值在三位小数边界保留超期结论。主机发生调度停顿时不暂停计时。

同一连续批次的本机数字回环 HTTP 客户端可以复用推进连接。每次仍按顺序读取当前会话、租约状态、按需续租、提交一次命令并检查回执。没有提前发送下一帧。换任务、换绑定、暂停、终止或异常时不能沿用该推进流。发生未知结果仍只读对账。算法 HTTP 连接与管理端网关连接是两个独立通道。

工程验收使用[项目生产验收基线](verification/hil-production-baseline-v1.md)的 P0-1。预留三个互不重叠的六端口区间，以下示例起始端口为 25800、25810、25820。输出目录须为新路径，脚本在启动首个引擎之前写入计划并同步到磁盘。

```powershell
$output = Join-Path $env:TEMP ("hil-series-" + [guid]::NewGuid().ToString())
python backend/scripts/verify_hil_series.py --carla-root $carlaRoot --port 25800 --client-workers 4 --preflight-timeout 180 --output $output
```

`--client-workers` 控制隔离 CARLA 客户端的后台线程数。0 沿用 SDK 默认并发。运行时不改变现场设置。默认每次启动前至少有 8 GiB 可用物理内存、10 GiB 可用提交额度。示例中的 180 秒只用于启动前资源等待，超时保留阻塞记录。运行中 `--guard-resources` 保留 2 GiB 保护并核对现场 CARLA 监听进程。不得将内存预留当成生产硬件指标。

`plan.json` 登记后端源码摘要、主机标识摘要、启动参数和批次顺序，`batch-N.json` 保留独立报告，`result.json` 汇总逐批 SHA-256、P95、P99、最大值、超期帧及判定。时序或平顺性失败可继续已登记的下一批，失败批次保留。证据不完整、环境变化或资源保护触发时中止。退出码 0 只代表本项软件验证通过。另行诊断可给单批脚本加 `--trace-advances --trace-checkpoints`，其中 `nativeTick` 和 `postTickSnapshot` 分别记录唯一推进和随后的快照读取，不新增原生调用。

### 实时日志模式单独复验

在匹配的隔离机上分别执行连续批次与暂停恢复。启用资源保护时先检查可用物理内存和提交额度。预检不通过或运行保护触发时保留记录，不补算时序。

```powershell
python backend/scripts/verify_sensor_algorithm.py --carla-root $carlaRoot --port 26410 --archive-mode realtime-wal --continuous --continuous-steps 240 --smooth-control --require-smoothness --client-workers 4 --algorithm-http keep-alive --guard-resources --require-wal-timing
python backend/scripts/verify_sensor_algorithm.py --carla-root $carlaRoot --port 26430 --archive-mode realtime-wal --pause-resume --client-workers 4 --algorithm-http keep-alive --guard-resources
```

另起独立的三批验收计划。脚本在首批前登记模式、源码摘要和参数，逐批保留结果。已有证据目录不可复用。

```powershell
$output = Join-Path $env:TEMP ("hil-wal-series-" + [guid]::NewGuid().ToString())
python backend/scripts/verify_hil_series.py --carla-root $carlaRoot --port 26440 --client-workers 4 --archive-mode realtime-wal --preflight-timeout 60 --output $output
```

`--require-wal-timing` 是实时日志模式的独立工程判据，要求正常连续批次每步确认间隔 ≤50 ms，且含收尾的整批吞吐 ≥20 Hz。查看 `walTimingGate`、`walConfirmedStepWallMs` 和 `walFullBatchHz`。另核对故障停车、重启回读、暂停排空和最终发布。实时模式的 `realTime20Hz` 固定为 `false`，不能与严格模式专用的 `--require-realtime`、`--compare-confirmation` 或 `--trace-checkpoints` 混用。详见[实时日志模式验证记录](verification/hil-wal-2026-12-14.md)。
