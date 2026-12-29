# 根 BAT 完整启动编排迁移

范围：总规格 V1.2.98 §78.50，用户要求将完整启停逻辑写入 `start_all.bat`，迁移后删除旧 Python 总启动器。`productionAccepted=false`；本轮未提交或推送。

## 实现

- 根 BAT 直接控制参数、模式、停止顺序、依赖准备、八个应用进程的实际命令、就绪轮询与超时、失败退出及浏览器入口。
- 删除 `deploy/windows/start_all.py`、本轮曾创建的 `restart_services.ps1` 及其旧测试。未将整套编排改名迁至另一脚本。
- PowerShell 原语内嵌在同一个 BAT：持有 Windows 字节范围锁并重入该 BAT、查询/核对进程身份、固定进程结束、单次进程创建及一次轮询等待。持锁父进程只持锁与等待 BAT 退出，不决定服务顺序。
- Python helper 只保留对应 SDK/依赖准备、单角色配置、单次网关清理协议请求、单次健康/原生探测。BAT 不调用其 `start`、`ensure`、`spawn_service` 或 `stop_previous` 等旧编排方法。
- 普通启动捕获并替换 5173、8010、8000、8001、18101、18102、18107、18106 八个服务。CARLA 2000、Redis 6379 保留。PID、创建时间和固定进程对象核对后才停止；后继 listener、PID 复用或保护口冲突立即拒绝，不追杀新进程。
- 先关闭三个入口，再通过原协议尝试停止活跃 Run 并核对 cleanup、world restoration、seal/release 和归档持久回执；依赖在此期间存活。无法确认则记录 `forced-unconfirmed` 并按用户策略结束应用服务，保留原生 Actor 和 durable reservation，不宣称清理成功。
- 显式跨版本切换通过只读计划、精确安装/SDK/世界/进程身份、空闲门禁与成功预留 owner 核验后，由 BAT 停网关、再核验、停止原引擎并启动目标。默认同版本不进入该路径。原车型只在工作站模式下按已核资格恢复。
- 密钥只读校验，损坏/缺失不自动创建或重签。描述文件只保存公开配置和凭据文件路径；4096 字符执行密钥在单次进程创建时读入子进程环境，不经 BAT 变量、命令行或明文脚本。平台显式空身份策略、长策略及数据目录覆盖保持。
- `--check`、`--help` 不启停应用；检查不生成配置/探测记录。`carla-only` 不重启应用。BAT 固定 CRLF/UTF-8，覆盖路径含空格。
- 现平台版本入口改为根 BAT，独立包仍不能借用父目录启动器。前端、算法、评价判据和历史业务数据未改。

## 验证

历史 `startup-restart-20261228` 报告不作为本次根 BAT 的证明。最终源码审查未发现阻塞“同版本、空闲世界、普通启动”验收的新缺陷；跨版本、工作站及活跃 Run 仍按下文未验证项保留。

两轮均使用固定源码，启动与随后 `--check` 全部退出 0：

| 轮次 | 普通启动 | 随后检查 | 八应用 PID 更换 | CARLA/Redis/世界保持 | 341 历史/35 凭据文件 |
| --- | --- | --- | --- | --- | --- |
| 1 | 239.031 秒，exit 0 | 31.344 秒，exit 0 | 全部 | 是 | 摘要全相同 |
| 2 | 257.531 秒，exit 0 | 31.000 秒，exit 0 | 全部 | 是 | 摘要全相同 |

两轮每次检查前后十个端口 PID 一致；两次应用重启之间八应用 PID 均不同。CARLA PID 26184、Redis PID 24312、world `14285400470314357154` 均保持；世界始终异步，原生读回 vehicles=0、walkers=0、sensors=0。没有新建正式 Run，不把该启动检查当作正式业务验收。启动耗时如实记录，本轮未声称性能已优化。

