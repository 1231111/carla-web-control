# 功能模块包含完整独立服务工程

> 后续补全：本文保留源码迁移时点的原数据路径核对记录；按用户追加要求，总规格V1.2.83 §78.36已将平台与仿真数据实际迁至模块内服务，最新位置和核对见[数据迁移报告](module-state-migration.md)。

阶段/依据：用户 2026-12-24 明确纠正及总规格 V1.2.82 §78.35。完整服务包已从根 `services/` 实际迁入所属功能模块；一级模块下保留独立服务工程和各自部署入口。

## 当前目录与进程

```text
modules/
  platform/services/platform-api/
  simulation/services/simulation-service/
  algorithm_center/services/algorithm-service/
  cloud_control/services/cloud-control-service/
  data_storage/services/
    ingestion-service/
    replay-service/
    replication-service/
    archive-service/
  scene-editor/services/scene-editor-service/
  processes.json
apps/sim-workstation/
```

| 功能模块 | 实际完整服务工程 | 原进程边界 |
| --- | --- | --- |
| platform | `modules/platform/services/platform-api` | S1，8000，平台业务与编排 |
| simulation | `modules/simulation/services/simulation-service` | S1，8001，CARLA 世界唯一写者 |
| algorithm_center | `modules/algorithm_center/services/algorithm-service` | I1，18101，独立算法推理 |
| cloud_control | `modules/cloud_control/services/cloud-control-service` | I1，18102，云控 |
| data_storage | `modules/data_storage/services/ingestion-service` | C1，18103，采集 |
| data_storage | `modules/data_storage/services/replay-service` | C1，18104，回放 |
| data_storage | `modules/data_storage/services/replication-service` | C1，复制 worker |
| data_storage | `modules/data_storage/services/archive-service` | L1，18106，长期归档 |
| scene-editor | `modules/scene-editor/services/scene-editor-service` | S1，8010，场景编辑 |

[进程登记](../../../modules/processes.json)包含九个后端服务和一个独立工作站站点。前端本轮保持 `apps/sim-workstation/`。数据存储是一个一级功能模块，内部四个部署进程分别保留。平台 8000 内的场景/任务编排、数据管理/本地回放、算法登记仍在平台服务自己的 `modules/` 内，不能因名称相似迁进 8001 或算法推理进程。18110 试验入口仍未登记为生产服务。

一级功能模块的 `module.json` 声明实际 API、业务、契约、测试、部署路径及拥有的服务，检查/打包入口委托本模块中的真实服务。服务包自己维护依赖、配置、入口、测试、契约和发行清单。[模块清单](module-inventory.json)按当前真实位置重新生成，共 51 份：6 个一级功能、9 个独立服务、17 个平台内部业务模块和 19 个前端模块；五类归属路径均存在。根 `services/` 仅保留原机器数据、缓存、环境及生成产物，没有第二套业务实现。

## 源码、数据和发布边界

平台实际迁移 569 个源码、配置、测试和文档文件；场景编辑实际迁移 1019 个源码、契约、素材和文档文件。各独立服务的 API、业务、契约、测试和部署工程均随服务迁入所属模块。启动脚本、打包器、Docker/Compose、契约发布器、只读边界检查和相关测试引用已同步。

平台使用自身的位置解析模块识别明确的源码 checkout；71 个旧 `app` 别名仍委托同一实现对象，平台被别名装载时不依赖场景服务的同名 `app`。平台原 1934 个运行数据文件路径及 SHA-256 完全保持，六类默认持久目录保持。受控 Blender 工具源码随工程迁入服务的 `tools/blender`；实际外部工具配置、数据、凭据和环境不搬动。

场景原 `.modeling`、`.local-tools.json`、`.venv`、Node 依赖和生成产物保留在原机器位置，仅明确源码布局与 `.source-checkout` 标记同时成立时兼容。发行包排除此标记、机器数据、依赖环境和测试支持，仓库外只从包内加载源码，不搜索任意祖先目录。场景契约仍由发布器按版本/摘要发布到平台和仿真服务，确定 LF 字节保持；服务之间经已有接口与显式公共传输契约协作，不复制私有业务实现。

## 修改与验证对应关系

