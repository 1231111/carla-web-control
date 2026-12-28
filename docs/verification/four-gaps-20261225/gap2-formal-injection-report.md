# 缺口二：正式事件注入与浏览器验收状态

> 后续更新：最后两条正式分支已于本轮取得独立108帧Run；现有admin截图经核对属于管理员，不能算普通用户验收。以[最后三项证据报告](gap2-final-closure-report.md)和[新索引](gap2-final/final-evidence-index.json)为当前状态。下文保留当时中间结果及七Run原件，不追改历史。

日期：2026-12-27。**缺口二未全部验收，不进入缺口一。productionAccepted=false，未提交、未推送。**

本轮已完成真实 CARLA 平台事件通道的迟到、丢失、相同重复、冲突重复注入及同 Run 归档/回放/评价取证。普通用户浏览器逐步截图未完成；整段没有独立正接触证据时的已知丢失分支仍只有软件回归，未冒称为正式 Run 通过。详细 [Run 索引、配置、精确版本及物理路径](gap2-formal/formal-injection-index.json) 与 [独立复核](gap2-formal/policy-independent-review.md)。

## 实现与冻结规则

能力位于现有 simulation / platform / data_storage 和原共享合同；未新增服务、框架或平行模块。未修改算法、碰撞阈值、膨胀参数、CARLA 服务端 C++ 或旧冻结/封存原件。

新任务服务端冻结 `safetyObservation.eventDelivery`：版本 `aw-hil.safety-event-delivery/1`、宽限 `graceFrames=2`、超限 `fail-and-insufficient`、相同重复 `deduplicate`、冲突重复及已知丢失 `insufficient`。宽限可显式配置 1–60 帧；本轮固定 2 帧。注入配置独立冻结 `observationFault`，正常 Run 无此字段。

注入在 `CollisionFrameObservations` 接到真实原生回调后、事件送入评价前执行。原始帧、时间、Actor、冲量、接收序号和摘要保留在 `channelDelivery.rawEvent`；迟到只延迟交付，丢失只从交付通道丢弃并增加计数，相同重复复制同一事件身份，冲突副本标识 `channel-conflict`，不晋升为真实碰撞。原始 payload 不被改写。事件身份为来源与回调接收序号，明确不是 CARLA 提供的原生事件序号。

碰撞回调仍没有合成心跳和 drain 水位，`complete=false`、`completionProof=null`。新策略下它们不进入每帧必到回执的期望来源或 receivedCount 分母；事件绑定、回调和诊断继续逐项保留并独立验证。本轮两车工况的同步分母只有冻结 `geometry:ego:lead`，每帧 receivedCount=1。灯态和剧本触发源存在时仍按冻结清单计入必到来源；不从实际收到的行推导期望清单。

## 正式证据

全部 Run 使用 CARLA 1.0、同一世界 `14285400470314357154`，固定 seed **29001**。场景 `a2bc488c-2a33-474f-9429-93e1dc8491fc`，精确版本 `6e7fc97c-898a-4d19-8d1d-0de1a2b2aebd`；被测控制对象 `32d2d319-813c-4f08-a5ea-de7ec3b8423b / reference-control-20261226-v1`，配置摘要见索引。两车均为明确登记的官方 Tesla，未替代自制资产或展开内容包支线。

| 工况 | Run ID | 帧数 | 实际注入/观测 | 终判 |
|---|---|---|---|---|
| 同条件基线 | `2b975da2-7e69-4f82-960e-d92cce4a5703` | 180 | 接受174事件、85帧几何接触 | failed，原生两路接触帧差异留不足 |
| 迟到窗口内 | `514f0355-5911-4bb6-9d1c-f90fa0072f78` | 180 | ego原始事件延迟1帧；宽限2；graceExceeded=0 | failed，迟到正事件被接收；迟到本身不新增完整性缺口 |
| 迟到超限 | `da71cb6c-acbd-4e78-9306-d6d1866a6dc2` | 180 | 同一配置延迟4帧；graceExceeded=1 | failed，同时 eventPathClean=false、证据不足 |
| 已知丢失 | `ff174d62-13c6-4931-a127-bfb149b0ab9f` | 180 | 丢弃ego第一条真实回调，missing=1，接受数173 | failed，同时证据不足；仍有其他事件及85帧几何接触 |
| 内容相同重复 | `58b47ca5-9323-4d34-a42a-9b230b360543` | 180 | identicalDuplicates=1，接受数仍174 | 与基线同判；eventPathClean仍true |
| 内容冲突重复 | `bf513c8d-e40d-41f2-8cbc-33b07535184f` | 180 | conflictingDuplicates=1；原事件保持，冲突副本仅诊断 | failed，额外记录完整性不足 |
| 新策略零碰撞 | `26897ada-c2cd-4944-93cc-f89f4aeeed1e` | 80 | 0事件、0重叠、完整连续快照与干净事件诊断 | passed，完整性true |

