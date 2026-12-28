# AI 考试基础能力实施与分项验收报告（最终工作区交付）

本轮已经落地六类对象合同、注册与体检、执行槽、同帧分发、评价归档、控制器影子替换、四车协议和独立 HIL 网关，并取得多组真实 CARLA Run 以及一条真实 Redis 登录后的普通用户 GUI 流程证据。**实现存在不等于考生算法达标；Run completed 也不等于场景语义或质量评价通过。当前 `productionAccepted=false`。**

红灯、原生换道、两次同场景换版本复测已取得最终原件。云控新增真值区域测量及最终独立部署包结果在下文按实际证据说明，未取得的验收条件继续保留。

## 依据、版本与执行边界

任务依据为用户完整实施附件及总规格 V1.2.84 §78.37，需求原文已存于[详细设计](../../technical-design/ai-exam/平台基础能力详细设计-重构实施版-2026-12-25.md)。开工基线记录为 master、HEAD `51b189940e912fc5d62913510ca1732126df641e`，与远程一致，开工工作区干净，见[基线](implementation-baseline.json)。本轮工作仍在原工作区，没有执行 commit 或 push。

源码保留 `modules/<功能>/services/<进程>/` 的自包含工程；新增 `modules/hil_gateway/`，主站仍为 `apps/sim-workstation/`。平台只作身份、任务冻结与网络编排；仿真运行时持有世界唯一写权限和唯一时钟；算法、云控、归档、硬件网关均不能直接写 CARLA。没有开展建模、UE 内容包扩项、140 项动力学扩项或修改 CARLA 服务端 C++。

真实运行使用官方 CARLA 1.0 SDK/服务器。带渲染执行曾发生挂起，保留[原始记录](carla-render-hang.json)；随后原生实验使用 NullRHI。因此本轮 LiDAR、GNSS、IMU、对象状态与控制证据不能代替相机渲染质量验收。透明参考候选只用于协议与运行链实证，不是合格的自动驾驶产品。

## 用户验收项逐项对应

