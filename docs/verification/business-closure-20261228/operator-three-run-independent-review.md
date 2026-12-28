# 普通操作员三轮正式 Run 独立只读审计

本轮物理原件、普通平台身份、页面评价及封存分页核对通过；**可播放二维轨迹及其普通用户截图仍待第二阶段验收，当前不据本报告将 gap2Accepted 改为 true**。`productionAccepted=false`。

本审计不启动服务、不操作账户或浏览器、不连接 CARLA，不改历史 frozen/frame/seal/revision。只读取本机已生成的真实原件和主代理捕获的浏览器响应/截图；仅新增本审计脚本、机器记录及本文。复算脚本 [audit_operator_runs.py](audit_operator_runs.py) 与完整结果/逐文件 SHA [operator-three-run-independent-review.json](operator-three-run-independent-review.json) 可独立复核。

## 普通用户及业务操作

平台用户 `06cadef7-d9c3-4ee1-99dc-3c30e00c5a56`，名称“业务闭环验收操作员”，**平台角色 operator，非 admin**。登录记录、既有独立身份审计、页面账户菜单“操作员”一致。截图 `03-operator-identity.png` 已人工读取，未用运行凭据角色代替平台角色。

场景 `0f8dc46c-da58-4d6f-a747-50a8edf1337a`、精确版本 `d0ea51f2-8768-4621-ad27-90f0b6e60347` 的模块内官方发布原件 ownerId 与三份任务、Run 及评价 revision ownerId 一致。文件导入、读取真实原生来源、官方发布、资格预检、任务冻结、启动均有真实页面响应及截图。捕获网络记录中，一次官方发布、三次任务冻结、每任务一次启动均 HTTP200；任务页面响应与平台不可变任务记录完全一致。

当前索引 28 份截图已逐个核存在、记录 SHA。人工读取账户身份、三份评价和越权拒绝五张关键截图：三份屏幕结论与下表完全一致；`28-operator-private-run-denied.png` 显示“考试记录属于其他用户”，先前结果已清除。身份创建和受保护凭据设置单列为准备工作，不算页面业务通过证据。

## 正式结果

三轮均为唯一 production simulation 执行的新正式 Run，冻结 seed **29001**、事件宽限 **2 帧**、OBB 膨胀 **1.0**、容差 **1e-7 m**、同步步长 **0.05 s**。被测对象 `32d2d319-813c-4f08-a5ea-de7ec3b8423b / reference-control-20261226-v1`，配置摘要 `a30e62f4534ea1376ce7522b3851fb72753bc29e68e4f976cb627538a7f72d71`，未改算法或阈值。

| 工况 | Run ID | 帧与原生范围 | 整体 / 场景 / 算法结论 |
| --- | --- | --- | --- |
| 静止无碰撞 | `79ab1942-53ae-46e6-990b-54dc0e83afaa` | 80，1601151919–1601151998 | passed / passed / passed |
| 已知丢失 | `c275e34e-689f-4e37-8742-625b22e026b3` | 108，1602340752–1602340859 | inconclusive / **blocked** / inconclusive |
| 窗口内迟到改判 | `0077dc5e-3c65-4803-b730-837dc43fc114` | 108，1603136554–1603136661 | failed / failed / failed |

三份物理目录分别为 `modules/data_storage/services/archive-service/data/exam/<Run ID>/`。机器记录列精确 Task ID、executionId、frozen SHA、seal SHA、revision SHA、页面截图路径、逐帧文件摘要及原生回调。三个终态原件均 cleanup/worldRestoration 确认，release 逐项绑定 claim、frozen 和 seal；本审计未调用任何 finish 或恢复动作。

## 原件与评价复核

296 个原始帧逐一核对磁盘字节 SHA、封存索引、Run/world/frame/time、连续 0.05s 时钟、冻结计划和场景版本，均匹配。按冻结来源逐项核对 mandatory frameReceipt，事件来源没有放进每帧必到分母；296 份必到收齐回执完整，296 帧 OBB 由独立共享 SAT 再算，冻结参与者间重叠均 0。

