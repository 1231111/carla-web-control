# 自动驾驶 AI 在环测试平台 Vibe Coding 开发总规格书
版本：V1.0 | 用途：Cursor、Claude Code、Codex 等开发工具的统一约束依据

> 本规格根据此前讨论整理，尚未逐条核对原始招标文件。招标条款覆盖性需在原文件可访问后建立追踪矩阵。

## 1. 产品目标与边界
建设可操作、可扩展、可验证的自动驾驶 AI 在环测试平台，由两个独立应用组成：
- **测试管理平台**：项目、场景库、车辆/传感器/环境资源、算法、测试计划/用例/任务、运行实例、测评、数据、报告、资源与系统管理。
- **仿真工作站**：独立显示屏、独立路由、可全屏，以三维场景为中心，完成场景编辑、对象配置、运行控制、监控和回放；视觉参照用户提供的 AWSIM 风格图片，不是普通后台页面。

真实性分级：真实功能、演示模拟功能、未接入功能、待验证能力。演示数据必须标识；未接入引擎不能显示连接成功；未验证能力不得宣称已达标。

## 2. AI开发最高约束
### 文档优先级
1. 本总规格；2. 详细页面规格及图像；3. 流程/时序/状态机；4. 数据模型/API；5. 当前阶段任务书；6. 已验收代码与架构记录。
文件冲突时，AI必须停止并报告，不得自行取舍。

### 禁止行为
- 擅自新增、删除、合并、改变产品模块、布局、流程、数据模型、API、状态机或验收标准。
- 未经批准重构已验收模块。
- 用固定/随机数据冒充真实引擎、算法、传感器、运行或测评数据。
- 用前端动画冒充真实仿真。
- 把核心逻辑全部放在页面组件；将业务数据直接存于Three.js对象并作为唯一数据源。
- 重复创建实体、接口或公共组件；固定延迟代替状态判断。
- 忽略校验、错误、权限、测试、日志、资源释放。
- 未经批准引入框架、依赖、数据库或服务。
- 一次开发多个未验收阶段；修改验收标准以规避缺陷。
- 将未经验证的CARLA/Chrono组合描述为高精度联合仿真。

### 阶段纪律
读取规格→检查代码→确定范围→实现→测试→构建→回归→报告→停止等待验收。未经批准不得进入下一阶段。
变更需说明原因、影响文件/模块/API/数据/测试、风险和回归范围，经批准后更新规格版本并实施。

## 3. 技术基线
前端：Vue 3、TypeScript、Vite、Pinia、Vue Router、Element Plus、Three.js、ECharts、Axios、WebSocket、Vitest、Playwright；Zod可作为校验方案。未经批准不得替换。
建议后端模块化单体业务服务与独立仿真进程：Java/Spring Boot业务服务、MySQL、Redis、WebSocket、MinIO/兼容对象存储；Python可用于引擎适配或数据处理。CARLA负责场景、道路、交通、传感器和仿真运行；Project Chrono作为动力学方向，接入需验证。
业务服务与引擎进程隔离，避免引擎故障导致管理平台不可用。

建议目录：
```text
src/
  app/ (App、router、layout)
  modules/
    workstation/ (components、panels、viewport、scene、objects、runtime、timeline、stores、services、models)
    projects/ scenarios/ vehicles/ sensors/ algorithms/ tasks/
    evaluation/ data-center/ reports/ resources/ system/
  shared/ (components、services、models、utils、constants、types)
  api/ (http、websocket、endpoints)
  assets/ styles/ tests/
```

