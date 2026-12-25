# AGENTS.md — 自动驾驶 AI 在环测试平台（aw-hil）

> 本文件依据项目根目录 `PRODUCT_SPEC.md`（开发总规格书 V1.0）第 2 章与第 16 章整理。
> 总规格是最高约束；与本文冲突时以总规格为准，冲突须停止并报告，不得自行取舍。

## 0. 先读什么

开发任何任务前，先读：

1. `PRODUCT_SPEC.md`（总规格，根目录，最高优先级）
2. `docs/PRODUCT_SPEC.md`（旧版产品开发规格书 v1.0，已被总规格取代，仅作参考，不得作为新需求依据）
3. `docs/progress.md`（阶段进展与已验证结果）
4. `docs/assumptions.md`（假设与待决策项）
5. `docs/requirements-matrix.md`（需求追踪）

## 1. 文档优先级（总规格 §2）

1. 本总规格；2. 详细页面规格及图像；3. 流程/时序/状态机；4. 数据模型/API；5. 当前阶段任务书；6. 已验收代码与架构记录。
文件冲突时，AI 必须停止并报告，不得自行取舍。

## 2. 禁止行为（总规格 §2）

- 擅自新增、删除、合并、改变产品模块、布局、流程、数据模型、API、状态机或验收标准。
- 未经批准重构已验收模块。
- 用固定/随机数据冒充真实引擎、算法、传感器、运行或测评数据。
- 用前端动画冒充真实仿真。
- 把核心逻辑全部放在页面组件；将业务数据直接存于 Three.js 对象并作为唯一数据源。
- 重复创建实体、接口或公共组件；固定延迟代替状态判断。
- 忽略校验、错误、权限、测试、日志、资源释放。
- 未经批准引入框架、依赖、数据库或服务。
- 一次开发多个未验收阶段；修改验收标准以规避缺陷。
- 将未经验证的 CARLA/Chrono 组合描述为高精度联合仿真。

## 3. 阶段纪律（总规格 §2、§15）

读取规格 → 检查代码 → 确定范围 → 实现 → 测试 → 构建 → 回归 → 报告 → 停止等待验收。**验收通过后按用户既定规则（2026-12-01“验收通过继续下一个”）自动继续下一个阶段，不再另问。从 P05 起按用户 2026-12-01 决定（“p05-p21不要让我手动点了”）：P05–P21 不再逐阶段等用户点击验收，主代理每阶段自验（测试/构建/回归）并写报告后自动继续；仅在门禁未达标、规格冲突、缺决策时停下等用户；以及三处天然停点：P19（CARLA 端到端验证需用户 GPU 机器）、P20（有条件触发，需确认 CARLA 动力学是否不足）、P21（最终验收，本身就是用户签字）。用户随时可打断/纠正。**
未经批准不得进入下一阶段。
变更需说明原因、影响文件/模块/API/数据/测试、风险和回归范围，经批准后更新规格版本并实施。

阶段编号（总规格 §15）：P00 工程初始化、P01 设计系统、P02 管理平台框架、P03 工作站布局、P04 Three.js 视口、P05 Scene 模型、P06 对象树、P07 编辑工具、P08 车辆编辑、P09 交通参与者、P10 环境、P11 传感器、P12 场景保存、P13 Run 控制、P14 实时监控、P15 回放、P16 管理业务、P17 测评、P18 数据中心、P19 CARLA 接入、P20 Chrono 联合验证、P21 最终验收。

每阶段必须符合规格、测试通过、构建通过、异常处理、回归、范围可追踪、真实性标识正确。

### 测试选择（用户决定，2026-12-23）
按本轮实际修改选择对应测试类，不运行未改动且无关联功能的测试。页面改动运行该页面/组件测试；公共请求、认证、状态或模型改动须分析引用关系，补受影响的关联测试与必要回归。报告列出修改与测试的对应关系。类型检查和构建仍按受影响应用执行；仅在明确发现跨模块影响或既有门禁要求时扩大测试范围，先说明原因。

## 4. 技术基线（总规格 §3）

前端：Vue 3、TypeScript、Vite、Pinia、Vue Router、Element Plus、Three.js、ECharts、Axios、WebSocket、Vitest、Playwright。未经批准不得替换。

后端：总规格建议模块化单体业务服务与独立仿真进程（Java/Spring Boot 业务服务、MySQL、Redis、WebSocket、MinIO/兼容对象存储；Python 可用于引擎适配或数据处理）。
**本仓库现状与待决策**：后端现为 Python/FastAPI + 文件 JSON 场景持久化（P12，A85；存储抽象可替换为数据库后端），与建议栈不一致。
此为已记录的待决策项（见 `docs/assumptions.md`），在用户决定前不得擅自重写后端；新功能仍按现有 FastAPI 结构实现。

CARLA 负责场景、道路、交通、传感器和仿真运行；Project Chrono 作为动力学方向，接入需验证。
业务服务与引擎进程隔离，避免引擎故障导致管理平台不可用。

