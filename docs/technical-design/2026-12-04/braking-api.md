# CARLA 制动算法接口

工作站支持直接上传 WebAssembly 文件，也可以登记已有的 HTTP 服务。两者接收同一帧 JSON，返回同一组八个字段。

## 上传文件并运行

1. 打开 CARLA 工作站顶栏“制动算法”，在“制动插件”选择“文件插件（.wasm）”。点击“下载示例WASM”，再用“选择 / 替换文件”选择该文件。[示例插件](../../../apps/sim-workstation/public/contracts/example-brake.wasm) · [示例 C 代码](../../../apps/sim-workstation/public/contracts/example-brake.c)
2. 点击“试运行文件”。默认示例车速为 2 m/s，插件返回 `brake: 0.35`。将 `vehicle.speedMps` 调为 1 后再试，结果为 0。将 `mandatoryBrake` 调为 true，结果为 1。示例帧在浏览器 Worker 中执行。观测与截止时刻平移至本次执行的时钟，可用时间最多 50 ms。该耗时包含 Worker 通信，与 CARLA 现场延迟分别测量。
3. 填写名称后点“保存版本并选入新Run”。管理服务将模块存入算法版本。在当前 CARLA 页的运行控制中，捕获或选择同源原生场景，创建新 Run、初始化、开始并推进。查看“插件返回 / 实际施加”以及输入帧。运行中更新文件会产生新版本，新版本用于下一个 Run。

### 文件接口

| 项目 | 规定 |
| --- | --- |
| 格式与注册 | WASM v1 二进制，最多 24 KiB，`transport=wasm`，`abi=aw-hil.brake-wasm/1`。注册使用已有 JSON 接口，`params.brakePlugin` 还包含 `contractVersion=aw-hil.braking/1.0`、小写十六进制 `sha256` 和规范 Base64 的 `moduleBase64`。 |
| 内存与导入 | 导出名为 `memory` 的一块 32 位非共享内存。初始至少 2 页，声明上限最多 16 页，每页 64 KiB。无宿主导入、WASI 和 start 段。可使用至多一张内部 funcref 表，显式上限 256 项。 |
| 输入 | 导出 `alloc(i32 byteLength) -> i32`。宿主将完整 UTF-8 JSON 写入返回地址，从 `brake(i32 ptr, i32 byteLength) -> i64` 调用算法。长度以字节计，无结尾 NUL 要求。输入上限 1 MiB，还须能放入模块自身可用内存。 |
| 输出 | 将 UTF-8 JSON 写入模块内存，返回 `(u64(outputPtr) << 32) \| outputByteLength`。输出长度为 1 至 16384 字节。宿主检查边界、数值、重复键、帧与来源。越界或不合法结果进入原有停车策略。 |
| 生命周期 | 页面每次试运行使用新的 Worker。正式 Run 在网关初始化时启动本机 Node 隔离子进程，同一个 Run 的连续帧复用一个实例。部署端可用 `AW_HIL_NODE_BINARY` 指定已安装 Node 的绝对路径。新文件无需单独部署 HTTP 服务。 |

从示例 C 文件所在目录，用带 wasm-ld 的 Clang 生成可选入页面的文件。

```sh
clang --target=wasm32 -Os -nostdlib -fno-builtin -Wl,--no-entry -Wl,--export-memory -Wl,--initial-memory=131072 -Wl,--max-memory=1048576 -Wl,-z,stack-size=8192 -Wl,--strip-all example-brake.c -o example-brake.wasm
```

网关与浏览器的 ABI 代码共享同一实现。规范源文件位于 `backend/application/runtime/wasm/brake-wasm.mjs`。修改时将文件复制到 `apps/sim-workstation/public/contracts/brake-wasm.mjs` 作为静态发行文件，前端回归比较两份内容。

## 在线 REST 服务

算法服务提供一个接收 JSON 的 HTTP POST 路径，例如 `http://127.0.0.1:9000/brake/v1`。CARLA 执行网关在已绑定的仿真步中调用它。服务从本帧输入计算制动请求并回复 JSON，车辆控制和推进由持有世界租约的网关执行。

唯一权威的可下载契约是仓库内的 [aw-hil-braking-1.0.schema.json](../../../apps/sim-workstation/public/contracts/aw-hil-braking-1.0.schema.json)，遵循 JSON Schema Draft 2020-12。工作站“制动算法”面板可直接下载，无需管理后端或外部算法在线。该文件用 `oneOf` 选择输入请求（`#/$defs/input`）或输出响应（`#/$defs/output`），包含嵌套必填字段、严格未知字段拒绝、数值范围和单位。只有这一份下载文件；注册表字段声明引用相同版本，不是另一个下载契约。

