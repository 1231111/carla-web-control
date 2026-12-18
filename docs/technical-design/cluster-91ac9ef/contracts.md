# 服务契约与安全不变式 · 评审稿

[总览](README.md) · [现状行号](baseline.md) · [迁移与测试](migration.md)

**适用范围**　下文区分 91ac9ef 的外部接口和拟新增的内部协议。版本协商、服务身份、跨机幂等、压缩和多副本均是待实现项。沿用原有成功和失败语义，拒绝把新增内部阶段当作公开 Run 状态。所有能够输出验收字段的服务必须校验 `productionAccepted === false`，缺失时不得推断通过。

## 1　不可破坏的约束

| 编号 | 约束 | 执行点与拒绝证据 |
|---|---|---|
| I1 | 每世界只允许一个写入者，单步只允许一次原生 tick | 引擎仅允许本机唯一运行时身份。进程独占 RPC、世界、设备，单车/四车/手控/切图/版本切换共门禁，所有参与者动作按 Actor 唯一。双进程抢占测试的第二方原生写次数必须为 0 |
| I2 | 正式任务、计划派生、正式直创和复测强制绑定。快照脱离当前库可还原原配置 | 提交与申请租约前双检，执行端校验字段、车型、SDK、版本与哈希。冻结场景、地图字节摘要、资源全文、动力学参数来源和版本、算法配置与制品摘要、规则、交通种子、信号/故障计划。大文件以不可变内容对象随冻结包交付，缺对象拒绝执行，不向实时控制体塞入大文件 |
| I3 | 归档先落盘后确认，失败不可成为完成 | 分开记录已执行、已接收、已同步、已封存、已复制。刷盘失败或证据不全时停止，已证实失败进入 FAILED，封锁迟到发布。不可证实时保留未决与隔离 |
| I4 | 控制指令带操作者、服务身份、请求 ID、原生绑定和代次 | 同代先验权再查重，过期、旧代次、换源和无权请求在写前拒绝。按原 ID 查历史只能读，不能换令牌继续行驶 |
| I5 | 场景、任务各一个权威源 | 平台域唯一执行业务规则，C 的私有事务服务持久化，编辑端只调用平台。快照、索引和报告均不可回写主库。关联项目和版本条件提交 |
| I6 | 重启不丢已确认数据，不重复执行已确认指令 | 生产者先持久化意图，接收方持久化去重键、指纹与回执后才确认。重启核水位和未决。效果与日志无法原子提交的窗口禁止自动重执行 |
| I7 | 评估只从完整性可验证的固定证据版本取数 | 回放、云控及报告绑定 manifestSha256、规则版本和输入摘要。无从验证则标不完整或失败。专项结果、通用结果、物理标定和生产接受互不替代 |
| I8 | 一个 Run 内冻结引擎、模式、算法和写入后端，归档模式首次选定后锁定 | 运行中拒绝改源、热切开关、重分配槽或降采样。重新执行使用新 Run，原始失败和前次关联永久可追踪 |

### 单写权的实际边界

平台按 `(nodeId, engineInstanceId, rpcPort)` 维护独占分配记录，先以版本条件占用，再签发短期、绑定世界和节点的授权。仿真节点先取本机排他锁并验证原生来源，再检查持久化的最高代次。跨重启以 `(assignmentEpoch, fence)` 字典序比较，epoch 由平台状态服务单调分配，原 lease fence 保持原语义。网关重启、换世界、切 SDK 或丢失所有者文件时先隔离，不能通过重置序号获得写权限。

CARLA 原生 RPC 不会检查业务 fence。主机防火墙、进程身份和隔离网络必须保证只有一个已授权运行时能接触原生写接口。旧进程确已退出、网络或主机已物理隔离且原生状态已复核，才可给替代进程授权。租约过期、DNS 切换或分布式锁单独都不够。无法隔离的主机禁止接管。S 仅保留最小私有防重记录、恢复锁及必要安全事件，不存逐帧载荷、回放或归档文件。常规控制意图和回执在存储层持久化，S 的本机保护记录不作为另一套任务或归档权威。

## 2　八条数据流

| 流程 | 方向、协议与顺序 | 背压与失败边界 |
|---|---|---|
| F1 建任务与冻结 | W → M，HTTPS JSON。编辑请求经同源前门 → E → 平台场景域。M 核身份、角色、项目和版本，锁定场景、车、算法、动力学、评估及制品，按快照摘要预检，C 原子提交任务和关联，返回既有 envelope | 版本冲突 409，校验 422，超容量未受理才可重试。待查写用原操作 ID，浏览器刷新不得复制任务 |
| F2 运行控制 | M → S，双向 TLS 的 HTTPS。分配世界 → 申请租约 → 初始化 → READY 保活 → 显式启动 → 暂停/继续/步进 → 停车、恢复、释放。M 发意图，S 落防重标记、核原生状态后执行，回执关联操作和帧 | 一个世界最多一个在途写，普通动作零排队，保留停止和释放容量。过期仅允许受限安全恢复。未知时停发普通动作并按 ID 查询 |
| F3 同帧算法 | S → I，专用长连接二进制 POST。首个显式传感器步全制动取得首帧，之后收齐 F 的原始输入及车态。I → S 返回绑定 F 的控制和规划。S 复核后统一下发并推进一次，验证 F+1，再发布实测 | 每槽单在途，网络、收集、封包及校验共用原截止。不等迟到包，不重算同一决策。失联、崩溃、非法输出按 §5 保护并记事 |
| F4 四车协同 | S 采集四车同帧 BSM → I 云控验签 → 仅隔离模式按计划在云控内部施加变换 → 下发四车调度 → S 一次推进并读回四车 → I 验四份 ACK → 同步记录事件链 | 同一 Run 上一帧未闭合不接下一帧，任一车辆身份或指令不匹配则全组停止。真实 HIL 与普通生产均禁注入 |
| F5 数据写入 | S 向 C 发送原始包、帧、回执、事件，I 向 C 发送算法输入引用、交付差异、输出和审计。阶段 1 由 M 代交现有逐帧记录。HTTPS 二进制 PUT 与 JSON POST 分池，按生产者单写，C 异步入 NVMe | 预留字节和包额度，回调线程不做磁盘或阻塞式网络 I/O。信用耗尽、首错或刷盘失败立即关闭推进，已执行帧保留。重发只限可证安全的幂等数据块 |
| F6 迁移 | C 验齐、同步、封存 → L 按清单接收、复算、锁定对象版本并复制 → C 查询签名副本收据、核回放引用 → 回收。独立 HTTPS 通道，限速续传 | 部分成功只记录水位，未确认或少副本不释放。超过有限重试预算挂起报警，容量不足阻断新 Run。禁止切回本地写入 |
| F7 回放、评估、报告 | W → M → C 读已封存回放或由 C 经 L 取冷对象。M 的评估作业 → L 按确切版本读归档、复核规则与摘要，报告写 L 后回传链接引用。CSV/JSON 经 M 受权流式下载，L 受控对接标注和训练 | 回放、编目、导出独立限并发。未封存不给正式回放，旧版明确缺失仍按原状态显示。评估无证不得读取活内存拼结果，归档读取故障只报不可用 |
| F8 时间与监控 | 所有数据生产者带运行 ID、原生帧、仿真时间及观察时间。S/I/C/L → O 报健康与时钟误差，O → M 汇聚。W/D 经 M 的 WSS 读允许的实时投影 | 展示慢则断开并标缺口，按游标恢复或提示不可补。展示队列、控制回执与原始包完全隔离。时钟失锁时不得继续发普通控制 |