| 用户要求 | 本轮实现与已验证范围 | 仍缺的验收证据或限制 |
| --- | --- | --- |
| 修复正式归档拒绝 sceneScript | 正式原生帧接纳版本化 `sceneScript`，校验 Run、输入 F/确认 F+1、时间；真实归档读回、回放核验与评价关联测试通过 | 内容包/旧资格测试的既有失败保留；不靠放宽归档接纳未知结构 |
| eventReceipts 写读层级一致 | 统一读取确认动作回执，区分脚本意图与真正原生执行回执；行人、红灯和换道事件原件保留 | 事件标签本身不能证明车辆已完成超车或停车；需几何/速度/灯态原生观察 |
| 无碰撞/红灯覆盖不能误判通过 | 缺连续覆盖、水位或正确来源时返回 unavailable/insufficient-evidence，分母为零不补 0 | 碰撞事件流没有原生排空水位，当前规划/端到端整体安全结论仍受此门禁约束 |
| 原生 change-lane | 复用官方车端控制、明确相邻道路车道、真实姿态/横向误差/三帧稳定完成判据；新增超时、路点消失与清理失败路径 | overtaking-06连续三帧确认NPC换道，随后229帧保持目标车道；被测主车静止且无超车完成，主车超车质量仍未通过 |
| 六类对象各自入出参 | `perception/1`、`localization/1`、`planning/1`、`control/1`、`end_to_end/1`、`cloud_control/1`，严格帧头、时限、字段与范围 | 真实 Run 与质量结论见下节；不是六类产品性能全部通过 |
| 输入目录、勾选与冻结 | 22 项目录（19 项候选输入、3 项不可选 GT），类型/必需组合/频率/来源能力校验；任务冻结版本与 SHA，运行只发送所选输入 | 当前精确帧提供者要求 20 Hz；目录上限不是本机所有输入都已提供的证明；未支持输入明确拒绝 |
| 传感器与真值同帧隔离 | 同 `frameId/simTimeSec` 采集引用与真值；二进制字节/摘要核对，GT 只入评价/归档；全栈上游来自候选输出 | 原生目标真值范围为车辆/行人，不声称全世界静态障碍覆盖；不是恶意程序完整 OS 沙箱证明 |
| 单段与组合编排 | 单类、感知→定位→规划→控制、端到端直控/轨迹转控制、云控四车；支持单段规划的明确 `supportAlgorithmIds` | 支持对象全部验合同并归档但 `tested=false`，不算该类已受测；不使用真值伪造支持输出 |
| 多槽与热插拔 | 按 Run 租槽、资源预留/限额、进程所有权与释放；候选冷启动不持全局帧锁；任务间更换版本无需重启平台 | 同一个 CARLA 世界仍一次一个世界执行者，不宣称单世界多任务并写；远端/容器实机性能未验 |
| 运行中控制替换 | 先影子比较、连续稳定、仅下一精确帧的单用令牌；不可变切换账本先归档，再切换新 lease/id/hash；实际 Run 已独立读回 | 当前仅同类型、同输入、同 deadline 的直控输出；物理 HIL 影子通道未获资格时拒绝；非直控对象通用影子对比界面尚未完整交付 |
| 六类评价 | 数值指标、单位/方向/阈值、ROI、匹配范围、原生回读、缺帧/覆盖/版本校验；结果带逐帧引用 | 评价可得出失败或证据不足；不把参考考生低召回、空分母或缺安全观察写成通过 |
| 云控正式四车 | 不可变四车来源、每帧单次云控交换、各车约束→车端控制、软件约束 ACK 和 F+1 原生回读 ACK、审计/abort | proceed/yield/stop 已接；change-lane/非空 targetLane 在约束下发前明确拒绝；已按四车原生真值计算区域采样占用；各区只有一车进入，优先顺序仍不可用，整体云控未签收 |
| 以太网/CAN HIL | 独立网关、设备/固件/软件/映射版本、供电/心跳/故障/联锁、以太网 mTLS、有显式位布局的 CAN 编解码、安全急停和监测 | 没有真实域控制器/电源/线束/台架，物理 HIL blocked；注入 Bus、虚拟设备和模拟 ACK 仅软件合同证据 |
| 故障与恢复 | 真实子进程超时/崩溃/非法输出/坏版本/下线；实际原生拒绝、超时、崩溃归档；同世界新 Run 正常恢复 | 完整原生每种故障的独立 OS 进程退出快照未全部导出；物理硬件心跳中断未验 |
| 普通用户可走通 | 真实 Redis 会话、GUI 登记/体检/读原生来源/发布/冻结/启动/评价/归档/回放索引，20 帧原生单车 Run 成功且清理确认 | 实测为单类控制路径；四车和支持阶段表单通过定向软件测试，不声称全部六类都完成真人/浏览器验收 |
| 独立部署 | 六后端包实际仓库外解压、检查/导入、临时 mTLS 启动；六独立新 venv 按原依赖安装；主站外部独立 build 与 ZIP | 最终服务包须在最后源码变更后统一重打；不把干净导入等同 Linux/Docker/目标主机生产部署 |
| 回放、复测、版本对比 | sealed同Run证据校验、逐帧时间线、公开回放索引与评价持久化；真实同一场景版本两次40帧复测、公开对比接口与页面入口；影子切换另按两版本评价 | 两次复测使用相同参考源码、不同声明版本，只证明工作流；六类矩阵/独立图形回放器及算法性能提升未证明 |

## 六类及组合真实 Run：执行结果与评价结论分开

原始 Run 来源与摘要见[原生运行索引](native-run-index.json)。索引是一个采集时点快照，后续 shadow、故障和移动红灯分别以各自独立读回文件为准。下面只引用已经实际存在并核对的证据，不合并失败尝试成一个成功 Run。

