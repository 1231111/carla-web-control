# 首轮真实准备失败及初速两相修复独立复核

真实Run `650a0395-3c30-423c-8ee8-f9212c84c278`被正确判失败、封存和释放；**0正式帧没有被解释为0碰撞通过**。初速两相修复的源码、负例及指定发行包只读复核通过，可部署后用新任务/新Run、同一原编辑版本实测；本报告不宣称该修复已在真实CARLA解决问题。`gap1Accepted=false`、`productionAccepted=false`。

复核期间没有操作服务、世界、账户或浏览器，没有改业务源/历史记录，也没有重跑无关测试。独立复算脚本[audit_preparation_failed_run.py](audit_preparation_failed_run.py)退出0；[逐文件SHA与机器结果](preparation-failed-run-independent-review.json)保留复核细节。

## 真实失败原件

任务`d4eb8a61-0023-4474-92b1-9f97daa8e5cd`属于已验明的普通operator `06cadef7-d9c3-4ee1-99dc-3c30e00c5a56`。任务、冻结文件、plan原文均绑定原编辑场景`b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a`及精确版本`e6135ba9-d178-4963-81f5-49f6ccae6ade`，document SHA `63b30aebf3eb81b6b8bc605e114995c00ab4d94e1d62479c751c9181f22b96c6`。未借独立官方发布的新UUID替代。

请求100正式帧、seed29001；冻结NPC初速2m/s，主车初速0。该Run在准备阶段以NPC初速不匹配失败：正式frames=0、seal.frames为空、磁盘没有正式frame JSON。准备记录20帧1667381547–1667381566均明确formalExamFrame=false；最后1667381564/65/66连续三帧满足原0.05m/s静止门禁。失败诊断ready=false、requestedDocumentChanged=false；原场景/阈值没有为失败改写。

归档目录：`modules/data_storage/services/archive-service/data/exam/650a0395-3c30-423c-8ee8-f9212c84c278/`。

- frozen SHA：`2372f5600cb5d9aaff4287a4c3e655fb949e9b0bf5553e218307e3d323cd3977`。
- seal SHA：`4f64593a75310dbfef6d0f24fde858fa4b7a4c241666fec8581e98c15104c532`。
- 不可变评价revision：`9b6c2db252f484bfbdf3254200d50b313f53cd451db0ac746198fc623126a7d2`。

4份实际浏览器GET响应的原始字节摘要及解析内容，与捕获清单完全一致。manifest为同seal且frameCount0，frames页为空并done=true；不是补造心跳或复制准备帧。纯评价器返回inconclusive/insufficient-evidence，理由`native timeline missing`，metrics/frameRefs为空、types为空，没有生成数值0的碰撞成绩；公开评价依据failed运行终态覆盖为failed，保留该证据缺失原因及runResult。页面原始响应去evaluationReference后，与独立纯复算加终态处理、磁盘revision逐字段完全相等。

## 清理与释放

authoringCleanup记录原生车辆189、191销毁；1667381572和1667381573两个连续原生检查帧的remaining/inWorldRegistry均空。停车原生控制读回确认，最终停车记录两车均低于门禁，restored=true、unknownNativeWrite=false、errors为空；外层cleanup confirmed=true。

worldRestoration锁定同world `14285400470314357154`，6项设置逐项requested/observed类型和值相等且matched=true；synchronous_mode恢复false、fixed_delta_seconds恢复null、remainingParticipantIds为空。持久claim、result及release的run/execution/world/frozen身份一致，release精确绑定claim SHA和上述seal SHA，cleanupConfirmed=true。复核全部受保护物理/任务/评价文件前后摘要不变。本项是读取归档恢复证据，没有新连接世界作现场观测。

## 归因边界与两相修复

旧真实归档**没有保存失败帧1667381567的实际初速和制动控制**。cleanup首帧1667381568的NPC速度1.251727m/s属于失败后的停车过程，不能当作失败帧测量或倒推精确速度/制动状态。旧源码可证的缺口是set_target_velocity后才发送非推进RELEASE，再只推进一次即验初速；延迟原生流提交的软件夹具能复现同类拒绝，但不等于对真实失败瞬间的完整因果测量。

新源码保留原100帧settling预算、连续三确认和initialSpeedMps=0.05：先RELEASE→唯一准备时钟推进一帧→逐车native get_control核throttle/brake/steer=0、hand_brake/reverse=false；通过后才写原冻结初速，再推进恰好下一帧做原容差核验。没有速度补偿、重试、sleep、第二时钟、场景/算法或阈值修改。

新增initial-vehicle-controls-released和initial-speed-readback两类准备测量先写preparationSteps，再可能抛错，故失败也保留实际观察值。它们自身不插入正式timeline、不增加正式计数；ready以后沿现有设计复用最终prepared snapshot作为首算法输入F，不增加无观测priming tick。不能声称所有准备phase的物理frameId与首F绝对不重叠。prepare失败时不会进入正式for-loop，仍为0正式帧。

