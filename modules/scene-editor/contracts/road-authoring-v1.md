# 道路制作接口 v1

独立场景编辑服务的统一前缀为 `/api/v1/scene-editor/roads`，响应契约为 `aw-hil.road-authoring/1`。道路引用沿用[场景制作契约](scene-document-v1.md)的 `aw-hil.road-reference/1`。本接口只处理离线道路制作、校验、标准文件存储与下载。所有 JSON 成功响应均为 `{code:0,message:"成功",data:{contract,engineVerified:false,...}}`。离线通过不代表 CARLA 已加载道路或轮胎摩擦已经生效。

契约版本写入响应和每一条道路引用。兼容字段只在同一主版本内增加，字段删除、语义变化或校验边界变化必须发布新的 `aw-hil.road-authoring/2` 与新路径，旧版本继续按原门禁运行。客户端以 `contract` 精确选择解码器，不根据未知字段猜测版本。

## 输入与输出

| 方法与路径 | 输入 | 结果 |
| --- | --- | --- |
| GET `/templates` | 无 | `data.templates` 每项有 `id`、中文 `name` 和可提交的 `defaults`。另返回原件大小上限 `maxXodrBytes`。列出模板不检查工具安装状态。 |
| POST `/generate` | `{parameters,roadMu,segments}` | 返回 `xodr`、`sha256`、`road`、`validation`、`preview`、`storageVerified:false`，另有生成工具 `sourceTool`、`sourceToolVersion`、转换前原文 `sourceXodr` 及其独立摘要 `sourceXodrSha256`。 |
| POST `/import` | `{xodr,roadMu,segments?,sha256?}` | 校验外部原件并返回原文、摘要、道路引用、校验结果和预览。没有生成参数时不补造参数或工具版本。提供原件摘要时先核对。未落库，`storageVerified:false`。 |
| POST `/store` | `{xodr,road}`，须显式身份 | 重新校验原件与引用，向唯一主平台保存并读回。仅当读回原文与摘要均匹配时返回 `{road,sha256,storageVerified:true}`。 |
| POST `/export` | `{xodr,road}` | 校验后直接返回 UTF-8 XML 原件，文件名 `road-<摘要>.xodr`，响应头携带 `X-Road-Sha256` 和 `X-Road-Contract`。无需先写入平台。 |

请求体为 JSON，沿用制作网关的 4 MiB 请求上限。原件限制按仿真服务 S1 的 `inspect_opendrive` 入口执行，单份 UTF-8 XML 最大 2 MiB。平台通用原件库原有 16 MiB 限制不变。原文、换行和字符编码直接决定 SHA-256。不得在导入、下载或主库读回时先重排 XML、转换换行或用语义摘要代替原件摘要。客户端应按严格 UTF-8 解码文件，保留原有字节序标记，先对原字节计算摘要并在导入时传入。请求禁止重复键、未知字段、非有限数值和数值类型隐式转换。

工具由 `SCENE_EDITOR_ROADGEN_HOME` 指定，生成依赖受控的 roadgen 及其运行环境。导入、保存和导出也必须具备校验所需的 ASAM OpenDRIVE 1.6.1 XSD。支持的文件范围是 OpenDRIVE 1.6 的平面、恒宽车道子集，包括直线、圆弧与参数三次曲线。校验器会检查结构、几何连续性、道路与车道连接、路口引用和摩擦记录。禁止 DTD、实体、外部引用及不支持的几何形式。校验失败不保存、不返回可用原件。其他版本及超出子集的外部道路应先转换并复核，服务不会删除不支持的内容后返回成功。

## 制作参数和预览

以下请求生成一条 120 米直路，前后默认设计摩擦系数为 0.8，第 10 米至第 30 米覆盖为 0.32。这些仅为编辑示例值。

