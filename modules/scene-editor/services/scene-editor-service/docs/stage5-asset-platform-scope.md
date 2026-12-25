# 阶段 5 资产平台边界审计

本文先记录 `31aabe6` 的只读审计，再冻结阶段5平台落点；实施结果见 `stage5-asset-platform-report.md`。Blender 候选包、人工质量审核和 CARLA 原生绑定必须独立，缺少任一正式门禁均不得 authoring Run。没有操作现场服务、CARLA 世界或真实审核数据。

## 当前事实

审计基线的 `ActorAssetRegistry` 在 [actor_assets.py](../../../services/platform-api/app/actor_assets.py) 的 `_latest` 校验唯一权威记录、连续历史和每个历史版本的配置身份；`validate_loaded` 启动时只读失败关闭。已发现 `update` 漏归档、漏清除 `engineAssetBinding`，`get` 把最新绑定投射到历史，启动也不校验该字段。这是本阶段必须修复的串版审核缺陷。`delete` 实际是 retire，既有引用检查只可宣称覆盖其实际扫描到的场景/历史及通用资源引用，不宣称已经扫描所有 frozen Task/Run asset 闭包。

车辆动力学保护是独立闭包：`resolve_vehicle_dynamics`（约 30 行）按精确 `resourceId/resourceVersion` 读取 active 资源或历史并验证蓝图与配置摘要；registry 的 `_verify_dynamics`（约 114 行）将 `dynamicsProfileSha256` 固定在每个资产版本；`validate_scene`（326 行）再次检查精确版本、种类、蓝图、原件、制作包和坐标声明。四项封存的车辆参数由统一 `PhysicalParameter` 契约保留为 `read-only`/`unavailable`，不能伪装为运行时可写值。

原件和制作包有真实的边界。`ActorAssetFileStore` 通过 SHA 内容寻址、固定大小和原子发布保存原件；`ActorAssetBundleStore.validate_bundle`（[actor_asset_bundles.py](../../../services/platform-api/app/actor_asset_bundles.py):30）要求唯一四成员 `candidate.glb`、`candidate.fbx`、`candidate.manifest.json`、`report.json`，总解压预算 64 MiB，拒绝链接、ZIP64、前缀、额外成员和 CRC/摘要不一致。制作报告和清单要求 `status=passed`、许可证、尺寸、碰撞、坐标和物料映射字段，但硬性要求 `engineVerified=false`、`productionAccepted=false`（约 76–108 行），因此它们明确是制作结构证据，不是 CARLA 原生证据。

Blender 入口 [blender_pipeline.py](../api/app/blender_pipeline.py) 的 `blender_executable`（50 行）锁定可执行文件 SHA；`validate_package`（122 行）把源 SHA、profile SHA、许可证、Blender 锁、尺寸、碰撞和候选产物重新绑定；`package_candidate`（163 行）复验 ZIP 成员和字节；`register_candidate`（318 行）才向平台做一次候选登记。整条路径没有 CARLA 客户端、目标版本蓝图查找、原生 Actor 生成、`get_physics_control`/bounding box 回读或原生清理回执。

Authoring 冻结在 [authoring_execution.py](../../../services/platform-api/app/authoring_execution.py): `_engine_binding`（约 40 行）要求精确服务端记录字段：

```json
{
  "sourceSha256": "…",
  "blueprintId": "…",
  "targetCarlaVersion": "1.0",
  "reviewState": "approved",
  "evidenceSha256": "…"
}
```

`freeze_authoring_plan`（66 行起）从精确历史记录读取这个字段，并核对原件 SHA、坐标声明、制作包、资产种类和蓝图。它不会从公开 `ActorAsset` 配置推断绑定。当前 registry 的 `create/update` 只接受资产、候选包和坐标声明，没有 server-only `engineAssetBinding` 写入/审核接口。因此普通新登记资产会在冻结阶段得到 `engine_asset_binding_missing`；阶段 3 的测试通过直接注入服务端 fixture 字段证明了门禁，而不是声称现场已有审核。

