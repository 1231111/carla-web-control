# 四台设备的独立 Git 工程

2026-12-21 · V1.2.59 §78.9 · [提交与本地制品摘要](evidence.json)

本次按用户确认的四个平级工程创建四个独立私有仓库。每个仓库有自己的 main、版本、测试、单服务构建器和 GitHub Actions。首次提交仅保留本机所需源文件与离线夹具，原始历史保留在旧仓库。旧仓库的公开远程未更改。

| 设备 | 源码仓库 | 已核对提交 | 远程构建 | 部署单元 |
|---|---|---|---|---|
| S1 仿真计算 | [aw-hil-simulation](https://github.com/1231111/aw-hil-simulation) | [007ffde1](https://github.com/1231111/aw-hil-simulation/commit/007ffde163b480427a2ce09541d04f7f1d9e2f4b) | [通过](https://github.com/1231111/aw-hil-simulation/actions/runs/50671304460) | simulation-service、platform-api、workstation |
| I1 算法计算 | [aw-hil-algorithm](https://github.com/1231111/aw-hil-algorithm) | [617a866f](https://github.com/1231111/aw-hil-algorithm/commit/617a866fb9fb603cec9e78c8e43526fe332a239a) | [通过](https://github.com/1231111/aw-hil-algorithm/actions/runs/50671472525) | algorithm-service、cloud-control-service |
| C1 全闪缓存 | [aw-hil-cache](https://github.com/1231111/aw-hil-cache) | [53a47799](https://github.com/1231111/aw-hil-cache/commit/53a477997c1f458a9d8463df5df11c0dd3ce51cc) | [通过](https://github.com/1231111/aw-hil-cache/actions/runs/50671003216) | ingestion-service、replay-service、replication-service |
| L1 长期归档 | [aw-hil-archive](https://github.com/1231111/aw-hil-archive) | [9d969574](https://github.com/1231111/aw-hil-archive/commit/9d969574f2caf993c6a90db9ca4d7bc983ba3f76) | [通过](https://github.com/1231111/aw-hil-archive/actions/runs/50671002625) | archive-service |

四个工程与本目录所属的旧工程平级。父目录的 aw-hil.code-workspace 仅为本地多根工作区。用户可单独克隆任意一个工程。新增版本锁定的离线 wheel，源码开发从各仓库的 config/runtime.txt 校验安装。打包时仅抽取服务清单声明的模块。各仓库的 release 目录存放本地 ZIP 和摘要，推送 main 触发持续集成，发布版本标签另行触发 Release。本次没有创建正式版本标签。

工作站干净安装后完成构建，105 个文件共 1131 项测试通过。四仓入口、打包与服务定向验证共 73 项通过。各仓独立生成的九个 ZIP 已核对，八个后端分别在临时目录导入。另使用解压制品在本机随机端口完成 6 项双向 TLS 验证，涵盖模型推理、规则制动、云控、摄入、回放、复制和冷归档。各 GitHub Actions 已成功完成。原平台全量历史测试与现场性能未在本轮验收。

只拆分工程和交付流程。无新数据库、跨仓库源码引用或集中启动命令。原本机工作流保持原样。现场服务、历史数据、证书和密钥未迁移。真实 HIL、四机网络与存储执行条件仍待现场核验。若回退，在停止准入并核对世界归属、未确认写入、清单和回执后单独恢复对应服务的已验证版本，严禁新旧写者并行。
