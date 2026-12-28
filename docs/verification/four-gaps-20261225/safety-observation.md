# 缺口二：连续安全观测交付报告

> 当前状态更新（2026-12-27）：本文件保留旧单路门禁及中途实现历史。用户后续§78.43–78.44已授权几何主证据+事件旁证，碰撞事件源不再进入每帧必到回执分母，也不要求伪造event-only排空水位。连续完整零碰撞和真实故障注入已有正式Run；最新实现、7个Run、判定及未完成浏览器/独立分支以[正式事件注入报告](gap2-formal-injection-report.md)为准。下文“需接入drain后才能继续”及“旧表单blocked”均不是当前新策略任务的现状。缺口二未全部验收，productionAccepted=false。

日期：2026-12-25。范围限定在 simulation、data_storage、platform evaluation 与公共 `cluster_runtime` 合同；未修改 CARLA 服务端 C++，未改碰撞阈值或算法成绩，`productionAccepted=false` 保持。

## 已实现的软件闭环补强

新增版本化 `aw-hil.safety-observation-receipt/1` 与 `aw-hil.safety-event/1`。收据精确绑定 Run/车辆，每个碰撞回调带帧/仿真时间、来源、回调接收序号、序号语义、对手对象和冲量；每帧 receipt 带 expectedSources、逐来源 receivedCount、sequenceThrough、missingSources、droppedCount、diagnosticOverflowCount、anomalies 和 completeness。

`CollisionFrameObservations` 使用有界缓冲记录 `late`、`duplicate`、`invalid`、`overflow`、`missing`。迟到回调不会修改已经封存的帧，而会进入下一帧 receipt 或 Run 终末 incident；同一 Run 的来源/传感器/来源类别、序号水位和累计丢失计数必须连续，回退或中途更换会拒绝。

CARLA 当前 event-only collision API 没有原生逐帧 callback-drain watermark。因此 CARLA 来源始终 `sourceClass=carla-event-only`、`complete=false`、`drainedThroughFrameId=null`，原因明确为 `native-collision-frame-watermark-unavailable`。客户端填写 `complete=true`、`drainedThroughFrameId` 或伪造 native proof 会被 archive/evaluator 拒绝。软件 fixture 可以用显式 `sourceClass=fixture` 和 `fixture-watermark` 验证协议，但正式评价不接受 fixture 作为原生安全证明。

评价器现在读取同 Run incidents：碰撞正事件（包括终末迟到回调）作为可追溯的观察下界计数，重复事件不重复计数；无完整 receipt 不能判零碰撞通过。归档在 append_frame、incident 时复核身份、来源、序号、缺失和完整性；封存读回继续核对原件摘要。

## 验证结果

- simulation：`test_safety_observation_receipts.py`、`test_exam_frames.py`、`test_carla_runtime_provider.py`、`test_emergency_stop.py`、`test_safety_reset.py`、`test_exam_script_integration.py`、`test_cloud_exam_runtime.py`：**115 passed，42 subtests**。
- data_storage/archive：`test_safety_receipt_archive.py`、`test_exam_archive.py`、`test_exam_cloud_archive.py`、`test_exam_switch_archive.py`：**40 passed**。
- platform evaluation/facade：`test_exam_evaluation.py`、`test_exam_comparison.py`、`test_exam_facade_boundaries.py`：**62 passed，16 subtests**。
- 这些测试验证精确帧、重复/迟到/丢失/溢出、终末诊断归档、篡改拒绝、fixture 与正式来源分级，以及评价不把未知覆盖补成零。未运行 CARLA 世界写操作，未创建 Run 或改变历史数据。

## 验收边界

本报告尚未取得用户要求的正式 CARLA 三类独立工况证据：真实碰撞、真实迟到回调和真实丢失回调各自的 Run ID、帧级归档与回放截图。当前 SDK 的 event-only 接口也无法提供“这一帧事件已全部收齐”的原生证明；因此连续多帧零碰撞仍只能是 `inconclusive`，不能写成通过。要完成正式验收，需在不改变判据的前提下取得/接入受 CARLA 支持的可验证 drain/事件水位来源，再运行碰撞、迟到、丢失三类真实工况，逐项复核评价和归档回放。

下一步条件是补充真实可验证的事件水位来源或批准的独立碰撞观测适配器，并在同一不可变场景/任务下重跑正式工况。固定等待、清空客户端队列、软件 ACK 和 fixture 都不能替代该证据。

### 本轮缺口二实现补充（双路安全观测）

在原 event-only 收据门禁之上，simulation 已接入 `aw-hil.safety-observation/2` 的世界快照几何证据：每个正式帧从同一 `snapshot.find` 读取被测主车和参与者原生包围盒，组合局部中心/旋转为 ENU 三维 OBB，并用固定 `3d-obb-sat` 分离轴判定记录逐对 `sourceId`、重叠状态、signed gap、缺失来源和冻结容差。几何来源是 `carla-native-snapshot.find`，没有从接收行或后验尺寸推导期望清单。

评价器对两路采用同一口径：几何重叠或碰撞事件任一路出现即保留碰撞失败证据；两路不一致、迟到/重复/丢失、几何缺帧或任一收据不完整时，结论同时标记 `evidence-insufficient`，不会给零碰撞通过。碰撞事件与几何重叠是同一接触的双路观测，计数按较大路径值去重，归档保留 `pathAgreement` 和完整性诊断。

任务冻结新增 `safetyObservation`（期望来源 roster、几何来源/膨胀/阈值）与 `determinism`（seed、Python/NumPy/CARLA/TM 应用证据）不可变字段。旧表单会生成显式 `status=blocked` 的冻结记录；simulation 正式启动在 `_require_formal_safety` 处阻断，不会从当前收到的传感器或运行帧反推来源，也不会把未应用的随机种子写成已生效。

## 独立超车与安全判卷复审

对主车回道超车观测/判卷作了独立复审。原软件样本仅有三帧、无真实横移、没有稳定目标车道阶段也可能靠完成标签通过，已收敛为必须有持续同Run/帧/时间/世界及原生Actor身份、唯一逐帧覆盖、净距几何一致、目标车道连续三帧居中、明确超越帧、原车道连续三帧居中且满足冻结净距、阶段时间顺序与原生区间时长。中止/放弃/无效事件须匹配逐帧观察终态，不能用失败标签本身冒充已测事实。动态eventId的冻结ruleId关联也已修正。

剧本碰撞零值分支同样接入共享版本化receipt判定：旧 `status=observed`、`continuous=true` 或自填水位不再足够；显式完整fixture receipt仍不得取得正式零碰撞通过。正碰撞仍可按已观察下界判失败。

复审后定向：platform超车/剧本/证据投影/考试评价四文件 **47 passed、31 subtests**；simulation原生观察/考试集成/安全收据/采集四文件 **41 passed**。三份修改源AST解析与差异检查通过。首次pipeline组因未隔离现场算法目录锁而收集失败；改用10类一次性TEMP持久目录后原测试通过，未绕过单写锁。新增观测仍是软件行为与协议验证，没有真实主车超车Run或碰撞收齐通过证据。

发布依赖复核：platform-api、gateway、archive三角色均含 `safety_observation` shared项，三份清单摘要与公共源SHA `909e293a8c89155ed3ce8d1e3c4ca5b6c8ca28097d842041f20254831ec7fb38` 相符；打包器共享白名单已纳入。复审后修改的源文件由主代理统一刷新最终release成员摘要。
