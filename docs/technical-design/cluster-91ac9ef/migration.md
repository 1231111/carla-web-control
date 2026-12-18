# 分阶段迁移、回滚和验收底表

[设计总览](README.md) · [基线](baseline.md) · [契约与不变式](contracts.md)

**状态**　只有阶段 0 文档与只读取证。所有切换、目标路径、测试命令、服务开关和演练步骤均为实施计划。没有变更运行配置、执行故障注入或申请生产放行。架构阶段 0–4 与既有 P00–P21 及历史 99963e0 专项编号分开记录。

## 1　范围预登记

路径均相对仓库根。沿用 [底稿](baseline.md) 的 P、R、C、V 缩写。花括号只展开为枚举文件，不代表授权整个目录。每阶段开始前将当阶段条目展开为逐文件清单，记录阶段基线 SHA、已有用户改动、文件摘要、责任、变更原因、数据兼容、测试和回退版本。阶段单独审批和归档。**这张表是设计候选，不能替代批准。** 确认后先将涉及的总规格条款按版本更新，冲突、未登记文件、缺少决定或门禁失败立即停报。不得把本轮当作对后续阶段或现场操作的授权。

### 0　现在允许的范围

只新增 `docs/technical-design/cluster-91ac9ef/` 下 `README.md`、`baseline.md`、`baseline.json`、`contracts.md`、`migration.md`、`review.json`。不改总规格、跟踪文档、旧测试、证据目录和任何运行代码。以 Git 树、关键契约文件指纹、静态路由、原文档和两批外部真机摘要为冻结锚。可复查项目行号、JSON 与文档链接。动态 OpenAPI、运行时响应和全套测试基线仍须在获准后的隔离副本上采集。

### 阶段 1–4 公共登记

每阶段按实需登记 `PRODUCT_SPEC.md`、`docs/{progress,assumptions,requirements-matrix}.md`、`docs/verification/cluster-sN/{scope.md,report.md,evidence.json,rollback.md}`，N 仅为该阶段数字。大体量日志、故障转储、原始包、恢复副本和凭据均不得提交进仓库。每阶段用新的受控证据目录，清单保留 SHA-256 与脱敏索引。批准的阶段不得顺带改变 UI 布局、业务流程、测评阈值、依赖清单、锁文件、生产数据或制动判定标准。

### 1　外移归档与数据中心

| 目标 | 候选改动 |
|---|---|
| S 侧生产者和兼容下载 | `backend/bootstrap.py`、`R/{raw_sensor_archive,carla_runtime_provider,fleet_runtime}.py`、`backend/interfaces/http/engine_execution_controller.py`。新增 `R/data_client.py` |
| M 侧回执、证据读取、数据中心和历史适配 | `P/{main,carla_run_archive,carla_wal,replay_store,data_center,data_center_store,run_repository,run_catalog,sensor_objects,fleet_runs,gateway_recovery,gateway_execution}.py`。新增 `P/data_client.py`。保留既有校验器的语义与旧读者 |
| 新增数据服务及独立启动 | `services/data-service/{ingest,replay,archive,contracts,credits,journal,codec,seal,replication,objects,catalog,legacy}.py`、`deploy/cluster/{services.example.json,data.ps1,preflight.py,cutover.py}`。同一发布源构建三个独立进程，不复制一份判定逻辑 |
| 新增测试 | `services/data-service/test_{contract,backpressure,codec,durability,replication,recovery,compatibility}.py`、`backend/test_remote_archive.py`、`services/platform-api/test_data_adapter.py`、`deploy/cluster/test_cutover.py`。旧测试原样运行 |

