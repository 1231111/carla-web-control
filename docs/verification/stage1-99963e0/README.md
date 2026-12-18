# 阶段一 · 单车制动复测

**最新候选 943349f 第四轮因原始归档过载保护停止，五轮门禁未通过。** 旧版通过记录仅用于追溯。productionAccepted=false。基线 99963e00e6f4b4339ea27a9e7c6d58d258c40d9d，开发时 master 与 origin/master 另有 a4794f4030238fad583638e6b4c23014c44f25e7，含原 32 项与用户状态文件。本次不改动该文件。原始 SHA-256 为 `105D3FDAD969556A3D085BAD0A395882AD5E0571F7A86EF01627CB0D3719D673`。

## 预登记对照

工作站记录根目录为 `D:\carla-stage1-20261218-092401`。原始时间戳以采集主机为准。参见[本轮设计](design.md)与[上轮登记](../dynamics-repair-99963e0/README.md)。用户复核后沿用原 32 项，另批准四组最小回归修复、阶段一准入与中断处置。以下文件名相对于相应模块。

| 分组与预登记 | 实际变更 |
| --- | --- |
| 账本 performance-plan.md | backend/application/runtime 下 execution_kernel.py、execution_service.py，backend/test_execution_service.py。消除容量检查重复复制 |
| 恢复 recovery.md、checkpoint-plan.md、checkpoint-design-final.md | services/platform-api 下 app/gateway_execution.py、app/gateway_recovery.py、app/main.py、test_gateway_execution_chain.py。过期、隔离、未知终态、Windows 原子发布 |
| 四车 fleet.md | backend/application/runtime/cloud_fleet.py、backend/test_shared_simulation.py。未确认停车或时钟时禁止执行后续物理写入 |
| 滑行 coast.md | backend/scripts 下 neutral_coast_bench.py、public_coastdown.py，backend/test_public_coastdown.py。历史版本及字节固定，实跑仍核对当前身份 |
| 旧预检与概览 stage1-design.md | services/platform-api/test_execution_preflight.py、apps/sim-workstation/src/app/views.test.ts。检查新记录冻结、旧记录终态与 Teleport 弹窗 |
| 访问 access-design.md、audit-review.md、loopback-review.md | services/platform-api 下 app/run_access.py、app/main.py、test_run_access.py、test_execution_preflight.py、test_management.py、test_fleet_runs.py。权限、审计关联、回环凭据隔离 |
| 工作站 access-frontend.md | apps/sim-workstation/src 下 api.ts、modules/system/views/SystemView.vue、runAccess.test.ts。操作员凭据暂存与撤销 |
| 规格 stage1-design.md | PRODUCT_SPEC.md §78、docs/requirements-matrix.md、本目录 design.md 和 README.md。B1138 注册仍为 partial，本轮没有增加受支持的物理参数 |

## 回归与自检

离线结果清单 `offline-sha256.json` 的 SHA-256 为 `D198FC66BFD69F0EC276DF1E60805B5FF012A6F5B7ECDA04120B31F08E5EC9E8`。按实际执行项计数，unittest 发现包含导入的测试类，不作为独立用例覆盖率。

| 门禁 | 证据及边界 |
| --- | --- |
| 设计与契约 | design.md、§78。保留原 API v1、历史输入及恢复文件格式。控制请求须显式配置身份 |
| 正确性 | gateway-full2 963 项，platform-full4 768 项，launcher-full1 99 项，cloud-full1 9 项，workstation-full2 1114 项通过。workstation-build2 类型检查和构建成功，Vite 有大分块告警 |
| 故障注入 | test_execution_service 覆盖账本上限、重复并发、时钟、乱序和持有者标记。test_gateway_execution_chain 覆盖超时丢响应、迟到续租、管理与网关重建、未知写入和磁盘故障。test_run_access 覆盖伪造、跨用户、磁盘满和并发健康探测。均为软件验证 |
| 失败追溯 | platform-full2 重启探测经代理收到空 502，proxy-failure.log 复现，回环直连。platform-full3 检查点替换权限错误，两盘单写亦复现。新实现保有写句柄直至同目录发布，生产读者允许切换，外部独占时仍失败。win-rename-ex.log 两盘各 2400 次写读。最终回归保留全部原断言与故障注入 |
| 安全与观测 | 记录 creationRequestId、ownerId、原请求、代次及回执，故障保留锁。部署凭据不入工作站持久化。全站 IAM、手动驾驶入口、TLS 与台架身份不在本次验收内 |
| 性能 | ledger-bench-new 初测合计 P95 增加 11.7%，snapshot-red 复现重复复制。ledger-bench-fixed 同机交替各 1920 步，750.1→710.5 µs。access-bench-02 共 15360 次，240 人策略含审计写 P95 2.6558 ms，519.55 次/秒，工作集增加 1105920 字节，未观测到该进程显存使用。未计 CARLA 推进 |
| 收敛 | 本候选共 25 个去重路径。继承版本已将部署请求容量与命令上限对齐至 2048，本轮未再扩大。256 容量压力用例 test_p01_first_152_failed_preparation_and_repeated_240_step_generations 另证回收不依赖扩容。物理与采样阈值未调整 |