```json
{
  "parameters": {
    "template": "straight",
    "lengthM": 120,
    "lanesPerDirection": 1,
    "laneWidthM": 3.5,
    "marking": "solid"
  },
  "roadMu": 0.8,
  "segments": [{"roadId": "0", "startM": 10, "endM": 30, "roadMu": 0.32}]
}
```

参数按 [RoadParameters](../api/app/schemas.py) 读取，模板为直路 `straight`、弯路 `curve`、十字路口 `cross`、丁字路口 `t-junction`、环岛 `roundabout` 和匝道并入 `merge`。具体模板的初始参数取自 `/templates`。长度、半径、进口长度、车道宽、路肩、人行道和信号灯位置均使用米，信号灯航向为从正东向逆时针的角度。预览的 `roads[]` 含道路编号、名称、路口编号、长度、中心线与车道。车道含编号、类型、宽度、标线、中心线和左右边界。线上的点为 `[x,y]`，`signals[]` 给出位置及航向。坐标和单位与制作文档一致。

`roadMu` 由用户明确提供，各 `segments` 按道路编号及半开里程区间覆盖，未提供的列表默认为空。分段不得交叠、超出道路或引用缺失道路。外部文件中的机动车道摩擦记录须与所声明的主值和各段相符，不能仅从第一条车道推断全路网参数。导入前应核对已有分段，上传时携带相应列表。

## 存储、安全与失败处理

编辑服务不设第二道路库，也不靠上次预览的临时标识取文件。生成和导入返回的 `road.sourceFileId` 与 `road.fileSha256` 均是 `xodr` 的 UTF-8 字节摘要。它们可以在存储前确定，但不能作为保存凭证。调用方只在收到 `storageVerified:true` 后，才将返回的 `road` 绑定入场景文档。场景保存仍独立执行主库原件核验。

1. 可信入口验证身份并注入唯一的 `X-AW-User`，剥离客户端自报身份。保存时仅透传身份和可选的 `Authorization`，权限与审计由主平台负责。离线生成、导入与导出不写库。
2. 保存向主平台 `POST /api/v1/scenarios/source-files?name=road-<摘要>.xodr` 提交原始 XML 字节。核对平台业务码、标识、格式、版本与字节数。同一原件可能已由其他入口登记，允许主库保留第一次登记的文件名。
3. 服务按本地计算的摘要重新请求 `GET /api/v1/scenarios/source-files/{摘要}/original`，限制响应长度，复算 SHA-256 并逐字节比较。链路不跟随重定向，不调用加载或其他引擎接口。
4. 本地处理与主平台保存读回各自受 `SCENE_EDITOR_UPSTREAM_TIMEOUT` 限制。无自动重试。写后超时、断连、重定向、回执异常、主库读回失败或字节不一致均返回 502 和 `outcomeUnknown:true`。此时应按原件摘要人工核对主库和审计记录，不能自动重发或标记已保存。

错误 JSON 包括 `code`、中文 `message`、字段问题 `issues` 和 `outcomeUnknown`。无效 JSON 为 400，身份缺失或冲突为 401，平台明确拒绝保留其拒绝状态。摘要冲突为 409，大小超限为 413，参数、文件或拓扑不合法为 422。依赖未接入为 501，生成槽忙为 503，写入前处理超时为 504。上述本地拒绝均不会写入主库。

[HTTP 契约测试](../api/test_road_routes.py) 使用独立外部 XML、离线校验器和受控主平台传输夹具。测试覆盖源文件字节、模板生成、连接损坏、身份、请求限额、缺失工具、超时、回执与读回损坏。测试夹具不能作为现场引擎加载、摩擦标定或生产环境验收证据。

## 版本策略

客户端精确按 `contract=aw-hil.road-authoring/1` 解码。同一主版本只增加向后兼容字段；删除字段、改变字段语义、版本来源或校验边界必须升级主版本。`sourceXodrSha256` 是 roadgen 原始 1.7 原件摘要，`xodrSha256`、`road.fileSha256` 与 `sourceFileId` 是规范化 1.6 原件摘要，三者不得混用。
