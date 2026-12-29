# 需求映射表 (docs/requirements-matrix.md)

## §78.50 / V1.2.98 · 根 BAT 直接编排

| 用户要求 | 本轮范围与验收状态 |
| --- | --- |
| 完整启动逻辑直接放根 BAT | `start_all.bat` 直接负责参数、互斥、停止/释放判断、准备顺序、进程启动、就绪/失败、日志和浏览器；最终源两轮普通启动及健康检查通过 |
| 删除两个旧总入口 | 删除 `deploy/windows/start_all.py` 和 `restart_services.ps1`，不得保留兼容转委派或改名总编排器；由本轮文件/调用关系检查确认 |
| helper 保持单项职责 | BAT 内联 PowerShell 仅OS锁/单进程操作；Python 仅配置/依赖、一次业务请求或只读原生探测，应用/引擎启动命令在 BAT；185项/178子测试、调用方另10项及只读审查通过 |
| 保持既有停止、身份及证据门禁 | 八应用端口每次全换PID、CARLA/Redis/世界保持、341历史/35受保护文件SHA相同；PID/创建时间/新listener保护、forced-unconfirmed及凭据边界通过定向测试 |
| 新入口单独验收 | 两轮真实普通启动与检查exit0，现场并发启动被锁拒绝；[本轮报告](verification/bat-startup-20261228/report.md)列完整结果，活跃Run/实际跨版本/工作站恢复未实测，productionAccepted=false |

## §78.49 / V1.2.97 · 每次启动先停旧服务

以下为历史实现与验收记录。完整编排的技术归属由 §78.50 替换，原报告保留；其中通过项不能作为新根 BAT 的验收结果。

| 用户要求 | 实现与验证 |
| --- | --- |
| 不因旧服务占口/配置不同卡住 | BAT→PowerShell先结束5173/8010/8000/8001/18101/18102/18107/18106，再初始化；不依赖旧revision或receipt授予停止权限 |
| 运维入口负责生命周期 | PowerShell持重启锁至Python初始化退出；Python只准备环境/应用并调用既有Run停止/归档回读协议；直接Python正常入口同样转委派 |
| 保留引擎、Redis及真实证据 | 保护2000/6379及自身PID；旧Run尝试清理，失败明确forced-unconfirmed、持久占用/原件不清除；不声明原生恢复成功 |
| 检查/帮助/仅引擎模式不停止服务 | 早期绕过重启/捕获/停止，关联回归覆盖；进程竞争与PID复用不追杀后继 |
| 回归与实际验收 | 84项/30子测试及独立审查通过；最终两次BAT实际重启退出0/八服务每次换PID/CARLA与Redis及341历史、35受保护文件保持；--check退出0且无PID变化。[报告](verification/startup-restart-20261228/report.md)。仅空闲重启实测，活跃Run未外推，productionAccepted=false |

## §78.48 / V1.2.96 · 缺口一同版本制作通道（实施中）

| 要求 | 当前状态 | 验收门禁 |
| --- | --- | --- |
| 原生官方地图/Actor进入独立编辑器 | 真实native目录及位姿标记已部署，普通operator实际选图/精确蓝图/出生点并编辑；无假GLB/道路 | [源码独立审查](verification/editor-formal-closure-20261228/source-independent-review.md)、真实UI截图 |
| 原编辑器保存发布版本正式Run | 原SID b722…/v2 e613…保存发布预检冻结启动已走通；650a…与ee983…均0正式帧初速准备失败，未通过正向Run | NPC冻结2、native物理步后1.710071，原0.05严格拒绝；须修初始化后新任务同版本/seed正式评价归档回放 |
| 未验证自制资产完整冻结负例 | native ego+现custom灯完整保存/显式发布scene18009594…/v2 9d0…；页面预检与冻结阻断、补充HTTP422；同scene task/Run0 | quality_review_missing明确下一步，资格原件不改；仅负例通过，不代表自制内容生效 |
| 来源与标线门禁 | native内容寻址/真实目录/拒customID冒名已实现并审查；标线明确not_integrated | 旧封存不改，标线依赖不忽略；缺真实标线原件仍未验现场实物负例 |

当前新入口已部署并完成三次真实准备失败取证；第三178474…已确认原生空挡仍为1.71007144645，0正式帧、failed/封存/回放阻断/清理一致。候选23文件348项/74子测试和独立源码/包检查通过，未解决实机初速；F+1正式自动挡交接实机未到达。尚无正向正式帧及同Run回放通过，gap1Accepted=false。新增冻结真实准备段需模型/合同决策，按AGENTS.md第38行批准后才实施；[待决策范围](verification/editor-formal-closure-20261228/initialization-contract-decision.md)。缺口二已通过；三/四待本项完成，不做内容包支线。[当前报告](verification/editor-formal-closure-20261228/report.md)、[证据目录](verification/editor-formal-closure-20261228/)。productionAccepted=false，未提交推送。

## §78.47 / V1.2.95 · 缺口二普通用户与真实轨迹回放（当前通过）

| 要求 | 当前结果 | 证据 |
| --- | --- | --- |
| 真正普通平台身份登录/自有版本/冻结/正式启动 | operator06cadef7…标准表单登录、文件导入、native发布自有精确版本，三新Run200；读取admin私有Run403且旧结果清除 | [完整报告](verification/business-closure-20261228/business-closure-report.md)、[身份审计](verification/business-closure-20261228/identity-setup-review.md) |
| 已知真实事件丢失且无其他碰撞正证据 | c275e34e…108帧几何0/已交付0/missing1，整体inconclusive、scene blocked，不按0通过 | [三Run物理与评价审计](verification/business-closure-20261228/operator-three-run-independent-review.md) |
| 窗口内真实迟到翻转 | 0077dc5e…原始F1603136657、交付658、截止659；原暂定no-collision-observed/final=false→failed，完整性不足保留 | 同上及[新机器索引](verification/business-closure-20261228/evidence-index.json) |
| 页面评价与归档同Run一致、真实可播放回放 | 3页面评价与immutable revision/纯复算精确相同；3轮完整38页296帧播放/末帧自动暂停/逐帧/定位/切Run，17DOM/63PNG独立核验通过 | [视觉回放审计](verification/business-closure-20261228/visual-playback-independent-review.md)、[截图](verification/business-closure-20261228/browser/screenshot-index.json) |
| 不退化/构建/交付/顺序 | simulation264+74subtests、archive135、platform270+34subtests、前端81、types/隔离构建/ZIP通过；gap2Accepted=true，继续gap1，productionAccepted=false | [实现与命令](verification/business-closure-20261228/implementation-report.md)、[回归](verification/business-closure-20261228/backend-final-regression.json)；未提交推送 |

下方记录保留历史时点；旧admin截图仍明确非普通身份，既有gap1/3/4历史局部成功不据本轮追认整体闭环。

## §78.46 / V1.2.93 · 运行生命周期优化第一切片

| 要求 / 风险 | 本轮结果 | 未验与边界 |
|---|---|---|
| 同Run再次启动须写世界前幂等 | 一次性archive持久claim；同执行/不同执行重试均不再许可；真实39103779完成后同进程及重启后重试原件SHA、executionId和80帧不变 | 原任务/冻结/帧/seal不重写，失败重测须新冻结生成新Run |
| 服务重启后可读真实执行与已提交进度 | 版本化execution状态、平台所有权校验后严格只读回退；旧未封存保守待核；真实三服务重启后completed/released及评价一致 | 不用缺记录或0帧推断从未写世界，不自动清未知残留 |
| ACK未知不能重复native写 | claim/append/seal/finish未知只读对账；丢append ACK记录acknowledgedFrames/真实提交数；软件故障用例及真实临时mTLS通过 | 活跃native进程强杀后的自动恢复未实现/未正式验证 |
| 世界占用与释放、急停可用 | OS跨进程准入竞争仅1许可；六项恢复原值读回/无参与者/精确seal才release；4类远端查询阻塞并发急停通过 | 既有单simulation写进程约束保持，不宣称多gateway legacy原子仲裁 |
| 回归及当前源交付 | simulation264/74subtests、archive135、platform260/34subtests、transport/package14/777subtests、UI28；3新后端包仓库外检查过 | [报告](verification/run-lifecycle-20261227/report.md)、[证据](verification/run-lifecycle-20261227/evidence-index.json)；目标部署/长稳未代验，productionAccepted=false，未提交推送 |

## §78.45 / V1.2.92 · 缺口二最后三项（当前验收）

| 要求 | 当前证据 | 状态与限制 |
|---|---|---|
| 已知丢失、无几何和其他正证据须不足 | Run c3a752ff-468a-4271-b4fb-253b65326dd4：108f，geom0/accepted0/missing1，整体inconclusive | 正式分支通过；静态原生建筑事件，OBB范围为全部冻结参与者 |
| 窗口内真实迟到翻转 | Run 029bc076-607c-48f3-a68b-8f2096b5bb82：F8497发生、F8498交付、F8499截止（完整帧见报告）；运行时checkpoint首次在实际交付帧转failed | 正式分支通过；翻转前是final=false暂定，无伪造passed |
| 原件、几何、判定、封存回放同Run | 三个新108fRun独立审计，108/108 mandatory/SAT、源/帧/hash/封存/评价/输入隔离/F+1控制均匹配 | [新索引](verification/four-gaps-20261225/gap2-final/final-evidence-index.json)、[独立审计](verification/four-gaps-20261225/gap2-final/final-independent-review.md)；物理/控制及原生事件归一化一致 |
| 真正普通平台用户登录→场景任务→启动或查看→评价证据→回放截图 | 本机Playwright真实读取七Run且页面评价精确一致，38截图 | 未通过：实际平台admin角色，runRole operator不能代替普通账户；已请求新增operator授权，管理员截图不计验收 |
| 回归不退化、报告及生产门禁 | simulation170、archive90、platform192/34subtests、UI28通过，类型及构建通过 | [当前交付报告](verification/four-gaps-20261225/gap2-final-closure-report.md)；缺口二仍未齐，不进缺口一，productionAccepted=false，未提交推送 |

## §78.43–78.44 / V1.2.91 · 缺口二当前验收（2026-12-27）

以下为当前状态；下方V1.2.89及更早记录保留历史范围，旧单路drain前提不用于新双路任务。缺口二未验收，不进入缺口一；`productionAccepted=false`，未提交、未推送。

| 要求 | 当前实现与正式证据 | 未闭环/边界 |
|---|---|---|
| 冻结期望来源、几何来源/膨胀/阈值、seed，事件源不进每帧分母 | 新策略冻结；7个正式Run seed29001，独立逐帧/摘要复核无错误；[Run索引](verification/four-gaps-20261225/gap2-formal/formal-injection-index.json) | 零碰撞仅限离散快照中的冻结参与者OBB，不外推地图全碰撞或帧间扫掠 |
| 连续完整零碰撞与碰撞失败 | 新80帧零碰撞Run passed；新基线180帧、85接触帧failed；此前两轮80帧及400帧真实记录保留 | 正碰撞可同时完整性不足；不将运行completed当评价通过 |
| 窗口内/超限迟到 | delay1/grace2正式Run接收并failed；delay4超限正式Run failed+不足 | 仅事件迟到导致终判翻转的独立正式场景仍待证；当前已有几何正证据 |
| 已知丢失留痕，几何正仍failed，无独立正证据须inconclusive | 正式drop missing1、接受173，仍failed+不足；分离/重叠软件集成通过 | 当前Run仍有其他正证据；整段无独立正证据的正式负例未验收 |
| 相同重复去重与冲突重复不足 | 两类真实注入正式Run均完成；相同接受数174同基线，冲突副本仅诊断且不足 | 真实碰撞失败保留，不用冲突副本伪造原生接触 |
| 普通用户登录→任务→启动→评价→回放，页面与归档一致 | [手动步骤](verification/four-gaps-20261225/gap2-browser-acceptance.md)及[截图清单](verification/four-gaps-20261225/gap2-browser-screenshots.json)已就绪 | 工具URL校验强制停止；58截图槽全pending、实际0，页面/归档一致性未验证 |
| 109+69回归不退化，报告真实范围 | simulation134、archive69、关联平台163、UI25 passed；类型与构建通过，[当前报告](verification/four-gaps-20261225/gap2-formal-injection-report.md)列出配置、原件、判定与路径 | 软件测试不替代正式负例和页面证据，各测试子组重叠不累计 |

> 当前依据：根目录`PRODUCT_SPEC.md` V1.1.0及用户2026-12-03提供的招标DOCX。下方旧阶段记录保留原验证范围，不代表招标全项验收。状态：✅ 已实现并验证 / 🟡 部分实现 / ❌ 未实现（后续阶段）。

## §78.37 / V1.2.84 · 六类 AI 考试（2026-12-25 进行中）

