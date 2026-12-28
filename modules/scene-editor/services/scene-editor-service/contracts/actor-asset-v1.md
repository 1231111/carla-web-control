# ActorAsset/1 资产登记契约

`kind` 支持 `vehicle`、`pedestrian`、`cyclist`、`traffic-light`、`obstacle` 和独立的 `road-marking`。后者用于斑马线等路面标线，必须保持真实 GLB 原件、来源、许可、尺寸、坐标审核和精确版本，不得登记为障碍物。`collision.shape=none` 仅允许用于路面标线；路面标线必须显式选择 `none`，不得附带碰撞网格摘要。几何尺寸及坐标记录仍为必填，不以零值或占位模型代替原件。既有五类资产不能使用 `none`。

该加法支持资产登记和制作编排，不增加 CARLA 原生映射或 XOSC 执行资格。尚无保真标准映射时导出明确拒绝，运行支持域仍不包含 `road-marking`，不得降为障碍物、静默遗失或宣称可运行。

车辆资产可选绑定主平台已有版本化动力学档案，引用、摘要固定、场景一致性和编辑器接口见 [车辆动力学绑定](vehicle-dynamics-v1.md)。此扩展不将模型预览或保存当作 CARLA 已应用动力学。

资产登记使用平台唯一 `resources` 管理集合的专用 `actor-asset` 类型。场景编辑服务只转发认证请求与预览，不保存第二份资产库。请求需要可信认证入口注入唯一 `X-AW-User`，浏览器不得自报管理员身份。重复身份或认证头拒绝；身份传给平台原权限服务处理，网关不授予角色。传输契约 `aw-hil.actor-assets/1`；领域契约 `aw-hil.actor-asset/1`，两个版本均须精确匹配。

平台存储的 `config` 必须完整符合领域契约。资产编号和版本是领域身份，每个 `assetId` 仅一条权威记录，资源文件名为 `actor-asset-<sha256(assetId)>.json`，不把冒号和业务编号直接用作 Windows 文件名。新资产只能从 1 开始，更新只允许精确递增一版并携带当前版本条件；全部旧配置永久保留，不截断前 20 版。退役编号不能重新登记或更新。启动核验拒绝重复身份、非法资源编号和不连续版本链，禁止自动迁移或重绑坏记录。

许可证、来源文件摘要、尺寸、碰撞和物理参数为登记数据，车辆必须列出轮胎宽度、侧偏刚度、弹簧刚度和悬架阻尼比的只读/未接入原因。GLB 预览通过不代表 FBX 绑骨、CARLA 导入或动力学验收通过。

GLB 原件走独立有界 `actor-asset-files` 存储，不复用 OpenDRIVE 源文件接口。只接受自包含 glTF 2.0 二进制，禁止任意外部 URI、稀疏 accessor 和未知必需扩展解码。正式支持 `KHR_texture_transform`：required 声明唯一、offset/scale 为有限二维数值、rotation 为有限数值、texCoord 为非负严格整数；有效UV引用逐关联primitive和变体材质核验，禁止缺失、非VEC2、无效数量/归一化/字节边界或非有限浮点。必须含唯一首位 JSON 与唯一次位 BIN、真实三角网格和默认场景可达网格，验证 chunk/缓冲/accessor 边界、有限浮点、三角索引、节点无环、骨骼/材质/纹理/动画引用。原件上限 16 MiB；JSON 请求/回执上限 1 MiB；`bufferViews`/accessor/节点等集合上限 65536、mesh 上限 4096。逻辑声明与实际重复解码工作累计上限仍为4194304：每个accessor声明分量先计一次（包括未使用与整数别名），索引首次读取由该SCALAR声明覆盖，第二次及更多primitive复用索引时逐次计入其数量。此前首次索引被重复计费是记账缺陷，已修公式且未提高上限；重复引用放大仍明确拒绝，不截断、不跳过。

原件按 SHA-256 命名，临时文件 `flush + fsync` 后以不可覆盖发布写入，读回逐字节比较、重算摘要并重新校验结构。同摘要重复上传只接受相同且已验证字节。存储根目录符号链接/连接点及原件符号链接拒绝。丢失返回 410，篡改返回 409，无效结构返回 422。请求体接收总时限为平台 15 秒、网关采用已配置请求超时；均在开始写入/转发前超时拒绝。网关到平台另有同样的有限总调用时限，无重试、不跟随重定向、只接受 identity 编码。

原件与登记数据分别读回核对，任何一方失败不返回可用资产。登记顺序：上传 → 按摘要读取未绑定原件并复算 → 提交完整资产契约 → 按精确版本读回完整登记 → 读取该版本绑定原件并逐字节核对。网关额外核验回执领域字段、身份/版本、完整版本目录、可用状态、落盘确认和与提交文档的一致性。

