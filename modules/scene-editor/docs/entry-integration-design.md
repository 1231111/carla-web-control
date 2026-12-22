# 场景编辑入口与独立部署接线修复

用户截图显示旧工作站，不能作为独立场景编辑器交付。2026-12-22 实证：5173 正在运行，8010/5174 未监听；主站 `/scenario-editor` 无配置时挂载旧 Workstation；模块根路径仍是旧 CanvasEditor，新编排页只在 `/compose`；新版未消费场景库传入的 scenarioId。修复入口，保留单一独立模块，不美化旧页掩盖接线缺失。

## 决策与范围

- 主站 `/scenario-editor` 只负责定位独立模块和明确错误，未配置或无效配置不再静默使用旧工作站。`/scenario-editor/legacy` 保留原组件和历史兼容行为。
- `VITE_SCENE_EDITOR_URL` 仍是唯一主站部署地址配置。配置源地址时选择模块 `/compose`，保留 query/hash/重复查询参数；仅接受无凭据 HTTP(S) 地址，禁止配置旧主站路由造成循环。
- 模块根入口进入新版 `/compose`；旧 CanvasEditor 显式放在 `/canvas-legacy`。新版使用现有加载/独立读回链消费 scenarioId/versionId；错误显示原因，不猜场景、地图或资产。
- 8010 继续作为模块既有端口。复用模块独立锁依赖和启动脚本启服；不重启 CARLA、8000 或 8001，不修改现场世界、任务、资产或运行状态。主站本机配置只保存地址，不添加身份旁路。

## 预登记

主站仅允许：`apps/sim-workstation/src/router.ts`、`src/app/views/SceneEditorEntry.vue`、`src/app/scene-editor-redirect.test.ts`、`.env.example`；根 `.gitignore` 仅排除本机配置。模块允许：`web/src/main.ts`、`SceneComposer.vue`、新入口解析 helper/test、必要组件测试、`api/app/site.py`、`api/test_site.py`、README/本报告与证据、全局 progress/requirements-matrix。实际依赖补登记先说明再实施。模块本机 venv、配置、日志和产物不入 Git。

另有未提交的 CARLA 验证脚本修正与现场 platform_state.json，均与本次入口无关，保留且不纳入提交。

## 验证

主站跳转契约测试和构建；模块全量 Web/API、类型与构建；实际主站入口打开新版画布、指定场景深链接加载/失败、无配置明确错误、legacy 单独可达。浏览器可见内容不得再出现驾驶/LiDAR 旧工作站壳层；资产/道路为空要如实显示。恢复旧配置/独立服务停止即可回退部署，历史数据不回写。productionAccepted=false。

补登记：主站新 src/app/sceneEditorEntry.ts 为跳转地址校验的唯一实现，SceneEditorEntry.vue 只显示部署错误；PRODUCT_SPEC.md 同步独立入口约束。模块未知路由中文404作为新的模块组件登记。只改接线和必要契约断言，旧工作站布局/业务不变。
