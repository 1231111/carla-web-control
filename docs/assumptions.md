# 假设与取舍 (docs/assumptions.md)

## V1.2.98 · 用户要求根 BAT 直接包含完整编排

总规格 §78.50 按用户最新明确要求取代 §78.49 的委派结构：完整启动编排直接写在根 `start_all.bat`，删除 `deploy/windows/start_all.py` 与 `restart_services.ps1`，不保留另一个总启动器或兼容转委派。参数、互斥、八服务先停后启、退出/端口释放、依赖准备次序、实际启动、就绪/失败、日志与浏览器均由 BAT 串行控制；BAT 可内联 PowerShell 执行单进程 Windows 操作，Python 可继续配置/凭据/依赖准备、一次业务请求和只读探测，不能由 helper 再做整套生命周期编排或启动应用/引擎。

这是用户直接授权的入口重构，不需重复确认。八端口、CARLA/Redis保护、PID/创建时间确认、竞争中新监听者保护、forced-unconfirmed、历史数据/凭据与持久占用门禁仍沿用原规则；`--check`、`--help`、`carla-only` 无应用停止。旧报告与原验收结论保留，不能移作新 BAT 验证。本轮最终源两轮现场普通启动及检查已通过，详见[报告](verification/bat-startup-20261228/report.md)；真实活跃Run清理、实际跨版本、工作站带车恢复和页面版本操作未作为本轮实机通过项，`productionAccepted=false`。

## V1.2.97 · 用户明确的本机服务强制重启策略

本段保留历史决策；其中 BAT/PowerShell/Python 的总入口委派结构由上文 V1.2.98 替换，服务停止范围和真实性门禁继续有效。

每次普通start_all先停止八个应用服务，即使其旧源码/配置或进程记录不同；这覆盖旧“仅复用或保留不匹配进程”的本机启动限制。CARLA/Redis及正式Run的原生/持久门禁不被取消。不可确认旧Run清理时可强制结束服务，但forced-unconfirmed不能写成原生停车、release或评价通过，残留世界/持久占用仍阻断新正式Run；没有引入自动销毁未知Actor或重写封存的恢复方案。启停生命周期由BAT/PowerShell承担，Python继续现应用环境/初始化和清理协议客户端。

## V1.2.96 · 编辑器原生引用与自制资产不能互相冒名

当前缺口一按§78.48实施，尚未验收。官方内容寻址引用carla-native-完整manifestSHA@1将以真实目录版本和精确digest绑定，现有custom ID始终按原登记GLB语义处理，不允许省digest后由官方builder补值洗成native。不能只看carla-map、blueprint存在或前端前缀授予资格。原editor发布snapshot的scenarioId/versionId/document hash必须一路保留，考试独立publish的新UUID不算原版本闭环。

原生引用无GLB时只作明确位姿标记，当前内置地图无几何预览也明确说明；不造官方相似模型/假道路。官方ego+未验证自制灯的完整文档应能保存发布，在正式任务预检/冻结按真实资格失败；旧缺ego保存422不算这个负例。标线原生未接入继续阻断，不制作新标线资产凑证据。普通operator SSO已实际进入编辑器，成功片段清理/路由时序补测属于既有身份流程修复，不改账号或会话权限。productionAccepted=false。

本轮实际完整自制灯负例已保存发布并由页面/补充HTTP拒绝冻结，最先命中quality_review_missing；没有人工审核其质量或修改engine资格以凑后续门禁。原官方双车v2的两次真实Run均0正式帧准备失败，不能以预检/启动200替代正式运行。两相RELEASE回读补齐后实测NPC无制动仍由请求2变为物理步后1.71007144645；不能放宽0.05容差、补偿速度、更改v2或算法。旧失败帧未测控制/速度的限制保留，当前继续核CARLA速度初始化语义，缺口一未通过，不进三/四。

追加第三轮178474…原生空挡确已回读manual=true/gear0，但速度与第二轮逐数值相同，候选实机失败/0正式帧；未测根因不能称发动机制动。现有一次性速度设置没有满足原门禁，停止继续策略试跑。源码/回归348项+74子测试通过并不改变该失败；原生F+1自动挡交接仅软件验、实机未到达。若新增真实准备段，必须先批准并升版冻结合同，明确原编辑生成/登记位姿、接地锚点、恢复和正式首帧实际位姿，不能默默接受漂移；原速度/位姿/安全门禁保持。不批准时继续阻断，不把阻断算正向业务通过。

## V1.2.95 · 普通operator、可播放回放与当前门禁

用户“继续完成业务流程”授权所需独立operator身份，原admin不改。补充随机凭据单独DPAPI/ACL，仅摘要进入启动策略，显式部署配置优先。普通平台角色operator已实际UI登录和owner档案核验，不能以admin的runRole=operator替代；旧管理员截图仍不计验收。进程环境未加装psutil核验，DPAPI跨用户/跨机未验，限制继续保留。

官方SceneDocument本地文件导入属于已编辑官方蓝图文档的真实页面入口，不代表自制GLB/内容包生效；后端重新核原生来源，不依赖前端engineVerified宣称。文件取消、地图不符、过期及未配四车被测清单均阻断，不fallback。JSON按既有规范对象语义发布，不宣称保留空白/重复键等文件字节语义。

原JSON索引不计可播放回放。现有simulation组件只读同Run/seal真实位姿、原生8角OBB投影、事件及final=false检查点；二维非录像/三维地图，仅冻结参与者几何覆盖，不为otherActorId=0虚构地图建筑。分页等待不跳帧，不插值，最多32帧缓存；服务端验证原件SHA，浏览器核引用/顺序，不用JS序列化冒充Python canonical摘要。

三轮正式Run、296帧原件/页面评价、63PNG和17DOM、完整连续播放及暂停/切Run均独立验收通过，缺口二已收口，允许继续缺口一；[当前报告](verification/business-closure-20261228/business-closure-report.md)。新drop scene实际blocked、整体inconclusive；late原事件帧provisional-complete/no-collision-observed/final=false，交付后failed/insufficient，不把暂定状态写成先前最终passed。真实台架/强杀活跃网关自动恢复/自制内容包仍未验，productionAccepted=false，未提交推送。

## V1.2.93 · 持久执行许可与恢复边界

本次用户要求优化平台代码，先修正式Run生命周期公共风险，不开展后续业务缺口。原内部freeze幂等不等于再次执行许可：新claim携完整原冻结配置，在archive OS锁内不可覆盖发布Run/execution/world/配置SHA；仅首次acceptedtrue可写世界。旧已封存只读，旧未封存无新元数据即使0帧也保守待核。没有心跳、固定延迟或进程消失就推断可抢占的规则。

不可变claim同时是Run/world的存储权威，release绑定原claim/冻结/seal摘要，独立核对真实清理和六项设置原始读回。原生未知或ACK未知不重发；写帧只读区分实际提交和已确认帧。公共legacy/reset/queued门禁对新鲜世界查询占用，紧急制动不持远端RPC锁；唯一simulation写进程仍是部署约束，archive跨进程锁不外推为多gateway所有手动控制的原子仲裁。明确legacy-only未配置考试归档的部署保持旧边界，切换配置不能被描述为已完成未确认运行对账。

真实完成态重启和重复启动已验证；强杀活跃仿真进程后的原生清理/自动恢复仍未正式取证，代码不自动销毁未知对象或重放历史控制。[本轮报告](verification/run-lifecycle-20261227/report.md)与[证据索引](verification/run-lifecycle-20261227/evidence-index.json)分别列软件/真实证据。旧未封存盘点为0，仅新增本轮正式任务和准入/释放原件，不改旧档或账户。productionAccepted=false，普通用户验收仍待授权，不提交推送。

## V1.2.92 · 正式事件负例与平台身份纠正（2026-12-27）

本轮[最后三项报告](verification/four-gaps-20261225/gap2-final-closure-report.md)取代下方关于两条正式分支待证的中间状态。新独立108帧Run在start前冻结完整horizon/seed/来源，不截旧档；原生静态建筑接触产生唯一collision:ego事件、otherActorId=0，全部冻结ego/lead OBB对连续完整且分离。几何只覆盖冻结参与者，不据此声称原生建筑未接触。drop保留raw诊断但无已交付正证据，终判不足；late实际交付帧首次改为失败，前面的no-collision-observed是运行中暂定而非最终passed。原始payload/几何/阈值/算法不改。

既有admin受保护文件声明的是运行权限operator；真实平台会话角色取自用户表，仍为admin，页面也显示管理员。此前将其称为普通用户验收身份不成立。本机Playwright真实页面已可用且七Run评价逐字段一致，但38份截图仅为管理员读取，不计普通用户通过。只有admin已配置登录凭据，缺真正普通平台身份；新增operator账户/独立随机凭据已提请用户确认，确认前不变更原有角色、密码或登录授权。用户最新允许“启动或查看”正式Run，不能将旧八组创建启动清单扩大为本次强制条件。

逐帧检查点是评价专用派生记录，不是观测来源或合成心跳；必到分母仍来自冻结几何/灯/触发列表，碰撞事件源不加入分母。尚未交付的终态事件标pending，仅诊断并阻止通过；旧七档复评内容保持原样。两条正式分支已独立核验，普通用户页面证据未齐，gap2Accepted/productionAccepted=false；不进入缺口一，不提交推送。

## V1.2.91 · 双路安全与正式事件注入的当前证据边界（2026-12-27）

依据根总规格 §78.43–78.44 与用户最新要求，当前只验收缺口二。下方event-only/drain历史说明描述旧单路条件；现在冻结清单区分每帧必到几何/灯态/触发来源和事件来源，碰撞传感器不进每帧分母，仍保留真实绑定及独立事件诊断。连续完整几何无重叠、无已观察事件且无通道异常才可判零；不伪造CARLA回调水位或心跳，不从已收数量反推期望。

用户已明确“碰撞失败，同时记录完整性不足”。任一路真实正证据优先保留失败；窗口内迟到接收原始事件，超限依据冻结的fail-and-insufficient；丢失与冲突副本只作原件诊断，不晋升为已交付真实事件；相同重复去重不改判。策略、注入配置、OBB来源/膨胀/阈值和seed均任务冻结，历史原件不补写，几何与算法不因注入改变。

七个新策略正式Run及复核见[当前报告](verification/four-gaps-20261225/gap2-formal-injection-report.md)。当前drop仍有同帧另一真实事件及其他几何接触，故failed+不足；不能将它计为“整段无其他正接触证据→inconclusive”的正式验收。当前late场景已有几何正证据，不能编造先passed后翻转；这两条独立正式分支尚待补证，软件通过不替代。

CUA及本地Chrome Computer Use均被工具URL允许性校验强制停止，未绕过限制。普通用户页面创建/启动、截图、页面/归档判定一致性仍未验证，需按[本机手动验收](verification/four-gaps-20261225/gap2-browser-acceptance.md)采集真实证据，不能从API数据制作页面截图。工具受限不等于页面产品失败或通过。

`gap2Accepted=false`、`productionAccepted=false`，不进入缺口一，不提交不推送；真实台架、建模内容包、算法成绩和其他排除项继续不扩展。

> 依据：`docs/PRODUCT_SPEC.md`（用户上传的《自动驾驶人工智能在环测试平台：Vibe Coding 产品开发规格书》v1.0）。本文件记录本次交付（Phases 0–3 + Demo 闭环）中所有与规格书的偏差与假设；凡未列出的，均按规格书执行。

## V1.2.84 · 六类 AI 考试授权与证据边界（2026-12-25）

最终补充：本轮不是只读招标审计，而是用户附件明确授权的实现/测试/正式Run。真实正式Run、参考候选质量和生产验收分别记录；当前本机官方CARLA1.0 NullRHI，没有真实域控制器/台架。碰撞callback缺排空水位、云控缺共享区域多车先后进入、主车未超车和参考感知质量不达标均不默认满足。原生灯hold显式冻结/写入/恢复timing，不声称恢复SDK不可设置的elapsed phase；未动其它灯state或freeze。源码与最终独立ZIP验证见[总报告](verification/ai-exam-20261225/implementation-report.md)。

本轮直接依据用户完整 [实施附件](technical-design/ai-exam/平台基础能力详细设计-重构实施版-2026-12-25.md) 与根总规格 §78.37，不是旧规格关键词推导的新需求。允许在现有各功能模块补齐并新增 hil_gateway，阶段自验后继续；不回迁根 services、不重写技术基线、不提交推送、不改原业务历史数据。官方资产优先的独立官方场景合同不绕过自制资产原 v1/v2 的 GLB/Cook/原生审核门禁，也不把官方蓝图声称上传模型已进引擎。

考试阈值来自任务明确冻结的 `aw-hil.exam-criteria/1`，评价不发明默认验收值。感知按冻结类别/世界ENU ROI/距离门限匹配原生车辆与行人真值，域外单列，不声称全世界或光学可见覆盖；没有静态障碍物完整真值时不宣称全部类别已测。缺目标分母、连续轨迹未来真值、恢复窗口、原生自车尺寸或实际 ACK 时对应指标 unavailable。

单段规划等对象可依赖真正执行的同帧上游对象，任务用 `testedAlgorithmIds` 冻结受测对象子集（默认全部）；objects 内其余阶段明确为 support，不能用 ground-truth objects 冒充上游感知。所有 support 的版本、输出、同帧/时限与归档仍严格核验，拒绝支持输出时下游不能整体通过。评价仅对受测类型应用量化阈值，并单列 supportStages（tested=false）；执行过支持阶段不算该类型已独立测试验收。

CARLA event-only 碰撞监听器没有原生逐帧 callback-drain watermark，健康监听器不能证明零碰撞；正事件仅构成已观测下界，下界已超阈值可判失败，否则不能作为完整总数通过。红灯零需同 Run 连续停止线/灯态观测。云控软件约束应用 ACK 与运行时报告的原生 F+1 回读 ACK 分开，归档进一步核对车端实际控制；ACK 文本不能自证原生冲突/通行顺序。

控制器运行中替换须连续影子比较、冻结摘要、下一帧令牌、prepared 同帧输出、不可变事件与实际 candidate 应用/回读。新版本只影响事件生效后的对应车辆帧，不修改初始 frozen.json；影子输出不计为已执行控制。没有真实域控/电源/台架时 HIL 状态 blocked，仅软件/模拟合同验证不作 HIL 验收。

本机 CARLA NullRHI 的物理/LiDAR/GNSS原生测试不代表相机渲染可用。已进行的失败 Run 保留原失败与清理回执，不能以尝试次数、夹具或软件协议绿色替代六类正式 Run/全栈/端到端/云控/最终用户验收。当前全部能力保持 `productionAccepted=false`；验证状态见 [本轮进度](progress.md) 与 `verification/ai-exam-20261225/` 各范围报告。

## 架构取舍
- **A1 — 单 Vue 应用而非完整 monorepo。** 规格 §4.2 推荐 `apps/web-admin/ + apps/sim-workstation/ + services/* + packages/*` monorepo，并允许“若工具不擅长 monorepo，先单 Vue 应用，独立工作站入口和模块边界必须保留”。本次交付：一个 Vue 3 + TypeScript + Vite 应用（`apps/sim-workstation/`，路由 `/sim-workstation`，独立全屏窗口、无管理端侧栏）+ 一个 FastAPI 后端（`services/platform-api/`）。管理端（Screen A）不在本次范围；工作站与后端通过 REST + WebSocket 对接，模块边界保留：`SimulatorAdapter`（DemoAdapter / CARLAAdapter）与场景/任务 API 均在后端内部分离。
- **A2 — 无 Postgres / Redis / MinIO。** 规格 §4.1 建议的数据库、缓存与对象存储在 Phases 0–3 的最小可运行闭环中暂用内存存储（场景、任务、Run 状态均在后端进程内）。数据持久化、迁移、备份恢复属于 Phase 10–11，不在本次范围；`docs/requirements-matrix.md` 中相应标注为“未实现”。
- **A3 — 无 ROS / ROS 2、WebRTC。** 算法接入（Phase 6）与真实视频流不在本次范围。Demo 闭环使用 REST + WebSocket 控制与轻量状态；点云为 Demo provider 生成的合成点云，明确标注 DEMO。
- **A4 — 无登录 / RBAC。** 权限与审计属于 Phase 10，本次为单用户本地演示，后端不设鉴权；生产部署前必须补齐（见 requirements-matrix）。

## 仿真取舍
- **A5 — DemoAdapter 为唯一可运行引擎。** CARLAAdapter 为诚实存根：`get_capabilities` 全部返回不可用，`connect` 明确报告“CARLA 未连接”。任何界面、文档均不得宣称 CARLA 画面或真实仿真。真实 CARLA 接入为 Phase 5。
- **A6 — 自车为程序化精细模型，非 GLB。** 仓库内无可用的真实整车 GLB 资产；自车与 NPC（轿车/SUV/厢式/公交）均为代码生成的程序化模型（曲面车身、玻璃座舱、可转向/滚动的车轮、车灯/刹车灯）。文档与界面均不宣称 GLB。
- **A7 — 动力学为简化模型。** 自车/NPC 使用航向跟随 + 速度控制 + 摩擦相关的制动距离模型（最大减速度 = μ·9.81·0.8），不是 14 自由度 Pacejka 模型；车辆动力学高保真求解器（规格书外技术方案中的内容）不在本次范围。
- **A8 — 场景为固定城市路口。** 地图固定为 `Town03`（城市路口，44 秒左转循环）；高速/乡村/停车场、OpenDRIVE/OpenSCENARIO 导入按引擎能力标注为未实现。
- **A9 — 固定步长 0.05 s（20 Hz），仿真时间不由消息到达顺序推断。** 后端以 asyncio 任务按固定步长推进；前端以帧率实测 FPS 显示，不以 UI 帧率声称满足 60 fps。

## 碰撞与跟驰（针对早期原型的已知缺陷）
- **A10 — NPC 出生间距 = 车长 + ≥3 m/车道内排序；同车道跟驰制动、不超车穿行；红绿灯真实停车；路口按相位/到达时间让行；TTC 由真实最近 NPC 距离与相对速度计算。** 上述规则在后端 `DemoAdapter` 中实现，并在 `docs/progress.md` 的验证记录中以实测碰撞数 = 0 佐证。前端不做碰撞判定，只做渲染。

## 运行环境
- **A11 — 本地开发端口：** 后端 8000，前端开发服务器 5173（Vite 代理 `/api`、`/ws` 到 8000），前端预览 4173。Docker Compose（`deploy/docker-compose.yml`）+ 两份 Dockerfile 已提供（2026-11-28）；`vite preview` 也加了代理（目标由 `VITE_BACKEND_URL` 控制，compose 里为 `http://platform-api:8000`），否则容器里的工作站收不到 API。`docker compose up` 本机未验证——本机无 Docker（见 progress.md）。
- **A12 — 依赖版本：** 后端 `fastapi==0.165.0`、`uvicorn[standard]`、`websockets`；前端 `vue@3`、`three` 等见 `apps/sim-workstation/package.json`。均以 npm/pip 实际安装结果为准。

## Phase 4 精度升级（2026-11-30 新增）
- **A13 — 自车动力学为 3 自由度自行车模型（我方提议，非需求书原文）。** 需求书 §2.4 只定性要求“精准模拟车辆加速、制动、转向、侧滑”，未给模型阶数或数值。Phase 4 实现：纵向/侧向/横摆 3 自由度，线性轮胎侧偏刚度（前后轴各 80000 N/rad）+ 纵向载荷转移近似，50 ms 主步长内 1 ms 子步；参数（质量 1500 kg、轴距 2.8 m、前后轴距 1.2/1.6 m、轮胎刚度、动力/制动、阻力）可在 `BicycleParams` 中配置。默认仍为旧运动学模型（`dynamicsModel=kinematic`），`dynamicsModel=bicycle` 才启用；NPC 仍用简化模型。**14 自由度 Pacejka 模型不在本次范围**，仍为后续工作。
- **A14 — 精度阈值全部为我方提议（非需求书原文）。** 需求书中带数值的精度要求只有：摩擦系数 0.1–0.9（§2.4 原文）、传感器参数可配置与故障仿真（§2.4 定性）、至少 4 辆网联车 + BSM 字段可精确控制（§2.4 定性数值——“至少 4 辆”为原文）、单场景 ≥60fps（§2.9.1 为硬件要求，代码侧只提供步耗时统计以便验证）、闭环延迟/传输速率实时监控（§2.6 定性）。以下阈值均为我方提议，用于 `test_precision.py` 与 `/api/v1/precision/report` 的判定，**不得引用为需求书要求**：
  - 稳态横摆增益：仿真值与解析值偏差 ≤5%（10 m/s、转向角 0.05 rad 工况）。
  - 制动距离：与 v²/(2·μ·g·0.8) 理论值偏差 ≤10%（μ=0.8 与 μ=0.3 均测）。
  - 传感器误差（默认噪声下，20 次扫描平均 RMSE）：LiDAR 测距 ≤0.15 m（σ=0.05）、雷达测距 ≤0.30 m（σ=0.10）、雷达径向速度 ≤0.60 m/s（σ=0.20）、摄像头方位角 ≤1.0°（σ=0.3°）。
  - 确定性：同一种子 + 同一配置，200 帧逐帧状态哈希完全一致。
  - 步耗时（代码侧代理指标，非渲染帧率）：平均单步耗时 <5 ms，即 impliedMaxFps >60；实测 0.28–0.70 ms。§2.9.1 的 60fps 是硬件要求，浏览器渲染帧率与目标硬件实测仍未做。
  - 侧滑角：仅要求可输出且有限值，不设阈值；实测方形小环线急弯处最大 |侧滑角| 18.5°（低速急转弯工况的模型输出，非合格判定）。
- **A15 — BSM 只做生成与记录（我方范围界定）。** 需求书 §2.4 要求“至少 4 辆网联车、BSM 字段可精确控制、可捕获云控下发的调度指令”。Phase 4 只实现前半部分：每步为 ego + 前 4 辆 NPC（共 5 个 VUT）生成 BSM 记录（simTime/frameId 取自仿真时钟，位置/速度/航向取自真实仿真状态），支持 JSON/CSV 导出，记录上限 50000 条（超限丢弃最旧）。**真实云控对接、伪造 BSM 注入、调度指令捕获均未实现**，仍为后续工作。
- **A16 — 传感器模型为 2D 简化模型（我方取舍）。** LiDAR 为 2D 射线对包围盒投射（遮挡自然成立）、雷达为距离/径向速度/方位角 + 高斯噪声、摄像头为检测列表（距离/方位角 + 角度误差）；不做 3D 点云逐点仿真、不做图像渲染、不做超声波雷达。噪声用种子随机数发生器，同一配置下扫描可复现。

## Phase 5 真实 CARLA 接入（2026-11-30 新增）
- **A5（更新）— DemoAdapter 不再是唯一引擎。** CARLAAdapter 已实现为真实
  适配器（`app/carla_adapter.py`），Demo 仍保留用于无 GPU 机器。A5 原文
  “CARLAAdapter 为诚实存根”已作废。
- **A17 — 默认 CARLA 1.0（UE 5.8），Windows 工作站也支持显式选择 0.9。** 2026-12-09 用户批准并行安装，在工作站选择引擎版本。默认服务端 `carlasim/carla:1.0` 与
  客户端配套。`carla` 在 PyPI 上只到 0.9.16（UE4 客户端，连不上 1.0），
  因此客户端不在 `requirements.txt` 里，由启动器从包内 `PythonAPI/carla/dist`
  的 wheel 安装，版本跟随服务器。1.0 的引擎可执行文件为 `CarlaUnreal.exe`，0.9.16 为 `CarlaUE4.exe`。
- **A18 — 摄像头开发期用 JPEG 轮询（~8 Hz），生产用 WebRTC。** 轮询延迟
  约 150–300 ms，仅用于开发验证；生产级工作站应走 WebRTC（架构文档
  `docs/architecture-carla.md` §4）。LiDAR 点云开发期用 HTTP 轮询 2 Hz。
- **A19 — CARLA 模式下摩擦系数不生效。** CARLA 没有全局路面摩擦接口，
  `set_environment` 只改天气；需求书 §2.4 的 μ 0.1–0.9 仅在 Demo 模式下
  生效，快照 environment 里仍显示 0.8 作展示，不得声称为 CARLA 路面参数。
- **A20 — Project Chrono 一期不融合。** Chrono::Vehicle 只在 CARLA 原生
  动力学不满足精度要求时才接入（二期，适配层设计见
  `docs/architecture-carla.md` §8）；不要一开始就做双引擎深度融合。

