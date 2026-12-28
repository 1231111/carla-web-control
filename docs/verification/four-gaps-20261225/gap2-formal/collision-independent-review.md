# 缺口二正式碰撞 Run 独立复核

Run `9d8601e7-f410-4b6e-b366-46577b66092b`，Task `2b87bbf8-3ed7-4990-8bdf-3dcb6f4e15f9`，场景版本 `6e7fc97c-898a-4d19-8d1d-0de1a2b2aebd`。只读正式 API 原件、本地封存和回放，独立重算 raw OBB 的 SAT；仅新增派生报告。[结构化结果](collision-independent-review.json)。

| 核对项 | 结果 |
|---|---|
| 原生帧及连续性 | 400 帧，`1000847581`–`1000847980`，逐帧 +1、0.05 秒连续 |
| 归档 / 回放 / 评价 API | 全部 200 |
| frozen / 帧封存哈希 | task、API、本地一致；400/400 帧通过 |
| 回放 | 400/400 完整帧精确等于同 Run 归档 |
| 不可变评价 revision | API 与本地 payload 精确一致，SHA / revisionId / wrapper SHA 全匹配 |
| 冻结来源 / end-frame 回执 | 每帧 collision:ego、collision:lead、geometry:ego:lead，400/400 完整 |
| 独立 SAT | 400 对，305 帧接触；gap/depth 最大误差 1.78e-15 m |
| 原生 callback | 614 条，ego 307 + lead 307；307 个事件帧，source 内序号连续、不重复 |
| 正式帧来源异常 | 0；dropped / overflow 均 0 |
| 终态迟到 | 两条 seq308，eventFrame=1000847981，均在正式帧范围外，完整保留于 incidents |
| 输入与控制 | 400/400 候选输入不含 GT；400/400 F+1 原生控制回读匹配 |
| 评价 | failed；geometryComplete=true，complete=false；保留 safety-evidence-incomplete、late=2 |
| 清理 | confirmed，errors=[] |
| 独立复核错误 | 0 |

最早几何接触帧 `1000847671`，投影间隙 -0.021842921 m；最早 callback 事件帧 `1000847672`。几何与事件接触帧集合不同，评价保留双路不一致，没有将有效正接触清零。collision-zero 为 actual=614、passed=false、observationComplete=false；614 是来源事件下界，不表示 614 次独立物理事故。event-only drain 如实不完整，最新双路规则不要求虚构 drain watermark。

固定 seed=29001，Python / NumPy 实际应用回执与同步 0.05 秒记录齐全。每帧 raw OBB、来源观测和 callback 均匹配冻结来源的原生 actor / sensor 绑定。候选只收到 constraints、ego_state、route_waypoints、target_speed。

两条 terminal late 是末帧之外的真实回调，不能替代正式帧内 late/drop/duplicate 注入验收；本报告不将该项记为完成。覆盖仅冻结两车的 400 个离散快照，不扩展为未登记静态地图或帧间扫掠的完整安全保证。全部验收通过前 `productionAccepted=false`。