## 3　兼容、身份和传输

### 3.1　对外冻结

保留现有 HTTP 方法、路径、参数、状态、授权、错误体和 WS 数据源。管理 REST 继续 `{code,message,data,traceId}`。二进制、WS、引擎网关及已有插件不强套管理 envelope。保持数值单位、缺测、分页、错误和默认档位。新增服务字段放外层，不传入旧严格字段集合或更改旧哈希、签名输入。

| 原契约 | 冻结范围和源码 |
|---|---|
| 场景、资源和任务 | `/api/v1/scenarios` 及 import/export/capture-existing/validate/versions，标准原件、OpenDRIVE 加载和查询，resources、algorithms、test-tasks。见 `P/main.py:3370-3840,4344-4608,4771-5026`、`P/standard_scene_files.py:238-326` |
| 单车与工作站 | `/api/v1/engine/preflight`、`/api/v1/engine/run` 及原动作，保持 recordId 与实际 runId 的原查找规则，/engine-api 与 /engine-ws 仍走平台。见 `P/main.py:3954-4138`、`P/workstation_bridge.py:22-41,241-313` |
| 四车与证据 | `/api/v1/cloud-control/runs`、replays、runs 目录/summary/timeline/frames/backfill、dynamics/report、evaluate、evaluations、data-center。见 `P/fleet_runs.py:309-351`、`P/run_catalog.py:144-174`、`P/main.py:3912-3917,4144-4198,5195-5256,5368-5689` |
| 传感器下载 | `GET /api/engine/execution/raw-sensors/{run_id}/{kind}[/{frame}]` 保留内部服务凭据、分页上限 50 和原二进制响应、摘要、格式及时戳头。兼容适配器通过 C 取证，禁止浏览器直达。见 `backend/interfaces/http/engine_execution_controller.py:226-261` |

新内部接口统一 `/internal/v1` 前缀，除注明的旧接口。部署单元就绪时用 `GET /internal/v1/capabilities` 交换 `{service,instanceId,contractVersions[],features[],limits,configRevision,ready,productionAccepted:false}`。按能力交集锁定精确版本和编码。主版本改变须新路径和双读验证，先升级读者再换写者，只允许一个写后端。小版本只增可选外层扩展，已签名对象或旧严格对象有变化必须新版本。未知必需字段、枚举、编码或能力拒绝，禁止静默回落。冻结期间按 [源码指纹](baseline.json) 保留历史读样本。

### 3.2　内部消息类型

以下是评审用结构定义。竖线表示枚举，问号表示可选，数组有界。字符串 ID 保留原语义，原生 worldId 可能大于 JS 安全整数，跨机外层使用无损十进制字符串。旧签名正文保持原始类型和编码，禁止先经浏览器浮点转换。JSON 采用 UTF-8，拒绝重复键、NaN、Infinity、负长度和越界整数。SHA 为小写 64 位十六进制 SHA-256。

```text
Context = {
  schemaVersion:"aw-hil.transport/1", traceId:UUID, requestId:UUID,
  serviceId:string, principalId:string, audience:string,
  operation:string, issuedAtUtcNs:decimalString, deadlineUtcNs:decimalString,
  bodySha256:SHA, keyId:string, signature:string
}
Assignment = {
  runId:UUID, runRecordId:string, snapshotSha256:SHA, mode:string,
  gatewayId:UUID, nodeId:string, engineInstanceId:string, worldId:decimalString,
  assignmentEpoch:uint64String, assignmentId:UUID
}
SingleKey = Assignment + {fence:uintSafe,leaseId:UUID}
FleetKey = Assignment + {fleetGrantId:UUID}
RunKey = SingleKey | FleetKey
FrameKey = {
  run:RunKey, frame:uintSafe, simulationTime:finiteSeconds, observedAtUtcNs:decimalString,
  producer:string, sequence:uintSafe, clockSource:string, uncertaintyNs:uintSafe
}
Outcome = {
  requestId:UUID, traceId:UUID, code:string, class:"OK"|"RETRYABLE"|"REJECTED"|"UNKNOWN",
  admitted:true|false|null, state:string, receiptId?:string, digest?:SHA,
  retryAfterMs?:uintSafe, queryRef?:string
}
```

