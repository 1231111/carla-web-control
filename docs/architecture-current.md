# 当前平台架构（CARLA 1.0）

核对日期：2026-12-29 UTC。依据：当前工作区源码及进程清单，基线提交 `5570eda`。本文描述已实现的软件结构；S1/I1/C1/L1 是登记的部署角色，端口是默认配置，不表示服务目前在线，也不表示已经完成生产验收。

**总体结构**

当前平台采用“模块化管理后端 + 独立仿真运行服务 + 独立算法/云控/HIL 服务 + 分层数据服务”的结构。管理域集中在一个 FastAPI 进程内，执行域和数据域按服务拆分。

本文同时展开功能架构与服务架构。功能域以下方当前路由和实际挂载组件为依据；功能入口已接线、真实环境可运行和生产验收是不同结论。

**功能架构：当前业务入口**

```mermaid
flowchart TB
    ROOT[CARLA 1.0 测试平台]
    ROOT --> SC[场景平台<br/>场景库、版本与独立编辑器]
    ROOT --> ALG[算法与 AI 考试<br/>六类合同、登记体检、冻结执行]
    ROOT --> CLOUD[云控平台功能域<br/>隔离四车协同、正式 cloud-four 考试]
    ROOT --> ASSET[车辆与环境资产<br/>车辆、传感器、环境与动力学档案]
    ROOT --> RUN[仿真工作站与任务<br/>视口、配置、运行控制与专项测试]
    ROOT --> HIL[HIL 接入<br/>设备、映射、会话与控制适配]
    ROOT --> RESULT[测评与报告<br/>指标、规则版本、结果与证据]
    ROOT --> DATA[数据中心<br/>编目、关联、导出与归档]
    ROOT --> LOOP[业务闭环<br/>需求、缺陷、复测与验收]
    ROOT --> ADMIN[平台管理<br/>项目、资源监控、权限审计与能力注册]
```

| 当前导航分组 | 实际入口 | 已接线功能及边界 |
| --- | --- | --- |
| 准备考题 | `/scenarios`、`/scenario-editor` | 场景库及版本、独立场景编辑器；标准格式和原生引擎能力按具体合同核验 |
| 接入考生 | `/algorithms`、`/cloud-control`，另有 `/ai-exam` | 算法目录与版本、六类被测合同、云控协同、正式 AI 考试；各类资格和适配范围不同 |
| 配置考场 | `/resource-library` | 车辆、传感器、环境资产与动力学档案；档案配置和实际引擎生效分开核验 |
| 开始测试 | `/`、`/tasks` | 合并工作站、视口与传感器窗口、配置槽位、任务/计划、运行与监控；含单车、云控、HIL 入口及制动专项 |
| 查看成绩 | `/reports`、`/data-center`、`/business-loop` | 测评结果、指标/规则版本、报告、数据编目与导出、需求追溯、缺陷整改复测及验收门禁 |
| 平台管理 | `/projects`、`/resources`、`/system`、`/requirements` | 项目、资源监控、权限审计、能力注册与证据映射 |

工作站目前实际挂载相机和检测视口、LiDAR 及其他传感器窗口、Actor 检查、手动接管、参与者责任链视图；配置包含车辆、场景、算法、传感器、环境档案、动力学、评价目标与同场交通。运行控制还包含版本、制动、交通/行人和场景导入入口。环境槽位目前明确为“保存档案，暂不写引擎”，不能将界面配置统一写成已即时生效。

`/resource-library` 的车辆页签当前用于只读核对、版本和导出；任务动力学编辑实际在首页配置弹层，独立编辑器另有动力学制作工具，不能将资源页本身写成车辆编辑入口。

`/services/*` 的七类服务控制台目前是静态能力/通信/部署说明及跳转导航，不是服务启停控制器或实时健康监控。`/simulation`、`/closed-loop`、`/sim-workstation` 是合并入口的重定向，不重复计为独立功能应用。可选 Agent memory 属于 API 能力，未形成完整业务 Agent。

