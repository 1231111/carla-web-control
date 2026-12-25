# 阶段3：唯一租约交接与有限输入区子任务

依据 `stage3-run-design.md` S3-D01～03实施。此报告只覆盖协调层与隔离故障注入；不代表原生制作事务、平台任务闭环或CARLA真机验收。`productionAccepted=false`。

## 实施落点与行为

- `services/simulation-service/application/runtime/authoring_inputs.py`：当前租约短期内存输入，一份4MiB计划、一份2MiB道路。计划须为平台 `ensure_ascii=True` 规范JSON，实际字节SHA须等于原绑定 `authoringPlanHash`；道路须匹配计划 `road.fileSha256` 和显式字节长度。重复相同输入只返回一致性回执，不替换；释放成功清空，不成为第二场景库。
- `execution_kernel.py`：原 `binding` 与命令指纹不变。只有明确 `authoringPlanHash` 和provider真实声明能力的租约使用独立准备来源；旧普通session与缺主车拒绝规则保持。制作租约单独保存 `runtimeIdentity`、四阶段 `sourceHandoffs`。初始化当前线程获得不可经HTTP发起的回调；固定stage、同Run/hash/fence、线程、在途身份及期限逐项核验。后续provider收到当前effective binding，原anchor通过 `guard.origin_binding` 保留。
- `mutation_gate.py`：handoff仅限当前execution线程；局部adopt及身份核验后生成新Ticket，旧Ticket永久失效。失败保留隔离，普通source检查不放宽。
- `execution_service.py`：固定Service→Kernel→Gate锁序，交接前写持久intent，交接后写精确回执，文件刷盘/原子替换/读回。任一未确认不授予后续写权。重启仅恢复隔离标记，不重建驾驶权。SDK只读捕获 `capture_preparation_source` 与常规guard使用的本地缓存 `read_preparation_session` 分离。
- 制作stop有独立一次 `cleanup_handoff`：只有原stop线程、同world/gateway、已清空ego/camera/sensors才接收；在原生清理与读回完成后由backend调用。证明缺失不确认STOPPED；清理未确认不释放。四个初始化交接与清理证明分别保留。普通bind-existing状态集不扩大。
- `interfaces/http/engine_execution_controller.py` 的新准备观察及暂存HTTP路径由主代理接线；本子任务补实际ASGI测试，并根据失败证据将执行密钥要求收紧为唯一header，避免重复密钥首值被静默接受。

固定初始化阶段为 `streams-retired`、`world-loaded`、`ego-created`、`sensors-created`；不存在需要退订的流时仍明确记录一次无变更交接。准备后不能以新commandId再次生成世界；原commandId与相同指纹重放只返回原回执。调用逾期与未知结果不得重新开始；原持有者仅能在当前身份可证时受限abort。

## 接口

`service.stage_authoring_input(lease_id,fence,digest,kind,raw)` 返回种类、SHA、字节数、`stored`和`replayed`。

authoring guard提供：`origin_binding`、`runtime_identity()`、`read_authoring_inputs()`；initialize另有 `handoff(stage,after_identity,adopt_local)`，stop另有 `cleanup_handoff(after_identity,adopt_local)`。adopt只更新本地句柄/cache，不能在协调锁内调用SDK。

制作回执/lease confirmation额外携带当前身份与交接证明，旧租约不新增这些字段。证明绑定command ID、原指纹、原binding摘要、Run、计划、租约/fence及前后身份；proof自身另有规范摘要。

## 失败与验证

首次原回归发现释放后重复stop读取空lease的错误；修正为使用该代已释放身份，原重复终态意图回归通过。HTTP首轮8项中1项失败：重复正确/错误密钥被首值接受，已保留 `evidence/production-completion/stage3/http-first.txt`；唯一header校验修复后全量相关回归通过。

最终相关验证 **158项通过**，包含新增输入/交接19项、HTTP10项，以及原kernel/service/gate/provider原样回归；日志为 `evidence/production-completion/stage3/coordinator-http-tests.txt`。此前协调158项之前的148项结果独立保留在 `coordinator-tests.txt`。

验证包括：空世界仅制作准入、独立来源不伪连接、错SHA/非规范JSON/重复字段/超限/缺输入、精确4MiB/2MiB边界、流式跨限后不读取tail、超时、禁用/权限/重复header、错误lease/fence、四阶段撤旧ticket、错阶段/网关/foreign线程/过期回调、同ID重放不重复生成、持久化前后失败、UNKNOWN原持有者abort、失去来源拒绝、缺cleanup不释放、重启quarantine、取消及超时后的原生读槽保留。HTTP时间故障只在测试注入时钟期限，产品15秒输入时限与2秒原生读响应期限未放宽。

尚需主代理完成backend/transaction与平台冻结/回执的集成回归、全量软件门禁和用户授权的隔离真机窗口。此处没有连接现场CARLA、启动或切换任何服务。

## S3-D06 准备期限与纯预检拒绝补充

共享常量仅为制作场景规定初始化90秒、停止30秒、租约/续租120秒；普通10秒命令/30秒租约及请求UUID时钟窗口保持。HTTP响应最多等1.5秒后返回pending，原native future、slot和gate继续持有。客户端取消不改变这个准备结果；Timer以及每次receipt/status在锁内按原monotonic deadline刷新unknown，Timer延迟不能延后期限。初始化即使四项handoff齐全，真实期限或租约过期仍不能READY。停止晚回只有完整原生清理和交接证明才沿用STOPPED成功，明确completedAfterDeadline且不发驾驶权确认。

新增 `test_authoring_timing.py` 七项：真实1.5秒pending、同ID只读/重放及槽保留、客户端取消、完全不调度Timer时原ID仍按真实期限unknown、完整迟到初始化不READY、已证清理晚回可释放、专用与普通预算隔离、纯预检拒绝及未知生成释放门禁（预算测试合并覆盖）。纯预检仅在trusted ExecutionNotApplied、零handoff、provider显式has_authoring_custody=false同时满足时标记preparationNoWritesConfirmed并允许释放；原preparationCommandId保留，不能再次初始化。零handoff本身不能证明没写。

首轮新增时限fixture在20ms响应时错误假定四次持久化已完成，导致事件断言失败和清理竞态；已改为显式事件及结束等待，产品阈值不变。广域运行又发现Timer受负载延迟时读回pending的产品缺陷，补锁内deadline刷新并以DormantTimer测试固定覆盖。两个原dependent测试未检查初始化返回pending即调用READY停止，改为在原deadline内GET同commandId确认终态后继续，不增加写入或等待预算。广域原失败由主代理保留，不能以子集通过代替全平台回归。