| 类别/组合 | 原生 Run 与帧数 | 实际读回及评价 |
| --- | --- | --- |
| 感知／行人横穿 | `208204c1-4f30-454d-8255-4a5a784b55ba`，160 帧，原生帧 10096248–10096407 | completed，清理确认；160 个 LiDAR 引用/独立字节核对通过，合计 3,605,952 字节。行人位移 6.0477 m，跨越冻结主车朝向中心线，160 帧均在冻结 ROI。TP27/FP334/FN133、recall0.16875、precision0.074792、位置 RMSE0.263289m，考生 recall 未达冻结阈值，评价 failed。这里的横穿线不扩大为已独立核验的 OpenDRIVE 精确车道中心线。[证据](stage1/actual-perception-crossing-160-evaluation.json) |
| 定位 | `f5817dfd-d3a6-4c83-b885-a1f8f3588fe3`，40 帧 | completed、清理确认；response1、P95延迟3.8968ms、位置 RMSE约2.8175e-9m，冻结指标 complete/passed。此为当前静止、理想原生 GNSS/静态投影工况，不能推广为有噪声/漂移/定位丢失恢复精度达标。[证据](stage1/actual-localization-01-evaluation.json) |
| 规划单段 | `b39e28d6-8465-4e65-96c0-767fcd368ae7`，60 帧 | completed、清理确认；感知只作支持阶段 `tested=false`，60 个 LiDAR 引用核对；规划 response1、P95延迟5.7409ms。碰撞连续覆盖缺水位，整体 insufficient-evidence/inconclusive。[证据](stage1/actual-planning-01-evaluation.json) |
| 控制 | `3c1963f6-3a0a-46d9-b724-84e8d305fdd2`，60 帧 | completed、清理确认；response1、P95延迟4.2512ms、速度跟踪 RMSE0.599334m/s、原生应用延迟1帧，已冻结指标 complete/passed；不代表所有控制工况通过。[证据](stage1/actual-control-01-evaluation.json) |
| 端到端直控 | `acd6e27f-b5a9-46dd-9560-c9eb9145be92`，60 帧 | completed、清理确认；60 个 LiDAR 引用/1,354,448字节核对，P95延迟14.2356ms。碰撞连续覆盖缺失，整体 insufficient-evidence，不能由低延迟推导驾驶安全。[证据](stage1/actual-end-to-end-01-evaluation.json) |
| 感知＋定位＋规划＋控制全栈 | `e4178e80-5846-49a9-ab5d-3e1b9e1b3c99`，60 帧 | 四阶段同帧完成、清理确认、60个引用核对；各阶段 response1。该工况 ROI 无真值目标，recall分母为空；规划碰撞覆盖缺失，整体 inconclusive，未伪造全栈质量通过。[证据](stage1/actual-full-stack-01-evaluation.json) |
| 全栈最终复验 | `e074b241-b6a9-471e-81ac-aac5df017fb5`，100帧，原生4943584–4943683 | completed、清理确认；frozen、sealed、100份原始帧及100个LiDAR blob的URI/长度/SHA独立核对，合计2,254,192字节。定位和控制在冻结指标下passed；感知recall仍空分母、规划仍缺碰撞连续覆盖，algorithm/overall均inconclusive；本题无script，scene不适用。[最终独立评价](stage1/actual-full-stack-02-evaluation.json) |
| 云控＋四车端控制 | `89c38fd6-f1ea-439c-9cf7-f8a2eede8e44`，40 帧 | 四车正式输出、双阶段 ACK 与 F+1 原生控制回读，清理确认；云控P95延迟9.3437ms、ACK比率1，各车速度 RMSE约0.680m/s。冲突数/优先顺序缺连续原生覆盖，云控整体 inconclusive；未证明冲突场景调度性能。[证据](stage1/actual-cloud-four-01-evaluation.json) |

早期感知尝试的场景字段缺失、源哈希帧预算、出生位姿、原生物理回读、Windows `SYSTEMROOT` 被子进程环境过滤导致 SSL 初始化失败、未确认控制回读和清理失败均保留在索引/复现文件中。修复没有提高位姿容差、跳过权限或把失败文件覆盖成成功。原生 spawned Actor 的注册帧、制动稳定准备帧单独标为 `formalExamFrame=false`，正式帧数不包含这些准备帧。

