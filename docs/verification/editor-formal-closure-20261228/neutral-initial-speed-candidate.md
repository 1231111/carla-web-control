# 非零初速原生空挡准备候选（未获正式运行验收）

**现场结论更新：候选失败，已停止进一步策略修改/试跑。** 正式新尝试 `178474f0-f7e7-452c-aeb3-3d098f6dd3a5`（任务 `2c443321-b45f-4f48-b814-8e4868934042`、execution `c71fc4c8-6ef1-42f2-9732-5ed6b94f6804`）仍在准备阶段以初速不匹配失败，0 正式帧。F1692815534 的 NPC native manual=true、gear=0 已确认；下一 F1692815535 仍 `nativeNeutralConfirmed=true`，实际 `vx=-1.7100615501403809, vy=-0.004179446492344141, vz=0.004047088325023651`，速度 `1.710071446450532`，与第二次自动挡尝试记录相同，未满足冻结 2 m/s ±0.05。此证据不能证明发动机制动是原因，也不能认定 neutral 策略解决了初始化。原始状态见 [第三次真实状态](browser/positive-round3-status-data.json)，只读提取索引见 [候选真实失败记录](neutral-initial-speed-native-attempt.json)。软件门禁通过、源码/包可复核与实际初始化不达标分别记录，不互相替代。

两次正式尝试均保留为失败：`650a0395-3c30-423c-8ee8-f9212c84c278` 的旧失败帧缺速度/制动诊断；`ee983772-57ad-485a-a563-917299097c24` 已实际确认 release F1677269906 控制全部为零，但下一 F1677269907 NPC 冻结 2 m/s、实测 1.71007144645 m/s，原 0.05 门禁正确拒绝，正式归档帧数 0。首个两相修复只补了同步和诊断，未解决现场非零初速。这些历史原件、旧 source lock 和旧 ZIP 不修改。

## API 证据与授权边界

当前安装 CARLA 1.0 附带 `PythonAPI/python_api.md:193–194` 明确：`set_target_velocity` 在物理步之前设置，结果受摩擦等外力影响，不能据 setter ACK 宣称下一快照精确为目标。该 SDK 文档也说明 `get_velocity/get_control` 是 last-tick 数据；无 tick 立即读不能作为新速度或新挡位的证明。

本机只读源码快照 commit `3ea166118d2c3c094b13b15c5b7a66a9a279998d` 的 `CarlaActor.cpp:412` 直接设置 RootComponent physics linear velocity；`DefaultMovementComponent.cpp:23–45` 将油门/制动与变速控制分开，只有手动模式才请求指定 gear，并把 `Control.Gear` 回填实际 current gear。这支持“零油门/零制动不等于空挡”的机理；该源码快照不被冒充当前 binary 的可复现构建证明。当前失败档案未记录 gear/manual，故不把发动机制动认定为该次失速的已测唯一原因。

主代理已依据既有冻结合同确认：SceneDocument/official-plan 没有初始挡位字段，native defaults 限定原物理/天气/材料，不禁止准备态 VehicleControl。本轮授权仅在原 prepare 内为非零初速车辆选择临时原生空挡，冻结速度、路线、触发、判定、模型、API 和任务 seed 不变。不是速度补偿、物理参数标定、常速约束或新的接口策略。

## 候选实现

- 仅 `kind=vehicle && speedMps>0` 的准备 RELEASE 增加 `manual_gear_shift=true, gear=0`；零速车辆仍原自动挡 RELEASE，原停止路径保持。
- 沿既有两相推进：同一唯一准备 tick 后原生核 throttle/brake/steer、hand_brake/reverse、manual=true、gear=0；确认后按原表达式一次性 `set_target_velocity`，不修改目标、不重试/补偿。下一原生确认帧仍按 **0.05 m/s** 核实际速度，并再次确认非零车辆确处 native neutral。
- 准备步骤和返回回执明确记录 `aw-hil.native-initial-velocity/1`、采用策略、实际 gear/manual、比较字段、实测速率和未写物理参数/未使用常速 override。准备记录 `formalExamFrame=false`，不自行插入正式 timeline。
- ready 后仍复用最终准备快照作为首正式输入 F：该 F 的非零车辆是**已原生确认的 neutral**，不谎称 F 已 automatic。首正式 NPC 和 DUT 控制恢复正常 automatic；F+1 对全部车辆原生核 `manual_gear_shift=false`，记录实际 gear，不强求等于构造器默认请求 gear=0。证据归于首帧 `authoringFrame.initialVelocityAutomaticHandoff`。
- 原生 automatic 回读不符时拒绝首帧成功，`authoringAutomaticHandoffFailure` 与待决帧 incident 结构化保留，执行原安全清理；ACK 不能代替实际模式回读。

