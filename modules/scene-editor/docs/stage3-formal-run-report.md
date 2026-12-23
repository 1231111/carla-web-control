# 阶段3：制作场景正式运行的软件链

2026-12-22；基于阶段2 `182ae91`。本阶段软件门禁通过，CARLA真机、原生模型与物理精度未验，`productionAccepted=false`。现场2000/8000/8001/8010/5173未重启、未切换；本报告不表示现场地址已经升级。

## 完成的链路与支持边界

平台从唯一场景库的精确历史版本、道路原件、资产历史及动力学版本冻结`aw-hil.authoring-plan/1`，Task/Run持有完整冻结摘要。缺少服务器精确原生资产审核、道路或天气来源时继续阻断，没有删除旧preflight保护来冒充接通。原GLB和蓝图名不证明模型已烘焙进引擎。

同一ExecutionService/Kernel/MutationGate内取得租约，暂存有界计划和道路，复用现有CARLA client，经订阅退役、世界加载、主车和传感器四阶段耐久交接生成新身份。原binding、原请求指纹和原命令ID保持，runtimeIdentity独立核验。准备、运行和清理共用SimulationRuntime的唯一WorldClock与ActorScheduler，无第二世界写者、后台tick或编辑器SDK旁路。

天气、初始位姿速度、资产几何/碰撞、版本化动力学和均匀μ均要求原生接口回读；μ明确是`μ/0.8`等效轮胎倍率，不是地面接触材料。四项封存参数仍不得下发。相机/雷达/激光雷达等复用现有真实监听和回调，不把文档传感器配置冒充已应用。清理先传感器后Actor，完整物理/天气/设置恢复与连续两帧无残留确认后才允许释放；清理输入在实际同租约release时释放。

当前支持single-ai、权威OpenDRIVE、均匀μ、有来源原生天气、精确审核资产，NPC车辆/行人的明确路线及set-speed/stop和时间/速度/距离触发。官方NPC PID沿用现功能基准参数及0–10千米/小时范围；主车由冻结被测算法唯一控制，主车场景路线/行为、动态信号、分段μ、文档传感器修改和未实现动作仍阻断。后续阶段继续补功能，不把支持目录当真机证据。

制作初始化90秒、清理30秒、租约120秒使用独立共享预算；普通命令限额不变。HTTP最多等待1.5秒返回pending，只有原ID查询；在途操作与未知结果保留所有权。Timer不是正确性依据，状态/回执每次按真实单调时钟期限核验。初始化晚回不能READY。已明确未写的前置拒绝可释放，零handoff的未知SDK写不能据此释放。

平台独立复核准备、逐车μ派生动力学、同帧Actor、完整交接和清理证明后才更新状态、传感器身份或归档。原始anchor及冻结文档保持；回放复核同一证据链。初始化已终态失败且唯一操作实际空闲时，只允许原租约的受控abort；未知生成不盲重发或盲删。

## 文件与接口

精确落点及实施偏离见`stage3-run-design.md`，协调细节见`stage3-coordinator.md`，原生事务见`stage3-native-transaction.md`，脚本交付见`stage3-verifier.md`。

- 模块真源：`api/app/authoring_run_contract.py`、`schemas.py`、`documents.py`；`tools/publish-contract.py`机械发布平台/运行时快照，manifest记录源与发布SHA；Web严格保留原生天气目录，缺省不改变旧文档哈希。
- 平台：`authoring_execution.py`、`task_domain.py`、`execution_preflight.py`、`simulation_snapshot.py`、`gateway_execution.py`、`engine_gateway.py`、`carla_run_archive.py`、`main.py`及对应冻结/全生命周期/互验测试。
- 运行时：`authoring_inputs.py`、`authoring_backend.py`、`authoring_transaction.py`、`authoring_pid.py`、`mutation_gate.py`、`execution_kernel.py`、`execution_service.py`、`carla_runtime_provider.py`、`simulation_runtime.py`、PID最小公共helper、`bootstrap.py`及对应测试。Bootstrap新增相机登记显式native句柄，交接回调仍零SDK RPC。
- HTTP：新增服务密钥保护的POST `/api/engine/execution/preparation-source`（空对象，仅显式只读原生观察）及PUT `/api/engine/execution/authoring-inputs/{lease_id}/{fence}/{digest}?kind=plan|road`。计划4MiB、道路2MiB、流式15秒预算；普通command/body/result仍64KiB。重复密钥头拒绝。
- 交付：`tools/carla_import_verify.py`改为仅标准库正式平台HTTP验证器；`tools/editor.py`两包显式包含它；使用指南、README、scene-import契约更新。不含SDK直连、原生写入或第二场景库。