所有新写操作使用 Context，绑定运行的请求另含 RunKey，帧类另含 FrameKey。申请租约前只有分配、原绑定和创建身份，不能捏造 fence，成功后加入已签发的租约。四车用现有 Run 记录 ID 和外层调度代次，不伪造旧单车回执。场景和无 Run 作业绑定项目、目标版本和操作 ID。内部服务间双向 TLS 验证 SAN 与 audience，平台签发限定动作、项目、主体及到期的委托。签名覆盖方法、规范路径、上下文去签名字段、业务键、正文长度和摘要。集群外层采用受管 PKI 中获准的非对称签名套件，旧车辆和四车回执的 HMAC 规则独立不变。使用经批准的服务密钥与签名套件，按 keyId 轮换，禁用自制算法。正文摘要按原契约字节计算。新结构的规范序列化须用跨语言固定向量验收，重试中的跟踪号和传输期限不能改变原业务指纹。

私有接口长度在接收正文前校验，分块传输逐段计总量。控制与数据使用独立连接池，禁止跨来源重定向和来自前端的内部凭据、任意代理头或目标 URL。Context 只放在认证外层，旧插件无法取得平台控制票据。服务之间不共享路径、文件、内存或数据库连接。

## 4　业务单源、命令和恢复

### 4.1　平台、编辑与状态外置

| 调用 | 输入 | 确认与并发条件 |
|---|---|---|
| E → 平台内部场景域 | 原场景 GET/POST/PUT、导入、校验、发布和原件操作，携带项目、原操作 ID、所读 revision 和原请求摘要 | 原调用权限重新验证。E 不持有库密钥。入口路由用内部域名隔离，避免经前门再次转入 E。冲突保留本地编辑，禁止覆盖另一人发布的版本 |
| 平台 → C `POST /internal/v1/state/commit` | `{operationId,projectId,expectedRevisions:[{kind,id,rev}],writes:[{kind,id,valueHash,value}],auditRef}`。仅平台可提交，类型与数量白名单按原接口冻结 | 在一个本地事务内检查唯一性、引用、预期版本、去重键，落业务值与结果及审计发件记录，持久提交后回 `{operationId,commitSeq,revisions[],resultHash}`。无跨库双写 |
| 平台 → C `GET /internal/v1/state/operations/{id}`、`GET /internal/v1/state/{kind}/{id}` | 原项目内授权、可选固定 rev。列表按同一读取水位和分页令牌 | 回原结果或 `{rev,commitSeq,valueHash,value}`，不能凭 404 断言操作未执行。关键写不使用过期缓存 |
| 平台 → 存储 `PUT /internal/v1/artifacts/{sha256}` | 不可变地图、标准原件、算法文件，长度、媒体类型、加密密钥版本、制品签名 | 先存对象并读验，再以条件事务发布引用。孤立对象不对外可见，保留期和引用检查后才能清理。冻结包能离线重算摘要 |

拟由 C 状态进程持有唯一私有数据卷。首期保留现有 JSON 领域格式，持久化方式提议使用已有标准库 SQLite 的私有事务表存储版本化 JSON 和意图账本，独立于 RunRepository 派生索引。唯一键覆盖项目内业务标识、版本、请求和活动世界。要求本机可靠同步、事务崩溃测试和备份恢复。转入时停写、全量校验、切单一所有者，保留只读源。此用途相对 A22/A257 有变更，须在阶段 3 前显式获批，未批准不迁移主库。严禁一个实例改旧 JSON、另一实例写新事务表。

### 4.2　控制端保留的内层协议

路径前缀 `/api/engine/execution`。既有严格字段如下，原有执行密钥校验继续保留，内部附外层委托。详见 `P/gateway_execution.py:25-32,178-192,431-535,604-619`、`R/execution_service.py:244-322`、`R/execution_kernel.py:364-412`。

```text
POST /lease          {requestId:UUIDv7,binding:Binding,ttl:30.0}
POST /lease/renew    {requestId:UUIDv7,leaseId:UUID,fence:uintSafe,ttl:30.0}
POST /lease/release  {requestId:UUIDv7,leaseId:UUID,fence:uintSafe}
POST /command        {commandId:UUID,leaseId:UUID,fence:uintSafe,binding:Binding,
                      action:initialize|start|pause|resume|advance|step|stop,
                      expectedState:string,deadlineAt:unixSeconds,payload:existingActionPayload}
GET  /status         lease, phase, pending, capacity and recovery information
GET  /lease-request/{requestId}          original admission result
GET  /receipt/{commandId}               original command receipt
Binding = {runRecordId,runId,scenarioVersionId,sceneSnapshotHash,algorithmVersionId,
           algorithmSnapshotHash,gatewayId,source,sensors,
           dynamicsResourceHash?,sensorFaultHash?,trafficPlanHash?}
```

