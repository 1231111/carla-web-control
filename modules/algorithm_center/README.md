# algorithm_center

完整服务工程、API、业务、契约、测试和部署入口都在本功能模块内。各服务保留独立部署和进程边界，不复制业务实现。

| 服务 | 本模块内实际工程 | 发布角色 |
| --- | --- | --- |
| `algorithm-service` | `services/algorithm-service` | `algorithm-runtime` |

```powershell
python modules/algorithm_center/deploy/check.py
python modules/algorithm_center/deploy/package.py --output release/algorithm-service.zip
```

数据和原机器环境未迁移；旧位置只保留既有运行状态。服务配置、权限和验收边界详见内部工程README，部署登记见 `modules/processes.json`。
