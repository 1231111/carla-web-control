# 第三次真实准备失败独立复核

Run `178474f0-f7e7-452c-aeb3-3d098f6dd3a5` 仍是失败，正式帧数 **0/100**。临时空挡策略未解决初速门禁，不能计作候选原生成功或缺口一通过。`candidateNativeValidationPassed=false`、`gap1Accepted=false`、`productionAccepted=false`。

只读执行 [第三次失败审计](audit_preparation_failed_round3.py) 退出码 0；完整逐项结果、物理文件摘要见 [审计 JSON](preparation-failed-round3-independent-review.json)。未操作服务、世界、浏览器、账号或业务原件，未继续候选研究。

任务 `2c443321-b45f-4f48-b814-8e4868934042` 与前两次仅 Run ID/Task ID 不同，其他冻结内容完全一致：原编辑场景 `b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a`、v2 `e6135ba9-d178-4963-81f5-49f6ccae6ade`、seed29001、NPC 初速 2 m/s、原容差 0.05 m/s。

F1692815534 已实际回读 NPC `manual_gear_shift=true, gear=0`、油门/制动/转向均零；F1692815535 再次确认同样控制与 `nativeNeutralConfirmed=true`，但实测速率仍 **1.710071446450532 m/s**，误差 **0.289928553549468 m/s**。原门禁正确拒绝。完整准备记录为 22 步、均标记非正式帧；未到达首正式 F/F+1 自动挡交接。

| 原生量 | 第二次失败 | 本次空挡失败 |
|---|---:|---:|
| vx (m/s) | -1.7100615501403809 | -1.7100615501403809 |
| vy (m/s) | -0.004179446492344141 | -0.004179446492344141 |
| vz (m/s) | 0.004047088325023651 | 0.004047088325023651 |
| speed (m/s) | 1.710071446450532 | 1.710071446450532 |

不仅三个速度分量，档案中的整个原生观测位姿/速度字典也完全相同。第二次未归档 gear/manual，不能补认第二次挡位；本次已确认空挡却仍相同，不能把发动机制动称为已测根因。这一比较也没有识别真实物理或时序原因。

车辆 195/197 已销毁，F1692815540/5541 两次原生注册表均为空。制动、默认物理保留及六项世界设置恢复、持久 claim/seal/release 的 Run/执行/世界/冻结/封存摘要绑定全部一致。缺口一开始前 326 个原件及前两失败/负例登记原件合计 342 个历史保护文件摘要重新核对未变。

纯评价器因 `native timeline missing` 返回证据不足；公开结果如实叠加本次运行失败，页面、不可变评价修订及重算完全相同，没有零碰撞通过。已亲自检查三张真实浏览器截图：

- [失败判卷](browser/39-neutral-candidate-round1-failed-verdict.png)：完整同 Run ID、整体 failed、场景/算法未取得、缺原生时间线。
- [零帧归档](browser/40-neutral-candidate-zero-frame-archive.png)：同 Run/封存摘要、frameCount0、frames[]、0–0/0。
- [回放阻断](browser/41-neutral-candidate-empty-replay-blocked.png)：同 Run，空封存帧明确阻断，无合成轨迹。

封存 SHA `367e5eed577b89f90ecd0da8ea99a7cea08494a819d659c0cfb6d1a64126adca`；评价修订 SHA `fd8123be67496f3784b265145d6a32848ccb1b665b9afc270a4c3696b9989d3e`。停止后续候选试验，须先作新的冻结准备段合同决策；不靠调整速度、容差、场景或算法凑通过。
