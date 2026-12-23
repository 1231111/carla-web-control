# 阶段4画布事实与最小实施范围

2026-12-22，阶段3基线`590f964`。本表先登记事实和落点，不重做已有画布，不修改runtime或阶段6整体视觉。实现以主代理冻结范围为准；`productionAccepted=false`。

## 已有实现与证据边界

| 要求 | 实际文件/函数/行号（开工基线） | 结论 |
|---|---|---|
| 拖动/航向 | `web/src/sceneViewport.ts:642 down`、`:682 updateDrag`、`:714 up`、`:741 cancel`；`SceneComposer.vue:80 onPoses` | 从pointer-down业务位姿副本计算Three预览，pointer-up才发业务命令；Escape、blur、pointercancel、失去capture会取消。不是仅有按钮。 |
| 路线点 | `sceneViewport.ts:334 changeRoute`、`:343 routeActor`、`:630 routeHit`及同一pointer链；`SceneComposer.vue:81 onRoute`；`ActorEditorDialog.vue:21 addPoint`、`:45 路线表单` | 可单击增加、拖动改点、Shift点击删除；完整文档校验至少两点且相邻不重合。表单亦可逐坐标编辑。 |
| 行为/触发 | `ActorEditorDialog.vue:18 actionChanged`、`:19 triggerChanged`、`:20 addBehavior`、`:23 apply`、`:46 行为表单` | 已有7动作/3触发及参照/速度输入，编辑副本应用；保存模型严格校验，不支持的正式执行/导出由对应边界整单拒绝。不能据表单称所有动作已能CARLA执行。 |
| 撤销/重做 | `sceneComposer.ts:198 executeCommand`、`:246 undo`、`:251 redo`；`SceneComposer.vue:157 keys`、`:177 操作栏` | 持久业务命令含before/after及选择副本；128条/32MiB历史有界，4MiB草稿上限；Three对象不是真相源。 |
| 多选/框选/对齐 | `sceneViewport.ts:244 inBox`、`:642 down`、`:714 up`；`SceneComposer.vue:68 chooseRow`；`sceneComposer.ts:159 actors.align` | Ctrl/Meta/Shift点选、框选、追加框选、东/北对齐已存在。 |
| 保存与独立读回 | `sceneDocumentApi.ts:150 validatedTarget`、`:156 write`、`:192 loadComposerDocument`、`:208 saveState` | 冻结规范文档→validate→权威写入→核对目标身份/哈希→独立GET比对。保留条件写入、未知结果不重发、历史只读、新版本回读。 |
| 100 Actor | `sceneViewport.test.ts:37`及`sceneComposer.test.ts:10` | 现有软件测试证明实例共享、剔除、状态/历史；不是本阶段真实浏览器FPS或操作证据。主代理负责同画质实测。 |

## 真实缺口及同类检查

**E4-01 群组拖动/旋转可能只改变部分已选对象。** `SceneComposer.vue:62 renderActors`按资产可用性过滤业务Actor，但列表/selectedIds仍含原件缺失或暂未取回的对象；`:175`只把过滤结果传入视口。`sceneViewport.ts:550 setActors`据此建actors映射，`:675`以flatMap忽略所选但缺映射的ID。选择可见A和原件缺失B后拖A会只提交A，UI仍表示选2个。航向与移动共用此链，同类存在；对齐则使用完整业务actors，结果不一致。迁移副本还可能选择未解析对象而只有部分对象可投影。

最小修复方向已由主代理冻结：向视口提供全部**已解析**业务Actor投影；资产读取/可用性/坐标门禁继续留在ActorLayer与缓存，缺模型绝不补占位模型。群组手势要求全部selectedIds都有合法业务位姿，任一未解析目标使整手势拒绝并中文提示，不得flatMap悄悄缩小目标。手势预览/取消仍不写业务状态；提交仍落入一次既有`actors.move`命令。

**E4-02 复制/对齐对陈旧ID也采用静默子集。** `sceneComposer.ts:142 actors.copy`和`:159 actors.align`用filter取存在对象，既有`:121 actors.move`则逐ID查找，缺项会在副本阶段抛错，保持原状态。正常UI选择由`:233 selectActors`过滤，但命令层、异步选择/迁移交接及测试应给出一致的整单目标规则。待冻结后补故障回归，先确认操作目标缺项不会记录部分成功。路线只允许单对象（`routeActor`），不存在群组路线提交；显式路线是ENU世界坐标，移动/复制是否平移路线没有冻结新语义，本次不得自行改变。