**服务架构：进程与运行调用**

`modules/processes.json` 登记了 **11 个应用/进程条目：9 个 HTTP 服务、1 个复制 Worker、1 个工作站 Web 应用**。因此后端项目共 10 个；场景编辑器的页面和 API 由同一个后端服务提供。CARLA、Redis、可选 PostgreSQL、外部被测程序和物理设备不计入这 11 个条目。

```mermaid
flowchart TB
    subgraph Browser[浏览器]
        W[主平台与合并工作站视口]
        E[独立场景编辑页面]
    end
    subgraph S1[S1：管理与仿真运行]
        P[platform-api :8000<br/>管理、权限、版本、任务与 Run 编排]
        ED[scene-editor-service :8010<br/>页面、制作工具、草稿与作业]
        S[simulation-service :8001<br/>世界写入、同步帧、传感器、控制路由]
    end
    subgraph I1[I1：被测对象接入]
        A[algorithm-service :18101<br/>注册校验、租约、适配器执行]
        C[cloud-control-service :18102<br/>BSM、协同调度、约束校验、ACK]
        H[hil-gateway :18107<br/>设备映射、会话与硬件协议]
    end
    X[外部软件被测实现<br/>进程 / 容器 / gRPC]
    HW[物理被测设备<br/>Ethernet / CAN]
    CARLA[CARLA 1.0<br/>原生世界、传感器与物理仿真]
    AR[archive-service :18106<br/>L1 正式证据与冷归档]

    W -->|HTTP / WebSocket| P
    W -.->|SSO 跳转| E
    E --> ED
    ED -->|正式场景与资产操作| P
    P -->|任务冻结与运行编排| S
    P -->|对象登记 / 体检 / 版本查询| A
    P -.->|设备管理与监控| H
    S -->|唯一平台世界写入口| CARLA
    S -->|租约 / 逐帧调用 / 释放| A
    A --> X
    A -->|HIL 适配器| H
    H --> HW
    S -->|云控约束、输出校验与 ACK| C
    S -->|正式考试直接写入| AR
    P -->|正式考试回放与评价读取| AR
```

图中实线表示请求或数据提交方向，响应沿原调用返回；虚线表示页面跳转或管理链。普通原始传感器数据链单列于后文。

**服务与部署角色**

| 登记角色 | 应用/服务 | 默认端口 | 实际职责 | 源码目录 |
| --- | --- | --- | --- | --- |
| S1 | workstation | 开发 5173；预览 4173 | Vue 3 / TypeScript / Three.js 主平台与工作站 | `apps/sim-workstation` |
| S1 | platform-api | 8000 | 统一管理入口、权限、版本、任务冻结、Run 编排、评价与数据目录 | `modules/platform/services/platform-api` |
| S1 | simulation-service | 8001 | CARLA 接入、Actor 生命周期、同步步进、传感器、控制与正式考试运行 | `modules/simulation/services/simulation-service` |
| S1 | scene-editor-service | 8010 | 独立编辑页面、制作/道路/资产/建模工具、草稿与作业 | `modules/scene-editor/services/scene-editor-service` |
| I1 | algorithm-service | 18101 | 被测实现版本校验、资源/槽位租约、适配器执行与有限影子切换 | `modules/algorithm_center/services/algorithm-service` |
| I1 | cloud-control-service | 18102 | 四车 BSM 校验、协同策略/预约、约束与外部输出校验、ACK 及审计 | `modules/cloud_control/services/cloud-control-service` |
| I1 | hil-gateway | 18107 | 硬件设备登记、映射、会话、心跳与急停接口 | `modules/hil_gateway/services/hil-gateway` |
| C1 | ingestion-service | 18103 | 远端原始传感器包接收与热存储 | `modules/data_storage/services/ingestion-service` |
| C1 | replay-service | 18104 | 从一个明确配置的上游只读提供清单与样本 | `modules/data_storage/services/replay-service` |
| C1 | replication-service | 无监听端口 | 按 Run 显式执行复制、冷端校验并保存回执，完成后退出 | `modules/data_storage/services/replication-service` |
| L1 | archive-service | 18106 | 正式考试证据及原始包冷归档、封存与读取 | `modules/data_storage/services/archive-service` |