## 真机门禁

真机候选为 `ada7893ad52f0c8c64043f1b710bef69dbce3d4d`。本地 master 提交后重新编译前端，显式指定 `--carla-version 1.0`。工作站证据根为 `D:\dynamics-real-machine-20261218-102632`，目录名与起止时间由被测机时钟生成。共 12870 个文件、8587919973 字节。manifest.json SHA-256 为 `15997e662b943468cd4dc53e8d6fb7d182fb92fd7880ec1dae84ce290b27695c`。同盘独立目录 -restore 逐项恢复并核对哈希，-report 含报告、交叉复核 JSON 及逐帧曲线。此演练不能证明异机容灾。

独占空世界以原 1200 m 制动直道完成启动准备，正式管理服务再次导入同摘要 OpenDRIVE，独立客户端确认新世界和渲染已开启。保留 Medium 960×540、配置 30 FPS 及原生传感器，未验收 60 FPS。G0 版本与硬件见 g0.json，连续 100 个同步步和时钟恢复见 clock，G1–G2 见 common 下探测车销毁、场景绑定与冻结快照。网关、管理和工作站使用正式端口，数据目录独立。通过 HTTP 及原生 SDK 取证，未进行人工 UI 截图验收。

同一世界 16994316487762400182、Model 3 车辆 40，共 15 次制动、2170 个业务步。每组首测与复测共用任务和快照，原车与过期专项独立建任务。13 项目标参数与补齐的两个质心轴分别核对，摄像头、激光雷达与毫米波雷达共 6510 份样本，无缺失或丢弃。原车与目标实际达到 60 km/h 分别耗时 3.85 和 4.65 s，制动时间分别为 1.8 和 2.1 s。内置控制器工况中加速度幅值、加加速度均方根超出通用规则限值 3.5 m/s² 和 5 m/s³，15 条通用结果均为 failed，保留原结论供参考。

| 轮次 | 首测距离 m | 原车距离 m | 复测距离 m | 四项最大相对差 | 停车位置差 mm |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 18.768708 | 16.054406 | 18.768715 | 0.000041% | 0.147 |
| 2 | 18.768715 | 16.054406 | 18.768715 | 0.000528% | 0.151 |
| 3 | 18.768715 | 16.054406 | 18.768715 | 0.000543% | 0.132 |
| 4 | 18.768715 | 16.054414 | 18.768715 | 0.000288% | 0.299 |
| 5 | 18.768723 | 16.054414 | 18.768723 | 0.000300% | 0.144 |

G3–G7 在各 round 目录保留请求、原始回读、回执、逐帧 CSV、回放、指标及 G7.json。每轮 G6B 真实暂停本次管理进程至网关剩余租期归零，过期启动返回 lease_expired，任务进入 FAILED，错误代次被拒。原持有者安全停止、重复停止无二次写入，原参数、时钟和释放均确认。末次回收租约请求 72 条、命令 2227 条。closure/closed.json 由独立客户端复核自车及所挂设备已销毁，closed.json 确认本次进程停止、端口无残留。

## 失败、性能和未覆盖项

