# 缺口一：编辑场景正式资格与任务冻结

日期：2026-12-25。此报告只覆盖本轮场景正式资格入口与拒绝路径，不把软件夹具或官方相似模型当作自制资产的真实 CARLA 成功证据。`productionAccepted=false`。

## 已实现

平台新增只读 `GET /api/v1/exam/scenarios/{scenarioId}/versions/{versionId}/preflight`。身份验证在读取前执行；场景仍来自平台唯一场景发布版本库，版本不存在返回404，不自动取最新，也不从制作场景回退到官方同名模型。响应合同 `aw-hil.scene-execution-readiness/1` 包含精确场景/版本、`readyToFreeze`、资产引用（Actor ID、assetId、assetVersion、kind）以及阻断的code、field、message、nextStep。

正式任务冻结与只读预检复用同一服务端 `freeze_authoring_plan`。冻结时重新核验，不接受旧成功预检或客户端 `engineVerified`。原有闭包继续强制：完整制作文档及快照摘要、OpenDRIVE原件与材料、精确资产版本、原件字节/坐标、人工质量审核、服务端原生资产绑定、同一Cook包和完整原生qualification步骤、精确动力学引用。原文档中的位置、路线、触发、行为和判定保持在不可变封套，非投影字段不会静默消失。

路面标线在制作视图可编辑拖放，但资源行显式显示“原生未接入”；正式闭包在资产解析前明确返回 `road_marking_runtime_not_integrated`，说明相关判定不能执行并给出下一步。没有把标线重标障碍物或静默去掉。原生绑定与Cook/qualification不一致的现有拒绝补稳定错误码 `engine_asset_binding_invalid`，拒绝条件保持。

考试页面复用已有平台场景列表和版本选择，可选择编辑器发布的精确版本。新增“检查场景正式资格”显示阻断与下一步，冻结动作再次读取当前版本预检，服务端仍独立复核。未接入或缺件的资产不能因界面可见而获得运行资格。

## 修改范围

- 平台 `tasks/domain/authoring_execution.py`：正式资格诊断和标线专用阻断。
- 平台 `tasks/api/exam.py`：唯一场景解析、只读预检、冻结重验；保留其他代理新增的安全incident判卷接线。
- 平台 `resource_library/domain/actor_assets.py`：原生绑定错误码一致性，不改变校验逻辑。
- 平台 `tasks/tests/test_scene_execution_readiness.py`（新）、`test_authoring_execution.py`：精确版本、身份、无任务副作用、旧预检/客户端宣称无效、标线依赖判定阻断。
- 主站 `algorithms/api/exam.ts`、`api/exam.test.ts`、`views/ExamCenterView.vue`、`views/exam-center.test.ts`：读取/显示预检，不复制场景库。
- 场景编辑器 `web/src/AssetSelectionDialog.vue`及测试：标线原生能力显示。

没有改公共场景schema、引擎运行事务、历史数据、权限或生产门禁，没有新增框架/依赖/模块。本代理未提交、推送、重载进程或操作CARLA世界。

## 定向验证

| 范围 | 命令/结果 |
|---|---|
| 平台正式资格/完整闭包/公开鉴权 | 仓库根，`%TEMP%/aw-hil-module-ownership-venv/Scripts/python.exe -B -m pytest modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_scene_execution_readiness.py modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_authoring_execution.py modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_exam_facade_boundaries.py -q --tb=short`：31 passed、3 subtests passed |
| 资产原件/审核关联 | 同测试Python，`-m pytest modules/platform/services/platform-api/modules/platform/modules/resource_library/tests/test_actor_assets.py modules/platform/services/platform-api/modules/platform/modules/resource_library/tests/test_actor_asset_reviews.py -q --tb=short`：62 passed、113 subtests passed |
| 主站API与用户流程组件 | 主站 cwd，`npm test -- src/modules/algorithms/api/exam.test.ts src/modules/algorithms/views/exam-center.test.ts`：16 passed（包含并行四车页面新增测试，非唯一总数） |
| 主站类型/构建 | `npx vue-tsc --noEmit`通过；本轮中途 `npm run build`2051模块通过，最终整合构建由主代理执行 |
| 编辑器标线能力 | editor web cwd，`npm test -- src/AssetSelectionDialog.test.ts`13 passed；`npm run typecheck`及1774模块构建通过 |
| 差异检查 | 修改路径`git diff --check`通过，保留既有换行提示 |

首次平台组暴露旧原生绑定错误码与断言不一致：拒绝实际成立，但错误从更前置的完整内容回执验证发出且无code。补码后原断言通过，没有放宽判据。新增资产引用回执时曾出现一处未闭括号，复验捕获并修复，最终平台组通过。测试均使用临时存储/软件夹具，不作正式Run证据。

## 真实条件与未闭环

本机模块内管理资源目录只读核对结果：只有 `aw-hil-traffic-light-design@1` 一个ActorAsset，kind=`traffic-light`，`blueprintId=null`、无qualityReview、无engineAssetBinding、无carlaContent。它是已有自主设计GLB的制作资源，不能作为正式运行资格。

因此本阶段可完成未验证资产阻断、可操作的预检原因和任务不可绕过验证；要求的“一个自制资产编辑场景→正式CARLA Run→同Run评价归档回放”正例尚缺合格原生资产。用户明确排除建模内容包支线，本代理没有为取得成功而更换官方相似模型、补假原生回执或降低门禁。真实浏览器截图与正式运行证据由主代理在可用受控现场统一取证；此文件不宣称已完成。

## 追加：大计划预检预算回归

本轮浏览器实测发现，合法官方计划携带完整原生目录，紧凑JSON超过256KiB时，预检误用算法帧的`canonical_hash`而返回`frame_too_large`。已仅将该处`closureSha256`改为既有制作计划`plan_hash`，其sort_keys、ensure_ascii、有限JSON和分隔符与原摘要字节一致；帧预算与通用散列保持原样，场景正式资格条件没有放宽。

新增完整合法原生目录的OfficialScenes发布、读回、公开预检回归：计划大于帧上限，预检200并返回准确SHA-256，来源与未验收标识正确，无任务副作用；对同配置调用帧散列仍抛frame_too_large。`test_scene_execution_readiness.py`最终6项通过。此回归为明确标记的合法软件配置，不冒充真实CARLA运行；实际大计划浏览器复测由主报告补录。
