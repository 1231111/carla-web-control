# 建模资产管线生产整改交付（2026-12-23）

基线 master / 3d0859f；启动时工作区干净。按用户冻结设计实现，所有本次改动在 master，不覆盖或清理其他文件。此报告区分软件制作、权威资产交接和原生执行；productionAccepted=false。

## 当前结论与门禁

| 断点/门禁 | 本轮结果 | 证据与限制 |
|---|---|---|
| 制作→校验→审核→发布完整性 | 参数化三类型及本地规则 AI 软件链通过 | 冻结作业、双格式真实复读、完整摘要、权限/CAS/幂等/取消/重启；手工 GUI 按钮操作被用户 Esc 终止，未完成该人工操作验收 |
| 唯一平台 ActorAsset 登记 | 车、人、交通灯均通过 | 真实双 HTTP + 平台原件/包/资源存储，精确 asset/version/source/package 独立读回，非本地目录冒充 |
| 场景使用与任务冻结 | 参数化建模资产业务链通过 | 真实浏览器目录选用三 GLB、位置编辑、保存重开；绑定已有草稿任务，冻结精确 v1；资产 v2 不改变旧任务 |
| 独立部署 | Windows 独立包通过 | 全新 venv 按现有锁安装；干净制品125静态一致、27 HTTP/全部 GLB SHA、两次启动和恢复；Docker仅配置解析，未运行镜像 |
| CARLA 导入、控制和正式归档 | blocked，未闭环 | 本机有 CARLA Shipping 运行时，但无目标 UnrealEditor/RunUAT/开发工程及实际导入、Cook、蓝图/PhysicsAsset、部署、Actor 回读证据 |

参数化建模→平台资产→场景→候选任务的闭环已实证；完整手工建模 GUI 验收、生产模型视觉质量签收与 CARLA 业务闭环仍未通过。不能将候选、自动点击审核流程或离线文件校验当作真实人工质量批准、原生物理验证。

## 五处修复

1. **制作与审核完整性**：先复现缺 GLB、源文件变化仍能打包、无修订覆盖三项失败；修复后拒绝。持久作业冻结 revision/source/参数/jobId，源文件/作业隔离。复用已核准 Blender 与有界进程树执行器，导出后重新导入实际 GLB/FBX。审核锁定每个交付成员和完整 ZIP 摘要，发布不重打包。包摘要在 delivery.json/审核回执，避免 manifest 自指和内外不一致。取消/重启不重执行；原操作号读回。补所有权、平台身份及 operator 审核/发布权限，修下载 cookie 接线。
2. **平台登记**：已发布只由平台 ActorAsset 唯一库持有；现有原件和 bundle 存储新增明确 aw-hil.modeling/1 子契约，严格验证许可、碰撞真实顶点 AABB、坐标、模型和完整包。发布独立 GET 核对。不伪造 pending 蓝图，未映射值为 null；设计动力学快照仅 configured_not_applied，不借用其他车型。
3. **场景与任务**：前端精确作业/模型 SHA、不可混用旧 GLB；异步不跨草稿、脏状态/完整撤销与未知写持久锁。新候选蓝图省略/null按规范形往返。明确 bundle 子契约帧来源，其他 Blender 包不放宽。bind 真条件更新场景、发布版本、冻结既有未执行任务，逐相位持久化；不存在目标、错摘要/旧时间戳拒绝且无写。未知只 GET 对账；旧任务/旧资产版本不随新版本改变。正式 Run 拒绝 engine_blueprint_missing，现场无试运行副作用。
4. **独立交付**：清单补脚本、插件、离线核验器；打包前逐项比较 public/dist，模型遗漏或篡改拒绝。容器具 UID65534 可写持久卷和脚本；Windows 状态在版本目录外，老目录仍可显式保留。纯运行包不带工具二进制、凭据、测试存储。GUI 启动修复 Windows 环境键大小写导致 SYSTEMROOT/WINDIR 丢失的真实崩溃，插件 UI timer+nonce/PID/窗口确认才报告 READY；失败/取消由独立进程所有者监督。中文节点按语义 type 查找；后台 factory-startup 不读取用户 GUI 首选项。
5. **原生边界**：实现可执行离线候选核验器，拒绝 ZIP 成员/摘要/坐标/复读/动力学和真实 GLB 结构不符；输出逐项 UE/蓝图/PhysicsAsset/Cook/部署/Actor 原生门禁。当前501返回真实阻断，不伪造蓝图，不绕过正式 Run 或创建第二个世界写者。

另修既有进程退出竞态：Windows Job 计数已归零而原子孙进程句柄仍未退出，原失败在 3d0859f 独立复现。现在终止前保存并验证原生进程句柄，在原5秒总清理期限内确认真实退出，再释放槽；36项真实进程树回归通过，未改断言或添加固定等待。

## 实测证据

