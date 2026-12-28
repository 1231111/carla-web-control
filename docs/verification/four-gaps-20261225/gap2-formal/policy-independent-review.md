# 缺口二正式事件交付故障独立复核

只读核对 7 个正式 Run 的 API、本地封存及不可变评价 revision；独立重算 raw OBB 的 15 轴 SAT，未调用生产几何函数。仅新增派生报告；[结构化明细](policy-independent-review.json)。

| 工况 | Run ID | 帧 | 接受事件 / 几何接触帧 | eventPathClean | 判卷 | 审计错误 |
|---|---|---|---|---|---|---|
| policy-baseline | `2b975da2-7e69-4f82-960e-d92cce4a5703` | 180 | 174 / 85 | True | failed | 0 |
| policy-drop | `ff174d62-13c6-4931-a127-bfb149b0ab9f` | 180 | 173 / 85 | False | failed | 0 |
| policy-duplicate-conflict | `bf513c8d-e40d-41f2-8cbc-33b07535184f` | 180 | 174 / 85 | False | failed | 0 |
| policy-duplicate-same | `58b47ca5-9323-4d34-a42a-9b230b360543` | 180 | 174 / 85 | True | failed | 0 |
| policy-late-beyond | `da71cb6c-acbd-4e78-9306-d6d1866a6dc2` | 180 | 174 / 85 | False | failed | 0 |
| policy-late-within | `514f0355-5911-4bb6-9d1c-f90fa0072f78` | 180 | 174 / 85 | True | failed | 0 |
| policy-zero | `26897ada-c2cd-4944-93cc-f89f4aeeed1e` | 80 | 0 / 0 | True | passed | 0 |

全部 frozen / 帧封存 / 同 Run 回放 / 评价 revision 摘要一致；帧号 +1、0.05 秒连续。强制 frameReceipt 只有 `geometry:ego:lead`，receivedCount=1，collision callback 不在同步分母；两个原生来源绑定、事件及诊断仍保留。候选只接收冻结勾选入参，无 GT；全部 F+1 原生控制回读匹配。

同 180 帧无故障基线 `2b975da2-7e69-4f82-960e-d92cce4a5703` 与 5 个故障 Run：仅移除 frozen 顶层 runId、taskId、observationFault 后，其他冻结条件规范字节完全相同。条件摘要 `8f934b0df8b7f5fbe2908804278bdc855c975ca09f376c7f2dde4615078ef8d8`。按相对帧核对 ego / lead 原始 OBB 中心、轴、尺寸、主车真值和控制值均精确相同，摘要 `b843659ba9cef3afa0e0386d40c46321dd0ff249b1aa2e5ff005cf4dfe5e413f`。去除 spawn ID 和绝对帧时钟后，176 条原生 payload（含终态诊断）的来源、序号、相对帧、角色及 impulse 也完全相同；故障注入没有改变本组物理几何或控制。

冻结 graceFrames=2。late-within 的实际延迟 1 帧，正事件接收且 eventPathClean=true；其不足只来自真实几何与事件接触帧集合不同。late-beyond 的实际延迟 4 帧，正事件仍失败，并保留 graceExceeded=1、eventPathClean=false。原生内容与 rawEvent 相同，payloadSha256 独立计算正确，外层接收帧与 metadata 接收帧相同。

相同重复与基线均接受 174 个正式事件，判卷和安全字段（除诊断计数）相同，事件通道均 clean；duplicate / identicalDuplicates 留痕。冲突重复保留原始 native payload，变异副本标明 channel-conflict，不晋升为原生观察，conflictingDuplicates=1，证据不足并保持碰撞失败。

drop 仅丢一个真实 collision:ego:1 交付，诊断原文和摘要保留，accepted 比基线少 1（173）；该载荷未计为正事件。丢失事件所在帧 raw OBB 实际分离，signedGap=0.0029538679 m，该帧仍有 lead 来源真实事件；其他帧有 85 帧几何接触，因此整个正式 Run 正确 failed，同时 missing / loss 证据不足。不能把该 Run 当作“整段无任何独立正证据时 inconclusive”的正式负例；这一分支当前仍只有软件回归证明。

policy-zero 是独立 80 帧新合同零碰撞 Run，0 事件、0 几何接触、全部回执完整，判 passed；它不参与 180 帧故障对照。所有结论只覆盖冻结参与者离散 OBB 快照，不推及未登记静态几何或帧间扫掠。

`productionAccepted=false`。本代理未修改源码、世界、服务、算法或既有证据。
