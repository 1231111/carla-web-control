# 独立服务模块归属

本次按用户“每个模块自己包含 API、业务代码、契约、测试和部署入口”整理已有七个独立服务。保留 §78.7–78.9 的设备、网络、世界唯一写者和发布边界；未创建新服务，未启动现场进程，未迁移运行数据。

| 服务 | API | 业务 | 契约发现 | 测试 | 部署 |
|---|---|---|---|---|---|
| simulation-service | interfaces/http；另有 interfaces/websocket | application、domain、infrastructure | contracts 指向本服务运行契约及锁定公共协议 | tests | main.py；deploy/check.py、deploy/package.py |
| algorithm-service | api | application、domain、infrastructure | contracts 指向锁定 braking/camera 协议 | tests | main.py；deploy/check.py、deploy/package.py |
| cloud-control-service | aw_cloud_control/api.py | aw_cloud_control/service.py、policy.py、journal.py | contracts 指向 aw_cloud_control/protocol.py | tests | main.py；deploy/check.py、deploy/package.py |
| ingestion-service | ingestion/api.py | ingestion/application.py、domain.py、infrastructure.py | contracts 指向 raw 协议和准入规则 | tests | main.py；deploy/check.py、deploy/package.py |
| replay-service | replay/api.py | replay/application.py | contracts 指向只读 HTTP/raw 协议 | tests | main.py；deploy/check.py、deploy/package.py |
| replication-service | main.py 的命令行入口，无 HTTP listener | replication | contracts 指向 raw 协议和确认/回执规则 | tests | main.py；deploy/check.py、deploy/package.py |
| archive-service | cold_archive/api.py | cold_archive/application.py、infrastructure.py | contracts 指向 raw 协议和冷库准入 | tests | main.py；deploy/check.py、deploy/package.py |

各服务新增 `module.json`，五类路径都相对该服务根目录。已有的正确业务分层保留。云控测试从根 `test_cloud_control.py` 移至自身 `tests/test_cloud_control.py`，旧导入入口保留转发。服务内没有复制其他服务业务实现；公共 `cluster_runtime` 仍由本服务 `release.json` 的版本及逐文件 SHA-256 锁定、独立携带。

`deploy/check.py` 只读检查模块路径、运行文件完整性、Python 语法和公共库摘要，不导入应用或打开监听；`--test test_*.py` 只运行本服务选择的 unittest 文件；pytest 函数式契约加 `--runner pytest`，未匹配到文件或 unittest 零用例均失败。`deploy/package.py --output ...zip` 固定本服务 role，调用原统一发布器；运行包继续以 `main.py` 启动，且含可独立执行的只读检查入口。测试源码不进入生产运行 ZIP。

## 修改与验证对应

- 七份 module/release 清单、contracts 发现入口及 deploy 工具：七服务结构、语法及公共库 SHA 全部通过。simulation 136、algorithm 25、cloud 15、ingest 13、replay 11、replicate 12、archive 12 个运行文件。
- 仿真兼容启动/部署：`test_entry.py` 1 项、`test_gateway_bootstrap.py` 1 项通过；只在临时数据目录运行，自动连接/启动关闭。`test_braking_contract.py` 10 项通过。
- 云控测试归属迁移：`test_cloud_control.py` 10 项通过。
- 回放及复制入口：`test_replay.py` 2 项、`test_replication.py` 2 项通过。
- `--test test_missing.py` 负例以非零退出，避免空测试假通过。
- 测试支持归属：固定 v1 raw 包/manifest 字节及 braking 输入/配置样本迁至 `cluster_runtime/testing.py`，生产清单不包含该测试模块。采集和冷库不再添加 simulation-service 私有 tests/tools 路径；算法只依自己的源码与公开契约夹具。原算法测试中验证 RemoteBrakePlugin/PID 的 5 项迁至其业务所有者 `simulation-service/tests/test_algorithm_peer.py`，以公共协议回执模拟远端，没有复制业务实现。
- ASGI 测试请求按已冻结实际契约加 `X-AW-Cluster-Version`，原业务断言和传输鉴权未改变，并保留错误版本返回 400 的断言。初轮缺依赖及版本头的失败已由真实依赖环境和正确请求复验关闭。
- 最终定向测试共 89 项全部通过：仿真原入口/制动及 authoring 13、迁回网关 peer 5、固定 raw 3、PID 14；算法自身 6、云控 10、采集 20、回放 2、复制 2、冷库 14。追加公共夹具消费者 `test_brake_service_client.py`、`test_braking_schema.py`、`test_wasm_brake_plugin.py` 共 15 项，14 通过、1 项按原条件因官方 CARLA PythonAPI 源码不可用跳过；未改跳过条件。
- 独立源码测试：将六个非仿真服务分别复制到临时独立目录，仅带本服务源码和 tests、声明的公共库及 `cluster_runtime/testing.py`，完全不带 simulation-service，算法 6、云控 10、采集 20、回放 2、复制 2、冷库 14 全部通过。云控测试另带本服务原有 `isolated.py` 夹具，它继续不进入正式生产 listener 制品。结果见 [services-verification.json](services-verification.json)。

七个服务的本地发布入口已实际生成七份 ZIP；解压到仓库外并以 `python -I deploy/check.py` 全部通过，确认包内包含模块清单/契约/检查入口，且不含 tests 或 data。simulation 包 152 成员、algorithm 37、cloud 18、ingest 20、replay 18、replicate 18、archive 19。独立合同与 main 导入中，初轮 algorithm 因环境缺已有 grpcio 依赖阻断；换隔离依赖环境后七包全部通过；仿真验证仅用临时数据目录且禁止自动连接/启动。该独立导入发现并补齐仿真 release 原漏的 `authoring_run_contract_v2.py` 与 `scene_script_runtime.py`，未改变代码字节或运行判据。replay 解压包的 transport 字节篡改被摘要检查拒绝。所有临时发行及数据目录由测试结束自动清理。CARLA 原生执行、跨机性能及生产签收不属于目录重构的完成证明，`productionAccepted=false` 沿用。