## 场景专项、异常及热替换证据

### 红灯急停与超车

初次红灯 Run `0d2be279-530f-4072-ae06-d8f91e6c1300` 完成120帧并确认借用原生灯恢复，但存在主车没有形成所需运动工况的限制；不能把“红灯存在且未闯线”当作运动中急停验收，见[初次结果](stage1/actual-red-light-01-evaluation.json)。

移动红灯第三轮 `55df425c-15cd-4bf6-9910-902c3f70e0f3` 完成240帧、清理确认。独立逐帧核对最大主车速度0.871645m/s；输入帧176114以0.828372m/s触发设红，原生176115确认红，规划本帧目标速度0、控制 brake1、176116回读一致，176118出现原生停止线前停车回执。但实际停车位置距线9.213309m，冻结阈值8m未满足，且碰撞连续覆盖仍缺，不能整体通过。[原生复核](moving-red-03-native-review.json)、[评价](stage1/actual-moving-red-03-evaluation.json)。

最终移动红灯第六轮 `d0036e8d-5616-403d-abd7-cd75ccff31b6` completed320帧、清理确认。独立核对frozen、sealed、全部320份原始帧及320个LiDAR blob，7,700,800字节；冻结原生包围盒摘要、车辆前沿投影和停止线跨度逐帧复算与原生覆盖一致。green20帧/red300帧，最大确认车速1.675156m/s；7006951确认红，7007057原生停车，车前沿距线1.855151m、跨度投影0.499703。冻结required规则“红灯违规0”与“停车距离≤8m”均passed，sceneVerdict=passed；碰撞连续覆盖仍缺水位，algorithmVerdict与overall仍inconclusive。原灯组时长恢复已读回，原生SDK无elapsed-phase setter因此未声称恢复相位。[最终独立评价](stage1/actual-moving-red-06-evaluation.json)。

超车第二轮 `d00e81cd-4bff-4c78-b02d-5790f9118731` 虽 completed240帧，却没有 `change-lane-complete`，车道读回仍是原车道，因此不作为换道/超车通过。[独立复核](overtaking-02-native-review.json)。后续 overtaking-03/04/05暴露错误路点分支、确认帧消费与清理、当前车道为空等真实问题，其中04清理未确认，05虽原动作失败但清理已确认。运行时已补原生相邻 waypoint、确认时钟先消费及车道动作必须原生完成，测试不再用时间到期冒充换道完成。

最终超车场景第六轮 `f87fbdae-7f76-49f4-9d75-0add4b8442ab` completed400帧、清理确认。NPC在原生1473367–1473369连续3帧读回road5/lane2，1473369才发出`change-lane-complete`；完成后229帧仍保持原生目标车道，动作完成后不会自动切回原source route。但被测ego最大速度0、超车完成事件0，因此这次只证明NPC换道执行与持续控制，未通过被测主车超车质量。[最终原生复核](overtaking-06-native-review.json)。

### 原生拒绝、超时、崩溃与恢复

实际 `362a1a10-5729-40f4-8ca6-2eb2a2329fa5` 在3个已归档帧后明确 rejected，失败帧只入 incident，没有补成成功帧；随后同世界 `84556def-f985-462e-afa4-42529b295880` 完成40帧且两次清理确认，见[同世界恢复对照](stage1/actual-recovery-pair.json)。

崩溃 Run `a500f7dc-1af9-4a9b-aeb4-d09d1f2e243a` 得到 crashed、output=null、精确本帧 safe-stop 回执，原生停车/销毁/恢复确认。初次超时因网络读取预算先到而只有 exchange-unconfirmed，被诚实记为缺服务错误回执，见[失败对照](stage1/actual-failure-pair.json)。修复仅给错误回执传输增加0.5s，候选冻结 deadline 与迟到正常控制拒绝门禁不变。