原dirty验证脚本与diff在改写前独立备份并核对SHA，记录于`stage3-verifier.md`。运行状态JSON及已暂存PDF删除不属于本阶段，不混入提交。

## 测试、构建与故障证据

证据均在`docs/evidence/production-completion/stage3/`。接口替身明确标识，真实子进程/HTTP/文件操作也不作为CARLA证据。

| 验证 | 实际结果及证据 |
|---|---|
| 模块API与既有工具回归 | 724通过、2既有依赖警告；`module-full.txt`。配置现有roadgen/Blender安装，无改判据 |
| Web | 26文件417通过；`web-full.txt`。类型检查与生产构建通过；`web-typecheck.txt`、`web-build.txt`。构建在仓外，不覆盖现场dist；保留既有大chunk提示 |
| 平台相关完整链 | 213通过、2既有警告；`platform-focused-final.txt`。包括真实平台Task→preflight→Run初始化/运行/停止/释放、精确版本及原件变化拒绝 |
| 运行时广域锁定环境 | 1130通过、1失败、1跳过；`runtime-pinned-final.txt`。唯一失败为既有雷达fps配置校验，同环境阶段2独立worktree `182ae91`复现于`runtime-stage2-radar-baseline.txt`；新增失败零。既有官方PythonAPI来源条件导致的跳过不算通过 |
| 最后修改定向复验 | 60通过；`runtime-last-changes.txt`。包含完整provider链、无写拒绝释放、zero倍率回读恢复、bootstrap、边界μ及真实期限。近10倍率严格范围的μ定向4项通过 |
| 协调/HTTP/期限 | 最终165通过；`timing-final-tests.txt`。旧普通链、空世界、四阶段撤票、外线程/泄漏回调、耐久失败、重启隔离、完整输入、错摘要/超限不读tail、取消保槽、原ID重放零重复写、Timer不运行仍按真实期限转unknown |
| 跨包实际回执 | `formal-chain-interoperability.json`及`zero-friction-interoperability.json`由真实Service/Kernel/Provider/Backend组合测试产出，平台独立复读准备/逐轮动力学/同帧/清理/交接，篡改拒绝。SDK仍是明确协议替身 |
| 验证器与两包 | 工具26通过（含15协议用例）；`verifier-module-final-tests.txt`。源码/运行包各在主仓外verify、解压逐文件核对、独立help、15项真实隔离HTTP测试全过；`verifier-release-final-outside.json/.txt` |
| 契约发布 | `publish-contract.py --check`通过；源及两个服务副本逐字节一致 |

扩展测试环境只在`C:/Users/abc/.codex/scene-authoring-program/stage3-runtime-venv`安装项目已声明依赖和既有测试工具、CARLA0.9.16值类型；没有修改现场环境或项目依赖。原先模块环境缺Pillow/CARLA、缺ONNX推理依赖的失败日志保留，不算产品通过；独立锁定环境补齐后重测，未因此宣称全平台历史失败关闭。

原始失败亦保留：`backend-first.txt`、`http-first.txt`、`environment-contract-first.txt`、`bootstrap-wiring-first.txt`及广域首轮日志。组合测试分别找到了执行上下文外handoff、相机尚未adopt就读旧句柄、真实期限只靠Timer、读回容差掩盖μ限幅和平台anchor混入clock/observedAt等缺陷，均按同类原因修复，没有改旧验收阈值或伪造回执。

## 真机命令与未验项

完成有权威资产审核与冻结的single-ai任务后，在获准的GPU空世界窗口使用交付包中的`tools/carla_import_verify.py --help`，按`docs/user-guide.md`提供平台URL、task-id、凭据文件和独占报告路径执行。每项POST只发一次；脚本逐项PASS/FAIL，失败/未知返回非零，未确认清理不释放。该脚本已交付，但本阶段没有获准或使用现场世界验证窗口。

RUN-01状态为“正式软件链及条件准入已接通，真机与真实原生资产证据待验证”；DEP-02脚本交付关闭。缺真实资产引擎审核时preflight继续明确阻塞。未验包括CARLA1.0/0.9.16真机加载/碰撞/物理和传感器闭环、UE烘焙视觉等效、目标GPU性能与长期运行、Docker实构建、受信部署。8010仍旧版本；按用户顺序在阶段7才部署。软件自验后本地提交并自动继续阶段4，不签署生产验收。