静态 Schema 不能证明本次响应仍在截止时间内、帧/来源/算法版本与原请求一致，或参与者 Actor ID 唯一。网关仍须按原请求、不可变 Run 绑定和本机时钟执行运行时校验。共同契约允许未绑定的本地独立基准记录将部分身份置为 `null`；外部 REST 调用额外要求 `algorithmVersionId`、`gatewayId`、`worldId` 和 `runRecordId` 全部已绑定。

## 请求

`Content-Type: application/json`，UTF-8。以下是完整的单帧示例。时间、身份及控制数据为格式示例，实际实现须使用当次请求值。

```json
{
  "schemaVersion": "aw-hil.braking/1.0",
  "requestId": "90483532-c07d-40e0-9665-2870e4677310",
  "algorithmVersionId": "8ec72d63-1074-4e9a-9877-1271272f47de@v2",
  "source": {
    "engine": "carla",
    "gatewayId": "682e0aa9-47fa-4234-964b-ff0e2e7f3da4",
    "worldId": "13359419336507122940",
    "egoId": 34,
    "cameraId": 42,
    "runRecordId": "0365665b-e09e-46c7-a34c-17d904737d8c",
    "inputSource": "native-map-and-actor-ground-truth"
  },
  "frame": 501,
  "simulationTime": 25.05,
  "observedAt": 1796350000.0,
  "deadlineAt": 1796350000.05,
  "vehicle": {
    "speedMps": 1.8,
    "positionM": {"x": 99.38, "y": -6.31, "z": 0.23},
    "headingDeg": 90.0
  },
  "participants": [
    {"actorId": 88, "typeId": "walker.pedestrian.0001", "forwardM": 10.0, "lateralM": -0.4, "verticalM": 0.0}
  ],
  "trafficLightState": null,
  "candidateControl": {"throttle": 0.2, "steer": 0.01, "brake": 0.0},
  "mandatoryBrake": false,
  "braking": {
    "enabled": false,
    "minimumDistanceM": 12.0,
    "reactionTimeSec": 1.0,
    "comfortableDecelMps2": 3.0,
    "lateralMarginM": 2.0,
    "brakeStrength": 0.5
  }
}
```

| 字段 | 含义 |
| --- | --- |
| `schemaVersion`、`requestId`、`algorithmVersionId` | 协议版本、本次推理请求标识、已绑定的业务算法版本。算法版本格式为 `算法ID@v版本号`。 |
| `source` | 网关、世界、自车、相机与 Run 记录的联合身份。`worldId` 是十进制字符串，按字符串传递可保留 64 位精度。`cameraId` 可以为 `null`。 |
| `frame`、`simulationTime` | 产生输入的 CARLA 帧号和该帧累计仿真时间（秒）。一次确认的同步推进增加 1 帧和 0.05 仿真秒。 |
| `observedAt`、`deadlineAt` | 网关发起本次制动推理和接收有效结果的 Unix 时间戳（秒），当前相差 0.05 秒。连接、请求、读取和校验共享这段墙钟预算。 |
| `vehicle` | CARLA 原生世界坐标，米。自车速度为速度向量的模（m/s），航向为原生 yaw（度）。CARLA 左手系中，航向为 0° 时车头指向世界 +X，航向为 90° 时车头指向世界 +Y。 |
| `participants` | 本帧纳入制动计算的其他 `vehicle.*`、`walker.*` 的 Actor ID、类型和相对位置。按自车 yaw 投影，前方、右侧、上方为正，单位米。位置是 Actor 原点，可含后方对象。信号灯已触发强制制动时跳过参与者扫描，此时空数组仅表示本帧没有传入参与者。 |
| `trafficLightState` | 自车关联信号灯的原生状态字符串，可能带枚举前缀。无可用状态为 `null`。网关会另报 `mandatoryBrake`。 |
| `candidateControl` | 官方 PID 的候选油门、转向和制动。油门和制动为 0–1，转向为 −1 至 1，右转为正。 |
| `mandatoryBrake` | 本地强制停车条件是否成立。对所有插件版本生效。 |
| `braking` | 当前版本的本地提前制动参数，旧版本可为 `null`。`enabled` 管理本地提前制动开关，独立于外部插件选择。最小距离 6–30 m，反应时间 0–3 s，舒适减速度 1–6 m/s²，横向余量 0.5–5 m，制动强度 0.1–1。 |

输入使用已有地图和 Actor 真值。接入原始图像、点云、目标速度、自定义感知输出或实物 CAN 制动控制，需要对应的采集与执行适配。这份协议没有这些字段。

## 响应

