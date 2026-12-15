# B1140 四车云控隔离部署与复验

本手册适用于 Windows 单机、CARLA 1.0 和本项目自建云控。单车与四车共用 `backend/main:app` 进程、世界写入门禁和时钟。四辆 VUT 在同一隔离世界中运行。运行时负责采样、逐车签名、执行调度与回读，云控负责校验、调度、确认和审计。平台冻结任务与 Run，核验归档并生成报告。浏览器只访问平台。旧配置迁移、统一时间线及历史回填见[部署与迁移说明](run-deployment-migration.md)。

本次仅核对部署代码与离线测试路径，未按以下命令启动、迁移或写入现场服务。文中端口和目录均为隔离部署示例。旧独立网关的历史实测不能证明当前统一入口已通过现场验收。

**仅在隔离测试机使用。** 禁止连接实车、生产云控或已有单车会话，禁止代理转发和对外映射云控、网关及管理端口。CARLA 端口也须在主机或网络边界阻止外部访问。管理端沿用本机单用户身份机制，缺省 `X-AW-User` 会使用内置管理员，不能作为公网身份认证。使用受控账户、本机浏览器和独占工作目录。

## 1. 选择运行方式

- **操作员部署**按第 2 至 5 节启动持续运行的独立进程，保留云控、网关、平台三处原始证据。
- **自动复验**直接按第 6 节执行。脚本自行启动临时服务和仿真进程，不能与手动部署共用端口或世界。

示例使用 PowerShell。各进程在独立控制台从仓库根目录开始。先准备 Python 3.12、对应版本的 CARLA 1.0 Windows 发行包与包内 `PythonAPI/carla/dist` 的匹配 wheel。网关客户端和引擎报告的版本字符串须完全一致。依赖分别见 [网关](../backend/requirements.txt)、[云控](../services/cloud-control-service/requirements.txt) 和 [管理服务](../services/platform-api/requirements.txt)。各目录的依赖约束有差异，独立部署宜使用各自验证过的虚拟环境。下文的 `.venv312` 代表相应进程已配置好的解释器。工作台使用 Node.js 24 和锁文件对应的依赖。

## 2. 端口、目录和凭据

| 进程 | 示例端口 | 独占持久目录示例 |
| --- | --- | --- |
| CARLA RPC、流、次级端口 | 24940、24941、24942 | `D:\AW-Fleet\engine` |
| 自建云控 | 24943 | `D:\AW-Fleet\cloud` |
| 单车与四车共用运行时 | 24944 | `D:\AW-Fleet\runtime` 与 `D:\AW-Fleet\gateway` |
| 管理 API | 24945 | `D:\AW-Fleet\platform` 下分库 |
| 工作台联调页面 | 24946 | 无服务密钥或原始证据 |

准备有足够容量的本机目录，限制对应服务账户访问。首次部署用仓库外的新目录。不要把单车历史记录、临时测试数据或其他环境的审计链混入。本机每个服务只运行一个写进程，关闭自动重载。RPC 端口允许 24000–47996。网关还会独占同号 UDP 回环端口作为互斥锁。

由凭据管理工具分别生成 **7 个互不相同** 的高熵随机值。每项须为 32–4096 个不含空格的可打印 ASCII 字符，建议将 32 字节安全随机数编码为 64 个十六进制字符。仅将同一通信角色的同一个值注入下表指定的进程环境。不同角色、不同车辆、单车和四车、测试和生产之间均不能复用。网关会拒绝六项云控密钥中任意两项相同，或四车执行密钥与其中任一项相同的配置。

| 变量 | 持有进程 | 用途 |
| --- | --- | --- |
| `AW_CLOUD_ADMIN_KEY` | 云控、网关 | 调度、确认和受控状态查询，云控也用其派生审计签名密钥 |
| `AW_CLOUD_TEST_KEY` | 隔离云控、隔离网关 | 仅供隔离注入接口使用 |
| `AW_CLOUD_V1_KEY` 至 `AW_CLOUD_V4_KEY` | 云控、网关 | 每辆车独立签署 BSM 和执行确认 |
| `AW_HIL_FLEET_KEY` | 网关、管理 API | 四车网关执行鉴权和封存认证，不得复用单车执行密钥 |

