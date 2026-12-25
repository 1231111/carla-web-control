# 建模权威资产与任务冻结验证

本轮将建模发布接到主平台现有 ActorAsset 资源集合、GLB 原件存储和完整包存储。建模本地目录保留制作/作业及交付回执，不作为已发布资产的权威库。正式运行仍受原蓝图、审核、动力学和世界写入门禁限制。

## 完成的代码

- `api/app/modeling_platform.py` 固定主平台地址核验既有用户凭据，分角色准入，不信任裸用户名。发布前检查批准交付摘要、完整成员、许可、真实碰撞包络及坐标；发布预期身份先交调用方持久化，再上传 GLB/完整包、登记 ActorAsset，独立读回精确资产、GLB、ZIP。已占用身份只可核对，不覆盖；未知结果仅按原操作对账。
- 主平台 `actor_asset_bundles.py` 复用唯一内容寻址包库，新增完整建模交付子型；`modeling_asset_package.py` 独立检查 ZIP 结构、成员、逐项摘要、实际 GLB、FBX、复读结果、许可和设计动力学快照。不把轻量几何检查冒充旧 Blender 审核或原生引擎验证。
- ActorAsset 和制作 Actor 的 `blueprintId` 可缺省/null，表示真实但尚未映射的设计候选。不生成伪蓝图。普通旧场景仍不能缺模型，正式标准导出及原生绑定明确报告缺蓝图。合同已通过发布工具机械同步到平台与运行时。
- 绑定要求既有场景/同种类 Actor、文档基线摘要，可选既有草稿任务及 `expectedTaskUpdatedAt`。先核对全部目标再写；场景条件更新、发布版本、任务冻结逐相位独立读回。相位先持久化，部分完成不假回滚、不自动重发。
- 平台 `modeling_binding.py` 只编辑尚未执行的草稿任务，复用 `test-tasks` 集合。冻结真实场景版本、精确资产配置、GLB/ZIP 摘要及坐标证据，标记 `executable=false`。任务摘要和历史保持独立；原 Run 入口明确拒绝候选任务。

## 实际隔离 HTTP 验证

平台 `127.0.0.1:58620`、编辑器 `127.0.0.1:58621` 使用全新仓库外临时存储；测试凭据仅外置受 ACL 限制文件，未写入本报告、代码或日志。执行配置关闭，网关指向不存在的隔离端口；生产服务与 CARLA 未操作。

三类模型由浏览器从零生成、审核、发布并分别读取实际 GLB/完整包。使用这些真实产物，经正式 HTTP 新建组合场景并读回，随后绑定既有草稿任务。绑定操作完成场景新版本发布及任务持久化，冻结三类资产各 v1 与原件/包摘要，`executable=false`。

再通过平台正式资产更新入口，仅将车辆资产名称修订至 v2。独立读取旧 v1 仍一致；已绑定任务的文件字节和 HTTP 返回完全未变。尝试为该任务创建 Run 返回 409 `engine_blueprint_missing`，运行状态保持无 Run、无 RunRecord。

证据：[绑定 HTTP 回执](evidence/modeling-stage3-bind-http-2026-12-23.json)、[精确版本冻结与正式拒绝](evidence/modeling-stage3-freeze-2026-12-23.json)。三类浏览器截图与实际生成证据由本轮前端报告单列。

追加六类真实 HTTP 负例：不存在的场景、Actor、任务，错误文档摘要，过期任务时间戳和错误原件摘要，分别返回 404/409，均明确 `outcomeUnknown=false`；前后场景 GET 完全相同，任务文件字节不变。见[拒绝与无写入证据](evidence/modeling-stage3-negative-http-2026-12-23.json)。

组合场景实际显示时发现旧前端将所有完整包限定为 `blender-profile`，阻止本轮明确的已签核 `manual-review` 建模来源。平台只对真正经新建模包验证器核验的完整包透出 `productionBundle.contract=aw-hil.modeling/1`，前端仅此子契约允许绑定当前包摘要的 `#manifest.json;review:<deliverySha256>` 来源；既有 Blender 包检查不放宽，不伪装旧审核。

## 定向回归

建模平台边界与真实平台 Registry/FileStore/BundleStore 集成 15 项通过。涵盖唯一凭据、viewer 拒绝写入、平台超时不重发、完整包登记/精确读回、重复发布仅读取、写前回执落盘失败无平台写、场景与草稿任务持久绑定、旧任务拒改、仅 GET 对账以及缺蓝图正式门禁。

旧文档中“缺 blueprint 必须拒绝”的断言仅按新候选契约调整；许可、来源、碰撞、四项只读物理参数仍保留全部拒绝断言，追加正式引擎绑定缺蓝图拒绝。

平台资产包、资产、动力学及制作合同定向复验 77 项及 110 个子断言通过；2 项既有 `AuthoringExecutionTests` 因 gateway Mock 不能 await 及旧 authoringPlan 形状继续失败，与已登记基线一致，未改变判据。整体模块门禁由主报告汇总。

## 未验边界

候选未完成 UE 蓝图/PhysicsAsset、Cook/Pak 部署及原生 Actor/物理回读。设计动力学快照保存在同一完整包内，未套用其他车型的正式档案。GUI 建模回传、生产服务部署、跨机长时运行与 CARLA 执行分别验收；本报告不以软件冻结替代这些证据。`engineVerified=false`、`productionAccepted=false`。
