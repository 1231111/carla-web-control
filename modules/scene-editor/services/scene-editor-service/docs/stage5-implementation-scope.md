# 阶段5实施落点冻结

基线 `31aabe6`，延续用户阶段0–7冻结设计；不重做已完成阶段，不部署8010，不操作CARLA世界，`productionAccepted=false`。

## 事实偏离与最小修正

- S5-D01：`ActorAssetRegistry.update` 复制最新元数据却未归档/清除 `engineAssetBinding`，`get` 也将最新元数据投射到旧版本。修正为精确版本归档、读取与启动验证，新版本不得继承审核。
- S5-D02：已有Blender自动报告和人工坐标声明，缺少独立人工质量审核。以服务端资产版本元数据加法扩展质量审核，审核者由平台既有权限服务解析，客户端创建/更新资产不能自报审核结果。质量审核、原生绑定、最终生产签收分开。
- S5-D03：资产的既有 `openScenario` 目录已有严格字段契约，创建页面没有完整填写入口。补表单，不修改目录语义，不提供猜测标定值。
- S5-D04：环境变量未配置不代表本机无Blender/三样源文件；仓外既有锁定工具与预研证据须逐文件摘要复核后隔离重跑，旧报告不能代替当前复验。
- S5-D05：`blender_executable` 仅文件摘要检查不构成真实版本探针；现独立Popen清理也须复用阶段2进程树所有权门禁，未知清理不得释放槽或删除原件。
- S5-D06：精确 `31aabe6` 仓外复现共享材料索引源与发布副本不一致，阶段5机械重发布这一个阶段4后续修正；不手工维护副本，不改道路算法。原始3项平台基线失败保留，修发布后重新核对。
- S5-D07：平台资产契约原本允许缺少动力学档案的待接入车辆，前端却一律要求既有两车型档案，阻断新车型候选登记。对不支持的蓝图明确允许登记为待接入资产，不借用其他车型档案；正式运行仍要求精确原生与动力学绑定。已支持车型保留原必选条件。
- S5-D08：`api/app/tool_routes.py:70 _blender_status`仍通过独立`_version/subprocess.run`读取首行，绕过阶段5制作/探针共用配额、有界双流、build核验及未知清理门禁。经主代理授权补同类入口：复用`blender_pipeline.blender_status`，保持工具列表status契约，busy或清理未知映为unavailable，不启动另一探针；删除仅此入口使用的旧`_version`，补`test_tool_routes.py`回归。

## 文件/函数/测试

| 子项 | 允许落点 | 门禁 |
|---|---|---|
| 平台精确版本/质量审核 | `services/platform-api/app/actor_assets.py`、新增纯审核校验文件、`authoring_execution.py`、相关资产/冻结测试 | 版本不串审；新版本清除审核；许可证/原件/帧/包/动力学变化拒绝复用；缺人工批准不能正式冻结；公开创建不能自报原生绑定 |
| Blender工具及真实样本 | 模块 `api/app/blender_pipeline.py`、`blender_routes.py`、`tool_routes.py:_blender_status`、`tools/blender/*`、相关测试及证据 | 精确SHA+实际版本探针；进程树/超时/取消/单槽；真实车/人/灯三profile及缺件负例；自动报告不算人工审核 |
| Web审核入口及资产库 | `assetTypes.ts`、新增审核客户端/弹窗及测试、`AssetLibrary.vue`、模块`asset_routes.py`代理与测试 | 精确版本审核，读回确认；未知写入锁及只读核对；原件许可可复核；审核与原生接入分别显示 |
| 资产目录表单 | 新`OpenScenarioVehicleFields.vue`、`VehicleActorDialog.vue`及测试，通用登记页复用 | 性能/轴几何/来源可填且空值拒绝；四项封存只读；不扩大底层动力学支持集 |

清单外必要修改先登记。真实UE蓝图生成、PBR导入映射、碰撞/物理回读、道路原生信号仍按真实能力记录，缺失不放行；待人工模型审核和GPU窗口时只请求具体缺失的决定。完成本阶段软件回归、类型/隔离构建、证据和本地提交后报告门禁，阶段未通过不冒充完成。

## 人工审核加法契约（实现前冻结）

`POST /api/v1/resources/actor-assets/{id}/versions/{version}/quality-review`（模块网关同后缀）：请求仅 `expectedLatestVersion`、`expectedContextSha256`、`decision`（approved/rejected）、`checks`（parts/rig/collision/pbr/frame/license，各passed/failed，非行人rig另可not-applicable）、`reference`（1–2000字依据）。批准须全部通过，拒绝须至少一项失败。

服务端按精确版本配置、帧、候选包、动力学摘要计算 `qualityContextSha256`；回执 `aw-hil.actor-quality-review/1` 包含 assetId/version/contextSha256/sourceSha256/bundleSha256/decision/checks/reference/reviewer/reviewedAt/sha256，且 engineVerified/productionAccepted 均false。审核者来自既有平台鉴权，不由提交字段指定。每版回执不可变；同身份同请求只读核对，异请求409，新版清空旧审。GET返回上下文摘要和精确审核回执。阶段7之前身份只用于隔离功能验证，不称产品受信身份已完成。
