# 数据语义定版（阶段3，2026-12-21）

状态：已定版。基线 2c9ea92。productionAccepted=false 不变；阶段8四机验收通过前不宣称集群可用。

## 一、数据库现状（源码核查，基线 2c9ea92）

没有 PostgreSQL/MySQL/MongoDB/Redis。requirements 无数据库驱动。三层并存：JSON 文件（管理面真相）+ SQLite（Run 目录可重建索引）+ 文件归档（原始数据真相）。

1. **JSON 文件（管理面真相）**
   - 场景：`services/platform-api/app/storage.py` JsonFileScenarioStorage，一场景一 `<id>.json`，原子 os.replace，损坏文件跳过告警。注释明示数据库选型 A22 未定、接口预留。
   - 管理实体：`management_store.py` JsonFileManagementStore，每集合一目录、每记录一 JSON。
   - 数据中心：`data_center_store.py` 同构；评测：`evaluation_store.py` 同构；回放：`replay_store.py` 每 Run 一 JSON，带 fsync。
   - 旧宿主身份：`backend/data/platform_state.json`。
   - 局限：无跨记录事务、无并发写锁语义、无查询索引；靠原子替换保单文件完整。

2. **SQLite（Run 目录索引，非原始真相）**
   - `services/platform-api/app/run_repository.py`：`runs.sqlite3`，append-only 统一 Run 目录。
   - 表：tasks / runs / assets / frames / sensor_archives / sensor_samples / events / evaluations / metrics，PRAGMA user_version=1。
   - 内容寻址：object_sha / snapshot_sha / archive_sha / manifest_sha 指向文件对象；SQLite 存索引与关系，不存原始传感器载荷。
   - `backend/scripts/index_run_sensors.py` 以 runs.sqlite3 + raw manifest 为据重建索引，证明索引可重建。

3. **文件归档（原始数据真相）**
   - `carla_run_archive.py`：每 Run 目录 + manifest.json 头（trafficPlanHash、终态、rawSensorArchive 摘要），sha256 校验。
   - 数据面服务：ingestion（stage_verified/receipt）、archive cold_archive（ArchiveFiles：packet/manifest/publish/verify）、replay、replication——文件包 + manifest 发布语义，无数据库。
   - 已知双份：platform-api 内数据/归档/回放栈与 C1/L1 四数据服务并行、零调用（阶段4 接入前双写路径风险）。

## 二、定版决策

| 域 | 真相源（唯一写者） | 索引/派生 | 禁止 |
|---|---|---|---|
| 场景/管理实体/评测记录 | platform-api JSON 文件 store | 内存加载 | 第二写者、双写同一记录 |
| Run 目录关系 | 文件对象 + manifest（sha 寻址） | runs.sqlite3 可重建索引 | 把 SQLite 当原始真相、手工改库 |
| 原始传感器包 | ingestion→archive 文件包，manifest 发布为可见点 | packet_count/usage 恢复扫描 | 未发布包对外可见、覆盖已发布包 |
| 回放 | replay 文件（阶段4 后 replay-service） | Run 目录 frames 索引 | platform 与 replay-service 双写同一 Run |
| 保留/删除 | data_center 保留语义单点判定 | 归档清单指针+sha | 删 manifest 留孤儿包、删包留清单 |

原则：
- **单写者**：每域一个写者；阶段4 接入数据面前，platform-api 仍是现行写者，数据面服务不接生产流量；接入切换以 Run 为单位整批切换，禁同一 Run 新旧写者并行。
- **发布点**：manifest 原子发布 = 数据可见点；发布前崩溃 = 未发生，靠 receipt/usage 恢复对账，不补写伪造。
- **身份**：内容 sha256 为身份，路径仅定位；改内容必新 sha，历史归档不重写，旧格式只经入口转换。
- **SQLite 定位**：本地目录索引，可删可重建；user_version 迁移只加不改语义；多机共享目录禁止（锁与一致性不成立），集群阶段目录随数据面服务走。
- **JSON store 定位**：单机管理面够用；触发换库门槛（任一）：多写者并发、跨实体事务、记录量致全量加载不可接受、四机部署管理面独立扩缩。届时选 PostgreSQL（事务/JSONB/成熟运维），经现有 Protocol 接口替换实现，不改调用方；现在不预先引入。
- **一致性**：单文件原子替换 + fsync（回放/归档）；跨文件靠 manifest 发布点与 sha 对账，不承诺跨域事务。
- **删除**：先清单判定、后包、最后索引行；失败留可对账残留并告警，不静默。

## 三、阶段4 前置门禁

1. 本定版确认后，阶段4 才可把 platform-api 接入 ingestion/archive/replay/replication。
2. 接入验收：同一 Run 全链路单写者证据、manifest 发布点崩溃恢复、SQLite 删除后由 manifest/对象重建一致、旧归档只读可回放。
3. 未过门禁不删 platform 内数据栈（阶段5 写路径收敛另行批次）。

