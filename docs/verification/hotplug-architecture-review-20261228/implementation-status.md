# 热插拔设计与当前平台能力核对

核对日期：2026-12-29（UTC）。设计基线：[runtime-object-hotplug.md](../../technical-design/runtime-object-hotplug.md)。范围：当前工作区的CARLA 1.0考试/被测对象链路；不以提交状态或文件名判断完工，不修改运行代码、不部署或连接现场服务。

## 1. 总体结论

**已有基础平台能力成立；新设计A–E没有一个阶段达到完整验收。** 最近交付的是架构评审和设计，新设计未因此自动变成运行能力。

- 已有平台能力：六类合同、输入选择、四种接入适配器、注册/体检、任务冻结、固定组合执行、任务间换版本、唯一仿真写者、同Run归档及直控切换分段评价。
- 已有受限能力：control和直接输出control的end_to_end可在正式Run内做同输入/同合同/同deadline影子切换；补查到历史原始档案并离线核验，确认曾有一次原生100帧切换。当前仍有生产阻断，不能放行为任意对象通用热插拔。
- 未完成目标：完整实例生命周期、阶段绑定/图修订、持久操作查询、统一资源预算、六类运行中替换、活跃阶段摘除、子图/依赖变更、云控组原子切换和HIL在线交接。

判定用语：“已构成软件平台能力”表示存在真实调用链和相关验证，不表示所有第三方算法、部署形式、负载、硬件或生产验收均通过。“未完成”包含只有旧基础、不满足新设计验收条件的情况，不能用旧lease/frame/release接口替代新生命周期。

## 2. 已构成的平台能力及其边界

| 设计关联 | 当前能力 | 判定/边界 | 实现证据（仓库相对路径） |
| --- | --- | --- | --- |
| §1、§2 | 感知/定位/规划/控制/端到端/云控的合同与注册 | 已构成软件能力；输入输出受公开合同约束，不是任意协议免适配 | `cluster_runtime/exam_contracts.py:15`；algorithm-service `application/exam_registry.py:34,140` |
| §2 | process/gRPC/container/HIL适配器 | 软件适配已实现；HIL仅control，远端gRPC只管本端连接，不承诺终止远端进程；物理台架未验 | algorithm-service `infrastructure/exam_adapters.py:123,152,182,285`；registry `:65` |
| §2、§4 | 入参目录、选择/频率校验、GT隔离 | 已构成软件能力；19个候选输入及3个GT目录，实际提供能力仍需预检，不是全部传感器均可用 | `cluster_runtime/input_catalog.py:13,39`；`exam_contracts.py:144` |
| §1、§3 | 固定帧体检、启动预热、Run租槽和释放 | 旧基础已实现；体检预算、清理终态和实例归属缺陷仍在，不等于新设计完整生命周期 | registry `:157,222,294` |
| §1、§4 | 精确任务冻结、任务间换对象/版本 | 已构成软件能力；新任务使用新版本，原Run不重写；完整制品冻结仍有相对脚本缺口 | platform `tasks/domain/exam_tasks.py:66`；registry `:85` |
| §2、§4 | 单段/全栈/端到端/云控四车固定组合 | 已有执行能力；不是运行中修改拓扑或任意增删节点 | registry `:200`；simulation `exam_runtime.py:646` |
| §2、§5 | 唯一世界写者、同帧输入和输出/回读校验 | 已有基础；路由锁阻停等特殊交接问题不能由此推定安全 | simulation `mutation_gate.py:40`；`exam_runtime.py:676` |
| §5、§6 | 运行中直控候选影子、稳定、精确帧切换 | 已有受限平台能力，有历史原生样本；当前有未修P1/P2。仅单阶段、同类型/输入/输出模式/deadline，物理HIL拒绝 | algorithm `exam_switching.py:40–66`；platform `api/exam.py:300`；simulation `exam_runtime.py:246,676` |
| §2、§5 | 切换事件、实际生效帧、两版本分段评价 | 已有直控专用能力；不能当作通用运行图修订归档 | `cluster_runtime/exam_transitions.py:33,119`；archive `cold_archive/exam_archive.py:729`；platform `exam_evaluation.py:260` |
| §2、§7 | 页面登记/体检/绑定、直控影子接入/申请/取消、身份与owner校验 | 已构成软件入口；admin才可登记执行目标，operator可使用已登记对象；无完整drain/detach/retire管理，换Run影子上下文仍有缺陷 | platform `tasks/api/exam.py:24,216,300`；apps `ExamCenterView.vue:335,464` |
| §6 | 云控四车约束、预约及两阶段ACK | 已有基础能力；不是云控对象/预约状态的组切换 | simulation `cloud_exam_runtime.py:73,210` |
| §7 | 注册配置/组合持久保存、重启要求重新体检 | 已实现保守重启行为；不等于实例/操作/控制权的持久恢复与对账 | registry `:104–123` |

