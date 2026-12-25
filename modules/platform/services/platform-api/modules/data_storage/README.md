# 数据存储模块

本目录是 `platform-api` 进程内的数据中心和本地回放业务，包含两个内部子模块：

```text
data_storage/
  api/                 # 数据中心与回放 API 装配
  contracts/           # 存储和归档公共契约
  modules/
    data_center/       # 编目、导出、保留策略、数据平面
    replay/            # Run 归档、读回、回放
  tests/
  deploy/
  module.json
```

每个子模块仍包含自己的 API、业务、契约、测试和部署入口。数据目录、原始文件格式、认证、单写者和完整性校验保留。

| 发布角色 | 既有工程 | 职责 |
| --- | --- | --- |
| platform-api | modules/platform/services/platform-api | S1 数据中心管理与本地回放 API |
| ingest | services/ingestion-service | C1 原始数据准入与唯一写入 |
| replay | services/replay-service | C1 只读回放 |
| replicate | services/replication-service | C1 复制任务，无入站监听 |
| archive | services/archive-service | L1 长期归档和完整性核验 |

这些工程保持独立发布和部署，不把它们合成一个进程，也不复制服务实现。本目录的检查与发布只覆盖平台宿主；独立采集/回放/复制/归档工程在各自服务目录发布：

```powershell
python modules/platform/services/platform-api/modules/data_storage/deploy/check.py --import
python modules/platform/services/platform-api/modules/data_storage/deploy/check.py --list-tests
python modules/platform/services/platform-api/modules/data_storage/deploy/package.py --output release/platform-api.zip
python services/ingestion-service/deploy/package.py --output release/ingestion-service.zip
python services/archive-service/deploy/package.py --output release/archive-service.zip
```

平台宿主包包括本模块的管理业务；采集/回放/复制/长期归档包继续包含各自已有服务代码与锁定公共协议。模块入口不会启动或切换现场服务。
