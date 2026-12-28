# V1.2.89 四项闭环实现与正式取证报告

任务批次2026-12-25，实际采集2026-12-26。代码已在既有模块实现、测试、构建，并通过正常Redis登录、生产公开任务冻结/启动入口执行12个本轮正式CARLA Run，包含修复前失败尝试。**四项完整验收未通过，productionAccepted=false。未提交、未推送。**

正式Run由production simulation唯一世界写者执行，没有用临时服务或直接SDK控车代替。软件fixture、隔离协议测试、只读派生复核和正式Run分开标识。本报告的官方Model3只用于对应碰撞、超车放弃、共享路口验证，不代表自制资产已经原生生效。

## 四项状态

| 项目 | 已实现与正式事实 | 未闭环或未实现 |
|---|---|---|
| 编辑场景到正式Run | 精确资产原件/版本/原生资格闭包预检、冻结再验、结构化阻断/下一步；标线原生未接入并阻断依赖。真实灯资产保存422，历史版本预检阻断，没有假任务 | 本机只有未获原生资格的灯，没有自制engineVerified主车。完整编辑→发布→冻结→正式Run正例、完整制作场景绑定未验证资产的公开冻结负例尚未完成；实际最早失败是缺主车保存门禁，不能说完整冻结负例已验收 |
| 连续安全观测 | 每车评价专用碰撞sensor、版本化来源冻结、事件来源/接收序号/帧/时间、receipt与异常/终末incident。正式400帧Run记录307有效碰撞，场景/整体failed；另400帧零事件Run保持inconclusive | CARLA1.0 event-only API无可验证callback-drain watermark，所有正式receipt.complete=false；完整零碰撞来源未接入。正式迟到/丢失注入仍未完成，fixture回归不代替正式验收 |
| 主车自主超车 | 原生逐帧变道/横移/净距/居中/回道及放弃/中止观测与严格评价；剧本不写主车控制。正式140帧主车静止、5秒放弃，场景/整体failed，101个持续区间引用 | 缺能自主超车的规划/控制/端到端对象；主车全过程及两轮一致正例、变道中止正式负例未完成。NPC换道/脚本控主车/合成横移不替代 |
| 共享路口四车 | 原生junction189、四车独立路线、显式政策预约让行/顺序/速度、双ACK与F+1控制回读、独立真值占用判卷。两次1600帧所选指标通过，第二次从浏览器配置冻结启动。三故障正式Run原生停车/清理/归档回放已核 | 完整无碰撞仍受原生水位阻断；中心采样占用不是车体扫掠证明。只验证本次直线参考候选，不推广为曲线导航或自动驾驶质量；真实台架排除 |

## 正式证据索引

完整12次尝试、冻结对象/场景精确版本、SHA与原件路径见[formal-run-index.json](formal-run-index.json)。主要证据如下；运行completed与判卷passed分别记录。

| 工况 | Run ID | 帧数 / 正式结论 | 评价原件 |
|---|---|---|---|
| 原生碰撞307条 | d745ebdf-f861-42b7-bcb4-5b74ec09df57 | 400 / failed | [评价](collision-positive-v2-evaluation.json) |
| 零事件证据不足 | 10d466eb-c351-48c0-a6e8-3236c40e0e60 | 400 / inconclusive | [评价](collision-zero-v2-evaluation.json) |
| 主车放弃超车 | e3deacb9-1e0f-42ae-883d-91bbaec091d2 | 140 / failed | [评价](overtaking-abandon-evaluation.json) |
| 四车第一轮 | 0384c5f3-68b2-4ef4-9abf-936b43e6fcd7 | 1600 / passed（所选指标） | [评价](shared-positive-proxy-evaluation-review.json) |
| 浏览器四车 | 1dd0430b-2467-4fc3-8040-103acbc5c4ad | 1600 / passed（所选指标） | [评价](shared-browser-evaluation-final.json) |
| 云控拒绝 | 884fe904-f96b-4dd3-8fdc-fe24366390f8 | 20 / failed | [评价](shared-reject-v2-evaluation.json) |
| 云控超时 | 50aef19d-815a-4c5c-8374-de86e61fb469 | 20 / failed | [评价](shared-timeout-v2-evaluation.json) |
| 云控进程退出 | e4d85bc0-188b-425f-84e1-61e5a94ba37b | 20 / failed | [评价](shared-crash-v2-evaluation.json) |

原生碰撞输入帧815559414–815559813，307个有效回调及场景引用逐条匹配；另1条正式区间外F+1终末回调只留痕不计分。[归档](collision-positive-v2-archive.json) / [回放](collision-positive-v2-replay.json) / [独立复核](collision-positive-v2-independent-review.json)。零事件[归档](collision-zero-v2-archive.json)仍不允许无碰撞通过。