## 4. UI设计基线
工作站：深色专业仿真软件风格，参照AWSIM；中央视口最大；左侧对象树、右侧属性、底部时间轴/运行面板可调整尺寸和折叠；视口不能被卡片或装饰遮挡；1920×1080作为主验收基准；工作站不显示管理平台侧栏；不得设计成普通后台卡片页。
颜色基线：
| 名称 | 色值 | 用途 |
|---|---|---|
| Background | #0B1120 | 工作站背景 |
| Panel | #111827 | 面板 |
| Panel Secondary | #1E293B | 次级面板 |
| Border | #334155 | 边框 |
| Text Primary | #F8FAFC | 主文字 |
| Text Secondary | #94A3B8 | 次文字 |
| Primary | #3B82F6 | 主操作 |
| Success | #22C55E | 成功 |
| Warning | #F59E0B | 警告 |
| Danger | #EF4444 | 异常 |
| Info | #38BDF8 | 信息 |

统一封装按钮、输入框、下拉框、滑块、弹窗、抽屉、Tabs、Table、Tooltip、Dropdown、Context Menu、Toast、Confirm、状态标签、Panel、Split Panel、Tree、Empty、Loading、Error。公共组件必须定义参数、事件、状态、可访问性和测试。
每页详细规格须包含页面编号/路径/权限/目标/布局图；组件编号/位置/尺寸/状态；按钮触发条件、行为、确认、反馈、错误、权限和测试；表单字段类型/默认值/单位/范围/校验；弹窗关闭规则；加载/空/正常/错误/无权限/演示/未保存状态；快捷键及验收。缺项不得由AI擅自猜测。

工作站布局：
```text
┌─────────────────────────────────────────────────────────────────────┐
│ 标题/项目/场景/保存状态/引擎状态/全屏/退出                           │
├─────────────────────────────────────────────────────────────────────┤
│ 新建/打开/保存/撤销/重做/选择/移动/旋转/测量/视角/网格/运行配置        │
├─────────────┬──────────────────────────────────┬───────────────────┤
│ 对象树/资源 │           三维视口               │ 属性面板           │
│ 搜索/显隐   │ 道路/车辆/参与者/传感器          │ 对象/车辆/环境/传感 │
│ 锁定/定位   │                                  │ 参数/行为/校验      │
├─────────────┴──────────────────────────────────┴───────────────────┤
│ 时间轴/运行控制/实时曲线/事件/日志（切换、折叠、调整高度）             │
└─────────────────────────────────────────────────────────────────────┘
```
管理平台采用Header、Sidebar、Breadcrumb、PageContainer和状态区；工作站保持独立。

## 5. 工作站功能规格
### 顶栏
显示工作站、项目、场景名称/版本、保存状态、引擎状态、全屏、退出。退出时有未保存内容必须提示保存/放弃/取消。

### 工具栏
新建、打开、保存、另存、撤销、重做、选择、移动、旋转、测量、视角、网格、坐标轴、运行配置、校验、运行。每项定义状态、快捷键、禁用条件、逻辑、反馈。

### 对象树
道路/地图、Ego、交通车辆、行人、非机动车、传感器、障碍物、路线、触发器/事件。支持展开、搜索、选择、显隐、锁定、重命名、删除、定位、多选及允许的拖拽。树、属性、视口双向同步；删除确认并处理关联对象。

### Three.js视口
真实Scene、Renderer、Camera、Controls、Light、Grid、坐标轴、Raycaster、Gizmo、对象选取/高亮、Resize、性能监控、Dispose。渲染对象与业务对象分离，实体ID映射。销毁时停止循环、解绑事件、释放资源。

### 属性面板与底部面板
选中实体显示对应属性；未选中显示场景属性。编辑经过统一模型、校验、历史机制；运行快照与编辑态隔离。底部可切换时间轴、运行控制、曲线、事件、日志、传感器数据；有限缓存和降采样，不无限积累。

### 编辑器
选择、移动、旋转、测量、Esc退出工具、Undo/Redo、选中高亮。操作通过命令/历史机制更新统一SceneModel，渲染层订阅模型变化。