## P00 总规格切换（2026-12-01 新增）
- **A21 — 总规格书 V1.0 为最高规格。** 2026-12-01 用户上传的《自动驾驶 AI 在环测试平台 Vibe Coding 开发总规格书》V1.0 已置于项目根目录 `PRODUCT_SPEC.md`，自即日起为最高规格；旧版 `docs/PRODUCT_SPEC.md` v1.0（依据 1.md）已被取代，仅作参考，不得作为新需求依据。总规格头部注明“尚未逐条核对原始招标文件”，招标条款覆盖性需在原文件可访问后建立追踪矩阵。
- **A22 — 后端栈已决策：保留 Python/FastAPI（2026-12-01 用户决定）。** 总规格 §3 建议 Java/Spring Boot 业务服务 + MySQL + Redis + MinIO；用户决定保留现有 Python/FastAPI 后端（`services/platform-api/`），不迁移。**数据层已决策（2026-12-01 用户决定，P16 开工前）：继续文件 JSON**——场景（P12）与回放（P15）的文件 JSON 存储保持不变，P16/P18 的新实体沿用同一模式（存储抽象 + JsonFile 实现、原子写、环境变量覆盖数据目录），不装数据库服务器、不引新依赖；MySQL/PostgreSQL/Redis/MinIO 暂缓，待多用户/并发需求出现时再评估，届时凭存储抽象替换后端。
- **A23 — 旧阶段与新阶段编号已对应（映射表见 `docs/stage-mapping.md`，2026-12-01 建立，待用户确认）。** 旧工作按 Phase 0–5 记录，新规格按 P00–P21 分阶段；映射结果：P00 已完成；11 个阶段部分完成（P03、P04、P08、P09、P10、P11、P13、P14、P17、P18、P19，其中 P19 代码完成、验证待做）；9 个阶段未开始（P01、P02、P05、P06、P07、P12、P15、P16、P21）；P20 有条件延期（仅在 CARLA 原生动力学不满足时接入）。映射表确认后即为 P01 及以后的基线。
- **A24 — 虚拟仿真独立成模块（用户决定，2026-12-01）。** 虚拟仿真功能单独放一个模块 `src/modules/simulation/`（Three.js 视口、仿真运行时、仿真 stores/services/models），与工作站外壳 `src/modules/workstation/`（顶栏/工具栏/对象树/属性/底部面板/布局）和管理模块分离。此划分细化了总规格 §3 的建议目录（总规格把视口/场景/运行时放在 `modules/workstation/` 内；用户决定仿真独立成模块，与工作站外壳平级）。模块拆分在 P03/P04 落地；P01 设计系统不受影响（`src/shared/`）。

## P01 设计系统（2026-12-01 新增）
- **A25 — P01 依赖版本锁定（受 Vue 3.4 / Vite 5 约束）。** pinia 固定 2.1.7（pinia ≥2.2 要求 Vue ^3.5.11，本项目 Vue 3.4.31）；vitest 3.2.7（vitest 5 要求 Vite ^6.4，本项目 Vite 5.3.4）；element-plus 2.14.9、@vue/test-utils 2.6.0、jsdom 31.0.1。ECharts/Axios/Playwright 未装（P01 不需要）。升级 Vue/Vite 前不得擅自升 pinia/vitest。
- **A26 — P01 验证方式为 Vitest 挂载验证，未建展示页。** 任务单允许“Vitest 挂载验证为主”或“独立开发路由展示页”二选一；本阶段选前者，未新增展示路由、未加正式导航。组件库目前只被测试导入，尚未被任何页面引用，故构建产物 dist 中不含组件代码与样式（tree-shaken），待 P03 页面引用后自然进入产物；这不是缺陷。
- **A27 — 无 `@` 路径别名。** vite.config.ts 未动，组件间用相对路径导入；如后续要加别名需在 P02/P03 统一处理。
- **A28 — Element Plus 深色 light/dark 衍生色为编写时离线算好的静态值。** tokens.css 中 `--el-color-*-light-3/5/7/8/9` 与 `dark-2` 由 Node 脚本按 Element Plus 混白/混黑公式算出并写死（例如 primary light-9 #ebf3fe、dark-2 #2f68c5），非运行时计算；改主色时须同步重算。

## P02 管理平台框架（2026-12-01 新增）
- **A29 — 状态区以后端 /api/v1/engine/status 为准（P02 取舍）。** /health 未经 Vite 代理（vite.config.ts 只代理 /api 与 /ws），前端 fetch('/health') 会命中预览服务器 404；且 api.ts 无 /health 封装、P02 禁止改动 api.ts。故状态区用现有 api.ts 的 getEngineStatus（GET /api/v1/engine/status），每 10 s 轮询；在线显示引擎/适配器/状态，离线明确显示不可达。/health 仍为后端与运维的健康检查端点，不变。
- **A30 — P02 模块目录与占位范围。** 管理平台只含总规格 §8 的 8 个模块（projects、scenarios、resource-library、algorithms、tasks、resources、system、reports）+ 管理首页；evaluation（测评）与 data-center（数据中心）目录在 P17/P18 落地，不在 P02 建。8 个模块页与管理首页均为占位，只搭结构、无业务数据，标注“未接入 / 待某阶段实现”。侧栏图标为占位字符串，未引入图标库（@element-plus/icons-vue 不在已装依赖内，P02 不新增基线外依赖）。

## P03 工作站布局（2026-12-01 新增）
- **A31 — api.ts 加了场景方法（P03 允许修改文件之外的补充，需记录）。** 任务单“允许修改文件”未列 `src/api.ts`，但保存流程要走 /scenarios API，唯一合理落点是现有 API 客户端。只新增了 `ScenarioSummary` / `ScenarioCreateInput` / `ScenarioUpdateInput` / `ScenarioValidation` 类型 + `listScenarios` / `createScenario` / `updateScenario` / `validateScenario` 四个方法（走现有 `request<T>`），未改动任何已有方法与已有调用。后端契约已核对 `services/platform-api/app/main.py`：POST /api/v1/scenarios 接受 `{name, category, tags, engine, map: {mapId}, environment: {weather, roadFriction}}`（内存存储），PUT /api/v1/scenarios/{id} 更新，POST /{id}/validate 存在。
- **A32 — AwSplitPanel 与 WsDivider 的取舍。** 设计系统的 `AwSplitPanel` 是横向双栏 + 带内边距（`--aw-space-md` 12px）的面板容器；工作站三区（树 | 视口区 | 属性）+ 视口区内双视口嵌套三层 `AwSplitPanel` 会在全幅视口周围叠加内边距，视口不再最大。P03 在工作站模块内用本地 `WsDivider`（与 `AwSplitPanel` 相同的交互模型：指针拖动、←/→ 键盘微调、role=separator + aria），底部纵向拖动在 BottomPanel 内本地实现（高度按 px 调整）。`AwSplitPanel` 仍是其他两栏内容分割的首选；本决定不改动设计系统。
- **A33 — 对象树 1 Hz 重建。** 树每秒从实时 RunState 重建一次（速度标签 1 Hz 更新），不直接跟随 10 Hz 状态推送，避免 ElTree 在每次数据替换时重置展开状态；选择/显隐/锁定变化立即重建。选中节点用“（已选）”标签后缀标示（AwTree 不暴露当前选中键）。
- **A34 — LiDAR 显隐只作用于标记。** NPC 显隐在驾驶视口隐藏整车模型；在 LiDAR 视口只隐藏该车的 BEV 标记——Demo 点云里的车辆点簇无法按车分离隐藏（点云是整场景采样），已在属性面板注明；CARLA 真实点云同理（点云无逐车归属）。
- **A35 — 时间轴无回放拖动，曲线/日志有限缓存。** 底部时间轴显示当前运行进度 + 最近 120 s 事件标记；回放拖动是 P15 的事，面板内已注明。实时曲线为本地环形缓存（300 点 ≈ 30 s @10 Hz），运行日志上限 200 条（仿真 store），不无限积累。
- **A36 — P03 测试发现并修复的两个真实缺陷。** (1) 工具栏/属性面板误把 `toast` 当函数调用（`toast({...})`）——P01 的 toast 是对象 `{success, info, warning, error, show}`，不是函数；调用会抛 `toast is not a function`，保存成功 / 环境下发失败时必现。已改为 `toast.show({...})`（7 处：工具栏 2 处、属性面板 5 处）。(2) `WsDivider` 模板首行是 HTML 注释，Vue 把组件编译成 Fragment，根节点变成注释节点，`wrapper.trigger` 与键盘事件收不到；已把注释移到 `<script setup>` 的 JS 注释，模板根节点为唯一 div。
- **A37 — §16 P03 提示词“Viewport 占位、不接真实引擎”不适用于本项目。** 该句是按从零搭建写的；本项目工作站已有真实双视口（驾驶 + LiDAR，GLB 车辆）与 Demo 引擎。P03 按总规格 §5 重建布局并保留、迁移现有真实功能，**不把真实视口降级为占位、不接断引擎**。此取舍由任务单明确，非自行决定。
- **A38 — §16 P04 提示词“不接真实引擎”不适用于本项目（与 A37 同理）。** 该句是按从零搭建写的；本项目视口已有真实 Demo 引擎数据。P04 在现有真实视口上补齐 §5 的视口基础设施（Raycaster/Gizmo/FPS/Dispose/实体映射），不新增引擎接入、不伪造传感器数据、不把真实视口降级为占位。
- **A39 — Gizmo 的取舍：选中实体处的三轴指示（非角落朝向指示）。** 总规格 §5 只写“Gizmo”，任务单写“视口角落（选中对象时出现）”。P04 实现为选中实体位置的三轴箭头（X 红/Y 绿/Z 蓝 + 中心球），与 P03 的选中环同一位置/缩放，选中时出现、取消选中隐藏；移动/旋转拖拽编辑是 P07 的事。未另做角落朝向小部件。
- **A40 — Raycaster 选取范围：仅自车与 NPC（驾驶视口）及自车与 NPC 标记（LiDAR 视口）。** 道路/建筑/树木/交通灯/点云本身不可选——求交只对 pickRoots（自车组 + NPC 组/标记）做，命中后沿父链找最近的 userData.entityId；未命中取消选中。交通灯在对象树里可选看属性，但三维实体不参与选取（entityIdOfNode 对交通灯返回 null，与 P03 一致）。
- **A41 — Dispose 的 GLB 共享规则。** GLB 克隆与缓存源共享几何体/材质：克隆组打 userData.sharedGlb，disposeObject3D 跳过其子树；缓存源在视口 dispose 最后逐项释放。过程模型（兜底自车、过程 NPC、城市、标记、辅助线）各有独占资源，可逐项释放。NPC 重建/消失时即释放旧组（GLB 克隆跳过子树）；自车 GLB 加载成功后释放过程兜底组。
- **A42 — FPS 定义：滑动窗口（最近 120 帧）均值与最低（最慢单帧换算），实测值。** 仿真 store 的 rAF 循环采样；低于 30 FPS 只记 warn 日志（10 s 节流一次）并在顶栏显示“偏低”，不自动降质（用户已明确反对降清晰度）。无渲染循环时（WebGL 失败）FPS 为 0，不显示偏低。
- **A43 — Resize 防抖在 Vue 包装层（100ms），视口类 refreshSize() 保持同步。** 面板拖动时 ResizeObserver 回调防抖后调 refreshSize()；视口类内部 resize() 仍同步更新相机宽高比与渲染尺寸，便于测试与直接调用。容器尺寸为 0（面板折叠）时跳过更新，不写退化宽高比。
- **A44 — PiP 点击不参与选取。** 驾驶视口右下角 Camera PiP 区域内的点击完全忽略（不改变选中）；其余区域单击命中实体则选中、未命中取消选中；拖动（>6px）是视角操作，不选取。

## P05 Scene 模型（2026-12-01 新增）
- **A45 — 快照 schemaVersion 为 "1.0"。** SceneSnapshot.schemaVersion 固定 "1.0"；字段增删改不兼容时才升版，升版是兼容性决策，不得由任何端点静默做。旧版本快照的读取/迁移策略待需要时再定（目前只有 1.0）。
- **A46 — 版本语义：PUT 改工作草稿，POST /versions 发布不可变记录。** 场景的 int `version` 保留（P03 保存流程与 ScenarioSummary 用）；版本记录的 string `version` 为 "v<n>"（总规格 §11 要求字符串），与 int 版本对应。已发布版本记录永不原地篡改；PUT 只改工作草稿快照。发布前先校验快照，无效不许发布。
- **A47 — 坐标系约定：ENU（x 东、y 北、偏航从 +X 逆时针为正，单位米/度）。** 与 CARLA→平台映射（x=cx, y=-cy, yaw=-cyaw）一致；快照 coordinateSystem.type 固定 "ENU"。
- **A48 — 校验数值中我方提议的部分（非规格书原文）。** 规格书只给摩擦 0.1–0.9（§2.4 原文）；以下为我方提议，不得引用为规格书要求：速度 ≤60 m/s、传感器频率 ≤200 Hz、传感器量程 ≤500 m、动力学质量 ≤10000 kg、轴距 0.5–10 m、行为枚举 {cruise, follow, stop, parked, crossing, idle, yield}、参与者类型 {vehicle, pedestrian, cyclist}。前后端校验措辞可略有不同（后端 Pydantic 英文信息，前端中文简述），字段路径格式一致，以字段路径为准。
- **A49 — P05 不接保存流程与 Run 绑定。** captureSnapshot/freezeSnapshot 只提供函数，未接入 P03 的 saveScene（P12 接）与 Run 创建（P13 接）；后端 create/update 接受可选 snapshot（无则建默认快照），不强制调用方传快照。后端 Scenario 的 projectId/code/status 字段（§11 有）暂未存，P16 管理业务补。

