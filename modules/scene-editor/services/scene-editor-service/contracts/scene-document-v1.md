# 场景制作契约与读回规则

路面标线（含斑马线）以 `kind=road-marking` 独立引用资产精确版本，角色只能为 `static`，不可配置速度、行驶路线、驾驶动作或车辆动力学。位姿编辑及完整文档存储保留该类型；普通兼容快照不将它投影成障碍物，完整 `authoringDocument` 封套保持权威语义。带此类型的文档仍由制作运行准入检查，当前原生运行及 XOSC 导出均明确拒绝，不可通过兼容投影忽略它。

车辆实例可选 `dynamicsProfile` 必须与所引用资产精确版本的默认动力学档案一致；旧文档不增加空字段。引用与保存验证见 [车辆动力学绑定](vehicle-dynamics-v1.md)。

本契约定义制作数据和存储校验。它不证明模型已获许可、资产已登记、道路已加载或车辆已在引擎中出现。阶段 1 不操作 CARLA，返回的 `engineVerified` 为 `false`。

## 数据归属

主平台是唯一场景库。编辑服务只按请求调用主平台，不保存另一份场景和版本。场景身份由平台 `scenarioId` 指定，发布记录另有不可变的 `versionId` 及版本号。草稿只代表当前可编辑内容。文档的 `schemaVersion` 表示数据格式，与场景发布次数相互独立。

可执行字段定义在 [schemas.py](../api/app/schemas.py)。三类模型均禁止附加字段，拒绝非有限数值以及用字符串或布尔值代替数字。可在已安装模块依赖的 `api` 目录运行以下命令取得机器可读的结构定义。跨字段约束还须由相应模型校验器执行。

```sh
python -c "from app.schemas import SceneDocument, ActorAsset, RoadReference; import json; print(json.dumps([m.model_json_schema() for m in (SceneDocument,ActorAsset,RoadReference)],ensure_ascii=False,indent=2))"
```

| 契约 | 数据及约束 |
| --- | --- |
| `aw-hil.scene-document/1` | `name`、可选 `description`、`road`、`actors`、`environment`、`durationS` 和 `provenance`。默认 `coordinateSystem` 为东、北、上，长度米，航向从东向逆时针度数，速度米每秒，时间秒。仅在写入 OpenSCENARIO 时转换弧度。 |
| `aw-hil.road-reference/1` | `carla-map` 按平台既有 Town01、Town03、Town05 名称引用。`opendrive` 绑定 `fileSha256` 和相同的 `sourceFileId`，不可同时声明内置地图。外部原件可不含生成参数。生成道路记录模板、尺寸、车道、路肩、人行道、标线和信号灯参数。 |
| `aw-hil.actor-asset/1` | `assetId`、正整数 `version`、`blueprintId`、中文 `name`、`kind`、`dimensions`、`collision`、`physics`、`license` 和 `source`。许可证名称和可查引用均须填写，源文件记录文件名、来源与 SHA-256。结构校验不代替来源审查。 |

道路主值 `road.roadMu` 是唯一的默认摩擦设计值。平台普通快照按此生成 `environment.roadFriction`。分段使用 `roadId` 与沿道路参考线的半开区间 `[startM,endM)`，按同一道路里程递增，不允许重叠。未覆盖的里程使用主值。主值和各段值必须在 0.1 至 0.9 内。写入外部道路场景前，按主库源文件编号下载原件，复算文件字节摘要，核对根元素、道路编号、长度和摩擦分段引用。这项检查不替代道路几何、拓扑或引擎验收。

每个实例以唯一 `id` 引用 `assetId`、`assetVersion` 和 `blueprintId`。同一资产版本的种类与蓝图必须一致。场景有且仅有一辆主车。移动对象支持初始位姿、速度、路线及按序编排的动作。交通灯和障碍物为静态对象，不接受驾驶动作。触发条件使用 `distance`、`time`、`speed`，比较方式为 `at-most` 或 `at-least`。距离条件引用另一实例，动作目标不能引用自身或缺失对象。跟车、切入、横穿、逆行、闯红灯、变速和停车是制作意图，未做执行验证。

物理字段需带来源、单位与生效方式，分别为 `runtime`、`read-only`、`asset-reload` 或 `unavailable`。车辆必须列出轮胎宽度 `wheelWidthM`、侧偏刚度 `corneringStiffness`、弹簧刚度 `springRate` 及悬架阻尼比 `suspensionDampingRatio`。CARLA 运行时忽略这四项写入，回读仍为蓝图值。只允许注明只读或未接入及其原因。未接入字段不得附带虚构数值。

