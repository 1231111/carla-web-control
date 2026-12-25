# 独立场景进程源码归属

按本轮用户“按照独立部署进程来拆分”授权，场景制作程序由 `modules/scene-editor` 迁入 `services/scene-editor-service`。服务维持 8010、单 API worker、原 API/静态站点、平台唯一场景和资产库接口、身份与运行门禁。

## 实际代码与运行边界

新工程包含 `api/`、`web/`、`contracts/`、`tests/`、`tools/`、`vendor/`、`model-sources/`、`deploy/`，并补齐 `main.py`、`requirements.txt`、`config/service.env.example`、服务清单和部署说明。根入口导入不启动 listener，`main()` 才加载服务应用并启动单 worker。已有源码/素材/文档共 1014 文件真实迁移，未保留第二份 API 或业务源码。

Windows `scene_editor_service.py` 使用新源码工作目录与静态目录，明确优先服务自身虚拟环境，只在确定源码标记存在时复用旧固定解释器。工具安装仍用已有锁文件创建自己的新环境，不移动虚拟环境。当前前端依赖已按同一 package-lock 安装到新工程，类型检查与实际构建通过；旧 `web/dist` 保留。

旧 `modules/scene-editor` 仅留本机 `.venv`、`.modeling`、Node 依赖、缓存和生成物。`api/app/local_paths.py` 只为带本机 `.source-checkout` 标记、位于确定源码结构中的工程显式兼容原 `.modeling` 和 `.local-tools.json`；不移动这些状态，不查找其他插件或祖先源码。发行包排除此标记，解压后即使嵌套在类似仓库的路径，也只使用自己的持久配置/目录。

已锁定工具目录中未发现已下载可执行/运行器，只有受控脚本与锁文件，因此工具源码和锁一同迁移；本机配置若指向外部已安装工具保持原路径。模型原件字节未修改，来源元数据的源码位置改为新服务路径。历史证据/报告保留其原发生时路径。

契约发布器的 owner 改为 `services/scene-editor-service/api/app`，平台发布目标改为 `services/platform-api/modules/...`；运行时五份发布快照字节保持。`publish-contract.py --check` 通过。

Docker 部署仍使用原 8010 单 worker。修正内容包运行脚本复制闭包，显式准入 `tools/content_pack/*.py` 与锁，排除工具测试、隐藏状态和凭据。Compose 配置检查通过，未构建或启动容器。

## 修改与测试对应

| 修改 | 验证 |
| --- | --- |
| 源码迁移、Windows 路径、旧本机状态与解释器兼容、包准入 | 28 项及 22 子断言通过，见 `process-scene-boundaries-final.txt` |
| API/静态应用根、候选存储定位、工具配置 | 89 项通过，7 项按原条件跳过；2 个既有匿名 API 状态断言失败保留，见 `process-scene-api-final.txt` |
| 来源模型/资源与前端根位置 | 4 个相关测试文件、128 项通过；类型检查和实际构建通过，保留原 chunk 大小提示 |
| 独立入口与发布 | 实际 source/runtime 两包打包、SHA 清单复读、仓库外解压和单 worker 入口导入通过；无网络/监听，包中不含本机状态或依赖 |
| 合同与基础门禁 | 发布器检查、源码编译、Compose 配置、`git diff --check` 通过 |

新固定 `config/service.env.example` 随独立包交付，包测试精确允许这一配置样例；其他 `.env`、密钥、Node 依赖、缓存、数据仍拒绝，不放宽泛化秘密文件准入。

2 个失败为 `test_optional_wrapper_preserves_api_only_routes`、`test_static_site_does_not_turn_unknown_api_or_page_into_spa`：匿名请求当前返回 401，而旧断言期望 405/404。迁移后 `api/app/main.py`、`site.py` 与 Git HEAD 原位置源码逐字一致；另在临时独立树替换为原 HEAD 两文件真实运行同一测试，得到相同 2 失败/1 通过。未修改认证、断言或把它们记为通过。证据：`process-scene-static-baseline.json`、`process-scene-site-original.txt`。

最终制品见 `process-scene-release-verification.json`，本机临时交付文件为 `C:/Users/abc/AppData/Local/Temp/aw-hil-process-scene-delivery/source-final-config.zip`、`runtime-final-config.zip`。两包分别 497/315 ZIP 成员（含清单），逐文件校验及仓库外主入口通过。

最终复审修正工具配置 CLI 的默认输出：`tools/configure.py` 复用服务读取侧同一个 `machine_file('.local-tools.json')` 定位器，已有旧配置时写回同一确定位置；显式 `--output` 保持原行为。真实隔离 CLI 写入→服务配置加载、显式输出不改旧文件与相关包/路径回归 15 项及 15 子断言通过，未操作真实配置。两包重新生成并验证配置器/运行时默认路径一致，摘要以汇总 JSON 为准。

没有启动或切换现场服务、修改候选数据、重连 CARLA 或创建 Run。此源码归属和软件验证不构成 CARLA、Cook、原生 Actor、现场完整流程或生产验收通过。
