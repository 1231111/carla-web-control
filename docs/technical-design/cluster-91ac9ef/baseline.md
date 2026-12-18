# 现状与证据底稿

[设计总览](README.md) · [机器可读核验记录](baseline.json) · [契约](contracts.md) · [迁移与验收](migration.md)

## 1　基线与取证范围

2026-12-18，设计文件写入前。远程 `git ls-remote --exit-code origin refs/heads/master`、本地 `git rev-parse HEAD` 和 `git rev-parse origin/master` 均为 **91ac9eff76fa04d70524cb4a0fcd11f083a81918**。本地分支 master，`git rev-list --left-right --count HEAD...origin/master` 为 0 / 0，`git status --porcelain=v1 -uall`、`git diff --stat origin/master` 均为空。无需合并、重置或拉取。复核时按此提交读取，例如 `git show 91ac9ef:backend/main.py`。AGENTS.md §9 为 P00 历史状态，当前基线有 Git。

依据 `PRODUCT_SPEC.md:1-36,711-727,829-835,887-955`，旧 `docs/PRODUCT_SPEC.md:1-6` 仅参考。对照 `docs/progress.md:1764-1800`、`docs/assumptions.md:411-420` 和 `docs/requirements-matrix.md` 末尾 §76–78.5。现场两批结果以专项取证文件为准。没有启停服务、导入应用、连接 CARLA 或下发操作。

下表为 **该提交源码配置**。路径缩写仅在底稿与后续文档使用，行号均从 1 开始。P 表示 `services/platform-api/app/`，R 表示 `backend/application/runtime/`，C 表示 `services/cloud-control-service/aw_cloud_control/`，V 表示 `apps/sim-workstation/`。机器记录中 gitBlobs 为选定文件的 Git 对象 ID，literalRoutes 每项为文件、行、方法、局部路径、函数。它记录静态装饰器，包含旧入口，挂载前缀及动态 post 注册需结合下表。没有把它当作运行中 OpenAPI 或全部可访问路由。

## 2　进程、端口和访问关系