先拆 8001 原始写入，再接 8000 严格帧/WAL、四车帧、索引、回放、P18 编目、归档策略、导出和清理。仅一个阶段版本开关共同切这组写者，不允许启动半套新写路径。P18 由平台交付有界、带版本的主数据投影，L 只读投影并负责派生结果。算法证据尚由仿真侧和管理侧现有生产者提交。旧包读与新编码分开，首批迁移用影子**读取和校验**，不做影子业务双写。阶段 1 单机使用独立进程、独立权限、服务私有目录与网络契约，不能用共同卷。副本用隔离测试目标演练，明确同一物理故障域不证明生产可靠性。

### 2　算法与云控

| 目标 | 候选改动 |
|---|---|
| 仿真适配与隔离约束 | `backend/{bootstrap,fleet_gateway}.py`、`R/{algorithm_process,sensor_algorithm,brake_service_client,wasm_brake_plugin,pid_baseline,cloud_fleet,cloud_fleet_client,fleet_runtime,carla_runtime_provider}.py`，新增 `R/algorithm_client.py` |
| 平台注册、试跑与准备 | `P/{main,algorithm_process_contract,execution_preflight,fleet_runs}.py`，新增 `P/algorithm_client.py` |
| 算法与云控进程 | 新增 `services/algorithm-runtime/{main,slots,workers,capabilities,protocol,sandbox}.py`，修改 `C/{__main__,api,protocol,service,journal}.py`。新增 `C/cluster_api.py`、`deploy/cluster/algorithm.ps1`，更新 `deploy/cluster/{services.example.json,preflight.py,cutover.py}` |
| 新增测试 | `services/algorithm-runtime/test_{slots,isolation,deadlines,frames}.py`、`services/cloud-control-service/test_cluster_boundary.py`、`backend/test_remote_algorithm.py`、`services/platform-api/test_algorithm_adapter.py` |

把试跑、允许运行的插件、执行槽和云控调度迁到 I。姿态读取、真值基准、本地安全控制和原生写权仍在 S。已有云控是独立进程，这一步重点迁移服务位置、信任边界和调度契约。单机先保留原隔离注入回归，跨机只开放获批路由。迁出一个证据生产者前按版本冻结流所有者，不能让 S 与 I 争写同一流。若原超时与插件 hold 边界无法忠实实现，停在本阶段，不放宽预算。

### 3　管理、场景编辑和工作站

| 目标 | 候选改动 |
|---|---|
| M 和 C 状态层 | `P/{main,storage,management_store,evaluation_store,standard_scene_files,carla_versions,workstation_bridge,run_access,gateway_execution,gateway_recovery,engine_gateway,fleet_runs,run_catalog}.py`。新增 `P/{state_client,delegation,report_worker}.py`、`services/platform-state/{main,storage,transactions,import_export}.py` |
| S 逐步协调、权限与重启 | `backend/{bootstrap,fleet_gateway}.py`、`R/{execution_service,execution_kernel,mutation_gate}.py`、`backend/interfaces/http/{engine_execution_controller,platform_controller}.py`。新增 `R/{loop_coordinator,owner_journal}.py` |
| 编辑与前门 | 新增 `services/scene-gateway/{main,contract}.py`、`services/platform-edge/{main,routes}.py`、`V/{editor.html,vite.editor.config.ts,src/editor.ts}`。修改 `V/{src/router.ts,src/api.ts,vite.platform.config.ts,src/modules/scenarios/stores/scenarios.ts}`。复用现有 Vue 组件和依赖，同一源码独立构建，不复制模型 |
| 发布和监控 | `deploy/windows/{platform_services,start_all,carla_gateway}.py`、`deploy/cluster/{services.example.json,preflight.py,cutover.py}`。新增 `deploy/cluster/{management,simulation,monitor}.ps1`、`services/monitoring/{collector,alerts}.py`。旧 Vite 旁路和 React 不进入发布物 |
| 新增测试 | `services/platform-state/test_{transactions,restore}.py`、`services/scene-gateway/test_contract.py`、`services/platform-edge/test_roles.py`、`services/platform-api/test_cluster_control.py`、`backend/test_loop_coordinator.py`、`V/src/editor-contract.test.ts`、`V/scripts/verify-cluster-boundary.cjs` |

