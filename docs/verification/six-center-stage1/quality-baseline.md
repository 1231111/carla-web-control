# 阶段 1 独立质量门禁与基线

基线提交：`20006271c9ba52e6a44b27418afe8ee9af5518c3`。本报告不证明已登录页面、生产数据、真实服务集成或 CARLA Run 通过。验证未启动应用服务或 CARLA；后端选择纯逻辑和进程内 ASGI 测试，所有持久目录指向临时目录，禁止外部进程及应用网络连接。

## 可运行门禁

在仓库根目录执行：

```powershell
.venv312/Scripts/python.exe tools/check_center_boundaries.py --json
.venv312/Scripts/python.exe -m unittest discover -s tools -p test_check_center_boundaries.py -v
.venv312/Scripts/python.exe tools/verify_module_boundaries.py
```

前端类型检查：

```powershell
cd apps/sim-workstation
node node_modules/vue-tsc/bin/vue-tsc.js --noEmit
```

`check_center_boundaries.py` 根据 `git diff <base>`（含暂存及未暂存变化）和未跟踪文件选取源码，再与脚本中明确的阶段 1 paths 相交。JSON 同时列出 `checked` 和 `outsideStage1Scope`，后者不代表通过。可用 `--base` 指定对比提交、`--paths` 显式检查已知阶段文件；显式超出 scope 会失败，不接受任意豁免。

检查内容：

- 每个所选文件物理行数不超过 800；Python 函数及 TS 方法、箭头函数、回调体不超过 80 行，装饰器计入 Python 函数。作用于新改文件全文，不只统计新增行。
- Python AST、TypeScript AST 语法诊断；Vue SFC 和模板编译解析；CSS 使用现有 PostCSS 解析。禁止 `debugger`、`breakpoint()` 和 JS `console` 访问。
- 前端新跨模块 import、export、动态 import、require、import type 表达式，只允许目标 `api/index` 或 `contracts/index`；支持相对路径和现有 `@/` 别名。非字面量动态模块路径拒绝。宿主路由组合业务页面是明确边界，不能将此例外用于新中心内部。
- Python 新跨平台业务模块导入只允许 `api`/`contracts`。原有独立脚本继续检查整个仓库既有后端模块边界。
- 对改动旧文件，原提交中相同导入保留为兼容欠债；新增重复边也会被拒绝。该机制不把历史私有依赖当作本轮已修复。

这是真实语法和静态规则检查，不是清单存在性检查；但不替代完整类型检查。没有添加 ESLint 或其他依赖；没有宣称检查所有 unused/风格问题。现有 `module.mjs check` 仍只验证清单和路径，不作为 lint 证据。

13 项门禁测试实际通过，覆盖 Python/TS/Vue/CSS 错误、私有导入多种形式、非字面量动态导入、历史导入欠债、重复新边、800/801 文件边界、80/81 函数边界及调试语句。最后一次 scoped gate 检查 47 个源码文件，`outsideStage1Scope=[]`、`errors=[]`，结果保存在 `quality-gate.json`。后续若再次改源码须复跑。

## 实际基线

| 检查 | 结果 | 范围 |
| --- | --- | --- |
| 管理端现有导航、场景、资源库 Vitest | 58 通过 / 0 失败 | `src/app/router.test.ts src/modules/scenarios src/modules/resource-library`；运行于导航改动前 |
| 独立编辑器 authoring/资产 Vitest | 139 通过 / 0 失败 | 下列 7 个既有文件，不连接编辑器后端 |
| 后端场景、资源、authoring 隔离基线 | 148 执行：147 通过、1 失败、0 错误、0 跳过 | `run_baseline.py` 中明确列出的模块和测试类 |
| 现有后端模块边界检查 | 通过 | `tools/verify_module_boundaries.py` |
| 管理端 `vue-tsc --noEmit` | 通过一次 | 并行实现过程中的工作树；交付前需复核最终树 |

管理端命令（工作目录 `apps/sim-workstation`）：

```powershell
node node_modules/vitest/vitest.mjs run src/app/router.test.ts src/modules/scenarios src/modules/resource-library --reporter=json --outputFile=C:/Users/abc/AppData/Local/Temp/aistar-stage1-frontend-baseline.json
```

编辑器命令（工作目录 `modules/scene-editor/services/scene-editor-service/web`）：

```powershell
node node_modules/vitest/vitest.mjs run src/authoringWriteState.test.ts src/authoringTransactions.test.ts src/assetTypes.test.ts src/assetQualityComponent.test.ts src/assetQuality.test.ts src/assetFrameDeclaration.test.ts src/assetFrame.test.ts --reporter=json --outputFile=C:/Users/abc/AppData/Local/Temp/aistar-stage1-editor-baseline.json
```

