# AW-HIL 自动驾驶人工智能在环测试平台

当前正在按六中心分阶段重构菜单、页面和公共能力。阶段一交付与未闭环项见[场景与资产重构报告](docs/verification/six-center-stage1/report.md)；旧路由和说明中的历史工作站布局不能代替本轮验收。运行进程与存储隔离继续保留，`productionAccepted=false`。

场景目录 404 已恢复，准备入口现可核对场景原件、检查精确版本资格并带入考试；真实页面与回归证据见[场景准备流程报告](docs/verification/scene-preparation-flow/report.md)。CARLA 原生地图的三维道路和车辆模型预览仍有缺口，不能将目录恢复视为完整可视化制作已验收。

仓库保留当前源码，移除旧根前端构建和已退役组件/测试转发。前端从 `apps/sim-workstation/src` 与 `public` 构建，Git 不保存 `dist` 发布副本；首次使用预览或systemd前先执行 `npm ci`、`npm run build`。独立制品必须从本次隔离构建生成。清理范围与未完成项见[源码清理报告](docs/verification/source-cleanup/report.md)。

## 分机部署入口

[功能模块与九个服务工程](modules/README.md) · [四台设备的通信与安装说明](deploy/cluster/README.md) · [独立制品清单](docs/verification/cluster-service-projects/packages.json)

S1 分别发布管理 API、仿真网关、场景编辑器和工作站静态站点。I1 独立发布算法和云控，YOLOX 模型与推理进程随算法包交付。C1 独立发布摄入、回放、复制作业。L1 单独发布归档。每个服务只安装自己的制品。完整服务工程位于所属 `modules/<功能>/services/<service>/`，平台和仿真持久数据也归各自服务；原根 `services/` 已移除。仿真测试和工具位于 `modules/simulation/services/simulation-service/{tests,tools}`。


> 当前依据为根目录 `PRODUCT_SPEC.md`、原始招标需求及技术评分设计。按 CARLA、引擎网关、平台服务、算法插件分阶段交付。
> 当前工作站入口为 `/`，运行控制为 `/?panel=control`；已删除旧工作站页面。独立场景制作仍通过 `/scenario-editor` 进入。
> **工作站只访问平台。平台转发实时请求并管理 Run。引擎离线时显示未连接。**

浏览器访问 Vue 工作站（开发默认 5173）。平台（默认 8000）负责场景和算法版本、任务编排、权限、测评、数据和工作站实时桥接。单车及四车共用仿真运行时（默认 8001），由其管理 CARLA 世界、传感器、时钟和车辆控制。单个世界只允许一个写入者。见[部署与历史回填](docs/run-deployment-migration.md)及[隔离四车流程](docs/cloud-fleet-deployment.md)。

新建任务使用 CARLA 网关。Windows 启动器启用网关 Run 与同步步进。实际每次运行仍需绑定场景和算法版本并通过来源核验。

## Vue 多页面主平台

