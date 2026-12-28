# HIL 原始帧证据与评价版本

本次补齐 HIL 网关到既有考试档案的原始证据链，不连接真实硬件或 CARLA。实际 mTLS HTTPS listener、HilAdapter、执行槽和 ExamArchive 共同参与集成测试；网关背后为明确的软件协议桩，即使桩产生非 fixture 形状的消息，也不是物理 HIL 准入或验收证据。`productionAccepted=false`，没有真实域控、供电、线束和急停联锁的场合仍为 blocked。

## 原始信号、监控与拒绝证据

新增公共合同 `cluster_runtime/hil_evidence.py`，版本 `aw-hil.hil-frame-evidence/1`，单帧上限 96 KiB。严格字段保存 Run/vehicle/frame/time、设备/session、配置摘要、mapping 版本/摘要、原始输入/输出信号、原始设备帧头、状态回读、监控及实际停车回执。未知/凭据字段拒绝。原候选 `control/1` 输出保持原合同，额外证据仅放进既有 `receipts[].hardwareEvidence`。

网关对设备原始帧头六字段 `contractVersion/runId/vehicleId/frameId/simTimeSec/deadlineMs` 逐项精确核对，不用重新生成外层帧头掩盖设备合同或 deadline 错误。共享 validator 独立执行同一约束；结构完整但错误的帧头只能作为 rejected 的 `received-invalid` 原始读回保存。`received` 表示收到合法读回；真正超时或不可信结构为 `unavailable`，原始输出/帧头/状态/监控均为 null，不补默认状态。

HilAdapter 体检取得精确信号映射及 canonical SHA；checked-ready HIL 对象只向平台暴露四个安全 binding 字段 `deviceId/deviceConfigurationHash/mappingVersion/mappingSha256`。任务冻结和运行计划保存同一绑定，档案拒绝替换设备、配置、映射版本/摘要和帧。Adapter 验证网关原始证据、冻结 session/map/config，并用映射独立解码输出信号核对返回控制。执行槽在拒绝后、release 前也提取已取得的真实证据，所以电压故障和实际 timeout 的状态/停车回执不会丢失。

成功 exchange 必须有 `hardwareEvidence.status=ok`，不能夹带设备已拒绝的证据而供评价按成功计算。反向允许已收到合法原始输出后因上层超时被拒绝，原件仍可追溯。Incident 只在实际存在硬件证据时新增严格冻结校验；网络离线没有收到硬件证据不虚构一份，云控及部分 pending failure ledger 保持原准入。

网关的实际 emergency-stop 回执中 `hardwareStopConfirmed` 可以为 false；没有设备 ACK 时不会标 true。HilAdapter 仅 HTTP 取回错误证据的预算增加 0.2 秒、仍不超过公共 30 秒上限，候选 deadline 及迟到输出拒绝条件保持。该窗口已通过真的慢软件设备超时（等待冻结 timeout 后抛错）验证；最大 30 秒边界或链路进一步延迟依然可能无法收到错误回执，届时只能报告观测缺失。

## 关联的任务与评价修复

普通任务仅在官方场景精确绑定 native traffic-light actor 且冻结 stopLine 明确引用该 actor 时，提供 `traffic_light_observation` 输入。无绑定或无停止线引用时仍 unavailable，不把全局灯真值泄给候选。

`save_evaluation` 保留第一次 `evaluations/<runId>.json` 字节，后续结果写 `evaluation-revisions/<runId>/<sha>.json`。相同结果幂等，判卷逻辑或准则产生不同结果时新增内容摘要版本；读取者为 admin 也不改变原 Run owner。评价 API 附 `evaluationReference`，原评价字段保留；不修改 frozen/timeline/旧评价，也不把重新判卷后的通过写回旧原始证据。

## 修改与测试对应

| 修改 | 验证 |
| --- | --- |
| 网关原始信号/六字段帧头/状态/急停证据、CAN 映射 | `test_devices.py`、`test_can_transport.py`；错合同/错 deadline/错帧均拒绝并保留 received-invalid |
| Adapter → registry → archive 完整 TLS 链 | `test_hil_evidence_pipeline.py`；成功信号/电压/映射落档；错 device/map/config/frame/凭据字段拒绝；10V 故障保留原值；慢 timeout/null 观测/缺 ACK false/释放执行槽 |
| registry 原有执行与权限 | `test_exam_registry.py` |
| archive 成功状态交叉校验与 partial incident 兼容 | TLS 集成反例和 `test_exam_archive.py` |
| 显式 traffic-light provider、不可变评价修订 | `test_exam_tasks.py`（11 passed，见前一关联组） |

原始 `hil-evidence-pipeline-final.txt` 关联回归为 **101 passed、19 subtests passed**（30.49 秒）。随后增加慢超时、六字段负例、成功状态矛盾和 partial incident 兼容测试，最终定向组 `hil-evidence-metadata-final.txt` 为 **43 passed、19 subtests passed**（25.56 秒）；两组有重叠不累加。未运行无关联页面/前端测试，没有创建物理硬件或原生 Run 成功结论。依赖提示仅为既有 FastAPI、websockets、模块加载弃用警告。

公共 HIL evidence 契约必须随 algorithm/HIL/archive 独立包发布，打包白名单和契约 stamp 由主代理统一刷新，最终独立包验证见主报告。

## 云控原生冲突区真值测量

云控评价现在由 `cloud_conflict_truth.py` 从冻结 `cloudBinding.constraints.conflictZones`、`priorityOrder` 和每个同 Run/同帧的四车原生 `groundTruth.ego.position` 独立计算。`cloudCoverage.conflictCount/orderViolationCount` 及其标签不参与计算；即使把标签改成任意大或零，结果也不变。多边形要求有限 ENU 点、非零面积、无自交；边界点计入，测量只投影世界 XY 平面。

`conflict_count` 表示同一冲突区内车中心 sampled occupancy 的 pair episodes；它不是碰撞、车体重叠或连续扫掠体积证明。`order_violation_count` 只有在每个冻结区域都至少两辆车从初始 outside 各自单次进入、无重入、无同帧 tie 时才有值。任一 zone 空、只有一车进入、初始 inside、重入、tie、掉帧或真值覆盖不完整，顺序保持 unavailable，同时保留每个实际 entry 的 frame/vehicle/前一帧位置引用。四个互不相交 approach zone 不会被错误合并成一个交叉口顺序结论。

对真实 `cloud-four-02`（Run `e606cbf2-95c1-4f87-895c-73119c40cc78`）执行 sealed/frozen/frame hash、private sealed、blob 摘要和纯 evaluator 复核：140 帧，四车均各自进入一个独立 approach zone（entry frame `13874610`，原生位置与前一帧位置见 [truth review](actual-cloud-four-02-truth-review.json)），四区没有 pair overlap，`conflict_count=0` 属于 sampled occupancy 观察；每区只有一辆实际 entry，`order_violation_count` 保持 unavailable，整体 verdict 为 inconclusive。云控 ACK rate 为 1.0，但 ACK 不能替代冲突区真值；该 Run 不是共享交叉口压力或生产安全通过证据。