角色可以分机部署，也可在本地合并运行；不能从登记推断当前已有四台在线服务器。4173 是工作站预览端口，生产对外入口由部署的 HTTP(S) 服务决定。算法服务还可按配置开启 gRPC 端口，不是所有正式考试调用都经过 gRPC。

**8000 内部的模块结构**

`app/main.py` 是装配入口。下列模块共享 platform-api 进程，不能按目录数量当成独立微服务：

| 内部模块 | 当前职责 |
| --- | --- |
| platform | 项目、需求与业务闭环、任务、场景、资源与资产库、评价、系统、用户权限、Run 目录、可选 Agent memory |
| simulation 管理模块 | 工作站接入、引擎 HTTP/WebSocket 桥接、运行管理；实际 CARLA 操作交给独立 8001 服务 |
| 云控任务与 Run 管理 | 隔离四车任务冻结、预检、Run 控制/查询/回放及正式云控考试管理入口；复用平台任务模块，不是新增独立管理进程 |
| algorithm_center 管理模块 | 算法登记、版本、合同与兼容管理；实际候选执行交给独立 18101 服务 |
| data_storage 管理模块 | 数据目录、数据中心与回放入口；远端原始包模式由独立数据服务承担热包写入、复制与归档，本地模式仍由仿真节点本地归档 |

共享的 `cluster_runtime/` 保存考试、帧、传感器包、传输及证据合同；它是代码库，不是额外运行服务。部分 `app/*.py` 只是兼容导入层，实际实现已经移到模块目录。

主平台的 `/api`、`/engine-api`、`/engine-ws` 统一进入 8000，工作站不直接获得 8001 执行凭据。当前前端已将 `/sim-workstation` 重定向首页，将 `/closed-loop` 重定向首页控制面板，因此工作站视口已经合并到主平台。

场景编辑器以 `app.site:app` 在 8010 同时提供页面和 API。主平台经配置的编辑器地址及 SSO 跳转到 `/compose`；编辑器拥有本地制作草稿和工具作业，正式场景库、资产版本、权限与 Run 记录仍由 8000 管理。

**云控平台功能域：两套并存的工作流**

云控在当前平台中由“业务页面 + 8000 任务/Run 管理 + 8001 四车运行 + 独立云控服务 + 评价/证据”共同构成，不能只用 18102 一个节点代表全部功能。云控页面属于主平台 Web 应用，云控运行服务独立部署；当前进程清单没有另登记一个独立的云控 Web 应用。

| 功能层 | 当前实现 | 边界 |
| --- | --- | --- |
| 隔离四车任务配置 | 工作站 `multi-vut` 模式挂载 `FleetTaskComposer`；项目/任务、V1–V4 车型、步数、动力学、可选同场交通和 BSM 测试工况 | 创建执行受能力、空世界/地图、版本、凭据及资源门禁约束 |
| 云控调度页面 | `/cloud-control` 实际挂载 `FleetControl`；Run 搜索/选择、启动、停止回收、状态查询 | 写入结果未知后只读对账，离开页面不等于停止执行 |
| 隔离结果与报告 | `FleetReplay` 分页选帧；逐车 BSM、指令、优先级、目标/实测速、控制、ACK、告警、注入前后、恢复、里程/RMSE 和 JSON 摘要；测评页可只读复用 | 该组件是证据表格与分页读取，不是连续轨迹播放器或 3D 重演 |
| 正式云控考试 | `/ai-exam` 的 `cloud-four`；候选登记/体检、精确场景、冲突区、优先级、逐车路线、冻结及正式 Run | 与旧隔离 `/cloud-control/runs` 使用不同合同及运行链 |
| 云控运行服务 | BSM/时序校验、协同策略、预约/冲突约束、命令与 ACK、降级恢复及审计；正式考试还校验外部候选输出 | CARLA 世界时钟和实际车辆控制属于 8001；正式外部候选由 18101 执行 |

