# 非零初速准备候选独立复核

锁定源码和交付包的独立复核通过，真实 CARLA 初速验收仍未完成。`candidateNativeValidationPassed=false`、`gap1Accepted=false`、`productionAccepted=false`。本复核仅只读源码、实际 ZIP、XML 与既有失败档案；未重载服务、操作世界、浏览器、账号或业务原件，未独立重跑开发者测试。

实际执行 [审计脚本](audit_neutral_initialization_source.py) 退出码 0；机器可读结果见 [独立复核 JSON](neutral-initial-speed-independent-source-review.json)，相对上一实际部署包的完整两文件差异见 [差异原件](neutral-initial-speed-independent-diff.txt)。

- 新 source lock `c21f856eaa16a92d4b819c7b878a1d77d0ff360ad1100e29210f94e6607adc6e` 的 8 个源文件摘要、长度均与实际文件一致。
- 新 ZIP `47afe05528b156dfd700da1cdb45137f420d05c7da2a3791015c28b1b5e095af` 与上一部署 ZIP `cd55d8bdd1f84f89a9cd68065f9233b3485fd6d65200a980945b678f1571a1f5` 均实际读取并核对摘要。两包同为 172 个唯一成员，CRC 通过；仅 `authoring_transaction.py` 和 `exam_runtime.py` 改变。171 个非 release 元数据 payload 逐件与工作区原件一致；`release.json` 经精确包差异确认未变。
- 仅非零初速车辆在准备 RELEASE 使用 native manual=true/gear=0，零速保持自动路径。原一次目标速度表达式、0.05 m/s 容差和两个准备推进位置保持。未新增速度补偿、重复速度覆盖、常速约束、额外 priming tick，包中无物理、天气、算法、场景或阈值变化。
- 首正式输入 F 仍是最终准备快照，该 F 的非零车辆已核实为空挡；首正式控制后 F+1 逐车实际 `get_control` 核自动模式并保留实际 gear。模式未确认则拒绝首帧成功，结构化失败进入结果和既有 incident 路径。
- 最终 XML 有 348 个实际 testcase 节点，suite tests=422，failure/error/skip=0；开发者执行报告为 348 tests 加 74 subtests，XML 没有单独 subtest 元素。before 1 fail、focused 71 pass 和中间 switch 1 fail 原 XML 均实际解析一致。首次 4 个 lifecycle 失败 XML 被覆盖这一记录错误继续明确保留，不能声称持有该 XML 原件。

两个旧 Run `650a0395-3c30-423c-8ee8-f9212c84c278`、`ee983772-57ad-485a-a563-917299097c24` 的冻结、事件、封存及既有独立报告登记原件摘要重新核对未变，均仍是 0 正式帧失败。候选不能代替新任务、新 Run：必须沿原 v2、2 m/s、seed29001 和 0.05 门禁实际验证，并取得同 Run 的 F/F+1 交接、评价和浏览器回放证据。

严格正向审计骨架的 native handoff 验证器已按此锁定合同落实，仅 AST 语法检查。NPC 实际执行和普通用户可播放回放验证仍明确 fail-closed，正向审计尚未执行，也未生成接受结论。
