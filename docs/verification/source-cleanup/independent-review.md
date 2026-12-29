# 源码清理独立审查

基线为 `6a36e1dd082b2f10d552a97353d07c2804f00318`。本审查区分 Git 源码清理、编译制品清理及本机忽略目录残留，不把删除文件数量视为功能或生产验收。

## 独立门禁

新增 `tools/check_source_cleanup.py`，保留旧阶段一工具及报告原义；复用其 AST/CSS 解析、长度门禁和前端删除引用扫描。默认对比本次新基线，检查所有新改源码，不再沿用阶段一业务路径范围。

```powershell
.venv312/Scripts/python.exe -I -B tools/check_source_cleanup.py
.venv312/Scripts/python.exe -I -B -m unittest discover -s tools -p test_check_source_cleanup.py -v
```

最终门禁清单见 [quality-gate.json](quality-gate.json)：85 个新改源码文件、126 个删除项，扫描 1221 个存活 Python 源码，错误为 0。本次保留新改文件仍执行 800 行/函数 80 行限制；旧大测试仅在确有改动时自然拆分，没有阈值豁免。BAT 只有文件行数检查，不冒称已用 Python/TS AST 验证其语法。

自身有意义负例 **12/12 通过**，覆盖：静态/相对/动态字面量 Python import、已删 test shim、独立进程同名 app 不串联、文件/包引用、API 字符串不误判、模块入口缺失、发行文件缺失、同义 test shim 迁移与真正新增私有依赖的区别、受保护路径和显式核准旧编译产物。

门禁没有加载业务 app 或运行服务。它只读取 tracked/新建源码与清单；数据、依赖、环境、编译产物及历史文档不当作执行源码遍历。删除引用检查覆盖主平台/独立编辑器 TypeScript AST，以及按各独立进程根解析的 Python AST；计算生成的模块路径仍需要人工审查。

Python test-to-test 迁移不是无条件豁免：工具从 **Git 基线的旧 shim AST** 读取 `_import_module('...tests...')`，只把同一个符号的原依赖规范化成其 canonical 目标。新符号或真正新增的 domain/application/infrastructure 私有边仍拒绝，不信任新清单自行声明的替代关系。

## 存活清单与制品边界

- `modules/processes.json` 保留独立进程身份。模块 api/business/contracts/tests/deploy、check/package/config、importModules 实际源包，以及前端 testDiscovery/非空业务目录受检查。
- 现有 `release_inputs()` 静态核验九个独立服务，不启动、不导入其业务代码：gateway 172、platform-api 432、algorithm-runtime 48、cloud-control 28、ingest 21、replay 19、replicate 19、archive 27、hil-gateway 24 个发行输入均存在，shared contract stamp 保持校验。
- 独立编辑器源包 COMMON/SOURCE 路径从其工具 AST 读取并核验；没有将 source/runtime 两种交付方式或 vendor foundation 包误判成重复版本。不可变场景、资源版本、原始证据和用户数据也不属于无用源码。
- 当前启动器使用 `apps/sim-workstation` 的 Vite source；Docker 从 src/public 构建，workstation 打包要求隔离 dist，并拒绝把 checkout 现存 dist 当发行输入。原始 public 资产、许可证及来源记录保留。干净检出需先构建再运行 preview，旧编译快照不再作为源码事实源。

## 删除影响复核

126 个 Git 删除项包含 32 个旧 tracked 编译文件、68 个平台根 test/fixture 转发以及其他已无生产入边的 UI、专属测试/helper、旧 Vite 配置和一次性报告生成脚本；不是删除 126 个功能或业务版本。

独立核对前后成功的测试收集文件：`before-collect-importlib.txt` 与 `after-collect-final.txt` 均为 **1532 行、1532 唯一 case**。仅按 `backend-case-identity.json` 的两个拆文件映射规范化后，仍有 1532 唯一 case、missing 0、added 0。早期 `before-collect-package-fixed.txt` 只有 1527 且收集报错，不能用作已成功基线。旧转发实际删除后引用迁入 canonical owner，平台 app 兼容模块仍有真实运行/发行依赖，保留而未称全部 shim 清完。

新拆分 gateway 测试保留 concrete class 的 case 注册方式，解决 fixture 子类重复收集；没有用减少 case 制造绿色。完整执行的前后失败对照由后端负责人提供，收集等价不等于全部测试通过。

前端核对：

- 旧 AlgorithmsView 的深链选择移入当前 AlgorithmCenterView，缺失身份提示、同一 list 请求次数及不自动 health-check 的断言保留；实际选择使用既有 useRecordSelection，没有以删除旧测试丢掉搜索行为。
- MassEvidence 只是转发包装。移除后 legacy 质量回执直接传给 DynamicsEvidence，原“帧 11、2000 kg、检出漂移、不出现通过”断言保留，没有改变旧数据解释。
- AdminBreadcrumb、ModulePlaceholder 没有生产入边后删除；本代理只删除对应两个 UI suite/import，真实 Header/Sidebar/状态区/任务与报告页面断言保留。独立运行 `node node_modules/vitest/vitest.mjs run src/app/layout/layout.test.ts --maxWorkers=1`，**12/12 通过**。
- cloud-control/module.json 中已无文件的 services 目录声明删除，未制造空目录占位。独立运行 `node apps/sim-workstation/src/modules/cloud-control/deploy/entry.mjs check` 通过；此命令只证明清单和归属，不当作 lint 或业务测试。
- 已删一次性 `build_platform_research_report.py` 在存活运行源码、测试及发行入口中没有引用；原有报告文档与证据保留。

主平台/编辑器的类型、构建、定向与全量测试是实现负责人运行结果，本审查没有把其中既有失败写成通过。原生 renderer provenance 的行尾字节问题与缺少 replay JSON 的既有条件也不通过改断言、合成证据来掩盖。

## 本机残留：被阻塞而非完成

根代理对 **10 个本机目标路径（含两个 ZIP）** 的递归清理被自动审核拒绝，返回 generic `blocked by policy`，没有更具体理由；该批操作未执行。没有改用 Python、移动或其他机制绕过。

随后仅显式删除 32 个可由 Git 恢复的 tracked 旧构建文件，并撤销这些操作产生的暂存状态。本机 ignored 旧 node_modules/env、旧构建块、submit-tree-check 复制树/ZIP、module-state-migration 生成树和 `.module-builds` 等仍存在。见 [local-artifacts-result.json](local-artifacts-result.json)。`approvedArtifactPaths` 只是已核准候选与只读存在状态，绝不表示删除已执行。

因此不能称“本机仅剩最终版本”或整个清理已完成。源码/清单部分已有验证；本机旧忽略产物清理是 **BLOCKED**。当前 `.venv`、`.venv312`、独立服务现用依赖、数据、凭据和不可变历史证据均保持原保护边界。

没有本轮普通 operator 页面登录、新服务加载、截图或 CARLA Run 验收结论；生产接受不因源码清理升级。
