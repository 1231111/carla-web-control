# 场景编辑操作与统一拖拽实测报告

日期：2026-12-25。对应总规格 V1.2.85–V1.2.87、§78.38–§78.40。用户要求修复道路生成工具不可用、减少按钮堆积，并将拖拽覆盖道路、交通灯、斑马线、行人及所有现有 Actor 类别。本轮已发布到本机 8010；未提交、未推送。

## 完成项与操作

场景编排顶栏保留文件、工具、发布、保存；次要动作收进菜单，重复校验入口合一，模板改为选择器。菜单支持键盘/Escape、失焦收起及焦点恢复。空时间轴默认 44px，可展开；有事件时展开。三栏工作站和原保存、权限、未知结果对账保护保留，制作状态明确“不执行仿真”。

在左侧展开“道路库 · 拖入画布”，可把已保存 OpenDRIVE 原件拖入视口，平台独立复读摘要、几何和材料后以一次可撤销命令绑定。当前是单个路网引用，保留原 ENU 坐标；鼠标落点不平移整幅地图，也不拼接多个路网。道路制作页已有尺寸手柄触发真实 roadgen 重生成，此能力与道路库拖入分别验证。

在左侧展开“Actor资源库 · 拖入画布”，车辆、行人、骑行者、交通灯、障碍物、路面标线共用拖入、移动和航向操作。车辆先明确主车/交通参与者角色，其他类别沿用合法角色，重复主车拒绝。投放前重新取精确版本并核对来源摘要、原件 GLB、坐标和可用状态；落点来自实际摄像机射线与 ENU z=0 制作平面，不是道路表面/高架吸附。每次添加/移动/旋转各是一笔撤销事务。

拖拽只传严格的版本化引用，不信任 URL、几何或任意文件内容。只读、未知写入、导出未决、属性未应用、并发、超时/取消和过期异步结果均不改草稿。道路和 Actor 准备共用操作互斥、清理及有限期限。

## 本机工具、资产与真实 UI 证据

- 复用源码外既有 roadgen `0.47.3-dev.3`、Pyodide `0.28.3`、Node `v24.16.0`；32份锁定文件 SHA 匹配。通过现有 configure 工具写入被忽略的 `.local-tools.json`，没有安装依赖或修改系统环境。直路、弯道、十字、T字、环岛、汇入六模板均真实生成、校验、导出并逐字节一致，见 [roadgen-evidence.json](roadgen-evidence.json)。
- 浏览器改长度 120→160m；另拖尺寸手柄得到 135.83m，观察旧预览不可保存后重新生成，保存一份新的真实道路原件。SHA `3dd7e9d24ce36aa3915b4c9d4682232b90686791592f885ef469292ab858075d`、2104字节。道路库实际鼠标拖入、平台读回、渲染、一次撤销/重做通过，见 [road-drag-evidence.json](road-drag-evidence.json)。
- 本机登记库原为空。本轮只登记项目已有自主设计交通灯 GLB：`aw-hil-traffic-light-design@1`，1,025,272字节，SHA `55f7bbe4b85c8df78d611bdd03ab6a5a6c5e088e91557f765ed784016e0465c2`。已有来源、米制设计坐标及几何证据，正常上传/登记/精确版本原件读回字节一致。只授予制作摆放条件，`blueprintId=null`，没有新建模型或原生资格，见 [actor-source-evidence.json](actor-source-evidence.json)。
- 浏览器真实拖灯到 ENU `(-4.051215196652386, 8.755916220394909, 0)`；鼠标移动后 `(-3.06009045312968, 8.77349540660396, 0)`，再拖航向到27.5°。移动撤销/重做以及添加→移动→旋转三步撤销/重做均恢复精确位姿，真实 GLB 可见。六类软件交互验证与仅交通灯一类真实浏览器验证分开记录，见 [actor-drag-evidence.json](actor-drag-evidence.json)。
- 1920×1080中央视口1360×848；900×700中央视口450×408；时间轴44px，两尺寸均无文档横向溢出，工具栏在视口内。临时视口覆盖已重置。
- 后续针对截图重做资源行与工具条后，在1280×720再次真实浏览器复核。道路/Actor条目为紧凑两行，SHA显示前12位且完整值在title中；拖动握柄清楚，视口工具条靠左并采用窄分段样式。通过Ctrl点选两份真实交通灯Actor，在第一个Actor上实际拖动，两个ENU位姿同幅变化（Δx≈-0.581702m、Δy≈-1.482897m）；真实UI显示2个选中，单次撤销还原组事务，之后继续撤销两个临时添加命令到0对象。详细数字见[多Actor组拖证据](group-drag-evidence.json)。
- 独立验收草稿最后撤销到0对象、无道路绑定；未保存缺主车的无效场景，未修改保存校验。新原件与新资产留作可用资源，没有改写历史业务记录，没有创建 Run 或原生 Actor。