- [完整验证结果](evidence/modeling-final-validation-2026-12-23.json)：模块 API **1187通过/0失败**；最后相关代码修改定向 **58通过**；前端 **739通过**、类型/构建通过；运行时契约 **36通过/15子断言**。
- [真实浏览器三类型及包摘要](evidence/modeling-browser-acceptance-summary-2026-12-23.json)、[场景重开/点放/脏保护](evidence/modeling-browser-scene-result-2026-12-23.json)。三类 GLB 可见3/3，0页面错误，真实ZIP独立复算。
- [任务绑定](evidence/modeling-stage3-bind-http-2026-12-23.json)、[旧任务冻结不变及正式拒绝](evidence/modeling-stage3-freeze-2026-12-23.json)、[六类无写负例](evidence/modeling-stage3-negative-http-2026-12-23.json)。
- [真实 bpy 插件与HTTP](evidence/modeling-plugin-real-2026-12-23.json)：真实保存/上传/submit operator FINISHED→后台 source 重开→ready_for_review；并非 GUI 手工操作替身。
- [干净独立安装/包/启动/恢复/工具证据](evidence/modeling-delivery-checks-2026-12-23.json)。

平台相关回归 **77通过/110子断言，2个已登记基线失败**，未改判据：

- test_authoring_contract.AuthoringExecutionTests.test_direct_run_without_mode_cannot_execute_compatibility_projection
- test_authoring_contract.AuthoringExecutionTests.test_initialize_rechecks_an_existing_created_run_before_lease

二者在 asyncSetUp 即失败：旧 gateway Mock 不能 await，旧 authoringPlan 夹具缺字段，额外 gateway_available/simulation_snapshot 被拒绝。此前 master-merge-2026-12-23.md 和 stage5-asset-platform-report.md 已有同症状记录。本轮不放宽正式预检以让旧夹具变绿。完整运行时、UE、外部 Meshy/Tripo 真服务和跨机长时测试不因此通过。

最初全模块回归出现的 Node22/未配置 roadgen、中文 Blender 节点、旧缺蓝图断言与进程退出时序失败均保留原日志；配置已批准 Node24/roadgen、修复根因并按候选合同保留其他断言后，模块全量1187通过。不是修改时限或吞错误。

## 现场部署和回退

[现场证据](evidence/modeling-live-deployment-2026-12-23.json)：空闲核对后仅重载8000和8010；原数据目录和受保护身份策略保持，未登记任何隔离测试资产。8010 /modeling、/compose、真实登录 specs/drafts/assets 均200。CARLA PID45220、网关PID30196保持，原 runtime/status相同，平台仍idle/run=null。

最终运行包：`C:/Users/Administrator/AppData/Local/Temp/awhil-modeling-final-runtime-eos73753/runtime-final.zip`，41,165,056字节，SHA256 `80f9dd2ff4340aac00bbd78af863ec74b08d55bd0dbd9a1ade45af18b04c75f4`。实际展开到 `C:/Users/Administrator/.codex/releases/scene-editor/20261223-modeling-production`，持久状态 `%LOCALAPPDATA%/aw-hil/scene-editor/modeling`；旧版 `20261223-real-models` 原样保留。平台旧源码和非密回退描述保存在 `%TEMP%/awhil-modeling-live-deploy-8bu5txmo`；凭据和进程环境仅在内存传递，不写回退说明。

后续更新先核对无 Run/写入，仅停止当前8000/8010的服务进程，按部署文档构建并使用独立 release/api 启动；不要停止CARLA/网关。原生包启动命令 `deploy/start_scene_editor.bat <release绝对目录>`，确保已有凭据策略、PLATFORM_API_URL、SCENE_EDITOR_PUBLIC_ORIGIN、工具绝对路径及持久目录已配置。回退使用保留旧release与同一数据目录，不删除卷、不把测试库覆盖现场库。

## 剩余工作

要验收 CARLA 业务闭环，仍需匹配本机 CARLA 1.0 的 UE 开发工程、编辑器和构建工具，完成真实三类型资产导入、轮/骨骼/蒙皮/动画/灯态与PhysicsAsset、Cook部署后原生生成回读，再通过现有任务/唯一租约 Run 实际控制、清理和结果归档。本轮无这些条件，明确 blocked；不得把现成 Model3 或其他资产替换为新候选冒充成功。

用户用物理 Esc 停止 Computer Use 后未继续控制窗口；GUI启动已验证，但GUI按钮完整人工验收未完成。Docker镜像构建和Linux Blender平台锁也未验证，当前核准执行端为Windows。

## 修改文件

