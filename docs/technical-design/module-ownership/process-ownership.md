# 独立部署进程工程整理报告

> 历史记录：用户已明确纠正，独立服务源码应放在所属功能模块内，最新结果见[本轮报告](module-contained-services.md)。

任务：按用户最新要求，以实际独立部署进程作为源码工程边界。

## 工程边界

`services/processes.json` 登记 10 个部署单元：9 个后端进程和独立前端站点。每个服务工程包含 API、业务、契约、测试、配置和部署入口。

平台 8000 进程实际装载管理、运行编排、数据中心/本地回放和算法登记，因此这些源码已移入 `services/platform-api/modules/`。8001 的 CARLA 网关仍是 `services/simulation-service` 的独立进程；不能仅因目录名把 platform 的 simulation 子模块搬到8001。算法推理使用 `services/algorithm-service`；平台算法目录是8000内的登记能力，旧18110 ASGI/Docker只保留为非生产契约试验入口，未登记为现场进程。

场景编辑器 8010 已完整移入 `services/scene-editor-service/`，包括 API、Web、contracts、tools、vendor、tests、deploy 和必要静态产物。原 `modules/scene-editor` 只保留本机 `.modeling`、`.venv`、`web/node_modules`、生成 `web/dist` 和工具配置等兼容状态；不作为源码或发布输入。

## 发布/运行规则

- `services/platform-api/release.json` 只列本工程的 modules、app、配置和 cluster_runtime；Docker 只复制本服务源码及明确的两份公共传输协议文件。
- `scene-editor-service` 使用自己的 source/runtime 包，包中不包含 `.source-checkout`、旧 `.modeling`、虚拟环境和 node_modules；source-checkout 下的旧机器状态只在明确标记时兼容。
- `services/data_storage` 不是独立进程；数据中心/本地回放属于8000，C1/L1 的 ingestion/replay/replication/archive 是各自独立服务。
- 服务工程之间不导入其他服务的私有源码；只通过已有网络契约和 `cluster_runtime`。
- 算法目录的5个原始JSON仍留在旧路径，默认定位通过显式checkout兼容；没有迁移现场数据。

## 验证

- 平台进程：71旧app别名同对象；43项HTTP及21子断言；30项公开API/入口及13子断言；155条OpenAPI与原入口完全一致；7个默认数据/工具路径；平台ZIP在仓库外部署检查通过。证据见 `evidence/process-ownership/platform-verification.json`。
- 场景进程：28项边界/Windows测试及22子断言，Web128项、类型检查和构建通过，API89项/7项既有条件跳过；2个旧site失败在原源码测试中复现；source/runtime双包仓库外导入通过。证据见 `evidence/process-ownership/scene-verification.json` 和根目录 `process-scene-*`。
- 进程注册和跨进程边界：`tools/verify_module_boundaries.py`输出 `process and module boundaries: ok`，12项边界测试通过。
- Docker Compose 配置、场景契约发布、平台包边界和 `git diff --check` 通过。没有启动监听器、Docker镜像或现场服务。

整个平台生产验收仍受既有CARLA/内容包/正式Run门禁约束。本次仅完成工程归属整理，不宣称 `productionAccepted`。

## 最终补充与文件范围

23项发布/进程边界测试、683子断言通过，涵盖8角色ZIP仓库外导入、本服务来源限定、嵌套清单/数据/测试/父路径准入拒绝、进程registry与深层模块边界。场景2包另由自己的manifest/sha/仓库外入口验核，不与8角色ZIP混淆。平台发布补齐算法示例唯一manifest.json，精确准入该类明确目录不放宽任意JSON。

最后复审发现并关闭工具配置默认写入/读取旧路径不一致，新增15项及15子断言通过，source/runtime包已重新生成并校验。显式--output仍按调用者指定。配置样例要求部署者显式设置可写持久目录；新场景main.py与start脚本默认规则各自保持文档，不宣称所有入口默认同一个外部目录。

文件归属范围：根modules五份源码树→services/platform-api/modules；modules/scene-editor的1014份源码/素材→services/scene-editor-service；platform release/Docker与包输入定位、scene Windows/helper/合同发布与工具路径、services/processes.json与只读checker/tests、README/规格/追踪文档。没有新增依赖、数据库或服务，没有自动Git提交。

汇总证据：[process-verification.json](process-verification.json)。本次定向组存在重叠，不相加计独立测试总数；上轮平台既有全量失败继续保留，场景两项既有401断言失败也未改判据。是否符合本轮源码整理要求：是；整个平台生产验收未放行。
