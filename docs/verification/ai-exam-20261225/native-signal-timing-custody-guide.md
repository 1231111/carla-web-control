# 原生交通灯接口与时长归属说明

这份说明描述已取证的原生接口边界，供正式场景版本和评价报告引用。灯态输入走 `traffic_light_observation` 的明确规划输入选择，由 CARLA 原生 `get_state()` 和冻结停止线几何组成；它不是相机识别结果，不提供给端到端对象，也不是评价真值字段。

## 发布前

官方原生来源读取每个地图灯的完整身份、OpenDRIVE ID、pole index、灯组成员和三种实际时长（red/green/yellow）。这些字段进入官方原生 manifest 摘要。带 `signal-state` 剧本动作的新官方场景必须携带这份 timing group 目录；旧场景可继续读取原始来源，但缺少目录的新的持续控制会在第一次世界写入前阻断。

停止线由选中的灯的 `get_stop_waypoints()` 和真实 driving lane 宽度生成，场景冻结保存线段、接近航向和精确 map actor binding。运行时不会自动选择附近灯，也不会以剧本动作意图作为灯态观测。

## 准备与运行

准备阶段记录真实 `elapsedTime`，把选中灯三种时长延长到 `elapsed + 场景剩余时长 + 0.1s`，随后由唯一 WorldClock 推进一步确认这些时长和组内其他灯的时长。每个 signal-state 动作还按本帧剩余 duration 计算 horizon，写入后必须在 F+1 读回实际状态及时长。`timingWritten`、requested/readback horizon、组内未改动成员和 `freezeWritten=false` 都进入回执。

CARLA 的 `set_state` 和时长 setter 是原生 RPC，getter 读确认 ActorSnapshot；立即 getter 不能证明写入发生在目标帧。系统只在 F+1 状态相等时发 `script-action-confirmed`，自然计时状态翻转、组内其它灯时长被连带改变、冻结标志外改或身份/世界摘要变化都会失败并保留原因。

## 清理与已知边界

清理逐个把实际改变的灯时长恢复原值，在唯一确认帧读回整个 group；不调用 CARLA `freeze()`，因为该接口冻结整组。恢复回执报告时长、状态、存活和冻结标志；CARLA SDK 没有安全的单灯 elapsed phase 恢复合同，因此 `elapsedPhaseRestored=false`，系统不把它改写成已恢复。正式报告需要同时展示该边界和实际恢复帧。

moving-red-06 已重算 320 帧冻结/时间线摘要：速度触发红灯、红灯输入进入 planning/control、线前 1.855m 停车满足 8m 判据、301 次 hold F+1 读回、其它 group timing 未改变、原时长恢复成功。碰撞事件没有原生每帧 drain watermark，collision coverage 仍标记 unavailable。
