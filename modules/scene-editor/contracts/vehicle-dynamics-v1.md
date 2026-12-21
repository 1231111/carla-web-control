# 车辆 Actor 动力学绑定

本次扩展保持 `aw-hil.scene-document/1` 与 `aw-hil.actor-asset/1` 主版本。`ActorAsset` 和场景 `Actor` 新增可选 `dynamicsProfile`，仅允许 `kind=vehicle`：

```json
{"resourceId":"<平台车辆资源编号>","resourceVersion":1,"resourceType":"vehicle"}
```

引用的资源由主平台唯一 `resources` 集合保存，配置沿用 `aw-hil.native-dynamics/2`，兼容读取 `aw-hil.native-mass/1`。引用必须存在、处于 active 状态，精确版本配置有效，`nativePhysics.blueprintId` 与车辆资产蓝图完全一致。旧资产和旧场景无此字段时，序列化不增加 null 字段、不改变原摘要。

资产版本保存时，在平台资源记录的私有 `dynamicsProfileSha256` 中固定配置摘要；历史资产版本保留各自摘要。摘要使用平台 `execution_preflight.content_hash`，不复制第二份物理配置。资产读回与场景新建、更新、发布、读回都核对精确版本及摘要，禁止替换成当前版本。场景 Actor 的引用必须与所引用资产精确版本的默认引用一致；不允许实例自行补绑、覆盖或遗漏。改变动力学须保存新的资产版本或建立独立资产，已有实例保持旧版本绑定。

被当前/历史资产或场景引用的动力学资源禁止删除；资源升版不得淘汰仍被引用的历史版本。旧场景的 metadata-only 读取保持原有缺资产或缺模型原件可读行为，新动力学引用仍必须验证。正式 Run 继续使用原冻结、租约、逐字段写入/回读和恢复流程，本引用不授予新执行入口。

## 编辑器接口

前缀 `/api/v1/scene-editor/vehicle-dynamics`，JSON 回执带 `contract=aw-hil.vehicle-dynamics/1`。所有请求要求可信入口核验后提供唯一 `X-AW-User`，仅转发身份与 Authorization，不补管理员身份。参数能力矩阵由主平台提供，编辑器不另造一套可写字段判据。

| 方法与路径 | 输入 | 输出 data |
| --- | --- | --- |
| GET `/capabilities` | 无 | 主平台 `/api/v1/dynamics/capability-matrix` 的原矩阵 |
| GET 根路径 | 无 | `{profiles:[profile],total}`，仅列原生车辆动力学资源 |
| GET `/{resourceId}/versions/{version}` | 正整数精确版本 | `profile`，禁止用当前版替代丢失版本 |
| POST 根路径 | `{name,config}` | `profile` 与 `storageVerified:true` |
| PUT `/{resourceId}` | `{name,config,expectedVersion}` | 升版后的 `profile` 与 `storageVerified:true` |

`profile` 包含 `resourceId`、`resourceVersion`、`resourceType:"vehicle"`、`name`、`config`、`blueprintId` 和 `sha256`。`config` 保留主平台完整配置。新建/更新使用 `/2` 并声明 `targetCarlaVersion`；旧 `/1` 可显式读入设计，再另存为 `/2`，读取本身不改旧数据。参数范围、目标版本支持度和来源要求由原平台写端最终验证。

请求与回执上限各 1 MiB，沿用配置的有限正超时。写操作只发送一次，成功后另发 GET 读取精确版本，对比配置、摘要、版本、蓝图和名称才确认保存。明确 4xx 拒绝（请求超时除外）标记未写；断连、超时、异常成功回执、写后读回失败或不一致返回 `outcomeUnknown:true`，禁止自动重发。生成、保存与 CARLA 应用分别判定，`productionAccepted=false`。
