# 阶段5：建模与资产闭环报告

基线 `31aabe6`。本阶段完成可验证的软件制作/登记/人工审核门禁，真实新样本制作与平台原件读回通过；人工签核、UE/CARLA原生映射与物理回读仍未完成，不能称三样已正式运行。`productionAccepted=false`。

## 做了什么

- Blender以锁定文件SHA和实际版本/构建探针决定就绪；`/tools`与制作共用执行槽、进程树所有权、有界双流、取消/超时及未知清理隔离，不以退出零或线程结束冒充成功。
- 三个真实输入分别重跑无头制作、分件/骨骼/碰撞/PBR/坐标检查、GLB/FBX独立重导入和ZIP成员/CRC/SHA复读。18类真实错误输入按预期拒绝。
- 在平台唯一资产记录/历史内增加独立人工质量回执；服务端闭合配置/原件/坐标/制作包/动力学摘要，审核人来自平台解析，审核不可覆盖。公开登记不能自报审核或原生绑定。审计准入必须先成功，审计失败不能靠重试绕过。
- 修复新版本继承旧原生审核、旧版本读取投射新元数据的问题；旧审核归档，新版必须重新审核，启动/正式冻结重新校验精确证据。正式Run缺人工批准或原生精确绑定继续拒绝。
- 中文人工审核弹窗逐项检查并提交后独立GET核对；未知写入保留目标，重开仍锁且只读对账。新增车辆标准导出目录表单，不猜性能或轴几何。未支持蓝图可登记为待接入候选，禁止套用Model3/Patrol档案；既有车型仍要求精确档案。
- 机械重发布阶段4材料索引64车道上限修正，源/副本/manifest一致；原始快照失败保留，不手改发布副本。

## 文件与接口

精确落点见[实施范围](stage5-implementation-scope.md)。平台新增 `actor_asset_reviews.py` 并修改 `actor_assets.py/authoring_execution.py`；模块修改资产代理、Blender编排/状态、资产库/车辆向导，新增人工审核客户端/弹窗和标准车辆目录组件。相关测试、报告及证据随本阶段保留，未修改现场数据、CARLA世界或8010。

新增审核POST `/api/v1/resources/actor-assets/{id}/versions/{version}/quality-review`（模块网关同后缀）；请求仅最新版本条件、上下文摘要、决定、六项检查及依据。GET增加上下文摘要、精确审核回执及 `formalReviewReady`，后者仅是审核链提示，不能替代Run预检。既有ActorAsset、原生绑定与共享运行计划格式保持。

## 验证与证据

| 范围 | 结果 | 证据 |
|---|---|---|
| 模块API全量 | 979通过、零失败、2个既有依赖警告 | `evidence/production-completion/stage5/api-final.txt` |
| 最后状态同类修正回归 | 182通过 | `blender-final-tests.txt` |
| 平台相关 | 144通过，含新增23项审核；另2项既有失败单列 | `platform-quality-final.txt`、`platform-baseline-recheck.txt` |
| 三真实模型制作/双格式/候选包 | 3/3通过 | `real-blender-results.json`、`blender-package-final-readback.json` |
| 真实错误输入与清理 | 18/18按预期拒绝 | `real-blender-negative-results.json` |
| Web/类型/生产构建 | 479通过，类型/生产构建通过；保留既有大chunk告警 | `web-final.txt`、`typecheck-final.txt`、`build-final.txt` |
| 实际HTTP三样登记与GLB/ZIP独立读回 | 3/3通过，全部待人工/原生映射 | `isolated-samples-launch.txt`，仓外`stage5-ui/seed.json` |
| 实际浏览器 | 三种原件预览加载；空审核拒绝；状态真实标注 | `browser-verification.json`、三类`*-preview.jpg`、`quality-review-empty-gate.jpg` |

所有简写证据路径都在 `docs/evidence/production-completion/stage5/`。三样大文件在仓外 `C:/Users/abc/.codex/scene-authoring-program/production-completion-stage5-blender-20261222T100056Z`，未混入提交或生产资源库。

## 已验/未验与后续

临时入口 [隔离资产库](http://127.0.0.1:54661/assets) 使用明确测试身份，仅供本机制作/页面功能验证，不是8010受信交付。三样蓝图为明确的`unmapped.stage5.*`，不假套原生车型；人工回执全部为空，审核页面由真实审核人决定。未审核/未许可/缺原生绑定的模型不能正式运行。

UE蓝图生成、UE PBR映射、原生尺寸/碰撞/物理、行人原生控制及交通灯道路/车道/相位闭包未验或未接入。共享运行计划不携人工审核回执，平台正式路径在冻结及发送前重新核对；运行时纯计划校验不能独立证明跨平台人工审核。详情见[平台报告](stage5-asset-platform-report.md)与[工具报告](stage5-blender-report.md)。四项封存动力学仍只读/未接入，μ仍是等效轮胎倍率。

按用户功能优先顺序继续阶段6界面产品化，样本人工签核与GPU原生窗口保留独立门禁；不因此放行原生运行或提前部署8010。阶段7可信入口形态与真机窗口需要真实决定时再询问，最终验收保持未通过。
