# 四车三类 v2 负例独立只读复审

日期：2026-12-26。仅核对本轮三份新正式 Run 原件、模块内 frozen/frame/incident/sealed 文件及回放，不使用之前 invalid_fields 运行替代。不修改源码、世界、服务或历史证据。逐项摘要及原始失败 receipt 另存 `three-negative-final-review.json`。

| 注入 | Run ID | 原因 / failureCode | 失败帧 | 实测交换耗时 |
| --- | --- | --- | --- | --- |
| 拒绝 | 884fe904-f96b-4dd3-8fdc-fe24366390f8 | algorithm_rejected / explicit-negative-test: reject | 815946598 | 13.6285 ms |
| 超时 | 50aef19d-815a-4c5c-8374-de86e61fb469 | timeout / algorithm reply deadline | 816051878 | 1016.7465 ms，冻结 deadline=1000 ms |
| 崩溃 | e4d85bc0-188b-425f-84e1-61e5a94ba37b | crashed / algorithm process closed stdout | 816221608 | 24.8843 ms |

三例均保留前 20 个确认输入帧，第 21 次云请求故障进入同 Run incident。failureCode、failureDetail 与原 algorithmReceipt 的 reason/detail 完全对应；拒绝例保留被测对象的 rejected candidate_output，超时及崩溃保留 output=null、released=true 和原始安全停止回执。没有被 invalid_fields 覆盖。输入、对象 ID、版本、配置摘要和失败帧均与冻结对象一致。

逐一重算 frozen 摘要、20 个帧摘要，并与模块内磁盘原件逐帧相等；incident 文件与 sealed 内容相等，sealed 原件与 API archive 元数据一致，回放 frames 与 timeline 完全相等。三份 sealed.json 的 SHA-256：

- reject：`a7a71b8930688e2cd43f9c30232c170965afd3b58fd6f25daf9df0bc8a5a100f`
- timeout：`4677ad5e073f37882e7247aec967be263f7316c99d96866c1d036d54f7711e3e`
- crash：`f5467cb9f4da4d608ae2ab4bdd2af1468693b9abbcd4d13f3242d88a7fb601dc`

前 20 帧每帧四车的 controlReadback 均匹配已接受被测车端输出与实际应用控制，nativeFrameId 都是输入 F+1，共每例 80 个回读。故障发生时 vut-1 速度为 0.82866156 m/s，其他三车为 0。

失败后由原生唯一时钟连续三帧制动。reject 为 815946599–815946601，timeout 为 816051879–816051881，crash 为 816221609–816221611。三例的每一步均带 `nativeControlReadbackConfirmed=true`、`dispatch=acknowledged-batch-no-tick` 及四车速度；vut-1 依次 0.65329292 → 0.30448009 → 0.01924603 m/s，vut-2/3/4 始终 0。最终达到现有 speed<0.1 m/s 停车判据，不将 0.01924603 说成数学意义的零速。

源码只读核对：AuthoringTransaction._brake 对每辆车下发 STOP；close 在每次原生帧推进后调用 _verify_stop，逐车 get_control 核对 throttle/brake/steer/reverse/hand_brake，全部匹配后才写该帧的聚合 `nativeControlReadbackConfirmed=true`。**归档未保存逐车原始 STOP 控制数值**，因此本复审可确认聚合原生回读声明、四车实测速降和源码路径，不能独立从归档重算每辆车的制动数值，也没有补造这些数据。

三例 cleanup.confirmed / authoringCleanup.restored / brakeConfirmed 均 true，unknownNativeWrite=false，errors 为空；连续两个清理检查帧的 remaining 与 inWorldRegistry 都为空。云 cleanup 状态 aborted，safetyStopRequired=true。四份评价专用 collision sensor 绑定分别保留原生父车 ID、独立 sensor/source ID，未进入算法输入。

评价 API 三例均 failed，并保留因故障提前终止造成的 frozen frame count not fully observed，未将其作为完整正例质量评分。证据证明软件候选拒绝、超时、进程崩溃时平台进入原生安全制动和清理；不代表物理台架失联验收，也不证明连续零碰撞收齐。productionAccepted=false。
