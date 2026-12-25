# resource-library 部署入口

本模块共用现有平台 Vue 宿主和平台 API；本次重构没有新增服务、端口或独立资产库。

在仓库根目录执行：

- 检查模块所有权：`node apps/sim-workstation/src/modules/resource-library/deploy/entry.mjs check`
- 验证模块行为：`node apps/sim-workstation/src/modules/resource-library/tests/run.mjs`
- 类型检查：`node apps/sim-workstation/src/modules/resource-library/deploy/entry.mjs typecheck`
- 构建可审核的宿主制品：`node apps/sim-workstation/src/modules/resource-library/deploy/entry.mjs build --outDir .module-builds/resource-library-review`

构建输出必须是宿主 `.module-builds/` 内尚不存在的目录，保留现场 `dist`。发布继续使用原平台宿主部署入口与认证配置；本入口不自动切换现场进程。