- ownerId 和 creationRequestId 由服务端校验，不能从旧记录补猜。旧命令体上限 64 KiB，命令截止 1.5 s，READY 每 10 s 保活，TTL 30 s，连续推进仅在已核验剩余时间大于 10 s 时复用。保留旧 60 / 扩展 240 步能力协商，不用新协议突破上限。
- 阶段 1–2 仍由管理逐步请求。阶段 3 由平台把已授权的有限循环委托 S 节点的单一协调器，原生执行内核与命令校验仍逐帧执行，保留原状态、暂停/停止优先、命令 ID、回执与计时字段。新增 `POST /internal/v1/runs/{runId}/loops` 带 `{loopId,kind,maxSteps,archiveMode,bindingHash,ownerId,creationRequestId}`，GET 同路径加 `/{loopId}` 查水位、状态和最终回执。入口一旦选定就禁止另一协调器推进。不能证实计时范围等价时保留原分段并另报新段，缺段明确 missing。
- M 在主库保存申请和外部控制意图，阶段 3 委托循环时只提交一次有界授权，不由 M 重发每步。S 核对身份、代次、世界、实际 Actor、期望状态、截止和在途锁。先写防重意图，再进入不可逆原生调用，验证实际结果后持久化原回执，再返回成功。幂等作用域为项目、操作、owner、Run、epoch、fence 和原请求 ID，另对命令 ID 建全局冲突保护。相同 ID 不同指纹或换操作者一律拒绝。旧代请求不走写接口重放，授权只读查询可查原收据。
- 正常结果丢失时保留原请求，只查不重发。请求表有界并按原规则淘汰，持久保存退窗边界和注销代次，80% 仅作内部告警。退窗后不再执行旧 ID。若崩溃发生在 CARLA 生效与回执落盘之间，记 UNKNOWN，查原生世界、时钟与回执。无证不重复 tick，不承诺异构系统间原子恰好一次。
- 过期普通启动和续租返回 lease_expired。仅原身份、原世界、Actor、绑定、有效同代且无在途，按既有受限停止通道核对。续租回执丢失使用 `stop.payload={reconcileRenewId}`，网关锁内核对迟到受理、退窗或无在途后再提交。已受理先核原 ID，退窗或来源不明保持隔离。该通道不能初始化、无限续期、换人或恢复驾驶。管理员也不能接管。停止、物理读回、世界时钟、数据发布及释放分别留证。
- 版本切换与 OpenDRIVE 由 S 本地监督逻辑执行，内层复用原操作 ID、独占和退订回读。M 经认证发受限请求，不能伪装 loopback。版本更换需核进程、SDK、世界及空闲证据，操作中不复用旧 Actor 标识。
- 专项按 §78 保留 60±0.5 km/h 连续 0.5 s 触发及低于 0.1 m/s 连续 0.5 s 规则。原生 STOPPED 只表示物理停止。证据核验完成才有专项 COMPLETED/completed，明确人工中止为 STOPPED/cancelled，保护、恢复或归档失败为 FAILED/failed。未知未决不提前释放，确认不可恢复按 §78.3 保留锁与报告。绝不重开终态。

## 5　算法、四车与外部台架

### 5.1　槽及同帧协议

1. M 调 I 的 `POST /internal/v1/slots/reservations`，传 `{reservationId,taskId,runId,versionId,artifactSha256,contract,paramsHash,deviceProfile,quota,deadline}`。回 `{slotId,slotEpoch,position,state,expiresAt,capabilities,artifactSha256}`。GET 同资源查询，POST `/{reservationId}/release` 幂等释放。受权试跑走 `POST /internal/v1/trials`，沿用原参数和输出，标识非真实 Run。单槽 FIFO，队满拒绝，等候有截止。健康按制品验签、进程握手、契约探测、设备及配额分别登记。失去心跳即禁止发新帧，释放前确认进程树退出和资源回收。
2. S 调 `POST /internal/v1/slots/{slotId}/frames`。外层携带 FrameKey、slotEpoch、算法版本和截止。旧 sensor REST 作为完整内层，媒体类型 `application/vnd.aw-hil.carla-sensor-frame`，四字节大端头长、UTF-8 头和依 descriptors 顺序拼接的原字节。头与回复各 ≤16 KiB，每份传感器载荷 ≤4 MiB。精确白名单与冻结端点都要验证。输入头含下列字段，见 `R/sensor_algorithm.py:24-39,120-126,220-241,264-282,411-475`。

```text
Input = {schemaVersion:"aw-hil.carla-sensor-rest/1",requestId,runId,runRecordId,
         algorithmVersionId,source,frame,simulationTime,ego,sensors:[Descriptor]}
Descriptor = {kind,sensorId,parentId,generation,frame,timestamp,metadata,bytes,sha256}
Reply = {schemaVersion,requestId,frame,control:{throttle,brake,steer},
         plan:[{x,y,relativeTimeSec}]}
```

ego 保留 actorId、x/y/z、pitch/yaw/roll、vx/vy/vz、ax/ay/az 和 wx/wy/wz 的原生单位及坐标系。当前仅 LiDAR XYZI、雷达速度/方位/仰角/深度小端 float32 输入，不能以归档相机反推相机算法已接通。控制有限，油门和制动各 0–1 且不可同时非零，转向 −1…1。此协议必须同时返回控制与 1–32 个规划点，坐标在 ±1000 内，时间严格递增且在 (0,10] 秒。只下发合规控制，规划作证据。轨迹单独控制需另有已验证适配，当前拒绝。进程 `aw-hil.algorithm-process/1` 保留 JSON 行 init/ready、step/control 回显，插件 `aw-hil.braking/1.0` 保留原键与制动值。未接通的感知、定位等只分配能力位，不臆造输出。

**降级分界**　同帧传感器链的 50 ms 包含收集、构包、网络、计算与验证。失联、非法或迟到回包、崩溃时，在有效写权下零油门满刹，核实安全步并锁停、关闭通道，记录原始输入摘要、实际交付摘要、帧、原因、期望与实测。保留 `PRODUCT_SPEC.md:647,723` 和 `R/pid_baseline.py:188-214` 的专用策略。只有原 PID 插件内部明确超时且策略响应在外层期限内可验证时，才允许对已确认控制执行第 1/2 次 hold，缺前令或连续第 3 次即 safe-stop。hold 仍受本地制动下限及世界帧、仿真时间未变的约束。跨机 RPC 超时不得按插件 hold 处理。若原预算无法区分二者，禁止启用该远程插件组合，提请裁决，不能延时或改控制判据。内置专项控制、原生 PID 的世界访问、车辆保护和恢复仍在 S，不给 I 任何 CARLA 写权。

### 5.2　四车