返回 `HTTP 200`、`Content-Type: application/json`，正文为 UTF-8 JSON 对象，最大 16 KiB。示例中的服务通过 `brake` 请求 40% 的归一化制动。

```json
{
  "schemaVersion": "aw-hil.braking/1.0",
  "requestId": "90483532-c07d-40e0-9665-2870e4677310",
  "algorithmVersionId": "8ec72d63-1074-4e9a-9877-1271272f47de@v2",
  "source": {
    "engine": "carla",
    "gatewayId": "682e0aa9-47fa-4234-964b-ff0e2e7f3da4",
    "worldId": "13359419336507122940",
    "egoId": 34,
    "cameraId": 42,
    "runRecordId": "0365665b-e09e-46c7-a34c-17d904737d8c",
    "inputSource": "native-map-and-actor-ground-truth"
  },
  "frame": 501,
  "simulationTime": 25.05,
  "brake": 0.4,
  "reason": "pedestrian-in-path"
}
```

算法处理函数可以直接复制本次请求的六个关联字段。响应应恰好包含示例中的八个字段。数值须有限。`brake` 取 0–1，`reason` 为 1–240 个字符，两端无空格，内部无控制字符。请求体最多 1 MiB。接口不接受重定向、压缩响应、重复字段、过期帧或其他 Run／算法版本的结果。

```python
def brake_response(frame, requested_brake, reason):
    result = {key: frame[key] for key in (
        "schemaVersion", "requestId", "algorithmVersionId",
        "source", "frame", "simulationTime",
    )}
    result.update(brake=requested_brake, reason=reason)
    return result
```

算法无法处理当前版本或输入时可返回带错误描述的 4xx／5xx 状态。网关把此类响应记录为插件失败，并执行停车策略。服务应通过自己的日志以 `requestId` 关联内部错误。

## 应用与异常处理

| 事件 | 网关行为 |
| --- | --- |
| 及时收到匹配帧的有效结果 | 取 PID 候选、本地制动和外部请求中最大的制动值。制动值大于零时油门归零，转向由基准控制器决定。 |
| 连续第 1／2 次超时，已有确认控制 | 暂用上一条经过实际施加并由推进回执确认的控制，状态为 `hold`。本地本帧制动仍可提高制动力。 |
| 首次就超时且无确认控制，或连续第 3 次超时 | 施加制动 1、油门 0，状态为 `safe-stop`。门禁阻止继续推进，显式停止可恢复原世界设置；自动基准循环会请求停止。 |
| 返回错帧、错版本、结构错误，或发生非超时通信错误 | 立即请求安全停车。有效结果清零连续超时计数。 |
| 调用过期后收到晚回 | 丢弃本次结果。上一个网络调用仍在途时，新帧不会排队积压。 |

“施加制动 1”是发送给 CARLA 的控制指令。停车距离、何时达到零车速及实际墙钟吞吐量须通过场景运行测量。

## 在工作站挂接

1. 在网关主机可访问的位置运行算法 HTTP 服务。网关默认信任 `http://127.0.0.1:9000` 和 `http://localhost:9000`。其他服务由网关部署环境变量 `AW_HIL_BRAKE_SERVICE_ORIGINS` 配置，多个 HTTP(S) 来源以逗号分隔。来源匹配协议、主机和端口。外部服务 URL 可含路径，查询串、片段和内嵌凭证会被拒绝。
2. 在 CARLA 工作站打开控制面板，进入“制动算法”。选择或新建一个配置，选择“外部REST制动插件（需实际服务）”，填写完整的 POST 地址，设置基准控制参数并保存算法版本。服务路径变化可通过另存新版本接入，同一可信来源下无须重启网关。保存时仅写配置。
3. 进入运行面板，刷新会话与算法，捕获当前场景或选择匹配同一世界和传感器的已导入原生场景。选择刚保存的 `算法ID@v版本号`，创建 CARLA Run、初始化、开始。运行推进一步，或启动有界的基准循环。
4. 查看“制动输入帧”“插件返回 / 实际施加”和“控制策略”。逐帧成功回执给出插件请求及经本地策略裁决的实际值。停止并恢复设置，然后释放租约。比较版本时应使用独立 Run 并记录相同的场景、初始状态和输入条件。

执行依赖 8000 管理服务及 8001 网关已加载相应版本、双方执行开关与共享密钥已配置，以及 CARLA 会话和来源核验通过。测试文件 `backend/test_brake_service_client.py` 使用临时回环 HTTP 服务对接本机安装的官方 PID，在隔离世界句柄上比较两个版本。该验证没有连接用户当前世界，也没有测量实车 HIL 或持续 20 Hz 性能。