不要在全局环境、命令行、前端 `VITE_*`、任务 JSON、仓库、日志、截图或导出件中存放密钥。引擎和浏览器无需任何一项密钥，平台无需六项云控密钥。轮换管理密钥前保留受保护的旧密钥和只读审计档案，使用新目录启动新链。无法核验旧链时不得截断日志继续写入。

**四车执行密钥也用于历史核验。** 网关以 `AW_HIL_FLEET_KEY` 对带 `aw-hil.fleet-receipt/1:` 域标识的封存摘要计算 HMAC-SHA256，写入 `receiptMac`。平台验证该标签，并从逐帧数据重算 `framesSha256`。重启或离线读取旧 Run 均需要原执行密钥。轮换前应停写，把原密钥版本与对应的网关、平台目录建立移交清单，分别通过保密渠道和备份渠道移交，先在受控环境验证可读。新密钥配新目录，旧档仍以原密钥只读核验，禁止用新密钥重签旧档。

## 3. 按顺序启动

### 3.1 专用 CARLA 空世界

确认所选端口无人使用，无共享世界、人工接管或其他时钟写入者。替换发行包路径。示例与复验脚本同样使用 NullRHI，不会提供渲染或相机帧率证据。

```powershell
$carlaRoot = 'D:\CARLA_1.0'
Set-Location -LiteralPath $carlaRoot
& '.\CarlaUnreal\Binaries\Win64\CarlaUnreal-Win64-Shipping.exe' CarlaUnreal -nullrhi -nosound -unattended -SaveToUserDir '-UserDir=D:\AW-Fleet\engine' -carla-rpc-port=24940 -carla-streaming-port=24941 -carla-secondary-port=24942
```

初始世界须为异步模式，不能有 `vehicle.*`、`walker.*`、`sensor.*` 或 `controller.*`。地图须提供有效 OpenDRIVE。禁止为通过预检而清理其他会话的 Actor。

### 3.2 自建云控

在只注入六项云控密钥的进程环境中执行。

```powershell
$env:AW_CLOUD_MODE = 'isolated'
$env:AW_CLOUD_PORT = '24943'
$env:AW_CLOUD_DATA_DIR = 'D:\AW-Fleet\cloud'
$env:AW_CLOUD_ACK_TIMEOUT_MS = '5000'
Set-Location -LiteralPath '.\services\cloud-control-service'
& '..\..\.venv312\Scripts\python.exe' -m aw_cloud_control
```

另开控制台执行 `Invoke-RestMethod -Uri 'http://127.0.0.1:24943/health'`。核对 `status=ok`、`mode=isolated`、`cloudVersion=aw-hil.cloud-control/1`、`policyVersion=aw-hil.cooperative/1` 和 `productionAccepted=false`。确认超时按墙钟计算，允许 100–60000 ms。云控的 `production` 模式要求移除测试密钥并禁用注入，四车网关只允许 `isolated`。协议和审计恢复见[云控服务说明](../services/cloud-control-service/README.md)。

### 3.3 共用仿真运行时

在持有六项云控密钥和一项四车执行密钥的独立进程环境中执行。移除旧会话恢复变量 `AISTAR_RESUME_SESSION_FILE`，关闭自动启动和自动连接。引擎运行数据与四车归档使用不同的专属目录。URL 使用数字回环地址，不加路径、尾斜杠、查询参数或凭据。

```powershell
$env:AW_CLOUD_MODE = 'isolated'
$env:AW_CLOUD_URL = 'http://127.0.0.1:24943'
$env:AW_HIL_ENABLE_FLEET = '1'
$env:CARLA_ROOT = 'D:\CARLA_1.0'
$env:CARLA_HOST = '127.0.0.1'
$env:CARLA_PORT = '24940'
$env:AISTAR_AUTO_START_CARLA = '0'
$env:AISTAR_AUTO_CONNECT_CARLA = '0'
$env:AISTAR_DATA_DIR = 'D:\AW-Fleet\runtime'
$env:AW_HIL_FLEET_ARCHIVE_DIR = 'D:\AW-Fleet\gateway'
Set-Location -LiteralPath '.\backend'
& '..\.venv312\Scripts\python.exe' -m uvicorn main:app --host 127.0.0.1 --port 24944 --workers 1 --no-access-log --no-proxy-headers
```