## 6. 场景与实体
SceneSnapshot包含schemaVersion、sceneId、map、coordinateSystem、egoVehicle、traffic、sensors、environment、obstacles、routes、events、metadata。实体ID唯一、可序列化、可恢复、可校验和版本化。
车辆：添加/删除、模型、Ego/Traffic角色、位置/姿态、动力学引用/参数、行为、路线。参数字段、单位、范围、模型能力必须在专项规格定义。
交通参与者：车辆、行人、自行车等（按引擎能力）；模型、位置、速度、行为、轨迹、触发条件。
环境：天气、光照、时间、雾雨雪、道路状态、附着系数；映射引擎能力，不支持项明确标识。
传感器：Camera、LiDAR、Radar、GNSS、IMU、Ultrasonic等（按引擎能力）；安装实体/位置/旋转、频率、视场角、噪声、标定参数。定义单位、范围、默认值、校验、预览和支持情况。
场景支持创建、保存、另存、加载、导入、导出、校验、版本、历史、未保存提示。失败保留编辑内容。Run绑定版本或不可变快照。

## 7. Run运行控制
Task是测试组织安排；Run是一次执行实例，一个Task可关联多Run。不得混淆。
建议状态：CREATED→VALIDATING→INITIALIZING→READY→RUNNING；RUNNING↔PAUSED；RUNNING→COMPLETED；运行中/暂停→STOPPING→STOPPED；适用状态→FAILED。转换由状态机管理。
流程：提交→校验场景/算法/资源/能力→创建Run绑定快照→初始化→READY→运行→数据订阅→暂停/恢复/停止→归档→测评。各步骤有超时、失败、错误和明确的重试策略。
按钮：Start仅READY；Pause仅RUNNING；Resume仅PAUSED；Stop限合法状态；Step/倍速仅引擎支持时启用。状态由服务/引擎确认。
监控：车辆、控制量、传感器、事件、指标、引擎状态；标记单位、来源、采样、缺失。断线恢复按序号/时间补偿（若支持）。
回放：加载归档、完整性检查、时间轴、播放/暂停/跳转/倍速、事件定位、视口与曲线同步。不得冒充实时数据。

## 8. 管理平台模块
项目：创建、编辑、归档、权限、成员及关联。
场景库：列表、搜索、过滤、分类、版本、详情、编辑、校验、发布、导入导出；发布版本不可原地篡改。
资源库：车辆、传感器、环境资源的配置、版本、能力、校验、引用、导入导出。
算法：注册、版本、类型、协议、环境、启动、输入输出契约、健康、日志、参数、兼容性；协议选项不等于接入成功，须健康检查和契约验证。
测试计划组织用例；任务绑定场景版本、算法版本、执行配置和测评规则，支持提交、取消、重试策略、状态、结果聚合。
资源：节点、GPU、引擎、队列、运行资源监控和告警。
系统：用户、角色、资源级权限、审计；后端必须校验权限。
报告：关联Run、指标、事件、规则版本、完整性。验收条款追踪需求→模块→功能→测试→证据→结果。

## 9. 测评
指标分类可包括安全、轨迹、控制、动力学、感知、定位、规划、执行、传感器、系统资源。每指标定义ID、名称、类型、描述、数据源、公式、单位、阈值、规则、有效性、版本。Run完成→数据完整性→规则版本→计算→判定→汇总→报告。缺失数据不能默认通过，须标记不完整/无法判定。

## 10. 数据中心
数据类别：Scene、Vehicle、Control、Trajectory、Sensor、Event、Log、Metric、Report。关联Project→Task→Run→场景快照/算法版本/引擎版本/车辆/传感器/事件/指标→Evaluation→Report。定义采集、存储、索引、归档、保留、清理、导出、权限和审计。支持JSON、CSV、场景、轨迹、指标、日志、PDF导出，按Run/任务/时间范围选择。

