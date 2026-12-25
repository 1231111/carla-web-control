# 功能模块与模块内独立服务

所有服务工程源码均在所属功能模块内，部署单元登记在 `modules/processes.json`：

```text
modules/
  platform/services/platform-api/
  simulation/services/simulation-service/
  algorithm_center/services/algorithm-service/
  cloud_control/services/cloud-control-service/
  data_storage/services/
    ingestion-service/
    replay-service/
    replication-service/
    archive-service/
  scene-editor/services/scene-editor-service/
```

每个服务目录包含实际API、业务、契约、测试、依赖/配置和部署入口；一级模块提供服务清单及检查/打包入口。独立部署进程、主机、端口和数据所有权保持不变，模块不是把多个服务强合一。

平台持久数据位于 `platform/services/platform-api/{data,app/data}`，仿真状态位于 `simulation/services/simulation-service/data`，根 `services/` 已移除。算法库和scene-editor自身的本机状态继续位于原模块内位置。前端工作站保持apps/sim-workstation。

```powershell
python modules/data_storage/deploy/check.py
python modules/data_storage/deploy/package.py --service ingestion-service --output release/ingestion.zip
python modules/platform/deploy/package.py --output release/platform-api.zip
```

服务工程迁移见 [服务归入模块报告](../docs/technical-design/module-ownership/module-contained-services.md)，最新数据迁移与核对见 [模块内持久数据报告](../docs/technical-design/module-ownership/module-state-migration.md)。