旧 `GET /health`、`GET /v1/runs/{runId}`、`POST /v1/runs/{runId}/{inject|schedule|ack}` 仍属隔离协议。跨机 18102 另以 `/internal/v1/cloud/runs/{runId}` 提供查询及 schedule、ack 两个子操作，禁止 inject。保留 `aw-hil.cloud-control/1`、`aw-hil.cooperative/1` 和逐车签名原文，见 `C/protocol.py:16-53,80-130`、`C/service.py:121-215`、`R/cloud_fleet.py:105-145,368-450`。

```text
Schedule = {frame:F,timestampMs:round(simulationTime*1000),messages:[{bsm,signature}] x 4}
bsm = {vutId,seq,frame,timestampMs,x,y,speedMps,yawDeg}
Result = {runId,frame,timestampMs,status,alerts,commands:[Command] x 4,injection}
Command = {commandId,vutId,frame,priority,action,targetSpeedMps,followingDistanceM,routeOffsetM,reason}
AckBatch = {frame:F,messages:[{ack,signature}] x 4}
ack = {commandId,vutId,frame:F,applied,speedMps}
```

- V1–V4 各一份，分别用原车辆密钥对规范编码 `[kind,runId,message]` 计算 HMAC-SHA256，kind 为 bsm 或 ack。先校验身份、唯一性、字段范围、签名、外层连续帧、仿真时差及冻结计划。变换后独立检查逐车序号、时戳与运动异常，注入标记不能充当检出结果。命令 ID 为 runId.F.vutId，逐车核版本、数值、动作和降级。四车控制同批下发、只推进一次，按 F+1 实际控制与车速回读，ACK 引用原调度 F，证据同时记录结果帧 F+1。云端核 ACK 后关闭本帧。缺 ACK、重放冲突或篡改不得算完成。
- 只在显式隔离空世界、专用服务、冻结试验计划和独立测试凭据同时满足时，**本机**测试进程可提交 `{frame,step,vutId,kind,value}`。支持原位置、速度、时间戳、重复、延迟、丢失、乱序、断开和冲突类型。隔离执行严格匹配原计划，先验真 BSM 再变换。记录变换前后、独立检出、降级、恢复、每车指令及 ACK。保留末三帧正常且逐车确认的既有实验判据。
- 旧带注入链在同机隔离多进程环境复测。分机试验如需注入，只允许在 I 隔离机由本机受控试验进程预置并执行同一已审批计划，S 只发正常签名数据。此部署变化须单独审定且经过负向验证，否则该组合 blocked。禁止隧道、代签、代理伪造本机来源或把测试密钥装入生产。生产模式不导入变换模块。任何部署都不为未获批准的四车模式开放运行能力。

### 5.3　外部台架

S 侧仅保留 `aw-hil.isolated-controller/1` 适配点。先核查 Run、帧、时钟、单位、signalMapHash、心跳、独立物理急停和隔离联锁，再做被动观测。实物授权和断使能证明不齐全始终 blocked。台架无原生写权限，不接实车执行器，不从软件隔离链推断台架通过。

## 6　缓存、封存与归档

### 6.1　服务接口

以下路径相对于 `/internal/v1`。K 代表 `/runs/{runId}`。变更操作带 Context、RunKey 或受授权的冻结上下文，状态转换以期望版本 CAS 提交。数据写使用在有效期内签发的 Run 专属写票据，限生产者、流、代次、帧范围、字节和截止。停止后只能补齐已发生边界内的证据，不能凭数据票据取得驾驶权。

| 请求和调用者 | 消息内容 | 返回及校验 |
|---|---|---|
| M/S → C `POST K/prepare` | 任务引用、冻结包及摘要、采样表、预期生产者及流、分配身份和保留策略版本。预留不填未知起始帧或未选日志模式 | `{ingestId,shardEpoch,limits,credits,writerGrants}`。预留意图和快照可持久读取后才准启动。同 Run 不得改绑 |
| S → C `POST K/bind-start`，M → C `POST K/bind-mode` | start 生效后按真实回执单次绑定来源、RunKey 与起始帧。由原入口在首次业务推进前按 CAS 选择 strict 或显式 realtime-wal。四车用准备完成的真实时钟，不套用单车 WAL | 回绑定摘要和版本。未推进即停止单独记录。绑定失败保留已发生的启动状态，停步、恢复并报告。见 `R/carla_runtime_provider.py:982-999`、`P/main.py:2028-2053,4068-4073` |
| S → C `PUT K/commands/{commandId}/intent` 和 `/result`，S/M → C `GET K/commands/{commandId}` | 同步控制专用通道，带业务指纹、代次、原命令或原回执及摘要。分别保留停止与恢复容量，不进普通数据队列 | 持久承诺后回原 ID 和摘要。S 只有最小防重意图和结果摘要，完整回执由 C ingest 保存，不能直接写平台主库。C 失联拒绝新增驾驶写，原安全处置仍可执行但只记录本机最小安全事实，无法持久确认的结果保留 UNKNOWN |
| S/I → C `POST K/reservations` | 下一步序号和帧窗口、各流最大包数和原始字节数、有效期、预期命令 ID | 返回不可重复消费的额度 ID、剩余包数、字节数、有效期和首错。信用额度代表预留，不代表收到数据 |
| S/I → C `PUT K/streams/{streamId}/packets/{sequence}` | FrameKey、额度 ID、Descriptor、载荷摘要、长度及未变的二进制数据。算法证据用独立流及 schema，原输入可只引用同摘要的完整包，发生变换时另存实际交付字节和故障计划 | 同键同摘要查原水位，异摘要 409 并锁存。受理可回 202 和查询引用，不能据此释放未确认字节。持久完成回提交序号及摘要 |
| S 或阶段 1/2 的 M → C `POST K/frames` | 按模式区分。单车为 FrameKey、commandId、原 `aw-hil.carla-run-frame/1`、原回执、输入/输出帧、算法与碰撞引用、实际控制、状态、事件、前序摘要 | 四车为下述 FleetFrame。每类记录唯一指定生产者。阶段 1–2 四车由 S 直接写入，M 不重复提交。单车原帧仍只含 schemaVersion、frame、simulationTime、wallStepMs、ego、control。回 appended、synced、数据缺口和链头 |
| S/M → C `GET K/watermarks`、`POST K/flush` | 分片代次、各流目标序号和期望链头 | 逐流返回连续水位、在途、缺口、额度、首错、刷盘批次。暂停先停止派发再排空，超期不伪报 PAUSED 成功 |
| S → C `POST K/raw-seal` | 原生确认的起止帧、各流最终序号、传感器代次、采样时钟、缺失范围、停止尝试 ID | 仅已确认区间可进入原始清单。独立于平台终态，返回兼容 rawSensorArchive 摘要或明确失败。不得等待一个依赖本次停止回执的最终封存 |
| M → C `POST K/seal` | 单车含已确认停止回执、动力学与时钟恢复、碰撞及交通清理、raw 清单、逐帧日志同步水位、作业结束原因和摘要。四车为 FleetSeal | 同步、复算并以单发布者原子生成只读证据版本，回 `{sealId,manifestSha256,coverage,watermarks}`。失败封存只能读取诊断，不能变为成功清单 |
| 任一生产者 → C `POST K/faults`，M → C `POST K/abort` | 首错、发生点、是否已写车、实际帧、最后可证水位、受影响对象、recoveryRequired | 关闭对应代次、记录缺口与失败，拒绝迟到成功。C 不可达时本机持久安全意图及平台未决防止重开，恢复后只添事故证据 |
| C → L `PUT /objects/{sha256}`、`POST K/manifests`、`GET K/replication/{sealId}` | 授权对象、清单、保留策略、先前水位或对象分块范围 | 对象大小及摘要、版本 ID、读取复核、锁期、故障域与副本签名。ETag 不代替内容哈希。只读版本与多副本完成分开发证 |
| C 回放 → C ingest 或 L `GET K/manifests/{digest}`、`GET /objects/{sha256}` | 只读凭证、清单版本和授权的字节区间 | 按验证过的分块/整包返回，读进程无权直接开另一服务目录。M 经 C 的 `GET K/replay?offset&limit` 取兼容页，保留原 500 帧上界 |
| M → L `GET K/evidence/{digest}`、`PUT K/reports/{reportId}`、`POST /exports`、`GET /exports/{id}` | 证据摘要、规则版本、作业幂等键、范围、格式、授权项目、到期时间 | 固定证据集、报告对象哈希、作业状态和授权下载。保留 JSON、CSV 及现有其他格式。对外传输须指定对接方、字段白名单、导出摘要和接收回执，禁默认外发 |