| 用户附件需求 | 当前证据状态 | 对应验证与限制 |
| --- | --- | --- |
| sceneScript 正式帧、回执层级、无覆盖不可判零 | 软件修复及失败复现/回归通过 | [证据链报告](verification/ai-exam-20261225/stage1/platform-evidence-and-evaluation.md)，修复前3失败与最终73项/39子测试；未代替CARLA正式Run |
| 六类合同、输入勾选、真值隔离、注册体检、执行槽与同帧组合 | 已实现软件入口与合同测试，正式六类闭环未齐 | 独立algorithm/simulation模块；严格Run/车辆/帧/时限，夹具或进程体检不代表原生六类通过 |
| 同帧传感器/原生真值、官方场景、原生换道/灯恢复 | 生产代码及门禁已实现，原生实测进行中 | perception-01..09保留真实失败；09准备/采集已推进，算法TLS失败，0归档运行帧、清理已确认；NullRHI相机未验 |
| 六类按真值评价与帧级追溯 | 纯计算和缺证据门禁通过 | [评价报告](verification/ai-exam-20261225/stage1/platform-evidence-and-evaluation.md)，ROI/最大基数一一匹配/定位误差恢复/控制追踪/缺覆盖；没有自选默认验收阈值 |
| 规划单段、支持阶段与完整横穿感知 | 规划60帧/横穿160帧实际执行归档，前者inconclusive、后者质量failed | [规划](verification/ai-exam-20261225/stage1/actual-planning-01-evaluation.json)只评分tested规划，支持感知不算受测完成；[横穿](verification/ai-exam-20261225/stage1/actual-perception-crossing-160-evaluation.json)原生人物位移6.047744m跨冻结航向线、recall0.16875，未冒称原生车道中心验证 |
| 显式拒绝后同世界恢复下一Run | 实际拒绝incident/safe-stop、清理、新Run40帧独立核验 | [恢复对照](verification/ai-exam-20261225/stage1/actual-recovery-pair.json)，仅explicit rejected范围，不代表timeout/crash/offline/HIL全部恢复 |
| 超时/崩溃/非法输出/版本不兼容/对象下线及HIL心跳 | 真实本机子进程与服务、注入CAN协议软件验证通过 | [失败路径报告](verification/ai-exam-20261225/stage1/failure-paths.md)，20项/21子测试；真实child终止/槽释放/精确safe-stop回执/新lease恢复已验，无CARLA写和物理台架证明 |
| 原生超时/崩溃失败Run | 均3已归档帧后failed，失败帧incident/原生制动清理恢复核验 | [实际失败对照](verification/ai-exam-20261225/stage1/actual-failure-pair.json)；crash收到精确safe-stop，timeout HTTP先到期未收到算法拒绝回执，资源释放时刻无独立OS快照，不夸大证明 |
| 红灯信号执行/停止线观测/借用灯恢复 | 实际120帧同Run验证；行驶中红灯急停未通过 | [红灯核验](verification/ai-exam-20261225/stage1/actual-red-light-01-evaluation.json)，native灯11原生停线、120写红读红与green恢复/不销毁；自车一直静止距线9.721m，不冒称制动停车工况 |
| 低速行驶触发红灯→规划制动停车 | moving-red03真实240帧语义核验成立，整体安全评价inconclusive | [movingred03](verification/ai-exam-20261225/stage1/actual-moving-red-03-evaluation.json)，速度0.828触发/下一帧真实red/规划stop/原生brake回读/在线前9.213m停车，原灯恢复；最高0.872m/s，不泛称高速急停 |
| 冻结剧本required判卷 | 最新moving-red03因stop距离9.213>8 failed；04停出线段无回执inconclusive | [全13档案规则重评](verification/ai-exam-20261225/stage1/actual-final-rule-reassessment.json)，算法/场景/总结果分开，旧时点保留；不改既定阈值补通过 |
| 原生超时错误回执与错帧输出拒绝 | timeout03/invalid-output01均3帧后failed并精确safe-stop/清理 | [超时](verification/ai-exam-20261225/stage1/actual-fault-timeout-03-evidence.json)、[错帧](verification/ai-exam-20261225/stage1/actual-fault-invalid-output-01-evidence.json)；未收到独立OS子进程退出快照，资源证明范围不扩大 |
| 感知单段正式Run | perception-12完成40连续帧且清理确认；参考算法质量失败 | [独立真实评价](verification/ai-exam-20261225/stage1/actual-perception12-evaluation.json)：40真实blob/904496字节摘要与原sealed记录通过，TP6/FP83/FN34、recall0.15，evaluation=failed；不代表完整横穿或六类全部通过 |
| 全栈/端到端正式编排Run | 各60连续原生帧与清理确认，总评价均inconclusive | [全栈](verification/ai-exam-20261225/stage1/actual-full-stack-01-evaluation.json)、[端到端](verification/ai-exam-20261225/stage1/actual-end-to-end-01-evaluation.json)；冻结/帧/真实blob核验通过，全栈感知无目标分母、规划和端到端缺碰撞原生排空水位，不宣称质量全通过 |
| 正式云控四车约束、ACK、同Run归档 | 合同/状态机/独立审计及软件回归通过，真实四车未完整验收 | [云控报告](verification/ai-exam-20261225/stage1/cloud-formal-contract.md)；两阶段ACK不替代原生冲突区/顺序覆盖 |
| 云控四车实际Run与定位单类Run | 各40连续原生帧及清理确认，四车总评价inconclusive，静止定位按冻结指标passed | [四车](verification/ai-exam-20261225/stage1/actual-cloud-four-01-evaluation.json)真实ACK率1.0但冲突/顺序缺覆盖；[定位](verification/ai-exam-20261225/stage1/actual-localization-01-evaluation.json)没有丢失恢复工况，不泛化道路定位能力；productionAccepted=false |
| 运行中控制对象影子稳定后帧边界切换 | 不可变账本与归档/评价软件验证通过；原生最新结果见下一行 | [账本报告](verification/ai-exam-20261225/stage1/archive-review-and-switch-ledger.md)，连续影子、prepared原件、实际effect与分版本评价，55项/16子测试；不改初始冻结快照 |
| 同Run真实控制器影子替换 | 100连续原生帧/清理确认，16旧版+84新版精确effect与F+1回读独立核验 | [真实替换评价](verification/ai-exam-20261225/stage1/actual-shadow-control-01-evaluation.json)，稳定1→2→prepared3、原冻结不变、事件/帧/sealed一致，按冻结控制指标passed；非全部驾驶工况/生产验收 |
| 独立HIL网关、硬件注册体检监测安全停车 | 软件合同/模拟路径；真实台架blocked | 新modules/hil_gateway，缺真实域控/台架不宣称HIL通过 |
| 显式CAN位映射与真实接口适配实现 | 可配置CAN/CAN-FD传输及注入总线测试通过，物理接口未验 | [CAN合同](../modules/hil_gateway/services/hil-gateway/contracts/can.md)，可选python-can非固定stub、无DBC猜值、完整帧/身份/急停映射；15项/17子测试，virtual不可bind、hardwareAccepted=false |
| 普通用户全过程、干净目录独立部署性能、六类/全栈/端到端/云控正式Run | 未全部闭环 | 以最终总集成报告及原始Run身份为准；软件组间测试交叉不累加，productionAccepted=false |
> “证据”指本次交付中可复现的检查点；Demo 数据一律标注 DEMO，不得作为真实测试结果。

## 规格 §3 — 产品界面

| 规格条款 | 模块 | 状态 | 说明 / 证据 |
|---|---|---|---|
| §3.1 屏幕分工：管理端与工作站分离 | apps/sim-workstation | ✅ | 工作站为独立 Vue 应用，路由 `/sim-workstation`，无管理端侧栏；管理端（Screen A）不在本次范围 |
| §3.2 工作站严格参照 AWsim 布局：左驾驶视口 ~50%、中控制区 ~20%、右 LiDAR ~30%，宽度可调并保存 | Workstation.vue | ✅ | 三栏网格 + 顶部布局比例滑杆（左栏 40–60%）；各栏可折叠；布局保存未实现（刷新后恢复默认）🟡 |
| §3.3 顶部工具条：场景/引擎状态/Connect/Disconnect/保存/Undo/Redo/视角/全屏/FPS/仿真时间 | Workstation.vue | 🟡 | 场景名、引擎状态、Connect/Disconnect、Run/Pause/Step/Stop/Restart、全屏、FPS、仿真时间已实现并接后端；Undo/Redo、2D Pose/Goal、Actor 创建、Measure 未实现——按规格要求未显示为可用按钮 |
| §3.4 左侧驾驶视口：Demo 画面明确标识；视角 Follow/Third/Top/Free；HUD 可隐藏；Camera、车辆信息、Traffic、Time scale、控制模式、输入设备；截图 | driverView.ts | ✅ | Three.js 城市路口 + 程序化自车/NPC + 红色激光线 + Camera PiP（真实二次渲染）；HUD 含车辆信息/Time scale/Traffic/控制模式；键盘输入（Local 模式）；截图按钮；DEMO 标识 |
| §3.5 中央控制区：Auto/Local/Remote/Stop、Routing、Localization、Motion、MRM、速度上限、Emergency（确认+审计） | ControlPanel.vue | ✅ | 全部状态行已实现并接后端；Emergency 需确认，触发后 MRM Active；审计日志为后端事件列表（未做独立审计表）🟡 |
| §3.6 右侧点云视口：Three.js 独立场景；旋转/平移/缩放/复位；点大小/颜色；坐标系/车辆叠加；帧率/延迟；BufferGeometry 复用；数据源标记 | lidarView.ts | ✅ | 正交 BEV、单 BufferGeometry 原地更新 ~4000 点、绿规划轨迹、自车标记、拖拽旋转/平移、滚轮缩放、复位、点大小/颜色模式；“DEMO LiDAR”标记 |
| §3.7 视口联动和编辑 | — | ❌ | 对象树/属性同步、场景编辑、JSON 导入导出为 Phase 4，未实现 |
| §3.8 环境/交通/车辆/传感器配置 | 后端 + 前端 HUD | ✅ | 环境（天气/雨/雾/昼夜/摩擦 0.1–0.9）可配置并生效；交通数量/种子可配；Phase 4：传感器参数（LiDAR 线数/测距/噪声/故障、雷达/摄像头）可配并生效，车辆动力学参数（质量/轴距/轮胎刚度）可在 `BicycleParams` 中配置；前端配置界面未做（仅 API）🟡 |
| §3.9 时间轴：Run/Pause/Resume/Stop/Step/Restart、倍率、仿真时间/帧号、事件标记、回放 | 后端 + 前端 | 🟡 | 运行控制与事件标记已实现；数据回放/事件跳转未实现 |

## 规格 §5 — 数据模型

| 条款 | 状态 | 说明 |
|---|---|---|
| Scenario / Actor / Sensor / Algorithm / Task-Run 模型 | 🟡 | 后端内存模型覆盖 Scenario、Task、Run、Actor（NPC）、环境；Sensor/Algorithm 为最小字段（DemoAlgorithm、camera/lidar/radar 状态）；无数据库持久化 |

## 规格 §6 — 算法接口和闭环

| 条款 | 状态 | 说明 |
|---|---|---|
| Run 状态机 CREATED→PRECHECK→READY→RUNNING→PAUSED→STOPPING→COMPLETED/ERROR | 🟡 | 后端实现 idle/running/paused/stopped + precheck；ERROR/RECOVERING 未实现 |
| 预检查（引擎/地图/场景/Actor/传感器/算法/存储/资源） | 🟡 | `/tasks/{id}/precheck` 返回 6 项检查；失败逐项解释，未实现资源/存储检查 |
| 固定步长/同步、延迟记录 | ✅ | dt=0.05 s；延迟以 WS/轮询 RTT 近似显示，未做分阶段延迟测量 |
| 指令校验（范围/频率/超时/NaN/过期） | ❌ | Phase 6，未实现 |

## 规格 §9 — API 规范

| 条款 | 状态 | 证据 |
|---|---|---|
| 统一前缀 `/api/v1`，响应 `{code,message,data,traceId}` | ✅ | 全部端点同信封；错误同信封 code≠0（404/400/501 已验证） |
| Scenarios 列表/创建/详情/更新/校验/发布/导入 | 🟡 | 列表/创建/详情/校验/发布已验证；导入为占位（未实现文件解析） |
| Engine 状态/连接/断开/地图/加载地图 | ✅ | 已验证；Demo 连接通过；CARLA 连接在无服务器时返回 501 结构化失败（test_carla_adapter） |
| Run start/pause/resume/stop/step/restart | ✅ | Demo 已验证；CARLA 适配器实现同接口，端到端待 GPU 机器验证 |
| Actors 创建/删除 | ❌ | 未实现（NPC 由 run/start 的 npcCount/seed 生成） |
| Environment / Vehicle control | ✅ | 已验证；摩擦越界返回 400 |
| Algorithms 列表/配置/上传/启停/健康/日志 | ❌ | 仅返回 DemoAlgorithm 占位信息；Phase 6 |
| Tasks 列表/创建/precheck/start/pause/stop/retry/runs | ✅ | 已验证 precheck/start/runs/pause/retry |
| WebSocket `/ws/v1/run/{runId}`（snapshot、~10 Hz state、event、重连） | ✅ | 已验证 snapshot + 61 条 state/6 s；重连退避在前端实现 |

## 规格 §10 — Demo 与真实引擎隔离

| 条款 | 状态 | 证据 |
|---|---|---|
| Demo Adapter 固定可复现数据，全部标 DEMO | ✅ | 种子 42 默认；界面多处 DEMO 标识；后端 `source:"demo"` |
| CARLA Adapter 能力矩阵、版本/地址配置、断连重连 | 🟡 | Phase 5 已实现：真实连接（同步模式 0.05 s）、Tesla Model 3 自车、TrafficManager NPC、LiDAR/摄像头/雷达/GNSS/碰撞传感器、BSM、坐标换算、断连清理；CARLA 1.0 客户端从包内 wheel 安装；13 个单元测试通过；**端到端实跑待 GPU 机器验证**，见 `deploy/carla/README.md` |

## 规格 §2 / §7 / §8 / §11 — 其余

| 条款 | 状态 | 说明 |
|---|---|---|
| 测评指标、报告、数据导出 | 🟡 | Phase 4：精度报告 `/api/v1/precision/report`、BSM JSON/CSV 导出已实现；通用测评/报告仍为 Phase 8 |
| 云控协同（4 VUT、BSM 注入） | 🟡 | Phase 4：BSM 生成与记录（ego + 前 4 NPC，共 5 VUT，每步记录）已实现；真实云控对接、BSM 注入、调度指令捕获未实现（Phase 9） |
| 资源监控、RBAC、审计、备份恢复 | ❌ | Phase 10 |
| 部署与验收文档 | 🟡 | README + Compose + 两份 Dockerfile（2026-11-28）；`docker compose up` 仍未验证（本机无 Docker） |

## Phase 4 — 精度升级（2026-11-30，需求书 §2.1.2 / §2.4 / §2.6 / §2.9.1）

“来源”列区分：**原文** = 需求书原文有数值或明确要求；**我方提议** = 需求书只定性要求、阈值为我方设定（见 assumptions.md A13–A16），不得引用为需求书要求。

| 需求书条款 | 精度项 | 来源 | 状态 | 说明 / 证据 |
|---|---|---|---|---|
| §2.4 路面摩擦系数 0.1–0.9 可调 | 摩擦边界 0.1/0.9 接受、越界 400 | 原文 | ✅ | `PUT /engine/environment`；测试覆盖 0.1/0.9 通过、0.09/0.91 返回 400 |
| §2.4 传感器参数可配置（分辨率/帧率/测距/噪声），支持故障遮挡/失灵 | LiDAR/雷达/摄像头配置接口 + 故障模式 | 原文（定性） | ✅ | `POST /api/v1/precision/sensors/config`；fault=blocked/failed 时零回波；配置越界返回 400 |
| §2.4 至少 4 辆网联车，BSM 时间戳/坐标/速度可精确控制，可捕获云控调度指令 | BSM 生成与记录、JSON/CSV 导出 | 原文（部分） | 🟡 | 每步 5 个 VUT（ego + 4 NPC）记录，时间戳取仿真时钟；真实云控对接与指令捕获未实现 |
| §2.9.1 单场景仿真帧率 ≥60fps | 步耗时统计接口（impliedMaxFps） | 原文（硬件要求） | 🟡 | 代码侧提供单步耗时统计；浏览器渲染帧率与目标硬件实测未做 |
| §2.6 闭环延迟、数据传输速率实时监控 | 步耗时 + 指令到执行延迟统计 | 原文（定性） | 🟡 | `/api/v1/precision/report` 含 stepComputeMs 与 commandLatencyMs；WS 状态带 simTime/frameId；传输速率未单独统计 |
| §2.4 精准模拟加速/制动/转向/侧滑 | 3 自由度自行车模型（1 ms 子步），可切换回运动学模型 | 我方提议 | ✅ | 稳态横摆增益与解析值偏差 0.0%（实测 ratio 1.000）；制动距离与理论值偏差 ≤0.1%（μ=0.8/0.3）；侧滑角可输出 |
| §2.1.2 感知距离/速度/航向角估测 | 传感器模型 + 真值/测量值 + 误差统计 | 我方提议 | ✅ | 零噪声时误差全为 0；默认噪声下 20 次扫描平均 RMSE：LiDAR 0.048 m、雷达测距 0.090 m、雷达径向速度 0.183 m/s、摄像头方位角 0.28°，均在提议阈值内 |
| 确定性/可复现（规格隐含） | 同种子同配置逐帧状态哈希一致 | 我方提议 | ✅ | 200 帧逐帧哈希一致（kinematic 与 bicycle 均测）；`/api/v1/precision/determinism` 接口 |

