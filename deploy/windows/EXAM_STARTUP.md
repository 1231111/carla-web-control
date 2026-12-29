# Windows 本机 AI 考试一键启动

从仓库根目录双击 `start_all.bat`，或在 PowerShell 执行：

```powershell
.\start_all.bat --carla-version 1.0
```

默认打开 [AI 考试](http://127.0.0.1:5173/ai-exam)。每次普通启动先结束八个旧应用服务再启动当前版本，完整编排直接位于仓库根 `start_all.bat`；CARLA及Redis保留。旧 `deploy/windows/start_all.py` 和 `restart_services.ps1` 删除，不再用 Python 或 PowerShell 总入口转委派。CARLA 1.0 / 0.9.16 的原安装包、对应 SDK、渲染参数和选择/偏好规则保持；已运行的原生引擎须先精确辨识版本。启动器不创建考试任务、Run、主车、参与者或实时观察相机。正式Run的车辆和传感器仍由考试运行时在显式启动后创建并清理。

本轮根 BAT 的源码与定向测试已完成，现场验证及未验证边界见[本轮报告](../../docs/verification/bat-startup-20261228/report.md)。旧两轮重启报告仅保留其历史实现范围；`productionAccepted=false` 与业务验收结论保持。

## 根 BAT 与 helper 边界

根 BAT 直接控制参数分支、互斥、停止顺序、进程退出/端口释放、依赖准备顺序、实际启动命令、就绪检查、超时和失败退出、日志及浏览器入口。允许内联 PowerShell 执行一个 PID/创建时间核对、固定进程结束或端口查询等 Windows 操作；不允许再把整组服务编排封装到 PowerShell。Python helper 只负责现有配置/凭据/依赖准备、一次业务请求或只读探测，不调用它们的服务启动/保证就绪循环。

启动期间由一段内嵌 PowerShell 持有 Windows 字节范围锁并重入同一个 BAT；它只持锁和等待，异常退出由系统释放锁，不成为独立服务。参数分支、服务顺序与超时仍在 BAT。`--check` 的原生探测使用 `persist=False`，不生成配置或探测回执。

`carla_gateway.prepare_client` 只准备对应版本 SDK 和依赖，仍使用 `carla-python/<版本族>/Scripts/python.exe`；`batch_configuration` 只返回所选安装目录、精确 SDK Python、引擎命令参数和渲染档位等公开元数据。`probe_native` 通过该 SDK 的一次短命 Python 读取真实世界 ID、同步模式和 Actor 数量，结果写 `carla-native-probe.json`；失败记录 `ready=false` 并令 BAT 处理失败，不能沿用旧成功记录。该探测不 tick、不造 Actor、不改世界设置；同步世界如实记录，不冒称空闲。

## 启动内容

| 进程 | 端口 | 工程/入口 |
| --- | --- | --- |
| Redis 登录存储 | 6379 | 复用已配置 Redis；默认不可达时启动 Compose 的 `auth-redis` |
| CARLA | 2000 | 与所选版本精确匹配的本机引擎和 SDK |
| 仿真网关 | 8001 | `modules/simulation/services/simulation-service/main.py` |
| 平台 API | 8000 | `modules/platform/services/platform-api` 的 `app.main:app` |
| 主平台前端 | 5173 | `apps/sim-workstation` 的 Vite 开发入口 |
| 独立场景编辑器 | 8010 | `modules/scene-editor/services/scene-editor-service` |
| 算法考试服务 | 18101 | `modules/algorithm_center/services/algorithm-service/main.py` |
| 云控服务 | 18102 | `modules/cloud_control/services/cloud-control-service` 中 `-m aw_cloud_control.cluster_api` |
| 考试归档服务 | 18106 | `modules/data_storage/services/archive-service/main.py` |
| HIL 网关 | 18107 | `modules/hil_gateway/services/hil-gateway/main.py` |

四个考试依赖保持独立进程，通过 `modules/processes.json` 定位自己的模块工程，仅监听本机回环地址并使用 mTLS。启动器没有将服务实现合并回平台。摄入、通用回放和复制作业不是本机 AI 考试的必要依赖，不由这个入口启动；考试证据通过独立归档服务读取。

HIL API 就绪只表示网关可用。没有登记并通过实际供电、心跳、信号回读、急停和联锁体检的设备，物理 HIL 运行仍会阻塞。云控服务不会因启动就建立四车 Run；算法服务不会自动登记或选用参考算法。

## 首次准备和配置

需要 Windows、Python 3.12、Node.js/npm、对应版本 CARLA 完整安装包，以及可用 OpenSSL（PATH 或 Git for Windows 安装位置）。默认 Redis 容器需要 Docker Desktop；已有 Redis 可通过 `AW_HIL_AUTH_REDIS_URL` 配置。首次启动会按各工程的原固定依赖准备独立环境，缺依赖时可能下载安装；之后检查实际导入和版本，一致时不重复安装。

本机运行目录为 `%LOCALAPPDATA%\AI-STAR\runtime`：

- `exam-services/venvs/{algorithm,archive,cloud,hil}`：四个独立 Python 环境。
- `exam-services/security`：本机 CA、各服务/客户端证书、独立令牌及完整性清单。私钥和令牌保留在当前 Windows 用户受保护 ACL 下，不复制进仓库或浏览器。
- `exam-services` 中的准备、依赖和进程记录：保存源码、依赖、凭据摘要与实际进程身份，用于核对当前配置和每次先停后启。
- `logs`：`algorithm.log`、`archive.log`、`cloud.log`、`hil.log`、`gateway.log`、`management.log`、`workstation.log`、`scene-editor.log`。旧 `exam-*.log` 历史日志保留。

启动器生成并注入平台、仿真、算法各自需要的端点和凭据文件路径，无需手工拼装本机考试服务 `.env`。工程内 `config/service.env.example` 是独立部署参考，不会自动读取。用户登录仍使用已有平台身份及 Redis 会话；服务间 mTLS 凭据不是登录密码。已有本机身份的配置与领取见 [LOCAL_IDENTITY.md](LOCAL_IDENTITY.md)。

源码或依赖改变、旧进程记录/配置不一致、固定服务端口已有旧listener时，普通启动按用户明确要求先结束这些旧服务，再生成当前准备/进程记录，不再要求手工处理。停止范围仅上表八个应用服务端口，核实时PID/创建时间，等待进程退出和端口释放；不按进程名全杀，也不追杀竞争中新出现的监听者。`--check`、`--help`、`carla-only`不执行此流程。凭据损坏、即将过期或ACL异常仍不自动覆盖或轮换。

本轮普通启动在停止服务前只读核验既有执行密钥与 mTLS 包；缺失也明确失败，不隐式生成。首次部署需先由操作员完成既有身份与服务凭据配置。显式选择不同 CARLA 版本须通过原安装/SDK/世界/进程身份和空闲预留门禁，普通同版本重启不停止引擎；跨版本实际切换及工作站带车恢复不包含在本轮两次空闲启动的实测结论中。

根 BAT 的重启顺序先关闭前端/编辑器/平台入口，保持仿真依赖存活，尝试通过现考试协议停止当前Run并核对真实清理、世界恢复及持久seal/release；再结束仿真与依赖服务。若旧网关不可认证、无响应或超时，按用户要求仍结束服务，但记录`forced-unconfirmed`及待对账，不声称原生清理成功，旧持久占用和原生残留不被删除或伪造成已释放。新正式Run依旧受原门禁限制。本机运行目录的`last-gateway-drain.json`和`last-service-restart.json`记录结果，无密钥；源码仓库不保存这些运行状态。

## 启动故障定位

`Local exam security bundle is incomplete or contains unexpected files` 表示安全目录的文件集合与当前服务身份要求不一致。错误会列出缺失的标准文件名和额外条目数量，不显示令牌、私钥或未知文件名。新增 `algorithmProbe` 体检身份后，旧包可能缺少 `client-algorithmProbe.key` / `.pem`；这与 Redis 登录密码无关。`--check` 和普通启动均不会自动删除、补签或轮换已有凭据。不要通过删除安全目录或修改完整性清单绕过检查；应先核实缺件原因和使用方状态。

可在仓库根目录只读验证本机凭据：

```powershell
.\.venv312\Scripts\python.exe -c "from deploy.windows.local_exam_security import check; check(); print('Local exam security verified')"
```

若启动器报告平台进程退出，检查 `%LOCALAPPDATA%\AI-STAR\runtime\logs\management.log`。源码启动入口 `uvicorn app.main:app` 需要平台包自身引导公共 `cluster_runtime`；无需手工设置全局 `PYTHONPATH`。独立发行包仍须带有自己的公共契约，不从任意父目录借用源码。

## 常用选项

```powershell
# 只检查，不安装、生成凭据、构建或启动进程
.\start_all.bat --check --carla-version 1.0

# 完整考试服务启动，但不自动打开浏览器
.\start_all.bat --no-browser --carla-version 1.0

# 显式选择传统实时相机工作站
.\start_all.bat --workstation --carla-version 1.0

# 显式传统工作站与车型恢复策略
.\start_all.bat --restore-ego model3 --carla-version 1.0

# 只启动或复用 CARLA
.\start_all.bat carla-only --carla-version 1.0

# 强制校验并重建场景编辑前端
.\start_all.bat --rebuild-scene-editor --carla-version 1.0
```

`--workstation` 打开 `/sim-workstation`，保留原实时相机连接和经验证的历史主车恢复流程；`--restore-ego` 也会选择该模式。`--spectator` 关闭主车恢复，但不能代替完整考试模式与实时模式的区别。`--no-browser` 不影响服务检查。首次无准备记录时 `--check` 如实报告未就绪，不代做初始化。

## 正式 Run 前的世界状态

默认考试待命通过经认证的 `/api/engine/exam/readiness` 读取实际服务连接、原生版本、地图和世界身份，不靠创建观察相机证明就绪。`ready=true` 与 `worldIdle=true` 分别表达服务可用和世界空闲；已有车辆、行人、传感器或同步时钟持有者会保留原状。平台和网关也须报告相同本机考试配置摘要，避免健康旧进程掩盖新配置未加载。

正式 Run 要求原生世界中没有既有车辆、行人或传感器。即使这些 Actor 来自传统工作站，考试运行时也不会借用它们、创建第二辆测试车或自动销毁。先通过拥有该会话的明确释放流程清理并确认空闲，再启动考试；不能只切换页面便认为已释放世界。

NullRHI 可用于不需要渲染的原生考试和控制协议验证，但不提供 RGB 相机证据。需要相机输入的任务须使用可渲染的引擎并实际收到对应帧；服务就绪不能替代相机、算法质量或物理 HIL 验收。

启动后在考试页登记真实对象版本、执行体检、选择不可变场景、填写阈值并冻结任务，然后显式启动。固定协议体检保留 fixture 标识；完成 Run 后仍需核对评价、归档、原生控制回读和清理结果。启动器不将 `Ready`、服务健康或 `completed` 解释为生产验收通过。