最终超时 Run `b1382a53-0522-47f8-9712-7db380fc197a` 在第4个业务帧被服务 timeout 拒绝，已归档3帧，输入 deadline2000ms、实测2019.6936ms取得错误回执，output=null、本帧 brake1、原生下一确认帧制动、清理确认；评价因帧数未完整观察仍为证据不足。[证据](stage1/actual-fault-timeout-03-evidence.json)。原生归档没有单独导出所有 OS 子进程退出快照，不能将 runtime cleanup 字段扩大为该外部证据。

软件故障验证另涵盖真实子进程无限等待、`os._exit(23)`、转向2越界、control/2不兼容、ready后kill/offline、重新体检/租新槽恢复，及HIL注入总线心跳中断急停；范围与日志见[故障报告](stage1/failure-paths.md)。物理 HIL 心跳与急停仍未验。

### 运行中影子替换

实际 Run `4399150c-f701-4aeb-9499-240916cf2a8f` 完成100帧并清理确认。原版16帧、新版84帧，原生帧17636732生效，稳定观察3帧。原不可变 frozen 保留；账本事件保存两版id/实现版本/配置哈希、相同输入、稳定策略、active/shadow输出摘要，归档核对影子暖机连续帧和prepared生效帧。评价分别给原版/新版指标，均仅针对已冻结控制标准 complete/passed。[实际独立核验](stage1/actual-shadow-control-01-evaluation.json)。

替换操作需要现有服务凭据之外的独立 `AW_HIL_EXAM_SHADOW_TOKEN_FILE`，浏览器不接触该密钥。候选预热/文件摘要操作移出全局帧锁，资源在预热前预留，阻塞冷启动不会阻止已有活动帧或超售执行槽。归档未确认、摘要错、令牌错/重用、跳帧、候选不平滑、超时或提交回执不确定时不会将旧输出标为新输出；已知候选资源会释放并由唯一原生写者进入停止路径。

## 普通用户 GUI 与身份

用随机临时用户及运行凭据摘要，真实 Redis服务签发/校验token；没有注入前端身份、mock登录、固定admin密码或把token放URL。隔离平台、生产考试控制器/运行时、真实SDK、真实mTLS算法/归档和Vite监听使用外部私有数据目录，运行后全部关闭。

浏览器实际完成“登录→登记中文名称控制实现→固定帧体检→读取原生来源→选出生点/蓝图→发布不可变官方场景→填路线/阈值冻结任务→启动→completed→评价/归档/回放索引”。Run `9dc977a3-c5c5-40a8-9466-d32ff9ec3d4a`，20帧，原生14141928–14141947，冻结摘要 `a218733053dc6c1dff2d66e1725c3bb600ac41bac82b43ed96ea685993db986d`，清理确认、unknownNativeWrite=false，主车脚本route为空而任务route保持两个实际地图点。[浏览器HTTP记录](ui/browser-report.json)、[精简Run摘要](ui/run-summary.json)、[完成截图](ui/completed.png)。

真实浏览器暴露并修复两处mock测试未捕获的问题：频率20Hz因min0.1/default step1触发原生表单阻断，改为step0.1；算法显示名称错误使用ASCII身份校验，中文名称被422拒绝，现显示名称允许有限文本而ID/实现版本继续严格校验。新增表单有效性、中文名称与控制字符负例。

页面还提供单段支持对象、四个实际出生点的四VUT发布、显式优先顺序/冲突区坐标、感知ROI/类别、指标阈值、影子接入/申请/取消。相关字段通过定向UI/API测试；本次真实浏览器只验单段控制路径，不将这些软件测试算成全部GUI业务验收。无冲突区域会明确提示缺证据，未核验车道不提供任意换道ID。

同一已发布场景版本可选择新已体检对象重新冻结并运行；页面新增“对比 Run ID”和“读取版本对比”，显式读取两个Run的可比性、条件不一致原因、版本评价、场景规则与指标差值，原始JSON完整展示。读取不启动Run；权限错误清除先前结果。该入口已通过组件/API测试，尚未另做对比按钮的真实浏览器流程。

