# 四车 AI 考试云控合同

既有 mTLS 监听器提供 `/internal/v1/exam/cloud`，使用管理 Bearer 与 `X-AW-Cluster-Version: aw-hil.cluster/1`。所有写入必须审计追加并 fsync 后才返回；拒绝留痕，重启验链恢复。没有 CARLA 客户端、车辆控制或硬件身份认证代码；原生 ACK 是仿真运行时报告，`productionAccepted=false`。

| 路径 | 合同与返回 |
| --- | --- |
| POST `/runs` | `aw-hil.cloud-exam-run/1` 绑定，返回运行状态 |
| POST `/frame` | 标准 `cloud_control/1` 输入，内部 `aw-hil.cooperative/1` 策略返回标准 `cloud_control/1` 输出 |
| POST `/commands` | `aw-hil.cloud-exam-exchange/1`，字段 `input`、`output`，校验外部被测云控输出并留档 |
| POST `/acks` | `aw-hil.cloud-command-acks/1`，逐车约束应用和原生回读分阶段确认，返回运行状态 |
| GET `/runs/{runId}` | 最新状态、冻结绑定、命令、两阶段 ACK、审计摘要、证据等级 |
| POST `/runs/{runId}/close` | 无待确认批次时关闭，幂等；待确认必须完成或到期，禁止直接销毁未决状态 |
| POST `/runs/{runId}/abort` | `{runId,reason}` 显式失败释放；记录未决阶段，状态 aborted，保留缺失 ACK 与 safetyStopRequired，不声称原生停车 |

运行绑定必需字段：`contractVersion,runId,vehicleIds,implementationVersion,configurationHash,selectedInputs,deadlineMs,runner,constraints`，可选 `policyVersion`。四个 `vehicleIds` 唯一；runner 为 `cooperative` 或 `external`。无policyVersion的旧内部策略只保留原 `implementationVersion=aw-hil.cooperative/1` 绑定；外部版本按被冻结实现填写，不由名称推断政策。`selectedInputs` 沿用公开输入目录，必含 cloud_bsm。配置摘要作为冻结身份引用，不是调用者自证的程序审核。

`constraints` 精确字段：`maxSpeedMps`（0..60）、`allowedLanes`、`priorityOrder`（冻结四车全排列）、`conflictZones`。区形为 `{id,polygon:[{x,y,z},...]}`，至少三个有面积的 ENU 点。每帧 cloud_bsm 的 constraints/conflictZones 必须与冻结一致；额外选入的 constraints 也须相等。当前策略使用原有跟车、对向停车、交点让行计算；冻结冲突区用于证据和约束身份，不代表已有原生冲突区观测覆盖。

输入/输出使用共享 `cloud_control/1` 公共合同，单位 ENU 米、m/s、rad。内部策略 V1..V4 槽按冻结 priorityOrder 映射，输出保持实际车辆 ID。原有 follow 只映射到 proceed 加目标限速，不输出油门/转向/车道偏移。四条命令限定 maxSpeed 与允许车道，stop 必须目标速度零，默认有效到当前输入帧。序号不连续、异常车速/位置、前帧 ACK 失败或到期触发四车全停车；不把前帧输出当新帧输出。

ACK 顶层精确字段：

```text
contractVersion = aw-hil.cloud-command-acks/1
runId, frameId, simTimeSec
stage = constraint-applied | native-readback
acks = [4 × {vehicleId,commandHash,accepted,reason,nativeFrameId,source}]
```

commandHash 为该标准命令的公共 canonical_hash，必须对应当前冻结 Run/帧/车辆。拒绝时 reason 非空。约束阶段 source=`vehicle-constraint-router`、nativeFrameId=null；下一原生帧回读阶段 source=`carla-control-readback`、nativeFrameId=输入帧+1。软件约束确认不能代替原生执行回读；必须先完整约束 ACK 再原生 ACK，才允许下一帧。相同待确认请求幂等返回，冲突或已闭合旧帧拒绝；ACK 重发不延长截止。

状态：ready → awaiting-constraint-ack → awaiting-native-ack → ready；拒绝/超时 → degraded（下一帧全停车）；ready/degraded → closed。超时使用服务墙钟，仿真时钟独立。返回 `evidenceLevel=service-validated-runtime-reported-acks`，不会把传入 source 文本当独立 CARLA 证明。