主库用途、认证变化和循环委托在实施前需获批。按停写窗口依次切存储所有权、平台身份和控制、编辑路由。编辑网关只调用平台内层场景域，禁止第二场景库。验证编辑器构建物可单独替换，当前 `/scenario-editor` 及 `/sim-workstation` 的路由行为、深链、同源访问和权限均不退化。大屏只接既有只读视图，新增业务看板另审。O 适配已有硬件监测设施，未确定设备协议时禁止伪造采集。

### 4　集群联调

候选仅 `deploy/cluster/{services.example.json,preflight.py,cutover.py}` 和新增 `deploy/cluster/{verify_topology,verify_links,verify_storage,verify_trials}.py` 及阶段文档。现场凭据和真实地址登记在受管配置库。S/I/C/L/M/W/D/O 分机部署，先按批准的物理图和安全矩阵校验。发现接口、证据或核心代码问题必须回原责任阶段登记，禁止现场临时补丁。

## 2　切换和回滚操作单

下表中的配置键是**待实现**的部署项，旧基线不识别。由版本化部署清单一次性传给相关进程，默认旧路径。旧程序包、锁定依赖、配置、快照、增量导出和证书引用分开封存。对后端选择做能力握手，模式不一致即拒绝就绪。切换只在没有活动 Run、没有在途写、没有未解除恢复锁时进行，禁止断网自动切回。

| 阶段 | 前进切换 | 演练触发点 | 必须核验的回切操作 |
|---|---|---|---|
| 0 | 无切换 | 文档撤回 | 只撤回本批设计文件并按清单核对原树，运行配置不动。当前未执行撤回 |
| 1 | `dataBackend=embedded → service`。S/M 写权限切到 C，L 接管归档发布 | 完成一份新封存数据、保留一份未确认数据时模拟升级失败 | 停分配，排空可确认数据，隔离其余。由 C/L 通过 API 导出增量到未激活的旧格式恢复目标，解码还原原始包和旧头，复核快照、帧、WAL、策略、历史下载。停止新写者后切 embedded，完成新旧夹具读回和一轮新写核验 |
| 2 | `algorithmBackend=embedded → service`，云控 `cloudTransport=isolated-local → authenticated`，不改变 Run 内模式 | 槽崩溃或 ACK 丢失后停止并收尾 | 关闭分配，核对原 ACK 与超时日志，制动恢复，注销槽代次，确认旧进程树无存活，撤跨机身份。恢复旧执行适配和本机隔离云控配置，保留阶段 1 数据服务，旧 Run 只查不重发 |
| 3 | `stateBackend=local → service`、`loopOwner=platform → runtime`、`editorRelease=bundled → independent` | 新版完成一次场景发布和任务冻结后切回 | 冻结全部写，恢复原主库格式的增量与审计水位，核引用/唯一性。注销新协调器与写票据，停止新前门路由，恢复旧同源构建、平台控制和旧权威库。保留阶段 1/2。不得把旧弱认证暴露在集群网络 |
| 4 | `deploymentProfile=verified-local → cluster`，节点逐个核对签名配置并放流 | 失去一条关键链路或滚动发布失败 | 集群停发，现场确认物理安全并隔离设备。撤新路由、证书和写许可，恢复上一已验证部署及数据位置，再核原生所有权。若只能退单机，则仅限隔离功能验证，终止并重新起算受影响试运行 |

### 每次实操按顺序逐项签证