| 操作 | 场景网关端点 | 平台权威端点/请求 |
|---|---|---|
| 列表 | `GET /api/v1/scene-editor/assets?kind=...` | `GET /api/v1/resources/actor-assets`，返回 `{assets,total}` |
| 原生只读目录 | `GET /api/v1/scene-editor/assets/native-source` | `GET /api/v1/resources/actor-assets/native-source`；从真实网关读取完整 `aw-hil.official-native-source/1`，无第二资产库，无客户端来源覆盖 |
| 版本详情 | `GET /api/v1/scene-editor/assets/{assetId}?version=n` | 相同后缀；缺省读最新；重复 version 拒绝 |
| 上传 | `POST /api/v1/scene-editor/assets/files` | `/api/v1/resources/actor-assets/files`；二进制体与唯一 `X-Asset-Sha256` 必填 |
| 上传读回 | `GET /api/v1/scene-editor/assets/files/{sha256}` | 相同后缀，仅供已认证的登记前读回 |
| 登记 | `POST /api/v1/scene-editor/assets` | `{"asset":ActorAsset}`，版本必须为 1 |
| 更新 | `PUT /api/v1/scene-editor/assets/{assetId}` | `{"asset":ActorAsset,"expectedVersion":n}` |
| 退役 | `DELETE /api/v1/scene-editor/assets/{assetId}?expectedVersion=n` | 重复条件拒绝；成功 `{retired,version}` |
| 精确版本原件 | `GET /api/v1/scene-editor/assets/{assetId}/versions/{version}/files/{sha256}` | 必须与该精确版本登记摘要相同；旧 `/{assetId}/files/{sha}` 不存在 |

成功 JSON 信封为 `{"code":0,"message":"成功","contract":"aw-hil.actor-assets/1","data":...}`。详情及写回 `data` 为平铺 ActorAsset，附 `resourceId,status,versionNumbers,available,availabilityError,previewUrl,originalUrl`，不再返回存储包装。创建/更新还要求 `storageVerified:true`。历史详情保留完整身份、状态和所有版本目录。只有原件校验通过且未退役时 `available=true`，缺失、损坏和退役不能显示可用。预览 URL 永远固定到精确版本；网关重写为自己的同源受认证路径。文件回执 `Content-Type:model/gltf-binary`，强 ETag 为带引号摘要，传输字节须复算一致。

退役前扫描当前场景、全部历史发布版本的 `authoringDocument.document.actors`，包括交通灯和障碍物，以及任务/计划引用。存在引用拒绝退役；无引用才允许标记退役，任何情况都不物理删除历史和原件。通用资源路由不接受 `actor-asset` 类型，避免权限和删除保护旁路。场景创建、导入、更新及发布均核验 Actor 精确资产版本、种类、蓝图、未退役状态和原件摘要；不能只核验车/行人而漏掉静态 Actor。

错误信封含相同 contract、HTTP 一致 code、中文 message、`data:null,outcomeUnknown,operation`。400/401/403/409/410/412/413/422/428 是明确输入/权限/条件/原件错误；无条件更新 428，旧条件 412。持久化前失败 503 且不确认写入，copy-on-write 不更改已发布内存或历史。`persist(record,previous)` 回调必须只做持久化，持久化成功后由 Registry 发布内存；部署限定唯一管理写入进程，不能启动第二 worker 对同一文件集合写入。

每次成功写入必须经平台必需审计确认后返回。数据已落盘而审计失败、写入后的读回失败，或网关转发写入后发生断网/超时/5xx/无效回执，返回 `outcomeUnknown:true` 并给出可核对的 operation；已落盘数据保留，禁止虚假回滚、自动重发。明确平台 4xx 且 `outcomeUnknown:false` 才可按确定拒绝处理。客户端先按 assetId+version 或文件摘要核对，再由操作者决定后续动作；重复创建409、重复旧条件更新412、重复退役409，不重复执行已确认写入。

原生目录沿用认证信封，`data.contractVersion=aw-hil.native-asset-catalog/1`，含完整 `source`、其 `official_hash` 的 `sourceSha256`、精确 `assets` 和 `productionAccepted:false`。目录整体信封上限 8 MiB（数据预留 64 KiB 信封预算），原生 source 自身上限 4 MiB；不得截断来源、伪造 GLB 或借自制资产 ID。`assetDigest` 是完整蓝图或地图灯 manifest 摘要；`assetId=carla-native-<同64hex>`，`assetVersion=1`。支持车辆、行人、具体 `static.prop.*`（排除需外部几何参数的 `static.prop.mesh`），及带精确 `nativeBinding` 的现有地图灯。`static.trigger.*` 等世界触发体不作为障碍物提供或接纳。自制登记保留该命名空间；历史自制同名碰撞也拒绝原生资格。

编辑文档显式 `provenance.source=carla-official-editor/1`、`sourceSha256` 绑定完整来源；原生与自制可以在同一完整文档保存/发布。每个自制对象仍过唯一登记、真实原件、坐标及精确版本检查，不继承原生资格。保存/发布与正式预检/冻结/启动分别重新读取实际源（异步边界 30 秒有限时限）；地图/世界/天气/目录或灯时长改变须显式另发版本。历史 GET 仅严格校验文档与引用元数据，不访问 CARLA，不授予 `engineVerified` 或当前世界执行资格。

正式运行重用已发布编辑器的原场景 ID、精确版本 ID、完整快照和文档摘要，不二次发布 UUID、不运行时填补摘要。自制未审核/未原生资格、混合运行未接入、标线语义未接入、主车双控制分别明确拒绝。手动天气设计可保存，现原生运行只保留并回读默认天气；与原生默认不同的手动天气以 `native_weather_edit_not_integrated` 阻断，不静默生效。原生道路摩擦设计值无写入支持，不等同真实回读。

`productionAccepted=false`；本契约及单机多进程测试不代表 CARLA 实机、集群性能或生产验收通过。