隔离世界四车链为：工作站配置 → 8000 保存/冻结任务与预检 → 显式创建 Run → `/cloud-control` 启停/查询 → 8000 FleetRuns → 8001 `/api/engine/fleet/*` → 云控调度（本机隔离或 mTLS 远端）→ 8001 执行 CARLA/回读 → 平台 Run 证据/分页回放/报告。该链车端使用 8001 内置控制器；它不是正式 `cloud-four` 的别名，也不要求逐车算法都经 18101 执行。

正式四车链为：`/ai-exam` → 8000 正式考试入口 → 8001 `ExamRuntime` → 18101 外部云控与各车控制候选 + 18102 约束/输出校验和 ACK → CARLA 回读 → 18106 正式考试归档。具体帧内顺序见下一节。

标准 `cloud-control-service/main.py` 使用集群 mTLS 入口，默认端口 18102，同时装配原有调度/ACK API 和正式考试 API。BSM 异常注入仅限另行启用的本机隔离测试链；集群标准入口明确拒绝注入，不能把旧隔离任务里的工况字段解释成生产远端任意注入能力。主平台旧的合成报文/外部任意 BSM 注入入口已经关闭，与服务仍保留的隔离测试 `inject` 路径区分。

云控服务自己的调度/审计日志和平台 Run/报告具有不同归属。服务健康信息中的 `productionAccepted` 仍为 false；已有源码功能、历史运行证据及生产验收结论必须分别判断。云控候选运行中组切换及硬件控制权热交接仍属于未完成边界。

当前协同测试按固定四车和冻结约束组织。基础策略包含跟车限速、交点让行与预约；正式考试运行拒绝变道意图，不能用旧协议的车道内偏移推导出跨车道路径规划能力。ACK 由运行时报告并由云控校验，不等于云控服务独立观测 CARLA 或真实车辆执行。

**正式 AI 考试（含 cloud-four）的控制链**

1. 用户在主平台选择场景、算法版本和输入配置。8000 校验身份、归属及版本，冻结任务和 Run，再请求 8001 执行。
2. 8001 内的 `ExamRuntime`、制作事务、Actor 调度及 `MutationGate` 协调世界变更、同步帧、传感器、控制与清理。每个 CARLA 世界的平台内写入收口在仿真服务，被测算法通过返回合同内的输出参与运行；外部 CARLA SDK 客户端不在此软件仲裁范围。
3. 8001 向 18101 获取执行租约并提交逐帧输入。18101 通过进程 NDJSON、容器 NDJSON、gRPC 或 HIL 适配器调用被测实现，输出返回 8001。前三种适配器按感知、定位、规划、控制、端到端、云控六类合同接入；HIL 目前仅允许 `control` 直控接入。
4. 正式四车任务当前冻结为外部云控候选：8001 → 18101 执行 `cloud_control` 候选 → 8001 → 18102 校验候选输出/约束 → 8001 分配各车目标/约束，并通过 18101 执行各车 `control` 候选。8001 完成四车约束路由后先向 18102 提交 `constraint-applied` ACK，再聚合写入 CARLA 并推进 F+1，原生控制回读后提交 `native-readback` ACK。18102 不直接控制 CARLA。
5. 8001 将正式考试的冻结、执行占用、blob、帧、事件、事故与封存证据直接写入 18106；8000 从该归档读取证据进行回放与评价。

HIL 网关及协议链已经有代码实现；真实物理设备适配、时序、联锁和验收需要按具体设备验证，不能仅凭接口存在认定已通过实物资格验证。

**两条数据链**

