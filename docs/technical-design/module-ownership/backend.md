# 后端模块归属重构

本次按用户“每个模块自己包含 API、业务代码、契约、测试和部署入口”的授权调整源码所有权。保留 FastAPI、既有平台宿主、唯一存储、权限、状态机、HTTP/WebSocket 契约和真实性标识，不新增服务或依赖，不迁移现场数据。

## 目录与归属

每个业务模块使用 `api/`、`application/`、`domain/`、`contracts/`、`infrastructure/`、`tests/`、`deploy/`，`module.json` 声明本地入口。HTTP 和应用编排由平台装配器注入同一运行时；领域实现不在兼容文件中重复维护。

| 模块 | 原平台实现归属 |
|---|---|
| scenarios | 场景字段/制作文档/道路原件服务、场景模型和制作合同、场景存储 |
| resource_library | Actor 资产/原件/完整包/审核、动力学资源和传感器对象、建模候选和绑定 |
| tasks | 任务状态与冻结、执行预检、制作执行、动力学绑定、四车编排、运行记录 |
| evaluation | 指标计算、规则执行、剧本评价、评价存储 |
| data_center | 数据目录/归档/导出业务、远端数据平面、WAL 和原始传感器契约 |
| replay | 原生归档读回与恢复、回放存储、公共原生回放测试夹具 |
| system | 会话和身份、运行权限、审计相关身份校验、既有管理持久化适配器 |
| simulation | 能力、运行交通、传感器故障/动力学证据、时钟计时、碰撞证据 |
| live_engine | CARLA 网关适配/版本选择、执行与恢复、紧急停止、LiDAR 传输 |
| business_loop | 需求/缺陷/验收业务闭环 |
| workstation | 工作站桥接、运行目录 |
| projects / requirements | 由原平台集中函数抽出的模块 API 与应用业务；通用管理存储仍唯一 |

完整逐文件映射见 `backend-file-map.json`，测试映射见 `backend-test-map.json`。已存在的 `algorithm_center` 和独立 `scene-editor` 所有权保留，未覆盖用户既有算法模块源码。

## 兼容与数据

原 `services/platform-api/app/*.py` 变为薄兼容入口，由 `modules._shared.compat.alias_legacy` 把旧 import 名称指向同一 canonical module 对象，保留旧调用方、模块状态和 `mock.patch("app.<module>.<name>")`。四个既有算法合同兼容入口复用算法模块的同一对象。

场景、管理、回放和数据中心默认数据位置显式由 `app.SERVICE_DIR` 定位，保持源码搬迁前的 `services/platform-api/data/...`。评价存储原默认路径为 `services/platform-api/app/data/evaluations`，保留该差异。建模工具仍从 `SERVICE_DIR/tools/blender` 定位。环境变量覆盖行为保持。

67 个平台测试文件实际迁入所属模块的 `tests/`；原路径仅保留夹具导出和 unittest 委派。原测试包装器标记 `__test__ = False`，pytest 从新路径收集，避免在新旧目录各执行一遍。canonical 测试的子进程 cwd、资源与原件路径显式保留旧平台基准；原断言和业务预期没有修改。源码隔离检查改为扫描新实现，而不只扫描薄兼容文件；独立发布测试在私有临时目录复制新模块源码。

## 部署与检查

各模块的 `deploy/check.py` 可做语法校验、列举 canonical 测试、隔离导入和模块测试；`deploy/package.py` 复用既有平台制品打包器，打包完整宿主及其显式模块依赖。模块按现有宿主部署，不创建第二场景/资产写端，也不自动启动现场服务。

本文件不把机械目录迁移记为 CARLA 原生运行、内容 Cook、HIL 或生产验收通过。既有 `engineVerified` / `productionAccepted` 门禁保持。

## 验证范围

- 所有已移动实现与 canonical 测试：Python 编译检查和模块导入。
- 同对象兼容：旧 `app` import 与新 canonical import 的对象身份、旧路径 patch 可见性。
- 路由/运行时抽取：对应场景、资源、任务、评价、数据中心、身份和运行回归；因公共装配器影响所有业务模块，关联平台回归有必要。
- 发布入口：各模块列测试、独立制品导入和原宿主启动参数；不启动真实 CARLA。

本次实际测试结果由主代理统一写入交付报告，避免在实现尚未装配时预报通过。

## 本轮实测（2026-12-24）

- 迁移后源文件及 canonical 测试 Python 编译通过。71 个旧 `app` 模块别名与 canonical 模块逐一验证同一对象，旧路径 patch 对新路径立即可见，检查期间未导入 `app.main`。见 `evidence/backend-aliases.txt`。
- 使用临时纯净环境（现有 requirements 加原已声明运行依赖），所有持久目录指向临时位置、CARLA 网关指向不可用环回地址，不启动真实引擎。首轮全关联验证记录为 832 通过、173 失败、24 个 HTTP setup 错误、520 个通过子断言；全部日志与 XML 保留，未修改失败预期。
- 将重构前保存的 `main` 源码在新的私有进程作为 `app.main` 加载，针对失败用例做批量对照：158 个唯一非 HTTP 用例中 157 个同样失败；另一个为契约发布脚本与并行迁移时序导致，最终定向已通过。对照仅把这些失败确认为原入口行为可复现，不表示旧失败已修复。见 `evidence/baseline-comparison.json` 和 `original-main-failed-cases.xml`。
- HTTP setup 错误来自父 pytest 与子服务共用算法目录的单写锁；四个服务器测试夹具改为各自临时目录中的算法目录，不改变单写者门禁和业务断言。源码包测试按新扁平包结构复制到 `package/modules`，外部诱饵仍留在上级目录。
- 最终定向：场景持久化、场景 HTTP、参与者、回放 HTTP、资产 HTTP 集成、独立入口、契约发布、工作站桥接和运行目录共 43 项与 21 子断言通过，0 失败/错误。见 `evidence/backend-final-http.xml`。
- 契约拆分后的纯业务定向：回放存储/缺帧、WAL、仿真运行控制/监控/能力、SceneModel、资产/包/坐标、剧本评价共 110 项与 107 子断言通过，0 失败/错误。见 `evidence/backend-final-domain.xml`。
- 资源库、数据中心与系统模块的 `deploy/check.py --import` 以私有子进程运行通过；入口不会启动服务或选择现场数据。主代理另行汇总发布包、公开模块入口和前端验证。

已知失败仍属于交付风险，不将原失败删除、跳过、放宽或记为通过；CARLA/UE/Cook/生产验收门禁保持。
