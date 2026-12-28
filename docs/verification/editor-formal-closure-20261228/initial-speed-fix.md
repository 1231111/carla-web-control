# 正式首轮初速准备失败与两相修正

真实 Run `650a0395-3c30-423c-8ee8-f9212c84c278`、任务 `d4eb8a61-0023-4474-92b1-9f97daa8e5cd` 使用原编辑场景 `b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a` 的 v2（文档 SHA `63b30aebf3eb81b6b8bc605e114995c00ab4d94e1d62479c751c9181f22b96c6`），100 帧、seed 29001、NPC 初速 2 m/s。该 Run 在准备阶段以 NPC 原生初速不匹配失败，正式帧数 0，清理 confirmed=true。失败、评价与归档保持原件，不重跑该 Run、不改 v2/初速/路线/触发/算法或判定。

## 证据与归因边界

旧归档的 braked-settling 最后 1564–1566 三帧均满足原 0.05 m/s 门禁，说明未把下落/接地中的车辆当作已静止。旧代码随后执行 `set_target_velocity → RELEASE 非推进 batch → 一次准备 tick → 初速核验`，没有在写初速前确认原生流的制动控制已释放。batch ACK 只确认命令，不确认控制在物理帧边界生效；这是源码中可证的同步缺口。

旧失败归档没有保存失败帧 1667381567 的实际初速和制动控制；只有错误原因及之后 cleanup 1667381568 的 NPC 1.251727 m/s 等停车数据。清理数据不能当失败帧速度/制动测量，也不能倒推精确失败速度。本次 SDK 接口时序夹具复现了该顺序导致的同类初速拒绝，但不把夹具当真实 CARLA 因果测量。修正是否解决现场失败仍由下一次新任务、同一 v2 的正式 Run 证明。

## 最小运行时修正

仅 `AuthoringTransaction` 的准备时序发生业务变更：

1. 保留原三连续帧制动静止门禁及原 100 帧准备预算。
2. 先发送 RELEASE，使用唯一准备时钟推进恰好一帧；从 native `get_control` 核对所有车辆 throttle/brake/steer=0、hand_brake/reverse=false，确认后才允许写冻结初速。ACK 但回读未释放时，在任何 `set_target_velocity` 之前拒绝。
3. 写原冻结初速后再推进恰好下一帧；按原 `initialSpeedMps=0.05` 核真实速度，未放宽容差、未回填请求值、未做速度补偿或重试。
4. `initial-vehicle-controls-released` 与 `initial-speed-readback` 各记录输入/确认帧、实际控制或速度、逐 Actor 比较及原容差。失败前先写入 preparationSteps，失败归档也保留测量。两相记录均 `formalExamFrame=false`，准备记录本身不插入正式 timeline、不增加正式帧计数；ready 后沿用既有设计，以准备完成的同一最终快照作为首个正式算法输入 F（不额外 priming tick），只有 exam for-loop 归档才增加正式帧数。准备失败仍为 0 正式帧，剧本 elapsed 原点在准备完成后建立。

没有固定 sleep、第二时钟、场景重写、提前剧本控制、阈值或算法变更，没有 CARLA 服务端 C++ 修改。本代理没有操作现场世界或重载服务。

## 测试与独立发行

| 修改 | 对应验证 |
|---|---|
| native 控制按帧提交后才可写初速 | 新 `tests/test_initial_velocity_release.py`，旧源码先复现同一 UUID NPC `authoring_initial_speed_mismatch`；[修复前 JUnit](initial-speed-before-fix.xml) |
| 两相、ACK 不代替 readback、忽略速度命令仍失败且保存实测 0≠2 | 新文件三项测试通过；不改变原 .04 可接受/.06 拒绝测试 |
| 旧 settling 三连续帧断言保留 | 原测试仅按 `native-defaults-braked-settling` phase 筛选，全部原断言保留；新增两个准备 phase 不误算为 settling |
| 影响范围 | authoring transaction/backend、official-native、UUID actor、script、lifecycle、cloud-four、native signal binding/hold 共 10 个文件 **149 passed**，[JUnit](initial-speed-regression.xml)；21 项子集有重叠，不累加 |
| 发行边界 | gateway 本模块 deploy/check：152 源文件、19 共享合同通过；既有打包器发行 172 件，不含测试、业务数据或凭据 |

新包保留旧包：[发行摘要](initial-speed-package.json)。新 ZIP `gateway-initial-speed-release-20261228.zip` SHA `cd55d8bdd1f84f89a9cd68065f9233b3485fd6d65200a980945b678f1571a1f5`。相较原 `gateway.zip`（SHA `61bb7cb1f6897c3888fcdedc9ae998977551fb033cad45f55411902932eef7c1`），只有 `application/runtime/authoring_transaction.py` 改变，源码 SHA 从 `f16970be988c66f6dcdd091afabc7a55a35c7a9e2e372248314a01660636cc1f` 变为 `7974e9789b3f07a5efb1dd56e7ab466bb913cf9355b1397b55512e8b93fa3189`。

独立复核与主代理核无在途运行后，仅重载 gateway；以新任务、新 Run、原 v2/seed 29001 重做两轮正式验证。此报告不授予正式通过，`productionAccepted=false`。
