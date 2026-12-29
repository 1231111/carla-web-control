# 场景准备流程独立评审

评审基线：`faa693831a16375fb7dc0f7d19dbd5d383f430c7`。本报告区分已有制作代码能力、本轮流程修复和现场验收；不以接口 HTTP 200、目录可读或发布成功推断正式运行通过。

本评审只读业务源码；独占写入本报告。发现并复现门禁语言解析缺陷后，经主代理明确授权，另修改两份门禁工具及测试，见下文。未读取现场令牌或持久业务档案，未调用 CARLA/native 接口，未创建场景、考试任务或 Run，未恢复或重启服务。现场页面和 8000 恢复由主代理另行记录。

## 能力表

“已有实现”表示已核对代码及下述隔离测试，不表示本轮完成真实 CARLA 物理或生产验收。

| 用户需要的操作 | 现状判断 | 代码证据与限制 | 本轮应补的入口 |
| --- | --- | --- | --- |
| 选择真实道路 | 已有实现 | `SceneComposer.vue:499` 使用 `SceneRoadPicker`；`sceneRoadBinding.ts:35` 验证完整道路引用、摘要、几何和落盘回执。原生地图引用没有三维道路预览。 | 中心的道路入口保持经 `/scenario-editor?editorPage=roads` 进入独立编辑器。 |
| 制作或导入道路 | 已有实现 | `RoadStudio.vue:39` 导入原件；`:52` 在交接前要求 `storageVerified`；`roads.ts:226` 保存精确产物；后端 `road_routes.py:137` 写入后独立 GET 原件并逐字节、逐摘要核对。生成几何通过不代表 CARLA 已加载道路。 | 不将“制作道路”或“已保存道路”标为正式引擎验证完成。 |
| 选择参与者与精确资产版本 | 已有实现 | `AssetSelectionDialog.vue:18` 检查原件、坐标声明、摆放条件与制作包；`SceneComposer.vue:145` 复核；`sceneDocument.ts:18` 保存 `assetId/assetVersion`。该条件是制作摆放条件，不能代替原生模型、碰撞和物理资格。 | 中心应显示完整制作文档中的所有演员，含静态对象，不从兼容投影补猜。 |
| 资产制作、版本管理和审核 | 已有实现，资格分层 | `AssetLibrary.vue:87` 精确读取；`:256` 消费唯一 `assetId+version`，坏身份不替换；`:288` 区分登记新版本、坐标审核、人工质量审核；`:289` 明示原件可读不代表 CARLA 生效。 | 保留现有精确资产入口；资源档案不冒充已导入原生资产。 |
| 编辑环境、光照、时长与路面材料 | 已有实现，物理生效另验 | `SceneSettingsDialog.vue:22` 规范化环境；`:52` 展示天气、时间、雨雪雾与标准/原生参数；`SceneComposer.vue:42` 对原生地图明确材料未读回/未应用、运行保持 NATIVE_DEFAULTS。 | 中心摘要显示保存的设计字段和来源；不把 μ 或天气设计值写成现场已应用。 |
| 编辑触发事件和动作 | 已有实现 | `ScriptProperties.vue:27` 新建非主车事件，`:34` 编辑 time/distance/distance-to-line/speed/after-event 条件，`:40` 编辑动作；`SceneComposer.vue:502` 时间轴不推定条件事件发生时刻。主车由被测算法控制。 | 摘要来自 `document.script.events`，不能来自投影固定空的 `snapshot.events`。 |
| 编辑判定规则 | 已有实现 | `sceneScript.ts:20` 列出碰撞、红灯、停止线、净距、减速度、超车时间等指标；`ScriptProperties.vue:45` 增删规则并保留 required/threshold。配置有判定规则不等于产生通过结果。 | 摘要来自 `document.script.evaluations`；缺文档或缺 script 应显示未提供，不能推定完整剧本。 |
| 保存并独立读回 | 已有实现，隔离测试通过 | `sceneDocumentApi.ts:155` 先服务端校验冻结目标，再写入，要求 storageVerified、身份、摘要和完整文档一致，并独立读取精确目标；失败保持 unknown 禁止自动重发。`document_routes.py:273` 后端也独立读回。 | 中心展示已读精确版本，不以当前目录项元数据替代版本原件。 |
| 发布不可变版本 | 已有实现，隔离测试通过 | `SceneComposer.vue:516` 明示发布不启动仿真；`sceneDocumentApi.ts:209` 要求草稿已保存、无未决写入、基线摘要有效。 | 发布仅授予版本身份，不授予正式运行或生产资格。 |
| 从目录重开所选精确版本 | 已有实现；历史按合同只读 | `sceneEntry.ts:9` 拒绝重复/不完整身份；`sceneDocumentApi.ts:108` 强制 versionId 与 readOnly 一致；`:194` 安装 history 会话。修改须显式另存新场景或重开当前草稿。 | 使用“查看制作版本”等准确文案，不承诺原地编辑不可变版本，不静默跳到最新草稿。 |
| 跨站单点登录 | 已有实现；现场另验 | 主平台 `src/router.ts:129` 先验证会话再发一次 SSO grant，通过 fragment 进入编辑器；`EditorIdentityGate.vue` 负责交换和清理片段。 | 所有制作入口继续经主平台 `/scenario-editor` 路由，不能改成直接 8010 URL；精确身份参数须保留。 |
| 所选场景的正式前置检查 | 后端已有实现，基线中心未串接 | `tasks/api/exam.py:137` 精确版本 GET preflight；HTTP 200 可以返回 `readyToFreeze=false` 与 blocking checks；冻结时重新核验，不信客户端 engineVerified 或旧成功回执。 | 中心显式触发真实 preflight，核合同、精确身份、checks 与 `productionAccepted=false`；成功只表示场景可继续冻结。 |
| 将所选精确场景带入考试 | 基线缺口 | 基线 `SceneAssetsView.vue` 官方入口仅 `/ai-exam`，丢失所选身份；工作站入口也只带 panel，页面已承认须手动选择。 | 由本轮前端修复带来源、scenarioId、versionId 的考试入口，考试消费后必须精确核验，不回落当前/首个版本。 |
| 正式 Run、算法/硬件/物理与生产验收 | 本轮未验证 | preflight 的 `readyToFreeze`、目录 readiness、场景发布与 Run 启动是不同状态。正式启动还需算法、原生来源、任务冻结和运行证据。 | 保持原安全合同，不因恢复页面或 404 消失抬高资格。 |