超车放弃输入帧810348639–810348778；810348640开始、810348740放弃，实际5.0000000745秒，横移0；主车被测输出执行，未由剧本驾驶。[归档](overtaking-abandon-archive.json) / [回放](overtaking-abandon-replay.json)。

场景精确版本：碰撞`6e7fc97c-898a-4d19-8d1d-0de1a2b2aebd`，超车放弃`1f3c3762-7c01-4000-a106-536af7de0ccc`，共享四车`3bbebd3a-7769-4c60-b022-59548a74128b`。车端对象`32d2d319-813c-4f08-a5ea-de7ec3b8423b / reference-control-20261226-v1`；云控对象`958ad555-8630-4538-bbf2-026e2b00b540 / shared-reservation-20261226-v1`，政策`aw-hil.shared-conflict-reservation/1`。故障对象独立版本/argv冻结，全部摘要在对应task和索引中；没有改参考感知/控制算法或调阈值。

生产归档路径`modules/data_storage/services/archive-service/data/exam/<RunID>/`。公开读取`/api/v1/exam/runs/<RunID>/{archive,replay,evaluation}`，长回放用`archive/manifest`和带同seal的`archive/frames`页。报告内JSON为本轮复制核验的原件，生产frozen/seal/帧未覆盖。

浏览器四车1600帧：[归档](shared-browser-archive.json)、[回放](shared-browser-replay.json)、[最终不可变评价revision](shared-browser-evaluation-final.json)。8000次候选输入无GT/fixture或时钟错配；6400分车路线/F+1控制回读匹配，12800次双ACK匹配，4个原生碰撞绑定和6400份receipt身份连续，complete均false。四车按序完成，共享区最大占用1、冲突0/顺序违规0，最终速度0。[独立复核](shared-browser-independent-review.md) / [安全复核](shared-browser-safety-independent-review.md)。

两次四车相对入出帧[54,302]/[356,642]/[696,947]/[1001,1284]及逐帧运动相同；第二轮浏览器将4点导航改为同首尾2点，criteria空parameters/数字序列化也有差异，不称全冻结字节相同的复测。控制评价误用全局主车路线已修成严格各车冻结路线，旧revision保留，新revision复评；未选阈值的路线误差只有数值、passed=null，不称质量通过。[路线复核](shared-browser-route-metric-review.json)。

三新v2故障原始原因分别algorithm_rejected/timeout/crashed，前20确认帧、第21次故障及原始algorithmReceipt归同Run incident。每例3帧原生制动确认，运动车速度约0.65329→0.30448→0.019246m/s，其余三车0，达到既有<0.1m/s停车判据，清理registry空。归档有聚合原生控制确认和逐车速度，未存逐车原始STOP控制分量，不能从原件重新计算每个分量。[三负例完整复核](three-negative-final-review.md)。修复前3个invalid_fields尝试保留原结论，不充当成功负例。

## 浏览器与截图

使用既有身份正常Redis登录，产品页面`/ai-exam`，没有注入token/隐藏页面状态。主验收尺寸1920×1080，不改用户Chrome场景草稿。四车场景通过产品API发布；第二轮由浏览器选择已发布版本、cloud→control顺序、填写4真实路线/共享区/5阈值、预检→冻结→启动→状态→评价→同封存分页。task为`6a7b718f-c011-45f7-95bf-7f7902e97215`。其余blocked流程截图不冒充完整正向验收。

| 流程 | 截图 |
|---|---|
| 历史场景资格明确阻断与下一步 | [阻断页](browser-scene-blocked.jpg)，真实未验证灯保存前提见[API记录](gap1-public-api.md) |
| 同Run碰撞307/原生关键帧/总体和场景failed | [原生碰撞判卷](browser-native-collision-failed-final.jpg) |
| 零事件inconclusive/场景blocked | [证据不足](browser-zero-inconclusive-final.jpg) |
| 主车5秒放弃/101帧引用/总体和场景failed | [超车放弃](browser-overtaking-abandoned-final.jpg) |
| 四车配置冻结、正式评价与回放分页 | [冻结](browser-shared-task-frozen.jpg)、[评价](browser-shared-evaluation-final.jpg)、[回放9–16/1600](browser-shared-replay-page2.jpg) |
| 云控原始拒绝原因 | [拒绝](browser-shared-rejection-final.jpg) |

## 代码、合同与验证

能力仍归既有七模块。关键变化：scene-editor规范/TS/UI的可选严格`returnToOriginLane`及标线状态；platform资格/冻结/结构化阻断、`exam_archive_reader.py`、严格超车/正碰撞下界/分车路线判卷；simulation原生评价源预检/每车创建/监听/清理与只观察超车、云控原始失败receipt；cloud显式policyVersion/预约/出区停车/自包含候选及故障包装；archive安全receipt/终末incident/同seal有界页；shared安全合同按需打包。主站显示总体/场景/算法独立判卷、实际值和有界关键帧，切Run清空旧证据、拒绝迟到回执，同seal分页。没有新模块/服务/依赖，没有CARLA C++或建模支线。