## 3. 按新设计逐项核对未完成内容

| 设计要求 | 当前判定 | 尚缺的实现 |
| --- | --- | --- |
| §3 不可变算法版本及完整制品 | 部分 | 现有id、声明版本、config hash；缺完整入口/权重/依赖清单，relative script变更不被检出，缺版本退役。 |
| §3 独立实例身份 | 未完成 | 只有lease；缺instance generation、可信owner和统一实际资源身份/占用事实。 |
| §3 阶段绑定身份 | 未实现 | 没有stageId、graphRevision、bindingRevision；当前route仍以(vehicleId, initialAlgorithmId)定位。 |
| §3 完整实例状态机 | 未实现 | 缺统一RESERVED/STARTING/WARMING/SHADOW/PREPARED/ACTIVE/DRAINING/RELEASED与隔离/恢复状态；旧状态和布尔标志不满足。 |
| §4 图版本/节点/依赖修订 | 未实现 | 当前按冻结plan.objects固定执行，没有图提案、依赖检查和子图原子变更。 |
| §5 体检、启动、影子、活动、排空统一资源准入 | 部分 | lease预留已有，check不计预算、close前返还容量；没有draining/quarantine占用。 |
| §5 提交/取消/摘除/stop单胜者 | 未完成 | commit/cancel竞态仍复现，冷准备仍持stop共用路由锁。 |
| §5 生效前归档和失败处理 | 部分 | 直控专用账本已有；缺通用事务/图生效事实，commit成功后deadline失败存在候选清理缺口。 |
| §5 在线排空/摘除 | 未实现 | 只有内部release、候选cancel、整个Run stop；没有必要阶段替代/停车屏障后的detach闭环。 |
| §6 感知、定位、规划热替换 | 未实现 | 缺逐类型预热/连续性/状态重置策略和正式路由；直接控制差值策略不能替代。 |
| §6 控制、直控端到端热替换 | 部分/有受限能力 | 现通道真实存在；仍须A整改与新生命周期。轨迹/直控模式互换和状态迁移未实现。 |
| §6 云控组切换 | 未实现 | 固定CloudExamRouter binding/obj与open时lease，没有四车切换屏障、预约迁移与组降级交接。 |
| §6 HIL在线交接 | 未实现/物理验收被阻塞 | 当前明确physical_shadow_unsupported；无合格隔离影子通道和真实设备换绑证据。 |
| §7 prepare-instance/prepare-change、commit/abort-change、drain/detach、retire | 未实现拟新增通用合同 | 当前API仍为algorithms/check/compositions/slots及直控shadow，不是设计中的通用操作。 |
| §7 operationId/revision/generation、只读operation/instance/binding查询 | 未实现 | 没有此生命周期域的耐久操作/CAS/幂等对账；其他业务模块同名字段不算接入。 |
| §7 耐久实例/资源预约/绑定/审计 | 未实现 | registry.json只保存algorithms/compositions，leases/shadows纯内存；设计中事务存储仅候选方案。 |
| §7 单实例目录所有权 | 未完成 | 默认workers=1，但无目录OS锁；同目录第二实例仍可覆盖注册记录。 |
| §7 owner心跳、失联及重启对账 | 未实现 | 无热插拔实例owner epoch/失联回收/实际资源对账；重新registered只是保守拒绝续行。 |
| §7 终态审计与活动索引回收 | 未完成 | released lease保留，terminal shadow不清理；累计1000条拒绝新shadow。 |
| §8 长稳/故障/容量与目标硬件门禁 | 未完成 | 本次定向软件通过不能证明通用六类、1000+切换、目标GPU、跨主机或物理HIL生产验收。 |

## 4. 设计A–E阶段判定

| 阶段 | 状态 | 说明 |
| --- | --- | --- |
| A 生产阻断修复 | 未完成/阻断 | 停止锁、commit/cancel竞态、体检/排空预算、完整实现冻结、候选清理、容器超时终态、UI Run绑定均仍未闭环。 |
| B 完整生命周期 | 尚未实现目标 | 有旧lease/check/release基础，无新实例/阶段/操作合同和耐久对账。 |
| C 六类同端口热替换 | 部分基础，阶段未完成 | control和直控end_to_end有受限通道；不是六类全覆盖，不支持通用活跃摘除。 |
| D 运行图增删/子图替换 | 尚未实现 | 图修订、依赖变更、联合预热和状态迁移均是提案。 |
| E 四车组/物理HIL | 基础存在，目标未实现/部分环境阻塞 | 四车执行/ACK和HIL协议已有；云控组切换、隔离设备交接和物理验收没有。 |

## 5. 本次实际验证

### 定向正向及合同测试

