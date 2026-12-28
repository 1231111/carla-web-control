# 缺口二新增三项正式 Run 独立复核

只读核对新任务、启动冻结摘要、不可变原生帧/封存、回放和评价 revision。逐帧独立重算 15 轴 SAT，并核对运行时实际写入的 checkpoint。仅写本派生报告；[完整结构化结果](final-independent-review.json)。

| 工况 | Run ID | 预冻/实际帧 | 实际接受事件 / OBB接触 | 终判 | 审计错误 |
|---|---|---|---|---|---|
| baseline-108 | `d109f83c-44cd-4dad-8aac-f086e8dc3612` | 108 / 108 | 1 / 0 | failed | 0 |
| known-drop-108 | `c3a752ff-468a-4271-b4fb-253b65326dd4` | 108 / 108 | 0 / 0 | inconclusive | 0 |
| late-flip-108 | `029bc076-607c-48f3-a68b-8f2096b5bb82` | 108 / 108 | 1 / 0 | failed | 0 |

三次均在 request/task/frozen/start 中明确 108 帧，首末帧严格连续，0.05 秒连续；108/108 原始帧（包含 checkpoint）的规范 SHA 与本地不可变文件和 seal 一致。回放精确等于同 Run 原件，评价 checkpoint 精确等于已封存 checkpoint，独立完整重算及不可变评价 revision 均匹配。运行时 hook 位于 append_frame 前；本报告没有向旧档补写或截取历史子段。

全部保留 ego / lead 两车 roster、两个原生碰撞 sensor 绑定和逐帧 source 回执。强制同步分母只有冻结 geometry:ego:lead，每帧 receivedCount=1 且完整；碰撞 event-only 无 drain watermark 如实不完整。各 Run 108 次独立 SAT 全部分离，最小间隙约 10.081752m；两个来源的 216 条回执均在。候选 108/108 只有已勾选输入，无 GT；108/108 F+1 原生控制回读一致。

仅移除 frozen 顶层 runId/taskId/observationFault 后，三次冻结条件规范字节相同。按相对帧比较原始 OBB 中心、轴、尺寸、主车真值和控制全部精确相同；原始 native payload 归一化 spawn ID 与绝对帧/时钟后也精确相同。注入只改变事件交付，未改变本组物理过程。

已知丢失 Run：唯一真实原生回调发生在相对帧 103，source=collision:ego、otherActorId=0，原文及摘要完整保留为 dropped 诊断；没有被计为已交付正事件。整个预冻 108 帧 accepted=0、geometry=0，lead 来源无事件，terminal incidents 为空，没有隐含其他正证据或待交付事件。相对帧 103 起 checkpoint 保持暂定 no-collision-observed，但 evidenceStatus=insufficient，最终 inconclusive，未判通过。

迟到翻转 Run：原始发生/窗口起点 `1408908497`（相对103，simTime=192249.59290450066），冻结窗口终点 `1408908499`（相对105，simTime=192249.69290450067）；实际交付 `1408908498`（相对104，simTime=192249.64290450141），withinGrace=true。相对0–103已封存 checkpoint 均为暂定 no-collision-observed、count=0；实际104帧首次且唯一翻转 failed/count=1，此后不回退，早期帧未回填事件。最终 failed；geometry/event 不一致仍留证据不足，迟到窗口内本身没有额外完整性缺口。

无故障基线同一唯一原生事件于相对103实际交付并首次翻转 failed，与迟到/丢失对照一致。所有 checkpoint 均 final=false，没有将暂定状态叫作 passed；最终结论来自评价器。

原生 otherActorId=0 是地图静态环境接触，冻结 ego/lead pair 的零重叠只证明这两车分离，不宣称静态建筑网格已有 OBB 覆盖。窗口和实际交付时刻为原生仿真时间，不是网络 wall clock。结论仅覆盖完整预冻108帧；普通用户浏览器验收另行核对。`productionAccepted=false`。
