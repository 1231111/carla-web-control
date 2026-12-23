# 阶段5平台资产质量审核与精确历史

基线 `31aabe6`，按 `stage5-implementation-scope.md` 冻结范围实施。平台仍使用唯一资源 registry 和管理存储；没有新增数据库、世界写者或原生模型审核接口。现场8010、CARLA世界和真实人工批准均未操作，`productionAccepted=false`。

## 完成项

`ActorAssetRegistry` 修复两种串版问题：新版本把旧 `engineAssetBinding/qualityReview` 完整归档并清除新版本继承；精确 GET 从所选历史取审核、原生绑定和 `updatedAt`，不投射最新元数据。启动和后续读取同时校验每个版本的已有原生绑定及人工回执；损坏档案失败关闭，保留身份，不迁移或生成批准。

新增独立人工质量审核 `aw-hil.actor-quality-review/1`。`POST /api/v1/resources/actor-assets/{id}/versions/{version}/quality-review` 仅接受最新版本 CAS、服务端上下文 SHA、批准/拒绝决定、六项人工检查和依据；身份由既有权限回调解析，时间、摘要和回执由服务端产生。公开创建/更新资产继续拒绝客户端 `qualityReview/engineAssetBinding`。

分件、骨骼、碰撞、PBR、坐标及许可必须逐项检查；只有非行人骨骼可注明不适用，依据不能为空，分件不能省略。批准必须全部通过，拒绝必须指出失败项。自动 Blender 报告和坐标声明都不能代替人工决定。每个精确版本仅一张不可变回执；相同身份和请求只读核对，其他决定需新版本。

审核上下文每次由权威记录重新计算，闭合规范化配置、完整坐标声明、完整制作包 descriptor 和车辆动力学摘要。GLB、许可、碰撞、坐标、包或动力学改变均不能借用旧审核。草稿保存和结构预览沿用原 `placementReady`；正式冻结额外要求精确 `qualityReview.decision=approved`。`formalReviewReady` 只是资产本版本审核门禁提示，不是独立 Run 许可。

HTTP 审核先持久化 required 的 `quality-review-admit` 审计，再通过同一个同步 registry 落盘回执。审计记录明确是准入尝试，绑定目标、上下文和回执 SHA；不是落盘成功声明。审计失败或未接入时回执不写入，重试也不能绕过；落盘失败不能返回成功。无副作用的幂等核对不重复审核或审计。

## 文件与契约

| 文件 | 作用 |
|---|---|
| `services/platform-api/app/actor_asset_reviews.py` | 纯上下文/回执/请求校验，保留原五字段 native binding |
| `services/platform-api/app/actor_assets.py` | 精确历史、server-owned 审核、严格权限/CAS/准入审计/读回 |
| `services/platform-api/app/authoring_execution.py` | 正式冻结独立要求质量批准，保留共享计划格式 |
| `services/platform-api/test_actor_asset_reviews.py` | 审核、漂移、历史、权限、审计及持久化负例 |
| `services/platform-api/test_authoring_execution.py` | 显式隔离审核 fixture；历史不再手工补救漏归档 |
| `docs/evidence/production-completion/stage5/stage5-isolated-samples.py` | 仓外临时双服务/真实候选登记脚本，禁止自动批准 |

共享 authoring-plan/native binding wire 未扩展；`ActorAsset` 配置、四项封存参数及既有场景保存语义不变。S5-D06 的道路64 lane限制只由主代理机械发布既有源，见 `contract-publish.json`，不属于本审核模型变更。

## 测试与基线

定向资产、制作包、坐标、缓存、实际双进程重启、场景集成、车辆动力学和 authoring 冻结/网关/生命周期最终144项通过，其中新增审核23项，原始日志见 `docs/evidence/production-completion/stage5/platform-quality-final.txt`。新增审核覆盖未知字段、自报身份/native、逐项检查、行人骨骼、拒绝、版本/CAS、同请求核对、上下文漂移、精确历史、启动损坏、落盘失败、required 审计失败重试及缺审计服务。

扩大回归最初158项中155通过、2失败及1错误。用精确 `git archive 31aabe6` 在临时目录复现原3项失败；脚本和原始输出为 `platform-baseline-recheck.py/.txt`。其中发布快照过期经主代理机械发布已修，复跑3项现在1通过、仅余 `test_authoring_contract.AuthoringExecutionTests` 两项原有 setup 失败：预检实际比旧断言多 `gateway_available/simulation_snapshot` 失败。原断言未改，未声称全平台通过。复跑日志 `platform-contract-after-publish.txt`。

首次根虚拟环境插件元数据扫描出现 `UnicodeDecodeError(0xff)`，导致启动失败；后续测试进程显式 `PYDANTIC_DISABLE_PLUGINS=__all__` 后执行，没有修改依赖或运行服务。Python编译和所改文件 `git diff --check` 通过。

## 真实三样的隔离登记

读取本轮真实 Blender 根 `production-completion-stage5-blender-20261222T100056Z` 的车、行人、灯三包，使用真实平台 HTTP 上传、登记、精确版本 GET 和原GLB/ZIP逐字节独立读回。管理数据和文件仅落仓外 `C:/Users/abc/.codex/scene-authoring-program/stage5-ui`；二进制不进仓库。

所有样本 `qualityReview=null`、`formalReviewReady=false`、`engineVerified=false`，蓝图显式 `unmapped.stage5.*`，不把 CarConcept 冒充 Tesla 原生模型，不套用动力学或猜性能/轴几何。包保留完整来源署名、许可、改动和限制。浏览器临时服务显式测试 admin 中间件、环回随机端口、引擎执行关闭，不能当产品受信入口。原始登记结果见 `isolated-samples-launch.txt`。

## 未完成与风险

阶段7以前既有 `X-AW-User` 不构成受信人工审核身份证明，本轮只验证软件和隔离测试身份；不能把勾选或自动报告算作真实签核。许可仍需人逐项确认权利依据，当前没有代签。

平台创建/任务预检从权威 registry 冻结质量门禁；initialize 在任何 prepare 发送前，再由 `authoring_inputs → verify_frozen_plan → freeze_authoring_plan` 重读原件和质量回执。共享计划没有携带质量回执，其 planHash 也没有覆盖回执，所以运行时无法仅凭跨平台移交的计划独立证明人工审核。当前正式 HTTP 路径依赖受信平台解析器；跨平台可移植审核证据和阶段7受信部署仍需单独处理，本阶段不改冻结 wire。

真实 CARLA 模型导入、原生蓝图、碰撞/物理回读、道路信号控制器/车道/相位，以及 GPU 端到端运行仍未验。原五字段 `engineAssetBinding` 仅校验既有记录格式与原件/蓝图绑定，没有新增凭客户端 evidence SHA 批准的路径，不能证明现场已经有 native evidence。

资产 retire 的引用保护仅据既有扫描实际覆盖范围陈述，未新增或宣称全面扫描所有 Task/Run frozen asset 闭包。版本审核元数据存于唯一 registry，不扩展该项范围。
