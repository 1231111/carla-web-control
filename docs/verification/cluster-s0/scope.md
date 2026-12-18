# 集群阶段 0 与独立修复预登记

2026-12-18 16:15 +08:00。主分支 HEAD、origin/master 和实时远端 master 均为 `91ac9eff76fa04d70524cb4a0fcd11f083a81918`，无已跟踪改动。既有未跟踪文件为 [冻结设计](../../technical-design/cluster-91ac9ef/README.md)目录内六件，保留原评审时点。用户选择 A，并在基线失败后明确“批准独立修复，门禁通过后继续方案 A”。阶段 0 本身零行为变更。以下独立修复在阶段 1 之前单列，不能携带其他改动。

| 文件 | 操作与责任 | 操作前 SHA-256 |
|---|---|---|
| PRODUCT_SPEC.md | 先登记 V1.2.51，补 §43 渲染约束 | DFBE76929C01499896AE345AA36A466E780B0CF033E72B803B7D16C3C2811AC2 |
| frontend/src/modules/simulation/lidar/WorldOverlay.js | 旧版真值轮廓材质 | CF4C8C470494FA0C08D7336BA6A32EBC5BD5CF9401A580CAC35E0FCC8E12D75C |
| apps/sim-workstation/src/modules/live-engine/renderer/WorldOverlay.js | 同源文件，必须逐字节一致 | CF4C8C470494FA0C08D7336BA6A32EBC5BD5CF9401A580CAC35E0FCC8E12D75C |
| docs/progress.md | 独立修复结果及门禁记录 | 99EE8C366B5148360766CB72297387D9D6C9F7EFC8FA4BE17D42663D19BE5A66 |
| docs/verification/cluster-s0/scope.md | 新增，范围与审批 | 无 |
| docs/verification/cluster-s0/rollback.md | 新增，隔离演练 | 无 |
| docs/verification/cluster-s0/evidence.json | 新增，原始日志索引及摘要 | 无 |
| docs/verification/cluster-s0/report.md | 新增，门禁分项与待决问题 | 无 |

- 旧版 worldOverlay.test.mjs:103–135 的半透明约束与 WorldOverlay.js:215 行人特例冲突，历史记录见 docs/progress.md:1498,1634。按 provenance.test.ts:7–13 的同源约束，在两份渲染器取消行人线框额外增亮，沿用通用真值框材质透明度。颜色、点阵、角点、人体线框、真值来源和不写深度保持不变。风险是行人外框略淡，复核两端原测试、渲染与资源释放。
- 无接口、存储、状态机、依赖、运行参数或断言变更。全量验证按 migration.md §3.1 执行，原失败分批保留。首轮同时发现管理端示例首帧超时和浏览器用例异常，只调查并报告，不包含在本授权。
- 在独立副本用基线原文件对两份渲染器整体回退，检验两端 SHA-256 和基线失败复现，再恢复候选并校验。文档演练单独留证。工作区不执行覆盖式回滚，原始数据不变。
- 未经登记不得改第三处生产文件。门禁未通过不得切换到阶段 1。productionAccepted=false。

## 独立追加 02 · §23 二进制兼容客户端

2026-12-18 16:21 +08:00，用户答复“批准独立恢复兼容客户端和对应测试，原样跑 120 帧”。此项在 01 单独回归后追加，与阶段 1 分离。先改总规格 V1.2.52。以下为增量白名单，佐证仍写本目录，结果入原登记的进展文件。

| 文件 | 操作前 SHA-256 | 操作 |
|---|---|---|
| PRODUCT_SPEC.md | 5DBEAF7543C5C0024C955E6B7D9CEB60FE307A7465BE8F3156FCD4BCEF757261 | 补 §23 兼容边界 |
| apps/sim-workstation/src/modules/simulation/runtime/lidarBinary.ts | 1BCC057E332B596E10B58B04D8E082941A6245B9764D1CF4ACE240743804A81F | 恢复同源 WS 客户端与显式消费 ACK，限制连接、重试和资源生命周期 |
| apps/sim-workstation/src/modules/simulation/runtime/lidarBinary.test.ts | 0E4C96579D41F04024CDDCF67887A7D44D4513B072D5BDDC799087C6A5F39BF6 | 保留本版解码器测试及名称，恢复原传输用例，补有界失败验证 |

7c7821b 移除 LidarBinaryClient，保留解码器、服务端与视口。以其父提交 cdff5400b99c651f3cf1fda2e73e4ef86897390c 为恢复参考。无工作站接线、接口格式、服务端超时、采样和依赖改动。防止断线无界重连和旧回调释放新资源。按两文件一起回退到 91ac9ef，在隔离副本复验旧失败与恢复。原 apps/sim-workstation/scripts/verify-lidar-binary.cjs 只读摘要 5B0A8A05E76B4322AD3FA30BDE374E4605AF51E10D5B440775D1A1B395ECB7B0，保持 120 帧、每帧 126842 点、250000 点扩容和原时限。独立回归后原样全量。此授权不含页面、导航或其他用例更改。

## 独立追加 03 · §71 退役 Demo 契约

2026-12-18 16:28 +08:00。02 原脚本经过回切、恢复仍因读取已退役的 view.points 失败，保留原始日志。用户授权“批准只同步退役 Demo 的契约，其余判据不变”。React 历史浏览器 9 个失败入口“先提交逐项兼容性方案和证据，不改这些脚本或业务”。方案写入本阶段报告。除下表外不再扩大范围。

| 文件 | 操作前 SHA-256 | 操作 |
|---|---|---|
| PRODUCT_SPEC.md | 8FC6E9ED94467F95E9522836ED23E93123A4FEDFE49680DC249AA4DFD3D33572 | V1.2.53 明确 §71 对 §23 的替代 |
| apps/sim-workstation/scripts/verify-lidar-binary.cjs | 5B0A8A05E76B4322AD3FA30BDE374E4605AF51E10D5B440775D1A1B395ECB7B0 | 只将退役的 4000 个 Demo 点检查替换为首帧前及清源后零点、逐帧无其他点云混入。其余断言、数据、节拍、背压、扩容、等待时限和服务端不改 |

核原脚本与新脚本差异，实际回切验证原失败，恢复后跑全批。风险为混淆预分配容量、点数、场景图及实际绘制范围，按 drawRange 并遍历场景复核。禁止为通过而给运行视口补演示点。
