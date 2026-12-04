# R02c 执行控制协议与边界

本协议是代码接口，不是现场已上线声明。8000唯一管理Task/Run与不可变版本；8001唯一持有本进程的CARLA写权限。Vue仍为5173入口，无新增服务/依赖。

## 部署门禁

- 网关：`AISTAR_ENABLE_RUN_EXECUTION=1`，并配置32–4096个可打印ASCII非空白字符的`AW_HIL_CARLA_EXECUTION_KEY`才开放执行接口。
- 业务端：`AW_HIL_ENABLE_GATEWAY_EXECUTION=1`，使用同一个部署密钥；URL仍由`AW_HIL_CARLA_GATEWAY_URL`固定配置。
- 默认关闭。密钥仅在服务间`X-AIStar-Execution-Key`头传输，不进入浏览器、Run快照、日志或报告。此为本地服务间凭证，不是正式用户RBAC/TLS交付。
- 本轮没有启用这些开关、启动服务或修改当前CARLA。当前真实场景准备仍有缺项，单独开启开关不能解决。

## 8001 `/api/engine/execution`

所有接口须鉴权；关闭503，鉴权失败401。POST JSON限64KiB，拒绝NaN/重复key。未知路由不允许通用代理。

| 方法/路径 | 请求或用途 |
|---|---|
| POST `/lease` | `{requestId,binding,ttl}` |
| POST `/lease/renew` | `{requestId,leaseId,fence,ttl}` |
| POST `/lease/release` | `{requestId,leaseId,fence}` |
| GET `/lease-request/{requestId}` | 只读申请/续期/释放结果 |
| POST `/command` | 完整命令封套，见下 |
| GET `/receipt/{commandId}` | 原命令回执，包括准入已拒绝结果 |
| GET `/status` | enabled、lease、inFlight、容量、provider能力、门禁状态 |

前三种写请求同形回执：`{requestId,status,lease,code}`。status为pending/succeeded/rejected/unknown；release成功lease为null。已记账的确定拒绝返回HTTP200和rejected；结构/容量/鉴权错误使用HTTP错误。不存在的回执404。

binding严格九字段：`runRecordId,runId,scenarioVersionId,sceneSnapshotHash,algorithmVersionId,algorithmSnapshotHash,gatewayId,source,sensors`。source为`{worldId:十进制uint64字符串,egoId,cameraId}`；sensors为按kind排序的`{kind,sensorId,parentId,generation}`。平台预留pendingRunId，网关不创建第二套业务Run。

command严格字段：`{commandId,leaseId,fence,binding,action,expectedState,deadlineAt,payload}`。ID为UUID；同ID同内容读取原回执，不再次调用provider；不同内容409。已知准入拒绝不能在状态变化后复用同ID执行。deadlineAt是服务端校验的epoch秒，最长10秒；客户端通常使用更短截止。lease TTL上限30秒。

| action | 当前状态 | 确认状态 | payload |
|---|---|---|---|
| initialize | LEASED | READY | `{mode:'bind-existing',snapshot,snapshotHash,algorithmSnapshot,controlPolicy:'external-step'}` |
| start | READY | RUNNING | `{}` |
| pause | RUNNING | PAUSED | `{}` |
| resume | PAUSED | RUNNING | `{}` |
| step | PAUSED | PAUSED | `{}`或`{control:{throttle,steer,brake}}` |
| advance | RUNNING | RUNNING | 同step |
| stop | READY/RUNNING/PAUSED | STOPPED | `{}` |

控制三字段必须齐全，throttle/brake为有限数[0,1]、steer为[-1,1]，无额外key。无control时不更改控制。initialize/start/pause/resume不tick，step/advance每次真实tick恰好一帧且simulationTime前进0.05秒。算法快照仅绑定存证，未执行插件，不能称AI闭环。

成功结果含`state,frame,simulationTime,controlPolicy`；initialize另含准备报告。回执含`commandId,runRecordId,runId,status,result,code,replayed`。错误前已证明零写才为rejected并保留原状态；尝试原生写后的异常、超时或取消均按未知处理。HTTP响应超时不能取消CARLA原生调用，在途槽和控制权保留；后续只读对账。

## 写权限与释放

MutationGate由bootstrap实际共享。旧HTTP/WS/AI/场景/相机/传感器/连接/进程生命周期入口在定义或底层service处持有ticket。排队任务带epoch/source/deadline，换所有者后旧任务作废；持续自动驾驶/AI或安全停车禁止新租约。碰撞回调只操作绑定的原world/ego/collision source。

真实provider每次写前核验kernel guard、gate ticket及实际handle/source。已有同步world拒接管；不load/spawn/destroy。stop先实际制动再恢复本次保存settings并确认；service只允许LEASED或STOPPED释放，尚有保存settings时拒绝。gate释放失败不能先清kernel lease。

准入账本256项，command账本256项，kernel每租约128项；不淘汰已接收ID，为当前所有者有效stop/release保留位置。容量达到上限明确拒绝，不能用新ID自动重试。所有权未知、活动租约过期或安全预占后的显式恢复流程仍未实现，保持占用而不擅自换所有者。

## 场景准备的实际限制

纯compiler逐字段比较实采PreparationProfile，生成checks与hash，不生成世界操作。默认collector只提供能从当前native getter验证的值，不能用请求值填profile；同帧已有缓存年龄加采集耗时，缺测或不同帧年龄为null。

当前SceneSnapshot地图目录仅Town01/03/05，实际Town10HD_Opt不在目录；kinematic/bicycle并非CARLA原生物理模型。环境weather/timeOfDay/roadState/roadFriction/snow、wheelbase、通用noiseSigma以及近距超声语义等尚不能完整实测映射。故当前已保存场景可能全部在prepare被拒绝；这是尚未完成的适配，不能称只差服务启动。隔离补全profile的成功用例仅证明软件状态与写边界。

## 8000 Run 接线

复用现有Run路由，新增显式`POST /api/v1/engine/run/{recordId}/initialize`、`POST .../{recordId}/advance`、`POST .../{recordId}/release`和只读`GET .../{recordId}/reconcile`。READY与RUNNING仅按网关确认回执推进，start确认前执行runId保持null。

同一个网关client负责观察及固定allowlist执行请求，2秒总截止、64KiB请求/256KiB响应、单在途零排队、不重定向。发出写后缺可信回执保留原ID/内容，只读ledger/receipt/status；不自动重POST、不转Demo或旧CARLAAdapter，不进入Demo计时/录制/测评。总体executionReady仍false，算法执行/原始归档仍未接入。
