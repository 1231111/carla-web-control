# 阶段5收敛设计与预登记

前置：阶段3、4软件门禁通过（0340e35、2e96791）。本阶段只完成场景编排，不进入XOSC/esmini或CARLA执行，不改Run/租约/动力学/云控/业务闭环。productionAccepted=false。早期S5检查点不得作为通过依据。

## 决策与不变式

- 保持SceneDocument/1、ActorAsset/1、RoadReference/1领域形状。合法wire文档、Partial SceneDraft、编辑会话、表单草稿分开，所有原字段/描述/来源/环境/路网元数据完整保留，不用any伪装合法文档。
- 所有持久编辑经类型化纯命令，业务状态不存Three。表单仅编辑副本；一次拖拽一个事务。复制重映射集合内引用，删除不能留悬挂目标；切换行为/触发清除非法残字段，保留契约本来允许的字段。撤销重做覆盖全部持久字段。
- 保存先调用既有/validate取得canonical目标，与本地按已知默认值规范化的目标逐字段核对；冻结目标后新建POST或现有草稿PUT{document,baseSha256}，写回与独立GET都必须等于目标。不能只比两回执，不重造Python哈希算法，不重试未知结果。保存回执的不可变版本标志不把当前草稿锁成历史。
- 历史只读；legacy/native保留原快照、警告及未解析项，不编造缺失资产/版本/时长。另存必须明确新身份与逐项解析，不能覆盖历史。
- 道路绑定读取主平台原件并复算、严格校验材料/分段，不能默认μ=.8。改μ或分段先生成/保存新的材料派生XODR，再一次命令替换完整引用；几何不改，旧原件保留。生成道路继续复用RoadStudio。
- S4包已有审核frame与方向复读；非Blender资产使用版本包装可选frameDeclaration，绑定GLB SHA、GLB和碰撞两套右手正交基/原点、审核来源，走既有条件更新/历史/审计。无证据不能猜朝向。有包时声明必须等于包中坐标，不能以模型名特判。世界ENU→Three和资产局部变换统一按矩阵计算，碰撞独立变换，不整体居中。
- 资产按id/version/SHA共享下载与解析，固定同源路径/字节哈希/限额/取消/代次，迟到对象不能复活。刚体实例化，骨骼按正确骨架克隆或明确静态编辑姿态实例化；共享资源引用计数，释放不影响其它实例。
- 100 Actor实际浏览器测量画面/操作/FPS/draw calls，保留完整DPR与画质，不降采样或限帧换结果；这是编辑功能观测，不是招标60fps或集群性能门禁。

## 精确范围与并行边界

| 所有者 | 文件 |
|---|---|
| 纯模型/会话 | Web新sceneDocument.ts、sceneDocumentApi.ts及测试，sceneComposer.ts/test；不编辑Vue、渲染、资产库 |
| 渲染/资产池 | Web新assetFrame.ts、sceneAssetCache.ts、sceneViewport.ts、SceneViewport.vue及测试；不编辑业务模型、页面、API或资产库 |
| 页面 | SceneComposer.vue、新ActorEditorDialog.vue、SceneSettingsDialog.vue、SceneRoadPicker.vue及必要UI测试；全部操作只发模型命令，不能在模板直接改业务对象 |
| 主代理 | api/app/document_routes.py、road_routes.py，新增road_friction.py及测试；Web新sceneRoadBinding.ts/test、assetTypes.ts/test、AssetLibrary.vue的坐标登记；平台app/actor_assets.py、actor_asset_bundles.py、新actor_asset_frames.py及测试、main.py必要写端接线；contracts新asset-frame-v1.md与scene-document/road文档；既有HTTP测试只补真实fixture，不改判据 |

其它实现直接依赖可在此补登记说明后推进；发现无关问题只登记。模块包、README、规格、progress/assumptions/matrix及阶段报告/证据随本阶段更新。坐标声明属于资产版本包装，不另建数据源，不把未获引擎回读的人工声明称已标定。

接合补登记：Web新OpenSceneDialog.vue、AssetSelectionDialog.vue复用实际场景/版本列表及显式资产换绑；sceneViewport.fixture.ts为共享测试夹具；AssetFrameReview.vue与AssetLibrary的单一坐标审核入口用于无制作包资产显式登记新版本，前向/上向/原点无默认猜测。平台main.py的GET场景summary分页兼容扩展、actor_asset_frames.py与对应测试；模块api/app/asset_frames.py为唯一坐标契约来源，tools/publish-contract.py机械发布到平台，contracts/platform-v1.manifest.json核摘要，禁止人工双写。api/app/main.py的既有代理补有界字节/总时限；test_documents.py原道路夹具补真实几何/material以适配严格原件校验，原断言不改。旧场景解析走独立迁移草稿和逐项UI，不把手写完整JSON作为主流程。

门禁：完整字段保存重开一致、历史保护、CAS冲突/未知结果、全部编辑撤销、非法行为/缺资产/错frame/错μ拒绝、异步故障/取消/释放、真实拖拽/路线操作、100 Actor浏览器证据、全量与既有失败对比无新增失败；通过后提交并先拉取合并再推送。阶段6前不得以当前画布宣称行为已在引擎执行。

道路材料派生保留原文件、所有非material几何/拓扑/属性以及注释/处理指令；原material实际等值边界也不能在绑定时丢弃。原件不含可还原材料则明确拒绝，不能补μ=.8。测试支持新增sceneRoadBinding.test.ts、assetFrameDeclaration.test.ts。场景版本列表summary只返回元数据，禁止为选择历史一次下载所有完整快照；现有不带summary API保持原返回行为。完整wire文档4MiB与有封套/旧快照的回执12MiB分别约束，不将回执包装误判成用户文档越界。

复审补登记：api/app/road_material_binding.py机械发布到平台authoring_road_material_binding.py，在唯一平台写端复算道路原件SHA和实际车道材料/完整分段，防止绕过模块改μ；publish-contract清单追加该文件。test_authoring_contract.py补真实已存XODR及frame夹具/summary与拒绝测试，原合法投影断言不改。road_friction保留surface/roughness等旧material属性，以旧边界和目标μ边界并集派生，返回完整语义等价分段；Web按每个区间核实际μ不靠JSON顺序判断。Web vitest.config.ts启用已有Vue插件，sceneComponents.test.ts实际挂载组件，依赖锁不变。

发布补登记：根 .gitattributes 对四对机械发布契约及三份 Blender profile 固定 LF，避免 Windows checkout 改变声明摘要；不改变 profile 内容或历史证据。平台道路绑定复用既有有界 open_drive_for_load 读取，原件损坏/缺失为422、读盘不可用为503，均在场景发布前拒绝，不将存储错误报成功。sceneRoadBinding 同时核对车道中心线与双边线样本数，碰撞中心文案明确为资产局部 X/Y/Z。
