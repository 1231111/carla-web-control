# 编辑器同发布版本正式运行闭环

当前为缺口一实施与真实验收记录：**缺口二已通过；缺口一未通过；缺口三、四未进入本轮施工。`productionAccepted=false`，未提交、未推送。** 本报告随实际验收更新，软件测试、预检200或启动200不作为正式运行通过。

## 已实现并部署

在现有platform、scene-editor、simulation及原工作站内补充真实当前原生目录、内容寻址资产引用、来源感知保存发布、原编辑器场景/版本/摘要进入正式闭包、冻结和启动再次读源。未建立第二份场景库、资产库、世界写者或服务；没有制作内容包或生成相似模型。

原生地图无3D几何、原生Actor无GLB时，编辑器明确只给位姿标记。自制GLB仍按实际原件/坐标校验；运行资格独立检查。天气编辑未接入、标线原生运行未接入均明确阻断依赖，μ仅设计字段，不能写成已生效。

代码、测试和发行原件见[后端实施记录](../business-closure-20261228/gap1-backend-implementation.md)、[前端锁源](frontend-implementation.json)、[独立源码审查](source-independent-review.md)、[路线点现场修复复核](routepoint-hotfix-independent-review.json)。原路线点从空route新增时混入yaw及未标dirty的问题已修，没有放宽文档校验。编辑器最终369项、主站95项及两前端类型/构建通过；各组重叠不相加。

## 普通用户原版本正向流程：尚未通过

普通平台operator `06cadef7-d9c3-4ee1-99dc-3c30e00c5a56` 标准SSO进入编辑器，实际保存并显式发布：

| 内容 | 精确身份 |
| --- | --- |
| 场景 | `b722dc70-c57e-4b0f-a93c-c3a2afb4ee2a` |
| 正式选择的编辑器v2 | `e6135ba9-d178-4963-81f5-49f6ccae6ade` |
| document SHA | `63b30aebf3eb81b6b8bc605e114995c00ab4d94e1d62479c751c9181f22b96c6` |
| official-plan SHA | `126969342482ffdfedd0147752543a25448ad5ef360a9a962be31bf5c5a35ceb` |
| 真实source SHA | `6bfc1562288b7aedefee29a349655d7421f6f040f9145956598ad066e3942304` |
| 地图 / 世界 | `Carla/Maps/Town10HD_Opt` / `14285400470314357154` |
| 两Actor资产 | `carla-native-33ee2235d7efbcbbf78d769d4660c1d30d6c1ef8bfaa49a696769bd444d0df61@1`，精确原生 `vehicle.tesla.model3` |
| 被测对象 | `32d2d319-813c-4f08-a5ea-de7ec3b8423b / reference-control-20261226-v1` |
| 条件 | seed29001，100帧，dt0.05s，目标速度2m/s，事件宽限2帧，response_rate≥1 |

主车由DUT控制，Actor.route为空；导航意图另冻结task.route。NPC初速2m/s、有两点路线及time≥1s触发的set-speed0/acceleration2/duration1剧本；必须满足主车collision-count≤0。保存、发布、预检、冻结、启动均走正常页面，未用独立official-scenes另发UUID替代。

| Run / 任务 | 实际状态 | 正式帧与评价 |
| --- | --- | --- |
| `650a0395-3c30-423c-8ee8-f9212c84c278` / `d4eb8a61-0023-4474-92b1-9f97daa8e5cd` | NPC原生初速度核验失败，cleanup/release/world恢复确认 | 0/100，failed；缺native timeline，不能给零碰撞通过 |
| `ee983772-57ad-485a-a563-917299097c24` / `e1df7bdf-cdab-416f-a493-c263822c2bf1` | 两相RELEASE已原生确认，NPC请求2但物理步后1.710071446450532，原0.05容差严格拒绝 | 0/100，failed；封存0帧，实际页面回放明确阻断 |
| `178474f0-f7e7-452c-aeb3-3d098f6dd3a5` / `2c443321-b45f-4f48-b814-8e4868934042` | 原生空挡manual=true/gear0已确认，下一物理帧仍为同一速度1.710071446450532，原0.05容差严格拒绝 | 0/100，failed；评价、0帧封存、实际回放阻断与清理/释放一致 |

去掉仅Run/Task身份后两冻结完全相同。首轮失败帧没有速度/控制测量，不能把cleanup速度当作失败帧值或倒推根因。首处修复补齐“释放控制→唯一准备帧确认→设置冻结初速→下一准备帧核速”与失败诊断，关联149项通过，但第二次真实Run证明该修复尚未解决初速衰减；不能称已修复现场问题。

失败原件、不可变评价、seal/release和实际截图由[首轮独立审计](preparation-failed-run-independent-review.md)、[第二轮机器审计](preparation-failed-round2-independent-review.json)逐项核对。原件目录分别为`modules/data_storage/services/archive-service/data/exam/<Run ID>/`。首轮seal `4f64593a75310dbfef6d0f24fde858fa4b7a4c241666fec8581e98c15104c532`；第二轮seal `6f39b9ea26a7ea94292991f66ab12112778f9e7a4b6e807eec3aa689f3eec388`。不重启或覆写这两个Run。

