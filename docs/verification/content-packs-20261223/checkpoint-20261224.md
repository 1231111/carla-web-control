# CARLA 内容包代码检查点（2026-12-24）

用户要求提交当前代码。原工作区 45 个文件的内容包构建、平台衍生制品登记、运行时挂载/资格验证及前端接线作为检查点保存；本轮没有扩展功能或修改失败断言。显式管理员改密另列提交及[报告](../local-admin-password-20261224/report.md)。设计依据见 [design.md](design.md)，原生只读探针见 [toolchain-probe.json](toolchain-probe.json)。

## 变更范围

- `modules/scene-editor/api`：异步内容包作业、精确发布版本查询与原生资格验证入口及定向测试。
- `modules/scene-editor/tools/content_pack`：工具链预检、Blender准备、UE适配、CLI/日志驱动、上游锁和测试；打包清单与Dockerfile同步。
- `modules/scene-editor/web/src`：内容包面板、精确资产身份、工作台/流程接线及测试。
- `services/platform-api`：ActorAsset派生内容包及回执、正式冻结门禁、网关调用与测试。
- `services/simulation-service`：内容包manifest、挂载、资格验证、运行时命令/回执/配置和发布清单及测试。

## 已执行验证

| 检查 | 结果 |
|---|---|
| `git diff HEAD --check` | 通过；仅CRLF转换提示 |
| 原45文件中的Python语法解析 | 29文件通过 |
| 场景Web `npm test` | 49文件、751测试通过 |
| 场景Web类型检查与生产构建 | 通过；构建体积警告保留 |
| 仿真服务7组相关测试 | 161通过、1失败、8子断言通过 |
| 平台3组相关测试 | 50通过、10失败、79子断言通过 |
| 内容包工具测试 | 5失败 |
| 场景内容包API测试 | 1项收集错误 |

仿真命令：在 `services/simulation-service` 执行 `python -m pytest tests/test_content_packs.py tests/test_content_pack_qualification.py tests/test_execution_kernel.py tests/test_execution_service.py tests/test_carla_runtime_provider.py tests/test_authoring_backend.py tests/test_authoring_execution_http.py -q`。失败用例 `test_real_provider_dispatches_verify_component_and_returns_archivable_cleanup` 收到 pending，断言要求 succeeded。此处未将 pending 改判为通过。

平台命令：在 `services/platform-api` 执行 `python -m pytest test_actor_asset_reviews.py test_authoring_execution.py test_engine_gateway.py -q`。10个失败在共享 AuthoringFixture 的制作包坐标来源校验处被拒绝；本轮未核实这些失败与HEAD的差异归因，不能直接归类为旧基线。

工具命令：在根目录执行 `python -m pytest modules/scene-editor/tools/content_pack/test_pipeline.py -q`。当前实现缺少测试引用的 `digest` 和 `profile_blockers` 接口，5项失败。

场景API首次因缺httpx无法收集。按已有场景依赖锁补齐环境后，在场景API目录设置模块/API的PYTHONPATH并复验 `python -m pytest test_modeling_content_pipeline.py -q`，确认 `from app.carla_content import AssetContent, inspect_archive` 导入不匹配当前实现，仍收集失败。环境缺依赖不能解释这一代码问题。

## 结论与边界

软件门禁未通过；这是保留当前工作的检查点，不是完成阶段或发布验收。UE工程/工具链、精确base-release、真实发布资产输入和新的CARLA原生资产仍按设计保留阻断。内容包代码未部署到实际8000/8010/8001，不触碰现场CARLA世界；本轮实际部署仅包含用户要求的登录修复。`engineVerified`、`productionAccepted`不因Git提交改为成功。提交后停止功能推进，保留以上缺陷供续作。