| 进程或入口 | 现有绑定与调用方向 | 证据 |
|---|---|---|
| Windows 启动器 | BAT 选 Python → 编排引擎、网关、管理、Vite，探测所有者和健康状态后复用。自身无常驻服务口 | `start_all.bat:3-24`、`deploy/windows/start_all.py:101-109,128-140,348-425,496-543` |
| CARLA Unreal + SDK | 默认本机 TCP 2000 RPC。Compose 映射 2000–2002，隔离脚本分别指定 RPC、streaming、secondary。不能据此断言所有 Windows 版本同时监听三个口 | `backend/bootstrap.py:99-106,2648-2650`、`backend/shared/config.py:207-208,271-282`、`deploy/carla/docker-compose.carla.yml:18-40`、`backend/scripts/dynamics_native.py:80-81` |
| Traffic Manager | 由运行时请求，默认从 TCP 8100 起试 20 个端口，排除 8000/8001。CARLA 习惯默认 TM 8000 与平台冲突 | `backend/shared/config.py:271-274`、`backend/infrastructure/carla/traffic_manager_adapter.py:45-74`、`backend/test_traffic_manager_ports.py:21-30,66-78` |
| 仿真网关 | Python Uvicorn main:app，127.0.0.1 TCP 8001，REST 与 /ws 共口。RuntimeHost 在环回按 RPC 同号绑定 UDP 作本机互斥，不跨主机 | `backend/main.py:3-11`、`backend/fleet_gateway.py:90-130`、`backend/interfaces/websocket/realtime_gateway.py:245-273` |
| 四车模式 | 同网关、同门禁，显式隔离 RPC 24000–47996。旧 CLI 按 AW_HIL_FLEET_PORT 启动同一入口，排除 2000/8000/8001/5173，仍需检查其余冲突 | `backend/fleet_gateway.py:23-78,90-128,141-153`、`P/fleet_runs.py:52-74,309-351` |
| 管理 API | Windows 127.0.0.1 TCP 8000 → 8001，运行密钥由部署提供。run.sh 和 Docker 绑定 0.0.0.0:8000，不能原样暴露到集群 | `deploy/windows/platform_services.py:14-30`、`services/platform-api/run.sh:5`、`services/platform-api/Dockerfile:15-18`、`P/main.py:167-188` |
| Vue 管理、工作站与编辑路由 | Vite 开发 5173，预览 4173。正式选用 vite.platform.config.ts，/api、/engine-api、/engine-ws 同源仅指向管理端，拒绝 8001。/scenario-editor 与工作站仍共构建，/sim-workstation 当前重定向到 / 并保留查询及哈希 | `deploy/windows/platform_services.py:33-39`、`V/package.json:1`、`V/vite.platform.config.ts:19-64`、`V/src/router.ts:17-20,28-31,60-72`、`V/src/api.ts:519-607` |
| 旁路配置 | 显式选用备用 Vite 配置时同占 5173/4173，/engine-* 可直达 8001。旧 React 5174/4174 可代理 8001，本地流还可直连。均排除在目标生产发布之外 | `V/vite.config.js:1-3`、`V/vite.config.ts:14-32`、`frontend/package.json:1-7`、`frontend/vite.config.js:4-18`、`frontend/src/main.jsx:38-49` |
| 进程算法、WASM 与外部 REST | Python 子进程经标准流，WASM 启 Node，均无固定服务监听。9000 为外部制动允许源及旧推理示例，不证明存在监听进程。原生传感器端点单独配置 | `R/algorithm_process.py:85-151`、`R/wasm_brake_plugin.py:70-100`、`R/brake_service_client.py:52-74`、`backend/bootstrap.py:224,291,360`、`R/sensor_algorithm.py:63-91,264-282` |
| 独立可选云控 | Python 单 worker，127.0.0.1 TCP 18085 默认，AW_CLOUD_PORT 可改。客户端限制直连回环，云端仅对隔离注入额外检查直连来源与专用凭证，其他操作校验管理员 Bearer | `C/__main__.py:9-11`、`C/api.py:44-51,78-112`、`R/cloud_fleet_client.py:30-48` |
| 其他部署方式 | 基本 Compose 仅管理与预览，网关为外部地址。systemd 服务同样不能代表多机栈已经部署 | `deploy/docker-compose.yml:1-50`、`deploy/systemd/README.md:8-18` |
| 测试避让 | 8123–8149 中多个测试口、8159、5175、5196、15173、18080，以及隔离引擎动态块。不得拿测试监听作生产发现 | `services/platform-api/test_data_center.py:17-34`、`backend/scripts/verify_stability_isolation.py:25-26,184`、`V/scripts/verify-lidar-binary.cjs:52`、`V/src/modules/live-engine/renderer/verify-renderer.cjs:19,46`、`V/scripts/verify-tender-platform.cjs:83-103`、`backend/scripts/verify_hil_series.py:224-233` |

2026-12-18 15:11:11 +08:00 用 Get-NetTCPConnection -State Listen 和 Get-NetUDPEndpoint 采样，baseline.json 的 portsChecked 清单当时均未见监听或绑定。动态块未逐端口实测。目标新增 18101–18110 在本轮应用、部署脚本的端口引用检索中无固定监听命中。443 已有 HTTPS 目标地址语义。采样不预留端口，部署仍须核对所有网络命名空间、系统保留范围、PID、协议与证书。没有已部署的独立归档、回放、编辑网关或 ECU 固定监听证据。

## 3　耦合与状态归属