- `modules/scene-editor/api/app/modeling_gui.py`
- `modules/scene-editor/api/app/modeling_jobs.py`
- `modules/scene-editor/api/app/modeling_platform.py`
- `modules/scene-editor/api/test_modeling_integrity.py`
- `modules/scene-editor/api/test_modeling_platform.py`
- `modules/scene-editor/api/test_modeling_production.py`
- `modules/scene-editor/api/test_modeling_safety.py`
- `modules/scene-editor/docs/evidence/modeling-browser-acceptance-summary-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-browser-result-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-browser-scene-result-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-compose-three-assets-reopened-1920.png`
- `modules/scene-editor/docs/evidence/modeling-compose-three-assets-selected-in-ui-1920.png`
- `modules/scene-editor/docs/evidence/modeling-compose-three-authoritative-assets-1920.png`
- `modules/scene-editor/docs/evidence/modeling-delivery-checks-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-final-validation-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-live-deployment-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-modeling-dirty-switch-protected-1920.png`
- `modules/scene-editor/docs/evidence/modeling-plugin-real-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-stage3-bind-http-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-stage3-freeze-2026-12-23.json`
- `modules/scene-editor/docs/evidence/modeling-stage3-negative-http-2026-12-23.json`
- `modules/scene-editor/docs/modeling-deployment.md`
- `modules/scene-editor/docs/modeling-platform-integration-2026-12-23.md`
- `modules/scene-editor/docs/modeling-production-design.md`
- `modules/scene-editor/tests/test_modeling_import.py`
- `modules/scene-editor/tools/blender/test_modeling_readback.py`
- `modules/scene-editor/tools/modeling_import.py`
- `modules/scene-editor/web/src/modelingWorkbenchComponent.test.ts`
- `modules/scene-editor/web/src/modelingWorkflow.test.ts`
- `modules/scene-editor/web/src/modelingWorkflow.ts`
- `services/platform-api/app/modeling_asset_package.py`
- `services/platform-api/app/modeling_binding.py`
- `PRODUCT_SPEC.md`
- `modules/scene-editor/README.md`
- `modules/scene-editor/api/app/asset_routes.py`
- `modules/scene-editor/api/app/authoring_export.py`
- `modules/scene-editor/api/app/export_readiness.py`
- `modules/scene-editor/api/app/main.py`
- `modules/scene-editor/api/app/modeling.py`
- `modules/scene-editor/api/app/modeling_ai.py`
- `modules/scene-editor/api/app/modeling_routes.py`
- `modules/scene-editor/api/app/schemas.py`
- `modules/scene-editor/api/app/tool_process.py`
- `modules/scene-editor/api/test_documents.py`
- `modules/scene-editor/api/test_modeling.py`
- `modules/scene-editor/api/test_tool_process.py`
- `modules/scene-editor/contracts/platform-v1.manifest.json`
- `modules/scene-editor/deploy/Dockerfile`
- `modules/scene-editor/deploy/Dockerfile.dockerignore`
- `modules/scene-editor/deploy/docker-compose.yml`
- `modules/scene-editor/deploy/start_scene_editor.bat`
- `modules/scene-editor/deploy/start_scene_editor.sh`
- `modules/scene-editor/docs/modeling-workbench.md`
- `modules/scene-editor/tests/test_editor_tools.py`
- `modules/scene-editor/tools/blender/awhil_modeling_addon.py`
- `modules/scene-editor/tools/blender/modeling.py`
- `modules/scene-editor/tools/blender/test_awhil_modeling_addon.py`
- `modules/scene-editor/tools/editor.py`
- `modules/scene-editor/web/src/AssetLibrary.vue`
- `modules/scene-editor/web/src/ModelingDynamicsPanel.vue`
- `modules/scene-editor/web/src/ModelingWorkbench.vue`
- `modules/scene-editor/web/src/SceneComposerStandard.vue`
- `modules/scene-editor/web/src/VehicleActorDialog.vue`
- `modules/scene-editor/web/src/assetFrame.test.ts`
- `modules/scene-editor/web/src/assetFrame.ts`
- `modules/scene-editor/web/src/assetTypes.test.ts`
- `modules/scene-editor/web/src/assetTypes.ts`
- `modules/scene-editor/web/src/composerResources.ts`
- `modules/scene-editor/web/src/composerViewport.ts`
- `modules/scene-editor/web/src/modeling.ts`
- `modules/scene-editor/web/src/sceneComposer.ts`
- `modules/scene-editor/web/src/sceneDocument.ts`
- `modules/scene-editor/web/src/sceneDocumentApi.test.ts`
- `modules/scene-editor/web/src/sceneViewport.ts`
- `services/platform-api/app/actor_asset_bundles.py`
- `services/platform-api/app/actor_asset_reviews.py`
- `services/platform-api/app/actor_assets.py`
- `services/platform-api/app/authoring_schema_v1.py`
- `services/platform-api/app/main.py`
- `services/platform-api/app/scene_models.py`
- `services/platform-api/app/task_domain.py`
- `services/simulation-service/application/runtime/authoring_schema_v1.py`