- [仿真工作台](http://127.0.0.1:5173/) 是当前工作站，菜单按六中心组织，账户、搜索与主题在左下公共浮层。Windows 一键启动默认打开 `/ai-exam`；工作站用 `--workstation`。
- [场景与资产中心](http://127.0.0.1:5173/scene-assets) 统一筛选场景、车辆、传感器和环境档案；在详情管理元数据、资源版本和导入导出。项目与计划归编排运行，云控独立列出，报告与证据归测评闭环。按 / 搜索任务、场景和模型，按 ? 打开快捷键清单。
- 当前 `/` 复用实时驾驶图、检测和点云组件。旧场景/资源整页及独立工作站页壳已删除；[删除与替代清单](docs/verification/six-center-stage1/page-removal.md)列出边界与未验收项。
- 在 `/?panel=control` 发起显式手动控制或自动驾驶操作，平台先校验写权限。进入或刷新页面只订阅当前会话，不自动连接、切图、生成车辆或启动 Run。
- 场景草稿编辑使用 `/scenario-editor`。已保存的原生场景可在 CARLA 工作站绑定 Run。
- 原始招标条款与软件/硬件/交付边界：`/requirements`；来源和实施分解见 `docs/tender/2026-12-03/`。
- 本地身份头仅适用于可信环境。隔离四车支持云控注入与指令捕获，仍需在目标环境验收。ROS/TCP/UDP 真实算法执行、完整行业标准交换及硬件性能按各自证据核验。
- 正式前端配置为 [vite.platform.config.ts](apps/sim-workstation/vite.platform.config.ts)。开发和预览都通过 `VITE_BACKEND_URL` 将 `/api/*`、`/engine-api/*`、`/engine-ws` 发往平台。仅在平台设置 `AW_HIL_CARLA_GATEWAY_URL`。服务凭据不得进入前端。

## 快速开始（本地运行）

Windows 请双击仓库根目录的 `start_all.bat`。参数、先停八个旧应用服务、退出与端口释放判断、依赖准备、进程启动和就绪检查均直接在根 BAT 编排；普通同版本启动保留 CARLA 与 Redis。`--check`、`--help`和`carla-only`不停止应用服务。旧 `deploy/windows/start_all.py` 和 `restart_services.ps1` 已删除，不再提供这两种总入口。本轮实测及边界见[根 BAT 迁移报告](docs/verification/bat-startup-20261228/report.md)，不借用旧实现的启动报告。下方手工命令供单服务开发使用。

相机检测默认`YOLOX-S/640`、CPU4线程（`AISTAR_CAMERA_MODEL=yolox_s`、`AISTAR_CAMERA_INTRA_THREADS=4`）；可显式选`yolox_nano`基线，缺模型/校验失败不会静默回退。官方权重下载：`.venv312\Scripts\python.exe modules\algorithm_center\services\algorithm-service\tools\perception\download_model.py --model yolox_s`。此前用户授权重启后已真实观察到S640检出车前行人；本轮维护停止后的恢复状态需重新核对，不能把历史在线结果当作当前已运行。

模型对照、实测耗时和运行边界见`docs/verification/model-upgrade-2026-12-04/repair-report.md`。微调尚缺审核数据/训练权重/训练环境；离线数据门禁及模板在`modules/algorithm_center/services/algorithm-service/domain/perception/training/`，不使用检测预测冒充训练真值。

前置：Python 3.12、Node 24 / npm 10。本仓库已在 `~/workspace/aw-hil/.venv` 建好 Python 虚拟环境（含 fastapi 0.165.0、uvicorn、websockets）。

```bash
# 1) 后端 — 端口 8000
cd modules/platform/services/platform-api
./run.sh
# 或：../../../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2) 保持与 CARLA 版本一致的仿真运行时可用
# 3) 在仓库根目录另开终端，开发服务器 5173 仅代理到平台 8000
cd apps/sim-workstation
npm install        # 首次
npm run dev        # 工作站 http://localhost:5173/；运行控制 /?panel=control

# 或使用已构建产物（端口 4173）
npm run build
npm run preview -- --port 4173 --host
# 打开 http://localhost:4173/；运行控制 /?panel=control
```

## 一键启动（Windows）

```bat
start_all.bat
start_all.bat --check
start_all.bat --workstation
start_all.bat --rebuild-scene-editor
start_all.bat carla-only
```

双击或指定 `carla` 的目标是检查并启动完整本机考试链路：Redis（6379）、CARLA（2000）、仿真网关（8001）、平台（8000）、前端（5173）、场景编辑器（8010），以及独立算法（18101）、云控（18102）、归档（18106）和HIL网关（18107）。默认打开 `/ai-exam`，保持世界待命，不恢复主车、不创建实时观察相机、不创建Run。四个考试依赖各自使用独立环境和回环mTLS；已准备的依赖/配置继续核对，应用进程按每次先停后启执行。HIL API可用不代表真实硬件已体检。

实时相机工作站使用 `start_all.bat --workstation`；`--restore-ego` 也会选择传统工作站与原车型恢复流程。正式考试要求世界没有既有车辆、行人和传感器，已有Actor保留并提示先显式释放，不自动销毁。NullRHI不提供RGB相机证据。详细入口、依赖准备、凭据/日志位置、进程冲突处理和世界门禁见[Windows本机AI考试启动说明](deploy/windows/EXAM_STARTUP.md)。

Redis 默认由 `deploy/docker-compose.yml` 中的 `auth-redis` 容器提供，需要 Docker Desktop 正在运行；已有 Redis 可设 `AW_HIL_AUTH_REDIS_URL` 复用。Redis失败时不退化为内存登录。场景编辑器仍用自己的虚拟环境和进程；依赖缺失时按锁文件安装，前端缺失或输入变化时校验、类型检查和构建，源码未变时可跳过重建。八个应用端口的旧服务按用户授权停止，不因旧配置或进程记录不同要求手工处理；只处理已捕获 PID/创建时间对应的进程，不按 Python/Node 名称全杀，不追杀竞争中的新监听者。清理未确认必须留痕并保持新正式 Run 门禁。

根 BAT 可以内联 PowerShell 完成单个 Windows 进程操作，也可以调用 Python 准备配置/凭据/依赖、执行一次业务请求或只读探测；这些 helper 不再承担整套启动编排，实际应用/引擎启动命令直接位于 BAT。当前规范为 [PRODUCT_SPEC.md §78.50](PRODUCT_SPEC.md)，新入口的两轮现场启停、健康检查和历史数据保护仍待本轮验收。

`--check` 只显示就绪情况和占用进程，不安装或构建。`--rebuild-scene-editor` 强制重建场景前端；构建前备份旧 `web/dist` 到本机运行目录，失败保留错误与回退制品。构建完成后已打开的场景页面按 `Ctrl+F5` 刷新。该选项不能与 `--check` 或 `carla-only` 合用。`--no-browser` 跳过打开浏览器。`carla-only` 仅启动或复用引擎。

主平台登录状态存 Redis，15 天固定有效期。登录接口返回 `token`，前端只将 token 保存在当前标签页 `sessionStorage`，业务 HTTP 请求统一发送 `Authorization: Bearer <token>`，不使用 Cookie 认证。验证接口 `POST /api/v1/auth/verify` 仅接收 `{token}`；业务接口没有有效 token 返回401，前端清除 token 并跳 `/login`。登录复用既有用户编号与管理员签发的运行凭据，不新建密码账号，原始凭据不进入浏览器存储。主平台到 `http://127.0.0.1:8010/compose` 通过限时、单次 SSO code 换取目标模块 token。单独构建前端不等于重启服务；执行普通 `start_all.bat` 则按八应用服务先停后启流程加载当前源码，并记录无法确认的清理结果。

### 画质档位（可配置）

引擎渲染画质不再写死在代码里，档位表在 `modules/simulation/services/simulation-service/shared/config.py` 的 `RENDER_PROFILES`，三个启动入口（一键启动器、执行网关、后端自带启动）共用同一份参数。

```bat
:: 启动时选档位，覆盖环境变量；改档位会重启引擎
start_all.bat --render medium
start_all.bat carla --render low

:: 等价的常驻环境变量写法
set CARLA_RENDER_PROFILE=medium
start_all.bat

:: 只想改其中一项，不必新增档位
set CARLA_RENDER_PROFILE=epic
set CARLA_RENDER_RES=1600x900
set CARLA_QUALITY_LEVEL=high
set CARLA_RENDER_FPS=25
```

| 档位 | UE 画质级别 | 离屏窗口 | 引擎帧率 | 适用 |
| --- | --- | --- | --- | --- |
| `low` | Low | 640x360 | 30 | 无独显或只跑逻辑，不追求光影 |
| `medium`（默认） | Medium | 960x540 | 30 | 10GB 显存可稳定跑满 5 路传感器 + 720p 推流 |
| `high` | High | 1280x720 | 30 | 兼顾画质与开销 |
| `epic` | Epic | 1280x720 | 30 | 光影/反射完整，需 16GB 以上显存 |
| `cinematic` | Cinematic | 1280x720 | 30 | 最慢，仅用于出图/录像 |

默认取 `medium` 是本机实测结论（RTX 3080 10GB）：用 `epic` 时空载显存就占 9478/10240 MiB、只剩 576 MiB，一旦连上世界并创建传感器就触发 D3D12 `Out of video memory`（`%LOCALAPPDATA%\CarlaUnreal\Saved\Crashes` 有 OutOfMemory 转储，另一份是 32GB 内存耗尽的 access violation）；`medium` 满载（5 路传感器 + balanced 推流）稳定在 7.0–8.9 GB，引擎工作集约 6 GB。显存更充裕的机器用 `--render epic` 或 `CARLA_RENDER_PROFILE=epic` 切回，命令行的画质级别与离屏分辨率会按档位重新生成。

档位只影响引擎的光影、反射、阴影采样质量（UE5 的 Lumen、Virtual Shadow Maps、Nanite），**不改变传感器出图分辨率**；相机清晰度由工作站里的“视频流质量”单独决定（`fast`/`balanced`/`sharp`/`ultra`/`2k`，可热切换，只重建相机）。两者共同决定显存占用：Epic + 2K 会在 10GB 卡上爆显存，`medium` + `balanced` 是本机可用组合。

引擎已运行时改档位不会热生效，需要 `start_all.bat --render ...` 重启引擎；工作站左侧“CARLA启动与连接”面板和 `/api/runtime/status` 的 `render` 字段会显示当前实际档位（只读）。合法值之外的取值会直接报错退出，不会静默回落到别的档位。

引擎崩溃的取证位置：`%LOCALAPPDATA%\CarlaUnreal\Saved\Crashes\<UECC-*>\CrashContext.runtime-xml`。里面的 `ErrorMessage` / `CrashType` / `MemoryStats.AvailablePhysical` 能区分显存不足、内存不足和访问违例。注意该构建不写 `carla.log`，引擎启动参数里的 `-log` 在 shipping 包里不产生 stdout 或日志文件，所以“停了却没有日志”属于正常现象，要看的是上面的崩溃转储。`-log` 因此默认不传：它在 shipping 包上唯一可见的效果是引擎自己开辟一个空白的控制台窗口（标题是 exe 路径，内容全黑），关掉那个窗口会向引擎发 `CTRL_CLOSE_EVENT` 直接结束进程。需要复现该行为时用 `CARLA_ENGINE_LOG=1` 手动打开。

本地需要 Windows 11、Python 3.12 和 Node.js。启动时会交互选择 CARLA 版本：输入 `1` 用 1.0（UE 5.8），输入 `2` 用 0.9.16，直接回车默认 1.0；选择界面会标明本机是否找到对应安装包，所选版本缺失时中文报错并提示设置路径。跳过选择可用命令行 `start_all.bat --carla-version 1.0` / `start_all.bat --carla-version 0.9.16`（也接受 `1` / `2`），或环境变量 `set CARLA_VERSION=0.9.16`。选择成功后记住该版本；与正在运行的引擎版本不同时，经空闲核验后安全切换。`--check` 不弹选择。

启动器在本地固定磁盘的 `CARLA`、`tool`、`tools` 及盘符根目录下查找解压后的安装包，例如 `D:\CARLA\CARLA_0.9.16` 和 `D:\CARLA\Carla-1.0-Win64-Shipping`。自定义位置可设置 `CARLA_ROOT_0_9`、`CARLA_ROOT_1_0`，单个自定义包也可使用 `CARLA_ROOT`。每个版本的网关客户端从该安装包的 `PythonAPI/carla/dist` 安装到自己的 Python 环境中。每项服务的日志位于 `%LOCALAPPDATA%\AI-STAR\runtime\logs`。启动器在本地运行目录维护服务间凭证和会话恢复清单，可恢复已记录的世界、自车和传感器。遇到身份无法确认的端口占用，控制台会显示占用进程和失败项。

## Docker 运行（2026-11-28 新增）

```bash
# 从仓库根目录
docker compose -f deploy/docker-compose.yml up --build
# 打开 http://localhost:4173/；运行控制 /?panel=control（后端 :8000）
```

Compose 前端通过 `VITE_BACKEND_URL=http://platform-api:8000` 访问平台。平台通过 `AW_HIL_CARLA_GATEWAY_URL` 连接容器可达的运行时，默认 `http://host.docker.internal:8001`。容器里的回环地址指向容器本身。四车要求本机回环隔离部署。Compose 完整链路仍需目标环境验证。

## 打开工作站

- 开发：`http://localhost:5173/`
- 预览构建：`http://localhost:4173/`
- 打开后仅GET现有状态并订阅WebSocket，不重建世界、车辆、相机或其它传感器。
- 左侧真实驾驶图与同帧检测，右侧真实点云及真值辅助，底部六卡可折叠；详细点云设置、俯视/复位/相机标定入口可用。
- 右屏两类叠加不是同一数据源：点云来自 `/engine-api/lidar` 的实测回波；红/绿/黄轮廓是 `/engine-api/status` 的世界真值 actor（`vehicle.*`/`walker.*`/`traffic.*`，按自车 95 m 裁剪），**地图关卡自带的静态车辆/摆件不是 actor，不会有轮廓**。要看车辆轮廓，需由场景编辑器或 TrafficManager 生成 `vehicle.*` actor。
- 轮廓的两种画法都不是「感知结果」：点云里同一水平网格内高度跨度过 `CONTOUR_SPAN`（竖直面）的回波会被判为轮廓点，用更大更亮的点绘制（车辆、行人、路缘、护栏、灯杆、墙面）；actor 则沿真实包围盒棱边撒高亮点阵（`truth-outline-dots` / `truth-outline-corners`），点径按**屏幕像素**给（车辆 5.0、行人 3.6，`sizeAttenuation: false`），40 m 外仍然是清晰的描边而不是看不见的亚像素点。**本机实测这套引擎的 LiDAR 回波不含动态 actor**：把一辆车放到 14 m 外的合法车道，整圈 16000 点里该车周围 6.1 m 一个点都没有，所以车辆与行人的轮廓只能来自 Actor 真值包围盒，不能声称是雷达扫到的。

- CARLA 1.0 按世界 tick 分片投递雷达（本机约 20~35 片/圈），后端先按测量时间戳归窗、再用 36×10° 方位覆盖位图确认**整圈真的扫完**才发布（覆盖不足就继续累积，最多多等一个窗口）：一次请求返回一条完整 360° 扫描，默认按片配额抽样到 16000 点（`LIDAR_WIRE_POINTS`，约 390 KB，每圈点数稳定在 15998~16000），`raw_count` 仍是真实回波总数。`/engine-api/lidar` 的 `metadata.sweep` 给出 `{complete, slices, covered_bins, bins, windows, span_s}`；前端只在 `complete=true` 时用「整圈替换」语义（不再把 2~3 圈近似重复的点叠起来，那正是之前闪烁的来源）。解码 p95 超过分片间隔时 CARLA 会丢片，这是覆盖不足的根因。
- 点击“车辆运行控制”可在工作站内绑定场景、选择算法并启动 Run。

## CARLA 工作站与功能基准（R02d 历史记录）

CARLA控制现在由[工作站运行控制](http://127.0.0.1:5173/?panel=control)承接，提供引擎连接、车辆控制及统一Run/有界PID功能基准。以下为R02d历史记录，不代表本轮页面验收。所有操作显式触发；PID使用道路/Actor真值，非被测AI。

8001已实际恢复原CARLA世界与S640；新原生场景捕获/70项准备在现场只读通过。8000启动及8001加载后续R02d代码的重载被工具审批拒绝，当前健康8001仍为首次恢复的观察版本，正式闭环未完成加载。具体命令见[恢复说明](docs/technical-design/2026-12-04/manual-recovery.md)，实现与证据见[R02d报告](docs/technical-design/2026-12-04/r02d-report.md)。不能把隔离PID闭环当现场执行、外部AI、20Hz或实物HIL验收。

## 技术设计重构 R02c（历史切片，2026-12-04）

业务8000与CARLA网关8001继续隔离，Vue5173为统一入口。代码已接入共享世界写入门禁、不可变Run绑定、显式初始化/启动/暂停/单步/停止/释放及未知响应只读对账；真实目标不走Demo计时、录制或测评。

执行默认关闭。本轮只做代码和进程内验证，8000/8001尚未恢复监听；此前自动审批拒绝新版后台启动（仅返回`blocked by policy`），未重试。手动恢复见[恢复说明](docs/technical-design/2026-12-04/manual-recovery.md)。

**真实场景准备尚未通过。** 当前Town10HD_Opt及部分原生动力学、环境、噪声/传感器字段尚无完整映射，准备阶段会明确拒绝；隔离profile正例不代表现有场景已可执行。外部算法闭环、20Hz性能、原始归档和实物HIL仍未完成。接口、部署开关及限制见[R02c协议](docs/technical-design/2026-12-04/r02c-interface.md)和[阶段报告](docs/technical-design/2026-12-04/r02c-report.md)。

## 验证方法

```bash
# 后端冒烟
curl -s http://localhost:8000/health
curl -s http://localhost:8000/api/v1/engine/status
curl -s http://localhost:8000/api/v1/engine/gateway
curl -s http://localhost:8000/api/v1/precision/report
```

实时工作站通过平台 `/engine-ws` 订阅运行时状态。正式 Run 可从工作站车辆运行面板选择已绑定的原生场景和算法，再执行预检、启动和停止。

完整验证记录见 `docs/progress.md`。

## 目录结构

服务工程全部归入所属功能模块，进程清单见 [modules/processes.json](modules/processes.json)。

```text
modules/
  platform/services/platform-api/
  simulation/services/simulation-service/
  algorithm_center/services/algorithm-service/
  cloud_control/services/cloud-control-service/
  data_storage/services/{ingestion-service,replay-service,replication-service,archive-service}/
  scene-editor/services/scene-editor-service/
apps/sim-workstation/   # 本轮保持原独立站点
cluster_runtime/       # 显式版本/摘要锁定的公共协议
```

## 当前验收边界

- CARLA 1.0 已完成部分原生场景、传感器、算法、控制和回放短程实测。
- 原生传感器标定、持续 20 Hz、OpenSCENARIO 完整执行和物理域控 HIL 仍按技术条款验收。
- 旧演示执行已经退役。历史记录保留其原始来源和归档内容。

[整体验收报告](docs/verification/production-acceptance-2026-12-10.md)
