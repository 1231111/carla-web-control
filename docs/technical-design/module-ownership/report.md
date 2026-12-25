# 模块自包含重构交付报告

> 历史记录：用户已明确纠正，独立服务源码应放在所属功能模块内，最新结果见[本轮报告](module-contained-services.md)。

> 历史记录：当前工程目录以[独立部署进程报告](process-ownership.md)为准。

任务：按用户“每个模块自己包含 API、业务代码、契约、测试和部署入口”重构。实施依据：总规格 V1.2.79 §78.32。本轮完成源码归属、兼容装配和发布入口；平台既有全量失败仍阻断整体验收，没有切换现场服务。

## 完成项

43 份 `module.json` 覆盖 16 个后端业务/场景模块、8 个既有服务和 19 个前端模块。各清单明确 API、业务、契约、测试、部署相对路径，完整清单见 [module-inventory.json](module-inventory.json)。

| 范围 | 实际变更 |
| --- | --- |
| 前端模块 | 123 个请求实现和 94 个 DTO 回归各模块的 `api/`、`contracts/`；页面/状态改用模块 API；通用请求、身份和错误处理归 `shared/http`。根 `src/api.ts` 从集中业务文件变为 33 行兼容聚合。19 个模块都有测试和检查/类型/隔离构建入口。 |
| 平台后端 | 67 个实现与 67 个测试迁入所属模块。126 个路由、58 个辅助函数/引擎类、35 个请求契约按模块归属。`app/main.py` 从 5151 行变为 1039 行宿主装配和兼容绑定。 |
| 跨模块访问 | 业务代码通过明确的 `api.ports` 和契约调用其他模块；公开端口保留实现对象身份。旧 `app.*` 路径与新路径仍是同一模块对象，旧调用方和 patch 不维护第二份逻辑。 |
| 契约 | 平台请求模型按模块维护；算法旧请求名复用单一 `v1` 定义。仿真接口、回放存储协议、闭环状态常量和工作站允许列表移到对应模块契约。场景制作契约仍由独立编辑器发布，平台与运行时保持独立快照。 |
| 服务 | 七个既有跨主机服务补齐本地契约/检查/打包入口；云控测试归自身目录，算法中的网关用例归回仿真服务。通用测试协议夹具归显式公共测试支持，运行包不携带测试。 |
| 发布 | 平台 `release.json.moduleBundles` 显式列出模块源码；ZIP 校验拒绝测试、数据、父路径和链接。扁平运行包从自身 `modules/` 加载。Docker 构建上下文随源码归属调整，Compose 配置校验通过。 |
| 模块命令 | 后端 `deploy/check.py` 支持语法、隔离导入、列测试、真实 unittest/pytest；没有用例不能报成功。`deploy/package.py` 复用既有宿主发布。前端模块继续随原平台站点部署，未增加页面服务。 |

逐文件归属见 [backend-file-map.json](backend-file-map.json)、[backend-test-map.json](backend-test-map.json)；本轮可审查文件集合见 [file-inventory.json](file-inventory.json)。工作区原有算法中心拆分、`.gitignore`、前端 `dist` 和现场数据更改保留，没有提交或回滚这些更改。

## 接口、模型和数据

HTTP/WS 地址、业务权限、场景/资产/任务唯一写端、状态机、字段和数据格式沿用既有契约。目录迁移没有迁移业务数据：默认场景/管理/回放/数据中心目录继续由原平台服务根定位，测评原有 `app/data/evaluations` 路径差异也保留。

将重构前入口和当前入口分别在私有进程加载，生成并逐项比较 OpenAPI：**155 个路径、全部请求/响应 Schema 与完整 OpenAPI 文档完全一致**。见 [openapi-comparison.json](evidence/openapi-comparison.json)。