此前三次均作废并封存。按同一证据路径前缀查 100843 和 101315，两次在默认城市图连接网关时触发 2 GiB 内存保护，单独延后渲染仍不足。101721 完成三次制动后，取证工具等待函数签名错误，未形成过期证据，已停稳释放清理。修正仅涉及外部工具，先用空进程验证 30.015 秒暂停和恢复，再在 102632 全部重跑。未拼接前次结果。

- 2170 步的管理端 stepWallMs 均值 69.518 ms，P95 103.409 ms，P99 156.793 ms，最大 302.712 ms。1814 步超过内部 50 ms 目标。该指标覆盖推进请求到确认，含严格归档，不含停止、发布和最终测评。没有证据归因给单一环节。可用物理内存最低 4.43 GiB。
- logs/carla.log 按原始字节匹配到 2332565 次 Invalid session，另有 9 次取流 ID 错误、6 次空网格错误。主要涉及流 ID 3。原生日志没有逐条时间和完整流归属，不能据此归因到某一设备。需单独验证切图前后订阅注销、旧流重连和日志增长。不要通过屏蔽日志判定修复。
- 功能门禁与生产性能门禁分开。性能、日志、长期稳定性仍未通过，不进入阶段二。0.9.16 保留能力矩阵，本轮未实跑。未取得实车留出验证、逐轮路面附着、真实 ECU 或跨机安全证据。

## 追加复验 · 基线 c2d74ab

用户同意补充以下两组，在同一 master 复测。原始设计与红绿记录见工作站记录目录的 stream-fix-plan.md、brake-timing-plan.md、provider-timing-plan.md、stream-timing-integration.md。已登记与实际修改一致。

| 分组 | 变更对照 |
| --- | --- |
| A · 切图前退订 | backend 下 bootstrap.py、application/runtime/opendrive_loads.py、test_carla_recovery.py、test_opendrive_loads.py。复现原订阅遗漏、门禁与父级变化、部分失败，相关回归 212 项。 |
| B · 网关分段 | backend 下 application/runtime/carla_runtime_provider.py、test_emergency_stop.py。1.0 与 0.9.16 夹具验证原生调用次数和分段，不改制动策略。 |
| B · 管理端 | services/platform-api 下 app/main.py、app/gateway_execution.py、test_brake_outcome.py、test_gateway_execution_chain.py。连接复用、前后查验、归档失败、响应丢失、超时、边界舍入、只读计时。 |
| 契约与报告 | PRODUCT_SPEC.md §78.4、docs/requirements-matrix.md、本目录设计和记录。未改控制协议、引擎设置、阈值、既有原始数据或能力分级。 |

全量离线回归网关 975、管理 782、启动器 99、云控 9、前端 1114，共 2979 项通过。日志目录 gateway-full3、platform-full6、launcher-full2、cloud-full2，前端 workstation-full3.log、workstation-build3.log。vue-tsc 与构建通过，保留分块体积警告。首次管理全量 platform-full5 中独立 WASM 示例首帧在原 50 ms 插件截止时间内未收到有效结果，未有前帧，按保护策略制动。该例为 PID 外部插件路径，没有进入制动专项。保留单项 wasm-brake-review 及整套重跑记录。未放宽时限，现有日志无法区分 Node 处理、管道和线程调度的耗时。

### 追加 A 组的 SDK 方法核验

本地候选 c041e97 在 111053 批次完成 G0 和 100 步校验后，切图前收到 opendrive_native_precheck_failed，未创建车辆或执行 Run。关闭工具没有获得冻结快照，不能签发车辆清理证明。closed.json 记录本次进程退出且全部端口释放。失败批次已封存，清单 SHA-256 为 `e02a7ff3e544f3396d851479540f1196504bd1ea70b6343eb7c9218073ae1ab9`。该批次不计入五轮。

按用户批准增补 backend/interfaces/http/task_controller.py 与 backend/test_ego_spawn.py，登记见 stream-sdk-readback.md。已有 A、B 组文件复用同一传感器状态读取。stream-sdk-1.log、stream-sdk-09.log 证明两套本机 SDK 均为方法，stream-sdk-red 和 stream-spawn-red 保留失败证据。覆盖监听成功、未监听、异常、非布尔、回滚失败与写后隔离。

