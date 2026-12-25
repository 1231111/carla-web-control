# 两版本择优合并设计与范围登记

日期：2026-12-22。授权：用户要求检查两个版本、合并各自优点形成最终版本。此文件先于生产源码编辑登记；实施在隔离 worktree，现场服务不切换。

## 基线与取舍

- 本地/远程 master：`7585c88f1221f12491159786c337dfda7998e0b7`。
- 待合并：`origin/codex/scene-editor-open-tools`，`04430a848cc856018255b99b0f1b68b17b8791df`；共同祖先 `2e96791`。远程独有 2 提交，58 文件；试合并 12 文件冲突，不能整文件覆盖。
- 主工作区两个未提交文件（真机脚本、现场 platform_state）保留原样，不纳入合并。

| 能力 | 采用 | 合并约束 |
|---|---|---|
| 入口、中文错误、深链接/旧档案只读 | master | 保留集中配置与参数校验，禁止硬编码地址回退 |
| 领域模型、纯命令、撤销、历史/CAS、独立读回 | master | 不引回 any 模型、直接改实体、无条件新建保存 |
| GLB/SHA/坐标、真实道路原件与材料保护 | master | 不引回重复旧画布，不用替代模型 |
| 开源工具工作台、部署配置/工具诊断 | scene 分支 | 白名单工具、权限和超时；配置不是第二业务库 |
| RoadStudio 重连、参数保留、道路转编排 | scene 分支 | 仍从主平台原件独立读回和 SHA 绑定 |
| 手动车辆、动力学编辑/精确版本引用 | scene 分支 | 接入 master 严格 codec、纯命令、取消/撤销/保存；只读四参数不解锁 |
| 导出/导入接口 | master | 保留现有明确阻断；未完成行为/真机链不得称生产闭环 |

## 契约与职责

`dynamicsProfile` 为可选精确车辆资源引用：resourceId、正整数 resourceVersion、resourceType=vehicle；仅车辆允许。旧无字段文档与资产不输出 null，摘要不变。新字段必须覆盖校验、复制、撤销/重做、换绑、保存和读回。场景/资产/动力学只在主平台存一份；模块网关不存业务副本。模块拥有 schemas 等契约，平台快照通过 publish-contract.py 机械发布。

## 预登记文件

1. 远程独有 58 文件（`git diff --name-only 2e96791 origin/codex/scene-editor-open-tools`）逐项审查；不采用主站地址回退、旧 composerViewport 新渲染管线。
2. 接入新增字段所需：`web/src/sceneDocument.ts`、`sceneDocument.test.ts`、`sceneComposer.ts`、`sceneComposer.test.ts`、`SceneComposer.vue`、`SceneViewport.vue`（仅确有事件接线需要时）、`assetTypes.ts/test`、`sceneDocumentApi.test.ts`（保存兼容测试）。新增聚焦的整合测试可在同目录登记。
3. API 契约源及其机械发布的四平台快照/manifest；远程 tools/vehicle_dynamics 路由与测试；平台 actor_assets/main/resource_validation 及资产/原生资源引用保护测试。
4. 工具打包/editor.py、测试，模块 README/使用说明/契约及合并设计、报告、证据。根 PRODUCT_SPEC（版本与本项授权）、docs/progress、assumptions、requirements-matrix。
5. 主站 router 只解决冲突保留 master 行为；不改已验收运行、租约、仿真推进、云控、归档或业务语义。不在本次修复主站已知无关回归失败。

新增范围须先补登记和原因，越过上述边界停报。所有生产变更均限定场景制作及其权威存储/部署接线；不新增框架、依赖或服务。

## 验证与回滚

- 模块全量 Web/API/工具、类型检查、构建、契约快照 check；新增精确动力学版本/旧摘要兼容/取消/撤销/复制/换绑/保存读回测试。
- 平台资产、authoring、原生资源定向及全量；主站回归与既有失败逐项比对，不能降低断言。所有日志保留，失败不得宣称全量通过。
- 临时端口/临时数据运行真实 HTTP 与浏览器链，复用已核验资产/Blender/roadgen；不写现场库、不绕过身份权限。验证工具状态、道路转入、手动车辆和动力学精确版本到新画布保存重开。
- 独立源码/运行包安装及上一版本切回演练；回滚以 Git/版本包和已确认数据为依据，不做双写对账。合并记录保留双方父提交。
- 验证完成后提交并推远程；现场服务部署另行处理。`productionAccepted=false`；CARLA 正式执行、XOSC/esmini、集群性能仍按既有缺口单列。

## 合并复审补登记：道路交接接线（2026-12-22）

复审发现 RoadStudio 写入的道路交接尚未由新版 SceneComposer 消费。补登记 `web/src/sceneRoadTransfer.ts`、`sceneRoadTransfer.test.ts`、`RoadTransferDialog.vue`、`toolRoadTransfer.ts/test`、`SceneComposer.vue`、`RoadStudio.vue` 和 `sceneComponents.test.ts`。沿用新画布，不新增渲染器。

- 临时交接增加生成时间，30 分钟有效、4 MiB 上限、读取即删除；超时、未来时间、损坏均拒绝，不自动重试。此期限只清理 UI 临时意图，不改变任何仿真/验收时限。
- 显式场景/版本深链接优先（包括非法参数的明确报错），清除并忽略道路交接，绝不换掉所选场景。
- 非深链接入口只展示确认弹窗；主平台 `/roads/bound/{sha}` 独立读取原件、复算 SHA 与实际材料。会话对象不作为持久道路、预览或 μ 的权威来源。未保存的原件拒绝交接并提示先保存。
- 用户确认时再次独立读取，并在异步返回前后核对当前文档修订及身份；仅通过 `setRoad` 纯命令绑定，取消、迟到、当前编辑变化、只读/迁移态或失败不得改文档。已有道路/对象/未保存修改在弹窗明确提示，原有编辑保留，换路作为一次可撤销操作。
- 编排工具栏增加“创建车辆”入口，新窗口进入既有资产库手动创建流程；不写第二资产库。
- 定向测试覆盖一次消费/过期/深链接/独立权威读取/篡改/取消无改动/异步竞争与撤销；全量 Web、类型、构建和临时端口真实浏览器交接验收后再报告。

## 合并复审补登记：动力学引用迁移兼容（2026-12-22）

复审发现 `actor.asset` 的 `Object.assign` 会保留新资产未携带的旧动力学引用，且旧场景显式解析的 `projectedMigration` 与 `migration.asset` 未传递精确动力学引用。补登记并仅修改 `web/src/sceneComposer.ts`、`sceneComposer.test.ts` 及 `docs/evidence/merge/dynamics-*.txt`。

- 普通换绑采用完整规范化 Actor 替换，省略字段真正删除；不改变命令 API、角色、位姿、路线与行为规则。
- 显式迁移绑定审核资产时复制精确 `dynamicsProfile`，投影与最终新文档保留；换绑无引用资产时删除旧引用，禁止补造或继承原资产引用。
- 测试先保留缺陷复现，再覆盖清除、撤销/重做、复制深隔离、迁移绑定/清除、原始档案不可变和完成后的文档载荷。未增加一般迁移能力或改写历史原件。
