# 平台与仿真持久数据归入模块

依据：用户2026-12-24追加纠正、总规格V1.2.83 §78.36。前轮仅迁源码并保留原数据位置的临时策略已结束。平台和仿真的本机持久数据已实际迁至模块内服务，默认路径及Windows入口不再回退根`services/`。

## 实际迁移

| 迁移前 | 迁移后 | 文件数 |
| --- | --- | --- |
| `services/platform-api/data/` | `modules/platform/services/platform-api/data/` | 1275 |
| `services/platform-api/app/data/` | `modules/platform/services/platform-api/app/data/` | 654 |
| `services/simulation-service/data/` | `modules/simulation/services/simulation-service/data/` | 1 |

迁移前确认8000/8001/8010无监听，没有相关写进程。三个目的目录原先不存在；所有操作校验源和目标解析后均在当前工作区，拒绝重解析点与目标覆盖。Windows阻止父目录直接重命名后，改为同工作区逐文件重命名，迁移前后逐文件核对相对路径、大小和SHA-256，1930文件完全一致。旧数据目录已不存在，没有留下数据副本、链接或回退。

证据：[迁移前清单](evidence/module-state-migration/data-before.json)、[移动核对](evidence/module-state-migration/data-move-verification.json)、[验证后复核](evidence/module-state-migration/final-checks.json)。1928份可解析JSON未发现旧平台/仿真绝对数据根引用，未改数据内容，见[数据路径审计](evidence/module-state-migration/embedded-data-path-audit.json)。文件数以本轮迁移前快照为准，前轮1934文件属于当时状态记录。

根`services/`现已移除。其余内容已审查为README、缓存、与模块内字节相同的场景静态构建和重复Node依赖，无业务数据、源码或重解析点，也无使用该目录的活进程。递归删除被自动审批规则以“blocked by policy”拦截，采用可恢复的同工作区归档：`.local-cache/module-state-migration/legacy-services/`。此缓存被Git与Docker上下文忽略，运行与发布均不引用它；未重试其它删除方式。见[缓存归档记录](evidence/module-state-migration/legacy-generated-archive.json)。

## 代码与数据边界

- 平台`DATA_SERVICE_DIR`固定为当前服务目录。场景、管理、评估、数据中心、回放的五类默认路径随服务归属；`LEGACY_SERVICE_DIR`仅作为同值兼容导出，不指向根目录。
- 仿真使用当前服务的`data/`；Windows启动、网关恢复和版本切换使用同一数据位置，删除旧目录自动复制行为。`AISTAR_DATA_DIR`及各平台显式环境变量覆盖保持。
- 仓库外平铺发行包仍只使用包内源码和自身数据目录；本机持久数据不进入发行包。六个其它服务未使用的旧数据路径函数已移除，TLS测试助手五个源码入口同步修正。
- 算法库与场景模块自身`.modeling`、`.venv`等模块内位置保持。未扩移凭据或外部工具，未启动或切换现场服务，未连接CARLA或创建Run。

## 修改与验证对应关系

各组有交叉，不累加为独立测试总数。

| 修改范围 | 验证 |
| --- | --- |
| 平台五类存储、默认路径、显式覆盖、源码与平铺包入口 | 20项及10子断言通过；71旧别名同对象；平台包实际生成、仓库外只从包内导入，默认数据目录均在包内。见[平台汇总](evidence/module-state-migration/platform-verification.json) |
| 仿真状态、启动、恢复、版本切换 | 62项关联测试通过，包含私有状态保存后在另进程重开；7个服务检查与5个TLS助手入口解析通过。见[仿真汇总](evidence/module-state-migration/simulation-state-summary.json) |
| 服务源码布局与发行边界 | 8个角色独立制品仓库外导入，发行文件归属/共享摘要和模块边界测试：15项及674子断言通过。见[发行与边界](evidence/module-state-migration/packages-boundaries.txt) |
| 迁移后最终检查 | 平台/仿真模块检查、模块边界、离线清单/端口/唯一写者、差异空白检查通过；1930文件再次逐一核对摘要，根services不存在。见[最终核对](evidence/module-state-migration/final-checks.json) |

本轮无页面业务或类型变动，未重复运行前端构建与无关全量测试。既有平台/场景失败与CARLA、UE/Cook、正式Run生产门禁继续保留，本轮数据位置整理不构成生产验收，`productionAccepted=false`。

当前结果已完成用户授权的数据归属整理，未新增框架、依赖、服务、数据库或API，未自动提交Git。