**四车联合类型**　按 `mode=multi-vut` 选用 `FleetFrame={frameKey:FleetKey+帧时钟,inputFrame:F,resultFrame:F+1,signedBsm[4],commands[4],controls[4],readbacks[4],signedAcks[4],injection,alerts,cloudAuditRef,originalFrame}`。每个 commandId 和 ACK 按 V1–V4 逐一对应。`FleetSeal={runId,snapshotHash,originalSeal:{state,reason,completedSteps,restored,cleanup,preparation,framesSha256,bindingSha256,receiptMac,sealSha256},cloudAuditHead,rawCoverage}` 引用原始有序帧、各车动力学回执和云控链。按旧算法对原帧重算 framesSha256，按原被认证字段核 receiptMac，追加内容由外层签名覆盖。未配置的 raw 明示不适用，不能捏造单车 lease、停止回执、缺失签名或原始包。保留 `R/fleet_runtime.py:175-266,276-296`、`P/fleet_runs.py:32-44,154-184` 的验签与清理约束。

**迁移权限**　C 的迁移作业通过 `POST K/migrations/claim` 原子固定 seal、分片代次、对象引用和期限，凭只读票据经 ingest 的 manifests 和 objects 接口取数。向 L 提交后由 C 用独立读身份冷读复核，按 `POST K/migrations/commit-location` 提交 `{claimId,expectedRevision,sealId,replicaProof,coldReadDigest}`。只有 ingest 的内部回收器可在版本与保留锁条件满足后删除热对象。claim 过期只允许按位置和收据恢复，不得由作业进程开卷删除。评估报告写入后保留对原不可变 manifest 的引用。

**数据中心与归档读取责任**　M 经 `/internal/v1/data-center` 向 L 映射原 overview、catalog、lineage、archive-policies、archive、archives、exports 和 cleanup，冻结原字段和原外部权限。M 传版本化项目范围与只读投影引用，禁止传送活字典、内存句柄、目录或全库凭据。L 返回派生结果，M 以相同状态和格式转交。P18 人工归档记录仍是业务清单，不能用来证明底层对象已经复制。历史回放显式标注旧数据来源和原覆盖率。迁移前由原所有者以受控只读接口导出并验证，装入固定证据版本后才可用于重新评估，不得按现值补造历史记录。运行中仅展示实时诊断，正式报告只读归档。

### 6.2　写入协议和停止顺序

