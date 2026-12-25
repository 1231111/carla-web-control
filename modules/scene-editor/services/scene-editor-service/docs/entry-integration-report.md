# 场景编辑入口接线复验

已修复用户截图对应的旧页面入口。主平台当前 `/scenario-editor` 实际进入独立服务 `http://127.0.0.1:8010/compose`，不再静默显示旧 Workstation。此次只验入口、显示与读回，`productionAccepted=false`，不代表完整场景制作到 CARLA 的终态已交付。

## 根因与改动

修复前 live 5173 的 Vite 环境没有 `VITE_SCENE_EDITOR_URL`，8010/5174 未监听。主路由无配置直接挂旧 Workstation；独立模块根路径本身还在旧 CanvasEditor，新 SceneComposer 只在 `/compose`。新版没有读取场景库传入的 scenarioId。因此模块内部测试通过不能证明主平台菜单已交付，这条入口验收此前遗漏。

主站只改入口：地址校验集中在 sceneEditorEntry.ts；独立地址的根路径定位 `/compose` 并保留查询/锚点；缺配置、错误协议、凭据或旧页面路径不进入旧页。旧 `/scenario-editor/legacy` 保留原组件。模块根路径进入新版，旧画布明确置于 `/canvas-legacy`，未知路由明确不存在。SceneComposer 严格解析 scenarioId/versionId 后调用已有加载链，不改保存语义。

真实旧场景读回还暴露标题使用新建默认名的问题，已仅在显示层改为读取旧档案/原生档案的真实名称；缺名明确待补，不向历史文档补造字段。旧档案仍需显式解析、绑定资产后另存，不能把旧示意城镇当成真实模型。

## 实际部署

- 模块使用自身 `.venv` 和锁依赖安装，独立启动 `app.site:app`，监听已有注册端口 127.0.0.1:8010，向原 8000 读场景。
- 主站本机 `.env.local` 配置独立地址，文件被忽略；远程交付的是 `.env.example` 与部署说明。Vite 已读取配置，实际浏览器跳转通过。
- roadgen 原 Temp 目录缺 XSD，初次回归如实失败；通过既有锁定安装器安装至源码外的持久版本目录，逐文件长度/SHA 核验，随后 API 全量通过。没有为通过修改校验、时限或采样。
- CARLA、8000/8001 未因本次 UI 修复重启，不写现场场景/资产/任务。现有 CARLA 验证脚本修改和现场 platform_state.json 不纳入本次提交。

## 验证证据

| 范围 | 结果 | 原始证据 |
|---|---|---|
| 模块 Web 全量 | 210 passed，0 skipped | [日志](evidence/entry-integration/module-web-test.txt) |
| 模块类型检查/构建 | passed | [类型](evidence/entry-integration/module-web-typecheck.txt)、[构建](evidence/entry-integration/module-web-build.txt) |
| 模块 API/工具全量 | 256 passed，0 skipped | [最终日志](evidence/entry-integration/api-final.txt)；[缺 XSD 的首轮失败](evidence/entry-integration/api-full.txt)保留 |
| 主站跳转定向 | 5 passed | scene-editor-redirect.test.ts；最终全量包含原样用例 |
| 主站全量 | 1150 passed、3 个既有失败、0 skipped | [最终日志](evidence/entry-integration/platform-web-final.txt) |
| 主站类型检查/生产构建 | passed，保留原包大小/背景提示 | [构建日志](evidence/entry-integration/platform-build-final.txt)；首次标准 npm build 也通过，最终构建输出位于仓库外 |
| 实际浏览器入口/深链/布局 | passed，0 pageerror | [结果](evidence/entry-integration/browser-results.json) |
| 未配置独立地址 | 中文提示，未渲染旧 Workstation | [结果](evidence/entry-integration/no-config-browser.json)、[截图](evidence/entry-integration/no-config-1920.png) |

主站首轮曾有 6 失败，其中原 router 两项与 provenance 一项保持既有判据；另三项 layout 失败定向原样 14/14 通过、最终全量不再出现。未证明其根因，不改断言、时限或相关代码。[首轮日志](evidence/entry-integration/platform-web-full.txt)与[独立审计](evidence/entry-integration/platform-layout-audit.json)均保留。标题的首次真实浏览器失败也保留，修正后重跑原链通过。

浏览器实际验证：主站菜单地址→独立新版；当前平台已有 `City Intersection Cruise` 按编号 GET 200 并显示原名称/旧档案只读；重复参数拒绝；模块根路径进入新版；1280 宽度 scrollWidth=1280，无整页横向溢出。未向平台写入任何场景。

截图：[新建页](evidence/entry-integration/editor-new-1920.png)、[居中环境设置](evidence/entry-integration/editor-settings-1920.png)、[已有档案](evidence/entry-integration/editor-existing-1920.png)、[1280 布局](evidence/entry-integration/editor-new-1280.png)。均来自本机实际服务，不是示意重绘。

## 未验与回退

本机 8010 没有可信身份代理注入，资产接口按既有规则返回 401，未以匿名管理员绕过；现场资产登记/场景写入未验。当前道路目录为空，新建页如实为空网格，不生成演示建筑或替代车辆。旧档案需明确资产/道路解析，CARLA 地图几何、完整行为执行、任务联动、esmini/ScenarioRunner 与集群指标仍按此前缺口登记。入口修复不等于这些能力完成。

回退 UI 代码可还原本次列明文件；部署停止独立服务，恢复备份的主站地址配置并重载主站前端即可。显式旧 `/scenario-editor/legacy` 可用于核对旧页面。此过程不迁移或回写唯一场景/资产库。
