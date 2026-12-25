# 模块公开 API 独立测试补充

本次目录迁移后，项目、资源监控、需求管理各自拥有可直接运行的公开 API 行为测试。测试通过模块的 `build_router(context)` 创建隔离 FastAPI 应用，不导入 `app.main`，不连接引擎或修改现场状态。

| 模块 | 自有文件 | 验证行为 | 结果 |
| --- | --- | --- | --- |
| projects | `modules/projects/tests/test_router_factory.py` | operator 创建与真实 JSON 独立读回、viewer 拒绝前无写入、严格请求契约 422、持久化失败撤销内存且无成功审计、404、两个 factory 的仓库隔离 | 6 项通过 |
| resources | `modules/resources/tests/test_monitoring_factory.py` | HTTP 返回真实适配器观察的断连原因、缺失运行态保持 null、任务队列按业务状态计数；GPU 工具缺失/超时/坏输出保留 unavailable、已给定探针输出按单位解析；非 Linux 内存源缺失保持 null | 5 项通过 |
| requirements | `modules/requirements/tests/test_router_factory.py` | 创建和过滤使用同一真实 JSON 记录、viewer 写入/operator 删除拒绝、无效状态无落盘、计划引用保护、更新落盘失败后内存和历史版本恢复、未知字段 422/缺失记录 404 | 6 项通过 |

`modules/_shared/testing.py` 提供明确的公共测试宿主上下文，复用现有系统模块权限与持久化回滚处理器，以及真实 `JsonFileManagementStore`。项目与需求测试均依赖这份显式公共支持，不引用对方私有测试；运行包排除该文件。仓库全部使用 `TemporaryDirectory`。固定测试时间、GPU 探针字符串和断连观察均为显式测试夹具，不作为硬件或 CARLA 数据。

实际执行：

```powershell
$env:PYTHONPATH = 'D:/AI-STAR v1/carla-web-control;D:/AI-STAR v1/carla-web-control/services/platform-api'
& 'C:/Users/abc/AppData/Local/Temp/aw-hil-module-ownership-venv/Scripts/python.exe' -B -m unittest modules.projects.tests.test_router_factory modules.resources.tests.test_monitoring_factory modules.requirements.tests.test_router_factory -v
```

结果：**17 项通过，0 失败**。Starlette 提示其现有 httpx TestClient 接缝弃用，但本次未为此新增依赖或修改生产实现。原有迁移测试文件、业务代码和其他代理负责的配置未在本次补充中修改。