关联修正包括：静态资源监控路由在动态资源详情路由之前注册；算法兼容处理器补齐原缺失异常引用；算法发布样例的 token 文件配置得到实际读取，读取失败仍拒绝访问；算法测试显式释放单写者锁。未新增框架、数据库、服务或生产依赖。

## 修改与验证对应关系

| 修改 | 实际验证与结果 |
| --- | --- |
| 前端公共请求、DTO、模块调用 | 90 个关联文件 **978 项通过**，另 **2 项兼容对象测试通过**；19 个模块检查通过；类型检查、隔离宿主构建通过。原 `dist` 未覆盖。见 [frontend.md](frontend.md)。 |
| 后端实现、旧导入与数据定位 | **71/71** 同对象兼容检查通过。最终场景/HTTP/参与者/回放/资产/入口/契约/工作站 **43 项与 21 子断言通过**；契约拆分关联纯业务 **110 项与 107 子断言通过**。见 [backend.md](backend.md)。 |
| 模块公开 API、宿主路由顺序、算法配置 | 项目/资源/需求自有 API、宿主装配、算法目录/凭据/契约 **26 项与 4 子断言通过**。见 [module-public-api-final.txt](evidence/module-public-api-final.txt)。 |
| 独立服务及测试支持 | **89 项通过**；追加夹具消费者 **14 项通过、1 项按既有 CARLA PythonAPI 条件跳过**。六个非仿真服务在没有仿真源码的临时树中各自测试通过。七份包在仓库外检查、契约及入口导入通过。见 [services.md](services.md)。 |
| 模块清单、平台/编辑器发布与负例 | **21 项与 671 子断言通过**，包括八角色仓库外导入、明确清单、路径/测试/数据准入拒绝、编辑器源/运行包及回滚校验。见 [release-final.txt](evidence/release-final.txt)。 |
| 基础门禁 | Python 编译通过；模块边界校验通过；`git diff --check` 通过；`docker compose -f deploy/docker-compose.yml config --quiet` 通过。未执行镜像构建/启动或现场切换。 |

以上测试组有部分重叠，不将行数相加宣称独立测试总数。前端保留既有静态图片解析与 chunk 大小警告；Python 测试保留现有 OpenTelemetry/TestClient 弃用提示，没有为消除提示增加依赖。

## 既有失败与放行边界

公共宿主改动影响全部平台业务，因而执行过全部迁移用例。首轮结果为 **832 通过、173 失败、24 个 HTTP setup 错误**。没有把这轮结果改写为全量通过。

为区分重构差异，在新私有进程中加载本轮修改前保存的原 `app.main` 源码，对失败用例批量对照：158 个唯一非 HTTP 用例中 **157 个同样失败**；另一个契约发布时序问题在最终定向中已通过。原失败主要涉及算法绑定/旧版本夹具、运行闭环、归档完整性及旧断言；原入口对照仅证明可复现，不表示已修复。见 [baseline-comparison.json](evidence/baseline-comparison.json)。

HTTP setup 错误来自父测试进程与子 HTTP 服务共用算法目录的单写锁。测试夹具已为各子服务指定独有临时算法目录，最终 HTTP 定向无错误；产品单写者门禁和原业务断言保持。算法自身 Windows 测试锁释放与缺失异常引用也已在相关定向中通过。

是否符合规格：模块所有权和兼容发布符合本轮授权；**平台全量验收未通过**。CARLA 内容构建、实际 Actor、正式 Run、现场性能及生产验收不由此次重构放行，`productionAccepted=false`。按阶段纪律，本轮报告后停止，不自动推进现场部署或后续产品阶段。

## 后续开发入口

```powershell
python tools/verify_module_boundaries.py
python modules/resources/deploy/check.py --test
python modules/scenarios/deploy/check.py --import
python modules/scenarios/deploy/package.py --output release/platform-review.zip
node apps/sim-workstation/src/modules/projects/deploy/entry.mjs check
node apps/sim-workstation/src/modules/projects/tests/run.mjs
```