## 负例与发行复核

逐段读取新测试与JUnit原件：旧源码预期复现1失败；新子集21通过、关联10文件149通过（不累加重叠）。三条新增夹具分别验证：原生释放后才调用速度setter；仅ACK但native brake未释放在任何setter前拒绝；忽略速度命令时实测0对请求2仍按原0.05拒绝且留诊断。旧settling断言仅按phase筛选，原三连续帧和.04可接受/.06拒绝断言没有降低。本独立复核没有重复运行代理已完成测试，夹具明确非真实CARLA物理证据。

实际读取新旧gateway ZIP，两边172个唯一成员、CRC均通过，文件集合相同；唯一内容差异为`application/runtime/authoring_transaction.py`，其余171件（含合同/容差）字节相同。3件源锁与3件失败原件的字节数/SHA均核对一致：

- 新源码SHA `7974e9789b3f07a5efb1dd56e7ab466bb913cf9355b1397b55512e8b93fa3189`。
- 新包SHA `cd55d8bdd1f84f89a9cd68065f9233b3485fd6d65200a980945b678f1571a1f5`。
- 旧包SHA `61bb7cb1f6897c3888fcdedc9ae998977551fb033cad45f55411902932eef7c1`，未覆盖。

以上支持部署指定新包以新任务、新Run验证同一v2/seed。旧失败Run、frozen、seal、revision不可重写或重跑为成功；修复实际效果、两轮重复结果、完整未验证自制资产冻结负例仍由主流程继续取证。

## 可见截图边界

最初亲自读取22-round1-preparation-failed.png和23-round1-failed-evaluation-archive.png时，评价/归档结论位于屏幕下方，未将它们误记为可见结论。主代理现已补两图，本代理再次实际读取并记录SHA：

- [28-preparation-failed-verdict-visible.png](browser/28-preparation-failed-verdict-visible.png)：完整同Run ID、状态failed、`native timeline missing`证据不足、整体failed均在视口；场景/算法判卷显示未取得，未显示零碰撞通过。
- [29-preparation-failed-zero-frame-archive-visible.png](browser/29-preparation-failed-zero-frame-archive-visible.png)：同Run与seal完整可见，展开archive明确`0–0 / 0`、frameCount0、frames为空。

两张新图的可见事实与本报告已核实际浏览器响应、不可变评价和物理封存一致。它们证明失败路径如实显示，不将这次失败改称缺口一正式正例通过。

## 追加：两相修复后的真实复验仍失败

新Run `ee983772-57ad-485a-a563-917299097c24`、任务`e1df7bdf-cdab-416f-a493-c263822c2bf1`再次在准备阶段失败，正式帧仍0。独立将两份frozen去掉runId/taskId后逐字段比较完全相等：原v2、seed29001、100帧、资产/位置/路线/触发/行为/判定/对象版本/阈值均未改变。此处是同条件两次失败，不能写成重复两轮正式通过。

新增真实诊断明确：原生帧1677269906两车RELEASE的throttle/brake/steer均0、hand_brake/reverse均false且matched=true；下一帧1677269907原生控制仍全释放，但NPC请求2m/s、实际速度模长 **1.710071446450532m/s**，误差 **0.289928553549468m/s**，超过未改的 **0.05m/s**，initial-speed-readback complete=false。已按原生vx/vy/vz独立重算速度模长一致，真实样本保留，不回填请求值。

该诊断证明释放屏障已生效，**不证明真实初速问题已解决**；不能再仅凭“未释放制动”解释此次失败，也不能从这些字段直接认定变速箱或内部阻力为原因。后续只读SDK语义调研不授权调容差、改场景速度、改物理参数或用每帧constant-velocity控制覆盖被测对象。

第二次Run的22份准备记录均formalExamFrame=false，未生成正式frames或算法成绩。界面评价与不可变revision、纯评价加failed终态处理完全相同；claim→seal→release绑定、原生192/194销毁、1677269912/13两连续空注册表、6项世界设置恢复异步均核对通过。原件前后SHA不变。已实际读取[32-postfix-round1-preparation-failed-measured.png](browser/32-postfix-round1-preparation-failed-measured.png)，完整同Run ID、failed及native timeline missing在视口，场景/算法判卷显示未取得。

追加[机器审计结果](preparation-failed-round2-independent-review.json)与[只读复算脚本](audit_preparation_failed_round2.py)已生成，脚本退出0。此结果维持gap1Accepted=false、productionAccepted=false；首轮和本轮都保留失败原件，未将时序修复或诊断补齐当作真实正式通过。
