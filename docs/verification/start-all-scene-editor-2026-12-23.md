# Windows 统一启动与场景前端重建维护报告

- 阶段编号/名称：启动维护，PRODUCT_SPEC V1.2.71 §78.24。
- 用户目标：沿用根目录 `start_all.bat` 启动场景编辑服务并处理前端重建，避免点击主平台入口后 8010 拒绝连接或继续提供旧构建。
- 完成项：默认启动增加独立 8010 服务；使用场景模块自己的虚拟环境、静态目录和 API；检查已有依赖、按内容摘要识别前端/公共模型/配置/锁变化，按需构建；增加 `--rebuild-scene-editor`；`--check` 保持只读并覆盖 8010；`carla-only` 不包含编辑器。
- 构建与异常：沿用模块 `tools/editor.py install --dev` 和 `build`，不引入依赖。锁变更触发锁定安装，构建前备份旧 dist，构建失败或入口资源不完整时恢复旧 dist，不写成功摘要；构建/安装有限时。识别未知端口占用并保留原监听者。健康复用时验证页面和 JS/CSS 实际可达，且入口文件名与当前工作区构建一致。已健康 Python 进程不自动重载，后端源码更新仍需另行安排会话/在途操作与重启。
- 文件：新增 `deploy/windows/scene_editor_service.py`、`test_scene_editor_service.py`；修改 `start_all.bat`、`deploy/windows/start_all.py`、`platform_services.py`、`test_start_all.py`、`test_platform_services.py`；同步总规格、两份 README、progress、assumptions、requirements-matrix 与本报告。现有 `services/simulation-service/data/platform_state.json` 是运行时状态文件，不作为本次手工源码改动交付。
- 接口/模型变化：仅启动器 CLI 新增参数与内部资源探测能力；不改产品 API、业务模型、账号、权限、存储或引擎运行门禁。

## 验证

```powershell
.\modules\scene-editor\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider deploy/windows
```

123 项通过。场景服务 helper 的 14 项测试覆盖源码内容变化、缺失 JS/CSS、锁变化安装、强制重建、失败恢复、不同工作区隔离、冒名服务与不匹配发布目录拒绝；启动器覆盖冷启动/重复启动、健康服务下重建、失败不报成功、未知占用不抢占、check/carla-only 不安装构建。沿用真实 HTTP 测试验证静态 MIME、体积上限和错误页拒绝。

现场验证：`start_all.bat --check` 已显示 2000/8001/8000/5173/8010 就绪。恢复原引擎配置后，`start_all.bat --carla-version 0.9.16 --no-browser --restore-ego last` 实际执行当前前端校验、类型检查和生产构建，8010 复用成功；再执行 `start_all.bat --carla-version 0.9.16 --spectator --no-browser` 退出 0，未重复构建，复用全部健康服务。既有 Vite 大分块警告保留。

## 现场变更与限制

第一次实际验证命令未明确引擎版本。执行环境令启动器进入交互选择，但输入为 EOF，按原有规则选择了 1.0，触发对正在运行的 0.9.16 引擎切换。代理已中断该次启动，并以明确版本恢复 0.9.16；该操作不是无影响检查，不将此前世界视为仍被保留。

恢复后原配置中的 `vehicle.nissan.patrol` 已通过正式恢复回执创建，自车 26 与 Camera/LiDAR/Radar/GNSS/IMU 持续出帧；当前世界 ID `16553801036838891461`，gatewayId `c6c765de-6fc0-4ebf-8381-6b9e0056d8e2`。CARLA 与网关已重启，原临时 Actor/世界状态不能保证保留。管理 8000（PID5908）、工作站 5173（PID8296）和场景服务 8010（PID24948）保持原进程。后续现场命令均显式指定原 0.9.16 版本。

本次没有使用或签发用户凭据、没有创建业务场景/资产/Run。当前 Windows 用户 `abc` 的本机受保护身份仍未配置；页面公开只读来源模型已在上轮真实浏览器验证，登录后编辑保存与 CARLA 生产能力不由本次启动维护证明。现有阶段门禁与 `productionAccepted=false` 不变。

是否符合本次范围：统一启动与前端重建软件门禁通过；上述现场重启影响如实保留。完成本次维护，后续产品开发等待用户任务。
