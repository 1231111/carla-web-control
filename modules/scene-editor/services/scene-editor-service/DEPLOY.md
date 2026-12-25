# 独立场景服务部署

本工程在 `127.0.0.1:8010` 提供场景制作 API 和 Vue 静态站点。业务、契约、工具、测试、素材和部署入口均归此服务；主平台唯一场景/资产库通过原受认证 HTTP 接口访问。

使用服务自己的 Python 3.12 环境和 Node 24，以原锁文件安装和构建：

```powershell
python tools/editor.py install --dev
python tools/editor.py build
python main.py
```

也可用原 `deploy/start_scene_editor.bat`、`deploy/start_scene_editor.sh` 或 `deploy/docker-compose.yml`。这些入口维持一个 API worker；配置示例为 `config/service.env.example`，程序不自动加载该示例。配置持久目录、上游 URL 与本机工具路径后再由进程管理器注入环境。

```powershell
python deploy/check.py
python deploy/check.py --list-tests
python deploy/package.py source --output release/scene-editor-source.zip
python deploy/package.py runtime --output release/scene-editor-runtime.zip
```

源码和运行包继续由 `tools/editor.py` 逐文件摘要校验、解压、选择版本和回退，不包含凭据、候选数据、虚拟环境、Node 依赖或本机工具可执行文件。原工具版本锁、许可、实际运行探针及 CARLA/质量/发布门禁保持。

本次工作区迁移保留旧 `modules/scene-editor/` 中已有 `.venv`、`.modeling`、Node 依赖和生成物。仅带本机 `.source-checkout` 标记且位于确定仓库结构中的源码服务可显式读取旧候选目录/工具配置；Windows 启动优先使用自己的虚拟环境，必要时复用确定的旧解释器。不会移动虚拟环境或现场数据。服务工程位于所属场景模块的 `services/scene-editor-service/` 内；新目录构建使用同一锁定前端依赖，旧静态版本保持。

发行包不带此本机标记；即使解压在相似的上级目录中，也只从自身配置/目录读取状态，不能向祖先查找代码或工具。目录迁移不启动服务、不修改世界状态，8010 实际切换仍需独立部署操作。
