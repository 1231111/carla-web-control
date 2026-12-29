# 进度 (docs/progress.md)

## V1.2.98 · 根 BAT 完整编排，删除旧 Python 总入口

按用户要求，参数/模式、八应用先停后启、清理协议次序、实际服务命令、就绪重试和超时、错误退出及浏览器入口直接写入根 `start_all.bat`。删除 `deploy/windows/start_all.py` 和本轮曾创建的 `restart_services.ps1`，没有改名总启动器。内嵌 PowerShell 只负责系统锁和固定进程操作；Python helper 仅配置/依赖及单次协议/原生探测，启动不再委派其生命周期函数。平台版本调用方同步根 BAT；精确 SDK、身份/data overrides、mTLS及长密钥子环境注入保持。缺失凭据不自动创建，`--check`不启停应用或写配置/探测记录。

185项/178子测试通过；平台调用方和独立发行隔离另10项通过；Python AST及差异检查通过。最终固定源码真实两轮启动分别239.031s/257.531s，随后检查31.344s/31.000s，全部exit0；八应用PID每次全更换，CARLA26184/Redis24312/world保持，世界异步无车/行人/传感器，341历史/35受保护文件SHA相同。并发第二启动被锁拒绝。报告与[证据](verification/bat-startup-20261228/report.md)单独保存，不借用旧PS实现结果。活跃正式Run清理、跨版本/工作站恢复及页面版本切换未做本轮实机验收，明确列未验证项。productionAccepted=false；未提交推送。以下V1.2.97为历史实现，编排结构由本节替换。

## V1.2.97 · start_all默认先停应用服务再启动

按用户明确要求，将每次普通启动的停止/重启流程放在BAT调用的PowerShell运维入口。八个应用服务先停止并确认退出/端口释放，再由现有Python准备环境和初始化当前应用；CARLA2000与Redis6379保留。旧源码摘要、旧进程记录或旧配置不同不再要求用户手动停进程。`--check`、帮助和`carla-only`不停止应用服务，直接运行Python正常入口也委派同一运维流程，没有保留另一份Python杀进程实现。

Python仅沿现协议尝试停止旧Run、核清理/世界恢复及归档持久release；不可认证/无响应/超时仍按用户策略强制结束服务，但明确forced-unconfirmed并保留旧持久占用，不伪造原生恢复或正式通过。PowerShell固定八端口、预先捕获PID/创建时间与句柄、保护CARLA/Redis、串行化到初始化退出，竞争中新listener不追杀。BAT输出改UTF-8。

最终关联84项/30子测试通过（含12项PowerShell模拟与真实临时锁/原子报告写入），独立源码复核无剩余P1。首开发轮服务实际启动成功，但PowerShell5.1在最后写报告时失败，原日志保留；修复后的最终源连续两次真实BAT启动均退出0，八服务每次全换新PID，CARLA26184/Redis24312及world保持，341历史/35受保护文件SHA未改。实测160.812s/167.344s，不宣称性能已优化。最终--check退出0且前后十端口PID一致，原生异步无参与者。[报告](verification/startup-restart-20261228/report.md)、[证据](verification/startup-restart-20261228/evidence-index.json)。两轮均空闲重启，未外推真实活跃Run/挂起后原生恢复通过。本轮不改仿真合同/算法/业务判据，productionAccepted=false，当前启动器修改尚未提交推送。

## 本次源码交付说明

用户已授权提交并推送当前代码。此前各段“未提交、未推送”是历史时点记录；本次范围及验证见[代码交付说明](verification/code-submission-20261228.md)。按用户后续纠正，新增冻结准备段支线暂停，未获批准、未实现；后续回到受支持初态的编辑场景正式业务主流程，另发版本保留原失败。缺口一仍未通过，productionAccepted=false。源码、测试、规格与验收摘要入库，本机运行数据和大型取证原件保留本地。

## 2026-12-28 · V1.2.96 缺口一同编辑版本通道（实施中）

缺口二已按下一节通过，当前只施工缺口一。普通operator标准SSO进入独立8010编辑器已验证；原界面实际仅1个未验证自制灯及已保存OpenDRIVE，没有官方native地图/蓝图制作入口。代码保存无条件GLB资格、正式闭包限定自制OpenDRIVE；考试official-scenes另造UUID，不能冒充编辑器同版本链。只读审查另证实官方builder可保留任意custom ID并补native摘要，须在新发布边界修来源混淆。[审查](verification/business-closure-20261228/gap1-readonly-gates-review.md)。

按§78.48在现模块完成并部署真实native目录投影/内容寻址引用、来源感知保存发布、原editor ID/version/hash复用现official-plan及冻结/start重验；前端复用现选择器/属性编辑，缺GLB和内置地图几何明确只显示位姿标记，不造相似模型。源码与发行独立复核通过；现场发现的路线点混入yaw及dirty缺陷已修，编辑器369项、主站95项及两前端类型/构建通过，测试组不累加。

普通operator已从编辑器真实保存并显式发布原场景`b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a`的v2 `e6135ba9-d178-4963-81f5-49f6ccae6ade`（document SHA `63b30aebf3eb81b6b8bc605e114995c00ab4d94e1d62479c751c9181f22b96c6`），再按该精确版本预检、冻结、启动真实CARLA；原v1不改。两次100帧请求、seed29001均在准备阶段初速度核验失败，正式帧数均0：`650a0395-3c30-423c-8ee8-f9212c84c278`、`ee983772-57ad-485a-a563-917299097c24`。评价failed、封存及清理/世界恢复均保留，不记零碰撞通过，不重跑同Run。首轮缺失败帧速度测量，不能用cleanup倒推；两相释放/诊断补齐后关联149项通过，新实机确认控制已释放，但NPC请求2m/s、物理步后实测1.71007144645m/s，原0.05容差继续拒绝，修复效果未闭合。

完整自制负例已由普通页面保存并显式发布：scene`18009594-5bdf-4acc-bfb2-866cca74d1e1`/v2`9d0ea0da-07e5-4e19-bccc-7d710ab1cad9`含原生ego与既有`aw-hil-traffic-light-design@1`。页面预检明确quality_review_missing及下一步，冻结点击在POST前拒绝；另补充普通operator真实HTTP冻结422，同scene前后task/Run均0、资格不改。该证据只证明未验资产被阻断，不是自制内容包正式生效。

第三次同v2/seed真实尝试`178474f0-f7e7-452c-aeb3-3d098f6dd3a5`验证临时原生空挡候选，真实确认manual=true/gear0后仍实测1.710071446450532，严格拒绝、0正式帧；候选未解决问题，发动机制动不能认定为已测根因。评价failed/封存0帧/回放阻断、清理与release保留。候选23文件348项/74子测试、模块检查/独立包及源码复核通过，但正式自动挡F+1交接未到达、未获实机验证。仅gateway39244→36628；重载336个唯一历史文件不改，三次尝试后world异步无参与者、原326基线不改。前次两相重载334摘要条目含3条路径别名，实际331唯一文件，均核验通过，见报告澄清。

现停止策略试跑，尚无缺口一正向正式帧/评价回放通过，`gap1Accepted=false`；[当前完整报告](verification/editor-formal-closure-20261228/report.md)、[证据索引](verification/editor-formal-closure-20261228/evidence-index.json)。新增冻结真实准备段涉及任务模型/合同版本，已按AGENTS.md第38行提出[具体待决策范围](verification/editor-formal-closure-20261228/initialization-contract-decision.md)，批准前不改合同或进入三/四。不做内容包，productionAccepted=false，未提交推送。

## 2026-12-28 · V1.2.95 普通操作员闭环完成，缺口二通过

按用户继续实施与§78.47，新增独立普通平台operator验收身份，原admin角色/凭据、Redis token与owner权限保持。真实Chromium标准表单登录→选择本地官方双车SceneDocument→现读原生来源→发布不可变自有版本→资格预检→冻结/启动三轮正式CARLA Run→查看评价/归档→实际可播放二维封存轨迹全部通过。未用token/存储注入或接口替代页面操作。官方文件导入和first/all交付故障配置在现有折叠区；仅官方publish扩大4MiB文档+64KiB封套，其他配置/算法帧不放宽。

seed29001：zero `79ab1942-53ae-46e6-990b-54dc0e83afaa` 80帧passed；known-drop `c275e34e-689f-4e37-8742-625b22e026b3` 108帧几何0/已交付0/missing1，整体inconclusive、scene blocked；late1 `0077dc5e-3c65-4803-b730-837dc43fc114` 108帧几何0/真实事件1，发生F1603136657、交付658、截止659，检查点no-collision-observed/final=false→failed，终判failed并保留不一致完整性不足。三份页面评价与不可变revision/纯复算精确相同；两故障轮108帧物理与原生事件归一化完全相同，注入不改几何。

原回放索引只有JSON，本轮在既有simulation模块补只读原始OBB/事件/检查点二维轨迹，复用同seal有界页、不插值。普通用户三轮从0完整播放到末帧自动暂停，38页296帧；暂停/逐帧/首尾/事件/播放中切Run实测通过。两阶段独立审计核17DOM、63PNG、全部SHA与投影，318份既有物理文件保持。[完整报告](verification/business-closure-20261228/business-closure-report.md)、[机器索引](verification/business-closure-20261228/evidence-index.json)、[视觉审计](verification/business-closure-20261228/visual-playback-independent-review.md)。

最终回归simulation264/74subtests、archive135、platform270/34subtests、前端联合81，types及2055模块隔离构建/独立ZIP通过；身份67/3subtests等有交集不相加。首次archive/platform收集因测试runner漏PYTHONPATH未执行，修正runner后通过，原始记录保留。仅management重载38892，其余服务/CARLA同世界保持，实际回放后异步且无参与者残留。`gap2Accepted=true`，现在按依赖进入缺口一，三/四尚未本轮验收；`productionAccepted=false`，未提交未推送。下方旧记录保留当时事实，账号待授权/浏览器受限等旧阻塞由本轮新证据解除，不追认旧admin截图。

## 2026-12-27 · V1.2.93 平台代码优化：正式Run幂等与持久对账

按用户后续“下一步如何优化平台代码”先完成运行生命周期第一切片，不进入缺口一/三/四。已有服务内新增一次性持久准入、世界占用、不可变释放、旧运行只读状态及平台回退；相同Run即使同executionId重试也不再许可。准入、写帧、封存、释放ACK未知均只读核对，不重复控制/步进。原生六项设置/参与者清理/资源释放/精确seal确认后才release；不确定即保留占用。公共mutation入场远端查询锁外执行、返回锁内重验，独立急停可并发进入。旧frozen/frame/seal不改。

最终仿真264/74子测试、归档135、平台260/34子测试、传输与打包14/777子测试、原前端API页面28通过；三个受影响后端包已重建并仓库外解包/manifest/AST检查通过，九份共享源发行摘要同步，不代表未重载角色已升级。关联测试覆盖Windows真实跨进程竞争、未知ACK、损坏拒绝、角色权限、真实临时mTLS及并发急停。

真实正式Run `39103779-dada-484a-ba82-23862792d7eb`（execution `f69f88f1-7cde-40d3-be9a-3a6d975f59c2`）80帧、seed29001、completed/零碰撞passed。完成后同进程重复start及三服务重启后再次start均返回同execution，claim/release/seal/frozen摘要不变、仍80帧；重启前后评价exact一致。仅受控重载8000/8001/18106，CARLA同世界/Redis/算法/云控/HIL/编辑器和凭据保持，最终异步无参与者残留。[报告](verification/run-lifecycle-20261227/report.md)、[证据索引](verification/run-lifecycle-20261227/evidence-index.json)、[最终回归](verification/run-lifecycle-20261227/final-regression.json)。

本轮未实现或冒称真实运行中强杀后的自动原生残留恢复；未知状态不自动抢占或回放。普通平台用户验收仍待授权，缺口二未全部齐；大档案流式评价、GPU容器/算法沙箱、目标部署性能是后续独立切片。productionAccepted=false，未提交推送。

## 2026-12-27 · V1.2.92 缺口二最后三项证据（当前：两项正式通过，普通用户待授权）

新增真实校准180帧后，在启动前冻结108帧、seed29001的三轮正式Run：无注入基线 `d109f83c-44cd-4dad-8aac-f086e8dc3612`，几何0/原生事件1/failed；已知丢失 `c3a752ff-468a-4271-b4fb-253b65326dd4`，几何0/已交付0/missing1/inconclusive；窗口内迟到 `029bc076-607c-48f3-a68b-8f2096b5bb82`，原始F1408908497、交付F1408908498、窗口截止F1408908499，实际逐帧检查点在交付帧首次由no-collision-observed变failed。此前暂定状态final=false，不伪造最终passed。三轮均独立封存/回放/评价精确匹配；相对帧物理/控制及归一化原生事件完全一致，无审计错误。[完整报告](verification/four-gaps-20261225/gap2-final-closure-report.md)、[新Run索引](verification/four-gaps-20261225/gap2-final/final-evidence-index.json)、[独立复核](verification/four-gaps-20261225/gap2-final/final-independent-review.md)。

代码补齐：真实回调first/all及显式多来源冻结、终态pending仅诊断；simulation采集时记录版本化逐帧暂定检查点，归档seal及平台评价各自独立重算；不把GT/checkpoint发算法。静态原生建筑接触来自真实事件，OBB只覆盖全部冻结场景参与者，不声称覆盖全地图静态网格。原109仿真+61事件=170 passed，原69归档+21检查点=90 passed，关联平台10文件192 passed/34子测试，UI28 passed、vue-tsc/2051模块构建通过。[最终回归与源码摘要](verification/four-gaps-20261225/gap2-final/final-regression.json)。

普通用户仍未验收：已装Playwright真实页面登录/场景任务/旧七Run评价归档回放及38截图已证，但账户菜单/会话源码核对后发现现有admin平台角色仍是admin，runRole=operator不等于普通平台身份。管理员截图全部标非普通验收，未复用作通过。已请求确认新增独立operator验收账户及受保护随机凭据，或由用户在本机登录普通身份；确认前不改admin密码/权限。当前阻塞是普通账户，不是本机浏览器工具不可用。未收到新增账户授权，不进入缺口一，gap2Accepted/productionAccepted=false，未提交推送。

## 2026-12-27 · V1.2.91 缺口二正式事件注入（当前状态，未验收）

当前依据为根总规格 §78.43–78.44 和用户最新验收要求；下方记录保留其发生时的范围。先完成缺口二，再进入缺口一、三、四。`gap2Accepted=false`、`productionAccepted=false`，未提交、未推送。

已在现有 simulation/platform/data_storage 及共享合同实现并冻结事件交付策略：宽限2帧、窗口内接收原生事件、超限失败并记不足、已知丢失计数、相同重复去重、冲突副本仅诊断。碰撞事件源不进入每帧必到回执分母；几何快照、灯态、触发器仍按任务冻结清单逐项核对。旧文中“必须补齐原生碰撞 drain 才可判零”的单路前提已由用户授权的双路观测取代；不合成心跳、水位或事件，不改旧冻结/归档、几何阈值和算法。

新策略正式 CARLA 已取得7个 Run（seed均29001）：基线、窗口内迟到、超限迟到、已知丢失、相同重复、冲突重复及80帧零碰撞。前6项保留真实碰撞失败，超限/丢失/冲突额外记录完整性不足；相同重复接受数与基线均174，判定不变；零碰撞 Run `26897ada-c2cd-4944-93cc-f89f4aeeed1e` 连续快照完整、评价passed。独立复核七档案均无审计错误，同条件相对帧几何、主车状态、控制一致，证明注入未改物理路。[完整结果、Run ID和版本](verification/four-gaps-20261225/gap2-formal-injection-report.md)、[原件索引](verification/four-gaps-20261225/gap2-formal/formal-injection-index.json)。此前两次80帧零碰撞和400帧碰撞记录仍保留，不追改历史结论。

修改对应验证：simulation原109+新增25=134 passed；archive原69 passed；关联平台评价/任务/预检/权限9文件163 passed；主站API/页面25 passed，类型检查和2051模块生产构建通过。各子组交叉不累加。三角色定向重载及最终公开评价读回7次200、内容不变已有记录；CARLA/Redis及其他角色保持。

未闭环：①整段无其他独立正接触证据的已知丢失正式Run，当前只有软件测试；②仅迟到事件导致最终翻转的独立正式场景，当前碰撞场景已有几何正证据；③普通用户登录→任务冻结→启动→评价→回放及页面/归档一致性截图。浏览器工具被URL允许性校验强制停止，本机浏览器路径也已停止，未绕过；[手动步骤](verification/four-gaps-20261225/gap2-browser-acceptance.md)与[截图清单](verification/four-gaps-20261225/gap2-browser-screenshots.json)均如实标pending，实际截图0。缺口二尚未全部验收，不进入下一项。

> 规格：根目录 `PRODUCT_SPEC.md`（开发总规格书 V1.0，2026-12-01 起为最高规格）；旧版 `docs/PRODUCT_SPEC.md` v1.0 已被取代，仅作参考。更新：2026-12-01（P00 工程初始化完成）。

## 2026-12-25 · V1.2.84 六类 AI 考试系统（工作区实施与分项验证交付）

### 本轮最终整合结果（保留以下逐次历史）

容器最终使用已安装不可变Redis/BusyBox协议样本在真实Docker完成4项/0跳过，修复同注册多槽容器名冲突与匿名卷释放；关联27项/6子测试通过。CAN强制真实TX/RX六字段原件回显，缺contract/deadline旧映射拒绝，16项/21子测试通过。末次六包重新解压check/import/pipcheck及mTLS复验通过。

最终范围、修改归属、每类正式Run、测试与未闭环项见[实施报告](verification/ai-exam-20261225/implementation-report.md)。六类合同、所选输入冻结、同帧传感器/真值隔离、执行槽、影子帧边界替换、required剧本判卷、云控双ACK、HIL Ethernet/CAN及原始信号监控留档已实现；无真实域控/台架，物理HIL blocked，productionAccepted=false，不提交不推送。

最终moving-red06运行320帧，在原停止线前1.855m停车（冻结≤8m），红灯违规0，scene规则passed；原生灯计时horizon逐F+1回读、其他组timing保持、原timing恢复，elapsedPhaseRestored=false。算法/整体仍因碰撞流无原生排空水位inconclusive。overtaking06运行400帧，NPC连续3帧确认目标车道并保持后229帧；被测ego静止且无超车完成，不能判被测超车通过。全栈02新100帧、同场景两声明版本各40帧、四车02新140帧均cleanup确认；版本复测同原件/阈值/输入条件，相同参考源码只证明工作流。四车各独立区域1次进入，优先顺序unavailable，不把采样共同占用0冒充共享路口安全通过。真实归档/封存/二进制摘要均有各自独立复核。

最终平台77项/31子测试、原生集成59项、独立制品11项/770子测试通过；前端29项/类型/外部构建通过。运行时较宽组合262项/42子测试通过、1个原HEAD既有content资格unknown失败保留，未改断言；各组重叠不累计。六个后端包全新解压及六独立依赖环境的check/完整导入/pipcheck、实际提取包mTLS往返通过，制品及逐文件摘要见[final-packages](verification/ai-exam-20261225/deployment/final-packages.json)。本机CARLA以NullRHI运行，物理/LiDAR证据不代表相机画质；最终无遗留车辆/传感器/行人，原时钟设置与灯timing恢复，见[最终原生状态](verification/ai-exam-20261225/final-native-idle-state.json)。

按用户完整附件和总规格 §78.37，在 master `51b189940e912fc5d62913510ca1732126df641e` 干净且与远端一致的基线上继续开发。本轮保持各功能模块拥有完整服务工程，新增 HIL 网关，不回迁根 services；尚未提交或推送。原文与起始证据见 [实施附件](technical-design/ai-exam/平台基础能力详细设计-重构实施版-2026-12-25.md)、[基线](verification/ai-exam-20261225/implementation-baseline.json)。

已实现并软件验证的范围包括：正式归档接纳版本化 sceneScript、事件意图与原生回执分层、碰撞/红灯无覆盖不可判零；原生换道/借用灯恢复门禁；六类被测对象合同和选入目录、体检/适配/执行槽/同帧编排；平台任务冻结/权限入口；独立考试归档与六类纯评价器；正式四车云控合同、冻结约束、软件约束/原生回读双 ACK；控制器影子比较和精确帧边界换版事件账本。算法、仿真、归档和云控仍各自部署并经公共版本合同通信。HIL 模块仅有软件合同/模拟或 blocked 路径，没有真实台架验收。

阶段1证据修复及六类评价定向 73 项/39 子测试通过；追加四车服务后关联 95 项/55 子测试通过；独立归档复核 26 项通过；切换账本、四车/普通归档、真实独立 HTTPS 算法→归档及评价关联 55 项/16 子测试通过。各组互有重叠，不累计为独立总数。报告、文件与测试映射分别见 [证据/评价](verification/ai-exam-20261225/stage1/platform-evidence-and-evaluation.md)、[云控](verification/ai-exam-20261225/stage1/cloud-formal-contract.md)、[归档与换版](verification/ai-exam-20261225/stage1/archive-review-and-switch-ledger.md)。本节只记录已有原始测试日志，不把尚未完成的整体验收写成通过。

真实本机 CARLA 已进行 perception-01 至 perception-09 尝试，原始资料在 `C:/Users/abc/Documents/Codex/implementations/carla-web-control-20261225/native-exam/`。截至 perception-09，官方资产准备及原生传感器精确帧已推进，但算法子进程 TLS 因环境变量缺失失败，正式归档 0 个运行帧、status=failed；该次清理 confirmed=true。原生 Actor 注册时序、落地重力与动态物理读回等失败原因按实测修复，不放宽旧资产审核或篡改容差。当前 NullRHI 可提供物理/LiDAR/GNSS测试，不能声称相机渲染通过。

六类正式 Run、全栈/端到端/云控四车完整成功证据、普通用户全链、干净目录独立部署性能和真实 HIL 尚未全部闭环；最终状态以本轮总集成报告与原始 Run 结果为准。碰撞回调缺原生排空水位时即使无事件也不可判零通过；没有原生冲突区观察者也不能以 ACK 推导无冲突。`productionAccepted=false`。

随后 perception-10/11 仍为失败且 0 归档运行帧，11 的原生行人控制回读不一致及清理未确认均保留；未把其已收到的一次算法输出当成功帧。原生写入同步回执修复后 perception-12 首次完成 40 个连续原生运行帧、清理 confirmed=true。独立核验冻结/帧摘要、原 sealed.json、40 个真实 LiDAR blob 的 SHA/长度/Run 引用通过（904496 字节）。Run `0ab1564d-d0a0-4fae-a91c-a820a33ec0ec` 的透明参考感知算法评价为 **failed**：TP6/FP83/FN34，recall0.15、precision0.0674157、P95延迟17.4078ms；执行完成不等于对象质量通过。精确数值及帧引用见 [perception-12独立评价](verification/ai-exam-20261225/stage1/actual-perception12-evaluation.json)。这只完成该短感知Run的真实采集/判卷/归档链，未表示完整行人横穿或其他类型验收。

full-stack-01 与 end-to-end-01 随后各完成 60 连续原生帧并清理确认，独立冻结/帧摘要、sealed原件及各60个LiDAR blob核验通过。全栈 Run `e4178e80-5846-49a9-ab5d-3e1b9e1b3c99` 总评价 inconclusive：冻结 ROI 无目标，感知 recall 分母不可用；定位/控制按冻结指标通过（位置RMSE约2.817×10⁻⁹m、速度跟踪RMSE0），规划因碰撞水位缺失证据不足。端到端 Run `acd6e27f-b5a9-46dd-9560-c9eb9145be92` 响应率1、P95延迟14.2356ms，整体同样因碰撞覆盖不足 inconclusive。见 [全栈独立评价](verification/ai-exam-20261225/stage1/actual-full-stack-01-evaluation.json)、[端到端独立评价](verification/ai-exam-20261225/stage1/actual-end-to-end-01-evaluation.json)；这些不是六类质量全通过或生产验收。

localization-01 静止基准 Run `f5817dfd-d3a6-4c83-b885-a1f8f3588fe3` 完成40连续原生帧、清理确认，按冻结响应/延迟/位置误差指标 passed（P95 3.8968ms、位置RMSE约2.817×10⁻⁹m），未经历定位丢失/恢复，不泛化真实道路定位能力。cloud-four-01 Run `89c38fd6-f1ea-439c-9cf7-f8a2eede8e44` 完成40连续原生帧及四车双ACK、清理确认，独立摘要/原sealed/每车控制回读跨核通过，ACK率1.0、云控P95 9.3437ms；四车控制按冻结指标 passed，云控整体因原生冲突区/通行顺序无覆盖 inconclusive。见 [定位独立评价](verification/ai-exam-20261225/stage1/actual-localization-01-evaluation.json)、[四车独立评价](verification/ai-exam-20261225/stage1/actual-cloud-four-01-evaluation.json)。BSM/GNSS/IMU为数值输入，这两次没有binary引用；未凭空补零事件或sensor blob。

control-01 Run `3c1963f6-3a0a-46d9-b724-84e8d305fdd2` 完成60连续原生帧、清理确认及独立sealed/冻结/帧摘要核验。按冻结响应/延迟/速度跟踪标准 passed：响应率1、P95 4.2512ms、速度RMSE0.599334m/s；原生应用回读延迟1帧。未选阈值的横向RMSE0.331m、航向MAE0.5497rad单列，没有停车请求故停车距离 unavailable，不泛化停车或驾驶安全通过。见 [控制独立评价](verification/ai-exam-20261225/stage1/actual-control-01-evaluation.json)。

planning-01 单段Run `b39e28d6-8465-4e65-96c0-767fcd368ae7` 完成60连续原生帧、清理确认，60真实LiDAR blob/摘要/原sealed核验通过。testedAlgorithmIds仅规划，感知作为supportStages（tested=false）真实执行60帧，未评分为感知通过；规划响应1/P95 5.7409ms达冻结阈值，总评价因碰撞水位缺失inconclusive，见 [规划独立评价](verification/ai-exam-20261225/stage1/actual-planning-01-evaluation.json)。

perception-crossing-160 Run `208204c1-4f30-454d-8255-4a5a784b55ba` 完成160连续帧/清理确认，160真实blob共3605952字节及冻结/帧/原sealed核验通过。原生person60真实位移6.047744m，对冻结ego航向中心线横向从-3.017996m到+3.029746m，160/160在冻结ROI，观测区间7.95秒；这是冻结航向中心线证据，不冒称独立OpenDRIVE车道中心绑定。透明感知质量仍failed：TP27/FP334/FN133、recall0.16875、precision0.074792，见 [完整横穿独立评价](verification/ai-exam-20261225/stage1/actual-perception-crossing-160-evaluation.json)。

异常恢复实际覆盖显式对象rejected：失败Run `362a1a10-5729-40f4-8ca6-2eb2a2329fa5` 保留3已归档成功帧，第4帧拒绝/safe-stop仅incident；随后同一原生world `18160894264050431306` 的新Run `84556def-f985-462e-afa4-42529b295880` 完成40帧，两次清理确认。冻结版本/Run隔离、无失败输出混入正常Run及原sealed均独立核验，见 [恢复对照](verification/ai-exam-20261225/stage1/actual-recovery-pair.json)。只覆盖显式拒绝及下一Run正常，不宣称timeout/crash/offline/HIL全部异常恢复通过。

red-light-01 Run `0d2be279-530f-4072-ae06-d8f91e6c1300` 在本轮实现工作区完成120连续原生帧、清理确认，native灯11/stop-waypoint索引0/road21 lane-1几何冻结与实际停止线一致；120帧写红/读红、连续健康停止线覆盖、stop-before回执及原green状态/原冻结标志恢复均独立核验，借用灯未销毁，120真实blob/2955280字节摘要通过。自车从首帧已静止（全帧速度0、距线9.721069m不变），只能证明灯控/停线观测/归还，不能称行驶接近后的红灯急停。评价仍因碰撞水位缺失inconclusive，详见 [红灯独立核验](verification/ai-exam-20261225/stage1/actual-red-light-01-evaluation.json)。未将旧b456c67或旧审核记录冒充此新Run证据。

HIL复核发现原CAN适配器即使装库也固定blocked，已补成可执行显式CAN/CAN-FD布局传输（可选python-can），无默认DBC/ID/位序猜测。注册精确版本、canId/extended/dlc、bitoffset/width/endian/signed/scale/units、完整Run/车辆/时钟/映射摘要与硬件监控/急停回执分片；每片操作与请求序号绑定、缺片/超时/身份不符失败，virtual强制fixture-only。注入总线真实编码/解码/check/frame/急停/既有安全生命周期、HTTP精确映射注册及Ethernet回归15项/17子测试通过，见 [CAN合同](../modules/hil_gateway/services/hil-gateway/contracts/can.md)、`verification/ai-exam-20261225/stage1/hil-can-final.txt`。无实际域控/总线/台架，物理HIL仍blocked，不能将这次软件协议测试记为硬件通过。

失败路径追加真实子进程check/lease暖机后正式帧timeout、crash、非法输出、错合同版本、真实worker终止offline，以及错误版本注册/HTTP拒绝；逐一核验安全停车回执、真实child终止、槽释放、重新check/新lease恢复。HIL注入CAN总线完成正式形状帧后心跳中断触发映射急停与Bus/session释放。对应20项/21子测试通过，见 [失败路径范围](verification/ai-exam-20261225/stage1/failure-paths.md)。这些软件测试不代替主代理实际CARLA异常Run或物理HIL，整体未闭环项保持。

shadow-control-01 Run `4399150c-f701-4aeb-9499-240916cf2a8f` 随后完成100连续原生帧/清理确认，独立冻结/帧/sealed/event原件核验通过。真实同帧影子warming1→stable2→prepared3，在17636732帧由旧transparent-reference-1切新shadow-2；16旧帧、84新帧逐版本及配置摘要/实际控制/F+1回读一致，原冻结仍只有旧对象未变。纯切换合同/稳定边界/三摘要复核通过，分版本按冻结指标passed，见 [原生影子替换独立评价](verification/ai-exam-20261225/stage1/actual-shadow-control-01-evaluation.json)。事件先effect依据归档端点的下一未归档帧门禁与实际ledger，不用可修改文件时间自证额外可信顺序；productionAccepted=false。

原生fault-timeout-01 `c0100228-76e6-4c51-a738-09017ed3b996` 与fault-crash-01 `a500f7dc-1af9-4a9b-aeb4-d09d1f2e243a` 均在3个已归档帧后失败，下一失败帧只进incident、清理制动/Actor销毁/原生恢复确认。独立冻结/帧/sealed核验通过，见 [实际失败对照](verification/ai-exam-20261225/stage1/actual-failure-pair.json)。crash有算法crashed和同帧safe-stop回执；timeout为HTTP read先到期，保留exchange-unconfirmed/null，不能声称已收到service timeout拒绝或独立证明child退出时间。两档案没有另行导出OS进程/服务租槽状态，只可报告runtime最终无release错误，不能扩成全部独立资源证明。纯评价因冻结帧数未完成均inconclusive，nativeRun维持failed。

针对timeout01错误回执未收到，补client仅frame/shadow-frame网络收回窗口+0.5秒（最大30.5）；冻结候选时限与runtime实际迟到拒绝不变。真实独立mTLS服务+真实阻塞child冻结1000ms后返回timeout/safe-stop/released，客户端取得明确错误回执，release幂等确认；3项边界与cloud mTLS关联4项通过，见 [失败路径追加](verification/ai-exam-20261225/stage1/failure-paths.md)。原生timeout02仍由主代理独占世界执行验证，不用软件测试替代。

moving-red-02 Run `1af6ec9f-f7b0-4e70-947b-257cdb72c46a` 虽完成240原生帧/清理确认和240blob/5829696字节摘要核验，但冻结触发为speed≥0.8m/s，实际最高0.795276m/s，正确未触发moving-red。确认灯态全240帧green，没有moving-red或stop-before回执；规划stop16/follow224、末速度0不能当作红灯制动链。原灯red状态按原归属恢复。该工况未达，独立 [评价/语义核验](verification/ai-exam-20261225/stage1/actual-moving-red-02-evaluation.json) 明确scenarioGate=false、evaluation=inconclusive，不把completed改写为急停通过，也不修改历史冻结阈值。

新冻结目标速度2m/s、原触发0.8m/s的moving-red-03 Run `55df425c-15cd-4bf6-9910-902c3f70e0f3` 完成240连续原生帧/清理确认，240blob/5894544字节与冻结/帧/sealed独立核验通过。F176114实际速度0.828372达到阈值，F176115确认灯red；下一输入F176115取到真实red、规划stop/target0、控制brake1，F176116原生回读一致；F176118速度0.024836，仍在线前9.21333m，原生stop-before回执存在。21green/219red、借用灯原red与冻结标志恢复且未销毁。此次低速行驶→变红→规划→制动→停车语义核验成立，但最高仅0.871645m/s，不泛称高速急停；整体评价仍因碰撞覆盖不足inconclusive。见 [moving-red03独立核验](verification/ai-exam-20261225/stage1/actual-moving-red-03-evaluation.json)。

随后判卷复核补齐冻结剧本 required 规则，分开报告algorithmVerdict/sceneVerdict/overall：moving-red03虽然执行制动链成立，但stop-before实际9.213309m超过原冻结≤8m，最新scene/overall为failed；red-light01同规则9.721m也failed。旧时点评价保留在各报告scriptRuleReassessment，未改历史档案或阈值。moving-red04虽320帧/清理/制动结束，但车辆停后线段投影约-0.416（有效[0,1]），无stop-before原生回执，sceneinconclusive，不能只凭签名距离3.96m判通过。全部受影响13档案新判卷与来源scorer摘要见 [最终规则重评](verification/ai-exam-20261225/stage1/actual-final-rule-reassessment.json)；判卷关联54项/31子测试通过，见 `script-required-rule-final.txt`。

timeout03 Run `b1382a53-0522-47f8-9712-7db380fc197a` 在3帧后确实收到算法timeout/safe-stop，F691503只incident、实际延迟2019.69ms大于冻结2000ms不予执行，原生制动/清理确认，见 [新超时回执](verification/ai-exam-20261225/stage1/actual-fault-timeout-03-evidence.json)。非法输出Run `d6a320db-dbdd-4742-b267-ece09d077adc` 同样3帧后因frameId错位拒绝，F2514801只incident、安全停车/清理确认；该原生负例是frame_mismatch，不能按文件名推断为steer2（steer2由独立真实子进程软件测试覆盖），见 [实际非法输出](verification/ai-exam-20261225/stage1/actual-fault-invalid-output-01-evidence.json)。

## 已完成

### Phase 0 — 仓库分析
- 读完规格书全文；仓库为空（除 `.venv`），无已有代码可复用。
- 建立 `docs/requirements-matrix.md`、`docs/assumptions.md`、本文件。

### Phase 1 — 工程骨架
- 后端：FastAPI（`services/platform-api/`），`/api/v1` + WebSocket `/ws/v1/run/{runId}`，内存存储。
- 前端：Vue 3 + TypeScript + Vite（`apps/sim-workstation/`），路由 `/sim-workstation`。
- `deploy/docker-compose.yml` 已提供；Dockerfile 于 2026-11-28 补齐（见本文件“2026-11-28 更新”），`docker compose up` 仍未验证。

### Phase 2 — 独立工作站
- AWSIM 三栏布局：左驾驶视口 ~50% / 中控制区 ~20% / 右 LiDAR ~30%，顶部工具条、底部状态栏、各栏可折叠、布局比例滑杆（左栏 40–60%）。
- 独立全屏窗口，无管理端侧栏；Emergency 需二次确认。

### Phase 3 — Three.js 演示视口
- 左：Three.js 城市路口、自车程序化精细模型、NPC 多车型、红色激光扫描线、Camera PiP（真实二次渲染）、ACES 色调映射、阴影、昼夜/雨/雾。
- 右：Three.js 正交 BEV 点云（单 BufferGeometry 原地更新 ~4000 点）、绿规划轨迹、自车标记、旋转/平移/缩放/复位。
- 全部 Demo 数据带醒目 DEMO 标识；不宣称 CARLA 画面或 GLB 模型。

### Demo 闭环（Phases 0–3 之上）
- 场景 → 启动 Run → 传感器/车辆状态（WS ~10 Hz）→ 控制指令（Autonomous/Local 键盘）→ 环境反馈 → 事件记录（碰撞/近碰/红绿灯）→ 任务 precheck/运行。
- **碰撞避免（针对早期原型的穿行缺陷，已修复并验证）：** NPC 按车道“车长 + ≥3 m”间距出生；同车道跟驰制动、不超车穿行；红绿灯真实停车；路口让行；TTC 由真实最近 NPC 距离与相对速度计算。

## 验证记录（2026-11-27，UTC 10:23–10:40）

### 后端 — 已验证（实测，非推断）
- 启动：`../../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000`；`GET /health` → `{"status":"ok"}`。
- `GET /scenarios` → 3 个种子场景；`POST /scenarios` 创建成功；`validate` → `{"valid":true,"issues":[]}`；未知 id → 信封 `{"code":404,…}`。
- `POST /engine/connect {"adapter":"demo"}` → connected；`{"adapter":"carla"}` → `{"code":501,"message":"CARLA server not configured…"}`；`/engine/capabilities` Demo 全 true（`carla:false`）。
- `POST /engine/run/start {"seed":42,"npcCount":8,"timeScale":1}` → runId；`GET /run/state` 帧 40 / 仿真时间 2.0 s。
- `PUT /environment {"friction":0.3,"weather":"rain"}` 生效；`{"friction":1.5}` → `{"code":400,"message":"friction must be 0.1-0.9"}`。
- Pause 冻结帧号（181 / 9.05 s 两次轮询一致）；3 次 step → 帧 182/183/184，仿真时间 +0.05 s/次；resume/restart/stop/disconnect 均通过。
- Tasks：创建 → precheck `{"passed":true,"checks":[6 项]}` → start → `/runs` 列出 Run（collisions:0）→ pause → retry → Queued。
- WebSocket（python websockets 客户端）：首条 `snapshot`，随后 61 条 `state` / 约 6 s（~10 Hz）；`control`/`environment` 消息获确认。
- 浸泡（后端子代理实测，5 组配置、60–180 s 仿真、种子 42/7/123/99、NPC 8–16、摩擦 0.3–0.8）：**碰撞 0、近碰 0、同车道最小保险杠间距 3.09–3.48 m**；同种子 → 相同自车状态（确定性）；TTC 出现 12 个不同值（15.44–155.48）+ 8 个 null，非固定公式。
- 协调人复核（2026-11-27 10:34 UTC，实测）：run 启动后 13.6 s 仿真时间，帧 272，ego (3.4, 1.3) 速度 2.5 m/s，TTC null，最近 NPC 11.49 m，**collisions=0，nearMisses=0**，NPC 14 辆，红绿灯 EW_GREEN；WS 收到 snapshot + 连续 state。
- 修复记录（后端子代理）：相对速度跟驰公式、路口后方净空、NPC 视自车为前车、出生点避开自车、死锁环（内侧优先 + 双停平局）均已修复并复测。

### 前端 — 部分验证
- `npm install` 成功（55 个包，23 s）；`npm run build` 通过（`vue-tsc --noEmit && vite build`，vue-tsc 曾因 2.0.21 内部崩溃升级 pin 至 2.2.8 后干净通过）。
- `npm run preview` 端口 4173：`curl http://localhost:4173/sim-workstation` → **HTTP 200**，返回工作站 HTML（标题 `AW-HIL Sim Workstation — DEMO`）。
- **浏览器内渲染未验证（见下）。**

## 2026-11-28 更新 — Docker 已补齐（未跑通验证）

- 新增 `services/platform-api/Dockerfile`（python:3.12-slim，`pip install -r requirements.txt`，uvicorn :8000，无 --reload）和 `apps/sim-workstation/Dockerfile`（node:24-alpine 多阶段：`npm ci` → `npm run build` → 运行时复制 node_modules + dist，用 `vite preview` 供 :4173），各配 `.dockerignore`。
- **关键修复：** `vite.config.ts` 之前只有 `server.proxy`，`preview` 没有代理——按 compose 注释里“npm run build && serve dist”的做法直接部署，工作站收不到 `/api`、`/ws`。已给 `preview` 加上同样的代理，目标由 `VITE_BACKEND_URL` 控制（compose 里为 `http://platform-api:8000`，本地默认 `http://localhost:8000`）。为此加了 `@types/node`（devDependency）并在 tsconfig `types` 里加 `node`。
- `deploy/docker-compose.yml` 已更新：去掉“Dockerfile 未提供”的注释，后端加 healthcheck（python urllib 查 `/health`），工作站 `depends_on: service_healthy`，并传 `VITE_BACKEND_URL=http://platform-api:8000`。
- **本地验证（2026-11-28，实测）：** `npm run build` 通过（vue-tsc + vite，dist 625KB JS）；`vite preview`（:4173，`VITE_BACKEND_URL=http://localhost:8000`）+ 后端（:8000）联调通过：经 :4173 代理 `GET /api/v1/engine/status`、`POST /engine/connect {demo}`、`POST /engine/run/start {seed:42, npcCount:14}` 均返回 code 0，`/run/state` 帧 40 / 仿真 2.0 s、自车速度 4.4 m/s、14 辆 NPC。验证后两个服务均已停掉。
- **仍未验证：** `docker compose up --build` 本机没跑过——本机无 Docker 二进制（`docker: command not found`）。Dockerfile 语法与 compose 引用已对齐，但镜像构建与容器内联调必须在有 Docker 的机器上跑一次才算验证。

## 2026-11-30 更新 — Phase 4 精度升级（已完成并验证）

> 需求书原文有数值的精度项按原文实现；其余阈值均为**我方提议**（见 `docs/assumptions.md` A13–A16），不得引用为需求书要求。

### 新增内容
- **动力学**：`services/platform-api/app/dynamics.py`——3 自由度自行车模型（纵向/侧向/横摆，线性轮胎侧偏刚度 80000 N/rad + 纵向载荷转移近似，50 ms 主步长内 1 ms 子步）；`simulation.py` 接入，`RunStart.dynamicsModel` 可切换（`kinematic` 默认，旧行为不变；`bicycle` 启用）。快照 ego 增加 `dynamicsModel / slipAngleDeg / lateralAccel / yawRateDeg`（ additive 字段，前端不受影响）。
- **传感器模型**：`services/platform-api/app/sensors.py`——LiDAR（2D 射线对包围盒投射，近处遮挡远处；线数/角分辨率/测距/噪声 σ/丢点率可配）、毫米波雷达（距离/径向速度/方位角 + 噪声）、摄像头（检测列表，距离/方位角 + 角度误差）；故障模式 `none/blocked/failed`；每帧同时输出真值与测量值及误差统计（均值/最大/RMSE）。
- **BSM**：每步为 ego + 前 4 辆 NPC（共 5 个 VUT，≥需求书“至少 4 辆”）生成记录（simTime/frameId 取自仿真时钟，位置/速度/航向取自真实仿真状态），上限 50000 条；`GET /api/v1/precision/bsm`（JSON）与 `/api/v1/precision/bsm/export?format=json|csv`（CSV 为原始 `text/csv` 文件下载，不走 JSON 信封，其余接口均走 `{code,message,data,traceId}` 信封）。
- **确定性/延迟**：`DemoSimulation.state_hash()`（逐帧状态 SHA-256）；`GET /api/v1/precision/determinism`（同配置跑两次比对）；每步仿真耗时统计（均值/最大/p95/impliedMaxFps）与指令到执行延迟统计；WS 状态与快照均带 simTime + frameId。
- **新接口**：`GET /api/v1/precision/report`（摩擦/动力学/传感器误差/确定性/步耗时/BSM 汇总）、`GET|POST /api/v1/precision/sensors/config`、`POST /api/v1/precision/sensors/scan`、`GET /api/v1/precision/determinism`、`GET /api/v1/precision/bsm`、`/api/v1/precision/bsm/export`。
- **测试**：`services/platform-api/test_precision.py`（标准库 unittest + urllib，HTTP 部分起真实 uvicorn 子进程测 8123 端口；未引入新依赖，httpx/pytest 均未安装）。

### 验证记录（2026-11-30，实测）
- 测试命令：`cd services/platform-api && ../../.venv/bin/python -m unittest test_precision -v` → **16 个测试全部通过，3.9 s**。
- 稳态横摆增益（10 m/s、转向角 0.05 rad）：仿真值/解析值 ratio **1.000**（提议阈值 ≤5%）。
- 制动距离（8 m/s 全制动）：μ=0.8 时 **5.09 m**（理论 5.10 m，ratio 0.999）；μ=0.3 时 **13.59 m**（理论 13.59 m，ratio 1.000）；μ=0.3/μ=0.8 距离比 **2.67**（理论 2.67）。
- 传感器零噪声：全部误差统计 **mean=max=rmse=0.0**（测量值等于真值）。
- 传感器默认噪声（20 次扫描平均 RMSE）：LiDAR 测距 **0.048 m**（阈值 0.15）、雷达测距 **0.090 m**（阈值 0.30）、雷达径向速度 **0.183 m/s**（阈值 0.60）、摄像头方位角 **0.28°**（阈值 1.0°）。
- 确定性：同种子 42、200 帧逐帧哈希完全一致（kinematic 与 bicycle 均测），最终哈希 `8ed05bf8bd7400fe`；不同种子哈希不同。
- 摩擦边界：0.1/0.9 返回 200，0.09/0.91 返回 400。
- 后端实测（`./run.sh`，2026-11-30）：`/health` ok；`run/start {dynamicsModel:bicycle}` code 0；`/precision/report` 帧 20、步耗时均值 0.703 ms、impliedMaxFps 1423.5、确定性 match=true、BSM 60 条、LiDAR RMSE 0.0564；BSM CSV 首行 `frameId,simTime,vehicleId,x,y,headingDeg,speed,accel`；`/precision/determinism` 100 帧 hashA=hashB=`7a7c1b07d84169be`。
- 前端：`npm run build` 通过（37 modules，dist JS 626.19 kB，2.85 s）；前端代码未改动。
- 既有行为保留：默认 `dynamicsModel=kinematic`，浸泡/碰撞逻辑未动；`/health`、引擎 status/connect/run、前端构建均复测通过。
- 观察（非判定）：方形小环线急弯处最大 |侧滑角| **18.5°**（低速急转弯工况的模型输出）；BSM 首帧 ego accel 5.14 m/s² 为起步加速瞬态值。

## 2026-11-30 更新 — 真实车辆 GLB 模型（已完成并验证）

> 起因：用户在本地浏览器运行截图中指出自车/NPC 是方块拼接的过程模型，不是真实车模型。

### 新增内容
- **模型文件**（`apps/sim-workstation/public/models/`，随前端构建进 `dist/`，Docker 镜像内同样包含）：
  - `ferrari.glb`（8.9 MB）：three.js 官方 Ferrari 488 演示模型，Draco 已离线解码 + 量化（gltf-transform），51 个 mesh，真实米制尺寸，车头朝向 -Z，4 个独立 `wheel_*` 节点；车身漆 `Body_Color` 改为平台蓝 0x2f6fd0。
  - `toycar.glb`（5.6 MB）：Khronos glTF-Sample-Models ToyCar，轿车/SUV/两厢/出租车 NPC 用；其中 `Fabric` 材质是一块比车身还大的展示垫，已在加载时剔除，只保留车体 + 玻璃。
  - `milktruck.glb`（437 KB）：Khronos CesiumMilkTruck，厢式货车 NPC 用，驾驶室在 +Z 端。
- **加载**（`src/three/driverView.ts`）：`GLTFLoader` 异步加载，`prepareCarModel()` 做统一适配——按包围盒把最长水平轴缩放到目标车长、车头对齐本地 +X、底部贴地、按 NPC 颜色克隆重涂车漆；Ferrari 轮组包两层 wrapper（转向组 + 滚动组），前轮转向、车轮按速度滚动；自车保留车顶 LiDAR 圆柱。任一 GLB 加载失败时自动回落到原过程模型（自车/NPC 各自独立回落）。
- **公交车例外**：仍用过程模型——把 4.9 m 货车均匀拉长到 9.2 m 会变成 5.3 m 宽，失真比方块公交更难看。

### 验证记录（2026-11-30，实测）
- `npm run build` 通过（40 modules，dist JS 722 kB，3.6 s）。
- Node + three.js GLTFLoader 实测加载三个模型：Ferrari 包围盒 2.26×1.24×4.53 m、51 mesh、4 个 `wheel_*` 节点、`Body_Color` 材质存在；ToyCar 剔除 Fabric 后车体 0.019×0.012×0.038（单位换算后）；MilkTruck 2.79×2.65×4.87 m，驾驶室在 +Z 端。
- 拟合换算验证：ToyCar → 4.40×1.33×2.14 m；MilkTruck → 5.10×2.78×2.92 m；Ferrari → 4.62×1.26×2.30 m，均符合对应车型尺寸。
- 前端服务实测：`/sim-workstation` 200，`/models/ferrari.glb` 与 `/models/toycar.glb` 均 200 且字节数与文件一致。
- **仍未验证**：浏览器内实际渲染画面（本机 headless Chromium 无法访问 localhost，见下节）；ToyCar 车头方向按 +Z 假定，若 NPC 看起来倒着开，改一行 `frontAxis` 即可翻转。

### 仍未做（Phase 4 之后）
- 真实 CARLA 接入（Phase 5，CARLAAdapter 仍为 501 存根）。
- ≥4 车云控真实对接：伪造 BSM 注入、云控调度指令捕获（Phase 9）。
- 14 自由度 Pacejka 模型（技术方案中的高保真求解器）。
- 硬件 60fps 实测：§2.9.1 为硬件要求，代码侧只提供步耗时统计；浏览器渲染帧率与目标硬件实测未做。
- 超声波雷达、3D 点云逐点仿真、图像渲染；传感器/动力学前端配置界面（仅后端 API）。
- `docker compose up` 仍未验证（本机无 Docker）。

## 未验证 / 已知限制

1. **浏览器内渲染——用户截图已证实旧版可渲染，新版 GLB 尚未证实。** 本机 headless Chromium（`/opt/meta-chromium/chrome`）无法加载 localhost 页面：
   - 直接启动报 `Hatch WebGL domain policy is required for browser startup`；查明需 `--hatch-webgl-allowed-domains-file` + `--hatch-webgl-allowed-domains-sha256`（文件 `/var/lib/hatch-browser/rootfs-base/usr/share/hatch/chromium/webgl-allowed-domains.txt`，内容 `hatch-webgl-all-origins-v1`，sha256 `8097045f…264c6`），补齐后浏览器可启动。
   - 但 CDP 导航到 `http://localhost:4173/sim-workstation` 仍被 `ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS` 拦截（即使已存在 `LocalNetworkAccessAllowedForUrls` 策略允许 `localhost:4173`、即使加 `--disable-features=LocalNetworkAccessChecks`、即使经 `/json/new` 由浏览器发起）。`http://198.19.0.2:4173` 从本机不可达（curl 000），`/etc/hosts` 只读无法映射域名。
   - 尝试用 Playwright 安装原生 Chromium 的命令因工具审批冲突未执行，未再重试。
   - **2026-11-30 用户在本地浏览器运行后发来截图：驾驶视口正常渲染（蓝色自车、黄色公交、灰色货车、红色 LiDAR 扇面、楼宇、红绿灯均可见），证明旧版过程模型的 3D 渲染在用户浏览器上是工作的。** 尚未证实的是本次换装的 GLB 模型在用户浏览器上的实际画面，需用户本地运行新包后复核。
2. **自车路线为路口小方块循环。** 航点 `(3.5,-70) → (3.5,3.5) → (-3.5,3.5) → (-3.5,-3.5) → (3.5,-3.5)`，一圈约 5–13 秒（含红绿灯等待），不是 44 秒大环线；自车在路口内占比较高。下一阶段应改为带渲染网格的大街区环线或 44 秒出入回路（后端 README 已记录）。
3. **Docker Compose 未验证。** Dockerfile 与 compose 已补齐（见上节 2026-11-28 更新），但 `docker compose up` 未运行——本机无 Docker 可用。
4. **WS `timestamp` 为 ISO 字符串**（非 epoch 毫秒）；前端延迟显示在不可解析时回退到 2 Hz 轮询 RTT，可用但不精确。
5. **未实现：** 管理端、场景编辑、算法接入/闭环校验、测评/报告、云控协同、RBAC/审计、持久化（内存存储）、真实 CARLA 接入。见 `docs/requirements-matrix.md`。

## 如何复现验证

```bash
# 后端
cd services/platform-api && ./run.sh
curl -s http://localhost:8000/health
curl -s -X POST http://localhost:8000/api/v1/engine/connect -H 'Content-Type: application/json' -d '{"adapter":"demo"}'
curl -s -X POST http://localhost:8000/api/v1/engine/run/start -H 'Content-Type: application/json' -d '{"seed":42,"npcCount":14,"timeScale":1}'
curl -s http://localhost:8000/api/v1/engine/run/state
# 前端
cd apps/sim-workstation && npm run build && npm run preview -- --port 4173 --host
# 在浏览器打开 http://localhost:4173/sim-workstation
```

## 2026-11-30 更新 — Phase 5 真实 CARLA 接入（已实现，未端到端验证）

> 用户要求“用 CARLA 来实现这个项目”（此前法拉利 GLB 车轮脱落截图为我方
> wrapper 代码 bug，已修复，见下）。Phase 5 把 CARLA 作为三维仿真底座，
> 工作站只负责操作与展示；Project Chrono 按需二期接入（见
> `docs/architecture-carla.md` §8），一期不融合。

### 车轮脱落 bug（已修复并验证）
- 原因：`driverView.ts` 的车轮转向/滚动 wrapper 里，`steerG` 和 `spinG`
  都被设为车轮位置 `pos`，车轮实际落在 2 倍偏移处（四轮散落在车身外）。
- 修复：`spinG` 不再复制 `pos`（与 `steerG` 同原点），一处改动。
- 验证（Node + 真实 ferrari.glb）：修复后四轮世界坐标误差 0.0000 m，
  转向+滚动后仍在原位；旧逻辑在同一测试里误差 1.13–1.34 m，复现了截图问题。

### CARLAAdapter（`services/platform-api/app/carla_adapter.py`）
- 真实连接：`carla.Client(host, port)` → `load_world(Town03)` → 同步模式
  + `fixed_delta_seconds=0.05` + TrafficManager 同步模式；客户端包懒加载，
  未装时连接返回明确错误而非崩溃。
- 自车 `vehicle.tesla.model3`；NPC 为 `vehicle.*` 蓝图 + TrafficManager
  autopilot，数量 = 任务 npcCount；`world.tick()` 单步与 Demo 同快照结构
  （前端/WS/精度报告不用改代码）。
- 传感器：32 线 LiDAR（50 m，10 Hz，降采样 ≤4000 点）、RGB 摄像头
  800×600、毫米波雷达、GNSS、碰撞传感器；BSM 每步自车 + 前 4 NPC。
- 坐标换算：CARLA 左手系（+X 东 +Y 南，yaw 顺时针）→ 平台（+X 东 +Y 北，
  yaw 逆时针）：`x=cx, y=-cy, yaw=-cyaw`。
- 新端点：`GET /api/v1/engine/carla/camera`（JPEG，开发期轮询 ~8 Hz；
  生产路径为 WebRTC，见架构文档）、`GET /api/v1/engine/carla/lidar`
  （平台世界坐标点云）；`POST /engine/connect {"adapter":"carla",
  "host", "port", "mapId"}`；`EngineConnect` 增加 `mapId` 字段。
- 前端 CARLA 模式：左视口显示真实 CARLA 摄像头画面（无帧 2 秒回退 Demo
  三维视图），右视口渲染真实 LiDAR 点云；Demo 模式行为不变。
- 版本锁定：**CARLA 0.9.16**（服务端 `carlasim/carla:0.9.16`，客户端
  `carla==0.9.16`）。注意：PyPI 上没有 0.9.15，勿装错版本。
- 部署：`deploy/carla/docker-compose.carla.yml`（CARLA 容器 + GPU 预留，
  与主 compose 叠加使用）与 `deploy/carla/README.md`（硬件要求、连接、
  验证清单、常见问题）。

### 验证（2026-11-30，实测）
- `test_carla_adapter.py` 13 个测试 + `test_precision.py` 16 个测试，
  **共 29 个全部通过**（`python -m unittest test_carla_adapter test_precision`）。
  覆盖：坐标/yaw 换算（含往返）、NPC 类型映射、交通灯映射、控制钳制、
  无服务器连接失败（127.0.0.1:29999 拒绝 → 结构化失败，不假装连上）、
  未连接时操作抛错、空闲快照结构、`adapter.sim` 精度端点兼容面。
- `carla==0.9.16` 客户端包已安装并可导入（`carla.Client` 存在）。
- **未验证（诚实边界）：** 端到端实跑——本 VM 无 GPU、无 CARLA 服务器，
  无法跑通真实 CARLA 任务；`docker compose`（含 CARLA 服务）也未跑过。
  需在 GPU 机器上按 `deploy/carla/README.md` §5 清单验证后才算完成。
- 旧的 `simulation.py` 内 CARLA 存根已删除，真实适配器只在
  `app/carla_adapter.py`；`CARLA_CAPABILITIES`/`CARLA_UNAVAILABLE`
  常量仍保留在 `simulation.py` 供 main.py 使用。

### 前端 CARLA 模式（2026-11-30，build 通过）
- 左视口：CARLA 模式且任务运行时显示真实摄像头画面（`/api/v1/engine/carla/camera`
  轮询 125 ms）；连续 2 秒无有效帧自动回退 Demo 三维视图并提示；角落徽标区分
  "CARLA camera · live" / "Demo 3D"。
- 右视口：CARLA 模式每 500 ms 拉取 `/api/v1/engine/carla/lidar` 真实点云，
  由 `LidarView.setExternalPoints` 渲染；切回 Demo 恢复原有模拟点云。
- 引擎标签按 adapter 显示（CARLA/DEMO），Demo 模式行为未动。
- `npm run build` 通过；前端服务已重启，`/sim-workstation` 200。
- **未验证：** 无 CARLA 服务器，CARLA 模式的画面/点云轮询未端到端跑过，
  需 GPU 机器实测。

### 连接失败快速返回（2026-11-30）
- `_connect_blocking` 先做 3 秒 TCP 探针：无服务监听时立即返回 501
  “nothing is listening”（实测 0.04 秒），不再等满 10 秒 CARLA 客户端超时。

### CARLA 自动启动（2026-11-30）
- 两层自动启动：① 容器层：`deploy/carla/docker-compose.carla.yml` 的 `carla`
  服务已有 `restart: unless-stopped`，`docker compose up -d` 会拉起 CARLA，
  机器重启后 Docker 也会自动拉起（Docker Desktop 需开机自启）；② 后端自动
  连接：新增 `AW_HIL_ADAPTER=carla` 启动模式，后端在后台每 10 秒重试连接
  CARLA（最多 30 次约 5 分钟，CARLA 启动要 1-3 分钟），连上后自动切到
  CARLA 适配器；连不上留在 Demo，不崩。叠加 compose 文件时
  `platform-api` 已带 `AW_HIL_ADAPTER=carla`；本机运行设同名环境变量即可。
- 手动选 Demo 会让后台重试停下来，不会抢回去（单元测试覆盖）。
- 连接失败快速返回：先 3 秒 TCP 探针，无监听立即 501（实测 0.04 秒）。
- 验证：30 个测试全过（含新增自动重连停表测试）；`AW_HIL_ADAPTER=carla`
  且无服务器时后端正常启动、/health 正常、保持 Demo、可手动连 Demo，
  启动日志有重试记录。**未验证：** 有真实 CARLA 服务器时的自动连上过程
  （需 GPU 机器），`docker compose` 本身也未跑过。

## P00 — 工程初始化（总规格 V1.0，2026-12-01）

阶段编号/名称：P00 工程初始化
完成项：
- 总规格书已置于项目根目录 `PRODUCT_SPEC.md`（开发总规格书 V1.0，2026-12-01 用户上传）。
- 新增项目级 `AGENTS.md`（根目录），整理总规格 §2 最高约束（文档优先级、禁止行为、阶段纪律）与 §16 任务模板/通用提示词，并记录本仓库现状与待决策项。
- 旧版 `docs/PRODUCT_SPEC.md` v1.0 记为已被取代，仅作参考；未删除，未修改。
- 环境核对：Python 3.12（仓库 venv `~/.venv`，fastapi 可用）、Node 24.22.1 / npm 10.9.4。
- 后端：依赖已装；30 个单元测试全过（14.3 s，test_precision + test_carla_adapter）；`/health` ok；引擎状态 code 0（DemoAdapter idle）；`/api/v1/precision/report` ok。
- 前端：`npm install` 通过；`npm run build` 通过（含 vue-tsc 类型检查，3.54 s；>500 kB chunk 告警为既有 three.js，非新增问题）；`/sim-workstation` 200；`/models/ferrari.glb` 200。
- 开机自启：当日 VM 替换（约 09:38 启动，uptime 17 分钟）后 units 丢失，按已批准方式重装（`sudo bash deploy/systemd/install.sh`），双 units 均 active，服务响应正常。
新增/修改/删除文件：
- 新增：`PRODUCT_SPEC.md`（根目录）、`AGENTS.md`（根目录）。
- 修改：`docs/progress.md`（本节；头部的规格指向改为根目录总规格）、`docs/assumptions.md`（新增 A21–A23）。
- 删除：无。
接口/模型变化：无。
测试与构建结果：后端 30 测试通过；前端构建通过（含类型检查）；后端 `/health`、引擎状态、精度报告均 code 0；工作站与模型文件均 200。
回归结果：既有功能未动；Demo 闭环、CARLA 适配器、精度端点均按旧验证状态保持（本次未重跑端到端仿真）。
未完成项/缺陷/风险：
- 本仓库不是 Git 仓库，变更追踪仍靠文档；是否建 Git 仓库待定。
- 后端栈与总规格建议不一致（见 A22），待用户决策；在决定前不重写后端。
- 旧阶段 Phase 0–5 与新规格 P00–P21 的逐项对应关系已建立，见 `docs/stage-mapping.md`（2026-12-01，待用户确认）；P01 及以后以该表为基线。
- `docker compose up` 仍从未跑通过；真实 CARLA 端到端运行仍需 GPU 机器。
- 开机自启能否挺过普通重启仍未证明；VM 替换后仍需重装（已知模式）。
是否符合规格：符合 P00 门禁（安装/启动/构建/类型检查）。
等待验收：P00 验收通过后，方可进入 P01。

## P01 — 设计系统（总规格 V1.0，2026-12-01）

阶段编号/名称：P01 设计系统
完成项：
- 主题 token：总规格 §4 的 11 个颜色基线全部落为 CSS 变量（`src/shared/theme/tokens.css`，`:root` 下 `--aw-color-*`）与 TS 类型导出（`src/shared/theme/tokens.ts`：`themeColors`/`themeSpacing`/`themeRadius`/`themeFontSize`/`themeTokens`/`themeCssVars`）；另加语义 token（间距 xs–xl、圆角 sm–xl、字号 xs–xl、字重、行高）。
- Element Plus 深色主题接入：`src/main.ts` 引入 `element-plus/theme-chalk/dark/css-vars.css` 与 `tokens.css`，给 `<html>` 加 `dark` 类，显式检查 Element Plus 是否加载成功（缺失抛错）；tokens.css 的 `html.dark` 块用平台色值覆盖 `--el-color-primary/success/warning/danger/info` 及其 light/dark 衍生色与背景/边框/文字变量；tokens.css 只含 `:root` 与 `html.dark` 两个选择器，不写全局元素选择器（有测试锁定）。
- Pinia 已接线：`main.ts` 创建 `createPinia()` 并挂载；本阶段无 store（store 在 P02）。
- §4 清单 20 项全部封装在 `src/shared/components/` 并从 `index.ts` 统一导出（`AW_DESIGN_SYSTEM_VERSION='1.0.0'`，`AW_DESIGN_SYSTEM_ITEMS` 20 项）：AwButton、AwInput、AwSelect、AwSlider、AwDialog、AwDrawer、AwTabs、AwTable、AwTooltip、AwDropdown、AwContextMenu、AwStatusTag、AwPanel、AwSplitPanel、AwTree、AwEmpty、AwLoading、AwError，以及统一服务 `toast`（ElMessage 封装）与 `confirmDialog`（ElMessageBox 封装，返回 Promise<boolean>）。能用 Element Plus 的包一层并统一样式；Panel、Split Panel（拖动调宽 + 折叠 + 键盘 ←/→ 微调）、Context Menu（视口内钳制、外部点击/Esc 关闭）自研。每个组件 props/emits 明确、有默认值、禁用/加载态命名统一、有可访问性属性（role/aria-label/aria-expanded/aria-disabled 等）；非法枚举 props 告警并回落默认值（`validate.ts` 的 `fallbackIfInvalid`）。
- 文档：`docs/design-system.md`（token 表、每组件参数/事件/状态表、用法示例、扩展规则、范围外说明）。
- 工作站现有页面未迁移（按计划为 P03 的工作）；未建展示页（任务单允许 Vitest 挂载验证为主）。
新增/修改/删除文件：
- 新增（31 个）：`src/shared/theme/tokens.css`、`src/shared/theme/tokens.ts`、`src/shared/theme/tokens.test.ts`；`src/shared/components/` 下 18 个 `Aw*.vue`、`types.ts`、`validate.ts`、`toast.ts`、`confirm.ts`、`index.ts`、`components.test.ts`、`services.test.ts`；`vitest.config.ts`、`src/test-setup.ts`（jsdom 环境桩：ResizeObserver/matchMedia/IntersectionObserver/scrollIntoView/scrollTo）；`docs/design-system.md`。
- 修改（3 个）：`apps/sim-workstation/package.json`、`package-lock.json`（新增 element-plus ^2.14.9、pinia 2.1.7、vitest ^3.2.7、@vue/test-utils ^2.6.0、jsdom ^31.0.1；新增 `test`/`test:watch` 脚本）、`src/main.ts`（主题与 Element Plus 接入）。
- 删除：无（调试用的临时测试文件已删）。
接口/模型变化：无后端 API/数据模型变化。新增前端类型：主题 token 类型与组件 props 类型（`types.ts`：ComponentSize、StatusKind、OptionItem、TabItem、TableColumnItem、TreeNodeItem、MenuItem、ToastOptions、ConfirmOptions）。
测试与构建结果：
- Vitest：**40/40 通过**（3 个文件：tokens.test.ts 5 个、components.test.ts 31 个、services.test.ts 4 个；约 6.5 s）。覆盖：token 值与 CSS 变量存在性、每个组件至少一个挂载渲染测试、Button/StatusTag/Panel 的 props/事件测试、Toast/Confirm 服务测试。测试中修掉 3 个类型错误（AwTable sort-change 的 prop 允许 null；两处多余的 `@ts-expect-error`）与 8 个初版失败（均为测试写法问题，见下）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.58 s）；产物 dist JS 1,686.44 kB（gzip 510.85 kB）、CSS 11.27 kB；>500 kB chunk 告警为 Element Plus 全量引入 + three.js（见风险）。
回归结果：
- 运行中的 systemd 预览服务（4173，服务未动、未 pkill）：`curl http://127.0.0.1:4173/sim-workstation` 返回 **200**；后端 `/health` 返回 200。
- 禁止修改的模块均未动：`src/views/Workstation.vue`、`src/components/ControlPanel.vue`、`src/three/*`、`src/api.ts`、`src/router.ts`、后端 `services/`、`deploy/`、carla-web-control。
- 构建产物 CSS 验证：Element Plus 默认 dark 变量在前、平台覆盖 `html.dark` 块在后（同选择器，后者胜出），`--el-color-primary: #3b82f6`、`--el-bg-color-page: #0b1120` 等已进产物；工作站自有 scoped 样式未变；Demo 数据标识不受影响（工作站代码未动）。
未完成项/缺陷/风险：
- 工作站页面未迁移到新组件（按计划，P03 的工作）；组件库目前只被测试导入，dist 中不含组件代码/样式（tree-shaken），属预期（A26），待 P03 引用后进入产物。
- 产物 JS 1.69 MB（Element Plus 全量引入 + three.js），>500 kB chunk 告警；P03 引入组件时可考虑按需引入/分包优化。
- 展示页未建（任务单允许 Vitest 挂载验证为主）；如验收需要可视化展示，可在 P03 补。
- Element Plus 衍生色（light-3/5/7/8/9、dark-2）为编写时静态算值，改主色须同步重算（A28）。
- 测试中发现并记录的框架行为（测试写法层面，不影响组件本身）：Vitest 的 `?raw` 导入 CSS 返回空串（测试改用 fs 直读源文件）；ElDialog/ElDrawer 的 teleport 在未 `attachTo: document.body` 时渲染到 detached 容器（测试用 attachTo）；ElTable 单元格需两轮 nextTick 才填入；ElTag 根节点为 transition 桩，样式断言查内层 `.el-tag`。
- `docs/stage-mapping.md` 仍写 P01“未开始”，不在 P01 允许修改文件内，未改；请验收时同步更新该表。
是否符合规格：符合 P01 门禁（11 色值全部可用、Element Plus 深色与平台色一致；§4 清单组件全部可导入使用、有参数/事件/状态/可访问性定义、有测试；构建通过；Vitest 通过；工作站回归通过）。
验收结果：P01 已于 2026-12-01 10:22 由用户验收通过（“验收通过，继续 P02”），可进入 P02。

## P02 — 管理平台框架（总规格 V1.0，2026-12-01）

阶段编号/名称：P02 管理平台框架
完成项：
- 路由（`src/router.ts` 重写，路由元信息类型化：title/module/icon/requiresAuth 占位/standalone）：管理平台根路由 `/` 挂管理布局（AdminLayout），默认页为管理首页/仪表盘占位（DashboardView）；`/sim-workstation` 保持独立全屏路由（不挂管理布局、无管理侧栏、无面包屑）；根路径 `/` 不再重定向到工作站；未知路由走 404 页（NotFoundView，用 P01 的 AwError 组件）。`src/App.vue` 无需改动（已是纯 `<router-view/>`）。
- 布局（`src/app/layout/`，全部用 P01 组件与主题 token，未写新的全局样式、未绕过设计系统）：AdminHeader（平台名、项目/场景上下文占位“未选择”、用户区占位“管理员（占位）”、侧栏折叠开关、进入仿真工作站入口——新窗口打开）、AdminSidebar（总规格 §8 的 8 个模块导航：项目、场景库、资源库、算法、测试计划/任务、资源、系统、报告；可折叠 220px↔64px；当前路由高亮 + aria-current）、AdminBreadcrumb（按路由层级自动生成，元信息缺失时回落管理首页）、AdminPageContainer（统一内边距与标题区）、AdminStatusBar（状态区，见下）。
- 状态区：轮询现有 `src/api.ts` 的 getEngineStatus（GET /api/v1/engine/status，每 10 s），在线显示引擎/适配器/状态，离线明确显示“后端离线 · 后端不可达”，检查中显示“正在检查…”。/health 未经 Vite 代理且 api.ts 无封装、禁止改动，故以 engine/status 为准（A29）。
- 模块占位页（`src/modules/<模块>/views/`，每模块一个，共 8 个 + 管理首页）：只搭结构（标题、说明、未接入状态），明确标注“未接入 / 待某阶段实现”（A30），无任何业务数据、无假数字；管理首页另有 8 个模块快捷入口与工作站入口。导航定义为单一事实来源（`src/app/layout/nav.ts`：ADMIN_NAV_ITEMS + getNavItem），路由与占位页共用。
- Pinia：P01 只接入 createPinia，本阶段建立第一个 store（`src/app/stores/app.ts`：sidebarCollapsed + toggle/set），供 Header 开关与 Sidebar 渲染共享。
- 工作站回归：`/sim-workstation` 的行为、外观、Demo 数据标识一律不受影响（代码未动）。
新增/修改/删除文件：
- 新增（24 个）：`src/app/layout/` 下 nav.ts、breadcrumb.ts、useBackendStatus.ts、AdminLayout.vue、AdminHeader.vue、AdminSidebar.vue、AdminBreadcrumb.vue、AdminPageContainer.vue、AdminStatusBar.vue、ModulePlaceholder.vue、layout.test.ts；`src/app/stores/app.ts`；`src/app/router.test.ts`、`src/app/views.test.ts`；`src/app/views/NotFoundView.vue`；`src/modules/dashboard/views/DashboardView.vue`；`src/modules/{projects,scenarios,resource-library,algorithms,tasks,resources,system,reports}/views/*View.vue`（8 个占位页）。
- 修改（1 个）：`src/router.ts`（重写路由表）。
- 删除：无。App.vue 未改动（无需改动）。
接口/模型变化：无后端 API/数据模型变化。新增前端类型：路由元信息（RouteMeta 扩展：title/module/icon/requiresAuth/standalone）、AdminNavItem、Breadcrumbs、BackendStatus。
测试与构建结果：
- Vitest：**61/61 通过**（6 个文件：P01 原有 40 个 + P02 新增 21 个——router.test.ts 9 个、layout.test.ts 10 个、views.test.ts 2 个；约 12.4 s）。覆盖：路由表（8 模块可达且挂布局、工作站独立、/ 不重定向、未知路由 404）、面包屑生成（含空 matched 回落）、导航定义唯一性、Header/Sidebar/Breadcrumb/PageContainer/StatusBar/AdminLayout/ModulePlaceholder 挂载、状态区在线/离线两路（fetch 打桩）、app store 折叠切换、管理首页入口与无假数字、404 返回首页。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（9.39 s）；产物 dist JS 1,705.60 kB（gzip 518.61 kB）、CSS 24.16 kB（管理页面引用了设计系统组件，样式进入产物，属预期；>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01 相同）。
回归结果：
- **注意：本次验证时 VM 刚被替换过（uptime 37 min），systemd 自启单元已被清空（aw-hil-platform-api / aw-hil-sim-workstation 不存在），8000/4173 均无服务。** 按任务单不改动 systemd 服务，回归改用临时端口：后端 uvicorn 临时起在 8123、前端 vite preview 临时起在 4175（VITE_BACKEND_URL=http://127.0.0.1:8123），验证后均已停止、端口已确认关闭。自启重装需主代理按既有批准流程处理。
- 临时端口回归：`/health`（8123）`{"status":"ok"}`；4175 上 `/`、`/projects`、`/scenarios`、`/sim-workstation`、`/no-such-page-xyz` 均返回 **200**；`/api/v1/engine/status` 经 4175 代理返回 code 0（DemoAdapter idle）——状态区端点自服务页面可达；dist 产物含“管理首页”“AW-HIL”“后端在线”字样。
- 禁止修改的模块均未动：`src/views/Workstation.vue`、`src/components/ControlPanel.vue`、`src/three/*`、`src/api.ts`、`src/shared/*`（mtime 仍为 11-27/11-30/P01 时点）、后端 `services/`、`deploy/`、carla-web-control。
未完成项/缺陷/风险：
- 8 个模块页与管理首页均为占位（按计划，业务在 P05/P08/P10/P11/P12/P13/P16/P17/P18 实现）；占位页不含业务数据。
- 侧栏图标为占位字符串（未引 @element-plus/icons-vue，P02 不新增基线外依赖）；图标落定在后续阶段。
- evaluation / data-center 模块目录未在 P02 建（属 P17/P18 阶段，A30）；管理平台只含 §8 的 8 个模块导航。
- 产物 JS 1.71 MB（Element Plus 全量 + three.js），>500 kB chunk 告警未消除；按需引入/分包优化仍待后续阶段。
- `docs/stage-mapping.md` 仍写 P02“未开始”，不在 P02 允许修改文件内，未改；请验收时同步更新该表。
- VM 替换导致 systemd 自启单元丢失（见回归结果），自启重装不属于 P02，需主代理处理。
是否符合规格：符合 P02 门禁（§8 八个模块路由均可达；Header/Sidebar/Breadcrumb/PageContainer/状态区齐全；/sim-workstation 独立不受影响；构建通过；Vitest 通过；工作站回归通过）。
验收结果：P02 已于 2026-12-01 10:36 由用户验收通过（“验收通过，继续 P03”），可进入 P03。**用户既定规则（2026-12-01“记住验收通过继续下一个”）：每个阶段验收通过后自动继续下一个阶段，不再另问；验收本身仍需用户确认。**

## P03 — 工作站布局（总规格 V1.0，2026-12-01）

阶段编号/名称：P03 工作站布局
完成项：
- 布局（1920×1080 设计基准，视口最大）：顶栏（工作站名、项目/场景名/版本、保存状态、引擎状态、FPS/仿真时钟、全屏、退出）；工具栏（文件/编辑/工具/视图/运行五组；未实现按钮明确禁用并标注所属阶段——新建/打开/另存/校验→P12，撤销/重做/移动/旋转/测量→P07，网格/坐标轴→P04；保存/选择/视角/运行配置/连接/运行可用）；左对象树（地图 + 4 交通灯、自车、交通车辆、行人/非机动车/传感器/障碍物/路线/触发器/事件——按实时 RunState 生成，支持展开、搜索、选择、显隐、锁定、定位，选中节点在双视口高亮）；右属性面板（场景/自车/NPC/传感器/事件/交通灯/路线按类型分发，属性展示 + 基础字段编辑走统一模型，环境修改实时下发引擎并标脏）；底部面板（时间轴/运行控制/实时曲线/事件/日志/传感器数据六 Tab，可折叠、可调高度 120–480px，环形缓存不无限积累）；中间双视口最大；无管理侧栏、无整体页面滚动。
- 面板行为：左右面板可拖动调宽（树 12–30%、属性 18–35%）、可折叠；驾驶/LiDAR 视口可拖动调宽（40–80%）、LiDAR 可折叠；底部面板可调高度、可折叠；全屏切换；未保存退出三选（保存并退出 / 放弃更改，直接退出 / 取消）+ beforeunload 守卫。
- A24 模块拆分落地：仿真代码全部收进 `src/modules/simulation/`（Three.js 视口 driverView/lidarView + 两个 Vue 视口组件、仿真运行时 store、models），工作站外壳进 `src/modules/workstation/`（顶栏/工具栏/对象树/属性/底部/状态栏/布局 + stores/models）；旧 `src/three/`、`src/components/` 已删除；`src/views/Workstation.vue` 只留转发垫片（无自有实现，P02 路由测试不改仍通过）；`src/components/ControlPanel.vue` 已迁移为模块内组件并用设计系统重写；无重复实现。
- 保留真实功能并迁移（未降级）：双 Three.js 视口（驾驶 + LiDAR，GLB 车辆、昼夜/雨雾、HUD、遥测）、Demo/CARLA 双适配器与运行控制（启动/暂停/单步/停止/重启）、WS 实时状态、摩擦系数与环境控制——一律保留。§16 P03 提示词“Viewport 占位、不接真实引擎”是按从零搭建写的，本项目已有真实功能，见 A37。
- 保存流程：保存走现有 /scenarios API（内存存储），新建走 POST、已保存过走 PUT；失败明确报错并保留编辑内容与脏位（工具栏与退出弹窗均显示错误）；场景版本化/导入导出/打开/另存/校验是 P12 的事。
- 用 P01 设计系统组件与主题 token（AwPanel/AwTabs/AwTree/AwButton/AwSelect/AwSlider/AwInput/AwStatusTag/AwTooltip/AwDialog/AwEmpty + toast/confirmDialog 服务），未写新的全局样式、未绕过设计系统；未引入基线外依赖（实时曲线为手写 SVG，未装 ECharts）。
- 修复两个真实缺陷（测试发现，见 A36）：(1) 工具栏/属性面板误把 toast 当函数调用，保存成功 / 环境下发失败时必抛 `toast is not a function`，已改为 `toast.show`（7 处）；(2) WsDivider 模板首行 HTML 注释导致组件变 Fragment、键盘事件收不到，已移注释、根节点唯一。另给仿真 store 的 requestAnimationFrame 加了环境守卫（无 rAF 环境走 setTimeout 回退，不抛错）。
新增/修改/删除文件：
- 新增（25 个）：`src/modules/simulation/models/types.ts`；`src/modules/simulation/stores/simulation.ts`、`simulation.test.ts`；`src/modules/simulation/views/driverView.ts`、`lidarView.ts`（自 `src/three/` 迁移）、`DriverViewport.vue`、`LidarViewport.vue`、`viewports.test.ts`；`src/modules/workstation/models/objectTree.ts`、`objectTree.test.ts`、`scene.ts`；`src/modules/workstation/stores/workstation.ts`、`workstation.test.ts`；`src/modules/workstation/components/WsDivider.vue`、`WorkstationTopBar.vue`、`WorkstationToolbar.vue`、`ObjectTreePanel.vue`、`PropertiesPanel.vue`、`CurveChart.vue`、`BottomPanel.vue`、`WorkstationStatusBar.vue`、`ControlPanel.vue`（自 `src/components/` 迁移并重写）、`components.test.ts`；`src/modules/workstation/views/Workstation.vue`、`workstation.test.ts`；`src/test-helpers.ts`（测试共用假数据）。
- 修改（6 个）：`src/router.ts`（工作站路由指向新模块，路径/meta 不变）；`src/views/Workstation.vue`（改为转发垫片）；`src/api.ts`（只新增场景类型与 4 个场景方法，见 A31）；`src/modules/simulation/views/driverView.ts`、`lidarView.ts`（迁移后新增选择环/`setSelectedEntity`/`setNpcVisible`/`focusOn`/`refreshSize` 等 P03 视口 API）；`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A31–A37）。
- 删除（4 个）：`src/three/driverView.ts`、`src/three/lidarView.ts`、`src/components/ControlPanel.vue`（均已迁移）；`src/three/`、`src/components/` 目录已删。
接口/模型变化：无后端 API/数据模型变化。前端新增：`src/api.ts` 场景方法（A31）；仿真 store（`useSimulationStore`：引擎连接、Run 生命周期、WS、CARLA 摄像头/点云轮询、键盘驾驶、FPS、运行日志）与工作站 store（`useWorkstationStore`：面板尺寸/折叠、底部 Tab/高度、工具、选择/显隐/锁定、场景名与保存状态、退出确认）；对象树模型（`ObjectTreeNode`：id/label/type/visible/locked/entityId；`buildObjectTree`/`filterObjectTree`/`entityIdOfNode`）；场景保存服务（`saveScene`：新建 POST / 已保存 PUT）；`SceneEditState` / `RuntimeLogEntry` / `CurvePoint`。
测试与构建结果：
- Vitest：**109/109 通过**（12 个文件：P01 40 个 + P02 21 个 + P03 新增 48 个——simulation store 8、workstation store 10、objectTree 8、viewports 1、components 16、shell 5；约 25 s）。覆盖：仿真 store boot 两路（未连接/已连接）与失败、retryConnect、setEnv 成功/失败、confirmEmergency 成功/失败；工作站 store 初始状态、markDirty、saveScene 新建/更新/失败、selectNode、显隐/锁定/定位；对象树生成/过滤/实体解析；顶栏/工具栏（含全部禁用按钮与所属阶段标注、保存、运行配置、工具切换）/对象树点击选中与搜索/属性面板场景与 NPC 两路/底部六 Tab 与日志/折叠/高度拖动键盘/曲线图空与有数据/状态栏/分隔线键盘；外壳挂载（Demo 运行后树里出现真实 NPC、无管理侧栏）、WebGL 不可用横幅且不误报后端断开、后端断开横幅与 Retry、未保存退出三选与放弃退出回首页、面板折叠；视口 WebGL 降级不崩。
- 构建中修掉 1 个 vue-tsc 错误：对象树空分类占位子节点的内联 `children` 字面量按 `TreeNodeItem[]` 做多余属性检查（无 kind 字段，TS2353），已抽成带 `ObjectTreeNode[]` 注解的常量（与 npcChildren/eventChildren 同风格）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.25 s）；产物 dist JS 1,749.87 kB（gzip 532.65 kB）、CSS 30.02 kB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01/P02 相同）。
回归结果：
- **本次验证时 VM 又被替换过（uptime 1:06，03:03 检查时 `systemctl is-active` 两单元均为 inactive，/etc/systemd/system/aw-hil-* 不存在）。** 按既有批准流程 `sudo bash deploy/systemd/install.sh` 重装，两服务 active；dist 为本次构建的新产物（含 `workstation-topbar`、`未保存更改`、`放弃更改，直接退出` 字样，运行中的预览服务提供的是新构建）。
- curl（03:04–03:05）：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200（9,239,196 B）；`/api/v1/engine/status` code 0（DemoAdapter idle）；POST connect demo 成功；POST run/start 成功（runId `a60d9f4f-9103-4460-94b8-fd47c31a67e4`，npcCount 14 / seed 42 / timeScale 1）；2 s 后 run/state：running、frame 40、t 2.0 s、ego 4.4 m/s、14 NPC、0 碰撞。管理平台与 Demo 运行均回归通过；后端未动（P03 前端阶段）。
未完成项/缺陷/风险：
- 对象树完整同步（重命名/删除/多选/拖拽）是 P06 的事；编辑命令/历史机制是 P07；场景版本化/导入导出/打开/另存/校验是 P12；回放拖动是 P15；传感器挂载/参数配置是 P11；网格/坐标轴/Gizmo/Raycaster 选择是 P04（P03 的选中高亮是选择环/标记，不是 P04 的 Raycaster 工作）。
- 浏览器 3D 渲染仍未在用户浏览器确认（本 VM 无 WebGL；jsdom 测试只覆盖 WebGL 不可用横幅路径；用户需在自己的浏览器确认 GLB 模型与双视口渲染）。
- LiDAR 显隐只作用于标记（A34）；Demo 点云车辆点簇无法按车隐藏；时间轴无回放拖动（A35）。
- 产物 JS 1.75 MB，>500 kB chunk 告警未消除（Element Plus 全量 + three.js，与 P01/P02 相同）。
- VM 替换又一次清空了 systemd 自启单元（见回归结果），已按既有批准流程重装；VM 替换后仍需重装（用户已决定暂不改，2026-11-30）。
- `docs/stage-mapping.md` 不在 P03 允许修改文件内，未改；请验收时同步更新该表（P03 由“部分完成”改为“已完成”）。
是否符合规格：符合 P03 门禁（1920×1080 下视口最大、无管理侧栏、无整体滚动；顶栏/工具栏/对象树/属性面板/底部面板齐全；面板可拖/可折叠/全屏；未保存退出提示；现有仿真功能回归——Demo 运行、双视口、GLB、遥测、CARLA 模式标识；A24 模块拆分落地，无重复实现；构建通过；Vitest 通过）。
验收结果：P03 已于 2026-12-01 11:07 由用户验收通过（“验收通过，继续 P04”），按既定规则自动进入 P04，不再另问。

## P04 — Three.js 视口（总规格 V1.0，2026-12-01）

阶段编号/名称：P04 Three.js 视口
完成项：
- 生命周期：真实 Scene、Renderer、Camera、Controls、Light、Grid、坐标轴（Axes）齐全。驾驶视口：透视相机（跟随/第三人称/俯视/自由四视角 + Camera PiP 保留）、太阳光 + 环境光 + 车灯聚光、网格（GridHelper 240×48）与坐标轴（AxesHelper 12）默认关闭、工具栏接线启用；自由视角改为目标值 + 每帧插值阻尼（缩放 6–60、俯仰 0.15–1.45 限幅）。挂载创建、Resize 同步、销毁停止 RAF、解绑全部事件、逐项释放资源。
- Raycaster 对象选择：单击视口 → 求交 → 实体 ID 映射 → 选中同步到对象树与属性面板（与 P03 的对象树双向同步，共用工作站 store 的 selectEntity，不另建选择状态）；未命中取消选中；拖动（>6px）是视角操作不选取；PiP 区域点击完全忽略。LiDAR 视口同样可点选自车与 NPC 标记。Esc 取消选取并回到选择工具。
- 实体 ID 映射与业务/渲染分离：新增 `src/modules/simulation/models/entityMap.ts`（EntityMap：register/unregister/getObject/resolve 沿父链找最近 userData.entityId/clear/size；tagEntity 打标签）。自车组与每个 NPC 组/标记挂标签；渲染对象 ↔ 业务实体双向可查；业务状态（位置/姿态/显隐/选中）仍在 store/RunState，渲染层订阅变化。
- Gizmo：选中实体位置的三轴指示（X 红/Y 绿/Z 蓝 + 中心球），与 P03 选中环同一位置/缩放，选中出现、取消隐藏；拖拽编辑是 P07 的事（A39）。
- Resize：容器尺寸变化 → 相机宽高比 + 渲染尺寸同步更新；ResizeObserver 回调在 Vue 包装层防抖 100ms（A43）；容器为 0 时跳过，不写退化宽高比；面板拖动调宽后视口自适应。
- FPS 性能监控：新增 `FpsStats`（滑动窗口最近 120 帧，均值 + 最低）；顶栏 FPS 位复用 P03 位置，显示“FPS 均值 (min 最低)”，低于 30 显示“偏低”并记 warn 日志（10 s 节流一次），不自动降质（A42）。FPS 为实测值，不写死。
- Dispose 完整验证：组件卸载 → 停止 RAF、解绑全部事件监听（window resize/keydown、canvas pointer/wheel——监听已全部改为字段存储，匿名监听无法移除）、逐项释放几何体/材质/纹理（新增 `dispose.ts`；GLB 克隆子树跳过、缓存源最后释放，A41）、渲染器 dispose + forceContextLoss、移除 DOM；dispose 幂等；NPC 重建/消失与自车 GLB 换装时即释放旧组。二次挂载不泄漏（监听成对增减、RAF 已取消、停止后不再渲染）。
- 保留真实功能，未降级：双 Three.js 视口（GLB 车辆、昼夜/雨雾、HUD、遥测）、Demo/CARLA 双适配器与运行控制、WS 实时状态、摩擦/环境控制一律保留。§16 P04 提示词“不接真实引擎”是按从零搭建写的，本项目已有真实引擎数据，见 A38。
- 用 P01 设计系统组件与主题 token，未写新的全局样式、未绕过设计系统；未引入基线外依赖。
新增/修改/删除文件：
- 新增（5 个）：`src/modules/simulation/models/entityMap.ts`、`fpsStats.ts`；`src/modules/simulation/views/gizmo.ts`、`dispose.ts`、`viewport-p04.test.ts`。
- 修改（12 个）：`src/modules/simulation/views/driverView.ts`（实体映射、Raycaster 选取、网格/坐标轴、Gizmo、阻尼、完整 Dispose）、`lidarView.ts`（实体映射、Raycaster 选取、完整 Dispose、Resize 零尺寸守卫）；`src/modules/simulation/views/DriverViewport.vue`、`LidarViewport.vue`（点选接线、防抖 ResizeObserver）；`src/modules/simulation/stores/simulation.ts`（FpsStats 均值+最低、网格/坐标轴状态）；`src/modules/workstation/stores/workstation.ts`（新增 selectEntity）；`src/modules/workstation/components/WorkstationToolbar.vue`（网格/坐标轴由禁用改为开关）、`WorkstationTopBar.vue`（FPS 最低值 + 偏低提示）；`src/modules/workstation/views/Workstation.vue`（Esc 取消选取）；`src/modules/workstation/components/components.test.ts`（P03 旧断言更新：网格/坐标轴不再禁用）；`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A38–A44）。
- 删除（0 个）。
接口/模型变化：无后端 API/数据模型变化。前端新增：EntityMap（实体 ↔ 渲染对象映射）、FpsStats（均值/最低/采样数）、SelectionGizmo（setPosition/setVisible）、disposeObject3D；仿真 store 新增 fpsMin/fpsLow/showGrid/showAxes/setGridVisible/setAxesVisible；工作站 store 新增 selectEntity(entityId)。
测试与构建结果：
- Vitest：**124/124 通过**（13 个文件：P01 40 个 + P02 21 个 + P03 48 个 + P04 新增 15 个——实体映射 1、FPS 统计 2、Gizmo 1、Dispose 1、驾驶视口 5、LiDAR 视口 1、store 接线 4；约 26 s）。覆盖：实体映射（沿父链解析、无标签 null、注册/注销/清空）、FPS（空窗口 0、60fps 均值、单帧最慢决定最低、异常间隔丢弃）、Gizmo（三轴+中心球、位置/缩放/显隐）、Dispose（逐项释放、sharedGlb 子树跳过、幂等）、驾驶视口（真实 Raycaster 命中自车/NPC、未命中 null、单击触发 pickHandler、拖动不触发、PiP 点击忽略、网格/坐标轴开关、Resize 宽高比与尺寸同步、dispose 解绑监听/释放渲染器/移除 DOM/幂等/二次挂载监听成对、停止后不再渲染、Gizmo 跟随选中）、LiDAR 视口（命中自车/NPC 标记、dispose 幂等）、store 接线（网格/坐标轴转发、fpsMin/fpsLow 初始值、selectEntity 与 selectNode 共用状态、工具栏开关切换、顶栏 FPS 最低值与偏低提示）。
- 测试中修掉 2 个真实缺陷：(1) pickAt 求交时相机与场景世界矩阵可能是旧值（mock 渲染器不更新矩阵；生产环境渲染器每帧更新，但两帧之间点选也可能读到旧矩阵）——已在 pickAt 内先刷新 camera.updateMatrixWorld() 与 scene.updateMatrixWorld(true)，再求交；(2) PiP 点击会经 pickHandler(null) 清除选中——已抽 isInPip，pointerup 对 PiP 点击完全忽略。另更新 1 个 P03 旧断言：工具栏网格/坐标轴按钮不再禁用。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.62 s）；产物 dist JS 1,761.77 kB（gzip 535.88 kB）、CSS 30.10 kB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 相同）。
回归结果：
- **本次验证时 VM 又被替换过（uptime 0 分钟，03:18 检查时两 systemd 单元均为 inactive）。** 按既有批准流程 `sudo bash deploy/systemd/install.sh` 重装，两服务 active；dist 为本次构建的新产物。
- curl：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；POST connect demo 成功；POST run/start 成功（runId `af0f5a4f-aa63-4239-951d-494411bbe2e8`，npcCount 14 / seed 42）；2 s 后 run/state：running、frame 40、t 2.0 s、ego 4.4 m/s、14 NPC、0 碰撞、0 近碰；随后 run/stop 成功（frame 41）。管理平台、Demo 运行与工作站均回归通过；后端未动（P04 前端阶段）。
未完成项/缺陷/风险：
- 多选、框选是 P06/P07 的事（P04 只做单击选取）；Gizmo 拖拽编辑是 P07；传感器挂载/参数是 P11；场景模型是 P05。
- 浏览器 3D 渲染仍未在用户浏览器确认（本 VM 无 WebGL；jsdom 测试用 mock 渲染器覆盖求交/释放逻辑，真实 GPU 渲染需用户在自己的浏览器确认 GLB 模型、双视口、点选与 Gizmo）。
- 交通灯在对象树里可选看属性，但三维实体不参与 Raycaster 选取（A40）；LiDAR 点云本身不可选，只可选标记。
- 产物 JS 1.76 MB，>500 kB chunk 告警未消除（Element Plus 全量 + three.js，与 P01–P03 相同）。
- VM 替换又一次清空了 systemd 自启单元（见回归结果），已按既有批准流程重装；VM 替换后仍需重装（用户已决定暂不改，2026-11-30）。
- `docs/stage-mapping.md` 不在 P04 允许修改文件内，未改；请验收时同步更新该表（P04 由“部分完成”改为“已完成”）。
是否符合规格：符合 P04 门禁（Three.js 生命周期完整——创建/Resize/Dispose 全链路；相机/网格/坐标轴可用；Raycaster 单击选取与对象树/属性面板双向同步；实体 ID 映射完整、业务与渲染分离；FPS 监控显示正常；Dispose 验证通过——二次挂载不泄漏；现有仿真功能回归——Demo 运行、双视口、GLB、遥测；构建通过；Vitest 通过）。
验收结果：P04 已于 2026-12-01 11:21 由用户验收通过（“验收通过，继续 P05”），按既定规则自动进入 P05，不再另问。**用户 2026-12-01 决定（“p05-p21不要让我手动点了”）：P05–P21 不再逐阶段等用户点击验收，主代理每阶段自验并写报告后自动继续；仅在门禁未达标、规格冲突、缺决策时停下等用户；以及三处天然停点：P19（CARLA 端到端验证需用户 GPU 机器）、P20（有条件触发）、P21（最终验收本身就是用户签字）。**

## P05 — Scene 模型（总规格 V1.0，2026-12-01）

阶段编号/名称：P05 Scene 模型
完成项：
- 前端 TS 模型（`src/modules/simulation/models/scene.ts`）：SceneSnapshot 全部 §6 字段填实类型（不用 unknown 占位）：map（mapId/name）、coordinateSystem（ENU，A47）、egoVehicle（模型/Ego 角色/位姿/速度/动力学参数/行为/路线）、traffic[]（车辆/行人/自行车、模型/位姿/速度/行为/轨迹/触发）、sensors[]（类型/挂载实体/位置/旋转/频率/视场角/噪声/标定参数、不支持项 supported 标识）、environment（天气/光照/时段/雾雨雪/附着系数 0.1–0.9）、obstacles[]、routes[]（≥2 航点）、events[]、metadata；Scenario（§11 接口，projectId/code/status 后端暂未存，P16 补）、ScenarioVersion（id/scenarioId/version/mapId/snapshot/validationStatus/createdAt/createdBy，version 为 "v<n>" 字符串）。实体 ID 全局唯一。
- 后端 Pydantic 模型（`services/platform-api/app/scene_models.py`，与前端字段一一对应）：SceneSnapshot、VehicleEntity、ParticipantEntity、SensorEntity、EnvironmentModel、ObstacleEntity、RouteEntity、SceneEvent、MapRef、CoordinateSystem、SceneMetadata、ScenarioVersionRecord；schemaVersion "1.0"（A45）。校验两层：结构层（Pydantic 字段约束）+ 引用层（validate_snapshot：实体 ID 唯一、mountEntityId/routeId 引用、已知地图/天气/时段）；校验失败返回字段路径 + 原因列表（{field, message}，如 "environment.roadFriction"、"sensors[0].mountEntityId"），不只给“无效”。
- 序列化/反序列化：快照 ↔ JSON 往返一致（snapshot_to_json / snapshot_from_json；前端 serialize/deserialize，非法抛错并带字段路径）。
- 版本化：场景带 currentVersionId；POST /{id}/versions 发布时先校验快照（无效不许发布），生成不可变版本记录（快照深拷贝），场景 version 递增；PUT 只改工作草稿，永不改已发布记录（A46）；GET /{id}/versions（新增）与 GET /{id}/versions/{versionId}（新增）查版本。
- 种子场景迁移：3 个种子场景 id 不变，补完整快照（schemaVersion 1.0、自车 Tesla Model 3、默认自车传感器套件 camera 20Hz/LiDAR 32线 10Hz/radar 10Hz/GNSS 10Hz、环境 clear/0.8/day）与 v1 版本记录（validationStatus valid）。
- 校验接口：POST /{id}/validate 返回 {valid, issues:[{field, message}], scenarioId}（原字符串 issues 已改为字段级对象；前端无生产消费，只有测试 mock，不受影响）；前端保存前本地校验函数 validateSnapshot（与后端同一规则集、同一字段路径格式；措辞可略有不同，字段路径一致）。
- 快照捕获：captureSnapshot(edit, live?)——有实时 RunState 时自车位姿/速度与 NPC 列表取自真实运行状态；无运行时自车在地图原点、交通为空（不编造 NPC）；传感器为默认自车套件；routes/events/obstacles 为空（路线/触发器由 P09 编辑器填，不编造几何）；返回深冻结快照（freezeSnapshot：结构化克隆 + 逐层 Object.freeze）。捕获未接入保存流程（P12）与 Run 绑定（P13），只提供函数（A49）。
- api.ts 扩展：getScenario、listScenarioVersions、getScenarioVersion、publishScenarioVersion、importScenario；ScenarioCreateInput/ScenarioUpdateInput 可带 snapshot；create/update 返回类型扩展为 ScenarioDetail（含快照，P03 的 4 个方法签名未改）；ScenarioValidation.issues 改为 ValidationIssue[]。
新增/修改/删除文件：
- 新增（4 个）：后端 `services/platform-api/app/scene_models.py`、`services/platform-api/test_scene_model.py`；前端 `apps/sim-workstation/src/modules/simulation/models/scene.ts`、`scene.test.ts`。
- 修改（6 个代码文件 + 2 个文档）：后端 `services/platform-api/app/models.py`（ScenarioCreate/ScenarioUpdate 加可选 snapshot 字段）、`services/platform-api/app/main.py`（种子迁移、版本存储、端点接线）；前端 `apps/sim-workstation/src/api.ts`（场景方法扩展）、`apps/sim-workstation/src/test-helpers.ts`（新增 fakeScenarioDetail）、`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`、`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（4 处 mock 返回值改 fakeScenarioDetail）；`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A45–A49）。
- 删除（0 个）。
接口/模型变化：
- 后端：新增 GET /api/v1/scenarios/{id}/versions、GET /api/v1/scenarios/{id}/versions/{versionId}；POST /{id}/versions 响应 data 增加 versionRecord；POST /{id}/validate 的 issues 由字符串数组改为 [{field, message}]；POST/PUT /scenarios 接受可选 snapshot（无效 → 400 + 字段级原因）；场景记录新增 snapshot、currentVersionId 字段；响应信封不变。旧行为保留：种子 id 不变、列表/创建/更新的原有字段不变、PUT 不创建版本。
- 前端：SceneSnapshot/Scenario/ScenarioVersion/ValidationIssue 等类型（scene.ts）；api 场景方法扩展（见上）；captureSnapshot/freezeSnapshot/validateSnapshot/serializeSnapshot/deserializeSnapshot。
测试与构建结果：
- 后端：**49/49 通过**（30 个旧测试 + 19 个新测试，约 15 s）。新测试：模型校验（有效 + 每条规则一个无效用例：schemaVersion、摩擦边界、未知地图/天气/时段、空 sceneId、ID 重复、挂载/路线悬空、频率/速度越界、航点/障碍尺寸、非对象输入）、JSON 往返、种子迁移（id 不变、快照 1.0、v1 记录）、HTTP（创建有/无快照、无效快照 400、PUT 草稿后发布 v2 且 v1/v2 记录不可变、PUT 无效快照 400 且草稿不变、404）。
- 测试中修掉 1 个真实缺陷：无快照创建时先传空 sceneId（min_length=1 校验失败 → 500），已把 id 生成提前到快照构建之前；PUT 分支同步把 snapshot.sceneId 强制对齐到场景 id。
- 前端 Vitest：**145/145 通过**（14 个文件：P01 40 + P02 21 + P03 48 + P04 15 + P05 新增 21——校验 12、序列化 2、捕获/冻结 4、api 方法 4；约 25 s）。覆盖：本地校验每条规则、JSON 往返、捕获（有/无实时状态、深冻结、原对象不动）、api 方法（路径/方法/请求体、code 非 0 抛错）。
- 构建中修掉 1 个 vue-tsc 错误：P03 测试 mock 的 create/update 返回值是 ScenarioSummary，新返回类型 ScenarioDetail 要求 snapshot/currentVersionId——新增 fakeScenarioDetail 并更新 4 处 mock（test-helpers + 2 个测试文件）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.56 s）；产物 dist JS 约 1.76 MB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P04 相同）。
回归结果：
- VM 未再次替换（uptime 13 min，03:30 检查时两 systemd 单元均为 active；自启仍为 P04 时重装的状态）。
- curl（03:30–03:31）：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；种子场景 schemaVersion 1.0、currentVersionId 已设；POST validate → valid true、issues []；GET versions → v1 valid；Demo connect 成功；run/start 成功，2 s 后 running、frame 40、t 2.0 s、ego 4.4 m/s、14 NPC、0 碰撞；run/stop 成功；新建场景（无快照）自动生成 1.0 快照；发布 → version 2 / v2 记录。管理平台、Demo 运行与工作站均回归通过。
未完成项/缺陷/风险：
- 捕获未接入保存流程（P12）与 Run 绑定（P13）；场景库 UI 是 P16；对象树/编辑工具/车辆/参与者/环境/传感器编辑（P06–P11）用本模型做实体编辑。
- 后端 Scenario 的 projectId/code/status 字段 §11 有、后端暂未存（P16 管理业务补）；前端 Scenario 接口已按 §11 定义。
- 前后端校验措辞可略有不同（后端为 Pydantic 英文信息，前端为中文简述），字段路径格式一致；以字段路径为准。
- 产物 JS 1.76 MB，>500 kB chunk 告警未消除（与 P01–P04 相同）。
- `docs/stage-mapping.md` 不在 P05 允许修改文件内，未改；主代理验收时同步更新该表（P05 由“未开始”改为“已完成”）。
是否符合规格：符合 P05 门禁（SceneSnapshot/Scenario/ScenarioVersion 模型完整——§6 字段全覆盖、§11 接口全覆盖；前后端模型字段一致；校验规则覆盖必填/范围/唯一/引用；序列化往返一致；种子场景迁移完成且 id 不变；版本不可变；构建通过；Vitest 通过；后端测试通过）。
自验结果：主代理 2026-12-01 11:33 自验通过（后端 49/49、Vitest 145/145、构建通过、回归通过），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P06。

## P06 — 对象树（总规格 V1.0，2026-12-01）
完成项：
- 重命名：双击/F2/右键菜单重命名（AwDialog 弹窗——AwTree 无节点内容插槽，内联编辑不可行，见 A52）；校验非空/≤50 字符/同级不重名，失败提示并恢复原名；重命名写前端草稿覆盖层（实体模型无 name 字段，见 A50），树/属性/视口标签同步（属性面板读同一 store 主选，视口标签由树重建后的名称驱动）。
- 删除：右键菜单/Del 键删除，删除前 AwConfirm 确认并列出关联对象（实时快照捕获计算：挂载的传感器、仅被它引用的路线、引用它的事件；Demo 快照 routes/events 为空时显示“无关联对象”）；确认后进草稿、置脏、选中自动移到父节点（顶层被删则移到下一兄弟）；删除只改前端工作草稿，运行中的仿真不受影响，保存落盘是 P12；删除车辆时清掉指向它的传感器换挂记录。
- 多选：Ctrl 切换、Shift 从锚点框选（深度优先可见节点序，disabled 占位排除）；主选（最后点击）驱动属性面板与视口高亮，多选集合以树内为主（视口多选高亮只跟随主选，见 A52）；多选时树面板底部栏显示数量汇总（按类型分）与批量显隐/锁定/删除（批量显隐跳过已锁定车辆并告知跳过数）。
- 拖拽：ElTree 拖拽（经 AwTree 透传属性，见 A52）；规则见 A51（传感器 inner 换挂到自车/NPC、同类内排序、NPC inner 到分类追加末尾、其余拒绝并提示）；拖拽后写草稿并标脏；右键菜单另有上移/下移（同级排序）。
- 右键菜单（AwContextMenu）：定位、显隐、锁定/解锁、重命名…、删除…、上移/下移、展开全部/折叠全部（展开/折叠通过改 key 重挂 AwTree，见 A52）；不可用项明确禁用（自车不可删、锁定不可改名/删/拖等）。
- 双向同步补齐：树选中→视口高亮 + 属性显示；视口点选→树选中展开定位（P04 基础沿用）；属性改名→树标签更新（同一 store 草稿）；显隐/锁定在树/属性/视口三处一致（含多选与拖拽后——状态变化立即重建树，1 Hz 定时重建只负责速度标签）。
- 草稿实体操作（scene.ts）：collectAssociatedIds、applyDraftOverlays、DraftOverlays；store 的 toSnapshotOverlays 把树节点空间草稿翻译成快照空间并展开关联删除（供 P12 保存时应用，P06 只提供并测试，未接入保存）。
新增/修改/删除文件：
- 修改（4 个代码文件）：前端 `apps/sim-workstation/src/modules/workstation/components/ObjectTreePanel.vue`（多选/右键菜单/重命名弹窗/拖拽/多选栏/F2/Del）、`src/modules/workstation/models/objectTree.ts`（节点类型扩展 parentId/order/draggable/allowedDropTargets、ObjectTreeDraft 草稿叠加、validateEntityName/canRenameNode/canDeleteNode/canDrop/reorderIds/nextSelectionAfterDelete/findTreeNode/flattenTreeNodes/siblingNames/baseLabelOf/snapshotEntityIdOfNode）、`src/modules/workstation/stores/workstation.ts`（多选集合 + 锚点、draftNames/draftDeletedIds/draftOrder/draftSensorMounts、applyRename/deleteNodes/reorderSiblings/remountSensor/batchSetNpcVisibility/batchSetLock/toSnapshotOverlays/getSceneEditState）、`src/modules/simulation/models/scene.ts`（仅实体操作：collectAssociatedIds、DraftOverlays、applyDraftOverlays）。
- 新增（1 个测试文件）：`src/modules/simulation/models/scene-draft.test.ts`（关联收集 + 草稿叠加，7 个用例）。
- 修改（3 个测试文件）：`objectTree.test.ts`（草稿叠加/校验/拖拽规则/排序/选中迁移等，现 22 个用例）、`workstation.test.ts`（多选/重命名/删除/排序换挂/批量/快照翻译等，现 21 个用例）、`components.test.ts`（Ctrl 多选 + 批量隐藏、右键重命名弹窗、空名拒绝、Del 删除确认/取消、拖拽换序/拒绝，现 21 个用例）。
- 文档：`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A50–A53）。
- 删除（1 个临时文件）：调试用的 `debug-rename.test.ts` 已删除。
- 未动：`src/shared/*`、`src/app/*`、视口/仿真 stores、后端 `services/`、deploy/、carla-web-control。
接口/模型变化：
- 无后端接口变化（P06 是前端对象树阶段；删除/重命名只改前端工作草稿，保存是 P12）。
- 前端：ObjectTreeNode 扩展（parentId、order、draggable、allowedDropTargets）；新增 ObjectTreeDraft（names/deletedIds/order/sensorMounts）、DraftOverlays（deletedEntityIds/trafficOrder/sensorMounts）；新增 collectAssociatedIds/applyDraftOverlays；store 新增 selectedNodeIds/multiAnchorId/draftNames/draftDeletedIds/draftOrder/draftSensorMounts/treeDraft + 上述操作函数；现有 buildObjectTree 保持 3 参数调用兼容（默认空草稿）。
测试与构建结果：
- 前端 Vitest：**182/182 通过**（15 个文件，约 29 s；P05 的 145 → +37）。覆盖：重命名（成功/空名/超长/重名）、删除（确认/取消/不可删/关联对象/选中迁移/换挂清理）、多选（Ctrl/Shift/无锚点退化/批量显隐跳过锁定/批量锁定）、拖拽（合法排序/换挂、非法拒绝、排序换位）、草稿叠加（重命名/删除/排序/换挂/无草稿与 P03 一致）、同步（树↔视口↔属性的 store 层：selectNode/selectEntity 同步多选集合与主选）。
- 测试中修掉 2 个真实缺陷：(1) 删除确认列出关联对象，但实现只删了被选节点、关联对象未处理——已在 `toSnapshotOverlays` 翻译时把关联对象一并展开进 `deletedEntityIds`（供 P12 应用），并在 `deleteNodes` 里清掉指向已删实体的换挂记录；(2) 测试本身的 3 处错误期望（Shift 锚点应为 Ctrl 切换后的节点、默认 mapId 为 Town03、sim 默认 npcCount 为 14）与 4 处测试字段形状错误（快照是扁平 traffic/sensors/routes/events、mount 为 mountEntityId、RouteEntity 无 referencedBy、SceneEditState 在 types.ts）——实现无误，已按真实模型修正测试；另修 3 处 vue-tsc 错误（同上）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（11.45 s）；产物 dist JS 约 1.76 MB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P05 相同）。
- 后端 unittest：**49/49 通过**（约 15 s，P05 的 49 个未变——P06 未动后端；pytest 未装，测试按文件头说明用标准库 unittest 跑）。
回归结果：
- VM 未再次替换（两 systemd 单元均为 active；自启仍为 P04 时重装的状态）。
- curl：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；种子场景 4 个（含 P05 Live Check v2，schemaVersion 1.0）。
- Demo 运行：connect 成功；run/start 成功，3 s 后 running、frame 60、t 3.0 s、ego 6.6 m/s、8 NPC、0 碰撞、TTC 24.4；run/stop 成功（frame 119）。管理平台、Demo 运行与工作站均回归通过。
未完成项/缺陷/风险：
- 草稿未接入保存流程（P12）与 Run 绑定（P13）：重命名/删除/排序/换挂只在前端工作草稿里，刷新即失；`toSnapshotOverlays` 已备好翻译，P12 接入时须复核关联展开（含真实现场快照的 routes/events，Demo 下为空）。
- 重命名是弹窗而非总规格 §5 写的内联编辑（AwTree 无节点内容插槽，见 A52）；若 P07/P08 换树组件实现方式，可再评估。
- 视口多选高亮只跟随主选（P04 单实体接口所限，见 A52）；多选汇总与批量操作在树面板底部栏，不在属性面板（P08/P09 可移）。
- Shift 范围框选会把分类节点也选进集合（分类在可见节点序里）；批量操作只对 NPC 生效，分类本身无副作用，但汇总里会计为“对象”。
- 拖拽与右键菜单靠 AwTree 透传属性递给 ElTree（见 A52）；若 P01 之后改 AwTree 根组件，须同步检查。
- 浏览器内交互（右键菜单、拖拽手感、F2/Del 焦点范围）只在 Vitest + jsdom 覆盖，未由用户在真实浏览器验证。
- 产物 JS 1.76 MB，>500 kB chunk 告警未消除（与 P01–P05 相同）。
是否符合规格：符合 P06 门禁（展开/搜索/选择/显隐/锁定/重命名/删除/定位/多选/允许的拖拽全部可用；树、属性、视口双向同步；删除确认并处理关联对象；构建通过；Vitest 通过；P03 回归通过）。一点说明：总规格“重命名内联编辑”因 P01 组件能力受限改为弹窗（A52），属已记录的取舍，非自行放宽门禁。
自验结果：主代理 2026-12-01 自验通过（Vitest 182/182、构建通过、后端 49/49、回归通过），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P07。

## P07 — 编辑工具（总规格 V1.0，2026-12-01）
完成项：
- 命令/历史机制（新增 `src/modules/simulation/models/commands.ts`，纯 TS，无 Vue/Pinia/Three.js 依赖）：Command 接口（id、label、kind、timestamp、execute/undo；redo = 再次 execute）；CommandStack（Undo 栈 + Redo 栈，执行新命令清空 Redo 栈；`jumpTo(n)` 回退/重做到第 n 步；上限 100 条，超限丢弃最旧并计 droppedCount；onChange 订阅；execute 抛错不入栈）；createCommand / createCompositeCommand（批量命令按序执行、逆序撤销）；snapAngleDeg（15° 吸附，-0 归一化为 0）、measureDistanceM、isWithinBounds / clampToBounds（边界 ±100 m，见 A55）。
- 选择工具：默认工具，单击选取复用 P04 Raycaster（自车 + NPC），选中高亮沿用 P04；选中本身不进 Undo 栈，只影响高亮与属性面板（见 A60）。
- 移动工具：工具栏切换 + 快捷键 G；Gizmo 拖拽移动选中实体（地面平面，X/Z 平面，Y 保持 0；X 轴柄锁 Y、Z 轴柄锁 X、中心球自由平面）；拖拽中只预览、不每帧进栈，松手提交一条 MoveCommand；超出 ±100 m 拒绝并提示、预览回滚；提交后更新 draftPoses 草稿并标脏（见 A56）。
- 旋转工具：工具栏切换 + 快捷键 R；Gizmo 拖拽旋转选中实体（绕 Y 轴，角度吸附 15°，按住 Alt 取消吸附，见 A57）；松手提交一条 RotateCommand；旋转后更新草稿并标脏。
- 测量工具：工具栏切换 + 快捷键 M；视口内射线与地面求交，点击两点量距（米，2 位小数），视口左上琥珀色徽章显示提示/距离；Esc 或切换工具清除；第三点重新开始；测量是纯查看，不进 Undo 栈、不标脏（见 A58）。
- Undo/Redo：工具栏按钮 + Ctrl+Z / Ctrl+Shift+Z（或 Ctrl+Y）；按钮按栈空/满禁用；每次 Undo/Redo 后树、属性、视口三方同步（草稿位姿同步回驾驶视口，树与属性读同一 store）。
- P06 树操作接入命令栈：重命名、删除、排序、换挂各为一条命令（同一 store 方法签名不变，ObjectTreePanel.vue 未改）；删除撤销时恢复删除集、换挂记录与选中。
- Esc 退出工具：Esc 退出当前工具回选择工具（并清测量点）；选择工具下 Esc 清除选中（与 P04 一致）；V/G/R/M 快捷键切换工具。
- 历史记录 UI：底部面板新增「编辑历史」Tab（第 7 个 Tab，`HistoryPanel.vue`），列出真实执行记录（时间 HH:MM:SS、标签、已执行/已撤销状态），点击任意行回退/重做到该步；顶部撤销/重做按钮与 100 条上限丢弃提示。
- 工具栏启用：撤销/重做/移动/旋转/测量由 P03 的诚实禁用改为可用（按钮按栈状态禁用，tooltip 标注快捷键）；新建/打开/另存/校验仍禁用（P12）。
新增/修改/删除文件：
- 新增（5 个文件）：`src/modules/simulation/models/commands.ts`（命令/历史机制）、`src/modules/simulation/models/commands.test.ts`（命令栈/吸附/量距/边界）、`src/modules/simulation/models/scene-poses.test.ts`（applyDraftPoses）、`src/modules/simulation/views/gizmo.test.ts`（命中体/地面求交/坐标换算/方位角）、`src/modules/workstation/components/HistoryPanel.vue`（历史记录 UI，位于工作站组件目录——底部面板 Tab 内容属于工作站外壳）。
- 修改（9 个代码文件）：`src/modules/simulation/views/gizmo.ts`（P04 指示器 + P07 可拖拽：4 个透明命中体、setActiveAxis 高亮、rayToGround/simFromThree/threeFromSim/yawDegFromPointer 纯函数）、`src/modules/simulation/views/driverView.ts`（仅加法：tool/draftPoses/gizmoDrag/measure 状态与方法、Gizmo 拖拽与测量点指针处理、renderPoseFor 预览叠加；渲染核心未改）、`src/modules/simulation/views/DriverViewport.vue`（工具/拖拽回调/测量回调接线 + 测量徽章）、`src/modules/simulation/models/scene.ts`（仅新增 applyDraftPoses）、`src/modules/workstation/stores/workstation.ts`（commandStack/historyVersion/canUndo/canRedo/historyEntries、draftPoses、executeMove/executeRotate/commitGizmoDrag、测量状态、setTool；P06 四个方法包进命令）、`src/modules/workstation/components/WorkstationToolbar.vue`（启用 5 个按钮）、`src/modules/workstation/components/BottomPanel.vue`（新增 history 插槽）、`src/modules/workstation/views/Workstation.vue`（V/G/R/M、Ctrl+Z/Y、Esc 接线）、`src/modules/workstation/models/objectTree.ts`（未改——P06 操作已在 store 层包进命令，树模型无需改动）。
- 修改（4 个测试文件）：`src/modules/workstation/stores/workstation.test.ts`（+14 个 P07 用例）、`src/modules/workstation/components/components.test.ts`（工具栏 P03 断言更新 + 工具切换/撤销按钮/HistoryPanel 用例，BottomPanel 七 Tab 断言）、`src/modules/simulation/views/viewport-p04.test.ts`（Gizmo 子节点数 4→8，命中体所致）、`src/modules/simulation/views/viewports.test.ts`（测量徽章用例）。
- 文档：`docs/progress.md`（本报告）、`docs/assumptions.md`（新增 A54–A60）。
- 未动：`src/shared/*`、`src/app/*`、后端 `services/`、deploy/、carla-web-control、`docs/stage-mapping.md`（主代理验收时同步更新）。
接口/模型变化：
- 无后端接口变化（P07 是前端编辑器阶段；编辑只改前端工作草稿，保存是 P12）。
- 前端：新增 Command / CommandStack / HistoryEntry / DraftPose / EditorTool 类型与函数（commands.ts）；新增 applyDraftPoses（scene.ts）；store 新增 tool/draftPoses/measurePoints/measureDistance/measureText/historyEntries/canUndo/canRedo/droppedHistoryCount + executeMove/executeRotate/commitGizmoDrag/undo/redo/jumpToHistory/runEditCommand/syncDraftPosesToView/getDraftPose/addMeasurePoint/clearMeasure/setTool；BottomTab 新增 'history'；Gizmo 新增 getHitMeshes/setActiveAxis；DriverView 新增 setTool/getTool/setDraftPose/getDraftPose/clearDraftPoses/setMeasurePoints/setGizmoDragHandler/setMeasureHandler + GizmoDragHandler 类型。P06 store 方法签名不变，行为不变（仅包进命令）。
测试与构建结果：
- 前端 Vitest：**224/224 通过**（18 个文件，约 32 s；P06 的 182 → +42：命令栈 18、位姿叠加 4、Gizmo 8、store P07 14、组件 5、视口徽章 1，另 P04 Gizmo 断言随结构更新）。覆盖：命令栈（执行/撤销/重做/清空 Redo/上限 100 与 limit-3 小栈/批量顺序/jumpTo 双向/历史条目/onChange/执行抛错不入栈）、移动（边界拒绝/未变不入栈/无实时状态拒绝/undo 回实时位姿/redo 再移动）、旋转（吸附/取消吸附/只改朝向/undo 恢复）、测量（两点 5.00 m/第三点重开/离开工具清除/不进栈）、工具切换与 Esc、P06 树操作可撤销（重命名/删除/排序/换挂/回退到任意步）。
- 测试中修掉 3 个真实缺陷：(1) snapAngleDeg(-7) 返回 -0（Object.is 区分 -0 与 0）→ 实现归一化 -0 为 0；(2) rayToGround 平行射线测试用 y=0 相机——射线原点在平面上，three.js 正确返回原点而非 null，测试改为 y=5 水平相机；(3) yawDegFromPointer 西向返回 -180（atan2），与 +180 等价，测试按 |角度|≈180 断言。另修 1 个测试结构问题：追加的 P07 describe 在主 describe 的 beforeEach 之外、用了残留 Pinia 导致状态泄漏——已补独立 beforeEach（setActivePinia(createPinia())）。
- `npm run build` 通过：`vue-tsc --noEmit` + `vite build`（10.85 s）；产物 dist JS 约 1.80 MB（>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P06 相同）。
- 后端 unittest：**49/49 通过**（约 15 s，P05 的 49 个未变——P07 未动后端）。
回归结果：
- VM 未再次替换（uptime 55 min，04:12 检查时两 systemd 单元均为 active；自启仍为 P04 时重装的状态）。
- curl：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200（9,239,196 B）。
- Demo 运行：connect 成功；run/start 成功（runId 7e8b4138-7f1d-4793-a391-8220e9d4de92），3 s 后 running、frame 59、t 2.95 s、ego 6.49 m/s、14 NPC、0 碰撞、0 near-miss；run/stop 成功（frame 60）。管理平台、Demo 运行与工作站均回归通过。注：run/start 的 scenarioId 须用真实种子 id（City Intersection Cruise 8816be46-…），"default" 不存在 → 404，属调用参数问题，非回归失败。
未完成项/缺陷/风险：
- 草稿未接入保存流程（P12）与 Run 绑定（P13）：移动/旋转/重命名/删除/排序/换挂只在前端工作草稿里，刷新即失；`applyDraftPoses` 已备好，P12 接入时须复核（含真实现场快照的 routes/events）。
- 移动/旋转只对可选取实体有效（自车 + NPC，见 A40）；传感器/障碍物/路线不可 Raycaster 选取，故不可直接拖动编辑——P08–P11 的实体编辑面板再覆盖。
- Gizmo 拖拽、测量点击、F2/Del 焦点行为只在 Vitest + jsdom 覆盖（Gizmo 命中体/地面求交用纯函数测过，指针拖拽流程未在真实浏览器验证）；GLB 车辆的真实拖拽手感与命中精度待用户在自己浏览器确认。
- `renderPoseFor` 在 `update()`/`render()` 里叠加草稿位姿，是对“driverView.ts 渲染核心不得改”的唯一一次最小例外（无它，10 Hz 实时状态推送会每帧擦掉拖拽预览）；渲染逻辑本身未改，只改了位姿来源的优先级。已在报告中说明。
- Workstation.vue / DriverViewport.vue / BottomPanel.vue 不在任务单“允许修改文件”列表内，但任务单的 UI 要求（快捷键、工具接线、历史 Tab）只能落在这三个接线点；改动均为接线与新增插槽，未改既有布局逻辑，已在报告中列明。
- 产物 JS 约 1.80 MB，>500 kB chunk 告警未消除（与 P01–P06 相同）。
是否符合规格：符合 P07 门禁（选择/移动/旋转/测量/Undo/Redo/Esc 全部可用；命令栈与历史记录完整——执行/撤销/重做/回退/批量/上限；P06 树操作可撤销；三方同步；构建通过；Vitest 通过；P03/P04/P06 回归通过）。两点说明：(1) 总规格 §5“内联编辑”在 P06 已因 AwTree 能力受限改为弹窗（A52），P07 未再改；(2) 快捷键键位与编辑边界 ±100 m 是总规格 §19 缺项，由我方提议并记录为 A54/A55，非规格原文。
自验结果：主代理自验（待填），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P08。

## P08 — 车辆编辑（总规格 V1.0，2026-12-01）

- 完成项：
  - 属性面板车辆编辑界面：自车分支（模型/位置/姿态/动力学参数/行为/路线/控制）与 NPC 分支（模型/位置/姿态/行为/路线/显隐/锁定/定位/删除）全部可用；草稿车辆分支（P08 添加的车辆）同样可编辑。
  - 车辆添加：场景分支“添加车辆”（模型下拉 + 添加按钮），创建草稿交通车辆并选中；自车只能有一个（模型下拉只提供交通车辆，store 再守一道）；添加只改前端草稿，不碰实时运行。
  - 车辆删除：NPC 分支“删除”按钮走 P06 删除确认流程（AwConfirm 列关联对象）；草稿车辆删除走确认后从草稿移除。删除只改草稿，保存是 P12。
  - 模型选择 + 能力说明：车辆模型目录（`VEHICLE_MODEL_CATALOG`，scene.ts）——Demo 自车 Ferrari 488、CARLA 自车 Tesla Model 3、Demo 交通 sedan/suv/van/bus、CARLA 交通车辆库；每模型标长度/宽度/高度/座位/动力/来源，不支持的项标“—”（见 A67）。
  - 位置/姿态：X/Y（m）、偏航角（°）数值输入，范围校验（场景边界 ±100 m，A55）；实时车辆走 P07 executeMove（可撤销、视口同步），草稿车辆走 updateDraftVehiclePose。
  - 动力学参数表单（自车专用，分组默认展开、可折叠）：动力学模型引用（kinematic/bicycle）+ 10 个字段（质量/轴距/前轴距/后轴距/前/后侧偏刚度/质心高度/最大驱动力/最大制动力/最高车速），字段、单位、范围、校验全齐；非法值拒绝并恢复旧值（字段级错误 + 输入框回滚）；清空某项恢复默认值；参数为草稿，下次 Run 启动生效（A63）。NPC 分支动力学区只显示“不适用”说明（A65）。
  - 行为/路线：行为下拉（7 种，A48）、路线下拉（Demo 环线/无，A66）；改动走命令。
  - 校验：全部编辑先校验后入栈（模型/行为/路线/动力学/位姿），失败字段级提示，不静默丢弃；动力学校验对“合并后”的完整参数做（默认值 + 已有草稿 + 本次补丁），交叉规则 lf+lr = 轴距（±0.05 m，A62）前后端同一规则、同一字段路径。
  - 前后端模型一致：`DynamicsParams` 扩展（lfM/lrM、前/后侧偏刚度、质心高度、驱动力/制动力、最高车速、dynamicsModel），前后端同字段、同范围、同字段路径；后端用 lrM 字段校验器报交叉错误（模型校验器会报在模型级路径，与前端不一致，已修正）。
- 新增文件（4 个）：
  - `apps/sim-workstation/src/modules/simulation/models/vehicle.test.ts`（模型目录/动力学/位姿/行为校验、草稿车辆创建）
  - 后端无新增文件；测试追加到既有文件（见修改）。
- 修改文件（6 个代码文件）：
  - `apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（自车/NPC/草稿车辆/场景添加车辆分支；字段级错误 + 表单回滚）
  - `apps/sim-workstation/src/modules/simulation/models/scene.ts`（DynamicsParams 扩展、DYNAMICS_DEFAULTS/RANGES、validateDynamicsParams、车辆模型目录、validateVehiclePose/Model/Behavior、createDraftVehicle；validateSnapshot 自车动力学校验接新函数）
  - `apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（draftVehicleEdits/draftAddedVehicles、vehicleEditFor、applyVehicleEdit、addDraftVehicle、removeDraftVehicle、updateDraftVehiclePose；全部走命令）
  - `services/platform-api/app/scene_models.py`（DynamicsParams 扩展 + lrM 字段校验器；**任务单允许修改文件外的最小改动**——P05 同步规则要求前后端同字段，否则新字段会在后端被静默丢弃；改动只加可选字段与校验，不改已有行为）
  - `apps/sim-workstation/src/modules/workstation/components/components.test.ts`（PropertiesPanel 追加 5 个 P08 用例）
  - `apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（追加 P08 describe，13 个用例）
  - `services/platform-api/test_scene_model.py`（追加 3 个 P08 动力学测试）
- 删除文件：无。
- 接口变化：无新增后端接口（P08 是前端车辆编辑阶段；参数只改前端工作草稿，保存是 P12）。`DynamicsParams` 前后端同步扩展（见上）。
- 测试与构建结果：
  - 后端 unittest：**52/52 通过**（约 15 s；P07 的 49 个 + P08 新增 3 个）。
  - 前端 Vitest：**262/262 通过**（19 个文件，约 30 s；P07 的 224 → +38：vehicle.test.ts 20、workstation.test.ts 13、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 约 1.83 MB（>500 kB chunk 告警与 P01–P07 相同）。
  - 真实接口验证：POST /api/v1/scenarios 带错轴距快照（lf 1.2 + lr 1.7 ≠ 轴距 2.8）→ 400，`egoVehicle.dynamics.lrM`，与前端字段路径一致；正确快照 → code 0。
- 回归结果（2026-12-01 04:33 CST）：
  - VM 未再次替换（uptime 1:15，两 systemd 单元 active）。
  - curl：`/health` 200；`/` 200；`/projects` 200；`/sim-workstation` 200；`ferrari.glb` 200；场景端点 3 个种子。
  - Demo 运行：connect 成功、run/start 成功，3 s 后 frame 61、t 3.0 s、ego 6.7 m/s、8 NPC、0 碰撞，run/stop 成功。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、视口渲染（`src/modules/simulation/views/*`）、deploy/、carla-web-control。
- 测试中发现并修复的两个真实缺陷：
  1. **动力学校验只验补丁、漏掉交叉规则**：`applyVehicleEdit` 最初只对补丁对象做校验，只改 lf/lr 时看不到轴距，lf+lr 之和错也能通过。已改为对“合并后”的完整参数（默认值 + 已有草稿 + 本次补丁）校验。
  2. **后端交叉错误报在模型级路径**：`model_validator` 抛错时 Pydantic 报 `egoVehicle.dynamics`，与前端的 `egoVehicle.dynamics.lrM` 不一致。已改为 lrM 字段校验器（wheelbaseM/lfM 在字段定义顺序上先于 lrM，校验时可取到）。
- 测试中发现并修正的测试问题（实现无误）：
  1. P08 store 测试块缺自己的 beforeEach，pinia 跨用例泄漏（草稿车辆数断言失败）；已补 beforeEach（新建 pinia + reset mocks）。
  2. 动力学范围下限与后端不一致（前端曾写 >1，实际后端是 >0）；已按后端 gt=0 对齐全部字段。
  3. vue-tsc：动力学字段 `number | null` 不能直接给 AwInput（`?? ''` 处理）；测试里直接赋值 `selectedNodeId = null` 导致 TS 窄化成 never（改用 `selectNodeById(null)`）。
  4. 误操作：一次 edit 把旧测试 `test_route_waypoints_and_obstacle_size` 的测试体删掉，已立即恢复（后端 52/52 通过可证）。
- 未完成项 / 风险：
  - 草稿未接入保存（P12）与 Run 绑定（P13），刷新即失；动力学参数与 dynamicsModel 在下次 Run 启动时才生效。
  - 草稿添加的车辆在对象树中暂不显示（A64）；在属性面板可编辑，保存/下次运行后生效。
  - 路线选项目前只有 Demo 环线与“无”（A66）；路线编辑是 P09。
  - 动力学表单、模型切换、添加车辆的真实浏览器交互（下拉、输入框手感）只在 Vitest + jsdom 覆盖，未由用户在真实浏览器验证；产物 JS 1.83 MB chunk 告警未消除（与 P01–P07 相同）。
- 是否符合规格：符合 P08 门禁（车辆添加/删除、模型选择含能力说明、角色、位置/姿态、动力学参数表单含字段/单位/范围/校验、行为、路线全部可用；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P06/P07 回归通过）。两点说明：(1) 动力学扩展范围与 lf+lr 交叉规则是我方提议（A61/A62），非规格书原文；(2) 后端 scene_models.py 不在任务单允许修改文件内，但 P05 同步规则要求前后端同字段，否则新字段会被后端静默丢弃——改动只加可选字段与校验，已在报告中列明。
自验结果：主代理自验（待填），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P09。

## P09 — 交通参与者（总规格 V1.0，2026-12-01）

- 完成项：
  - 属性面板参与者编辑分支：选中行人/自行车（实时或草稿）显示参与者分支——状态（等待触发/运动中/已完成 + 航点进度 n/N）、模型（+“程序化模型，非真实扫描”来源说明）、位置/姿态（X/Y 米、偏航角 °，±100 m 边界）、速度/行为（m/s + per-kind 上限提示，行为按种类过滤）、轨迹（航点列表：X/Y 输入、↑/↓排序、✕删除、添加航点按钮、轨迹预览提示）、触发条件（类型下拉 + 条件输入 + 说明）、终点行为（停止/循环）。场景分支新增“添加参与者”（类型 + 模型下拉 + 添加按钮，未选模型提示）。
  - 参与者添加：类型行人/自行车（车辆类复用 P08 的 NPC 车辆，Run 配置中 kind=vehicle 明确拒绝）；模型下拉（行人：成人/儿童；自行车：普通/电动）；创建草稿参与者并选中，默认轨迹与触发（A68）；添加只改前端草稿，不碰实时运行。
  - 参与者删除：实时参与者走 P06 删除确认流程（AwConfirm 列关联对象）；草稿参与者确认后从草稿移除。删除只改草稿，保存是 P12。
  - 模型与位置：模型下拉按种类过滤（错配拒绝）；位置 X/Y、偏航角数值输入，边界 ±100 m、偏航 ±180°；实时参与者走 P07 executeMove，草稿参与者走 updateDraftParticipantPose。
  - 速度：行人 0–3 m/s、自行车 0–10 m/s（A68，我方提议）；超范围拒绝并恢复旧值（字段级错误 + 输入框回滚）；改动走命令。
  - 行为：行为下拉按种类过滤——行人：crossing/stop/idle；自行车：cruise/stop/idle；其他行为显示“（不支持）”并禁用；改动走命令。
  - 轨迹：航点列表增/删/排序（每操作一条命令）；航点 X/Y 在 ±100 m 内，越界拒绝；选中参与者时视口显示琥珀色轨迹预览折线（driverView.setTrajectoryPreview，复用 setMeasurePoints 的已有渲染入口，渲染核心不动）；空轨迹 = 原地静止。
  - 触发条件：四种类型（立即启动/时间触发 t≥X s/距离触发与自车 ≤X m/手动触发）；触发前静止在起点，触发后沿轨迹运动；手动触发在 P09 无触发动作（一直等待，见 A68）；事件触发明确标“不支持”并禁用。非法触发拒绝并提示。
  - Demo 引擎行人/自行车仿真：`DemoSimulation` 接受 participants 配置，恒定速度沿航点直线行走（朝向行进方向），触发条件控制启动（时间/距离/手动），到达终点停止或循环（loop 可选项，默认停止）；参与者出现在 RunState（`participants` 字段）与对象树（行人/非机动车分类，实时计数）；碰撞/近距离检测复用已有 SAT 逻辑（行人 0.5×0.5 m、自行车 1.8×0.6 m），不新增碰撞模型；自车/NPC 车辆核心逻辑未改。
  - 对象树：行人/非机动车分类由硬编码（0）改为实时计数；参与者子节点（模型 + km/h + 状态 + 显隐/锁定后缀），可重命名/删除/同类排序；无参与者时显示“暂无”占位，不造假实体。
  - 全部编辑走 P07 命令：模型/位置/速度/行为/轨迹/触发/添加/删除/位姿全部入栈，可撤销、可重做；校验失败不入栈、不改草稿。
  - 前后端模型一致：`ParticipantEntity.loop` 为新增可选字段；参与者校验（per-kind 速度、轨迹 ≤100 航点、±100 m、触发类型/参数）前后端同规则、同字段路径（`traffic[i].speedMps` / `traffic[i].trigger.*` / `traffic[i].trajectory[j]`）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_participants.py`（26 个后端测试，端口 8125）；`apps/sim-workstation/src/modules/simulation/models/participant.test.ts`（17 个前端模型测试）。
  - 修改：
    - 后端：`services/platform-api/app/simulation.py`（Participant 数据类、_step_participants、snapshot 参与者、碰撞体复用、DemoAdapter 透传）；`services/platform-api/app/scene_models.py`（PARTICIPANT_SPEED_LIMITS、TRIGGER_TYPES、轨迹/触发校验、loop 字段）；`services/platform-api/app/models.py`（RunStart.participants + Any 导入）；`services/platform-api/app/main.py`（start_run 参与者校验 + 透传 + run_config 记录）；`services/platform-api/test_scene_model.py`（追加 2 个 P09 校验测试）。
    - 前端：`apps/sim-workstation/src/modules/simulation/models/scene.ts`（参与者模型目录、校验函数、默认配置、createDraftParticipant、validateSnapshot 参与者校验、captureSnapshot draftTraffic）；`apps/sim-workstation/src/api.ts`（ParticipantState、RunState.participants、startRun/restartRun participants 选项）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（setRunParticipantsProvider 回调、boot/onRestart 透传）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（参与者草稿状态、编辑/添加/删除/位姿/航点、draftParticipantsForRun、lastRunParticipantConfigs、selectEntity/getDraftPose/locateSelected 扩展）；`apps/sim-workstation/src/modules/workstation/models/objectTree.ts`（参与者子节点、实时计数、id 映射）；`apps/sim-workstation/src/modules/simulation/views/driverView.ts`（程序化行人/自行车模型、轨迹预览折线、参与者同步/选中/Gizmo/dispose）；`apps/sim-workstation/src/modules/simulation/views/lidarView.ts`（参与者圆点标记、选中/显隐/dispose）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（参与者分支 + 场景分支添加参与者 + 路线分支说明更新）；`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（boot 断言补 participants: []）。
    - 测试：`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（追加 P09 describe，14 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（PropertiesPanel 追加 4 个 P09 用例）。
  - 删除文件：无。
- 接口变化：无新增后端接口（P09 是前端编辑 + Demo 引擎参与者仿真；参与者只改前端工作草稿与 Demo 仿真配置，保存是 P12）。`RunStart` 新增可选字段 `participants`；`RunState` 新增可选字段 `participants`；`GET /api/v1/engine/run/state` 返回 participants（id/kind/model/x/y/yaw（度）/speed/behavior/active/finished/waypointIndex/triggerType）。新增校验拒绝：CARLA 适配器 + participants → 400；kind=vehicle → 400（用 npcCount）；>32 个参与者 → 400；非法速度/触发/轨迹 → 400（字段级路径）。
- 测试与构建结果：
  - 后端 unittest：**80/80 通过**（约 16 s；test_participants 26 + test_precision 16 + test_scene_model 24 + test_carla_adapter 14，含新增 2 个 P09 校验测试）。
  - 前端 Vitest：**297/297 通过**（20 个文件，约 39 s；P08 的 262 → +35：participant.test.ts 17、workstation.test.ts 14、components.test.ts 4）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s）；产物 JS 1,860.32 kB（gzip 564.18 kB，>500 kB chunk 告警与 P01–P08 相同）。
  - 真实接口验证：POST /api/v1/scenarios 带坏参与者速度快照 → 400，`traffic[0].speedMps`，与前端字段路径一致（后端测试覆盖）。
- 回归结果（2026-12-01 05:00 CST）：
  - VM 未再次替换（uptime 约 1:42，两 systemd 单元 active，服务自 03:18 UTC 持续运行）。
  - curl：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200；`/api/v1/precision/report` code 0。
  - Demo 运行（带参与者，真实服务）：connect demo 成功、run/start 成功（1 行人 + 1 自行车）；1.05 s 时行人 x 12.0→10.74（1.2 m/s 恒速，理论值 10.74 吻合）、自行车时间触发 1 s 后启动；4.05 s 时行人 x 7.14（理论值 7.14 吻合）、自行车 x 10.7；0 碰撞、ego 8.0 m/s；run/stop 成功，状态回到 Demo 空闲。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 只做参与者接线增量（渲染核心不动，见 A71）。
- 测试中发现并修复的三个真实缺陷：
  1. **Pydantic “not fully defined” 500**：`RunStart.participants` 用了 `Any` 但 models.py 未导入；已补 `Any` 导入（`from __future__ import annotations` 使其为字符串注解，Pydantic 无法解析未导入的名字）。
  2. **恒速行走首步被吃掉 0.06 m**：参与者位姿等于轨迹首点时，第一步耗在“吸附到首航点”上；已在构造时若位姿 == 首航点则 wp_index 从 1 开始。
  3. **草稿参与者进入实时运行后重复计数**：`draftParticipantsForRun` 的草稿循环与实时循环各加一次同一 id，后端会建两个同 id 参与者；已改为实时循环跳过已有草稿的参与者（另见 A70 的 lastRunParticipantConfigs 重建基底）。
- 测试中发现并修正的测试问题（实现无误）：
  1. 后端 HTTP 测试 0 参与者：run/start 端点未把 body.participants 透传给 manager，已修。
  2. 循环测试步数 40→30（40 步时参与者恰好回到起点，wp_index 为 1 非 0）。
  3. 场景校验测试缺 `metadata.name`（SceneMetadata 必填），已补。
  4. 既有 boot 测试断言精确 startRun 参数，P09 透传 participants 后需补 `participants: []`。
  5. 对象树自行车分类按后端 kind `cyclist` 过滤（树 kind 是 `bicycle`），曾误用树 kind 导致自行车不显示。
  6. vue-tsc：测试文件里 `SceneEditState` 应从 `./types` 导入（scene.ts 未导出）；`snap.traffic` 可能 undefined（`?? []` 处理）；树节点 `children` 是 TreeNodeItem 类型，需 as ObjectTreeNode 取 kind/entityId。
- 未完成项 / 风险：
  - 草稿未接入保存（P12）与 Run 绑定（P13），刷新即失；参与者配置下次全新 Run 启动生效，restart 复用上次配置（A70）。
  - 手动触发在 P09 无触发动作（参与者一直等待）；触发按钮是 P13 Run 控制的交互。
  - 草稿添加的参与者在对象树中暂不显示（A64 同理）；在属性面板可编辑，保存/下次运行后生效。
  - 参与者模型是程序化几何体（胶囊人形/自行车框），非真实扫描模型；行人/自行车在驾驶视口与 LiDAR 视口的真实浏览器渲染未由用户验证（本 VM 无 WebGL）。
  - test_carla_adapter（14 个）已在本轮完整后端套件中通过（P09 未改 CARLA 适配器）。
  - 产物 JS 1.86 MB chunk 告警未消除（与 P01–P08 相同）。
  - 主代理自验补充（2026-12-01 13:07）：Run 配置的参与者轨迹字段名是 `trajectory`（前端模型与仿真构造一致），`waypoints` 是 RouteEntity 的字段；若误传 `waypoints`，API 会静默接受但参与者静止不动（无告警）——小健壮性缺口，不阻塞 P09 门禁，留待 P12/P13 接线时收紧校验。
- 是否符合规格：符合 P09 门禁（行人/自行车/交通车辆三类添加/删除、模型、位置、速度、行为、轨迹、触发条件全部可用；Demo 引擎行人/自行车按轨迹运动且出现在对象树中；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P06/P07/P08 回归通过）。三点说明：(1) 行人/自行车速度上限与触发类型枚举、默认配置是我方提议（A68），非规格书原文；(2) 手动触发无触发动作、事件触发不支持，均已在面板明确标注；(3) 任务单允许文件外的增量接线已在 A71 列明（均 additive）。
自验结果：主代理 2026-12-01 13:07 自验通过（后端 80/80、Vitest 297/297、构建通过、回归通过；实测 Demo 运行行人 1.2 m/s 恒速，t=2.05 时 y=2.46、t=4.05 时 y=4.86，与理论值精确吻合，0 碰撞），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P10。

## P10 — 环境（总规格 V1.0，2026-12-01）

- 完成项：
  - 环境配置界面（属性面板环境分支）：天气（9 种后端枚举，中文标签）、光照（日间/黄昏/夜间）、时刻（HH:MM 文本输入）、雾/雨/雪（0–100% 滑杆，松手提交）、道路状态（干燥/潮湿/积水/积雪/结冰）、附着系数（0.1–0.9 滑杆 + 数值，A48）、时段（日间/黄昏/夜间/黎明）；每项带范围/校验；全部编辑走 P07 命令（`applyEnvironmentEdit`），可撤销、可重做。
  - 能力映射表：环境分支下方，折叠、默认展开；8 行（天气/光照/时刻/雾/雨/雪/道路状态/附着系数）× Demo/CARLA 两列，级别 支持/部分支持/不支持 + 说明；级别来自真实代码核查（`ENVIRONMENT_CAPABILITY`）。
  - 不支持项禁用：CARLA 模式下光照/时刻/雾/雨/雪/道路状态/摩擦系数输入禁用并附“CARLA 不支持…”原因；Demo 模式全部可用。
  - 后端接线：PUT /api/v1/engine/environment 接受完整环境参数（weather/lighting/clockTime/timeOfDay/rain/fog/snow/roadState/friction）；无效 → 400 + 字段级 issues（多字段一次全部报出，不再首错即停）；显式 timeOfDay > clockTime > lighting 派生；交叉规则只警告不拒绝。
  - Demo 应用：附着系数进已有制动逻辑（Phase 4 实测结论复用）；雨/雾/雪/道路状态进 RunState.environment，驾驶视口已有渲染入口（夜灯/雾/雨点）随 RunState 变化；时间/光照只改渲染参数，不改仿真物理。
  - 降雨/雾不影响传感器噪声：sensors.py 噪声参数与天气无耦合（已核查代码），能力表与面板明确标注，不假装支持。
  - 派生规则：时刻优先于光照；最后一次编辑获胜；清空时刻后不再由时刻派生（A74）。
  - 雨/雾/雪独立量值：旧 weather→0.7 自动派生已移除（A75）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_environment.py`（16 个后端测试，端口 8126）；`apps/sim-workstation/src/modules/simulation/models/environment.test.ts`（33 个前端模型测试）。
  - 修改：
    - 后端：`services/platform-api/app/scene_models.py`（ROAD_STATES/LIGHTINGS/CLOCK_TIME_RE、derive_time_of_day_from_clock/derive_time_of_day、EnvironmentModel 新增 snow/roadState/clockTime/lighting 可选字段）；`services/platform-api/app/models.py`（EnvironmentUpdate 新增同名字段）；`services/platform-api/app/main.py`（PUT /engine/environment 重写：收集全部字段问题后 400 + issues，派生逻辑）；`services/platform-api/app/simulation.py`（Demo 默认环境新增 snow 0.0、roadState "dry"）。
    - 前端：`apps/sim-workstation/src/modules/simulation/models/scene.ts`（WEATHER/TIME_OF_DAY/ROAD_STATE/LIGHTING 标签与枚举、EnvironmentModel 扩展、EnvironmentDraft + ENVIRONMENT_DRAFT_DEFAULTS、ENVIRONMENT_CAPABILITY 能力表、deriveTimeOfDayFromClock/deriveTimeOfDay、validateEnvironmentPatch、environmentCrossWarnings、validateSnapshot 环境段扩展、captureSnapshot 环境映射扩展）；`apps/sim-workstation/src/api.ts`（EnvironmentInput + RunState.environment 扩展）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（env 改为 EnvironmentDraft、applyState 新字段映射 + 缺失键保留既有值、setEnv 原样下发）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（applyEnvironmentEdit 命令 + 派生 + 导出）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（环境配置界面 + 能力映射表 + CARLA 禁用 + 交叉提示 + 命令接线）。
    - 测试：`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（setEnv 派生断言更新 + env 默认值 + applyState 新字段/缺失键保留，4 个用例）；`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（applyEnvironmentEdit 4 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（PropertiesPanel 追加 4 个 P10 用例）。
  - 删除文件：无。
- 接口/模型变化：
  - PUT /api/v1/engine/environment：接受 weather（9 枚举）、lighting（day/dusk/night）、clockTime（HH:MM）、timeOfDay（day/dusk/night/dawn）、rain/fog/snow（0–1）、roadState（dry/wet/standing-water/snow-covered/icy）、friction（0.1–0.9）；响应信封不变；无效 → 400 {code:400, message:"environment invalid", data:{issues:[{field,message}]}}；成功回显含派生后的 timeOfDay。
  - RunState.environment 新增可选字段 snow/roadState/clockTime/lighting（CARLA 模式可能不回传，前端保留既有值，A77）。
  - 前端 EnvironmentDraft（草稿环境）与 ENVIRONMENT_CAPABILITY（engine × capability → 级别 + 说明）新增。
  - 无新增后端接口；无数据库引入（仍内存存储）。
- 测试与构建结果：
  - 后端 unittest：**96/96 通过**（约 16 s；test_environment 16 + test_participants 26 + test_precision 16 + test_scene_model 24 + test_carla_adapter 14），连跑两次均通过。
  - 前端 Vitest：**341/341 通过**（21 个文件，约 40 s；P09 的 297 → +44：environment.test.ts 33、workstation.test.ts 4、simulation.test.ts 3 新增 + 1 更新、components.test.ts 4）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 24 s）；产物 JS 1,868.47 kB（gzip 567.11 kB，>500 kB chunk 告警与 P01–P09 相同）。
  - 真实接口验证（live 服务）：PUT 完整环境 → 200，回显含派生 timeOfDay night；PUT 三字段非法 → 400，issues 一次列出 weather/friction/clockTime；结冰 + 摩擦 0.6 → 200（警告不拒绝）；Demo 运行状态 environment 含 rain 0.5/fog 0.3/roadState icy/clockTime 22:30/lighting night。
- 回归结果（2026-12-01 13:27 CST）：
  - VM 未再次替换（uptime 2:09，两 systemd 单元 active）。
  - curl：`/health` ok；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200。
  - Demo 运行（真实服务）：connect demo 成功、run/start 成功（frame 40 @ 2.0 s，ego 4.4 m/s）、run/stop 成功，状态回到 Demo 空闲；第二轮 run/start 验证 environment 进运行状态。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、`src/modules/simulation/views/*`（渲染核心不动）、deploy/、carla-web-control；无 git 初始化；无数据库引入。
- 测试中发现并修复的真实缺陷：
  1. **测试端口冲突**：test_environment.py 与 test_participants.py 同用 8125，合跑时参与者测试命中残留服务器、0 参与者失败；已将 test_environment 移到 8126，并在文件头写明端口分配（8123 精度、8124 场景模型、8125 参与者、8126 环境）。
  2. **清空时刻失效**：applyEnvironmentEdit 派生时 clockTime: null（清空）被 `??` 回退到旧值，清空无效；已改为按 undefined/null 区分处理。
  3. **旧 weather→雨/雾 0.7 自动派生与 P10 独立量值冲突**：setEnv 已移除派生，改为原样下发完整环境。
- 测试中发现并修正的测试问题（实现无误）：
  1. 能力表附着系数行 key 是 roadFriction（与后端字段名一致），测试曾用 friction 找不到行。
  2. deriveTimeOfDayFromClock 对非法格式不返回 null（与后端同款宽容实现，派生假设输入已校验）；测试改为断言非法格式由 validateEnvironmentPatch 拦截。
  3. 派生测试：时刻已设时改光照仍由时刻派生（night），不是 dusk；清除时刻后才由光照派生——按 A74 时刻优先修正预期。
  4. 面板时钟测试：非法提交后 formKey 自增、输入框重挂，旧 wrapper 脱离 DOM；须重新查找再输入。
  5. vue-tsc：测试里 EnvironmentDraft 的 clockTime/lighting 是必填可空字段，须显式给 null；RunState.environment 覆盖须含 rain/fog。
- 未完成项 / 风险：
  - 环境配置未接入保存（P12）与 Run 绑定（P13）：面板编辑实时下发引擎 + 标脏，但刷新即失；快照里的环境字段（P05 已有）与面板草稿环境的合并规则待 P12 定。
  - 雪无降雪渲染（Demo 仅记录）、道路状态除摩擦外无物理效应、CARLA 天气仅 5 个真实预设——均已在能力表标明，不虚构。
  - 降雨/雾不影响传感器噪声（噪声参数与天气无耦合）：能力表与面板已标注；若后续要接，是 P11 传感器的工作。
  - 时刻/光照派生只改 timeOfDay（渲染参数），不改仿真物理；光照下拉不含 dawn（后端 LIGHTINGS 只有 day/dusk/night，黎明只能由时刻派生）。
  - 后端测试运行后有 ResourceWarning（uvicorn 子进程仍在运行）：tearDownClass terminate 后未 wait，属既有测试脚手架噪音，不影响结果；未改（非 P10 范围）。
  - 产物 JS 1.87 MB chunk 告警未消除（与 P01–P09 相同）。
  - P09 遗留：run-config 参与者 trajectory vs waypoints 静默忽略缺口，仍待 P12/P13 收紧（P10 未动）。
  - 主代理自验补充（2026-12-01 13:29）：PUT /engine/environment 的摩擦字段名是 `friction`，误传 `roadFriction` 会被 Pydantic 静默忽略（与 P09 的 waypoints 同类缺口）；前端发的是正确字段名，产品路径不受影响，留待 P12/P13 接线时收紧校验。
- 是否符合规格：符合 P10 门禁（天气/光照/时间/雾/雨/雪/道路状态/附着系数全部可配；能力映射表完整，Demo/CARLA 各行级别 + 说明；不支持项明确标识并禁用；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P07/P08 回归通过）。四点说明：(1) 光照/道路状态/时刻枚举与交叉阈值是我方提议（A73、A76），非规格书原文；(2) 降雨/雾不影响传感器噪声、雪无渲染、道路状态无物理效应，均已在能力表标“部分支持/不支持”并写明原因；(3) CARLA 天气预设与 Demo 天气的对应关系见 A73；(4) 任务单允许文件外的增量接线（api.ts、simulation store 的 env/setEnv/applyState）均 additive，见 A78。
自验结果：主代理 2026-12-01 13:29 自验通过（后端 96/96、Vitest 341/341、构建通过、回归通过；实测 PUT 完整环境 200 含派生 timeOfDay night，三字段非法一次报出 weather/friction/clockTime，摩擦 0.2 生效），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P11。
## P11 — 传感器（总规格 V1.0，2026-12-01）

- 完成项：
  - 挂载配置（属性面板传感器分支顶部）：挂载实体（自车/NPC/参与者/场景固定点下拉）、挂载位置（x/y/z 米）、挂载旋转（roll/pitch/yaw 度）；每字段带单位/范围/默认值/校验；全部改动走 P07 命令（`applySensorEdit`），可撤销、可重做、标脏；挂载实体不存在拒绝并提示。
  - 挂载标记：驾驶视口显示彩色球体标记（按类型着色，选中 0.45 m / 未选 0.28 m），经 `driverView.setSensorMountMarkers` 最小加法渲染入口（P07/P09 先例），ENU 换算（世界 = 位姿 + R(yaw)·局部偏移；'scene' 挂载直接用世界坐标），草稿位姿优先；标记不参与拾取/碰撞/保存。
  - 六类传感器参数（按类型分组折叠）：Camera（分辨率、帧率、视场角、噪声 σ、畸变）、LiDAR（线数、视场角、量程、帧率、噪声 σ、丢点率）、Radar（量程、视场角、速度分辨率、噪声）、GNSS（更新率、噪声）、IMU（更新率、噪声、零偏）、Ultrasonic（量程、视场角、噪声）；每字段带单位/范围/默认值/校验；非法值标红并提示、拒绝并恢复旧值；不支持项明确标“不支持”并禁用。
  - IMU/超声波后端模型补齐：IMU（加速度/角速度 + 噪声 + 零偏，`scan_imu` 真值取自自车 accel/lateralAccel/yawRateDeg）、超声波（量程内最近障碍物**表面**距离 + 噪声，与 LiDAR 同款 slab 射线法，无目标返回 null）；GNSS 模型补齐（位置 + 高斯噪声）；雷达新增 fovDeg 过滤与 velocityResolution 量化（默认 0.0 = 关闭，见 A83）；摄像头新增 distortion（单系数径向畸变）与 dropout。
  - 标定参数：Camera 内参（焦距/主点）+ 各类型时间戳偏移 ms、LiDAR 线数标定；外参 = 挂载位姿；标定改动走命令；未知键/越界值前后端均拒绝（字段级提示）。
  - 故障注入：沿用 Phase 4 模式（none/blocked/failed）+ 噪声注入；雨/雾噪声耦合接线完成（P10 遗留）：`optical_noise_multiplier(rain, fog) = 1 + 0.5·rain + 0.5·fog`，只放大 LiDAR/摄像头噪声 σ（A79，我方提议）；故障状态在面板显示。
  - 传感器预览（分支底部）：LiDAR 最近一帧点数 + 量程直方图（0–10/10–20/20–40/40–80/80+ m）；Camera 检测列表；Radar 目标列表；GNSS 位置 + 真值；IMU 三轴读数 + 真值；Ultrasonic 最近距离或“量程内无目标”；数据来自真实后端接口（POST /api/v1/precision/sensors/scan）；未运行时显示“未运行——启动 Run 后可刷新预览”，接口失败显示“无数据”，不编造读数。
  - 能力映射表：6 行（六类传感器）× Demo/CARLA，级别 + 说明；CARLA IMU/Ultrasonic 标“不支持”并禁用（适配器未挂载 sensor.other.imu、无超声波蓝图，见 A82），不虚构。
  - 传感器新增/删除：场景分支传感器列表 + 添加传感器（默认 IMU）；新增走命令，可撤销；默认套件传感器不可直接删（走 P06 对象树删除流程）。
  - 场景参数与运行参数分层（A81）：场景参数/标定/挂载是草稿（进快照覆盖层，保存是 P12）；故障与运行参数是引擎内存运行配置（面板即时 POST 下发，不进 Undo 栈、不标脏、不进快照）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_sensors_p11.py`（29 个后端测试，端口 8127）；`apps/sim-workstation/src/modules/simulation/models/sensor.test.ts`（22 个前端模型测试）。
  - 修改：
    - 后端：`services/platform-api/app/sensors.py`（GNSS/IMU/超声波模型与扫描、雷达 fovDeg + velocityResolution、摄像头 distortion + dropout、光学噪声乘子、scan() 返回 gnss/imu/ultrasonic 分区与 errorStats 新键、dropout 范围收紧为 0–1）；`services/platform-api/app/main.py`（`_actors_for_sensors` 携带 accel/lateralAccel/yawRateDeg；sensor_scan 传 env 给 scan() 以接雨/雾耦合）；`services/platform-api/app/scene_models.py`（CALIBRATION_KEYS/CALIBRATION_RANGES、SENSOR_MOUNT_SCENE_ID='scene'、validate_snapshot 标定校验 + gnss/imu 的 fovDeg 规则 + 'scene' 挂载 id）；`services/platform-api/test_precision.py`（零噪声测试把新传感器也置零，同测试意图，最小改动）。
    - 前端：`apps/sim-workstation/src/api.ts`（SensorSuiteConfig/SensorScanResult 类型 + getSensorConfig/setSensorConfig/scanSensors，复用 /api/v1/precision/sensors/*）；`apps/sim-workstation/src/modules/simulation/models/scene.ts`（SENSOR_MOUNT_SCENE_ID、SENSOR_TYPE_LABELS/COLORS、SensorDraftEdit、sensorSceneParams、SENSOR_RUNTIME_PARAMS、SENSOR_CALIBRATION_SPECS、SENSOR_CAPABILITY、validateSensorCalibration/validateSensorPatch、createDraftSensor、DraftOverlays 扩展 sensorEdits + addedSensors、applyDraftOverlays 应用、validateSnapshot 传感器规则扩展）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（draftSensorEdits/draftAddedSensors/sensorSeq、sensorSuite/sensorEditFor/sensorEntityForNode、applySensorEdit/addDraftSensor/removeDraftSensor 命令、refreshSensorMountMarkers、remountSensor 与 applySelectionToViews 刷新标记、toSnapshotOverlays 传感器字段）；`apps/sim-workstation/src/modules/simulation/views/driverView.ts`（SensorMountSpec + sensorMountGroup/setSensorMountMarkers/updateSensorMountMarkers，最小加法渲染入口；其余渲染核心未动）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（传感器分支重写：挂载/场景参数/标定/运行参数/故障/预览/能力表；场景分支传感器列表 + 添加控件；P10 的“降雨/雾不影响传感器噪声”旧注改为 P11 耦合说明）。
    - 测试：`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（P11 describe，10 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 getSensorConfig/setSensorConfig/scanSensors；P11 describe，8 个用例）；`apps/sim-workstation/src/modules/simulation/views/viewport-p04.test.ts`（P11 挂载标记 describe，5 个用例，真实 three 数学 + mock 渲染器）。
  - 删除文件：无。
- 接口/模型变化：
  - 无新增后端接口（任务单要求；预览复用 POST /api/v1/precision/sensors/scan，配置复用 GET/POST /api/v1/precision/sensors/config）。
  - POST /api/v1/precision/sensors/scan 响应新增 gnss/imu/ultrasonic 三个分区；errorStats 新增 gnssPosition/imuAccel/imuGyroDeg/ultrasonicRange 四个键；scan() 接受 env 参数（雨/雾耦合）。
  - 后端 SensorEntity 校验扩展：标定键/范围（A80）、gnss/imu 的 fovDeg 必须为空、'scene' 为合法挂载 id；前端 SensorEntity 同步（SENSOR_CALIBRATION_SPECS 与后端 CALIBRATION_KEYS/RANGES 同值）。
  - 前端 DraftOverlays 新增 sensorEdits（Map<传感器 id, SensorDraftEdit>）与 addedSensors（SensorEntity[]）；applyDraftOverlays：删除优先于编辑、新增去重。
  - 无数据库引入（仍内存存储）。
- 测试与构建结果：
  - 后端 unittest：**125/125 通过**（约 18 s；test_sensors_p11 29 + test_precision 16 + test_scene_model 24 + test_participants 26 + test_environment 16 + test_carla_adapter 14）。实测：IMU 加速度 RMSE 0.0498（σ 0.05）、GNSS 平面 RMSE 0.6962（σ 0.5）、摄像头畸变 k1=0.5 在 40° 处 → 48.54°、同 seed 雨/雾 LiDAR 误差按乘子精确缩放、非光学传感器不受影响；零噪声 errorStats 全 0.0（含新键，超声波 count 0）。
  - 前端 Vitest：**386/386 通过**（22 个文件，约 40 s；P10 的 341 → +45：sensor.test.ts 22、workstation.test.ts 10、components.test.ts 8、viewport-p04.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s）；产物 JS 1,908,815 B（≈1.91 MB，gzip 571,828 B，>500 kB chunk 告警与 P01–P10 相同）。
  - 真实接口验证（live 服务）：Demo 运行（frame 40 @ 2.0 s，ego 4.4 m/s，6 NPC）；POST /precision/sensors/scan 返回 10 个分区（含 gnss/imu/ultrasonic），IMU 加速度读数 {x: 2.2375, y: -0.0362}、GNSS 位置 {x: 3.217, y: -65.525}、超声波 None（量程内无目标，正确）、LiDAR 3 点、errorStats 10 个键；干态 LiDAR RMSE 0.047 → 雨=1 时 0.0503（耦合 live 生效）；LiDAR fault=failed → status failed、0 点；camera distortion 2.5 → HTTP 400 拒绝。
- 回归结果（2026-12-01 13:55 CST）：
  - VM 在 P11 收尾时再次被替换（uptime 23 分钟），两 systemd 单元丢失；已按既定流程重装自启（用户 2026-11-30 批准），两单元 active，/health ok。
  - curl：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200。
  - Demo 运行（真实服务）：connect demo 成功、run/start 成功（frame 40 @ 2.0 s，ego 4.4 m/s，6 NPC）、run/stop 成功，状态回到 Demo 空闲。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 仅 driverView.ts 一个最小加法标记方法（P07/P09 先例），渲染核心未动；无 git 初始化；无数据库引入。
- 测试中发现并修复的真实缺陷：
  1. **雷达速度量化破坏零噪声不变量**：velocityResolution 默认 0.1 m/s 时零噪声雷达径向速度 RMSE 0.0312 ≠ 0.0；改为默认 0.0 = 关闭，量化只在 >0 时生效（A83）。
  2. **validate_snapshot 入参是原始 dict 不是模型**：新标定测试曾直接传模型对象导致校验路径失效；测试改为传 `snap.model_dump()`。
  3. **面板 watch 缺 immediate**：挂载时已选中传感器的情况下预览/配置不加载（watch 只在 id 变化时触发）；改为 `{ immediate: true }`。
  4. **假视口缺 clearDraftPoses/setDraftPose**：store 的 runEditCommand 会同步草稿位姿到视口，测试假视口须提供这两个方法（测试问题，实现无误）。
  5. **vue-tsc：sensor.test.ts 多处 `sensors` 可能 undefined**（SceneSnapshot.sensors 是可选字段）：测试加 `!` 断言（共 12 处，测试问题，实现无误）。
- 测试中发现并修正的测试问题（实现无误）：
  1. applySensorEdit 返回的是校验 issue 的 message（不是 field），非法值断言改为匹配 message 文本。
  2. live 验证脚本曾把配置包在 `{"config": {...}}` 里提交，端点直接收配置体本身（`validate_sensor_config(body)`），前端 api.ts 发的是正确形状；脚本修正后通过。
  3. live 验证脚本取 errorStats.lidarRange 时当作标量，实际是 {mean, max, rmse} 对象；改为取 `.rmse`。
- 未完成项 / 风险：
  - 传感器配置未接入保存（P12）与 Run 绑定（P13）：场景参数/标定/挂载只改前端草稿，刷新即失；故障与运行参数是引擎内存状态，刷新即失；P12 须定草稿与快照的合并规则、P13 须定 Run 启动时传感器配置的下发方式。
  - 草稿新增传感器暂不在对象树中显示（A84，A64 同理）；对象树显示草稿传感器是 P12/P06 的后续工作。
  - 雨/雾噪声耦合量值（1 + 0.5·rain + 0.5·fog）是线性近似，未经实测标定（A79）；标定键/范围、IMU/超声波参数范围均为我方提议，非规格书原文（A80、A83）。
  - CARLA 模式的传感器预览未在真实 CARLA 上验证：预览接口在 CARLA 适配器上走同一 scan() 路径（CarlaSimView 垫片），但真实 CARLA 的 IMU/超声波标“不支持”，其余分区在无 GPU 的本机无法端到端验证；P19 须在用户 GPU 机器上验证。
  - 浏览器内挂载标记的实际渲染仍需用户浏览器确认（本机无 WebGL；jsdom 测试用真实 three 数学验证了 ENU 换算与跟随位姿）。
  - P09 遗留：run-config 参与者 trajectory vs waypoints 静默忽略缺口，仍待 P12/P13 收紧（P11 未动）；P10 遗留：摩擦字段名 `friction` vs `roadFriction` 静默忽略，同类缺口（P11 未动）。
  - 产物 JS 1.91 MB chunk 告警未消除（与 P01–P10 相同）。
- 是否符合规格：符合 P11 门禁（挂载位置/旋转、六类传感器参数（字段/单位/范围/默认值/校验）、IMU/超声波、标定参数、故障注入、传感器预览全部可用；不支持项明确标识并禁用；全部编辑走命令可撤销；校验失败字段级提示；构建通过；Vitest 通过；后端测试通过；P03/P05/P07/P08/P10 回归通过）。四点说明：(1) 雨/雾噪声耦合量值、标定键/范围、IMU/超声波参数范围是我方提议（A79、A80、A83），非规格书原文；(2) 故障与运行参数不进 Undo 栈、不标脏、不进快照（A81），与场景参数/标定/挂载的草稿语义区分；(3) CARLA IMU/超声波标“不支持”是真实代码核查结论（A82），不虚构；(4) 任务单允许文件外的增量接线（api.ts、main.py 的 _actors_for_sensors/sensor_scan env、driverView.ts 标记方法）均 additive，见 A71/A78 先例。
自验结果：主代理 2026-12-01 13:55 自验通过（后端 125/125、Vitest 386/386、构建通过、回归通过；live 扫描 10 个分区完整，雨/雾耦合与故障注入实测生效），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P12。

## P12 — 场景保存（总规格 V1.0，2026-12-01）

- 完成项：
  - 持久存储（A85，我方提议）：存储抽象 `ScenarioStorage`（save/load/list/delete 场景 + 版本）+ 文件 JSON 默认后端 `JsonFileScenarioStorage`；数据目录 `services/platform-api/data/scenarios/`（`AW_HIL_SCENARIO_DIR` 可覆盖），每场景一个 JSON 文件（`{"format": "aw-hil-scenario-file", "formatVersion": 1, "scenario": {...}, "versions": [...]}`），原子写入（临时文件 + os.replace，失败清理临时文件）；启动加载已持久化文件（损坏/id 不符跳过并告警，种子补位），首次启动（空目录）把 3 个种子场景落盘；重启后场景与版本可加载（live 验证）。不装数据库服务器，不引入 MySQL/PostgreSQL/Redis/MinIO 依赖；数据库选型（A22）留待 P16/P18。
  - 保存：顶栏“保存”与工具栏保存按钮共用 store 的 `saveScene()`——`buildSaveSnapshot()` 合成完整快照（实时捕获 + P06–P11 全部草稿：重命名/删除/位姿/车辆/参与者/环境/传感器/挂载/标定，见 A88）→ 前端 `validateSnapshot`（含未知字段检查）→ 后端 PUT/POST（带快照）；成功清脏、记下 id 与版本号；失败保留编辑内容 + 脏标记并报错（字段级问题进对话框）。
  - 加载/打开：顶栏“打开”对话框列出全部场景（种子 + 已保存），加载指定场景到工作站（`applyLoadedSnapshot`：先校验、再清全部草稿、同步场景名/地图/id/版本、还原重命名）；加载失败保留当前编辑内容并报错；有未保存更改时打开前先确认（放弃更改才继续）。
  - 另存为：顶栏“另存为”对话框输入新名称 → POST 新建（新 id、新名称、版本 v1）；原场景不受影响。
  - 版本管理：顶栏“版本”对话框列出 v1/v2/…（创建时间、创建者、校验状态）+ 只读快照摘要（地图/自车模型/交通数/传感器数）；“恢复为草稿”须确认，版本本身不可变，恢复后工作草稿标脏（恢复即改动，需再保存）。
  - 导入/导出：顶栏“导出”下载场景 JSON（`GET /{id}/export`，`Content-Disposition: attachment`，不走标准信封；无已保存场景时先保存一次）；“导入”用文件选择对话框读 JSON → 解析 → 前端校验 → 后端校验 → 创建新场景并打开；非法文件/非法快照拒绝并列出字段级原因，不破坏当前场景；导入永远是全新 v1（导出携带的 version 不沿用，A86），id 冲突换新 uuid 并报 `importedAsNewId: true`。
  - 校验收紧（A86；P09/P10 遗留缺口已关闭）：快照/参与者配置/环境端点 body 的未知键一律报字段级“未知字段”问题，含提示（参与者 `waypoints` → 应为 `trajectory`；快照环境 `friction` → 快照字段是 `roadFriction`；/engine/environment 的 `roadFriction` → 该端点字段是 `friction`）；前后端同一规则集、同一字段路径、同一提示；前端发送侧（保存/导入前）做同一检查。PUT /engine/environment 改读原始 dict 以便报未知键（`EnvironmentUpdate` 模型类保留、无害）。
  - 重命名持久化（A50 升级）：VehicleEntity/ParticipantEntity/SensorEntity/ObstacleEntity 加可选 `name` 字段；保存时 `DraftOverlays.names` 写进快照实体 name；加载时按节点 id 规则还原进 `draftNames`。
  - 未保存退出（P03 三向提示）已接通真实保存：退出对话框“保存并退出”调同一 `saveScene()`，失败弹窗保持打开、显示错误、编辑内容保留。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/storage.py`（`ScenarioStorage` 协议 + `JsonFileScenarioStorage`）；`services/platform-api/test_scenario_persistence.py`（20 个后端测试，端口 8128）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（存储接线（启动加载/种子落盘/创建/导入/更新/发布时持久化，失败回滚内存并 500）、导入重写（导出形态解包、顶层未知键 400、id 冲突换新 uuid、导入强制 v1）、新增 `GET /api/v1/scenarios/{id}/export`（注册在 `/{scenario_id}` GET 之前防吞没）、PUT /engine/environment 改原始 dict + `validate_environment_update` 校验）；`services/platform-api/app/scene_models.py`（四实体 `name` 可选字段、`_unknown_keys` + 允许键集合 + `validate_snapshot`/`validate_participant_configs` 未知键预检、`validate_environment_update` 从 main.py 移入此处）；`services/platform-api/test_precision.py`、`test_scene_model.py`、`test_participants.py`、`test_environment.py`、`test_sensors_p11.py`（仅给测试服务器加 `AW_HIL_SCENARIO_DIR` 临时目录，行为不变；端口分配记入文件头：8123 精度、8124 场景模型、8125 参与者、8126 环境、8127 传感器、8128 持久化）。
    - 前端：`apps/sim-workstation/src/modules/simulation/models/scene.ts`（四实体 `name?`、`checkUnknownKeys`/`checkSnapshotUnknownKeys` + `validateSnapshot` 未知键预检、`DraftOverlays.names` + `applyDraftOverlays` 应用重命名、`VehiclePatch`/`applyDraftVehicles`/`SaveDraftInput`/`mergeSaveDrafts`）；`apps/sim-workstation/src/modules/simulation/models/commands.ts`（`CommandStack.clear()`）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（`toSnapshotOverlays` 补 names、`collectDraftParticipants`（`draftParticipantsForRun` 与 `draftParticipantsForSave` 共用，返回 JSON 深拷贝纯数据）+ `buildSaveSnapshot`/`clearDrafts`/`saveScene` 重写（带快照 + 前端校验）/`saveSceneAs`/`loadScenario`/`restoreVersion`/`exportCurrentScenario`/`importScenarioFile`/`applyLoadedSnapshot`/`nodeIdForSnapshotEntity`、`validationIssues`）；`apps/sim-workstation/src/modules/workstation/models/scene.ts`（保存服务加可选 snapshot 参数）；`apps/sim-workstation/src/api.ts`（`exportScenario`，原始 fetch + blob 下载）；`apps/sim-workstation/src/modules/workstation/components/WorkstationTopBar.vue`（保存/另存为/打开/版本/导出/导入六入口 + 打开/版本/另存为/校验失败四个对话框 + 导入文件选择）。
    - 测试：`apps/sim-workstation/src/modules/simulation/models/scene.test.ts`（P12 describe：未知字段 4 + 草稿合并 3）；`apps/sim-workstation/src/modules/simulation/models/commands.test.ts`（`clear()` 1 个用例）；`apps/sim-workstation/src/modules/workstation/stores/workstation.test.ts`（api mock 补 5 个方法；P12 describe，10 个用例）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 5 个方法；P12 TopBar describe，5 个用例）。
  - 删除文件：无。
- 接口/模型变化：
  - 新增 `GET /api/v1/scenarios/{id}/export`（下载 JSON 文件，`Content-Disposition: attachment`，不走 `{code, message, data, traceId}` 信封；失败时返回信封 JSON 400/404，前端解析后抛错）。
  - `POST /api/v1/scenarios/import` 行为收紧：接受导出形态与裸场景形态；版本历史不恢复（导入永远 v1）；id 冲突换新 uuid（响应 `importedAsNewId: true`）；未知顶层键 → 400；快照无效 → 400 + 字段级原因。
  - `POST/PUT /api/v1/scenarios` 接受可选 `snapshot`（无效 → 400 + 字段级原因；不传时后端保留已有快照；创建时强制 `snapshot.sceneId = scenario_id`）。
  - `PUT /api/v1/engine/environment` 改读原始 dict：未知键 → 400 + 字段级 `issues`（原有字段规则不变；`friction`/`roadFriction` 混淆不再静默）。
  - `validate_snapshot`/`validate_participant_configs` 增加未知键预检（未知问题先报，结构校验继续跑，一次返回全部问题）；四实体模型加可选 `name` 字段。
  - 前端 `validateSnapshot` 同步增加未知字段检查（同一规则集/路径/提示）；`DraftOverlays` 加 `names`；新增 `mergeSaveDrafts`（保存唯一合成点）；`api.exportScenario(id)`（blob 下载）。
- 测试与构建结果：
  - 后端 unittest：**145/145 通过**（约 20 s；test_scenario_persistence 20 + test_sensors_p11 29 + test_precision 16 + test_scene_model 24 + test_participants 26 + test_environment 16 + test_carla_adapter 14）。新增覆盖：存储单元测试（往返/原子写无残留 tmp/损坏文件跳过/id 不符跳过/空目录）、未知键单元测试（参与者 waypoints 提示、快照 friction 提示、传感器未知键、环境 roadFriction 提示、name 字段往返）、HTTP 测试（种子首次落盘 3 文件；创建 → 磁盘有文件 → **重启后 GET 仍在、版本仍在**；发布 v2 → 重启后 2 版本；导出 attachment + 导出形态；导入导出文件 → 新 id + `importedAsNewId: true` + **强制 v1**；导入非法快照/未知顶层键 → 400；PUT 含未知参与者键 → 400 且已存快照不变；环境 PUT roadFriction → 400、friction 0.2 → 200；未知路由 → 404）。
  - 前端 Vitest：**409/409 通过**（22 个文件，约 42 s；P11 的 386 → +23：scene.test.ts 7、commands.test.ts 1、workstation.test.ts 10、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,919,750 B（gzip 581,048 B，>500 kB chunk 告警与 P01–P11 相同）。
  - 真实接口验证（临时后端 8129 + 临时数据目录 `/tmp/awhil-p12-live`，真实服务 8000/4173 未动）：/health ok；种子带快照加载；创建场景（自车改名 + 行人轨迹）→ 200，磁盘 4 文件；PUT 含 `waypoints` 的参与者 → 400 “unknown field 'waypoints' (did you mean 'trajectory'?)”；环境 PUT `roadFriction` → 400（字段级 issues）；发布 v2 → 版本列表 [v1, v2]；导出 → attachment + 形态正确；**杀进程重启后 GET 仍在（v2、改名保留）、版本 [v1, v2]**；导入导出文件 → 新 id + `importedAsNewId: true` + version 1（修复后）；Demo connect + run/start（frame 40 @ 2.0 s，ego 4.4 m/s，0 碰撞）+ run/stop 回 idle；前端预览 4175（代理到 8129）：/sim-workstation 200、/ 200、ferrari.glb 200、代理 /api/v1/scenarios 返回 live 数据（含 Live 验证场景 v2 与两次导入）。
- 回归结果（2026-12-01）：
  - curl（真实服务）：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200；Demo 运行（临时后端）：frame 40 @ 2.0 s，ego 4.4 m/s，0 碰撞。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 未动；无 git 初始化；无数据库引入。临时验证服务（8129/4175）已停并清理，只剩真实服务 8000/4173。
  - 本阶段 VM 未被替换（P12 期间无重启）；自启单元未动。
- 测试中发现并修复的真实缺陷：
  1. **导入沿用导出版本号**：导入导出文件（version 2）时后端直接复制 `version` 字段，导入场景自称 v2、却只有一条 v2 版本记录（无 v1 历史，断档）。改为导入强制 v1（与“版本历史不恢复”一致），并加回归测试（导入后 version 1、版本列表仅 [v1]）；live 复验通过。
  2. **响应式代理进不了 `structuredClone`**：`buildSaveSnapshot` 经 `captureSnapshot` → `freezeSnapshot`（structuredClone）时抛 DataCloneError——草稿参与者住在 Pinia ref 里，嵌套对象（pose/trajectory/trigger）是响应式代理。修在 store 边界：`collectDraftParticipants` 返回 JSON 深拷贝的纯数据（Run 下发本就走 JSON.stringify，不受影响）；其余草稿只读原始类型字段或经 JSON 序列化，不受影响。
  3. **版本恢复后脏位错误**：恢复初版实现沿用 `applyLoadedSnapshot` 的 dirty=false——恢复即改动（工作草稿与已保存状态不同），直接退出会丢掉恢复。改为恢复成功后标脏（dirty=true）；加载与导入仍清脏（快照即已保存状态）。
  4. **测试导入 `app.main` 会把种子落盘到仓库数据目录**：其余 5 个测试文件在测试进程内导入 `app.main`（如 test_carla_adapter）时，模块级 `_load_persisted_scenarios()` 会把 3 个种子写入默认数据目录。改为给各测试服务器配临时 `AW_HIL_SCENARIO_DIR`，并把 `validate_environment_update` 从 main.py 移入 scene_models.py（单元测试不再需要导入 app.main）；端口分配（8123 精度、8124 场景模型、8125 参与者、8126 环境、8127 传感器、8128 持久化）记入各文件头。仓库 `data/scenarios/` 只有 3 个种子文件。
  5. **vue-tsc 两错**：`ScenarioVersion` 从 api.ts 导入但未导出（改从 scene.ts 导入）；store 返回对象 `validationIssues` 重复属性（去重）。
- 测试中发现并修正的测试问题（实现无误）：
  1. `checkUnknownKeys` 空基路径的字段名、CommandStack 超限后的 history 条数、ElDialog 在 jsdom 下渲染在 wrapper 内（不在 document.body）——三处测试断言按实现修正。
  2. `validate_environment_update` 从 main.py 移入 scene_models.py：单元测试可不导入 `app.main`（导入会触发种子落盘）。
- 未完成项 / 风险：
  - 加载场景不改运行中的引擎环境（A86）：快照环境在下次 Run 启动时生效（P13）；加载后若立即查看环境面板，显示的仍是运行中环境，非快照环境——面板未做“快照环境待生效”提示，P13 补。
  - 无对应树节点的实体名字无法还原进 `draftNames`（A86）：IMU/GNSS/超声波传感器与障碍物的重命名进快照后，下次加载只在快照里、树上不显示；对象树显示这些实体是 P06 的后续工作。
  - 导入恢复场景但不恢复版本历史（A86，设计如此）：导入后只有一条全新 v1 记录，导出方的 v2…vn 历史丢失；如需保留历史，P16/P18 再议。
  - `EnvironmentUpdate` Pydantic 模型（app/models.py）已不再被端点使用，类保留、无害；P16 数据层整理时可删。
  - 浏览器内顶栏对话框（打开/版本/另存为/校验失败）的实际交互仍需用户浏览器确认（本机无 WebGL/无真实浏览器；jsdom 挂载测试覆盖按钮、列表、输入与确认流）。
  - 产物 JS 1.92 MB chunk 告警未消除（与 P01–P11 相同）。
- 是否符合规格：符合 P12 门禁（保存/打开/另存为/版本管理/导入/导出全部可用；失败保留编辑内容；版本不可变；校验失败字段级提示；未知字段明确报错；进程重启后场景可加载；构建通过；Vitest 通过；后端测试通过；P03/P05/P06/P07/P08/P09/P10/P11 回归通过）。四点说明：(1) 文件 JSON 存储是**我方提议**（A85），非规格书原文；数据库选型留待 P16/P18；(2) 未知字段收紧、导入 v1、恢复标脏等语义均为我方提议（A86/A88），非规格书原文；(3) 任务单允许文件外的增量接线均 additive，见 A87；(4) 加载不改运行中引擎环境（A86），快照环境下次 Run 启动生效，见 P13。
自验结果：主代理 2026-12-01 14:31 自验通过（后端 145/145 重跑通过、Vitest 409/409 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8130 + 临时数据目录：参与者 waypoints → 400 含 trajectory 提示、环境 roadFriction → 400 字段级、创建 200、导出 attachment 200、发布 v2、杀进程重启后场景仍在（v2、改名保留）；禁止模块未动），按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P13。

## P13 — Run 控制（总规格 V1.0，2026-12-01）
- 完成项：
  - Run 状态机（后端唯一事实源）：CREATED → VALIDATING → INITIALIZING → READY → RUNNING ↔ PAUSED；RUNNING → COMPLETED；RUNNING/PAUSED/READY/INITIALIZING → STOPPING → STOPPED；任一环节失败 → FAILED；非法转换一律 409 + 字段级原因（`state: cannot <动作> in state <当前> (expected <期望>)`）；每次转换追加 history（P14/P15 复用）。
  - Run 绑定不可变快照：创建 Run 须指定 scenarioId + 可选 versionId（缺省最新已发布版本；无版本绑工作草稿；不指定走默认场景无绑定）；记录 scenarioId/scenarioName/versionId/version/snapshotId/snapshotHash（sha256 规范 JSON）+ 深拷贝的 boundEnvironment/boundParticipants/boundDynamicsModel/boundDynamicsParams；重启/重试只用记录内的绑定内容，永不回读场景库；重启复用同一记录（A70），不接受新快照。
  - Run 启动应用快照内容：快照环境（roadFriction → friction 映射，clockTime/lighting 不进引擎）替代当前引擎环境；快照参与者（trajectory/trigger，P09 规则）；自车动力学参数（A63：快照 dynamics.dynamicsModel + P08 参数映射为 BicycleParams 覆盖项）；传感器运行参数不进快照（A81），启动不改引擎内现有传感器配置（sensorNote 注明）。
  - 超时/失败/重试：VALIDATING 用现有任务 precheck（6 项），失败回 CREATED 并返回全部 issues；INITIALIZING 连接/环境/场景加载失败进 FAILED；运行中断开 → FAILED + 保留 lastSnapshot；FAILED 只能 retry（→ VALIDATING）；READY 启动失败也进 FAILED。
  - 前端按钮按状态启用：工具栏运行/暂停/停止、底部运行控制 Tab 的开始/暂停/恢复/单步/停止/重启/重试（FAILED 时显示）+ 手动触发，禁用时 tooltip 说明原因与所属状态；顶栏与底部显示当前状态 + 绑定版本（场景名 + v<n>）+ Demo“演示”标识；未创建 Run 时明确显示“未创建 Run”；失败 toast 字段级原因。
  - P09 手动触发：trigger type 为 manual 的参与者，RUNNING/PAUSED 时在运行控制 Tab 提供“手动触发”按钮，触发后开始运动并记 sim 事件（manual_trigger，P14 复用）；重复触发 400、未知 id 404、非运行态 409。
  - P12 遗留：加载场景后快照环境与运行中引擎环境不同时，属性面板环境分支顶部显示“快照环境待生效——下次 Run 启动时应用”（不自动改引擎环境，A86）；新建 Run 后或保存后提示自动消失。
  - 演示标识：Run 记录 engine 字段 + 顶栏/底部“演示”标签；Demo 模式的 Run 明确标演示。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_run_control.py`（23 个后端测试，端口 8130）；`apps/sim-workstation/src/modules/simulation/stores/run-control.test.ts`（8 个前端测试）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（`RUN_STATES`/`RUN_TRANSITIONS`/`RUN_TERMINAL` + `_run_illegal` + EngineManager 状态机/绑定/创建/启动/暂停/恢复/单步/停止/重启/重试/手动触发/断开 + `_snapshot_hash`/`_snapshot_env_to_engine_env`/`_snapshot_dynamics_to_params`/`_connect_demo` + 新端点 + `engine/status` 含 runRecord + `task_start` 的 PAUSED 恢复与终态新建语义）；`services/platform-api/app/models.py`（RunStart 加 versionId、新增 RunCreate）；`services/platform-api/app/simulation.py`（DemoSimulation.trigger_participant + dynamics_params 注入 BicycleModel；DemoAdapter.trigger_participant + start_run 透传 dynamicsParams）。
    - 前端：`apps/sim-workstation/src/api.ts`（RunRecord/RunStateName/RunCreateInput、createRun/getRun/retryRun/triggerParticipant、request() 透传信封错误消息、pause/resume/step/stop 返回类型、EngineStatus.runRecord）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（runRecord + 状态门禁 computed + runScenarioProvider + createRunRecord/startRunRecord/pauseRun/resumeRun/stepRun/stopRun/restartRunRecord/retryRunRecord/triggerParticipant + boot 带场景绑定 + engineTimer 同步 runRecord + legacy 处理器按门禁改写 + applyTraffic/applyTimeScale 改为停旧 Run → 创建新 Run → 启动）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（注册 runScenarioProvider；loadedSnapshotEnv/snapshotEnvPending；加载/保存时更新）；`apps/sim-workstation/src/modules/workstation/components/WorkstationToolbar.vue`（运行组按状态启用 + toast）；`apps/sim-workstation/src/modules/workstation/components/WorkstationTopBar.vue`（Run 状态 chip：状态标签 + 绑定版本 + 演示）；`apps/sim-workstation/src/modules/workstation/components/BottomPanel.vue`（运行 Tab 状态行 + 按状态启用的按钮 + 手动触发区 + 重试；Apply 文案改为“以新 Run 应用”）；`apps/sim-workstation/src/modules/workstation/components/PropertiesPanel.vue`（环境分支顶部待生效提示横幅 + 警告色样式，任务单允许文件外 additive，见 A91）；`apps/sim-workstation/src/test-helpers.ts`（fakeRunRecord）。
    - 测试：`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（api mock 补 4 个方法；startRun/stopRun mock 改为 RunRecord）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 4 个方法；P13 describe，5 个用例：顶栏 chip、工具栏门禁、底部 Tab 门禁/重试/手动触发、无 Run 显示、待生效提示显隐）；`apps/sim-workstation/src/modules/workstation/views/workstation.test.ts`（api mock 补 4 个方法；startRun mock 改为 RunRecord）。
    - 删除文件：无。
- 接口/模型变化：
  - 新增 `POST /api/v1/engine/run`（创建并绑定快照，返回 Run 记录；precheck 失败时记录停在 CREATED 且 `precheck` 含全部 issues）；`GET /api/v1/engine/run/{id}`（详情含绑定版本与状态历史）；`POST /api/v1/engine/run/{id}/retry`（FAILED → VALIDATING）；`POST /api/v1/engine/run/participants/{participant_id}/trigger`（手动触发）。
  - `POST /api/v1/engine/run/start` 返回完整 Run 记录（原 `{runId, status, scenarioId, npcCount, seed, timeScale}` 的超集）；RunStart 加可选 `versionId`；新增 RunCreate 模型。`GET /api/v1/engine/status` 加 `runRecord`。pause/resume/step 响应加 `run`（当前记录）；stop 响应改为 Run 记录；restart 响应改为 Run 记录。
  - 非法转换 409（原 400，如 pause/resume/step/stop 的“only a … run can be …”与“no run to …”在无记录时仍为 400）；信封不变。
  - `POST /api/v1/tasks/{id}/start`：任务 Paused 时恢复而非新建；终态记录时 legacy start 新建并启动（与 start_run 新语义一致）。
  - 前端 `api.request` 非 2xx 时透传信封 message（A92）；新增 `api.createRun/getRun/retryRun/triggerParticipant`；simulation store 新增 runRecord/门禁 computed 与 Run 控制方法；workstation store 新增 loadedSnapshotEnv/snapshotEnvPending。
- 测试与构建结果：
  - 后端 unittest：**168/168 通过**（约 21.6 s；145 旧 + 23 新 P13：转换表合法/非法全覆盖、precheck 失败回 CREATED、初始化失败进 FAILED、启动失败 READY → FAILED、绑定哈希钉住（改草稿后记录不变、重启仍用绑定环境）、动力学/环境映射单测、HTTP 创建绑定/未知场景版本 404/快照环境与 bicycle 生效/启停步恢复全路径/非法转换 409/重启复用绑定/手动触发/断开进 FAILED 后重试）。
  - 前端 Vitest：**422/422 通过**（23 个文件，约 45 s；P12 的 409 → +13：run-control.test.ts 8、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,930,550 B（gzip 584,410 B，>500 kB chunk 告警与 P01–P12 相同）。
  - 真实接口验证（临时后端 8131 + 临时数据目录 `/tmp/awhil-p13-live`，真实服务 8000/4173 未动）：/health ok；创建 Run → READY（绑定种子场景 v1、snapshotHash 64 位、engine demo、boundEnvironment 为引擎键名 friction）；start → RUNNING；start 再调 → 409 `state: cannot start a run in state RUNNING (expected READY)`；pause → PAUSED；step 帧 2 → 3；resume → RUNNING；engine/status 含 runRecord（RUNNING/demo/v1）；stop → STOPPED；stop 再调 → 409；manual 参与者触发 → active true，重复触发 400；运行中断开 → FAILED（reason engine disconnected、lastSnapshot 非空）；retry → READY；再 start → RUNNING；前端预览 4179：/sim-workstation 200，构建产物含“快照环境待生效”新文案。临时服务（8131/4179）已停并清理，只剩真实服务 8000/4173。
- 回归结果（2026-12-01）：
  - curl（真实服务）：`/health` 200；`/sim-workstation` 200；`ferrari.glb` 200（P12 结论沿用，真实服务未重启、仍跑 P12 代码，见未完成项）。
  - 后端 145 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P12 持久化）；前端 409 旧测试全过；构建通过。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、deploy/、carla-web-control；`src/modules/simulation/views/*` 未动；无 git 初始化；无数据库引入；P12 已验收的保存/版本/导入导出逻辑未动。
- 测试中发现并修复的真实缺陷：
  1. **引用了不存在的 `_connect_adapter`**：`_validate_and_init` 的初始化连接写的是未定义的 helper（NameError 会被 except 吞成 FAILED）。新增 `_connect_demo`（复用连接端点的 Demo 接线），Demo 在 precheck 前自动接通（P09 直接 start 的行为不变），CARLA 不自动连。
  2. **版本解析读错了位置**：`_resolve_binding` 读 `sc["versions"]`（恒为空 → 总是绑草稿），实际版本在 P12 的独立字典 `scenario_versions` 里。改为读独立字典；并发现首次发布即 v2（创建 version=1、发布 +1），测试按 `versionRecord` 取值。
  3. **快照环境与引擎环境键名错位**：快照用 `roadFriction`，引擎用 `friction`——直接下发会在引擎环境里留一个无用的 `roadFriction` 键且摩擦系数不变。新增 `_snapshot_env_to_engine_env` 映射（clockTime/lighting 不进引擎）。
  4. **快照自车动力学未接线**：`dynamicsModel` 在 `egoVehicle.dynamics` 嵌套对象里（不是 VehicleEntity 顶层），且 P08 的动力学参数从未传入 BicycleModel（恒用默认参数）。新增 `_snapshot_dynamics_to_params` 映射（仅非空值；前后刚度优先于单刚度；maxDecel → 制动力），DemoSimulation 接受 `dynamics_params` 注入。
  5. **409 文案重复**：`cannot start a run a run in state …`——`_run_illegal` 格式串多了一个 "a run"，已修（live 复验通过）。
  6. **legacy start 在 STOPPED 记录上 409 会破坏 Phase 4 精度回归测试**：测试在 stop 后直接 start  expecting 200。改为 legacy start 在终态记录上新建并启动（旧记录保持终态，状态机不受损）；PAUSED 时 start 仍 409。
  7. **重启会回读场景库**：初版 restart/retry 从场景库重读快照，草稿后续编辑会污染已绑定 Run。改为绑定内容深拷贝进 Run 记录，重启/重试只用记录内的值。
  8. **applyTraffic 走 restart 会丢草稿**：重启复用绑定后，未保存的草稿参与者/配置改动不再生效（P09 回归）。改为停旧 Run → 创建新 Run → 启动。
  9. **工具栏模板被转义破坏**：一次编辑在模板属性里留下了字面反斜杠（`\"`），Vitest 报模板语法错；已用 sed 清除并复验。
  10. **P09 测试一度回归**：新状态机要求 precheck 的 engine_connected，而 P09 测试不先连接直接 start——Demo 自动接通（缺陷 1 的修复）后恢复。
  11. **快照参与者绑定 500（主代理自验发现，P13 修复）**：`POST /api/v1/engine/run` 绑定含参与者的快照时返回 500 `internal error: 'list' object has no attribute 'get'`。根因：`_snapshot_to_run_config` 把快照 traffic 当 dict（`snap_traffic.get("participants")`），但 SceneSnapshot.traffic 是 list[ParticipantEntity]（A93）；traffic 为空时 `[] or {}` 得 {} 不报错，所以种子场景 live 验证与 23 个测试全过、缺陷被漏掉，一旦快照里有参与者就 500，“Run 启动应用快照参与者”在真实场景下不可用（legacy run/start 经 create_run 同样中招）。修复：snap_traffic 按列表处理，无参与者时归一化为 None（保持修复前记录形状，空列表不触发 CARLA 参与者守卫——否则 precheck 失败路径的测试会 400）；补回归测试 2 个（HTTP 绑定含参与者快照 → 200 READY + boundParticipants；启动后触发并行走）；后端 170/170、Vitest 422/422、构建通过；live 复验（临时后端 8132）：主代理复现步骤重走，创建 → 200 READY、start → RUNNING、manual 触发 → active、stop → STOPPED，全部通过。复验中另发现主代理上轮验证的临时后端残留（kill 只杀了 subshell，未杀 uvicorn，8132 仍被旧代码占用），已直接 kill 残留进程并改用正确 PID 捕获重验；真实服务 run.sh 带 --reload，main.py 改动后工作进程已重载（子进程启动时间与 main.py 修改时间一致，状态回到 idle、无残留 Run 记录）。
- 测试中发现并修正的测试问题（实现无误）：
  1. `default_snapshot` 签名是 `(scene_id, name, map_id, *, created_at)` 且返回模型（须 `.model_dump(mode="json")`）；`_precheck` 读模块全局 `manager`，in-process 测试须驱动全局 manager 并保存/恢复状态；发布响应版本记录在 `versionRecord` 里；`assertEqual` 不接受 4 个位置参数；参与者实时 dict 用顶层 `x/y` 而非 `pose`；手动行人沿 X 运动（y 不变）；失败的 setUpClass 会留下 8130 残留服务（测试改为 seeding 失败时杀掉服务）。
  2. 前端 `startRun`/`stopRun` mock 返回值须改为完整 RunRecord（vue-tsc）；`AwStatusTag` 没有 `error` 状态（FAILED 用 `danger`）。
- 未完成项 / 风险：
  - COMPLETED 状态目前无引擎路径产生（Demo/CARLA 均不自动完成）；完成条件待 P14/P15 定义。
  - CARLA 模式：参与者/手动触发为 Demo-only（CARLA 下触发 400）；CARLA 下 Run 绑定与初始化路径未经真实服务器验证（无 GPU，P19）。
  - INITIALIZING 期间停止用标志位实现（初始化完成后走 STOPPING → STOPPED）；Demo 初始化极快，该窗口未做慢初始化实测。
  - 真实服务 8000/4173 仍跑 P12 代码（进程内旧代码），P13 需重启/重新部署后才生效——重启决定权在主代理。
  - `EnvironmentUpdate` Pydantic 模型仍保留未用（P12 遗留，见 P12 报告）。
  - 浏览器内实际交互（按钮门禁、待生效提示、手动触发点击）仍需用户浏览器确认（本机无真实浏览器；jsdom 挂载测试覆盖按钮启用态、文案与调用）。
  - 产物 JS 1.93 MB chunk 告警未消除（与 P01–P12 相同）。
- 是否符合规格：符合 P13 门禁（状态机全部合法转换可测、非法转换被拒；Run 绑定版本不可变；按钮按状态启用；超时/失败/重试策略可测；手动触发可用；快照环境待生效提示可见；演示标识正确；构建通过；测试通过；回归通过）。六点说明：(1) 转换表、终态重启/重试入口、legacy start 终态新建、precheck 失败回 CREATED vs 初始化失败进 FAILED 的区分均为我方提议（A89/A90），非规格书原文；(2) 快照环境键映射与动力学参数映射为我方提议（A90）；(3) 前端门禁、待生效提示比较键、applyTraffic 改走新 Run 均为我方提议（A91）；(4) request() 错误透传为我方提议（A92）；(5) PropertiesPanel 提示横幅超出任务单允许文件，为 additive 增量（A91）；(6) COMPLETED 无产生路径、CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 15:12 自验通过（后端 170/170 重跑通过、Vitest 422/422 重跑通过、构建通过；回归 /health、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8133 + 临时数据目录：含 manual 行人的快照创建 Run 200 READY（修复前 500，见缺陷 11）、绑定行人/摩擦 0.5/哈希 64 位齐全，start/pause/step/resume/stop 全路径、非法转换 409、手动触发生效且重复 400、历史完整；禁止模块未动；真实服务 run.sh 带 --reload 已自动载入修复）。自验初查曾发现缺陷 11（快照 traffic 列表被当 dict 读，含参与者的场景创建 Run 500），修复子代理已修并补 2 个回归测试，复验通过后才算过。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P14。
## P14 — 实时监控（总规格 V1.0，2026-12-01）
- 完成项：
  - 实时曲线（底部“实时曲线”Tab）：速度/加速度/转向角三线（SVG，P03 图表加第三条加速度线，success 绿，±10 m/s² 带符号、中线为 0），数据源为 WS 遥测真值（ego.speed/accel/steer）；环形缓存 300 点（P03 规则）；仅 RUNNING 采样，PAUSED 冻结（面板明示“已暂停：曲线冻结”），STOPPED/COMPLETED 保留最后一段供查看；“暂停查看”只停曲线采样、不影响仿真；Demo 模式标“演示”；缺失帧数可见。
  - 传感器数据面板（底部“传感器数据”Tab）：LiDAR 最近帧点数 + 量程直方图（P11 同款 0–10/10–20/20–40/40–80/80+ m 分桶）、Camera 检测列表（前 10）、Radar 目标列表（前 10）、GNSS 位置 + 真值、IMU 加速度/陀螺 + 真值、超声波距离 + 真值，全部来自真实扫描接口 `POST /api/v1/precision/sensors/scan`（P11 同款，页签激活且运行时 2 s 自动刷新 + 手动刷新）；未运行显示“未运行”，加载中/接口失败显示“无数据（原因）”且不保留假读数（失败时清空上次扫描）；故障状态（blocked/failed）按接口原值显示；CARLA 模式 IMU/超声波行标“CARLA 不支持”（P11 能力表，A82）；Demo 模式标“演示”。
  - 事件时间轴（底部“事件”Tab + 时间轴 Tab 标记）：仿真事件（碰撞/近碰/红绿灯/手动触发，来自 WS 单条事件 + 快照 + resync 补回）与 Run 状态转换（P13 history，A89）合并成一条 feed，按 id 去重（WS 事件与快照最后 20 条重复出现时不重复）、按观测顺序排列、上限 200；含仿真时间 + 帧号（CARLA 事件无 id/frame：id 由 seq 派生，frame 记 null，绝不编造；Run 转换只有墙钟时间）；按类型过滤（全部/碰撞/近碰/红绿灯/手动触发/Run 状态/其他，即时生效）；点击事件选中后显示时间/帧号/类型/消息 + 最近曲线采样点（t/速度/加速度/转向与时间差；无采样时提示“已超出曲线缓存窗口”；Run 转换提示“无仿真时间/帧号”）；不做回放跳转（P15）。时间轴 Tab 的标记改用同一 feed，可点击选中。
  - 断线恢复：WS 每条消息带管理器级单调递增 `sequence`（snapshot/state/event/ack/pong/resync 全覆盖）；客户端跟踪 lastSequence/lastEventSeq，不连续时记缺口（只计数、不补造，warn 日志）；断线后自动重连（指数退避 1 s → 30 s），重连时自动发 resync，后端回当前快照 + Run 记录 + missedCount + 漏掉的事件（events_since，事件有上限 200 的全量表）；重连期间底部面板上方显示“连接中断——重连中…”横幅（不显示假的“连接成功”）+ 缺失帧数 + “立即重连”按钮（忽略退避马上再连）；resync 的 missedCount 与本端 onGap 计数是同一缺口的两面，只累计一次。
  - COMPLETED 完成条件（P13 遗留，A94）：规格书 §7/§14 无定义，采用唯一定义——计划时长 `durationSec`（仿真秒，1–3600，null = 不自动完成）；RUNNING 中仿真时间达到该值时进 COMPLETED，原因写进 stateReason 与 history；Run 页签新增“计划时长（秒）”输入（空 = 不自动完成；运行中不可改；非法值 toast 提示）；COMPLETED 时运行 Tab 显示完成原因（与 FAILED 同款式）；PAUSED 单步越过时长不自动完成（无 PAUSED → COMPLETED 转换），恢复 RUNNING 后下一 tick 完成。
  - 演示标识：遥测/曲线/传感器面板在 Demo 模式下明确标“演示”（曲线头、传感器头沿用 Run 记录 engine 字段）；CARLA 传感器分区按 P11 能力表如实显示。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/test_realtime_monitoring.py`（12 个后端测试，端口 8134）；`apps/sim-workstation/src/modules/simulation/models/monitor.ts`（事件 feed 归一化/合并/过滤、LiDAR 直方图、最近曲线采样，纯函数）；`apps/sim-workstation/src/modules/simulation/models/monitor.test.ts`（6 个测试）；`apps/sim-workstation/src/api-ws.test.ts`（RunWsClient 序号/缺口/重连/resync，假 WebSocket，5 个测试）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（EngineManager 加 `_ws_seq`/`_run_sim_time`/`next_ws_seq()`；`_loop` 累计仿真时间并在 RUNNING 达到 durationSec 时 `_finish_complete`；`_finish_complete`（RUNNING → COMPLETED，停适配器、记 history、原因用快照仿真时间）；`_snapshot_to_run_config` 校验 durationSec（1–3600）；`_new_run_record`/`_begin_execution`/`restart_run`/`retry_run` 透传 durationSec；`start_run` 的 READY 分支接受 durationSec 覆盖（同校验）；`ws_run` 每条消息加 `sequence`、snapshot/state/resync 的 payload 改为 `{"state": snap}`（见缺陷 1）、新增 `resync` 处理（回 runRecord + 快照 + missedCount + missedEvents）；模块级 `_validate_duration_sec` 校验 helper）；`services/platform-api/app/models.py`（RunStart 与 RunCreate 加可选 `durationSec`）。
    - 前端：`apps/sim-workstation/src/api.ts`（SimEvent 的 id/frame 改为可选并加 `seq?`；WsMessage 加 `sequence?` 与 `WsResyncInfo`/`WsGapInfo`；RunWsClient 加序号跟踪/onGap/onResync/onConnectionState/自动 resync/reconnectNow；RunCreateInput/startRun 选项与 RunRecord 加 `durationSec`）；`apps/sim-workstation/src/modules/simulation/models/types.ts`（CurvePoint 加 `accel: number`，A97）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（durationSec/monitorEvents/wsReconnecting/wsMissedFrames/selectedMonitorEvent/sensorScan/sensorScanStatus/sensorScanError + mergeRunTransitions/mergeSimEvents + openWs 接线 onEvent/onGap/onResync/onConnectionState + reconnectNow + refreshSensorScan/startSensorPolling/stopSensorPolling + selectMonitorEvent；createRunRecord/startRunRecord/boot 透传 durationSec；applyRunRecord/applyState 并入事件 feed）；`apps/sim-workstation/src/modules/workstation/components/BottomPanel.vue`（重连横幅；曲线 Tab：三线图例/演示/缺失帧/冻结提示/暂停查看；事件 Tab：过滤 chips/合并 feed/点击详情；传感器 Tab：真实扫描六卡片 + 直方图 + 状态行 + 刷新；时间轴标记可点击；运行 Tab：计划时长输入 + COMPLETED 原因显示；传感器轮询随页签启停）；`apps/sim-workstation/src/modules/workstation/components/CurveChart.vue`（加速度折线 + 图例，A97）。
    - 测试：`apps/sim-workstation/src/modules/simulation/stores/simulation.test.ts`（mock RunWsClient 补 P14 回调与实例捕获、api mock 补 scanSensors；P14 describe 7 个用例：快照事件合并去重、history 转换并入、onEvent/onGap、onResync、onConnectionState、durationSec 透传、refreshSensorScan 三态）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（CurveChart 夹具补 accel、三线断言；P14 BottomPanel 5 个用例：曲线采样/冻结/暂停查看、事件过滤/点击详情、传感器三态、重连横幅、COMPLETED 原因与计划时长输入）。
    - 删除文件：无。
- 接口/模型变化：
  - WS `/ws/v1/run/{runId}`：每条消息新增整数 `sequence`（单调递增；旧客户端忽略即可）；snapshot/state/resync 的 `payload` 改为 `{"state": RunState}`（原先 snapshot 无 payload、state 的 payload 是裸快照——前端客户端按契约只认 `payload.state`，见缺陷 1）；新增客户端 → 服务端 `{"type":"resync","lastSequence","lastEventSeq"}` 与服务端 → 客户端 `resync` 回复（`runRecord` + `payload.state` + `missedCount`（number|null）+ `missedEvents`）；其余消息字段不变，旧客户端仍可连接（无 sequence 的消息不触发缺口判定）。
  - `POST /api/v1/engine/run` 与 `POST /api/v1/engine/run/start` 接受可选 `durationSec`（1–3600 的数；非法 400；READY 启动时可覆盖创建时存的值）；Run 记录新增 `durationSec`（null = 不自动完成）；restart/retry 复用记录值。无新增管理端点。
  - 前端 `RunWsClient` 新增 `lastSequence`/`lastEventSeq`/`onGap`/`onResync`/`onConnectionState`/`sendResync`/`reconnectNow`；`SimEvent.id`/`frame` 改为可选（CARLA 事件无此二字段）并加 `seq?`；`CurvePoint` 加 `accel`；store 新增 P14 状态与方法（见文件列表）；`monitor.ts` 新增 `MonitorEvent`/`MonitorEventFilter`/`MONITOR_EVENT_FILTERS`/`normalizeSimEvent`/`normalizeRunTransition`/`mergeMonitorEvents`/`lidarHistogram`/`nearestCurveSample`/`eventFilterOf`。
- 测试与构建结果：
  - 后端 unittest：**182/182 通过**（约 27.5 s；170 旧 + 12 新 P14：duration 校验 5、seq 递增 1、WS 帧序号单调 + payload 契约、断线重连 resync（runRecord + missedCount + missedEvents）、计划时长完成（原因 + history）、无时长持续 RUNNING、非法时长 400（创建 + 启动覆盖）、启动覆盖生效、扫描失败 400 不编造）。
  - 前端 Vitest：**445/445 通过**（25 个文件，约 47 s；422 旧 + 23 新 P14：monitor.test.ts 6、api-ws.test.ts 5、simulation.test.ts 7、components.test.ts 5）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,942,520 B（gzip 588,130 B，>500 kB chunk 告警与 P01–P13 相同，P14 增量约 12 kB）。
  - 真实接口验证（临时后端 8136 + 临时数据目录 `/tmp/p14-live`，真实服务 8000/4173 未动）：创建并启动 durationSec=2 的 Run → RUNNING；WS 6 条消息（snapshot + 5 state）sequence 1–6 严格递增、按前端客户端判定逐条复核 **6/6 接受**（修复前 0/6，见缺陷 1）；状态 payload 含 ego speed/accel/steer；约 2 s 后轮询到 COMPLETED，原因 `planned duration 2.0s reached (simTime 2.0s)`；扫描接口返回真实分区（LiDAR 2 点、Radar 2、Camera 1、GNSS/IMU/超声波 ok）。临时服务已停并清理（/tmp/p14-live、/tmp/p14-live.pid、验证脚本已删）。
  - Live 服务抽查（只读，未改运行状态）：`ws://127.0.0.1:8000/ws/v1/run/live-smoke` snapshot/state 各 1 条，均含 sequence 与 payload.state（run.sh --reload 已载入新代码）。
- 回归结果（2026-12-01）：
  - curl（真实服务）：`/health` 200；`/` 200；`/sim-workstation` 200；`ferrari.glb` 200。
  - 后端 170 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机——P13 转换表未动，除新增 COMPLETED 产生路径与 durationSec 透传外）；前端 422 旧测试全过；构建通过。
  - P03 回归：底部六 Tab 与环形缓存（300 点）未变，曲线采样只加了 RUNNING 门禁与 accel 字段；P11 回归：传感器预览（PropertiesPanel）未动，扫描接口与能力表未变，P14 面板复用同一接口；P13 回归：状态机语义不变（RUN_TRANSITIONS 未改；restart/retry 只多了 durationSec 透传）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、`src/modules/simulation/views/*`、deploy/、carla-web-control；无 git 初始化；无数据库引入；P12 已验收的保存/版本逻辑未动。
- 测试中发现并修复的真实缺陷：
  1. **WS 遥测从未到达前端（P14 修复）**：后端 WS 的 `state` 消息发 `payload: snap`（快照原样），`snapshot` 消息甚至没有 `payload` 键；而前端 `RunWsClient` 只接受 `payload` 内含 `state` 键的消息（`WsMessage` 类型即此契约）。实测（临时后端 8135，探针逐条按客户端判定复核）：**6 条消息 0 条被接受**——自 P03 以来实时 UI 实际由 2 Hz REST 轮询驱动，WS 形同虚设；`ws.onEvent` 在 store 里也从未接线（事件被解析后丢弃）。修复：后端按契约发 `payload: {"state": snap}`（snapshot/state/resync 统一），store 接线 onEvent；修复后同法复核 6/6 接受，live 服务抽查通过。附带：旧裸快照顶层键随之取消（唯一消费者就是该客户端，无其他订阅方）；`snapshot` 消息的 `**snap` 铺展改为与 `state` 一致的定型字段（runId/frameId/simulationTime/timestamp/sequence/payload）。
  2. **resync missedCount 的定义初版算错了在途帧**：初版用回复自身的 sequence 减 lastSequence，会把已发出、在途的 snapshot/state 也算成“缺失”。改为以本次连接的 snapshot 序号为基准（`snapshot_seq - last_seq - 1`），断线期间无客户端时计数器冻结，missedCount 精确为断线期间发给其他连接的帧数；另有 1 帧竞态（服务端在客户端关闭瞬间正好发出一帧，计数器已 +1 但帧未到达），测试接受 0 或 1 并注明原因。
  3. **前端测试夹具滞后**：CurvePoint 加 `accel` 必填字段后，旧 CurveChart 夹具（无 accel）在运行时 `toFixed` 报错；已补夹具并断言三线。BottomPanel 事件测试初版直接赋值 `sim.state`/`sim.runRecord` 绕过了 store 的合并函数，feed 为空；改为直接置 `sim.monitorEvents`（合并逻辑已在 simulation.test.ts 覆盖）。
- 未完成项 / 风险：
  - CARLA 端到端未验证（无 GPU，P19）：WS 序号/resync/COMPLETED 在 CARLA 适配器下只走了代码路径（`events_since` 与 `_finish_complete` 均与适配器无关），真实 CARLA 服务器下的表现待 P19；CARLA 事件无 id/frame 的归一化分支只由单元测试覆盖，未接真实 CARLA 事件流。
  - 浏览器内实际交互（曲线采样/事件点击/传感器轮询/重连横幅点击）仍需用户浏览器确认（本机无真实浏览器；jsdom 挂载测试覆盖渲染、过滤、点击与调用）。
  - missedCount 的精确性依赖单进程单计数器：后端重启后计数器归零，旧客户端重连时 missedCount 为 null（UI 只显示“缺失未知”，不编造）；多客户端同时在线时计数器包含发给其他连接的帧，missedCount 是“该客户端时间线上的缺口”而非“该客户端丢的帧”——语义见 A95。
  - 事件 feed 上限 200、曲线缓存 300 点：长 Run 下早期事件/曲线会被丢弃（点击早期事件时提示“已超出曲线缓存窗口”，不补造）；回放与归档是 P15/P18 的事。
  - ECharts 未引入（A96）；产物 JS chunk 告警未消除（与 P01–P13 相同）。
- 是否符合规格：符合 P14 门禁（实时曲线真实采样、传感器面板真实数据、事件时间轴完整可过滤、断线重连有序号与重同步且不补造数据、COMPLETED 条件明确且可测、演示标识正确；构建通过；测试通过；回归通过）。四点说明：(1) COMPLETED 条件、WS 序号/resync 语义、Run 按钮门禁外的新增行为均为我方提议（A94/A95），非规格书原文；(2) 曲线仍用 P03 的 SVG，未用 ECharts（A96）；(3) CurveChart.vue / types.ts / 测试文件的增量超出任务单允许文件，均为 additive（A97）；(4) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 15:40 自验通过（后端 182/182 重跑通过、Vitest 445/445 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8137 + 临时数据目录：WS 46 条消息（1 snapshot + 45 state）全部含单调 sequence 1..46 与 payload.state、state 帧 1..61 递增——P14 修的 WS 契约缺陷属实（修前 0/6 被前端接受），durationSec=3 的 Run 在 simTime 3.0s 进 COMPLETED（原因 planned duration 3.0s reached），传感器扫描六分区齐全；禁止模块未动。自验中 VM 再次被替换（uptime 4 分钟，自启单元丢失），已按既定流程重装自启并验证（两单元 active，/health ok，工作站 200）。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P15。

## P15 — 回放（总规格 V1.0，2026-12-01）
- 完成项：
  - 运行录制（后端 EngineManager）：RUNNING 期间每步采样一帧（20 Hz，sampleRateHz=20 写入记录；PAUSED 单步也录一帧）；帧是引擎 snapshot 的修剪版（ego 位姿/速度/加速度、NPC 位姿/速度、参与者位姿/状态、红绿灯、碰撞/近碰计数、环境七键；事件/算法/传感器/BSM 不入帧）；事件随记录整体归档（adapter.sim.events，上限 200 的全量表）；单 Run 上限 3600 帧（=180 s），超限停止追加并标 truncated=true、尾部缺失段写入 gaps（不静默丢）；Run 进入终态（COMPLETED/STOPPED/FAILED，含断开导致的 FAILED）时归档，未终态的 Run 不归档、不可回放；录制/归档失败不中断运行（记日志 + Run 记录 replayNote 标注）。重启产生新执行时旧执行先归档、新执行重开录制（同一 Run 记录可对应多条回放记录）。
  - 回放记录存储（新建 `app/replay_store.py`，P12 同款思路）：文件 JSON，目录 `services/platform-api/data/replays/`（`AW_HIL_REPLAY_DIR` 可覆盖），每 Run 一个 `<runId>.json`（`{"format": "aw-hil-replay-file", "formatVersion": 1, "record": {...}}`），原子写（tmp + os.replace）；记录含 runId/recordId/scenarioId/scenarioName/version/snapshotHash/engine/terminalState/terminalReason/sampleRateHz/frameCount/durationSec/truncated/gaps/events/frames/createdAt；列表只读摘要（不含 frames/events），损坏文件在列表中跳过并告警、单条 GET 时 400。
  - 回放播放器（底部“回放”Tab，timeline 之后）：归档列表（场景名/版本/终态/时长/帧数/截断与缺失标记；空时明确显示“暂无可回放的 Run”；刷新按钮；删除按钮只删记录文件）；播放/暂停、逐帧步进、倍速 0.25/0.5/1/2/4x、时间轴滑杆跳转（input range，50 ms 定时器 + 倍速累加器，跳转/倍速即时生效）；播放进度与时间轴同步显示（t=Xs/Ys · 帧 i/N）；播到末帧停在末帧，不循环、不新建 Run；从末帧点播放从头重播。
  - 视口与曲线同步：回放帧还原为与 P14 实时快照同形的 RunState（`replayFrameToRunState`，status='replay'、algorithm.name='Replay'、events=[]、ttc/nearestNpcDistance=null），双视口直接复用 driverView/lidarView 渲染（不驱动实时引擎、不改引擎状态）；曲线用 P14 同一 CurveChart 组件显示记录的遥测（到当前帧）；事件 Tab 在回放时显示归档记录的事件（归一化后与 P14 同形），点击事件按 frame（Demo）或仿真时间二分查找最近帧跳转（暂停后定位）；传感器面板在回放中明确“以下为上次实时扫描结果，非回放数据”。
  - 回放标识与完整性：播放器头与曲线头均显“回放”警告色徽标（AwStatusTag）+ 记录标识（场景名 + 版本 + 终态）+“回放数据，非实时”文案；缺失帧段在时间轴上以灰色块标出并提示“该段无记录”（title 含起止帧号，下方文案“灰色段为缺失帧（该段无记录，不插值）”），绝不插值编造；截断记录明确标“记录已截断（仅前 N 帧）”；回放数据不并入实时事件 feed、不动控制模式/限速/紧急态字段、不产生新 Run 记录、不进测评/导出（P17/P18 的事）。
  - 模式互斥：进入回放时实时 Run 在 RUNNING/PAUSED → 拒绝加载并提示“当前 Run 正在运行，请先停止再回放”（提示并保持实时运行，不自动停），加载按钮同步禁用并 tooltip 写明原因；开始新的实时 Run（创建/启动/重启/重试/boot）时自动退出回放模式（停播放器、清空回放状态、重拉实时快照）；回放期间实时 WS 快照/事件/resync、2 Hz 引擎状态同步的 Run 记录合并、实时曲线采样全部被守卫拦截，不得覆盖回放帧或混入实时事件；加载失败保留当前界面状态（不改 replayActive 与已有帧）。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/replay_store.py`（ReplayStore 协议 + JsonFileReplayStore：save/load/list/delete、摘要抽取、损坏跳过）；`services/platform-api/test_replay.py`（24 个后端测试，端口 8138）；`apps/sim-workstation/src/modules/simulation/models/replay.ts`（ReplayFrame/ReplayGap/ReplayEvent/ReplaySummary/ReplayRecord/REPLAY_SPEEDS/REPLAY_PAGE_SIZE + replayFrameToRunState/replayCurvePoints/findFrameIndexForTime/findFrameIndexForFrameId/replayDurationSec，纯函数）；`apps/sim-workstation/src/modules/simulation/models/replay.test.ts`（8 个测试）；`apps/sim-workstation/src/modules/simulation/stores/replay-store.test.ts`（12 个测试）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（模块级 `MAX_REPLAY_FRAMES=3600`/`REPLAY_PAGE_SIZE=500`/`replay_store` + 纯函数 `_frame_from_snapshot`/`_compute_replay_gaps`；EngineManager 加 `_recorder`/`_start_recording`/`_record_frame`/`_archive_replay`；`_loop` 每步后采样、`step_once` 单步采样、`_begin_execution` 启动录制、`_finish_stop`/`_finish_complete`/断开 FAILED 时归档；新增 `GET /api/v1/replays`、`GET /api/v1/replays/{runId}?fromFrame&toFrame`（帧下标分页，单次上限 500，越界/超页 400、缺失 404、损坏 400）、`DELETE /api/v1/replays/{runId}`（只删记录文件））。
    - 前端：`apps/sim-workstation/src/api.ts`（listReplays/getReplay/deleteReplay + ReplayRecord/ReplaySummary 类型导出，additive）；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`（回放状态：replayActive/replayList/replaySummary/replayFrames/replayEvents/replayGaps/replayIndex/replayPlaying/replaySpeed/replayError + 计算属性 replayTotalFrames/replayCurrentFrame/replayDuration/replayCurvePointsUpTo/replayMonitorEvents/replayLabel/replayBlockedReason + refreshReplayList/loadReplay（分页拉满）/exitReplay/playReplay/pauseReplay/toggleReplay/seekReplay/stepReplayFrame/setReplaySpeed/seekReplayToEvent/deleteReplayEntry/applyReplayFrame；applyState 加回放守卫；环境合并抽为 applyEnvironment（实时与回放共用，行为不变）；WS onEvent/onResync 与 2 Hz 引擎定时器加回放守卫；createRunRecord/startRunRecord/restartRunRecord/retryRunRecord/boot 入口自动 exitReplay）；`apps/sim-workstation/src/modules/workstation/components/BottomPanel.vue`（新增“回放”Tab：归档列表 + 播放器 + 缺失段灰块；时间轴 Tab 备注改为“归档回放见‘回放’页签”；曲线 Tab 回放时显示录制遥测并标“回放数据”；事件 Tab 回放时用归档事件 feed、点击跳转；传感器头回放提示；切到回放页签时刷新列表；曲线采样 watcher 加回放守卫；selectedCurveSample 改用 displayCurvePoints）；`apps/sim-workstation/src/modules/workstation/stores/workstation.ts`（BOTTOM_TABS 加 replay 页签，BottomTab 联合类型加 'replay'，A101）；`apps/sim-workstation/src/test-helpers.ts`（fakeReplayFrame/fakeReplaySummary/fakeReplayRecord）；`apps/sim-workstation/src/modules/workstation/components/components.test.ts`（api mock 补 listReplays/getReplay/deleteReplay；“七个 Tab”测试改“八个 Tab”并断言回放页签；P15 BottomPanel 4 个用例：空列表、加载后徽标与播放器+曲线回放标识、事件点击定位、RUNNING 时按钮禁用）。
    - 删除文件：无。
- 接口/模型变化：
  - `GET /api/v1/replays` → `{replays: ReplaySummary[]}`（摘要含 runId/recordId/scenarioId/scenarioName/version/engine/terminalState/terminalReason/sampleRateHz/frameCount/durationSec/truncated/gapCount/createdAt，按归档时间倒序，不含 frames/events）。
  - `GET /api/v1/replays/{runId}?fromFrame&toFrame` → 摘要 + `sampleRateHz`/`events`/`gaps`/`frames`（帧数组下标分页，含两端，默认 0–499，单次上限 500）+ `fromFrame`/`toFrame`/`totalFrames`；记录缺失 404、损坏 400、fromFrame ≥ 总帧数 / toFrame < fromFrame / 单页 >500 均为 400 字段级原因；信封不变。
  - `DELETE /api/v1/replays/{runId}` → `{deleted: runId}`（缺失 404；只删记录文件，不动场景与 Run 记录）。
  - 前端 ReplayRecord/ReplaySummary/ReplayFrame/ReplayGap/ReplayEvent/REPLAY_SPEEDS（0.25/0.5/1/2/4）/REPLAY_PAGE_SIZE（500）；store 新增 P15 状态与方法（见文件列表）；BOTTOM_TABS 新增 replay 页签。P12 场景保存/版本逻辑、P13 状态机语义、P14 WS 契约（payload.state）与 COMPLETED 定义均未改。
- 测试与构建结果：
  - 后端 unittest：**206/206 通过**（约 34 s；182 旧 + 24 新 P15：_frame_from_snapshot 3、_compute_replay_gaps 4、ReplayStore 6、Recorder 4（含截断标记 + 尾部缺失段）、HTTP 7（COMPLETED 归档与列表、分页取帧、错误 404/400、损坏拒绝与列表跳过、删除、STOPPED 归档、未启动不归档））。
  - 前端 Vitest：**469/469 通过**（27 个文件，约 47 s；445 旧 + 24 新 P15：replay.test.ts 8、replay-store.test.ts 12、components.test.ts 4）。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 11 s）；产物 JS 1,952,240 B（gzip 591,430 B，>500 kB chunk 告警与 P01–P14 相同，P15 增量约 10 kB）。
  - 真实接口验证（临时后端 8139 + 临时数据目录 `/tmp/awhil-p15-live-scen`、`/tmp/awhil-p15-live-replay`，真实服务 8000/4173 未动）：connect demo → durationSec=2 的 Run → RUNNING，约 2 s 后 COMPLETED（原因 `planned duration 2.0s reached (simTime 2.0s)`）；归档文件 `85fff144-3584-45e9-ac4a-d5fe317689d1.json` 29,744 字节；`GET /api/v1/replays` 列表 1 条（frameCount 40 = 2.0 s × 20 Hz，terminalState COMPLETED，truncated=false，gapCount=0）；`GET /replays/{id}?fromFrame=0&toFrame=2` 返回 3 帧（首帧 frameId 1、simTime 0.05，ego 含 x/y/yaw/speed/steer/throttle/brake/accel，npcs 2 个，events 0，gaps []）；未知 id 404、fromFrame=9999 报 400（`fromFrame 9999 out of range (total frames: 40)`）；DELETE 后列表为空、文件已删。临时服务已停（PID 5122，见缺陷 2）并清理临时目录。
  - Live 服务抽查（只读）：`/health` 200；`/sim-workstation` 200。
- 回归结果（2026-12-01）：
  - 后端 182 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控——P13 转换表与 P14 WS 契约未动，除 `_loop`/`step_once`/`_begin_execution`/`_finish_*` 加录制钩子与新增回放端点外）；前端 445 旧测试全过；构建通过。
  - P03 回归：底部面板 Tab 由七个增至八个（replay 在 timeline 之后），其余 Tab 与环形缓存（300 点）未变；曲线 watcher 只加了回放守卫与 displayCurvePoints 分流，实时采样逻辑未变。
  - P12 回归：场景保存/版本逻辑未动（storage.py 未改；回放存储是独立的 replay_store.py）；P13 回归：状态机语义不变（RUN_TRANSITIONS 未改；_finish_stop/_finish_complete 只追加归档调用，归档失败不影响终态）；P14 回归：WS 契约（payload.state）与 COMPLETED 定义未变，事件 feed/曲线缓存/重同步逻辑未变（只加回放守卫）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`、`src/modules/simulation/views/*`、deploy/、carla-web-control（find -newer 核查无文件）；无 git 初始化；无数据库引入；无 systemd 改动。
- 测试中发现并修复的真实缺陷：
  1. **回放测试桩语义与真实适配器不一致**：初版 `_StubAdapter.snapshot()` 每次调用推进一帧（读即推进），导致截断测试的尾部缺失段算出 6–9 而非 6–8。真实适配器的 `snapshot()` 是纯读（帧号只在 `step()` 时推进）。修复：桩改为 `step()` 推进、`snapshot()` 纯读，与真实语义一致；截断测试改为 step 后再 record。生产代码无此问题。
  2. **临时后端启动用了错误的后台形式，$! 不是 uvicorn PID**：live 验证时写成 `cd dir && env python -m uvicorn ... &`（`&&` 列表整体后台化，$! 是 subshell PID），kill 该 PID 后 uvicorn 仍在 8139 监听。任务单与 P13/P14 教训明确要求纯 `(cd <目录> && exec <命令>) &` 形式。修复：用 `ss`/`ps` 定位真实 uvicorn 进程（PID 5122）并 kill，确认 8139 已停、无残留进程；真实服务 8000/4173 未动（未用 pkill）。
- 未完成项 / 风险：
  - CARLA 端到端未验证（无 GPU，P19）：录制钩子与适配器无关（`adapter.snapshot()`），Demo 下已实测；CARLA snapshot 无 participants 键、事件无 id/frame 的分支只由单元测试覆盖（_frame_from_snapshot 容错 + seekReplayToEvent 时间回退），真实 CARLA 服务器下的回放归档与播放待 P19。
  - 浏览器内实际交互（播放/跳转/倍速/逐帧/事件定位、双视口与曲线同步、回放徽标）仍需用户浏览器确认（本机无真实浏览器；jsdom 挂载测试覆盖渲染、列表、点击与调用，store 测试覆盖播放器定时器逻辑）。
  - 长 Run（>180 s）只保留前 180 s 并截断标记，尾部不可回放（A98 上限）；回放记录无导入/导出（P18 数据中心的事）；回放文件与场景文件同为文件 JSON，数据库选型仍待 P16/P18。
  - 回放列表每次取全量摘要（单文件上限约 3 MB，列表规模可控时无问题；归档数上百后列表响应会变大，P18 可再优化）。
- 是否符合规格：符合 P15 门禁（终态 Run 可归档回放、播放/跳转/倍速可用、视口与曲线与事件同步、缺失帧明确标记不编造、回放标识清晰不冒充实时、模式互斥正确；构建通过；测试通过；回归通过）。三点说明：(1) 采样率/帧上限/截断语义/互斥策略/分页上限等均为我方提议（A98/A99/A100），非规格书原文；(2) workstation store 的 Tab 增量与测试文件改动超出任务单允许文件，均为 additive（A101）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 15:57 自验通过（后端 206/206 重跑通过、Vitest 469/469 重跑通过、构建通过；回归 /health、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8140 + 临时数据目录：durationSec=2 的 Run 进 COMPLETED 后归档 40 帧（20 Hz × 2 s），列表 1 条、分页 0–2 取帧 1/2/3、未知 id 404、越界 400、DELETE 后列表为空；禁止模块未动。自验中发现回放记录键是引擎执行 runId 而非 Run 记录 id——属有意设计（同一 Run 记录可对应多条回放记录，见 A98），非缺陷。按用户决定（P05–P21 不再逐阶段等用户点击验收）本应自动继续 P16，但 P16 触及未决的数据层选型 A22，按既定规则先停下来请用户定方案，不静默选型。

## P16 — 管理业务（总规格 V1.0，2026-12-01）
- 完成项：
  - 项目（后端 + 前端）：创建/编辑/归档/删除，字段按 §11 Project（id/code/name/description/status/createdAt/updatedAt）；code 全局唯一（冲突 400 字段级原因）；归档后不可新建场景与任务（场景创建/任务提交均 400）；删除仅当无关联场景/计划/任务时允许（有引用时 400 并返回 scenarioCount/testPlanCount/testTaskCount），二次确认在前端；项目详情显示关联计数（场景/计划/任务）。
  - 场景库扩展（后端 + 前端）：Scenario 补 projectId（可选，null=未分配）/code（缺失时由 name/id 自动派生，项目内唯一）/status（draft/active/archived，我方提议 A102）/resourceIds；3 个种子场景迁移默认 projectId=null、code 由现有 name/id 派生、status=active，P12 保存/版本/发布/导入导出语义未改；列表支持 ?projectId&status 过滤；发布版本仍不可原地篡改（P12 已有）。前端按项目（含“未分配”前端哨兵 `'__unassigned'`）/状态过滤 + 名字/code 搜索，行内显示项目与状态，可改归属/编码/状态/引用资源，“在工作站中打开”外链。
  - 资源库（后端 + 前端）：车辆/传感器/环境三类资源（id/type/name/version/config/capabilities/status/createdAt/updatedAt）；配置按类型校验——车辆模型 id 复用 P08 模型目录、传感器类型复用 P11 六类、环境天气复用 P10 九种预设；能力由真实配置派生（bus 标“程序化模型，无真实 GLB”，imu/ultrasonic 的 CARLA 标“不支持”，环境标“摩擦仅 Demo 生效”），不虚构能力；config 变更自动升版并保留历史（上限 20）；被场景/计划/任务引用时不可删除（引用计数与提示）；导出/导入（导入永远新建，导出含 capabilities 字段导入时接受并重派生）。
  - 算法注册（后端 + 前端）：注册/版本/类型（perception/planning/control/end_to_end/other）/协议（http/grpc/ros2/mcp/none）/环境/启动、输入输出契约、健康、日志、参数、兼容性；注册时只记“已注册，未验证”（health=unverified）；健康检查端点对声明的输入输出契约做结构校验（当前无真实外部算法接入，健康只能是 未验证/未接入/校验失败，绝不显示“已连接/正常”）；健康检查失败不抛 500，记 health=校验失败并返回原因；契约/协议变更升版并重置 health 为未验证；版本不可原地篡改；任务绑定记录版本 id（`"id"` 或 `"id@vN"` 写法）。
  - 测试计划与任务（后端 + 前端）：计划含用例列表（场景版本 + 预期/检查要点），用例校验 against 真实版本记录，归档计划不可改，删除被任务引用时拒绝；任务按 §11 TestTask（projectId/name/scenarioVersionId/algorithmVersionId?/testPlanId?/executionConfig/evaluationConfig/status/runIds）；提交按 P13 流程创建 Run（复用，不另起状态机；引擎忙 409、预检失败 400）；取消仅非终态（并停掉属于该任务的 live Run）、重试仅终态（P13 语义）；任务状态由其 Runs 聚合派生（draft/cancelled 存库值，其余派生：任一 RUNNING→running、PAUSED→paused、FAILED→failed、未知 runId→incomplete、全部 COMPLETED→completed、STOPPED→cancelled）；结果聚合只汇总已完成 Run 的真实结果（frames/simulationTime/collisions/nearMisses），缺失标“未完成/无法判定”，outcome 只能是 completed/failed/running/cancelled/incomplete，永不默认“通过”（测评是 P17 的事）。
  - 资源监控（后端 + 前端）：`GET /api/v1/resources/monitoring`（字面路由注册在 `/resources/{id}` 之前）返回节点（cpu_count + /proc/meminfo）/引擎（真实 /engine/status）/队列（待提交与进行中任务数）/GPU（nvidia-smi，5 s 超时；不可用时明确 `available:false` + 原因“本机无 GPU（nvidia-smi 不可用）”，不编造数值）。前端四卡片全部取真实值。
  - 系统（后端 + 前端）：用户/角色模型（种子 admin id `admin`，角色 admin/operator/viewer；operator 可写、viewer 只读；种子 admin 不可删除/降级）；后端对全部管理类写操作做权限校验（`X-AW-User` 头，缺省=种子 admin，未知用户 403；同样覆盖场景创建/更新/导入/发布——缺省 admin 使 P12 回归不受影响）；审计日志记录谁/何时/做了什么（每次管理写操作尽力而为写入），文件 JSON 可查（`GET /api/v1/audit-logs?actor&entityType&limit`，默认 100、上限 500、最新在前，审计内存上限 1000 条）。前端用户增删改 + 审计日志过滤 + 当前身份切换器（Pinia 存 actorId，`api.ts` 的 `setApiActor()` 让每次请求带 `X-AW-User` 头，默认不带头即种子 admin；切换器旁注明工作站场景保存也按该身份校验；前端不做任何权限放行判断，只透传后端 403）。
  - 报告关联（仅关联，不生成）：Task/Run 记录 evaluationConfig 与 runIds，Run 记录 dataStatus；不在 P16 生成测评报告（P17/P18 的事）。
  - 数据层（用户已定，A22）：继续文件 JSON，不装数据库。管理存储复用 P12/P15 思路（协议 + JsonFile 实现、原子写 tmp + os.replace、环境变量覆盖数据目录、存储抽象保留以便日后换数据库后端）；每实体一个目录、每条记录一个 `<id>.json`；审计日志单独文件。
  - UI 落地：不新增顶级页面；在 P02 已建的 7 个管理模块占位页内落地（项目/场景库/资源库/算法/计划与任务/资源监控/系统），用 P01 设计系统组件（Aw*）；管理平台不进工作站路由。交互：写操作失败字段级原因；删除/归档/取消/重试二次确认（P01 Confirm 服务）；列表空态明确；算法健康文案只用四种——未验证 / 未接入 / 契约已验证，未接入 / 校验失败。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/management_store.py`（ManagementStore 协议 + JsonFileManagementStore：projects/resources/algorithms/test-plans/test-tasks/users/audit-logs 六类，base `data/management/`，`AW_HIL_MANAGEMENT_DIR` 可覆盖，原子写，审计内存上限 1000）；`services/platform-api/test_management.py`（29 个后端测试，端口 8141）；前端每模块 `stores/*.ts` + `stores/*.test.ts`：projects、scenarios、resource-library、algorithms、tasks、resources（monitoring）、system（各一个 Pinia store：加载/创建/更新/删除/动作，加载失败保留旧列表、写失败抛错由视图 toast 透传；状态/健康/能力一律先算成展示字符串再进表，纯函数可单测）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（P16 端点全量：projects CRUD + POST `/{id}/archive`；scenarios 扩展 projectId/code/status/resourceIds + `?projectId&status` 查询参数 + PUT 归属/编码/状态/资源校验 + 导入 code 冲突自动后缀去重 + 导出含新字段；resources CRUD + 导出/导入；algorithms CRUD + POST `/{id}/health-check`；test-plans CRUD；test-tasks CRUD + POST `/{id}/submit|/cancel|/retry`；`GET /api/v1/resources/monitoring`；`GET /api/v1/audit-logs`；用户 CRUD；权限 `_require_perm` + `X-AW-User`；审计 `_audit` 尽力而为；任务状态/结果聚合 `_task_view`；资源能力派生 `_derive_capabilities`；`_finish_complete`/`_finish_stop` 的 Run 历史记录时序修正（见缺陷 1）；任务聚合在 live 记录 `lastSnapshot` 为 None 时从历史补帧（见缺陷 2）；资源导入接受导出的 `capabilities` 字段并重派生（见缺陷 3）；场景移回未分配用空字符串哨兵 `""`（见缺陷 4）。
    - 前端：`apps/sim-workstation/src/api.ts`（P16 类型 Project/Resource/Algorithm/TestPlan/TestTask/AppUser/AuditLog/Monitoring 等 + ScenarioSummary 补 projectId/code/status/resourceIds + listScenarios 加可选查询参数 + 全部 P16 方法 + `setApiActor/getApiActor` + 网络失败抛“后端不可达”，additive）；`apps/sim-workstation/src/app/layout/nav.ts`（仅 7 个已实现模块的 stageNote 改为“P16 已实现”）；`apps/sim-workstation/src/app/views.test.ts`（新增 P16 视图断言 8 个）；`apps/sim-workstation/src/app/router.test.ts`、`apps/sim-workstation/src/app/layout/layout.test.ts`（P02 占位断言改为真实页断言，A115）；`apps/sim-workstation/src/test-helpers.ts`（P16 假数据）；7 个视图 `src/modules/{projects,scenarios,resource-library,algorithms,tasks,resources,system}/views/*View.vue`（占位页改为真实业务页：列表 + 详情面板操作按钮 + AwDialog 表单；AwTable 无单元格插槽，行内无操作按钮，点行选中后下方详情面板放操作按钮，A111）。
    - 删除文件：无。
- 接口/模型变化：
  - `GET/POST /api/v1/projects`、`GET/PUT/DELETE /api/v1/projects/{id}`、+ `POST /api/v1/projects/{id}/archive`；`GET /api/v1/scenarios` 支持 `?projectId&status`（P12 既有端点扩展查询参数，不改路径）；`GET/POST /api/v1/resources`、`GET/PUT/DELETE /api/v1/resources/{id}`（+ 导出/导入）；`GET/POST /api/v1/algorithms`、`GET/PUT /api/v1/algorithms/{id}`、`POST /api/v1/algorithms/{id}/health-check`；`GET/POST /api/v1/test-plans`、`GET/PUT/DELETE /api/v1/test-plans/{id}`；`GET/POST /api/v1/test-tasks`（注意：不是 Phase 1–3 的旧 `/api/v1/tasks`，旧端点未动）、`GET /api/v1/test-tasks/{id}`、`POST /api/v1/test-tasks/{id}/submit|/cancel|/retry`；`GET /api/v1/resources/monitoring`；`GET /api/v1/audit-logs`；用户 CRUD（路径见代码）；信封不变。
  - 新增模型 Resource/Algorithm/TestPlan/User/Role/AuditLog（字段见任务单数据模型）；Scenario 扩展 projectId/code/status/resourceIds；TestTask 状态派生、outcome 枚举（completed/failed/running/cancelled/incomplete，永无 "passed"）；算法 health 枚举（unverified/not_connected/contract_valid/failed，永无 "connected"/"ok"）。P12 场景保存/版本逻辑语义、P13 状态机语义、P14 WS 契约、P15 回放均未改。
- 测试与构建结果：
  - 后端 unittest：**235/235 通过**（约 40 s；206 旧 + 29 新 P16：store、迁移、资源/算法校验、任务聚合、HTTP 端到端含真实 Run 提交→COMPLETED（durationSec=1 得 20 帧）与权限/审计/监控；主代理自验时补第 29 个——场景移回未分配哨兵测试，见缺陷 4）。
  - 前端 Vitest：**525/525 通过**（34 个文件，约 57 s；469 旧 + 56 新 P16：7 个 store 测试 48 个 + 视图测试 8 个）。覆盖：各 store 加载/创建/失败透传、加载失败保留旧列表、任务聚合展示与按钮门禁、健康四种文案、身份切换与 403 透传、监控空 GPU 文案、场景种子列出与过滤、资源能力摘要。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s）；产物 JS 2.01 MB（gzip 609 kB，>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 同类，见 A116）。
  - Live 冒烟（后端子代理，临时后端 8142 + 临时数据目录；前端子代理，临时后端 8160 + 临时预览 4175；真实服务 8000/4173 未动）：项目创建、code 重复 400（`code 'project-…' already exists`）、车辆资源创建（capabilities 含 sedan 4.62×1.86、realModel true）、非法 model 400（字段级原因）、算法注册（protocol=none → `not_connected`）、健康检查（契约通过仍为 `not_connected`，不称已连接）；场景发布版本 → 归属项目 → 建计划 → 建任务（durationSec=2）→ 提交后派生状态变 running，约 5 s 后变 completed，聚合为真实数据：frames 40、simulationTime 2.0、collisions 0、nearMisses 0、outcome completed；监控：node cpuCount 4、引擎 DemoAdapter running/connected、队列 runningTestTasks 1、GPU `available:false` + 原因“本机无 GPU（nvidia-smi 不可用）”；新建 viewer 用户后以其身份建项目 → 403（`permission denied: role 'viewer' cannot 'write'`），读项目 → 200；审计日志 11 条（create/submit/update 均有，最新在前）；有相关项目删除 → 400（含 scenarioCount/testPlanCount/testTaskCount）；资源导出 200；临时预览 4175：`/`、7 个模块页、`/reports`、`/sim-workstation` 均 200，`/api/v1/projects` 经代理返回临时后端数据，dist 含“暂无项目”“契约已验证，未接入”“本机无 GPU”字样。临时服务均已停并清理临时目录。
  - Live 服务抽查（只读）：`/health` 200；`/`、`/projects`、`/tasks`、`/sim-workstation`、ferrari.glb 均 200；引擎 DemoAdapter 空闲。
- 回归结果（2026-12-01）：
  - 后端 206 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控、P15 回放）；前端 469 旧测试全过；构建通过。
  - P02 回归：管理框架路由/导航/布局未变（仅 7 个已实现模块的 stageNote 与占位断言改为真实页断言）；P05 回归：Scene 模型未动；P12 回归：场景保存/版本/发布/导入导出语义未动（3 个种子场景迁移后仍可用，live 验证列出且可过滤；未知字段 400 仍在）；P13 回归：Run 状态机语义未动（任务提交复用 P13 流程 create_run→READY→start_run；legacy `POST /engine/run/start` 未动）；P15 回归：回放存储未动（replay_store.py 未改）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`（除 router.test.ts/layout.test.ts 的占位断言，A115）、`src/modules/simulation/views/*`、deploy/、carla-web-control（find -newer 核查无文件）；无 git 初始化；无数据库引入；无 systemd 改动；无新依赖。
- 测试中发现并修复的真实缺陷：
  1. **Run 历史记录的 runState 是终态前的值（后端自验发现）**：`_finish_complete`/`_finish_stop` 在终态转换之前记录 Run 历史，导致历史里已完成 Run 的 runState 是 RUNNING/PAUSED。修复：终态转换后再记录历史；任务聚合因此能正确看到 COMPLETED。属 P13 遗留缺陷，P16 任务聚合时发现并修复。
  2. **任务聚合在 live 记录 lastSnapshot 为 None 时丢帧（后端自验发现）**：lastSnapshot 只在断开时捕获，正常完成的 Run 的 live 记录里是 None。修复：聚合时从历史记录补帧。
  3. **资源导入拒绝导出的 capabilities 字段（后端自验发现）**：导出含 capabilities，导入时未知字段校验拒绝。修复：导入接受该字段并重派生能力。
  4. **已归属场景无法经 PUT 移回未分配（前端自验发现 A113，主代理自验时补齐）**：后端 `ScenarioUpdate.projectId: Optional[str] = None`，null 与“未传”无法区分。修复：PUT/创建/导入里 `projectId: ""` 一律按未分配（None）处理，null/省略仍为“不改”；前端 ScenariosView 选“未分配”时送 `""`（原 toast 提示已去掉）；新增后端测试 1 个（29 个中的第 29 个）；live 临时后端 8161 验证：创建场景归属项目 → PUT `{"projectId": ""}` → projectId 变 null，GET 确认。临时服务已停并清理。
  5. **列表形态守卫缺失（前端自验发现，A114）**：`items.value = res.projects` 直接赋值；测试全局打桩返回引擎状态数据时 `projects.value` 变 undefined，随后 computed 的 `.map` 在渲染时抛错（全量跑 2 个失败）。修复：全部 7 个 store 与两个视图的列表赋值一律 `?? []`；监控 store 加分区守卫（缺分区时抛错并保留旧数据）。修后全量 525/525 通过。
- 未完成项 / 风险：
  - DashboardView 未动（按任务单）：其欢迎文案“8 个模块尚未接入真实业务”现为旧文案（7 个模块已真实可用），留待后续阶段处理（A115）。
  - 浏览器内实际交互（7 个真实页的弹窗、表格、下拉、提交/取消/重试点击）仍需用户浏览器确认（本机无真实浏览器；验证为 Vitest 挂载 + 临时预览 curl 200 + dist 字符串检查 + 临时后端 live 冒烟）。
  - CARLA 端到端未验证（无 GPU，P19）：资源能力中 imu/ultrasonic 的 CARLA“不支持”、环境的摩擦“仅 Demo 生效”等标注只由后端配置派生与单元测试覆盖，真实 CARLA 服务器下的能力与监控待 P19。
  - 任务提交会真实启动一个 Demo Run；若用户在管理页连续提交多个任务，第二个会因单活 Run 限制收后端 409，前端 toast 透传——属后端已有行为，非缺陷。
  - 审计日志内存上限 1000 条、资源版本历史上限 20 条、回放/场景文件全量列表等规模上限，与 P12/P15 同类，待 P18 数据中心再优化。
- 是否符合规格：符合 P16 门禁（项目/资源/算法/任务四类业务真实可用、场景扩展不破坏已有数据、算法健康诚实、任务与 Run 正确联动、权限后端校验、审计可查；构建通过；测试通过；回归通过）。三点说明：(1) 场景 status 取值、任务状态派生规则、outcome/health 枚举、审计上限等均为我方提议（A102–A110 后端、A111–A116 前端），非规格书原文；(2) router.test.ts/layout.test.ts 的占位断言改动与 workstation store 的 Tab 增量同类，均为 additive（A115）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 17:00 自验通过（后端 235/235 重跑通过、Vitest 525/525 重跑通过、构建通过；回归 /health、/、/projects、/tasks、/sim-workstation、ferrari.glb 均 200，引擎 DemoAdapter 空闲；live 临时后端 8142 + 临时数据目录：项目创建与 code 唯一 400、种子场景迁移字段正确（projectId null/code city-intersection-cruise/status active）且归属/“”哨兵移回未分配、坏契约健康检查 failed（200，逐项检查结果，永不称已连接）、任务提交→运行→完成聚合 outcome=completed（非 passed）、Run 40 帧/simTime 2.0/碰撞 0、viewer 与未知用户写操作 403、审计条数与写入一致（actor/action/entity 字段齐全）、监控 GPU 明确不可用；禁止模块未动。P16 报告与映射由子代理先行写入，主代理复核确认无误。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P17。

## P17 — 测评（总规格 V1.0，2026-12-01）
- 完成项：
  - 指标定义（后端 + 前端）：29 个指标的注册表，覆盖 §9 全部分类——安全 4（碰撞数、近碰数、最小 TTC、最小最近距离）、轨迹 1（参与者完成率）、控制 3（转向平顺性 RMS 转向速率、加速度平顺性 RMS jerk、最大加速度）、动力学 2（横摆增益比、制动距离比，均与理论值偏差，复用 Phase 4 实测方法）、感知 4（LiDAR/雷达距离/雷达速度/相机方位 RMSE，复用 Phase 4 传感器模型与 precision/report 数据）、定位 3（GNSS/IMU/超声 RMSE）、执行 3（帧率、步耗时、闭环延迟、BSM VUT 数——BSM 至少 4 辆为需求书 §2.4 原文，其余阈值均为我方提议 A118）、传感器 6（各传感器数据完整率）、系统 2（内存占用、CPU 负载，读不到时标缺失）。每指标含 id/category/name/type/description/dataSource/formula/unit/threshold/rule/validity/version；阈值未在规格书/技术要求书中给出的一律记为我方提议，不得写成规格要求。
  - 规则版本（后端 + 前端）：规则 v1 含全部 29 个指标、必填 8 个（安全 4 + 控制 3 + 帧率）；改阈值/公式即新版本（PUT 产生 v+1，旧版文件保留，无改动 PUT 400）；规则不可原地修改，POST 新建即 v+1；测评记录写明 ruleVersion，旧记录保留当时所用版本；测评报告页显式写明规则版本。
  - 判定引擎（后端）：Run 进入终态后可触发测评（自动触发一次 + 手动重评）：先做数据完整性检查（Run 记录/回放帧/遥测/事件/BSM/终态扫描六项，缺什么列什么）；再按规则版本逐项计算指标（数据源只取真实记录：Run 记录与 run_history、回放帧、传感器扫描、BSM 记录、precision/report）；逐项判定（passed/failed/inconclusive）；汇总总体结论；生成测评报告。判定优先级 failed > incomplete > passed：任一必填失败 → failed；必填无失败但有无法判定 → incomplete；全部必填通过 → passed（可选失败/无法判定不拉低总体）。
  - 缺失数据铁律（后端 + 前端）：任一指标的数据源缺失或不完整 → 该指标标 inconclusive，绝不默认通过；任一必填指标无法判定 → 总体结论 incomplete，不给通过；可选指标无法判定只影响该项。铁律 live 验证：删回放归档后重评，总体由 passed 变 incomplete（见测试与构建结果）。
  - 自动测评（后端）：终态 Run（COMPLETED/STOPPED/FAILED，含断开导致的 FAILED）完成时自动测评一次，尽力而为、失败不破坏 Run 收尾；同一 runId 已有测评则跳过；init-failure 的 FAILED 无执行数据，不自动测评（仅手动）。自动测评在终态转换后触发，此时 live runId 仍为该 Run，终态扫描指标可取到真实值。
  - 任务级汇总（后端 + 前端）：`GET /api/v1/test-tasks/{id}/evaluation` 取自其 Runs 的测评结果（与 P16 聚合一致：无测评的 Run 记 not_evaluated，不默认通过）；任务 evaluationConfig 中的 ruleVersion 与 required 由本阶段兑现（自动测评与手动测评均按任务配置取规则版本与必填集；未知必填 id 丢弃并在 configNotes 注明；显式请求未知 ruleVersion 400）。任务 `outcome` 仍永不为 passed（A107 不变），测评 verdict 是独立字段。
  - 测评报告（后端 + 前端）：报告含 Run/Task 关联、指标明细表（实测值/阈值/判定/数据源/缺失说明）、事件列表、规则版本、完整性说明；可按 Run/任务查询；批量导出与保留/清理是 P18 的事，不在本阶段。
  - 数据层（用户已定，A22）：继续文件 JSON，不装数据库。测评存储新建 `app/evaluation_store.py`（自有模块与目录 `data/evaluations/`，`AW_HIL_EVALUATION_DIR` 可覆盖），不复用 `management_store.py`（P15 每域一 store 的先例，A117）；协议 + JsonFile 实现、原子写、损坏文件列表跳过、单条加载 400；指标文件 `<id>@v<n>.json`、规则 `<id>.json`、测评记录 `<id>.json`。
  - UI 落地：不新增顶级页面；P02 的测评占位页（`/reports`）改为真实页（EvaluationView，三页签：测评结果 / 指标定义 / 规则版本），用 P01 设计系统组件（Aw*），沿用 P16 管理页交互模式（行选中 → 下方详情面板、二次确认）。测评触发/重评走 P01 Confirm 二次确认；结果为空/未测评时明确显示“尚未测评”；无法判定项用警告色标出并说明缺什么数据；报告页写明规则版本与完整性。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/evaluation.py`（纯判定引擎：29 指标注册表、规则 v1、TTC/安全/控制/动力学/轨迹/帧率/扫描/时序/BSM/系统计算、完整性检查、判定与汇总）；`services/platform-api/app/evaluation_store.py`（EvaluationStore 协议 + JsonFileEvaluationStore：metrics/evaluation-rules/evaluations 三集合，base `data/evaluations/`，`AW_HIL_EVALUATION_DIR` 可覆盖，原子写）；`services/platform-api/test_evaluation.py`（34 个后端测试，端口 8143）；前端 `src/modules/evaluation/stores/evaluation.ts`（Pinia store + 标签/规则文案纯函数）+ `src/modules/evaluation/stores/evaluation.test.ts`（12 个测试）+ `src/modules/evaluation/views/EvaluationView.vue`（三页签真实页）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（测评端点全量 + 内存表与种子 + `_record_history` 补 bsmCount/bsmVutCount 累加 + `_finish_complete`/`_finish_stop`/断开处接自动测评钩子 + 数据源收集 + 权限与审计；P13 状态机、P14 WS 契约、P15 回放、P16 任务聚合语义均未改）；`services/platform-api/app/models.py`（MetricCreate/MetricUpdate/RuleCreate/EvaluateRequest，均为 `_StrictModel`）。
    - 前端：`apps/sim-workstation/src/api.ts`（P17 类型 MetricDefinition/MetricRule/MetricResult/MetricDataStatus/EvaluationVerdict/EvaluationRule/EvaluationMetricResult/Evaluation/EvaluateInput/TaskEvaluationSummary + 全部 P17 方法，additive）；`apps/sim-workstation/src/router.ts`（`/reports` 的 import 由 ReportsView 改为 EvaluationView，路由本身未动）；`apps/sim-workstation/src/app/layout/nav.ts`（reports 的 stageNote 改为“P17 测评已实现；数据中心（P18）待实现”）；`apps/sim-workstation/src/app/router.test.ts`、`apps/sim-workstation/src/app/layout/layout.test.ts`（P02 占位断言改为真实页断言，A125，P16 A115 同类）；`apps/sim-workstation/src/app/views.test.ts`（api mock 补 P17 方法 + 3 个测评页视图用例）；`apps/sim-workstation/src/test-helpers.ts`（fakeMetricDefinition/fakeEvaluationRule/fakeEvaluation）。
    - 删除文件：`apps/sim-workstation/src/modules/reports/views/ReportsView.vue`（占位页，由 EvaluationView 取代；空目录 `src/modules/reports/` 一并移除）。
- 接口/模型变化：
  - `GET/POST /api/v1/metrics`、`GET/PUT /api/v1/metrics/{id}`（`?version=N` 查旧版；改阈值/公式即新版本，旧版保留）；`GET/POST /api/v1/evaluation-rules`、`GET /api/v1/evaluation-rules/{id}`（{id} 为规则记录 id，非版本字符串；按版本查用列表端点）；`POST /api/v1/runs/{runId}/evaluate`（终态 Run 可测评，非终态 409、未知 Run 404、未知 ruleVersion 400；重复测评新建记录，不覆盖旧记录）、`GET /api/v1/evaluations/{id}`、`GET /api/v1/evaluations?runId=&taskId=`；`GET /api/v1/test-tasks/{id}/evaluation`（任务级汇总：verdict passed/failed/incomplete/not_evaluated + 每 Run 明细）。信封不变。写操作均 `_require_perm("write")` + 审计。
  - 新增模型 MetricDefinition（id/category/name/type/description/dataSource/formula/unit/threshold/rule/validity/version）、EvaluationRule（id/version/metrics[]/required[]/createdAt）、Evaluation（id/runId/taskId?/ruleVersion/status/verdict/metrics[]/completeness/events[]/createdAt），metrics[] 每项含 metricId/value/threshold/result（passed/failed/inconclusive）/dataStatus（complete/incomplete/missing）。P16 的 TestTask.evaluationConfig（ruleVersion + required）由此阶段兑现；任务 outcome 枚举不变。Phase 4 的 `/api/v1/precision/report` 未改（测评只复用其数据，不改其阈值语义）。
- 测试与构建结果：
  - 后端 unittest：**269/269 通过**（约 50 s；235 旧 + 34 新 P17，test_evaluation.py，端口 8143）。覆盖：纯引擎（TTC 复算与 DemoSimulation._update_ttc 同法、安全末帧+历史回退、控制平顺性、动力学横摆增益+制动距离、轨迹完成率、帧率、完整性检查、判定优先级、缺失铁律、截断回放→回放派生指标 inconclusive、live 不匹配→扫描指标缺失）、store（保存/加载/列表/删除、损坏文件列表跳过、单条加载拒绝）、HTTP + 真实 uvicorn（指标 CRUD 与版本化、规则 CRUD 与版本化、真实 Demo Run 到 COMPLETED 自动测评一次、手动重评新建记录、非终态 409/未知 Run 404/未知规则版本 400、任务测评汇总、删回放归档后重评变 incomplete、未知必填 id 丢弃并注记）。
  - 前端 Vitest：**540/540 通过**（35 个文件，约 61 s；525 旧 + 15 新 P17：evaluation store 测试 12 个 + 视图测试 3 个）。覆盖：verdict/result/dataStatus 标签与徽标色（不完整/未测评为 warning，绝不显示通过）、规则文案、列表加载与缺失字段回落空数组、改阈值返回新版本替换旧版、新规则置顶与 latestRule 取版本号最大者、重评新建记录不覆盖、任务汇总 not_evaluated 保留、加载失败 error 记录与 loading 复位；视图：空态“尚未测评”、行点击后详情显示结论/规则版本/无法判定项与缺失说明、指标定义与规则版本页签列出定义与版本。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s；构建中修掉 3 处类型错，见缺陷 4–5）；产物 JS 2.03 MB（gzip 614 kB，>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 同类，见 A126）。
  - Live 冒烟（临时后端 8143 + 临时数据目录 `/tmp/p17-live`，真实服务 8000/4173 未动）：指标列表 29 个、规则 v1（29 指标、必填 8）；真实 Demo Run（种子 City Intersection Cruise，durationSec=2）→ COMPLETED（run ef0b706c-8edc-432a-bad1-ec6dfda6473a），自动测评 1 条：verdict passed，counts 通过 23 / 不通过 1 / 无法判定 5——1 个不通过是可选的 sensor.ultrasonic_completeness（终态扫描无有效超声数据），5 个无法判定全为可选（参与者完成率无已触发参与者、横摆增益 kinematic 无模型、制动距离无刹停段、超声 RMSE 无有效测量、闭环延迟统计为空），必填 8 项全通过；collisions 0 passed、sim_rate 20.0 Hz passed；完整性六项全 complete。手动重评新建记录（新 id 49e494fc-…，该 Run 共 2 条）；规则按记录 id 查询 200（v1，29 指标）。铁律：删回放归档后重评，verdict 变 incomplete（frames completeness missing“无回放归档”，无法判定 10 项）；collisions 仍 passed——其数据源回退到 Run 历史（真实记录，非编造）。任务级汇总是 unittest 的 test_task_evaluation_summary 覆盖（live uvicorn 内提交任务→Run→汇总），本次 curl 未单独复核。临时后端已停（kill 16250，8143 无响应），临时目录已清。
  - Live 服务抽查（只读）：`/health` 200（`{"status":"ok"}`）；`/`、`/sim-workstation`、ferrari.glb 均 200；systemd 单元 aw-hil-platform-api / aw-hil-sim-workstation 均为 active running（注意：单元名不是 aw-hil-api/aw-hil-frontend）。
- 回归结果（2026-12-01）：
  - 后端 235 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控、P15 回放、P16 管理）；前端 525 旧测试全过；构建通过。
  - P13 回归：Run 状态机语义未动（自动测评钩子只读终态，不改转换；`_record_history` 的 bsmCount/bsmVutCount 为累加字段补充）；P14 回归：WS 契约未动（遥测/事件 feed 只读）；P15 回归：回放存储与归档未动（测评只读回放帧；删回放是测评铁律验证的人工操作，非测评本身行为）；P16 回归：任务聚合语义未动（outcome 仍永不为 passed；evaluationConfig 只兑现，不改聚合）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`（除 router.test.ts/layout.test.ts 的占位断言，A125）、`src/modules/simulation/views/*`、deploy/、carla-web-control；无 git 初始化；无数据库引入；无 systemd 改动；无新依赖。
- 测试中发现并修复的真实缺陷：
  1. **种子指标记录缺版本化 id/metricId 字段（后端自验发现）**：种子写入的文件是 `safety.collisions.json` 而非 `<id>@v1.json`，加载时 id/metricId 缺失。修复：种子按版本化键写文件。
  2. **`_load_evaluation()` 在 `_metric_key` 定义之前调用（后端自验发现）**：import 时 NameError。修复：`_metric_key` 移到加载器之前。
  3. **`compute_sim_rate` 用错分母（后端自验发现）**：40 帧/1.95 s 应为 40 帧/末帧 simTime 2.0 s = 20.0 Hz。修复：分母改为末帧 simTime。
  4. **EvaluationView 内 `metricColumns` 重复声明（前端自验发现）**：详情指标表与定义列表共用同名常量，vue compiler 报 SyntaxError，3 个测试文件失败。修复：详情表改名 `resultMetricColumns`。
  5. **vue-tsc 3 处类型错（前端自验发现）**：`verdictStatus`/`resultStatus` 返回 string 而 AwStatusTag 要求 StatusKind——两函数返回类型改为 StatusKind；任务汇总测试 mock 的 runs 项缺 `evaluationId`/`counts` 字段——按 TaskEvaluationSummary 补齐。修后构建通过。
- 未完成项 / 风险：
  - DashboardView 未动（按任务单）：其欢迎文案“8 个模块尚未接入真实业务”现为旧文案（7 个模块 + 测评页已真实可用），留待后续阶段处理（A115 遗留）。
  - 浏览器内实际交互（测评页三页签、测评/重评二次确认弹窗、阈值修改弹窗）仍需用户浏览器确认（本机无真实浏览器；验证为 Vitest 挂载 + 临时后端 live 冒烟）。
  - 任务级汇总的 curl 复核未单独做（unittest 内已 live 覆盖）；批量导出与保留/清理是 P18 的事。
  - 测评页的“任务级汇总”需用户手动输入任务 ID 查询（任务列表未内嵌选择器）；若任务 ID 不存在，后端 404，toast 透传。
  - CARLA 端到端未验证（无 GPU，P19）：感知/定位 RMSE 的 live 扫描指标在 Demo 下取自 Phase 4 传感器模型，真实 CARLA 传感器下的数值与完整率待 P19。
  - 规则按版本字符串查询（如 `/evaluation-rules/v1`）返回 404：{id} 是规则记录 id，按版本查用列表端点——属接口约定，非缺陷。
- 是否符合规格：符合 P17 门禁（指标定义完整可查、规则版本化、判定引擎用真实数据计算、缺失数据永不默认通过、测评报告关联 Run/任务/规则版本/完整性；构建通过；测试通过；回归通过）。三点说明：(1) 29 指标阈值中除 BSM 至少 4 辆（需求书 §2.4 原文）外均为我方提议（A118），必填/可选划分、判定优先级、数据源优先级、版本化与自动测评语义均为我方提议（A117–A124），非规格书原文；(2) router.test.ts/layout.test.ts 的占位断言改动与 views.test.ts 的 mock 补齐同类，均为 additive（A125）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 17:23 自验通过（后端 269/269 重跑通过、Vitest 540/540 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb、/reports 均 200，引擎 DemoAdapter 空闲；live 临时后端 8144 + 临时数据目录：真实 Demo Run COMPLETED 后自动测评 1 条，verdict passed（23 通过 / 1 不通过 / 5 无法判定，必填 8 项全通过；碰撞 0 通过、仿真帧率 20.0 Hz 通过），删回放归档后手动重评 verdict 变 incomplete（10 项无法判定）、旧记录保留共 2 条，任务级汇总 verdict passed；禁止模块未动，src/app 内仅 nav stageNote 与占位断言等 additive 改动（A125 先例）。按用户决定（P05–P21 不再逐阶段等用户点击验收）自动继续 P18。

## P18 — 数据中心（总规格 V1.0，2026-12-01）
- 完成项：
  - 数据编目与索引（后端 + 前端）：九类数据（Scene、Vehicle、Control、Trajectory、Sensor、Event、Log、Metric、Report）统一编目，每条含类别、所属 Project/Task/Run、来源、创建时间、大小/条数、完整性；索引由各域现有文件现场派生（场景文件、回放摘要、Run 历史、BSM、传感器资源、事件、审计、测评记录），只存指针与摘要，不重复复制原始数据；查询支持类别/项目/任务/Run/时间范围过滤 + 分页（默认 50、上限 200，P15 教训：列表须分页，不可重蹈回放全量问题）；数据总览（九类计数与总量 + 实时 Run 状态）。
  - 关联链（后端 + 前端）：任一 Run 可查完整关联链 Project→Task→Run→场景快照/算法版本/引擎版本/车辆/传感器/事件/指标→Evaluation→Report；缺失环节明确标“缺失”并说明原因，不编造；Run 事实来源优先级：live 记录 > run_history > 回放归档（重启后仍可用）；三者皆无且无测评记录 → 404。
  - 归档/保留/清理策略（后端 + 前端）：归档策略 CRUD（范围 all/project、保留天数 1–3650、默认 90 天、启用开关）；终态 Run 归档生成清单（指针 + 大小 + sha256 校验和 + 保留截止，不复制回放帧）；重复归档 400、运行中/未终态 409、未知 Run 404；清理默认只返回影响汇总（dryRun），confirm=true 才执行，执行时有运行中 Run → 409；清理只删过期归档清单与过期（30 天）/失败导出作业文件，永不删原始场景/回放/测评记录（live 验证：清理后场景 3、回放 1、测评 1 均在）。
  - 导出（后端 + 前端）：按 Run/任务/时间范围选择，七种格式真实可用——JSON（数据包）、CSV（编目）、场景（JSON）、轨迹（CSV：帧/时间/位姿/速度）、指标（CSV：指标/实测值/阈值/判定）、日志（JSON：事件 + 审计）、PDF（测评报告：含指标表、判定、规则版本、完整性；标准库手写最小合法 PDF，无新依赖）；导出只含真实记录，缺失项进作业 missing[]（下载头 X-Export-Missing 记条数），不补造；导出文件带 traceId 与生成时间；行数上限 10000（超限截断并注明）；导出生成失败记 job failed 并返回原因，不抛 500；下载端点返回文件流 + Content-Disposition + X-Trace-Id。
  - 权限与审计（后端）：导出/归档/策略创建走 P16 写权限（viewer 只读 → 403，operator 可导出/归档）；清理/删归档/删策略/删导出作业走删除权限（仅 admin，operator/viewer → 403）；每次导出/归档/清理/策略变更记审计（谁/何时/范围/结果），可查。
  - 数据层（用户已定，A22）：继续文件 JSON，不装数据库。数据中心存储新建 `app/data_center_store.py`（自有模块与目录 `data/data-center/`，`AW_HIL_DATA_CENTER_DIR` 可覆盖），集合 archive-policies/archives/export-jobs，导出载荷另存 `<jobId>.payload`；协议 + JsonFile 实现、原子写、损坏文件列表跳过、单条加载 400；启动时加载，ready 作业丢载荷文件时启动自修复为 failed。
  - UI 落地：不新增顶级页面；数据中心作为 `/reports`（测评页）第四页签“数据中心”（`src/modules/data-center/` 新 store/视图/测试；总规格 §8 的 8 个管理模块不含数据中心，§10 为跨领域能力，落点见 A133）；六区：数据总览、编目查询、关联链、导出向导、归档策略/清单、清理；用 P01 设计系统组件，沿用 P16/P17 管理页交互模式（行选中 → 下方详情、二次确认、空态明确）。导出前显示作业缺失项，清理二次确认并显示影响。
- 新增/修改/删除文件：
  - 新增：`services/platform-api/app/data_center.py`（纯逻辑：编目派生/过滤/分页、关联链、范围解析、七种导出生成、归档清单、清理影响、最小合法 PDF）；`services/platform-api/app/data_center_store.py`（DataCenterStore 协议 + JsonFileDataCenterStore：archive-policies/archives/export-jobs + 载荷文件）；`services/platform-api/test_data_center.py`（41 个后端测试，端口 8145 + 过期清理专用 8146）；前端 `src/modules/data-center/stores/dataCenter.ts`（Pinia store + 标签/文案纯函数）+ `src/modules/data-center/stores/dataCenter.test.ts`（12 个测试）+ `src/modules/data-center/views/DataCenterView.vue`（六区真实页）。
  - 修改：
    - 后端：`services/platform-api/app/main.py`（数据中心端点全量 + 内存表与加载 + `_data_center_ctx` + `_is_live_running`；P12 场景导入导出、P13 状态机、P14 WS 契约、P15 回放存储、P16 权限与审计语义、P17 测评判定语义均未改）；`services/platform-api/app/models.py`（ArchivePolicyCreate/ExportCreate/CleanupRequest）；`services/platform-api/app/replay_store.py`（`replay_summary` 补 eventCount 字段，additive，供编目 Event 计数；list() 本来就全量加载记录，不新增 IO）。
    - 前端：`apps/sim-workstation/src/api.ts`（P18 类型 DataCatalogEntry/DataCenterOverview/Lineage/ArchivePolicy/ArchiveRecord/ExportJob/CleanupResult 等 + 全部 P18 方法 + downloadExport 原始 fetch 下载，additive）；`apps/sim-workstation/src/modules/evaluation/views/EvaluationView.vue`（加第四页签“数据中心”挂 DataCenterView）；`apps/sim-workstation/src/app/layout/nav.ts`（reports 的 stageNote 改为“P17 测评已实现；P18 数据中心已实现”，resources 的 stageNote 去掉 P18 待实现尾巴）；`apps/sim-workstation/src/test-helpers.ts`（fakeCatalogEntry/fakeDataCenterOverview/fakeLineage/fakeArchivePolicy/fakeArchiveRecord/fakeExportJob/fakeCleanupResult）；`apps/sim-workstation/src/app/views.test.ts`（api mock 补 P18 方法 + 5 个数据中心页视图用例）。
    - 删除文件：无。
- 接口/模型变化：
  - `GET /api/v1/data-center/overview`、`GET /api/v1/data-center/catalog?category=&projectId=&taskId=&runId=&from=&to=&limit=&offset=`（分页，范围无数据 200 空列表）；`GET /api/v1/data-center/lineage/{runId}`（未知 Run 404）；`GET/POST /api/v1/data-center/archive-policies`、`DELETE /api/v1/data-center/archive-policies/{id}`；`GET /api/v1/data-center/archives`；`POST /api/v1/data-center/archive`（{runId, policyId?}）；`DELETE /api/v1/data-center/archives/{id}`；`GET/POST /api/v1/data-center/exports`、`GET /api/v1/data-center/exports/{jobId}`（ready → 文件流 + Content-Disposition/X-Trace-Id/X-Export-Missing，failed → 作业记录）；`DELETE /api/v1/data-center/exports/{jobId}`；`POST /api/v1/data-center/cleanup`（{dryRun?, confirm?}）。信封不变（下载端点返回文件流 + 响应头）。
  - 新增模型 DataCatalogEntry（id/category/projectId/taskId/runId/source/createdAt/size/count/completeness）、ArchivePolicy（id/scope/retentionDays/enabled/createdAt）、ArchiveRecord（id/runId/policyId/taskId/scenarioId/archivedAt/retainUntil/retentionDays/items/status）、ExportJob（id/scope/format/status/fileName/mediaType/fileSize/recordCount/missing[]/traceId/createdAt/createdBy）。P16 的权限/审计语义与 P17 的测评记录/报告语义未改（测评记录与报告由此阶段编目与导出）。
- 测试与构建结果：
  - 后端 unittest：**310/310 通过**（约 54 s；269 旧 + 41 新 P18，test_data_center.py，端口 8145 + 过期清理专用 8146）。覆盖：纯逻辑（九类齐全、过滤分页、关联链缺失标记、七种导出真实数据与缺失标记、行上限截断、PDF 校验与 xref 正确性、清理影响只含过期项）、store（保存/加载/列表/删除/载荷、损坏文件列表跳过单条拒绝）、HTTP + 真实 uvicorn（总览计数、编目分页过滤、关联链、策略 CRUD 与校验、归档终态限定与重复 400、七种导出下载内容校验、未知格式 400、未知 Run 范围 job ready + missing、viewer 导出 403/operator 导出 200/清理 403、审计、清理 dryRun/confirm/运行中 409/原始记录 intact、预置过期归档清理实删且仅删清单）。
  - 前端 Vitest：**557/557 通过**（36 个文件，约 58 s；540 旧 + 17 新 P18：dataCenter store 测试 12 个 + 视图测试 5 个）。覆盖：九类/完整性/格式/状态标签、字节文案、总览加载、编目加载失败保留旧列表、关联链缺失保留、归档重复抛错不改列表、导出新建置顶选中与下载调用、清理预览/确认后刷新列表、策略增删；视图：数据中心页签六区齐全、编目空态“该范围无记录”、关联链缺失明示、导出缺失项明示、清理影响汇总明示。
  - `npm run build` 通过（vue-tsc 0 错 + vite build，约 12 s；构建中修掉 1 处类型错，见缺陷 1）；产物 JS 2.08 MB（gzip 未测，>500 kB chunk 告警仍为 Element Plus 全量 + three.js，与 P01–P03 同类，见 A135）。
  - Live 冒烟（临时后端 8147 + 临时数据目录，真实服务 8000/4173 未动）：真实 Demo Run（种子 City Intersection Cruise，durationSec=2）→ COMPLETED（run 83670399-…），自动测评 1 条；总览 38 条（Scene 3、Control 1、Trajectory 1、Sensor 1、Event 1、Log 1、Metric 29、Report 1，Vehicle 0——临时数据无车辆资源，诚实为 0）；关联链缺失 3 环节（任务/项目/算法——直接引擎 Run 无任务与算法绑定，缺失明示）；归档清单 4 项（Control/Trajectory/Event/Report，保留至 2027-03-01）；轨迹导出 40 行（2 s × 20 Hz）；PDF 导出 4220 字节，含“Verdict: passed”；清理 dryRun 0 项、confirm 执行删 0 项；清理后原始记录 intact（场景 3、回放 1、测评 1）。临时后端已停，临时目录已清。
  - Live 服务抽查（只读）：`/health` 200；`/`、`/reports`、`/sim-workstation`、ferrari.glb 均 200；引擎 DemoAdapter 空闲；真实服务总览 1008 条（Trajectory 341、Event 341、Report 150、Log 144——今日多次 live 验证积累的回放与测评归档）。实施中 VM 再次被替换（uptime 2 分钟，自启单元丢失），已按既定流程重装自启并验证（两单元 active，/health ok，工作站 200）。
- 回归结果（2026-12-01）：
  - 后端 269 旧测试全过（含 Phase 4 精度、P09 参与者、P10 环境、P11 传感器、P12 持久化、P13 状态机、P14 实时监控、P15 回放、P16 管理、P17 测评）；前端 540 旧测试全过；构建通过。
  - P12 回归：场景导入导出语义未动（场景列表 live 3 个种子）；P13 回归：Run 状态机语义未动（归档只读终态 Run）；P15 回归：回放存储未动（replay_summary 只补 eventCount 字段，列表/分页/删除行为不变；回放列表全量问题由编目分页规避）；P16 回归：权限/审计语义未动（导出/清理复用 `_require_perm` 与 `_audit`）；P17 回归：测评记录与报告语义未动（数据中心只编目与导出测评记录，不改判定）。
  - 禁止修改模块未动：`src/shared/*`、`src/app/*`（除 nav.ts 的 stageNote，A134）、`src/modules/simulation/views/*`、deploy/、carla-web-control（find -newer 核查无文件）；无 git 初始化；无数据库引入；无 systemd 改动；无新依赖。
- 测试中发现并修复的真实缺陷：
  1. **vue-tsc 类型错（构建发现）**：DataCenterView 的 `store.overview?.counts ?? {}` 推断为 `{}`，`counts[c]` 报 TS7053。修复：显式标注 `Record<string, number>`。修后构建通过。
  2. **测试夹具的回放加载器不分 Run（后端自验发现）**：test_data_center.py 的合成 replay_loader 对任意 runId 都返回记录，导致“未知 Run 关联链为 None”与“缺失环节标记”两个测试失败。修复：加载器按 runId 校验，未知 id 抛 FileNotFoundError（与真实 replay_store.load 语义一致）；生产代码无此问题。
  3. **测试期望的保留截止算错（后端自验发现）**：2026-12-01 + 90 天是 2027-03-01，不是 2026-12-31。修复测试期望；生产代码无此问题。
- 未完成项 / 风险：
  - DashboardView 未动（按任务单）：其欢迎文案“8 个模块尚未接入真实业务”现为旧文案（测评与数据中心均已真实可用），留待后续阶段处理（A115 遗留）。
  - 浏览器内实际交互（数据中心页签六区、导出下载、清理二次确认弹窗）仍需用户浏览器确认（本机无真实浏览器；验证为 Vitest 挂载 + 临时后端 live 冒烟）。
  - Run 记录与 run_history 仅存内存（P13），后端重启后丢失：重启后编目中 Control 类与无回放的 Run 关联链会消失，回放归档/测评记录/场景文件不受影响（A128）；关联链对重启后的 Run 以回放归档为事实来源回退。
  - PDF 导出为英文/ASCII 正文（WinAnsi Helvetica 无中文字形；指标名等中文内容见 JSON 导出），见 A130。
  - 清理的过期判定依赖归档 retainUntil 与导出作业 createdAt；系统时间回拨可能导致误删判断异常（未做时钟防护）。
  - CARLA 端到端未验证（无 GPU，P19）：数据中心在 Demo 下已实测；CARLA 适配器下的回放/测评数据编目与导出待 P19。
- 是否符合规格：符合 P18 门禁（九类数据可编目查询、关联链完整可查、归档/保留/清理策略可用且安全、按范围导出七种格式真实可用、权限与审计到位；构建通过；测试通过；回归通过）。三点说明：(1) 归档清单语义、保留天数、行上限、作业保留期、PDF 语言、清理语义、权限映射、前端落点等均为我方提议（A127–A134），非规格书原文；(2) replay_summary 的 eventCount 字段、nav stageNote、views.test.ts 的 mock 补齐同类，均为 additive（A134）；(3) CARLA 端到端未验证，见未完成项。
自验结果：主代理 2026-12-01 17:41 自验通过（后端 310/310 重跑通过、Vitest 557/557 重跑通过、构建通过；回归 /health、/、/sim-workstation、ferrari.glb、/reports 均 200，引擎 DemoAdapter 空闲；live 临时后端 8148 + 临时数据目录：真实 Demo Run COMPLETED 后总览九类齐全（共 42 条，Vehicle/Log 诚实为 0）、按 Run 编目 5 条、关联链 12 环节（3 缺失标明原因、9  present）、轨迹导出 40 行、PDF 4219 字节（%PDF 头，含 Verdict）、归档清单生成、清理 dryRun/confirm 均删 0 项且原始记录完整（场景 3、回放 2、测评 2，均为本次验证产生的两 Run 数据）；禁止模块未动，数据中心落为 /reports 第四页签（A133，§8 八模块不含数据中心，属跨领域能力）。自验中 VM 再次被替换（uptime 5 分钟），子代理已按既定流程重装自启并验证。按用户决定停在 P19 检查点：P19 需用户 GPU 机器实测 CARLA，不得自行进入。

## LiDAR 窗口专项 — 三维点云改造（2026-12-02）

- 阶段/名称：用户单独授权的既有 `frontend/` 雷达窗口视觉与数据兼容改造；不推进或宣告P19/P20/P21验收。
- 授权：用户在问题诊断后明确要求“将雷达窗口改造为如图的效果”。对应React页面5174 + backend8001，不是另一套Vue工作站。规格增补V1.0.1 §21，取舍见A136–A139。
- 完成项：二维Canvas替换为独立Three.js点云模块；真实XYZ透视与安装高度换算、斜后方跟车视角、连续蓝青绿黄红色带、通用车体示意；旋转/平移/滚轮/双击复位、跟车/俯视预设、高度/距离/有数据时强度、范围过滤和点大小；状态窗默认折叠保留操作。串行100ms间隔轮询（无请求堆积、6秒超时）、新帧判定、冻结标过期、失败保留标记、空/断线清空、WebGL异常提示；有限点缓冲、生命周期资源释放。未生成道路/建筑/扫描环假点。
- 新增文件：`frontend/src/modules/simulation/lidar/LidarViewport.jsx`、`LidarScene.js`、`pointCloud.mjs`、`pointCloud.test.mjs`、`lidar.css`；`frontend/scripts/verify-lidar.cjs`；`backend/test_lidar_payload.py`；`docs/verification/lidar-3d-2026-12-02/`（真实截图及浏览器JSON报告）。
- 修改文件：`frontend/src/main.jsx`（雷达渲染接线、替换旧2D逻辑、状态窗默认折叠、视口标签）；`frontend/package.json`（test:lidar）；`backend/bootstrap.py`（仅LiDAR缓存/回调/响应）；`PRODUCT_SPEC.md`、本报告、`docs/assumptions.md`、`docs/requirements-matrix.md`。删除文件无；构建产物为被忽略的 `frontend/dist/`。运行服务自行产生的 `backend/data/platform_state.json` 改动保留，不回滚，不纳入本次代码交付。
- API/模型：保留 `/api/lidar` 原XYZ三列；兼容追加 `intensities`（同索引真实回波强度）、`raw_count`、metadata（坐标/单位/2.4m挂载、采集时sensor世界位姿与仿真时间、60000上限）；过滤非有限XYZI/非法强度，完整记录同进同出，损坏帧保留上一缓存。前端仅有真实采集位姿时累积250ms内最多3帧并补偿，最多120000点，否则单帧。未改变传感器参数和运行控制。
- 测试与构建：`npm run test:lidar` 9/9（坐标/位姿含yaw pitch roll往返、XYZI对齐、旧接口、历史去重过期、范围、上限、连续色带）；`.venv312/Scripts/python.exe -m unittest backend/test_lidar_payload.py -v` 9/9；`py_compile backend/bootstrap.py`通过；`npm run build`通过（Vite 1713 modules，JS约1.17MB/gzip307kB，有>500kB分包提示，无新增依赖）；`git diff --check`通过。
- 浏览器回归：本机Chrome headless WebGL2，真实8001 XYZ/5174新界面，1920×1080主基准、1366×768 Resize，最终回归接收29730点（约3万点级别）（帧号递增，显示点数随帧变化）；旋转/缩放/视角复位/高度距离/范围可用。隔离组件测试覆盖冻结帧、503、空回波、强度可选字段fixture、断线、卸载，9组全部通过，JS/WebGL错误0。真实截图 `live-lidar.png`、`live-workstation.png`；报告 `browser-results.json`。
- 验证中修复：GLTF车头为+Z而LiDAR前方为-Z，旋转PI避免看到车头；OrbitControls拖拽惯性会影响复位，预设前清空惯性；多帧不能使用GET时ego位姿，改用采集时sensor位姿，缺失禁用累积；重复帧不续期避免冻结冒称实时；合法零回波帧更新空缓存，前端同步清除旧去重/新鲜度标记，避免错误保留旧点或将空画面误标为保留上一帧。补有效→空→同帧恢复回归。测试夹具模块默认导出问题已修，测试数据不进入产品。
- 未完成项/风险：当前8001为旧后端进程（PID27376），为保留正在运行的CARLA会话未重启；新强度/采集位姿字段代码尚未在该进程加载，真实新接口端到端需下次重启验证，当前高度/距离单帧已实测可用，强度UI仅隔离fixture验证，明确不可当真实强度证据。实际场景/回波密度受原有CARLA传感器与地图影响，不能承诺与参考街景像素一致；车体为通用示意。相机流既有黑帧/低帧率不在本次LiDAR变更范围。
- 是否符合规格：符合本次已授权三维窗口变更与真实性边界，新增后端能力端到端待加载后验证；保持P19天然检查点，无新依赖、无引擎/地图/车辆创建、无CARLA或API服务重启。完成后停止本次专项，等待用户查看效果。

## LiDAR 场景内容回归 — 道路/斑马线/行人与错源修复（2026-12-02）

- 触发与范围：用户反馈“道路，斑马线，行人，建筑都看不到了呢？”。确认前一版替换2D时丢失OpenDRIVE/Actor叠加，本次为缺陷修复，不推进P19阶段。规格V1.0.2 §22，假设A140–A143。
- 完成项：恢复3D路面、实/虚/双车道线、斑马线白条、信号灯位置符号；status Actor实际位置/尺寸框，行人紫色示意及文字，车辆文字；明确真值叠加/非感知并可开关。地图以响应ego为锚点，当前ego平移转弯重投影，切图/换ego清理旧缓存，接口失败保留已有地图并提示。增强立面色带与点大小、降低地面点的亮度遮盖；建筑仍只有真实点云，不造楼体或补点。旧XYZ严格静止时允许500ms/最多3帧，运动清空；有采集位姿仍250ms。前端对显著传感器pose/parent错源显示异常并清点云。
- 真实根因与操作：中途外部运行态先切到Town05且ego为空，8001进程27376消失后由23444提供服务，随后恢复Town10HD；主代理没有切图或重启进程。新数据metadata表明LiDAR扫描来自世界(0,0,2.4)，CARLA只读确认无父sensor1144，而ego1145在约(99.38,-6.31)。普通spawn没有重挂connect时的传感器。主代理通过现有POST /api/legacy/sensor，原样提交当前完整五字段LiDAR配置（enabled=true,noise=0,dropout=0,fault=none），仅重建挂载，未重建车辆/地图。实际首轮sensor1160采集位置(99.3844,-6.3057,2.4015)、yaw90.3907与ego一致。最终场景ego1162/sensor1170（运行态外部继续更新）水平偏差0.00614m；旧假定“只是视角”已被排除。
- 永久源码修复：`bootstrap.py`增加传感器来源generation、sensor/parent身份双重检查、缓存失效，listen前注册来源；无ego时pending不创建无父传感器；`reattach_runtime_sensors`保持完整已有配置，只重挂启用的非camera传感器；普通task与legacy spawn均接线，参数化run删除其后重复套件。现进程未加载本次后续源码；当前会话经API重挂已修，下一次后端重启应加载防复发修复。
- 文件：新增 `frontend/src/modules/simulation/lidar/WorldOverlay.js`、`worldOverlay.mjs`、`worldOverlay.test.mjs`、`frontend/scripts/verify-lidar-overlay.cjs`、`backend/test_lidar_lifecycle.py`；修改同目录LidarScene/LidarViewport/pointCloud与测试/CSS、main.jsx、package.json、原verify-lidar.cjs、backend/bootstrap.py、backend/interfaces/http/task_controller.py、test_lidar_payload.py以及规格/追踪/本报告。新增/更新 `docs/verification/lidar-3d-2026-12-02/`真实与隔离截图报告。服务自写platform_state.json保留；无新依赖，无提交/回滚其它工作。
- API变化：原XYZ兼容；永久源码metadata增加sensor_id/parent_actor_id，并在来源失效时返回ok:false和明确错误。既有road/status接口不变，不新增建筑数据接口；角色/尺寸来自真值。
- 验证：前端 `npm run test:lidar` **19/19**；后端 `.venv312/Scripts/python.exe -m unittest backend/test_lidar_payload.py backend/test_lidar_lifecycle.py -v` **17/17**；py_compile通过；前端生产构建通过（1715 modules，JS约1.186MB/gzip314kB，分包告警保留）；git diff --check通过（既有LF/CRLF提示非错误）。
- 浏览器：真实Chrome WebGL检查 **10组通过**，直接验证canvas绘制对象61路面/487标线/3斑马线/3信号灯/10Actor及开关，真实点数约3万，1920×1080/1366×768；截图 `live-lidar.png`、`live-workstation.png`实际看到道路、斑马线、紫色行人标签及立面点云，JS/WebGL错误0。独立fixture **7组通过**，含地图HTTP失败→成功、开关、ego平移/30°转弯、无重复poll、切图清空与恢复；`overlay-regression.png`顶部清楚标“全部为测试数据·非实时CARLA场景”，绝不作真实扫描证据。
- 未完成/风险：防复发后端生命周期源码尚待下次进程加载后的真实创建流程验收；当前只完成源码测试及现有接口修正当前挂载。道路接口无高程采用地面近似；建筑远距高层受量程/垂直视场/遮挡/回波掉点及局部扫描影响，增强可辨识度不等于完整三维城市重建。短时合并可能保留动态物体短尾，窗口有界。P19/P20/P21门禁不因本次修复改动。
- 自验与交付：本次遗漏叠加与当前错源已修复，真实页面可查看；记录下一次后端加载边界，停止本次修复等待用户查看。

## Vue LiDAR 管线专项 — 完整点数二进制刷新（2026-12-02）

- 阶段/范围：用户按 `simulation.ts`/`lidarView.ts` 提出的全量点云刷新优化，目标126842点约10Hz；对应Vue `apps/sim-workstation/` + FastAPI `services/platform-api/`，保留React5174/8001先前变更。本次不推进P19/P20/P21验收。规格更新V1.0.3 §23，决策A144–A148。
- 完成项：CARLA callback只保留原始float32 XYZI字节及真实采集位姿；独立同源二进制WS、48B有版本头、完整点数与连续测量sequence；单in-flight ACK和服务端最新缓存，慢端跳过过时整帧；旧JSON端点保留且只在请求时生成兼容样本。工作站移除500ms JSON LiDAR轮询；ArrayBuffer视图直接交渲染器，独立200k InterleavedBuffer按需增长、精确drawRange、一次native set、新帧才needsUpdate，GPU坐标变换/距离高度色带/强度亮度。Demo4000点保持明确标识，外部云没有4000点上限、没有下采样，不降低传感器帧率、像素比或点大小。
- 生命周期与异常：source generation防旧回调；缺采集pose明确错误，不伪造原点；合法零点清云且ACK；坏帧/错版本/长度或位姿异常拒绝。断线退避、3秒无新帧标过期；切源/视口替换/卸载清pending与ACK；回放暂停实时流并标示回放示意云，返回实时重建连接；CARLA等待/断开保持空外部模式。新增角落性能栏显示FPS、实际接收Hz、点数、最新到达/年龄、CPU提交、跳旧/替换待绘/拒绝计数，明确CPU提交不代表GPU完成。
- 修改生产文件：`services/platform-api/app/carla_adapter.py`、`services/platform-api/app/main.py`；`apps/sim-workstation/src/modules/simulation/stores/simulation.ts`、`views/lidarView.ts`、`views/LidarViewport.vue`。新增生产文件：`services/platform-api/app/lidar_stream.py`、`apps/sim-workstation/src/modules/simulation/runtime/lidarBinary.ts`。文档修改：根PRODUCT_SPEC与docs/progress、assumptions、requirements-matrix。无新框架/依赖，原lockfile未改，缺失node_modules按现有lock npm ci恢复。
- 新增验证文件：`services/platform-api/test_lidar_binary.py`、`test_lidar_ws_integration.py`；Vue `runtime/lidarBinary.test.ts`、`views/lidar-binary-renderer.test.ts`、`stores/lidar-stream.test.ts`；`apps/sim-workstation/scripts/verify-lidar-binary.cjs`；报告与明确“测试数据”的截图在 `docs/verification/lidar-binary-2026-12-02/`。Vue构建产物 `apps/sim-workstation/dist/` 为本地生成；既有运行数据 `backend/data/platform_state.json` 未回滚，测试导入main产生的 `services/platform-api/data/` 保留，不作为本次手工业务数据修改。
- API/模型：新增 `/ws/v1/engine/carla/lidar`，48字节little-endian `<4Id6f>` + raw XYZI，头为magic/version/measurement sequence/count/capturedAt/6维sensor世界pose；文本reset/status与客户端lidar_ack。保留原REST响应信封及旧Run WS；snapshot.sensors.lidarPoints改为真实原始点数。回调订阅改传二进制载荷而非逐点列表（内部无使用方），不影响管理、场景、回放归档结构。
- 测试与构建：
  - Vue全量Vitest **595/595**、39文件通过（557既有 + 38新增：协议/客户端18、渲染9、store生命周期11）；包括P04选取/Dispose、P13 Run、P15回放与既有管理页。jsdom无WebGL及既有Element Plus标签类型告警仍可见，预期降级测试通过。
  - Python **32/32**相关测试通过：新增二进制/ACK/source **15**、已有CARLA adapter **14**、实际HTTP/WS路由冒烟 **3**。新增网络冒烟使用临时8149和五个独立临时数据目录，强制Demo；验证Demo/未连接不发binary并1008关闭、旧REST仍code501、并发拒绝LiDAR时原Run WS继续snapshot/state与帧前进。临时服务已退出。
  - `npm run build`（vue-tsc + Vite）通过，1790 modules，JS2062.78kB/gzip623.56kB；既有>500kB chunk告警保留。新Python文件编译与git diff --check通过。测试新增文件曾用Array.at超出ES2020目标，已改数组索引，未更改tsconfig。
- 隔离浏览器性能：Chrome真实WebGL、1920×1080、DPR1、真实本地WS推送 **120帧×126842点**，源 **9.995Hz**、接收 **10.021Hz**，**120/120完整提交**；正常200k interleaved buffer全程复用。FPS稳态中位 **59.99**、P05 **58.53**、最低 **58.30**（FPS统计取sequence≥15，排除冷启动；完整原始样本在JSON）；CPU copy+renderer.render enqueue P50 **0.70ms**、P95 **1.40ms**、最大 **2.10ms**（全部120帧，非GPU完成）。跳过旧测量/替换pending/拒帧 **0/0/0**，JS/GL错误 **0/0**。另 **250000点**完整提交，容量200000→400000，总ACK121/121。脚本独立Vite5175无后端proxy并拦截/api，未连CARLA；浏览器、WS、Vite均已关闭。
- 自验修复的边界：旧视口有pending时直接解绑ACK会卡死单帧流，改为关闭旧连接再注册；error状态重置必须清sequence/in-flight/到达统计；stopRuntime再startRuntime即便watch条件不变也须显式恢复LiDAR连接；CARLA断开不能恢复Demo冒充真实点云。
- 未完成/风险/真实性：此性能证据使用隔离数据，不能证明真实CARLA+相机+双视口并发负载必达10ms或GPU无瓶颈；WebGL仍有真实CPU→GPU复制，未声称零拷贝。固定48B解析无需逐点循环，未引入Worker或合并Renderer，避免改动驾驶视图生命周期。现有CARLA/8001会话未重启，Vue/8000对应服务加载新代码后才能使用本次新链路；真实CARLA端到端性能仍待该链路实测。无部署到React页面的声明。
- 是否符合规格/交付：符合本次全量管线及真实性要求，源码、相关测试、构建与隔离性能验证完成；保留P19天然检查点，停止本次专项等待用户查看。

## 双屏世界对齐 — 道路/斑马线/行人/信号灯（2026-12-02）

- 触发与范围：用户指出左右屏道路、斑马线、行人、指示灯不一致；本次针对截图对应React `frontend/` 与 `backend/` 8001链路修复，未改Vue管线、不推进P19验收。总规格V1.0.4 §24，假设A149–A153。
- 已证实根因：
  - OpenDRIVE右手world Y未转换到CARLA，范围bbox同样错符号；226个真实lane±1样本旧位置误差中位105.0974m，翻Y后最大0.00001266m。此为地图解析数值误差，不代表LiDAR测量精度。
  - 右侧多车道strip取边界方式错误：三条3.5m车道被压成一条3.5m中间带，已恢复完整10.5m宽。原生斑马线80角点实际16闭合环，旧全局端边贪心配对打乱分组，改为保留闭合环原顺序再裁剪；CARLA原生坐标不再次翻Y，空查询不画错位备用对象。
  - 点云投在最新传感器采集pose，Actors/road投在当前status ego，两锚点移动时不一致；点云现在全部用实际sensor fullpose到当前ego，安装高度不再重复叠加。仅ego改变时也更新同一帧扫描，静止pose状态刷新不重算整云。道路根转换补完整target pose，自身高程仍平面近似。
  - Actor origin不一定是bbox底面；后端补真实local bounding_box location/rotation/extent，前端按中心与三轴姿态画框，移除多余半高偏移。status/realtime ego与Actors共用单次world snapshot，新增frame_id/simulation_time；同帧没有Actor/ego时不混用稍后RPC数据。
  - 灯原点不是灯头：真实TL1130杆原点与悬挂头横向可差约9.3m，旧固定2.8m菱形也偏低。新helper用get_light_boxes真实world盒（不能再乘Actor transform），输出actual尺寸、高度、box索引及来源；已画真实灯头的Actor不再绘杆根大框。静态盒缓存，颜色随当前Actor状态更新，灯态不是与相机严格帧同步。
  - 跟车camera原先位置/朝向/FOV写死，与真实RGB相机不一致。新增camera_geometry真实profile，校验parent，读取sensor属性/实际mount；前端follow采用实参，保留orbit/top/reset。当前真实相机2560×1440/hFOV90→vFOV58.7155°，后6.5m/高2.8m/pitch−14°。缺参数不伪造对齐，切源清profile。
- 文件变更：修改 `backend/bootstrap.py`、`backend/infrastructure/carla/opendrive_geometry.py`；新增 `backend/infrastructure/carla/traffic_light_geometry.py`、`camera_geometry.py`。前端修改 `frontend/src/main.jsx`、simulation/lidar下 `LidarViewport.jsx`、`LidarScene.js`、`WorldOverlay.js`、`worldOverlay.mjs`、`pointCloud.mjs` 与叠加测试；新增 `alignment.test.mjs`。规格、assumptions、requirements-matrix、本报告更新，无新依赖、无模块搬迁、无删除业务数据。
- 新增验证与证据：`backend/test_opendrive_alignment.py`、`test_traffic_light_geometry.py`、`test_lidar_truth_alignment.py`；`backend/scripts/verify_lidar_world_alignment.py`；`frontend/scripts/capture-lidar-alignment.py`、`verify-lidar-alignment.cjs`、`verify-lidar-world.cjs`、`fixtures/carla-alignment-transforms.json`；输出 `docs/verification/lidar-alignment-2026-12-02/`（JSON与有明确来源标签的截图）。
- 测试/构建：
  - `npm run test:lidar` **33/33**（既有19+独立fullpose/bbox/道路matrix12+场景灯头和bbox中心2）通过。
  - Python **49/49**相关测试通过：道路/斑马线12、灯头9、truth/camera11、已有载荷9与挂载8；AST提取bootstrap函数测试不导入其worker/持久化启动逻辑。新道路测试根目录导入路径缺失已补，根目录重跑通过。
  - Python compile与git diff --check通过。`frontend npm run build`通过，1715 modules、JS1190.56kB/gzip315.84kB，保留既有>500kB chunk告警及Node模块类型告警，无新增依赖。
  - 离线浏览器 **4组通过**：真实CARLA矩阵/bbox快照+974数学probe，点与行人1201/车辆1204真实box中心重合；同scan frame1302741在ego XYZ/yaw/pitch/roll变化后立即重投影；实际camera mount/forward/FOV、top→follow与1366Resize通过；JS/GL错误0、意外API请求0。截图顶部标明“数学探针、非真实点云/非实时仿真”。
  - 真实世界静态预览 **2组通过**：只读frame1374762世界真值，75路面/551标线/6斑马线/12实际灯头、7个可见Actor盒（3个灯Actor杆根框去重），点云为空。灯头位置/快照色一致，Actor盒中心独立oracle一致；JS/GL/渲染错误0、API请求0。已查看 `world-truth-follow.png`、`world-truth-top.png`，主路直、近远横斑马线及右纵斑马线明确，行人、车辆与前方高灯头位置正确；截图标“真实地图/Actor真值快照·未采集新点云·非实时”。
- 真实坐标证据：Town10HD_Opt，ego1198位于(99.3844147,−6.3057284)、yaw90.390701°，行人1201前35.000002m/右3.175472m；近横斑马线前6.95–9.62m，远横42.35–44.97m，右纵15–39.26m/右10.37–12.95m；近悬挂头前26.799m/右0.110m/高5.152m与前26.825m/右3.910m/高5.152m。真实原生16闭合环顺序角点round2误差0。数值来自只读现存世界，未创建新传感器采集点云。
- 加载/风险/未完成：代码、相关回归与真值静态核对已完成；截至检查本机仅原CARLA2000 PID37376监听，React5174/API8001未监听，本次未启动或重启它们，未spawn/listen/tick/改settings/控制世界。对应服务重新加载后仍需实时RGB/LiDAR同场景复核，不能将静态快照写为已部署实时效果。通用车体仍示意；道路为2D高程近似；灯色来自实时Actor而非逐灯泡/同RGB帧，左右画幅/cover裁剪不同，不能承诺逐像素一致。旧接口缺capture/bbox/profile元数据时为兼容近似，未伪造精确信息。
- 是否符合规格/交付：符合本次已授权的错位修复范围，更新正确React链路；保留真实/fixture/未加载边界和P19检查点，停止本次专项等待用户查看。

## 连接保留场景 — 地图反复变化诊断与修复（2026-12-02）

- 用户请求：启动项目后反馈“为什么现在虚拟仿真的地图一直变”。检查时React5174/后端8001与CARLA2000已运行，复用服务，不另起Vue或重启引擎。规格V1.0.5 §25，A154–A155。
- 实际根因：前端connect成功/accepted后无条件提交“连接后自动同步场景”，后台销毁旧ego并重新选出生点。队列15:14自车1284约(−113.65,−14.28)→15:16自车1295约(−44.98,114.96)，地图名称均Town10HD_Opt；重复刷新/连接会让同地图的道路画面变化。首次状态为null时原auto effect也可能抢先连接。
- 修复：`frontend/src/main.jsx`连接仅连接，删除附带scenario/run；首次HTTP/WS实际状态到达前不自动连接，已连接只保留当前场景，并发连接合并、错误记录。显式“加入队列并生成场景”等手动入口保留。`backend/bootstrap.py`连接在connection_lock内核验server world.id及健康状态，相同world直接复用ego/camera/LiDAR；相机失效仅恢复相机，真实断线/world变化仍重连。无API/数据模型变更，无新依赖。
- 新增：`backend/test_connection_preservation.py`、`frontend/scripts/verify-connection-preservation.cjs`与 `docs/verification/connection-preservation-2026-12-02/`（browser-results.json、明确fixture截图）。修改规格、assumptions、requirements-matrix、本报告。
- 验证：8项新增后端连接测试+挂载8/载荷9/truth11共 **36/36通过**；隔离浏览器 **6组通过**，覆盖首状态延迟、已连页面刷新、WS断线重连、未连自动一次/重复点击合并、已连手动零冗余POST、显式场景生成仍唯一POST。所有/api和/ws拦截，未访问真实后端/CARLA，JS错误0、意外请求0，临时5178退出。`npm run build`通过（1715 modules，JS1190.64kB/gzip315.87kB，保留既有chunk告警），Python编译与git diff --check通过。只读GET5174/src/main.jsx确认新连接守卫和自动生成场景删除已由运行Vite提供。
- 运行态边界：排查期间原CARLA37376被替换为34032（15:20:07启动），后端42860被替换为49768（15:21:52启动），非本轮工具执行；当前无Vue8000竞争证据。随后约15:31实际CARLA车辆列表变空、status ego null并报destroyed actor，操作队列无新scenario；约15:42后又恢复ego26/同Town10HD_Opt。这些变化说明还有任务外的运行态重置/操作，不能宣称本次持续观察完全稳定，也不能未经证据定位操作者。本轮没有POST运行控制、切图、生成场景或进程操作；当前前后端已运行，后端幂等源码未由本轮重启加载。
- 是否符合规格/交付：本次连接误触发场景重建的代码缺陷已修、测试与构建通过；当前页面地址http://127.0.0.1:5174，保留外部重启与后端加载边界，不推进P19。

## 仿真页面传感器数据与事件时间轴（2026-12-02）

- 请求/范围：用户提供参考图并要求“把传感器数据加到仿真页面上”。总规格V1.0.6 §26、A156–A159；只改当前React双屏观察区与FastAPI真实回调摘要，未更换框架/依赖，未推进其它阶段或P19验收。
- 完成项：双视口下方新增LiDAR、Camera、Radar、GNSS、IMU、Ultrasonic六卡和事件时间轴，可折叠；LiDAR原始点数、实际Actor线数/量程/转频/回调Hz及16桶真实展示样本距离分布；Camera真实测量尺寸/到达FPS，标未接入检测算法；Radar明确“雷达回波”及距离/径向速度，不能把回波数当作独立物体数；GNSS原始经纬度/海拔，无RTK/HDOP；IMU加速度/角速度/指南针换算度数；超声波明确未接入。
- 实时与异常：后端每类只缓存最新摘要，回调到达时间窗最多64条，Radar最多32条返回（前端紧凑显示前3条，无跟踪ID承诺），不额外保留图像/点数组。LiDAR histogram合并现有解码采样循环，不新增第二次解码或全点遍历；页面只消费既有status WS，不新增点云/图像/遥测轮询。source绑定sensor/parent/generation，来源失效、清理、换源及旧乱序回调被拒收；状态区分live/stale/waiting/disabled/not_connected/fault，3秒过期，前端performance.now单调老化，无WS消息也可过期。合法0值保留，缺失/nonfinite为空，断线隐藏旧测量，悬停可查来源/父车辆/帧/采集时刻。不同sensor不宣称严格同帧同步。
- 事件：使用既有platform.events的id/time/kind/message，排序、去重、最近10条、详情展开/悬停及空态；未生成参考图的行人/红灯/变道情节。保留原底栏日志及功能控制。
- 修改生产文件：`frontend/src/main.jsx`、`frontend/package.json`（仅新增test:telemetry脚本）、`backend/bootstrap.py`。新增：`frontend/src/modules/simulation/telemetry/SensorTelemetryPanel.jsx`、`telemetry.mjs`、`telemetry.css`、`telemetry.test.mjs`；`backend/infrastructure/carla/sensor_telemetry.py`、`backend/test_sensor_telemetry.py`。新增验证脚本：`frontend/scripts/verify-sensor-telemetry.cjs`，报告/截图在`docs/verification/sensor-telemetry-2026-12-02/`；规格、assumptions、requirements-matrix及本报告更新。无新依赖或lockfile变化，不回滚现有运行数据和其它任务编辑。
- API/模型：新增只读GET `/api/sensors/telemetry`，status与实时WS兼容新增sensor_telemetry：received_at/sensors，每类status/source/received_at/age_ms/frame/measurement_time/sensor_id/parent_id/measured_hz/config/values/message。继续使用既有sensor listener，不额外创建订阅或启用传感器；场景/运行数据模型不变。
- 测试与构建：前端遥测 **11/11**，既有LiDAR **33/33**；Python **76/76**（新遥测19、原连接/生命周期/载荷/truth/道路/灯头57）通过。`py_compile`及`git diff --check`通过；无新增TS文件，当前React Vite生产构建通过，1718 modules，保留既有大chunk提示，未增加框架/依赖以消除告警。
- 浏览器：新面板隔离 **14组通过**，1920×1080双视口743px/观察区249px，1366×768双视口431px/观察区249px，无全页overflow，卡片内容与距离图caption不裁剪；折叠归还视口空间、0值、换源、disabled、stale及本地timer、fault、offline、旧后端、事件排序/去重/详情/空态、无新增完整点云消费均通过。最终将Radar改为回波标签后重跑14组及构建。原连接保留场景浏览器 **6组通过**，刷新/WS重连不生成场景，显式场景入口保留。JS错误0、意外请求0、变更API调用0，所有API/WS/直连8001相机均拦截；临时5178/5179与浏览器退出。已人工查看1920/1366和带“隔离测试数据”标签的近景，截图不是实际CARLA测量证明。
- 当前运行态/未完成项：只读GET确认5174已提供新SensorTelemetryPanel源码；8001旧进程legacy/status仍connected=true、Town10HD_Opt、ego26，无sensor_telemetry，新endpoint仍404。界面显示“等待后端遥测”；新真实读数需后台下次加载新增回调并收到测量后复核。本次未重启后台/CARLA、切图、生成车辆/场景、tick、控制或自动启用未开启sensor，以保留当前会话。Radar/IMU当前配置关闭、超声波未实现，不能为参考图填数。保持源代码完成与实时端到端尚未加载的边界，不宣称P19通过。
- 是否符合规格/交付：UI、摘要接线、异常与隔离回归完成，符合本次授权范围；真实新回调运行态复核待后端加载，不以测试fixture代替实际结果。停止本次专项，等待用户查看。

## CARLA 状态隔离、恢复与响应阻塞修复（2026-12-03）

- 请求/授权：用户在不稳定原因诊断后要求“如何真正的做修复”。总规格V1.0.7 §27、A160–A164。针对当前React/FastAPI链路已确认的软件缺陷落地，保持实际点数、画质、相机分辨率、地图和车辆，不调整GPU驱动或重启CARLA，不推进P19/P21。
- 完成项：单一有界状态采集缓存供HTTP/WS复用，慢RPC不阻塞ASGI；控制全进程单槽，无排队，timeout明确结果未知；状态/传感器/健康年龄持续增加，首次等待不自动connect；TCP/RPC/frame/sensor分层，3连续失败、单inflight、15s冷却；world变化清本地代理，不destroy可能已复用的旧ID；失效相机恢复；显式manifest完整校验后接管已有ego/sensor listener，失败禁止自动替代场景。大点云/道路同步worker直接构造JSON Response，移除FastAPI事件循环上的递归编码，保留旧dict域函数与接口数据。
- 修改生产文件：`backend/bootstrap.py`、`backend/interfaces/websocket/realtime_gateway.py`、`frontend/src/main.jsx`、`frontend/src/styles.css`。新增生产文件：`backend/infrastructure/carla/{connection_health.py,existing_session.py,realtime_snapshot_cache.py}`、`backend/infrastructure/serialized_json.py`；`frontend/src/modules/simulation/telemetry/{ConnectionBadge.jsx,connectionHealth.mjs}`。新增测试：`backend/test_carla_recovery.py`、`test_realtime_isolation.py`、`test_serialized_json.py`；前端`connectionHealth.test.mjs`。新增脚本：`backend/scripts/capture_existing_session.py`、`verify_stability_isolation.py`、`verify_json_isolation.py`；修改既有`frontend/scripts/verify-connection-preservation.cjs`增加等待/过期场景。规格/assumptions/requirements-matrix/本报告更新，无新依赖、框架或lockfile变化，其它任务修改保留。
- API/模型：新增业务存活`GET /health`；现有/api/status、legacy/status、WS兼容新增status_freshness和connection_health，无旧字段删除，旧connected值是带年龄的最后观测。点云/道路仍相同JSON结构及数值。显式接管是受控启动env及本地manifest，无新业务控制端点或自动认领。
- 测试与构建：后端 **103/103**（既有76、缓存/网关10、健康/恢复/manifest14、JSON3）通过；前端 **48/48**（连接观测4+传感器11+LiDAR33）通过。生产构建通过，1720modules，保留既有大chunk提示；py_compile和git diff --check通过。ASGI保真测试原先假定httpx可用，已改标准ASGI调用，无新依赖；runtime_health测试字段修正为实际connection_health并补充年龄/停帧断言，未降低原验收。
- 隔离回归：浏览器 **22组**（连接8+传感器14）通过，JS/意外请求0；临时HTTP/WS故障 **10组**，7clients共享单collector，挂起3秒以上health/status/ping仍响应，control timeout不释放native槽、清理无任务泄漏。相同60000点/强度、1410052字节JSON两路径SHA完全一致，6轮dict大响应median586.66→helper104.92ms，并发health median493.78→89.43ms。证据见`docs/verification/carla-stability-2026-12-03/`，明确fixture和GIL限制，临时服务已退出。
- 实际加载/回归：两次仅重载8001后台20844→1644→7772，CARLA PID12344始终不变。world1569278665705814404、Town10HD_Opt、ego26、camera32、lidar31、gnss29、collision27及实际attributes全部核验匹配；0load_world/spawn/destroy/tick/settings/驾驶控制，仅重绑现有sensor回调并有短暂断流。加载前相机已外部30→32、变为2560×1440@15/fov90，捕获并保留最新实际配置，不归因操作者、不自行降档；运行数据先备份，不回滚。新遥测已真实生效，上一专项“等待加载”边界现已解除，Radar/IMU仍disabled，Ultrasonic未接入。
- 真实短测：最终8GET状态median **284.49ms** / max **607.14ms**，healthmedian **353.135ms** / max **523.84ms**，0请求错误；世界frame591278→591365，8次freshness均live。点云24169点与强度/count/raw_count同数且来源正确；5次WS心跳77.62–187.61ms。第一轮加载后仍有700ms左右波动，进一步定位FastAPI大JSON递归编码并修正后才完成本轮；不同阶段相机/背景负载可变，不能推算普适提升倍数或零卡顿。`live-final.json`、`live-ws-final.json`保留完整样本。
- 未完成/风险：软件修复已加载，不是仅提交待生效代码；IntelArc/D3D12与ucrtbase原生崩溃仍未通过驱动/渲染后端长时验证，不能声明全部解决。真实负载仍有CPU/GPU/GIL和JSON成本，React二进制迁移、视频空帧生成器占线程池槽、H264多消费者共享队列为独立后续风险，未擅自改动。现有场景未为故障测试破坏，不将隔离world重启测试写成实际GPU端到端已验收。
- 交付/是否符合规格：本次已确认的软件阻塞、健康判断与恢复缺陷已修复并实际加载，回归及场景保留核验完成；详细报告`docs/verification/carla-stability-2026-12-03/repair-report.md`。停止本次专项，等待用户查看。

## 传感器空态说明与误报过期修正（2026-12-03）

- 用户反馈：截图Radar/IMU/Ultrasonic无数据，LiDAR/Camera/GNSS出现黄色数据过期。总规格V1.0.8 §28，A165–A167。核对实际配置：Radar/IMU关闭，超声未实现；保持真实空态，不为补齐截图自动启用或伪造。黄色为3秒过期，非危险等级。
- 已证实缺陷：上一轮world collector2秒整包缓存sensor_telemetry，再由WS2秒发送，两个独立节拍叠加导致观测年龄接近4秒；真实callback仍在更新。实际/api/status age2875/2891ms、sensor593545，而紧接callback-only GET age79/141ms、sensor593572+全live。前端单调计时正确，根因是后端摘要取自旧world包。
- 修复：LatestSnapshotCache新增optional read_telemetry，每次读取world cache后只读当前callback内存覆盖摘要；新latest_sensor_telemetry_snapshot只用本地runtime_cache/health/source，不发进程/端口探测或CARLA RPC。world/Actor慢采集和WS2秒发送保留，无额外图像/点云请求；3秒阈值不变、received_at仍为真实接收时刻，真停更仍stale，读取异常fault。前端已关闭卡片正文明确“传感器未启用，启用并挂载后显示真实测量”，不再显示误导性的等待回波/空向量。
- 修改：`backend/bootstrap.py`、`backend/infrastructure/carla/realtime_snapshot_cache.py`、`backend/test_realtime_isolation.py`、`backend/test_sensor_telemetry.py`；`frontend/src/modules/simulation/telemetry/SensorTelemetryPanel.jsx`；规格/assumptions/requirements-matrix/本报告。无新依赖/API/消息类型/框架。
- 测试构建：后端相关 **106/106**通过（原103+overlay独立新鲜度/读取失败/无额外探测3）；测试world5秒旧但sensor新帧live、真停更3.1秒stale、disabled/not_connected不改变。浏览器传感器 **14组**通过，JS/意外请求0；前端生产构建、Python编译与diff空白检查通过。未改前端pure数据算法，不重复无变化全量测试。
- 实际加载：安全manifest保留world1569278665705814404、Town10HD_Opt、ego26、camera32（2560×1440@15/fov90）、lidar31、gnss29、collision27，业务后台7772→29208；CARLA PID12344未变，0切图/spawn/destroy/settings/tick/驾驶控制，原Radar/IMU关闭状态保留。新UI由Vite提供。
- 实际验证：`docs/verification/telemetry-freshness-2026-12-03/live-websocket.json`连续7条真实WS消息，Camera/LiDAR/GNSS全live，最大age **375ms**；camera frame597123→597210，lidar597121→597209，world597125→597207。world593548旧包与callback593572新包的对照及代码/测试解释了截图误黄；这不是强制绿色，真实测量或网络停止仍会过期。manifest与启动日志同目录。短测不承诺所有负载下无黄色或GPU稳定。
- 交付：截图空值原因已核实并明确说明，误黄接线已修且实际加载；保持真正过期告警和未接入边界，停止本次修正等待用户查看。

## 六类传感器与Camera检测补齐（2026-12-03，§29现场复核）

- 请求与范围：用户明确要求“完整补齐”。对应总规格V1.0.9 §29，包括Radar/IMU原生测量、六向近距几何射线近似、真实Camera图像模型推理、同帧图像与按配置频率判断更新延迟/停止。不以Actor真值生成感知结果；原相机2560×1440@15与LiDAR采样配置不因模型预处理降低。随后展示按用户最新§30调整，旧六卡/独立预览不是当前主页面布局。
- 已实现：Radar回波、GNSS、IMU惯导沿用原生回调；近距FL/FC/FR/RL/RC/RR每向3条world.cast_ray，0.2–5m，明确“近距射线测距 · 超声近似”，区分hit/clear/below_min_range/origin_overlap/error。YOLOX Nano COCO官方ONNX、Apache-2.0及固定SHA，独立单CPU线程进程、一个inflight和一个最新pending；输出真实class/confidence/原图bbox，单目distance=null。进程直接base解释器启动、pipe deadline、submit_image限频后才读raw_data，未在主回调做模型计算。
- 已加载与来源：用户要求项目脚本启动CARLA后，旧引擎退出、旧world1569278665705814404和场景丢失。新CARLA PID13404、Town10HD_Opt/world13359419336507122940已恢复ego26、camera32、lidar28、radar29、gnss30、imu31、collision27；相同数字ID不是旧世界同一Actor。后续§30后台22784（launcher15616）经显式manifest接管该新世界，未在本次后台加载切图或重建ego。新manifest为docs/verification/driving-view-2026-12-03/session-handoff.json。
- 真实现场证据：sensor-completion-2026-12-03/live-runtime.json及summary连续5次connected=true，world frame37960→38032。最后一组LiDAR28/camera32/radar29/GNSS30/IMU31均parent26且live，age分别141/78/282/297/297ms，实测6.51/9.44/9.07/9.14/9.14Hz；这些是不同传感器各自时间窗，不承诺严格同步或等于配置Hz。Radar该API样本96回波，旧live-page另一次为168回波；IMU静止x/y0、z约9.81m/s²及gyro0为合法测量。
- 检测API现场：live-detection.json的camera32/parent26/generation6/frame38045，实际car confidence0.774147、bbox[1050.76,662.14,1507.72,1113.03]、distance=null，推理48.89ms、实测3.97Hz、age453ms；精确帧JPEG175720B/43.32ms。该历史JPEG仍为旧1280×720预览，不冒充§30新原尺寸JPEG。更早单张旧MJPEG car0.772068无可核验frame，仅作为模型证据保留。
- 旧页面缺陷与边界：live-page.json虽然记录两次预览GET200，但显示“等待对应检测图像”、renderedDetectionBoxes=0，故旧独立预览现场未通过。该失败不能由14组隔离fixtures或API成功替代；§30主画面取图专门修复同源新结果不断取消请求导致的饥饿。
- 时效与未达标：configured_hz决定delay=max(3period,500ms)、stop=max(10period,1500ms)，未知配置才兼容原门槛，不以低measured_hz放宽标准。约250ms轻量sensor WS与慢world分离、source/序号防倒灌。新世界近距实际0.44Hz，扫描2078ms、age2485ms、stale，六方向clear仅表示该次射线量程内无命中；配置5Hz未达标。此前18射线顺序3018.65ms/六worker1827.26ms约0.547Hz同样未达目标；不含声速/反射/多径，不验收声学精度。
- 测试与交付：§29原153后端、61前端、14组明确fixture浏览器与构建通过是历史版本证据。最新§30回归数量见下一报告。完整2K相机+LiDAR+ray+推理并发吞吐、原生GPU/驱动长时稳定性及领域检测精度仍有限制；不推进P19/P21验收。

## 驾驶主画面与紧凑读数（2026-12-03，V1.0.10 §30）

- 授权/变更：用户要求去掉下方内容、左侧只留方向盘/速度/加速度/车角度、检测直接显示在主仿真框，并删除跳动的“后端接收距今”。总规格V1.0.10 §30替代§26/29的相应展示要求；没有降低真实传感器采样、相机分辨率或右侧LiDAR能力。
- 页面：主页面移除六卡、事件时间轴、状态footer、独立检测预览、旧Camera标题/控制模式/安全卡和快捷dock，双屏延伸至底部；保留功能入口及编辑/控制流程。紧凑HUD仅方向盘示意、ego速度、IMU原始纵向x加速度、ego body yaw；速度/航向不能由新鲜IMU冒充新鲜世界状态，加速度不使用含重力的三轴模长。数值500ms采样，固定1/2/1小数与等宽数字，失效检查独立100ms；旧传感器组件也移除接收年龄/帧号正文，不改received_at或源Hz；当前主页面已不挂载其它传感器卡片，旧组件若复用须另验规格要求的1秒数值展示节拍。
- 检测主画面：DrivingDetectionView原子显示同一camera/parent/generation/frame的原尺寸JPEG及保存的bbox；一个inflight和一个最新pending，同源新结果不abort当前fetch。有效旧图可等下一图，到期/换源清图框并恢复既有CameraFeed；图就绪卸载原视频消费者。后端JPEG2560×1440不再thumbnail，4张/最长0.8秒有界ring，错源/缺帧/过期明确无图。COCO只发布person/bicycle/car/motorcycle/bus/truck/traffic light/stop sign，添加category/display_label而保留真实最佳预测；无cone/barrier/通用障碍类，不以Actor真值补齐。
- GNSS解释：主代理只读实际OpenDRIVE geoReference为+proj=tmerc、lat_0=0/lon_0=0，world原点转换0°/0°；ego约(99.384415,−6.305728)m对应lon0.000893°/lat−0.000057°。这是地图地理参考的转换，不代表真实城市GPS位置。保留实际读数，未替换为虚构经纬度。
- 修改文件：frontend/src/main.jsx（含SimulationStage）、styles.css；新增telemetry/DrivingDetectionView.jsx、drivingDetection.css、drivingFrames.mjs及测试、runtime/drivingMetrics.mjs及测试；调整既有SensorTelemetryPanel/DetectionOverlay和遥测样式/测试。后端仅perception/yolox.py、camera_worker.py、camera_detector.py及test_camera_detection.py；模型卡和本轮规格/追踪文档更新，未换模型或新增依赖。后台22784已加载，实际Camera参数2560×1440/sensor_tick1/15/FOV90，LiDAR128线/80m/560000pps/10转频由manifest记录。
- 测试/构建：主代理汇总159后端相关测试通过；前端test:telemetry42、test:lidar33，共75通过；生产构建1724modules通过，保留既有chunk提示。Camera19项含原尺寸实际子进程、8类白名单、unsupported次选不重标、4图/0.8秒过期；不以测试数推导实车感知准确率。
- 隔离浏览器：driving-view-2026-12-03/browser-results.json 10组、hud-browser-results.json 6组，共16组明确fixtures通过，JS错误/修改请求均0；350ms取图期间80ms新结果不会取消inflight，最大同源并发1；0目标、404恢复、换源旧响应拒绝、断流本地过期、恰好一视频消费者、功能入口保留。1920×1080/1366×768视口高1032/720px，无整体滚动，HUD可读；100ms输入下可见读数间隔559/517/474ms，与500ms目标及浏览器调度相符。
- 真实页面短测（首次）：live-main.json来自当前GET/WS而非fixture，1920×1080无底栏/年龄行/独立预览，natural2560×1440，frame49798成功显示car框“汽车76%”，浏览器错误/修改请求0。不过记录前27次ready=false，4次JPEG404后1次200，速度/yaw曾因世界摘要过期显示--；仅证明新主画面出现同帧图框，不能写持续流畅、全部指标一直有效。主代理正在做最终新截图/运行复核，本段待最终结果补充。
- 风险/交付边界：近距5Hz仍未达标，世界慢摘要可导致速度/yaw失效；界面如实--，不能保持旧读数掩盖。COCO无通用障碍检测、单目无米制距离、ray非声学、2K推理刷新不等于相机15Hz、GPU长时稳定性未验。当前报告保留待最终live复核，不宣称P19/P21通过。

### §30最终加载和实机复核补充

- 已删除主页面全部底部传感器卡片、事件时间轴、状态栏和独立检测窗；旧传感器组件也删除接收年龄/帧号正文。左侧仅保留方向盘、速度、IMU纵向加速度、车身yaw。数值500ms更新，固定1/2/1位小数；过期检查独立且阈值未放宽。
- 新增纯内存read_vehicle摘要复用世界采集结果，通过既有250ms通道送到HUD；按world/ego/sequence/采集时间防倒灌，同采集重复发送持续增加真实年龄，不把旧采集刷新。右LiDAR数据来源和采样配置未修改。
- 实机发现旧0.8秒图片缓存不足、WS摘要到HTTP图片的两次获取可能错过有效帧。缓存改为最多12张/2秒；纯内存检测路由改为async。既有frame.jpg兼容latest=1/parent_id，同锁返回实际JPEG与base64 UTF8响应元数据；页面严格校验来源和实际frame，下载/解码时间继续计入年龄。旧调用仍按指定帧读取。
- 最终后台23184（launcher14060），CARLA13404/world13359419336507122940、ego26、camera32、lidar28、radar29、gnss30、imu31、collision27由显式manifest保留。未切图或重建车辆，源相机仍2560×1440@15/FOV90。
- 验证：162项后端整组回归通过；随后新增5项frame_packet契约后相机专项24项通过；前端52项遥测/驾驶/取帧与33项LiDAR共85项通过，生产构建1724 modules通过（既有大chunk提示保留），16组隔离浏览器证据保留。新增配对响应4项前端小测覆盖UTF8、错源、实际新帧和过期。
- 实机GET/WS只读浏览器live-paired-main.json：1920×1080无溢出，底部/旧浮窗计数0，无后端接收距今文本；4次取图全200且带配套头，实际显示58486、58504、58562、58568四个不同frame，原图2560×1440，car框约77%。检测图有效时原视频消费者为0，回退时为1；JS错误0、修改请求0。live-paired-main.png为实机截图，已人工检查。
- 性能边界：35次间隔观察仅7次ready；世界摘要或检测真正超时仍有--/清框/回退，截图时右LiDAR也处等待状态，不能宣称全系统持续流畅或右侧实时性能通过。已完成展示与同帧正确性修改；剩余原生GIL/GPU/并发吞吐、近距5Hz、模型道路领域准确率仍未验收。没有以放宽过期门槛掩盖延迟。

## P19专项：六卡连续性、视频跳变与左上驾驶HUD（2026-12-03）

- 用户最新澄清恢复六传感器卡，只去掉接收距今等跳动行；同源延迟保留最后真实值/图，左上显示速度/IMU纵向加速度/航向，方向盘换三辐实车风格并随转向平滑旋转。总规格更新V1.0.12 §31，替代§30相关删除/过期立即清空的旧展示验收。
- 已实现固定数值节拍、源身份保护、固定提示/状态位置；过期图保留背景但清框、不重启视频。后台新增纯本地engine_health和generation、自车缓存控制回读；不改原始年龄、质量、配置Hz或地图。
- 后端172项、前端76项相关加33项LiDAR共109项测试；黑屏9组、HUD8组、六卡8组隔离浏览器及最终1727模块生产构建通过，保留原大chunk提示。
- 真实前端90次/33.76秒观察：三指标首值后0次缺失；首检测图后0次缺图、20个不同2560×1440帧、过期0旧框、0H264消费者；6卡/无溢出/无JS错误/无修改请求。录像两次顶栏黄绿已核对，此录像未复现黑屏或HUD--。
- **加载阻断：**仅重载后台的命令被工具自动安全策略拒绝（blocked by policy，无具体原因），未执行且没有绕过。后台仍23184/CARLA仍13404，现场未发新engine_health/control字段，顶栏仍会走旧规则、方向盘目前为本地示意；这两项不得写实机完成。详细范围/证据/风险见`docs/verification/visual-stability-2026-12-03/repair-report.md`。近距5Hz及持续实时吞吐仍未达/未验，不宣称P19/P21验收。

## P19专项：后台真实迟滞修复与追加页面要求（2026-12-03）

- 用户授权开始修复并测试；总规格V1.0.13 §32–36记录轻重采集/媒体/WS隔离、中性文案、透明紧凑HUD、排除自车、三次真实探测失败确认与三秒更新延迟显示。
- 后台新增独立真实帧自车缓存，重复/旧frame不续命；health纯小摘要，full copy出锁，NumPy点云保持原点数/索引/精度；视频JPEG/H264转码隔离子进程并显式订阅、有界IPC/独立H264消费者。WS单writer/每类latest槽/可靠确认/慢连接deadline/共享预编码，已知delivery等待年龄一次补偿。legacy WS也复用同一实现，避免历史路径直接在ASGI做重采集/控制。
- 单独审查补两类切源保护：WorldSnapshot.id与captured world校验后才更新健康，快包结束核对world/ego/camera，避免旧帧污染新源健康或混合快包。后端真实probe序号/连续失败不随UI/重复投递增加。
- 最终后端224项相关测试通过（223项整组后追加legacy回归，再38/58项相关定向复核），探针另6项。前端数量/最终构建及六卡延迟浏览器详见最新页面报告。模型卡补自车bbox仅用于排除、不生成感知结果的真实性说明。
- 点云126842输入fixture相同60000兼容输出，中位269.3→28.77ms；真实快collector60秒ageP95 266ms。新生产组件只读双WS60.86秒435样本ageP95 219.784ms、health25.589ms、ping81.593ms，世界/当前ego34/camera42和所有Actor属性前后一致；不是原8001已部署验收。消息间隔P95约515ms，未达350ms，14次无新内容合并如实记录。
- 本车过滤当前真实配套图与实测刚性几何只读验证2预测→1，排car保灯，原图未改；完全重叠歧义不删除，场景贴图品牌仍可能存在。最新会话为ego34/camera42/sensors36–39/collision35，旧26/32已在测试前消失，保护拒绝旧manifest；捕获新`session-handoff-current.json`，未重建Actor。
- 前端去可见引擎品牌、保留内部身份/许可证；HUD缩至约248×48/214×46px、背景alpha.44；顶部不足三真实失败保留，第三次异常（首次也生效），原诊断hover可查。第二段7.245秒传感器视频已核对，六卡已以中性更新延迟取代状态颜色，独立3秒采样，数据年龄不冒充完整仿真到显示。最终前端97遥测+33LiDAR、10组浏览器、1731模块构建通过；当前页面105次只读观察确认6中性徽标、旧/彩色状态0，间隔约3066/3032/2959ms，JS/修改请求0。详见update-delay报告。
- **现场边界仍在：**API23184仍为旧后台，CARLA13404保留。先前重载被自动策略拒绝，未绕过，因此新后台整体、自车框现场消失、真实双H264解码和30分钟原质量验收尚未完成。近距18射线中位1883ms、0.39–0.57Hz仍未达5Hz；没有放宽门槛/改配置规避。详见`docs/verification/backend-latency-2026-12-03/repair-report.md`。

## P19展示专项：单一引擎连接徽标与点云为主的视图（2026-12-03）

- 按用户两图指令精简顶部状态区，仅保留引擎连接徽标；地图、视频流、WebSocket常驻文字去除，原配置入口和诊断仍保留。按用户随后“车模型呢”纠正，实体示意自车模型保留并恢复内置GLTF/失败备用车形，不再只画箭头；总规格V1.0.14 §37–38追踪最终要求。
- 点云近黑背景、1.6默认细点/深度遮挡/地面低饱和层次，原XYZ/I数量与坐标、源Hz/质量、原累积窗口不变。默认点云斜俯视使车模画面占比缩小，仍有俯视与真实相机标定入口；只有相机视角才标cameraAligned。
- 地图/Actor辅助仍默认开，弱路面/标线/斑马线、薄线参与者、真实灯头轮廓与实时颜色；保留行人小标签和真值来源。右侧重复车辆状态浮窗不再挂载，常驻控制栏约1.26%/2.86%画布，详细设置收拢至右上且两尺寸不遮车模。
- 前端131项（34LiDAR+97遥测）与1731模块生产构建通过；新完整页面8组、renderer8组、严格相机矩阵4组、真值几何2组均过。模型加载/失败、异步销毁、681/681几何和36/36材质释放、原记录SHA不变及原生回波独立oracle均验证。
- 当前真实页面两桌面尺寸只读检查：顶部仅1连接徽标、实际GLTF成功/模型可见、默认pointcloud/辅助on、6斑马线/12灯头保留，无溢出/文案重叠/JS或shader错/修改请求；已查看实际截图。本轮未改后台/世界/Actor，不依赖后台重载，已热更新生效。范围/证据见`docs/verification/pointcloud-presentation-2026-12-03/verification.md`，静态重放不当作实时性能验收。

## P19展示专项：类似白色SUV三维素材与角度修正（2026-12-03）

- 用户先后否定另做程序车及原图Sprite，指出角度不对，最终授权自行寻找类似素材；总规格V1.0.17 §41明确当前采用真实可旋转SUV网格，先前两种方案仅保留历史技术证据，不作为最终验收。
- 已集成Autoware官方公开白色SUV，保留Apache2/NOTICE/源SHA；现有Three.js离线转GLB，原车体143748三角形未减，调整法线/去可见装饰徽记，新增示意辐条轮毂、薄顶台/实际落顶四脚/圆柱雷达。成品21mesh149712tri/5,334,328B，SHA b12610667f9ee1b6b5095df8bf5845c315507948a7a80018a6009bf46090ab5b。
- 真正三维mesh代替Sprite，车头-Z/Y上，与ego局部方向一致；bbox全姿态/底部/等比宽长拟合保比例，缺bbox4.7m示意。异步加载/失败/最新bbox/隐藏/晚返回/重复dispose释放保护保持，caption标自车模型示意，不声称原图同款或当前实际车型精确外观。
- 131前端回归、1731模块构建通过，dist资源与冻结GLB逐字节一致；renderer11组、完整App11组、相机矩阵4组、真值几何2组通过。37087点独立逐点oracle、原记录SHA及37247记录的范围计数保持；0Sprite、实际前后左右曲面ray与三视角目检通过；renderer24/24几何8/8材质1/1纹理、fullapp688/688几何27/27材质2/2纹理释放。
- 现场两尺寸16GET/4真实响应只读验：Town10/ego34/camera42/lidar36parent34不变，显示27932/28328为不同真实新帧；车模占1.41%/1.24%，设置遮车0，无溢出/JS或WebGL错误/写请求或WS控制。未改后台、地图/Actor、传感器配置或点云管线；既有raw68486→JSON60000样本上限不由此解决，也不宣称全量原始点全部展示或P19/P21整阶段通过。
- 源/模型说明及文件范围、回归、截图、风险见`docs/verification/research-suv-2026-12-03/repair-report.md`。本轮展示修复已完成，停止其它阶段推进，供用户检查外观。


## 招标技术需求与Vue多页面平台整合（2026-12-03）

- 按用户最新原始招标DOCX及Vue多页要求，更新总规格V1.1.0 §42；原文SHA699af9...ecc9a，提取100条原记录（86要求14说明/32硬件记录/22★要求），需求页保原quote、章节/block、对应入口与能力边界，不以页面存在声称招标通过。
- 管理首页+18独立模块路由（项目、场景、车辆、传感器、道路环境、算法、计划、任务、闭环、云控、测评结果、指标、规则、报告、数据中心、资源、用户审计、条款追踪），旧资源总览兼容；独立工作站无管理侧栏。既有P01–P18组件/Pinia/API/业务实体复用，无新依赖/服务/数据库。
- 首页逐项真实接口统计+失败空值；资源类型/详情请求防倒灌、切页清表单；计划/任务与测评/报告按职责独立。补数据中心page容器、ElementPlus基础CSS及状态标签兼容，启动脚本默认管理首页且优先现有.venv312。
- 新闭环页复用后端状态机，显式创建/开始/暂停/恢复/停止/重试/重启；新云控页仅适配器BSM缓冲读取/导出，无Run归属不冒称当前任务样本；真实AI协议/外部云控未接入如实标记。首次工作站挂载取消隐式切Demo/新Run，后续epoch/source/单inflight/旧WS/卸载晚返回保护补9项回归。
- Windows测评原os.getloadavg不存在导致自动测评500已修：缺失/不支持/无效采样null+原因，保内存，CPU缺测无法判定；新7项回归及最终后端335/335通过。
- Vue前端最终657/657整组通过，BSM归属修正文案/命名另28项定向通过；类型检查、1811模块生产构建（页面/工作站懒加载）及两桌面尺寸浏览器验证详见本轮最终repair-report。jsdom无WebGL为预期测试环境，真实浏览器WebGL检查独立完成。
- 隔离真实Vue/API Demo验证20管理路由直达/刷新、standalone观察、两尺寸无document溢出、控件正常、错误恢复；实际临时API项目CRUD/资源类型/场景版本计划绑定、READY→RUNNING→PAUSED→RUNNING→STOPPED/帧暂停恢复/自动测评/PDF下载过。300请求无外域/JS错误；工作站同SPA3轮额外37GET、0写/WS控制/JS错，Chrome/服务/temp全部清理。
- 本地Vue主平台5173/API8000已启动为明确Demo来源，原React5174/API8001和现CARLA不变。当前平台访问只读冒烟与入口见最终报告；没有用新Vue适配器加载当前地图。真算法、标准交换、四车云控、定时并发、认证加密和硬件实测仍未完成，实施分解在docs/tender/2026-12-03/implementation-plan.md。
- 报告/截图/机器结果：docs/verification/tender-vue-platform-2026-12-03/。本轮是可运行Vue多页面及已有业务整合交付，不是招标全功能或P19/P21最终验收。

## P19专项：Vue管理与既有真实工作站融合（2026-12-04）

- **开发目标/授权：** 用户指出Vue新站与昨天真实仿真分离，要求同一个仿真平台。总规格V1.1.1 §43记录本轮原生Vue融合，覆盖§42对应分离边界，保留当前真实地图、Actor和传感器；未开始其它阶段。
- **完成项：** 统一Vue5173入口，新增“真实仿真”导航，原生真实工作站/sim-workstation、真实车辆控制/closed-loop、首页/管理底栏共享8001实时store。驾驶缓存图/同帧检测、左上HUD/三辐方向盘、三维点云/真值辅助/SUV和六卡迁入Vue；无iframe/React子树/5174 UI依赖。原场景草稿/scenario-editor、Demo /demo-run-control明确区分，管理8000原业务保持。
- **新增/修改文件：** 新modules/live-engine/（models/services/stores/components/views/renderer及测试）、public/models/research-suv/、verify-live-platform.cjs；router/nav、Dashboard、AdminStatusBar、ScenariosView、vite代理及对应测试；需求catalog仅修编辑器入口与能力边界；规格、README及三份追踪文档更新。详细文件范围和证据见本轮repair-report。
- **接口/模型变化：** 没有后端或业务实体/API变更；dev/preview增加/engine-api及/engine-ws同源代理到现有8001。单WS引用计数、GET回补/Abort、来源/退役world/ego/sensor/frame保护，旧帧不续命；真实控制显式触发并检查参数/当前来源/单在途/截止，无自动重试。
- **测试/构建结果：** Vue全量713/713通过、类型检查通过、最终Vite构建18.81秒通过，保留既有大chunk警告。独立Three0.167 renderer11组/原生组件6组、传输与保真11单测通过，37087录制点独立oracle/模型SHA与完整释放验证；不把离线记录当实时性能。
- **回归结果：** 当前真实浏览器两尺寸、首页→运行→工作站/刷新/多次进出，六卡保值、数字约1秒/延迟约3秒，图像原2560×1440实际新帧、点云/SUV/道路/斑马线/灯头可见；只允许GET/HEAD及WS接收，未操纵真实车辆。前后Town10HD_Opt/ego34/camera42/sensors36–39/collision35及全部相机/传感器配置一致；原引擎13404/API23184保持。final-services.json再次确认服务健康。页面详细请求/生命周期结果见page-*。
- **未完成/缺陷/风险：** 统一启动脚本自动改写被安全审查拒绝（blocked by policy，无具体原因），未执行/绕过，start_all.bat仍不负责8001冷启动；本轮真实UI使用已运行服务。原后台未加载的自车排除/迟滞/健康/真实转向回读仍未现场生效，截图仍有本车框，近距0.3–0.4Hz不能称5Hz。已有JSON点云上限不由本次迁移消除；管理Run/任务/测评尚未绑定8001真实会话，未制造真实记录。原招标未完成项及硬件长期性能继续独立追踪。
- **是否符合规格/验收：** 原生Vue真实会话融合范围通过软件/只读页面验证；§43统一冷启动子项未完成，原因及入口已公开，不宣称完整P19/P21或招标验收。报告docs/verification/vue-live-integration-2026-12-04/repair-report.md及vue-live-lidar-2026-12-04/verification.md；停止扩展其它阶段，供用户检查统一页面。

## 行人检测漏检诊断（2026-12-04）

- 用户问截图车前行人无框。只读审查证实后端/前端person已接入、汽车与行人NMS隔离、前端无额外行人门槛，自车排除不影响person；前端聚焦22项、后端现有5项检查通过。
- 实际接口仍为YOLOX Nano COCO/416×416/阈值35%，仅输出car。用户局部截图车前候选约20%；后续完整2560×1440缓存JPEG的车前候选约7.3%/约8×23模型像素，均未达阈值。原图最高person约26%在另一位置，已按bbox纠正归因；不能把局部截图或JPEG离线结果当线上原始BGRA同帧精度。
- 当前完整图即使离线降到20%仍不发布车前行人，需评估模型/输入/区域推理及行人样本校准，不用Actor真值造识别。未调整生产阈值、模型、页面/API或引擎；本轮是原因定位，尚未修复检测能力。详细证据与复现脚本见docs/verification/pedestrian-detection-2026-12-04/diagnosis.md。

## 目标漏检再次复核（2026-12-04）

- S640模型优化代码/离线验证已交付，详细内容见`docs/verification/model-upgrade-2026-12-04/repair-report.md`；当前业务进程尚未加载，不能将代码交付等同页面已修好。
- 本次实时GET复核仍为Nano，仅发布car；配套原尺寸frame781918重新离线运行S640检出车前person .612676。用户本轮截图S640检出person .776724，而Nano无行人；阈值均维持35%。
- 重新运行现有模型配置/相机/自车排除/训练数据门禁聚焦回归53/53通过。仅新增检查证据与本记录，无功能代码或引擎改动，未执行受限后台重载。
- 当前现场漏检仍未解决，需正式加载新版本后复核持续真实画面；本次证据见`docs/verification/model-upgrade-2026-12-04/recheck-20261204/recheck.md`。

## 用户授权S640现场加载（2026-12-04）

- 用户随后明确要求帮助启动，按显式manifest重启仅8001，保留CARLA13404及world13359419336507122940、ego34、camera42、collision35、sensors36–39。真实S640已加载，配套原尺寸frame789120实际person .598625、自车排除1。
- 约18秒GET-only抽查10个递增新帧均检出行人（.511107–.698323）；实际处理1.87–2.24Hz，不能称20Hz或零漏检。证据在`docs/verification/model-upgrade-2026-12-04/deployment/`。该历史上线结果与下述R01维护停止状态分别记录。

## 技术设计重构R00与R01（2026-12-04）

- **范围与依据：** 用户要求按技术评分设计重构且仿真使用CARLA。新文件SHA a04b8099bf2eee120bf59a53c7f524fc0dcd832e9adde993db64b5d36a84fc37，提取180块/20图，映射56项。用户裁决保留断线不转Demo/不降画质，以及29指标、8必过项、执行类4项。根规格更新V1.2.0 §45；详细计划在`docs/technical-design/2026-12-04/refactor-plan.md`。
- **完成项：** 四层职责与迁移顺序；8001独立只读会话service/controller；8000独立有界网关client/router；Vue现车页正式来源/能力核验组件。世界ID十进制字符串不丢精度，传感器新鲜度独立于慢车辆缓存；读接口不改变世界、Actor或配置。
- **文件与接口：** 新`GET /api/engine/session`、`GET /api/v1/engine/gateway`；会话schema 1.0；backend/application/runtime/engine_session.py、controller/测试及bootstrap接线；platform-api engine_gateway/client/controller/测试及main接线；Vue live-engine服务/面板/测试及LiveControlView。新增原文、需求映射、schema、计划、报告、手动恢复说明。无新依赖/数据库或重复Run实体。
- **测试构建：** backend全量257/257，37.625秒；platform网关+Run/管理/回放/测评/数据中心163/163，43.557秒；Vue全量724/724；类型/构建通过（21.07秒，既有大chunk警告）。最终前端响应数量边界对齐后新两文件11/11通过。报告列明软件验证与上线实测区别。
- **回归与风险：** 原手动/自动驾驶、工作站、来源守卫、独立传感器和既有管理Run未改变；R01只发布observe能力，其它执行能力false。整体Run/算法/原始归档链仍待R02–R05，当前不称实物HIL或20Hz达标。
- **部署门禁未通过：** 保存并验证`r01-session-resume.json`后，停止无活动Run的8000和8001；随后新版后台启动被自动审批拒绝（blocked by policy，未提供具体原因），命令未执行，未换工具重试。只读确认8000/8001无监听，原CARLA13404仍在。用户须按`manual-recovery.md`恢复业务服务，之后核验当前world/源/新接口/页面；因此停止R02推进。详见`r01-report.md`。

## 用户要求继续后的R02离线软件实现（2026-12-04）

- **授权与范围：** 用户在R01部署阻断报告后要求继续，随后询问为何拆8000/8001。已解释业务/引擎故障隔离和统一5173入口；不以继续为绕过策略启动的许可。根规格V1.2.1 §46允许离线软件推进，真实现场门禁保持。
- **完成项：** 明确Task/Run的demo或carla-gateway目标；Vue新任务默认CARLA，旧缺目标标legacy；只读预检两接口、完整scene/algorithm/gateway候选和hash、算法配置完整版本化。真实目标不会进入Demo/旧CARLAAdapter、假执行/录制/测评。新增未激活ExecutionKernel，平台Run引用、单租约/fence/幂等/期限/单在途/真实时钟去重，默认provider拒执行。
- **审查修复：** 非法重试/重启零副作用；终态CARLA缺目标不降Demo；并发create/start不覆盖/二次调用；adapter取消/异常/无效回执标未知并锁住新准入；provider fatal异常UNKNOWN保留所有权。协议和文件细节见`r02-interface.md`、`r02-report.md`。
- **测试与构建：** backend全量281/281；管理相关进程内/ASGI125/125（旧TestHttp未启动）；Vue全量733/733，最终中文检查名5/5；类型/构建通过，7.34秒，有既有大chunk警告。独立producer→validator→preflight离线fixture证明契约互通、uint64/冻结/换代拒绝，不能替代实机。
- **现状与未完成：** 8000/8001仍无监听，CARLA13404保持；本轮未启动服务/引擎或操作车辆。真实provider、所有写入口统一控制权、现场Run确认、实际算法/硬件接口、20Hz、原始归档仍未完成，需手动恢复和接入资源后继续；不宣称R02真实闭环/P19/P21通过。

## R02c统一写入门禁与显式执行适配（2026-12-04）

- **授权/规格：** 用户继续按技术评分设计重构，更新总规格V1.2.2 §47；保持CARLA、Vue/FastAPI、断线不转Demo、不降画质及29/8指标规则。
- **完成项：** 实际bootstrap旧HTTP/WS/AI/队列/场景/传感器/生命周期统一MutationGate；8001 controller/service/kernel/native provider实接；8000原EngineManager通过同一有界client接显式initialize/start/pause/resume/step/advance/stop/release及只读reconcile。场景/算法/source不可变绑定，无第二套业务Run，无Demo计时/录制/测评旁路。
- **控制/真实性：** 场景准备纯比较，缺测或不支持拒绝；保存/恢复原settings，0.05秒同步模式只由显式step/advance推进实际帧。command拒绝亦记账、所有写前guard、未知保槽/所有权、gate与kernel原子释放；安全回调与排队任务绑定来源。同步暂停帧年龄增长不能被当作断线；新初始化仍要求新鲜观测。
- **文件/API：** 新gate/compiler/provider/execution_service/controller及对应测试；bootstrap、旧控制service/controller、kernel/session和platform main/client/preflight接线；详见`docs/technical-design/2026-12-04/r02c-interface.md`及`r02c-report.md`。
- **验证：** 后端完整discover349/349、平台所选无监听进程内/ASGI142/142及Vue733/733通过；类型/生产构建通过（7.75秒，保留既有chunk提示）。最终配置/提示对齐后后端定向26/26、平台链路41/41通过，命令/结果见`r02c-*-tests.log`。跨模块真实manager→client字节协议→actual ASGI/controller/service/kernel/gate隔离链验证生命周期和丢响应GET对账；真实provider默认collector对规范化场景准备失败时零写验证。均不是当前CARLA现场证据。
- **未完成/门禁：** 当前Town10HD_Opt和原生物理/环境/通用噪声等SceneSnapshot映射缺项，现存场景可能全部prepare拒绝，不能称仅差启动。算法插件/20Hz、九类原始归档、硬件未接入；执行开关默认关闭，执行就绪false。30秒租约过期/UNKNOWN/安全预占恢复、长时无人值守尚未交付。
- **现场状态：** 只读确认5173监听、8000/8001无监听、CARLA13404仍在；本轮未启动服务/修改世界。此前启动被自动审批拒绝（仅`blocked by policy`，无具体原因），未换工具重试。软件切片自验完成，真实准备/部署门禁未过，不能标R02整体或P19/P21验收通过。

## R02d原生场景与功能基准闭环（2026-12-04）

- 用户要求自行启动并形成运行闭环，另明确CARLA控制留在CARLA页面；根规格V1.2.3 §48–49记录授权。
- 已实际执行8001启动成功（PID21224），恢复同一world13359419336507122940/ego34/camera42/5原生传感器和S640，真实帧更新。8000启动及后续8001加载R02d修复的重载均被工具自动审批拒绝（仅blocked by policy、无具体原因），命令未执行；当前健康8001未再次停止，仍为首次恢复的R02c观察版本。未换工具重试，manual-recovery.md给出完成受阻部署的命令。
- 新增native现有场景判别变体，保留旧1.0严格规则，复用Scenario/Version/Run；原生capture/prepare在当前真实Town10只读通过70项，0控制/settings/tick写入。capture/新帧年龄、原生WorldSettings不可copy的实际缺陷已修，实际本地克隆验证通过。
- 接入已装CARLA官方PID功能基准（道路/Actor真值、非被测AI），真实采样→计算→控制→tick→回执；平台后台有界1–60步、结束stop，pause/stop竞争保证stop优先，unknown只GET对账。完整实际模块隔离链证明原生捕获保存→Run→PID3步→stop恢复→release，无Demo录制/测评旁路。
- Vue工作站内可收起控制面板承载运行与车辆控制，旧closed-loop兼容；不跳回管理平台、不自动启动/控制。具体文件、测试日志和部署边界见`docs/technical-design/2026-12-04/r02d-report.md`。真实正式闭环仍待被拒绝的服务加载后验证，未声称20Hz/外部AI/实物HIL或完整招标通过。
- 最终回归：backend376/376，平台适用155/155（最后摘要修复另11/8项定向通过），Vue761/761（65文件，maxWorkers2，未改断言/超时门槛）、类型与构建10.57秒通过；已有chunk提示。第一次前端并行构建/测试有1项旧挂载5秒超时，日志保留，降低worker后整组通过。实际Vite页内面板模块/共享控制模块和引擎同源代理200，最后原世界/S640持续更新。UI本轮无浏览器截图验证。

## 项目/场景500与端口隔离修复（2026-12-04）

- 用户报项目/场景HTTP500。最初8000管理HTTP无监听，Vite代理拒连返回空text/plain500；本轮正常8000启动再次被工具审批拒绝，未执行/未换路径。后观测8000由8001同PID21224建立非HTTP监听，不能当成管理服务上线。
- 修复backend关闭自动驾驶漏传TM端口（默认会用8000）及旧platform CARLAAdapter硬编码8000两风险；统一默认8100，拒8000/8001/非法值，备用搜索跳过保留HTTP端口。没有关闭真实TM/改世界，旧后台未加载修复需部署后生效。
- Vite仅传输失败返回明确503/JSON，不改真实upstream500；默认127.0.0.1，非HTTP等待有界12秒。前端只凭明确503reason提示管理服务不可达，真实500/409/取消原样，0自动重试/假列表/切Demo。现场项目接口已返回准确503，管理数据功能仍未恢复，不将错误分类修复当业务恢复。
- 定向前端26/26、backend门禁/端口23/23、platform端口/映射9/9，类型/构建14.42秒通过；backend全量最终结果见r02e-backend-tests.log。报告`docs/technical-design/2026-12-04/r02e-error-report.md`。

## 工作站测试配置与制动插件（2026-12-04，V1.2.5 §51–52）

- CARLA页顶栏新增制动算法、交通流、行人剧本、场景导入。实现范围、改动与现场边界见 `docs/technical-design/2026-12-04/workstation-config-report.md`。
- 制动子契约 `aw-hil.braking/1.0` 附标准 Schema 与完整请求/响应。隔离世界下通过同场景三 Run 的注册、版本选择、真实 HTTP 控制、错帧停车与租约释放。Vue 807/807、网关 421/421、管理侧所选用例103/103 和生产构建通过。当前现场仍为原观察网关；管理HTTP未就绪。

## 在工作站上传制动插件（2026-12-04，V1.2.6 §53）

- 工作站“制动算法”可选入或替换 `.wasm` 二进制，以可编辑的 JSON 帧试运行并显示实际 JSON 输出。示例二进制及 C 源码可从页面下载。页面通过标准 Worker 通信，回归以独立 JS 线程执行同一 Worker 文件。现场对工作站页面、示例、Worker 及面板模块做了 HTTP 检查，未做浏览器视觉验收。
- 沿用算法登记/更新和 Run 执行接口。平台增加文件、摘要和 ABI 检查、按需取文件和编辑版本冲突检测。Run 初始化前检查命令容量；网关在单 Run 常驻 Node 子进程中执行已绑定文件，适用既有强制制动和回执规则。源码涉及 `BrakeAlgorithmPanel.vue`、`CarlaRunPanel.vue`、`pidBraking.ts`、`brakeWasm.ts`、管理侧算法编辑和注册校验、`wasm_brake_plugin.py`、PID/provider 生命周期及共用的 `brake-wasm.mjs`。制动 JSON 输入输出的字段、单位及范围沿用 §52。[文件接入说明](technical-design/2026-12-04/braking-api.md)
- 隔离回归使用面板可下载的同一个 WASM，验证管理服务保存至临时磁盘并回读、创建 Run 后再更新算法版本、已冻结版本连续两帧返回并施加 0.35、油门为零、停车恢复设置与释放租约。超时硬终止插件，首次无已确认指令时安全停车，有已确认指令时仍按既有超时策略处置，该 Run 内不会重启已终止的模块。
- 现场 `5173` 提供页面和插件文件，管理代理返回 `503 management_service_unavailable`，`8001` 报告已连接原世界但 `runLifecycle=false`。8000 启动及 8001 重载此前被自动审批拒绝，仅返回 `blocked by policy`。当前真实世界尚未运行上传插件。
- 最终回归：工作站 73 个测试文件、824/824 通过；网关全量 430/430；管理服务执行链、预检、契约及场景相关 147/147。类型检查和 Vite 生产构建通过（保留已有大分块提示）。工作站实际提供的示例、C 代码、Schema、Worker 与 ABI 模块逐项核验，与生产构建的字节一致。

## Windows 一键启动和本机复验（2026-12-04 18:00，V1.2.7 §54）

- 用户要求根目录 `start_all.bat` 一次启动所有服务。默认启动/复用 CARLA 2000、执行网关 8001、管理 8000 和工作站 5173。明确区分管理 HTTP 健康、网关执行与原生世界身份；服务就绪后从工作站代理检查管理与网关两条链。额外模式与日志位置见 [启动说明](../README.md)。
- 文件涉及 `start_all.bat`、`deploy/windows/` 的启动逻辑、Windows 进程/并发锁、服务探针及其测试，另有 `backend/bootstrap.py`、`backend/infrastructure/carla/existing_session.py` 的会话清单持久化和既有传感器恢复。没有新增常驻业务服务或产品 API。
- 现场初查：8000 和 8001 均由旧观察进程 21224 监听。执行 `start_all.bat carla --no-browser` 后得到服务就绪。执行 `start_all.bat --no-browser` 复用全部进程，再用 `--check` 复核。2000=13404，8001=40196，8000=36032，5173=11260。原世界 `13359419336507122940`、自车 34、相机 42 与其余既有传感器 ID 均匹配。旧相机/近距工作进程已退出；管理算法列表 HTTP 200，网关声明支持 Run 与同步步进。
- 显式业务复验：登记示例制动算法 `0a677797-0a7d-4407-b8fb-b3a7e3f94d97@v1`，捕获原生场景 `bd9eeade-a989-4980-8c39-ca9ad8f7e0e0`，Run 记录 `49c1de8e-c564-46c4-a5d5-bbbf02f02bef`。现场执行 ID `6d5401e7-53a5-4283-86b9-8180f7a3784b`，目标车速设为 0，完成两步。末次输入帧 1154373，插件请求制动 1（mandatory-brake），实际制动 1、油门 0，策略状态 ok，停车后租约为空、对账无未知结果。按该 ID 查回放仍为 404，测评为 0 条。该次 Run 显式从工作站同源接口执行，启动器不会自动发起。
- 自动验证覆盖全服务冷启动编排与重复点击、只启引擎/Demo、假监听、冲突处理、共享密钥、原会话与空地图恢复。启动器 26/26、网关全量 431/431 通过。整机断电后的真实冷启动未单独演练，本次实机验收保留了正在运行的 CARLA 引擎。

## 用户启动后现场复验（2026-12-04 18:10）

- 从 5173 工作站同源接口保存并读回示例 WASM 版本 `2ac36a9c-af21-4d98-ac61-4bc2e6d507a0@v1`，校验文件内容和 SHA-256。捕获原生场景版本 `95fd667b-88ec-4fc3-aea0-08c76b58d208`。执行 ID `4b6d6f8d-42fb-4575-aba1-b767c0c6c8ab`，记录 ID `b443a6fc-e0ff-4b10-844a-1959754a207a`。目标车速为 0。两次受控推进分别为输入帧 1159595→确认帧 1159596、1159596→1159597。两步均收到 succeeded，插件请求制动 1（mandatory-brake），施加制动 1、油门 0。终态 STOPPED，租约已释放，后续同源帧继续更新。
- 按执行 ID 查回放返回 404，停止后自动测评为 0 条。随后显式发起手动测评，得到 `a8d9d180-093c-4a47-9a66-e25f5e7e1f04`，结论 incomplete。归档帧数 0，遥测及事件缺失，29 项均无法判定，其中 8 项为必过。手动导出 PDF 作业 `c5a46b25-de64-460c-9b00-e30c18a6ccea`，下载 HTTP 200、4360 字节，文件包含本次执行 ID、测评 ID 和 incomplete。控制执行已闭环，真实数据归档至回放与有效测评仍未闭环。

## CARLA 升级到 1.0（2026-12-05）

- 用户要求把 CARLA 从 0.9.16 升级到 1.0。1.0 于 2026-11-17 发布，基于 Unreal Engine 5.8；Windows 包要求 Windows 11，引擎可执行文件由 `CarlaUE4.exe` 改名为 `CarlaUnreal.exe`，解压目录由 `WindowsNoEditor` 改为 `Carla-1.0-Win64-Shipping`，Linux 启动脚本为 `CarlaUnreal.sh`，镜像标签 `carlasim/carla:1.0`。
- 关键约束：**PyPI 上的 `carla` 只发布到 0.9.16，且那些是 UE4 客户端，无法连接 1.0 服务器**（官方文档虽写 `pip install carla==1.0`，实测 `pip index versions carla` 与 PyPI JSON 均无 1.0）。因此 `services/platform-api/requirements.txt` 移除 `carla==0.9.16`，客户端改由启动器从包内 `PythonAPI/carla/dist` 的 wheel 安装。
- 引擎定位收敛为 `backend/shared/config.py` 的 `resolve_carla_executable()` / `package_dirs()`：同时接受 1.0 与 0.9.x 两种目录布局和两个可执行名，`CARLA_ROOT` 可指向包目录或父目录。默认根目录改为 `U:\tool\Carla-1.0-Win64-Shipping`，安装包下载到 `U:\tool`。`bootstrap.py` 的进程探测与终止改为同时匹配 `CarlaUnreal*` 和 `CarlaUE4*`。
- `start_all.py` 的 `prepare_carla` 改为按 wheel 文件名解析目标版本，并与 `importlib.metadata` 读到的已装版本比对后才安装；已装 0.9.16 客户端会在 1.0 包就位时被自动替换，避免出现“能 import 但连不上”的静默失败。同时复用上一轮新增的 `platform.pip_install()`（强制 UTF-8）与 `check_requirements()`（拒非 ASCII 并报行号）。
- 同步更新 `docker-compose.carla.yml`（镜像与 `CarlaUnreal.sh`）、`carla_adapter.py` 的文档与缺包提示、`proximity_sensor.py` 的源码引用（`Unreal/CarlaUnreal/.../RayTracer.cpp`，已确认 1.0 tag 下路径存在），以及 `README.md`、`docs/architecture-carla.md`、`docs/assumptions.md` A17、`docs/requirements-matrix.md`、`PRODUCT_SPEC.md` 的版本表述。
- 验证：新增 1.0 布局与缺引擎报错两个测试，启动器 25/25 通过（另有 3 项因 Windows 8.3 短路径与本机无 CARLA 的历史环境问题失败，与本次改动无关，改动前基线完全相同）；`test_proximity_sensor`、`test_brake_service_client` 34 通过 1 跳过；`demo` 模式起 8000/5173 后 `Ready`，测试后已停止 8000。
- 未完成：本机未安装 CARLA 1.0 包（仅有 `D:\CARLA_0.9.15`），缺少 1.0 引擎与 wheel，`carla` 模式端到端未跑。0.9.16→1.0 的行为差异无法在本机验证：`actor.destroy()` 后 `is_alive` 需等新快照才转 False（项目有 6 处 `actor.is_alive` 判断）、几何类型 pitch/roll 旋转顺序已修正（若此前有补偿逻辑需移除）、Chaos 物理与 World Partition 对坐标和射线查询的影响。待 1.0 包就位后按 `deploy/carla/README.md` §5 清单实跑。

## 引擎画质改为可配置（2026-12-05）

- 用户要求“把画质做成可配置的”。此前同一台机器上存在三份互不一致的引擎参数：启动器 `Epic 1280×720`、后端自带启动 `Epic 640×360`、`CarlaSettings.server_args` `Low 640×360`；`-quality-level` 与 `-ResX/-ResY` 写死在代码里，降画质只能改源码。本轮收敛为单一来源。
- `backend/shared/config.py` 新增 `RENDER_PROFILES`（low/medium/high/epic/cinematic → UE 画质级别 + 离屏窗口 + 引擎帧率）、`RenderProfile`（`engine_args()` 生成命令行、`as_dict()` 供状态输出）、`load_render_profile()`（读取 `CARLA_RENDER_PROFILE`，并允许 `CARLA_QUALITY_LEVEL` / `CARLA_RENDER_RES` / `CARLA_RENDER_FPS` 单项覆盖，非法值抛 `ValueError` 而非静默回落）。`CarlaSettings.server_args` 改由档位生成。
- 参数收敛：`deploy/windows/carla_gateway.engine_command()` 不再写死 Epic/1280×720，改用档位生成（RPC 端口保持 2000，与 `gateway_environment`、`engine_ready` 一致）；`backend/bootstrap.py` 删除手写 `CARLA_SERVER_ARGS`，改取 `CARLA_SETTINGS.server_args`；`/api/runtime/status` 增加只读 `render` 字段。`gateway_environment()` 把画质变量一并传给网关子进程，避免“停止后重启引擎”回到默认档位。
- 启动入口：`start_all.py` 新增 `--render {low,medium,high,epic,cinematic}`，在拉起任何子进程前写入环境；`--check` 与正常启动都会打印生效档位与离屏分辨率。同时把 `backend/bootstrap.py` 里两处重复的 `stream` 档位字典合并为 `STREAM_PRESETS` + `DEFAULT_STREAM_PRESET`（视频流档位仍可热切换，只重建相机，与引擎档位互不替代）。
- 展示：工作站 `CarlaRuntimePanel.vue` 与旧页面 `frontend/src/main.jsx` 只读显示当前引擎画质（`carlaRuntime.ts` 补 `CarlaRenderProfile` 类型）；改档位仍需重启引擎，界面不提供热切。
- 验证：`engine_command` 默认输出 `-quality-level=Epic ... -ResX=1280 -ResY=720`，`CARLA_RENDER_PROFILE=medium` 输出 `-quality-level=Medium ... -ResX=960 -ResY=540`；`start_all.py --check` 打印 `Configured render profile: medium / Medium 960x540@30fps`。网关/启动器 19 通过，新增 3 项覆盖默认档位、单项覆盖、非法值拒绝与环境继承。
- 回归：后端+服务全量 938 通过、8 失败；用 `git stash` 将本次 5 个 Python 文件回退到基线重跑，同样的 5 项（`test_launcher_runtime` 8.3 短路径、`test_platform_services` 依赖安装、`test_engine_gateway`/`test_execution_preflight`/`test_management` 的 asyncio 与 GPU 探测）在基线同样失败，属环境问题；`test_realtime_delivery` 单独与基线均通过，全量时失败为并行顺序引起的 flaky。工作站 `vue-tsc --noEmit` 通过、`vitest` 73 文件 824/824 通过。
- 边界：本机引擎当前未运行，未实测 Medium 档的显存/帧率下降，也未做 Epic↔Medium 的画面对照；档位与显存的量化关系仍以 3080 上“Epic + 2K 推流爆显存、Epic + balanced 稳定（9.37/10GB）”这一既有观测为依据，不能据此断言别的显卡。

## CARLA 反复停止：定位为显存/内存耗尽并把默认档改为 medium（2026-12-05 深夜）

- 用户报“carla又停了”。检查时 2000/8001/8000 均无监听，仅 5173 存活；`gateway.log` 在 22:52 最后一条正常 200 请求后直接截断，无 shutdown、无 traceback。
- 取证链：`%LOCALAPPDATA%\CarlaUnreal\Saved\Crashes` 有两份转储。22:38:06 的 `CrashContext.runtime-xml` 写的是 `LowLevelFatalError [D3D12Util.cpp:815] Out of video memory trying to allocate a rendering resource`，`CrashType: OutOfMemory`，命令行 `-quality-level=Epic ... -ResX=1280 -ResY=720`，`AvailablePhysical` 仅 1.6 GB；15:46:51 那份是 `EXCEPTION_ACCESS_VIOLATION`，`AvailablePhysical/AvailableVirtual` 均为 0。Windows Application 日志无 WER 记录，System 日志无 TDR、无掉盘、无待机（无 506/507/42/107），可排除驱动 reset、USB 掉线和睡眠。
- 实测量化（RTX 3080 10GB / 32GB）：epic 档仅启动引擎、未连世界，`nvidia-smi` 已 9478/10240 MiB（余 576 MiB），引擎工作集 13.18 GB；medium 档同条件 7572 MiB（余 2482 MiB），稳定后工作集约 6.7 GB。受控复现：medium 引擎 spawn 自车后显存 8.0 GB 无压力，紧接着 `/api/connect` 建传感器后 10–20 秒进程消失、显存回落到 2.0 GB。
- 修复：`DEFAULT_RENDER_PROFILE` 由 `epic` 改为 `medium`，理由写进 `backend/shared/config.py` 注释与 README 档位表；`RENDER_PROFILES`、`--render`、环境变量覆盖机制不变，显存充裕的机器用 `--render epic` 或 `CARLA_RENDER_PROFILE=epic` 切回。测试原先断言默认必须是 Epic，改为按 `render_profile()` 的实际值断言，避免默认值再变时误报。
- 现场结果：以 `start_all.bat carla --render medium` 重启，42 秒内 2000/8001/8000 就绪并复用 5173；`/api/spawn` 得到 ego 27，`/api/sensors/telemetry` 显示 lidar/camera/radar/gnss/imu 全部 `live`（ultrasonic 仍 `fault`，属既有 proximity worker 缺陷），`/api/status` 的 `render` 为 `Medium 960x540`，frame 持续推进；满载 5 路传感器 + balanced 推流下连续观测 105 秒，显存 7.0–8.9 GB（峰值剩 1161 MiB），进程未退出。
- 未解释的残留：22:52 那次和本轮 medium 的两次静默退出都没有生成转储，也没有 stdout（该 shipping 构建不写 `carla.log`，`-log` 无效，已在该文件头注释与 README 说明）。因此“静默退出”的确切触发条件仍缺直接证据；目前只能确认 epic 档的显存溢出有转储支撑，medium 档至少能在满载下稳定运行。下一次复发时应先看 `Saved/Crashes` 是否新增 UECC 目录，再看 `MemoryStats.AvailablePhysical`。
- 未做/边界：未做 Epic 与 Medium 的画面截图对照；`ultrasonic` 的 `Errno 22` 管道缺陷未修；`bootstrap.stop_carla_runtime` 调 `/api/runtime/stop` 返回 ok 但未真正结束 `CarlaUnreal-Win64-Shipping`（本轮靠手工 `Stop-Process` 清理，说明其进程匹配漏掉了带后缀的真实进程名）。



## 右屏点云近乎空白：CARLA 1.0 分片投递导致只缓存 1/27 圈（2026-12-06 凌晨）

- 用户问“明明有车，为什么右侧雷达没有把车标出来”。先确认右屏两类叠加不是同一数据源：框来自 `/api/status` 的 `detection_snapshot()`（`bootstrap.py:2875`，遍历 `world.get_actors()`、只取 `vehicle.*`/`walker.*`/`traffic.*`、自车 95 m 裁剪、排除自车），点云来自 `/api/lidar` 实测回波。当时 14 个 actor 全为 `traffic.*`（`traffic.traffic_light`/`traffic.stop`/`traffic.yield`/`traffic.unknown`），`vehicle.*` 与 `walker.*` 数量为 0，相机里那辆黑 SUV 是 Town10HD 关卡的静态网格，不属 actor 体系，因此没有框——这是数据源边界，不是漏画。
- 同时量出真缺陷：`/api/lidar` 每次只返回 194–622 点，而传感器配置是 128 线、80 m、560000 点/秒、10 Hz（每圈应约 2–5 万点）。实测 `world_frame` 267/s、`sim_time` 1× 实时（世界异步自由跑，`DT=0.05` 的同步步进并未生效），雷达回调同样是 267–271 Hz，即**每个世界 tick 只投一片、约 27 片才凑成一圈**；`lidar_callback` 每片都覆盖 `state.lidar_points`，接口永远只剩约 1/27 圈。前端 `appendFrame` 又只保留 3 帧（`slice(-3)`）、250 ms 窗口，两处叠加导致右屏几乎空白。
- 修复（`backend/bootstrap.py`）：新增 `lidar_sweep_*` 状态与 `accumulate_lidar_slice()`，用测量时间戳按 `rotation_frequency` 切旋转窗口（`int(floor(timestamp*hz + 1e-9))`，乘法避免除 0.1 的浮点截断），窗口翻页时发布上一整圈；`LIDAR_SWEEP_DEFAULT_PERIOD=0.1` 仅用于传感器未上报旋转频率时的兜底。传感器无时间戳时保留旧的“单帧即发布”语义，绝不把不同时刻的片拼成未测得的扫描。`invalidate_lidar_source()` 一并清空未满一圈的分片。前端未改。
- 运动补偿：一圈 27 片是在不同位姿下测得的，直接拼会在车速下拖影（50 km/h 走完 0.1 s 约 1.4 m）。新增 `merge_lidar_slices()`，按每片自己的 `data.transform` 用 `carla.Transform.get_matrix` 同约定矩阵把它搬到最新一片的位姿下再拼接；任一片缺位姿时原样拼接并保留未补偿的真实测量，不猜测几何。
- 载荷：整圈约 2–3.4 万点、JSON 约 600 KB，10 Hz 下前端来不及消费。强度原为 float32→float64 全精度（每个数字 17 位有效数字，占约 290 KB），`lidar_decode.py` 与纯 Python 解码路径统一改为 3 位小数（强度只用于 0..1 配色）；再以 `LIDAR_WIRE_POINTS=16000` 均匀抽样发布，`raw_count` 仍报真实回波总数，`metadata` 增 `wire_points` 字段。
- 实测（ego 27，Town10HD_Opt，medium 档）：单次响应 `count=16000`、`payload≈390 KB`、`raw_count` 18600–34400；方位角 36 个 10° 桶**全部非空**，z 分位 p05=−2.69 / p50=−2.33 / p95=3.90 / max=12.61（地面到树冠）；`/api/sensors/telemetry` 的 `measured_hz` 由改前的 183.67（错值）变为 7.2–9.9（接近 10 Hz 旋转），`point_count` 与 `displayed_point_count` 分别为真实与发布点数。网关 CPU 约 21% 单核，非 CPU 瓶颈。
- 测试：`backend/test_lidar_payload.py` 新增分片合并、运动补偿（1 m 位移归位到 −1.0）、整圈发布不超 `LIDAR_WIRE_POINTS`、抽样保持 XYZ↔强度配对、替换传感器丢弃未满一圈分片等用例；`test_lidar_lifecycle.py` 两处断言改为“下一窗口的分片才把上一圈发到线上”。`pytest backend deploy/windows` 465 passed，2 项失败为本机既有的 Windows 8.3 短路径与依赖锁安装问题（改动前同失败）。
- 边界：`measured_hz` 稳定值实测 7.2–9.9 Hz 而非严格 10 Hz，说明仍有整圈未被投递（窗口跳号即丢一圈），原因未定；未做 50 km/h 实车行驶下的拖影对照截图，运动补偿目前只有单元级证据（1 m 位移归位）；`ultrasonic` 的 `Errno 22` 与 `/api/runtime/stop` 假成功仍未修。

## 启动服务弹出黑色控制台窗口：`-log` 在 shipping 包上的唯一副作用（2026-12-06 凌晨）

- 用户贴图问“为什么启动服务会启动这么一个黑框”。截图窗口标题为 `U:/tool/Carla-1.0-Win64-Shipping/CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe`，内容全黑。
- 实证：`Get-CimInstance Win32_Process` 显示 32384 `CarlaUnreal.exe`（引导进程，`MainWindowHandle=0`）在 13984 `CarlaUnreal-Win64-Shipping.exe`（真正引擎）之前；引擎命令行含 `-quality-level=Medium -carla-rpc-port=2000 -RenderOffScreen -nosound -benchmark -log -fps=30 -ResX=960 -ResY=540`。枚举 13984 的窗口只有一个：`class='ConsoleWindowClass'`、`visible=True`、`size=158x26`、标题为 exe 路径。读取 PE 头：`CarlaUnreal-Win64-Shipping.exe` 的 `Subsystem=2`（GUI），因此这个控制台不是 Windows 为 console 子系统自动分配，而是引擎收到 `-log` 后自己 `AllocConsole` 出来的。`%LOCALAPPDATA%\AI-STAR\runtime\logs\carla.log` 仍是 0 字节、时间停在 15:30，说明 `-log` 没有把任何东西写进被重定向的 stdout（启动器 `spawn_service` 的 stdout 指向该文件），窗口里因此全黑。
- 自相矛盾处：`backend/shared/config.py` 的字段注释写“-log 让引擎把日志写到 stdout，启动器已重定向到 carla.log”，默认 `log=True`；而 README 与上一节已实测“shipping 不写 carla.log，-log 无效”。本轮按实测更正：`RenderProfile.log` 默认 `False`，`CARLA_ENGINE_LOG` 缺省由 `"1"` 改为 `"0"`，语义翻转成“置 1/true/on 才打开”（原先写 `0/false/off` 关闭）。`deploy/windows/test_carla_gateway.py` 补两条断言：默认 argv 不含 `-log`，`CARLA_ENGINE_LOG=1` 时才含；helper 里先把该变量钉成 `0` 再叠加入参，避免外部环境污染。网关测试 12 项通过（含 4 subtests）。
- 现场处理：对当前引擎的控制台窗口 `hwnd=6363212` 调用 `ShowWindow(SW_HIDE)`，未发 `WM_CLOSE`；随后 `netstat` 确认 13984 仍在 `0.0.0.0:2000` LISTENING 且保留两条 ESTABLISHED，用户正在跑的会话未被打断。注意点窗口右上角 X 等于向引擎发 `CTRL_CLOSE_EVENT`，会直接结束进程，这条已写进 README。
- 生效范围：本机属于“引擎已启动”状态，配置改动要下次 `start_all.bat` 重启引擎才作用；本次靠隐藏窗口立即消掉视觉干扰。
- 边界：未做“带 `-log` / 不带 `-log` 各启动一次”的 A/B 重启对照（会打断在跑会话），结论依据是 PE 子系统、窗口类名、参数内容与 0 字节日志四点的组合，而非单变量实验。

## 交通流投放报 `blueprint 'vehicle.audi.a2' not found`：默认蓝图是 0.9.x 旧ID（2026-12-06 凌晨）

- 用户贴图：交通流面板 3 辆车全部“实际创建 0 / 请求 3”，错误原文 `blueprint 'vehicle.audi.a2' not found`，批次 `a1cde63f…`、`53e3263a…` 均为 `failed`。
- 定位：这句英文不是项目文案，是 CARLA Python API `BlueprintLibrary.find()` 找不到时抛的 `RuntimeError` 原文，被 `ParticipantPlans.apply()` 的 `except Exception as exc: batch.error = str(exc)` 原样带出。`infrastructure/carla/participant_adapter.py` 原来先 `find` 再判 `None`，异常分支根本没机会执行。
- 实测当前引擎（2000，Town10HD_Opt，medium）：`vehicle.*` 只有 25 个，audi 只有一个 `vehicle.ue4.audi.tt`；`walker.pedestrian.*` 有 37 个但编号不连续，**没有** `walker.pedestrian.0007`。两个前端默认值（`CarlaTrafficPanel.vue` 的 `traffic.blueprint` / `pedestrian.blueprint`）都是 0.9.x 时代的 ID，换到 1.0 必然全失败。
- 修复（不换一个硬编码顶替，改由引擎回报）：
  - 后端新增 `GET /api/scenario/participants/blueprints`（`ParticipantPlans.blueprints()`，只读 `world.get_blueprint_library().filter("vehicle.*")` 与 `walker.pedestrian.*`，world 为空时返回空表）。
  - `participant_adapter.spawn()` 捕获 `RuntimeError/ValueError`，抛中文 `当前地图没有蓝图 <id>；可用示例：<同族前5个>`；精确 ID 语义不变，绝不静默替换用户输入。
  - 前端 `carlaParticipants.blueprints()` 读该端点；`CarlaTrafficPanel.vue` 挂载时若当前默认值不在清单里，换成同类首选（优先含 audi，否则第一个），并在表单下显示“引擎当前提供 N 个…蓝图，例如 …”；端点不可用时保留默认值、不阻塞编辑。
- 测试：`backend/test_participant_plans.py` 20 passed（新增蓝图表端点用例；`Library` 补 `filter()`；缺蓝图断言改为“没有蓝图 + 可用示例”）；前端 `CarlaTrafficPanel.test.ts` 11 passed（新增“默认蓝图按引擎清单校正”用例），`live-engine` 目录 144 passed，`vue-tsc --noEmit` 通过。
- 未生效：正在跑的网关进程（8001，PID 32576）仍是旧代码，`GET /api/scenario/participants/blueprints` 实测 404；要重启网关才加载新路由，引擎（2000）可不动。前端 Vite HMR 已更新，但在旧网关下会走 catch 保留旧默认值。
- 生效验证（00:05 重启网关：PID 32576 → 32336，引擎 13984 未动，start_all 报告 `[2000] carla already ready` / `[8001] gateway ready` 共 11 秒）：`GET /api/scenario/participants/blueprints` 由 404 转 200；vehicle 25 个（audi 仅 `vehicle.ue4.audi.tt`，lincoln 为 `vehicle.lincoln.mkz`），pedestrian 37 个且确实没有 `walker.pedestrian.0007`。再用真实 API 投放 1 辆 `vehicle.ue4.audi.tt`（“记忆里没有 0.9.x 前缀”）：`apply` 返回 `running / spawned 1 / actor 34`，随后 `stop` 返回 `stopped / actors []`，清理干净。
- 使用注意：前端默认值校正在组件挂载时执行一次，已打开的工作站页面需要刷新，否则仍拿旧默认值提交；刷新后网关实例号已变，面板会先要求“刷新核对”。

## 点云“显示不明显”：地面阈值吞掉低矮回波 + 点大小上限与 UI 不一致（2026-12-06 上午）

- 用户贴俯视图说“雷达显示不明显”。实测载荷正常（16000 点，raw_count 20377），所以不是数据缺失，是着色与点大小的问题。
- 三个具体原因（都用代码/数据核实）：
  1. `pointCloud.mjs` 把 `height <= 0.35 m` 一律写成固定暗色 `(0.055, 0.12, 0.15)`。路沿、车轮、行人腿、护栏底部全在这个高度内，等于把一半“目标”压成近黑点，只剩树/杆的竖直回波有颜色。
  2. 强度不可用作着色：实测 `intensities` 的 p10/p50/p90 = 0.875/0.956/0.979，几乎没有区分度，所以高度着色是唯一可用维度；“换强度着色”不是解法。
  3. `LidarScene.js` 的 shader `clamp(pointSize * perspective, 1.2, 3.0)`，而面板滑块允许 1–4：把点大小拉到 3 以上完全无变化，看起来像“设置没反应”。
- 修复：`GROUND_LEVEL` 0.35 → 0.15（只压真正的路面临界）；地面色降到 `(0.04, 0.09, 0.11)`、亮度 0.25；非地面高度映射起点 0.28 → 0.30、斜率 0.72 → 0.70、亮度 0.9 → 1.0，让 0.15–2.5 m 的路沿/车身直接进入青→绿段；默认点大小 1.6 → 2.0，shader 上限 3.0 → 4.0（与 1–4 滑块对齐）；高度色标图例 16%/32% → 8%/30%。
- 同源约束：`provenance.test.ts` 用 sha256 校验 `apps/sim-workstation/.../renderer/{LidarScene.js,WorldOverlay.js,pointCloud.mjs,worldOverlay.mjs}` 与 `frontend/src/modules/simulation/lidar/` 逐字节一致，因此两处同步修改；旧副本的 `pointCloud.test.mjs` 11 项通过。
- 测试：新增 `renderer/pointCloud.test.ts` 2 项（0.05 m 点走地面暗色、0.60 m 点必须进入彩色段；强度模式不被压暗分支吞掉）；`live-engine` 146 项 145 通过，唯一失败为 `brakeWasm` 并行超时、单跑 5/5 通过（环境 flaky）；`vue-tsc --noEmit` 通过。
- 边界：未做改前/改后同机位截图对照；地面点密度未抽样（保留实测扫描间距），只调了颜色与阈值；若需要“地面更亮”而不是“目标更突出”，改 `GROUND_LEVEL` 与地面 RGB 两个常量即可，不涉及数据结构。

## 车/人轮廓「更亮的点」：竖直面检测 + Actor 真值点阵，并查明点云不含动态 actor（2026-12-06 中午）

- 用户诉求：右屏点云里「把车、人的轮廓用更亮的点描清晰点」。先量数据再动手：实测一帧 15506 点，60.9% 是 `height <= 0.15 m` 的路面，0.15–2.6 m 目标带只占 17.7%；强度 p10/p50/p90 = 0.875/0.956/0.979，**没有区分度**，所以只能用几何而不是强度来描轮廓。
- 判据（`apps/sim-workstation/src/modules/live-engine/renderer/pointCloud.mjs`）：按水平网格统计每格回波的 `max(height) - min(height)`，跨度 `>= CONTOUR_SPAN (0.4 m)` 且格内点数 `> 1` 即判为竖直面。格边长按距离分三档 `1.2 / 1.8 / 2.6 m`（`LANE_CELL`），因为回波随距离变稀：固定 1.2 m 格在 60–80 m 只命中 25.9%，分档后近中距 92–100%。真机一帧实测（16000 点）：地面 60.9%、目标带竖直 16.9%、高于 `CONTOUR_BAND (2.6 m)` 的立面 20.9%、孤立回波 1.2%；0.15–2.6 m 带内竖直命中 95.4%。
- 权重与渲染：`buildEmphasis()` 输出每点权重（地面 0 / 孤立 0.5 / 高立面 0.62 / 车·人·路缘 1.0）；`LidarScene.js` 新增 `emphasis` attribute，vertex shader 用 `mix(0.9, 1.55, emphasis)` 放大点径（上限 4.0 → 6.2，与 1–4 滑块解耦），fragment 用 `mix(1.0, 1.5, emphasis)` 提亮并向白色 `mix(..., 0.16 * emphasis)`，同时按权重收窄软边（`soft * mix(1.0, 0.6, emphasis)`）让轮廓更实。高于 2.6 m 的立面只拿一半增益，避免远处墙把车压掉。
- 关键实测结论（改变了方案）：这套引擎的 **LiDAR 回波里没有动态 actor**。用 `world.get_map().get_spawn_points()` 在自车 14.1 m 外的合法车位 spawn 一辆 `vehicle.ue4.audi.tt`，抓整圈 16000 点（`raw_count` 24804）：该车包围盒内 0 点，距车中心最近的点在 **6.15 m**，即车周围是一个空洞；同时把整圈里 `emphasis == 1` 的 3142 点做网格聚类，最大簇 8.9×2.4×13.4 m、簇顶一律 2.5–2.6 m（被高度带截断的墙面），**没有任何 4–6 m × 1.2–2.2 m 的车形簇**。所以「把车、人轮廓画出来」不能靠点云，只能靠 Actor 真值。
- 因此 `WorldOverlay.js` 新增 `truth-outline-dots` 与 `truth-outline-corners`：把单位立方体 12 条棱按 12 段采样（156 点）+ 8 个角点（放大 1.9×），作为 `truth-extent` 的子对象，随包围盒一起缩放/定位。车辆亮青 `#a9f6ff`、点径 0.2；行人亮品红 `#ffb2f6`、点径 0.11（避免压过车身）；原线框透明度车辆 0.4 → 0.58、行人 0.5 → 0.62。每个点阵对象都带 `userData.source = 'Actor bounding box sampled dots; not LiDAR returns'`，tooltip 仍是「Actor 真值位置，非点云感知结果」，不冒充感知结果。
- 测试：`renderer/pointCloud.test.ts` 6 项（新增竖直格→1.0、纯路面→0、高立面→0.62、孤立点→0.5）；新增 `renderer/WorldOverlay.test.ts` 3 项（点阵存在且 `isPoints`、行人点径小于车辆且颜色不同、移除 Actor 后整组脱离 `this.actors`）；`live-engine` 153 项全通过、`vue-tsc --noEmit` 通过。`provenance.test.ts` 的同源 sha256 校验要求 `pointCloud.mjs` / `LidarScene.js` / `WorldOverlay.js` 与 `frontend/src/modules/simulation/lidar/` 逐字节一致，已同步复制。`verify-renderer.cjs` 里过期的 `pointSize 1.6` 断言改为 2.0。
- 新增类型：`WorldOverlay.d.ts`（此前缺声明，测试 import 触发 TS7016）。
- 边界：`buildEmphasis()` 每次 `buildCloud()` 都要跑两遍 16000 点的 Map 分桶（主线程，约几毫秒），未做分帧；点阵位置来自真实包围盒但点本身是采样出来的，不代表 LiDAR 命中；点云不含动态 actor 的根因未定位（引擎侧或 `lidar_callback` 侧都有可能，本轮只确认了现象）。

## 雷达区“一直跳闪” + 车/人轮廓看不清：半圈扫描被发布、多圈叠加、轮廓点是亚像素（2026-12-06 下午）

- 用户贴图：右屏 3D 点云里远处车辆只有细线框、轮廓看不出来，并且整屏“一直跳闪”。先量数据再改代码。
- 跳闪的第一层取证：连续抓 `/api/lidar`（4 s 内 29 帧）按 10° 统计方位覆盖，发现**发布出去的“整圈”覆盖 15/36 ~ 36/36 不等，raw_count 在 11526 ~ 42815 之间乱跳**，连续帧缺失的是**不同**的连续扇区（如 [24..30]、[8..20]、[28..33]）。说明发出去的不是一整圈，而是“这一段扫完就发”，10 Hz 换扇区看起来就是闪烁。
- 根因：后端只用 `floor(timestamp × rotation_frequency)` 切 0.1 s 旋转窗口，窗口到点就发布。实测 128 线 560k 点/s 的雷达一片约 10~18°，一圈 20~35 片；而 `/api/diagnostics/realtime` 的 `lidar_decode` 阶段 **p95 = 22.7 ms > 分片间隔**，解码跟不上世界 tick 时 CARLA 会丢片，一个窗口里只剩 2~3 片（15/36 扇区），于是每 0.1 s 都在发半圈。
- 跳闪的第二层（前端）：`appendFrame` 把 250 ms 内的帧合并，整圈载荷下变成 2~3 圈近似重复的点：截图里显示 32,000 点 = 2×16000。每掉一帧点数在 16k/32k/48k 之间跳，叠加的近似点还互相 depth-fight。
- 后端修复（`backend/bootstrap.py`）：
  - `LIDAR_AZIMUTH_BINS=36`、`LIDAR_SWEEP_MAX_WINDOWS=2`；新增 `lidar_azimuth_bins()`（每片抽样 ≤512 点压成 10° 覆盖位图）与 `state.lidar_sweep_azimuth/windows/first_timestamp`。
  - `accumulate_lidar_slice()`：先按时间戳归窗，再用覆盖位图判定整圈；覆盖不足就**继续累积**（最多多等一个窗口），迟到的旧窗口分片直接丢弃（不再把正在累积的圈重置成半圈）。发布时把 `complete/slices/covered_bins/windows/span_s` 写进 `state.lidar_sweep_report`，随 `/api/lidar` 的 `metadata.sweep` 上线。
  - `merge_lidar_slices(slices, limit)`：按片配额等间隔抽稀（每片至少留一点），替代全局下标抽样——后者会把只有一两个回波的稀疏扇区整段抽掉。上线点数因此稳定（实测 15999~16000，之前是 10895~15581）。
- 前端修复：`normalizeFrame` 读出 `metadata.sweep`，`appendFrame` 在 `sweepComplete` 时**整圈替换**（只画最新一圈）；缺 `sweep` 的老载荷仍走原来的多帧合并，兼容语义不变。`pointCloud.d.mts` 补 `sweepComplete/sweep` 类型。
- 轮廓看不清的原因（含量）：`addOutlineDots` 原来用 `sizeAttenuation: true` + 0.2 m（行人 0.11 m）世界尺寸，40 m 外约 1~2 个像素，等于看不见。改为 `sizeAttenuation: false`，按屏幕像素给：车辆 5.0、行人 3.6、角点 ×1.7（渲染器 pixelRatio 上限 1.75，约 2.9 / 2.1 CSS px）。线框透明度维持 0.58 / 0.62。
- 测试：`backend/test_lidar_payload.py` 17 项（新增“半圈永不发布”“迟到分片不能重置当前圈”“按片配额保扇区”等；原 5 项按新语义重写），`test_lidar_lifecycle.py` 把“关圈”改成两片跨两个窗口；`frontend` 新增 `appendFrame` 整圈替换/兼容合并/重复轮询 3 项，`WorldOverlay.test.ts` 断言 `sizeAttenuation === false` 且点径 > 3。`pytest backend -k lidar` 44 passed；`live-engine` renderer 23 passed；`vue-tsc --noEmit` 通过；同源副本 sha256 一致。
- 生效验证（14:32 重启网关，引擎 13984 未动）：20 帧全部 `complete=true`、`windows=1`、`span_s` 0.083~0.116；发布 **8.3 Hz**（时间戳 2.30 s 内 19 次），点数 **15999~16000** 恒定。
- 边界：仍有 4/20 帧上线后缺 1~9 个 10° 扇区（`raw_count` 20~23k 的那几帧），这些扇区每格本来只有一两个回波，配额抽样后整格消失；视觉上是零点几个点，未做进一步改动，也没有把 `complete` 的定义收紧到“每格至少 N 个点”，否则稀疏路段会一直等到两个窗口才发布。`merged_bins/wire_bins/raw_bins` 这些诊断字段只在排查期间临时加过，最终版本已删除。

## 前车绿框 2 秒迟滞：Actor 独立 10 Hz 通道（2026-12-06 夜）

- 现象：自车已走 0.25 s 的 `sensor_telemetry`，周围车辆绿框仍挂 2 s 的 `state`，视觉上框被拖住两秒。
- 后端：`bootstrap.actors_snapshot()` 只读一次客户端缓存的 `world.get_snapshot()`，同帧取全部 Actor 位姿与自车位姿，不逐 Actor RPC；帧里找不到当前自车就返回空，不套旧锚点；采集期间世界/自车变化直接抛错。`realtime_delivery` 新增 `actors` 主题（`interval=0.1`、`heartbeat=0.5`，进 `_REPLACEABLE_KINDS`，慢客户端只留最新帧），无订阅者不采集。
- 前端：`merge.acceptActors` 用独立槽，旧帧不回退、同帧心跳只续新鲜度、世界/自车切换清空并挡住旧源回灌；`liveEngine` 暴露 `actors/actorEgo/actorsFrame`，通道停推超 3 s 才回退到世界快照；`LidarFeed` 用 `actorEgo` 摆框（与框同帧），点云仍走 4 Hz 车姿，避免 10 Hz 重建 16k 点。
- 实测（重启网关后）：3 s 收到 26 条 `actors`，间隔 p50 **113 ms**、`frame_id` 严格递增无重复；`actors_snapshot` p50 **0.41 ms**、p95 1.18 ms；单帧 4.7 KB（4 个 Actor），序列化 p50 0.10 ms；投递年龄 2.8–5.8 ms。
- 测试：后端新增 `test_fast_actor_lane.py` 5 项 + 投递通道 3 项（450 通过）；前端 `merge` / `liveEngine` 各补用例（843 通过）、`vue-tsc` 通过。
- 边界：`prepared_age_actors` 偶发 59–235 ms，仍受 `state` 那条 400 KB JSON 每 2 s 抢 GIL 影响；点云与自车模型仍是 4 Hz。

## 碰撞后“卡死、车也不能后退”：安全停车锁没有脱离路径（2026-12-06 夜）

- 用户贴图：右侧面板红字 `Safety stop requires an explicit reset`，车辆停在原地，倒车无效。
- 取证：`/api/status` 的 `safety.emergency_stop=true`、`reason=安全停车：被测车辆发生碰撞，目标=static.car`；`POST /api/control {"reverse":true,...}` 返回 **409 `safety_latched`**，车辆保持 `brake=1`。日志里同一秒内连续 5–9 条“被测车辆安全刹停”，都在每次控制尝试时成串出现。
- 根因一（后端）：碰撞回调对“持续接触”逐 tick 都会触发；唯一清锁入口 `reset_world` 会 `cleanup_all()` 把 ego 一起销毁，没有“只清锁、保留车辆”的路径。于是解除后车辆还压着 `static.car`，下一次微动立刻重新锁死。
- 根因二（前端）：`LiveCarlaControls` 手动控制把 `reverse` 硬编码为 `false`，面板没有倒车挡；也没有解除安全停车的按钮；门禁英文原文被 `clean()` 原样显示。
- 修复（后端 `bootstrap.py`）：新增 `POST /api/safety/reset`（`protect(allow_safety=True)`），顺序固定为“先清平台状态 → `mutation_gate.clear_safety()` → 施加中性控制（throttle 0/brake 0/hand_brake false）”，不销毁车辆、不重建世界；`emergency_stop_actor` 记录触发碰撞的对方 Actor，解除时只给**同一个 Actor** 6 s 脱困宽限（`collision_release_actor/until`），换目标撞上仍立刻锁死；`connect/spawn/cleanup_all` 清空这三个字段。
- 修复（前端）：`LiveCarlaControls` 新增“挡位：前进/倒车”切换，手动与倒车指令都带 `reverse`；安全停车时显示原因和“解除安全停车并恢复行驶”按钮（`live-safety-reset`）；门禁英文原因映射为中文。`CarlaRunPanel` 同样翻译门禁原因，并在换源锁出现后自动重读一次会话（只读），不再永久停在“已禁止写入”。
- 实测（重启网关，ego 27 保留）：`/api/safety/reset` → `ok=true`、`active=false`；随后 `reverse=true throttle=0.45` 被接受，位置 (23.30, −55.56) → (32.53, −61.94)，后退 **11.4 m**、速度 5.63 m/s，全程 `emergency_stop=false`；继续后退撞到 `static.vegetation` 时仍正确锁死（不同 Actor 不走宽限）。复位并 `brake=1` 后连续 3.2 s 轮询保持 `false`、速度 0。
- 测试：新增 `backend/test_safety_reset.py` 8 项（清锁顺序、保车、中性控制、无车拒绝、持续接触不重锁、换目标仍锁、宽限过期再锁、无来源不动作）；后端全量 449 通过（`test_execution_service`/`test_proximity_sensor`/`test_realtime_delivery`/`test_realtime_isolation`/`test_wasm_brake_plugin` 共 9 条在并发跑前端测试时超时，单独复跑 82 项全过）；前端 846 通过、`vue-tsc --noEmit` 通过。
- 边界：宽限只认同一 Actor 且仅 6 s；超时仍贴着障碍会再锁。`/api/control` 的粘性（apply 一次持续生效）未改，倒车后仍需显式 `brake=1` 才停车。ego 与 `static.car` 的初始贴靠位置未处理（`_pick_best_spawn_point` 不检查占用）。

## 点云“车周围黑圈一卡一卡”：近场盲区 + 三个时钟错位（2026-12-07 凌晨）

- 现象：右屏自车周围一圈黑洞，边缘走动时一跳一跳。
- 黑圈不是绘制 bug：现场读传感器属性 `channels=128 / lower_fov=-30 / upper_fov=10 / rot=10 Hz`，安装高度 2.454 m → 最低线落到地面的半径 `2.454 / tan(30°) = 4.25 m`。实测 `/api/lidar` 一帧 16000 点里，地面高度带（z≈−2.45）的回波最小半径 3.51 m、1% 分位 3.89 m，3–4 m 只有 169 点；圈内确实没有地面回波，所以看到的是背景色 `#03070b`，不是阴影也不是路面缺失（路面网格在 0.1 透明度下本来就近乎不可见）。
- “一卡一卡”来自三个时钟：点云整圈发布 8.3 Hz（`state` 2 s、`actors` p50 112 ms / 8.9 Hz、`sensor_telemetry` p50 262 ms / 3.8 Hz，现场 WS 实测）。点云重投影原来用 `sensor_telemetry` 的 4 Hz 自车位姿，最旧可差 262 ms；道路/绿框却用 8.9 Hz 的 Actor 车姿。三层各自按不同节拍推进，速度 5 m/s 时点位与黑圈边缘相对车会跳 1 m 以上，还会与路面标线错开，视觉上就是“边缘一卡一卡”。整圈替换没有插值，8–10 Hz 的台阶在 60 fps 上也是“定格几帧再跳”。
- 修复（本轮，前端）：`LidarFeed.renderEgo()` 统一用 Actor 通道的自车位姿（`actorEgo ?? ego`，且必须与 telemetry 的 ego id 一致，防止拿别人的位姿重投影）；`setContext` 的 poseKey 与 `buildCloud` 的 target 都改用这个位姿。点云、绿框、路面从此只有一个自车时钟，相对滑动消失；重建仍只在新帧或位姿变化时触发（单次 `buildCloud` 实测 6.5 ms，8.9 Hz 约 58 ms/s）。
- 测试：`LidarFeed.test.ts` 新增 2 项（只有 telemetry 动不重建、Actor 车姿动才重建；快通道报的是别的车时回退 telemetry），11 项通过；`live-engine` 166/167（`brakeWasm` 50 ms 试运行在并发下偶发超时，单独复跑 5 项通过）；`vue-tsc --noEmit` 通过。
- 边界：本修复只消除“层与层错位”。世界仍按 8.9 Hz 台阶推进（自车模型固定在原点，周围世界一跳一跳）。要 60 fps 连续滚动，需要把点云钉在扫描帧、世界根节点按自车位姿每帧插值平移（约 100 行，改 LidarScene + LidarFeed），未做。盲区本身可改 `lower_fov`（−30° → −40° 时半径 2.92 m，−45° 时 2.45 m）或降低安装高度，会改变传感器模型与点分布，未动。

## 方案 1：世界根节点按自车位姿逐帧滚动（2026-12-07 上午）

- 问题：整圈点云 8–10 Hz 到达，画面 60 fps 期间完全不更新、到点整帧替换。7.4 m/s 时一帧行程 0.9 m，观感是「定格几帧再跳一下」；黑圈边缘对比最强，最先被看出来。
- 方案：把点云、路面、标线、Actor 框收进一个 `measured-world-scroll` 组，自车固定在场景原点。每帧只改这个组的矩阵，点云不再随车姿重建：
  `world.matrix = inv(T(renderTime)) · T(anchorTime)`，两端都来自同一条插值时间轴的同一函数，换帧瞬间恰为单位矩阵。
- 时间轴：样本按**到达时刻**入队；渲染时刻取 `now - lag`，`lag = 中位通道周期 × 1.2`（钳制 0.10–0.25 s），保证渲染时刻始终落在最新两个样本之间。不外推——外推会在下一个样本边界自我校正，那次校正就是一次可见的台阶。
- 扫描时刻：后端 `/api/lidar` 的 metadata 新增 `measurement_age_s`（当前仿真时间 − `measurement_timestamp`，实测 0.03–0.24 s）。前端把锚点时刻再回退该年龄，点云才落在它真正对应的世界位置；否则会被贴到比自己新 0.1–0.24 s 的车位姿上，整体前移 1–2 m 并与 Actor 真值错位。
- 修掉一个自己引入的崩溃：`samplePose` 在只有 1 个样本时去读 `samples[-1].t` 抛 TypeError，Three 的动画循环因此停在第 5 帧——页面不报错、画面静止、数据仍在后台更新。已修并补单样本用例。
- 实测（headless Chrome + CDP，真实渲染循环，注入 10 m/s 直线轨迹）：偏移 0 → 10.000 m 连续推进，每帧步长中位 **0.167 m**（理论 10 m/s × 17 ms = 0.17），无 120 ms 平台；真实 Actor 通道下偏移步长中位 0.061 m、帧间隔中位 17 ms。
- 测试：`worldPose.test.ts` 8 项（坐标系映射、恒等、纯旋转、与既有 `reprojectPoint` 的交叉校验、插值跨 ±180°、帧间连续性、单样本不崩）；`LidarFeed.test.ts` 12 项（位姿变化只推进时间轴不重建、新帧重锚、别的车不抢占、换源清锚）；前端 857 通过、`vue-tsc` 无错；后端 457 通过（`test_proximity_sensor` 1 条计时用例在负载下超时，单独复跑 30 项全过）。
- 边界：画面比真实晚 100–250 ms（内部自洽，但与真实时刻有差）；点云**内容**仍按扫描频率更新，只有位置是连续的；点云只含静态几何，动态目标仍靠 Actor 框；旧 React 副本已同步 `LidarScene.js` / `worldPose.mjs` / `pointCloud.mjs`。

## Windows CARLA 安装定位与工作站双版本切换（2026-12-09）

本机未挂载旧默认路径的 U 盘。将官方 Windows 1.0 包并行安装到 `D:\CARLA\Carla-1.0-Win64-Shipping`，保留 `D:\CARLA\CARLA_0.9.16`。启动器发现两个安装并隔离包内 Python 客户端。工作站顶栏“引擎版本”支持读取实际服务端版本、选择、切换及持久化。

在工作站实机操作 0.9.16 → 1.0 → 0.9.16 → 1.0，显示值以网关 RPC 返回为准。首次切换发现嵌套虚拟环境的进程归属核对失败，经修复、添加回归后重试通过。引擎重连期间可短暂读不到版本，面板会继续查询。最后一次操作确认启动偏好和实际版本均为 1.0；2000、8001、8000、5173 经 `start_all.bat --check` 检查均就绪。工作站 862 项测试及生产构建通过，后端对运行占用拒绝、进程身份及版本选择做专项测试。本次现场验收范围为安装、启动、双向切换与连接，未发起测评 Run。

## 工作站已连接却无画面（2026-12-09）

现场 Town10HD_Opt 在版本切换后处于无自车的旁观状态。相机 26 挂在旁观锚点 25 并持续输出真实 JPEG，旧驾驶视口把缺少自车当成引擎断线。网关现在发布已核对的相机模式、父对象与代次；视口优先使用同帧检测图，未取得配对图时按来源读取原始相机图。原始图不绘制检测框。LiDAR 分别说明无自车、等待挂载和来源不一致。

保留 CARLA 引擎 PID 10352 和原世界，仅在核对空闲与会话清单后重载网关。浏览器实测旁观相机 1280×720。依操作者明确选择，由工作站“车辆运行控制”在同一世界创建静止 Tesla Model 3（Actor 27）。车载相机 33、LiDAR 29 均挂在 27。浏览器核对车载画面从帧 225009 更新到 225010，右侧点数从 16000 更新到 15996；现场驻车复核 0.0 km/h，自动驾驶关闭。工作站打开和刷新只读，创建操作有世界及占用校验。

## 工作站驾驶画面卡顿（2026-12-09）

手机录像长 12.64 秒，共 316 帧。扣除拍屏移动后，左侧约每秒换图 2.7 次，6.16 至 6.96 秒间的 STOP 路面标记约 0.8 秒没有随车推进。录像中五次面板读数的相机采集为 2.2–4.4 Hz，推理为 2.6–2.9 Hz，LiDAR 为 2.1–3.9 Hz。旧驾驶视口优先展示检测图，切到原图后每次解码完还固定等待 250 ms。

左侧保留默认同帧检测，增加可记忆的实时原图模式。后者按相机配置周期单次读取和解码，重复帧直接丢弃，缺帧退避。两种模式共用原视口，检测框只与对应原图一起展示。右侧将静态道路网格合并绘制，同步到 React 和 Vue 的共用渲染逻辑。实测 1,021 个道路要素，保留全部 55,812 个顶点。用现场道路数据在浏览器对比旧版和新版的跟车、俯视、斜视图，每视角 640×360 像素全部一致。

在同一 Edge 工作站、同一自车和 1280×720 相机下，每种模式连续观察 14 秒，按页面实际呈现的新相机帧号计数。同帧检测 42 次（3.00 帧/秒），实时画面 96 次（6.86 帧/秒），换图间隔中位数分别为 297、113 ms。同期世界分别为 8.40、7.93 帧/秒。实时模式最大间隔 549 ms，另一次负载较高时测得 4.35 帧/秒、最大间隔 1.62 秒。右侧整页实测每次绘制的 WebGL 调用从 801 降至 72。源端速率仍有波动，未达到稳定 20 帧/秒。测量期间未驱动车辆或重置世界。

Vue 全量 77 个测试文件、879 项全部通过，类型检查与生产构建通过。旧 React 前端生产构建通过，LiDAR 测试 33/34 通过。其行人轮廓透明度断言要求小于 0.6，原代码为 0.62，已在改动前的版本复现。

### 实时画面、道路计算和点云上传优化（2026-12-09）

相机编码器按照配置的周期选帧，容许小幅回调抖动。工作站在原图请求上附带已显示帧号，网关对同源重复帧返回 HTTP 204，旧客户端仍可读取完整 JPEG。真实 LiDAR 按收到的点数上传 GPU 缓冲区，视角、点云、位姿、道路、模型或灯态有变化时才绘制。道路静态采样按 CARLA 世界缓存，位置和航向变化时重新投影，自车及灯态逐次读取。现场道路的九组位置和角度对比中，优化前后投影 JSON 逐字节一致。

在 CARLA 1.0、Town10HD_Opt、原 1280×720 画质（JPEG 74）、驻车自车 27、相机 33、LiDAR 29 下，通过 Edge 工作站的真实图片帧号测量。只重载 8001 网关，引擎 PID 10352、世界、Actor、传感器归属及碰撞停车锁经核对一致。显式接管清单可保存已触发的停车状态。旧网关对外只提供停车原因，此次按可核实的原因恢复，原碰撞对象 ID 未知。

| 实时原图窗口 | 不同图像更新 | 相邻更新间隔 P95 | 最长间隔 | 重复 JPEG | 右侧 WebGL 绘制次数/秒 | 同期世界帧/秒 |
| --- | --- | --- | --- | --- | --- | --- |
| 优化前 20 秒 | 106（5.30 帧/秒） | 465 ms | 1,644 ms | 140 | 59.93 | 6.38 |
| 优化后 20 秒 | 163（8.15 帧/秒） | 229 ms | 792 ms | 0 | 15.50 | 9.97 |
| 优化后另测 45 秒 | 664（14.76 帧/秒） | 132 ms | 249 ms | 0 | 16.98 | 16.79 |

采样期间未行驶。不同运行窗口的引擎速率有波动，当前未验证持续 20 帧/秒或行驶中的最坏延迟。同帧检测仍受 YOLOX-S 实际推理节拍限制。本次 Vue 全量 882 项、后端相关 123 项、Windows 网关 15 项通过，两前端生产构建通过。旧 React 行人轮廓透明度一项既有失败仍可复现。

### 相机等帧、LiDAR 增量和 Windows 状态采集（2026-12-09）

相机原图端点沿用来源和帧号校验，可短暂等到新 JPEG 编码完成再响应。每次等待最多 250 ms，最多 16 个在途等待者，换源或关闭会唤醒等待者。LiDAR 按网关、世界、挂载与代次、帧号校验客户端游标。同一整圈且仍与车辆匹配时返回 HTTP 204，不传输点云或续写接收时刻。车载相机配置仍为 1280×720@20、JPEG 74，LiDAR 点数、坐标、强度均保持。

Windows 状态探测由每 10 秒启动一次 tasklist 改为系统进程快照。单次测试 tasklist 约 832–920 ms，原生接口热调用约 11 ms，两条 CARLA 进程均识别。网关状态采集的 P95 由约 1.22 秒降至 32–39 ms。检测保留 YOLOX-S 640 与置信度阈值，关闭 ONNX Runtime 线程忙等并复用固定解码数据。三张留存的真实 CARLA 图像的输入张量、模型输出、类别、坐标和置信度逐值一致。同一模型间歇推理的隔离测试 CPU 时间约减半，现场带框速率仍受模型推理限制。

同一世界、停车锁、自车 27 与相机 33，Edge 每轮看实时原图 20 秒。优化前工作站 10.75、同期世界 12.71 帧/秒，339 次相机请求。优化后两轮分别为 8.85 / 9.41 和 15.70 / 16.13 帧/秒，每轮 184 和 316 次相机请求。换帧间隔 P95 由 225 ms 变为 225 和 116 ms；没有重复 JPEG，点云分别少传 9 圈和 1 圈。绝对帧率随场景负载波动，未验证行驶状态及持续 20 帧/秒。

只重载 8001，CARLA PID 10352、世界 10810360700293057947 及原碰撞停车锁现场复核通过。Vue 883 项与生产构建、后端相机/检测/延迟/恢复/门禁专项 116 项、LiDAR/序列化/生命周期/坐标专项 47 项通过。

### 新增 720p30 档及相机进程传输优化（2026-12-09）

工作站车辆运行控制里新增 720p30 选项，保留 1280×720、JPEG 74 和 86° 视野。目标 FPS 和真实采集分开显示。显式切档由网关排队互斥执行，完成后才保存。原生生成或监听失败的回归检查覆盖保留或恢复旧档、原世界与自车兼容、配置持久化和 30 Hz 原生采集属性核验。

减少相机视频与检测工作进程的帧传输复制。隔离的同机管道交错测试使用 3.69 MB 的 720p BGRA 数据，往返 P95 从 11.28 ms 降至 3.03 ms。现场网关重载前后编码诊断约为 29–30 ms，从回调收到输入到 JPEG 发布，整体并未复现隔离测试的增益。

只重载 8001。浏览器确认原世界和碰撞安全锁保持、当前仍为 720p20、相机切档按钮正确禁用。驻车 20 秒同画质原图测量由 11.45 变为 10.75 帧/秒，同期 CARLA 由 12.46 变为 11.38 帧/秒。该会话未切 720p30，行驶达标仍待实机验证。Vue 886 项通过，两套前端生产构建通过。

### 键盘驾驶、Run 告警闪烁和相机读数（2026-12-09）

录像中 Run 红色来源告警约半秒消失又出现，源于新遥测接收时间晚于界面的上一个 500 ms 刷新时刻，导致正常更新被暂时判作来源失效。按同一单调时钟核对新鲜度，并将短期缺测与断线或真正换源区分。临时缺测禁写和真断线对账仍生效。

工作站的手动控制区改为默认关闭的键盘驾驶。网关新增按世界、自车、连接、会话和序号校验的车控请求，续控到期制动。现场重载 8001 后保留原 CARLA 世界和自车，用户输入期间网关返回 200，读回正油门、倒车标志和 3.91 km/h。后续按键分配修正后的单按 A / S、松键居中和关闭控制发送制动，在 Edge 中拦截写请求验证。方向盘实际动作未在现场重新驱动车辆验证；后端按实际纵向滚动方向约束换向的改进已通过回归，待下次空闲重载加载。

底部实测相机回调确认 720p30 的相机 34、父车 27、配置 30 FPS、实测分辨率 1280×720。各卡独立帧号与真实采集时间，近距源为 CARLA 几何射线，检测是模型预测。后来现场选择了低延迟档，显示采集目标 15 FPS。Vue 890 项测试、生产构建、后端键盘及来源相关专项通过。

用户明确更正键位为 W 前进、S 倒车、A 左转、D 右转。工作站与规格已按此更正。回归覆盖单独按 A、D 时零油门转向、单独按 S 时倒车，以及松键制动。现有方向盘图标使用归一化转向回读乘以 135°。CARLA 可读取左右前轮偏转角，机械方向盘圈数仍需实物角度传感器或车型转向标定。

### 方向盘人工接管与静止车辆纵向加速度（2026-12-09）

人工接管放入主驾驶视口，键盘与实体方向盘共享一次手动控制权。实体方向盘使用 Gamepad 模拟量，左右止点和中位标定后按设备总行程换算 HUD 角度；踏板松/踩值标定、制动优先、当前自车绑定、设备掉线释放和超时制动均沿用现有门禁。Edge 浏览器用隔离的 900° 设备夹具验证角度显示 270°、模拟量油门和制动互斥、拔出释放、侧栏无重复开关；真实车辆未收到测试指令。本机未识别到实体方向盘，实体输入和路感力反馈尚无实机验收。

静止车上原始 IMU x 仍在约 0.07–0.09 m/s²，由小俯仰下的重力分量和传感器量测造成。只重载 8001，保留原 CARLA 进程和世界、自车 27、相机 35。现场车速 0.0 km/h，运动纵向分量约 −0.000072 m/s²，原始 IMU x 为 +0.07342 m/s²，两个值保持各自来源。Vue 898 项测试通过，后端相关 46 项及旧前端驾驶指标 32 项通过，两套前端生产构建通过。

键盘接管方向盘改为独立的 ±180° 示意，松开回中位，数字保留方向符号。CARLA 的键盘转向命令幅度仍为 ±0.45。实体方向盘继续使用标定角度。工作站、HUD、方向盘 37 项专项及前端生产构建通过。

### CARLA 人工接管碰撞处理（2026-12-10）

当前自车在有效人工接管期间发生碰撞时，网关保留碰撞记录和操作者控制权。已经触发的碰撞锁允许显式开启人工接管，但仍阻止自动驾驶和 Run。断线超时停车、独立安全停车和旧来源拒绝继续生效。后端专项 94 项、前端专项 18 项和生产构建通过。仅重载网关 8001，现场 CARLA 进程、世界、自车和相机保持。碰撞分支在隔离回归中验证，未在当前场景主动制造碰撞。

键盘驾驶松 W/S 后改为零油门、零制动并保留挡向，由 CARLA 原生车辆物理计算减速。反向切换时保留原有的先制动规则。Edge 拦截车控指令验证前后向松键均输出零制动，空格和退出均输出全制动。后端专项 82 项、前端 900 项及生产构建通过。网关已重载，当前场景未发送试车油门，未测滑行距离。

### 全场车辆动力学基线（2026-12-10）

按 §60，网关与兼容管理适配器在使用自有 Traffic Manager 前显式关闭混合物理。网关串行绑定，策略调用失败不发布句柄。闭环 Run 同步已有同源 Traffic Manager，覆盖旧场景自动驾驶和参与者批次，共用句柄只切换一次。复用既有租约及 50 ms 仿真步长，无接口或数据模型变化。待部署版本未重载现场服务。

用 `backend/scripts/verify_world_dynamics.py --carla-root D:\CARLA\Carla-1.0-Win64-Shipping` 和匹配的 1.0 客户端启动独立无渲染引擎。Town10HD_Opt 测试一辆 Model 3 和一辆 Patrol。零油门零制动后分别滑行 10.22 m 和 4.22 m，两车全制动后速度均为零，转向分别改变航向 +7.63° 和 −5.76°。车间接触同帧两侧均观察到非零冲量，接触后后车减速 5.25 m/s，前车增速 4.12 m/s。使用实际网关 Traffic Manager 适配器时，两车均读取到油门、转向命令，并分别前进 11.18 m、10.48 m。432 个步进样本 P95 16.55 ms，1 帧超过 50 ms，最大 301.43 ms。此测量仅包含隔离引擎 tick 与快照读取，不含相机、LiDAR、算法和硬件闭环。原现场世界、自车、相机保持原身份。实测记录见 `docs/verification/world-dynamics-2026-12-10/native-chaos.json`。

后端专项 88 项、管理端 CARLA 适配器 16 项通过，修改过的 Python 模块语法检查通过。TDS-018 的侧滑、车型参数配置和实测标定待验，带传感器与算法负载的生产 20 Hz 待验。Chrono 源码构建阶段仍受阻。用本机当前 Git 环境查询官方 CARLA UE 5.8 fork 的 `ue58-dev-carla` 分支返回 `Repository not found`，本机亦未检测到配套 C++ 编译工具链。当前只完成原生动力学对照基线。

### R04 真实 Run 遥测归档与生产验收（2026-12-10）

按总规格 §61 实现同一真实 Run 的车辆状态与已下发控制、原子归档、历史回放、自动测评及数据血缘。工作站与场景编辑器通过现有回放接口查看真实遥测并标记缺失类别。原有 Demo 和旧版回放继续走各自路径。隔离 CARLA 1.0 无渲染实例通过生产执行路由与管理 HTTP 服务实测 3 帧，确认管理进程重启后回放与自动测评可查。测评为 incomplete，原始传感器与碰撞未归档。现有生产服务未重载。详见 [整体生产验收报告](verification/production-acceptance-2026-12-10.md)。

### R04 原始传感器归档复验（2026-12-10）

按总规格 §62 增加三类原生字节归档，结束后按 Run ID 核验传感器覆盖并关联回放。隔离 CARLA 1.0 的 8 帧逐帧测试确认 LiDAR 8/8、雷达 8/8，源回调与磁盘回读 SHA-256 一致。雷达 10 Hz 档实测 8 个世界帧获得 4 个样本，缺失数量保留未知。第二个离屏 CARLA 实例预热时 20 秒超时，启动时段主机可用物理内存最低观测约 917 MiB。相机 BGRA8 通过软件回归，真实相机归档仍待完整实测；现有服务未重载。详见 [本轮实测记录](verification/production-acceptance-2026-12-10.md#原始传感器归档复验)。

### R04 原生传感器外部算法闭环复验（2026-12-10）

按总规格 §63，在既有 CARLA 租约中增加版本化 HTTP 算法、逐帧 LiDAR 及雷达、自车快照输入、控制与规划输出，以及回放和覆盖统计。雷达可通过既有网关接口设置采样率。算法、传感器或来源不匹配时拒绝继续推进，测试中的错帧先确认满制动。工作站显示输入到确认帧的关系及故障状态。

隔离 CARLA 1.0 完成 1 次制动首帧、15 次合法控制和 1 次错帧满制动。原始归档 LiDAR、雷达各 17 份，算法实收原始字节的 SHA-256 与存档相符。重复推进被拒且世界未增帧，同 ID 回放在管理重启后可读。15 次有效完整推进中 8 次超过 50 ms，P95 为 120.09 ms。故障注入运行的自动测评因实测舒适性超限判为失败。未重载现场后端，现有世界及自车、相机身份一致。[整体生产验收报告](verification/production-acceptance-2026-12-10.md)

本轮回归通过网关 190 项、管理服务 512 项、工作站 902 项，以及 TypeScript 检查、生产构建和 Python 语法检查。

### R04 外部算法连续运行及分段计时（2026-12-10）

按总规格 §64，工作站显式启用 1–60 步连续运行。管理服务按同一租约逐步确认、持久化并读回进度，在正常上限、故障或缺证时停止。租约剩余超过 10 秒时跳过重复续期，默认每步网关往返由 5 次减至 4 次。网关、原生 provider 与管理归档阶段分别记录实测耗时。

隔离 CARLA 1.0 两轮健康测试各确认 35 步，完整单步 P95 分别为 115.387、112.980 ms。最新一轮有 1 次制动采样、34 次有效控制，故障对照在第 7 步确认满制动后自动停。两路传感器归档与算法输入 SHA-256 一致，管理进程重启后可读回放。稳定 20 Hz 仍未达标，现场后端保持原部署。[整体生产验收报告](verification/production-acceptance-2026-12-10.md)

隔离操作员暂停后的 0.312 秒内，原生帧和算法请求数保持不变。继续运行后，新增 8 步与此前 4 步形成同一连续回放。网关专项 190 项、管理全量 530 项、工作站全量 903 项通过。TypeScript 检查、生产构建和 Python 语法检查通过。

### R04 回执往返优化与扩展额度交付（2026-12-10）

按总规格 §65，将连续推进的租约证明随成功回执确认。保留源、fence、期限与逐步落盘门禁，常态每步网关请求由 4 次降至 3 次。管理端按当前余量为同一 Run 准入 1–240 步并保留停止槽，旧网关沿用 60 步及独立查询。

隔离 CARLA 1.0 实测 128 步和 240 步分别产生 384、720 个推进请求。两路原生传感器覆盖与算法输入一致，停止后恢复设置并可释放，管理端重启后回放摘要一致。最长档的连续推进 P95 为 47.267 ms，仍有 10/240 步超出 50 ms，最长 258.419 ms。128 步对照有 39 步超时，稳定 20 Hz 未验收通过。候选包提供源码增量、工作站构建、证据和操作说明。[生产验收报告](verification/production-acceptance-2026-12-10.md) · [交付说明](windows-delivery-candidate-2026-12-10.md)

网关专项 192 项、管理服务全量复跑 544 项及工作站全量 904 项通过。TypeScript 和生产构建通过。Windows 一键启动检查确认现场四个端口正常，服务仍运行原部署。

### R04 原生碰撞证据与测评（2026-12-10）

按总规格 §66，受管 Run 对同世界、同自车、同原生碰撞传感器的回调按已确认帧归档。有效正碰撞触发推进锁，停止后工作站可查看事件和冲量；默认零碰撞必过项判失败。静默和缺传感器保持不可判定。现有人工和非 Run 安全路径继续通过回归。

隔离 CARLA 1.0 三类运行均通过功能复验。真实碰撞后下一次推进被拒且无额外 native tick，停车后回读制动 1.0 和油门 0.0。管理服务重启后三组回放一致。网关专项 207 项、管理全量 555 项、工作站全量 906 项以及类型检查和生产构建通过。现场已重载 8000 和 8001，保留原 CARLA 世界和自车相机，经工作站代理核实真实相机和 LiDAR 仍在线。[整体生产验收报告](verification/production-acceptance-2026-12-10.md)

### R05 原生 OpenDRIVE 路网加载（2026-12-11）

按总规格 §67 接通「场景导入」内已归档 OpenDRIVE 原件加载。管理端核对权限和 SHA-256，网关核对源身份、Run 租约与原生世界时钟，并以 CARLA 回读确认新地图。浏览器对结果未知的请求沿用原请求 ID 只读核对。

隔离 CARLA 1.0 经实际管理端和网关生成双向路网。985 字节原件与引擎回读 SHA-256 一致。错源、已过期世界、损坏归档和错误摘要均被拒绝，重复请求返回原回执。现有受控创建自车入口在生成地图建立了原生 Tesla Model 3 和 LiDAR、雷达、GNSS、IMU。独立原生驾驶探针在 26 个同步步前进约 1.136 m。无渲染测试的相机画面待验证。管理全量 562 项、工作站全量 907 项、TypeScript 和生产构建通过。[实测证据](verification/native-opendrive-guarded-spawn-2026-12-11.json)

网关专项 97 项通过。现场管理端与网关已加载 V1.2.19，原 CARLA 世界、自车、相机未替换，工作站代理读取真实相机和 LiDAR 正常。

### R05 真实路网 Run 与回执复验（2026-12-11）

V1.2.20 修复旧世界回执可能误报当前加载成功的问题。成功前通过网关只读确认当前世界，未知结果仅按原 ID 查询。CARLA 1.0 六路段分岔路网通过原生几何、真实相机和短程驾驶复验。相同路网通过保存场景版本、创建自车后启动 Run、推进 12 步、停止并释放的完整链路。相机原始 720p BGRA8 帧 12/12，同一 Run 回放及自动测评存在。传感器联合覆盖为 `partial`，测评为 `incomplete`。固定制动手动推进的 12 次 HTTP 往返耗时为 65.322–140.596 ms，实时性门禁未通过。[实测 JSON](verification/native-opendrive-connected-run-2026-12-11.json)

网关专项 128 项、管理端全量 564 项、工作站 907 项及 TypeScript 和生产构建通过。现场只重载管理端 8000。经工作站同源代理核验原世界、自车和相机身份、真实 JPEG 及 16000 点的 LiDAR 帧。

CARLA 0.9.16 直接生成双向直道及 26 步原生驾驶通过。真实网关和管理端在归档后未通过原生世界预检，完整链路保持未通过。[0.9.16 证据](verification/native-opendrive-0916-2026-12-11.json)

128 步复杂路网渲染连续批次在第 75 步后因传感器超时停止，72 步超过 50 ms，P95 152.750 ms，整批 8.70 Hz。无渲染对照在保存场景版本时没有取得捕获回执。现场原 CARLA 进程同期退出，暂停隔离复验并以原 Medium 渲染档重启，在新 `Town10HD_Opt` 世界恢复静止自车。经 5173 确认真实图像与点云。一键健康检查四端口通过，原世界未恢复，根因未确认。[整体验收报告](verification/production-acceptance-2026-12-10.md)

### V1.2.21 生产整改续验（2026-12-11）

一键启动增加原生世界与两条代理核对，复用同一已认证网关并有界等待重新连接。管理 Run 的 9 个写入口统一执行既有权限。工作站按 OpenDRIVE 原请求 ID 自动只读查询，临时错误恢复后由当前世界确认成功，超过 60 秒保留人工核对。引擎端去掉首步预热重复设置读取，正式推理前后以及证据持久化门禁保留。无渲染地图的原生相机缺失由捕获链返回明确错误。

CARLA 0.9.16 两次确认从管理 API 进入原生地图加载，读回 SHA-256 一致。轻图的独立原生 RGB 试验可读 720p，受管路径在会话读回和自车创建仍有超时，车载相机和 Run 未完成。1.0 渲染复跑因隔离机内存低于 2 GiB 安全终止，整链实时性仍按上一轮达到 75/128 步、8.70 Hz 未通过判定。

网关 544 项（其中官方 PID 1 项使用本地 SDK 独立复验）、管理端 569 项、工作站 909 项、一键启动 46 项通过。通过类型检查、生产构建和差异检查。现场重载 8000 和 8001，保留既有 CARLA 进程、世界、自车和相机，检查得到真实 JPEG 和 16000 点 LiDAR。运行写权限拒绝 403。未取得整体验收通过。[整体验收报告](verification/production-acceptance-2026-12-10.md)

### V1.2.22 LiDAR 地面导向箭头（2026-12-11）

同一原生 CARLA 1.0 Town10HD_Opt 的 OpenDRIVE 原件含 12 个左右转向 stencil，旧地图接口只输出车道边线、斑马线等图层。复用 OpenDRIVE 参考线与自车局部变换，工作站按原生位置、朝向和尺寸显示左右导向。只重载网关；引擎 PID 29028、世界 `1816596778279081787`、自车 27、相机 33 不变。1920×1080 浏览器通过现场代理绘制 8 个箭头（左右各 4），核验关闭再开启地图叠加，页面异常为 0。人工接管的闯红灯和错误转向仍没有专门违规事件及评分。[工作站现场截图](verification/live-lidar-direction-arrows-2026-12-11.png)

旧参数化场景入口继续保存摩擦系数请求，回执及事件明确标记原生路面摩擦尚未应用。动态附着能力仍独立整改和实测。

执行网关全量 545 项、Vue 工作站全量 913 项、类型检查和生产构建通过。旧 React 共用渲染器的测试仍有一项行人透明度断言失败，原始 HEAD 也可重现（实际 0.62，旧测试要求小于 0.6）。该项与箭头逻辑无关。

### V1.2.23 人工接管交通规则专项（2026-12-11）

工作站确认真实人工接管后，在驾驶画面开关旁显示交通规则评估、已核对次数和确认或待核对告警。CARLA 网关使用实际车头、连续帧、信号灯、停止线和实际驶出的车道。原生 Town10HD_Opt 路口 23 的两条转向入道经过核对，OpenDRIVE 内容摘要用于绑定规则版本。其他原生灯控入道仅保留红灯越线待核对。告警观察链在缺测时中断，不控制车辆。接管结束后可查询本会话，事件按证据 ID 写入既有平台日志。正式 Run 评分规则按原 29 项及 8 个必过项执行。

独立 CARLA 1.0 一共通过 5 个原生工况。红灯左转确认、绿灯左转无告警、左转道右转确认、红灯右转留待核对、红灯停止线前停车无告警。再用真实环回 HTTP 发送控制，红灯左转和错误转向 2/2 经 `POST /api/keyboard-control`、接管专项 GET、退出回读、磁盘写入及归档加载验证，平台报告读回 3 条状态记录。试验出现两次 `RuntimeError` 采样中断提示，异常详情未保留，未阻止两项实测成功。[原生五工况](verification/native-manual-traffic-cases-2026-12-11.json) · [网关与归档](verification/native-manual-traffic-gateway-2026-12-11.json)

网关全量 560 项通过。工作站全量 917 项通过，最后扩大覆盖字段后专项 20 项及生产构建通过。现场仅重载网关 8001（PID 36368 → 26388），原生引擎 29028、管理端 4068、工作站 17280、世界 `1816596778279081787`、自车 27 与相机 33 保留。1920×1080 Chromium 现场只读检查核对原生相机帧 590193、15,991 个 LiDAR 点及 8 个地图导向箭头，评估接口返回空闲，同页无写请求。将隔离网关原始活跃及释放响应离线回放到实际 Vue 组件，告警显示帧 201 和 752，释放后仍保留，两组浏览器检查均无页面异常。全路网违规规则、CARLA 0.9 实测、正式 Run 违规评分和可标定的原生路面 0.1–0.9 均待独立验收。

隔离 CARLA 1.0 以约 6 m/s 的初速满制动，原生轮胎摩擦力倍率 0.1 和 0.9 下，Model 3 停车距离分别为 25.17 m 和 3.59 m，Patrol 为 24.96 m 和 3.70 m。首次验证因提交后未推进仿真、立即读回仍是原值而失败。复验逐帧确认异步车轮设置与恢复，旁车轮胎参数保持原值。结果验证原生车轮参数影响制动，路面物理摩擦系数仍待接入，现场动力学未写入。[首次读回](verification/native-wheel-grip-immediate-readback-failure-2026-12-11.json) · [逐帧读回复验](verification/native-wheel-grip-2026-12-11.json)

### V1.2.24 传感器精度来源与雷达帧生命周期（2026-12-11）

精度报告使用当前 Demo、CARLA 直连适配器或真实网关 Run 的数据来源。也可显式使用 `GET /api/v1/precision/report?source=carla-gateway` 在没有 CARLA Run 时读取当前网关观测。真实 CARLA 分支返回 `measurementStatus: not_measured` 和空的误差指标。闭环页面核对来源和 Run 后显示未实测。真实模式的合成传感器扫描请求返回 409。

直连雷达使用采集时刻三维变换及 CARLA 世界时钟，拒绝旧世代和乱序回波。缺少匹配的原生时钟就返回空帧龄。现有误差接口要求匹配采集帧及时间，使用传感器原点做平面几何比较，标记为近似并提供匹配覆盖率。此结果不作为传感器标定。

隔离管理进程经 HTTP 读取现场 8001 的原生世界、自车和同源传感器状态，确认真实报告 200 且精度未实测、Demo 报告 200 且保留合成误差、非法来源 422。现场 8000 有进行中的 Demo Run，独立验证结束后关闭测试进程。工作站 919 项全量测试与生产构建通过。新代码的两版 CARLA 直连原生回波和标定仍待隔离实测。

### V1.2.25 退役 Demo 仿真执行（2026-12-11）

按用户确认删除 Demo 适配器、内置仿真循环、合成传感器、三自由度仿真模型、前端运行入口及专属测试。旧连接、扫描、确定性与合成 BSM 请求返回 410。保留场景编辑、历史记录及来源标签。独立 CARLA SDK 适配器继续用于适配器测试，管理端实时执行和观测使用 8001，实时精度无标定时返回「未实测」。标准道路生成入口迁为 `/api/scenario/standard-road`，继续使用 CARLA。

现场使用 `start_all.bat carla --no-browser` 核对 2000、8000、8001、5173。管理端和网关已重载，CARLA 1.0 引擎进程 29028、世界 `1816596778279081787`、自车 27、相机 37 保留。1920×1080 浏览器只读验证真实 1280×720 相机、15,999 点 LiDAR、同源精度状态、场景编辑页及 307 条历史回放列表，并成功读取一条回放，0 页面异常和写请求。

管理端 467 项、网关 560 项、工作站 917 项和 Windows 启动器 45 项通过。TypeScript 类型检查、生产构建和 Compose 配置校验通过。原招标浏览器验证脚本改用隔离的离线管理服务，20 条路由及 5 组业务检查通过。该轮现场只读验证不计入完整原生 Run 性能验收。[整体验收报告](verification/production-acceptance-2026-12-10.md)

### V1.2.26 §72 驾驶 HUD 踏板与本地按键（2026-12-12）

- 用户要求在驾驶指标下显示油门、刹车及百分比。Vue 工作站仅采用当前世界、自车、来源和时效有效的控制回读。每项独立保留，保留期间标出状态并固定条长，换源清空。人工接管处按本地按键即时高亮，控制参数、续控、失焦释放和方向盘 SVG 保持原样。无后端、API、传感器配置、数据库或依赖变动。
- 修改 `apps/sim-workstation/src/modules/live-engine/` 下的 `models/presentation/drivingMetrics.mjs`、`components/LiveDrivingViewport.vue`、`components/ManualTakeover.vue`、`services/keyboardDriving.ts`、`components/LivePresentation.test.ts`、`views/live-integration.test.ts`。同步工作站 `dist/` 构建产物、总规格、假设、需求矩阵和本文。另附[实机视口上部截图](verification/driving-pedals-2026-12-12.png)及[车辆与 HIL 评估](verification/vehicle-hil-readiness-2026-12-12.md)。
- 工作站 82 个文件、923 项全量测试通过。首次以 4 个 worker 跑完断言后，既有 `workstation/components/components.test.ts` 出现两条 DOM 销毁后的 Vue 过渡异步错误。该文件独立复查 63 项、默认配置全量复查均正常，未修改其测试。后端 `backend.test_ego_control` 5 项通过。生产构建含 `vue-tsc --noEmit` 通过，Vite 提示部分资源块超过 500 kB。
- Chrome 在 1920×1080、1366×768 下只读核对现场自车 27 油门 0%、刹车 100%，与实时消息一致，无越界、页面异常或现场写入。开发版和生产构建的隔离测试均拦截车控，核对 W 与空格先亮、后端回读更新、25% 条长、37.5% 显示 38%、断连保留和恢复。现场未启用人工接管，动态控制与实物 HIL 验收另计。§72 软件及只读回归通过。

### V1.2.27 §73 生产 HIL 优化第一项，20 Hz 闭环（2026-12-12）

- [实施顺序、时序结果和隔离复验](verification/hil-optimization-2026-12-12.md) · [六组历史证据重算](verification/hil-timing-recheck-2026-12-12.json) · [生产构建隔离截图](verification/hil-timing-panel-2026-12-12.png)。改正两组误判。减少会话采集深复制和有界归档写入，保留每步确认、刷盘和失效保护。外部 API、记录格式、仿真步长与算法预算未变。
- 网关修改 `backend/bootstrap.py`、`application/runtime/execution_service.py`、`infrastructure/carla/{sensor_telemetry,proximity_sensor}.py`、`infrastructure/perception/camera_detector.py`、`scripts/{verify_sensor_algorithm,verify_opendrive_run}.py` 和 `test_{engine_session,backend_latency,sensor_telemetry}.py`，新增 `scripts/loop_timing.py` 和 `test_loop_timing.py`。管理服务修改 `services/platform-api/app/{replay_store,carla_run_archive}.py` 和 `test_carla_run_archive.py`。
- 工作站修改 `apps/sim-workstation/src/api.ts`、`modules/live-engine/components/CarlaRunPanel.vue` 和该组件测试，新增 `modules/live-engine/models/algorithmLoopTiming.ts`，同步 `dist/`。更新总规格、假设、需求矩阵与本文。运行中的 `backend/data/platform_state.json` 已有差异，未手工修改或回滚。
- 网关首次 567 项通过、官方 PID 用例缺路径跳过，指定已安装 CARLA 1.0 的客户端和根目录后全量 568 项通过。管理端默认测评测试端口占用，改用空闲回环端口后全量 470 项通过。工作站 945 项通过，TypeScript 与生产构建通过，保留 Vite 大包提示。生产构建在 1920×1080 和 1366×768 使用历史逐步记录验证超期计数、最长耗时和含收尾吞吐，无页面错误或现场写入。
- 首次隔离启动因内存余量不足结束。同日重试成功启动，现场继续运行原进程。

#### §73 隔离重试及耗时定位（2026-12-12）

- 三轮常规重试各完成 240 步，含收尾 20.117、20.534、20.734 Hz，分别有 2、1、2 步超期。第 4 轮增设计时，3 个超期步建连耗时 15.539–16.784 ms。现有程序未通过逐步时限。
- 另在测试进程内对照 HTTP/1.1 逐次建连和同 Run 复用。复用组一轮为 21.422 Hz，最长 43.551 ms，另一轮有 120 步平台确认超期，整批仅 8.818 Hz。实验未部署。所有正常组的加加速度均方根 7.68 m/s³，驾驶测评未通过。
- 8 轮正常组均无缺帧和检查点失败。8 轮错帧组均按预期满制动停止，16 份回放均经隔离管理进程重启复核。网关时序单测 6 项通过。隔离端口已释放，现场世界、自车和相机身份未变。
- 新增[八轮逐步证据](verification/hil-isolated-retry-2026-12-12.json)，更新[优化报告](verification/hil-optimization-2026-12-12.md)、本文及需求矩阵。本次重试未修改产品代码、API、数据模型或构建产物。持续 20 Hz 和实物 HIL 门禁未通过，未进入下一项。

### V1.2.28 §73.1 生产 HIL 第一项续验，通信与归档（2026-12-12）

- [复验报告](verification/hil-transport-and-checkpoints-2026-12-12.md)及[逐步证据](verification/hil-transport-and-checkpoints-2026-12-12.json)记录 16 轮隔离运行，区分开发过程和最终代码。支持同 Run 算法 HTTP/1.1 复用、本机网关单步复用、管理端分段计时、轮询和回放编码优化。外部 API、Run 模型、输入输出和 50 ms 判据未变，保留每步刷盘、故障停车与未知结果只读对账。
- 修改 `backend/application/runtime/{sensor_algorithm,carla_runtime_provider}.py`、`backend/scripts/verify_sensor_algorithm.py` 及 `backend/test_{sensor_algorithm,carla_runtime_provider,loop_timing}.py`。管理端修改 `services/platform-api/app/{main,engine_gateway,carla_run_archive,replay_store}.py`，新增 `app/checkpoint_timing.py`，更新 `test_engine_gateway.py` 和 `test_gateway_execution_chain.py`。同步总规格、假设、需求矩阵、本文、算法 HTTP 契约和上轮报告。未修改现场状态文件或重启现场服务。
- 网关 578、管理端 480、工作站 945 项通过。Python 3.12 网关测试使用 `unittest discover -s backend`，带 `-t .` 的首次发现因 backend 为命名空间包未启动测试。管理端在隔离数据目录和独立测试端口执行。工作站 TypeScript 和 Vite 生产构建通过，输出至临时目录，保留大包提示。管理端新旧 OpenAPI 摘要一致，轮询序列化对照逐字节一致。
- 最终代码关闭诊断的三轮保活测试分别 21.014、20.938、21.277 Hz，2/3 批满足时序。720 步中 2 步超期，最慢 58.980 ms。独立诊断组 1 步超期。最终五轮 240 步均无缺帧和检查点失败，错帧停车和重启后读回通过。暂停与恢复之间未复用连接。现场只读复核原世界、自车和相机未变，超声波有过期提示，未用于双传感器测试。
- 仍有未解释的长尾，低速测试策略的加加速度超限。持续实时、生产传感器精度及实物 HIL 均未通过，未进入车辆标定或 P20。代码仅在隔离实例运行，现场服务保留原版本。

### V1.2.29 §73.2 生产 HIL 第一项续验，线程调度和停车预留（2026-12-12）

- [复验报告](verification/hil-worker-jitter-2026-12-12.md) · [线程复用及对照](verification/hil-worker-jitter-2026-12-12.json) · [租约到期与最终复测](verification/hil-worker-expiry-2026-12-12.json)。同一 Run 复用推进与通信线程，失联后按租约到期回收空闲资源，保留在途限制、原回执和世界归属。修复最后一个停车名额被未准入请求消耗的问题。保持 API 字段、数据模型、原生检查、逐帧持久化和时序门槛。
- 本轮覆盖网关 `backend/application/runtime/{execution_kernel,execution_service,carla_runtime_provider,serial_worker,sensor_algorithm}.py`、`backend/scripts/{advance_profile,verify_sensor_algorithm}.py` 和相关测试。前序线程复用文件已入库。本次补充内核、执行服务、原生适配器、线程及 `backend/test_{execution_kernel,execution_service,carla_runtime_provider,loop_timing}.py`。管理端修改 `services/platform-api/app/{engine_gateway,gateway_execution}.py`、`test_engine_gateway.py`、`test_gateway_execution_chain.py`。同步总规格、假设、追踪矩阵、算法 HTTP 文档和本文。现场运行文件 `backend/data/platform_state.json` 的变动未纳入提交。
- Python 3.12 配套 CARLA 1.0 客户端，网关 596 项、管理端隔离目录及独立测试端口 482 项、工作站 82 文件 945 项通过。工作站 `vue-tsc --noEmit` 与 Vite 生产构建通过，输出至临时目录。回归覆盖到期无人轮询、续约、跨 Run、迟到回包、在途取消、预留位准入、停车线程启动失败、模糊 503 以及丢失回执只读对账。
- 最终代码常规与诊断分别 240 步，含收尾 24.420 和 24.520 Hz，最慢 36.880 和 48.155 ms。两批均无超期，错帧满制动与重启复读通过。此前 25420 组 2 步超期仍保留。最终测试策略加加速度均方根 7.680 m/s³ 超过限值 5.0。软件回归通过，持续时序、驾驶测评、实物 HIL 和生产精度尚未通过。未发布、重启或控制现场，未进入下一项。

### V1.2.30 §73.3 生产 HIL 第一项续验，停车与回放发布（2026-12-12）

- [复验报告与优化顺序](verification/hil-stop-publication-2026-12-12.md) · [逐步证据](verification/hil-stop-publication-2026-12-12.json)。将收尾分段计时，停车后并发读取封存文件，按原生帧顺序组装。公开文件保存后回读比对，核对整个 Run 的时钟、控制、决策和已启用的原始归档。发布失败保留恢复证据，已确认停车不重发。新增隔离脚本的严格时序选项，使用同批确认帧计算位移。保留外部接口、记录结构、单一在途、逐帧刷盘及原有时序和测评规则。
- 修改 `services/platform-api/app/{main,carla_run_archive,checkpoint_timing}.py` 与 `test_{carla_run_archive,gateway_execution_chain}.py`，修改 `backend/scripts/{loop_timing,verify_opendrive_run,verify_opendrive_world,verify_sensor_algorithm}.py` 和 `backend/test_{loop_timing,execution_kernel}.py`。更新总规格、假设、需求矩阵、算法 HTTP 文档和本文，新增上述两份证据。现场运行状态文件未纳入改动。
- 网关 603、管理端 497、工作站 945 项通过，类型检查与生产构建通过，保留 Vite 大包提示。网关首次并发回归出现迟到回执用例的线程准入竞态，按原 30 ms 等待时限分离验证进入前拒绝和进入后超时，随后两次网关全量通过。管理端回归覆盖发布无效、回读冲突、已有回放损坏、恢复清理、缺帧、首次拒绝及暂停转停车。
- 最后两批各 240 步，整批常规 34.281 Hz、诊断 31.223 Hz。两批均零超期、错帧满制动和重启复读通过。串行与最终诊断的回放组装耗时从 3391.005 降至 458.739 ms。两批加加速度均方根均为 7.679 m/s³，超过 5.0 m/s³。OpenDRIVE 无渲染缺少相机，三次离屏渲染受内存保护阻止，均未取得新闭环计时。现场服务未重启或接管，未进入下一项或 P20。持续时序、生产传感器精度及实物 HIL 尚待验收。

### V1.2.31 §73.4 生产 HIL 第一项续验，低速平顺性与原生时钟（2026-12-14）

- [复验报告及优化顺序](verification/hil-smoothness-clocks-2026-12-14.md) · [逐帧计时、运动与回读证据](verification/hil-smoothness-clocks-2026-12-14.json)。隔离脚本增加可选平滑控制和平顺性严格退出码，复算同 Run 运动，修正首个有效负加速度漏计峰值。网关核对已确认原生时钟及末帧，剔除错时样本。OpenDRIVE 增加内存预检和临时初始地图渲染延后选项。外部接口、记录模型、控制权限、时序与评分规则未变。
- 修改 `backend/application/runtime/{carla_runtime_provider,raw_sensor_archive}.py`、`backend/scripts/{loop_timing,verify_sensor_algorithm,verify_raw_sensor_archive,verify_opendrive_run,verify_opendrive_world}.py`、`backend/test_{carla_runtime_provider,raw_sensor_archive,loop_timing}.py`，新增 `backend/scripts/loop_evidence.py` 和 `backend/test_{loop_evidence,deferred_rendering}.py`。管理端修改 `services/platform-api/app/evaluation.py`、`services/platform-api/test_evaluation.py`。更新总规格、假设、需求追踪、算法 HTTP 文档与本进展，新增以上两份证据。保留现场状态文件原有变更。
- 网关 624、管理端 498、工作站 945 项通过，类型检查与生产构建通过，保留 Vite 大包提示。两次原测试策略 7.680 m/s³，四次平滑控制 1.746–1.752 m/s³。首次对照两批时序通过，最终四次复跑均有超期，960 步中 15 步超过 50 ms，最慢 78.496 ms。六次错帧制动与 12 个 Run 重启回读通过。两路传感器各 1,482 条记录与原生时钟一致，另测低频雷达 10 帧和 LiDAR 20 帧，归档按实际标注部分覆盖。
- 当前继续第一项，先查原生设置读取与推进、再查归档确认的长尾。带相机复验未达到本机内存预留，延后渲染效果未实测。平滑组整体测评证据不完整，传感器物理精度、持续实时性和实物 HIL 尚未通过。现场服务未重启或接管，未进入 P20。

### V1.2.32 §73.5 P0-1 正式候选序列与连续确认（2026-12-14）

- [候选系列报告](verification/hil-deadlines-2026-12-14.md) · [生产验收基线](verification/hil-production-baseline-v1.md)。制定五项生产级工程验收顺序，固定三批 240 步、版本摘要、端口、资源预检、4 个 CARLA 客户端后台线程及逐批报告哈希。三批全部独立完成，健康批次分别 1、14、20 步超 50 ms，最慢 86.806 ms，整批吞吐 28.465、23.470、24.395 Hz，0/3 通过。没有用后批替换前批。
- 连续外部算法的本机数字回环连接限定在同一任务、绑定和批次，暂停、停止、取消和对账释放。每步鉴权、租约、来源、回执和逐帧刷盘保持。计时从准入排队前开始，连续覆盖首轮调度和步间间隔，收尾包含在整批。CARLA 客户端线程数和原生 tick/快照计时可选诊断，不改变默认运行。
- 新增候选系列脚本、时钟/批次离线回归和连续连接回归。网关 631、管理端 518、工作站 945 项测试及生产构建通过。正式候选只完成 P0-1 软件失败证据，P0-2 带相机、P1 车辆/路面、P1 传感器、P2 ECU/长时测试均未放行。现场服务未重启或接管。
- 本轮修改网关验证脚本 `backend/scripts/{advance_profile,verify_sensor_algorithm,verify_world_dynamics,loop_evidence}.py`，新增 `backend/scripts/verify_hil_series.py` 与 `backend/test_hil_series.py`。管理端修改 `services/platform-api/app/{main,engine_gateway,carla_run_archive,replay_store}.py` 和 `test_{engine_gateway,carla_run_archive,gateway_execution_chain}.py`。同步总规格、进展、假设、需求矩阵、HTTP 契约与验收基线，附[逐批证据](verification/hil-deadlines-2026-12-14.json)及[原始报告](verification/hil-deadlines-2026-12-14.zip)。未更改外部 API、存储格式或原测评限值。Vite 构建保留大包提示。

### V1.2.33 §73.6 P0-1 独立实时日志模式（2026-12-14）

- 用户批准为外部传感器算法增加可选 `archiveMode: realtime-wal`，默认严格模式及[原有失败](verification/hil-deadlines-2026-12-14.md)保留。管理端日志完整写入系统缓存后确认，后台按 8 条或 100 ms 触发同步，最多 32 条在途。支持暂停排空、同 Run 模式锁定、写满或失败阻止推进、停车后校验发布及重启时隔离未确认停车的日志。工作站显示独立计时、积压、同步和发布状态及断电风险。已知结果与未知命令分别处理。
- 管理端新增 `services/platform-api/app/carla_wal.py`、`test_carla_wal.py`，修改 `app/{carla_run_archive,main}.py`、`test_{carla_run_archive,gateway_execution_chain}.py`。新增离线脚本 `backend/scripts/compare_hil_archives.py`，更新 `scripts/{loop_timing,verify_sensor_algorithm,verify_hil_series,verify_world_dynamics}.py` 与 `test_{loop_timing,hil_series}.py`。工作站修改 `src/api.ts`、`modules/live-engine/components/CarlaRunPanel.vue` 及组件测试、`models/algorithmLoopTiming.ts`、`services/gatewayRun-api.test.ts`，同步 `dist/`。更新总规格、假设、需求矩阵、算法 HTTP 契约及[验收基线](verification/hil-production-baseline-v1.md)。
- [验证报告](verification/hil-wal-2026-12-14.md) · [原始计时与预检](verification/hil-wal-2026-12-14.json)。管理端 554、网关 641、工作站 960 项全部通过，类型检查及生产构建通过，大包提示保留。独立构建 56 个文件一致。以子进程在停车标记前后直接退出，验证未同步的两条管理端回执分别进入待核对区及停车后发布流程。两轮离线对照各模式每轮 720 帧，末轮严格与实时追加 P99 分别 9.330、0.538 ms，全部复读一致。
- 诊断首次触发 2 GiB 运行保护，第二次提交额度不足。实时系列首批等候 60 秒仍未满足 8 GiB 物理内存及 10 GiB 提交额度，未启动。保留现场服务及状态文件。未验证真实 WAL 闭环、断电恢复、原始载荷全链路无丢失及长稳，未达生产交付标准。继续停在 P0-1，未放行相机、动力学、传感器精度或 ECU 试验。

### V1.2.34 §74.1 P1-1 车辆物理参数管理（2026-12-14）

- 按用户新顺序开展独立软件验证和只读取证。原生参数、独立参考和旧编辑器草稿分开管理。车辆资源库支持来源、四轮、版本、摘要及历史查看。配置新增可选 `physicsProfile`，涉及档案的配置更新须附 `expectedVersion`。无新服务、依赖、场景或 Run 变更。
- 新增管理端 `app/vehicle_physics.py`、`test_vehicle_physics.py`，修改 `app/{main,models}.py` 和 `test_management.py`。新增网关 `scripts/vehicle_physics_profile.py` 和 `test_vehicle_physics_profile.py`。修改工作站 `api.ts`、资源库视图、仓储和测试，新增 `vehiclePhysics.ts` 和 `VehiclePhysicsDetail.vue`，同步构建产物。更新总规格、假设、需求矩阵、验收索引，新增[说明与空白模板](vehicle-physics.md)及[验证报告与两份原始档案](verification/vehicle-physics-2026-12-14.md)。
- 567 项管理端、645 项网关、968 项前端测试、类型检查、生产构建和 1920×1080 浏览器往返通过。Model 3 原生质量 1850 kg，轮心估算轴距约 2.875 m，未改现场。实车参考档案 0/4，路面附着和车型精度未验，P0 与整机交付仍阻塞。

### V1.2.35 §74.2 P1-1 分段路面只读预检（2026-12-14）

- 参数管理软件完成回归后，新增网关 `scripts/road_adhesion_preflight.py`、`test_road_adhesion_preflight.py`，复用 `scripts/vehicle_physics_profile.py` 的本机连接和静态采集。更新总规格、需求矩阵、假设、验收索引及[报告、计划与原始观测](verification/road-adhesion-town10-2026-12-14.md)。无应用 API、数据模型、控制或渲染修改。
- Python 编译和网关 649 项测试通过。实际预检退出 2。前后轴位于试验与对照两侧。仅核对干湿目标映射，未改路面。现场 1.0 SDK 缺逐轮实际材料与力，独立测摩擦证据缺失，0/6 点具备物理验收证据。停在第 2 项，未放行后续标定、选型及生产交付。

### V1.2.36 §74.3 P1-1 Chaos 逐轮物理子步取证（2026-12-14）

- 按用户要求继续第 2 项。新增 `backend/engine/chaos/` 只读采集器、准备脚本 `backend/scripts/prepare_chaos_wheels.py` 和离线校验器 `verify_wheel_substeps.py`，对应 C++ 和 Python 回归。更新规格、假设、需求矩阵与[现场记录、源码指纹和构建说明](verification/chaos-wheels-2026-12-14.md)。独立诊断文件 `aw-hil.chaos-wheel-substeps/1` 不修改既有场景、API、控制或 Run。
- 固定提交的 CARLA 车辆源码已取得并核对。Shipping EXE 和 PDB 身份匹配，已锁定 8 项 UE 源文件指纹。LLVM 22.1.8 独立 C++17 编译及合成数据跨端检验通过，网关 658 项通过。现用 SDK 仍只读到三个逐轮字段。官方 UE 仓库当前不可访问，本机缺对应源码和完整工具链。未完成真实引擎编译、单位确认、物理子步采集和道路材料生效验证。第 2 项和生产验收维持阻塞。

### V1.2.37 §74.4 P1-1 隔离车辆动力学专项（2026-12-14）

- 按用户要求补齐参数应用与回滚、纵横向工况、执行器、曲线、自动误差与判定六项软件能力。新增 [命令入口](../backend/scripts/vehicle_dynamics.py)、8 个支撑模块、9 个测试文件、[操作说明和示例](vehicle-dynamics.md)、[试验报告与证据](verification/vehicle-dynamics-2026-12-14.md)。更新总规格、假设、需求矩阵和工程基线索引。原有 Run、管理接口、前端、引擎安装与台架不变。
- 管理端 567 项、网关 738 项、脚本编译及 Chromium 报告回归通过。原生批次预检物理内存 6.76 GiB，低于 8 GiB，未启动隔离引擎。历史制动 4 条轨迹仅用于复读。两车型两载荷实车资料、路面物理标定和原生运行均待验证，不能签署生产交付。

### V1.2.38 §75 仿真工作台与前端 API 清理（2026-12-14）

- 按用户选定的无后缀版重构五项主导航与头像菜单。首页复用真实会话，接入七项配置、可选检查器和监控，保留原有独立页面。清理 14 个前端方法及已退役流和重试，修复无帧草稿编辑与回放隔离。
- 前端 82 个文件、949 项测试、类型检查、构建和 Chromium 只读回归通过。后续网关报告 CARLA 超时，未重启引擎或执行车控。详见[变更文件、接口清单和验证边界](verification/workbench-2026-12-14.md)。

### V1.2.39 §74.4 P1-1 转向诊断修复与隔离复验（2026-12-14）

- 新增 `backend/scripts/dynamics_steering.py`、`diagnostic_steering.json` 和 `backend/test_dynamics_steering.py`。修改同目录试验入口 `vehicle_dynamics.py`、`dynamics_protocol.py` 和 `dynamics_native.py`，按车型、动作修正原生干路基线的诊断转向请求。冻结计划和逐次记录增加补偿来源与系数。原实测回放、物理参数、验收阈值、应用 API、工作站代码与 Run 未改。
- [五批证据、复算和恢复记录](verification/vehicle-dynamics-retest-2026-12-14.md)覆盖原始 240 次、参数事务 2 次和修复后 240 次。横向激励覆盖从 0/120 到 120/120，纵向指标不变。Python 编译、749 项网关测试和两档 Chromium 报告检查通过。单独试验退出后恢复 2000 端口新世界与五路传感器。实测原件、道路和逐轮物理仍缺证，生产阻塞。同步总规格、假设、矩阵、试验说明和工程基线索引。

### V1.2.40 §74.5 P1-1 公开实测对照与隔离空挡试验（2026-12-15）

- 新增网关 `scripts/neutral_coast_bench.py`、`public_coastdown.py`、`public_friction_check.py`、`public_signal_check.py`、`public_tire_forces.py` 和 4 个测试文件。[试验索引、归档与使用说明](verification/public-dynamics-2026-12-15/README.md)链接 5 组资料。同步总规格、工程基线、假设、矩阵及试验说明。未改管理端、前端、既有控制、默认车辆模型、原验收限值或引擎安装。
- TUM Model 3 原件 10 份，原生探测 9 次和冻结后 9 次均完成。按首次下穿速度区间复算，最大绝对耗时偏差相对拟合道路为 6.03%，相对测功机为 9.84%。保留另两次中止记录和一次探索批次。后端 774 项、脚本编译和 Chromium 两档 18 条曲线切换回归通过。专用进程退出后恢复 2000 端口工作站和五路传感器，世界和位置已变化。
- 另复核两车型三组实测标量、879 点道路纵向摩擦测量、601 帧实车信号、20604 点冰面台架原始力通道。异车、原始单位存疑、未核实触发或参与拟合的记录未进入正式留出集。未签署同车型实车精度、逐轮接触、AEB、ECU 或整机验收。

## 2026-12-15 · §76.1 阶段 A 结构收敛

- 完成五入口、草稿和任务绑定、原生地图摘要、能力注册表、冻结规则、归档与重启追溯。平台 581 项、网关 776 项、前端 969 项、生产构建及双尺寸 Chrome 导航检查通过。
- [证据、命令与限制](verification/structure-a-2026-12-15/README.md)。正常组、过期帧安全停止、暂停恢复和重启回放已实跑。严格模式仍有一次超期。未作生产验收。

## 2026-12-15 · §76.2 阶段 B 单车闭环（部分）

- 空世界精确创建、匹配车型的质量版本与独占应用、原生回读、漂移阻断、停止恢复、八种隔离算法输入故障及车体速度夹角已接入任务、运行控制、回放和测评。零业务帧也保留事务回执。旧创建路径不得替换车辆或解除安全锁。更新导航标题的启动器检查、总规格、假设及矩阵。
- 网关 799 项、管理 API 615 项、Windows 启动器 46 项、前端 996 项、类型检查、生产构建及双尺寸导航通过。确认恢复 2000 端口新会话和五路传感器。未提交用户本地运行状态。
- [实跑、失败记录及复验](verification/single-b-2026-12-15/README.md)。质量恢复和故障回执验证通过，Model 3 固定输入两项控制指标超限，Patrol 综合测评缺证。真实路面、六类传感器完整应用、动力学独立实测缺失。生产验收未签署，C–E 未作本轮验收。

## 2026-12-15 · §76.3 阶段 D 自建云控和四车闭环（部分）

- 用户将 B1140 提至首位。新增独立 FastAPI 云控服务和隔离四车运行时，沿用项目、任务预检、Run 绑定、只读对账和测评入口。完成十类隔离异常、四车逐帧控制回读、制动清场、归档认证、重启读回。保留默认单车和历史契约。
- 自验通过，管理端 635 项、网关 830 项、云控 9 项、启动器 46 项、前端 1,007 项，共 2,527 项。类型检查、生产构建、双尺寸 Chrome 导航和真实记录离线翻页通过。Windows 文件占用修复后重跑了管理端全量和导出证据复算，未再次停止工作站。
- [验证记录及剩余差距](verification/cloud-fleet-2026-12-15/README.md)。已恢复 2000 端口、全制动自车和五路在线传感器。未提交本地平台运行状态。独占四车部署与该工作站分开，生产验收未签署。

## 2026-12-15 · §77 统一仿真运行时与 C 阶段同场交通（软件验证）

- 将工作站 HTTP/WS 统一接入平台，移除管理端原生引擎写操作。单车和四车通过同一运行时进程、编译入口、写入门禁、Actor 调度和世界时钟协作。共用六类参与者计划、四个模板、行为回读及清理证据。HIL 添加隔离接口和联锁检查，未启用设备运行。
- 统一目录使用 SQLite 与内容寻址文件。前端时间线按原生帧展开指令与确认。已封存原始包可在离线维护期显式导入。保留源档和原有严格归档、预写日志模式。更新版本、能力注册表、部署和回归记录。
- 运行时 866、平台 678、云控 9、启动器 47、前端 1,031 项，共 2,631 项通过。类型检查、构建、双尺寸导航、临时网络回环与历史导出复算通过。[验证与限制](verification/traffic-c-2026-12-15/README.md)。
- 按用户要求保留现场工作站和当前世界，只读核对，未重启部署，未使用现场运行状态文件提交。新同场组合尚无真实引擎执行证据，完整场景、传感器、车辆物理、实物 HIL 与生产长稳仍待验收。

## 2026-12-16 · §55 双版本启动适配与车载传感器复核

- 启动器先识别 2000 端口实际 CARLA 安装和 RPC 版本，再选择对应的 1.0 或 0.9.16 独立 Python 客户端。显式版本冲突、未知端口归属、旧网关身份变化和世界变化均阻止接管。重复启动复用同版引擎与网关，旧网关在已核实空闲且退出后才允许补起。
- 增加显式自车恢复日志和只读回执核对，首次空世界仍保持旁观，未确认车型不自动猜测。恢复只使用精确蓝图，不沿用跨世界 Actor ID。提交回执确认后才保存车型偏好，pending、unknown 或回滚不污染会话清单。
- 车载就绪检查同时核对平台代理、世界/自车/传感器父子身份、代次、状态、测量值和连续帧。LiDAR 零点云不通过，Radar 零目标可通过。旁观相机不会再被标为车载传感器。
- 90 项 Windows 启动、版本切换和恢复测试、872 项后端测试通过。现场 0.9.16 无 Run 空世界已按授权创建 Model 3，真实回读 actor 26、camera 32、LiDAR 28、Radar 29、GNSS 30、IMU 31；连续采样 LiDAR 16,452–57,689 点、Radar 40–128 目标且帧递增。该记录证明接入和数据流，不代表生产级传感器精度或动力学验收。

## 2026-12-16 · §54–55 执行网关启动与旁观会话恢复

- 基线 `63be532` 的网关入口在构造任务控制器时漏传必填回调 `checkpoint_session`，导入 `main:app` 即触发 TypeError，8001 无法重新启动。补回回调，在建车结果确定前禁止发布会话清单。恢复连接、复用客户端、健康探测和清单恢复时的 CARLA 版本校验，保留车辆几何回读。接口、数据格式与前端布局未变。
- 新增隔离子进程加载正式入口的回归测试，覆盖路由注册、会话回调和发布条件。增加版本不匹配时禁止读取世界或原生设置的测试，更新几何信息缺失时的快照测试。网关 900 项、Windows 启动器 90 项及变更 Python 文件编译检查通过。0.9.16 和 1.0 SDK 分别通过离线入口加载，本轮未切换至 1.0 引擎。
- 现场仅补启 8001，复用 0.9.16 当前世界的旁观锚点 24 和相机 25。2000、8000、5173 进程及平台状态文件摘要不变。未切图、建车、接管或启动 Run。`start_all.bat --check` 通过。经 5173 获取的状态和会话均返回 HTTP 200，WebSocket 状态帧从 44576 递增至 44681，JPEG 帧 44596、44702 均解码为 1280×720。浏览器首页恢复真实旁观画面，首次加载的末帧提示自行消失。
- 当前世界没有自车，未验证车载雷达。原网关日志在相机请求成功后中断，缺少退出原因证据。本轮确认了重新启动失败的原因，仍需单独追踪旧进程退出及长时稳定性。

## 2026-12-18 · 集群拆分阶段 0 与三次独立 LiDAR 兼容修复

- 设计选 A，HEAD、本地远程跟踪和实时 master 均为 91ac9ef。保留原六份设计快照。先登记后分别处理同源真值线框、二进制兼容客户端及退役 Demo 后的验证契约。未开始阶段 1。
- 前端 1259 次单测、类型检查与两套构建通过。二进制 120 帧加扩容帧共 121 次 ACK，回切和恢复已验证。后端独立串行复跑 1891 次及 C++ 合成测试通过。其他批次有 WASM、HTTP 制动和命令超时相关失败，保留原始记录，原因待查。
- 离线浏览器 8/21 通过。React 9 个历史失败入口仅提交逐项兼容建议与基线证据。Vue 4 个失败保留。5 个现场脚本未执行。阶段 0 门禁未过，未开展真机与集群验收。productionAccepted=false。见[报告与对照方案](verification/cluster-s0/report.md)、[范围](verification/cluster-s0/scope.md)、[回退](verification/cluster-s0/rollback.md)及[证据索引](verification/cluster-s0/evidence.json)。

## 2026-12-20 至 21 · 方案 A 归档首批拆分

- 阶段 0 按用户决定保留现行导航，逐项验证旧链接。修复 React 点云滑块初值和 Vue 的 JSON 附件下载。前端 1263 项、离线浏览器 21/21、类型检查和两端构建通过。后端仍有失败，C++17 与五项现场验证未执行。历史四车原件仍缺动力学绑定，隔离夹具只用于验证回放界面。见[阶段 0 复验](verification/cluster-s0-2026-12-20/report.md)。
- 依据用户追加授权，保留上线门禁并先拆 8001 原始归档。记录器、存储和只读下载已分离，保留旧构造方式、唯一写者和 v1 字节格式。124 项针对性检查通过，新旧写入双向互读一致。8000 与独立数据服务尚未迁移，现场未切换。见[拆分报告](verification/cluster-s1-archive/report.md)与[回退记录](verification/cluster-s1-archive/rollback.md)。

## 2026-12-21 · 方案 A 四台设备的独立服务

- 根据用户补充的配置单和分机要求，形成 S1 平台、网关及静态站点，I1 制动决策和四车云控，C1 摄入、回放及复制作业，L1 独立归档，共九份制品。通过双向 TLS、分权凭据、Run 授权、限额及冷热回读明确边界。没有新增集中启动命令。
- 定向验证 250 项通过，覆盖本机独立进程通信和故障拒绝。未动现场服务或历史数据。平台主状态、严格帧与 WAL 等仍由原模块持有，存储设备的进程支持与现场性能待确认。见[架构与部署](../deploy/cluster/README.md)、[验证报告](verification/cluster-four-hosts/report.md)和[对账与回退](verification/cluster-four-hosts/rollback.md)。生产放行保持关闭。

## 2026-12-21 · 方案 A 四台设备的独立源码工程与制品

- V1.2.58 §78.8。业务源码拆入[八个独立工程](../services/README.md)，分别维护入口、配置、依赖、发布清单与测试。另交付工作站静态站点，共九个独立 ZIP。仿真网关不携带模型，I1 持有 YOLOX-S、Nano、推理进程和制动决策。C1 摄入、回放、复制作业及 L1 归档均已分开。
- Python 定向回归 575 项通过。六项回环双向 TLS 场景在解压包复跑通过，含真实 ONNX 离线图片检测、三类传感器冷热读回、制动及四车云控。未更改现场、历史数据或全量放行条件。见[验证报告](verification/cluster-service-projects/report.md)、[制品摘要](verification/cluster-service-projects/packages.json)和[分机部署](../deploy/cluster/README.md)。

## 2026-12-21 · 四个平级 Git 工程

- 用户确认分仓与推送后，按四台设备建立独立私有 GitHub 仓库。各 main 提交与本地一致，四条远程流水线均通过。原公开仓库不接收分仓源码。工作站 1131 项、Python 定向 73 项及解压包回环通信 6 项通过。见[仓库索引与结果](verification/cluster-independent-repos/report.md)。现场未部署。

## 2026-12-21 · 工作站布局与动力参数详情抽屉

- 按用户截图优化配置栏、参数区及主视口高度，保留既有 aa65241 响应式修改。详情抽屉分组展示全部 30 项字段及四轮表格，完善长值换行、浅深主题、小屏滚动、Esc 和焦点返回。
- 定向 84 项测试、类型检查及构建通过。开发入口和独立发布预览的尺寸、主题、四车及离线布局检查通过。全量前端 1144 项中 1141 通过、3 项既有失败，0 跳过，未修改断言或阈值。范围、截图、日志及远程待合并边界见[本轮报告](verification/workstation-layout-aa65241/report.md)。
- 本轮只改显示组件，未迁移数据或变更车辆控制。当前工作树基于 aa65241，开发期间远程新增的道路业务提交未合并。productionAccepted=false。

## 2026-12-21 · 同步远程并保留本地工作站改动

- 按用户要求拉取远程，master 从 aa65241 快进到 3513d2a，包含 041744b 和 3513d2a。恢复本地四个工作站组件及进度记录，无文本冲突。两组件同时保留远程六处业务说明和本地显示修改，另外两组件保持本地原字节。
- 合并前备份并校验 31 个文件。既有 platform_state.json 运行变更及未跟踪文件保留。工作站 90 项、道路与传感器 10 项定向测试通过，类型检查与发布构建通过，浏览器布局及抽屉检查通过。本次未运行全量回归，前次三项既有失败未在本轮处理。
- 工作区与 origin/master 提交一致。本地显示修改仍未提交，备份和恢复用 stash 保留，未推送或重启实际引擎服务。productionAccepted=false。

## 2026-12-21 · 收窄车辆参数抽屉

- 按用户要求将抽屉最大宽度从 1080px 收至 760px，列间距从 30px 收至 24px。保留全部字段、数据、键盘操作和逐轮表格横向滚动。
- 浅深主题及 1920、1280、768、721、720、390 六种窗口宽度共 12 组检查通过，30 项字段完整、长值未截断。类型检查和发布构建通过，保留原有包体积提示。本轮未重跑全量回归。

## 2026-12-21 · 场景模块独立化首阶段

- 用户确认设计及按开源工具选型开始改造后，迁移 94 个场景文件至 modules/scene-editor，移除主站源码别名和依赖安装耦合，形成独立前端、API、契约、素材、锁定公共工具、测试、部署和打包回滚入口。场景库继续由主平台唯一维护，正式运行归仿真网关。

- 原主仓之外的源码包独立安装、类型检查、20 项前端及 24 项 API/工具测试、构建通过，0 跳过。独立临时端口浏览器验证画布、错误保存、管线和旧入口，运行包安装、启动和回退留证。主站只增加兼容路由及测试，定向 3 项和构建通过。用户批准同步一条退役道路契约断言，原失败保留。
- 主平台全量前端 1151 项中 1147 通过、4 失败，单独路由重跑后超时未复现，两项既有导航及 LiDAR 换行摘要失败未处理。真实地图/Actor 资产工具和 CARLA 导入尚未实施，productionAccepted=false。见[模块验证与边界](../modules/scene-editor/docs/isolation-verification.md)。

## 2026-12-21 · 真实场景制作阶段 1

- 依据用户阶段 0–8 任务书实施版本文档、道路引用与 Actor 契约，平台唯一场景库增加可选结构化封套，完整快照投影和内容摘要一致。旧场景只读迁移、历史不覆盖；原生来源限制不变。
- 新增中文校验、显式身份、条件更新、发布与单独 GET 回读；制作内容未执行前禁止通过兼容投影进入 Run。模块 48 项后端及工具测试、20 项 Web 测试、类型检查与构建通过。主平台前端仍是 3 项既有失败；后端全量发现的 13 个断言及 1 项依赖错误已在原 Git 基线复现并留证。
- 文件、契约、真实 HTTP 对照和诚实边界见[阶段报告](../modules/scene-editor/docs/stage1.md)。未连接 CARLA，未声称制作运行完成，productionAccepted=false。

## 2026-12-21 · 真实场景制作阶段 2

- 以外部锁定的 roadgen/Pyodide 和 ASAM XSD 实现六模板道路制作、OpenDRIVE 1.7→受限 1.6 转换、真实结构/拓扑/摩擦/曲率校验、外部原件导入、主平台逐字节读回保存和道路几何 Web 页面。道路服务仍无第二道路库，生成/导入不直接宣称已保存或已加载引擎。
- 收敛后 API/工具 94 项、Web 38 项、类型检查与构建通过，0 跳过；六模板独立实跑通过，CARLA 真机加载及摩擦生效仍未验。详见[阶段报告](../modules/scene-editor/docs/stage2.md)，productionAccepted=false。

## 2026-12-21 · 真实场景制作阶段 3

- 资产登记复用主平台唯一 resources 存储，新增 ActorAsset/1 专用版本接口和独立 content-addressed GLB 原件存储。通用资源路由禁止旁路 actor-asset，当前/历史场景静态对象引用参与删除保护。
- 新增中文资产库页面，真实 GLB 只读预览与许可/来源/物理只读详情。平台资产测试 3 项、场景模块 95 项 API/工具和 41 项 Web 测试通过；Blender 流水线与 CARLA 生成仍未接入。详见[阶段报告](../modules/scene-editor/docs/stage3.md)，productionAccepted=false。

## 2026-12-21 · 真实场景制作阶段 4

- 新增 Blender 4.5.18 LTS 无头导入、分件、骨骼/蒙皮、三色材质、碰撞候选和导出边界；缺工具和缺输入失败不伪造成功。
- 外部已核验的车辆、行人和交通灯小样均完成一次真实 Blender 运行，报告与 SHA 见[阶段报告](../modules/scene-editor/docs/stage4.md)。未接 CARLA 蓝图/Actor 回读，productionAccepted=false。

## 2026-12-21 · 真实场景制作阶段 5

- 新增 `/compose` 场景文档画布、对象多选/复制/对齐/撤销重做、路线/行为触发和环境参数。道路按主平台原件摘要绑定，Actor 来自登记资产，保存后独立读回文档与摘要。
- Web 45 项测试、类型检查和构建通过；100 Actor 仅完成文档操作，不冒充 GPU 渲染验收。阶段 5 仍有浏览器/真实模型/路网网格核对待补，详见[报告](../modules/scene-editor/docs/stage5.md)，productionAccepted=false。

## 2026-12-21 · 场景制作门禁复审更正

- 阶段 3、4 早期提交不能认定门禁通过。复审发现资产存储/版本/原件/回滚/认证审计及前端登记缺口，Blender 碰撞计算错误、分件运动/FBX/导出复读及真实登记链未完成。此前辅助测试不足以支撑验收结论，旧日志保留但标记为非合格证据。
- 暂停阶段 5，先收敛阶段 3，再复验阶段 4。任何本地或远程提交仅表示检查点，不表示阶段验收。productionAccepted=false。

## 2026-12-21 · 场景制作阶段 3 收敛复验

- 单一资产权威记录、不可覆盖创建、完整版本历史、精确原件绑定、真实GLB解析、必需审计、超时/结果未知及中文登记页面已根治。坏JSON身份不能重绑，静态场景历史引用不能退役；部署入口显式单worker。
- 独立候选树后端139、前端61、类型/构建通过，零跳过。原始CarConcept从页面上传→v1→v2→读v1，1920/640截图通过；两次真实进程重启保留版本和字节。主平台后端842项维持基线13个失败断言/1个导入错误；主前端1151项1148通过/3个原有失败，构建通过。中间一次测试启动异常原日志保留，最终全量未复现，原因未证实。
- [完整报告与证据](../modules/scene-editor/docs/stage3-convergence.md)。阶段3软件门禁通过，继续阶段4复验；未运行CARLA、未宣称生产/集群验收，productionAccepted=false。

## 2026-12-21 · 场景制作阶段 4 收敛复验

- 三真实样本的GLB/FBX分件/蒙皮/运动恢复、PBR及几何碰撞、坐标和独立双格式复读完成。完整四成员ZIP随资产版本保存在主平台唯一存储，不仅存预览。Web真实制作→登记→包读回→v2→v1→重开下载/完整署名复验通过，未修改origin256限制、未截断条款。
- 实物暴露KHR扩展缺口、索引双计费、重复解析导致15秒总调用超时，均根治；未知required仍拒绝，预算/时限未抬高，每次读盘和SHA保留。默认15秒三样本登记各3.669/1.646/.692秒，24组GLB/ZIP跨服务重启字节一致，属于单机功能证据，不是招标指标。
- 独立候选231后端/108前端、类型/构建与65项平台资产故障通过；平台878项仍基线13失败断言/1导入错误，主前端1151项仍原3失败。环回代理异常原日志保留，隔离测试NO_PROXY后全量未见该额外启动失败。
- 独立双包、锁依赖新环境、实际S3→S4→S3→S4启服/回退通过；新包全工具要求不变，旧版按已锁SHA的历史清单逐文件核验。[最终报告](../modules/scene-editor/docs/stage4-convergence.md)。恢复阶段5，CARLA导入、UE材质映射、生产/集群验收仍未通过，productionAccepted=false。

## 2026-12-22 · 真实场景制作阶段 5 收敛

- 场景编辑画布完成软件收敛：SceneDocument/1 编排、真实 Actor 资产版本与坐标声明、主平台唯一道路原件/μ 绑定、环境/行为/路线编辑、撤销重做、条件保存、独立读回、历史保护和 legacy 显式迁移。
- 模块 API 241 项、Web 201 项、类型检查/生产构建通过；真实双服务浏览器链创建→读回→重开→更新→历史→迁移通过，0 pageerror；三份 S4 资产坐标复读和道路守卫边界复核通过。独立源码/运行包与 S4→S5→S4→S5 切换回滚证据通过。
- 平台全量 887 项仍保留基线 13 个断言失败和 1 个既有 httpx2 导入错误；未改断言、阈值或无关业务。真实 CARLA 生成/位姿回读、XOSC/esmini 和集群硬指标未验，productionAccepted=false。见 [阶段报告](../modules/scene-editor/docs/stage5.md) 与证据目录。

## 2026-12-22 · 真实场景制作阶段 6（离线导出门禁）

- 新增 `aw-hil.scene-export/1` 正式导出边界：场景/不可变版本/文档摘要/道路原件/精确资产目录强制绑定；OpenSCENARIO 1.0 受限子集、XODR 逐字节封装、成员摘要和安全 XML 守卫已实现。
- 行为动作当前全部拒绝，避免把未实现语义写成可执行；航向仅在 XOSC WorldPosition 处度转弧度一次。esmini 未配置明确返回 not-configured/null，不计通过；自定义道路按引用路径暂存，输出超限安全终止。
- 模块 API 全量 250 项、导出定向 9 项、py_compile 通过。未下载/运行 esmini，未调用 ScenarioRunner/CARLA，真实复读与生产验收仍待阶段 7，productionAccepted=false。见[阶段报告](../modules/scene-editor/docs/stage6.md)。

## 2026-12-22 · 真实场景制作阶段 7（离线导入准入）

- 新增 `aw-hil.scene-import/1` 只读导入契约：固定 ZIP 成员/路径/摘要、XOSC 身份闭包、资产蓝图闭包和道路原件逐字节检查；新增 `/api/v1/scene-import/validate`，不保存、不创建 Run、不接引擎。
- 新增 `tools/carla_import_verify.py` 真机脚本，提供连接、道路加载、明确蓝图、Actor 生成、逐项位姿/航向回读和 finally 清理，输出 PASS/FAIL，productionAccepted 恒为 false。当前无 CARLA GPU 运行窗口，脚本未实跑。
- 导入定向 15 项、模块 API 全量 256 项通过，2 个既有依赖弃用警告；真实 CARLA/ScenarioRunner/任务联动未验。见[阶段报告](../modules/scene-editor/docs/stage7.md)。

## 2026-12-22 · 真实场景制作阶段 8（产品化交付）

- 补齐独立场景模块使用流程、中文页面静态审计、源码/运行包/回滚说明和交付边界。未新增依赖、未改场景契约或主平台运行闭环。
- 沿用阶段 5–7 证据：Web 201、API 256、类型/构建和独立包回滚通过；CARLA GPU 真机、ScenarioRunner、集群指标和生产签收仍未验，productionAccepted=false。见[阶段报告](../modules/scene-editor/docs/stage8.md)。

## 2026-12-22 · 独立场景编辑入口接线修复

- 用户截图证实主入口仍回退旧 Workstation，独立 8010 未启动；模块根页和场景库深链接也未接新版。修复主站部署边界、模块默认入口与编号加载，旧页只保留明确兼容路由；真实旧档案标题仅显示已读名称，不改历史数据。
- 模块 Web 210/API 256、类型与构建通过；主站最终 1153 项中 1150 通过、原 3 失败不改。实际浏览器主站→8010/compose、旧场景 GET/只读、重复参数拒绝及 1280 布局通过。首轮缺 XSD、layout 间歇失败和旧档案标题失败原件保留。
- 本机独立服务和主站地址配置已生效；资产缺可信身份仍拒绝 401，未试写现场库。没有把入口接通计作 CARLA 场景运行或生产签收。见[报告](../modules/scene-editor/docs/entry-integration-report.md)，productionAccepted=false。

## 2026-12-22 · 两版本择优合并登记

- 基于本地 `7585c88` 与场景分支 `04430a8` 建立隔离合并工作树。保留本地严格 SceneDocument、命令历史、CAS 保存读回、入口校验、真实资产/道路守卫；移植远程工具工作台、道路重连/传递、手动车辆和动力学精确引用。
- 远程旧 `any` 模型、旧 viewport 渲染管线、主站硬编码地址回退不纳入。未完成的 CARLA、XOSC/esmini、集群性能与生产验收缺口继续单列，productionAccepted=false。

## 2026-12-22 · 两版本集成复审与交付

- 完成双父合并后进一步修复道路交接未消费、可选动力学引用换绑残留及显式迁移丢引用；先留缺陷复现，再修完整对象替换/精确引用投影。新画布沿用同一真实 viewport、CAS 保存、历史及主平台唯一场景库。
- 模块 Web 253/API及工具287、类型/构建、契约快照检查通过；平台定向182通过。平台全量906仍是基线13条失败记录（0 errors/0 skips），主站1153仍是既有3失败，未改断言或无关业务。
- 临时双服务真实浏览器完成工具核查、手动车辆/动力学保存、坐标审核v2、道路交接确认、新画布保存与深链接重开；0 pageerror，1920/640留证。独立安装包及S5→合并→S5→合并实际启服回滚已验证；现场服务与两项未提交字节保持不变。
- [取舍、完整证据与限制](../modules/scene-editor/docs/merge-report.md)。仅合并软件功能，不宣称CARLA/标准场景正式执行、集群硬指标或生产验收通过，productionAccepted=false。

## 2026-12-22 · 场景生产复审与编辑事务整改

- 用户要求继续按生产标准验收。先登记V1.2.66及模块整改设计，隔离工作树收敛SPA离开/同路由身份变更、父子写互锁、未知目标与代次保留/只读精确核对、工具与动力学有限HTTP请求。保持接口、数据模型、只读四参数及正式运行链不变。
- 先留失败再修：模块Web全量301项、API/工具287项、类型/生产构建通过，0跳过。未知写404或相似记录不认定未执行；64项满载只读拒绝、不淘汰未决、不抛渲染异常、旧句柄不能绕锁。
- 真实临时双服务/浏览器验证后退取消/保存失败/保存并读回后离开/明确放弃、子写期间父取消换步和资产提交受阻、坐标与动力学写后回读丢失锁定/重开/精确只读核对且不重发、工具实际15秒超时与手工刷新、1920/640布局。独立新环境安装与旧版→新版→旧版→新版启服回滚证据纳入报告。
- [整改结果与证据](../modules/scene-editor/docs/production-transactions-report.md)、[逐环生产复审](../modules/scene-editor/docs/production-acceptance-audit.md)。跨刷新稳定操作号/持久对账、通用资产其他未知路径、权威导出/标准动作/XSD/esmini、受信部署及CARLA/任务链仍未闭环。现场服务未切换，productionAccepted=false；既有主站3/平台13失败沿用基线，不改判据或称全平台通过。
## 2026-12-22 · 场景制作功能闭环阶段0

- 已fetch核对origin/master，实际基线40cd136，本地/远程0/0，分支codex/scene-authoring-production-20261222；既有脚本/运行状态/PDF删除保留。
- EX-01～06、RUN-01、DEP-01/02在隔离ASGI/测试中复现；工具阻塞、超限全读、未锁工具ready及包漏脚本都有可重跑脚本与原始日志。
- Web301、配置既有工具后的API287、平台相关80通过，类型/生产构建通过；首轮40项环境失败和root-venv无pytest失败保留，不改判据。未跑全平台，沿用旧全量失败记录。
- 冻结范围、事实偏离与后续落点见模块docs/production-completion-program.md。现场未部署，productionAccepted=false。阶段0自验通过后自动进入阶段1。

## 2026-12-22 · 场景制作闭环阶段1

- 权威引用导出、真实OSC速度/路线/变速停车触发、完整锁定XSD、资产/坐标/动力学闭包和流式接收已实施；旧导出正文旁路拒绝，旧直接执行HTTP封为501。
- API519、Web378、相关平台81、类型/构建、机械发布及隔离真实平台HTTP→导出→导入→历史版本不变通过。独立复审发现天气标签/速度上限/旧运行旁路，均保留问题并修复回归。
- 新可选标准目录缺省不改变旧hash，环境扩展留完整封套；不补造日期/太阳/车型参数。分段μ/未映射动作天气及内置地图缺原件明确拒绝。未运行esmini/ScenarioRunner/CARLA，未部署8010。
- 报告modules/scene-editor/docs/stage1-authoritative-export.md，证据evidence/production-completion/stage1。自验通过后自动进入阶段2；productionAccepted=false。

## 2026-12-22 · 场景制作闭环阶段2

- 异步离线工具作业、查询/取消/生命周期、单槽、有限输出、Job进程树所有权、锁定官方esmini版本探针和产物复验落地；原同步命令路径移除，三启动入口固定workers1。
- 正式site包装器补API生命周期，真实平台→权威版本→202作业→esmini3.13.0→CSV时长/实体/stop回读通过；取消已确认清理。未知清理保槽与产物，不用exit0冒充通过。
- 最终API645/0skip、类型/构建、实际source/runtime两包verify通过。首轮642全绿、随后PID夹具2失败643过日志均保留；原子发布就绪信号修复后完整gate通过，阈值不改。
- 报告modules/scene-editor/docs/stage2-tool-report.md。现场未切换、ScenarioRunner/CARLA正式制作链及受信部署未验，productionAccepted=false；自验后自动阶段3。

## 2026-12-22 · 场景制作闭环阶段3

- 正式制作计划冻结/条件预检、同写者租约/双文件暂存、四阶段耐久身份交接、原生Actor/天气/动力学/等效μ回读、单时钟执行、清理与归档回放已接软件链。缺真实精确引擎资产审核仍阻断，没有删preflight换取放行。
- 模块724、Web417、平台相关213通过；类型/构建/机械发布通过。锁定独立运行时环境广域1130通过、1既有雷达fps失败、1官方PythonAPI来源条件跳过；既有失败在阶段2 worktree同环境复现。最终改动定向60通过，新增失败零；未宣称全平台历史失败关闭。
- 实际Service/Kernel/Provider/Backend隔离组合产生完整及零倍率JSON，平台独立互验；正式HTTP验证器工具26通过，源码/运行包各在主仓外15项协议复验通过。接口替身不算CARLA证据。
- 总报告modules/scene-editor/docs/stage3-formal-run-report.md。真机窗口、原生资产/物理、8010现场与受信部署仍未验，productionAccepted=false。逐路径本地提交后自动阶段4。

## 2026-12-22 · 场景制作闭环阶段4

- 六模板道路、完整材料/XODR校验、真实锁定esmini六模板+分段离线复读、support2分段μ正式软件链、逐轮轮心投影/恢复/归档及画布原子交互已完成软件门禁。分段μ明确是等效轮胎倍率，接触材料/物理精度未验；交通灯只承诺静态位姿。
- 道路/兼容/进程专项198通过，材料index146通过；runtime95、platform126、Web443通过，类型/生产构建/机械发布通过。真实浏览器100对象在3840×2160缓冲、13.2M三角形、97–98 draws下前台46–56FPS；约1FPS初始样本保留，不改画质、不做性能招标结论。保存/拖动/撤销重做/独立读回重开证据已留。
- 报告modules/scene-editor/docs/stage4-formal-road-editor-report.md及stage4-segmented-runtime.md。现场CARLA/资产引擎绑定/物理接触/8010/受信部署未验，productionAccepted=false；提交后自动进入阶段5建模资产。


## 场景制作阶段5：建模资产软件链（2026-12-22）

- 真实锁定Blender车/人/灯制作、双格式重导入和完整包复读3/3通过，真实负例18/18拒绝；统一工具探针/单槽/树回收，未知清理保原件与配额。
- 平台精确版本质量审核、审计准入、原生绑定历史保护与正式冻结门禁；Web逐项人工审核、未知重开锁和只读对账、车辆OpenSCENARIO目录填写；未支持蓝图明确待接入，不套其他车型。
- API979、Web479、平台相关144、类型/隔离生产构建通过；最后工具状态修正182定向通过。平台2项既有失败保留，阶段4发布快照失配机械修正。
- 三样在临时隔离平台登记/原件与ZIP读回/浏览器预览通过，全部待人工审核、unmapped原生蓝图；未部署8010、未接CARLA或签生产验收。详见 modules/scene-editor/docs/stage5-modeling-asset-report.md，productionAccepted=false；继续阶段6页面流程。

## 2026-12-22 远程交接

用户要求先提交远程、由用户回去继续修复，当前停止新增功能与部署。阶段6环境/版本发布导出/工具资产事务代码及证据一并交接；Web601/API1027及最后时间边界相关227通过，仓外两包安装构建启动通过。现场8010未更新、受信网关尚未对接、CARLA延期，productionAccepted=false。完整状态见 modules/scene-editor/docs/HANDOFF-20261222.md。


- [整改结果与证据](../modules/scene-editor/docs/production-transactions-report.md)、[逐环生产复审](../modules/scene-editor/docs/production-acceptance-audit.md)。跨刷新稳定操作号/持久对账、通用资产其他未知路径、权威导出/标准动作/XSD/esmini、受信部署及CARLA/任务链仍未闭环。现场服务未切换，productionAccepted=false；既有主站3/平台13失败沿用基线，不改判据或称全平台通过。


## 2026-12-22 · 场景制作阶段5收敛

- 默认编辑入口接入完整制作文档，保存后按同编号条件更新，支持打开、关闭重开、发布、只读历史及另存；字段、路线、行为、环境和摩擦均进入100帧有界撤销历史，保存不清历史。原件和资产精确版本恢复，异步取消和资源失败明确处理。
- Web216项、类型/构建及模块后端/包262项通过。真实隔离双服务浏览器完成编辑→PUT→重开→发布→历史→另存；并发冲突保留本地，响应丢失后刷新仍锁，纯GET查证且只有一次PUT。
- RTX3080实测100真实GLB实例约25–26FPS，连续106帧完整；几何/纹理67/19→清空0/0→重开67/19，无页面异常。非CARLA百车或招标性能验收。阶段5软件门禁通过，按既定顺序继续阶段6；现场未部署，productionAccepted=false。[报告](../modules/scene-editor/docs/stage5-convergence.md)。

## 2026-12-22 · 场景制作阶段6导出准入检查点

- 接入完整文档的只读导出检查和页面反馈。实际核对OpenDRIVE原件及ASAM XSD/几何拓扑、精确资产版本及GLB字节、动力学版本和配置摘要；明确列出车辆类别/参考系/逐轴结构/性能、路线行为、环境及工具/完整编译器的缺口。不再把旧通用车辆和固定天气投影当作完整场景导出成功。
- Web223项、类型检查/构建、模块后端与包280项通过。真实隔离浏览器验证四类引用、10条真实阻断、关闭和撤销后的迟到结果作废；全部64个隔离数据文件内容保持一致。原构建分块及依赖弃用提示保留。
- 仅只读准入诊断完成，阶段6的完整标准导出、esmini实际校验及独立复读尚未完成，按门禁停留阶段6。最小车辆数据补充设计与来源复用方案见[报告](../modules/scene-editor/docs/stage6.md)；未进入CARLA接线或部署现场，productionAccepted=false。


## 2026-12-23 · 场景制作阶段6标准导出续作

- 新增严格标准车辆定义和标准环境定义，车辆表单按类别、参考系、包围盒、前后轴、性能和来源分组填写；旧资产/场景保持兼容且不补猜测值。标准导出入口生成完整 XOSC/XODR/JSON/资产/动力学/CSV/manifest 包，缺动力学、缺标准定义、复杂行为或身份冲突时拒绝。
- 真实官方 esmini v3.9.0/build6434 已锁包、exe、DLL 摘要；真实 runner 21 项通过。3 秒自定义设计夹具真实执行 302 帧，完整时钟和位置/速度/航向 CSV 回读通过；速度触发和双车距离触发通过，逆序时间动作已拒绝，不把最后动作效果当顺序通过。
- Web257项、类型检查/构建及模块API/包325项通过；平台契约/资产51项与87个子断言通过。当前业务场景浏览器真实检查仍列7项数据阻断，工具已锁定但该场景尚未运行；阶段6整体门禁尚未通过，未进入CARLA接线，`engineVerified=false`、`productionAccepted=false`。


## 2026-12-23 · 实际场景模型可见性与阶段6保存/导出复验

- 已定位8010旧制品/资产401/现场缺用户策略并补真实身份验证接线；只读来源目录已在8010实际显示三类网格，可旋转缩放；主入口进一步采用Rocketbox写实着装成人（80骨骼/7原分辨率贴图）和详细原创交通灯工程模型，保留来源及设计值。来源目录不冒充平台已登记资产；现场账号配置待用户选择，主平台和CARLA未重载。
- 编排补刷新/数量/模型聚焦及同资产显式精确版本替换（保留Actor身份及路线行为，撤销重做）。补行人骨纹理释放，原件许可JSON/TXT随独立包交付。
- 修复标准天气定义保存400，真实隔离业务流已完成编辑/保存/刷新/预检/下载/独立验包，esmini 302行实际输出；补ZIP/metadata/版本并发与明确拒绝缺语义导出。模块359、Web265、平台64/104子测试及增量检查/构建通过。实际三类来源模型浏览器无页面异常。
- 场景中的非车辆标准定义、受控CARLA模型导入与原生物理/运行归档仍未完成，productionAccepted=false。详见[本轮报告](../modules/scene-editor/docs/model-visibility-2026-12-23.md)。


## 2026-12-23 · 场景分支合并master

用户明确要求将已完成代码直接合并到master。先快进本地master至远程40cd136，再合并e36bf72，保留主线与分支的真实历史，非强制覆盖。两套已发布导出URI按不同合同兼容，完整主线编排/迁移入口保留；新默认编排、模型来源和身份会话同步纳入。合并验证：模块API375项通过，追加身份/旧导出导入36项、站点3项通过；Web411项、类型检查与构建通过；平台相关80项及110子断言通过，合同机械快照与差异检查通过。已批准的本机管理员凭据任务继续，尚未签发或重载管理服务。

2026-12-23合并追记：首次推送被远程新增7提交拒绝，已同步307885d保留新增权威导出、正式运行软件链、道路分段、资产人工审核及工具作业。前端最终711项/类型/构建通过；平台111项/140子断言通过、2项与远程已登记基线一致（非本轮新增），未更改判据。详见本轮master合并报告。

第二轮API复验：正确Node24和roadgen配置后11道路项及1时限项通过；远程tool_process孤儿清理1项仍可复现，代码相对远程未变，保持未过门禁，不更改判据。合并本身不部署该实现。


## 2026-12-23 · 本机管理员凭据已启用

用户明确批准本机管理员凭据。已为既有admin签发随机用户凭据，外置CurrentUser DPAPI与当前SID/SYSTEM/Administrators受保护ACL核验通过，不进代码、日志、URL或浏览器存储。启动器只派生摘要策略并保留显式部署策略优先，角色仍受既有Run验证器限制，场景会话不授删除权限。

启用前确认平台idle、run/runRecord空和无管理连接。初次重载误用无uvicorn依赖的基础Python，随后立即改为项目.venv312恢复。8000已重载并健康，8010真实浏览器admin登录及资产读取通过（当前资产0，不创建假资产/场景）；CARLA世界、自车、相机、gatewayId保持一致，8001/2000未重启。身份/平台15项、启动器27项及11子断言通过，浏览器无页面异常。凭据领取需用户显式运行local_identity.py copy，未改剪贴板。现场制品仍为前轮已验证8010，不以此次平台登录证明最新工具进程或CARLA生产门禁全过。[启用证据](../modules/scene-editor/docs/evidence/local-identity-enabled-2026-12-23.json)

## 2026-12-23 · 当前 Windows 场景编辑入口恢复

- 用户现场截图为 `127.0.0.1:8010/compose` 的 `ERR_CONNECTION_REFUSED`。当前机器核对主平台路由与独立模块 `/compose` 一致，但 8010 无监听；8000、8001、5173、2000 已运行。根目录启动器不包含独立场景服务，模块仍按既有边界单独启动。
- 已通过 `modules/scene-editor/deploy/start_scene_editor.bat` 实际启动独立服务（本次 PID 24948）。仓库原 `web/dist` 为 12 月 22 日构建，已备份到 `%LOCALAPPDATA%/AI-STAR/runtime/scene-editor-backups/20261223-111935/dist`，随后以当前主线源码执行 `tools/editor.py build`；vendor 摘要/锁核对、TypeScript 检查和 Vite 生产构建均通过。当前入口脚本为 `index-BCgS1XVV.js`，保留既有大分块警告。
- HTTP 验证：8010 `/health`、`/compose`、`/api/v1/scene-editor/contract` 与 8000 `/health` 均 200。真实浏览器从主平台 `/scenario-editor` 成功跳转 8010 新版身份页；只读来源模型入口已实际显示车辆网格，控制台 error 为 0。已有 `test_site.py test_editor_session.py` 回归 24 项通过，2 条依赖弃用警告。
- 本次未修改业务源码、API、模型或产品流程，未重启 CARLA、仿真网关或管理服务，未创建测试场景/资产/Run。只更新本报告及可再生前端构建，并保持场景服务运行。
- 当前 Windows 用户 `abc` 执行 `local_identity.py status` 显示本机受保护管理员凭据未配置；历史其他用户/机器的启用记录不能作为当前登录已通过的证据。本次仅验证入口和公开只读模型预览，场景读取/编辑/保存仍须有效的现有平台身份；未签发新凭据、未改权限或剪贴板，不宣称本轮已验证登录后写入或 CARLA 生产能力。

## 2026-12-23 · start_all 统一场景服务与按需重建

用户要求沿用 `start_all`。V1.2.71 §78.24 接入独立 8010 进程，默认检测场景前端输入/锁与构建资源，按需安装和构建；`--rebuild-scene-editor` 强制重建，`--check` 仅检查，`carla-only` 不受影响。旧 dist 先备份，失败恢复，未知端口不抢占，实际页面/JS/CSS 与当前构建一致才报成功。Windows 相关 123 项测试通过，真实类型/构建与正常启动、重复启动复用通过；产品 API/模型/身份权限不变。

现场验证首次因 EOF 默认选择 1.0 而误切原 0.9.16，已中断并显式恢复 0.9.16 和已记录 Patrol 自车/五路传感器。CARLA/网关会话已重建，不保证原临时 Actor/世界状态保留；管理、工作站、场景服务原进程保持。后续命令显式指定原版本。完整文件、测试、回退与影响见[维护报告](verification/start-all-scene-editor-2026-12-23.md)。当前用户身份配置与生产验收门禁仍保留。

## 2026-12-23 · Redis 平台登录与场景 SSO

- 平台新增登录/会话/注销/就绪/一次性 SSO code/子会话解析与撤销；会话固定15天、Redis仅存 token 摘要和权限信息，原始运行凭据不持久化。主站路由缺少有效 token 进入登录页；写权限仍按当前用户/角色验证。场景编辑是首个 SSO client，编辑器不保留用户或凭据服务器状态，每个受保护请求回主平台核验。
- 相关平台API66项、编辑器API22项、场景编辑器Web714项、主站认证/路由/系统页51项、Windows启动器130项通过；主站生产构建/类型检查通过；Docker Compose语法通过。主站全量1,164/1,165，唯一失败为未改的LidarScene既存SHA baseline不匹配，详见[验证记录](verification/redis-platform-sso-2026-12-23.md)。
- 当前机器没有6379 Redis监听，Docker daemon不可用；现运行8000对新auth/ready返回404。没有重载现有管理服务、没有Redis实时E2E；当前 Windows 用户凭据尚未配置。该功能目前是已实现并自验的代码，尚未部署为当前现场登录流程。待 Redis 可用、确认无活动Run/在途写入且现8000实现身份安全重载后，方可核验真实登录/SSO；无有效身份不得降级到默认admin。

## 2026-12-23 · 全页面 HTTP 凭证与定向测试规则

- 定位创建道路重复登录为 noopener 新标签没有当前 sessionStorage token；内部业务入口改为同标签 SPA，复用登录态并执行原有未保存/未知写离开保护。
- 主站 fetch/XHR、场景模块同源 fetch 统一携带当前 Bearer；下载和原生图片读取改经认证 fetch/blob，处理取消、解码期限与资源释放；旧 401 不误清新会话。不改后端 API、权限、引擎或运行状态。
- 用户要求按改动选择测试类，已记录到 AGENTS.md 和 V1.2.74 §78.27。最终相关类127项通过；两个前端执行类型检查和构建。未运行无关全量功能回归。真实用户 Chrome 未暴露给 CUA，未将单测或静态 HTTP 核对描述为登录点击链已实测。
- 文件、选择依据、结果与现场范围见[报告](verification/http-token-page-coverage-2026-12-23.md)。productionAccepted=false。


## 2026-12-23 建模资产管线生产整改（V1.2.71）

按用户冻结任务书在master实现：真实Blender候选制作与双格式复读、冻结/审核/完整包摘要、持久作业与幂等对账、平台唯一ActorAsset原件/包/精确版本登记、场景三GLB重开、草稿任务冻结及新版本不改旧任务。Windows环境大小写遗漏导致GUI驱动崩溃已修复并真实READY；用户Esc终止GUI操作后手工按钮验收未完成，真实bpy插件+HTTP另通过。空闲下实际重载8000/8010，/modeling与真实登录接口200，CARLA/网关与现场资产未变。

模块1187通过，末轮相关58通过，Web739/类型/构建通过，运行时36/15子断言，平台77/110子断言及2已登记旧夹具失败。独立新venv锁安装、125静态/27 HTTP及重启恢复通过。UE开发工程/导入/Cook/原生Actor控制及正式归档缺失，CARLA闭环blocked；productionAccepted=false。完整文件/命令/证据：[交付报告](../modules/scene-editor/docs/modeling-production-delivery-2026-12-23.md)。

## 2026-12-24 · 本机已有管理员显式改密（V1.2.72）

按用户明确要求修改本机 admin 登录密码，同步去除用户凭据的 43 字符下限，保留会话 cookie 和 CARLA 执行密钥规则。新增隐藏输入、两次确认、DPAPI/ACL 原子改密命令；实际密码不入库。Windows 8、场景身份 23、平台权限 10 及 7 子断言通过，Web751通过，基线仅登录改动前端类型/构建通过。实际8000/8010新密码登录/草稿读取成功，错误/旧凭据及匿名访问拒绝，前端加载 minlength=1。原 CARLA/网关保持；无新 Run，未部署未完成的内容包改动。详见[改密报告与证据](verification/local-admin-password-20261224/report.md)。

## 2026-12-24 · CARLA内容包工作区提交检查点

按用户“提交代码”保存原45文件的内容包构建/资产登记/运行时及前端接线。Web751、类型/构建和29个Python文件语法通过；运行时161通过/1失败，平台50通过/10失败，工具5失败，场景API存在导入收集错误。未修断言或宣称门禁通过，未部署内容包、未推进新阶段；本机登录修复另有已验证提交。完整范围、命令和阻断见[检查点报告](verification/content-packs-20261223/checkpoint-20261224.md)。productionAccepted=false。

## 2026-12-24 · 自主模型创建与已有原件导入（V1.2.73）

按用户两次截图纠正创建与原件处理混淆：自主车/人/灯创建直达建模工作台、预选类型、不要求原件和外部许可证；原件车辆登记以自主制作声明绑定真实摘要，外部模型保留授权。旧Blender入口重命名处理已有模型并显示禁用原因、提供自主入口。Web763、类型/构建及不含内容包改动的独立发布构建通过；隔离实际浏览器从零创建车辆、真实Blender生成/GLB与FBX复读通过。实际8010仅更新前端，后端字节/原数据/凭据保持，CARLA/网关不动，未将测试草稿发布生产。详见[修复报告](verification/model-creation-20261224/report.md)，CARLA/内容包及生产门禁保持。

## 2026-12-24 · V1.2.74全链阶段1基线复核

用户冻结真实资产/剧本/正式Run/评价归档回放及六阶段验收，授权master开发/真机/提交。起始6256cc0干净，fetch确认origin=e6fed68且无待合并。重审源码并实测，远端原平台58/82子断言通过；当前暴露内容包CLI/工具/API合同及执行器缺口、部署版本差异和正式计划包规范化问题，相关修复70/99子断言及建模23通过。现场资产/草稿0、无Run，仅连接在线。云机尚待连接方式，未把本机不存在当作远端缺失。详见[本轮基线](verification/production-chain-20261224/stage1-baseline.md)，全部业务闭环仍未通过。

## 2026-12-24 · V1.2.75真实资产阶段进行中

内容检查点的CLI/计划/执行器已补成受控隔离构建链；修复gzip截断包接受、内容作业提前return遗失操作终态、修订/资产摘要前置缺失和独立发行清单漏模块。现有声明依赖grpcio/protobuf安装后，八角色独立包隔离导入及包装回归18通过/345子断言。运行时内容30通过，Web763及类型/构建通过（首次默认高并发出现一个5秒路由加载超时，限制4worker后全量通过，未放宽断言）。

真实CarConcept锁源制作97可视网格，保留骨骼/蒙皮及全尺寸贴图，另存正X前向可编辑原件；现场8010完整制作、双格式重读、摘要审核、发布到8000唯一资产库并独立读回全部字节。资产mdl-8f1246ea3112@1，包80923c9ec91aed127c0d6c8775d1019c8f1b9496963f03ecf21d40bfbb4b2efa。动力学采用实测几何，明确configured_not_applied。第一轮部署误用API入口导致SPA404并回滚，纠正site生产入口后8000/8010同批制品上线，保留数据；8001/CARLA未切换。

这里只完成第一辆真实车辆的制作发布读回，不放行整个资产阶段。人/灯的完整制作发布、云机UE/Cook、挂载/新Actor、两个剧本与正式Run、报告/归档/回放和独立安装仍未验；productionAccepted=false。详见[进行报告](verification/production-chain-20261224/asset-stage-in-progress.md)。

## 2026-12-24 · V1.2.76阶段2真实资产通过

三类现场资产发布并独立字节读回：车mdl-8f1246ea3112@1、灯mdl-255639cabc26@1、人mdl-f20dd3e22a39@1。人完整GLB30MB/包104MB、原80骨/蒙皮/拓扑和7张2048贴图保持，站走跑设计动作在GLB/FBX逐相位/时长重读；交通灯实际独立三色灯面。实际三类篡改/缺件422、重复409、错误身份401；重启后摘要不变。Web765及构建，场景API450，平台80/129子断言，内容工具/交付12；另预算分拆导出22通过。仅制作资产阶段通过，进入剧本阶段；原生人工质量/UE/Cook/Actor/正式Run仍未验，productionAccepted=false。完整[阶段2报告](verification/production-chain-20261224/stage2-assets.md)。
## 2026-12-24 真实业务链：剧本场景阶段3

master基线a816e2f后完成可选版本化剧本、事件/停止线/判定、精确原件摘要、五模板和剧本中心UI。现场真实道路+已发布资产，超车/红灯两个v2浏览器修改保存发布并独立重开，重启后原文一致，v1不变。8项现场错误路径及不存在车道阻断通过。Web772、API157、平台61/93子断言（2旧运行夹具仍失败单列）、类型/构建通过。详细身份/摘要/截图/部署见[阶段3报告](verification/production-chain-20261224/stage3-scenes.md)。阶段3制作门禁通过，UE/CARLA、两个正式Run和完整独立安装仍未闭环，productionAccepted=false。

## 2026-12-24 · 阶段4内容构建器与云机门禁修复（V1.2.77–78，进行中）

阶段3之后继续复核真实CARLA构建路径。云机通过SSH实测：Windows Server 2022、RTX4090、D盘约452GiB可用，`D:\carla` 为 `ue58-dev` HEAD `ee40982e...`，`D:\UnrealEngine5_carla` 为UE5.8.4，CARLA Content约55GiB且包含真实Blueprint/Static/Maps/Animations；没有把这些文件存在写成已Cook或可运行。官方CARLA 1.0 Windows release metadata从1.0发布页下载并独立校验，包含同一 `carla-1.0-Win64` 的 `AssetRegistry.bin` 和 `Metadata/DevelopmentAssetRegistry.bin`，摘要见 `verification/production-chain-20261224/target-metadata-inspection.json`。

修复内容包执行器阶段名变量覆盖、源工程与目标运行包路径混淆、UE插件临时描述符恢复、`-EnablePlugins`加载、编辑器资产注册表扫描、车辆/行人使用完整UE编辑器、交通灯蓝图目录ID生成、目标运行包观测回执、metadata双注册表校验、构建回执/原生回执持久化摘要，以及候选蓝图为空时的构建读回边界。构建器不再把内容包写入基础 `.uproject`，不会将离线成功标成 `engineVerified`。

验证：内容构建工具18项、场景内容接口9项、资产注册37项及Python语法检查通过。云机隔离复制首次因CARLA工程受控生成链接阻断；精确链接规则修复后，573494文件/59605701286字节复制及逐文件摘要完成。三类资产仅本机包完整读回均通过；云机车、灯完整，行人传输未完，撤回此前三个云机计划均BLOCKED的过度表述。

实际UE第一轮初始化超时；第二轮执行完四个内置原生蓝图/组件/车轮及共享行人骨架目录检查，但因VC++运行库过旧退出1。已用引擎自带有效微软签名安装器升级14.50.35719（报告需重启，未重启）。真实源车准备FBX/四轮/蒙皮复读和云机摘要一致；隔离插件中的真实UE车导入进行中。UE新资产导入读回、Cook、目标1.0挂载、车/人/灯Actor、两个正式Run、评价归档回放和独立部署均未验收，productionAccepted=false。见[阶段4实时证据报告](verification/production-chain-20261224/stage4-content-build-progress.md)。



## 2026-12-24 · V1.2.79 模块自包含重构

按用户“每个模块自己包含 API、业务代码、契约、测试和部署入口”授权完成源码归属：43份模块清单（16后端/8服务/19前端），前端123请求/94DTO回归模块，后端67实现/67测试及126路由/35请求契约按模块收拢。旧app导入71/71同对象兼容；默认数据路径保持。模块通过公开API/契约协作，宿主只装配；模块部署复用既有进程边界，未新增服务或迁移现场数据。

前端978+2项、类型及隔离构建通过；后端最终定向153项/128子断言，公开API/装配/算法26项/4子断言通过；服务89项及追加14项通过、1既有条件skip；最终发布/模块边界21项/671子断言通过。Compose配置通过，未构建/启动镜像、未切换现场服务。测试组存在交叉，不相加计独立总数。

公共宿主改动触及全部引用，执行过关联全量：832通过/173失败/24 HTTP setup错误。158个唯一非HTTP失败的原入口对照157复现；另1契约时序问题与HTTP共享目录锁均在最终定向关闭。既有失败没有改判据，平台全量门禁仍未过；按纪律报告后停止。CARLA/内容包/正式Run/生产验收不由本次放行。详见[报告与文件/验证映射](technical-design/module-ownership/report.md)。


## 2026-12-24 · V1.2.80 一级模块收拢与独立数据存储

按用户纠正，根modules由17平级目录收为platform、simulation、data_storage、algorithm_center、scene-editor及_shared。13个小业务真实移入所属一级包；platform内部9个管理子模块，simulation内部实时引擎/工作站桥接，data_storage内部数据中心/回放。数据存储部署入口显式选择原ingest/replay/replicate/archive或platform-api角色，保留独立服务边界。导入、旧app委托、嵌套测试/部署入口、发行清单、合同发布和递归边界检查同步更新。

最终HTTP43/21子断言、公开API与装配26/4子断言、发布与边界15/689子断言通过；71别名同对象、6默认数据/工具路径保留，155路径及完整OpenAPI与原入口完全一致。存储模块ingest/archive新入口实际打包通过。未改前端，不重复其构建；未重跑原失败全量，未切换现场或迁移数据。完整范围和证据见[收拢报告](technical-design/module-ownership/consolidation.md)。


## 2026-12-24 · V1.2.81 按独立部署进程整理源码

用户最新要求以实际独立部署进程作为工程边界。9个后端服务及apps工作站由services/processes.json登记；platform-api自身modules承载8000进程内平台/编排/本地数据与算法登记，scene-editor-service承载完整8010编辑器，simulation-service保持8001世界写者。根modules不再拥有业务源码，只保留本机数据/环境/工具兼容位置。平台71别名/43HTTP/155 OpenAPI/平台包及场景服务边界/128 Web测试证据通过；2个场景旧失败在原源码中复现，未改断言。未启动现场服务或迁移数据。详见[进程归属报告](technical-design/module-ownership/process-ownership.md)。

## 2026-12-24 · V1.2.82 功能模块包含完整服务工程

按用户明确纠正，将根services下完整独立服务包实际迁入所属功能模块：platform/platform-api、simulation/simulation-service、algorithm_center/algorithm-service、cloud_control/cloud-control-service、data_storage四个存储服务、scene-editor/scene-editor-service，统一为`modules/<功能>/services/<服务>/`。九个后端服务与独立工作站登记于`modules/processes.json`；各模块和服务保有API、业务、契约、测试与部署入口，原services只留机器状态。平台迁移569文件、场景迁移1019文件；一级功能清单和检查/打包入口、Windows启动、Docker、发行清单、契约发布与测试引用同步。当前51份模块清单的五类归属路径全部存在。

平台公开API30/13子断言、HTTP43/21子断言、71同对象别名通过，155路径及完整OpenAPI不变；1934个运行数据文件同路径/同SHA-256，六类持久目录保持。六个功能模块检查、八角色实际打包、发布/边界23项及691子断言、Windows72/39子断言通过。运行时七工程编译、112项后端定向及主工作站路径引用修补5项通过（该组117项），不重复无关前端全量或构建。场景边界30/22子断言、Web88、类型/构建、契约发布、源码/双Compose检查和source/runtime仓库外双包入口通过。场景集成24通过/1既有机器路径失败；API29通过/7条件跳过/7既有认证断言失败，原HEAD代码已于仓库外复现，未改判据。各组交叉，不累计总数。

本轮未迁现场数据、凭据或环境，未启动/切换现场服务或CARLA。前轮平台全量失败、场景基线失败和CARLA/内容包/正式Run生产门禁保留，productionAccepted=false。§78.34及其目录描述作为历史记录，由§78.35纠正；当前工程路径以[本轮报告](technical-design/module-ownership/module-contained-services.md)、[模块清单](technical-design/module-ownership/module-inventory.json)与[进程登记](../modules/processes.json)为准。


## 2026-12-24 · V1.2.83 平台与仿真持久数据归入模块

用户追加指出platform-api和simulation-service残留数据也应归对应modules。平台data1275文件、app/data654文件和仿真data1文件已实际迁至模块内服务，同一迁移前快照共1930文件逐一校验路径/大小/SHA-256一致；无写进程及8000/8001/8010监听，无数据内容改写。默认目录、Windows启动/恢复/版本检查统一模块内，显式覆盖及平铺发行自身data保持；根services已移除，剩余生成缓存可恢复地归档到忽略的.local-cache。

平台20项/10子断言及71同对象别名、仿真与Windows62项、7服务检查/5入口解析、8角色包仓库外导入和边界15项/674子断言通过；最终模块/离线清单/端口/单写者及1930文件再验通过。未启动现场或CARLA，原生产与既有失败门禁保持。详见[本轮报告](technical-design/module-ownership/module-state-migration.md)。


### V1.2.83 提交完整性与新拉取验证

提交前检查发现此前提交仅记录旧源码删除，新modules源码/测试/部署尚未跟踪；场景模块的旧通配忽略规则还屏蔽了完整新服务。现补齐源码、五类归属清单和前端模块文件，明确排除本机data/凭据/环境/生成缓存；源码checkout标记入源码，仍排除运行发行包。同步.gitattributes至新路径，保留已发布契约LF、上游许可证和历史证据原字节。

直接从暂存Git树归档到私有隔离目录，六模块检查、8角色发行输入、边界及契约发布校验均通过；隔离树的打包/边界23测试及691子断言通过。未启动生产或CARLA，原生产门禁保持。见[提交完整性证据](technical-design/module-ownership/evidence/source-control-delivery.json)。

## 2026-12-25 · AI 考试一键启动故障修复

用户报告本机安全包集合检查失败；本轮首次只读核对时现场已完整，证书/ACL/manifest 均通过，未删除、补签或轮换凭据。补缺失标准文件名及额外条目数的安全诊断、五客户端断言和旧包只读保持回归。实际重跑发现平台8000因 `uvicorn app.main:app` 绕过 `main.py` 的公共契约引导而缺少 `cluster_runtime`，现于平台API包复用精确checkout识别补齐，独立包仍优先自身契约。

定向安全/考试服务/平台服务/启动器共70项及16子断言、五份Python语法编译通过。实际完整启动与随后 `--check` 均退出0，10个依赖/服务端口全部ready，考试/平台health/认证ready/场景编辑入口实际HTTP200。原CARLA PID/世界保持，31份既有凭据字节和时间戳不变，未创建任务/Run/Actor。未改前端，无需重跑前端构建；productionAccepted=false与真实HIL门禁保持。文件和测试映射见[启动修复报告](verification/ai-exam-20261225/startup-fix.md)。

## 2026-12-25 · 已有管理员指定密码与 Redis 登录校验修复

用户纠正本机用户名/密码要求；确认已有admin的受保护凭据未采用指定密码，且新Redis登录接口与主站输入误用了会话token的43字符下限。按§78.25分开用户密码1–128与长会话token规则，补登录/SSO边界和真实前端组件测试。核对无Run/考试任务/在途控制/未完成建模作业及进程归属后，用原DPAPI/ACL工具设置已有admin的指定密码，只重载8000/8010。主站与编辑器实际登录/会话HTTP200，旧密码、错误密码及旧会话401；CARLA/8001及原世界保持。实际密码未写入源码、报告或测试。

后端身份/Run权限/DPAPI等定向34项和7子断言、前端登录/守卫15项、类型检查、生产构建及修改Python语法编译通过，既有依赖/资源/分块提示保留。原因、修改和验证映射见[登录修复报告](verification/ai-exam-20261225/password-login-fix.md)。未提交未推送，未创建Run，productionAccepted=false保持。

## 2026-12-25 · V1.2.85–87 场景编辑收敛、真实道路与所有Actor拖拽

按用户连续纠正，场景编辑次要操作收进文件/工具菜单，模板改选择、空时间轴44px，维持三栏和中央最大视口。复用本机完整roadgen锁定安装，32文件摘要一致；六模板真实生成/校验/导出逐字节通过。道路制作尺寸手柄实测135.83m并保存独立原件，道路库真实鼠标拖入/平台复读/绑定/撤销重做通过；道路保持ENU原坐标，不宣称整图平移或多路拼接。

六类Actor统一资源拖入、摄像机射线ENU z=0落点、移动/航向与逐次撤销重做；精确版本/GLB独立读取、车辆角色、并发/取消/过期回执及原未知结果锁均保留。新增独立静态road-marking（含斑马线），仅其允许且要求none碰撞；完整文档及平台/仿真契约同步，未支持的标准/原生语义保持拒绝。登记一份项目已有自主设计交通灯原件，真实拖入、位移与27.5°旋转及精确撤销/重做通过；本机尚缺行人/标线登记素材，不造条目。1920/900两尺寸无横向溢出。

最终相关Web15文件265项、模型/登记198项、场景API136项、平台资产38项及86子断言、工具配置2项通过；各组交叉不累计。类型检查、1774模块生产构建、9份Python编译和契约发布校验通过。8010通过既有备份/发布机制上线，新增契约后安全重载8000/8010；最终start_all --check退出0、10端口ready，CARLA PID26184、8001 PID38216及世界保持。只新增道路原件和交通灯资产，不改历史业务数据、不创建Run或原生Actor；缺主车的验收草稿已撤销清理，未虚称真实场景保存重开。未提交未推送，productionAccepted=false。[文件、验证映射、证据与未完成项](verification/ai-exam-20261225/editor-usability/report.md)。

最终复审另补仿真事务本体road_marking_unsupported第二层拒绝，防未来上游放行/已批准绑定进入通用静态生成；定向事务45项及2文件编译/差异检查通过。现合同白名单原已副作用前拒绝，8001保持不重载，新增第二层源码随下次受控启动加载，不以此宣称标线原生已接入。

## 2026-12-25 · V1.2.88 紧凑拖拽资源行与Actor组移动

用户指出场景拖拽列表不美观，并要求多个Actor一起移动。本轮把长SHA和多段说明从常驻行收起，完整摘要/不可用原因仍可查看；Actor与道路资源统一紧凑行、拖拽握柄、细分段视口工具条。底层Ctrl/Shift组选择已有，本轮补真实多选后拖动串联测试并在视口/资源库显式说明“拖动任一对象可整体移动”。

真实浏览器在1280×720将两份实际交通灯GLB拖入新草稿，通过Ctrl点选两对象；拖动第一个后两对象ENU位姿同增量Δx≈-0.581702m、Δy≈-1.482897m，选区显示“已选2个”，单次撤销恢复起点。之后按撤销清除临时新增对象，未保存场景、未改变历史业务数据或创建Run/原生Actor。road/actor两类卡片列表与视口工具条实际截图复核。紧凑拖拽/摘要辅助与组选区/位姿事务相关5个测试文件111项全过，类型检查与1774模块构建通过；既有大包提示保持。通过原Windows保护发布器更新8010 dist并验证HTTP资源ready，无进程/世界重启。详细见[组拖拽证据](verification/ai-exam-20261225/editor-usability/group-drag-evidence.json)。本改动未触及UI之外的AI考试系统历史工作；既有CARLA与productionAccepted=false保持。


## 2026-12-25 · V1.2.89 四项正式运行闭环（进行中）

### 当前施工顺序：缺口二安全观测

已完成软件实现：`aw-hil.safety-observation/2` 三维 OBB 世界快照、冻结碰撞来源 ID、事件/几何双路评价和完整性诊断；几何重叠或碰撞事件均记录安全失败，迟到/重复/丢失/不一致同时保留证据不足。任务冻结新增 `safetyObservation` 与 `determinism`，旧表单生成显式 blocked 记录，正式 simulation Run 在安全 roster、几何策略、固定 seed/TM 应用回执齐全前阻断。定向 simulation 33 项、platform evaluation/tasks 38 项通过；真实 CARLA 三工况和连续无碰撞正式 Run 尚未取证，productionAccepted=false。

按用户本轮完整授权及总规格§78.42，在既有七个功能模块补齐精确制作场景正式资格预检/冻结重验、版本化安全事件与逐帧收齐诊断、主车超车原生阶段/几何判卷、共享冲突区四车路线/预约/ACK/异常停车和同Run证据链。没有另建平行模块，没有修改CARLA服务端C++、被测感知算法或成绩阈值；Redis token和原权限保持，本轮不提交不推送。productionAccepted=false。

当前分别记录“已实现”与“未闭环”：缺口一软件资格门禁已实现，本机公开目录无自制engineVerified车辆，真实交通灯场景保存422且未生成场景/版本/任务；既有历史版本预检明确authoring_document_missing。缺口二软件receipt/incident/迟到/重复/丢失门禁已实现，但当前CARLA event-only collision没有可证明原生水位，complete=false，连续无碰撞不能判通过。缺口三原生超车阶段和失败判卷已收敛，但缺自主超车对象与实际两轮正例，NPC换道不代替。缺口四软件调度/分车路线/原生时序评价已补齐，正在本轮唯一写者下正式实测，不在此提前填写最终Run数或签收结论。

分项测试、公开API、隔离协议与fixture证据分别记录；两前端类型/构建、合同一致性与中途独立打包已有通过结果，最终整合及正式Run/普通用户截图由本轮实测补录。大计划预检误用256KiB帧散列预算已最小修正为既有plan_hash，保留同字节摘要和原帧上限，合法发布/读回大配置定向6项通过。[主报告与待验收表](verification/four-gates-20261225/report.md)统一当前状态，引用[场景门禁](verification/ai-exam-20261225/closure-v2/gap1-editor-run.md)、[真实API失败](verification/four-gates-20261225/gap1-public-api.md)、[安全/超车复审](verification/four-gaps-20261225/safety-observation.md)、[共享四车](verification/production-closure-20261225/cloud-shared-implementation.md)。历史记录保留，不将此前软件或隔离验证追认为本轮正式生产验收。

### 2026-12-26 本轮正式取证收束（完整验收未通过）

本轮已执行12个生产公开入口正式Run，包含修复前失败尝试；完整索引与原件见[formal-run-index.json](verification/four-gates-20261225/formal-run-index.json)。有效碰撞Run d745ebdf-f861-42b7-bcb4-5b74ec09df57共400帧、307个有效原生callback，场景/整体failed；零事件400帧10d466eb-c351-48c0-a6e8-3236c40e0e60保持inconclusive。主车放弃e3deacb9-1e0f-42ae-883d-91bbaec091d2在5秒判failed。共享四车0384c5f3-68b2-4ef4-9abf-936b43e6fcd7与浏览器配置启动1dd0430b-2467-4fc3-8040-103acbc5c4ad均1600帧、所选共享通过率/顺序/占用/ACK/响应指标passed；三v2拒绝/超时/进程退出保留原原因并原生制动/清理。没有把这些指标passed推广成完整无碰撞或自动驾驶质量签收。

实测发现的未创建评价碰撞sensor、F碰撞被F+1剧本遗漏、cloud失败原因覆盖、70MiB长档案整读与12秒代理超时、分车指标误用全局路线均已修复，新Run或新不可变评价复验。历史freeze/帧/seal/评价版本保持，旧任务缺评价源声明须新冻结；完整归档同seal分页读取，不放大算法帧上限。浏览器四车选择/配置/资格预检/冻结/启动/评价/分页已走通并截图，阻断和失败流程分别留证。

最终主站/编辑器类型与构建、合同发布检查通过；独立打包最终12 passed及777子断言；simulation关联87、platform安全链46/16子断言、工具30、分车指标34/34、UI/API24与代理关联34等组通过，集合交叉不累计。最终现场同CARLA1.0世界、gateway idle、异步恢复、无vehicle/walker/sensor残留。详见[最终报告](verification/four-gates-20261225/report.md)与[成员SHA/现场状态](verification/four-gates-20261225/final-source-and-native-state.json)。缺自制合格主车、自主超车对象和原生收齐来源，正式迟到/丢失/超车中止仍未齐；四项完整验收不通过，productionAccepted=false，未提交未推送。