## 总规格 V1.0.1 §21 — 用户授权 LiDAR 窗口专项（2026-12-02）

本节只追踪截图对应 `frontend/` 窗口，前文Vue工作站证据不与本次混用；P19/P20/P21状态不因此改变。

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SEN-LIDAR-3D-01 | XYZ透视点云、斜后方视角、真实空间高度、车辆示意 | ✅ | `frontend/src/modules/simulation/lidar/LidarScene.js`、`pointCloud.mjs`；真实CARLA XYZ浏览器截图 `docs/verification/lidar-3d-2026-12-02/live-lidar.png` |
| SEN-LIDAR-3D-02 | 连续高度/距离色带、范围过滤、点大小、旋转平移缩放和复位 | ✅ | `LidarViewport.jsx`；9项前端数据测试 + 浏览器控件交互；1920×1080/1366×768 |
| SEN-LIDAR-3D-03 | 真实强度/采集位姿与时间、旧XYZ兼容、有界数据 | 🟡 | `backend/bootstrap.py` + `backend/test_lidar_payload.py` 9/9；前端强度fixture验证通过；当前8001旧进程未加载新代码，新增字段的真实端到端需下次重启验证 |
| SEN-LIDAR-3D-04 | 缺帧/HTTP错误/空数据/断线标记、资源释放 | ✅ | 浏览器隔离回归共9组通过，`browser-results.json`；冻结帧3秒标过期、断线清空；无伪造点 |
| SEN-LIDAR-3D-05 | 保持左右屏外壳、既有状态窗和真实引擎控制 | ✅ | `frontend/src/main.jsx`仅替换雷达视图接线和默认折叠状态窗；其他控制不变；无新依赖，无CARLA进程/服务重启 |

## 总规格 V1.0.2 §22 — 场景内容回归（2026-12-02，更新上述专项状态）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SEN-LIDAR-3D-06 | 恢复道路/车道线/斑马线/信号灯/行人车辆三维真值 | ✅ | `WorldOverlay.js`、`worldOverlay.mjs`与8项叠加测试；真实浏览器61路面/487标线/3斑马线/3信号灯/10Actor，截图中可见行人文字及紫色标记 |
| SEN-LIDAR-3D-07 | 地图与ego重投影、切图清空、接口恢复、开关 | ✅ | 隔离浏览器7组通过，`overlay-browser-results.json`；fixture截图明确测试数据，不计真实CARLA证据；真实浏览器新增直接核对绘制对象 |
| SEN-LIDAR-3D-08 | 提升建筑实测轮廓可辨识度与旧XYZ静止合并 | ✅ | 真实截图 `live-lidar.png`见立面彩色点；前端数据测试包含严格静止条件/移动清空/上限；不声称完整建筑/完整360° |
| SEN-LIDAR-3D-09 | 修复世界原点无父LiDAR与自车错源 | 🟡 | 当前通过既有API重挂修好，实际采集pose与ego水平偏差约6mm；永久源码与后端17项测试通过，生命周期新增代码需下次后端加载后端到端复核 |
| SEN-LIDAR-3D-10 | 前端错源提示与兼容真实强度/采集位姿 | ✅ | 前端19/19测试，新增parent/世界原点错源检查；运行接口真实intensities与points同数，measurement_pose有效；当前snapshot约27786点，不再仅fixture |

## 总规格 V1.0.3 §23 — Vue LiDAR 全量管线（2026-12-02）

本节仅针对Vue工作站，不与前述React真实场景验证混用。

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SEN-LIDAR-PIPE-01 | 原始全量XYZI二进制推送、采集位姿/时间、旧REST兼容 | ✅ | `carla_adapter.py`、`lidar_stream.py`、`lidarBinary.ts`；126842点payload逐字节保真与前端视图首尾校验；正常路径无JSON点数组 |
| SEN-LIDAR-PIPE-02 | typed buffer复用、精确drawRange、GPU着色/变换、新帧才上传 | ✅ | `lidarView.ts`；9项渲染器测试及浏览器真实WebGL；正常200k缓冲120帧不变、250k增长完整，无降采样 |
| SEN-LIDAR-PIPE-03 | 单in-flight ACK背压、慢端只发最新、旧源/错ACK隔离 | ✅ | 后端15项二进制/WS聚焦测试；前端18项协议/客户端测试，旧源generation与reset、ACK超时/取消接收任务 |
| SEN-LIDAR-PIPE-04 | 视口替换/卸载、断线重连、回放与运行时重启 | ✅ | `stores/lidar-stream.test.ts`11项；CARLA等待或断开隐藏Demo；空帧清云ACK；停止重试与迟到消息隔离 |
| SEN-LIDAR-PIPE-05 | FPS/实际接收Hz/最新到达/CPU提交/跳帧等真实遥测 | ✅ | `LidarViewport.vue`紧凑角落性能栏；CPU值明确非GPU完成，统计区分过时测量与坏帧 |
| SEN-LIDAR-PIPE-06 | 126842点约10Hz刷新与完整点数性能证据 | 🟡 | 隔离真实本地WS120帧全量提交、接收10.021Hz、稳态FPS中位59.99、CPU P95=1.40ms；`docs/verification/lidar-binary-2026-12-02/browser-performance.json`；真实CARLA新链路和整应用并发性能仍待加载后实测，不代表P19验收 |

## 总规格 V1.0.4 §24 — 双屏世界与真值对齐（2026-12-02）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SEN-LIDAR-ALIGN-01 | 道路/标线OpenDRIVE→CARLA坐标与完整路宽 | ✅ | `opendrive_geometry.py`；226个真实waypoint对照修正Y后最大误差约0.00001266m；三车道10.5m边界测试 |
| SEN-LIDAR-ALIGN-02 | 斑马线按原生闭合环分组不串接 | ✅ | 80真实角点16环保真，12项道路/斑马线聚焦测试；原生坐标不再次翻Y、成功空查询不伪造fallback |
| SEN-LIDAR-ALIGN-03 | 点云、道路、参与者统一到当前ego完整姿态 | ✅ | `pointCloud.mjs`/`worldOverlay.mjs`、12项独立oracle与CARLA矩阵fixture测试；旧帧随ego更新，33项前端总回归 |
| SEN-LIDAR-ALIGN-04 | Actor真实bbox中心/旋转/尺寸与同帧状态 | ✅ | status/WS一次world snapshot，新增frame_id/simulation_time/local bounding_box；后端11项truth/camera测试，前端bbox中心/basis与缺元数据测试 |
| SEN-LIDAR-ALIGN-05 | 真实灯头world boxes、实时灯色、origin示意降级 | ✅ | `traffic_light_geometry.py`9项；真实近3Actor12头；前端使用真实高度/尺寸、去重杆根框并随status灯色更新 |
| SEN-LIDAR-ALIGN-06 | 默认跟车视角使用实际相机mount/宽高/FOV | ✅ | `camera_geometry.py`、LidarScene；真实2560×1440/hFOV90→vFOV58.7155°，浏览器top→follow/Resize通过；画幅裁剪仍独立 |
| SEN-LIDAR-ALIGN-07 | 修正后真实世界两屏端到端核对 | 🟡 | 真实世界只读坐标/几何取证 + 离线浏览器4组通过，JS/GL错误0；`docs/verification/lidar-alignment-2026-12-02/`；对应服务新源码尚待加载后的实时RGB/LiDAR同场景复核，非P19验收 |

## 总规格 V1.0.5 §25 — 连接保留当前场景（2026-12-02）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| WS-CONNECT-01 | 刷新/连接/WS重连不自动生成场景或改变出生点 | ✅ | `frontend/src/main.jsx`移除connect附带scenario/run，等待首次实际状态、请求合并；隔离浏览器6组通过，当前Vite返回源码已核对 |
| WS-CONNECT-02 | 健康后端连接复用world/ego/相机/LiDAR | ✅ | `backend/bootstrap.py`幂等保护；新增8项函数测试，真实失联仍走重连。源代码完成，当前进程未由本次任务重启 |
| WS-CONNECT-03 | 保留显式场景生成操作、真实错误和运行态边界 | ✅ | 浏览器明确场景生成唯一1次scenario POST、JS错误0；后端相关36项通过，构建通过；外部进程重启/Actor销毁变化单独记录，不宣称长时稳定 |

## 总规格 V1.0.6 §26 — 传感器数据与事件时间轴（2026-12-02）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SEN-TELEM-01 | 当前双屏下方六类传感器卡片，可折叠、视口最大 | ✅ | `SensorTelemetryPanel.jsx`、telemetry.css及main接线；隔离1920×1080/1366×768无全页滚动，观察区249px，双视口743/431px；直方图caption和卡片内容不裁剪 |
| SEN-TELEM-02 | LiDAR/Camera/Radar/GNSS/IMU实际回调摘要 | ✅ | `sensor_telemetry.py`、bootstrap；LiDAR原始点数+真实样本16桶、camera真实尺寸/到达Hz、radar距离/径向速度、GNSS定位、IMU SI单位；未捏造检测/RTK/超声测量 |
| SEN-TELEM-03 | 只读摘要接口及复用原状态WS，无重复点云消费 | ✅ | 新GET `/api/sensors/telemetry`，HTTP/WS兼容新增sensor_telemetry；浏览器0遥测poll，完整点云请求仍仅来自原LidarViewport，0变更API调用 |
| SEN-TELEM-04 | 来源generation/parent、清理、错误、3秒过期和合法零值 | ✅ | 新后端19项摘要与回调测试，相关总76通过；前端11项摘要测试；浏览器覆盖source替换、disabled、stale含本地timer、fault、offline与旧后端，悬停可查来源及采集时间 |
| SEN-TELEM-05 | 真实事件时间轴、排序去重、完整消息和空态 | ✅ | 复用platform.events的id/time/kind/message；浏览器排序/去重/展开/空态，未生成参考图中的感知/红灯/变道事件 |
| SEN-TELEM-06 | 当前CARLA会话新遥测端到端展示 | 🟡 | 5174已提供新UI；8001旧进程无摘要且新GET404，界面明确“等待后端遥测”；保留Town10HD_Opt/ego26，不为加载回调重启或改变场景。真实数据展示待后台加载后复核，非P19验收 |

## 总规格 V1.0.7 §27 — CARLA 状态隔离与恢复（2026-12-03）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| RUN-STABLE-01 | 单一状态采集，HTTP/WS不在事件循环发同步RPC | ✅ | LatestSnapshotCache + gateway/bootstrap接线；隔离阻塞>3s时7WS共用一collector，health/status/ping仍响应；真实后台7772已加载 |
| RUN-STABLE-02 | 状态/测量老化，首次等待/过期不自动重连 | ✅ | status_freshness、connection_health年龄随缓存读取累加；前端ConnectionBadge/自动连接守卫；浏览器新增2组、Node新增4项，等待/冻结/stalled明确显示 |
| RUN-STABLE-03 | 控制阻塞不冻WS、单槽有界、超时明确未知 | ✅ | gateway SingleFlightControl，0排队，timeout不提前释放native槽，socket退出回收ack；隔离10组与单元测试覆盖 |
| RUN-STABLE-04 | 连续失败、单一恢复、换world拒用旧Actor | ✅ | ConnectionHealth门槛3、15s冷却；world变化仅失效本地引用/cache，不destroy旧ID；14项恢复/manifest聚焦测试。真实故障world重启未破坏当前场景去验证 |
| RUN-STABLE-05 | 大点云/地图JSON保持数据且移出事件循环递归编码 | ✅ | serialized_json.py + sync路由Response；60000点/强度字节与SHA一致，3项线格式/路由/ASGI测试及隔离A/B。仍为ReactJSON传输，不声称GPU零拷贝 |
| RUN-STABLE-06 | 显式manifest安全加载且保留实际世界/ID/参数 | ✅ | capture_existing_session.py、existing_session.py；实际world1569278665705814404/ego26/camera32/lidar31/gnss29/collision27前后完全匹配，CARLA PID12344未变。API7772已运行，真实传感器出帧 |
| RUN-STABLE-07 | 业务存活和引擎健康分别可查 | ✅ | 新/health无引擎查询；connection_health区分transport/RPC/frame/sensors；真实短测无请求错误，最后8GET状态median284.49ms但仍有波动 |
| RUN-STABLE-08 | GPU/驱动原生崩溃及长时稳定性 | 🟡 | 本轮未改变驱动/渲染后端或重启CARLA，未承诺消除ucrtbase/D3D12崩溃；需独立受控对照与长跑，非P19验收 |

补充SEN-TELEM-06：2026-12-03后台加载新源码后，Camera/LiDAR/GNSS真实遥测已在当前会话恢复并通过HTTP/WS读取；Radar/IMU仍按真实配置disabled，Ultrasonic未接入。原12-02加载边界记录保留作为历史证据，不再代表当前进程状态。

## 总规格 V1.0.8 §28 — 独立传感器新鲜度（2026-12-03）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SEN-FRESH-01 | 最新回调摘要不被慢world缓存延迟 | ✅ | LatestSnapshotCache.read_telemetry纯内存overlay，WS/HTTP共用；原world单采集和2秒发送保留。真实7消息sensor最大age375ms，全live且帧前进 |
| SEN-FRESH-02 | 真停更3秒仍过期，缺读失败不显示live | ✅ | 测试world快照5秒stale时最新sensor仍live；冻结回调到3.1秒转stale，读取故障转fault；无延长阈值或重写测量时刻 |
| SEN-FRESH-03 | 关闭/未接入原因明确且不自动启用 | ✅ | Radar/IMU卡片正文改“传感器未启用，启用并挂载后显示真实测量”；Ultrasonic仍未接入，14组浏览器回归通过，未改变引擎配置 |
| SEN-FRESH-04 | 无额外RPC与场景保留加载 | ✅ | local-only helper显式connected，测试runtime_status禁止调用；106后端相关通过。后台29208实际加载，CARLA12344与原world/ego/sensors不变；证据在telemetry-freshness-2026-12-03 |

