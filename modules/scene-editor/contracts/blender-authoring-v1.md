# Blender 制作与候选包 /1

工具为锁定 Blender 4.5.18 LTS，按部署 profile 的 sourceSha256、部件/轴/枢轴映射和可核验许可制作。HTTP 只接收 GLB/FBX 字节及 profileId，不接受本地路径、脚本或 .blend。可信 .blend 仅在离线准备步骤核验固定工程摘要后使用，禁止自动脚本。

`GET /api/v1/scene-editor/blender/profiles` 给出部署配置；`POST /process?profileId=...` 带唯一 X-AW-User、X-Asset-Filename、X-Asset-Sha256。执行前由平台 `/api/v1/resources/actor-assets/authoring-access` 复用写权限授权，默认拒绝。单执行槽，输入16MiB、产物/ZIP64MiB，有限调用/制作时限；取消/断连终止整个作业树后才清目录，响应失败仍清理。无工具501、忙503、超时504、参数422，不能假成功。

候选ZIP恰含 candidate.glb、candidate.fbx、candidate.manifest.json、report.json。报告 `aw-hil.blender-report/1`，清单 `aw-hil.blender-manifest/1`；两者绑定 source/profile/GLB/FBX SHA、尺寸、碰撞与 false 的 engineVerified/productionAccepted。报告另绑定清单字节数与摘要。每成员核大小、CRC及SHA；包SHA独立核验。GLB为自包含真实可视网格，FBX含可复读分件/骨骼与UCX碰撞。FBX附加glTF材质通道若需UE导入器映射，明确requiresShaderMapping=true，不宣称已在CARLA生效。

完整ZIP由主平台唯一资产存储保留。领域ActorAsset/1不变；版本包装可选productionBundle，含 sha256、bytes、previewSha256、fbxSha256、manifestSha256、profileSha256、sourceSha256 和精确版本下载url。缺包/篡改通过available=false及availabilityError明确展示，不能宣称候选包可运行。来源和许可为登记声明，平台包结构校验不替代Blender实际制作证据。

上传 `POST /api/v1/resources/actor-assets/bundles`，ZIP体与 X-Asset-Sha256；回执 `{sha256,bytes,storageVerified:true}`。登记前 GET `/bundles/{sha}` 独立读回，随后 POST/PUT资产请求可选bundleSha256。平台验证包内GLB摘要等于ActorAsset.source.sha256，且类型、尺寸、碰撞与许可名/引用和报告一致，才将productionBundle与同一版本一起持久化。更新未提供新包且GLB摘要不变时，仍须重新核验新登记与旧包一致才保留；GLB变化而未带包则不继承旧包。全部历史包引用不可修改。精确回读 `/{assetId}/versions/{n}/bundles/{sha}` 必须匹配该版引用，媒体类型application/zip、强ETag为包SHA。网关为同后缀 `/api/v1/scene-editor/assets`，不另存数据。

报告/清单保留经审核的 `coordinateFrame`（aw-hil.asset-frame/1）与实际复读 `frameChecks`。三份锁定配置的GLB前+Z、上+Y、左+X，原点不移；碰撞属于Blender前-Y/上Z/左X框架，不能直接把分量当CARLA局部坐标。未知第三方模型无坐标证据不能猜朝向。四方位ENU变换的数学验证不代表引擎位姿回读。

每次读盘仍完整读取文件并复算SHA。成功结构证据在同一存储实例以128项LRU复用，只存描述符、不存原件或持久化成功结论；摘要变化/缺件立即失败，进程重启重新完整解析。首次发布后回读或清理失败返回502结果未知，保留已发布文件，按摘要复核；发布前失败明确区分。首次索引解码双计费与重复解析已根治，4M/16MiB/64MiB与15秒时限未提高。

写入、必需审计、结果未知、条件更新、身份/权限、错误分类沿用actor-asset-v1.md。任何读回不符不确认，禁止自动重发。无包的既有资产接口保持兼容，其蓝图和引擎状态仍待验证。
