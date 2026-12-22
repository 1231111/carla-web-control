# 阶段6：前端产品化实施落点冻结

基线 `28590ad`；阶段5软件验证已报告，真实人工签核/UE与CARLA原生能力继续独立待验。不换架构/契约、依赖、世界写者或权威存储，不部署8010。

## 事实缺口

- S6-D01：场景设置只能保留却不能填写已有 `openScenario/nativeWeather`，因此用户无法在当前页面准备可导出/正式预检的完整环境。新增纯表单，默认空、不从基础天气猜值，apply沿既有模型校验，失败不触发材料派生或关闭。
- S6-D02：当前草稿保存不等于新增不可变版本，主编排页没有权威导出入口。新增明确发布当前已保存草稿为版本的操作（复用 `publishComposerDocument`），导出弹窗从主平台列出并明确选择精确版本，只发送身份与选项。未保存编辑不包含在旧版导出中，必须明确提示；未知/迁移/在途状态禁止换源与提交。
- S6-D03：工具页候选登记的本地布尔锁可在换候选/重开时消失。复用已有有界事务登记与只读精确版本/原件/包核对，未知不重发，不以替换候选解除锁；不增加第二资产库。
  同类必要修正：`AssetLibrary.save/retire`也只有布尔在途状态，未知失败后可直接再次提交。通用登记/升版与退役补同一有界会话事务和精确版本只读对账；不会自造未提交的frame，退役对账核对平台状态/版本，不用active-only预览把退役状态误判失败。
- S6-D04：道路工具实际可返回busy，Web状态契约不接受导致整页错误。只加占用中显示，不改变后台配额/状态机。
- S6-D05：行人/灯制作入口不清，未知车型提示可以建档与实际不支持矛盾。按既有profile提供中文制作入口，未知车型明确待接入，保留许可证原文/工具名/文件格式及技术标识。
- S6-D06：打开场景弹窗缺少初始焦点/键盘焦点围栏，兼容管线说明直接显示历史英文状态且未突出旧入口。补有限焦点管理和兼容边界/中文状态，不重做列表/分页或修改旧数据含义。
- S6-D07：独立复验确认`/validate`、`/bundle`、`/esmini`各次重新编译时，`xosc_export._generated_at`以当前微秒时间生成不同XOSC SHA；同一权威版本校验后下载被严格SHA门禁拒绝，已受理作业也可能因输入摘要不同而成为无编号unknown。经主代理授权最小修正`api/app/authoritative_export.py:ExportLibrary.resolve`：从权威不可变版本`createdAt`读取带时区真实日期，转换固定UTC `generatedAt`，缺失或无效整单拒绝。保留纯CLI现有默认，不以环境日期或epoch猜生成时间，不放松前端SHA。相关fixtures仅补明确协议时间；新增缺/坏时间、时区归一及真实HTTP跨validate/bundle/esmini/兼容URL同XOSC字节/SHA回归。

## 允许文件与验收

| 子任务 | 文件/函数 | 验收 |
|---|---|---|
| 环境字段 | 新`SceneEnvironmentFields.vue`、`SceneSettingsDialog.vue`及测试 | OSC日期/云/太阳/能见度/表面缩放与有来源原生天气完整可填；空值/范围/时间冲突拒绝；旧值不漂移；取消/只读/单次apply |
| 精确版本发布与导出 | 新`exportClient.ts/SceneExportDialog.vue`及测试，`SceneComposer.vue` | 主平台版本选择，草稿发布现事务/未知门禁；validate/bundle/esmini仅身份；有限流下载/摘要/ZIP复核；分级结果绑定版本；job有ID只GET原ID，无IDunknown跨弹窗保锁；取消仅请求直到cleanupConfirmed |
| 权威导出时间稳定性 | `api/app/authoritative_export.py:ExportLibrary.resolve`及相关API fixtures/tests、export routes组合测试 | 权威版本createdAt为唯一生成时间依据；无时区/缺/坏值拒绝；同版本跨路由字节/SHA一致，前端严格摘要不变 |
| 制作/资产入口与工具事务 | `AssetLibrary/BlenderAssetDialog/VehicleDynamicsSelect/VehicleActorDialog/ToolStudio.vue`、`toolIntegration.ts`及测试 | 车/人/灯明确制作入口；中文用途/真实状态；未知登记关重开仍锁且只读核对；原件/包/许可保持；1920/640不挤压 |
| 弹窗键盘及兼容提示 | `OpenSceneDialog/PipelineStatus.vue`及现回归 | 焦点进入/围栏/返回；历史状态中文，兼容页不充当新版导出/运行结果 |
| 交付验证 | 既有`tools/editor.py`与必要测试、README/指南/文档及证据 | 主仓外两包安装/构建/启动；类型/生产构建；逐页实际截图与API读回，保留既有失败及未验声明 |

导出结构/XSD/esmini/ScenarioRunner分开标记；HTTP200或总passed不可冒充所有层通过。job URL只接受既有同源固定路径，输入SHA绑定所选版本；断网不重试写。四项封存参数、μ等效、人工审核和原生绑定门禁不变。仅用户可见动作中文，标准字段/工具/许可证/蓝图/证据原文不改名不伪译。清单外必要修改先登记。
