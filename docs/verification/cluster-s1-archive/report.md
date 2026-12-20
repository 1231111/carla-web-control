# 方案 A 首批代码拆分结果

**8001 原始传感器归档已在进程内拆分。** 2026-12-21，总规格 V1.2.56 §78.6。网关仍是唯一写入方，写入目录沿用 `AISTAR_RAW_SENSOR_ARCHIVE_DIR` 或 `DATA_DIR/raw-sensor-archives`。没有新进程、网络调用、数据库、依赖、数据迁移或现场切换。阶段 1 的跨服务迁移尚未实施，`productionAccepted=false`。

[范围与文件清单](scope.md) · [证据索引](evidence.json) · [回退验证](rollback.md) · [全量门禁](../cluster-s0-2026-12-20/report.md)

## 代码边界

| 入口 | 拆分后的职责 |
|---|---|
| [网关组装](../../../backend/bootstrap.py) | 在同一目录构造一份本地存储，向仿真运行时注入记录器，向 HTTP 下载路由注入只读对象 |
| [RawSensorRecorder](../../../backend/application/runtime/raw_sensor_archive.py) | 负责绑定、去重、有界队列、并行写入调度、原生帧时钟、覆盖率、首错和超时。写入期间继续占用额度。清单先暂存，只有协调器在原条件锁内确认未超时才发布。旧的 `RawSensorArchive(directory, ...)` 保留给存量工具 |
| [归档契约](../../../backend/application/runtime/raw_archive_contracts.py) | 统一 v1 数据包、大小限制、身份与编码。写入端以存储返回的句柄工作，记录器无需拼接文件路径 |
| [LocalRawArchiveStorage 与 RawArchiveReader](../../../backend/infrastructure/raw_archive_storage.py) | 写入端独占建目录、预留空间、刷盘、原子替换并清理未确认样本。读取端只认正式清单，核对帧、长度、包头与 SHA-256。读取对象不提供写入和发布方法 |
| [运行时](../../../backend/application/runtime/carla_runtime_provider.py)与[下载控制器](../../../backend/interfaces/http/engine_execution_controller.py) | 直接引用契约。保留现有鉴权、分页上限 50、单个在途读取、2 秒超时、错误码和二进制响应头 |

## 本批验证

在基线提交的隔离副本中同步本批 8 个 Python 文件。使用 Python 3.12.3 从副本根目录执行下列命令，124 项全部通过，0 跳过。没有向真实引擎发起请求。

```text
python -B -m unittest -v backend.test_raw_sensor_archive backend.test_raw_archive_storage backend.test_raw_archive_recorder backend.test_execution_service backend.test_carla_runtime_provider backend.test_live_video backend.test_gateway_bootstrap
```

原归档 24 项、执行服务 33 项、运行时 37 项、视频与回调 23 项、启动组装 1 项，另有新增 6 项。新增的[存储测试](../../../backend/test_raw_archive_storage.py)使用独立 v1 字节样本，覆盖旧目录读取、封存前拒读、逐字节写入和损坏拒读。[记录器测试](../../../backend/test_raw_archive_recorder.py)使用无文件路径的存储替身，覆盖写入顺序、暂存失败和停止超时不得迟发。新旧版本还做了双向 ASGI 读取和字节对照，详见回退记录。

本批只验证上述改动。未迁移 8000 的严格帧与 WAL、四车帧、索引、回放、数据中心及导出清理，未建立独立数据服务。全量回归仍有滑行复算、GPU 环境假设和间歇性制动失败。C++17 与五项现场验证仍缺。本次用户授权只允许先拆首批代码，保留上线门禁。
