# 缺口一实施前独立只读门禁审查

结论：精确版本闭包、未验资产拒绝及标线正式阻断已有软件实现；**编辑器官方资产场景正常保存→原版本发布→同版本正式Run尚未闭环**。旧公开失败证据只到缺主车的保存前置422，不是完整未验证资产冻结负例。必须补来源感知的最小通道；不需要制作新内容包，不能把官方新版本替代原编辑版本，不能把自制资产被阻断写成内容包通过。

本审查读取总规格V1.2.95及其§78.42–78.47、旧参考规格、当前progress/assumptions/requirements-matrix、[旧公开API失败报告](../four-gates-20261225/gap1-public-api.md)、[既有门禁实现报告](../ai-exam-20261225/closure-v2/gap1-editor-run.md)及下述代码/当前存储。只读运行一次纯合同构建探针，无HTTP、账户、服务、CARLA或业务数据写入；未改产品源、测试或判据。`productionAccepted=false`。

## 已实现与边界

| 门禁 | 当前源行为 | 状态 |
| --- | --- | --- |
| editor完整文档保存/发布 | SceneDocument要求唯一vehicle ego；文档封套SHA和兼容投影双向校验；主平台唯一scenario/versions写者，If-Match及发布后原件读回 | 已实现，当前资产目录不足以走完整新场景 |
| 不可变精确版本 | exam.resolve_scene先按scenarioId/versionId匹配唯一editor发布版本；缺失只按同ID/version查官方记录，不取latest、不按同名匹配；已有editor版本闭包失败不会fallback官方 | 已实现 |
| 冻结和启动重验 | 冻结重新resolve闭包，不接受客户端engineVerified或旧预检；启动比较冻结plan，资产get按精确version/history复读，不被latest替换 | 已实现，软件负例覆盖；真实页面新版本不替换旧任务仍待本阶段证据 |
| 自制资产正式资格 | 保存只核真实原件/精确版本/坐标/动力学；正式freeze另核qualityReview、服务端engineAssetBinding、carlaContent同包和qualification，不接受蓝图名或GLB预览代替 | 已实现，真实完整场景freeze负例未闭环 |
| 标线原生语义 | authoring._support在资产解析之前明确road_marking_runtime_not_integrated，阻断整个依赖场景；nextStep要求显式处理标线及其依赖判定，禁止静默忽略 | 已实现合同负例；无当前真实登记标线完整保存发布负例 |
| 明确官方原生场景 | 独立official-native-source和official-scene-plan锁定原生目录完整元数据、地图/天气及CARLA默认物理；不会给custom GLB原生资格 | 官方发布→freeze→Run链已验证，但不是原editor版本链 |

关键源：`modules/platform/services/platform-api/modules/platform/modules/tasks/api/exam.py`（resolve/preflight/freeze/start）；`tasks/domain/authoring_execution.py`（freeze/verify_frozen_plan/_support）；`resource_library/domain/actor_assets.py`（get/validate_scene）；`scenarios/domain/authoring_document_v1.py`与`api/router.py`（封套、版本）；`modules/scene-editor/services/scene-editor-service/api/app/document_routes.py`（保存发布后精确读回）。

## 当前真实负例到达哪里

当前模块内ActorAsset记录只有 **aw-hil-traffic-light-design@1**，kind traffic-light、blueprintId null、engineVerified false，缺qualityReview、engineAssetBinding、carlaContent。没有可供制作场景作唯一ego的登记车辆。

旧公开API报告的validate与create都在SceneDocument“场景必须且只能有一辆主车”返回422，前后没有新scenario/version/task/run。历史City Intersection Cruise的预检仅authoring_document_missing。两者证明前置校验有效，**不证明一份完整制作场景已保存、发布后在正式freeze因未验证资产失败**。

现有测试中标线用`not-substituted-marking`合同引用、未验证车用软件夹具。它们证明代码拒绝正确，但未在唯一生产存储中创建合法完整制作版本，也未做正常公开冻结业务操作，必须保持fixture分类。不能把灯改成ego、伪造车辆/标线Asset ID、改旧业务数据或用同名官方模型补出通过。

## 必须修复的来源混淆

当前`official_actor_manifest`只按blueprint/nativeBinding匹配nativeSource，原样保留任意assetId/assetVersion；`build_official_scene_plan`在缺assetDigest时补原生manifest摘要。公开official_publish直接调用此构建器，没有核对ActorAsset ID是否已属于自制库。

纯函数只读探针已确认：读取已归档真实nativeSource和官方文档副本，将ego改成`assetId=aw-hil-traffic-light-design`、assetVersion1、kind vehicle、blueprintId vehicle.tesla.model3，移除assetDigest；构建器接受，并保留该真实自制灯ID@1、补原生摘要`33ee2235d7efbcbbf78d769d4660c1d30d6c1ef8bfaa49a696769bd444d0df61`。没有发布该探针，不存在探针Run。虽然plan标明官方来源，**同一自制资产ID的种类/原件语义已被另一路径洗成官方车辆**，新通道不能继承这种混淆。

最小要求是服务器可验证的官方原生引用与自制ActorAsset分界，禁止只因blueprint存在或assetDigest缺省就降格为官方；至少拒绝现有自制库ID混入official入口。官方引用可用服务器生成并验证的确定性ID/原生manifest版本，不能只靠UI前缀或客户端声明。既有已封存官方Run不回写，旧版本须按自身已冻结语义读取。

## 必要最小接线与验收

1. 在现有资产读取/场景保存端口增加明确的官方原生目录投影，复用已验证nativeSource；保存器分别校验官方引用与自制原件，不把官方metadata当GLB文件。保留完整位置、路线、触发、行为与判定。混合场景可以正常存草稿/发布，但不因此获得运行资格。
2. 正式resolve直接读取**同一editor scenarioId/versionId**的完整文档和SHA，使用其精确身份构建官方原生运行闭包，冻结原文及来源；start同版本复验。不能调用现official_publish重新生成另一对UUID作为原编辑版本的证据。当前OfficialScenes.publish每次创建新scenario/version，不能单靠复制文件导入补该缺口。
3. 对混合官方ego+现有自制灯版本，先正常保存、发布；正式freeze按灯的精确ID@version拒绝（可能首先quality缺失，或专用engine未验证诊断），回执给下一步，task/run集合不增长。此负例通过仅表示门禁有效，自制资产仍未接入；不制作内容包。
4. 对真实标线原件不足如实保留“未验证”。既有软件合同仍必须覆盖含标线及依赖判定时阻断，不得以伪登记或保存前schema422冒称真实完整负例。正式通道发现标线时应维持明确的road_marking_runtime_not_integrated原因，不以一般官方kind错误或静默删对象替代。
5. 普通operator页面完成官方资产场景编辑保存→发布→选择原精确版本→冻结→真实CARLA正式Run→同Run评价/归档/可播放回放；所有文档/plan/version/hash可逐层核对。另发布后编辑或发布v2，确认旧冻结仍指v1；错误version请求必须404，不能latest替代。

待新实现与实际普通用户证据到齐后再做第二次只读复核。本报告不将缺口一设为通过，也不进入超车/四车或建模内容包支线。