```mermaid
flowchart TB
    EX[正式考试 ExamRuntime] -->|直接写 /internal/v1/exam/*| AR[archive :18106]
    P[platform :8000] -->|考试回放 / 评价读取| AR

    RAW[普通原始传感器 RawSensorRecorder]
    RAW -->|local：代码默认| LOCAL[仿真节点本地 raw-sensor-archives]
    RAW -->|remote：显式配置| IN[ingestion :18103 热存储]
    JOB[replication 单次 Worker] -->|读取已确认封存的 Run| IN
    JOB -->|上传、封存、独立冷读复核| AR
    CLIENT[仿真 / 平台原始样本读取] --> RE[replay :18104 只读]
    RE -->|配置上游为 ingest| IN
    RE -->|或配置上游为 archive| AR
```

- **正式考试链**直接进入 archive 的考试 API，不依赖 ingestion、replication、replay 三个服务。
- **普通原始传感器链**支持 local 和 remote；代码默认 local，部署示例显式选择 remote。远端 v1 包覆盖相机 BGRA、LiDAR XYZI 和雷达原始包。
- replication 需要显式指定 Run 执行，是单次 Worker，不是自动常驻的冷热流转管线。
- replay 启动时固定选择 ingest 或 archive 作为单一上游，两条图示连线是配置选项，不会自动混源或故障切冷。
- 平台数据中心另有可选只读聚合查找，顺序为 replay → archive → ingest；这是管理侧行为，与 replay 服务自身的单上游策略不同。

**持久化与身份边界**

| 组件 | 当前用途与边界 |
| --- | --- |
| 平台本地 JSON / 文件 | 管理实体、场景、评价、回放及数据目录等；不是统一业务 PostgreSQL |
| SQLite + 内容寻址文件 | 统一 Run 仓库的关系索引与不可变对象文件 |
| 算法 registry.json | 保存算法/组合登记；运行租约与影子状态仍有进程内状态 |
| Redis | 平台登录会话与编辑器单次 SSO 票据；不是算法运行队列 |
| PostgreSQL（可选） | 只用于平台内 Agent memory 的 `aw_hil_memory` schema；不是全平台业务库或完整 Agent 执行器 |
| ingestion 私有目录 | 热原始包；服务独占自己的目录 |
| archive 私有目录 | 原始包冷归档及 `exam/` 正式考试证据；服务独占自己的目录 |
| replay / replication | replay 只读上游；replication 保存自己的复制回执，不共享上游写目录 |

平台前端把随机 Bearer token 存在当前标签页的 `sessionStorage`。Redis 存 token 摘要及会话元数据；编辑器通过限目标、短时、单次 SSO 票据建立关联，并在保护请求时回平台校验父会话与当前角色。正式启动脚本和配置示例启用会话强制校验；裸应用代码的环境开关默认值并不等于正式配置。

平台与仿真之间使用部署执行凭据，浏览器不取得该凭据。跨节点内部服务使用各自配置的受信传输与作用域凭据；不能把示例部署要求当成当前在线 TLS/mTLS 已验证。Agent memory 未配置时仅该模块不可用，其余平台模块可启动。

**当前架构的能力边界**

已实现任务之间选择/替换被测版本，以及受限的控制或直控端到端候选影子运行和明确帧边界切换。六类对象合同、适配器及服务拆分已经存在。

通用运行图修订、完整实例加载/预热/排空/摘除/恢复状态机、六类对象统一运行中切换、四车云控组原子切换和物理 HIL 控制权热交接尚未形成完整平台能力。[热插拔实施设计](technical-design/runtime-object-hotplug.md) 仍明确标为设计提案，不能画成当前已部署的运行时组件。现有进程内租约、文件持久化和单世界调度结构也不能直接等同于多副本高可用或生产验收通过。

**核对依据与交付范围**