第三轮空挡候选实测失败，seal `367e5eed577b89f90ecd0da8ea99a7cea08494a819d659c0cfb6d1a64126adca`。F1692815534和F1692815535两帧分别确认空挡与速度回读时仍为空挡；vx/vy/vz及速度与第二轮逐数值相同，不能把发动机制动认定为已测根因。F+1正式自动挡交接仅获软件测试，实机未到达该阶段。[候选实测记录](neutral-initial-speed-native-attempt.json)、[第三轮独立审计](preparation-failed-round3-independent-review.md)与原始页面响应保留，不将候选源码审查通过改写成实际成功。独立审计实际复算评价并核对39–41截图、旧历史和三轮去身份后的冻结一致，全部通过失败分类与保护检查，不代表该Run通过。

## 完整未验证自制资产负例

普通用户建立原生ego＋实际既有`aw-hil-traffic-light-design@1`完整场景，正常保存/独立读回，再显式发布不可变v2：scene `18009594-5bdf-4acc-bfb2-866cca74d1e1`、version `9d0ea0da-07e5-4e19-bccc-7d710ab1cad9`、document SHA `97fc46a0011a2fdfa233857beb1f568e104331950da597cb35b4575c030edefe`。这次不是“缺ego保存422”的旧负例。

页面正式预检返回readyToFreeze=false，具体`quality_review_missing / assets.qualityReview`和下一步可见；用户点击冻结后，前端按该真实预检阻断，**没有发送POST task**。另用同普通operator正常登录执行单次补充HTTP冻结，除场景/版本外沿用正例条件，服务端422同原因；该scene前后任务及Run均0，scene/实际资格记录SHA不变。补充HTTP不是页面流程替代。见[页面冻结记录](browser/negative-freeze-attempt.json)、[发布读回](browser/negative-published-scene.json)、[补充服务端拒绝](supplemental-negative-freeze-http.json)。

没有批准自制灯质量、修改engine资格、改用官方相似灯或制造内容包。此负例只证明未验证资产被拦住；自制资产正式生效仍卡质量/内容包/原生蓝图、碰撞及灯态验证。标线无本轮可运行原件，软件明确阻断仍保留，不能声称实物负例已验。

[完整自制负例独立审计](custom-asset-negative-independent-review.json)已经通过：实际保存/发布文档与磁盘v2精确相同，四张真实截图已逐图检查，页面冻结确实没有POST；补充422正文、前后零任务/Run及原资格SHA一致。`negativeGateAccepted=true`只指该拒绝门禁。

## 页面与部署证据

[截图索引](browser/screenshot-index.json)包含同普通operator的保存、发布、预检、冻结、启动、失败评价/归档和负例路径。28/29实际显示首轮完整RunID及failed/0帧；32显示第二轮failed；33显示零帧回放阻断。22/23为早期截取位置，仅原始响应证明失败，不拿它们当结论可见截图。原始业务响应与raw正文保留，认证/SSO凭据未记录。

[三服务初次部署](affected-services-reload.json)及[初速两相网关重载](initial-speed-gateway-reload.json)分别说明实际运行checkout、被重载进程及保留依赖；第二次仅gateway39044→39244，334份既有证据/原凭据/其他服务/同CARLA世界保持。独立ZIP供交付复查，不能冒称现场从ZIP部署启动。

计数澄清：上述两相重载报告的334条摘要含3条正反斜杠路径别名，实际是331个唯一文件，均通过摘要核验；没有文件丢失或内容差异。[空挡候选重载](neutral-initial-speed-gateway-reload.json)已先规范化路径，39244→36628，336个唯一历史文件及其他服务/凭据/同world保持。[三次尝试后只读探测](after-three-attempts-native-idle.json)确认原326个基线文件未改，世界异步、fixedDelta=null、无车辆/行人/传感器残留，网关无活动占用。39–41实际截图覆盖第三轮failed、0帧与回放阻断。

## 当前剩余门禁

继续按真实SDK语义解决非零初态初始化，不改原v2、2m/s请求、0.05容差、算法或判定阈值；两轮新任务同版本/同种子真实正式帧、同Run评价封存、普通用户实际完整回放及独立复核全部通过后，才可判缺口一闭合并进入缺口三。当前仍`gap1Accepted=false`、`productionAccepted=false`。

本机CARLA1.0随包`PythonAPI/python_api.md`说明`set_target_velocity`在物理步前施加，受摩擦等外力影响；`get_velocity/get_control`来自上次tick缓存，设置后不推进也不能作新状态回读。显式空挡候选已经实际失败，停止继续策略试跑。候选最终23文件348项/74子测试、gateway模块检查、172成员ZIP及[独立源码复核](neutral-initial-speed-independent-source-review.md)均通过，两个业务文件新增准备控制/真实挡位诊断/首正式交接门禁；这些软件结果不能替代正向实机。没有恒速override、速度补偿、关闭物理或视觉轮转证据。

进一步的真实准备段初始化需要新增任务冻结数据与合同版本。[待批准的具体变更范围](initialization-contract-decision.md)已列原因、方法、模块/API/数据/测试、风险和回归；按根AGENTS.md第38行，批准后才更新规格及实施。当前保持原v2、原速度及门禁，等待该合同决策，不进入缺口三、四。