四车执行接口只允许平台经 `127.0.0.1` 直连并拒绝代理头。启动时扫描原归档目录，未封存、校验失败或恢复未确认的历史运行会阻塞世界写入。重启会生成新网关身份，原任务不得静默换绑。旧 `fleet_gateway.py` 仅作启动参数兼容，不要与 `main:app` 并行启动。多车预检和执行期间禁止发起单车连接、生成自车或人工接管。

### 3.4 管理服务

只为该进程注入与运行时一致的 `AW_HIL_FLEET_KEY`。平台与运行时都需要 `AW_HIL_ENABLE_FLEET=1`。单车与四车共用 `AW_HIL_CARLA_GATEWAY_URL`。移除旧 `AW_HIL_FLEET_GATEWAY_URL`，两项地址不一致会被拒绝。示例关闭单车正式执行。此时单车未连接符合隔离配置，四车状态以独立预检为准。

```powershell
$env:AW_HIL_ENABLE_FLEET = '1'
$env:AW_HIL_CARLA_GATEWAY_URL = 'http://127.0.0.1:24944'
$env:AW_HIL_ENABLE_GATEWAY_EXECUTION = '0'
$env:AW_HIL_ENABLE_ISOLATED_SENSOR_FAULTS = '0'
$env:AW_HIL_SCENARIO_DIR = 'D:\AW-Fleet\platform\scenario'
$env:AW_HIL_REPLAY_DIR = 'D:\AW-Fleet\platform\replay'
$env:AW_HIL_MANAGEMENT_DIR = 'D:\AW-Fleet\platform\management'
$env:AW_HIL_EVALUATION_DIR = 'D:\AW-Fleet\platform\evaluation'
$env:AW_HIL_DATA_CENTER_DIR = 'D:\AW-Fleet\platform\data-center'
$env:AW_HIL_CARLA_VERSION_STATE_DIR = 'D:\AW-Fleet\platform\carla-version'
Set-Location -LiteralPath '.\services\platform-api'
& '..\..\.venv312\Scripts\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 24945 --workers 1 --no-access-log --no-proxy-headers
```

从独立控制台经平台只读核对，不向浏览器传递网关密钥。

```powershell
$base = 'http://127.0.0.1:24945/api/v1'
$check = Invoke-RestMethod -Uri "$base/cloud-control/readiness"
$check.data
```

仅在响应 `code=0`、`data.ready=true`，且模式、云控版本、策略、`gatewayId`、`worldId`、`scenarioVersionId` 和地图摘要与专用实例一致时继续。就绪只证明本次检查通过，逐车鉴权、指令、回执及恢复须看真实运行。移除 `AW_HIL_ENABLE_FLEET` 或设为 `0` 后重启管理服务会禁止新四车执行。关闭开关前须先处置活动 Run。

### 3.5 工作台联调

独立前端环境只设置代理目标。直接指定回环监听，避免默认开发脚本监听所有网卡。

```powershell
$env:VITE_BACKEND_URL = 'http://127.0.0.1:24945'
Set-Location -LiteralPath '.\apps\sim-workstation'
& '.\node_modules\.bin\vite.cmd' --config vite.platform.config.ts --host 127.0.0.1 --port 24946 --strictPort
```

