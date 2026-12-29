# B1140 四车协同云控服务

六类 AI 考试新增标准四车合同、外部云控输出校验及两阶段 ACK，见 [contracts/exam.md](contracts/exam.md)。使用同一独立进程与既有 mTLS 启动入口，审计归本模块 `AW_CLOUD_DATA_DIR/exam/`。运行时客户端为 `ExamCloudClient`（环境前缀 `AW_HIL_EXAM_CLOUD`）。软件协议测试不代表 CARLA 四车或真实硬件闭环通过。

本服务独立部署，单进程接收四辆 CARLA VUT 的签名 BSM，返回一组调度指令并接收逐车执行回读。单车与四车共用 `modules/simulation/services/simulation-service/main.py` 仿真运行时，由其持有 CARLA 世界时钟和车辆控制权。云控没有 CARLA 客户端、外发 HTTP、代理转发、脚本执行或实车控制接口。平台负责任务、冻结配置、运行归档与报告。云控自己的 JSONL 只保存调度和审计证据。

部署顺序与命令见[隔离四车手册](../../docs/cloud-fleet-deployment.md)。将云控地址写入运行时的 `AW_CLOUD_URL`，由平台的 `AW_HIL_CARLA_GATEWAY_URL` 指向运行时。平台和运行时都需 `AW_HIL_ENABLE_FLEET=1` 与相同的独立 `AW_HIL_FLEET_KEY`，云控服务不接收该密钥。工作站只访问平台，浏览器不直接提交调度或注入请求。旧 `fleet_gateway.py` 仅作参数兼容，不能与共用运行时并行启动。

## 部署与隔离

沿用平台 Python 3.12、FastAPI 和 Uvicorn。使用已有环境或在独立 Python 3.12 环境内按本目录的 `requirements.txt` 安装。无需启用开发重载、数据库或消息中间件。

| 环境变量 | 取值 |
| --- | --- |
| `AW_CLOUD_MODE` | 必填。`isolated` 或 `production` |
| `AW_CLOUD_DATA_DIR` | 必填。按环境独占的本机持久目录，仓库外，限制服务账户访问 |
| `AW_CLOUD_PORT` | 默认 18085，仅直连 127.0.0.1 |
| `AW_CLOUD_ADMIN_KEY` | 管理接口密钥。也用于派生审计链签名密钥 |
| `AW_CLOUD_V1_KEY` 到 `AW_CLOUD_V4_KEY` | 每车独立 HMAC 密钥 |
| `AW_CLOUD_TEST_KEY` | 隔离模式必填。生产模式必须移除，配置非空测试密钥会拒绝启动 |
| `AW_CLOUD_ACK_TIMEOUT_MS` | 100 至 60000，默认 5000，按服务墙钟计算，独立于仿真时钟 |

由密钥管理工具向服务和对应的网关注入不同的高熵密钥，每项为 32 至 4096 个不含空格的可打印 ASCII 字符。可用 Python 的 `secrets.token_hex(32)` 为每项独立生成。避免写入命令历史、任务配置、审计文件和版本库。当前隔离网关集中保管四车密钥，逐车签名证明密钥持有者身份，无法证明物理 ECU 的独立身份。

在本目录启动隔离服务，预先通过进程环境提供密钥和持久目录。仓库现有环境示例

```powershell
$env:AW_CLOUD_MODE = 'isolated'
$env:AW_CLOUD_PORT = '18085'
..\..\.venv312\Scripts\python.exe -m aw_cloud_control
```