| 当前所有者与事实 | 共享关系与拆分风险 | 证据 |
|---|---|---|
| Vue Pinia、标签页 | 场景列表、仿真实时视图、建车待查 ID 和数据中心列表在浏览器。失去标签页不能使服务丢失写凭证、再建一次车 | `V/src/modules/scenarios/stores/scenarios.ts:19-35`、`V/src/modules/simulation/stores/simulation.ts:27-50`、`V/src/modules/live-engine/stores/liveEngine.ts:7-15,77`、`V/src/modules/live-engine/services/liveEngine.ts:19-64`、`V/src/modules/data-center/stores/dataCenter.ts:62-84,104-129` |
| 管理 8000 主数据 | 场景及版本走 JsonFileScenarioStorage。项目、资源、算法、计划、任务、用户和审计由内存集合与 JSON 文件支撑。指标、规则、评估另有文件与字典。不能多进程各自加载后写回 | `P/main.py:367-389,590-647,659-732,3370-3384,3787-3840,4771-4786`、`P/management_store.py:1-40`、`P/evaluation_store.py:21-31` |
| 旧网关数据 | 旧任务、场景、用户及 AI 配置写入 platform_state.json，另有旧 /api/task、/api/scenario 等。主桥白名单没有给这些旧写入口授权。封存为只读历史，不并为第二套主库 | `backend/interfaces/http/platform_controller.py:80-101`、`backend/bootstrap.py:127-135,1553-1587,1949-1956,2010-2040`、`P/workstation_bridge.py:22-39` |
| 管理 8000 运行协调 | EngineManager 单例持有当前记录、忙标记、保活、后台循环、归档句柄。run_history 仅内存。gatewayExecution 保存租约、未决与最后回执，重启读检查点。管理端发逐步请求，原生 tick 在网关 | `P/main.py:108-121,368,1821-1838,1894-1919,2184-2265,2511-2568,2629-2748,3011-3018`、`P/gateway_execution.py:140-145,397-431,500-536,660-707`、`P/gateway_recovery.py:71-105` |
| 网关 8001 世界 | CarlaState 持有世界、Actor、相机、传感器、锁、操作队列。旧操作队列未显式设上限，与原始归档队列分开。会话、MutationGate、RuntimeHost 和原生 provider 共用写入边界 | `backend/bootstrap.py:298-446,1727-1777,1886-1924,2068-2158`、`R/execution_kernel.py:238-299,364-412,503-522` |
| 网关 8001 命令与恢复 | 请求和命令指纹表有界，进程内保存。所有者文件用于重启隔离，不能视为完整跨机账本。原续租 ID 在锁内核对后才可受限停止 | `R/execution_service.py:35-104,140-243,293-397`、`backend/interfaces/http/engine_execution_controller.py:34-47,108-164`、`P/gateway_execution.py:702-780` |
| 本机依赖 | CARLA 版本切换依赖 Windows 本机及 8001。OpenDRIVE 写入、连续连接复用、四车访问均有各自来源限制。桥有来源、路由、响应和 WS 界限。远程部署须保留安全约束 | `P/carla_versions.py:28-46,73-101`、`P/engine_gateway.py:232-245,550-578`、`P/fleet_runs.py:52-74`、`P/workstation_bridge.py:90-144,241-313` |
| 算法装载与试跑 | 管理进程按本地包目录解析并直接启动试跑。算法库提供单槽 FIFO 和进程控制器，辅助函数可无限等待槽。不能据此宣称正式在线路径已具多槽调度或五类算法能力 | `P/algorithm_process_contract.py:27-44,65-122`、`P/main.py:1198-1215,4595-4608`、`R/algorithm_process.py:85-165,191-229,248-279` |
| 算法输入与控制 | 同一回调分投 live 和 raw。实时收集、注入、REST、控制校验和制动策略位于仿真侧。检测、视频编码和近距采集另有子进程，不能当成被测 AI 槽 | `backend/bootstrap.py:1011-1041`、`R/sensor_algorithm.py:131-204,220-241,411-475`、`R/pid_baseline.py:188-208`、`backend/infrastructure/perception/camera_detector.py:299`、`backend/infrastructure/video/live_encoder.py:364`、`backend/infrastructure/carla/proximity_sensor.py:480` |
| 四车及云控 | 平台保留任务绑定、watcher、锁与 fleet-runs JSON。网关执行、持有车辆密钥、留帧并签封。云控保留分组、待 ACK、超时、审计链。平台按终态回执复算 | `P/fleet_runs.py:32-44,109-118,154-184,229-259,273-306`、`R/fleet_runtime.py:124-165,175-259,276-296`、`R/cloud_fleet.py:368-428`、`R/cloud_fleet_client.py:80-104`、`C/service.py:71-118,121-216`、`C/protocol.py:98-130` |
| 身份 | 通用管理有 admin/operator/viewer 和缺头默认管理员路径，CORS 宽。已登记 Run 写链另校验用户、Bearer 摘要、归属与审计。不得把其保护推及全部读写 | `P/main.py:124-176,590,860-916`、`P/run_access.py:30-72,83-109` |
| HIL | 仅隔离信号映射、心跳和联锁，真实台架能力仍阻塞 | `R/hil_controller.py:21-37,100-135,142-193,215-239`、`P/capability_registry.py:87`、`PRODUCT_SPEC.md:915` |