### 模块划分（用户决定，2026-12-01）
虚拟仿真功能单独放一个模块，与工作站外壳和管理模块分离：
- `src/modules/simulation/`——虚拟仿真：Three.js 视口（驾驶视口、LiDAR 视口）、仿真运行时（引擎连接、WS 数据、运行控制）、仿真状态 stores、仿真 services/models。现有代码迁移：`src/three/driverView.ts`、`src/three/lidarView.ts`、仿真相关 API/WS 逻辑、运行控制。
- `src/modules/workstation/`——工作站外壳：顶栏、工具栏、对象树、属性面板、底部面板、布局（P03）。
- `src/shared/`——设计系统（P01 在建）。
- 管理模块（P02/P16）：projects、scenarios、vehicles、sensors、algorithms、tasks、evaluation、data-center、reports、resources、system（按总规格 §3）。
此划分细化了总规格 §3 的建议目录（总规格把视口/场景/运行时放在 `modules/workstation/` 内；用户决定仿真独立成模块，与工作站外壳平级）。模块拆分在 P03/P04 落地，不得擅自重构已验收模块。

### 模块自包含（用户本轮授权，2026-12-24）

按用户明确纠正，独立服务包也必须实际移入所属功能模块。源码根为 `modules/<功能>/services/<service>/`：platform含platform-api；simulation含simulation-service；algorithm_center含algorithm-service；cloud_control含cloud-control-service；data_storage含采集/回放/复制/归档四服务；scene-editor含scene-editor-service。各模块及内部服务含API、业务、契约、测试和独立部署入口；模块清单不得是空壳或复制第二份实现。独立部署边界保持，登记在 `modules/processes.json`。用户追加要求平台和仿真持久数据也实际迁至模块内服务，默认路径及启动器不得回退根 `services/`；迁移前确认无写进程，逐文件核对摘要。前端保持 `apps/sim-workstation/`，凭据、外部工具、场景模块自身环境不扩移，不切现场；原权限、API、状态机和生产门禁保持。总规格V1.2.83 §78.36补全数据归属，§78.35纠正§78.34目录解释，该最新用户授权无需重复确认。

## 5. 真实性分级（总规格 §1）

真实功能、演示模拟功能、未接入功能、待验证能力。
演示数据必须标识；未接入引擎不能显示连接成功；未验证能力不得宣称已达标。

## 6. 工作站 UI 基线（总规格 §4）

深色专业仿真软件风格，参照 AWSIM；中央视口最大；左侧对象树、右侧属性、底部时间轴/运行面板可调整尺寸和折叠；视口不能被卡片或装饰遮挡；1920×1080 作为主验收基准；工作站不显示管理平台侧栏；不得设计成普通后台卡片页。

颜色基线：Background #0B1120、Panel #111827、Panel Secondary #1E293B、Border #334155、Text Primary #F8FAFC、Text Secondary #94A3B8、Primary #3B82F6、Success #22C55E、Warning #F59E0B、Danger #EF4444、Info #38BDF8。

## 7. 任务模板（总规格 §16）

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

通用提示词：先读取 AGENTS.md 和规格，检查代码与依赖，识别缺项/冲突；仅开发指定阶段；不改变架构、模型、API、布局或验收；不重复开发、不造真实数据、不越界；完成测试、构建、类型检查、回归；提交文件列表、测试结果、未完成项、风险；停止等待验收。

P03 提示词：仅实现独立工作站路由、顶栏、工具栏、对象树、Viewport 占位、属性面板、底部面板、拖动/折叠、全屏、保存与引擎状态。1920×1080，视口最大，无管理侧栏/整体滚动；不接真实引擎。完成测试并停止。
P04 提示词：仅实现 Three.js Scene、Renderer、Camera、Controls、Light、Grid、Axes、Raycaster、对象选择、Resize、FPS、Dispose。独立模块、实体 ID 映射、业务与渲染分离；不接真实引擎或伪造传感器数据。完成测试并停止。

## 8. 阶段报告模板（总规格 §17）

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

## 9. 本仓库现状（P00 基线，2026-12-01）

- 工作站：`apps/sim-workstation/`（Vue 3 + TS + Vite），路由 `/sim-workstation`，AWSIM + RViz 三栏布局；后端：`services/platform-api/`（FastAPI，`/api/v1`，Demo 与 CARLA 双适配器）。
- 已完成（旧阶段编号）：Phase 0–3 基础闭环、Phase 4 精度升级（3-DOF 动力学、传感器模型、BSM、确定性）、Phase 5 真实 CARLA 集成（Tesla Model 3、LiDAR/相机/雷达、自动连接）。
- 旧阶段与总规格 P00–P21 的对应关系尚未逐项建立，见 `docs/progress.md` 的 P00 报告。
- 本仓库不是 Git 仓库；变更追踪靠 `docs/progress.md` 与 `docs/assumptions.md`，交付包为 `workspace/your_files/aw-hil-local.zip`。
- 运行环境：Python 3.12 + Node 24；Demo 模式无需 GPU；CARLA 模式需 NVIDIA GPU ≥8GB。Docker：`deploy/docker-compose.yml`（+ `deploy/carla/` 叠加）。
- 开机自启：`deploy/systemd/install.sh`（units 在 `/etc`，VM 替换后会丢失，需重装；用户已批准按此方式维护）。
- 已知未验证：`docker compose up` 从未在任何机器上跑通过；真实 CARLA 端到端运行需 GPU 机器。