## P06 对象树（2026-12-01 新增）
- **A50 — 重命名只写前端草稿覆盖层，不写 SceneSnapshot 实体。** 后端 `VehicleEntity`/`ParticipantEntity`/`SensorEntity`/`ObstacleEntity` 均无 `name` 字段（只有 `RouteEntity`/`MapRef` 有），前端同理；重命名以 `Map<树节点 id, 显示名>` 存于工作站 store 的草稿覆盖层，树重建时叠加（速度/状态后缀保留）。持久化由 P12 决定（后端加 `name` 字段，或随场景一起序列化覆盖层）。重命名校验：非空、≤50 字符、同级不重名；失败提示并恢复原名。
- **A51 — 拖拽规则（P06 门禁“允许的拖拽”）。** 传感器只能 inner 落到自车/NPC 上（换挂）；NPC/路线/障碍物/行人/自行车只能 before/after 同类内排序，NPC inner 落到“交通车辆”分类上追加到末尾；分类/地图/自车/交通灯/事件不可拖；锁定节点不可拖；非法拖拽拒绝并提示。拖拽后更新快照草稿并标脏。
- **A52 — AwTree 的能力边界（P01 组件，src/shared/* 不可改）。** (1) AwTree 无节点内容插槽，内联编辑不可行——重命名用 AwDialog 弹窗代替（总规格“内联编辑”在此受限，见 P06 报告）。(2) 无单节点展开 API——右键菜单的“展开全部/折叠全部”通过改 `:key` 强制重挂 AwTree 实现（`default-expand-all` 只在挂载时生效）。(3) 视口多选高亮只跟随主选：P04 的 `setSelectedEntity` 只接受单个实体，P06 的多选以树内为主。(4) 多选汇总与批量显隐/锁定/删除放在树面板底部栏——`PropertiesPanel.vue` 不在 P06 允许修改文件内，P08/P09 可把它移到属性面板。(5) 拖拽与右键菜单：AwTree 只透传 `node-click`/`check-change`，`draggable`/`allow-drag`/`allow-drop`/`node-drop`/`node-contextmenu` 靠 Vue 透传属性（fallthrough）递给根组件 ElTree，面板内已注释；若 P01 之后改 AwTree 的根组件，此处须同步检查。
- **A53 — 删除是草稿操作；关联对象在保存层展开。** 删除只改前端工作草稿覆盖层（`draftDeletedIds`，按树节点 id），运行中的仿真不受影响，保存落盘是 P12。可删：NPC/行人/自行车/传感器/障碍物/路线；不可删：自车、地图、分类、交通灯、事件（事件是运行日志，不是场景实体）。锁定节点不可重命名/删除/拖拽。删除前确认（AwConfirm）列出的关联对象由实时快照捕获计算（`collectAssociatedIds`：挂载在该实体上的传感器、仅被它引用的路线、trigger/action 里出现该实体 id 的事件）；树草稿本身只隐藏被选节点，`toSnapshotOverlays` 在翻译成快照空间时把关联对象一并展开进 `deletedEntityIds`（树上无对应节点的路线/事件也在此覆盖），供 P12 保存时应用；删除车辆时还会清掉指向它的传感器换挂记录（换挂回落到原挂载）。Demo 捕获的快照 routes/events 为空，删除车辆时关联对象为空——关联流程用合成快照测过，真实现场快照待 P12 接入后复核。

## P07 编辑工具（2026-12-01 新增）
- **A54 — 工具快捷键（我方提议，总规格 §19 缺项）。** 总规格只写“快捷键”，未给具体键位。P07 采用：V 选择、G 移动、R 旋转、M 测量；Ctrl+Z 撤销、Ctrl+Shift+Z / Ctrl+Y 重做；Esc 退出工具/清除选中。W/A/S/D 不用（Local 模式键盘驾驶已占用，见仿真 store 的 onKeyDown）。快捷键在工具栏按钮 tooltip 中标注。
- **A55 — 场景编辑边界 ±100 m（我方提议，总规格 §19 缺项）。** 总规格未给编辑范围。内置城市 240×240 m，P07 移动边界取 ±100 m（x、y 均在 [-100, 100] 内）；超出边界的移动提交被拒绝并提示，草稿预览回滚。边界值只约束编辑提交，不约束仿真运行。
- **A56 — 移动/旋转只改前端工作草稿（draftPoses），不改运行中的仿真。** 编辑写入 `draftPoses`（实体 id → {x, y, yawDeg}，快照 ENU 空间）；实时运行仍按后端状态推进，驾驶视口用 `renderPoseFor`（拖拽预览 > 草稿位姿 > 实时位姿）叠加预览；保存落盘是 P12、Run 绑定是 P13，P12/P13 通过 `applyDraftPoses` 把草稿应用到快照。
- **A57 — 旋转吸附 15°，Alt 取消吸附；移动 Gizmo 轴柄语义。** 旋转拖拽时角度按 15° 吸附（snapAngleDeg），按住 Alt 时不吸附；移动时 X 轴柄只沿 X（东西）动、Z 轴柄只沿 Z（南北）动、中心球自由平面拖动；旋转模式下拖 Gizmo 任意部位都按指针绕实体中心的方位角改朝向。Gizmo 命中体用透明材质（opacity 0）而非 visible=false——Raycaster 会跳过不可见对象。
- **A58 — 测量是纯查看，不进 Undo 栈、不标脏。** 两点量距（米，2 位小数），视口内徽章显示；Esc 或切换工具清除；第三个点重新开始测量。测量点取不到地面交点时忽略该点并提示。
- **A59 — 命令栈上限 100 条，超限丢弃最旧（不可恢复，计 droppedCount）。** 新命令执行时清空 Redo 栈；栈满时先丢最旧一条（droppedCount +1）再入栈。历史面板显示丢弃提示。
- **A60 — 选中、显隐、锁定不进 Undo 栈。** 只有重命名/删除/排序/换挂/移动/旋转是命令；选中本身（P04 行为）只影响高亮与属性面板，显隐/锁定是视图状态，均不入栈。P06 的树操作（重命名/删除/拖拽换挂/排序）已全部接入命令栈，同一 store 方法签名不变。
- **A61 — 动力学参数扩展的范围是我方提议（非规格书原文）。** 规格书只要求动力学参数可配（§2.4 原文），未给数值。P08 扩展字段的范围（侧偏刚度 >0–500000 N/rad、质心高度 0.05–1.5 m、驱动力/制动力 >0–100000 N、最高车速 >0–60 m/s）与默认值（质量 1500 kg、轴距 2.8 m、前轴距 1.2 m、后轴距 1.6 m、前/后侧偏刚度 80000 N/rad、质心高度 0.55 m、驱动力 8000 N、制动力 12000 N、最高车速 30 m/s）取自后端 BicycleParams（dynamics.py）；质量 ≤10000 kg、轴距 >0.5–10 m 沿用 P05/A48（后端已有约束）。前后端同值、同字段路径。
- **A62 — 前/后轴距之和须等于轴距（±0.05 m）。** 交叉规则，我方提议（非规格书原文）：lfM + lrM = wheelbaseM，误差超过 0.05 m 时在 `dynamics.lrM` 上报错；前后端同一规则、同一字段路径（后端用 lrM 字段校验器而非模型校验器，见 P08 报告）。只给其一时不触发；轴距本身非法时跳过（避免重复报错）。
- **A63 — 动力学参数与动力学模型引用是草稿，下次 Run 启动生效。** 编辑只改前端工作草稿（draftVehicleEdits），不改运行中的仿真；P12 保存时进快照，P13 把草稿 dynamicsModel 写入启动配置（后端 `dynamics_model` 只在 `DemoSimulation` 构造时取，运行中无切换接口）。RunState 未在前端类型里声明 dynamicsModel，面板用运行时后端快照字段读取（有则显示真实值，无则默认 kinematic，即后端默认值）。
- **A64 — 草稿添加的车辆在对象树中暂不显示。** 对象树由实时 RunState 生成（P03/P06），草稿车辆未进实时运行，树上无节点；属性面板可直接选中并编辑，保存（P12）/下次运行后生效。默认位姿在北行车道（x=15, y=3.5，朝向北 90°，我方提议）。Demo 模式下运行中的车辆数由 npcCount 决定（后端 spawn_actor 明确拒绝运行中加车），添加只改草稿。
- **A65 — NPC 动力学参数不适用。** NPC 用运动学跟驰模型（后端 car-following），3-DOF 自行车模型只用于自车；P05 的 ParticipantEntity 本来就没有 dynamics 字段。NPC 分支的动力学区只显示说明，不提供输入。
- **A66 — 路线选项目前只有 Demo 环线（route-demo）与“无”。** 路线实体编辑（航点/轨迹）是 P09；P08 的路线选择只改 routeId 引用，引用不存在的路线时拒绝。
- **A67 — 车辆模型能力说明的数据来源。** Ferrari 488：GLB 实测拟合尺寸（4.62 × 1.26 × 2.30 m，P11 报告）；sedan/suv/van/bus：后端 NPC_TYPES 的仿真尺寸；Tesla Model 3：实车参数（CARLA 蓝图 vehicle.tesla.model3）；CARLA 车辆库：尺寸因蓝图而异，标“因蓝图而异”。座位/动力只填实车模型（Ferrari 488 座位 2/汽油 V8、Tesla Model 3 座位 5/纯电动），玩具车/程序化模型标“—”（无此概念，不虚构）。

## P09 交通参与者（2026-12-01 新增）
- **A68 — 参与者速度上限与触发类型是我方提议（非规格书原文）。** 规格书只给车辆速度 ≤60 m/s（A48）与触发条件概念，未给行人/自行车速度与触发类型枚举。P09 采用：行人 0–3 m/s、自行车 0–10 m/s、车辆 0–60 m/s；触发类型 {none（立即启动）, time（t≥X s）, distance（与自车距离 ≤X m）, manual（手动触发）}；事件触发（信号灯/碰撞）暂不支持，面板明确标“不支持”。手动触发在 P09 无触发动作（参与者一直等待，A68 注：触发按钮是 P13 Run 控制的交互，P09 只存配置）。轨迹航点 ≤100 个、单 Run 参与者 ≤32 个（前后端同一上限）。默认配置（我方提议）：行人 crossing、12→-12（y=3.5）、1.2 m/s、时间触发 5 s；自行车 cruise、20→-20（y=-3.5）、3 m/s、时间触发 3 s。
- **A69 — 参与者偏航角单位是度，NPC 偏航角是弧度。** 后端 `Participant.to_dict()` 的 yaw 是度（与快照 Pose3D.yaw 的度一致），而 `NpcState.yaw` 是弧度（历史遗留，见 simulation.py）；前端在 driverView、lidarView、getDraftPose、属性面板四处边界各自换算，不得混用。已在 participant.test.ts 与 workstation.test.ts 中锁定。
- **A70 — 参与者配置下次全新 Run 启动生效；重启复用上次配置。** 后端 `/api/v1/engine/run/restart` 不接受 body，`restart_run()` 原样复用 `run_config`（P08 动力学 A63 同理）；前端 `restartRun(opts)` 的 body 被后端忽略。参与者改动需停止后重新启动（或页面重载 boot）才生效。实时快照不带轨迹/触发条件，编辑实时参与者时以 `lastRunParticipantConfigs`（上次随 Run 发送的配置）为重建基底；非本会话启动的 Run 无此记录，退回空轨迹 + 立即启动（不编造轨迹，面板如实显示“无轨迹”）。
- **A71 — P09 的允许文件外增量（均 additive，P07 先例）。** 任务单允许文件未覆盖全部接线点，以下改动只加不改原有行为：`src/api.ts`（ParticipantState、RunState.participants、startRun/restartRun 的 participants 选项）；`src/modules/simulation/stores/simulation.ts`（`setRunParticipantsProvider` 回调，仿照 setSceneEditHandler，避免循环引用）；`src/modules/workstation/models/objectTree.ts`（参与者子节点、节点 id 映射）；`src/modules/simulation/views/driverView.ts` 与 `lidarView.ts`（参与者实体/标记同步、轨迹预览折线，渲染核心不动）；`src/modules/simulation/stores/simulation.test.ts`（boot 断言补 participants: []）。草稿参与者不在对象树中（A64 同理）；参与者分类内拖不允许（A51 只列 NPC 内追加）；driverView 中模型切换会重建参与者实体（NPC 换模型不重建是既有行为，P09 不动）。
- **A72 — 参与者模型是程序化模型；车辆类参与者不走 Run 配置。** 行人/自行车用程序化几何体（胶囊人形、自行车框 + 环形车轮），模型目录每项都标“程序化模型，非真实扫描”，不得冒充真实扫描模型。RunStart 的 participants 中 kind=vehicle 会被后端 400 拒绝（交通车辆用 npcCount，见 P08）；CARLA 适配器 + participants 会被后端 400 拒绝（参与者只在 Demo 引擎仿真）。

## P10 环境（2026-12-01 新增）
- **A73 — 光照/道路状态/时刻枚举是我方提议（非规格书原文）；CARLA 天气预设与 Demo 天气的对应关系。** 规格书 §6 只列“天气、光照、时间、雾雨雪、道路状态、附着系数”概念，未给枚举。P10 采用：光照 {day（日间）, dusk（黄昏）, night（夜间）}——不含 dawn，黎明只能由时刻派生（前后端 LIGHTINGS 同值）；道路状态 {dry（干燥）, wet（潮湿）, standing-water（积水）, snow-covered（积雪）, icy（结冰）}；时刻 HH:MM（00:00–23:59，两位数字，`^([01]\d|2[0-3]):[0-5]\d$`）。天气 9 枚举沿用后端既有 WEATHERS（clear/cloudy/rain/snow/fog/dust/night/dawn/dusk）。CARLA 天气预设对应：clear/cloudy/rain/fog/night 有真实预设（ClearNoon/CloudyNoon/HardRainNoon/FoggyNoon/ClearNight），snow/dust/dawn/dusk 无对应预设、回落 ClearNoon——能力表天气行标“部分支持”即指此。
- **A74 — 时段派生优先级：显式 timeOfDay > clockTime > lighting；最后一次编辑获胜。** 时刻 → 时段分桶（我方提议）：05:00–07:59 dawn、08:00–16:59 day、17:00–18:59 dusk、其余 night；光照 → 时段：day→day、dusk→dusk、night→night。派生只在补丁改了 lighting/clockTime 且未自带 timeOfDay 时触发；补丁自带 timeOfDay 时以它为准。clockTime: null 是“清除时刻”（不再由时刻派生），与“未改时刻”（undefined）区分。派生只改 timeOfDay（渲染参数），不改仿真物理。前后端同规则、同分桶（后端 derive_time_of_day_from_clock 与前端 deriveTimeOfDayFromClock 镜像实现；非法格式不进派生——先由校验拦截）。
- **A75 — 雨/雾/雪是独立量值，不再由天气自动派生。** P10 之前 setEnv 由 weather 派生雨/雾（rain→0.7、fog→0.7），P10 起三项各自由滑杆 0–100% 独立设置，天气只改天气本身。旧快照/旧草稿缺失 rain/fog 时仍回落到旧派生（captureSnapshot 的 `??` 兜底），仅为兼容历史数据。
- **A76 — 道路状态与附着系数的交叉规则是面板级提示，不强制拒绝。** 我方提议（非规格书原文）：结冰路面建议摩擦 ≤0.30、积雪路面建议 ≤0.50；超出时面板显示黄色提示并给出建议值，后端 PUT 仍接受（200），不 400。提示只看当前环境值，与校验错误分开显示。
- **A77 — CARLA 模式 RunState.environment 可能不回传新字段，前端保留既有值。** CARLA 适配器只回传 weather/friction/timeOfDay/rain/fog（由天气预设反推），snow/roadState/clockTime/lighting 缺失时前端 applyState 不回退默认值、不清空，以既有草稿值为准。能力表据此标 CARLA 光照/时刻/雪/道路状态“不支持”、雾/雨“部分支持”。
- **A78 — 环境编辑走 P07 命令，但实时下发引擎（乐观更新）。** 与车辆编辑（只改草稿）不同：环境命令的 execute/undo 除改本地环境外，还经 dispatch（sim.setEnv 的包装）下发 PUT /engine/environment；下发失败时 dispatch 方 toast 提示，命令仍留在历史里（本地环境已乐观更新，见 simulation.test.ts 锁定的 setEnv 语义）。dispatch 由面板传入 store，不由 store 直接依赖仿真下发。任务单允许文件外的增量接线（均 additive，P07/P09 先例）：`src/api.ts`（EnvironmentInput、RunState.environment 扩展）、`src/modules/simulation/stores/simulation.ts`（env 改为 EnvironmentDraft、applyState 新字段映射、setEnv 原样下发）。

## P11 传感器（2026-12-01 新增）
- **A79 — 雨/雾影响光学传感器噪声的量值关系是我方提议（非规格书原文）。** 规格书 §6 只要求雨/雾强度可配、传感器噪声可配，未给耦合关系（P10 报告明确留待 P11 接线）。P11 采用：`optical_noise_multiplier(rain, fog) = 1 + 0.5·rain + 0.5·fog`（rain/fog 各 0–1，输入钳制），乘到 LiDAR 与摄像头测量噪声 σ 上；雷达/GNSS/IMU/超声波不受影响。量值取“雨雾各满强度时噪声放大 1.5 倍”这一线性近似，未经实测标定；后端 `optical_noise_multiplier` 与前端面板说明同值。live 实测：干态 LiDAR RMSE 0.047，雨=1 时 0.0503（方向一致，单帧点数少故数值波动大；同 seed 精确缩放由 test_sensors_p11 锁定）。
- **A80 — 标定键与范围是我方提议（非规格书原文）。** 规格书 §6 只列“内参/外参/时间同步”概念，未给具体键与范围。P11 采用：Camera 可标定 focalLengthPx（100–10000 px）、principalPointX/Y（0–10000 px）、timeOffsetMs（-1000–1000 ms）；LiDAR 可标定 channels（1–128 整数）+ timeOffsetMs；Radar/GNSS/IMU/Ultrasonic 只可标定 timeOffsetMs（-1000–1000 ms）；未知键或越界值前后端均拒绝（字段级提示）。外参 = 挂载位姿（位置 + 旋转），不另设标定键。标定参数是草稿（A81），不进引擎运行配置。
- **A81 — 传感器编辑的草稿语义：场景参数/标定/挂载进草稿，故障与运行参数是引擎运行时状态。** 挂载实体/位置/旋转、场景参数（频率/视场角/噪声等）、标定参数只改前端工作草稿（`draftSensorEdits`/`draftAddedSensors`，走 P07 命令，可撤销，标脏），保存落盘是 P12、Run 绑定是 P13；故障模式（none/blocked/failed）与运行参数（`/precision/sensors/config` 的通道数/量程/噪声 σ/丢点率等）是引擎内存中的运行配置，面板改动即时 POST 下发、**不进 Undo 栈、不标脏、不进快照**，刷新即失（与 P10 环境“命令 + 实时下发”不同，故障/运行参数不走命令）。预览读数来自真实后端扫描接口，未运行时面板明确显示“未运行——启动 Run 后可刷新预览”，接口失败显示“无数据”，不编造读数。
- **A82 — 传感器能力表的数据来源是真实代码核查。** Demo 六类全部支持（IMU/超声波由 P11 后端新增模型）；CARLA：Camera/LiDAR/Radar/GNSS 支持（carla_adapter 实际挂载的传感器），IMU/Ultrasonic 不支持——CARLA 适配器未挂载 `sensor.other.imu`，无超声波蓝图，面板标“不支持”并禁用，不得虚构。能力表每行级别 + 说明，来源见 `SENSOR_CAPABILITY`。
- **A83 — 超声波量最近障碍物表面距离；零噪声不变量优先于新参数默认值。** 超声波测量 = 量程内最近障碍物**表面**距离（与 LiDAR 同款 slab 射线法，非中心距离）+ 噪声；无目标时返回 null（面板显示“量程内无目标”）。雷达 velocityResolution 默认 **0.0 = 关闭**（量化只在 >0 时生效）：测试发现默认 0.1 m/s 量化会破坏 Phase 4 零噪声不变量（RMSE 0.0312 ≠ 0.0），故改为关闭。dropout 是概率，范围收紧为 0–1（Phase 4 曾允许 0–5，>1 等价于恒丢点，属旧缺陷，P11 修正）。
- **A84 — 草稿新增传感器暂不在对象树中显示；挂载标记是视口叠加层。** 与 A64（草稿车辆）同理：对象树由实时 RunState 生成（P05/P06），草稿传感器未进实时运行，树上无节点；属性面板场景分支的传感器列表可直接选中并编辑，保存（P12）/下次运行后生效。挂载标记（driverView.setSensorMountMarkers，彩色球体，选中 0.45 m / 未选 0.28 m）是 P07/P09 先例的最小加法渲染入口：ENU 换算（世界 = 位姿 + R(yaw)·局部偏移；'scene' 挂载直接用世界坐标），只跟随位姿、不参与拾取/碰撞/保存；草稿位姿（effectiveDraftPose）优先于实时位姿。传感器删除走 P06 对象树删除流程（草稿传感器直接删默认套件传感器不可删）。

## P12 场景保存（2026-12-01 新增）
- **A85 — 场景持久化：存储抽象 + 文件 JSON 默认后端，不装数据库服务器。** 我方提议（非规格书原文；规格书未规定存储实现）：后端 `ScenarioStorage` 协议（save/load/list/delete 场景 + 版本），默认实现 `JsonFileScenarioStorage`，数据目录 `services/platform-api/data/scenarios/`（环境变量 `AW_HIL_SCENARIO_DIR` 可覆盖），每个场景一个 JSON 文件（`{"format": "aw-hil-scenario-file", "formatVersion": 1, "scenario": {...}, "versions": [...]}`），写入原子化（临时文件 + os.replace，失败清理临时文件、不留半写文件）。启动时加载已持久化文件（损坏/ id 不符的文件跳过并告警，种子补位）；首次启动（空目录）把 3 个种子场景落盘。数据库选型（MySQL/PostgreSQL/MinIO，A22 未决）留待 P16/P18 由用户决定，接口抽象可替换为数据库后端；P12 不引入任何数据库服务器或依赖。测试服务器用各自的临时数据目录（端口 8123–8128 的既有测试文件已加 `AW_HIL_SCENARIO_DIR`），仓库内 `data/scenarios/` 只有 3 个种子文件。
- **A86 — 未知字段一律明确报错，不再静默忽略；导入/版本/重命名/加载语义。** P09/P10 遗留的静默忽略缺口在 P12 收紧（前后端同一规则集、同一字段路径、同一提示）：快照与参与者配置、环境端点 body 的未知键全部报字段级“未知字段”问题（含提示：参与者 `waypoints` → 应为 `trajectory`；快照环境 `friction` → 快照字段是 `roadFriction`；/engine/environment 的 `roadFriction` → 该端点字段是 `friction`）。导入：接受导出形态 `{"scenario": {...}, "versions": [...]}` 与裸场景形态；版本历史不恢复——导入永远是全新 v1（导入前若携带 version 2 也强制为 1，不留无 v1 的断档）；id 冲突时换新 uuid 并在响应里报 `importedAsNewId: true`，永不覆盖已有场景；导入顶层未知键 → 400。版本：已发布版本不可变（只读查看 + 恢复为工作草稿）；恢复须确认，恢复后工作草稿未保存（脏位为 true 的语义：恢复即改动，需再保存）。重命名持久化：VehicleEntity/ParticipantEntity/SensorEntity/ObstacleEntity 加可选 `name` 字段（A50 的“只写草稿覆盖层”升级为“保存时写进快照 name 字段”）；无对应树节点的实体（IMU/GNSS/超声波传感器、障碍物）进快照后无法还原进 `draftNames`（下次加载时该名字只在快照里，树上不显示）。加载场景不改运行中的引擎环境（`sim.env` 不动）；快照环境在下次 Run 启动时生效（P13）。`EnvironmentUpdate` Pydantic 模型（app/models.py）自 P12 起不再被端点使用（端点改读原始 dict 以便报未知键），模型类保留、无害。
- **A87 — P12 的允许文件外增量（均 additive，P07/P09/P11 先例）。** 任务单允许文件未覆盖全部接线点：`src/modules/simulation/models/scene.ts`（`name?` 字段、未知字段检查、DraftOverlays.names、VehiclePatch/applyDraftVehicles/mergeSaveDrafts/SaveDraftInput）；`src/modules/simulation/models/commands.ts`（CommandStack.clear()——打开/加载另一场景时清空旧历史，不执行 undo）；`services/platform-api/app/scene_models.py`（四实体 `name` 可选字段、未知键检查、validate_environment_update 从 main.py 移入此处——单元测试可不导入 app.main，避免导入时把种子落盘到仓库数据目录）；其余 5 个后端测试文件只加 `AW_HIL_SCENARIO_DIR` 临时目录（行为不变）。场景保存服务（workstation/models/scene.ts）只加可选的 snapshot 参数（不传时后端保留已有快照）。`src/api.ts` 只加 `exportScenario`（下载不走信封，失败时后端信封 JSON 解析后抛错）。
- **A88 — 保存合成的唯一入口与草稿脱敏规则。** 前端保存的快照唯一由 store 的 `buildSaveSnapshot()` 合成：实时捕获（captureSnapshot，含 `draftTraffic: draftParticipantsForSave()`）→ mergeSaveDrafts（位姿 → 树覆盖层（删除/排序/换挂/传感器编辑/新增传感器/重命名）→ 车辆编辑（自车与实时交通车辆打补丁、草稿新增车辆追加、跳过已删 id））。`collectDraftParticipants` 返回 JSON 深拷贝的纯数据：草稿参与者住在 Pinia ref 里，嵌套对象是响应式代理，`captureSnapshot` 的 `freezeSnapshot` 用 `structuredClone` 克隆不了代理（DataCloneError，测试暴露的真实缺陷，已修）；其余草稿（位姿/车辆/传感器）只读原始类型字段或经 JSON 序列化，不受影响。保存前前端先 `validateSnapshot`（含未知字段检查），失败拒绝保存、不丢编辑内容、不调后端；后端再校验一次（不可信前端）。另存为与保存共用同一合成与校验；打开/版本恢复/导入共用 `applyLoadedSnapshot`（先校验、再清草稿、再同步名/地图/id/版本、还原重命名）。
- **A89 — Run 状态机与记录语义。** 我方提议（非规格书原文；规格书 §7 只给状态名与转换方向，未给完整转换表与失败语义）：后端为唯一事实源，状态 CREATED → VALIDATING → INITIALIZING → READY → RUNNING ↔ PAUSED；RUNNING → COMPLETED；RUNNING/PAUSED/READY/INITIALIZING → STOPPING → STOPPED；任一环节失败 → FAILED（READY 启动失败也进 FAILED）。转换表见 `RUN_TRANSITIONS`（COMPLETED/STOPPED/FAILED 可 VALIDATING——重启/重试入口；其余终态无出边）。单活 Run：同一时刻最多一条非终态 Run 记录；新 Run 创建前须先停旧 Run（CREATED 记录可被新创建丢弃——它尚未执行，否则 precheck 失败后无路可走）。非法转换一律 409 + 字段级原因（`state: cannot <动作> in state <当前> (expected <期望>)`）。precheck 失败（VALIDATING，含引擎未连接）→ 回 CREATED 并返回全部 issues（可重试：新建 Run 覆盖）；初始化失败（连接/环境应用/场景加载抛错）→ FAILED；运行中断开 → FAILED 并保留 lastSnapshot；FAILED 只能 retry（→ VALIDATING），不允许直接 RUNNING。Legacy `POST /engine/run/start`：READY 记录直接启动；无记录或终态记录时新建并启动（旧记录保持终态——这是 Phase 4 精度测试依赖的行为，start 后 STOPPED 再 start 须能跑）；运行中/未就绪记录 → 409。重启复用同一 Run 记录的绑定快照与配置（A70），不接受新快照；换场景须新建 Run。重启/重试用的绑定内容取自 Run 记录内深拷贝的 `boundEnvironment`/`boundParticipants`/`boundDynamicsModel`/`boundDynamicsParams`，永不回读场景库（草稿后续编辑不影响已绑定 Run）。快照交通车辆不进 NPC 生成（npcCount 仍是运行参数）；传感器运行参数不进快照（A81），Run 启动不改引擎内现有传感器配置，记录里以 `sensorNote` 注明。COMPLETED 目前无引擎路径产生（Demo/CARLA 均不自动完成），状态位保留待 P14/P15 定义完成条件。
- **A90 — Run 创建绑定解析。** 我方提议：`POST /api/v1/engine/run` 须指定 scenarioId + 可选 versionId；versionId 缺省 → 该场景最新已发布版本；场景无版本 → 绑定工作草稿（`draftBinding`，记录 version/versionId 为 null）；不指定 scenarioId → 默认场景、无绑定。绑定解析读 P12 的 `scenario_versions` 独立字典（版本不在场景 dict 上）。快照在创建时深拷贝 + sha256 内容哈希（`snapshotHash`，规范 JSON）；记录字段 id/runId/state/stateReason/scenarioId/scenarioName/versionId/version/snapshotId/snapshotHash/engine/npcCount/seed/timeScale/dynamicsModel/participants/bound*（环境/参与者/动力学模型/动力学参数）/sensorNote/environmentNote/precheck/lastSnapshot/history/createdAt/updatedAt；状态转换追加 history（供 P14/P15）。快照环境映射为引擎键名（`roadFriction` → `friction`；clockTime/lighting 不进引擎，timeOfDay 缺失时由 lighting/clockTime 派生，A74）。自车动力学：快照 `egoVehicle.dynamics.dynamicsModel`（kinematic/bicycle，A63）在下次 Run 启动时生效（创建调用可显式覆盖）；P08 动力学参数（massKg/wheelbaseM/lfM/lrM/前后刚度/cgHeight/maxEngineForce/maxBrakeForce/topSpeed/maxDecel）映射为 BicycleParams 覆盖项（仅非空值；单刚度同时作用前后轴，前/后刚度优先；maxDecel → max_brake_force = mass × decel，仅当无显式 maxBrakeForceN 时；CARLA 模式忽略该参数——CARLA 用原生动力学）。Demo 引擎未连接时创建 Run 前自动接通 Demo（进程内总能成功，P09 直接 start 的行为不变）；CARLA 未连接则 precheck 的 engine_connected 项失败 → CREATED 并列出全部问题，不自动连（host/port 在连接端点）。
- **A91 — 前端 Run 控制与待生效提示。** 我方提议：按钮按 `runRecord.state` 启用（开始仅 READY、无记录/终态时“运行”创建新 Run 并启动；暂停仅 RUNNING；恢复/单步仅 PAUSED；停止 RUNNING/PAUSED/INITIALIZING/READY；重启 RUNNING/PAUSED/STOPPED/COMPLETED/FAILED；重试仅 FAILED；手动触发仅 RUNNING/PAUSED 且有等待中的 manual 参与者）；禁用时 tooltip 写明原因与所属状态；失败 toast 字段级原因并保持当前状态。顶栏与底部运行控制 Tab 显示当前状态（AwStatusTag）+ 绑定版本（场景名 + v<n>）+ Demo 时“演示”标识；未创建 Run 时明确显示“未创建 Run”。`applyTraffic`/`applyTimeScale` 不再走 restart（重启复用绑定，会丢未保存的草稿参与者/配置改动），改为停旧 Run → 创建新 Run → 启动（草稿配置随新 Run 生效）。快照环境待生效提示：工作站 store 记 `loadedSnapshotEnv`（加载/保存时更新，归一化为引擎键名），与 `sim.env` 比较（Demo 比 weather/friction/timeOfDay/rain/fog/snow/roadState 七键；CARLA 只比 weather，A77），不同时属性面板环境分支顶部显示“快照环境待生效——下次 Run 启动时应用”（不自动改引擎环境，A86）；新建 Run 后（快照环境已应用）或保存后提示自动消失。任务单允许文件未覆盖 PropertiesPanel 的提示横幅（additive，三行模板 + 一条警告色样式），与 P12 的 A87 先例相同。
- **A92 — 前端 request() 错误消息透传。** 我方提议（additive）：非 2xx 时解析后端信封的 `message` 字段作为 Error 消息（如 409 状态机拒绝的字段级原因），解析失败时回落为 `HTTP <status> <path>`；成功信封 `code !== 0` 的行为不变。供 Run 控制 toast 字段级原因用。
- **A93 — 快照 traffic 即参与者列表。** 规格书原文（P05 模型）：SceneSnapshot.traffic 是 list[ParticipantEntity]，不是 {"participants": [...]} 字典。`_snapshot_to_run_config` 曾按字典取 `.get("participants")`，traffic 为空时 `[] or {}` 掩盖错误、非空时 500（主代理自验发现，P13 修复）；修复后：无显式 participants 时直接取 traffic 列表，空列表归一化为 None（保持修复前 boundParticipants=None 的记录形状，空列表不触发 CARLA 参与者守卫）。显式 cfg participants 仍优先；kind='vehicle' 仍 400（走 npcCount）；validate_participant_configs 校验不变。

## P14 实时监控（2026-12-01 新增）
- **A94 — COMPLETED 完成条件是我方提议（非规格书原文）。** 规格书 §7/§14 只给“RUNNING → 完成 → COMPLETED/归档”，未定义任何完成条件（自查 §7/§14 全文无“终点/时长/全部完成”等判定句）。P14 采用唯一定义：**计划时长**——Run 创建/启动时可选 `durationSec`（仿真秒，1–3600，null = 不自动完成）；RUNNING 中仿真时间达到该值时进 COMPLETED，原因写进 stateReason 与 history（`planned duration {n}s reached (simTime {t:.1f}s)`）。不采用“到达路线终点/全部参与者 finished”等几何判定（Demo 引擎无路线终点概念，判定不可测）。PAUSED 单步越过时长不自动完成（无 PAUSED → COMPLETED 转换），恢复 RUNNING 后的下一 tick 完成。`durationSec` 是 Run 参数（非快照内容）：创建时存记录，READY 启动时可覆盖（同校验 1–3600），restart/retry 复用记录值；不传时后端默认 null。完成时引擎按停止处理（sim 状态停为 "stopped"，Run 记录 COMPLETED 为准）。COMPLETED 仍可 restart（A89 转换表不变）。
- **A95 — WS 序号/重同步语义是我方提议（非规格书原文；规格书 §12 只要求“消息带序号、断线重连、缺失标记、补偿（若支持）”）。** 每条 WS 消息带管理器级单调递增 `sequence`（snapshot/state/event/ack/pong/resync 全覆盖；后端重启后计数器归零，旧客户端的重连 resync 此时 missedCount 为 null）；客户端跟踪 lastSequence/lastEventSeq，不连续时记缺口（只计数、不补造）；重连后自动发 `{"type":"resync","lastSequence","lastEventSeq"}`，服务端回当前快照 + Run 记录 + `missedCount`（以本次连接的 snapshot 序号减去客户端 lastSequence 再减 1；断线期间无客户端时计数器冻结，故通常为 0）+ `missedEvents`（`events_since(lastEventSeq)`，事件有上限 200 的全量表，可补回；状态帧不重放）。客户端本端 onGap 的计数与 resync missedCount 是同一缺口的两面，UI 只累计 onGap 一次。另：P14 修复了一个已存在的 WS 契约缺陷——后端原先把快照原样铺在 `payload` 顶层（snapshot 消息甚至无 payload 键），而前端 `RunWsClient` 只接受 `payload: {state}` 的 `WsMessage` 契约；实测（临时后端 8135，6 条消息逐条按客户端判定复核）**0/6 被接受**，即此前实时 UI 实际由 2 Hz REST 轮询驱动、WS 形同虚设。修复：后端按契约发 `payload: {"state": snap}`（snapshot/state/resync 统一），旧裸快照顶层键随之取消（唯一消费者就是该客户端，无其他订阅方）。修复后同法复核 6/6 接受，live 服务 8000（--reload 已载入）抽查 snapshot/state 各 1 条均含 sequence 与 payload.state。
- **A96 — 实时曲线仍用 P03 的 SVG 图表，不引入 ECharts。** 任务单写“ECharts，技术基线已有”，但核查 `package.json`：ECharts 未安装、从未被任何组件引用；P03 已验收的 CurveChart 是 SVG（速度/转向双线）。P14 只在 SVG 上加第三条加速度线（success 绿，±10 m/s² 带符号、中线为 0）与图例项，不新增依赖、不重建已验收图表（AGENTS.md §2 禁止未经批准引入框架/依赖）。若后续需要 ECharts 的缩放/多轴等能力，另行决策。
- **A97 — P14 的允许文件外增量（均 additive，P07/P09/P11 先例）。** 任务单允许文件未覆盖全部接线点：`src/modules/workstation/components/CurveChart.vue`（加速度折线 + 图例，SVG 结构不变）；`src/modules/simulation/models/types.ts`（CurvePoint 加 `accel: number` 字段——曲线数据模型，采样点与 EgoState.accel 同源）；`src/modules/workstation/components/components.test.ts`（CurveChart 夹具补 accel、三线断言 + P14 BottomPanel 五组用例）；`src/modules/simulation/stores/simulation.test.ts`（mock RunWsClient 补 P14 回调字段与实例捕获、api mock 补 scanSensors）。`src/api.ts` 的 SimEvent 改动：`id`/`frame` 改为可选并加 `seq?`——CARLA 事件只有 seq/type/message/time（P11 已知），前端归一化时缺 id 用 seq 派生、缺 frame 记 null，绝不编造；Demo 事件仍全字段。`monitor.ts` 的事件 feed 上限 200 与后端事件表上限一致；曲线环形缓存仍 300 点（P03 规则）。

## P15 回放（2026-12-01 新增）
- **A98 — 回放录制/归档语义是我方提议（非规格书原文）。** 规格书 §7 只给“回放：加载归档、完整性检查、时间轴、播放/暂停/跳转/倍速、事件定位、视口与曲线同步。不得冒充实时数据。”，未给采样率、上限、存储实现、缺失定义。P15 采用：录制在 RUNNING 期间每步采样一帧（20 Hz，sampleRateHz=20 写入记录；PAUSED 单步也录一帧）；帧是引擎 snapshot 的修剪版（ego 位姿/速度/加速度、NPC 位姿/速度、参与者位姿/状态、红绿灯、碰撞/近碰计数、环境七键；事件/算法/传感器/BSM 不入帧，事件随记录整体归档，取自 adapter.sim.events，上限 200 的全量表）；单 Run 上限 3600 帧（=180 s），超限停止追加并标 truncated=true，尾部缺失段写入 gaps（不静默丢）；缺失帧段 = 帧号不连续处（起止 frameId + 起止 simTime）；归档在终态（COMPLETED/STOPPED/FAILED，含断开导致的 FAILED）时写文件，READY/CREATED 等未终态不归档、不可回放；录制/归档失败不中断运行（记日志 + Run 记录 replayNote 标注）；存储 = 文件 JSON（P12 同款思路），目录 `services/platform-api/data/replays/`（`AW_HIL_REPLAY_DIR` 可覆盖），每 Run 一个 `<runId>.json`（`{"format": "aw-hil-replay-file", "formatVersion": 1, "record": {...}}`），原子写（tmp + os.replace）；列表只读摘要（不含 frames/events），损坏文件在列表中跳过并告警、单条 GET 时 400；删除只删记录文件，不动场景与 Run 记录。重启产生新执行（新 runId）时旧执行先归档、新执行重开录制，同一 Run 记录可对应多条回放记录。
- **A99 — 回放模式互斥与回放标识是我方提议（非规格书原文）。** 进入回放时实时 Run 在 RUNNING/PAUSED → 拒绝加载并提示“当前 Run 正在运行，请先停止再回放”（提示并保持实时运行，不自动停——自动停会销毁正在进行的实时运行）；加载按钮同步禁用并 tooltip 写明原因。开始新的实时 Run（创建/启动/重启/重试/boot）时自动退出回放模式（停播放器、清空回放状态、重拉实时快照）。回放期间：实时 WS 快照/事件/resync、2 Hz 引擎状态同步的 Run 记录合并、实时曲线采样全部被守卫拦截，不得覆盖回放帧或混入实时事件；回放帧只驱动双视口 + 录制遥测曲线 + 归档事件列表，不并入实时事件 feed、不动控制模式/限速/紧急态字段、不产生新 Run 记录、不进测评/导出（P17/P18）。回放标识：回放页签播放器头与曲线头均显“回放”警告色徽标 + 记录标识（场景名 + 版本 + 终态）+“回放数据，非实时”文案；传感器面板在回放中明确“以下为上次实时扫描结果，非回放数据”。播到末帧停在末帧，不循环、不新建 Run；从末帧点播放从头重播。
- **A100 — 回放分页与播放器实现细节。** GET /replays/{runId} 的 fromFrame/toFrame 是帧数组下标（含两端），单次上限 500 帧；越界（fromFrame ≥ 总帧数、toFrame < fromFrame、单页 >500）一律 400 字段级原因，记录缺失 404、损坏 400（信封不变）。前端加载时分页拉满（0–499、500–999……）后本地播放；播放器 50 ms 定时器 + 倍速累加器（0.25/0.5× 用分数累加，2/4× 单拍多帧），跳转/倍速即时生效；事件定位按 frame（Demo）或仿真时间二分查找最近帧（CARLA 事件无 frame）。回放帧还原的 RunState 与 P14 实时快照同形（driverView/lidarView 直接复用；status='replay'、algorithm.name='Replay'、events=[]、ttc/nearestNpcDistance=null，绝不冒充实时）。
- **A101 — P15 的允许文件外增量（均 additive，P07/P09/P11/P14 先例）。** 任务单允许文件未覆盖全部接线点：`src/modules/workstation/stores/workstation.ts`（BOTTOM_TABS 加 replay 页签，BottomTab 联合类型加 'replay'，顺序在 timeline 之后；无测试依赖 Tab 顺序）；`src/test-helpers.ts`（fakeReplayFrame/fakeReplaySummary/fakeReplayRecord）；`src/modules/workstation/components/components.test.ts`（api mock 补 listReplays/getReplay/deleteReplay；“七个 Tab”测试改“八个 Tab”并断言回放页签；P15 BottomPanel 4 个用例）。另：`simulation.ts` 的环境合并抽为 applyEnvironment（实时与回放共用，行为不变）；`simulation.test.ts` 未改（回放 store 测试另建 replay-store.test.ts）。

## P16 管理业务（2026-12-01 新增）
- **A102 — 管理实体存储：文件 JSON，每集合一目录、每记录一文件。** 用户决定（A22，2026-12-01）：继续文件 JSON。P16 采用：`app/management_store.py`（ManagementStore 协议 + JsonFileManagementStore，P12/P15 同款思路），基目录 `services/platform-api/data/management/`（`AW_HIL_MANAGEMENT_DIR` 可覆盖），集合 projects/resources/algorithms/test-plans/test-tasks/users/audit-logs 各一子目录，每记录 `<id>.json`（`{"format": "aw-hil-management-file", "formatVersion": 1, "kind": ..., "record": {...}}`），原子写（tmp + os.replace），损坏文件列表跳过并告警、单条加载 400；启动时全量读入内存，写操作先改内存再落盘、失败回滚并报 500。审计日志内存只留最新 1000 条（文件全量保留）。
- **A103 — 场景库扩展与迁移是我方提议（非规格书原文）。** 规格书 §11 只给字段名（projectId/code/status），未给取值与迁移规则。P16 采用：status 取值 draft/active/archived（默认 active）；code 在项目内唯一（跨项目可重名），创建时显式 code 冲突报 400，不给则按名字派生 slug、冲突加 -2/-3 后缀；projectId 为 null 表示未分配；归档项目不接受新场景/计划/任务（400），但已在其中的场景仍可编辑（只禁“迁入”，不禁“就地改”）。已有场景迁移：种子与旧文件缺字段时补 projectId=null、code 由名字派生、status=active、resourceIds=[]，加载时写回文件（失败只告警，不破坏启动）。导入是复制操作：id 冲突换新 uuid（P12 已有），code 冲突自动加后缀（不报 400，否则 P12 导出再导入必失败）。
- **A104 — 权限模型是我方提议（非规格书原文；§8 只要求“后端必须校验权限”）。** 单用户默认：无 `X-AW-User` 请求头时按种子管理员（id "admin"，启动时种子）执行；带头且用户不存在 → 403（不静默回落 admin）。角色 admin/operator/viewer：admin 全部；operator 仅写操作（创建/更新/提交/取消/重试/健康检查/发布），不能删除/归档/管用户；viewer 只读。写操作（创建/更新/删除/归档/发布/提交/取消/重试/健康检查）与场景创建/更新/导入/发布均做后端校验；读操作不校验。审计记录每次管理写操作（谁/何时/动作/实体/详情），写审计失败只记日志、不影响主操作。种子 admin 不可删、不可降级。
- **A105 — 算法健康语义是我方提议（非规格书原文；§8 原文“协议选项不等于接入成功，须健康检查和契约验证”）。** health 取值 unverified（未验证）/not_connected（未接入）/contract_valid（契约已验证，未接入）/failed（校验失败）；永不出现“已连接/正常/ok”。注册时 protocol=none → not_connected，其余 → unverified。健康检查只做声明式契约结构校验（input/output 非空对象、字段 type 在 string/number/integer/boolean/array/object 内、protocol 已知）：全过 → contract_valid，任一不过 → failed（200 返回，不抛 500）；protocol=none 且契约通过 → not_connected。改 type/protocol/contract 自动升版并重置 health 为 unverified（旧检查失效）。算法版本引用格式 "id"（当前版）或 "id@vN"。
- **A106 — 资源版本与引用是我方提议（非规格书原文）。** 资源分 vehicle/sensor/environment 三类，config 按类型白名单校验（vehicle：model 须为 P08 模型 id，role 须与模型角色一致，dynamics 键与数值范围；sensor：sensorType 六类之一；environment：weather 九种之一，friction 0.1–0.9，rain/fog/snow 0–1 等），未知键 400。能力 capabilities 由后端从真实配置派生（车辆取 P08 模型尺寸/角色/是否真实模型——bus 明确“程序化模型，无真实 GLB”；传感器取 P11 能力表——imu/ultrasonic 的 CARLA 标“不支持”；环境注“摩擦仅 Demo 生效”），前端只展示、不自造。改 config 自动升版（version+1，旧版进 history，上限 20，永不原地改旧版）；只改名字不升版。引用计数来源：场景 resourceIds、计划用例 resourceIds、任务 executionConfig.resourceIds；被引用时删除 400 并列出引用方（最多 5 个）。导入永远新建（id 换新、版本回 1、history 清空），导出含 capabilities（导入时忽略该派生字段、重算）。
- **A107 — 任务状态聚合是我方提议（非规格书原文；§8 只给“状态、结果聚合”，§11 只给字段）。** 任务存 status（draft/submitted/running/paused/completed/failed/cancelled）只记录最后一次显式动作；读时按其 Runs 派生有效状态：任一 RUNNING → running；任一 PAUSED → paused；任一 FAILED → failed；任一 runId 查无此 Run → incomplete（缺失数据无法判定，绝不默认通过）；全部 COMPLETED → completed；有 STOPPED → cancelled；无 Run → submitted。outcome 映射：completed/failed/running（paused 归 running）/cancelled，其余 incomplete；永不出现 "passed"——测评判定是 P17 的事。聚合只汇总已完成 Run 的真实结果（frames/simulationTime/collisions/nearMisses，取自 Run 记录与 run_history），per-Run dataStatus：终态且找得到为 complete，其余 incomplete。提交/重试复用 P13 流程（create_run → READY → start_run，引擎忙时 409、precheck 失败 400 且不记 runId）；取消仅 submitted/running/paused（是其 live Run 时先停 Run），重试仅终态（completed/failed/cancelled/incomplete），均新建 Run（不是 P13 的 Run retry）。旧 `/api/v1/tasks`（Phase 1–3 基础任务）不动，P16 任务走新命名空间 `/api/v1/test-tasks`。
- **A108 — 监控数据诚实性。** GET /api/v1/resources/monitoring：引擎取真实 manager 状态（adapter/status/connected/runState），队列取 test-tasks 派生状态计数（submitted/running）+ 旧任务数，节点取 os.cpu_count() 与 /proc/meminfo（读不到为 null），GPU 只读 nvidia-smi（超时 5 s）：无命令/无输出/解析失败一律 available=false + 原因“本机无 GPU（nvidia-smi 不可用/无输出/输出无法解析）”，绝不编造数值。
- **A109 — Run 历史 runState 缺陷修复（P16 自验发现，P13/P14 遗留）。** `_finish_complete` 与 `_finish_stop` 原先在终态转换**之前**调 `_record_history()`，导致 history 条目的 runState 是转换前的 RUNNING/PAUSED（已完成/已停止的 Run 在历史里仍记 RUNNING），P16 任务聚合读历史时把已完成 Run 误判为运行中。已修：两处均改为转换后记历史（runState 为 COMPLETED/STOPPED），P13/P14/P15 回归全过（234/234）。旧 `/api/v1/tasks/{id}/runs` 返回的历史条目因此变得真实。
- **A110 — P16 的允许文件外增量（均 additive，P07/P09/P11/P14/P15 先例）。** 任务单允许文件未覆盖全部接线点：`services/platform-api/app/models.py`（P16 请求模型 + ScenarioCreate/ScenarioUpdate 的 projectId/code/status/resourceIds 四个可选字段）；场景端点加权限校验与审计（create/update/import/publish——§8“后端必须校验权限”，无头默认 admin 故 P12 回归不受影响）；`_record_history` 调用点调整（A109，P13/P14 缺陷修复）；`test_management.py` 的 HTTP 夹具复用 test_replay.py 的临时 uvicorn 模式（端口 8141）。

## P16 管理业务前端（2026-12-01 新增）
- **A111 — 前端落点与交互模式是我方提议（非规格书原文；规格书未规定管理页布局）。** 7 个模块各一个 Pinia store（`src/modules/<模块>/stores/*.ts`：加载/创建/更新/删除/动作，加载失败保留旧列表、写失败抛错由视图 toast 透传）+ 一个真实页（`views/*View.vue`，AdminPageContainer + AwPanel + AwTable + AwDialog 表单）。AwTable 无单元格插槽（只按 prop 渲染纯文本列），行内无操作按钮：点行选中 → 下方详情面板放编辑/归档/删除/提交/取消/重试/健康检查等操作按钮；删除/归档/取消/重试走 P01 Confirm 服务二次确认。列表空态明确（“暂无项目/场景/资源/算法/测试任务/审计日志”等）；状态/健康/能力一律先算成展示字符串再进表（statusLabel/healthLabel/capabilitySummary 等纯函数在 store 文件内导出、可单测）。
- **A112 — 身份切换的前端实现（A104 的前端侧）。** `src/api.ts` 加 `setApiActor(userId|null)`/`getApiActor()`：设置后 `request()` 在每次请求上带 `X-AW-User` 头（含导出下载的 fetch）；默认 null = 不带头，后端按种子 admin 处理。SystemView 的切换器把所选用户 id 存进 system store 的 `actorId`（Pinia，页面内有效，不持久化）；切换后管理写操作与工作站场景保存都按该身份走后端权限校验（403 时 toast 透传原因），切换器旁有一句话说明。前端不做任何权限放行/拦截判断，只透传后端 403。
- **A113 — 场景移回未分配用空字符串哨兵（主代理自验时补齐）。** 后端 `ScenarioUpdate.projectId: Optional[str] = None`，`null` 与“未传”无法区分（`if body.projectId is not None` 才改），故最初已归属的场景调 PUT 移不回未分配。主代理自验发现后补了哨兵：PUT/创建/导入里 `projectId: ""` 一律按未分配（None）处理，`null`/省略仍为“不改”；前端 ScenariosView 选“未分配”时送 `""`（原 toast 提示已去掉）。另：后端无“未分配”查询参数，场景库的“未分配”过滤用前端哨兵 `'__unassigned'`（store.load 拉全量后前端过滤）。
- **A114 — 列表形态守卫（P16 自验发现的真实缺陷）。** 后端信封正常时 `data.<list>` 必有，但任一返回非约定形态（如测试打桩返回引擎状态数据）都会让 `items.value = res.projects` 得到 undefined、随后 computed 的 `.map` 在渲染时抛错（layout.test.ts 的 onlineFetch 全局打桩复现）。已修：全部 7 个 store 与两个视图的列表赋值一律 `?? []`；监控 store 加分区守卫（缺 node/engine/queue/gpu 任一分区时抛“监控数据格式异常”并保留旧数据，不把半残数据交给视图）。
- **A115 — P16 前端的允许文件外增量（均 additive，P07/P09/P11/P14/P15 先例）。** `src/app/router.test.ts` 与 `src/app/layout/layout.test.ts` 的 P02 占位断言改为真实页断言（stageNote“待 …”→ 7 模块“已实现”/报告仍“待 …”；AdminLayout 测试改走仍占位的 /reports 断言“未接入”，另加 /tasks 渲染真实空态）；`src/modules/tasks/views/TasksView.vue` 的 `parseJsonField` 返回类型收窄（vue-tsc 要求）。管理首页 DashboardView 按任务单未动——其“8 个模块尚未接入真实业务”欢迎文案现为旧文案（7 个模块已真实可用），留待后续阶段处理，见 P16 前端交付说明。
- **A116 — 构建产物 JS 2.01 MB（P03 时 1.75 MB）。** 增量来自 7 个管理页 + 7 个 store（含 Element Plus 组件的更多引用）；>500 kB chunk 告警仍为 Element Plus 全量引入 + three.js，与 P01–P03 相同，未引入新依赖。分包/按需引入仍待后续阶段。

## P17 测评（2026-12-01 新增）
- **A117 — 测评存储：新建 evaluation_store.py，不复用 management_store.py。** 用户决定（A22）：继续文件 JSON。P17 采用：`app/evaluation_store.py`（EvaluationStore 协议 + JsonFileEvaluationStore，P12/P15/P16 同款思路），基目录 `services/platform-api/data/evaluations/`（`AW_HIL_EVALUATION_DIR` 可覆盖），集合 metrics/evaluation-rules/evaluations 各一子目录；指标文件 `<id>@v<n>.json`、规则与测评记录 `<id>.json`（`{"format": "aw-hil-evaluation-file", "formatVersion": 1, "kind": ..., "record": {...}}`），原子写（tmp + os.replace），损坏文件列表跳过并告警、单条加载 400；启动时全量读入内存，写操作先改内存再落盘、失败回滚并报 500。选择理由：测评三类实体的版本化/只追加语义与管理实体不同（指标按版本多文件、规则不可变、测评记录只追加），复用 management_store 的集合模式会把版本逻辑塞进通用层；P15 回放 store 已有“每域一 store”的先例。
- **A118 — 29 个指标与规则 v1、必填 8 个，阈值均为我方提议（BSM 至少 4 辆除外）。** 规格书 §9 只给分类与指标名（安全/轨迹/控制/动力学/感知/定位/执行/传感器/系统），技术要求书只给摩擦 0.1–0.9、≥4 VUT、≥60fps 等少数数字，均未给测评阈值。P17 采用：29 指标（安全 4、轨迹 1、控制 3、动力学 2、感知 4、定位 3、执行 3、传感器 6、系统 2），阈值：安全 min_ttc ≥2.0 s、min_nearest_distance ≥2.0 m；控制 steer_smoothness RMS 转向速率 ≤60 °/s（steer_norm × 0.55 rad 路角）、accel_smoothness RMS jerk ≤5 m/s³、max_accel ≤3.5 m/s²；动力学 yaw_gain_ratio |ratio−1| ≤0.05、braking_distance |ratio−1| ≤0.10（理论值 v0²/(2μg·0.8)，A14 方法）；感知 LiDAR 0.15 m / 雷达距离 0.30 m / 雷达速度 0.60 m/s / 相机方位 1.0°（A14）；定位 GNSS 0.5 m / IMU 0.5 m/s² / 超声 0.15 m；执行 sim_rate_hz ≥19 Hz、step_time_mean_ms <5 ms、closed_loop_latency_ms ≤10 ms、bsm_vut_count ≥4（**唯一非提议项：需求书 §2.4 原文“至少 4 辆”**）；传感器完整率 6 项 ==1.0；系统 memory_usage_pct <90%、cpu_load_ratio <1.0。必填 8 个：安全 4 + 控制 3 + sim_rate_hz；其余 21 个可选（含全部感知/定位/动力学/轨迹/传感器/系统指标）。必填/可选划分与全部阈值（除 BSM 辆数）均为我方提议，不得引用为规格要求。
- **A119 — 缺失数据铁律与判定优先级是我方提议（非规格书原文；§9 只给“缺失数据标记不完整/无法判定”）。** 任一指标的数据源缺失或不完整 → 该指标 result=inconclusive、dataStatus=incomplete/missing，绝不默认通过；值在部分数据（截断/有缺口回放）上本可通过时，仍记 inconclusive，除非已失败。总体结论优先级 failed > incomplete > passed：任一必填 failed → failed；无必填失败、任一必填 inconclusive → incomplete；全部必填 passed → passed。可选指标 failed/inconclusive 只影响该项，不拉低总体。
- **A120 — 数据源优先级与 live-mismatch 语义是我方提议（非规格书原文）。** 回放帧为主数据源（P15 归档）；Run 记录与 run_history 为回退源（collisions/near_misses/sim_rate/bsm_vut_count 可回退——均为真实记录）；终态实时扫描（live scan）与 step/latency 统计仅在 live runId == 被测评 runId 时可用，live 不匹配时这些指标记 missing，绝不把另一 Run 的扫描归属到本 Run。step/latency 统计用滚动最近 1000 步窗口、跨 Run 共享，报告中标注为滚动窗口值。无规划指标：Demo 算法不暴露规划器输出，无诚实数据源，故 v1 不含规划类指标（注册表有 planning 分类占位，无指标）。
- **A121 — 版本化语义是我方提议（非规格书原文；§9 只给“规则版本化”）。** 指标定义按 PUT 版本化：改阈值/公式/单位等任一字段 → version+1 存为 `<id>@v<n>.json`，旧版保留；无改动 PUT → 400。规则不可变：POST 新建即 v<N+1>（metrics/required 全量指定）；规则记录 id 为 uuid，`GET /evaluation-rules/{id}` 按记录 id 查，不按版本字符串查（`/evaluation-rules/v1` 404，属约定）。测评记录只追加：重评新建记录，不覆盖旧记录。任务 evaluationConfig（ruleVersion + required）由自动测评与手动测评共同兑现：自动测评按任务配置取规则版本与必填集（无配置时用最新规则 + 默认必填）；未知必填 id 丢弃并在 configNotes 注明；显式请求未知 ruleVersion → 400。
- **A122 — 自动测评语义是我方提议（非规格书原文）。** 终态 Run（COMPLETED/STOPPED/FAILED，含断开导致的 FAILED）完成时自动测评一次：尽力而为（异常记日志，不破坏 Run 收尾）；同一 runId 已有测评则跳过；init-failure 的 FAILED 无执行数据，不自动测评（仅手动测评）。自动测评在终态转换后触发，此时 live runId 仍为该 Run，终态扫描指标可取到真实值。
- **A123 — 任务级汇总语义是我方提议（非规格书原文；与 P16 聚合一致）。** `GET /api/v1/test-tasks/{id}/evaluation`：verdict 取其 Runs 的测评结果——任一 failed → failed；无 failed、有 incomplete 或有未测评 Run → incomplete；全部 passed → passed；一个 Run 都无测评 → not_evaluated。每 Run 明细含 runId/evaluationId/verdict/counts/ruleVersion/createdAt；无测评的 Run 记 not_evaluated，不默认通过。任务 `outcome` 仍永不为 passed（A107 不变），测评 verdict 是独立字段。
- **A124 — 前端落点与交互模式是我方提议（非规格书原文；规格书未规定测评页布局）。** P02 的测评占位页（`/reports`）改为真实页，不新增顶级页面；三页签（测评结果 / 指标定义 / 规则版本），一个 Pinia store（加载/创建/更新/测评/任务汇总，加载失败保留旧列表、写失败抛错由视图 toast 透传）；沿用 P16 交互模式（AwTable 无单元格插槽，行选中 → 下方详情面板放操作按钮；测评/重评走 P01 Confirm 二次确认；列表空态明确“尚未测评”；状态/结果/数据完整性一律先算成展示字符串再进表，纯函数可单测）。任务级汇总为手动输入任务 ID 查询（未内嵌任务选择器）；无法判定项用警告色（AwStatusTag warning）标出并在详情行写明缺什么数据。
- **A125 — P17 的允许文件外增量（均 additive，P07/P09/P11/P14/P15/P16 先例）。** 任务单允许文件未覆盖全部接线点：`src/router.ts`（`/reports` 的 import 由 ReportsView 改为 EvaluationView，路由本身未动）；`src/test-helpers.ts`（fakeMetricDefinition/fakeEvaluationRule/fakeEvaluation）；`src/app/views.test.ts`（api mock 补 P17 方法 + 3 个测评页视图用例）；`src/app/router.test.ts` 与 `src/app/layout/layout.test.ts`（P02 占位断言改为真实页断言，P16 A115 同类）；`src/modules/evaluation/stores/evaluation.ts` 的 `verdictStatus`/`resultStatus` 返回类型为 StatusKind（AwStatusTag 要求，vue-tsc 强制）。
- **A126 — 构建产物 JS 2.03 MB（P16 时 2.01 MB）。** 增量来自测评页 + store（含 Element Plus 组件的更多引用）；>500 kB chunk 告警仍为 Element Plus 全量引入 + three.js，与 P01–P03 相同，未引入新依赖。分包/按需引入仍待后续阶段。

## P18 数据中心（2026-12-01 新增）
- **A127 — 数据中心存储与归档清单语义是我方提议（非规格书原文；§10 只给“定义采集、存储、索引、归档、保留、清理、导出、权限和审计”）。** 用户决定（A22）：继续文件 JSON。P18 采用：新建 `app/data_center_store.py`（DataCenterStore 协议 + JsonFileDataCenterStore，P12/P15/P16/P17 同款思路），基目录 `services/platform-api/data/data-center/`（`AW_HIL_DATA_CENTER_DIR` 可覆盖），集合 archive-policies/archives/export-jobs 各一子目录，每记录 `<id>.json`（`{"format": "aw-hil-data-center-file", "formatVersion": 1, "kind": ..., "record": {...}}`），原子写（tmp + os.replace），损坏文件列表跳过并告警、单条加载 400；导出载荷另存同目录 `<jobId>.payload`（save/load/delete_payload），不进 JSON 记录、不加载进内存；启动时全量读入内存，ready 作业丢载荷文件时启动自修复为 failed（原因“导出文件缺失”）。选择理由：归档/导出作业含载荷文件与保留期语义，与管理实体的纯记录语义不同；P17 测评 store 已有“每域一 store”的先例。归档记录是清单（manifest）：Run 的数据指针（Control/Trajectory/Event/Report）+ 每项大小 + sha256 校验和 + 保留截止（archivedAt + retentionDays）；不复制回放帧（帧仍在回放文件里，归档只做完整性锚点）。默认保留 90 天（策略可配 1–3650 天）。
- **A128 — 编目派生与分页是我方提议（非规格书原文；§10 只给九类与“索引”）。** 索引由各域现有文件现场派生，不重复复制原始数据：编目条目只存指针（source）与摘要（size/count/completeness），查询时现场计算，永不过期。九类来源：Scene=场景文件、Vehicle=车辆资源、Control=Run 历史/live 记录、Trajectory=回放归档、Sensor=传感器资源 + Run 的 BSM 汇总、Event=回放事件表、Log=审计日志、Metric=指标定义（最新版）、Report=测评记录。查询支持类别/项目/任务/Run/时间范围过滤 + 分页（默认 50、上限 200，P15 教训：归档数上百后全量列表响应变大，编目不可重蹈）。Run 记录与 run_history 仅存内存（P13），后端重启后丢失：重启后编目中 Control 类与无回放的 Run 关联链会消失，回放归档/测评记录/场景文件不受影响；关联链对重启后的 Run 以回放归档为事实来源回退。
- **A129 — 关联链缺失语义是我方提议（非规格书原文；§10 只给链路顺序）。** 链路顺序 Project→Task→Run→场景快照/算法版本/引擎版本/车辆/传感器/事件/指标→Evaluation→Report；每环节 status 为 present/missing，缺失写明原因（“无任务绑定该 Run”“Run 未绑定算法”“该 Run 尚未测评”等），不编造。Run 事实来源优先级：live 记录 > run_history > 回放归档；三者皆无且无测评记录 → 关联链不存在（404）。引擎版本：Run 记录无 engineVersion 字段时链路仍为 present，detail 写“引擎 demo（版本未记录）”。车辆/传感器取自场景快照（egoVehicle/sensors）；快照缺失时两环节一并缺失。Report 环节即测评记录本身（规则版本 + 结论），有测评才有报告。
- **A130 — 导出格式与上限是我方提议（非规格书原文；§10 只给“支持 JSON、CSV、场景、轨迹、指标、日志、PDF 导出，按 Run/任务/时间范围选择”）。** 七种格式：json（数据包：Run 记录/历史/回放摘要/测评/场景指针）、csv（编目表）、scenario（场景 JSON）、trajectory（CSV：runId/frameId/simTime/ego 位姿速度/npc 数）、metrics（CSV：指标/实测值/阈值/判定）、logs（JSON：事件 + 审计）、pdf（测评报告）。范围解析：runId 单 Run、taskId 取任务全部 runIds、from/to 按终态时间（历史 endedAt、回放 createdAt、测评 createdAt）过滤、三者皆无 = 全部终态 Run；无法解析的部分进 missing[]，不补造。行数上限 EXPORT_MAX_ROWS=10000（轨迹/指标/日志类超限截断并在 missing 注明）；导出作业文件保留 EXPORT_JOB_RETENTION_DAYS=30 天（清理目标）。PDF 只用标准库手写最小合法 PDF（无 reportlab/fpdf，不新装依赖）：WinAnsi Helvetica 只支持 ASCII，PDF 正文用英文与 ASCII 标识（指标 id、判定、规则版本），中文全量内容见 JSON 导出。导出文件带 traceId 与生成时间；下载头 X-Trace-Id 与 X-Export-Missing（缺失条数）。
- **A131 — 清理语义是我方提议（非规格书原文；§10 只给“归档、保留、清理”）。** 清理默认只返回影响汇总（dryRun，不执行）；confirm=true 才执行。执行时有运行中 Run（live 记录 RUNNING/PAUSED）→ 409；dryRun 预览不受此限。清理目标只两类：超出保留期的归档清单、过期（30 天）/失败的导出作业文件；永不删原始场景/回放/测评记录；“过期索引项”即过期导出作业（编目本身现场派生，无存储索引可删）。清理后返回删除数与释放字节数并记审计。
- **A132 — 数据中心权限映射是我方提议（非规格书原文；§8 只要求“后端必须校验权限”）。** 复用 P16 `_require_perm`：导出创建/归档/策略创建 = write（operator 可，viewer 403）；清理/删归档/删策略/删导出作业 = delete（仅 admin，operator/viewer 403）；读操作（总览/编目/关联链/列表/下载）不校验。每次导出/归档/清理/策略变更记审计（action `data-center.*`，entityType export-job/archive/archive-policy/data-center）。
- **A133 — 数据中心前端落点是我方提议（非规格书原文；规格书未规定数据中心页布局）。** 总规格 §8 的 8 个管理模块不含数据中心，§10 为跨领域能力；不新增顶级页面，数据中心作为 `/reports`（测评页）第四页签“数据中心”（`src/modules/data-center/` 新 store/视图/测试），与测评报告同页（导出含测评报告 PDF，归属合理）。六区：数据总览、编目查询、关联链、导出向导、归档策略/清单、清理；用 P01 设计系统组件，沿用 P16/P17 管理页交互模式（行选中 → 下方详情、删除/归档/清理走 P01 Confirm 二次确认、列表空态明确、状态/完整性先算成展示字符串再进表，纯函数可单测）。nav stageNote：reports 改为“P17 测评已实现；P18 数据中心已实现”，resources 去掉 P18 待实现尾巴。
- **A134 — P18 的允许文件外增量（均 additive，P07/P09/P11/P14/P15/P16/P17 先例）。** 任务单允许文件未覆盖全部接线点：`services/platform-api/app/replay_store.py`（`replay_summary` 补 eventCount 字段，供编目 Event 计数；list() 本来就全量加载记录，不新增 IO）；`services/platform-api/app/models.py`（ArchivePolicyCreate/ExportCreate/CleanupRequest）；`src/app/layout/nav.ts`（reports/resources 的 stageNote，见 A133）；`src/test-helpers.ts`（fakeCatalogEntry/fakeDataCenterOverview/fakeLineage/fakeArchivePolicy/fakeArchiveRecord/fakeExportJob/fakeCleanupResult）；`src/app/views.test.ts`（api mock 补 P18 方法 + 5 个数据中心页视图用例）；`src/modules/evaluation/views/EvaluationView.vue`（加第四页签挂 DataCenterView，路由本身未动）；`src/modules/data-center/stores/dataCenter.ts` 的 `fail()` 辅助（抛错并记 error，store 各方法共用）。
- **A135 — 构建产物 JS 2.08 MB（P17 时 2.03 MB）。** 增量来自数据中心页 + store；>500 kB chunk 告警仍为 Element Plus 全量引入 + three.js，与 P01–P03 相同，未引入新依赖。分包/按需引入仍待后续阶段。

## LiDAR 窗口专项变更（2026-12-02）
- **A136 — 用户授权的范围。** 用户明确要求将现有雷达窗口改为所附三维点云效果；截图标题和当前运行5174页面对应 `frontend/` React界面与 `backend/` 8001接口，本次在这一既有实现上改造，未替换框架、引入新依赖或修改 `apps/sim-workstation/` Vue工作站。总规格增补为V1.0.1 §21；不代表P19整阶段验收。
- **A137 — 显示与真实性。** 默认斜后方透视、深蓝背景、真实XYZ连续高度色带、已有 `car.glb` 通用车辆示意；车体非Tesla精确模型。道路、建筑、扫描环来自实际LiDAR返回，不画合成路面或随机点补密度。40/80/120m只是显示过滤；渲染点大小1–4px控制项和色带高度0–9m为实现选择，非传感器精度指标。原状态窗默认折叠可展开。
- **A138 — 有界数据与同步。** 后端单帧最多60000真实回波，原XYZ保留并追加独立强度与采集位姿元数据；前端最多120000点，仅采集位姿存在时累积250ms内最多3帧并使用CARLA世界变换补偿；缺少该信息用单帧。旧进程只提供XYZ时高度/距离可直接工作，强度选项禁用；不以距离/高度冒称真实强度。无数据不生成Demo点，3秒帧标识未变标过期，异常保留最后一帧并提示，断线清空。
- **A139 — 验证边界与运行状态。** 本机真实CARLA旧后端XYZ和新前端已用Chromium验证（1920×1080/1366×768，实际约3万点，帧号递增）；新后端强度/采集位姿通过9项实际函数测试，强度UI用隔离fixture验证，不称完整新后端端到端通过。8001旧后端进程未重启，以保留现有CARLA会话；新强度/位姿代码下次后端重启后生效。无新测评结果声明。实时服务自动写入的 `backend/data/platform_state.json` 不计为本次手工变更，也不回滚。

## LiDAR 场景叠加与挂载修复（2026-12-02，后续状态以此节为准）
- **A140 — 原有场景真值不能因3D改造丢失。** 用户指出道路/斑马线/行人/建筑不可见后，恢复已有OpenDRIVE和Actor真值三维叠加，使用独立WorldOverlay与纯坐标模块，不重新创建后端地图实体或算法输出。明确非感知，提供显示开关；二维道路数据采用地面近似。建筑仅增强真实返回点的色带/大小；没有接入或绘制CARLA环境对象包围盒，不能宣称完整楼体模型。
- **A141 — 部分扫描与静止合并。** 实测CARLA异步delta变化导致10Hz旋转LiDAR每测量未必完整一圈（实测约116°–313°），旧进程又无采集位姿，单帧显示可能缺建筑侧面。遵循§22严格静止条件允许旧XYZ500ms内最多3帧合并；有measurement_pose优先250ms配准，有限点数与标签保留，不做动态严格配准的虚假声明。
- **A142 — 实际错源根因。** 中途真实服务进程被外部重启、场景切换；主代理没有执行API/CARLA进程重启或切图。新版数据字段此时已在运行进程PID23444可见。确认无父LiDAR1144世界位置(0,0,2.4)，而ego1145约(99.38,-6.31)，其缓存被误当自车扫描；普通spawn仅创建camera，没有把connect阶段的LiDAR重挂到ego。后续通过既有POST /api/legacy/sensor使用当时全量五字段配置重建LiDAR，仅改变挂载保持实际参数；不改地图/车辆。最终只读测量与ego的水平偏差约0.006m，已修正当次会话来源。
- **A143 — 永久修复与加载边界。** 源码为普通与legacy spawn补reattach_runtime_sensors，参数化场景移除重复套件；无ego时pending，来源绑定sensor/parent/generation，清缓存并拒收旧回调。新增8项生命周期测试，与载荷9项共17项通过。当前进程PID23444尚未加载这次后续生命周期源码，当前挂载经API修好；下次重启加载永久修复，不能写成已实跑所有新生命周期分支。真实强度和采集位姿现在已有实际接口数据，但source ID字段在当前进程尚不可用，前端额外以采集位姿排除明显错源。

## Vue LiDAR 全量二进制管线（2026-12-02）

- **A144 — 用户授权范围与两套应用边界。** 本次按用户点名的 `apps/sim-workstation` simulation.ts/lidarView.ts优化Vue工作站与 `services/platform-api`，不把React5174/8001的三维叠加证据混为Vue性能证据。总规格V1.0.3 §23；新增WS是用户提出的管线变更的具体实现，不推进P19/P20/P21。
- **A145 — 独立二进制WS而非混入Run状态WS。** 原Run WS有状态JSON解析、控制与回放语义，独立 `/ws/v1/engine/carla/lidar` 复用同源代理能隔离大帧及生命周期，保留现有状态协议。48B头携带版本/点数/采集时间/实际sensor位姿，payload原样XYZI；sequence为连续测量编号，不能用CARLA世界tick差当作丢帧。旧REST按需保留历史样本，工作站不再调用该端点。
- **A146 — 全量点与内存边界。** 全量外部云预分配200000点、超容量增长，不slice/抽样；单pending、单in-flight及服务端最新缓存有界。WebSocket浏览器仍会为每条消息分配ArrayBuffer，客户端只建立Float32Array视图，随后一次native set到持久GPU上传数组；这是避免逐点对象与循环，不是物理零拷贝。CPU只解析48B头和固定数量元数据，未引入Worker；现有双Renderer保持，不改驾驶视口的已验收生命周期。正常源帧率/点大小/分辨率参数未降低。
- **A147 — 指标与慢端策略。** ACK表示CPU数组复制及renderer.render enqueue完成，不保证GPU已执行完成；界面明确“CPU提交·非GPU完成”。coalesced是同源已收到sequence之间跳过的过时测量，pending替换与拒帧独立统计；慢端主动跳过旧整帧是设计，不冒称无丢失。3秒无新数据为stale；源变化、错误/断线清云，CARLA断开不显示Demo。协议/生命周期测试复现并修复旧视口pending导致ACK卡流、错误重置序号残留、相同条件重新startRuntime不开流。
- **A148 — 性能证据边界与加载。** 隔离Chrome1920×1080+真实本地WS夹具120帧×126842点，源9.995Hz/接收10.021Hz，稳态FPS中位59.99、CPU enqueue P95=1.40ms/max2.10ms；完整点数与缓冲复用，0跳旧/替pending/拒帧/JS或GL错误，另250000点完整增长。夹具不是CARLA或整应用并发负载，不能仅凭点数断言显卡不是瓶颈或承诺任何机器都满足10ms。8000/Vue新管线需要对应服务加载新源码；未重启现有CARLA/8001会话。测试导入既有main模块产生的 `services/platform-api/data/` 保留，未删除运行数据。

## 双屏地图与真值对齐修复（2026-12-02）

- **A149 — 实测道路错位并非仅由视角造成。** 用户截图对应React链路。解析OpenDRIVE后未将world Y转换为CARLA的负Y，bbox裁剪也用错符号；226个车道中心点对照CARLA，旧误差中位105.0974m，转换后最大约0.00001266m（解析浮点差，不是传感器精度）。另右侧三车道总宽10.5m原被t_bounds缩为3.5m，已修。根规格V1.0.4 §24。
- **A150 — 原生斑马线顺序为数据边界。** Town10HD_Opt实际80点=16个闭合环，每环4角加重复首点。旧全局端边贪心配对破坏分组；改先按原顺序拆环、再范围筛。原生数据已为CARLA坐标，不翻Y。API成功返回空数组时不再回退到mesh位置不同的xodr对象。新近车横向斑马线fwd约6.95–9.62m、远横向42.35–44.97m、右侧纵向约15–39.26m，取自只读快照。
- **A151 — 点云、地图与Actor的显示锚点。** 真实measurement_pose是sensor完整世界位姿，投到当前ego时不能再加mount.z。旧帧在ego移动时也重投影，静止pose不重复更新。map保持捕获平面假设后用目标fullpose；Actor新增local bbox center/rotation/extent，避免拿origin当框底并重复加半高。缺采集位姿旧接口只用GET-time ego与mount作近似，绝不补造capture元数据；新增status frame_id/simulation_time来自同一个world snapshot，不与camera/LiDAR声称全帧同步。
- **A152 — 灯头及相机实参。** 实测TrafficLight1130杆原点与前方悬挂头横向可差约9.3m；get_light_boxes为world位置，不能再次乘Actor transform。近灯头相对ego约(fwd26.80,right0.11,up5.15)，旧固定2.8m菱形已替换为真实尺寸盒；无能力保留明确origin示意。灯态来自Actor state，非每灯泡独立语义，且未与RGB帧锁。相机1208实参2560×1440/hFOV90，mount后6.5m高2.8m俯角14°；已替换右侧默认写死的高机位。左屏object-fit:cover与左右画幅仍可能不同，空间对齐不等于逐像素画面一致。通用车体继续标示意。
- **A153 — 只读证据与加载边界。** `world-snapshot.json`保存Town10HD_Opt/frame1374762实际世界真值（75路面/551标线/6斑马线/10Actor/12真实灯头），无LiDAR返回；矩阵fixture1302741配数学probe仅用于离线验证，截图均有标签。测试未listen/spawn/tick/改设置/控制，未启动或重启8001、CARLA。源码需对应React后端/前端加载才生效，未把静态预览说成当前实时界面已验收；P19门禁不变。

## 连接保留当前场景（2026-12-02）

- **A154 — 同地图换出生点的实测原因。** 操作队列多次记录connect后执行“连接后自动同步场景”：15:14自车1284约(−113.65,−14.28)，15:16自车1295约(−44.98,114.96)，地图均Town10HD_Opt。前端connect原来无条件提交scenario/run，run_parameterized_scenario销毁自车后重选出生点，导致用户感到地图反复改变。已删除连接附带场景生成，手动生成入口保留；首次实际状态前不自动连接，健康已有连接不发冗余POST。
- **A155 — 运行态与源码边界。** 当前仅React8001/5174与CARLA2000服务，未发现Vue8000竞争。排查期间CARLA PID37376变为34032、后端42860变为49768，属于本代理工具之外的重启；其后实际世界车辆消失并出现destroyed actor错误，之后状态又恢复ego26。不能把所有变化都归因于前端或宣称长时稳定。根代理本轮仅只读状态/进程/CARLA getter，没有重启或生成场景。Vite已实际提供新前端源码；后端新增幂等保护源文件需相应进程加载，未为生效强制重启当前会话。

## 仿真页面传感器遥测与事件时间轴（2026-12-02）

- **A156 — 用户图像作为布局参考。** 用户明确要求把传感器数据加入当前双屏仿真页面，授权范围为React `frontend/`、FastAPI `backend/` 六卡观察区和现有事件时间轴；总规格V1.0.6 §26。参考图里的126842点、检测置信度、RTK、HDOP、毫米波频段、超声波距离和CPU/GPU占用都不是本机实测，不复制为业务数据。浏览器fixture中出现的示例数值仅用于有明确标签的隔离验证。
- **A157 — 实际能力与状态。** 源码把既有Radar/GNSS/IMU空回调替换为有界测量摘要，Camera在编码节流前计回调Hz，LiDAR复用现有采样循环统计16桶。当前实际配置Camera/LiDAR/GNSS已启用，Radar/IMU未启用，Ultrasonic未实现；本次不自动启用、重挂或新增传感器。Camera没有图像检测，GNSS没有RTK/HDOP，Radar数据是测量回波，不能冒充已分类跟踪对象。不同传感器独立采集时刻可查看，不保证与状态/RGB/LiDAR严格同帧。
- **A158 — 新旧服务加载边界。** 本次只读GET确认当前8001 `legacy/status` connected=true、Town10HD_Opt、自车26、无sensor_telemetry，新GET `/api/sensors/telemetry`仍404；5174已提供包含SensorTelemetryPanel的新main源码。当前页面可显示新观察区及“等待后端遥测”，真实数值需后端下次加载新增回调并收到测量。本次未为生效重启后台/CARLA、切图、生成场景、tick、操作车辆或改传感器；没有把源码完成、隔离测试或Vite热更新写成实时六传感器已接入。现有运行持久化数据未回滚。
- **A159 — 实时性与证据边界。** 页面复用现有状态WS，不新增点云/图像/遥测轮询；后端只保存每类最新小摘要、64个单调时钟到达点、最多32条Radar回波，既有LiDAR循环顺手统计，不重复解码/遍历。3秒无测量标过期，前端performance.now可在无新WS消息时持续老化，断线/停用/换源清旧值。11项前端摘要测试、76项后端相关测试、14组隔离浏览器检查及构建通过，不能据此声称真实CARLA新回调已端到端验收或性能达标。

## CARLA 稳定性诊断与软件修复（2026-12-03）

- **A160 — 授权与因果边界。** 用户在“为什么carla经常不稳定”的只读诊断后要求“如何真正的做修复”，本轮实施总规格V1.0.7 §27的状态隔离/健康恢复/大JSON响应修复并安全加载。昨晚20:01 Windows记录ucrtbase.dll/0xc0000409原生崩溃，较早GPUCrash为D3D12 DEVICE_REMOVED/HUNG且部分属旧驱动，不可混为同一个已查明根因。当前Intel Arc 130T+Epic高GPU负载是实测，不能声称显卡必无瓶颈；旧14300条目没有活动线程，不能当作两引擎争用证据。当前只有8001/5174控制链路，未发现Vue8000同时控制。
- **A161 — 有界隔离与观测。** WS及/api/status、legacy/status复用一项后台采集任务，ASGI循环不直接做CARLA同步RPC。过期保留最后连接观测并显式标stale，初始connected=None；每次读旧缓存累加真实sensor/connection-health年龄，不能重复发送后冒充新帧。WS控制全进程单槽、无排队，超时结果未知且槽在原生调用返回前不释放。3次连续失败才允许恢复，帧停滞仅报告，非自动tick/切图/重建；缓存与native调用有界不能保证持GIL原生调用或进程崩溃被线程隔离。
- **A162 — 大JSON为独立实测阻塞。** FastAPI0.115.6在线程池路由返回dict后，会在事件循环jsonable_encoder递归处理；本次/api/lidar和road改为sync wrapper内标准json.dumps生成Response，保留域函数dict和旧测试、API结构/精度/点数。隔离60000点/60000强度两路径各6次、逐字节与SHA256相同，响应1410052B；最新对照大响应中位586.66→104.92ms、并发health中位493.78→89.43ms。绝对耗时随主机负载变化，不能作所有机器验收标准；当前React仍为JSON轮询，不冒称已采用Vue全量二进制链路。
- **A163 — 实际加载与会话身份。** 本轮两次只重载8001业务后台（20844→1644→7772），CARLA PID12344始终保留；使用明确manifest逐个验证world1569278665705814404、ego26、camera32、lidar31、gnss29、collision27的type/parent/alive/实际attributes及持久化配置再接管已有listener，0load_world/0spawn/0destroy/0settings/tick/驾驶控制。第一次加载前外部相机30已变32/2560×1440@15/fov90，本轮捕获并保留最新真实配置；不猜测操作者、不沿用旧清单。原运行文件先备份，不回滚外部配置。接管失败禁止自动创建替代场景。后台重载有短暂断流，非传感器一直无中断承诺。
- **A164 — 证据与剩余能力。** 103后端相关、48前端数据/渲染测试，22组隔离浏览器检查（连接8/传感器14）与构建通过，隔离网络10组证明7WS单collector、挂起3秒以上API/心跳响应及任务回收。真实最终8GET状态中位284.49/max607.14ms、health中位353.135/max523.84ms，全部无错；世界frame591278→591365，点云24169点/强度同数且source匹配，5次WS ping77.62–187.61ms。先前4GET基线有4350ms，但相机已外部切至2K、背景负载可变，不能算严格等负载提升倍数。这些是短时验证，GPU驱动/D3D12长时崩溃、视频空帧生成器占线程槽及H264多消费者共享消费队列仍待专项处理，不声明P19/P21通过。

## 传感器空态及误报过期修正（2026-12-03）

- **A165 — 截图空值与颜色含义。** 用户询问“为什么这些数据没有？为什么会出现黄色的数据？”。Radar/IMU实际enabled=false、无测量，Ultrasonic无实现，不自动启用/创建或补数；黄色表示显示读数年龄达到3秒，不等于物体危险或整个引擎必已崩溃。总规格V1.0.8 §28针对上一轮缓存接线的观测延迟修正。
- **A166 — 双节拍导致误黄的实测证据。** /api/status旧摘要age2875/2891ms、world593548、sensor593545；紧接独立callback摘要age79/141ms、sensor593572+且live。world collector2秒与WS2秒叠加使正常测量也可能在下次发送前变黄。修为每次HTTP/WS缓存读取时，使用纯本地runtime/health/source检查后覆盖最新callback摘要，慢RPC采集与2秒WS节奏保持，3秒门槛不变、不伪造received_at。摘要读取错误明确fault。
- **A167 — 加载与回归。** 106相关后端测试通过（新增世界stale而测量live、真停更转stale、overlay错误及无runtime/RPC探测），浏览器14组与构建通过。业务后台7772→29208经原manifest安全重载，CARLA PID12344/world1569278665705814404/ego26/camera32/lidar31/gnss29/collision27保留，未启用Radar/IMU。7条真实WS消息全部启用sensor为live、最大age375ms且帧号推进；world自身仍可独立过期，网络/回调真停更仍告警，不据短测承诺永无黄色。

## 六类传感器与Camera真实检测补齐（2026-12-03）

- **A168 — 本轮用户授权范围。** 用户明确要求“完整补齐”，授权Radar/IMU启用、超声近距适配、真实Camera检测及按周期的新鲜度提示，对应总规格V1.0.9 §29；准许必要的numpy2.2.6/onnxruntime1.23.2及官方YOLOX Nano ONNX模型。实现完整与实时现场验收分开，不造Actor真值检测。
- **A169 — 模型来源与输出限制。** Megvii官方0.1.1rc0 YOLOX Nano COCO，Apache-2.0，SHA256=c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d。真实单图验证car confidence0.772068；此为模型预测，未标定为认证概率，非道路感知精度验收。仅RGB模型没有metric depth，distance_m=null。416×416输入仅推理letterbox，源Camera2560×1440@15不变。
- **A170 — 近距近似及未通过门槛。** 实际world.cast_ray六向每向3束，从车体实际bbox/mount/fullpose得到0.2–5m范围几何结果。名称明确为近距射线/超声近似，不含声速传播、材质反射、多径。单worker18射线3018.65ms，六worker样本1827.26ms约0.547Hz，远低于目标5Hz，实测性能未达标；配置5Hz不是测得5Hz。优化后必须重测，不能只更新状态或放宽延迟阈值。
- **A171 — 新鲜度是观测指标。** 延迟max(3配置周期,500ms)、停止max(10周期,1500ms)，配置未知则标明未知并兼容原门槛。measured_hz下降不放宽阈值；检测age包含输入排队和推理时间，不能重写received_at冒充实时。约250ms轻量WS与旧state按source/序号防倒灌，Camera采集年龄、推理耗时和页面更新年龄分别显示。
- **A172 — 新world加载和实测边界。** 原CARLA退出使旧world1569278665705814404场景丢失；新CARLA13404/world13359419336507122940恢复ego26/camera32/lidar28/radar29/gnss30/imu31/collision27，同数字不表示同一旧Actor。live-runtime 5样本connected=true、world37960→38032，五原生传感器parent26且live；近距0.44Hz/stale未达5Hz。检测API frame38045真实car0.774147及精确JPEG成立；但旧live-page renderedDetectionBoxes=0/等待图，旧预览现场失败不能标完成。后台22784(launcher15616)之后按driving-view新manifest接管相同新world，最终主页面持续效果另测。

## 驾驶主画面及读数精简（2026-12-03）

- **A173 — 最新授权覆盖旧展示。** 用户要求删除主双屏底部六卡/时间轴/footer、旧左侧标题/快捷dock及独立检测预览，只留方向盘/速度/纵向加速度/车身航向角；总规格V1.0.10 §30替代§26/29相关布局要求，属于已授权展示变化。原传感器能力与接口继续存在，不因主页面精简而关闭传感器或降低源Hz。
- **A174 — 可读节拍与失效分开。** HUD500ms采样，速度1位/IMU x2位/ego yaw1位固定小数；独立100ms判断来源、连接和过期。速度/yaw取world snapshot且有自身3秒限制，IMU按自己配置时钟；任一通道新鲜不能替另一通道续命。未接入值/旧源/过期用--，静止0和负纵向加速度合法。旧卡删除后端接收距今/帧号正文，不改测量时间戳或通过隐藏错误稳定数字；当前主页面不挂载其它卡片，旧组件复用时的1秒数值展示节拍仍需另验。
- **A175 — 道路检测范围及同帧主画面。** 真实最佳COCO预测仅person/bicycle/car/motorcycle/bus/truck/traffic light/stop sign通过白名单，category/display_label为附加说明；unsupported预测不改成道路次选或通用障碍。没有cone/barrier能力、traffic light框不等于灯色识别。原尺寸JPEG与请求时保存的同源同帧bbox配对，一个inflight+一个最新pending；同源新frame不取消当前fetch，4张/0.8秒ring仍有界，断源/过期清图并恢复恰好一条既有视频。
- **A176 — GNSS小经纬度来自地图参考。** 当前实际Town10HD_Opt OpenDRIVE geoReference +proj=tmerc、lat_0=0/lon_0=0；world原点为0°/0°，ego约(99.384415,−6.305728)m转换lon0.000893°/lat−0.000057°。不是实际城市地理测绘或RTK，不静默填换经纬度；真实位置需要正确地理参考与标定地图。
- **A177 — §30证据与未通过项。** 159后端、42遥测+33LiDAR=75前端及生产构建通过；新10主画面+6HUD浏览器组为fixtures。当前真实live-main第一次出现frame49798原2K JPEG/car框76%，但前27次ready=false、4个404，世界过期时速度/yaw为--，不能据此写持续稳定。近距5Hz、领域算法精度、声学物理及GPU长时稳定性仍未验收；主代理最终live新截图段待补。


- **A178 — 最终展示与现场边界。** §30最终后台23184保留同world/ego/sensors，时间行/底部/独立预览已删除，HUD500ms可读采样；纯内存车辆快摘要不重写真实捕获时间。图片12张/2秒有界，latest=1同响应绑定实际检测元数据，前端不把不同帧图框相配。最终4图请求均200，4个实际frame成功显示，但35次观察仅7次ready、速度/yaw仍可能因真实世界过期为--、右LiDAR截图等待；这些是持续性能限制，不把UI功能实现等同全系统实时性通过。

## 显示连续性与左上驾驶HUD（2026-12-03）

- **A179 — 最新连续性授权覆盖旧清空规则。** 用户澄清六卡保留、删除接收距今跳动行，要求不反复变--；总规格V1.0.12 §31允许同源保留最后真实值/已解码图，但必须标延迟/离线，实际换源清理。前次A173/A174/A175中的六卡删除和过期清图/清数展示规则被替代；真实性和底层新鲜度不变。
- **A180 — 方向盘及指标布局。** 用户要求指标左上与接近实车的转动方向盘；三辐SVG仅为示意，控制steer±1映射显示±135°，正值顺时针右转。优先CARLA客户端最近tick控制缓存，非同帧机械角测量，无能力显示本地控制示意，不冒称发送成功或已执行。
- **A181 — 顶栏状态来源。** 业务快照3秒旧与实际引擎健康分开，快通道新增engine_health使用原TCP/RPC/world门槛；慢/重复包不刷新观测年龄。原生摘要generation可防同Actor数字复用串源。后台契约与172项回归通过，现场加载未完成前不能声称顶栏修复已生效。
- **A182 — 视频与现场证据边界。** 手机录像0/9秒黄绿切换明确，现成298帧ROI/16采样未见黑屏或HUD--，不能由透视变动推断DOM重排。真实前端33.76秒90观察中首值后0次--、首图后0次缺图/过期旧框，20个原2K图帧；短测证明保留逻辑，非持续实时性保证。
- **A183 — 后台加载被自动工具策略拒绝。** 显式manifest已刷新且身份不变；仅业务进程重载命令被拒绝blocked by policy，无具体理由且未执行，未绕过。实机API仍23184/CARLA13404，WS无新health/control字段；后台新增健康/真实转向回读及原生generation须后续实际加载核验。前端热更新已生效。近距0.2–0.4Hz和其它真实迟滞继续如实提示。

## 后台真实迟滞与后续展示授权（2026-12-03）

- **A184 — 批准实施边界。** 用户在明确方案后要求“开始修复，并测试”；§32允许拆快自车与慢整包、隔离直播编码、WS有界背压、轻health/诊断和性能测试，仍不允许切图/重建Actor、降原质量/点数/源Hz或把GPU/原生吞吐未验写为根治。
- **A185 — 真实组件集成与主服务部署分开。** 224后端相关测试及独立真实getter/双WS组件验证通过，60.86秒接收ageP95 219.8ms/health25.6ms；快消息间隔515ms未达350目标，原8001仍旧API23184，不能将临时进程结果当整服务验收。近距5Hz仍未通过。旧ego26/camera32在后续测试启动前已不存在，源保护拒绝旧manifest；新既有34/42及传感器36–39/collision35只读重新捕获，未由本轮测试创建。
- **A186 — 中性页面范围。** §33去页面可见引擎品牌和纯装饰其它软件称谓，保留内部source/model/map value与依赖许可证；真实相机贴图仍可能有车牌文字，不修改像素冒充原图，不宣称商业/法律授权审查完成。
- **A187 — 自车过滤真实性。** §34只用当前ego真实bbox与rigid相机外参排除匹配车辆预测，不用Actor真值生成框；源/几何版本保护。当前2→1真实配套图离线过滤成立，场景其它车/行人/灯保留；完全重叠/元数据不可验证不猜。主服务未加载前不能说本车框现场已消失。
- **A188 — 三次连接探测确认覆盖旧展示限制。** §35明确连续三次独立RPC失败后才改顶栏，首次三次失败也异常；已有成功后一两次失败维持。原始health/status及时保留hover，不能由UI timer、重复包或世界业务age累加失败；源世界变更清状态。后端rpc_observation_sequence/last_rpc_ok可追踪真实probe，不改变重连逻辑。
- **A189 — 更新延迟的测量口径。** §36授权六卡中性延迟3秒采样替状态颜色/更新中计数，测量数字仍1秒。现age+已知delivery+browserelapsed是后端接收至页面的可测年龄，不含未测采集传输/网络send；原生platform_timestamp实测非Unix，未验证统一时钟前不硬编码偏置或冒称完整端到端。离线/故障/关闭不造低延迟，来源变化清旧值。
- **A190 — 限定回归与资源。** worker hang/deadline/parentdeath、H264关键帧与慢订阅、可靠ack/慢连接、episode/组包竞争及旧帧不续命均有聚焦回归；没有改变当前真实世界来制造测试场景。临时network服务和fixture子进程均回收，原API/引擎保持。完整30分钟及硬件双视频消费者需加载后补验。

## 点云展示与车模保留（2026-12-03）

- **A191 — 最终车模要求。** 用户要求点云视觉优化后纠正车模型不能消失，§38覆盖§37仅留方向参考的对应实现。复用原内置car.glb及fallback，低饱和.78透明，默认远斜俯视降低画面占比；不是移除车辆或伪造扫描回波。无bbox的4.7m为明确示意，有bbox按真实中心/尺寸/旋转拟合，不冒称实际Tesla精确外观。
- **A192 — 顶栏与辅助展示。** 顶部只保留连接徽标，三失败规则和功能配置/诊断不变；点云保持实际数据，地图/Actor仍默认显示但弱化填色与标签。详细设置临时展开在右上，不遮当前自车投影；相机实参入口独立于默认点云视角，不再宣称默认左右逐像素一致。
- **A193 — 本轮验收边界。** 131前端测试/构建、8完整页面+8renderer+4矩阵+2真值浏览器通过，实际两尺寸GET/WS只读确认车模/点云/单徽标/无错。源数据录制帧与当前实时截图分开，40/80/120m显示过滤点数差不等于降传感器点数。无需后台重载，本轮视觉已热更新；原后台迟滞/自车检测排除未加载的旧边界不由此自动完成。

## 参考图白色SUV示意模型（2026-12-03）

- **A194 — 图片外形替换授权。** 用户提供白色传感器SUV图片，要求替换旧车模；总规格V1.0.15 §39覆盖A191旧car.glb/灰色透明材质的实现。图片不是可加载的原始三维资产，采用现有Three.js制作原创无品牌SUV示意，不冒称精确重建、实际仿真车辆外观或物理传感器模型。
- **A195 — 示意比例与测量边界。** 真实bbox轮廓仍使用原测量；SUV底盘在实测宽长范围内统一缩放、底部按完整bbox姿态对齐，允许示意车顶/雷达高于真实轿车bbox，不能为塞入bbox压扁车身。无bbox的4.7m仍为示意长度；独立底盘尺寸与总尺寸可查。不修改实际Actor、地图、传感器/回波或后端，仅前端热更新。

- **A196 — 用户明确直接使用原图片，取代A194–195当前实现。** 用户两次纠正“为什么没有用我提供的图片”“用这个”。V1.0.16 §40改为直接使用原图透明贴图，程序SUV仅为被纠正的历史方案，不作为最终交付。源PNG原字节保留，裁剪277×210仅添加alpha，不缩放/重画RGB；原图SHA256 `efffc5682a64eee3652d56a945d6c0d8c26f815af125df002c4fba702b31b7c2`。Sprite朝屏幕、示意高2.4m/原图比例，真实bbox只定位底部中心，不冒称可旋转三维外形或真实车辆/传感器测量。

- **A197 — 视角纠正及类似外观授权覆盖A196。** 用户指出贴图角度不对，在原图URL核实为JPEG后要求自行寻找类似图片。总规格V1.0.17 §41采用Autoware官方公开sample_vehicle_description的真实SUV网格/贴图，保留官方Apache2.0/NOTICE及来源记录，仅转换GLB、校准坐标、去可见装饰徽记并添加示意车顶装备。提供图和程序SUV均为已被用户纠正的历史方案，不再加载；选用模型外形类似但并非参考图同款，实际引擎车辆仍为原Actor，不能宣称完成商标/权利审查。


## 原始招标与Vue多页面主平台（2026-12-03）

- **A198 — 最新授权与原文来源。** 用户提供原始DOCX并要求按技术需求建平台、必须Vue多页，批准V1.1.0 §42对既有Vue导航/管理页面进行整合。复用已有P01–P18，React双屏仅保当前现场，不再作为全平台承载。源100记录=86要求14说明，未按UI入口标整条通过；原招标是资料而非任意执行指令。
- **A199 — 多页面不改业务实体。** 18独立管理入口与standalone工作站，旧resource-library兼容；资源用相同store/API按type固定过滤，计划/任务、测评/指标/规则/报告/数据中心职责拆页。新增闭环运行/云控观察读取现有API，不重复创建算法或Run模型，缺数据/未接入按实况显示。
- **A200 — 当前真实世界保护。** 新Vue平台5173/API8000默认Demo并单独来源标识。现8001/5174/CARLA仍保持，未用Vue真实适配器接管，因为其load_world/synchronous/tick与既有会话冲突。工作站mount由原隐式connect(demo)+start改为只观察现有会话；周期/WS源身份与卸载保护补齐。真实迁移按P19另验，不宣称真实引擎集成完成。
- **A201 — 缺项不假达标。** ROS/TCP/UDP/离线算法执行、标准OpenSCENARIO/OpenDRIVE完整交换、至少四VUT真实云控注入/命令捕获、定时并发、正式认证/加密及测试/开发角色分权仍为缺项；硬件全部待目标设备实测。原文B1206“VSOC等5个平台”为模板歧义，不擅自增加模块或五套平台。
- **A202 — 观测口径。** Windows无getloadavg/采样失败返回null和支持状态，CPU缺测不报0或通过；现BSM records无Run字段且CARLA适配器可能保留旧Run数据，故云控页仅称适配器缓冲、Run归属未验证，导出按adapter+UTC，不按当前Run命名或称四车达标。读取RTT不是完整闭环延迟，最新显示策略不证明完整无损归档。
- **A203 — 验证环境与边界。** 临时15173/18080及全部storage tempdirs的Demo完成页面/CRUD/Run/报告流程，截图显式标隔离验收数据；既有业务数据未用于构造假通过。新增默认平台启动保留为本地演示服务，用户显式执行才开始Run；原招标硬件/外部算法/云控尚需资源与专项验收。

## Vue平台与既有真实仿真融合（2026-12-04）

- **A204 — 用户最新融合授权覆盖A200的UI分离边界。** 用户指出昨天真实引擎与Vue平台分离并要求同一平台；总规格V1.1.1 §43批准原生Vue实时模块、统一导航/状态/真实车辆显式控制。Vue5173通过同源代理复用既有8001，不嵌React/iframe或依赖5174。管理业务8000仍复用原实体/API，不凭UI融合制造真实Run/测评归属。
- **A205 — 世界所有权保持。** 页面挂载/导航/刷新只订阅及GET，不connect/spawn/load_world/tick；不调用8000旧真实适配器接管当前世界。当前Town10HD_Opt、ego34、camera42、sensors36–39/collision35及相机安装/分辨率前后核验；原API23184/引擎13404保留。手动/自动驾驶只在显式点击后执行，测试使用隔离mock，未实际控制现场车辆。
- **A206 — 已有显示与传输限制保留。** Vue复用原真实检测缓存图/配套框、六卡1秒读数/3秒中性延迟、Three原全姿态/真值辅助/SUV GLB及许可证。仍是8001既有JSON点云契约及原60000单帧兼容上限；本轮不是二进制全量点管线或完整延迟治理。旧后台未加载的自车排除/健康/转向回读、近距5Hz和长期吞吐不能标已生效。
- **A207 — 冷启动未完成原因。** 统一启动脚本的自动改写被安全审查拒绝（blocked by policy，未给具体原因），未执行或绕过；当前Vue原生真实页正常使用已运行8001。start_all.bat仍是旧8000/Vue生命周期，不宣称统一冷启动/自动世界恢复已交付；README和报告明确此边界。原草稿编辑迁到/scenario-editor，Demo Run迁到/demo-run-control，均不自动改变现有真实世界。
- **A208 — 验证口径。** 全量Vue713/713、类型检查/生产构建及独立LiDAR11组renderer/6组组件通过；真实浏览器仅GET/HEAD、WS仅收，记录两尺寸、同源身份/节拍/导航释放。开发中HMR空状态样本与干净浏览器通过样本分别保留，未放宽源保护消除记录。不据短测宣称P19/P21或全招标通过。

## 技术评分设计驱动的CARLA重构（2026-12-04）

- **A209 — 用户本轮重构与冲突裁决。** 用户明确以新Word技术设计重构并指定CARLA，且明确保留图9冲突处的既有真实性/画质要求；另确认29指标/8必过项、执行类4项。新文档响应表的“全部满足”是目标和投标表述，不转写为本仓库验收结果。源SHA与56条映射、20图在`docs/technical-design/2026-12-04/`。
- **A210 — 单一世界所有者与观察边界。** 8000保留唯一业务Task/Run/测评主数据，8001为真实CARLA适配网关；旧8000 CARLAAdapter会load_world，不能用于认领现有8001世界。R01仅只读会话契约，不自动绑定Run、切图、spawn、tick或改变时钟。observe=true不等于执行接入；其余五执行能力false。
- **A211 — 指标与真实性。** 现有29指标中execution4项而非新Word写的3项，用户已裁决保留；缺失数据不默认通过。当前S640在线短测约2Hz，不能代表设计20Hz闭环、推理实时性或完整HIL验收。近距射线仍为超声近似，原始记录留存、硬件、ROS和14DOF等需后续专验。
- **A212 — R01部署阻断与当前服务状态。** 8000/8001停止后的新版启动被自动安全审批拒绝（blocked by policy，未给具体原因）；未重试或换工具。原CARLA13404保留，manifest记录world13359419336507122940/ego34/camera42/sensors36–39/collision35。当前业务服务无监听；需用户按`manual-recovery.md`恢复后再做现场核验，不能把257/163/724软件测试写成已上线。硬件/算法首批目标信息亦尚待用户补充。
- **A213 — R02离线继续边界。** 用户要求继续后实施R02a/b软件切片，未重试策略拒绝的启动动作。目标显式demo/carla-gateway；旧缺值保持null/legacy，不推断真实。CARLA目标预检失败不能调用Demo、创建假执行ID或挂旧快照/回放/模拟测评。8000业务与8001唯一CARLA所有者仍是目标职责，实际生产Run链未接通。
- **A214 — 候选与执行分开。** scene/完整algorithm/gateway按深拷贝与统一hash冻结；原来缺失部分不得在重试时自动补绑，旧算法版本无全量配置时拒绝。预检HTTP成功和单项通过不是执行就绪，executionReady仍false。算法参数/环境更新须版本化；测试fixture不是独立真实算法验证。
- **A215 — 未知结果控制权。** 未激活内核LEASED经确认才READY，单租约/fence/有界回执/实际写前guard。native超时、取消或fatal异常不证明调用结束，未知态保留所有权，后续显式对账前不自动释权/重试。管理adapter启动后异常或无效receipt也锁住新准入。该软件保证不等于所有旧HTTP/WS/AI/legacy入口已完成生产门禁。

## R02c执行适配与准备边界（2026-12-04）

- **A216 — 本次实际代码接线覆盖A213/A215旧软件边界。** 共享MutationGate已接旧HTTP/WS/AI/队列/场景/传感器/生命周期及有副作用的GET底层入口，真实CarlaRuntimeProvider和执行controller/service已接入bootstrap；platform原EngineManager与同一网关client接线。默认双端执行开关关闭，配置服务间密钥不代表现场验收，未启动新版进程。
- **A217 — 原生准备映射缺口。** 本切片保持SceneSnapshot 1.0，不擅自将kinematic/bicycle当CARLA native、不猜测环境/摩擦/噪声/轴距。地图目录Town01/03/05不含当前Town10HD_Opt。纯compiler缺测必须拒绝，默认collector不能用请求值填实测；已有规范化场景可能全部prepare阻断。补全的隔离profile正例只验证软件，后续需要原生场景模型及实测映射。
- **A218 — 确认态与幂等一致性。** initialize确认才READY、start确认才公开runId/RUNNING；申请与命令含已知拒绝均保ID/指纹回执。未知只GET对账，不能自动重POST、Demo fallback或新建owner。gate释放成功才清kernel lease；源/安全变化或真正native在途保有控制权。
- **A219 — 显式步进不是自动闭环。** 本轮external-step仅显式tick，使用真实frame/simulationTime；暂停帧变旧不等于断线，但新initialize须新鲜。TTL最多30秒、显式动作续期；READY后管理服务每10秒保活续期至启动/停止。活动租约过期后原持有者经身份/代次/在途核对可受限安全停止恢复原始参数并释放，禁止驾驶与续期；UNKNOWN/安全预占恢复仍未实现。算法快照绑定不代表插件执行，rawRecording/algorithmExecution仍false，总executionReady=false；20Hz、九类原始数据和硬件仍待后续。
- **A220 — 有界资源与部署现状。** admission256/command256/kernel每租约128，不淘汰ID，有效stop/release保留容量，满则拒绝。代码有进程内链路证据，无当前世界的执行证据。5173监听、8000/8001无监听、CARLA13404保留；既有自动启动审批拒绝不重试，A212手动恢复门禁保持。

## R02d实际恢复与原生基准（2026-12-04）

- **A221 — 本次启动结果覆盖A212/A220当时服务状态。** 用户本次明确要求自行启动后8001实际恢复成功，PID21224、同原世界与Actor/S640；8000启动及随后8001加载新闭环代码的重载再次被工具审批拒绝，命令未执行。健康8001保留首次恢复代码，R02d新接口未正式加载。工具只给blocked by policy，没有具体原因，不换工具绕过。
- **A222 — 原生变体覆盖A217准备缺口。** 新增carla-native-bind-existing/1.0复用原版本实体，以实测native配置约束+preserve-existing动态状态策略替代无法映射的归一化草稿默认值；旧1.0严格不变，不把mass校验声称全动力学精度。当前Town10捕获及70项prepare已现场只读通过、0写；仅表示场景可表达/核对，未进行真实执行。
- **A223 — 官方PID功能基准。** 已安装官方VehiclePIDController可在现venv直接导入，无需shapely/networkx（完整BasicAgent缺这两者，未安装）。基准以道路/Actor真值产生控制并受原租约provider核验，非外部AI；低速1–60步、路线歧义/逆向/错源拒绝，不能冒称完整驾驶安全或20Hz。
- **A224 — 页面职责。** 用户明确CARLA控制在CARLA页；工作站内嵌共享控制和Run，旧closed-loop仅兼容，不通过跳管理平台操作当前车辆。无新服务、重复Run或前端tick计时；页面打开/展开只读。

- **A225 — 管理故障与端口。** 用户500截图实为Vite代理无管理HTTP导致的空500；后8000被同gateway PID建立非HTTP监听。查出backend禁autopilot漏传tm_port及旧platform adapter硬编码8000两风险，代码显式统一默认8100并保留HTTP8000/8001；未通过真实TM关闭实验推断监听内部类型。代理只对连接错误503并有界等待，真实upstream500不改写。正常启动审批仍拒绝，代码修复不等于管理服务恢复。

- **A226 — 制动插件替换。** 按图10–11使用版本化子契约。当前进程内基准与 REST 使用车辆/Actor 真值，原始传感器和 ROS/子进程仍待接入。平台在新 Run 的版本绑定点切换，在线保存不会替换在途指令。外部返回值、强制保护与最终指令分别记录。

- **A227 — 上传文件格式。** 用户要求从 CARLA 页上传并运行新制动插件。本次选择无宿主导入的 WebAssembly，开发者可使用面板提供的 C 源码编译，也可使用能产生同一 ABI 的工具链。文件上限为 24 KiB，网关命令总上限为 64 KiB。管理服务保存完整版本，按需返回字节。离线试运行只依赖浏览器和工作站静态资源，正式执行依赖具备 Run 能力的网关及其已安装的 Node。50 ms 是判定超时的预算，前后端测试均未测量实物实时性。

- **A228 — 本机启动入口与旧会话迁移。** 用户要求 `start_all.bat` 一次处理全部服务，默认 CARLA，显式保留 Demo。旧观察网关占用 8000 的现场恢复已成功。已存在匹配来源的运行配置时保留其世界和传感器；新空地图等待用户选择自车。通过网关、管理服务及 Vue 的业务接口验证启动状态。

- **A229 — 外部算法连续推进边界。** 单一工作站动作授权同一 Run 的有界 1–60 步，包含首次制动采样。管理服务以真实确认帧和单调计时计算耗时，逐步核对租约并等待原子归档。在途结果未知只对账，停止意图优先于暂停。当前连续入口用于隔离场景与短测，跨任务调度、实时目标环境和长期运行仍独立验收。

- **A230 — 同锁回执与有界容量。** §65 将兼容网关的连续批次上限扩展为 240 步，保留旧网关能力和退出预留。回执确认可减少请求数量，真实吞吐仍按实测判定。短对照和扩展联测使用隔离无渲染 CARLA 与测试算法。真实用户算法、相机、高负载以及活动 Run 崩溃恢复另行验收。

- **A231 — 原生碰撞证据是稀疏观测。** §66 记录受管同步 Run 的正碰撞样本。原生碰撞传感器仅在事件发生时回调，暂无逐帧完整性证明。有效样本可确认违反零碰撞门槛。空事件、源缺失及未匹配帧保持不可判定，历史数据继续按原证据覆盖判定。

- **A232 — 原生路网生成边界。** §67 使用双向直道与六路段分岔路网在 CARLA 1.0 验证，含离屏相机和带原始归档的短 Run。OpenSCENARIO 剧本执行、完整路网兼容和长期渲染负载另行验收。管理端复核成功回执对应当前世界。网关重启后旧在途加载回执无法恢复。

- **A233 — 同机复验的资源边界。** 隔离实机每次只启动一个额外 CARLA，验证前后核对现场监听进程。试验过程观测到主机可用物理内存不足 2 GiB 时，停止隔离进程。该门槛用于保护当前工作站，生产性能仍按真实目标环境、50 ms 时限和验收条款判定。角色回归只验证本机既有角色约束，正式身份认证、传输加密和恢复演练独立验收。

- **A234 — 车道箭头的数据范围。** Town10HD_Opt 用 OpenDRIVE 具名 stencil 对象提供左右转向位置和朝向，当前按该已核实数据绘制。纹理中独有的标记、其他未核实 stencil 名称和路口拓扑均不能直接推导该车道的合法转向。

- **A235 — 人工交通规则覆盖。** 路口 23 的两条入道和出口经过原生地图、导向标线和车辆轨迹校对，使用 OpenDRIVE 原文摘要绑定适用地图版本。当地红灯右转例外未确认，越线只作待核对。会话结果保留最近一轮，重新连接时使用世界、自车和会话身份核对。既有平台日志有 300 条保留上限。人工接管专项计数与正式 Run 的指标分别出具。

- **A236 — 原生轮胎倍率和路面系数。** 现场 Model 3 使用 CARLA 1.0 Chaos 接触求解，原生轮胎摩擦力倍率 2.0、松油门发动机拖制 0.05。参数化场景的 0.1–0.9 请求当前未应用到道路碰撞物理材质。键盘释放油门时按原生车辆滑行，实际抓地与实车参数标定仍需独立验证。

- **A237 — 退役 Demo 仿真执行。** 用户确认删除 Demo 适配器、仿真模型、接口与专属测试。§71 替代 A228 及早期阶段中保留显式 Demo 启动的约定。旧 Run、回放及归档保留原来源，场景草稿继续独立编辑。新 Run 的执行来源统一为 `carla-gateway`。

- **A238 — 踏板回读与本地按键（2026-12-12）。** §72 的百分比按最近一次有效的归一化控制量四舍五入到整数，条长保留原始比例。回读描述仿真自车的控制状态，无法据此推断实体踏板行程或制动力。接管提示单独显示本地按键。同源离线或缺测保留末值，首次缺测显示「--」。[车辆与 HIL 评估](verification/vehicle-hil-readiness-2026-12-12.md) 仅列改造建议，未变更既有技术选型或验收条件。

- **A239 — 生产 HIL 时序证据（2026-12-12）。** 按 §73 从连续运行时序入手，复用 OpenDRIVE 实测脚本的逐步上限。管理端 `stepWallMs` 描述每次确认推进的墙钟耗时，`totalWallMs` 包含收尾。单批时序结果不能替代持续运行、传感器标定、硬件时钟或部署验收。本机资源保护只用于本次隔离验证。自动紧急制动为建议用例，实际被测件、周期、协议和阈值待确定。

- **A240 — 闭环通信复用与计时（2026-12-12）。** 按 §73.1 继续优化第一项。算法服务保活能力以实际 HTTP 响应为准，本机管理端对网关仅在单次连续推进内复用数字回环 HTTP。远端网关仍逐次建连。逐帧诊断默认关闭，隔离验证可用 `--trace-checkpoints` 开启。临时记录的计时与常规批次独立保留，超时步不剔除。此前孤立的 120 ms 确认延迟尚无直接原因证据。未授权对现场运行实例做重启或切换。

- **A241 — 连续推进调度（2026-12-12）。** §73.2 仅复用同一运行内的推进和算法通信工作线程。保留两次设置检查，首帧满制动采集沿用一次。隔离测试可启用 `--trace-advances`，按命令和回放帧核对各段计时。主机负载和 Windows 进程优先级仅作为环境信息。常规复验沿用默认调度，未调整现场服务或系统优先级。短批次通过不能推定持续实时性或传感器精度。

- **A242 — 过期清理及停车预留（2026-12-12）。** 依据 §65、§73.2，空闲清理只释放执行资源，世界归属和恢复门禁继续保留。进程命令账本只剩停车预留位时，无法准入的请求沿用 HTTP 503 `command_capacity`，不创建命令回执。管理端仅在命令 POST 收到完全匹配的容量拒绝时认定未准入。其他 503、响应缺失或格式不确定仍走只读对账。已准入的 ID 不淘汰，不自动重发。

- **A243 — 停车确认与回放复验（2026-12-12）。** §73.3 只并发读取已封存的日志，最多 8 个工作线程、每批 32 个文件。原始传感器归档开启时，参与控制的传感器须逐帧完整，未选中的低频相机保持其实际覆盖标识。已停车但发布或复核失败时保留停车确认，时序不通过。严格退出码仅用于显式要求时序的隔离验证。当前主机上带相机的道路复验多次触发 2 GiB 内存保护，保留该保护和原生相机检查，待资源充分的隔离环境验证。

- **A244 — 低速测试控制与归档时钟（2026-12-14）。** §73.4 沿用平台原加加速度评分和原生时钟容差。低速平滑控制仅用于隔离测试，未替换外部被测算法。尾帧即使不进入下一次推理也要核对，错时归档样本计为丢弃，低频流不推算缺失帧数。8 GiB 无渲染、15 GiB 离屏渲染为本机复验的启动预留，未作为产品验收条件。延后初始地图渲染仅在已确认归属的隔离世界可选，切图后不由测试程序强制恢复，必须回读确认。独立参考、真实相机与实物控制器仍缺证据。

- **A245 — 项目验收基线与连续确认（2026-12-14）。** 根据用户授权，在继承 §61–65 和 §73 的基础上增加[工程验收基线](verification/hil-production-baseline-v1.md)。首个参考功能暂定乘用车前向 AEB，范围限已列明的运行设计域。新增重复次数、独立参考和留出、误差与抖动、耐久等门槛属于项目工程要求，不代表行业统一限值。实物设备、接口、安全分析和参考记录缺失时维持阻塞。连续推进的回环连接限同任务、同一绑定与同批，保留每步鉴权、设置和耐久确认。当前软件候选 0/3 通过，未放行相机实测。

- **A246 — 分层归档与实时日志模式（2026-12-14）。** 按用户授权新增 `realtime-wal`，严格逐帧刷盘模式仍是默认和历史验收对照。WAL 记录先完整写入操作系统文件缓存，后台以有界批次同步，队列满、写入或同步失败即停止推进。只有同步、回读和停车边界核对完整后才发布回放。进程崩溃仅以已完整写入日志的管理端记录为恢复范围，断电、系统故障和原始传感器载荷另行验证。未停车 WAL 只保留核对材料，不自动续跑。实时模式不得套用严格模式的 20 Hz 通过结论，切换和恢复均按 Run 锁定。

- **A247 — 车辆动力学参数来源（2026-12-14）。** 按用户指定的七项顺序开展独立专项。原生设置和独立车型参考使用不同资源，不改变已有 Run、场景或控制。静态轮心距离限用于几何估算，重心设置不能推定真实离地高度，轮胎倍率不能替代道路 μ。摘要校验只核对内容一致性，原件、来源和标定结果另验。[操作与字段](vehicle-physics.md)。

- **A248 — 分段附着的证据边界（2026-12-14）。** 计划按 OpenDRIVE s 左闭右开切分，仅核对当前地图与轮心位置。相邻对照区不请求变更。触发器整车倍率、天气湿度和几何投影不计为物理材料实测。缺失接触、力和独立摩擦设备对照时阻塞。[现场记录](verification/road-adhesion-town10-2026-12-14.md)。

- **A249 — Chaos 物理信号边界（2026-12-14）。** 按用户要求准备隔离构建的逐轮材料、纵向力、轮载、滑移和物理时间回读。以发行调试信息锁定关键源码，未经验证的轮胎解算量只保存原始值。无接触、低速或时间分辨率不足分别处理。合成数据测试不代表真实引擎取证。[构建与验证记录](verification/chaos-wheels-2026-12-14.md)。

- **A250 — 隔离车辆动力学试验（2026-12-14）。** 用户授权补齐六项软件能力。原生档案仍只读，参数应用仅限新建隔离进程中的一次性车辆。采用 20 Hz 仿真步、从原触发时刻起的实测输入和独立参考对照。默认执行器系数、诊断激励、天气湿度、原点侧偏估计和前轮 API 读值不能直接用于签署实车或路面精度。外部资料摘要证明内容一致，采集与仪器独立性仍须取证。[使用与判定](vehicle-dynamics.md)。

- **UI-75（2026-12-14）** 用户明确选定桌面无后缀版，采用五项主导航，系统管理放入头像菜单。仅参考排版、配色和交互，不复制演示数值。未使用的 API 清理限定于 Vue 客户端和旧代理，保留服务端契约及历史读取。原有运行及接管仍在独立工作站显式执行。[回归记录](verification/workbench-2026-12-14.md)。

- **A251 — 隔离复验与转向激励（2026-12-14）。** 用户指定先单独跑完动力学再恢复 2000 工作站。原世界离线，恢复为新世界。诊断系数仅取同车型原始横向标定记录，限原生干路基线和相同物理回读。确定性重复和天气标签不能证明独立精度或实际附着。工程判据保持不变。[五批记录与边界](verification/vehicle-dynamics-retest-2026-12-14.md)。

- **A252 — 公开实测与空挡工况（2026-12-15）。** 用户要求主动查找网上实测并允许空闲后停机、试验后恢复新会话。区分空挡行驶阻力、D 挡能量回收及制动压力，按版本和工况标明适配条件。仅空挡隔离诊断启用由 TUM 道路数据拟合的车身纵向补偿，未经确认的单位和异车样本不进入正式评定。[使用与复算](verification/public-dynamics-2026-12-15/README.md)。

- **A253 — A–E 整改（2026-12-15）。** 以新任务书覆盖旧导航和单纯隔离试验的限制，真实世界只由仿真运行时写入。自建云控由本项目提供，伪造 BSM 只能进入隔离测试接口。用户允许确认无活动 Run 或接管后临时关闭引擎并恢复新会话。

- **A254 — 单车参数和故障边界（2026-12-15）。** 真实 Run 按 §76.2 可写入并恢复经车型匹配的版本化质量。1% 仅作事务诊断。两次一致的原生质量回读需独占全制动准备帧。八种故障只在隔离软件输入端注入，未改变现场默认配置。计划内锁停仍表示业务序列中断，故障核实与业务完成度分别判断。[试验说明](verification/single-b-2026-12-15/README.md)。

- **A255 — 四车试验边界（2026-12-15）。** 用户指定 B1140 优先，授权临时停机做四车验证并恢复新会话。四辆 VUT 指同场四个 CARLA 原生 Actor，签名由隔离网关代持。坐标为世界米制，时戳为仿真毫秒。延迟与断连分别模拟报文过期和单次未到达，另测云控进程真实中断及重启。步长 50 ms 和连续三帧恢复是内部试验参数。生产部署不能启用测试密钥或接收注入。[部署手册](cloud-fleet-deployment.md)与[试验边界](verification/cloud-fleet-2026-12-15/README.md)。

- **A256 — 统一运行时和 C 阶段边界（2026-12-15）。** 用户要求按架构图重构，并限定当前工作站保持在线、只读核验与离线测试。本轮不更换现场服务。运行时在同一进程复用写入门禁，单车绑定既有原生世界，四车仍需隔离空世界。两者可共用同一交通计划，现有两种冻结快照通过编译入口适配，不允许未经核验的模式切换。缺少电动两轮车、闯红灯、加塞、完整场景执行、物理标定与实物 ECU。HIL 仅做隔离信号接口验证。

- **A257 — 数据层首版（2026-12-15）。** 根据关系库、对象存储和统一时间线要求，使用 Python 自带 SQLite 与本地内容寻址文件保存已核验 Run 的关系索引和对象。原业务主数据、旧录制、网关原始包和云控审计保留。传感器大文件采用显式离线导入。未自动迁移现场数据，未对分布式存储、主从切换、备份恢复时限、长稳或硬件性能作结论。[操作与约束](run-deployment-migration.md)。
- **A258 — 双版本启动和自车恢复边界（2026-12-16）。** 启动器在加载 CARLA Python 模块前读取 2000 端口实际进程和 RPC 版本。只有引擎包、客户端 wheel、网关运行时和世界身份全部一致才复用。显式版本切换受现有 Run、租约、手控和未知进程门禁保护。首次空世界不自动选择车型；只有明确的上次已核实蓝图或 `--restore-ego model3|patrol` 才可走正式空世界创建回执。现场 0.9.16 Model 3 的五路传感器帧为接入证据，非精度、标定或生产验收证据。

- **A259 — 导航与首批归档拆分（2026-12-20 至 21）。** 用户确认保留当前五个业务组与折叠管理组，逐个核对历史入口，按已提交兼容方案保留功能与时限，另准修复 JSON 附件误判。阶段 0 尚有失败，用户授权先在 8001 进程内拆原始归档代码。旧路径、唯一写者、部署与全量上线门禁保持原样。未授权启动新服务、迁移历史数据或修改动力学判据。见[阶段 0 记录](verification/cluster-s0-2026-12-20/report.md)和[拆分范围](verification/cluster-s1-archive/scope.md)。

- **A260 — 四台设备和单独部署（2026-12-21）。** 用户追加要求按招标硬件分机开发，明确服务间通信和权限边界，更新 A259 的进程内限制。配置单第 5、14、21、25 行各一台，S1 承载平台及仿真，I1 算法及云控单列。C1 和 L1 为存储设备，落位取决于设备提供独立进程及私有卷的实际能力。AI 服务器 2U 与 4U 描述差异留待采购核实。没有新增物理主机、共享目录或现场启停授权。见[四台设备登记](verification/cluster-four-hosts/scope.md)和[部署边界](../deploy/cluster/README.md)。

- **A261 — 独立工程及推理归属（2026-12-21）。** 按用户给出的算法机分层示例和逐服务独立交付要求，将已有相机推理与模型归入 I1。S1 保留仿真写权、回调、同帧核验和控制仲裁。源码兼容模式可在本机运行同一工作进程，独立包无本地推理回退。图中的 GPU 调度、定位、预测、通用模型管理未实施。存储端执行条件、真实链路吞吐、安装环境与 HIL 仍待核实。详见[服务工程](../services/README.md)及[验证报告](verification/cluster-service-projects/report.md)。

- **A262 — 平级工程与远程归属（2026-12-21）。** 用户确认四个工程分别管理 Git 和发布流程并推送远程。沿用既有 GitHub 所有者，新仓库默认私有。每个工程固定一份含源码的公共协议 wheel，互相不需要检出源码。原仓保留历史与本机兼容路径。未授权发布正式版本标签或变更现场运行。见[记录](verification/cluster-independent-repos/report.md)。

- **A263 — 场景模块独立维护（2026-12-21）。** 用户确认同仓独立场景模块并授权开始改造。源码集中 modules/scene-editor，主站只作一次性兼容路由集成。场景模块构建不得读取主站目录，公共主题及 GLB 工具固定制品版本。场景库仍在主平台，原生执行归仿真网关。真实地图和 Actor 制作待分阶段适配与实测，Blender 的 GPL 与产出资产许可分别核查，不能把所有开源工具统称宽松许可证。见[设计](technical-design/scene-editor-isolation/README.md)。

- **A264 — 真实制作契约及工具锁定（2026-12-21）。** 用户追加阶段 0–8 的完整实施任务，并批准 Blender 4.5 LTS 便携版与逐项核验资产许可。实际已锁定 Blender 4.5.18 LTS。旧场景缺少资产版本、时长和行为语义时只返回待解析只读草稿，禁止编造后覆盖。主平台保留唯一场景/版本存储，场景模块拥有契约，主平台使用机械发布快照。不把契约校验、工具预研或数据保存称为真实引擎执行。未完成阶段与证据见[程序](../modules/scene-editor/docs/program.md)。
# 场景制作阶段 3 收敛边界（2026-12-21）

资产 available 仅表示该版本原件可读且未退役；蓝图、碰撞和物理生效必须另外经CARLA回读。文件JSON资产目录只允许一个管理写入进程，三类启动入口显式workers=1；损坏档案保留身份，禁止自动覆盖修复。模块139后端/61前端及真实浏览器和重启软件证据不等于生产验收。阶段4和阶段5尚未放行，详见模块stage3-convergence.md。中间全量一次evaluation健康回执非JSON，独立与最终全量未复现，根因未证实，记录为间歇启动测试风险。

- **A265 — Blender候选及历史回退（2026-12-21）。** S4离线软件门禁通过，取代上项“S4尚未放行”的阶段状态。完整包保留于主平台同一资产版本，GLB可用不等于UE/CARLA可运行。三样本有坐标证据，未知资产朝向不能猜；FBX扩展材质需UE显式映射。每次文件读/SHA不省略，结构证据缓存有界且重启清空；15秒时限与4M/16MiB/64MiB未增加。回滚只能选择之前已锁SHA的历史版，新包缺件仍拒绝。环回请求走环境代理已实测，测试进程NO_PROXY后额外健康回执失败未再现，故障响应源未单独捕获。阶段5继续，生产/集群/UE原生验收未通过。


- **A266 — 开源制作工具页面集成（2026-12-21）。** 用户要求优先把已选开源项目接入场景编辑。roadgen 0.47.3-dev.3 已按锁定摘要在模块外安装并通过道路回归；Blender 4.5.18 LTS 已锁定官方 Windows 包，但本机下载因网络中断未形成可执行安装。场景模块只显示工具状态，不把未配置工具当作成功。GLB 转换候选和 roadgen 临时交接已接入页面。正式资产、地图、CARLA 导入和执行仍需后续阶段验证。

- **A267 — 手动车辆与动力学设计（2026-12-22）。** 用户将优先级调整为手动创建车辆 Actor 并设计动力学，暂不开发 AI 生成功能。合入远程阶段3/4唯一资产制作/登记链；新增车辆向导和主平台现有原生档案的网络编辑接口，车辆资产与实例固定同一精确档案版本。参数没有车型默认值，四项轮胎/悬架字段仍只读或未接入，未知蓝图不能套用 Model 3/Patrol 的动力学。真实模型的轴向、原点、单位及引擎资产导入须分别核验，制作预览不证明物理已生效。隔离浏览器已创建、升版并保存场景，现场部署和 CARLA 验证未执行。[本轮设计与结果](../modules/scene-editor/docs/manual-vehicle-authoring.md)。

- **A268 — 两版本择优合并（2026-12-22）。** 用户授权比较并合并主线与场景工具分支。保留主线严格模型、命令历史、CAS/读回、精确资产坐标及道路材料守卫，接入工具工作台、手动车辆与精确动力学版本。道路交接是有限一次性编辑意图，主平台原件和材料独立读回后明确确认，不是第二道路库。手动车辆向导限既有两车型；坐标审核、正式执行和生产验收分别判定。Blender 本轮实际已配置且工具版本/摘要可读，A266 的未配置记录保留为历史状态。现场服务未切换，已知全量失败不改判据。[合并报告](../modules/scene-editor/docs/merge-report.md)。

- **A269 — 场景生产事务整改（2026-12-22）。** 用户授权继续按生产水平验收，先集中收敛同SPA编辑/写入生命周期及有限请求。不变更模型、接口、原15/20秒期限或运行语义。未决登记是有界浏览器会话操作记录，跨组件保留；不能替代服务端持久幂等。新建无可靠资源编号的未知写只能保持锁与只读核查，未找到不证明未执行。硬刷新/关页/崩溃后的稳定操作号与对账仍是后续生产门禁。其他软件/引擎/部署缺口如实列于[生产复审](../modules/scene-editor/docs/production-acceptance-audit.md)，不再用“本机没有CARLA”解释当前未验。现场与生产签收不因软件提交自动放行。
- **A270 — 场景制作功能闭环（2026-12-22）。** 用户冻结阶段0–7并授权逐阶段自验/提交后继续。权威导出、标准执行语义、工具隔离与正式租约运行先实施，可信部署最后。旧pipeline同类阻塞最坏约360秒、资产导出字段矛盾及bind-existing运行边界均已登记偏离。实际基线40cd136；初轮缺roadgen环境40失败日志保留，配置既有锁定路径后287通过，Web301及相关平台80通过。现场未切换。见模块production-completion-program.md；productionAccepted=false。

- **A271 — 权威导出与精确标准目录（2026-12-22）。** 用户冻结设计下加法补车辆性能/轴几何、明确来源的标准环境目录，旧hash不变；环境仅进完整封套。无原件地图不产缺件包，μ和OSC缩放分开，未映射动作/天气拒绝。完整ASAM1.0XSD保留原许可证和原件摘要。旧直接ScenarioRunner HTTP旁路封闭，正式运行待后续同租约链。阶段1软件门禁通过，未等同工具真复读/生产通过。

- **A272 — 固定工具与真实离线校验（2026-12-22）。** 官方esmini v3.13.0包与文件摘要/版本探针已核验，安装源码外；二进制不进Git。异步单作业、无等待队列、真实Windows进程树回收、取消收束及产物复验通过。版本探针退出4294967295是固定发行实际行为，必须同时核TAG/REV。CSV只验时序/实体/速度动作，不计路线跟踪/原生资产/物理精度；未将测试身份当产品受信。旧命令直接写CARLA已封闭，正式制作运行仍待阶段3。

- **A273 — 正式制作运行的软件边界（2026-12-22）。** 制作初始化与清理使用独立有界预算和原IDpending查询，普通命令/64KiB限制保持。原binding不可变，四阶段交接runtimeIdentity后平台独立复验，部分失败只能原租约受控清理；未知生成不重试。OSC日期/照度与nativeWeather分开，μ仍为均匀等效轮胎倍率，几何/物理及四项封存不假生效。真实engineAssetBinding缺失仍阻断，软件互验与源码/运行包通过不能替代GPU原生资产及物理证据。已知雷达fps回归失败在阶段2同环境复现；现场和productionAccepted不因本阶段提交放行。详见模块stage3-formal-run-report.md。


- **场景制作阶段5（V1.2.69）**：已有Blender4.5.18及三样原件按SHA复核后真实重跑；环境变量未设不等于工具不存在。人工质量审核独立于Blender自动检查与坐标声明，服务端存精确版本/上下文/审核者/摘要并准入审计；新版本清审，正式运行仍需原生绑定。三样待真实人工签核/原生映射，不假套既有车型。共享计划未携质量回执，受信平台在正式冻结及发送前复核，纯运行时计划不证明跨平台人工审核。临时测试身份与浏览器入口不构成产品安全结论；8010与GPU未验，productionAccepted=false。


- **A269 — 场景生产事务整改（2026-12-22）。** 用户授权继续按生产水平验收，先集中收敛同SPA编辑/写入生命周期及有限请求。不变更模型、接口、原15/20秒期限或运行语义。未决登记是有界浏览器会话操作记录，跨组件保留；不能替代服务端持久幂等。新建无可靠资源编号的未知写只能保持锁与只读核查，未找到不证明未执行。硬刷新/关页/崩溃后的稳定操作号与对账仍是后续生产门禁。其他软件/引擎/部署缺口如实列于[生产复审](../modules/scene-editor/docs/production-acceptance-audit.md)，不再用“本机没有CARLA”解释当前未验。现场与生产签收不因软件提交自动放行。


- **A268 — 场景编辑续作（2026-12-22）。** 用户确认继续补闭环，先完成阶段5编辑保存重开再逐阶段推进。历史100帧为客户端资源上限，不改变文档合同。sessionStorage仅保存有限待查证意图并禁止不可用时写入，不是权威场景库或跨标签幂等；未知发布无法归因时继续锁定。100模型为本机真实GLB实例与GPU渲染证据，不能当CARLA百车。现场服务仍旧版，未自动发布本轮代码。[结果和边界](../modules/scene-editor/docs/stage5-convergence.md)。

- **A269 — 标准导出缺项（2026-12-22）。** 阶段6只读准入已接入，但现资产合同未定义完整XOSC1.0车辆类别、标准原点/参考系、逐轴几何和性能来源。审核轮心与逐轮原生/设计资料可有条件复用，不要求重复造参数库；试转角、外观尺寸、初速和稀疏蓝图配置不能补成真实车型能力。完整导出编译器、语义映射、esmini锁定及实际校验未完成，ready/engineVerified/productionAccepted保持false。阶段6未过，不进入阶段7；本轮未更换现场服务。[缺项、最小补充设计和实测](../modules/scene-editor/docs/stage6.md)。


- **A270 — 阶段6真实标准导出续作（2026-12-23）。** 车辆与环境标准定义已作为精确资产/场景可选字段实现，完整编译器、XSD/JSON/GLB/动力学/CSV manifest 复读和官方 esmini runner 已接入。真实自定义夹具通过 3 秒/302 帧，复杂行为和逆序动作仍按无歧义边界拒绝。当前保存业务场景缺标准定义，浏览器导出检查保持阻断；esmini通过不代表CARLA蓝图、动力学生效或生产验收。现场端口和CARLA未改变。[阶段6报告](../modules/scene-editor/docs/stage6.md)


- **A271 — 实际场景入口身份与可见性（2026-12-23）。** 用户截图为8010旧版编排、0对象、资产401。本轮补接既有用户凭据的短期会话并核对实际发布版本；平台没有浏览器登录会话，不能假定跨端口跳转可继承内存身份。车辆/行人/交通灯必须有真实原件及许可；别机阶段报告不能当成本机已部署资产。既有Actor显式版本替换保留业务身份与行为引用，禁止自动追随最新版本。8010只读三类来源模型已实测显示，账号配置与生产Actor仍待补齐；CARLA未重载，见模块本轮报告。

- **A272 — 本机凭据启用（2026-12-23）。** 用户已选建立本机管理员凭据；仅为既有admin生成当前Windows用户保护的外置凭据，摘要加载既有策略，不另建账号。真实登录/资产读取已通过，现场资产库为空，保存/点放尚需正式登记资料，不用测试数据充数。主线已推master，后续直接在主线维护。

- **Windows 统一启动补充（V1.2.71，2026-12-23）。** 用户要求使用 `start_all`，根脚本可编排独立场景进程，主平台网页不拥有其生命周期。仅自动重建前端，已健康 Python 进程不自动重载。`--check` 不安装/构建，凭据仍须用户既有策略。历史其他 Windows 用户的凭据启用不能推定当前 `abc` 已配置。现场验证误切版本后已恢复 0.9.16 与已记录自车，但原引擎会话已重建，未承诺保留临时世界状态；详见[维护报告](verification/start-all-scene-editor-2026-12-23.md)。

- **A274 — Redis 平台登录/单点会话（V1.2.72，2026-12-23）。** 用户要求有效 token 命中 Redis 即保留登录，缺失时展示登录页，并将登录态设为固定 15 天。仅复用既有用户和管理员签发的运行凭据验证器，不创建账号/第二密码；Redis 存 token SHA-256 key、角色/到期/单次 SSO ticket，credential 不落 Redis。Redis 不可用 fail-closed。主站 cookie 和 editor audience-scoped child token 均 HttpOnly；场景 editor 是首个 SSO client。Windows `start_all`/Compose 必须设置 `AW_HIL_REQUIRE_PLATFORM_SESSION=1`，代码默认未启用该严格兼容门以保留既有直接 API 测试/开发方式。当前环境未检测到 Redis listener，Docker daemon 不可用；源测试以 fake Redis 验证，真实 15 天 Redis 使用、服务端重载与登录浏览器链仍待本机 Redis 启动及安全重载后验证。

- **A275 — 全页面凭证与定向回归（2026-12-23）。** 认证方案以总规格 §78.26/27 的 header Bearer 为准，A274 的 cookie 描述已被取代。sessionStorage 仅属于当前标签；内部业务入口采用同标签 SPA，独立平台继续使用一次性 SSO，不把长期 token 放 URL/localStorage。用户要求测试按本轮文件及引用影响选择，无关功能不跑全量。现场真实登录点击与生产验收仍须分别取证。


- **A273 — 建模候选权威交接（2026-12-23）。** 用户明确批准master直接整改。候选blueprintId可空且正式执行阻断，不造pending假蓝图；制作包复用平台bundle明确子契约，建模模块无第二资产库。单写进程、单有界Blender执行槽、最多8待执行作业；重启不自动重执行，原生清理未知保守封锁。GUI错误已证实启动环境SYSTEMROOT/WINDIR漏传，修后UI/插件就绪，但用户Esc终止手工操作验收；真实bpy+HTTP单独通过。Windows独立包和实际8000/8010通过，不等于Linux容器或CARLA新Actor可用。UE工程、Cook、原生物理/灯态/动画与正式归档仍blocked。见本轮建模交付报告，productionAccepted=false。

- **A274 — 本机已有账号密码（2026-12-24）。** 用户显式指定本机 admin 的新密码并要求解决截图中的长度阻断；用户凭据允许1–128字符，不再沿用随机会话令牌的43字符下限。仍按既有平台摘要策略验证并沿用角色限制，DPAPI/ACL外置保存；随机cookie、会话到期、逐请求复核与网关密钥不变。实际改密/登录已验证，具体密码不入库。仅部署身份修复，内容包仍为未验检查点，见[报告](verification/local-admin-password-20261224/report.md)。

- **A275 — 自主建模与原件导入（2026-12-24）。** 用户明确否定自主制作需外部许可证并要求真实制作可用。复用已有建模工作台自主车/人/灯路线，保留既有user-authored作者声明，不要求外部许可输入；外部模型资料仍按原来源字段保留。原件处理不绕过精确文件/审核配置，改名并说明禁用原因，提供自主建模跳转。已通过真实Blender生成复读与763项前端测试，8010仅发布前端修复；内容包/原生运行仍未验，见[报告](verification/model-creation-20261224/report.md)。

- **A276 — 真实业务链与云机构建（2026-12-24）。** §78.27授权master整改。已确认真实车辆mdl-8f1246ea3112@1在现场发布/独立字节读回；完整车/人/灯资产门禁未全过。外部原件来源声明、显式语义、实测动力学几何和受控隔离Cook执行已实现；其UE阶段尚未在真实构建机执行。D:/carla和D:/UnrealEngine5_carla的云机地址/连接方式仍待提供，远端Content/磁盘未查证，不能称远端缺失。制作/平台登记/原生可运行/正式Run保持分离；productionAccepted=false。

- **A277 — 全质量行人与容量（2026-12-24）。** 实际Rocketbox完整GLB约30MB、源41MB/FBX94MB；按用户禁止降质调整资产限额128MiB、包256MiB、含资产导出512MiB，其他文本/解析预算保持。已用真实三类包现场验证发布/独立GET/篡改失败；原骨架新设计站走跑只为原件动画，非CARLA共享骨架或Run证据。制作阶段通过，原生资格与全链未通过。
- **A278 — 剧本与原生执行分级（2026-12-24）。** §78.30按用户冻结设计增加可选script及精确参与者原件摘要。超车规则是算法目标，主车不得脚本控制；红灯状态保持至后续灯态事件，依赖从前置完成加延迟。两真实道路/场景v2制作持久化已实证，native资格仍缺，标准/Run不得静默丢弃script。远端云机连接仍待提供，未查证Content或空间不等于缺失。productionAccepted=false。


- **A279 — 阶段4云机构建准入（2026-12-24）。** SSH现场核对确认云机UE5.8.4、CARLA Content、官方1.0 metadata和磁盘/GPU存在；Windows skill的Linux检查脚本因平台不适用而保留失败，不作为Windows成功证据。内容构建器只允许CARLA工程中精确的 `Plugins/Carla/Definitions.def -> D:/carla/Build/Unreal/Definitions.def` 生成链接被复制，其它链接拒绝；第一次隔离复制在旧规则下失败并清理，修复后的复制和UE/Cook仍待完成。目标运行版通过独立观测回执锁定，不用源码目录或同名BaseRelease冒充兼容。engineVerified/productionAccepted保持false。

- **A280 — 构建与原生派生门禁补强（2026-12-24）。** 官方1.0内容包只接受目标版本1.0/Win64与原生1.0.0/Windows的精确别名；平台构建包要求唯一蓝图ID，空blueprintId候选只有在真实Cook与唯一qualification之后才能形成engineAssetBinding，资产原文和场景版本字节不变。原生行人资格增加站/走/跑/骨骼/停止回读；交通灯仍要求CARLA原生可控Actor的set_state/get_state，不把BlueprintParameters静态网格目录当作灯。CARLA工程的Carla和CarlaTools各四个生成.def链接只按精确目标复制。构建工具、平台资产、simulation-service内容包与资格测试均通过；云机隔离复制正在进行，仍未形成UE/Cook/挂载成功证据，productionAccepted=false。

- **A281 — 云机隔离工程与工具链准入实证（2026-12-24，更正）。** 云机已完成CARLA Unreal工程隔离复制：573494文件、59605701286字节、逐文件摘要与受控进程清理通过。真实工具链probe全部通过（官方pack工具、UE5.8.4 Editor/UAT、同一1.0 metadata双registry、Blender摘要、Win64/Shipping、目标运行观测），但probe仅为可执行文件/配置准入。三类真实包仅本机独立读回全部通过，云机车/灯完整、行人未传完；仅交通灯缺profile的实际计划BLOCKED已取证，撤回此前三个计划均通过的表述。后续UE已实际执行蓝图检查，但整体因VC++版本过旧失败；微软签名引擎自带运行库已升级，尚待新进程验证。源车FBX实际准备/云机摘要一致，真实UE导入进行中。车/人/灯Cook/挂载/Actor回读与正式Run仍未验，productionAccepted=false。见阶段4报告与原始回执。


## V1.2.79 · 模块自包含边界（2026-12-24 用户授权）

用户明确授权各模块包含API、业务代码、契约、测试与部署入口，覆盖本轮已验收代码目录迁移，无须重复询问重构许可。前端保持apps/sim-workstation宿主，平台业务保持既有FastAPI宿主，跨主机服务维持S1/I1/C1/L1；“模块自包含”不增加页面服务、第二写端或数据库。模块发布可显式携带自己的公共依赖。模块清单/测试入口在源码中完整，运行包按原生产发布规则排除测试、测试支持与现场数据。

旧导入作为同对象委托、根api.ts作为兼容聚合，不再新增业务实现。默认数据位置与原权限/契约保持。场景制作模块拥有合同并发布独立平台/运行时快照，不能靠源码耦合取代版本发布。目录重构不放行CARLA/UE/Cook/正式Run和生产验收。已复现原入口失败保留，整体验收仍阻断；详见[交付边界](technical-design/module-ownership/report.md)。


## V1.2.80 · 用户纠正根模块粒度并保留数据存储（2026-12-24）

用户明确要求实际收拢，随后指出数据存储模块需要保留。按一级功能收为platform/simulation/data_storage/algorithm_center/scene-editor，_shared仅技术支持；原小业务在内部modules目录保留。此为源码层级纠正，不删合并产品功能，不改变现有services部署边界。data_storage用明确角色关联现有C1/L1服务，不能默认只发布平台管理包或新增合并进程。默认目录、协议、单写者与生产门禁保持，见[范围与验证](technical-design/module-ownership/consolidation.md)。


## V1.2.81 · 独立部署进程作为源码边界（2026-12-24）

用户决定按实际独立部署进程整理，而不是按业务目录平铺。平台8000内模块归services/platform-api；CARLA8001归simulation-service；算法推理、云控、采集、回放、复制、长期归档和8010场景编辑器各自保持独立工程。算法登记不等于已接入18110独立生产服务。根modules保留本机数据/环境/工具兼容位置，不复制业务源码。数据、凭据、锁、协议和现场进程不因整理迁移。

## V1.2.82 · 功能模块拥有实际独立服务包（2026-12-24 用户纠正）

用户明确要求“把service下的包也要移动到模块中”。总规格§78.35纠正§78.34的目录解释：完整独立工程实际位于`modules/<功能>/services/<service>/`；platform、simulation、algorithm_center、cloud_control、data_storage、scene-editor六个一级功能分别拥有现有服务。data_storage包含采集、回放、复制、归档四个独立部署工程，不合并它们的进程。模块清单和检查/打包入口必须定位真实源码，不能用外壳、别名或第二份实现代替物理迁移。现有九个后端服务及独立前端站点登记迁至`modules/processes.json`。

8000内部业务与编排仍归平台服务；算法登记和18101推理边界保持，18110试验入口不宣称生产接入。根services只保留原机器状态；平台1934文件已核对同路径/同摘要，场景候选、工具配置与环境原位保留，受控源码工具随工程迁移。明确checkout兼容原位置，独立发行包只加载自身且排除源码标记/机器数据/依赖环境。原权限、API、状态机、单写者和生产门禁保持；本轮未切换现场服务。源码归属和定向检查完成不代表全量或CARLA生产验收，旧失败继续保留。详见[范围及验证](technical-design/module-ownership/module-contained-services.md)。


## V1.2.83 · 模块内服务拥有本机持久数据（2026-12-24 用户追加纠正）

用户要求平台和仿真数据也实际迁至对应modules，§78.36结束§78.35原数据路径兼容策略。默认状态归modules/platform/services/platform-api/{data,app/data}与modules/simulation/services/simulation-service/data，不再回退根services；显式环境变量和独立包本地数据规则保持。本轮迁移前无相关写进程或监听，1930文件逐个SHA一致，未修改业务数据。根services移除，其缓存/重复产物改为可恢复归档于忽略的.local-cache，运行不引用。凭据、外部工具及场景模块自身环境不扩移，算法库继续原模块内位置。

目录迁移与定向验证不放行原CARLA/UE/Cook/正式Run及生产门禁，productionAccepted=false。原因、范围、证据及回归见[数据迁移报告](technical-design/module-ownership/module-state-migration.md)。

## V1.2.85 · 场景编辑操作收敛与道路工具接线（2026-12-25）

用户提供道路生成工具未接入截图，追加明确要求页面不要靠堆积按钮表示功能完成。此为本轮道路工具本机接线与场景编辑页操作收敛的授权，详见总规格§78.38；不需要再次请求布局调整许可。保留原三栏/时间轴结构和全部已实现能力，通过文件/工具菜单、模板选择和空时间轴折叠减少常驻动作；预览未接入须以状态如实表达。

本机已有roadgen `0.47.3-dev.3`、Pyodide `0.28.3`完整安装，32份锁定工具/校验文件摘要匹配。通过既有configure工具写入被忽略的服务根`.local-tools.json`，不迁移工具、不重装依赖、不改系统环境。真实六模板生成、校验、导出与浏览器参数修改预览分别取证，不据此推定CARLA地图加载或生产验收通过。

## V1.2.86 · 标书道路拖拽添加缺口（2026-12-25）

用户指出道路须能拖拽，仓库保留的标书原文目录B1139（第五章§2.4）明确为“道路、交通参与者、环境要素的拖拽式添加与参数配置”。原roadgen尺寸控制点会触发真实重生成，但仅此不能把道路拖拽添加判为完成。按本轮纠正补已保存道路从原件列表拖入画布并独立复读绑定，单次可撤销；保留点击选择、精确摘要、ENU坐标及现有Actor。

本轮不把任意曲线手绘或多路网拼接追加为原文未明确的验收条件。拖入落点不是地图坐标变换；当前SceneDocument单道路引用模型保持。只读/未知写入/导出未决和过期异步结果须拒绝。交通参与者、环境拖拽及整条标书的其余范围继续各自取证，不因本次道路切片标全项已通过。原始DOCX提取文件当前不在审查目录，本轮引用仓库保存的逐条原文目录及交叉映射，不宣称重新读取原附件。

## V1.2.87 · 所有现有Actor类别统一拖拽（2026-12-25）

用户明确包括指示灯、斑马线、行人和所有Actor。本轮按§78.40将车辆、行人、骑行者、交通灯、障碍物、路面标线六类接入统一权威原件拖入/移动/航向命令链；斑马线为独立静态road-marking，只该类允许且要求无碰撞。完整制作文档与平台/仿真契约保真，未实现的标准和原生语义不得伪装支持。车辆角色须明确选择，重复主车、不可用资源、并发及异步旧结果拒绝。

真实射线落点是ENU z=0制作平面，不是道路表面或高架吸附。道路拖入保持整份OpenDRIVE原坐标，不能由Actor拖动反推整图平移/拼接已实现。本机新增登记既有自主设计交通灯GLB并实测拖入、移动、旋转和逐步撤销/重做；六类软件测试不冒充六类真实素材实测。行人/标线当前尚无本机登记原件，明确显示空库，不建假条目。新道路与新资产留可用，历史业务数据未改；无主车的验收草稿未保存，原校验保持。现场8010已发布，CARLA/8001及世界保持，productionAccepted=false。证据、测试与限制见[统一拖拽报告](verification/ai-exam-20261225/editor-usability/report.md)。

## V1.2.88 · 资源拖拽视觉与Actor组操作（2026-12-25）

用户反馈已上线的资源列表不够简洁，并指出场景编辑要支持多个Actor一起拖动。无需更换拖拽合同或引擎接口：道路/Actor资源行改为两行紧凑样式，摘要仅展示前缀、完整摘要和具体不可用原因保留在title/辅助提示；视口工具条改成靠左窄分段形式。多选对象在任一已选Actor上整体移动，所有对象使用同一ENU增量并保留相对位姿，作为一次撤销事务。实际本机浏览器Ctrl点选两个灯Actor并组拖，两个位姿Δx≈-0.581702m、Δy≈-1.482897m一致；撤销后移除临时对象，没有保存草稿。详见[视觉与群组拖拽证据](verification/ai-exam-20261225/editor-usability/group-drag-evidence.json)。


## V1.2.89 · 四项正式闭环的证据边界（2026-12-25 用户完整授权）

按总规格§78.42直接在现有algorithm_center/cloud_control/data_storage/platform/scene-editor/simulation/hil_gateway实施、测试与报告，不再请求本轮重构许可，不另建平行模块、不提交不推送。simulation是唯一CARLA世界写者，真值仅评价/归档可用，输入勾选与错帧/超时/非法输出拒绝、安全停车保持；Redis token、既有权限及非固定产品admin密码保持。感知约16.9%召回率是算法成绩，不通过平台修复改算法或调阈值。

制作资产可拖拽或GLB可显示，不等于原生执行资格。本机真实公开API目录当前只有未原生接入的交通灯，无自制engineVerified车辆；真实灯场景在缺主车处保存422，无新场景/版本/任务。不得把灯标成主车、造车辆/算法编号、改历史文档或替换官方相似模型取得正例。完整制作场景绑定未验证资产的公开冻结负例仍未到达，软件测试不替代该项验收。[真实API证据](verification/four-gates-20261225/gap1-public-api.md)。

安全完整性需要来源可验证的逐帧收齐证明。当前CARLA event-only collision API不提供原生callback-drain watermark，CARLA receipt保持complete=false及native-collision-frame-watermark-unavailable；固定等待、队列空、自填水位、软件ACK、fixture-watermark不能补齐。缺完整回执返回证据不足，不能把零已观察事件写成无碰撞通过；正事件仍可作为已观察碰撞下界。[安全观测与超车复审](verification/four-gaps-20261225/safety-observation.md)。

主车超车必须由真实被测规划/控制/端到端决策执行；原生阶段/净距/横移/回道判卷已补强，缺自主超车对象及两轮全过程正例仍blocked。四车中心点共享区时序可证明采样占用和顺序，不能据此推定完整车体扫掠或无碰撞；当前正式实测由唯一世界写者执行，结论与截图待[主报告](verification/four-gates-20261225/report.md)核对，不提前认定通过。

正常公开API、正式CARLA Run、隔离真实协议服务、软件fixture、影子与真实台架分别标识，不相互顶替。无真实台架保持HIL blocked；建模内容包、140动力学、目标硬件性能不在本轮范围。缺件不通过放宽门禁处理，四项正式证据与用户签收全部满足前productionAccepted=false。保留此前历史记录，本段仅新增当前状态。

2026-12-26正式取证补充：已通过生产公开入口执行12个新Run含失败尝试，碰撞正事件、零事件证据不足、主车放弃、共享四车及三故障停车均留同Run原件。四车浏览器链已走通，但两个正例路线4点与同首尾2点、criteria序列化不同，只声称运动/占区复现而非完整冻结条件字节一致。所有正式碰撞receipt仍complete=false；307条碰撞下界可判失败，0事件不可判无碰撞通过。完整安全水位、正式迟到/丢失、主车两轮超车及中止、自制资产完整链仍缺证据。STOP归档仅聚合回读确认+四车速度；超长聚合预算及seal响应/未知spawn回执风险在[最终报告](verification/four-gates-20261225/report.md)保留。productionAccepted=false，历史不改。
