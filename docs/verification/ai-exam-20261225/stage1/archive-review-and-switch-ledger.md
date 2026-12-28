# 归档独立复核与控制器替换账本

复核范围为考试归档及其 HTTP 边界、六类评价器的四车/换版投影；没有扩大到未关联页面回归。

## 已修复的复核发现

1. 原四车结构校验未绑定服务回执的冻结配置、命令正文、仿真时间、审计摘要与两阶段 ACK 决策。现校验精确合同、4 个唯一冻结车辆、commandHash、source、nativeFrameId、accepted/reason 与对应状态，原生阶段回执必须保留前一约束阶段原件。
2. 车端可漏归档一个冻结算法阶段或省略显式状态。现每车每帧要求完整应有 exchange 集合、明确 ok/rejected，成功必须输出通过且时限满足冻结预算；拒绝有原因。
3. 已接受对象输出、车辆应用控制与回读可分别不一致。现应用控制对应 accepted direct-controller output，回读精确 F+1 且数值一致，禁止同时油门和制动。云控原生 ACK accepted 还须该车具有控制器输出和原生回读，controller target_speed 与云控车辆命令相同。
4. authoringFrame 可来自其他原生边界。现要求输入帧 F 对应确认帧 F+1、仿真时间 +0.05 秒，sceneScript v2 同 Run、输入/确认帧与时间一致。完整剧本动作/资产门禁仍由平台原正式 authoring validator 负责；没有跨模块导入私有领域代码。
5. 边界 KeyError/TypeError 现在返回 422，避免把缺失结构变为未处理 500。

上述复核定向 **26 passed**，含真实独立 HTTPS 算法→归档往返，原始日志 `archive-cloud-review-final.txt`。

## 运行中替换控制器的不可变证据

复用算法服务既有 `aw-hil.exam-controller-switch/1`，没有另造同名变体。新增公开纯合同 `cluster_runtime/exam_transitions.py`，归档与评价共用；原 Run 的 frozen.json 不改。

`POST /internal/v1/exam/runs/{runId}/events` 追加事件。它只能指向最后已归档原生帧的下一帧；按 shadowId 不可变，相同内容幂等，冲突拒绝。先核验冻结 active/candidate 类型、输入选择、合同、时限、配置摘要、影子策略与冻结摘要；再验证已经归档的连续影子暖机帧。

每车帧内保存：

```text
shadowComparisons:[{
  input: 同帧active request,
  activeOutput: 实际active output,
  receipt: 算法服务shadow_frame完整回执
}]
```

暖机比较的 active input/output 必须是该帧真正归档的 active exchange；候选输出符合合同，不得出现跨帧、真值或旧输出替代。逐帧检查 input/activeOutput/candidateOutput 的 canonical_hash、冻结差值边界、候选帧间平滑、稳定计数连续增长。至少达到冻结稳定窗口，最后前一帧为 stable，且令牌指向实际切换 F。F 帧必须 prepared，与事件三项摘要、stableFramesObserved、candidate实际应用 exchange 一致。只写稳定次数、软件回执标签或先改冻结版本不足以通过。

归档 sealed.json 保留完整 events，读取时与不可变事件文件逐项核对；失败后可保留尚未实际生效的事件，评价会判证据不足。按车辆、原生生效帧应用版本链；未获授权的 candidate、重复消费 shadowId、错当前 active 版本或多个阶段冲突拒绝。原业务算法输出集合从该边界开始变为新冻结版本；影子比较始终单独保存，不算车辆已执行的输出。

评价公开签名为 `evaluate_exam(frozen,timeline,*,thresholds=None,events=None)`。宿主须先核验 sealed archive，再传其 events；评价按真正生效帧分别报告原版/新版的 metrics、版本与帧引用，不能用候选覆盖历史原版结果。缺 events 但帧出现新版本、prepared帧缺失、替换后实际控制未回读或不连续，均保持证据不足。

最终定向 **55 passed、16 subtests passed**，4.65 秒，范围为 switch ledger、四车归档、普通考试归档、独立 HTTPS 回归与六类评价，见 `archive-evaluator-switch-final.txt`。其中 ledger 12 项，覆盖真实 archive→seal→readback→两版本独立评价、无事件、事件冲突、暖机中断、坏 prepared/hash/版本、待决未生效和 sealed事件篡改。

这些为临时目录软件协议验证，不是 CARLA 正式运行或 HIL 证明。实际原生 shadow 接线、认证部署、替换执行与回读由总集成报告提供。`productionAccepted` 始终为 false。
