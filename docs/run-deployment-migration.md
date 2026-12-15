# 工作站、仿真运行时与 Run 归档迁移

适用于从前端直连引擎或独立四车网关迁移的部署。本文按仓库代码整理。本次未启动现场服务、写 CARLA 世界、运行台架脚本或迁移现场历史数据。部署示例供受控环境使用，不能作为现场验收记录。

## 1. 统一服务地址

| 调用方 | 地址与配置 | 边界 |
| --- | --- | --- |
| 浏览器 | 同源工作站，开发默认 5173，预览默认 4173 | 页面只请求 `/api/*`、`/engine-api/*` 和 `/engine-ws` |
| Vite | [vite.platform.config.ts](../apps/sim-workstation/vite.platform.config.ts) 读取 `VITE_BACKEND_URL`，默认 `http://127.0.0.1:8000` | 三类请求全部到平台，保留 Host、Origin、请求路径和 WebSocket 升级 |
| 平台 `app.main:app` | `AW_HIL_CARLA_GATEWAY_URL`，默认 `http://127.0.0.1:8001` | 平台负责业务、身份、编排和回放，实时请求由[工作站桥](../services/platform-api/app/workstation_bridge.py)转发 |
| 运行时 `backend/main:app` | 在 `backend` 目录启动 `main:app`，使用匹配的 CARLA Python wheel | 单车、四车共享世界写入门禁、动作调度和仿真时钟，单 worker，关闭自动重载 |

**升级前先停写并保存原配置。** 核清活动 Run 和未确认命令，保留原程序、版本、密钥版本与完整归档，再切换平台和前端。环境变量只能放在对应进程中。

1. 前端移除 `VITE_ENGINE_BACKEND_URL` 和直接改写到网关的旧代理。只设置平台的 HTTP(S) 源地址，不能附带路径、查询、凭据或使用网关端口 8001。使用 `npm run dev`、`npm run build`、`npm run preview` 时已指定正式配置。默认 Vite 通过 `vite.config.js` 加载相同入口。旧 `vite.config.ts` 仅为保持既有会话在线而保留，禁止显式用于新部署。换配置后须重启对应前端进程，静态部署还需同步修正代理规则。
2. 平台使用同一目标地址访问单车与四车运行时接口。单车正式执行需平台 `AW_HIL_ENABLE_GATEWAY_EXECUTION=1`、运行时 `AISTAR_ENABLE_RUN_EXECUTION=1`，并给两端提供一致的 `AW_HIL_CARLA_EXECUTION_KEY`。只读部署保持执行开关关闭。该开关只管正式 Run，工作站手动控制另有写权限和世界门禁。
3. 启用四车时按[隔离四车手册](cloud-fleet-deployment.md)部署，平台和运行时都设 `AW_HIL_ENABLE_FLEET=1` 并共享独立的 `AW_HIL_FLEET_KEY`。平台唯一运行时地址必须为 `http://127.0.0.1:端口`。移除旧 `AW_HIL_FLEET_GATEWAY_URL`，仍存在时必须与统一地址逐字一致。旧 `backend/fleet_gateway.py` 只把兼容参数转交给 `main:app`，不得另开第二个写入进程。
4. 四车运行时仅在 `AW_CLOUD_MODE=isolated`、`CARLA_HOST=127.0.0.1`、`CARLA_PORT=24000…47996`、`AISTAR_AUTO_START_CARLA=0`、`AISTAR_AUTO_CONNECT_CARLA=0` 下使用。清除 `AISTAR_RESUME_SESSION_FILE`。将 `AW_HIL_FLEET_ARCHIVE_DIR` 和 `AISTAR_DATA_DIR` 指向独立目录。预检要求异步空世界和可核验的 OpenDRIVE。禁止接管已有单车会话、实车或生产云控。共享代码和进程不允许两个 Run 并发写同一世界。

### 工作站来源与权限

