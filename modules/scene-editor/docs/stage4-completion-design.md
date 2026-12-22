# 阶段4：道路与编排闭环实施设计

2026-12-22；起点`590f964`（阶段3）。依据用户阶段4冻结要求，继续六模板，不新增任意手绘路网，不改变模块架构、场景唯一库、世界唯一写者或TX保护。先事实复现再同类修复，阶段自验提交后继续阶段5。

## 已有事实与本阶段范围

- 新道路工具六模板已有双向左转/直行/右转连接、标线、人行道、路肩、信号位姿及OpenDRIVE1.6.1/拓扑/材料检查。须用锁定roadgen逐模板生成、导出、外部复读并保留真实结果，不能重做已有能力。旧兼容pipeline三模板不冒充新版六模板。
- 现分段μ引用和XODR材料已经可保存/核验，但XOSC `_document`拒任何segments，正式计划support1只uniform。实现权威分段原件的可执行导出与正式运行等效读回，不将XML材料或轮胎倍率声称为接触物理。
- 视口已有移动/旋转/路线增删拖动/多选框选及命令撤销重做，保存采用权威回读。实缺为部分不可见对象多选拖动时仅移动可见子集，以及真正pointer→纯命令→HTTP保存重开组合验证。完整已解析业务Actor投影用于群组事务，模型渲染仍独立受资产可用性/坐标门禁控制；未解析迁移对象缺完整目标时整手势拒绝，不能部分生效。
- 100Actor必须真实浏览器测量：保留相同分辨率、pixelRatio、材质/纹理/几何与画质，记录可见数、drawCalls、triangles和FPS，不能以单元测试或mock计时替代。隔离测试平台与一次性数据，现场不切换。

## 分段μ兼容契约

保留现`aw-hil.authoring-plan/1`、support1及历史hash不变。新增`SEGMENTED_AUTHORING_SUPPORT`：旧能力加version2、segmentedRoadMu=true及roadMuMethod=`wheel-center-lane-projected-equivalent-tire-friction`。文档segments非空必须support2，空段仍support1。准备源capabilities保留support1，增加可选segmentedAuthoringSupport2，旧服务缺能力即阻断，不误用uniform。

不新增第二道路索引存储。完整文档segments与权威道路bytes/SHA/semanticSHA已在同计划冻结；runtime和platform分别从权威原件解析/核对纯区间索引。为使归档复验不依赖重新读取可变目录，仅support2计划加可选`roadMaterialIndex`派生闭包，同计划哈希覆盖，非单独store；support1不增加字段保持原字节。真源`build_road_material_index`机械发布到两个服务，runtime重新解析原件并逐字比对冻结index。沿用road级`{roadId,startM,endM,roadMu}`及原材料守卫的唯一从0开始laneSection、所有drivinglane共用区间边界，不悄悄扩成lane/section级。区间[start,end)，未覆盖位置用明确base，邻接直接切下一段。无有效原生车道/off-road/junction不能猜μ。

每业务输入帧F用实际四轮原生中心位置和`get_waypoint(project_to_road=False)`，同帧前后核对，保留road/section/lane/s与原生中心证据。复用已声明CARLA版本的现几何/单位规则，禁止整车中心、猜轴距或旧缓存。此是几何等效投影，不是轮胎接触量测。

每轮target=固定的精确profile摩擦基线或准备前native基线×所选μ/.8，保留原始sourceSHA；不重抓baseline、不连乘、不clamp。全部可能区间先严格0–10范围预检。新增同NativeDynamics事务内逐轮更新expected目标的方法：守卫原值无漂移，独立候选physics仅改轮倍率，写一次无隐式tick，保原original及其他物理参数；下一唯一F+1业务帧回读确认，不借准备2–4帧偷推进。

初始化只用每车初始逐轮投影得到的μ合成一次动力学目标，沿用原有2–4帧参数确认；确认期间不再调用动态倍率更新、不改变原判据。最后初速度确认帧必须重新逐轮定位，若有效μ与初始用于动力学的μ不同则明确拒绝整单并进入已知归属清理，不循环重新准备。准备证据分别保留初始输入帧、实际参数确认帧及最后观测位置。READY后的每次业务输入帧F才使用新逐轮更新策略，写一次并在唯一F+1读回，无额外推进。

同类缺陷修正：`authoring_transaction._native_signature`原把原生`WheelPhysicsControl.location`（1.0世界米）和`position`（0.9.16世界厘米）等动态观测混入完整物理恢复签名，移动后可能误拒恢复。增加可恢复配置签名仅排除已确认的只读轮心`location/position`及单独校验顺序的`wheel_index`，保留其余全部原生配置字段；新增两版本移动轮心后恢复回归，不降低配置恢复门禁。

support2准备与逐帧新增`roadGripFrame/2`证据：输入F/应用F+1、原件/世界/摘要、逐车nativeID/resourceSHA、逐轮world中心/投影/区间/μ/来源/前目标/目标/实际读回，physicalContactVerified=false。平台独立重算区间与目标后归档，不只信passed；support1字段不变。清理同原事务恢复完整physics、天气及世界设置并核对两帧无残留。未知apply/tick保owner、无重发。证据预算仍64KiB，超限修改前拒绝，不扩大容量。

交通灯阶段4只核已有XODR位姿/静态模型能力，原生相位/控制车道未定义或未接入继续明确标识。不得猜测signal validity或以可生成同名Actor宣称原生灯控通过。

## 文件/函数/验证落点

| 范围 | 允许落点 | 门禁 |
|---|---|---|
| 道路与标准导出 | 模块`roadgen_*`、`road_routes.py`、`xosc_export.py`及确有必要的材料校验/工具测试；精确scope见stage4-road-scope.md | 锁定六模板实物+连接/信号/标线/附属道路；外部XODR拒坏原件；分段材料权威导出闭包、XSD/esmini复读；不弱化原导出校验 |
| 分段等效运行 | 新runtime分段grip纯索引/事务；现`native_dynamics`最小expected更新、`authoring_transaction/backend`、平台`authoring_execution/engine_gateway/gateway_execution/archive`及测试 | support1旧hash/行为不变，边界/邻接/逆向/各轮跨段，错帧/漂移/失联/未知/恢复，实际跨包回执互验；无第二tick |
| 共享真源 | root维护`authoring_run_contract.py`、机械发布工具及必要纯材料契约快照 | plan1加法支持域，旧版本逐字节保持，新分段与原件一致；发布check |
| 编辑交互 | `SceneComposer.vue`、`sceneComposer.ts`、`SceneViewport.vue`、`sceneViewport.ts`、`ActorEditorDialog.vue`及相关测试；精确scope见stage4-editor-scope.md | 群组完整原子命令、取消不写、一次手势一次history、路线/行为/保存重开及TX不回退 |
| 浏览器性能与报告 | 一次性仓外隔离服务/显式许可本地样本；阶段4 evidence、design/report及progress/matrix | 真实100Actor/相同质量测量与截图，不能用fixture物理真实性冒充native能力 |

原spec未定义的新行为/灯相位/材料接触API不自行添加；缺许可证/真实引擎证据如实未接入。CARLA真机窗口及受信部署不提前使用。清单外必要修正先登记原因/事实/影响。