## 11. 数据模型基线
```typescript
interface Project { id:string; code:string; name:string; description?:string; status:string; createdAt:string; updatedAt:string }
interface Scenario { id:string; projectId:string; name:string; code:string; description?:string; status:string; currentVersionId?:string; createdAt:string; updatedAt:string }
interface ScenarioVersion { id:string; scenarioId:string; version:string; mapId:string; snapshot:SceneSnapshot; validationStatus:string; createdAt:string; createdBy:string }
interface SceneSnapshot { schemaVersion:string; sceneId:string; map:unknown; coordinateSystem:unknown; egoVehicle:unknown; traffic:unknown[]; sensors:unknown[]; environment:unknown; obstacles:unknown[]; routes:unknown[]; events:unknown[]; metadata:unknown }
interface Run { id:string; taskId?:string; scenarioId:string; scenarioVersionId:string; scenarioSnapshotId:string; algorithmVersionId?:string; engineVersion?:string; status:string; startTime?:string; endTime?:string; runtimeConfig:unknown; dataStatus:string }
interface TestTask { id:string; projectId:string; name:string; scenarioVersionId:string; algorithmVersionId?:string; testPlanId?:string; executionConfig:unknown; evaluationConfig:unknown; status:string; runIds:string[] }
```
这是概念基线；数据库实施前需补齐类型、约束、索引、外键策略、时间、软删除、审计、并发和迁移。

## 12. API/实时通信
REST+JSON，统一认证/权限/分页/时间/ID/单位/版本/错误结构。响应建议：
```json
{"code":0,"message":"success","data":{},"traceId":"trace_xxx"}
```
场景API建议：GET/POST `/api/scenarios`；GET/PUT/DELETE `/api/scenarios/{id}`；GET/POST `/api/scenarios/{id}/versions`；POST validate/publish/export；POST `/api/scenarios/import`。
Run API建议：POST `/api/runs`；GET `/api/runs/{id}`；POST start/pause/resume/stop；GET status/events/metrics/data。
Task API建议：GET/POST `/api/test-tasks`；GET `/api/test-tasks/{id}`；POST submit/cancel/retry；GET runs/results。
上述仅接口基线，实施前补完整字段、错误码、权限、幂等、校验、超时和测试。
WebSocket建议 `/ws/runs/{runId}`，类型RUN_STATUS、VEHICLE_STATE、CONTROL_STATE、SENSOR_STATE、SENSOR_DATA、EVENT、METRIC、ENGINE_STATUS、HEARTBEAT、ERROR。消息包含type/runId/timestamp/sequence/payload。须有限缓存、降采样、断线标记、重连、补偿（若支持）、权限校验；实时与归档分离。

## 13. CARLA与Chrono
CARLA目标：地图、场景、车辆、交通、环境、传感器、控制、采集、回放，需真实引擎验证。
Chrono：动力学方向，版本、依赖、许可证、部署和能力须核查。开源不等于高精度或满足指标。
联合仿真验证：时间同步/步进、坐标系、状态同步、控制映射、动力学参数映射、轮胎/悬架、姿态一致性、实时性、故障恢复、标定、可重复性。
抽象接口示例：
```typescript
interface EngineAdapter {
 connect(config:EngineConfig):Promise<EngineConnectionResult>;
 disconnect():Promise<void>;
 getCapabilities():Promise<EngineCapabilities>;
 loadScene(snapshot:SceneSnapshot):Promise<LoadSceneResult>;
 startRun(config:RunConfig):Promise<RunStartResult>;
 pauseRun(runId:string):Promise<void>;
 resumeRun(runId:string):Promise<void>;
 stopRun(runId:string):Promise<void>;
 getRunStatus(runId:string):Promise<RunStatus>;
 subscribeRuntimeData(runId:string,callback:RuntimeDataCallback):Subscription;
 getSensorData(runId:string,sensorId:string):Promise<SensorDataResult>;
}
```
抽象契约不是已实现接口，需结合实际引擎API完善。