- [ ] 01　记录开始 UTC、操作者、审批号、阶段及前后版本和配置摘要。停止新任务准入与调度，保留只读、停止、恢复、对账。核对所有者、未决 ID、快照、进程 PID 和端口。
- [ ] 02　有活动控制时仅由原有权路径安全停。按原 ID 对账确认实际停止、动力学与世界时钟恢复、收尾、解除所有权。任一未知就隔离并暂停切换，不以杀进程替代释放。不能安全切回时保留现场并报告。
- [ ] 03　核各流预留、在途、已同步和已发布水位。等待有界排空，未决留只读诊断，无法核清的已确认写阻断切换。冻结写入后导出带业务版本、摘要、操作账本、退窗水位、密钥引用和角色映射的检查点。
- [ ] 04　在非活动目标恢复基线并按 commitSeq 恢复冻结后的增量，逐项验证记录集合、引用、原始字节、回放、审计头和权限。禁止以旧备份覆盖后续已确认写。旧版本不能表达的新证据保留原只读服务和兼容查询。无法完整访问则否决该版本回退。
- [ ] 05　撤旧写许可、确认进程退出及端口释放，再提交更高的配置和写代次，应用本阶段反向开关与已验签旧包。禁止降代次或清空去重表。按存储 → 数据 → 算法 → 仿真 → 管理/编辑 → 入口次序验证依赖，先就绪探针再放流。
- [ ] 06　先读旧新各一条冻结记录，按原 ID 查已确认及未知命令，证明没有第二次原生写。核工作站代理、隔离端口及大屏拒写。用新测试 ID 完成允许的隔离新写并确认旧目标独占。再做完整回归，结果、失败与重试分开保存。
- [ ] 07　归档切换前后机器、版本、进程、证书标识、原始操作回执、时间线、水位、差集、哈希和恢复用时。恢复到待验版本时重复相同的单写交接。每阶段至少一次实际反向演练，演练凭证缺失则门禁未过。

这是一份按条件执行的操作单。现阶段没有可调用的 cutover 工具或已演练记录。阶段 0 若批准进入实施，先在独立副本演练文档撤回与重建、指纹复现，再做 0 的全量基线。运行现场不因文档评审而停机。

## 3　各阶段门禁与实操验证

### 3.1　每阶段共用基线

1. 记下 `git rev-parse HEAD`、实时远程 `git ls-remote --exit-code origin refs/heads/master`、未提交文件和前后差异。按阶段基线展开 scope，检查 `git diff --name-status <基线>`、`git diff --cached --name-status`、`git ls-files --others --exclude-standard` 及构建目录。目录外、配置外和未登记测试改动一律停报。无关问题另列，不顺带修。
2. 在独立工作副本、专属数据目录、专属凭据和未占端口下执行。固定 Python 3.12、Node、npm、SDK、算法制品、驱动及锁文件版本。先生成全套测试 ID 清单，含动态发现、前端测试、独立命令、浏览器验收和本阶段每一个新套件。比较前后收集数量及具体 ID，不把导入的重复用例计作新增覆盖。没有依赖、端口冲突、硬件未就绪、功能被禁用均为阻塞，不能用跳过变绿。
3. 运行下表并留 stdout、stderr、退出码、用例明细和构建摘要。单机多进程验证真实 TCP/TLS 边界，断开共享目录访问。旧版与新版各跑同一套，按契约语义对比。只有版本声明中确定为非业务的数据，如新生成的 traceId，才能按关联和唯一性校验。未批准的任何响应和证据差异都阻断切换。
4. 每次失败保留失败包、修订说明、修订后的完整新批，**全套 0 失败、0 跳过**。全量标准同时检查 skipped、xfail、todo、过滤器、导入失败和异常退出。性能类历史测试照常运行并报告，不能把单机数字改写成招标硬指标。测试失败不许删用例、加等待、调阈值或拼批。
5. 阶段报告含完成项、文件增删改、契约与数据变化、验证命令、完整回归、异常、真机、回滚、未决风险、是否符合规格及待验收。各级结果分别记录，生产接受字段恒为 false。