仅两个业务文件改变：`authoring_transaction.py` 负责初始化与交接，`exam_runtime.py` 仅增加该交接失败字段留档。未改 CARLA C++、physics/weather/material、算法、阈值、SceneDocument、版本数据或平台/归档源码。本代理未操作现场世界或服务重载。

## 验证

原同步候选在透明、未拟合真实失速的自动挡负载接口夹具下先复现初速拒绝，见 [修正前 JUnit](neutral-initial-speed-before.xml)。新增 7 项验证 native neutral 后原速/原容差、错误 actual gear 在 setter 前拒绝、零速仍自动、首 F+1 实际自动挡记录（fixture gear=3，证明不假设 gear=0）、ACK 不代替 automatic，以及完整 ExamRuntime/NativeFrameCapture 成功与失败归档。夹具不是原生动力学或正式 Run 证据。

最终一次去重执行 **23 文件、348 passed、74 subtests passed**，包括主代理指定的原缺口二 simulation 全部 16 文件和初速影响范围；不与 149/71/7 子集相加。命令、完整文件列表及基线来源见 [执行索引](neutral-initial-speed-regression-index.json)，最终结果见 [最终 JUnit](neutral-initial-speed-final-regression.xml)。348 主测试节点加 74 子断言记录对应 suite tests=422，失败/错误/跳过均为 0。

中间出现的 lifecycle/script/switch 失败由旧裸 `SimpleNamespace` controller 夹具没有 SDK gear/manual 字段引起。修正仅令这些夹具返回既有 `CARLA.VehicleControl` 构造器，并在公共 SDK mock 补全实际 API 的字段默认值；原业务断言全部保留，没有删除 lifecycle/切换/未知 ACK 用例或放宽回读门禁。新的 gear 缺失/错误模式负例仍严格失败。

首次 4 lifecycle 失败 XML 在后续执行中被覆盖，是证据记录失误。原始执行工具记录和主代理当时读取的摘要保留，索引如实记录 217 records/4 failures，不能称为已保存的原始 XML。后来唯一 switch 失败的原 XML 已另名保留：[中间原件](neutral-initial-speed-switch-fixture-failure.xml)，不被最终绿色结果覆盖。

gateway 既有模块 check 通过（152 源文件、19 共享合同）。新 ZIP `neutral-initial-speed-gateway-20261228.zip` 含 172 件，逐件与授权 source inputs 比对相同、ZIP CRC 通过、不含 tests/data/secret；相较上一实际部署 `cd55d8…` 仅两个业务文件变化。见 [包摘要](neutral-initial-speed-package.json) 和 [新 source lock](neutral-initial-speed-source-lock.json)。旧包与首次 lock 均保留。

## 现场停点（已触发）

软件候选与独立复核通过不等于实际初速达标；本候选已在同一 v2、原冻结速度/seed/容差的新任务、新 Run 验证失败。当前 blocked，停止新增策略、额外 tick、速度补偿或参数试凑，不回填测量值、不放宽门禁。由于未 ready，首正式 F+1 automatic 交接尚无本次真实证据，不能用软件夹具代替。主代理继续评价/封存该失败，并就新增可冻结、可真实回读的准备段初始化合同请求用户授权；本报告不替主代理修改合同、场景或旧版本，也不提前认定下一方案有效。源码、新旧 ZIP、旧锁与三次失败历史保留。`gap1Accepted=false`、`productionAccepted=false`。