修复后重跑全量。网关 986 项、管理 782 项、启动器 99 项、云控 9 项、前端 1114 项，共 2990 项通过。记录为 gateway-full4、platform-full7、launcher-full3、cloud-full3、workstation-full4.log、workstation-build4.log。类型检查及构建通过，仍有大分块警告。

### 原始传感器归档与释放时序

候选 6214af5 的 111951 批次完成前三轮，在第四轮复测失败。该批全部作废，原始清单 SHA-256 为 `f0c82133aee4ee0391b46932e9716d66f49d0e74920b051871785ab388fc6faa`，10348 个文件。至中止时无效会话 0 次。失败 Run 为 42a66dff-7904-4ceb-93fc-9ab2ace05b43，原生停止成功、物理与时钟恢复，管理端因证据缺失进入 FAILED。

未发布的 .manifest.json 与 306 个包显示相机、激光雷达和毫米波雷达分别缺 54、56、40 份，丢弃计数分别为 54、57、40。计数含回调拒收，不能直接用作缺帧数。文件修改时间相邻间隔 P95 从前 11 次的最高 67.6 ms 增至 130.3 ms，不能据此单独量化刷盘用时。原始归档收尾超时后未发布清单，对外可验证样本数为零。脚本在 brakeLoop 仍为 running 时由业务 FAILED 提前结束轮询，释放请求被 409 拒绝。未重复提交，不能记为释放。进程和端口已清理。

用户批准增补 backend/application/runtime/raw_sensor_archive.py、backend/test_raw_sensor_archive.py 及外部 five_rounds.py。复用已登记 carla_runtime_provider.py 和 test_emergency_stop.py、规格、矩阵及本目录文档。设计与取证见 raw-archive-plan.md、stream-raw-red、stream-raw-final、raw-trial-red.log、raw-trial-regression.log、release-state-check.log。单线程阻塞、写入中计数、首次异常锁存、跨 Run 隔离、磁盘预留、超时不迟发和写后保护停车均有直接测试。

本次全量回归共 3005 项通过、0 失败、0 跳过。网关 1001、管理端 782、启动器 99、云控 9、前端 1114。对应记录 gateway-full5、platform-full8、launcher-full4、cloud-full4、workstation-full5.log、workstation-build5.log。vue-tsc 通过，Vite 成功构建并报告大分块警告。

### 943349f 真机复验 · 未通过

被测机记录目录 `D:\dynamics-real-machine-20261218-114735`。原始清单 SHA-256 为 `d54b81853d70756493e319a0fc5a9ddb94e571aea3a157983601ee35caa170f0`，8725 文件，5364550616 字节，已同盘恢复并核对。-report 下 report.md、check.json、raw-integrity.json 包含本批结果。G0、100 步时钟、G1 切图与空场探测通过，未修改原画质、采样和保护上限。与 102632 相同的引擎、SDK 和场地，本批原生日志 3537 字节，Invalid session 为零。取流 ID 失败 24 次、空网格错误 6 次、默认投影警告 4 次，不能证明所有流异常已清除。由于本批提前终止，不能视为等时长对照。

前三轮 9 次制动和 3 次过期专项通过，行为最大相对差 0.000534%，停车位置最大偏差 1.376 mm。共 1302 步，三路 3906 份样本已核对原生时间戳、帧号、元数据、长度及 SHA-256。第四轮首测 Run 6bd38322-8ec8-4791-8197-6e2c6ebfada0 在第 69 步、原生帧 18039 检测到 48 包在途，原始归档首错 raw_sensor_archive_overloaded，单包最长写入 557.557 ms。三路各 69 个包在未发布目录内可核验，归档收尾超过 0.75 秒，公开可用样本仍为零。不得用未发布文件替代正式证据。恢复读回无差异，单次安全释放成功，closure/closed.json 已核对车辆及设备清理，closed.json 确认全部端口空闲。

本批 1371 步含失败段，均值 67.418 ms，P95 109.487 ms，P99 189.100 ms，最大 455.124 ms。1129 步超过内部 50 ms 目标，其中 973 步最长分段为准入与设置检查。该段还包括身份和持有权，不能只归因于设置读取。物理内存最低 5.48 GiB。保护机制按预期阻止继续推进，持续归档吞吐与实时性仍未达标。第五轮未执行，不合并前批结果，暂不推送或进入下一阶段。