| 隔离工作目录 | 基本命令及覆盖 |
|---|---|
| backend、services/platform-api、deploy/windows、services/cloud-control-service 分别执行 | 使用固定的仓库 Python 3.12 解释器在各目录执行 `python -m unittest discover -s . -p "test_*.py" -v`。保留各自发现结果与失败栈。新增 Python 服务和 deploy/cluster 目录单独发现，不依赖根目录自动递归 |
| backend/engine/chaos/tests | 单独按 `python run_tests.py` 及该组件既有环境约束归档，编译与 UE/实车精度分开记，缺条件报告阻塞 |
| apps/sim-workstation | `npm test`、`npm run build`。build 包含 vue-tsc --noEmit 和 vite.platform.config.ts。阶段 3 另独立构建 editor，记录两个制品摘要、深链和缓存失效结果。产物只在隔离工作副本生成 |
| 浏览器及历史兼容 | 逐项核对 V/scripts 下 verify-navigation.cjs、verify-tender-platform.cjs、verify-lidar-binary.cjs、verify-live-platform.cjs 及现有渲染验收脚本的依赖、运行参数和目标，运行现有适用清单及新增权限边界用例。现场用例只在获准试验世界执行，禁止改写既有报告。旧 React 既有回归登记保留，不作为生产入口部署 |
| 契约与系统 | 在受控副本导出旧新 OpenAPI、实际路由、WS 和二进制样本，固定 schema 与能力指纹。旧客户端→新服务、新客户端→兼容适配器、新→新、未知主版本和禁用能力分别验证，按下表保存请求、状态、摘要和原生副作用计数 |

### 3.2　验收场景

| 编号与阶段 | 操作 | 判据及必存证据 |
|---|---|---|
| T01 · 0–4 | 枚举静态与动态路径、严格字段、时序、错误、旧插件和旧未压缩包 | 外部协议无未授权变化，提取指纹和响应差异，旧版本缺能力必须明确拒绝。接口兼容与权限收紧各有断言 |
| T02 · 1–4 | 绑定原资源后修改当前库，再以冻结输入读回。故意缺档案、换蓝图/SDK、错传摘要、过期 lease、旧 fence、异主体和重复控制 | 缺项在原生写前拒绝。保存申请、指纹、实际写入和 tick 计数。过期只允许同源受限恢复，重复停止无二次写 |
| T03 · 1–4 | 同键同体、同键异体、断响应、迟到续租、退窗和服务重启 | 原回执或明确冲突。未知只查，404 不解锁。断言相同已确认命令的执行次数仍为 1，旧代实际写入 0 |
| T04 · 1–4 | 三路旧包→新编码→解码→兼容下载。注入坏头、尾部垃圾、错误长度、错源、错摘要和解压超限 | 比较每包原始字节、头、帧、时间、元数据、原始/存储摘要、集合差、缺失范围。任一损坏拒读和发布。逐步核 strict 与 WAL 两类水位，暂停排空和收尾边界 |
| T05 · 1–4 | 触发原有限额、写入中满、磁盘预留不足、刷盘失败、尾回调超期。中止于首错前后 | 写前拒绝，已推进保留真实 F+1 后安全停，失败无迟发清单。以 114735 第四轮为回归样本，另覆盖非制动、不同传感器组合与多 Run 隔离，不按特定场景 ID 分支 |
| T06 · 1–4 | 缺副本、错域、篡改清单、冷读取失败、迁移中断、回放占用和重复清理 | 不达标热数据零删除。齐备且授权才回收，重启从相同版本回放。未压缩历史仍能读，评估在运行时关停后可复算 |
| T07 · 2–4 | 单槽竞争、FIFO、取消、超时、过期槽输出、算法崩溃、非法值、首帧、旧 PID hold、签名重放和四车 ACK 缺失 | 进程树与配额回收。算法错误触发冻结策略，四车整组保护。保留每车签名、原值/注入值、独立检出、命令、读回、ACK、清场和云审计。生产注入、转发和伪造源均拒绝 |
| T08 · 3–4 | 两席同时修改同版本场景，两个管理实例竞争同一 Run，编辑端/管理端各重启一次，浏览器丢会话和重连 | 版本冲突可见，主库只有一笔有效提交。无重复创建或推进，场景和任务可按原 ID 查回。大屏/监控禁写，浏览器只连接管理来源 |
| T09 · 1–4 | 未授权服务、错误证书、过期委托、角色越权、撤权、密钥轮换、审计中断及篡改 | 默认拒绝。受影响正式写阻断，原有权安全操作可留痕。无密钥入日志。审计链和外部锚点可验证，受保留锁对象拒绝篡改 |
| T10 · 1–4 | 对新增服务逐一做滚回、再上线与恢复，含新版本写旧版读 | 取得两版独占证明、前后清单、真实可读的增量、回滚用时、控制权证据和签名演练日志。不能只切环境变量截图 |

