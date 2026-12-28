# Windows 本机 AI 考试一键启动

从仓库根目录双击 `start_all.bat`，或在 PowerShell 执行：

```powershell
.\start_all.bat --carla-version 1.0
```

默认打开 [AI 考试](http://127.0.0.1:5173/ai-exam)。不指定版本时交互选择 CARLA 1.0 或 0.9.16；已运行的同版原生引擎可复用。启动器不创建考试任务、Run、主车、参与者或实时观察相机。正式 Run 的车辆和传感器由考试运行时在显式启动后创建，并按同一份冻结场景管理和清理。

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
| 云控服务 | 18102 | `modules/cloud_control/services/cloud-control-service/main.py` |
| 考试归档服务 | 18106 | `modules/data_storage/services/archive-service/main.py` |
| HIL 网关 | 18107 | `modules/hil_gateway/services/hil-gateway/main.py` |

四个考试依赖保持独立进程，通过 `modules/processes.json` 定位自己的模块工程，仅监听本机回环地址并使用 mTLS。启动器没有将服务实现合并回平台。摄入、通用回放和复制作业不是本机 AI 考试的必要依赖，不由这个入口启动；考试证据通过独立归档服务读取。

HIL API 就绪只表示网关可用。没有登记并通过实际供电、心跳、信号回读、急停和联锁体检的设备，物理 HIL 运行仍会阻塞。云控服务不会因启动就建立四车 Run；算法服务不会自动登记或选用参考算法。

## 首次准备和配置

需要 Windows、Python 3.12、Node.js/npm、对应版本 CARLA 完整安装包，以及可用 OpenSSL（PATH 或 Git for Windows 安装位置）。默认 Redis 容器需要 Docker Desktop；已有 Redis 可通过 `AW_HIL_AUTH_REDIS_URL` 配置。首次启动会按各工程的原固定依赖准备独立环境，缺依赖时可能下载安装；之后检查实际导入和版本，一致时不重复安装。

本机运行目录为 `%LOCALAPPDATA%\AI-STAR\runtime`：

- `exam-services/venvs/{algorithm,archive,cloud,hil}`：四个独立 Python 环境。
- `exam-services/security`：本机 CA、各服务/客户端证书、独立令牌及完整性清单。私钥和令牌保留在当前 Windows 用户受保护 ACL 下，不复制进仓库或浏览器。
- `exam-services` 中的准备、依赖和进程记录：保存源码、依赖、凭据摘要与实际进程身份，用于核对重复启动。
- `logs`：`exam-algorithm.log`、`exam-archive.log`、`exam-cloud.log`、`exam-hil.log` 及网关、平台、前端、编辑器日志。

启动器生成并注入平台、仿真、算法各自需要的端点和凭据文件路径，无需手工拼装本机考试服务 `.env`。工程内 `config/service.env.example` 是独立部署参考，不会自动读取。用户登录仍使用已有平台身份及 Redis 会话；服务间 mTLS 凭据不是登录密码。已有本机身份的配置与领取见 [LOCAL_IDENTITY.md](LOCAL_IDENTITY.md)。

证书、令牌、源码或依赖发生变化，或端口被未登记进程占用时，启动器拒绝把旧实例当作当前配置复用，不自动结束未知进程或轮换凭据。维护者须先核对无活动 Run 和在途写入，再对对应进程安排重载。凭据损坏、即将过期或 ACL 异常不会自动覆盖。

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