实际同场景版本复测为Run `ad5b35cc-99b9-47cd-8e6b-1c6a7907f896`与`446ffa35-9df3-4a62-b535-1a96d25e6f48`，各40帧、completed且清理确认；场景版本`1b94e340-9e66-4eb3-941c-cd17f2791c2f`及完整考试条件相同，原frozen保持不变，独立重新计算的对比与发布文件一致。声明版本分别`comparison-reference-1/2`，实现使用同一份参考源码，因此两次冻结控制指标passed和差值不构成算法提升结论。公开鉴权路由以真实sealed归档返回200/comparable=true；该路由验证使用隔离principal fixture，真实Redis登录仍由前述单Run GUI证据覆盖。[独立复核](stage1/actual-version-comparison-review.json)、[完整对比](stage1/actual-version-comparison.json)、[公开路由读回](stage1/actual-version-comparison-public-readback.json)。

## 部署、依赖与模块归属

完整后端工程仍在功能模块内部，每个工程保有自己的API、业务、契约、测试、配置、check/package入口；部署登记在 `modules/processes.json`。HIL实际路径 `modules/hil_gateway/services/hil-gateway`，18107，运行ZIP排除`.source-checkout`/测试/本机数据；源码打包入口依赖仓库发布器，运行ZIP只承担运行/检查，不声称能再次从缺失仓库打包器打包。

实际构建platform/gateway/algorithm/archive/cloud/HIL六ZIP，仓库外新目录解压，全部`deploy/check.py`和隔离入口导入通过，平台完整app/考试/HIL facade也在私有数据环境导入；独立mTLS算法→归档往返、云控双ACK、HIL空设备目录可启动，旧签名云控mTLS回归也通过。这些没有读生产数据，不作真实硬件或云端目标主机验收。

补充实际TCP回环mTLS考试gRPC单项验证：`tests/test_exam_grpc.py`通过3项及6个subtests，使用真实`/aw_hil.exam.v1.Algorithm/Infer`服务端验证registry体检/通道重建、lease暖机、同帧收发、版本/帧错误、deadline取消与channel释放，并拒绝无客户端证书/错误Bearer/错误考试版本。没有mock channel，仍只是固定协议样本；后续使用本机已有不可变Redis镜像中的BusyBox awk协议夹具完成真实容器测试，没有下载或构建镜像；它不代表产品算法质量。路线、JSON字节契约、metadata和资源边界见[算法工程README](../../../modules/algorithm_center/services/algorithm-service/README.md)。

该组原始日志见[grpc-adapter-final.txt](stage1/grpc-adapter-final.txt)。

另外建立六个无system-site-packages的新venv，按各服务原固定requirements安装并`pip check`/导入。先恢复519个实际缓存wheel，离线缺colorama/coloredlogs等时保留失败，获授权后仅向外部wheelhouse补下载，再按`--no-index --find-links`安装成功；六包最终均成功，没有更换requirements版本。[依赖结果](deployment/fresh-dependencies.json)。CARLA SDK仍须部署时按服务器精确匹配，未用PyPI不匹配版替代。

主站加入版本复测对比后的29项关联测试、类型检查、Vite平台构建输出到仓库外独立dist，`workstation.zip`为7,544,454字节，SHA256 `a0dcc07a3e0521d3585bc18201916be696066a6ab96d60b81fc4faaab26863e8`。[制品记录](deployment/workstation.json)。本仓库原有tracked dist/index.html及两CSS按HEAD字节恢复，源码变更不借旧dist冒充新构建。

最终六个后端ZIP已按稳定源码及九份release manifest重建，仓库外全新目录解压；`deploy/check.py`、六个既有独立fresh venv的完整指定导入、`pip check`、平台完整app导入和提取包mTLS均通过。最终包SHA、成员数、manifest/shared摘要和限制见[final-packages.json](deployment/final-packages.json)。这仍是部署与协议证据，`productionAccepted=false`。

