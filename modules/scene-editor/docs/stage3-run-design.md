# 阶段3开工：正式制作场景运行

起点182ae91。范围RUN-01/DEP-02；保持唯一平台场景库、唯一ExecutionService/MutationGate/SimulationRuntime和原64KiB命令预算。真机窗口未授权，本阶段先完成离线契约/故障注入；不切换现场服务、不控制当前世界，productionAccepted=false。

## 事实偏离与最小加法

S3-D01：现lease和gate绑定当前world/ego；生成新世界会让原source失效。原binding与请求指纹保持不变，制作lease新增runtimeIdentity和有界handoff receipts，不能放宽常规source检查。交接只能由当前initialize执行线程的opaque回调发起，固定Service→Kernel→Gate锁序，旧ticket撤销；不得新建可被HTTP调用的“换身份”接口。

S3-D02：完整4MiB文档及2MiB道路不可塞入64KiB命令。新增同lease/fence的有界临时输入区：PUT `/api/engine/execution/authoring-inputs/{leaseId}/{fence}/{sha256}`，媒体JSON计划≤4MiB、OpenDRIVE≤2MiB。必须匹配原binding.authoringPlanHash及计划内road.fileSha256，只是当前Run短期只读输入，不是第二权威场景库；全量先按SHA/版本/闭包校验，释放时清空，重启不恢复写权。initialize只传planHash/既有算法绑定等小信封。

S3-D03：空世界准备用独立只读 `aw-hil.authoring-preparation-source/1` 契约，允许egoId=null但不把既有session.connected伪造为true。仅制作lease采用该候选与中间准备身份，普通bind-existing行为不变。

S3-D04：源GLB+目标blueprintId不能证明自定义模型已烘焙进UE。运行计划要保留engineAssetBinding审核/版本/源SHA关系；没有可证绑定不能将native Tesla生成当上传模型生效。阶段5补真实资产制作能力，未接入保持阻断。

S3-D05：OSC日期/照度lux/摩擦缩放不是CARLA WeatherParameters。制作环境新增可选有来源`nativeWeather`精确参数目录；原OSC目录仅用于标准导出，不能将太阳角度下发当照度/dateTime生效。未支持的物理字段拒绝或明确导出专用只读，四项封存参数保持。μ仍按既有μ/0.8等效轮胎因子，与动力学事务统一原值/目标/回读/恢复，不冒充地面接触材料。

## 计划与暂存契约

`aw-hil.authoring-plan/1`：scenarioId、scenarioVersionId、sceneSnapshotHash（平台content_hash原快照）、documentSha256（制作文档规范UTF8）、document（完整原文）、road（引用/原件bytes/SHA/μ/segments，不内联字节）、assets（精确config/sourceSHA/frame/制作包/引擎绑定）、dynamics（精确resource/version/config/hash）、actorBindings、support（明确支持域）、productionAccepted=false。planHash为平台content_hash除自身；Task.frozenInputs覆盖完整计划摘要，Run只深拷贝。

阶段3支持域由运行时真实实现逐项报告，首批只single-ai、ENU→CARLA x/-y/z和-yaw、无传感器配置变更、已登记精确蓝图/完整资产审核、有明确native天气、均匀μ、速度/路线与时间/速度/距离触发的变速/停车。未实现跟车/切入/信号行为、分段μ、动态灯控、非本地物理能力不准入；阶段4/5按原任务继续扩展。不能把“支持目录”本身当执行证据。

同lease暂存计划/道路须流式限额、无重试世界写、同SHA重复上传只做一致性确认。运行时重算摘要/契约和所有引用后才世界写入。平台唯一库每次初始化前核冻结历史与文件完整性，不以当前目录升版替换历史。

## 执行顺序

平台冻结→准备源读取/能力预检→lease（原anchor+authoringPlanHash）→暂存计划与道路→initialize→同票据订阅退役/新世界/主车/传感器四阶段handoff→NPC/环境/μ/动力学/位姿速度读回→READY→start/advance→stop清理/恢复及两次无残留确认→release。失败留已归属对象清单；unknown生成/推进绝不重发，原owner仅允许可证归属的abort，未清理不释放。

准备回执包含schemaVersion/planHash/原快照hash/文档SHA、原anchor/最终runtimeIdentity、阶段交接证据、world/道路原件与语义读回、逐Actor资产版本/sourceSHA/blueprint/nativeID/位姿速度、环境/μ/动力学回读、frame/time；父receipt已有commandId/Run/fence。平台核全量回执才READY。运行帧和清理回执进入同Run报告，不建第二时钟或归档。

## 文件/测试落点

