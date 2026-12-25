# 场景编辑服务归入功能模块

按用户最新要求，完整场景编辑工程从根 `services/scene-editor-service/` 实际迁入 `modules/scene-editor/services/scene-editor-service/`。1019 个源码、契约、素材及文档文件已迁移；旧位置没有第二份业务源码。8010 独立进程、单 worker、HTTP 接口、认证及运行门禁保持。

工程内部继续拥有 API、业务、契约、测试、工具、素材和部署入口。契约发布目标改为平台、仿真功能模块内部的实际服务路径；Windows 启动、源码标记识别、安装工具及来源路径同步更新。平台被场景测试以别名装载时，改用平台自身位置模块解析目录，避免与场景 `app` 混淆。发布快照用确定的 LF 字节重新生成，契约内容不变。

原 `modules/scene-editor/.venv`、`.modeling`、旧 Node 依赖和静态生成物留在原地，未移动机器环境或候选数据。仅确定源码结构且有 `.source-checkout` 标记时，允许兼容已知的旧候选目录、工具配置和解释器。发行包明确排除此标记、虚拟环境、Node 依赖和现场状态；仓库外解压后只使用自己的配置及数据目录。

| 修改范围 | 对应验证 |
| --- | --- |
| Windows 路径、旧状态兼容、配置 CLI、包边界 | 30 项通过，22 个子断言通过；`evidence/module-services/scene-boundaries.txt` |
| 编辑前端位置及资产/独立构建边界 | 4 文件、88 项通过；类型检查及实际 Vite 构建通过；`scene-web-tests.txt`、`scene-web-build.txt` |
| 场景与平台契约、持久绑定 | 24 项通过，1 项机器路径既有失败保留；`scene-platform-tests.txt` |
| API/静态包装与候选模型路径 | 29 项通过、7 项跳过、7 项既有认证断言失败保留；`scene-api-tests.txt` |
| 契约发布和源码部署配置 | 发布器 `--check`、源码编译/基础包检查、Compose config 通过 |
| 源码包及运行包 | 逐文件摘要、仓库外解压、独立主入口及配置默认路径一致性检查通过；调用 listener 已 mock，未启动服务 |

7 项认证失败来自 `test_site.py` 的 2 项及 `test_scene_editor_service.py` 的 5 项，当前匿名请求返回 401，与旧断言期待不一致。在仓库外真正提取 Git HEAD 的旧 API、工具和契约，运行原测试得到同样的 7 失败、2 通过；当前相关业务与测试逐字一致。硬编码 `U:/tool/Carla-1.0-Win64-Shipping` 的用例因本机目录不存在而失败，HEAD 原内容包检查器也报告同样缺少运行时/官方打包工具。未放宽认证或修改测试断言。证据为 `scene-auth-baseline.txt`、`scene-baseline-identity.json`。

本轮源码包、运行包分别含 497、315 个 ZIP 成员（含清单），位置与 SHA-256 见 `evidence/module-services/scene-release-verification.json`。两包均不含 `.source-checkout`，解压后的 `legacy_checkout_root()` 返回 `None`，配置 CLI 与服务默认路径一致。源清单和运行清单中的契约与最终源码一致。

汇总见 `evidence/module-services/scene-verification.json`。没有启动、切换或重启现场服务，没有连接 CARLA、创建 Run 或改变世界状态。目录和软件验证不代表真实 CARLA/UE 流程或生产验收通过。