## 4　两条写路径和终态读取

| 边界 | 当前行为与迁移约束 | 源码 |
|---|---|---|
| 8001 原始包 | AISTAR_RAW_SENSOR_ARCHIVE_DIR 或 DATA_DIR/raw-sensor-archives。camera、lidar、radar 按源异步写，单一发布者。每包 32 MiB、样本上限 3600、队列 96 MiB / 48 包、每 Run 1 GiB、磁盘预留 256 MiB、尾回调 0.25 s。待写和在写同计，首次故障锁存。类默认 finish 2 s，真实调用 0.75 s | `backend/bootstrap.py:127-132,1011-1041,1905-1923`、`R/raw_sensor_archive.py:22-29,126-174,218-265,287-312,333-414`、`R/carla_runtime_provider.py:39,189-223,840,878-901,956-965,987-997` |
| 包格式 | 旧包无压缩，四字节网络序头长 + JSON + 原始字节，摘要为原字节 SHA-256。临时文件同步后替换，按已确认帧发布。执行凭证保护内部索引与下载，现有响应头保持 | `R/raw_sensor_archive.py:54-74,430-437,459-538`、`backend/interfaces/http/engine_execution_controller.py:200-261` |
| 8000 遥测与控制回执 | `.carla-pending/<runId>` 持有冻结头、快照、逐步文件或显式实时 WAL。严格模式不得借截断继续成功。FrameWal 默认 32 未同步记录、8 条一批、0.1 s，同步计数与 accepted 分开。暂停排空，停止标记和链校验后回读发布，重启恢复前缀不续驾 | `P/carla_run_archive.py:282-365,393-461,463-551,724-794,902-982`、`P/carla_wal.py:1-24,78-165,195-260`、`P/main.py:2007-2045,2227-2310,2648-2747` |
| 回放与索引 | JsonFileReplayStore 以 Run 文件核验回放。RunRepository 使用本机 SQLite + 按内容寻址对象，维护帧、事件、度量及传感器索引。离线导入要求接触两目录，不能用作跨机契约 | `P/replay_store.py:82-197`、`P/main.py:914-919,4144-4198`、`P/run_repository.py:1-52,231-243,372-405,422-468`、`P/run_catalog.py:144-174`、`backend/scripts/index_run_sensors.py:1-30` |
| P18 数据中心 | 编目与血缘从跨域内存、回放加载器派生。归档动作只生成清单，导出单存 payload，清理只删策略范围的清单与导出。JSON 列表可警告后跳过损坏文件，迁移须显式列差异 | `P/main.py:761-848,5368-5413,5477-5517,5548-5589,5634-5689`、`P/data_center.py:91-226,292-337,573-603,865-930`、`P/data_center_store.py:35-45,66-105,122-158` |
| 评估与报告 | 目前查询可组合 live、history、replay，四车终态另由 receipt 复算。原生通用测评只有 failed / incomplete 出口。新读取必须固定封存证据版本，专项、通用、精度和生产验收分列 | `P/main.py:3028-3118,3188-3262,3881-3917`、`P/evaluation.py:1127-1137`、`P/emergency_stop.py:95-161,198-224`、`P/fleet_runs.py:229-259` |