## 总规格V1.0.9 §29 — 六类传感器与Camera检测补齐（2026-12-03，现场证据已补）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SEN-COMP-01 | Radar/IMU启用并产生原生CARLA回调测量 | ✅ | 新world13359419336507122940中Radar29/IMU31父26，live-runtime 5样本真实出帧；末样本各9.07/9.14Hz、282/297ms；0gyro/纵向加速度合法，Radar该次96回波 |
| SEN-COMP-02 | 六向0.2–5m近距真实几何测量与近似来源标识 | 🟡 | 几何/边界/隔离实现已加载；当前扫描2078ms、0.44Hz/age2485ms stale，目标5Hz未达标；六向clear为无量程内命中，非声学 |
| SEN-COMP-03 | Camera真实图像检测class/confidence/bbox | ✅ | live-detection frame38045/camera32/generation6实际car0.774147、48.89ms/3.97Hz、distance=null；模型SHA/许可证有效，实际道路领域精度另验 |
| SEN-COMP-04 | 精确camera/generation/frame的同帧图像显示 | 🟡 | 旧API精确图175720B存在，但旧live-page等待图且0框；§30修复后首次live-main frame49798已显示原2K/car框，持续性与最终现场复核待补 |
| SEN-COMP-05 | 配置周期相关更新/延迟/停止与旧state防倒灌 | ✅ | 周期阈值、未知配置、断流/source、独立轻量WS与fixtures通过；现场近距不足实际标stale，未用低Hz放宽阈值 |
| SEN-COMP-06 | 桌面双屏布局、同帧预览交互与源分辨率保持 | ✅ | 当前布局由用户§30替代六卡/独立预览；新16组fixture、原图2560×1440 worker及live-main实际尺寸；完整并发稳定性能另验 |
| SEN-COMP-07 | 模型真实性与近似/未知能力准确声明 | ✅ | 无Actor真值感知/单目距离，ray非声学、0目标与故障分开；§30白名单不冒充通用障碍能力 |
| SEN-COMP-08 | 当前新CARLA实例的全链路运行验收 | 🟡 | 新world/ego/sensor父子manifest及API已核验，后台22784已加载；近距5Hz不通过、首次主画面取图/世界延迟仍有波动，未宣称P19/P21通过 |

§29原153后端/61前端/14浏览器fixtures是旧版本验证，真实运行依据live-runtime、live-detection与live-page分别判断，不将旧预览失败改写成通过。最新变更及回归见§30。

## 总规格V1.0.10 §30 — 驾驶主画面与可读指标（2026-12-03）

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| DRIVE-01 | 移除底部卡片/时间轴/footer及旧左侧浮层，只留紧凑四项HUD | ✅ | main/styles/SimulationStage接线，新10+6组fixture；live-main bottom=0、ageText/previewHeader=false，功能入口仍可开关 |
| DRIVE-02 | 真实速度/IMU x/yaw，500ms数值与独立失效检查 | ✅ | drivingMetrics 7项及HUD100ms输入夹具通过，可见变化559/517/474ms；速度1/加速度2/yaw1位，world与IMU分别失效，live中的--如实保留 |
| DRIVE-03 | 主画面精确帧JPEG+框，单inflight+最新pending防饥饿 | ✅ | 主画面10组fixture与新增配对响应测试；live-paired-main中4个图片请求全部200且带配套元数据，实际显示58486/58504/58562/58568四个帧与car框。35次观察7次ready，功能可用，持续流畅未达标 |
| DRIVE-04 | 保持原图尺寸及有界缓存、图就绪无重复直播消费者 | ✅ | 实际worker原2K JPEG、12图/2秒、source/frame严格guard及latest原子图框响应；fixture证实ready移除CameraFeed、失效恢复恰好一条视频 |
| DRIVE-05 | 八个道路COCO类别白名单，能力边界正确 | ✅ | 24项Camera专项含8类、unsupported最高类不重标，label/class_id保留，category/display_label兼容新增；无锥桶/隔离栏/通用障碍声明 |
| DRIVE-06 | GNSS地理参考与小经纬度原因正确说明 | ✅ | 主代理只读geoReference tmerc/lat_0=lon_0=0，worldorigin0/0及ego位置与实际GNSS一致，未造城市经纬度 |
| DRIVE-07 | 最新后台保留当前会话加载、回归与现场证据分开 | 🟡 | 最终后台23184/launcher14060显式manifest接管同world/ego/sensors，CARLA13404不变；后端162项整组回归及24项相机专项、前端52遥测+33LiDAR、构建通过。实机主画面可更新但仍间歇过期，近距5Hz未达，不宣称P19/P21通过 |

## 总规格V1.0.12 §31 — 显示连续性与驾驶HUD（2026-12-03）

本节以最新用户澄清替代DRIVE-01六卡删除、DRIVE-02过期立即--和DRIVE-04过期立即切回视频的展示规则，保留来源及实际新鲜度要求。

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| CONT-01 | 恢复六卡，去接收距今/帧号正文，1秒数字且固定提示/状态槽 | ✅ | readable采样/身份测试与8组隔离浏览器；live90观察始终6卡，无溢出/旧时间行，stale/fault/offline数值行坐标不变 |
| CONT-02 | 同源末次真实读数保留，换源清理、独立延迟/离线标识 | ✅ | 前端76项相关回归；真实HUD三项首值后0次缺失；不改年龄或强制live |
| CONT-03 | 同源过期/断线保真实图无框、不重挂直播 | ✅ | drivingFrames15项及黑屏9组；实机首图后0次缺图/过期旧框、20个原2K帧、H264消费者0；仍有真实过期，非实时吞吐达标 |
| CONT-04 | 指标左上，实车风格方向盘随转向平滑旋转 | ✅ | main/styles/drivingMetrics与HUD8组，两桌面尺寸；正值右转/回正、180ms旋转、真实控制优先与保留来源，机械角仅示意；现场目前为本地控制示意 |
| CONT-05 | 快本地健康与业务快照时钟分离，旧包不续命、真停帧告警 | 🟡 | 后台/前端测试与独立审查通过，主页面已接线；自动策略拦截后台加载，旧现场无engine_health仍有黄绿，未标实机完成 |
| CONT-06 | ego缓存真实control与原生generation、保留现有世界加载 | 🟡 | 新5control+相关后端共172通过，缓存getter不加RPC，manifest身份复核一致；后台重载blocked by policy，仍API23184/CARLA13404，新契约待实机加载 |
| CONT-07 | 视频判断与真实源性能边界 | ✅ | video-review/repair-report及live-stability证据：视频两次顶栏切换，未复现黑屏/--/明确重排；近距目标5Hz仍未达，不宣称持续流畅/P19通过 |

## 总规格V1.0.13 §32–36 — 迟滞、页面与延迟展示

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| LAT-01 | 真帧自车与慢整包分离，重复旧帧不续命、切源守卫 | 🟡 | 组件/故障/来源竞争测试通过，真实快采集60秒P95age266ms及双WS219.8ms；新8001未加载，整体验收待补 |
| LAT-02 | 有界独立直播编码、显式订阅、来源/超时/父死亡清理 | 🟡 | video17项及其它回归通过，2K真实JPEG worker、H264双缓存/关键帧/overflow明确断开；现场双硬件解码未验 |
| LAT-03 | WS共享producer/单writer/latest槽/可靠优先/慢端隔离 | 🟡 | WS28项、8网络clients5组、真源双WS60秒通过；delivery_age保真实等待，legacy也复用；主服务未加载，间隔350ms目标未过 |
| LAT-04 | O(1)health、锁外copy、阶段诊断、点云原契约提速 | 🟡 | 224后端相关回归；同126842原始/60000兼容输出与原precision，fixture269.3→28.77ms；临时healthP9525.6ms，非部署负载验收 |
| LAT-05 | 原质量并发/近距5Hz及长期真实验收 | 🟡 | 当前后台未加载；近距中位1883ms/0.39–0.57Hz未达5Hz，源不降，30分钟与GPU长期待验，不宣称根治 |
| UI-NEUTRAL-01 | 中性可见文案、保留协议/身份/许可证 | ✅ | neutral UI9组和前端显示函数测试，option原value/source不变；真实车牌贴图仍有，非法律授权保证 |
| UI-HUD-01 | 透明紧凑指标与三次真实失败后连接改态 | ✅ | alpha.44、248×48/214×46px；真实probe计数/旧包/成功重置/首次第三次异常/换world测试和浏览器通过，hover原始诊断 |
| DET-EGO-01 | 排除本车预测、保外车/非车，来源/歧义安全 | 🟡 | ego10项+camera回归；当前真图几何2→1、JPEG未改；主服务未加载，不宣称页面本车框已去除 |
| UI-DELAY-01 | 六卡去状态切换，仅中性更新延迟每3秒显示 | ✅ | 遥测97项/浏览器10组/1731模块构建通过；当前真实页面105观察，六中性徽标、旧状态0/彩色徽标0，间隔约3066/3032/2959ms；完整采集→页面时钟仍未打通，不冒称端到端 |

## 总规格V1.0.14 §37–38 — 点云视觉与车模

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| PC-UI-01 | 顶栏仅保留引擎连接徽标 | ✅ | full-app与当前页面两尺寸均单徽标，无地图/视频/WS常驻文字，三次失败及配置入口保留 |
| PC-VIS-01 | 细点/黑底/深度层次、真实回波数量与位置不变 | ✅ | 34LiDAR回归/独立XYZ oracle/录制SHA与range计数、renderer8组；不画假点/扫描线、不变源Hz/精度 |
| PC-VIS-02 | 恢复实体示意车模，降低占比而非删除 | ✅ | 实际GLTF14mesh、fallback6mesh、默认完整页面投影面积约1.24%/1.09%；有bbox真实fit/缺bbox示意尺寸，异步来源/显隐/释放验证 |
| PC-VIS-03 | 真值辅助弱化仍可辨道路/斑马线/行人/灯头 | ✅ | 默认on，75路面/551标线/6斑马线/12灯头保留，参与者thin outline/source明确；真值浏览器2组及当前图目检 |
| PC-VIEW-01 | 默认点云斜俯视，保留相机标定/交互/两尺寸 | ✅ | full-app8组、严格相机矩阵4组、俯视/鼠标/复位/Resize均过；默认cameraAligned=false，真实camera入口true，不宣称默认逐像素一致 |
| PC-LAYOUT-01 | 收拢设置/移重复浮窗，保留六卡和透明HUD | ✅ | toolbar约1.26%/2.86%，设置在右上且不遮车模；两尺寸无溢出/当前caption不重叠，GLTF/geometry/material/轮询释放，无写请求 |

## 总规格V1.0.17 §41 — 类似外观真实三维SUV

| 编号 | 需求 | 状态 | 证据与边界 |
|---|---|---|---|
| SUV-ASSET-01 | 自行寻找类似白色SUV的真实网格，保留来源/许可/修改记录 | ✅ | 官方Autoware sample_vehicle_description；原DAE/JPG/Apache2.0/NOTICE及SHA归档，GLB5,334,328B、21mesh149712tri；源143748tri保留，非参考图同款/非法律权利保证 |
| SUV-VIEW-01 | 三维车头-Z/Y上，旋转展示对应面，替换固定贴图 | ✅ | renderer11组独立四面源车体ray和前侧/侧/后图、0Sprite；车顶设备/辐条示意，bbox fullpose及宽长等比/底对齐，不挤压SUV高度 |
| SUV-LIFE-01 | 异步最新bbox/隐藏/失败/卸载晚返回及资源释放 | ✅ | 成功/404/延迟加载/晚返回/重复dispose；24/24geometry、8/8material、1/1texture释放，错误无图片/程序车冒充 |
| SUV-DATA-01 | 点云/地图/相机/实际引擎数据不变 | ✅ | 131前端回归、37087点独立Euler逐点oracle/录制SHA、4相机矩阵、2地图真值组；75路面551标线6斑马线12灯头保持，未修改后台/实际Actor/传感器 |
| SUV-PAGE-01 | 两桌面尺寸、设置不遮挡、实际页面加载与方向正确 | ✅ | fullapp11组/现场16GET4响应、0写或WS控制；1920/1366模型面积1.41%/1.24%，settings重叠0，无溢出/JS或WebGL错；原地图/ego/camera/LiDAR身份保持 |


## 招标原文与Vue多页面 V1.1.0 §42

逐条原文清单在`apps/sim-workstation/src/modules/requirements/models/catalog.ts`和`/requirements`，源段落/表格提取在`docs/tender/2026-12-03/source-extract.json`。100条原文记录中86条要求、14条背景说明，含32条硬件记录；22条要求带直接或继承★标记。下表仅追踪本轮软件改造，不取代原文清单，不将未接入接口标完整符合。

| 编号 | 原文依据/用户要求 | 本轮结果 | 证据与边界 |
|---|---|---|---|
| TENDER-SOURCE | 原DOCX第五章B1081–1201/B1236–1238 | 已提取追踪 | SHA699af97455ca7164903bb181cdd26e5231c29b341f01f39b400ef906847ecc9a；100quote逐字校验；来源/原文与实现解释分开 |
| VUE-PAGES | 用户明确Vue多页；B1085模块化 | 本轮实现 | 根管理页+18独立模块+legacy兼容页，工作站standalone；车辆/传感器/环境/计划/任务/测评/规则/报告/数据各职责独立 |
| VUE-REUSE | 复用已有P01–P18模型/API | 本轮实现 | 无新框架/依赖/服务/重复业务实体；资源type双层过滤与旧响应拒收；报告复用Run范围导出 |
| VUE-RUN | B1149–1151状态观察和显式运行 | 部分实现 | 真实后端Run状态机READY→RUNNING→PAUSED→RUNNING→STOPPED通过；缺真实外部AI协议/完整端到端测量不能说完整闭环达标 |
| VUE-BSM | B1140至少四VUT/BSM注入/指令捕获 | 部分实现 | 适配器缓冲报文观察/JSONCSV导出；未提供Run归属，当前Run仅上下文，不冒称当前四车覆盖；外部云控/注入/下行捕获未接入 |
| VUE-DATA | B1155/B1159测评报告/数据导出 | 部分实现 | 隔离Demo终态自动测评+PDF下载真实HTTP通过；缺数据明示，现规则必填结论不等于所有指标通过或招标验收 |
| VUE-LIFECYCLE | B1130–1131连续性/模块隔离 | 本轮缺陷修复 | 运行观察epoch/source/单inflight、旧WS和卸载晚返回拒绝；Windows无getloadavg不500，CPU缺测null/无法判定，非长时稳定性验收 |
| VUE-UI | 用户多页职责与正常可用控件 | 本轮通过 | 20管理路由直达/刷新、两桌面尺寸、source/错误/空态、全局CSS恢复；mounted无写、工作站3次同SPA重挂载0写/0错误 |
| TENDER-PENDING | B1126/B1132/B1139/B1142–1147/B1154/B1158等 | 未完成项保留 | 真算法ROS/TCP/UDP/离线执行、标准交换、定时并发、测试/开发分权、认证/加密尚须实现与独立验证，不用页面入口抵充 |
| TENDER-HARDWARE | B1162–1201 | 待目标硬件实测 | 单场景60fps、存储/网络各1ms、算力/容量/安全与显示硬件不是本机Demo可以验收；B1206模板“VSOC等5平台”待澄清 |

## Vue真实仿真融合 V1.1.1 §43（2026-12-04）

