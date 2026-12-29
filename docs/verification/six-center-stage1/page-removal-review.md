# 废弃页面删除：独立质量与影响审查

用户最新“把废弃的页面直接删除掉”覆盖此前旧页面和旧 URL 的兼容保留计划。本审查使用最终工作树静态读取与下列独立测试；没有修改业务页面、启动器业务、既有断言或用户数据，没有创建提交、启动服务、连接 CARLA 或制作页面截图。

## 最终门禁

以 `20006271c9ba52e6a44b27418afe8ee9af5518c3` 为基线，最后一次实际执行：

```powershell
.venv312/Scripts/python.exe tools/check_center_boundaries.py --json
```

结果：**79 个新改源码文件通过，15 个 deletedSources，errors=[]，outsideStage1Scope=[]**。完整清单为 [quality-gate.json](quality-gate.json)，删除专用同份快照为 [quality-delete-gate.json](quality-delete-gate.json)。范围明确包含启动器 `start_all.bat`、`deploy/windows/{platform_services.py,test_platform_services.py,test_start_all.py}` 及 `dashboard/views/{BenchTaskComposer.vue,bench-task-composer.css,benchTaskRoute.test.ts}`。工具 scope 已冻结，没有放宽私有导入或 800/80。

Python/TS/Vue/CSS 检查规则延续前阶段；BAT 仅实施 800 物理行长度检查，不冒称通过 Python/TS AST 语法或函数分析，启动器行为由其专门测试另行验证。此次 `start_all.bat` 的启动 URL/帮助文字修改不涉及子程序控制逻辑。不是全仓长度或全仓 lint 通过。

删除检查新增：读取 Git 删除路径，扫描主平台和独立编辑器全部存活 src 的 import/export、import type、字面量 dynamic import/require，拒绝已删文件悬空引用；普通 `/api/v1/scenarios` HTTP 字符串不属于页面依赖。受影响模块必须有非空 testDiscovery 及实际存活测试；businessDirectories 不得仅剩空目录。

## 独立测试命令与实际结果

仓库 `tools` 目录：

```powershell
..\.venv312\Scripts\python.exe -m unittest test_check_center_boundaries -v
```

**17/17 通过**。负例包含两前端源码根删除依赖、别名导入、HTTP 字符串不误判、空测试发现、空业务目录、私有边界、语法、调试语句及 800/80 边界。

工作目录 `apps/sim-workstation`：

```powershell
node node_modules/vitest/vitest.mjs run src/modules/resource-library/views/vehicle-physics-detail.test.ts src/modules/scene-assets/views/management-integration.test.ts src/modules/dashboard/views/benchTaskRoute.test.ts --maxWorkers=1
```

**3 文件、6/6 通过**：车辆物理详情 3 项、真实子表单成功刷新目录及写中锁 2 项、真实运行控制链接及关闭 1 项。此结果不与主任务重叠测试相加为独立总数。

## 删除与保留边界

- 删除旧场景/资源整页、旧单车/实时控制整页、旧工作站及转发 shim；独立编辑器删除 CanvasEditor、LegacyEditor 及其旧入口 helper/test。15 个删除项包括已经迁移或替换的测试文件，不表示删除 15 个业务页面。
- 最终路由没有旧场景、资源、车辆、传感器、环境、实时/控制/旧工作站、旧编辑器兼容路由，也没有旧管理子路由或动态导入已删页面。无对应路由时进入现有 not-found 合同，不用隐藏重定向保留旧页面。
- 原场景/资源 API、contracts、store、物理/动力学详情、当前运行控制和独立编辑器共享模型组件仍保留；没有把 `/api/v1/scenarios` 等后端 API 当作旧页面删除。
- 场景与资源管理的项目、编码、状态、引用、创建/导入、版本编辑、导出和删除反馈迁到 scene-assets 详情/登记组件。原生捕获场景不进入草稿编辑器，归档场景无测试配置动作，车辆物理档案保持只读。
- live-runtime 20 项交互迁宿主测试，避免从其他业务模块新增私有导入。车辆物理断言独立到 owner 同目录组件测试，仍核验乱序轮位、0/关闭/缺测、历史不可改写、参考原点/胎温/摘要及未知格式。
- scenarios、live-engine、workstation 模块移除空 views 目录声明，存活测试与 live-runtime 的 hostIntegration 可被发现。

## 链接及异步问题复核

全局 RecordPicker 经 sectionDestination 将场景搜索结果直接带 source/select 进入当前中心。服务说明、编辑器返回入口、嵌入算法页及需求证据按钮均已切到当前目的地；需求原始 pagePath 可保留为历史事实，按钮经过 pageDestination 映射。没有改写历史证据来伪造新入口。

已发现并落实修正：

1. 父目录在子表单 saved 事件时仍处于 busy，刷新被跳过；父回调现在等待下一更新周期，真实子组件集成测试锁定新建/编辑后 catalog 恰有再次读取、弹层关闭，写入中不能关闭或切路由。
2. 历史车辆物理引用曾混入当前配置；现按精确历史版本派生物理记录，不以当前版回退，保留身份/版本 key。对应新增断言拒绝 current-only 内容混入 historical-only 详情。
3. BenchTaskComposer 曾残留 `/closed-loop` 死链；现为 `/?panel=control`，真实挂载测试验证 href、点击后路由及弹窗关闭。原样 scoped 样式提到 CSS，使本轮改动文件低于 800 行。
4. live-runtime 测试曾新增 Dashboard 私有边及 347 行 suite 回调；现迁宿主、拆为顶层用例，未豁免门禁或削弱断言。
5. 旧工作站 shim 悬空导出、空 views 清单以及启动器旧 URL 均已纳入删除检查或专门特征验证。

## 可见差异与无法核验

新目录使用来源/类型和当前页名称/编号搜索。旧场景整页的项目/状态服务端筛选，以及旧资源按能力文本搜索，并非目前目录的同等筛选入口；项目/状态仍可在详情读取和编辑。应作为重做后的可见差异披露，不能宣称所有旧筛选交互完全等价保留。

普通 operator 真实登录、新服务接口现场加载、独立编辑器现场 SSO、多分辨率截图和同种子 CARLA Run 对照仍没有本轮通过证据。既有后端基线 148 项中的 1 项失败仍独立保留，未删除/跳过。软件、静态门禁和 jsdom 测试不代替这些验收；本审查不授予生产接受，也不建议据此提交或进入阶段二。