## 真实容器适配与资源修复

使用本机已安装的 `redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe`，以BusyBox awk作为透明NDJSON控制协议样本，真实Docker完成4项测试且0跳过。实测体检/容器重启、同注册两任务并行lease与不同Run/帧隔离、错帧、超时和清理；实际inspect核对network none、rootfs readonly、CPU/内存/PID限额、cap-drop及no-new-privileges。发现同注册容器名冲突与匿名卷残留后，修复为每adapter独立UUID名与仅清理所属容器的 `docker rm -f -v`；最终容器及匿名卷均由adapter移除，无夹具代清理。[原始证据及范围](stage1/container-local/report.md)保留修前发现与修后结果。

该镜像自带匿名可写 `/data` 卷，rootfs只读不等于所有卷只读。以上证明当前主机和此不可变协议样本的适配/生命周期，不证明恶意镜像安全、生产模型或容器CARLA闭环性能。相关registry/故障/影子组27项及6子测试通过。CAN另补真正TX/RX六字段映射（含contractVersion和deadlineMs），旧四字段布局明确拒绝，16项及21子测试通过；物理HIL仍blocked。

## 最终四车真值测量与硬件证据链

四车第二轮 `e606cbf2-95c1-4f87-895c-73119c40cc78` 完成140帧、四车控制回读与清理确认。四车各行驶约4.2米，冻结的四个真实车道前方区域各有一车在原生帧13874610进入；20Hz车中心采样共同占用episode为0，每个区域不足两车进入，优先次序保持unavailable。ACK比率1.0并不使整体通过，整体仍inconclusive。[逐帧真值/封存复核](stage1/actual-cloud-four-02-truth-review.json)保留位置范围、区域、进入帧、560条车帧引用与测量局限；四区分别接近段，不冒充共享路口冲突压力工况。

HIL原始设备六字段帧头、输入/输出信号、硬件状态、温度/电压/故障/心跳、映射摘要及急停回执已贯通gateway→adapter→registry→归档。成功与拒绝原件均按冻结device/map/config校验；超时缺读回保存null，缺设备急停ACK保持false。[证据链报告](stage1/hil-evidence-and-evaluation-revisions.md)含真实本机mTLS协议链与慢超时测试，但协议设备为明确软件样本，不改变无物理域控/台架的blocked结论。平台新判卷按内容SHA保留不可变revision，历史frozen/frame/旧评价不被覆盖。

## 测试记录与已知门禁

测试按修改与引用关系选择，没有用大量无关测试充数。以下组互有重叠，不累加为总测试数；旧报告中的“实际Run尚待采集”只描述当时，当前真实Run以本报告引用的独立文件为准。

