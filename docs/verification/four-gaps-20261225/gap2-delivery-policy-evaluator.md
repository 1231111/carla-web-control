# 缺口二交付宽限与重复事件判卷

本次仅修改共享安全合同、平台评价领域和相关测试；未启停服务、操作 CARLA、发起正式 Run、修改算法或历史证据。`productionAccepted=false`。[源码摘要及结果](gap2-delivery-policy-evaluator.json)。

新任务由任务模块冻结可选 `safetyObservation.eventDelivery`（旧 frozen 不补写）：`contractVersion=aw-hil.safety-event-delivery/1`，`graceFrames` 为 1–60 的整数（服务默认 2），`beyondGrace=fail-and-insufficient`、`identicalDuplicates=deduplicate`、`conflictingDuplicates=insufficient`、`droppedEvents=insufficient`。字段存在才启用新规则，无字段旧 Run 保持原语义。

同一事件按 `(sourceId, sequence)` 与去除交付元信息后的原生内容核对。原生 payload、摘要、交付帧、宽限判断均严格校验；冲突副本只允许放在标明 `source=channel-conflict` 的诊断字段中，不晋升为原生观察。

| 情形 | 新规则 |
|---|---|
| 相同重复，存在相同已接收原件 | 去重，计数和判卷不变；保留 duplicate / identicalDuplicates 诊断 |
| 相同重复但找不到已接收原件 | 证据不足，不能据此证明零碰撞 |
| 同键内容冲突 | 证据不足；被标记冲突副本不计真实碰撞 |
| 宽限内迟到的真实碰撞 | 接收正事件，碰撞判失败；不因宽限内迟到本身增加完整性缺口 |
| 超宽限的真实碰撞 | 碰撞失败，同时 graceExceeded 与证据不足 |
| 丢失事件只剩诊断原文 | 不计实际观察正事件；无独立接触证据则 inconclusive |
| 丢失事件且原生几何正接触 | 碰撞失败，同时保留证据不足 |

新 policy 下，`frameReceipt` 的强制分母只含冻结的同步非 collision 来源及几何 pair；collision callback 的绑定、事件、队列回执仍原样保留在 sources。回调缺失不能反向伪造同步观测缺失或接触成功；评价器独立检查事件通道。无冻结 plan 的归档结构读取器接受新旧分母，但不能自行证明正式零碰撞。

修改文件：`cluster_runtime/safety_observation.py`（policy / channel 校验、分母、事件路径判断），`modules/platform/services/platform-api/modules/platform/modules/evaluation/domain/exam_evaluation.py`（交付事件筛选、去重、宽限与不足判定），新增 `test_safety_event_delivery.py`（18 项边界回归）。

验证：6 个关联平台评价测试文件合计 **95 passed + 34 subtests passed**；共享验证器关联 simulation receipt/native geometry/runtime integration 三文件 **32 passed**；3 个修改 Python 文件 AST 解析通过。simulation 有一条现有 OpenTelemetry 弃用告警。未修改前端，不新增 UI 构建任务；无新增依赖。collector / runtime 修改属于其他代理，正式服务加载快照及原生 Run 由主代理核对，本报告不以测试冒充正式故障注入验收。