## 14. 业务流程基线
### 场景保存
```mermaid
flowchart TD
 A[创建/打开场景]-->B[加载模型]-->C[加载渲染对象]-->D[用户编辑]-->E[命令更新模型]-->F[校验]
 F-->G{通过?}
 G--否-->H[显示错误并保留编辑]
 G--是-->I[保存快照]-->J[更新版本/状态]
```
### Run
```mermaid
flowchart TD
 A[提交]-->B[校验场景/算法/资源]
 B-->C{通过?}
 C--否-->D[校验错误]
 C--是-->E[创建Run/绑定快照]-->F[初始化引擎]
 F-->G{成功?}
 G--否-->H[FAILED]
 G--是-->I[READY]-->J[RUNNING]-->K[采集]
 K-->L{暂停/停止/完成/失败}
 L--暂停-->M[PAUSED]-->J
 L--停止-->N[STOPPING]-->O[STOPPED/归档]
 L--完成-->P[COMPLETED/归档]
 L--失败-->Q[FAILED/归档]
```
### Run时序
```mermaid
sequenceDiagram
 participant UI as 工作站
 participant R as Run服务
 participant E as 引擎适配器
 participant X as 引擎
 participant D as 数据采集
 UI->>R: 创建Run
 R->>E: 初始化
 E->>X: 加载/启动
 X-->>E: 状态/数据
 E-->>D: 标准化数据
 D-->>R: 数据/事件
 R-->>UI: WebSocket
 UI->>R: Pause/Resume/Stop
 R->>E: 控制
 E->>X: 命令
```
### 测评
```mermaid
flowchart TD
 A[Run完成]-->B[读数据]-->C[完整性检查]-->D{有效?}
 D--否-->E[不完整/无法判定]
 D--是-->F[加载规则]-->G[计算]-->H[判定]-->I[汇总]-->J[报告]
```
数据关联：Project→Task→Run→Snapshot/Algorithm/Engine/Data/Event/Metric→Evaluation→Report。

## 15. 分阶段开发与门禁
| 阶段 | 范围 | 门禁 |
|---|---|---|
| P00 | 工程初始化 | 安装/启动/构建/类型检查 |
| P01 | 设计系统 | 统一主题/组件 |
| P02 | 管理平台框架 | 路由/导航/布局 |
| P03 | 工作站布局 | 独立屏幕/面板/调整/全屏 |
| P04 | Three.js视口 | Scene/Camera/Controls/Raycaster/Resize/Dispose |
| P05 | Scene模型 | 实体/序列化/校验 |
| P06 | 对象树 | 选中/显隐/锁定/定位同步 |
| P07 | 编辑工具 | 选择/移动/旋转/Undo/Redo |
| P08 | 车辆编辑 | 模型/属性/校验 |
| P09 | 交通参与者 | 类型/行为/路线 |
| P10 | 环境 | 配置/能力映射 |
| P11 | 传感器 | 挂载/参数/校验 |
| P12 | 场景保存 | 保存/加载/版本/导入导出 |
| P13 | Run控制 | 状态机/异常/生命周期 |
| P14 | 实时监控 | WebSocket/数据/事件/曲线 |
| P15 | 回放 | 时间轴/同步/完整性 |
| P16 | 管理业务 | 项目/资源/算法/任务 |
| P17 | 测评 | 指标/规则/结果 |
| P18 | 数据中心 | 数据/日志/导出/归档 |
| P19 | CARLA接入 | 真实连接与运行验证 |
| P20 | Chrono联合验证 | 接口/同步/标定/验证 |
| P21 | 最终验收 | 功能/性能/稳定性/文档 |

每阶段必须符合规格、测试通过、构建通过、异常处理、回归、范围可追踪、真实性标识正确。P03验收：1920×1080、视口最大、左右面板可拖、底部可调、可折叠/全屏、无管理侧栏、无整体滚动、未保存退出处理。P04验收：Three.js生命周期、相机、网格、坐标轴、对象选择、Resize、Dispose、资源释放。P13验收：合法状态转换、服务确认、失败处理、演示标识。P19/P20验收须有运行日志、版本、接口测试、数据样本、故障恢复和可重复证据，代码完成不等于引擎接入通过。