## 摘要与身份合同

制作场景版本的权威文档是 `record.snapshot.metadata.authoringDocument.document`。封套必须来自 `aw-hil.scene-document/1`；来源常量见 `authoring_schema_v1.py:15`，为 `scene-editor-document/1`。`authoring_document_v1.py:56` 的兼容投影会跳过静态对象并将顶层 `events` 固定为空，不能使用这些投影字段统计完整演员、事件或判定。

官方原生场景的权威文档是 `record.plan.document`。`record.sha256` 是整个冻结 plan 的摘要，不是 document 摘要；`plan.documentSha256` 有独立语义。两类记录可以共用文档摘要展示，但不能混用身份与摘要字段。

中心 `AssetResolution.id` 为场景 ID，`version` 为精确版本 ID；普通版本原件的 `record.id` 为版本 ID、`record.scenarioId` 为父场景 ID。官方记录使用 `record.scenarioId/record.versionId`。`ScenarioReadPort.get` 与 `OfficialSceneReadPort.get` 会核对这些身份，不得用名称、`vN` 标签或 currentVersionId 替代。

原生 `carla-native-bind-existing/1.0` 捕获记录是约束档案，不能默认当完整可编辑制作文档；历史兼容投影缺少制作封套时也应显示缺失，禁止默认零事件或生成合成参与者。

已向前端代理反馈以上合同、历史只读边界、SSO 路由要求、HTTP 200/ready=false，以及小 fixture 应使用真实 `custom` 模板和 `collision-count` 指标。

## 启动就绪补丁的独立审查

已核对 `deploy/windows/platform_services.py` 与对应测试的本轮差异。`management_ready` 保留既有管理服务身份和认证就绪检查，并新增公开 `/openapi.json` 的有界 GET（最大 2 MiB），要求 catalog 与 resolve 均存在 GET 操作。缺字段、错误方法、错误类型或超限均拒绝旧实例。

该补丁没有读取 catalog/resolve 的受保护业务记录，没有读取令牌，没有写入业务状态。其作用仅为防止旧进程被视为当前版本已就绪；OpenAPI 存在不能代替页面业务链或运行资格验收。

## 实际验证

1. 在独立编辑器 `web` 目录实际执行：

   ```text
   node node_modules/vitest/vitest.mjs run src/sceneDocumentApi.test.ts src/sceneEntry.test.ts src/sceneComposer.test.ts src/sceneScript.test.ts src/roads.test.ts src/sceneRoadBinding.test.ts --maxWorkers=1
   ```

   Vitest 发现并执行 5 个实际存在的套件，88/88 通过：文档会话 31、编排模型 30、道路 17、精确入口 4、已保存道路绑定 6。命令中的 `sceneScript.test.ts` 无对应套件，未将其计入已执行数量。测试使用模拟网络和软件 fixture，不代表现场 CARLA 结果。

2. 在仓库根实际执行：

   ```text
   .venv312/Scripts/python.exe -B -m unittest deploy.windows.test_platform_services -v
   ```

   19/19 通过，含新增路由元数据检查和原有启动/数据定位/凭据隔离测试。所用服务器均为测试本地 fixture。

3. 本评审最初尝试在平台服务目录运行 `-B -m pytest modules/platform/modules/tasks/tests/test_scene_execution_readiness.py -q`，解释器报 `No module named pytest`；只读核对 `.venv` 与 `.venv312` 均没有 pytest/httpx，未安装依赖。随后主代理使用既有 `%TEMP%/aw-hil-memory-test-env` 完整测试环境，隔离运行 catalog、资源 read port、scene readiness、editor-native 四个后端文件。主代理提交 `backend-tests.xml`；本评审独立解析 XML，确认 testcase 为 67、failures/errors/skipped 均为 0。67/67 是主代理执行、本评审核对证据，不能写成本评审亲自运行。

