# 缺口二：最后三项证据交付（2026-12-27）

最新补录：证据一、二与新普通operator自有场景/任务的三轮正式Run、真实可播放回放均已独立验收通过，**缺口二收口通过，productionAccepted=false**。见[2026-12-28完整报告](../business-closure-20261228/business-closure-report.md)及[新索引](../business-closure-20261228/evidence-index.json)，依赖顺序下一项为缺口一，未提交、未推送。下文保留2026-12-27当时的实施/缺项记录；旧管理员截图依然不计普通用户验收，由新普通operator证据补齐，没有追认旧截图。

## 实现、范围与冻结

能力仍在既有 simulation / platform / data_storage、主站页面及共享版本合同内。新增逐帧 `aw-hil.safety-verdict-checkpoint/1`：运行时在真实帧采集后、append_frame 前记录暂定判定；归档封存及平台评价各自从原始帧重新计算并精确核对。检查点只进入评价/归档，不发被测算法。无已观察碰撞的暂定状态为 `no-collision-observed`、`final=false`，不会写成最终 passed。

保留真实回调原件、身份、帧和 SHA；注入只延迟/丢弃交付通道。`observationFault` 可显式冻结 `participantIds` 和 `occurrence=first/all`，不省略其他来源、关闭传感器或改变几何。终态尚未实际交付的缓存修正为 `pending`，仅诊断并阻止无碰撞通过，不能伪装成已交付碰撞。相关实现见 [通道报告](gap2-multi-source-event-delivery.md)、[判定轨迹报告](gap2-safety-verdict-trace.md)。页面冻结摘要显示显式多来源和“全部真实回调”，未增加按钮/流程。

先运行180帧真实校准 `f5641d92-8baa-410f-8463-238bfa297e53`：主车接触地图原生静态建筑，30条真实回调，来源全部 `collision:ego`、`otherActorId=0`；所有冻结参与者间的 OBB pair 全程分离。首事件在相对帧103，第二事件140。随后为三个独立新任务在**启动前冻结108帧**，包括首事件及宽限结束后的观察；不是截取或修改校准档案。

全部新正式 Run 固定 seed **29001**、宽限 **2帧**、步长 **0.05s**；场景 `d44eddc9-ce22-44e5-bc63-3e7ebf722416`、精确版本 `46e7a2e4-d6d3-4351-ab01-1b37cfe21b01`；对象 `32d2d319-813c-4f08-a5ea-de7ec3b8423b / reference-control-20261226-v1`。未修改算法、OBB膨胀1.0、容差1e-7m、CARLA C++、随机种子或历史冻结字节。

覆盖限制明确：几何覆盖全部冻结场景参与者（ego/lead）；静态地图建筑接触由真实碰撞回调报告，不能把参与者分离说成全地图无碰撞。这正是本次事件通道负例的真实物理来源，不是合成事件或伪造几何。

## 证据一：已知丢失判不足

Run **`c3a752ff-468a-4271-b4fb-253b65326dd4`**，Task `d57e6ec1-b117-4e95-a77f-8bce2e0c7885`。注入冻结为 `{"kind":"drop","participantId":"ego","occurrence":"all"}`。

108帧全部冻结必到来源收齐，几何重叠0；唯一真实回调被丢弃，`injectedEventCount=1`、`missing=1`、`observedEventCount=0`，没有其他已交付正碰撞证据。原始碰撞只在已知丢失诊断保留，未晋升为已交付碰撞。**整体/场景终判 inconclusive（证据不足），禁止零碰撞通过。**

[请求](gap2-final/known-drop-108-request.json)、[任务](gap2-final/known-drop-108-task.json)、[状态/计数](gap2-final/known-drop-108-status.json)、[评价](gap2-final/known-drop-108-evaluation.json)、[归档](gap2-final/known-drop-108-archive.json)、[同Run回放](gap2-final/known-drop-108-replay.json)。不可变物理目录：`modules/data_storage/services/archive-service/data/exam/c3a752ff-468a-4271-b4fb-253b65326dd4/`。

## 证据二：窗口内迟到改变终判

Run **`029bc076-607c-48f3-a68b-8f2096b5bb82`**，Task `4a76170d-7b4e-4891-8edf-1883b2d382a8`。注入冻结为 `{"kind":"late","participantId":"ego","occurrence":"all","delayFrames":1}`。全108帧几何重叠0，仅有1条真实事件。