### 3.3　故障注入操作矩阵

所有操作限隔离测试节点、临时卷、专用网络及可恢复服务实例。注入前固定目标 PID/实例身份、世界、操作者、正常水位与启动方式。验证安全停车或在原生不可达时确切标注未知。取证后撤销注入并核实连通、可用空间、授时和证书。**不得在用户工作站随意杀进程、改时钟或填满系统盘。**

| 注入点 | 方法和恢复 | 验收观察 |
|---|---|---|
| 写前、原生调用后回执前、回执后 | 在可控事件屏障暂停，终止指定 S/M，按原卷和新进程重启。分别观察原始世界存活与世界重建两种情况 | 记录每次 SDK 写与 tick、原生时钟、意图和收据，已确认不重做，证据空窗锁定。不得用固定 sleep 判断执行到哪一步 |
| C 受理、同步、替换、封存前后，L 副本确认前后 | 逐点终止目标进程，卸除故障后重启并做全量读回。另在阶段 4 做受控主机掉电与恢复 | 已确认字节差集为空，OS 缓存未同步部分单列，未发布前缀不能变成合格证据，副本不足不回收 |
| I 算法、云控、前门、编辑、回放、报告与监控 | 各停一次后恢复，模拟健康正常但业务输出无效、ACK 迟到、测评作业中断 | 受影响 Run 停车或只查询降级，未受影响功能与告警可定位。进程重建不重放旧控制 |
| 单向断回执、双向断网、分区和恢复 | 测试网络按服务对隔离 M↔S、S↔I、S/I↔C、C↔L。分别只阻断响应及整条连接，恢复后以原 ID 查询 | 无双写者，无重发未知控制，飞行中的真实帧可追踪。仅冷复制链断开不抹掉已封存数据 |
| 存储满、写保护、I/O 错误 | 给测试卷设有限配额，以屏障截获同步错误、部分写和原子替换失败。恢复空间并重建索引 | 验证首错、满时安全停止、无假 ACK、无迟到成功、原始与索引摘要一致 |
| 时钟跳变、漂移、主时钟更换 | 功能阶段注入时钟接口与不同偏移；集群阶段隔离授时域验证真实失锁和恢复。测量两端误差 | 旧命令不能复活，安全恢复不转普通授权，失锁记录完整。恢复后不自动续驾 |

### 3.4　动力学真机门禁

阶段 **1、2、3 各自至少一轮完整真机制动链**。一轮按既有证据结构含同车首测、原车对照、复测和 G6B 过期恢复。建议每阶段另执行完整五轮系列验证过载复发，明确标注实际轮数。只有同版同批五轮完整才称五轮通过，不能用分阶段三次或历史数据替代。阶段 4 在目标机器补做端到端复验。

