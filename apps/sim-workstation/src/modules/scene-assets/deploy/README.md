# 场景与资产中心部署边界

本模块由现有 Vue 平台宿主提供页面，通过管理服务的只读目录和精确引用 API 读取原所有者档案，不新增进程、写存储或全局业务 API 注册。原场景和资源 CRUD 位于宿主管理子路由；正式资格仍由原预检、冻结和运行门禁决定。

从仓库根执行：

- 模块归属检查：`node apps/sim-workstation/src/modules/scene-assets/deploy/entry.mjs check`
- 软件验证：`node apps/sim-workstation/src/modules/scene-assets/tests/run.mjs --maxWorkers=1`
- 宿主类型检查：`node apps/sim-workstation/src/modules/scene-assets/deploy/entry.mjs typecheck`
- 隔离构建：`node apps/sim-workstation/src/modules/scene-assets/deploy/entry.mjs build --outDir .module-builds/scene-assets-review`

构建目录必须尚不存在。此入口不覆盖现场 `dist`，不启动服务，不发布部署。