| 编号 | 用户要求 | 本轮结果 | 证据与边界 |
|---|---|---|---|
| VUE-LIVE-ENTRY | 管理与真实工作站同一Vue平台 | 已实现 | 5173原生Vue；/simulation→/sim-workstation、/closed-loop真实控制；无iframe/React子树/5174 UI依赖，管理数据仍8000 |
| VUE-LIVE-SOURCE | 首页/运行/工作站同一现有真实会话 | 已实现 | 共享Pinia/单WS、同源代理8001；只观察不自动connect/spawn/load/tick，世界/ego34/camera42及配置前后相同 |
| VUE-LIVE-VIEW | 真实驾驶图、同帧检测、点云/SUV/真值和六卡 | 已实现 | 原生Vue组件，原2560×1440帧与配套框；Three0.167独立oracle/模型/释放；六卡数字1秒/中性延迟3秒，旧自车框/近距低Hz仍如实保留 |
| VUE-LIVE-CONTROL | 显式控制当前实际车辆 | 接口/隔离测试通过 | 8001原control/autopilot，参数/来源检查、单在途/8秒截止、不自动重发；现场未执行行驶或控制，不冒称实际闭环/运动已验 |
| VUE-LIVE-EDIT | 场景草稿与真实观察分清 | 已实现 | 编辑器/scenario-editor；Demo /demo-run-control；B1134/B1135/B1139入口修正，原quote与硬件判断保持；草稿不自动作用真实世界 |
| VUE-LIVE-CHECK | 类型/构建/业务及两桌面回归 | 通过 | 全量713/713，类型和构建通过；真实GET/WS只读及独立LiDAR11+6组验证，见vue-live-integration-2026-12-04与vue-live-lidar-2026-12-04 |
| VUE-LIVE-BOOT | 统一冷启动/会话恢复 | 未完成 | 启动脚本自动改写被安全审查拒绝（未给原因），未执行/绕过；当前真实UI使用已运行8001，README明确旧脚本不能替代该服务 |
| VUE-LIVE-RUN | 管理Run/测评与真实会话绑定、完整AI/硬件达标 | 未完成 | 未制造新Run归属或真实记录；不由页面融合推定原招标、后台部署、长期性能或P19/P21通过 |

## 技术评分设计重构 V1.2.0 §45（2026-12-04）

设计原文及56条逐项迁移索引位于`docs/technical-design/2026-12-04/`；投标“满足”与实施证据分开。用户裁决保留真实断线不转Demo、不降画质、29指标/8必过项（执行类4项）。

| 编号 | 设计依据 | 本轮状态 | 证据与限制 |
|---|---|---|---|
| TD-SOURCE | B0012/图1–4，四层架构与八阶段主闭环 | R00完成 | 180块/20图/56响应逐项提取，源SHA a04b8099bf2eee120bf59a53c7f524fc0dcd832e9adde993db64b5d36a84fc37；迁移计划及两项用户裁决记录 |
| TD-GATEWAY | B0012/B0112，适配边界与标准接口 | R01软件通过，未部署 | 只读8001 session→8000 gateway→Vue核验；257后端/163管理相关/724Vue回归通过，类型构建通过；启动被策略拒绝，待手动恢复实测 |
| TD-SOURCE-GUARD | 图9，传感器来源/时钟/实时性 | 软件通过 | uint64字符串、parent/generation、旧源清理、独立年龄、错误/取消/2秒总截止，非20Hz或原始无损归档证明 |
| TD-RUN | B0091/B0102，统一Run/不可变快照/同步六步 | R02c软件实接，现场未过 | 原EngineManager→单一网关client→controller/service/kernel/gate/provider接线；显式生命周期及同步step/advance隔离通过，默认关闭，真实场景准备受限，非自动算法/20Hz闭环 |
| TD-ALGORITHM | B0075/图10–11，四方式同契约及隔离/超时 | 待R03 | 实际被测算法/硬件/协议/样例需补；原REST摘要环不能冒充完整原始传感器算法输入 |
| TD-DATA-EVAL | B0022/图5–6，九类采集和29指标 | 待R04 | 保留29/8必过；当前真实Run归档未接通，不用SensorSuite模拟scan评真实CARLA |
| TD-DEPLOY | B0124/图19，独立部署与硬件性能 | 门禁未过 | 新后台启动blocked by policy，8000/8001当前无监听、CARLA仍在；manual-recovery.md给用户手动恢复步骤，不宣称已上线/P19/P21通过 |

## R02离线运行目标与执行内核 V1.2.1 §46

| 编号 | 需求 | 本轮结果 | 证据与限制 |
|---|---|---|---|
| R02-TARGET | 显式目标，真实不落Demo | 软件通过 | Task→Run目标/算法传递、null/legacy标识、新任务默认CARLA、未知adapter拒绝；终态缺目标及所有初始化/快照/录制/测评旁路有隔离测试 |
| R02-BIND | 场景/算法版本和源身份不可变 | 软件通过 | 完整算法历史、参数/环境版本化，中文hash同规范；旧版本缺配置拒绝，重试不重绑source/补缺项 |
| R02-PREFLIGHT | 只读检查与候选报告 | 软件通过，未部署 | POST engine/preflight、GET task/preflight；共用R01有界client；页面单在途/取消/换任务拒晚回，executionReady恒false |
| R02-KERNEL | 租约/幂等/截止/真实时钟 | 独立内核通过，未激活 | 24项内核隔离测试；LEASED→initialize确认READY，fence/UNKNOWN保槽/provider fatal防重写；没有生产provider或控制路由 |
| R02-REGRESSION | 旧业务和前端回归 | 通过 | backend281、管理进程内/ASGI125、Vue733；类型/构建通过；离线cross-module fixture不作实机证据 |
| R02-LIVE | 现场Run执行/20Hz/实物HIL | 未完成 | 8000/8001未恢复，真实provider/统一全部写入口/算法与硬件接口/原始归档仍未接；不以软件检查代替现场能力 |

## R02c统一写入门禁 V1.2.2 §47

| 编号 | 需求 | 本轮结果 | 证据与限制 |
|---|---|---|---|
| R02C-OWNER | 本进程单世界控制权 | 软件接线通过 | bootstrap实际共享gate、排队epoch/source/deadline、HTTP/WS/AI/旧入口拒绕行；持续autopilot/AI和安全状态阻止claim，native在途计数到实际结束 |
| R02C-PROTOCOL | 租约/幂等/期限/对账 | 软件通过 | request与command拒绝均留ID/指纹；同ID不重执行、异body冲突；gate先释放成功再清kernel lease，未知只GET |
| R02C-PROVIDER | bind-existing+原生同步执行 | 隔离正例通过，真实准备未过 | 无load/spawn/destroy，保存settings、真实tick确认、stop制动并恢复；当前原生字段/地图缺项导致规范化场景prepare拒绝，默认collector零写负例 |
| R02C-PLATFORM | 唯一业务Run与确认态 | 软件实接通过 | initialize确认READY、start确认runId/RUNNING，pause/resume/step/advance/stop/release/reconcile；无Demo计时/归档/测评旁路，总executionReady=false |
| R02C-FRESHNESS | 暂停与旧帧真实性 | 软件通过 | 同步冻结帧不以age增长判断线；新init要求新鲜；native profile只继承同源同帧实测年龄+经过时间，getter不续命 |
| R02C-REGRESSION | 回归与构建 | 通过 | backend/platform最终准确数量/命令见r02c日志；Vue733/733及类型/生产构建通过，未启动任何验收监听服务 |
| R02C-LIVE | 当前CARLA/硬件/完整20Hz闭环 | 未完成 | 8000/8001无监听，准备映射受限，算法/原始归档未接；30秒活动租约过期/UNKNOWN恢复未实现，P19/P21门禁保持 |

## R02d原生场景与PID功能基准 V1.2.3 §48–49

| 编号 | 需求 | 本轮结果 | 证据与限制 |
|---|---|---|---|
| R02D-RESTORE | 自行恢复真实工作站服务 | 8001成功，后续部署受阻 | PID21224/原world+ego+camera/实际S640/真实帧；8000启动和新8001重载工具审批拒绝，未执行/未绕过，当前仍旧观察版本 |
| R02D-NATIVE | 当前真实CARLA场景可捕获/核对 | 现场只读通过 | 新native判别快照，同Scenario/Version保存；Town10/5native+1aux/70check，0世界写，旧1.0不放宽 |
| R02D-CYCLE | 可执行功能基准闭环 | 实际模块隔离链通过，未正式加载 | 官方PID基准→控制→实际形态tick→真实回执，后台1–60步结束stop/restoresettings/release；非外部AI/20Hz验收 |
| R02D-OWNERSHIP | 暂停/停止/未知及资源保护 | 软件通过 | stop意图优先、丢stop回执GET对账，capture取消/超时保原读slot，native settings独立本地克隆，单世界gate保持 |
| R02D-INPAGE | CARLA控制留在工作站内 | 已实现 | 页内可收起共享控制面板，不导航回平台；旧closed-loop兼容，驾驶/LiDAR源画质不变，显式操作才写 |
| R02D-HIL | 外部AI/实物HIL/原始归档 | 未完成 | 官方PID使用地图/Actor真值，不能代替被测AI；正式新服务未加载，无现场执行闭环或20Hz证据 |

| R02E-ERROR | 项目/场景500分类与端口隔离 | 软件修复，管理服务未恢复 | transport503/真实500透传/无假列表；TM默认8100且显式port/跳8000与8001；前端26、backend23、platform9定向通过，现场项目代理503，启动审批阻断未绕过 |

| TD-BRAKE-API | B0075/81/87/89，图10–11，标准制动插件与版本切换 | 内置与REST软件链通过，正式服务未加载 | 可下载 Schema；注册/版本冻结/真实HTTP/帧回显/超时/停车恢复；同场景v1和v2分开Run，详见 workstation-config-report.md |
| TD-PARTICIPANTS | 交通流、行人剧本；场景导入 | 同页配置，软件链通过 | TM批量投放、按仿真时钟的分段行人，JSON版本保存及XOSC/XODR原件归档；标准XML实例化和现场写入未验证 |

| TD-BRAKE-FILE | CARLA 页上传、试跑并绑定新算法文件 | 工作站页与示例在线可读，隔离软件链通过 | Worker 执行示例二进制；算法版本持久化及回读、旧 Run 冻结、网关独立子进程、两帧控制回执及停车释放；当前管理代理 503，现场网关 runLifecycle=false，现场闭环待部署。 |

| WIN-START-ALL | Windows 双击一次启动或复用所有服务 | 现场恢复、重复启动与同源核验通过 | 2000 / 8001 / 8000 / 5173 均健康。原世界、自车、相机身份一致。默认启动与第二次运行共用 PID，详见进展记录。 |
| TD-BRAKE-FILE 现场复验 | 已保存的 WASM 插件进入真实 CARLA Run | 现场 2 步、STOPPED、已释放 | 执行 ID `6d5401e7-53a5-4283-86b9-8180f7a3784b`。末帧请求/施加制动均为 1。同一 ID 回放 404、测评 0 条。 |

| WIN-CARLA-VERSION | 总规格 §55，工作站选择 1.0 / 0.9 | 0.9.16 与 1.0 本机双向切换通过 | 浏览器面板读回 RPC 完整版本；重启偏好持久化；四服务健康检查通过。现场及测试范围见 2026-12-09 进展记录。 |

| DRIVE-03 / 工作站无车首帧 | RPC、旁观相机和车辆传感器状态分开显示 | 当前世界旁观和车载双视口均现场通过 | 核验旁观和车载 1280×720 图像、静止自车、相机与 LiDAR 共同父对象、浏览器连续帧。见 2026-12-09 工作站无画面进展。 |
| DRIVE-03 / 驾驶视口连续性 | 在同一窗口查看实时相机或同帧检测 | 实测两种模式，稳定 20 帧/秒待验证 | 同一世界、相机和双视口，分别实测 6.86 和 3.00 帧/秒。道路合批三个视角像素一致。详见 2026-12-09 驾驶画面卡顿记录。 |
| DRIVE-03 / 相机与点云刷新性能 | 保留图片画质和点数，消除重复 JPEG 和无变化的重绘 | 已部署，同源驻车实测 | 实时画面等长 20 秒由 5.30 增至 8.15 帧/秒，重复 JPEG 从 140 降至 0；独立 45 秒窗口 14.76 帧/秒。行驶实测及持续 20 帧/秒待验证。 |
| DRIVE-03 / 画面传输与状态采集 | 真帧就绪再返回，未变化的同源整圈不重传 | 已部署，同源驻车实测 | 两轮 20 秒相机画面 8.85 / 15.70 帧/秒，同期 CARLA 世界 9.41 / 16.13 帧/秒；Windows 状态采集 P95 约 1.22 秒降至 32–39 ms。 |
| DRIVE-03 / 720p30 可选相机档 | 同画质原图新增 30 FPS 设置 | 已部署，30 FPS 行驶待验证 | 当前自车停车锁仍生效，现场保持 720p20。切档、持久化与回退由隔离回归覆盖。 |
| DRIVE-03 / 人工接管与运动加速度 | 主视口接管、实体方向盘轴与车身纵向加速度 | 已部署，实体方向盘及力反馈待实机验证 | 实际 CARLA 自车原始 IMU 与同帧车体运动加速度分开核验，方向盘及踏板使用浏览器隔离夹具验证。 |
| DRIVE-03 / 人工接管碰撞 | 有效人工会话中的自车碰撞仍记录，由操作者控制制动 | 已部署，碰撞分支隔离回归通过 | 验证既有碰撞锁下允许人工接管，自动驾驶和 Run 仍锁定，独立停车及断线超时制动继续生效。 |

