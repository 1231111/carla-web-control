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
| `POST export-xosc` | JSON只接受`scenarioId/scenarioVersionId/options:{}`，同权威导出边界；客户端正文/目录拒绝。返回完整XSD通过的OSC子集附件；未支持语义明确拒绝 |
| `POST validate-xosc` | 有界XML字节，仅本地结构/完整XSD，四级结果分别标记；`passed/fullyValidated=false`。真实esmini必须从权威版本提交异步作业 |
| `POST execute-xosc` | 始终501/blocked，设置`SCENARIO_RUNNER_CMD`也不执行命令。正式运行须走主平台任务冻结与唯一运行时租约 |
| `GET road-templates` | 获取模板契约和 `straight`、`curve`、`cross` 三类参数清单。十字路口含直行和右转共 8 条连接路，未生成左转连接路 |
| `POST generate-road` | JSON 提供 `template` 和可选 `params`。返回 OpenDRIVE 1.6 附件、`X-Road-Template` 和 `X-Road-Sha256`。指定 `format=summary` 时返回带 `sha256` 和 `validation` 的摘要，省略 `xodr`。未知模板或越界参数返回 400 |
| `POST validate-xodr` | 提交 XML 字节，离线检查几何、车道宽度、摩擦设计值及路口引用等。检查 `passed` 和 `checks`，可解析时按原始字节计算 `sha256`。离线通过不代表 CARLA 已加载或已回读摩擦系数 |

道路接口以 `app/road_templates.py` 的 `validate_road_xodr` 和 `app/pipeline.py` 的 `validate_xodr` 为准。校验响应以 `contract=aw-hil.road-template/1` 标识道路校验器，以 `pipeline=aw-hil.scene-pipeline/1` 标识调用管线。旧占位字段 `editorStatus` 已退役。缺少长度和几何的道路应返回 `passed=false`，其中 `geometry-length-continuity` 检查失败。合法直路模板应通过离线检查，响应 `sha256` 应与下载头 `X-Road-Sha256` 一致。

## 静态站点

`app.site:app` 仅为 `/`、`/compose`、`/compose-standard`、`/tools`、`/roads`、`/assets`、`/modeling`、`/pipeline` 的 GET 和 HEAD 请求提供入口页。废弃的 `/workstation`、`/canvas-legacy` 返回 404。公开资源必须位于 `assets/`、`models/`、`textures/` 或 `backgrounds/`。缺失文件、未知页面、未知 API 返回 404，已知 API 的错误方法仍按原路由返回 405。开发入口 `app.main:app` 不注册静态页面。

## 离线工具作业

POST `/api/v1/scene-export/esmini`沿用权威sceneId/version请求；提交成功202，不表示工具通过。GET `/api/v1/scene-editor/tool-jobs/{jobId}`查询，POST同路径`/cancel`取消；未配置/未锁501，忙503，非所有者404。作业记录含输入SHA、锁证据、状态、取消意图、退出码、stdout/stderr、产物SHA与复验结果和清理确认。只有进程树/目录清理明确、记录复验通过才SUCCEEDED；未知保锁。取消请求不冒充CANCELLED。

状态：QUEUED→RUNNING→VALIDATING→SUCCEEDED/FAILED/TIMED_OUT/CANCELLED；QUEUED仅已准入准备期，没有等待队列。版本探针与运行共用同一进程槽。ScenarioRunner任意命令不是离线解析契约，也不是世界租约，旧入口被封闭。


## 直开编辑器身份衔接

平台 `POST /api/v1/scene-editor/identity/verify` 只复用现有 `run_access.authenticate` 对唯一 `X-AW-User` 及Bearer用户凭据校验，成功返回身份和当前角色，不返回凭据或策略。不存在匿名管理员回退。

编辑器 `POST/GET/DELETE /api/v1/scene-editor/session` 分别建立、读取和删除短期受限会话。登录采用显式既有用户名/凭据；会话仅存于编辑器进程内，浏览器仅持有有界随机HttpOnly、SameSite=Strict cookie。每次代理访问重新验证身份，写入受角色与同源检查限制，平台保留最终裁定。TLS设置Secure，明文本机入口仅限回环；不能将8010裸端口作为公网身份入口。受信代理模式仍由上游验证身份并剥离自报身份，不以会话接口替代部署信任边界。

会话模式的非 session API 请求还须携带唯一 `X-AW-Scene-User`，值为该页面挂载时绑定的用户编号。此头只声明草稿的预期所属身份，不构成认证；必须与实际会话经平台核验的用户相同，缺失、重复或跨标签登录变化返回 `409 identity-changed`，不转发原操作。带此声明但会话 cookie 已清空时返回 `401 session-expired`，不得回退匿名代理。上述未转发错误均带 `outcomeUnknown=false`。页面保留原草稿，不能自动改绑新账号；退出并重新打开前须先以原用户登录保存。静态来源模型不携带此头；无会话的既有受信代理流程不变。


活动会话的编辑请求须携带唯一 `X-AW-Scene-User`，与该页面最初挂载用户和当前服务端已验证会话用户一致；它仅用于防止共享cookie的其他标签更换身份后误写草稿，不能作为登录证明。缺失/重复/不匹配拒绝转发并保留草稿，页面不能通过“核对身份”静默迁移当前内容归属。会话校验在转发之前失败时返回会话合同、对应状态码及`outcomeUnknown=false`；真实业务请求转发之后的未知结果规则不变。