**E4-03 保存未知结果时的编辑门禁。** 基线`SceneComposer.vue:34`识别unknown，`:140 save`、`:146 open`、`:153 newScene`均拒绝；但`:175`视口readonly只取readOnly/busy，`:177`历史/对齐/删除等按钮同样未取unknown，`:160 keys`仅取readOnly/busy。`sceneComposer.ts:69 editable`只查历史readOnly。已先复现并由主代理冻结：unknown锁定持久编辑/undo/redo/重置/换源，但允许选择、查看与取消预览；不得丢弃对账身份、清空历史或重发。现有`sceneDocumentApi.test.ts:99`明确支持**保存请求在途时**继续本地命令，并由确认结果仅推进冻结目标基线，不覆盖新改动；此saving语义保留，TX-01～04不退化。补查还复现设置窗陈旧apply在unknown下先派生材料原件再被本地命令门禁拦，故`applySettings`须在任何子写之前拒绝unknown/只读及重复busy提交。

**E4-04 端到端交互组合回归缺口。** `sceneViewport.test.ts`只测ActorLayer、`transformPoses`、`changeRoute`，没有实际控制器pointer-down/move/up/cancel事件链；`sceneComponents.test.ts:15`把整个SceneViewport渲染mock为空。因此现有通过未证明手势单次提交、取消不增历史、全选群组语义与保存/重开逐字段一致。需要有意义的控制器事件测试，保留真实数学/业务命令，只有WebGL绘制宿主替身；组件层校验完整Actor投影和readonly门禁；API组合回归走既有fetch seam及严格独立读回。

**E4-05 实际浏览器发现视口已恢复但父页仍残留旧报错。** `SceneViewport.vue:37 report`只转发非空错误，ActorLayer异步取得精确资产后发出的空字符串在wrapper丢失，父页仍显示载入前“缺少唯一匹配资产”。同时父页`SceneComposer.vue`把视口错误和服务/事务错误写进同一个error，后来的视口通知会覆盖真实保存错误。主代理批准最小修正：wrapper须完整转发错误及清除，父页分开`viewError`与既有服务/事务`error`，状态栏合并当前两个来源；任一来源只能清除自身。仍缺模型的真实错误保持，恢复事件不解除unknown会话、不隐藏服务错误。新增真实wrapper回归及父页来源隔离回归，首次2失败/23通过留证`editor-viewerror-first.txt`；真实浏览器由主代理随后用最新构建复验。

资产选择目前`SceneComposer.vue:76 useAsset→addActor`使用默认原点，没有资产palette拖入。用户阶段4只写“画布拖拽”，已有Actor拖拽可满足该措辞；本次不未经冻结新增palette、定位状态机、任意手绘道路或新的场景/资产库。

## 允许落点与验证

| 范围 | 允许落点 | 验收 |
|---|---|---|
| 完整业务选择/原子群组 | `SceneComposer.vue`、`SceneViewport.vue`、`sceneViewport.ts`、`sceneComposer.ts`（仅必要命令目标检查） | 可见+缺模型群组移动/航向整体同差量；任何未解析或陈旧目标整次拒绝；未加载/不合格模型不渲染；取消无业务写入。 |
| 行为/路线/历史/保存回归 | `sceneViewport.test.ts`或新增`sceneViewportInteraction.test.ts`、`sceneComposer.test.ts`、`sceneComponents.test.ts`、`sceneDocumentApi.test.ts` | 完整pointer链→一次命令→undo/redo；路线增改删、行为触发、群组对齐→保存→独立GET→重开逐字段一致；输入副本/业务/历史隔离。 |
| 未知结果（已冻结） | 同上最小门禁及`sceneDocumentApi.ts:loadComposerDocument`换源前检查，不改HTTP契约 | unknown下不能旁路提交或抹除对账；仍可取消预览、选择和查看；在途编辑的冻结目标/新修改保留回归仍通过。 |
| 性能证据 | 主代理实际浏览器 | 真实100 Actor已加载场景、可见/总数、分辨率/DPR/画质、空闲及操作FPS、失败/硬件条件留证；没测不称通过。 |

禁止修改：runtime、平台持久化/API/模型、事务保护判据、依赖/框架、阶段6整体UI风格、roadgen道路实现（由其他阶段4工作项负责）。所有新增缺陷先复现并保留首次失败；测试/类型/构建/相关TX回归完成后报告主代理。主代理已冻结以上落点并授权实现；最终软件与浏览器证据分别记录，不以替身测试代替FPS或CARLA验证。