| TDS-018 / §60 | CARLA 全场车辆动力学基线 | 原生车型和托管车流功能通过隔离实测 | CARLA 1.0 实测轿车和 SUV 的加速、滑行、转向、制动、车间接触及 TM 控制，在同一仿真世界按 50 ms 步进；车型参数配置、侧滑和实车标定仍需专项验证。 |
| §60 / 实时闭环 | 同一 Run 的 20 Hz 推进与性能 | 50 ms 仿真步进通过，生产负载待验 | 车流同步复用现有 Run 租约。无渲染测试没有相机、LiDAR 和算法的阶段耗时证据，且仍出现单帧超过 50 ms。 |
| P20 / 全车 Chrono | 所有纳入测试的车辆共享同一接触求解器 | 受引擎源码构建条件约束 | 现有 1.0 引擎包未启用 Chrono。CARLA 专用 UE 5.8 fork 访问和 MSVC/Windows SDK 仍待就绪。 |
| §61 / R04 与新版技术要求 2.6–2.8 | 同真实 Run 归档、原生遥测回放和自动测评 | 遥测切片隔离实测通过，完整生产验收未通过 | CARLA 1.0 三帧及指令，重启管理进程后回放及测评仍可查。缺原始传感器与碰撞，结论 incomplete。详见 [整体生产验收报告](verification/production-acceptance-2026-12-10.md)。 |
| §62 / R04 与新版技术要求 2.4–2.8 | 相机、LiDAR、雷达原始帧归档 | 隔离样本通过，完整和长时覆盖待验 | 相机 720p 原始帧 12/12，全部摘要可复算。LiDAR 和雷达逐帧档各 8/8，10 Hz 雷达采样相位未知。回放摘要、凭证下载、损坏拒绝及异常状态覆盖软件回归。 |
| §63 / R04 与新版技术要求 2.5–2.6 | 同帧原始传感器和自车输入，外部控制与规划，归档可复查 | 隔离功能通过，20 Hz 未通过 | CARLA 1.0 两种原始传感器各 17 份，15 次有效控制以及错帧满制动同 Run 回放。完整推进 8/15 超过 50 ms，P95 120.09 ms。合作方模型和相机链路待验。 |
| §64 / R04 与新版技术要求 2.5–2.7 | 外部算法连续运行、操作员控制和故障停止 | 隔离功能通过，20 Hz 未通过 | 同 Run 1–60 步，逐帧确认和持久化，正常上限或旧帧故障自动停。两轮健康实测 35 步，P95 分别为 115.387、112.980 ms。 |
| §65 / R04 与新版技术要求 2.5–2.7 | 回执携带租约确认，扩展批次，写盘和停止资源保障 | 隔离扩展功能通过，生产性能未通过 | 35 步同机对照请求下降 25%；扩展 Run 128 与 240 步、两路原始样本和重启回放一致。分别有 39/128 和 10/240 次超过 50 ms。 |
| §66 / R04 与新版技术要求 2.6–2.7 | 同 Run 原生碰撞证据、停车及零碰撞必过项 | 隔离正证据通过，完整覆盖待验 | 原生碰撞帧与回调及回放一致，后续推进被拦截。已挂载静默、缺传感器均不可判定；重启回放三组均复核。 |
| §67 / R05 与新版技术要求 2.4、2.7–2.8 | OpenDRIVE 原件加载及可驾驶路网 | CARLA 1.0 样例闭环通过，0.9.16 地图加载通过，完整闭环未通过 | 1.0 六路段分岔路网通过原生几何、真实相机、驾驶、12 步 Run 和同 Run 回放。0.9.16 两次取得地图成功回执及原件摘要，尚无受控建车、活跃相机和 Run 的连续证据。OpenSCENARIO 执行和完整路网覆盖待验。 |
| §54 / 生产启动恢复 | 同一原生世界、代理身份与已有网关重连 | 启动器回归和现场就绪通过 | 46 项测试，包括进程变更、临时超时及世界变化。现场 2000、8000、8001、5173 通过复核。长时故障恢复待验。 |
| §54–55 / 网关入口与旁观会话恢复 | 正式入口装配、SDK 校验、建车确认后发布清单、复用原相机 | 双 SDK 离线通过，0.9.16 旁观会话实测通过 | [入口回归](../backend/test_gateway_bootstrap.py)、[恢复回归](../backend/test_carla_recovery.py)及 [2026-12-16 现场记录](progress.md)。本轮未验证 1.0 实机恢复和旧进程退出原因。 |
| §8、§12 / 新版技术要求 2.3 | Run 写操作权限 | 已有角色门禁回归通过 | 9 个写入口统一鉴权，未知身份停止请求实测 403。本机单用户默认继续使用，生产身份认证与加密待验。 |
| §68 / 新版技术要求 2.4 | 车道导向标线 | 原生箭头显示现场通过 | Town10HD_Opt 的 LiDAR 视口读取并绘制 8 个获得原生对象证据的箭头。 |
| §69 / 新版技术要求 2.4、2.7 | 人工接管交通告警与专项评估 | CARLA 1.0 隔离路口五个工况、HTTP 及归档通过 | Town10HD_Opt 路口 23 的红灯左转与错误转向可确认，红灯右转保持待核对。全路网、0.9.16 和正式 Run 违规评分仍待验收。[原生轨迹证据](verification/native-manual-traffic-cases-2026-12-11.json) · [网关与归档](verification/native-manual-traffic-gateway-2026-12-11.json) |
| 新版技术要求 2.4 | CARLA 路面摩擦系数 0.1–0.9 生效 | 未通过 | 原生轮胎接触、滑行及两车型的车轮倍率制动对照有实测，参数化场景的路面摩擦输入仍为未应用请求。[原生动力学](verification/world-dynamics-2026-12-10/native-chaos.json) · [车轮倍率对照](verification/native-wheel-grip-2026-12-11.json) |
| §70 / 新版技术要求 2.1.2、2.4 | 传感器精度来源、雷达时钟与观测身份 | 生产标定待验 | Demo 和 CARLA 精度独立报告。直连雷达使用原生世界时间和传感器代次，同帧诊断单独标识。真实感知 RMSE 需要对照标定过的目标几何、采样时刻与采集位姿。 |
| §71 / 仿真执行 | 仅用 CARLA 执行新 Run，旧记录保留其来源 | 现场只读及软件回归验证 | Windows 一键启动保留现有 CARLA 世界。实测真实相机、LiDAR、场景编辑、历史回放。旧 Demo 执行接口退役。真实精度、原生 Run 性能和 HIL 仍按各自证据验收。 |
| §72 / WS 驾驶 HUD | 油门与刹车回读、本地按键独立高亮 | 现场只读及隔离交互验证通过 | [现场截图](verification/driving-pedals-2026-12-12.png) 与自车 27 的 0% / 100% 回读一致。LivePresentation 和 live-integration 覆盖按键先于回读、百分比、非法值、同源保留与换源清空。未下发现场车控。 |
| §73 / RUN 实时闭环 | 20 Hz 逐步时序和异常批次判定、会话与归档优化 | 软件验证通过，隔离复验未达持续 20 Hz | [优化报告](verification/hil-optimization-2026-12-12.md) · [历史复核](verification/hil-timing-recheck-2026-12-12.json) · [隔离重试](verification/hil-isolated-retry-2026-12-12.json)。V1.2.27 基线三轮 720 步有 5 步超期，附加计时轮另有 3 步超期。临时连接复用实验仅 1/2 批满足时序。八轮错帧停车及重启复读通过。无实物台架证据。 |
| §73.1 / RUN 通信及归档 | 同 Run 算法连接、同一步网关连接、管理端确认细分 | 常规测试 2/3 批达到时序要求，持续验收未通过 | [复验报告](verification/hil-transport-and-checkpoints-2026-12-12.md) · [证据](verification/hil-transport-and-checkpoints-2026-12-12.json)。常规三批 720 步中 2 步超期。独立诊断组另有 1 步超期。旧协议、暂停、断链不重发、满制动和重启复读已核验，实物台架待验。 |
| §73.2 / RUN 线程及停车 | 同 Run 线程复用、过期回收、在途互斥与停车预留位 | 最终常规、诊断各一批时序通过，持续验收未通过 | [复验报告](verification/hil-worker-jitter-2026-12-12.md) · [分组对照](verification/hil-worker-jitter-2026-12-12.json) · [最终复测](verification/hil-worker-expiry-2026-12-12.json)。最终各 240 步，最长 36.880 和 48.155 ms。历史复测有超期。满制动、恢复回放及停车异常回归通过。平顺性超限，实物台架待验。 |
| §73.3 / RUN 收尾与归档 | 有界并发回读、发布复核、故障恢复、严格时序退出码 | 无渲染短批时序通过，渲染工况和实物台架待验 | [复验报告](verification/hil-stop-publication-2026-12-12.md) · [计时与回读证据](verification/hil-stop-publication-2026-12-12.json)。最终 240 步常规 34.281 Hz、诊断 31.223 Hz，均零超期。回放组装 3391.005 → 458.739 ms。平顺性超限，OpenDRIVE 相机工况受内存限制，生产精度和持续性未通过验收。 |
| §73.4 / RUN 平顺性与归档时钟 | 同 Run 原生投影、加加速度复算、尾帧及低频时钟、相机复验预检 | 平滑策略单项通过，最终四批时序未通过 | [报告](verification/hil-smoothness-clocks-2026-12-14.md) · [逐帧证据](verification/hil-smoothness-clocks-2026-12-14.json)。平滑四批 1.746–1.752 m/s³，原策略两批 7.680 m/s³。最终复跑 960 步中 15 步超过 50 ms。六次错帧制动及重启回读通过。带相机道路验证因资源不足未启动，物理精度和实物台架待验。 |
| P0-1 / 正式候选系列 | 固定版本、主机、4 客户端线程、3×240 步、零超时及故障回读 | 0/3 通过，P0-2 阻塞 | [候选系列报告](verification/hil-deadlines-2026-12-14.md)。三批分别 1、14、20 步超 50 ms，最大 86.806 ms，平顺性三批通过。 |
| §73.6 / P0-1 独立实时日志 | 保留严格模式，分离追加和批量刷盘，暂停排空，核验后发布，崩溃恢复，独立统计并复验 | 软件回归和离线读回通过，实时系列首批前受阻 | [报告](verification/hil-wal-2026-12-14.md) · [逐帧及预检记录](verification/hil-wal-2026-12-14.json)。现场四个服务保持运行。真实闭环、断电、原始载荷和长稳待验，未放行 P0-2。 |
| §74.1 / P1-1 车辆物理参数 | 质量、轴距、重心、轮胎、制动、转向及来源、版本、审计 | 软件通过，实车基准缺失 | [专项报告](verification/vehicle-physics-2026-12-14.md) · [档案说明](vehicle-physics.md)。同一原生 Model 3 两次静止读数，实车两车型两载荷档案 0/4，未写车或认定标定成功。 |
| §74.2 / P1-1 分段路面 | 绑定地图、车道、s 区间、干湿目标及未改对照，逐轮检查 | 定位通过，实际应用及物理回读阻塞 | [Town10HD 跨段预检](verification/road-adhesion-town10-2026-12-14.md)。两前轮试验段，两后轮对照段，缺实测材料和力，路面 μ 有效证据 0/6。 |
| §74.3 / P1-1 逐轮物理子步 | 原生材料、接触点、纵向力、轮载、滑移和物理时钟 | 独立组件回归通过，UE 编译与物理验收阻塞 | [引擎侧记录](verification/chaos-wheels-2026-12-14.md)。8 项 Chaos 源码指纹，4096 步合成测试，真实子步 0 条。缺 UE 源码、力单位核验和实测对照。 |
| §74.4 / P1-1 车辆动力学试验 | 参数应用回读与恢复、纵横向工况、执行器、曲线、误差与验收报告 | 修复后原生诊断 240/240，参数写入回滚 2/2，独立精度阻塞 | [操作与格式](vehicle-dynamics.md) · [首次预检 0/120](verification/vehicle-dynamics-2026-12-14.md) · [原始与修复后复验](verification/vehicle-dynamics-retest-2026-12-14.md)。两车横向激励覆盖从 0/120 到 120/120。缺实测载荷、路面、真实压力、质心侧偏和独立对照。 |
| §75 / 管理工作台 | 五项主导航、头像菜单、七项配置、真实只读预览、移除前端无用接口 | 前端 949 项及构建通过 | [回归记录](verification/workbench-2026-12-14.md)。实机只读与离线状态均已核对，未执行车控和 Run。 |
| §74.5 / P1-1 公开实测 | 车辆身份、空挡阻力标定、装载复验、信号来源与单位 | 9 次探测及 9 次复验完成，缺同车独立真值 | [空挡对照](verification/public-dynamics-2026-12-15/README.md) · [两车公开标量](verification/public-vehicle-specs-2026-12-15/README.md) · [路面](verification/public-friction-2026-12-15/README.md) · [实车信号](verification/public-signals-2026-12-15/README.md) · [试验台力通道](verification/public-tire-2026-12-15/README.md)。道路速度窗耗时最大绝对偏差 78.75% → 6.03%，不计作独立验证。 |
| §76.1 / A | 五入口与兼容层、能力注册表、任务预检及 Run 快照，关联回放与自动评估 | 单车结构回归通过，其他模式阻塞 | [对照与原始记录](verification/structure-a-2026-12-15/README.md) |
| §76.2 / B1137 | 单车原生传感器绑定、八种隔离输入故障、逐帧回执及恢复后测评 | 部分，8 项输入工况通过 | [故障证据](verification/single-b-2026-12-15/fault-eight-strict.json)。缺六类套件完整写入、实物精度和相机故障。 |
| §76.2 / B1136、B1138 | 精确车型、独占质量写入与恢复、速度夹角诊断、真实附着 | 部分，量产精度阻塞 | [车型、实测数值与限制](verification/single-b-2026-12-15/README.md)。未获得逐轮子步、六点附着和独立实车标定。 |
| §76.3 / B1140 | 自建云控、四车同场、签名调度、隔离注入、差异复算与重启回放 | 隔离部署部分达到，默认工作站禁止执行 | [11 组工况、两组中断与两组 240 步复验](verification/cloud-fleet-2026-12-15/README.md)。实际路口让行、完整路线调整、设备级网络故障和生产长稳未验收。 |
| §77.1 / B1151 | 前端统一平台入口、运行时独占世界、单步推进与未知结果锁停 | 软件验证通过，部署待核对 | [部署与回填](run-deployment-migration.md)。本机互斥与共享门禁不代替集群隔离。 |
| §77.2 / B1135、B1140 | 两种模式共用同场交通模板、种子、逐帧动作、确认和清理 | 部分，六类蓝图只读核对和离线组合通过 | [C 阶段证据](verification/traffic-c-2026-12-15/README.md)。缺实跑、剩余参与者与违规行为、实际 ECU 联锁。 |
| §77.3 / §62 | Run、资产、指标、帧、事件和告警统一查询，原始包完整性与离线导入 | 本地存储离线验证通过 | [归档工具](../backend/scripts/index_run_sensors.py)。未迁移现场库，未完成高可用和长期负载验收。 |
| §78 / B1138 | 制动复测、同车复位、续租回收、原持有者受限恢复、专项与通用评测分列 | 部分满足，生产未签收 | [阶段一门禁和证据](verification/stage1-99963e0/README.md)。身份限已登记运行链路，无法证实的原生写入仍隔离。实车精度及 HIL 待验证。 |
| §78.4 / B1138、B1139 | 制动场 OpenDRIVE 切换前退订、严格归档下的制动分段计时 | 部分满足 | [计时范围和失败边界](verification/stage1-99963e0/design.md)与[实测记录](verification/stage1-99963e0/README.md)。单场制动结果不能外推为任意地图或集群实时性达标。 |
| §78.5 / B1137、B1138 | 原始数据包限额、并行持久化与制动过载保护 | 部分满足 | [同机复验和失败记录](verification/stage1-99963e0/README.md)。仅制动专项接入推进保护，缺少长期满载和跨机存储证据。 |
| §76.1 / V1.2.54、V1.2.55 | 保持导航与旧书签、离线浏览器兼容及 JSON 附件识别 | 离线通过 | [21 项浏览器、1263 项前端单测与构建](verification/cluster-s0-2026-12-20/report.md)。现场和后端全量门禁仍有缺口。 |
| §78.6 / V1.2.56 | 方案 A 的 8001 原始采集、写入与只读下载分离 | 首批代码完成，未放行 | [124 项定向验证](verification/cluster-s1-archive/report.md)及[新旧版本交叉读取](verification/cluster-s1-archive/rollback.md)。未切换服务，未迁移 8000。 |
| §78.7 / V1.2.57 | 方案 A 四台设备独立部署、跨机身份与权限隔离、真实回执和故障对账 | 首批通信与制品完成，未放行 | [服务边界及配置](../deploy/cluster/README.md)、[250 项定向检查与九份制品](verification/cluster-four-hosts/report.md)。现场设备、全量状态迁移和性能未验收。 |
| §78.8 / V1.2.58 | 仿真、算法、缓存及归档源码独立，逐服务分发，模型与推理落位 I1 | 八个后端工程、九个独立制品完成，生产未放行 | [源码与发布入口](../services/README.md)、[打包与解压通信验证](verification/cluster-service-projects/report.md)。未进行全新设备安装、现场性能与 HIL 验收。 |
| §78.9 / V1.2.59 | 四个平级仓库独立克隆、构建、测试和发布，按版本使用通信协议 | 四仓 main 均已推送，GitHub Actions 通过 | [提交、构建及验证](verification/cluster-independent-repos/report.md)。未现场部署，未作生产签收。 |
| §78.10 | 场景模块独立源码、依赖、构建与部署，后续编辑仅影响模块 | 独立包安装、44 项模块测试与构建通过，平台全量门禁未通过 | [设计与范围](technical-design/scene-editor-isolation/README.md)、[模块实测](../modules/scene-editor/docs/isolation-verification.md)。真实资产适配与原生运行未完成，productionAccepted=false。 |
| §78.11 / 制作阶段 1 | 版本场景文档、道路/Actor 契约、旧格式只读迁移、唯一主库读回 | 契约与隔离 HTTP 验证通过，执行待接入 | [阶段报告](../modules/scene-editor/docs/stage1.md)、[契约](../modules/scene-editor/contracts/scene-document-v1.md)。完整投影、条件写入与版本读回验证；基线失败单列，productionAccepted=false。 |
| §78.11 / 制作阶段 2 | roadgen 六模板、OpenDRIVE 1.6、几何拓扑/摩擦校验、原件导入与预览 | 软件校验和独立模块已通过，CARLA 加载未验 | [阶段报告](../modules/scene-editor/docs/stage2.md)、[道路契约](../modules/scene-editor/contracts/road-authoring-v1.md)。六模板真实生成及字节读回通过，工具和 XSD 版本摘要锁定，productionAccepted=false。 |
| §78.11 / 制作阶段 3 | Actor 资产登记/版本/许可/真实 GLB 预览、引用删除保护 | 软件门禁通过，CARLA待验 | [收敛报告](../modules/scene-editor/docs/stage3-convergence.md)。模块139后端/61前端、真实上传v1→v2→v1、进程重启字节与版本一致；平台842项保留既有13断言失败/1导入错误，未改判据。productionAccepted=false。 |
| §78.11 / 制作阶段 4 | Blender 无头导入、分件、绑骨、碰撞/PBR 检查、完整包版本登记 | 离线软件门禁通过，CARLA未验 | [收敛报告](../modules/scene-editor/docs/stage4-convergence.md)。3样本双格式真实复读/8步登记/跨进程重启包字节一致，231后端/108前端及独立双包/跨版回滚通过。878平台保留既有13断言失败/1导入错误；UE扩展材质映射、原生Actor/物理回读未验，productionAccepted=false。 |
| §78.11 / 制作阶段 5 | SceneDocument 编排画布、路线/行为/环境、保存读回 | 部分检查点，暂停至前序放行 | [阶段报告](../modules/scene-editor/docs/stage5.md)。缺条件更新/完整撤销/拖拽实例化及100 Actor渲染证据，productionAccepted=false。 |

