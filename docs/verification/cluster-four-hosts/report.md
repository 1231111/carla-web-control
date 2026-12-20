# 方案 A · 四台设备的独立服务拆分

2026-12-21 · 总规格 V1.2.57 §78.7 · 基线 85bf3629 · **已完成首批跨进程通信，生产未放行**

[部署架构图和通信协议](../../../deploy/cluster/README.md) · [范围登记](scope.md) · [验证索引](evidence.json) · [九份制品摘要](packages.json) · [故障与回退](rollback.md)

按《项目3.xlsx》配置单核对 S1、I1、C1、L1 各一台。四台可视化工作站及监控终端单列。I1 的招标描述为 2U，配置建议为 4U，需采购核实，不影响本次台数统计。C1 和 L1 是否支持安装所需服务进程尚待设备方确认。

## 交付与职责

| 位置 | 制品和关键变更 |
|---|---|
| S1 | [平台](../../../services/platform-api/app/main.py)、[工作站](../../../apps/sim-workstation/vite.platform.config.ts)各自打包。[网关组装](../../../backend/bootstrap.py)选择唯一归档所有者。[记录器](../../../backend/application/runtime/raw_sensor_archive.py)保留原时钟、覆盖率和队列，[数据客户端](../../../backend/application/runtime/data_client.py)在回调外完成准入和网络传输，[下载控制器](../../../backend/interfaces/http/engine_execution_controller.py)只获得读能力。PID 通过已冻结 REST 插件接 I1，四车控制通过原签名协议接 I1 |
| I1 | [制动算法](../../../services/algorithm-runtime/main.py)复用原制动规则，只返回建议。[云控](../../../services/cloud-control-service/aw_cloud_control/cluster_api.py)保留逐车验签和审计。两项可独立升级，不能直接推进仿真世界 |
| C1 | [摄入](../../../services/data-service/ingest.py)独占热数据、校验授权和逐包持久化。[回放](../../../services/data-service/replay.py)只读指定来源。[复制任务](../../../services/data-service/replicate.py)按 Run 执行，核对网关确认和 L1 回读，不清理热盘 |
| L1 | [归档](../../../services/data-service/cold_archive.py)按精确包集合和摘要发布，拒绝覆盖冲突，重启可读。L1 封存回执与平台的测评通过、人工归档是不同记录 |
| 公共 | [HTTPS 与能力接口](../../../cluster_runtime/transport.py)、[v1 编码与校验](../../../cluster_runtime/raw.py)、[单服务构建器](../../../deploy/cluster/package_service.py)、[八份服务配置](../../../deploy/cluster/config/)和隔离测试。未新增框架、消息中间件或数据库 |

保留原外部 API、v1 原始包字节、分页、授权、制动及停车时限。跨机内部接口新增绑定、分包、暂存、封存、确认、查询及归档。远端故障时不改写本机。未迁移旧数据，没有改动现场服务配置。制品为七个常驻后端、一个单次复制作业和一个静态工作站，CARLA 由现场单独安装。

## 验证

Python 3.12.3、FastAPI 0.165.0、Uvicorn 0.34.0。下列六组共 **250 项通过**。测试使用离线夹具、临时卷和回环随机端口。测试证书在临时目录生成并清理。

| 组 | 数量 | 内容 |
|---|---:|---|
| gateway | 125 | 原始归档、记录器、存储、执行、回调、启动组装及暂存中中止 |
| controls | 66 | PID、制动契约与调用、四车运行时和异常路径 |
| algorithm | 5 | 冻结地址与版本、帧身份、限时占用、失败仲裁 |
| cloud | 10 | 调度、签名、ACK、日志和禁注入边界 |
| data | 34 | C1 与 L1 单写、限额、超期、校验、损坏、并发、重启和幂等 |
| deployment | 10 | 独立打包、配置拒绝、真实回环 TLS、三类传感器冷热读回、四车签名闭环和制动 |

九个包均按明确文件清单构建，未把运行数据、测试脚本和凭据装入制品。八个 Python 包独立解压编译、导入，平台与网关另在禁止外连的临时目录加载完整应用，分别得到 129 和 83 条路由。工作站使用[已验证的隔离构建](../cluster-s0-2026-12-20/report.md)，83 个文件。未从零安装每个包的全部依赖，本机 Python 环境与旧网关依赖清单存在版本差异。生成目录为仓库下 deploy/cluster/dist，二进制不入库。

## 未通过及未迁移

- 没有接入真实四台设备或运行中的 CARLA。50 ms 端到端尾延迟、满载写入、持久性、存储设备可部署性、真实 HIL 和动力学精度仍待验证。本机回环结果不能证明跨机性能。
- 平台状态、严格帧与 WAL、四车原生证据、测评和数据中心仍在原模块。I1 仅接入规则制动及云控。管理包不包含旧 Windows 统一启动器，原本机 CARLA 版本管理接口会返回 503。现场前门、监控告警、备份、不可变保留及证书轮换需另行部署验证。
- [阶段 0 的未通过项](../cluster-s0-2026-12-20/report.md)仍有效，含滑行复算、GPU 环境预期、间歇性制动失败、缺失 C++17 工具链和五项现场验证。此次未更改原判据。未启动下一批数据迁移，生产验收标志保持 false。