- 固定清洁提交、依赖、CARLA 1.0 和 SDK、独占空世界、原试验直道及配置、同一原生 Model 3、原采样和画质。以 `docs/verification/stage1-99963e0/README.md:34-50` 及外部历史证据目录 `driver/five_rounds.py:291-351` 作对照，在**新**隔离输出目录执行经预登记的驱动版本。若须适配服务地址或证据读取，先登记测试驱动、差异与判据指纹，禁止就地改旧证据或借测试驱动直接写世界。
- G0–G2 记录版本、硬件、时钟、场地、源与传感器父子和监听。G3–G7 按每轮保留任务绑定、冻结摘要、13 项与两质心轴实际读回、准备帧、业务连续帧、实际制动、通用测评及专项报告、停止恢复与释放。G6B 让同代租约真实过期，核启动拒绝、错代拒绝、原持有人受限恢复及重复停止无二次写。
- 对每个已发布 Run 做三路样本、全部消息、序号、原始时间、元数据、长度和 SHA-256 验证，压缩版解码后与采集前字节逐一对照。独立客户端确认车辆与设备销毁、原生设置和时钟恢复、端口释放。失败保留隐藏清单和全部错误，不能把未发布包计入成功。
- 真机 G7、通用规则结果、实车精度、HIL、长稳各自给结论。没有对应环境时该门禁为阻塞，不能用录制回放冒充本阶段真机。

## 4　阶段 4 专属验收

先签认测试拓扑、负载场景、分辨率、传感器与车辆配置、并发数、网络端点、包长、数据集、读写比例、预热、统计窗口、时间误差、可靠性定义和中断重计规则，保留全部原始样本及计算方式。未签认的口径不得自行用平均值或分位数替换。

| 验收域 | 现场证据 |
|---|---|
| 硬件和运行 | 逐台核 BOM、设备识别、机柜供电、空调、GPU 互联和隔离。AI 按框架分别跑真实工作负载，核 TF32、温度、功耗、配额越界和故障报警。单场景渲染 ≥60 fps、大屏刷新 ≥60 fps 分开取证 |
| 存储与恢复 | 核裸容量、RAID 6、单盘读写、整体缓存 ≥10 GB/s、读写延迟 ≤1 ms、归档大文件读写 ≥1 GB/s、小文件批量、对象复本位置和恢复。热/冷、介质/网络分开。可靠性 ≥99.999% 按认可的定义和证明材料判断 |
| 真实网络和安全 | 分业务方向、混合负载、核心与接入计数器及同步抓取，验证集群间端到端 ≤1 ms、带宽利用率 ≥80% 且无丢包，保留抖动、重传和丢包计数。核 VLAN、QoS、RDMA 能力、证书、密文、审计、防火墙、IDS/IPS 和等保三级测评 |
| 持续运行 | 7×24 与一月试运行分别留连续 UTC 记录。按班次留服务心跳、帧连续性、原始完整率、资源、告警、变更、故障、恢复、维护和签认。不以若干短窗拼接，不把月试运行等同于可靠性证明 |

## 5　现阶段验收结论

| 门禁 | 证据 | 当前结论 |
|---|---|---|
| 1 设计 | 本目录五份设计与基线材料，另有 review.json 静态检查结果 | **待用户确认** |
| 2 契约测试 | 已登记 T01–T04，只有静态指纹 | 未执行 |
| 3 故障注入 | 已列注入矩阵及恢复观察点 | 未执行 |
| 4 全量测试、类型、构建、0 跳过 | 历史 3005 项记录仅供对照 | 本轮未执行 |
| 5 真机与逐包验证 | 历史 21,595 个文件、10,623 包复核，207 个隔离 | 未新跑真机，未验证新压缩或跨机链 |
| 6 范围与回退 | 设计文件差集见 review.json | 仅文档自查，未实施、未演练 |
| 7 真实性与性能 | productionAccepted=false | 未作生产签收，集群硬指标未测 |

**停止点**　设计未经确认，不改生产代码，不改总规格，不开展阶段 1。批准后仍按本表逐阶段验证；任何门禁缺证、文件超范围或规格冲突均停报。