| 责任 | 落点 | 测试 |
|---|---|---|
| 协调交接 | runtime`mutation_gate/execution_kernel/execution_service`、`interfaces/http/engine_execution*` | 旧用例不变；空准备候选、阶段/线程/旧票据/错hash拒绝；持久化失败UNKNOWN；丢回执同ID重放零native重做；abort/release守卫 |
| 平台冻结与适配 | 新`authoring_execution.py`，`task_domain/main/execution_preflight/simulation_snapshot/gateway_execution/engine_gateway` | 权威闭包缺件/错版拒绝、Task/Run冻结、条件预检、回执缺项不READY、保持原flat anchor与独立activeIdentity、未知只GET |
| 原生事务 | 新runtime`authoring_transaction.py/authoring_backend.py`、现provider/simulation_runtime/bootstrap注入 | 明确SDK句柄复用；spawn失败/超时/蓝图缺失/坐标速度偏差/天气μ动力学恢复失败/未知清理，真实世界写均只同gate和单tick |
| 契约与交付 | 模块schema/机械快照、独立runtime计划验证契约；`tools/carla_import_verify.py`与`tools/editor.py` | 旧文档hash不变；既有未提交脚本先备份合并，改HTTP正式链验证后入两包；主仓外可直接运行并逐项PASS/FAIL |

清单外必须先登记；本机真进程工具证据不能替代CARLA端到端，真机窗口由用户确认后使用隔离世界验证。此文件为实施落点，不是已完成结论。

## 实施中核对的最小落点补充

S3-D06：`gateway_execution.COMMAND_DEADLINE_SEC=1.5`、HTTP客户端2秒、kernel普通命令上限10秒与租约30秒只适用于既有短命令。生成世界和多Actor原生物理准备包含多次同步RPC及准备帧，不能沿用1.5秒后把正常在途生成当失败重试。新增作者初始化90秒、清理30秒、作者租约120秒独立有界预算，普通命令不变；HTTP最多等待1.5秒返回pending，唯一在途操作继续持有slot/gate，真实期限到才unknown。只能GET原命令，不重发生成。初始化晚回不能READY；清理晚回保留原有真实证明后安全释放语义，不授予驾驶权。常量由共享契约机械发布。

S3-D07：`carla_run_archive`、管理端传感器/速度读取和回放核验原先直接取原binding身份，作者换源后将拒绝真实新Actor。保持原绑定及指纹不动，只在完整准备与交接证明通过后采用独立runtimeIdentity，并在同一归档保留原anchor、计划、准备和清理证据；普通路径不变。新增落点`carla_run_archive.py`及其测试。

S3-D08：原官方PID工厂只接受ego冻结算法并自行选lane.next，不能拿来冒充明确NPC路线。最小提取现有官方源码解析及原固定参数helper，新增`authoring_pid.py`纯计算适配，不创建客户端、不写Actor、不推进世界；保持既有0–10千米/小时功能验证范围，显式路线必须原生车道读回一致，不猜分岔。原PID行为及参数保持，未接官方安装时拒绝移动NPC。

S3-D09：计划道路原件SHA与CARLA规范化XML的SHA可能不同。计划新增由平台权威原件计算的semanticSha256，运行时从原件及native readback独立计算并核对；两种真实SHA均保留，禁止把source SHA填成readback。完整四轮μ派生回执要求`aw-hil.native-dynamics/2`；旧质量档案仍兼容原运行路径，作者模式明确未支持。新增作者位姿/航向/初速/天气容差分别0.02米、0.1度、0.05米每秒、1e-4，共享真源发布；既有物理及几何判据不变。超原生轮胎倍率范围拒绝，不以clamp冒充等效。

S3-D10：新增`test_authoring_provider_chain.py`实际组合ExecutionService、Kernel、MutationGate、Provider及Backend，SDK明确使用隔离替身。它发现了helper测试未覆盖的handoff必须位于当前execution上下文的问题，修正为同一native worker/当前ticket上下文内交接。完整初始化、一步运行、停止、释放及未知生成不重试、已知部分失败清理分别核验。接口替身不作为CARLA真机或物理验收证据。

S3-D11：准备前置校验明确未写时，原kernel提前设置的preparationCommandId会阻止release，backend也没有可清理对象。仅在ExecutionNotApplied、零handoff及provider明确无authoring custody同时满足时保存preparationNoWritesConfirmed，允许释放；原命令与初始化记录保留，禁止同ID或新ID重做已受理初始化。未知native写即便零handoff也不适用。

S3-D12：完整bootstrap隔离测试复现了新camera尚未adopt时，旧几何缓存helper从state.camera读到None的问题。helper加可选显式native_handles，作者登记传实际ego/camera/world，旧调用默认行为不变；不提前发布新身份，adopt回调仍零SDK RPC。真机未验。
