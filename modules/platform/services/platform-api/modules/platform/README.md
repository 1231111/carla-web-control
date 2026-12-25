# 测试管理平台模块

一级功能包只提供装配与公开边界。项目、任务、场景库、资源库、测评、需求闭环、系统和资源监控放在 `modules/` 内，各自维护 API、业务、契约、测试和部署入口。

数据中心和回放归 `../data_storage/`，仿真运行与引擎接入归 `../simulation/`。管理 API 继续由既有 `modules/platform/services/platform-api` 宿主装配；业务没有复制到宿主或公共层。

```powershell
python modules/platform/services/platform-api/modules/platform/deploy/check.py --list-tests
python modules/platform/services/platform-api/modules/platform/modules/projects/deploy/check.py --test
python modules/platform/services/platform-api/modules/platform/deploy/package.py --output release/platform-api.zip
```