## 模型、接口与文件范围

新增独立静态类型 `road-marking`（含斑马线）。仅此类型允许且要求 `collision.shape=none`；其余类别碰撞要求不放松。真实原件、来源/许可、坐标和精确版本要求保持。完整制作文档保存/读回及平台、仿真已发布契约保真；未新增 HTTP 路由。XOSC 和原生运行对未映射标线明确拒绝，不静默删除或伪装障碍物。

修改/新增文件按所属模块列出，路径均相对于仓库根：

| 范围 | 文件 |
|---|---|
| 编辑器交互，前缀 `modules/scene-editor/services/scene-editor-service/web/src/` | `SceneComposer.vue`、`SceneRoadPicker.vue`、`AssetSelectionDialog.vue`、`SceneViewport.vue`、`sceneViewport.ts`、`sceneComposer.ts`；新增 `roadDragTransfer.ts`、`actorDragTransfer.ts` |
| 模型与登记 UI，同前缀 | `assetTypes.ts`、`sceneDocument.ts`、`AssetLibrary.vue` |
| 新测试，同前缀 | `roadDragTransfer.test.ts`、`SceneRoadPicker.test.ts`、`actorDragTransfer.test.ts`、`AssetSelectionDialog.test.ts` |
| 修改测试，同前缀 | `sceneComponents.test.ts`、`sceneExportComponent.test.ts`、`sceneViewportComponent.test.ts`、`sceneViewportInteraction.test.ts`、`assetTypes.test.ts`、`sceneDocument.test.ts`、`assetQualityComponent.test.ts` |
| 场景 API，前缀 `modules/scene-editor/services/scene-editor-service/api/` | `app/schemas.py`、`app/documents.py`、`app/export_readiness.py`、`app/xosc_export.py`；新增 `test_road_marking_contract.py` |
| 契约文档/清单，前缀 `modules/scene-editor/services/scene-editor-service/contracts/` | `actor-asset-v1.md`、`scene-document-v1.md`、`platform-v1.manifest.json` |
| 平台发布契约，前缀 `modules/platform/services/platform-api/modules/platform/modules/` | `scenarios/contracts/authoring_schema_v1.py`、`scenarios/domain/authoring_document_v1.py`、`resource_library/tests/test_actor_assets.py` |
| 仿真发布契约 | `modules/simulation/services/simulation-service/application/runtime/authoring_schema_v1.py` |
| 仿真未支持类型第二层拦截 | `modules/simulation/services/simulation-service/application/runtime/authoring_transaction.py`、`modules/simulation/services/simulation-service/tests/test_authoring_transaction.py` |
| 规格与证据 | `PRODUCT_SPEC.md`、`docs/assumptions.md`、`docs/progress.md`、`docs/requirements-matrix.md`、本目录报告与四份JSON证据 |

机器配置及既有受保护发布工具生成的 dist/marker 为本机运行产物，不把工具、凭据、业务数据或依赖纳入源码。工作区另有用户既有考试系统改动，不纳入本轮修改声明；登录修复见同级 [password-login-fix.md](../password-login-fix.md)。先前启动集成依赖未提交的考试系统，仍保留工作区中，未并入本次提交。

## 修改与验证对应

各组存在交叉，不累计成唯一测试总数。未扩大到无关模块全量测试，未改验收断言规避失败。