## 16. Vibe Coding任务模板
```text
任务名称：
阶段编号：
开发目标：
必须读取的文件：
允许修改文件：
禁止修改模块：
依赖阶段：
详细功能：
UI布局：
交互规则：
业务流程：
数据模型：
API：
异常处理：
验收标准：
测试要求：
交付物：
完成后停止：
```
通用提示词：先读取AGENTS.md和规格，检查代码与依赖，识别缺项/冲突；仅开发指定阶段；不改变架构、模型、API、布局或验收；不重复开发、不造真实数据、不越界；完成测试、构建、类型检查、回归；提交文件列表、测试结果、未完成项、风险；停止等待验收。
P03提示词：仅实现独立工作站路由、顶栏、工具栏、对象树、Viewport占位、属性面板、底部面板、拖动/折叠、全屏、保存与引擎状态。1920×1080，视口最大，无管理侧栏/整体滚动；不接真实引擎。完成测试并停止。
P04提示词：仅实现Three.js Scene、Renderer、Camera、Controls、Light、Grid、Axes、Raycaster、对象选择、Resize、FPS、Dispose。独立模块、实体ID映射、业务与渲染分离；不接真实引擎或伪造传感器数据。完成测试并停止。

## 17. 冻结、追踪与交付报告
规格状态：Draft、Frozen、Change Pending、Superseded。冻结规格变更须申请、分析、批准、更新版本、实施和回归。
功能追踪编号：APP、WS、SC、VEH、TRA、ENV、SEN、ALG、TASK、RUN、MET、DATA、REP、SYS。记录需求、模块、页面、控件、数据/API、测试、证据、状态。
阶段报告模板：
```text
阶段编号/名称：
完成项：
新增/修改/删除文件：
接口/模型变化：
测试与构建结果：
回归结果：
未完成项/缺陷/风险：
是否符合规格：
等待验收：
```

## 18. 总体验收清单
工作站：独立屏幕/全屏/视口/地图/车辆/交通/传感器/环境/动力学配置/对象树/选取/移动/旋转/属性/轨迹/保存/版本/Run/实时监控/曲线/事件/回放。
管理平台：项目/场景库/车辆/传感器/环境/算法/计划/用例/任务/Run/测评/报告/数据/资源/权限/审计/验收追踪。
引擎：真实连接/地图/车辆/参与者/传感器/环境/算法/控制/采集/归档/回放/测评。
联合仿真：Chrono/模型/参数映射/状态同步/控制/时间/坐标/轮胎悬架/极限工况/实时稳定/标定报告。

## 19. 尚待补齐专项规格
1. 页面精确尺寸、图像和布局。
2. 所有按钮、菜单、快捷键。
3. 所有弹窗、字段、校验、错误和关闭规则。
4. 表单字段类型/默认值/单位/范围。
5. 车辆动力学参数和模型映射。
6. 传感器参数及真实数据能力。
7. API完整字段/错误码/权限/幂等/分页/测试。
8. 数据库表、索引、迁移、审计、生命周期。
9. CARLA/Chrono版本、许可证、部署和兼容矩阵。
10. 招标条款逐条追踪及证据。
11. 性能、容量、并发、长时间运行指标。
12. 安全、备份、恢复、部署、运维。

对未补齐规格，AI应提出缺项、影响和建议默认值，等待确认，不得将推断当作已批准要求。

## 20. 使用方法
1. 将本文件置于项目根目录，命名PRODUCT_SPEC.md。
2. 将第2章约束和第16章提示词整理为AGENTS.md。
3. Vibe Coding启动项目先读取文件，仅执行P00。
4. 每阶段验收后推进。
5. UI图片、招标原文件、详细页面规格、接口规格和追踪矩阵作为独立资料纳入。
6. 本文件是开发基线，不是已经实现或验证的产品。