| §78.11 / 制作阶段 5（收敛） | SceneDocument 编排画布、真实资产/道路绑定、行为路线环境编辑、保存读回、历史保护与迁移 | 软件门禁通过；CARLA/XOSC/集群未验 | [阶段报告](../modules/scene-editor/docs/stage5.md) · [最终证据](../modules/scene-editor/docs/evidence/stage5-final-checks.json)。模块 API 241、Web 201、类型/构建通过；平台基线失败单列；productionAccepted=false。 |

| §78.11 / 制作阶段 6（离线导出） | aw-hil.scene-export/1、OpenSCENARIO 1.0 子集、XODR/XOSC 安全校验与 esmini 未配置门禁 | 离线软件门禁通过；esmini/ScenarioRunner/CARLA 未验 | [阶段报告](../modules/scene-editor/docs/stage6.md) · [契约](../modules/scene-editor/contracts/scene-export-v1.md)。API 250、定向导出 9；行为映射明确拒绝；productionAccepted=false。 |

| §78.11 / 制作阶段 7（离线导入） | scene-import/1 固定包准入、CARLA GPU 导入/回读/清理脚本 | 离线门禁通过；CARLA 真机未验 | [阶段报告](../modules/scene-editor/docs/stage7.md) · [契约](../modules/scene-editor/contracts/scene-import-v1.md)。API 256、导入定向 15；productionAccepted=false。 |

| §78.11 / 制作阶段 8（产品化） | 独立模块交付、中文页面审计、使用流程、打包与回滚说明 | 软件交付文档通过；CARLA/集群/生产未验 | [阶段报告](../modules/scene-editor/docs/stage8.md) · [使用流程](../modules/scene-editor/docs/user-guide.md)。Web 201、API 256、独立包回滚证据沿用；productionAccepted=false。 |

| §78.10–11 / V1.2.64 入口接线 | 主菜单进入独立新版、无配置不退回旧工作站、场景/版本深链接与真实名称 | 实际浏览器通过；身份/资产写入与完整运行链未验 | [报告与截图](../modules/scene-editor/docs/entry-integration-report.md)。模块 Web 210/API 256；主站 1150/1153，原 3 失败；productionAccepted=false。 |

| 合并工作项 | 取舍与证据 |
|---|---|
| 两版本择优合并 | 保留本地 S5/S6–8 入口、严格模型、保存读回、历史保护和真实资产/道路守卫；接入远程工具工作台、道路传递、手动车辆与动力学引用。见 `modules/scene-editor/docs/merge-design.md`。 |
| 合并边界 | 未接入 CARLA、XOSC/esmini、集群硬指标和生产签收，不改变旧失败断言，不把离线工具或 UI 视为运行通过。 |
| 两版本集成复验 | Web253/API及工具287、类型/构建、平台定向182通过；真实浏览器手动车辆/动力学→坐标审核→道路交接→保存重开、独立双包安装及回滚验证。平台全量906保留原13失败记录、主站1153保留原3失败。见 [合并报告](../modules/scene-editor/docs/merge-report.md)，productionAccepted=false。 |

| §78.14 / V1.2.66 | 场景编辑事务与SPA离开保护、未知结果只读精确核对、有限HTTP回执 | 模块Web301/API工具287、类型/构建通过，浏览器故障注入及独立包回滚留证 | [整改报告](../modules/scene-editor/docs/production-transactions-report.md)。跨会话持久对账、通用资产其他写路径及正式导出/工具/CARLA/部署仍按[生产复审](../modules/scene-editor/docs/production-acceptance-audit.md)整改；productionAccepted=false。 |
## V1.2.67 场景制作功能闭环（2026-12-22）

| 需求 | 当前状态 | 证据/门禁 |
|---|---|---|
| EX-01～06 / RUN-01 / DEP-01～02 | 已复现，尚未关闭 | modules/scene-editor/docs/production-completion-program.md与evidence/production-completion/stage0 |
| 阶段0基线 | 通过 | Web301，配置工具后API287，平台相关80；类型/构建通过，原始环境失败保留 |
| 正式场景制作到CARLA/任务报告 | 未接入完整链 | 须同写者租约、冻结/生成/回读/清理；禁止删预检阻断 |
| 人车工具与8010部署 | 仍未完整可用 | 功能验证先行；受信部署阶段7，未经阶段验证不得称可用 |

| V1.2.67需求 | 阶段1状态 | 证据 |
|---|---|---|
| EX-01/03/06 | 软件边界已通 | 权威版本/闭包/完整XSD/有限值/流式接收，API519；stage1-authoritative-export.md |
| EX-02 | 支持子集已通，其他部分 | 初速/路线/变速停车/三触发；无映射整单拒绝，后续补齐 |
| EX-04/05/DEP-01 | 未关闭 | 阶段2工具编排与可信探针 |
| RUN-01/DEP-02及后续道路建模部署 | 未关闭 | 阶段3–7，不宣称8010或CARLA可用 |

| V1.2.67需求 | 阶段2状态 | 证据 |
|---|---|---|
| EX-04/05、DEP-01 | 软件门禁已通 | API645、进程树/取消故障、真实锁esmini与record复验、三入口worker1；stage2-tool-report.md |
| ScenarioRunner/CARLA制作场景正式链、DEP-02 | 尚未接通 | 阶段3继续同一运行时写者/冻结/租约/读回/清理；不以esmini替代 |
| 现场8010与受信入口 | 未部署新制品 | 阶段7，功能阶段仅隔离验证 |

| V1.2.68需求 | 阶段3状态 | 证据 |
|---|---|---|
| RUN-01冻结/预检/租约/生成/回读/运行/清理 | 软件链已通，真机与真实原生资产部分未验 | stage3-formal-run-report.md；平台213、运行时1130通过/1基线失败/1来源条件跳过、最终定向60、跨包实际协议回执复验；缺资产审核仍阻断 |
| DEP-02正式验证器交付 | 已通 | 源码/运行包各主仓外verify/help/15协议用例，verifier-release-final-outside.json |
| 道路/编排/建模/资产/前端产品化 | 阶段4–6继续 | 保留当前未支持域，不用准备协议替身冒充功能全部完成 |
| 现场8010/受信入口、DEP-03未定义项 | 未部署/未验 | 阶段7，入口形态待真正决策；不编造DEP-03标准 |

| V1.2.68阶段4道路/编排 | 软件已通 | 道路/兼容/进程198、材料index146、离线esmini7/7；stage4-formal-road-editor.md；真机接触/物理/灯控未验 |
| 分段μsupport2 | 软件链已通 | runtime95、platform126、published replay/negative JSON；等效轮胎倍率，不是接触材料证明 |
| 画布拖拽/路线/触发/撤销重做/保存回读 | 已通 | Web443、browser-100-actors.json、真实隔离HTTP浏览器截图；缺模型/unknown安全门禁保留 |
| 100Actor性能 | 已测，非生产结论 | 前台46–56FPS，3840×2160缓冲、13.2M三角形；低初始样本保留，未降画质 |


| V1.2.69阶段5 | 软件链已通，人工/原生门禁未代签 | 真实Blender三样3/3、负例18/18；API979/Web479/平台144，stage5-modeling-asset-report.md |
| 人工质量审核与版本隔离 | 已实现软件门禁 | 精确配置/原件/包/帧/动力学摘要与审核者，审计先准入；缺批准/原生绑定正式冻结拒绝 |
| 新车型资产登记 | 待接入候选可登记 | 不借用Model3/Patrol档案，不扩runtime；UE映射/碰撞/物理与交通灯原生闭包未验 |
| 8010与正式可用入口 | 尚未部署新制品 | 现场添加对象401已复现；测试入口54661仅隔离验证，阶段7仍最后 |


| §78.14 / V1.2.66 | 场景编辑事务与SPA离开保护、未知结果只读精确核对、有限HTTP回执 | 模块Web301/API工具287、类型/构建通过，浏览器故障注入及独立包回滚留证 | [整改报告](../modules/scene-editor/docs/production-transactions-report.md)。跨会话持久对账、通用资产其他写路径及正式导出/工具/CARLA/部署仍按[生产复审](../modules/scene-editor/docs/production-acceptance-audit.md)整改；productionAccepted=false。 |

| §78.11、§78.14 / 制作阶段 5 | SceneDocument 编排、完整撤销、同场景更新/发布/重开、精确资源恢复 | 软件门禁通过，运行闭环待验 | [收敛报告](../modules/scene-editor/docs/stage5-convergence.md)。216Web/262后端包、真实保存重开及冲突/未知写，RTX3080的100真实GLB实例渲染与清理复验通过；非CARLA百车或生产性能，productionAccepted=false。 |
| §78.11、§78.15 / 制作阶段 6 | 标准导出前的完整文档/原件/精确引用检查、缺项诊断、真实工具及文件复读 | 准入诊断完成，完整导出门禁未过 | [阶段6报告](../modules/scene-editor/docs/stage6.md)。223Web/280后端包及真实隔离浏览器通过，64文件内容未变；车辆标准定义、语义编译、esmini实跑和独立复读仍未完成，ready=false、productionAccepted=false。 |

| §78.15、§78.16 / 制作阶段 6续作 | 标准车辆/环境定义、完整XOSC包、XSD/独立复读、真实esmini逐帧证据 | 真实工具及自定义夹具通过；当前业务场景缺项，阶段整体未放行 | [阶段6报告](../modules/scene-editor/docs/stage6.md)、[esmini记录](../modules/scene-editor/docs/stage6-esmini.md)。Web257、模块325、平台51/87子断言通过；官方esmini锁定并真实302帧/完整时钟回读。当前场景仍缺车辆类别/参考系/轴系/性能、标准环境和雨强度，CARLA/生产仍未验。 |


| §78.17 | 8010实际入口/真实来源模型可见性、既有身份衔接、显式资产版本替换 | 只读三类网格已现场显示；身份代码完成，现场策略待用户决定 | [本轮报告](../modules/scene-editor/docs/model-visibility-2026-12-23.md)。匿名资产仍401，不以来源样例冒充生产Actor，CARLA及生产未验。 |
| §78.16 / S6续作 | 完整标准天气保存保真、真实浏览器保存到esmini ZIP下载与独立复读 | 隔离真实业务样本通过，完整阶段仍有未映射项 | [独立验包](../modules/scene-editor/docs/evidence/stage6-real-package-2026-12-23.json)。302行真实输出不代替CARLA导入、物理、运行归档验收。 |

| §78.18 | 已完成场景分支合并master并保留两侧交易/合同/模型能力 | 合并冲突已解决，Web411/模块API375/平台80及110子断言通过，类型及构建通过 | 主线历史不覆盖，CARLA/生产门禁保留；本机凭据随后独立启用。 |

| §78.23 | 用户批准的本机受保护admin凭据与编辑器登录 | 已签发、ACL/DPAPI核验、8000启用、8010浏览器登录及资产200通过 | [启用证据](../modules/scene-editor/docs/evidence/local-identity-enabled-2026-12-23.json)。现库0资产，不造场景/运行；CARLA世界及网关身份保持。 |

| §78.24 | Windows start_all 编排独立场景服务、按需及强制前端重建、只读检查 | Windows 123项测试、真实类型/构建与重复启动复用通过 | [维护报告](verification/start-all-scene-editor-2026-12-23.md)。不改产品API/权限；现场验证误切后已恢复0.9.16，原引擎会话发生重建；当前用户登录与生产门禁未由本次验证。 |