- 默认只信任回环对端和本机网页。平台和运行时禁用代理头解析。前端不得添加 `Forwarded`、`X-Forwarded-*`、`Via`、`X-Real-IP` 或执行密钥头。客户端身份头用于平台校验，不转交给运行时。
- 单车私网部署可在平台明确设置 `AW_HIL_WORKSTATION_TRUSTED_PROXIES` 为逗号分隔的受信私网代理 IP、CIDR 或服务名，`AW_HIL_WORKSTATION_ORIGINS` 为逗号分隔的完整网页源地址，例如 `https://workstation.lab:4173`。非回环代理的写操作和 WebSocket 必须带有效 Origin。工作站桥只连接回环或私网地址，拒绝公共地址和重定向。上述配置不会放宽四车直连回环限制。
- [Compose](../deploy/docker-compose.yml) 中前端目标为 `http://platform-api:8000`，平台信任 `sim-workstation`，由平台解析运行时地址 `http://host.docker.internal:8001`。该容器示例适用于可达单车网关的环境。四车使用同机的回环部署。
- 平台使用 `X-AW-User` 指定已有用户 ID。查看者可查询统一目录和回放。操作员及管理员可执行获授权的写操作和批量回填。未知身份不能写入。缺省身份按本地单用户规则回落到内置管理员，因此必须限制服务暴露范围，不能将身份头当作公网登录凭证。
- 工作站桥只转发明确允许的状态、媒体、参与者和操作路径。相机接口保留原始 JPEG、帧号和配对检测头，WebSocket 接收上游状态，客户端只允许心跳。执行、四车管理和执行密钥均不开放给工作站桥。超时或连接中断时按原操作号或 Run ID 查询，禁止重发控制命令。

切换后先在浏览器检查同源 `GET /api/v1/engine/gateway`、`GET /engine-api/status` 与 `/engine-ws`。Vite 转发的实时 HTTP 响应应含 `X-AW-Workstation-Proxy: platform-api`。仍需核对响应状态、网关身份和实际连接情况，代理头只能证明经过该代理。四车另查 `GET /api/v1/cloud-control/readiness`。缺少空世界、回读或授权时保持禁写。

## 2. 数据存放与备份

| 位置 | 保存内容 |
| --- | --- |
| `AW_HIL_REPLAY_DIR` | 单车原始回放，含可用的冻结快照和已确认记录 |
| `AW_HIL_MANAGEMENT_DIR` | 任务、资源、用户、审计、`fleet-runs` 四车平台档案和 `run-repository` 统一目录 |
| `AW_HIL_MANAGEMENT_DIR/run-repository/runs.sqlite3` | 本地 SQLite 关系索引，含任务、Run、资源版本、帧、事件、告警、测评和指标 |
| `AW_HIL_MANAGEMENT_DIR/run-repository/objects/<摘要前两位>/<SHA-256>.json` | 按内容摘要保存的快照关联数据、原档副本、逐帧对象、清单和评价 |
| `AW_HIL_FLEET_ARCHIVE_DIR/{runId}` | 运行时四车绑定、时钟、准备、逐步原始数据和签名封存 |
| `AW_CLOUD_DATA_DIR/cloud-v1.jsonl` | 云控签名审计链，由云控独占写入 |

未设置 `AW_HIL_MANAGEMENT_DIR` 时默认目录为 `services/platform-api/data/management`。迁移时还需同时保存 `AW_HIL_SCENARIO_DIR`、`AW_HIL_EVALUATION_DIR`、`AW_HIL_DATA_CENTER_DIR`、`AISTAR_DATA_DIR` 以及原始传感器归档等实际使用的持久目录。密钥独立保管并记录适用档案与版本。

