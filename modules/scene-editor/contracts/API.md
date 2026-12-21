# 场景编辑模块对外契约

网关、标准文件处理、道路模板分别沿用 `aw-hil.scene-editor/1`、`aw-hil.scene-pipeline/1`、`aw-hil.road-template/1`。变更已有字段类型、删除字段或改变成功判据时，须先确认兼容方案、声明新版本并补充契约测试。

## 场景库代理

| 方法及路径 | 行为 |
|---|---|
| `GET /health` | 返回当前进程状态、网关契约版本和上游地址。不会探测主平台连通性 |
| `GET /api/v1/scene-editor/contract` | 返回 `contract`、`scenarioSource=platform-api`、`pipeline`、`route` 和 `routes` |
| `GET`、`POST` 到 `/api/v1/scenarios` | 查询、创建均转至主平台同名路径 |
| `GET`、`POST`、`PUT`、`DELETE` 到 `/api/v1/scenarios/{rest}` | 透传场景、版本和附件子路径，具体操作由主平台裁定 |

请求转发原方法和请求体。查询参数按字典传递，重复键只保留最后一个值。请求头仅透传 `X-AW-User`、`Authorization` 和 `Content-Type`。平台负责身份与权限判定，禁止以匿名回退充当授权。

代理保留上游 HTTP 状态、响应内容和媒体类型，透传 `Content-Disposition` 和 `X-AW-Workstation-Proxy`。HTTPX 连接异常或超时返回 HTTP 502，包含 `code=502`、`message`、`data=null` 和网关 `contract`。网关不自动重试写入，也不在本地保存。写请求超时后结果可能未知，应先向主平台核对场景及版本。

## 标准文件与道路模板

下表的路径均以 `/api/v1/scene-pipeline/` 开头。生成下载与离线校验均不产生正式 Run 或真机验收记录。

| 方法及相对路径 | 请求与响应 |
|---|---|
| `POST export-xosc` | JSON 提供 `scenario` 对象或 `scenarioId`，后者从主平台读取。返回 OpenSCENARIO 1.0 子集 XML 附件和 `X-Scene-Pipeline`。缺少有效场景返回 400，生成依赖不可用返回 501 |
| `POST validate-xosc` | 提交 XML 字节。结构检查结果见 `checks` 和 `structuralPassed`。只有结构通过且 esmini 成功退出，`passed` 才为真。`fullyValidated` 仅指 esmini 已执行。XML 解析失败时返回 `passed=false` 和 `esmini.status=not-run`，部分字段缺省 |
| `POST execute-xosc` | 现有执行入口仅以 `structuralPassed` 为守卫。可解析但结构不符返回 `rejected`。结构通过且未配置执行器返回 501 和 `not-configured`。HTTP 200 还可能表示 `error` 或 `ran`，须检查状态与退出码。共享仿真环境禁止配置外部执行器直接写在用世界 |
| `GET road-templates` | 获取模板契约和 `straight`、`curve`、`cross` 三类参数清单。十字路口含直行和右转共 8 条连接路，未生成左转连接路 |
| `POST generate-road` | JSON 提供 `template` 和可选 `params`。返回 OpenDRIVE 1.6 附件、`X-Road-Template` 和 `X-Road-Sha256`。指定 `format=summary` 时返回带 `sha256` 和 `validation` 的摘要，省略 `xodr`。未知模板或越界参数返回 400 |
| `POST validate-xodr` | 提交 XML 字节，离线检查几何、车道宽度、摩擦设计值及路口引用等。检查 `passed` 和 `checks`，可解析时按原始字节计算 `sha256`。离线通过不代表 CARLA 已加载或已回读摩擦系数 |

道路接口以 `app/road_templates.py` 的 `validate_road_xodr` 和 `app/pipeline.py` 的 `validate_xodr` 为准。校验响应以 `contract=aw-hil.road-template/1` 标识道路校验器，以 `pipeline=aw-hil.scene-pipeline/1` 标识调用管线。旧占位字段 `editorStatus` 已退役。缺少长度和几何的道路应返回 `passed=false`，其中 `geometry-length-continuity` 检查失败。合法直路模板应通过离线检查，响应 `sha256` 应与下载头 `X-Road-Sha256` 一致。

## 静态站点

`app.site:app` 仅为 `/`、`/pipeline`、`/workstation` 的 GET 和 HEAD 请求提供入口页。公开资源必须位于 `assets/`、`models/`、`textures/` 或 `backgrounds/`。缺失文件、未知页面、未知 API 返回 404，已知 API 的错误方法仍按原路由返回 405。开发入口 `app.main:app` 不注册静态页面。