访问 [四车工作台](http://127.0.0.1:24946/?mode=multi-vut)。开发服务仅供本机联调。`/api`、`/engine-api`、`/engine-ws` 一律经平台。禁止浏览器直连运行时、云控或携带执行密钥。操作员与管理员可以发起写操作，查看者只读。缺省身份机制仅适用于可信本机。

## 4. 从任务到回放

1. 在“测试任务”中选择或创建有效项目。工作台切至“多车云控在环”，打开“配置云控”。四辆车分别选择 Model 3 或 Patrol，步数 12–240。默认正常工况，建议先跑一组无注入基线。
2. 异常工况只选一个目标 V1–V4 和一个注入步，范围为第 3 步至总步数减 3。可覆盖 X 或 Y 坐标、速度、仿真时间戳，或选择延迟、重复、丢包、乱序、断连恢复、多车冲突。时间戳和延迟用整数毫秒。注入器经正式 `/v1/runs/{runId}/inject` 操作隔离云控，不直接改变车辆位置或速度。不要再向同一步手工发第二份计划。
3. 预览后应用到新任务。管理端回读任务并冻结世界、车型、服务、策略、计划、能力和固定评价规则 `aw-hil.fleet-evaluation/1`。点击“只读预检”，随后“创建绑定 Run”。创建前再次核对快照。每任务绑定一个 Run，创建不会自动启动。
4. 在“算法与云控 → 云控协同”核对 Run ID，再点击“启动四车闭环”。运行时独占同步时钟，固定步长 0.05 仿真秒。每个业务步将四车和已绑定交通参与者的动作合为一个不隐式推进的批次，再推进一次并回读。每步保存输入帧、四车 BSM、注入前后值、云控调度、控制回读、确认及下一物理帧。有参与者计划时还保存同帧的车辆和行人状态。准备与清理帧单列。网页轮询只查状态，离开页面不会停车。
5. 终态从云控页或“测试任务 → 四车报告”核对步数、每步四条命令与四条确认、逐车原生 Actor、里程、速度 RMSE、告警、降级、后续恢复及世界恢复。回放每页 25 步，摘要可导出 JSON。保留原始归档，摘要不能替代逐帧证据。

接口前缀为 `/api/v1`。平台任务使用 `POST /test-tasks`、`GET /test-tasks/{id}` 和 `GET /test-tasks/{id}/preflight`。绑定调用 `POST /engine/run`，请求体仅含 `taskId` 和 `expectedSimulationSnapshotHash`。启动与停止使用 `POST /cloud-control/runs/{runId}/start` 或 `/stop`，请求体为 `{}`。查询使用 `GET /cloud-control/runs`、`GET /cloud-control/runs/{runId}`、`GET /cloud-control/runs/{runId}/replay?offset=0&limit=25`。未封存时不能取终态回放。

## 5. 停止、异常与恢复

| 观察结果 | 处置 |
| --- | --- |
| `CREATED` | 尚未执行。若预检身份变化，核对原记录后按新版本另建任务，不修改冻结快照。 |
| `RUNNING` | 正常运行到计划末步，或显式请求一次“停止并回收”。收到停止请求不代表已停车。若 `stopRequested=true`，只读等待。 |
| 写入超时、响应丢失、`UNKNOWN` | 禁止再次启动、停止、推进或代替原 Run 新建执行。按原 ID 只读对账。绑定返回丢失时用任务和快照摘要在列表查找唯一 Run。缺唯一记录时保留现场。 |
| `STOPPED` | 核对 `report.restored`、清理回执、异步世界和车辆清空。人工提前停止会留下不完整记录，不计为计划完成。 |
| `FAILED`、缺 `seal.json`、`restored=false` 或摘要不一致 | 阻止继续写入。保存故障记录和现场，检查云控审计、原生车辆、同步设置、网关文件与平台快照。未核清前不得解除阻塞。 |

运行时正常收尾先制动，再回读控制与速度，核对参与者、VUT 移除和原世界设置恢复。物理推进结果未知时禁止追加推进或重放。混合批次异常时，运行时会尝试向仍归本次运行所有的参与者发送一次停车命令。核对 `cleanup.trafficCleanup.emergencyBrake`、`passiveObservation`、`cleanupErrors` 与仍存活的 Actor。提交成功或单次查不到 Actor 均不足以确认已恢复。

若只中断管理端，恢复原目录、配置及密钥后，按原 ID 读取网关结果。若运行时本身中断，缺失封存或恢复回执时没有通用自动解锁路径。由台架负责人隔离并核查原实例，保留未完成证据，确认写入者全部退出和世界安全后，按故障流程恢复独立试验环境并重新预检。禁止删除原目录、手填回执、伪造封存或换目录绕过锁。

正常下线先核清所有 Run，停止前端和管理服务，再正常退出网关、云控与隔离 CARLA。停写后按同一时间点备份以下目录和程序版本，密钥单独保管。

- 云控 `AW_CLOUD_DATA_DIR/cloud-v1.jsonl` 保存签名审计链。另存各次运行的 `auditHash` 到独立受保护位置。
- 网关 `AW_HIL_FLEET_ARCHIVE_DIR/{runId}` 保存 `binding.json`、时钟、准备、逐步文件和 `seal.json`。核对绑定与帧摘要，保留不完整临时文件。
- 管理端保留整个 `AW_HIL_MANAGEMENT_DIR`，包括任务、审计、`fleet-runs`、`run-repository` 内对象和 SQLite 索引。同时保留运行时 `AISTAR_DATA_DIR` 及平台各独立数据目录。恢复后复核原 Run ID、快照 SHA-256、帧摘要、时间线、报告及云控审计摘要。

## 6. 一次性隔离复验

[复验脚本](../backend/scripts/verify_cloud_fleet.py) 需要 Windows、可同时导入三个服务依赖的已验证 Python 3.12 环境和版本为 `1.0` 的 CARLA wheel。脚本自行生成一次性凭据，使用临时目录，并启动 NullRHI、隔离云控、共用仿真运行时及管理 API。无需启动工作台。确认原工作站 CARLA 端口 2000 未监听，连续六个端口空闲，可用物理内存至少 8 GiB、可提交内存至少 10 GiB。不得为腾出资源强行终止其他会话。

从仓库根目录运行，输出路径必须尚不存在。

```powershell
$out = Join-Path 'D:\AW-Fleet-Evidence' ([guid]::NewGuid().ToString())
& '.\.venv312\Scripts\python.exe' -B '.\backend\scripts\verify_cloud_fleet.py' --carla-root 'D:\CARLA_1.0' --output $out --port 24940 --steps 18
Get-Content -LiteralPath (Join-Path $out 'summary.json') -Encoding UTF8
```

默认执行正常工况及十种异常。若只复查正常、伪造速度和断连恢复，可添加 `--cases normal speed disconnect`，报告须明确覆盖范围。默认注入目标为 V2 第 6 步。脚本会核对绑定幂等、重复启动拒绝、四车位移、调度与确认、注入效果、独立异常检出、降级恢复、世界恢复，以及重启云控和管理端后离线重读。脚本中的重复启动是受控拒绝测试，不能用作超时重试策略。资源守护在可用物理内存低于 2 GiB、原工作站监听归属变化或资源查询失败时中止隔离引擎。

附加 `--interruptions` 时，脚本会在常规工况前增加两个 240 步计划。各自观测到至少 5 个已完成步骤后，`operatorStop` 请求停止并验证重复停止被拒，`cloudExit` 会主动终止本次隔离云控子进程再恢复服务。前者预期 `STOPPED` 且原因为 `operator-stop`，后者预期 `FAILED` 并能定位调度或确认阶段。两者均须确认制动与世界恢复，报告保持 `complete=false`，重启后不能被提升为完整任务。中断处置测试通过与原计划执行完成是两项不同结论。

核对退出码、`summary.json` 的 `passed`、`stage`、每个工况的 `restartVerified` 和文件 SHA-256。各工况 JSON 保存回放与云控末次证据，复验结束会清理临时服务目录。需要原始审计链和完整运行目录时使用前述持久部署。遇失败保留现有输出并查明原因，另用新目录复验，禁止覆盖失败记录。

**验收边界**　独立异常检出要另看 `anomalyDetected`，受控注入标记、停车和后续恢复不能代替独立检出。调度偏移限于车道内，延迟工况改变报文时间戳。四车集中签名不能证明物理 ECU 身份。短时闭环不证明实时截止期、60 FPS、1 ms 网络或缓存、7×24、一个月试运行、车辆标定或真实 HIL 验收。上述流程保留 `productionAccepted=false`。