运行时在失败后的安全停车/Actor清理仍由唯一原生写者执行；可显式 abort 结束云端未决命令分配，不补齐丢失 ACK、不把失败改成功，也不因为云端正常 close 的 pending409 而误当原生清理失败。正常路径继续严格双阶段 ACK 后 close。

新审计目录为 `AW_CLOUD_DATA_DIR/exam/cloud-v1.jsonl`，与旧签名云控审计隔离。旧 `/v1/runs/*` 和隔离注入接口的权限/签名/状态机保持。

## 共享冲突区预约版本

`aw-hil.shared-conflict-reservation/1` 是新显式策略版本，不改写旧 `aw-hil.cooperative/1`。使用一个冻结共享polygon和全部四车优先次序，首次观测必须全部在区外。当前获准车辆收到proceed，待入车辆收到yield/targetSpeedMps=0；只有所选BSM连续观测到获准车辆进入再退出，才释放给下一辆。不能用等待秒数、ACK或自报完成标签跳过出区；非获准车辆入区、已完成车重入或初始在区触发全组stop。先核对上一帧许可再释放预约；前车退出同帧后车提前闯入也全停。完成车辆收到stop/target0并记录clearance-stop，避免无限驶离；共享区需按真实车辆尺寸预留安全清场余量，停车距离仍需正式Run原生测量。

注册中的 `implementationVersion` 仍为不含斜杠的实现标识符，例如 `shared-reservation-cloud-20261225-v2`；另显式填写 `policyVersion=aw-hil.shared-conflict-reservation/1`。它只允许cloud_control对象，由注册配置摘要覆盖，沿公开对象→任务objects→cloudBinding→runtime→归档逐级精确匹配；runner仍为cooperative/external。外部候选模式必须产生同一版本约束，云控服务逐命令精确校验，不能偷偷替换候选输出，也不从实现名称/版本/输出reason猜测政策。审计frame事件保存预约状态和entry/exit/yield/clearance-stop/group-stop事件；query附`coordination`，它只表示基于BSM的调度证据，不替代评价器原生真值。迟到、拒绝或失联仍走原全组停车/未确认/abort链。

当前进程适配示例显式启动 `tools/reference_exam_cloud.py --shared-reservation`。正式候选可用 `tools/build_exam_candidate.py --kind cloud|control --output <new.pyz>` 将项目执行依赖冻结到既有process argv中的一个文件，用 `python -I -S -B -u <new.pyz>` 隔离启动；cloud另加 `--shared-reservation`。控制包保留未修改reference_exam.py和transport.py完整原始字节；transport只读Endpoint路径不达service_app/serve，FastAPI/Starlette/Uvicorn是manifest明确标识的不可达server专用可选依赖，未在控制进程安装或冒充。注册原有实现摘要覆盖解释器及整个包；换包字节须新版本和重新体检。旧process注册仍兼容，但不能宣称其入口脚本摘要覆盖外部import。固定体检仅在明确health-fixture输入下返回全stop，生产帧不复用体检几何或状态。该样例是透明、未获质量资格的BSM候选，不被标记为正式Run成功。

四车任务可加`scenario.vehicleRoutes={contractVersion:'aw-hil.cloud-vehicle-routes/1',routes:[{vehicleId,waypoints:[ENU...]}]}`。四身份唯一，每条2–2048点；都须从同一个冻结shared polygon外开始并在外结束且路线穿区。任务不得覆盖场景中已有非空车辆路线；旧任务不含此字段时保留原行为，不猜路线。控制器须明确勾选route_waypoints，运行时按车辆只投递自己的冻结导航路线，不把它当作主车轨迹脚本或自动驾驶控制输出。

评价新增可明确冻结阈值的`shared_passage_completion_rate`，由同Run连续原生位置计算每车outside→entry→exit，四个approach区域不能拼成共享工况。归档测量同时返回entry/exit帧与逐帧占用时序；无完整原生位置覆盖为unavailable，不用软件预约标签自证通过。测量仍为车辆中心XY采样，非碰撞/扫掠体积证明。