证据：[两轮完整结果](two-round-results.json)、[源码摘要](source-lock.json)、[证据文件索引](evidence-index.json)、[测试 XML](launcher-tests.xml)、[平台调用方测试](platform-caller-tests.log)。实际命令均为根 BAT `--no-browser --carla-version 1.0`，随后根 BAT `--check --no-browser --carla-version 1.0`；[验证脚本](verify_rounds.py)只用于此次取证，不是产品启动入口。

最终关联测试：185 项及 178 个子测试通过（113.12 秒，10 个 Windows launcher/helper 测试文件，XML 中 tests=363 是主测试与子测试之和，不能再相加）。平台调用方及独立包隔离 10 项通过（7.033 秒），独立于上述组。没有新增依赖；已删除入口的测试迁为当前 BAT 行为测试，原 SDK/配置/业务清理断言落到相应 helper 测试。

第二轮运行期间再实际启动另一入口，被同一 Windows 字节范围锁拒绝，退出 1，错误 `Another startup is in progress`，未进入端口捕获/停止流程。正常启动仍继续。

修改与测试对应：

| 修改 | 验证范围 |
| --- | --- |
| BAT 参数/顺序/OS 原语 | `test_start_all`：合法/非法模式、异目录帮助、嵌入 PS 语法、八口顺序、PID/birth 变化、保护口、竞争/退出失败、引擎切换预留与后继进程保护、长密钥和空策略仅进入子环境 |
| SDK/描述配置/显式切换 | `test_carla_gateway`、`test_carla_version_switch`：精确 SDK、公开元数据、只读原生探测、无持久写检查、固定世界与占用回执、各阶段门禁 |
| 单角色准备/清理协议 | `test_exam_services`、`test_local_exam_security`：完整 revision、mTLS、缺失凭据不签发、同 Run stop/release/归档精确比对、pending/forced 分级 |
| 平台配置/编辑器/工作站复用 | `test_platform_services`、`test_scene_editor_service`、`test_launcher_runtime`、`test_ego_readiness`、`test_ego_restore` |
| 删除入口的调用方 | 平台 `test_carla_versions`、`test_standalone_entry`：根 BAT 调用、失败不报原生成功、独立发行包隔离 |

本轮只改启动/配置及对应调用方，没有前端源变更，不重复运行无关联前端构建。修改 Python 源做 AST 检查；差异做 `git diff --check`。

## 限制与未验证

两轮现场验收仅用于当前 CARLA 1.0、空闲世界、现有凭据和已安装依赖下的普通启动；不等同正式 Run 或四项业务验收。

- 活跃真实正式 Run 被启动器打断后的原生清理/封存释放，本轮仅协议和失败分支测试，未创建新正式 Run 验证。
- 实际跨版本停止/启动、工作站带原生主车/传感器恢复，本轮未切换现场 CARLA；以模拟和现有 helper 回归验证，不能宣称实机通过。
- 平台页面发起版本切换时，完整 BAT 会重启 8000 调用者，因此原内存 operation 可能随平台重启消失；原生版本仍须重连后读回确认。本轮没有新增第二个启动器或改造持久操作合同，页面跨版本全流程未验收。
- 全新机器上的 Python/Node/Docker 安装、依赖首次下载及缺失凭据人工配置未实测；缺件明确失败，不补造成功状态。
- 开发中曾在 BAT 执行期间修改该文件，引发 CMD 文件位置变化导致一轮异常，已停止并排除；最终两轮固定源码摘要，执行期间不再修改。稳定恢复日志单独保留，不混入两轮验收。
- 不处理工作区已有 `dist` 漂移、外部更新的 `AGENTS.md` 或其他未关联文件，不提交或清理它们。

## 结论

用户要求的启动编排迁移与旧总入口删除已完成；两轮同版本空闲真实启动及随后健康检查通过，最终服务保持运行。未验证范围按上节保留，`productionAccepted=false`，未提交或推送。