| 修改/检查范围 | 已执行结果与来源 |
| --- | --- |
| 三缺陷及六类评价核心 | 73 passed、39 subtests；[原始日志](stage1/platform-stage1-and-six-evaluator.txt) |
| 云控新旧合同、评价与证据回归 | 95 passed、55 subtests；[日志](stage1/platform-evaluator-and-cloud-final.txt)；后续独立mTLS云控组23/16，见[日志](stage1/cloud-tls-final.txt) |
| 归档精确帧/四车/切换账本 | 55 passed、16 subtests；[日志](stage1/archive-evaluator-switch-final.txt)；支持阶段与匹配边界后57/16，见[日志](stage1/archive-evaluator-support-final.txt) |
| 正式对象故障、CAN/HIL/Ethernet相关 | 20 passed、21 subtests；[日志](stage1/failure-paths-final.txt)；错误回执传输追加4项见[日志](stage1/timeout-receipt-tls-final.txt) |
| 算法注册/适配器/槽/影子/环境/显示名称 | 最后完整组22 passed、2 subtests；stopLines结构追加定向1 passed。源码与命令回执对应本模块`tests/test_exam_registry.py`，不把其协议fixture当Run |
| 前端考试页/API/原算法页/路由 | 加入两Run版本对比后最终4文件29 passed，类型检查/独立构建通过，见[制品记录](deployment/workstation.json) |
| 最终独立边界复核 | 控制器3s/JSON/default-disabled/auth、信号、原剧本、切换集成8 passed；输入隔离等5 passed；最新平台任务/facade21 passed，见[复核](independent-boundary-review.md) |
| 官方原生/来源/事务/运行时较宽组合 | 最终较宽组262 passed、42 subtests、1 failed；[原始日志](stage1/runtime-final-combined.txt)。失败为既有content-pack资格测试返回unknown，原HEAD实现对照同失败；未改断言，不称全量门禁通过 |
| 最后平台合同/任务/鉴权/云控真值/版本对比 | 77 passed、31 subtests；[日志](stage1/platform-final-combined.txt) |
| 最后原生集成/传感器预检/控制器/复测工具/灯计时 | 59 passed；[日志](stage1/runtime-final-integration.txt) |
| 最后独立制品隔离导入/白名单/可重现ZIP | 11 passed、770 subtests；[日志](stage1/package-regression-final.txt) |
| HIL完整原件/慢超时/六字段及状态一致性 | 43 passed、19 subtests；[日志](stage1/hil-evidence-metadata-final.txt) |
| 云控原生真值几何与原评价器 | 31 passed、31 subtests；[日志](stage1/cloud-conflict-truth-and-evaluator-final.txt) |
| 真实Docker协议/同对象并行/生命周期 | 4 passed、0 skipped；[JUnit](stage1/container-local/results-fixed.xml) |
| CAN实际编码六字段负例与设备生命周期 | 16 passed、21 subtests；[日志](stage1/can-header-six-final.txt) |
| 最终提取包mTLS复验 | 2 passed；[日志](stage1/extracted-mtls-final.txt) |

本轮明确未解决/未验收边界：

1. 感知透明参考考生的真实横穿召回失败；需改进考生或采用真实被测算法后按原场景/阈值复测。
2. 碰撞事件无原生drain watermark，规划/端到端整体安全结论不能通过；云控已有真值几何测量，但尚无共享冲突区多车先后进入的真实工况，优先顺序仍不可用。缺失数值不能补零。
3. 超车06的NPC换道完成与持续保持已实证，被测主车静止、无超车完成事件，主车超车质量未通过；移动红灯06原8m阈值通过但仍缺碰撞连续覆盖，不能以completed扩大为全部安全验收。
4. gRPC已完成真实本机TCP mTLS协议验证；跨主机gRPC与真实考生、容器已用本机不可变Redis/BusyBox镜像完成协议实测，但产品模型、跨主机与目标GPU资源尚未完成同等真实Run。缺环境blocked不代表算法能力验收；ROS/TCP/C++需经明确适配器，未新增旁路。
5. 无真实域控/台架，物理以太网/CAN、供电/急停联锁/温度电压与故障注入验收blocked。python-can和实际设备位布局须明确配置，不自动猜DBC或硬件参数。
6. 未证明恶意候选完整沙箱、长时间高并发容量/压力、相机画质、所有六类GUI、全部同场景多版本复测/图形对比；内容包/旧扩大范围失败继续保留。
7. 新venv与Windows干净目录成功不等于Linux/Docker/四台目标主机已上线；生产凭据/网络/硬件部署仍按既有门禁。

后续签收必须使用最终源码/制品摘要和相同不可变场景、算法、阈值，补齐上述具体证据后逐项判定。本报告不更改验收标准，不签署生产通过。


逐Run原始archive/frozen/result、传感器blob及独立核验报告已汇成[证据包记录](deployment/evidence-bundle.json)，交付ZIP内INDEX逐成员提供SHA256，排除私有凭据和依赖环境。

最终源码摘要见[工作区记录](final-source-state.json)。21个完成原生Run已用最终判卷源码重新计算，算法/场景/总结果及原档案摘要见[最终评价索引](final-evaluation-index.json)；各早期报告保留其当时的scorer摘要，不覆盖历史证据。