新增/修改合同包含`aw-hil.safety-observation-receipt/1`、`aw-hil.evaluation-sensor-binding/1`、`aw-hil.cloud-vehicle-routes/1`、显式共享政策、`aw-hil.exam-archive-manifest/1`及`aw-hil.exam-archive-page/1`。旧冻结/评价原件不改；缺新的评价来源声明的旧任务须重新冻结，不偷偷补历史。完整最终发行成员及SHA在[final-source-and-native-state.json](final-source-and-native-state.json)，仓库开工已有大量未提交工作，不把全部工作区差异冒称本轮新增。

测试按本轮引用选择；集合交叉不相加：

| 修改 / 回归 | 实际结果 |
|---|---|
| 场景资格/资产/冻结/编辑器 | 相关回归通过，详见[缺口一](../ai-exam-20261225/closure-v2/gap1-editor-run.md)；真实API422/预检阻断见[原件](gap1-live-api-failure-path.json)；>256KiB合法大计划预检6 passed，不改算法帧上限 |
| 安全/超车/原生接线 | 最终simulation关联87 passed；platform碰撞/超车/归档链46 passed、16子断言；工具新来源声明/旧reuse拒绝30 passed；[说明](collision-source-fix.md) |
| 云控/registry/任务/归档 | cloud25/6子断言，registry25/2，task12，runtime最终12，archive24；实际独立ZIP解包导入、cloud候选构建执行与故障包装通过；[子报告](../production-closure-20261225/cloud-shared-implementation.md) |
| 分车路线评价修复 | 34 passed、34子断言；各车贴自身路线误差0，交换路线产生30m/π并失败，缺失/重复/None严格拒绝，不改阈值 |
| 长归档/权限/代理 | platform51；archive首轮31与追加7（交叉）；mTLS reader允许、writer/sensor-only拒绝；实际Vite13秒HTTP通过，5173正式长评价200约26.93秒。最初12秒错误保留原件；[分页报告](archive-pagination.md) |
| 页面/API/请求 | 最终UI/API24 passed，包含真实shape307/5秒、原生帧引用、切Run清理/迟到保护/分页；代理及关联4文件34 passed（交叉） |
| 类型/构建/合同 | 主站最终npm run build含vue-tsc通过，2051模块、index-CUi2euyk.js；编辑器类型/构建1774模块通过；publish-contract --check通过，原大分块/背景图提示保留 |
| 独立部署 | 最终package_service测试12 passed、777子断言；新增reader移入所属moduleBundles，九服务release_inputs全部通过；无机器凭据入包 |
| 最终现场 | CARLA1.0客户端/服务器匹配、原世界未变、异步恢复、无vehicle/walker/sensor残留、gateway idle；最终平台单独受控重载，其他服务保持；无提交/推送 |

主要实际缺陷均修复后新Run或新不可变评价复验：未挂评价碰撞sensor；F输入碰撞被F+1剧本评分遗漏；cloud失败envelope的null输出覆盖原原因；大计划误用256KiB帧hash；70MiB时间线整读受64MiB限制；Vite12秒中断长评价；分车指标误用全局路线。长归档在原服务内有界分页，聚合512MiB/100000帧/有限期限，逐帧算法256KiB未扩大，历史seal未重写。

## 未验收项与下一步条件

1. 缺口一需要已获原生资格的自制主车资产ID/精确版本和可访问库，才能验完整正向链及完整制作文档的未验证资产公开冻结负例。当前最早保存门禁不能冒充该验收。
2. 原生可验证帧结束碰撞收齐来源尚未接入；正式迟到/丢失注入、连续完整零碰撞正例未完成。软件fixture/固定等待/空队列/软件ACK都不替代。
3. 缺能自主超车的被测对象及版本/入口，主车两轮完整超车和变道中止正式负例未完成。不改现感知/控制候选或阈值凑通过。
4. 共享区当前证明中心采样时序和所选指标；完整碰撞/车体扫掠、曲线导航质量不扩张。真实HIL台架及目标性能不在本轮且blocked。
5. 超长聚合评价仍有明确预算，不承诺任意富数据最大帧任务都可整段评分。seal大响应确认歧义、原生spawn回执丢失时未知资源回收未正式注入；STOP归档缺逐车原始分量，按实际证据粒度报告。
6. 四车普通用户配置冻结运行评价/分页已走通；其它页面验证的是实际失败/阻断，不称缺失正向链通过。完整四项证据及用户签收未齐，本轮停止在上述前提与验收缺项，productionAccepted=false。