下列组存在交叉，不累计为独立测试总数。平台与运行时目录/部署修改执行对应后端验证；场景 Web 位置及构建边界变化执行对应 Web、类型和构建验证；主工作站只修补验证脚本和 WASM 测试中的服务引用路径，执行对应单文件 5 项、脚本语法与路径检查，不重复无关前端全量或构建。

| 修改范围 | 最终验证与证据 |
| --- | --- |
| 平台宿主、导入、默认路径和 API | 71 别名同对象且来自模块内源码；公开 API/入口 30 项及 13 子断言、HTTP 43 项及 21 子断言通过；155 路径及完整 OpenAPI 与原入口一致；[平台汇总](evidence/service-in-modules/platform-verification.json) |
| 平台持久文件保留 | 原 1934 文件同路径、同 SHA-256；[状态核对](evidence/service-in-modules/platform-preserved-state.json) |
| 一级模块的真实检查/打包入口 | 六模块检查均通过，平台/仿真/算法/云控/存储八个角色包实际生成；[检查](evidence/service-in-modules/feature-checks.json)、[包清单和摘要](evidence/service-in-modules/feature-packages.json) |
| 发布器、模块/进程登记和服务边界 | 23 项及 691 子断言通过，含八角色包仓库外导入及服务来源限定；模块边界、双 Compose config、离线清单/端口/单写者检查通过；[发布与边界测试](evidence/service-in-modules/packages-final.txt) |
| Windows 统一启动路径 | 72 项及 39 子断言通过；[启动验证](evidence/service-in-modules/windows-launch.txt) |
| 运行时七服务源码、物理/契约回归和数据保留 | 109 个 unittest + 3 个 pytest（共 112）通过；七工程 `compileall` 与平台/算法隔离导入通过；仿真 `platform_state.json` SHA-256 保持；本次外围引用修补另有前端 5 项通过（定向合计 117）；[运行时汇总](evidence/service-in-modules/runtime-migration-final.json)、[运行时测试](evidence/service-in-modules/runtime-migration-tests.json)、[引用修补](evidence/service-in-modules/runtime-migration-reference-checks.json) |
| 场景路径、状态兼容、配置 CLI 和包边界 | 30 项及 22 子断言通过；[场景汇总](evidence/module-services/scene-verification.json) |
| 场景 Web 引用及独立构建 | 4 文件 88 项通过，类型检查和 Vite 构建通过；[Web 测试](evidence/module-services/scene-web-tests.txt)、[构建](evidence/module-services/scene-web-build.txt) |
| 场景契约、API、平台绑定 | 集成 24 项通过、1 项既有机器路径失败；API 29 项通过、7 项条件跳过、7 项既有认证断言失败；[场景细节](module-services-scene.md) |
| 场景契约发布与部署 | 发布器 `--check`、源码编译/基础检查、Compose config 通过；source/runtime 包分别 497/315 个成员，摘要、仓库外解压入口及默认配置一致性通过；[双包验证](evidence/module-services/scene-release-verification.json) |

场景的 7 项失败已将 Git HEAD 的原业务、契约和测试实际提取到仓库外复现：匿名请求返回 401，与旧断言不一致；相关业务和测试字节不变。另 1 项集成失败因本机缺少测试硬编码的 `U:/tool/Carla-1.0-Win64-Shipping`，原内容检查器同样报告缺运行时/打包工具。没有放宽认证或修改旧断言；[原入口失败证据](evidence/module-services/scene-auth-baseline.txt)、[源码身份核对](evidence/module-services/scene-baseline-identity.json)。

## 完成范围及剩余门禁

本轮完成用户授权的目录归属纠正，HTTP/WS、权限、状态机、数据所有权、进程/端口与部署角色保持。未启动、切换或重启现场服务，未连接 CARLA、创建 Run 或改变世界。

既有平台全量失败及本轮已复现的场景基线失败继续保留，整个平台全量门禁未过。真实 UE/Cook、目标 CARLA 挂载、原生 Actor、正式 Run 与同 Run 评价/归档/回放仍按原生产门禁验证，`productionAccepted=false`。本轮目录验证不作为生产签收。

§78.32–78.34 及对应报告是历史记录，当前源码位置以 §78.35、本报告和 `modules/processes.json` 为准。未新增框架、依赖、服务或数据库，未自动提交 Git。