在另一个控制台检查服务，网关配置 `AW_CLOUD_URL=http://127.0.0.1:18085` 并使用相同隔离环境与密钥。

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:18085/health'
```

标准启动入口强制单 worker、回环监听、禁用代理头解析和 WebSocket。禁止通过反向代理、端口转发、公共网络或跨环境共享目录接入。隔离测试脚本按计划提交注入请求。只有 `isolated`、真实 TCP 回环对端、无代理标头和专用测试密钥同时成立时，服务才接受。生产模式不加载隔离变换模块，不接受测试密钥或注入请求。当前 CARLA 多车网关只连接隔离环境。部署生产配置可验证禁用注入，不能据此授予生产验收。

## 协议

`GET /health` 公开返回 `status`、`mode`、`cloudVersion`、`policyVersion`、`productionAccepted`。协议版本为 `aw-hil.cloud-control/1`，策略为 `aw-hil.cooperative/1`，BSM 为 `aw-hil.bsm/1`。`productionAccepted` 恒为 false。审计未就绪或写入失败返回 503。

下表的前缀为 `/v1/runs/{runId}`。除注入使用测试密钥外，一律使用 `Authorization: Bearer <管理密钥>`。网关以每次运行的新 UUID4 作为 runId。请求使用 UTF-8 JSON，最多 16 KiB，拒绝重复字段、缺项、额外字段、NaN、无穷大和布尔型数字。

| 方法和后缀 | 请求与响应 |
| --- | --- |
| POST `/schedule` | 提交 `{frame,timestampMs,messages:[{bsm,signature},…]}`。返回 `{runId,frame,timestampMs,commands,alerts,status,injection}` |
| POST `/ack` | 提交 `{frame,messages:[{ack,signature},…]}`。返回 `{runId,frame,accepted,acks}`。accepted 表示确认已记录，逐车执行看 applied |
| POST `/inject` | 测试脚本在上一步确认后、目标调度前提交 `{frame,step,vutId,kind,value}`。返回 `{runId,frame,accepted}`。同槽位不同内容拒绝覆盖 |
| GET 无后缀 | 查询最近一次调度、告警、可信 BSM、逐车在线与隔离状态、确认、速度偏差、确认延迟、事件计数和审计摘要。在线时限与确认超时相同 |

每批包含 V1 至 V4 各一条。`bsm` 字段为 `vutId,seq,frame,timestampMs,x,y,speedMps,yawDeg`。首帧为任意非负 CARLA 帧号，后续连续，seq 从 1 开始。时间为仿真已用毫秒整数，步长 50±1 ms。世界坐标单位为米，航向单位为度。`ack` 字段为 `commandId,vutId,frame,applied,speedMps`，速度为执行后的实际回读。每车均使用本车密钥独立签名，保留整数和浮点原始类型。

```python
import hmac, json
# kind 为 'bsm' 或 'ack'，message 为对应原始对象
raw = json.dumps([kind, run_id, message], sort_keys=True, separators=(',', ':'),
                 ensure_ascii=True, allow_nan=False).encode()