| 实际执行范围 | 结果 | 证明边界 |
| --- | --- | --- |
| simulation：test_exam_switching_runtime.py、test_exam_switch_integration.py、test_exam_controller_boundaries.py | 9 passed；1项依赖弃用警告 | 现有直控切换、正式循环软件接线和HTTP边界；不覆盖缺失的新合同。 |
| platform：test_exam_tasks.py、test_exam_facade_boundaries.py | 75 passed；2项依赖弃用警告 | 现有任务冻结/owner/权限/公开接口；私有临时存储和端口替身，无服务/引擎。 |
| archive：test_exam_switch_archive.py | 12 passed | 实际临时归档写读、事件/生效帧校验、两版评价；软件数据夹具。 |

三个服务分进程运行，均用现有Python环境、`-I -B`、`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`、`-p no:cacheprovider`及新的临时basetemp；显式加入各服务和共享合同的导入路径。未声称全仓测试通过，没有启动业务服务、CARLA或台架。

### 缺陷诊断重跑

现有[reproduce.py](reproduce.py)本次再次运行，退出0，原始输出保留为[diagnostics-recheck.json](diagnostics-recheck.json)。**退出0表示诊断完整执行，六项缺陷仍被复现，不表示缺陷已修复。**

| 检查 | 本次结果 |
| --- | --- |
| commit/cancel | 两操作均返回成功语义，active/candidate均released |
| 并发check预算 | slots=1，存活峰值2，两个ready |
| release预算 | 旧adapter未close，新lease已成功 |
| 相对脚本冻结 | 修改candidate.py后仍lease，configurationHash不变 |
| 两实例共目录 | 各注册1条，磁盘只留1条 |
| 容器inspect超时 | TimeoutExpired未转换，记录保持checking |

这些是纯内存adapter/模拟Docker诊断，无真实外部候选、Docker或硬件操作。仿真路由阻停与commit后清理问题本次核对源码仍在；没有把上次复现的时间数字说成本次新测。

## 6. 历史原生证据补核及前次限制修正

前次评审确认仓库链接 `actual-shadow-control-01-evaluation.json` 缺失，因而当时没有独立核验历史原生切换。本次沿 `native-run-index.json` 定位到本机外部原件目录：

`C:\Users\abc\Documents\Codex\implementations\carla-web-control-20261225\native-exam\shadow-control-01`

已只读核到：Run `4399150c-f701-4aeb-9499-240916cf2a8f`，100个连续原生帧17636716–17636815；旧实现transparent-reference-1为16帧、新实现transparent-reference-shadow-2为84帧；唯一controller-switch在17636732生效，稳定3帧，F+1=17636733回读与实际control一致；result为completed且cleanup.confirmed=true。当前纯validate_switch_event/verify_switch_evidence离线校验通过。

result.json文件SHA-256为`634cf900285efefca7ba56379426fbaf2cdc4a33d837e3c4ab8efcb065dc5b1c`，与仓库index登记一致；archive.json文件SHA-256为`3ff695a71dfb285676e60291c860576f67de12ce247069b573ddd56febf7cac2`。

已进一步核对100个物理frame文件与archive.timeline逐项相同；seal的100个逐帧canonical摘要全部匹配；独立event文件、archive.events和seal.events一致；三处frozen相同，canonical摘要为`b1a9a0eb0bdbd920fb92ae941f2e332b9f6a8d09a197845e6e383ef5f8e8cb8b`；sealed.json文件字节摘要为`93d95e46b1cce6ec9e5514cb06421377ce4b44d6c051088c4432070553ebb11f`。canonical口径为排序、紧凑、UTF-8、ensure_ascii=False、禁止NaN。未运行当前评价器，不冒称重新取得当前版本的算法成绩。

因此，“只有软件夹具，不能复核该历史原生样本”的限制在本次已缩小：**可以确认已有直控切换曾真实执行；仍不能据一次历史样本证明当前所有字节、并发/故障路径、六类通用热插拔或生产签收。** 仓库缺失的汇总评价JSON仍未补造。

可复核附件：[verify_historical_shadow.py](verify_historical_shadow.py)、[historical-shadow-check.json](historical-shadow-check.json)。脚本只读原件与当前纯校验器，要求新输出路径，拒绝覆盖旧文件和写入历史证据目录；实际执行退出0，18项核对通过。复现形式为：

```powershell
python -I -B docs/verification/hotplug-architecture-review-20261228/verify_historical_shadow.py 'D:\AI-STAR v1\carla-web-control' 'C:\Users\abc\Documents\Codex\implementations\carla-web-control-20261225\native-exam\shadow-control-01' '<新审计JSON绝对路径>'
```

## 7. 交付范围

本次新增完成度核对记录与诊断重跑结果；没有实施新设计、修改运行代码、迁移数据、部署、提交或推送。核对由主代理及其他代理按算法、仿真/前端、合同/历史证据分工完成。所有新增热插拔软件目标仍可在CARLA 1.0现有接口之上实现，无需修改引擎源码。