| 修改 | 已通过的定向验证 |
|---|---|
| 菜单/布局、道路与Actor拖拽、原件/保存/离页/渲染关联（上一提交） | 15文件265项 |
| 当前视觉/群组串联回归 | `AssetSelectionDialog`、`SceneRoadPicker`、`sceneViewportComponent`、`sceneViewportInteraction`、`sceneComponents`五文件111项；包含Ctrl+Shift两对象选择后单步群移、共同增量、相对间距、撤销/重做及资源显示摘要截断 |
| 标线资产、完整文档及登记组件 | `assetTypes.test.ts`83、`sceneDocument.test.ts`105、`assetQualityComponent.test.ts`10，共198项 |
| 场景API标线/封套/导出/运行拒绝 | `test_road_marking_contract.py`、`test_documents.py`、`test_xosc_export.py`、`test_authoring_run_contract.py`共136项，其中新增标线测试9项 |
| 仿真原生未支持类型拦截 | `tests/test_authoring_transaction.py`45项；新增2种情况验证现合同白名单拒绝、以及隔离替代上游准入后带approved绑定仍由事务明确拒绝；世界写入/生成/帧/天气/注册表均无副作用 |
| 平台资产登记与原件契约 | `test_actor_assets.py`38项及86子断言，临时目录和真实GLB夹具，与现场库隔离 |
| 机器工具配置 | `test_tool_configuration.py`2项 |
| 类型与发布 | `vue-tsc --noEmit`通过；真实Vite生产构建1774模块通过；保留既有大于500k分块提示 |
| Python与契约 | 9份相关Python编译通过（仓库外缓存）；既有 `publish-contract.py --check`通过；差异检查通过 |
| 最终第二层拦截源码 | 上述仿真2文件另行编译与差异检查通过；未重载8001，当前上游合同白名单已拒绝标线 |
| 本机回归 | 最终 `cmd.exe /c start_all.bat --check --carla-version 1.0`退出0，10端口全部ready |

最终前端测试日志：`C:/Users/abc/AppData/Local/Temp/aw-hil-actor-drop-final-20261225.txt`。场景API用已有仓库外测试环境并显式传入既有roadgen路径；平台测试的八类数据目录均指向一次性TEMP目录，避免现场目录锁与写入。

## 发布与运行保护

使用既有 Windows 场景发布工具 `prepare/ready` 完成类型检查、构建、旧 dist 备份和实际服务JS/CSS核对；最终入口 `index-CAmexPf0.js`，编排组件 `SceneComposer-D2B7YPoK.js`。最近一次旧包备份位于 `%LOCALAPPDATA%/AI-STAR/runtime/scene-editor-backups/44405f695af663826234-bobloja8/dist`。

已核对无Run/考试任务、世界空闲、无未完成建模作业，并验证进程的可执行路径、命令行和原生创建时间后，只重载8000/8010使新增契约生效。最终8000 PID38116、8010 PID32908；CARLA PID26184、8001网关PID38216及世界ID `14285400470314357154`保持。没有清Redis、改密码或重启引擎。

最终审查确认当前原生入口已由合同actorKinds白名单在事务构造前拒绝标线。本轮另在仿真事务本体补 `road_marking_unsupported`，即便未来上游准入改变且绑定已批准也不会落入通用静态生成路径；45项定向测试通过。此额外第二层拦截仅更新源码，保留现场8001不重载，下次受控启动加载；当前现场仍由既有第一层拒绝，未把未支持语义开放给运行。

## 未完成与风险

本机尚无已登记的斑马线/路面标线和行人素材，分类空态已实际核对；不能称所有类别真实素材已齐。当前统一机制覆盖现有六类，任意外部文件仍需经过原件登记、坐标和可用性校验。拖灯只改变制作位姿，不证明原生灯态；z=0落点不提供高架路面吸附。

本轮实际没有保存/重开带真实交通灯的完整业务场景（缺主车时原校验阻断），该链仅有针对完整文档与保存保护的软件回归。道路新原件确已持久化并独立读回。XOSC暂不支持标线语义，CARLA标线原生部署仍拒绝；车辆/行人/灯原生资格、地图导入、正式Run、真实性与既有生产门禁不由本报告放行。`productionAccepted=false`。

标书B1139第五章§2.4的“道路、交通参与者、环境要素的拖拽式添加与参数配置”引用仓库现有逐条原文目录与交叉映射；原DOCX提取文件当前缺失，不声称本轮重新读取附件，也不将道路/Actor切片标为环境等整条标书全项验收通过。

本轮软件和本机交互范围符合§78.38–§78.41，交付用户复核；本报告不等于最终生产签收。

## 用户授权本地提交及独立复验

用户在交付后明确要求“提交代码”。据此将场景编辑/统一拖拽和登录修复选择性暂存，未将此前考试系统实现、启动集成、机器数据、凭据和构建产物一并提交。共享schema、文档和事务文件按本轮内容拆分，以HEAD发布器从拟提交源重新生成平台/仿真副本与清单，而非直接使用混有前轮改动的现场清单。

将暂存内容导出到仓库外独立目录复验：场景Web18文件463项、场景API4文件136项、仿真事务45项、平台登录与资产54项及86子断言通过；主站登录组件与认证守卫/到期相关共18项通过。场景与主站均完成类型检查和生产构建，契约发布检查及暂存差异检查通过。主站保留既有背景图运行时解析和大分块提示。隔离树测试证明本次源码不依赖未暂存的考试系统代码；现场服务不因提交重启，不推送远端。