| §78.25 | 平台首屏登录、Redis token 校验、15天固定会话、场景编辑 SSO | 平台相关66、场景编辑API22、Web714、认证前端51、Windows130通过；主站构建/类型通过 | [验证报告](verification/redis-platform-sso-2026-12-23.md)。当前无Redis listener、Docker daemon不可用、8000仍旧版、当前本机凭据未配置；没有现场登录/SSO验证。另列主站1项旧LidarScene SHA基线失败。 |

| §78.27 / V1.2.74 | 全页面同源业务 HTTP Bearer、下载/模型/纹理、内部入口复用身份；按改动选择测试类 | 127项定向测试通过；两套前端类型/构建，现场静态入口另核对 | [文件与测试映射](verification/http-token-page-coverage-2026-12-23.md)。用户 Chrome 登录点击链未实测，不代替生产验收。 |


| §78.24 / V1.2.71 | 建模候选制作、冻结审核、唯一资产登记、场景/任务精确冻结、独立交付 | 参数化建模资产链实证通过；GUI完整人工操作未验；CARLA blocked | 模块API1187/前端739/运行时36及15子断言；真实三类平台/GLB/ZIP读回、场景3/3重开、v2不改旧task、Run409；平台77/110子断言另2旧夹具失败，独立125静态/27HTTP及实际8010通过；[交付报告](../modules/scene-editor/docs/modeling-production-delivery-2026-12-23.md)。productionAccepted=false。 |
| §78.25 / V1.2.72 | 本机已有admin显式改密、登录前后端规则一致、原身份门禁保留 | 软件与实际8000/8010身份验证通过 | DPAPI8/场景23/平台10及7子断言、Web751和基线登录构建通过；正确密码200、错误/旧凭据/匿名401，实际脚本minlength=1。见[报告](verification/local-admin-password-20261224/report.md)，内容包与生产未验。 |
| §78.26 / V1.2.73 | 自主建模不要求外部许可/原件、创建类型准确、已有原件处理显示禁用原因 | 界面及真实Blender制作通过，8010前端已更新 | Web763、类型/双版本构建通过；隔离浏览器自主车辆GLB109248/FBX86268字节、独立复读及user-authored包声明，外部授权字段保留。见[报告](verification/model-creation-20261224/report.md)，CARLA/内容包门禁不变。 |

| §78.27–78.28 / V1.2.75 | 真实原件来源与语义、完整包审核、唯一资产独立读回、内容构建生命周期和完整发行清单 | 第一辆真实车辆发布读回通过；全链未闭环 | mdl-8f1246ea3112@1，GLB13910804字节、包28146518字节；摘要与截图见[阶段进行报告](verification/production-chain-20261224/asset-stage-in-progress.md)。Web763/构建、建模59、内容工具8、运行时30、独立包装18/345子断言通过；UE执行、新人/灯、正式Run仍缺证据。 |

| §78.29 / V1.2.76 | 全质量车/人/灯完整交付、审核、唯一平台发布及独立读回、失败/重启 | 阶段2制作资产通过；原生/全链未闭环 | 三类现场ID/源/包摘要、完整行人像素与动作证据见[阶段2报告](verification/production-chain-20261224/stage2-assets.md)。Web765、场景API450、平台80/129子断言、工具/交付12；原生蓝图/Actor/Run无证据，productionAccepted=false。 |
| §78.30 / V1.2.77 | 真实道路/GLB剧本、事件/停止线/判定/时间轴、精确摘要和不可变版本 | 阶段3制作门禁通过，原生全链未闭环 | 超车/红灯现场v2、浏览器参数修改与重启恢复、8失败路径/坏车道拒绝；Web772/API157，详见[阶段3报告](verification/production-chain-20261224/stage3-scenes.md)。engineVerified/productionAccepted=false。 |


| §78.27–78.28 / 阶段4 | CARLA 1.0目标metadata、UE5.8隔离导入/Cook生命周期、原生内容证据持久化 | 构建器与失败路径修复已通过测试；云机隔离复制首次因受控Definitions.def链接阻断，UE/Cook/挂载未验 | [阶段4进展](verification/production-chain-20261224/stage4-content-build-progress.md)。工具18项、内容接口9项、资产注册37项通过；`engineVerified=false`、`productionAccepted=false`。 |

| §78.31 / 阶段4 | 目标1.0 metadata、隔离UE构建、真实蓝图唯一派生、行人/交通灯原生资格门禁 | 软件门禁与失败路径通过；云机隔离复制进行中，真实UE/Cook/挂载未验 | `stage4-content-build-progress.md`、云机链接/Blender/隔离回执；内容工具18、场景内容10、simulation内容32、资产37通过；`engineVerified=false`、`productionAccepted=false`。 |


| §78.32 / V1.2.79 | 各模块自己包含 API、业务代码、契约、测试和部署入口 | 源码归属与定向软件验证完成；平台全量门禁仍阻断 | [交付报告](technical-design/module-ownership/report.md)、[43模块清单](technical-design/module-ownership/module-inventory.json)。前端978+2、后端最终153及26公开API/装配、服务89、发布边界21项各自通过；组间有重叠不累加。157唯一失败可在原入口复现，未修改判据；未切换现场服务，productionAccepted=false。 |


| §78.33 / V1.2.80 | 一级功能收拢，数据存储独立，内部子模块仍自包含 | 本轮源码与定向验证完成，既有整体验收门禁保留 | [收拢报告](technical-design/module-ownership/consolidation.md)。根6目录；最终HTTP43/公开API26/发布边界15项通过，71同对象兼容、6默认路径、155 OpenAPI一致，存储ingest/archive显式入口打包通过。未切现场，productionAccepted=false。 |


| §78.34 / V1.2.81 | 按独立部署进程拆分源码工程 | 历史记录；源码位置由§78.35纠正，生产验收门禁保留 | [历史进程报告](technical-design/module-ownership/process-ownership.md)。原根services目录组织已被更新，当前[进程登记](../modules/processes.json)位于modules。 |

| §78.35 / V1.2.82 | 独立服务包实际移入所属功能模块，各自拥有API、业务、契约、测试、部署 | 实际迁移及定向软件验证完成；既有失败和生产门禁保留 | [本轮报告](technical-design/module-ownership/module-contained-services.md)、[51份模块清单](technical-design/module-ownership/module-inventory.json)、[进程登记](../modules/processes.json)。六个功能含九个服务；平台71同对象别名/公开API30/HTTP43/155完整OpenAPI、1934文件同路径同摘要；模块检查/八角色打包、发布边界23/691子断言、运行时112+引用修补5、Windows72、场景边界30/Web88/类型构建/双包仓库外验证通过。场景集成1项和API7项旧失败均原入口复现，未改判据。组间有重叠不累计；未启动现场服务，productionAccepted=false。 |


| §78.36 / V1.2.83 | 平台与仿真持久数据也归模块内服务，消除根services路径依赖 | 实际数据迁移及定向验证完成；生产门禁保持 | [报告](technical-design/module-ownership/module-state-migration.md)。平台1929+仿真1文件逐一同大小/摘要；默认路径和Windows入口更新；平台20/10子断言及71别名、Windows/仿真62、发行与边界15/674子断言通过，组间不累加；根services移除，生成缓存可恢复归档。不切现场、不连接CARLA，productionAccepted=false。 |


| §78.37 最终整合 | 六类考试/冻结/同帧/判卷/留档及故障路径 | 工作区实现与分项真实证据交付，生产未验收 | [总报告](verification/ai-exam-20261225/implementation-report.md)，各类型Run/指标/测试/未闭环逐项说明；productionAccepted=false |
| 原生换道与移动红灯最终工况 | NPC换道三确认帧/后229帧保持；红灯320帧，停车1.855≤8m、违规0 | 原生动作/红灯scene规则实测通过，被测主车超车未通过、碰撞整体不足 | [换道](verification/ai-exam-20261225/overtaking-06-native-review.json)、[红灯](verification/ai-exam-20261225/stage1/actual-moving-red-06-evaluation.json) |
| 同场景换版本复测与版本对比 | 两次40帧同scene及条件，新算法声明版本、8可用指标差值/不可用值null | 真实工作流已证；相同参考源码，不声称性能提升 | [独立对比复核](verification/ai-exam-20261225/stage1/actual-version-comparison-review.json) |
| 云控真实四车/原生位置判冲突 | 140帧双ACK及560车帧真值；四区各一车进入 | 采样pair occupancy0，优先顺序unavailable，整体inconclusive | [真实四车复核](verification/ai-exam-20261225/stage1/actual-cloud-four-02-truth-review.json)，非共享路口/碰撞证明 |
| HIL原始信号与监控证据 | 六字段帧头、映射、原input/output/status/monitor、急停沿网关到档案保留 | 软件真实mTLS链43项/19子测试，物理台架blocked | [留档报告](verification/ai-exam-20261225/stage1/hil-evidence-and-evaluation-revisions.md) |
| 最终干净部署与普通用户 | 六服务新环境安装/新目录check/import/pipcheck及mTLS，GUI控制20帧；前端29项/类型构建 | Windows与协议范围通过，目标集群/相机/硬件/性能门禁保留 | [最终包](verification/ai-exam-20261225/deployment/final-packages.json)、[普通用户证据](verification/ai-exam-20261225/ui/browser-report.json) |

| 四种适配器真实软件验证 | 本机进程、真实TCP mTLS gRPC、真实Docker不可变协议镜像及HIL网关mTLS链 | 软件协议与资源生命周期通过，物理域控/跨主机/生产模型未验 | [容器4项/0跳过](verification/ai-exam-20261225/stage1/container-local/report.md)、[gRPC](verification/ai-exam-20261225/stage1/grpc-adapter-final.txt)、[HIL原件链](verification/ai-exam-20261225/stage1/hil-evidence-and-evaluation-revisions.md) |

| §78.38 / V1.2.85 | 场景编辑操作收敛；道路生成工具本机真实接线 | 文件/工具菜单与三栏视口；六模板真实生成/校验/导出，内置地图和仿真门禁保持 | [实测道路证据](verification/ai-exam-20261225/editor-usability/roadgen-evidence.json)，页面/测试与部署结果见[本轮报告](verification/ai-exam-20261225/editor-usability/report.md) |
| B1139 / §78.39 / V1.2.86 | 已保存道路拖入画布并参数配置 | 道路库拖入/平台复读/单次撤销重做和真实尺寸重生成通过；整图坐标保持 | [道路拖拽](verification/ai-exam-20261225/editor-usability/road-drag-evidence.json)；单个OpenDRIVE引用，非鼠标平移/多路拼接，不标整条环境等要求全部通过 |
| §78.40 / V1.2.87 | 车辆、行人、骑行者、交通灯、障碍物、路面标线统一拖入/移动/航向 | 六类软件交互通过，真实灯GLB拖入/移动/旋转/撤销重做通过，现场已发布 | [Actor实测](verification/ai-exam-20261225/editor-usability/actor-drag-evidence.json)、[报告与测试](verification/ai-exam-20261225/editor-usability/report.md)；本机缺行人/标线登记原件，落点为z=0制作平面，非CARLA能力证明 |
| §78.40 road-marking | 斑马线独立静态类型、无碰撞、完整文档保真 | 模型/登记/保存契约通过；XOSC/原生语义未接入保持拒绝 | 仅标线允许none碰撞；真实GLB/来源/坐标/版本仍必需，productionAccepted=false，见[限制](verification/ai-exam-20261225/editor-usability/report.md) |
| §78.41 / V1.2.88 | 紧凑资源拖拽与多Actor组移动 | 实测Ctrl选中两Actor后拖动任一个，两对象共享ENU增量；单次撤销及清理通过 | [真实组拖证据](verification/ai-exam-20261225/editor-usability/group-drag-evidence.json)；完整原件摘要仍在提示/诊断中，旋转不绕群组pivot |


## V1.2.89 四项正式闭环（当前状态，未签收）

| 规格 / 项目 | 要求 | 实现与状态 | 证据及未闭环 |
|---|---|---|---|
| §78.42 / V1.2.89 缺口一 | 编辑保存精确资产/位置/路线/触发/行为/判定、发布不可变版本、任务冻结及资格拒绝 | 预检/冻结重验/标线专用阻断与定向测试已实现；真实API在缺主车前置门禁422，无新场景/版本/任务 | [软件门禁](verification/ai-exam-20261225/closure-v2/gap1-editor-run.md)、[公开API失败](verification/four-gates-20261225/gap1-public-api.md)。无自制engineVerified车辆，正向正式Run及完整场景未验证资产冻结负例未闭环，不用官方相似模型替代 |
| §78.42 / V1.2.89 缺口二 | 每帧安全事件/来源/序号/数量/缺失/完整性，迟到重复丢失留痕，无收齐证据禁止零碰撞通过 | 软件receipt/incident/归档/判卷门禁已实现；原生完整性来源未接入 | [安全观测](verification/four-gaps-20261225/safety-observation.md)。CARLA event-only无可验证watermark，complete=false；fixture或等待不代替，真实三工况及连续无碰撞正例待证据 |
| §78.42 / V1.2.89 缺口三 | 被测主车自主超车，原生变道/横移/净距/回道判定、放弃/中止及两轮一致 | 原生阶段与几何/终态评价已收敛；缺自主超车对象与真实全过程正例 | [超车复审](verification/four-gaps-20261225/safety-observation.md)、[当前验收表](verification/four-gates-20261225/report.md)。NPC换道不代替主车，剧本不操纵主车，真实失败路径待本轮实测补录 |
| §78.42 / V1.2.89 缺口四 | 四车共享冲突区，云控顺序/让行/速度、ACK及原生回读，异常停车及同Run回放 | 软件预约/独立路线/执行物冻结/协议故障/原生时序评价已实现；正在本轮正式实测 | [四车实现与边界](verification/production-closure-20261225/cloud-shared-implementation.md)。中心点占用不等于车体扫掠或完整无碰撞；最终Run/评价/档案/普通用户截图由[主报告](verification/four-gates-20261225/report.md)补录 |
| §78.42 / V1.2.89 交付门禁 | 逐项正式Run ID、精确版本、帧级原件、评价、归档回放及普通用户截图，生产未签收前保持false | 本轮工作进行中，不宣称完成，不填未经核对的最终Run数 | [主报告及证据分级](verification/four-gates-20261225/report.md)。正式/隔离/fixture/影子分别记录，HIL blocked；不提交不推送，不修算法成绩，不扩建模内容包/140动力学/硬件性能；productionAccepted=false |

2026-12-26取证补录（前述中途状态保留）：本轮正式12次尝试见[索引](verification/four-gates-20261225/formal-run-index.json)。缺口一仍blocked且最早保存前置422，未假称完整冻结负例通过；缺口二原生307碰撞失败及零事件inconclusive已证，drain与正式迟到/丢失仍未接入/未验证；缺口三正式5秒放弃失败已证，两轮自主全过程/变道中止未完成；缺口四两次1600帧共享顺序/所选指标通过及三v2故障原生停车、回放已证，浏览器配置冻结启动评价分页已走通，完整无碰撞仍不外推。相关类型/构建/测试与包边界通过，已修长归档/代理/分车指标。[最终报告](verification/four-gates-20261225/report.md)明确全部余项，完整验收未通过、productionAccepted=false、未提交未推送。