逐 Run 原件按 `gap2-formal/<工况名>-{request,task,status,archive,evaluation,replay}.json` 保存，每个索引条目含首末原生帧、版本和原始注入配置。生产不可变目录为 `modules/data_storage/services/archive-service/data/exam/<Run ID>/`；公开入口 `/api/v1/exam/runs/<Run ID>/{archive,evaluation,replay}`。这些 API 原件不是页面流程证据。

独立复核逐帧核对封存 SHA、frozen 摘要、原始 OBB 15 轴 SAT、原始事件 SHA、同 Run 回放、不可变评价 revision、同帧算法入参隔离和 F+1 原生控制回读，七项档案审计错误均为 0。基线与五个故障 Run 移除 taskId/runId/observationFault 后其余冻结字节相同；相对帧几何/主车状态/控制完全相同，原生事件内容在规范化 Actor ID 和绝对帧后也相同，证明本组注入未改物理几何。

迟到故障只影响一条原始事件；其余 late=2 是结束帧后的真实回调诊断，不冒充注入。窗口内迟到终判接收了事件；该场景本身已有几何正证据，不能将其描述为先 passed 后仅靠迟到事件翻转的正式演示。纯事件翻转判卷另有软件测试，未修改中途冻结记录或伪造临时通过结论。

丢失原件所在帧几何实际分离，signedGap=0.0029538679m，但同帧另一车辆来源仍有真实事件，其他帧也有几何接触。它证明“丢失留痕且几何正接触仍失败”，**不能**代表整段没有任何独立正证据的正式 inconclusive 负例。后者已有软件集成测试通过，正式取证待完成。相同/冲突重复同样在真实碰撞场景验证：最终 failed由真实接触产生，冲突额外造成证据不足。

## 浏览器验收

本机普通身份仍为既有 `admin` 用户、operator 权限，经 Redis token 校验，未设固定密码。CUA 浏览器和本地 Chrome 原生 Computer Use 两条操作均被工具的 URL 允许性校验强制停止；没有绕过限制、注入 token、改浏览器存储、用接口或假截图补页面。

登录→场景/任务→启动→评价→回放的逐步截图当前均待手动完成，页面结论与归档一致性**未验证**。参照 [普通用户手动验收步骤](gap2-browser-acceptance.md)，[截图清单](gap2-browser-screenshots.json) 中为空路径表示 pending，不能计通过。本报告不将上轮历史四车截图挪作本轮缺口二截图。

## 测试、部署与未完成项

| 修改对应 | 实测结果 |
|---|---|
| 采集、运行接线、宽限与注入、旧预检/云控/原生来源 | 原109项＋新增25项，**134 passed** |
| 归档、旧安全回执、云控/切换及新几何/确定性门禁 | **69 passed**，无退化 |
| 本轮实际选择的平台评价/任务/预检/权限关联9文件 | **163 passed**（与子组交叉，不累计独立总数） |
| 主站考试 API / 页面 | **25 passed**；类型及生产构建通过，2051模块 |
| 独立正式复核 | 七档案 raw/hash/SAT/回放/评价/输入/回读全匹配；[最终服务复评](gap2-formal/final-evaluation-readback.json)七次200且评价内容不变 |

只重载已核验归属、创建时间、空闲和同世界的 platform 8000 / gateway 8001 / archive 18106，现有 CARLA、Redis、算法、云控、HIL、编辑器进程及凭据保持。最后 [重载记录](gap2-event-policy-final-reload.json) 保存三服务ready、PID、世界及凭据保持结果；另有[磁盘源码/发行清单核对](gap2-formal/final-source-manifest-review.json)确认6份当前源码摘要与Run索引一致、共享源摘要与三角色发行清单一致。后者仅核对磁盘文件，不额外声称运行进程重新导入；未将未重载的其他角色标成已升级。旧任务/归档/历史评价不补写，新评价采用不可变revision。

本轮还保留旧合同试跑 late/drop 原件和一次 `collision-late` 启动回执未知尝试：它们不是新增宽限规则验收证据。未知写结果仅只读对账，没有重发。旧试跑已报告，最终正式表仅列新冻结策略的七个 Run。

未完成：普通用户逐步截图及页面/归档判卷一致性；整段缺少所有独立正接触证据的已知丢失正式负例；仅事件迟到导致终判翻转的独立正式场景。几何是离散快照的冻结参与者 OBB，不外推为静态地图全碰撞或帧间扫掠。**缺口二继续未验收，不进入缺口一，productionAccepted=false。**