4. 首次以 `-I -m unittest discover -s deploy/windows` 执行启动测试时因隔离模式不能导入根 `deploy` 包失败；已改为上面的模块入口重跑成功，未修改测试以绕过失败。

5. 在主工作站目录独立执行新增准备流程测试：

   ```text
   node node_modules/vitest/vitest.mjs run src/modules/scene-assets/models/scenePreparation.test.ts src/modules/scene-assets/views/scene-preparation.test.ts src/modules/algorithms/views/exam-scene-entry.test.ts --maxWorkers=1
   ```

   当时快照为 3 个文件、10/10 通过（模型 3、准备组件 3、考试精确入口 4）。前端代理其后补充了成功回执失效及归档边界用例，最终数量与完整回归以主代理/前端代理的冻结结果为准；不把本次 10 个测试冒算为其最终集合。

## 新增前端的独立差异评审

已核对 `scenePreparation.ts`、`ScenePreparation.vue`、`examSceneReference.ts`、两页宿主修改与公开 API/manifest 变更。摘要读取权威文档；缺完整演员/剧本时显示未提供；展示中文动作与规则说明。资格响应检查合同、来源、精确场景/版本、blocking checks 和生产资格标志。切换精确档案或组件卸载会取消请求并清除旧成功；网络错误不能保留旧成功标志。归档档案不提供考试下一步。

考试引用拒绝重复值、未知来源、缺身份、缺精确版本、跨来源同编号；只选择所指历史版本，不自动预检、冻结或启动。异步版本读回有代次和当前场景校验。跨中心新增读取经 `algorithms/api/index.ts` 公开入口，scene-assets manifest 明确声明 algorithms 依赖，没有新增私有模块入口。

未发现阻断本轮交付的新增业务差异。上述评审不包含模拟 Run 启动；正式冻结仍调用服务器预检，不能由前端摘要或一次成功回执取代。

## 通用门禁缺陷、最小修复与验证

先复用现有清理检查器，显式指定本轮基线，得到唯一模板语法错误。独立对基线与当前 `ExamCenterView.vue` 使用同一 compiler-sfc 复现：默认模板解析均对相同的 15 个既有非空断言 `v-model` 目标报错，按 TS 语言解析时两者均无错误。没有通过修改业务模板、放宽阈值或覆盖历史报告处理。

主代理随后明确授权修正门禁：`tools/check_center_boundaries.mjs` 从 `script` 或 `script setup` 的 `lang='ts'` 决定模板 TypeScript 插件；编译成功后复用同一 compiler-sfc 已导出的 `babelParse`，按同一语言校验生成代码，没有新增依赖。它同时拒绝 JS 模板中的 TS-only 语法；对 `{{ row as Value }}` 的生成代码，当前 Vite 同依赖 esbuild 的 JS loader 实测拒绝，TS loader 接受。此处修的是已复现的语言解析合同，不重写 Vue/Babel 检查器。

`tools/test_check_center_boundaries.py` 新增三组测试，覆盖 TS setup/普通 script 的合法非空模型目标、JS 的非空目标与类型断言拒绝、TS 非法模型赋值与坏表达式继续拒绝。修复前正例和额外 JS 类型断言负例实际失败；修复后通过。其余私有引用、重复导入、删除引用和 800/80 正反例保持不变。

实际执行：

```text
.venv312/Scripts/python.exe -I -B -m unittest discover -s tools -p test_check_center_boundaries.py -v
.venv312/Scripts/python.exe -I -B -m unittest discover -s tools -p test_check_source_cleanup.py -v
```

结果分别为 20/20（既有 17 与新增 3）和 12/12 通过。这两份工具改动由本评审实现，最终差异审查由主代理完成，不将自身修改宣称为第二审查者的独立实现验收。

最终再次执行：

复用现有清理检查器，显式指定本轮基线：

```text
.venv312/Scripts/python.exe -I -B tools/check_source_cleanup.py --base faa693831a16375fb7dc0f7d19dbd5d383f430c7
```

exit 0：本轮 14 份源文件、0 删除、1221 份存续 Python 源文件引用检查，`errors=[]`。九个 releaseInputs 分别为 gateway 172、platform-api 432、algorithm-runtime 48、cloud-control 28、ingest 21、replay 19、replicate 19、archive 27、hil-gateway 24。该命令核对语法、800/80、引用、模块入口和发布输入，不能代替业务测试或现场页面。未改历史报告或门限；工具与报告的 `git diff --check` 通过。

已只读核对主代理的 `service-recovery.json`：旧实例未注册两个场景目录路由；恢复后的真实管理端浏览器目录为 5 行、精确版本解析成功，匿名目录 401，未新增任务/Run/场景。普通操作员现场权限未验、CARLA 正式运行未验。该现场操作由主代理执行，不归属于本评审的隔离测试。本报告能力表不得替代最终页面截图、差异审查和正式 Run 证据。