后端命令（仓库根目录）：

```powershell
.venv312/Scripts/python.exe docs/verification/six-center-stage1/run_baseline.py
```

`.venv` 和 `.venv312` 没有 pytest；本轮没有安装依赖或改测试断言。使用现有标准库 unittest 执行既有测试；不加载会启动 uvicorn 的 HTTP 测试类。Windows asyncio 使用的 CPython 内部唤醒 socketpair 被单独允许，仅在其同步构造调用期间恢复 socket 方法；应用 connect/bind、外部子进程仍被阻止。

随后主任务提供既有隔离完整环境 `C:/Users/abc/AppData/Local/Temp/aw-hil-memory-test-env/Scripts/python.exe`（pytest 8.4.2 / httpx 0.28.1），新增契约测试可使用该环境，无须安装依赖。本质量分支没有将缺依赖的首次调用记作通过。用该环境独立复核 `tasks/tests/test_modeling_candidate_boundary.py` 和 `resource_library/tests/test_dynamics_report_boundary.py`，结果 **8 passed**（1 个既有 FastAPI telemetry deprecation warning）。新的 catalog 测试最终结果由对应实现负责人取证。

初次隔离 runner 误挡该内部 socketpair，产生 40 个环境错误，且导入宿主的目录锁阻止临时清理。修正测试 harness 后重新完整执行上述 148 项，错误为 0；此修正没有放宽业务断言。runner 结束时关闭其导入宿主的算法目录锁，再清理临时目录。

既有失败：`AuthoringContractTests.test_script_projection_cannot_silently_bypass_native_event_admission`，位于 `modules/platform/services/platform-api/modules/platform/modules/scenarios/tests/test_authoring_contract.py:64`。断言要求错误包含 `script_runtime_unverified`，实际错误为 `authoring_support：正式制作运行需要权威OpenDRIVE原件`。`authoring_execution._support()` 对已声明剧本模板继续执行 OpenDRIVE 前置检查；该测试构造的是 carla-map。相关测试与实现相对基线没有差异。本轮保留失败，不改断言、不跳过。

## 后续授权：删除废弃页面的门禁补强

用户随后要求直接删除废弃页面，覆盖此前兼容页面/旧 URL 的保留计划。上文 49 文件及 13 项是删除前阶段的历史检查结果，不代表删除后的最终验收。

质量工具增加 `deletedSources` 清单：读取基线之后 Git 删除的源码；TypeScript AST 检索主平台及独立编辑器所有存活源码的静态 import/export、import type、字面量 dynamic import/require，拒绝仍指向已删源码的引用。此扫描不把 `/api/v1/scenarios` 等普通 HTTP 字符串当作页面依赖。受改动/删除影响的主平台模块，其 `testDiscovery.include` 必须非空，且本地或声明的 hostIntegration 必须存在真实存活测试；声明的 businessDirectories 不得仅剩 Git 无法保存的空目录。

补强后自身测试 **17/17** 实跑通过；未放宽私有导入、800/80 或语法检查。新增 `resource-library/views/vehicle-physics-detail.test.ts` 独立组件测试 **3/3** 通过，承接旧整页测试中的四轮位置、0/关闭/缺测、历史配置不修改当前资源、参考重心与胎温、摘要、缺失/未知格式和原 JSON fallback 断言。它不替代新中心资源 CRUD 交互覆盖。

删除后的最终路径清单、全局导航检索及新中心管理流程回归结果，以后续删除复核报告和最终 gate JSON 为准。质量分支不删除业务源码、不修改原页面测试断言，仅新增上述独立测试与门禁负例。

## 限制与待复核

现有 `AdminHeader.vue` 等宿主保留的跨业务私有 store/component 导入仍是兼容欠债；新 `scene-assets` 不可依赖这些私有实现。没有全库 800/80 重构，也没有宣称全仓 lint 通过。

并行集成中另一次前端组合测试为 34 项：28 通过、6 失败，涉及旧 Header/Sidebar/面包屑/布局断言及搜索焦点；已交实现负责人处理。它们不是上述基线失败，也不能在最终交付前忽略。最终集成验证、普通用户真实登录、新路由页面和服务端加载仍由主任务另行取证。

最终集成补录：上述布局/导航问题及废弃入口提示已修，主任务最终组合为103/103通过；新目录/owner/资格/权限/迁移43/43、安全观测判卷56/56、组合根3/3通过。49份新改源码lint通过，类型检查和2056模块隔离生产构建通过。对应原始JSON/XML和命令范围见[阶段报告](report.md)；这些结果不消除148项基线中的1个既有失败，也不替代普通用户截图、服务加载或同种子Run对照。尚未暂存、提交或进入阶段二。
