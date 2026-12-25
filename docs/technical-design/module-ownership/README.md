# 当前：功能模块包含完整服务工程

用户明确纠正，services工程也必须实际移到所属模块，当前结构以[本轮报告](module-contained-services.md)及[modules/processes.json](../../../modules/processes.json)为准。之前按根services组织的记录是错误目录解释的历史结果。

用户随后要求平台和仿真持久数据也归模块内服务，现已实际迁移并移除根services数据回退；最新路径与验证见[数据迁移报告](module-state-migration.md)。

# 模块自包含边界

当前一级功能为 `platform`、`simulation`、`algorithm_center`、`cloud_control`、`data_storage` 和 `scene-editor`。完整服务工程位于 `modules/<功能>/services/<service>/`；平台内部业务由平台服务的 `modules/` 自包含。根 `services/` 保留原机器状态。历史目录与验证记录见[首次自包含报告](report.md)、[收拢报告](consolidation.md)及[进程整理报告](process-ownership.md)，源码现址以本轮报告为准。

本目录记录平台模块化重构的边界。目标是让模块可以独立阅读、测试、构建和发布，同时保留现有 HTTP、WebSocket、权限和数据格式。

## 规则

每个业务模块在自己的根目录放置 `module.json`。清单必须声明五个相对路径：

| 字段 | 内容 |
| --- | --- |
| `api` | 路由、客户端或模块对外 API |
| `business` | 用例、领域服务和状态处理 |
| `contracts` | 请求/响应、事件、数据模型或版本化协议 |
| `tests` | 只验证该模块公开行为的测试 |
| `deploy` | 独立检查、启动或打包入口 |

清单中的路径以 `module.json` 所在目录为基准。模块可以依赖 `shared` 和已登记的网络契约，但不能通过相对路径引用另一个模块的私有业务实现。跨模块调用必须经过对方的 API 或显式共享契约。共享代码只放通用传输、身份、序列化和基础工具，不放业务规则。

模块可以被宿主应用装载。宿主保留兼容路由时，兼容路由只能委托模块 API，不能复制业务逻辑。模块部署入口可以复用宿主运行时，但必须明确写出运行时、配置和发布包的边界；它不能默认为另一个模块启动服务。

## 当前边界

后端管理业务归 `platform/modules/`，仿真运行时及实时引擎/工作站桥接归 `simulation/`，数据中心和回放归 `data_storage/modules/`。`services/*` 是跨主机进程模块，继续使用既有 S1/I1/C1/L1 服务边界。`modules/scene-editor` 和 `modules/algorithm_center` 保持独立 API、业务、契约、测试和部署结构。

前端 `apps/sim-workstation/src/modules/*` 保留页面和状态归属；HTTP 基础设施归 `src/shared/http`，模块 DTO 和请求方法归各自 `api`/`contracts`。根 `src/api.ts` 只作为兼容聚合层，不再作为新的业务归属。

## 验证

运行 `python tools/verify_module_boundaries.py` 会读取所有模块清单，检查路径存在、清单字段完整、路径没有越出模块根，并拒绝把测试或数据目录声明为生产 API。这个检查只读文件，不启动服务、不连接 CARLA、不修改运行数据。