1. **先留额度再推进。** 对预计 F+1 的每个源按最大原包大小、最迟回调时刻及状态记录预留。额度以唯一逻辑包计，覆盖传输、等待、写入和同步全程，不在每端各扩一个队列。发送侧仅持有已获额度的有界在途字节、帧关联表和网络缓冲，计入资源上限，无落地归档或离线补传盘。超配、不可界定的源或无法按截止保证预留时不准入。预留未消费可在证明未写车后释放，已消费未决不得因超时重复授予。
2. **采集与控制独立。** 发布原生回调前校验世界、父车、传感器、代次和原生时间戳。回调只移交受限载荷，协议工作线程送 C。世界确认为 F+1 后，帧记录与可能先到或后到的原始包按帧归并。低频源未知相位的 missingCount 保持 null，不能补零。无对应已推进证据的包隔离，不能纳入正式清单。算法和 S 的不同流以同一个 FrameKey 中的 Run 和帧关联，生产者及序号各自独立。
3. **落盘才发持久确认。** 包写入私有临时对象，校长度、刷盘、原子替换并同步目录或等价持久化屏障，再提交去重记录与索引，同步事务成功后发 DURABLE。崩溃遗留对象按意图和摘要重查，禁止猜测补签。每流保存 `(runId,assignmentEpoch,shardEpoch,producer,streamId,sequence)` 唯一键，再对同源帧及 commandId 建唯一约束。完全相同时只返回原确认。丢失 ACK 先查水位和摘要，允许按同键提交已证明缺失的不可变块，禁止重放控制或重新采样。已终结代次只读。
4. **两种模式分账。** strict 默认，逐帧遥测与回执同步确认后才允许下一业务步。原始包沿用异步尾回调机制，水位单列，未同步包绝不显示已归档。realtime-wal 只适用于显式选择的外部传感器算法 Run，遵守 §73.6。完整写 OS 文件缓存后的 accepted 只作为原流程推进回执，后台批量同步后的 synced 才是归档确认。原始包和同步控制防重账本不套用 WAL 豁免。默认 32 条、8 条一批、0.1 秒，保留原包限额、步数、磁盘预留和截止，见 [底稿 §4](baseline.md)。不混账、不切模式、不把 OS 缓存等同断电持久性。
5. **满、错和停止。** 首错进入不可覆盖的失败记录，主动通知和写车前水位校验并用。写车前出错直接阻止普通推进。已推进则保留真实帧和控制回读，及时进入安全停车和恢复，不能回滚世界或补造缺包。安全停止有独立控制容量，不等待数据队列空闲。S 在原 0.75 s 收尾预算内完成原始排空和 raw-seal，0.25 s 尾回调等待包含在内，不叠加延长 1.5 s 命令截止。C 按相同收尾令牌与保守截止关闭发布窗口。超时前未满足全部条件的暂存对象永久隔离，迟到写不能使失败清单转正。已提交仅 ACK 丢失时先只读重查，禁止二次发布。
6. **停止回执后最终封存。** M 收到单车原生停止回执或四车经过验证的终态与清理证据后才发最终 seal，核对停止标记、全部生产者水位、冻结包、命令和逐帧链。C 先保留可核验封存版，S 按既有条件独立释放驾驶权，禁止持锁等长期复制。已确认落盘但发布回执丢失只按原 ID 对账。明确证据失败进入失败终态，不得以物理 STOPPED 判业务成功。长期迁移不占驾驶步，未取得 L 的已验证不可变版本不出评估。迁移失败冻结数据发布、记录失败与告警，已冻结的业务终态不因冷存重试重开或被改写。
7. **可靠性边界。** 承诺每个已持久确认的对象经服务重启仍可核验，正常通过必须逐包零缺失、零静默丢弃。若传感器产生后且 C 持久化之前生产机永久损坏，纯内存字节不可凭空恢复。此窗口以预留意图、期望帧和各流缺口证明不完整，失败锁停。若要求此窗口也耐整机永久损坏，须在采集源增加可重放能力或独立同步采集冗余，并单独验证。禁止虚称现有单机拓扑能覆盖该故障。

### 6.3　字节兼容与复制

- 旧版本按 `aw-hil.carla-raw-sensors/1` 及原目录读取器处理 `uint32_be(headerBytes) || originalHeaderJson || raw`。历史冻结包和原始摘要不重写。新内部对象版本 2 拟用标准库 zlib 无损 DEFLATE（带 zlib 封装），或显式 identity。压缩在缓存服务执行，不改变线上输入字节。新清单明确版本、codec、原始和存储长度、两种 SHA-256、旧头原字节及其摘要。以清单版本选择解码器，未知版本、无效编码、截断、尾部垃圾或多流拼接均拒绝，不猜格式。
- 新对象按 `uint32_be(metaLen) || metaJson || originalHeaderBytes || storedPayload`。meta 包含 `{version:2,codec,headerLen,headerSha256,rawLen,rawSha256,storedLen,storedSha256}`。元数据和头长上限分别配置并冻结，必须在分配前验证总长与合法帧。按原 32 MiB 包上限和声明长度小者限制流式解压，要求真实结束、无剩余、长度一致。编码时对原始字节逐块比较解码结果，再核原始摘要。回读时重新验证存储摘要、解码长度及原始 SHA-256。旧下载重建原始响应和响应头，不向旧客户下发内部封装。压缩异常不得伪装为裸包成功。
- 封存清单按 Run/来源/帧/序号确定顺序，签名覆盖快照、首尾原生帧、逐流数量与缺失、控制和原始对象摘要、动力学和恢复回执、交通及碰撞、算法和云控审计引用、停止原因、规则版本和覆盖状态。评估及报告为指向原清单的新不可变对象，避免循环摘要。副本证明绑定 `{sealId,manifestSha256,objectVersionSetHash,policyVersion,verifiedDomains[],verifiedAt,retentionUntil,keyId,signature}`。
- 回收必须同时满足清单逐项复核、获批独立副本数达标、逐副本读取摘要一致、无读锁或保全、保留策略允许、位置指针 CAS 成功且冷读验证成功。先记录回收意图，再删除可回收热对象并记录结果。旧 P18 的清理操作仍只作用于既有清单和导出范围，不具有删除受保护归档证据的权限。

## 7　错误分类、超时与熔断