296 次被测算法请求均按冻结勾选目录验证、无真值；输入与输出严格同 Run/vehicle/frame/time。接受的原始输出控制量、运行记录控制量和 F+1 原生回读逐字段一致。未用合成心跳、复制前帧、脚本轨迹或诊断副本补正证据。

三个页面评价 JSON 去掉 reference 后，与纯评价器读取完整原始帧及事件/incident 的独立复算结果、模块内不可变评价 revision **逐字段完全相等**。相应评价 revision 摘要为：

- zero：`fbdb990f8a84b8286608d27d7451b3ff5749ae5eb558fdd0a3ae7b508d123ec5`。
- drop：`01c2fdd01572409edd50ac06a3b82405ca4cbf629f3192250880606e37179692`。
- late：`52bdb2c8f28e3c660b82d49fdbb3975fe55c6b905fd060bc4cc32845e7a437aa`。

zero 的前两页共16帧、drop/late 各14页完整108帧，页面 manifest 与磁盘 seal+frozen 精确相等，每页 timeline 与对应原生文件范围逐帧相等，同 Run、同 seal、offset/nextOffset/done/count 均匹配。**这些分页是已验证原件索引，不在本阶段冒称可播放回放。**

所有读取的 task/run/scene/revision、frozen/frame/seal、claim/release 文件在审计前后摘要相同。

## 真实丢失与迟到

drop 冻结 `{"kind":"drop","participantId":"ego","occurrence":"all"}`。唯一真实原生事件在帧 **1602340855**，`collision:ego / sequence=1 / actorId=181 / otherActorId=0`；仅存 `dropped` 原件诊断，注入计数1、missing1、已交付事件0、几何0。整体证据不足，剧本规则因缺事件证据 blocked，禁止把 0 当零碰撞通过。

late 冻结 `{"kind":"late","participantId":"ego","occurrence":"all","delayFrames":1}`。原件帧 **1603136657**，`actorId=185 / otherActorId=0`，原始冲量、帧号、时间戳和 payload SHA 不变。实际帧 **1603136658** 才交付，宽限截止 **1603136659**；withinGrace1、graceExceeded0。原事件帧的真实检查点仍 `no-collision-observed / final=false`，下一帧在接收原事件后转为 failed，终判 failed；同时按两路不一致规则保留证据完整性不足。没有先写最终 passed 再伪造改判。

两例原事件位于相对首帧差103，即**从1计数第104个输入帧**，不能与0起点 offset 混称第103帧。原生 `otherActorId=0` 为地图静态接触，冻结参与者 ego/lead 包围盒全程分离，不能将此解释成全地图几何无碰撞。

## 注入不改变物理的对照

drop 和 late 的108个相对帧，去掉绝对 Run/world/frame/time/native actor ID 后，保留原始 OBB center/axes/halfExtents/SAT、主车位姿、速度、被测控制和原生回读，**全部数值精确相等，0个不一致帧**。两个真实原生回调归一化后同发生位置、来源、sequence、静态对象ID和冲量完全相同；区别仅为通道 dropped 与迟到交付。

与此前正式 `029bc076-607c-48f3-a68b-8f2096b5bb82`（同 seed29001，场景精确版本 `46e7a2e4-d6d3-4351-ab01-1b37cfe21b01`）的108帧静态接触原件作同方法对照，也全数值相等。新旧发布版本不同，**仅证明物理对照相同，不宣称两份冻结任务字节相同**。

## 验证执行与余项

在仓库根目录执行：

```powershell
& 'C:\Users\abc\AppData\Local\Temp\aw-hil-module-ownership-venv\Scripts\python.exe' docs/verification/business-closure-20261228/audit_operator_runs.py
```

最终退出0，机器结果 `passed-with-visual-playback-acceptance-pending`，errors为空。该脚本读取真实原件、调用纯校验/评价函数，只写本审计 JSON，不接引擎或调用产品接口；不代替真实普通用户操作。

后续仅补已规划的只读二维轨迹播放器普通用户验收：播放/暂停/逐帧/seek、迟到实际交付与检查点翻转、drop 未交付诊断、同 Run/seal 截图及跨 Run/过期读取拒绝。未完成前，本文保持 visualPlaybackAccepted=false、gap2Accepted=false。没有开展缺口一、主车超车、共享四车或真实台架验收，生产总验收始终 false。
