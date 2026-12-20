# 方案 A 第一批归档代码拆分

2026-12-21，基线 `85bf3629f80dbc42780454a14dd22c2da351a23d`。用户明确允许先拆归档代码、保留上线门禁，更新总规格 V1.2.56 §78.6。范围限[迁移计划](../../technical-design/cluster-91ac9ef/migration.md)阶段 1 的第一步，8001 进程内拆分。阶段 0 兼容修复另计，排除原有 `backend/data/platform_state.json` 改动。

| 路径 | 职责 |
|---|---|
| `backend/application/runtime/raw_archive_contracts.py` | 抽出原始包、大小限制、身份校验、读写接口与既有编码 |
| `backend/application/runtime/raw_sensor_archive.py` | 分离队列协调器与兼容入口，保留时钟、首错、过载、超时、发布锁与历史构造方法 |
| `backend/infrastructure/raw_archive_storage.py` | 本地写包、刷盘、原子发布、隔离未确认帧、封存后读取与完整性校验 |
| `backend/bootstrap.py`、`backend/application/runtime/carla_runtime_provider.py`、`backend/interfaces/http/engine_execution_controller.py` | 组装本地唯一写者与独立只读端，运行时和下载端直接依赖契约 |
| `backend/test_raw_archive_storage.py`、`backend/test_raw_archive_recorder.py` | 旧格式字节与损坏测试、无文件系统的存储替身、超时发布与失败隔离 |
| `PRODUCT_SPEC.md`、`docs/{assumptions,requirements-matrix,progress}.md`、本目录 `scope.md`、`report.md`、`evidence.json`、`rollback.md` | 版本、影响、回退与证据 |

不改 8000、外部 API、文件布局、部署、动力学、依赖、队列容量及所有超时。重点防止写中包提前释放额度、未封存数据泄露、超时后迟发以及旧包无法下载。只在离线副本验证涉及模块，保留全量和现场门禁。回退只撤本批代码，无数据搬移。