| 类别 | 可验证条件和示例 | 调用者动作 |
|---|---|---|
| REJECTED 不可重试 | 身份/权限 401/403，旧代或指纹冲突 409，版本不支持 415/426，格式 422，哈希或来源失败 | 预检拒绝。运行中按安全规则锁停，审计证据。修复输入或审批后使用新操作，原 Run 不补写 |
| RETRYABLE 有界重试 | 只读依赖暂不可达，或有可信 429/503、admitted=false，能证明未受理 | 仅只读、非实时且可幂等操作在原期限内重试。实时容量不足立即停止，不排队等待。明确拒绝也不自动重发驾驶动作 |
| UNKNOWN 结果未知 | 写字节已发后断连、超时、网关重启、响应破损、查不到回执、未经认证的拒绝 | 冻结在途，按原请求、epoch、fence、摘要向原端点 GET。只读对账仍未知则锁停待处置。404 不能证明未执行，禁止改 ID 再写 |
| 已确认故障 | ENOSPC、刷盘失败、非法算法结果或原生恢复不一致 | 记录首错，停止并按业务失败处理。不得用成功重试抹去已确认的失败。若还存在未知物理效果，同时保留恢复锁 |

**拟定内部调用预算，仅作故障控制参数。** 保持现有更严格预算，取剩余父截止、冻结算法/插件预算、接口上限三者最小。连接、排队、TLS、读取和重试共用一份预算。所有池和队列均设字节、数量和等待上限。未配置上限禁止 ready。

- 驾驶、调度与算法写请求自动重试 0 次。首次结果未知、超期或非法即对该 Run 断开普通写，保护停车、对账和释放使用独立保留通道。S 端安全联锁不依赖远端响应。既有云控客户端 3 s、ACK 看门狗默认 5000 ms 是上限，不可借此放宽小于它的父截止。旧服务已有重复检测，不能据此重复推进。
- 非实时内部查询、探针和元数据请求建议连接上限 1 s、单次总上限 2 s，父操作上限 6 s。只读和经确认缺失的不可变块最多额外 2 次，退避 100/200 ms 加有界抖动，若 Retry-After 越界则停止。原生采集、建车、切图、旧客户端继续按原接口预算，不套用普通查询超时。
- 冷迁移和导出按有限分块、每块最长 30 s，单作业时间/字节额度在提交时确定，超过即挂起报警。按对端和操作分隔熔断器，非实时连续 3 次传输失败开路 10 s，半开只放一次只读探针，核验服务身份、版本、就绪和水位后再开放。已挂起写须查账，不随熔断器自动恢复。上述数值为待测配置，不是招标门槛。

## 8　时间、身份和证据安全

**时间。** 以 CARLA 原生 frame 和 simulationTime 作为物理顺序，保留 0.05 s 固定仿真步与原始时间容差。准备帧、业务步、停车/清理帧分别编号，原生 F 保留不重排。UTC 用于跨机观察和审计，单机超时用单调时钟，不相减不同主机单调值。核心网规划 IEEE 1588 PTP，优先硬件时间戳，核验网卡、交换机和主/备时钟源，记录 Grandmaster、offset、路径不对称、不确定度和切换事件。NTP 仅作非实时校时与告警参考，不用软件同步数据断言亚毫秒实测。

跨机接收方用 `min(本地上限, 发送端绝对截止 − 本地UTC − 双端不确定度上界)` 转成本地单调截止。剩余非正、时间倒退、源失锁或误差界不可信即拒绝新写，主动锁停。过期租约不因校时延长。允许的误差上限由实测时钟预算和协议容差共同限定，未标定前不启用集群闭环。阶段 4 分别记录网络单向时延与往返、缓存服务和介质时延、算法耗时、仿真步墙钟、引擎帧率与大屏刷新，不以 RTT/2、仿真步或软件分段替代单向实测。

**身份与隔离。** 入口可信身份验证、短期委托、逐跳 mTLS、项目级权限和对象级授权同时生效。仅暴露同源 443，WS 握手、订阅、重连和控制帧分别验权。Origin 精确白名单，禁任意跨域、身份头伪造与浏览器转发执行密钥。集群禁用匿名管理员回退，不改旧单机回归数据。旧 admin/operator/viewer 和现有 Run 身份取交集，开发权限须显式新授予，不将 viewer 自动升级。角色映射属于阶段 3 的待批安全变化。

| 授权身份 | 允许 | 硬禁止 |
|---|---|---|
| 管理员 | 维护账号、权限、资源配额、保留策略，查授权审计。执行需另有运行授权 | 冒领、篡改证据、旁路引擎、代签注入 |
| 测试人员 | 项目内编辑与绑定、预检、创建及控制本人 Run、读授权证据、审批范围内导出 | 超项目读写、绕过冻结和原始包访问控制 |
| 开发人员 | 注册、版本化、受限离线试跑、查看授权脱敏诊断和编辑许可范围内的草稿 | 默认不可驾驶正式任务、下载原始测试载荷、改权限或改业务判据 |
| 设备和服务身份 | D 仅监控主题，O 仅采集告警。服务只按表内调用对和操作授权 | 任何未显式授予的动作、越域转发或用于交互登录 |

所有算法制品、快照、测试数据、临时文件、日志、导出与备份在传输和存储时加密。内部采用受支持的 TLS 1.3 配置，存储采用设备加密和经批准的认证加密封装，按项目分密钥，密钥由独立受管设施托管和轮换。冻结记录保存密钥版本引用，禁止写入明文密钥。制品签名与摘要核验后才可在无特权、只读根、受控临时空间、限制出站和设备配额下运行。禁止算法进程访问宿主控制套接字、其他项目、CARLA、长效凭据或任意原始对象。

准入意图、拒绝、每个关键回执、分区、故障恢复、读原件、导出、角色变更和清理写入追加式审计。记录 UTC、主体、作用域、对象与摘要、traceId、前条摘要、序号、结果和签名。独立审计权限将签名检查点和审计段写入受保留锁保护的不可改写对象（WORM），跨域校验链与锚点，定期验证删除被拒和离线恢复。普通管理员不得解锁或删除。审计不可持久化时拒绝新增控制，原持有者仍可安全停止、对账和释放，按原合同标 auditIncomplete 并独立报警。散列链自身不等于不可篡改。证书吊销、数据密钥恢复、对象锁和等保三级均须用现场证据验收。