交通灯的证据缺口更大。编辑器 schema 允许 `kind=traffic-light` 且要求 `role=static`；Blender profile 也允许 `traffic-light`，但结果仍明确 `engineVerified=false`。OpenDRIVE 生成器写入动态信号位姿和 `type=1000001`，验证器只复读数量、道路投影和位姿。运行时 authoring transaction 对非主车对象走通用 `blueprint_library.find`/`try_spawn_actor`，没有交通灯专用原生生成、`get_opendrive_id` 绑定、controlled lane、group、phase 时钟或恢复协议。仓库中的 `traffic_light_geometry.py` 只读取已有 CARLA `traffic.traffic_light*` Actor 的盒子和当前 `get_state`，属于视图观测；`verify_manual_traffic_gateway.py`/`verify_manual_traffic_review.py` 的 `freeze`、`set_state` 只在独立手工试验脚本中使用，不是 authoring Run 能力。将同名 `traffic.traffic_light` 蓝图生成出来不能证明它属于道路信号控制器。

行人没有专用原生审核闭包。它可以通过资产结构、GLB/FBX、许可证、尺寸/碰撞、坐标声明和候选包门禁；authoring 运行时对 `walker.*` 的行为、路线和速度有明确限制。但没有 server-only `engineAssetBinding` 时，完整 authoring plan 仍在 `_engine_binding` 处阻断，不能把 `walker.pedestrian.*` 名称视作已验证的 CARLA 模型。

## 三个最小小样的结论

| 小样 | 结构资产可登记 | 具备正式原生绑定 | 正式 authoring Run |
| --- | --- | --- | --- |
| 1 车辆 | 可以，需原件 SHA、许可证、尺寸/碰撞、坐标声明；车辆还要精确动力学 profile | 当前没有公开登记路径；缺 `engineAssetBinding` 即阻断 | **拒绝** |
| 1 行人 | 可以登记 Blender 候选结构和坐标/碰撞 | 当前没有服务端蓝图/原生回读审核闭包 | **拒绝** |
| 1 交通灯 | 可以登记静态制作资产；OpenDRIVE 信号位姿可做导出/结构复读 | 没有原生 Actor ↔ OpenDRIVE signal/controller/lane/phase 闭包 | **拒绝** |

即使三者都带合法 GLB、FBX、许可证和 `blueprintId`，也不能将其标为已接入。三者缺任一服务端绑定时，`freeze_authoring_plan` 在构建完整资产闭包阶段失败；这正是当前真实性分级要求。

## 已冻结的最小实施契约

`engineAssetBinding` 保持既有五字段格式，不增加公开登记或凭客户端 `evidenceSha256` 审批的接口。本阶段只修复其精确历史存取、启动校验和更新时清除，绝不发明原生证据。

新增独立 server-owned `qualityReview`，仍存唯一资源记录和 history。`POST /api/v1/resources/actor-assets/{id}/versions/{version}/quality-review` 只接受 `expectedLatestVersion`、`expectedContextSha256`、`decision`、`checks`、`reference`。审核者由既有权限回调解析，服务端记录 UTC 时刻和回执摘要；公开资产创建/更新继续禁止提交质量审核或原生绑定。

`checks` 必须逐项提供 `parts/rig/collision/pbr/frame/license` 的 `passed|failed`；仅非行人 `rig` 可 `not-applicable`，仍须填写人工依据，车分件不能跳过。批准不能含失败项，拒绝必须指出失败项。自动 Blender 报告不是人工批准。每个精确版本最多一个不可变决定，变更决定须新版本；同身份、同请求内容在最新版本 CAS 未变时仅只读核对。

`qualityContextSha256` 每次由服务端对规范化资产配置（保留 null）、完整坐标声明、完整制作包 descriptor 和动力学 SHA 重新闭合。`qualityReview` 回执绑定 assetId/version、原件、包和此上下文；更换任何配置或声明会失效。新版本显式归档并清除两种审核；损坏回执或绑定读取失败关闭，不迁移或补造旧批准。

草稿编辑、保存和结构预览保持既有 `placementReady` 语义；正式冻结额外要求精确质量批准。GET 增加 `qualityReview/qualityContextSha256/formalReviewReady`，最后一项只表示本版本审核门禁状态，不能单独放行 Run，也不能证明真实原生接入。

阶段7以前既有 `X-AW-User` 入口仍不构成受信审核身份，本阶段只能用隔离测试身份验证软件。HTTP 复用既有单 worker/唯一 registry；不提供离线第二库写者。原生资产、交通灯控制器/车道/相位闭包和 GPU 真机验证仍独立阻断，`engineVerified=false`、`productionAccepted=false`。