[统一归档实现](../services/platform-api/app/run_repository.py)先写入对象、同步临时文件并以同卷硬链接发布，再用 SQLite 事务登记关系索引。选择支持硬链接和 SQLite WAL 锁的本地 NTFS 或 POSIX 文件系统。按原档、对象副本、逐帧数据和临时文件合计预留空间。SQLite 使用 WAL 和 `synchronous=FULL`，其日志仅保护关系索引，不能证明控制链路的断电持久性。不要只复制数据库主文件、只复制对象或手工清除未引用文件。

备份时先让所有写入者正常结束，在同一恢复点复制整套目录，保留存在的 `-wal`、`-shm`、临时文件和未完成运行。单独保存版本、目录、Run ID、快照与归档摘要、文件清单、云控审计摘要。恢复演练用隔离副本，禁止双写原目录。

## 3. 历史回填与统一时间线

平台在终态归档和绑定测评入库时建立统一记录。既有原档保留原格式。以下[平台接口](../services/platform-api/app/run_catalog.py)以 `/api/v1/runs` 为前缀，不调用仿真引擎。

| 请求 | 用途 |
| --- | --- |
| `GET /api/v1/runs?taskId=…&offset=0&limit=100` | 已索引列表，可省略任务筛选，不扫描所有历史档案 |
| `GET /{runId}/summary` | 任务归属、模式、状态、帧数、资源、指标、事件与告警数、快照和归档摘要 |
| `GET /{runId}/timeline?offset=0&limit=100` | 按原生帧号排序，每项含 `step`、`frame`、`simulationTime`、`events`、`alerts` 和对象摘要 |
| `GET /{runId}/frames/{frame}` | 按原生帧号查详情。单车含记录帧，四车含 BSM、调度、控制、执行确认及可用的注入证据 |
| `POST /backfill` | 写权限，JSON 只含 `runIds` 数组，每批 1–16 个不重复的规范小写 UUID，逐项审计 |

分页从偏移 0 开始，每页 1–500 条。用时间线返回的 `frame` 查详情，不能把页内行号或业务步号当作原生帧号。四车 `inputFrame` 对应调度及签名确认，`frame` 对应推进后读回。单车碰撞、传感器故障、四车注入和参与者活动按实际证据记录。固定步长 0.05 仿真秒与墙钟时延需分别测量。

首次按 ID 查询缺少索引的 Run 时，平台会尝试在本地核验并登记历史档，可能产生索引与审计写入。已索引 Run 缺某一帧时不会重新导入。单车需要带绑定快照的 CARLA 原档，历史测评只关联已完成且任务、运行和快照摘要一致的最新记录。四车需要唯一所属任务、终态平台归档和原 `AW_HIL_FLEET_KEY`，需通过签名、摘要和评价复算。缺少证据的旧档保留在原存储，不得补造测量、改签或提升验收结论。

### 在隔离副本上分批迁移

先用与原档匹配的版本和密钥恢复平台目录。确认运行时写入开关关闭、平台数据目录指向隔离副本，再在 PowerShell 中执行。以下 POST 会写入副本的对象、索引与审计。输入实际操作员 ID 和从旧任务清单核对过的 Run ID。

```powershell
$base = 'http://127.0.0.1:24945/api/v1/runs'
$actor = Read-Host '已有操作员或管理员 ID'
if ([string]::IsNullOrWhiteSpace($actor)) { throw '未指定身份' }
$headers = @{ 'X-AW-User' = $actor }
$ids = @((Read-Host '规范 Run UUID，多个用英文逗号分隔') -split ',' | ForEach-Object { $_.Trim() })
$body = @{ runIds = $ids } | ConvertTo-Json -Compress
$result = Invoke-RestMethod -Method Post -Uri "$base/backfill" -Headers $headers -ContentType 'application/json' -Body $body
$result.data.results | Select-Object runId, indexed, code, message
if ($result.code -ne 0 -or $result.data.indexed -ne $ids.Count) { throw '存在未回填记录，请按原 ID 核对' }
foreach ($id in $ids) {
    $info = (Invoke-RestMethod -Uri "$base/$id/summary" -Headers $headers).data
    $page = (Invoke-RestMethod -Uri "$base/$id/timeline?offset=0&limit=100" -Headers $headers).data
    if ($info.runId -ne $id -or $page.runId -ne $id -or $info.frameCount -ne $page.total) { throw "摘要或帧数不符 $id" }
    $info | Select-Object runId, mode, state, frameCount, snapshotSha256, archiveSha256
    if ($page.total -gt 0) {
        $frame = $page.frames[0].frame
        (Invoke-RestMethod -Uri "$base/$id/frames/$frame" -Headers $headers).data
    }
}
```