signature = hmac.digest(vut_key.encode(), raw, 'sha256').hex()
```

`commands` 固定按 V1 至 V4 排列。`commandId` 绑定运行、帧与车辆。每条指令包含 `vutId,frame,action,targetSpeedMps,followingDistanceM,priority,reason,routeOffsetM`。策略优先让已进入交叉区的车辆驶离，随后按 V1 至 V4 顺序让行。依据车头方向投影计算跟车、对向停车和路口交点。目标车速上限 6 m/s，建议车心间距为 6 m 加 1.5 秒车程，上限 30 m。单侧近邻触发车道内向外偏移 0.35 m，右侧为正，网关再按实际车道宽度限制。路线调整限车道内，不包含跨车道路由规划。以上均为本版本工程策略，未作道路安全或车型标定声明。

### 降级、重试与恢复

- 批次签名、字段、帧号或整组时钟失配时拒绝请求，网关应停止，不应沿用旧命令。未经确认时禁止提前进入下一帧。
- 签名通过后独立检测序号、延迟、时间跳变、异常车速、速度与位置突变和车间距离。位置阈值为 `0.6 + 上次车速 × dt + 8 × dt²` 米，速度变化阈值为 `0.8 + 16 × dt` m/s，dt 单位为秒。异常观测不更新可信状态，整组停车。后续清洁帧重新核验并恢复。
- 注入类型 `position`、`positionY`、`speed`、`timestamp` 覆盖 x、y、速度或仿真毫秒时间，`delay` 减少 1 至 60000 ms，`duplicate`、`drop`、`reorder`、`disconnect`、`conflict` 取值 0。step 从 3 开始。调度保留 `before` 和 `after`。丢包及断连的 after 为 null，下一帧需重新鉴权。`isolated_*` 告警标记受控注入，始终触发安全停车。该标记不能算作算法独立检出，阈值内的小幅伪造可能无法独立识别。
- 确认截止前允许相同调度请求重发两次，复用同一指令 ID，截止时间不延长。接收端须按 ID 去重，不得再次执行。相同确认可幂等重发。超时后旧指令关闭，晚到确认拒绝。超时或 applied 为 false 时下一组调度强制停车，待四车确认后才恢复。服务不主动向车辆重发，当前网关失去响应后停止本次运行。

## 持久化、迁移与验证

同时迁移平台数据时按[统一归档迁移说明](../../docs/run-deployment-migration.md)保存任务、平台四车档案、对象和关系索引。云控日志中的输入帧号对应平台时间线上推进后的 `frame - 1`，需结合 `runId`、`commandId` 和车辆编号逐项核对。回填平台索引不会向云控重新发令，也不会恢复或解锁未确认的物理操作。

审计日志 `cloud-v1.jsonl` 使用序号、前一条摘要及 HMAC-SHA256 串联。每次变更追加并 fsync 成功后才确认。按原目录和密钥重启会校验全链，恢复待执行注入、待确认命令和最新状态。已有文件为空、末行不完整、模式或签名不符以及同目录第二个写进程都会拒绝启动。写入或同步失败后服务不再发令。出现不确定写入时先封存原文件，核对重启后的审计和实际执行回读，禁止直接重复执行。

首次部署使用新目录，原有平台运行档案保留原格式，不能把历史夹具或旧报告导入为新服务的验收证据。迁移时停写并复制完整目录、同版本程序和原环境密钥，核对运行查询的 auditHash 后再恢复接入。更换管理员密钥时保留可验证旧文件的密钥和只读档案，在新目录开始新运行。单文件链无法单独证明未被整段截尾，需将审计摘要另存于受保护的独立归档并定期核验。当前采用本地单写者，部署前需实测目录容量、同步延迟和恢复时间。

```powershell
..\..\.venv312\Scripts\python.exe -B -m unittest discover -v
```

测试使用临时目录与进程内 ASGI 请求，覆盖隔离注入、正式模式拒绝、签名、调度、降级恢复、确认重试、重启、损坏和存储失败。四辆真实 CARLA VUT、闭环时延、7×24 稳定性及试运行验收需另附正式服务与网关的运行证据。

## 模块维护入口

本工程的 API、业务、契约、测试及部署入口由 [module.json](module.json) 定义。API 位于 `aw_cloud_control/api.py`，业务位于 `aw_cloud_control/service.py`，测试归本工程 `tests/`。契约从 `contracts/` 发现，公共网络协议继续引用 `release.json` 中锁定版本和 SHA-256 的 `cluster_runtime`，不得复制修改成另一份协议。原 `main.py`、监听地址、配置和数据归属沿用。

在本工程目录执行：

```sh
python deploy/check.py
python deploy/check.py --test test_*.py
python deploy/package.py --output ../../release/cloud-control-service.zip
```

第一条只读检查本模块文件、Python 语法和公共契约摘要。测试可用精确文件名重复 `--test` 选择本轮受影响类；pytest 函数式契约测试加 `--runner pytest`，无匹配或零 unittest 用例均拒绝。打包入口固定本服务角色，复用原发布器且不会启动其他进程；测试留在源码工程，不进入生产运行包。独立运行包内仍可执行 `python deploy/check.py`，部署沿用本文件原配置及 `python main.py`。


本工程归属功能模块 `modules/cloud_control`，作为独立进程保留自己的API、业务、契约、测试和部署入口。旧 `services/cloud-control-service/data` 若已有本机数据仍保持原位置；源码迁移不会自动启动进程或迁移数据。