| 事实 | 主要依据 |
| --- | --- |
| 服务数量、角色与默认端口 | [进程清单](../modules/processes.json) |
| 平台进程装配与实际持久化 | [平台入口](../modules/platform/services/platform-api/app/main.py)、[平台模块路由](../modules/platform/services/platform-api/modules/platform/api/router.py)、[Run 仓库](../modules/platform/services/platform-api/modules/platform/modules/tasks/infrastructure/run_repository.py) |
| 工作站入口与代理 | [前端路由](../apps/sim-workstation/src/router.ts)、[代理配置](../apps/sim-workstation/vite.platform.config.ts) |
| 当前功能导航与工作站挂载 | [导航](../apps/sim-workstation/src/app/layout/nav.ts)、[工作站首页](../apps/sim-workstation/src/modules/dashboard/views/DashboardView.vue)、[配置台](../apps/sim-workstation/src/modules/dashboard/views/BenchDeck.vue)、[服务说明页](../apps/sim-workstation/src/modules/service-consoles/views/ServiceConsoleView.vue) |
| 云控业务入口与管理链 | [云控页面](../apps/sim-workstation/src/modules/cloud-control/views/CloudControlView.vue)、[四车配置](../apps/sim-workstation/src/modules/cloud-control/views/FleetTaskComposer.vue)、[运行控制](../apps/sim-workstation/src/modules/cloud-control/views/FleetControl.vue)、[证据回放](../apps/sim-workstation/src/modules/cloud-control/views/FleetReplay.vue)、[管理 API 客户端](../apps/sim-workstation/src/modules/cloud-control/api/client.ts)、[平台 FleetRuns](../modules/platform/services/platform-api/modules/platform/modules/tasks/domain/fleet_runs.py) |
| 正式云控入口与服务协议 | [正式考试页面](../apps/sim-workstation/src/modules/algorithms/views/ExamCenterView.vue)、[云控标准入口](../modules/cloud_control/services/cloud-control-service/main.py)、[云控集群入口](../modules/cloud_control/services/cloud-control-service/aw_cloud_control/cluster_api.py)、[云控 API](../modules/cloud_control/services/cloud-control-service/aw_cloud_control/api.py)、[云控考试 API](../modules/cloud_control/services/cloud-control-service/aw_cloud_control/exam_api.py) |
| 编辑器页面/API 与平台代理 | [编辑器站点](../modules/scene-editor/services/scene-editor-service/api/app/site.py)、[编辑器 API](../modules/scene-editor/services/scene-editor-service/api/app/main.py) |
| 正式运行与归档调用 | [ExamRuntime](../modules/simulation/services/simulation-service/application/runtime/exam_runtime.py)、[考试客户端](../modules/simulation/services/simulation-service/application/runtime/exam_clients.py)、[云控运行](../modules/simulation/services/simulation-service/application/runtime/cloud_exam_runtime.py) |
| 算法适配与切换 | [算法注册执行](../modules/algorithm_center/services/algorithm-service/application/exam_registry.py)、[适配器](../modules/algorithm_center/services/algorithm-service/infrastructure/exam_adapters.py)、[切换实现](../modules/algorithm_center/services/algorithm-service/application/exam_switching.py) |
| 原始包与数据服务 | [仿真数据客户端](../modules/simulation/services/simulation-service/application/runtime/data_client.py)、[replay 入口](../modules/data_storage/services/replay-service/main.py)、[replication 入口](../modules/data_storage/services/replication-service/main.py)、[archive 入口](../modules/data_storage/services/archive-service/main.py) |
| 身份与可选记忆存储 | [会话实现](../modules/platform/services/platform-api/modules/platform/modules/system/domain/auth_sessions.py)、[编辑器会话](../modules/scene-editor/services/scene-editor-service/api/app/editor_session.py)、[Agent memory 说明](../modules/platform/services/platform-api/modules/platform/modules/agent_memory/README.md) |

旧 `docs/architecture-carla.md` 中的平台直连 CARLA、旧目录与 Demo 描述，以及部分 README 的服务数量/独立工作站路由描述，均不能作为本文当前结构的依据。

本文档按实际调用与组件挂载关系核对，并经过独立复核。当前修订仅补全文档的功能架构与云控工作流；未修改运行代码或接口，未连接 CARLA 或在线服务，未进行构建、运行时测试、性能测试或部署验收。架构说明已完成源码核对，运行环境状态及生产指标未验证。