## 主库保存格式

普通平台快照仍使用 `schemaVersion=1.0`，`metadata.source=scene-editor-document/1`，`metadata.authoringDocument` 为结构化封套。封套只含 `contract`、`sha256` 和 `document`。文档按模型补齐缺省项、保留 Unicode 原文、排除空值，再使用 Python `json.dumps` 的 `sort_keys=True`、`ensure_ascii=False`、`allow_nan=False`、`separators=(',', ':')` 生成 UTF-8 字节并计算 SHA-256。摘要只覆盖标准化文档，包含资产版本与道路摘要，不包含主库分配的场景标识、发布版本号及外层回执。跨语言客户端使用校验响应中的标准化文档和摘要，勿直接对浏览器序列化结果计算基线。

封套中的制作文档为权威内容。同一快照内的普通字段是兼容投影，见 [documents.py](../api/app/documents.py)。主车、交通参与者、路线、初始速度、度数航向、环境与地图自文档生成。自定义道路地图标识为 `OpenDRIVE/<文件摘要>`。没有普通平台对应物的交通灯、障碍物和复合动作保留在文档中，不虚构普通交通对象、碰撞尺寸或执行回执。普通快照的 `idle` 和 `cruise` 仅表达初始状态。读取时核对封套、文档、摘要及投影，任何不一致均拒绝将该记录当成有效的制作场景。

## 接口

统一前缀为 `/api/v1/scene-editor/documents`。请求和标准化后的封套分别限定在 4 MiB 内。原始道路先经主平台 `POST /api/v1/scenarios/source-files?name=文件名.xodr` 单独保存，使用返回的内容摘要作为引用。源文件限制 1 字节至 16 MiB。所有写入均要求受信任入口提供有效的 `X-AW-User`，平台执行授权与审计。网关保留身份和授权头，禁止缺少用户标识时使用平台匿名默认身份。部署时应由认证代理移除客户端自行声明的身份并注入经核验的用户，用户请求头本身不证明身份。

| 方法与路径 | 请求体 | 返回与效果 |
| --- | --- | --- |
| POST `/validate` | 场景文档 | 标准化文档封套，不写库 |
| POST `/validate-road`、`/validate-asset` | 对应道路或资产对象 | 校验通过的规范字段，不登记、不写库 |
| POST `/migrate` | 平台快照 | 只读转换结果，不写库 |
| POST 根路径 | `{document}` | 平台新建并自动首次发布，按返回的版本标识重新读取，不重复发布 |
| GET `/{id}` | 无 | 读取当前草稿。旧场景返回只读迁移结果 |
| PUT `/{id}` | `{document,baseSha256}` | 更新草稿并读回，`versionId=null`，不递增已发布版本 |
| POST `/{id}/versions` | `{baseSha256}` | 发布当前草稿，按返回的不可变版本标识读回 |
| GET `/{id}/versions/{versionId}` | 无 | 只读历史版本 |

成功响应采用 `code=0` 和 `data`。对于制作文档的存储操作，`data` 附带场景、版本标识、版本号、文档、摘要和读回结论。仅在身份及内容匹配后返回 `storageVerified=true`。更新和发布先比较当前草稿摘要，再向主平台写端传递带双引号的 `If-Match`。平台在执行变更前检查该条件。基线已变返回 409 或 412，条件缺失返回 428。内容摘要用于检测并发内容变化，不是请求幂等键。超时、断连、写后回读失败或不一致均不得自动重发，出现 `outcomeUnknown=true` 时应先查主库对账。字段错误返回 422 和中文 `issues`，无法解析的 JSON 或重复键返回 400。

## 迁移与验收

旧普通快照只按度读取。仅 `metadata.source=scene-editor-canvas` 对应的历史画布记录按旧版弧度存储约定转度并返回警告，禁止按数字大小猜测。响应保留未修改的原始快照和只读草稿，资产编号、版本及旧记录缺失的时长保持未解析，需用户完成核对后另存。原生采集记录仅可查看，禁止覆盖、转换或重写历史版本。

[契约测试](../api/test_documents.py) 使用独立 HTTP 夹具核对请求路径和身份、文档与道路哈希、中文拒绝原因、历史原文、草稿和版本读回，以及并发冲突、断连和篡改后的处理。夹具不是引擎或主平台运行证据。若结构校验、身份、引用、哈希或读回失败，禁止报告已保存或已执行。主平台独立发布快照由 `tools/publish-contract.py --check` 比对，发生摘要变化时先审查兼容性再发布。
