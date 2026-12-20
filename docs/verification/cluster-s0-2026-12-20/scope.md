# 方案 A 集群阶段 0 · 浏览器兼容复验

基线为 `85bf3629f80dbc42780454a14dd22c2da351a23d`。2026-12-20 用户确认保留现行界面，按[12 月 18 日提案](../cluster-s0/report.md)同步总规格和脚本，逐条核对历史地址，保留功能断言及原时限。版本 V1.2.54。已有运行状态变更 `backend/data/platform_state.json` 排除在本轮外。按提交归档建立隔离副本，保留原始录制和旧报告。

| 责任 | 路径与范围 |
|---|---|
| 导航和业务 | `apps/sim-workstation/scripts/verify-navigation.cjs`、`apps/sim-workstation/scripts/verify-tender-platform.cjs`。核对默认与展开状态、旧书签、合并页、两档布局、业务读写、离线回放、卸载和控制隔离 |
| Vue 点云 | `apps/sim-workstation/src/modules/live-engine/renderer/verify-component.cjs`。解析本机测试工具，核对错车清空、原因、恢复和释放 |
| V1.2.55 追加登记 | 用户确认修复实际复现的 JSON 报告被当作失败信封。仅在 `apps/sim-workstation/src/api.ts` 识别附件类型，在 `apps/sim-workstation/src/api-error.test.ts` 区分成功附件、失败信封和 HTTP 错误。招标脚本验证 JSON 与 PDF 文件内容。风险为错误体误下载，保留非成功状态优先与原时限 |
| React 连接与监控 | `frontend/scripts/verify-{connection-preservation,driving-detection,driving-hud,sensor-completion,sensor-telemetry}.cjs`。核对 RPC 探测、纵向量、同帧检测、六卡与清源 |
| React 点云 | `frontend/scripts/verify-{research-suv,lidar-overlay,pointcloud-presentation}.cjs`。单独执行原有别名。核对模型、设置、实测与真值分项。仅 `frontend/src/modules/simulation/lidar/LidarViewport.jsx` 同步滑块初值，沿用两端渲染器及 12 月 6 日记录的 2.0 |
| 追踪 | `PRODUCT_SPEC.md`、`docs/{progress,assumptions,requirements-matrix}.md`、本目录 `scope.md`、`report.md`、`evidence.json`、`rollback.md`。逐文件基线与复验摘要见[证据索引](evidence.json) |

不改服务、依赖、接口、模型、持久化或动力学判据，不切换写者，不操作现场。历史记录如缺少当前必需的版本证明，原件与隔离夹具分列。复验范围含两端前端单测、构建、离线浏览器、后端及可用的本机工具链。保留失败、缺环境及未执行项。回退按[回退说明](rollback.md)执行。

收尾记录截至 V1.2.55。前端 14 个文件逐项列于[证据索引](evidence.json)的 `files`。按原登记，门禁未通过时阻止进入阶段 1。用户随后单独允许先拆第一批归档代码，后续范围另记。该决定不改变[阶段 0 未通过的结论](report.md)和上线门禁。