## 5　禁止破坏的动力学链

| 环节 | 复查依据 |
|---|---|
| 正式任务、计划生成和直创 Run 校验绑定，完整冻结资源、蓝图、版本及摘要，历史和新动力学档案均须支持 | `P/main.py:4707-4756,4782-4812,2892-2981`、`P/dynamics_binding.py:48-110,154-196`、`P/simulation_snapshot.py:45-116,146-230` |
| 初始化核绑定、静止和原设置，候选从独立副本生成，检查 SDK 后写入，2–4 个准备帧中连续两次一致才确认。失败回滚需要证据 | `R/native_dynamics.py:439-559,579-618`、`R/carla_runtime_provider.py:540-728`、`R/emergency_stop.py:141-186` |
| 业务步先检查世界、传感器、控制和动力学漂移，唯一推进，核实 F+1、仿真时间、实测控制和原始包边界。过载保护当前只接制动专项 | `R/native_dynamics.py:620-632`、`R/carla_runtime_provider.py:189-223,820-908`、`R/emergency_stop.py:226-265,288-320` |
| 停车、交通清理、原参数恢复与连续读回、世界设置恢复、原始收尾、未知隔离。物理停止与控制权释放独立 | `R/native_dynamics.py:634-649`、`R/carla_runtime_provider.py:909-975,1016-1043`、`P/gateway_execution.py:660-707` |
| 初始化与停止回执校验、逐车报告、原样归档、重启复核。四车独立按车绑定及恢复 | `P/dynamics_evidence.py:13-118`、`P/gateway_execution.py:340-420`、`P/dynamics_binding.py:215-287`、`P/carla_run_archive.py:481-550,573-638`、`P/fleet_evidence.py:70-118,220-276`、`R/cloud_fleet.py:252-282,492-554` |

## 6　历史真机证据的独立只读复核

以 `docs/verification/stage1-99963e0/README.md:34-50,81-97` 记录的两份根清单摘要为锚。原始目录位于被测机 `D:\dynamics-real-machine-20261218-<批号>`。只读复核每个 files[] 的受限路径、唯一性、字节数和文件 SHA-256，再遍历 runtime/raw 各 Run，校验头长、包头等于清单行、原始载荷长度与 SHA-256、三路连续帧与文件集合。完整清单还须零 missing、零 dropped。逐 Run 摘要、G7 和检查时间见 [baseline.json](baseline.json)。未打包原数据或凭据。

| 候选与批号 | 根清单 SHA-256 | 本轮逐文件复核 | 实际发布与结论 |
|---|---|---|---|
| ada7893 · 102632 | `15997e662b943468cd4dc53e8d6fb7d182fb92fd7880ec1dae84ce290b27695c` | 12,870 / 12,870，8,587,919,973 B | 5 轮 G7，15 次制动，2,170 步，三路共 6,510 包已发布。历史报告记录同车 40、13 项和两质心轴、每轮 G6B、恢复与释放。通用测评 15 条 failed，结论保留 |
| 943349f · 114735，由 91ac9ef 留档 | `d54b81853d70756493e319a0fc5a9ddb94e571aea3a157983601ee35caa170f0` | 8,725 / 8,725，5,364,550,616 B | 前三轮 9 次、1,302 步、3,906 包已发布。第 4 轮首测 6bd38322-8ec8-4791-8197-6e2c6ebfada0 在第 69 步 F18039，48 包在途，raw_sensor_archive_overloaded，0.75 s 收尾超时。隐藏失败清单下 207 包字节可核，正式发布 **0**。已恢复并安全释放，第 5 轮未执行 |

两批合计 21,595 个清单文件核验一致。10,623 个包中 10,416 个已发布，207 个隔离。合计只表示读取工作量，严禁拼成一轮验收。没有重做历史物理实验、压缩测试、故障注入或回退演练。专项证据不能证明实物 ECU、实车精度、持续吞吐或集群可用性。历史 3005 项离线回归记录位于同报告第 89 行，不能代替本次验收。