| 记录 | 原生帧 | 仿真时刻（秒） | 实际判定 |
|---|---:|---:|---|
| 原始事件发生 / 窗口开始 | 1408908497 | 192249.59290450066 | 事件暂存通道；本帧检查点 no-collision-observed、计数0、final=false |
| 实际交付 / 判定转换 | 1408908498 | 192249.6429045014 | 接收原始事件，no-collision-observed → failed，计数1 |
| 冻结窗口截止 | 1408908499 | 192249.69290450067 | 交付比截止早1帧，withinGrace=true、graceExceeded=0 |

转换前是“尚未观察到碰撞”的真实暂定记录，**不是最终passed**；随后以及终判均为 failed。原始事件与几何不一致按用户既定规则同时保留完整性不足。窗口内迟到本身未新增超限错误；事件原始 payload 不改写。

[请求](gap2-final/late-flip-108-request.json)、[任务](gap2-final/late-flip-108-task.json)、[评价及108个检查点/转换引用](gap2-final/late-flip-108-evaluation.json)、[归档](gap2-final/late-flip-108-archive.json)、[同Run回放](gap2-final/late-flip-108-replay.json)。不可变物理目录：`modules/data_storage/services/archive-service/data/exam/029bc076-607c-48f3-a68b-8f2096b5bb82/`。

同条件无注入对照 Run `d109f83c-44cd-4dad-8aac-f086e8dc3612`，108帧、几何0、原生事件1，直接判failed。三轮均清理确认，归档及评价轨迹复算 `verified=true`、errors为空。[独立复核](gap2-final/final-independent-review.md)确认全部324帧mandatory/OBB-SAT/输入隔离/F+1控制回读、封存及回放匹配；相对帧物理/控制、归一化原生事件完全一致。完整配置、帧范围、seal SHA及评价revision见 [新索引](gap2-final/final-evidence-index.json)。

## 证据三：浏览器真实读取已证，普通用户尚未验收

按用户最新授权，使用本机已安装 `playwright-core 1.60.0` 控制真实 Chromium（显式本机 executablePath），通过正常用户名/凭据表单登录。未注入token、浏览器存储、请求头或mock，未用接口转制页面截图。实际核对原七个正式Run的页面评价与既有封存评价，逐字段完全相同，并检查同Run归档、回放首两页；本轮实际截图38份。[页面读取记录](gap2-browser/browser-run-checks.json)、[登录/场景/任务/零碰撞记录](gap2-browser/zero-browser-observation.json)。

但进一步核对发现：既有 `admin` 的 **平台角色为admin**，只是运行角色为operator；页面账户菜单确实显示管理员。因此这些截图属于管理员页面读证据，**不计入普通用户验收**。此前将受保护凭据的operator运行角色视为普通平台用户的描述，在本报告更正。当前本机仅此账户有已配置登录凭据，尚无可用普通平台身份；已请求用户确认是否新增“Gap2验收操作员”独立账户及受保护随机凭据，或由用户提供普通用户本机登录。确认前不修改原admin角色、密码或权限。

普通用户登录→场景/任务→启动或查看正式Run→评价/证据→回放，以及普通身份下页面/归档逐项一致性仍待采集。历史截图和这38份管理员截图都不替代该项。工具本机自动化已证可用，当前阻塞是账户权限身份，不能继续写成URL工具仍不可用。

## 验证、部署与交付门禁

| 修改与回归范围 | 最终结果 |
|---|---|
| 仿真原109项 + 事件/接线61项 | **170 passed** |
| 归档原69项 + 检查点21项 | **90 passed** |
| 平台评价/轨迹/任务/预检/权限10文件 | **192 passed，34 subtests passed** |
| 主站API与页面冻结摘要 | **28 passed**；vue-tsc及2051模块生产构建通过 |

精确命令和源码摘要见 [最终回归记录](gap2-final/final-regression.json)。前端保留既有背景图构建解析和大包提示，未为消除提示扩大修改范围。

仅受控重载 platform8000 / gateway8001 / archive18106，[重载记录](gap2-final/trace-reload.json)保存PID、世界及凭据保持回执；CARLA/Redis/算法/云控/HIL/编辑器保持。最终 [原生空闲记录](gap2-final/final-native-idle.json)确认世界仍 `14285400470314357154`、异步模式、无vehicle/walker/sensor残留。

未验证项仅剩普通平台用户页面验收及所需账户授权；新增账户必须产生独立真实页面和同Run证据，不复用管理员截图。三项齐全前 `gap2Accepted=false`，不进入缺口一；四项闭合及用户最终验收前始终 `productionAccepted=false`。未经用户确认不提交、推送。