上例只抽查首页及首帧。正式迁移逐页核对全量帧数、首末原生帧、仿真时间顺序、事件、告警、参与者与指标，记录每项结果，对照原任务和原档摘要。单批允许部分成功，不能只看 HTTP 200。相同证据可幂等登记，不同摘要不能覆盖已发布 Run。备份验证通过后再按相同清单迁移目标环境。

## 4. 故障处置

- **403 或 422**　核对用户 ID、角色、Host、Origin、可信代理、请求路径和 UUID 格式。不能通过移除身份头、跳过代理或更换密钥绕过校验。
- **404**　核对原档目录、任务归属、Run ID 和原生帧号。列表中缺记录不代表历史文件已丢失。
- **409 或单项核验失败**　保留冲突对象和原记录，复核封存、签名、对象摘要、索引与清单。禁止手改 SQLite、重签旧档或自动覆盖。损坏的索引与对象应从同一份已验证备份恢复。若需重建，先在独立副本用可验证的原档回填并对账。
- **503 或磁盘异常**　停止新写入，核对可用空间、服务账户权限、文件系统硬链接和锁支持。保留原始资料和未完成记录，恢复后重新核验。
- **运行结果未知**　只读核对原 Run 的任务、网关封存、云控审计及实际世界。回填不触发执行，也不解除运行时锁停。按[四车异常恢复流程](cloud-fleet-deployment.md#5-停止异常与恢复)处置。未证实清理、控制回读和世界恢复前不得继续执行。

归档校验成功仅说明证据可读取且内部一致。`productionAccepted=false` 保持不变。真实 ECU、动力学与传感器标定、时延及长稳验收仍需独立实测。

## 原始传感器归档的离线导入

运行时保留原始包与清单。统一目录先核验并登记对应的已终止单车 Run。管理员在离线环境中使用两个独立目录，源目录只读，目标目录可写。以下示例在仓库根目录运行，变量为已核对的部署路径和 Run UUID。

```powershell
.\.venv312\Scripts\python.exe -B backend/scripts/index_run_sensors.py --repository "$env:AW_HIL_MANAGEMENT_DIR\run-repository" --raw "$env:AISTAR_RAW_SENSOR_ARCHIVE_DIR" --run-id "$env:RUN_ID"
```

程序用运行时原有文件读取器逐包检查相机 BGRA8、LiDAR XYZI 和雷达四元组，核对来源、代次、时钟、元数据、长度与 SHA-256。只在全部可读样本验证通过后提交索引。程序不启动服务、不连接 CARLA，不删除源文件。正常的空点云保留为零字节样本，低采样率、缺帧或丢失记录仍保留原覆盖判定。导入不具备独立证明源档真实性的能力，须保管受信原件和交接摘要。

备份时包含 `objects/<前两位>/<摘要>.bin`、清单对象、`sensor_archives` 和 `sensor_samples` 表。失败时可能留有尚未入索引的不可变文件，不能把它们视为有效样本。排除源档和存储异常后可按同一 Run 重复核验，拒绝用不同的清单覆盖已登记结果。导入后 `GET /api/v1/runs/{runId}/frames/{frame}` 的 `sensorSamples` 返回已核对的种类、时间、编码、长度和摘要，保留原始字节的访问控制。此过程不在实时闭环执行。
