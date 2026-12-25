# resource_library 部署入口

本业务模块由既有 `platform-api` 进程装配，沿用原地址、权限、存储和生命周期。此目录提供本模块的检查、测试与发布入口。不会另建监听进程或数据副本。

```powershell
.venv/Scripts/python.exe modules/resource_library/deploy/check.py --list-tests
.venv/Scripts/python.exe modules/resource_library/deploy/check.py --import
.venv/Scripts/python.exe modules/resource_library/deploy/check.py --test
.venv/Scripts/python.exe modules/resource_library/deploy/package.py --output release/resource_library-platform-host.zip
```

发布入口复用现有平台制品清单，打包完整宿主及其已声明模块依赖；解压后的启动方式仍为宿主 `python main.py`。业务模块不单独启动第二写端，现场数据目录不因源码搬迁而改变。前端构建和部署仍使用现有应用入口。
