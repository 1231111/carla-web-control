# 缺口二逐帧暂定判定与真实交付轨迹

共享 `SafetyVerdictTrace(fullFrozenPlan).observe(frame)` 只消费已收集的同 Run 原生证据，不访问世界、服务或算法。运行时将结果写为帧顶层 `safetyVerdictCheckpoint`，仅评价和归档消费。[结构化结果与源码摘要](gap2-safety-verdict-trace.json)。

checkpoint 版本 `aw-hil.safety-verdict-checkpoint/1`。每车输出累计去重事件数、几何接触数、本帧新增原生引用、证据状态和首次失败翻转。全部 `final=false`；无接触的暂定值为 `no-collision-observed`，永远不写 passed。正事件或可复算几何接触一旦累计，后续帧不能回退；只在实际观察/交付的帧记录首次 `failed` 翻转，不回写早期帧。

真实迟到事件引用保留原始发生帧/仿真时刻、窗口起点、`F+graceFrames` 和 `eventTime+0.05*graceFrames`、实际交付帧及本次 checkpoint 的原生仿真时刻。原生事件时刻必须与实际帧差的固定 0.05 秒关系一致（绝对容差 1e-6）；原生时间戳、raw payload、摘要、来源绑定和交付元数据独立校验。上述仿真时刻不是网络 wall clock 延迟。

未通过 `frame()` 实际交付的终态缓存原件标记 `channelDelivery.disposition=pending`。其 receivedAt 字段仅是诊断位置，不表示真实已交付；不生成 checkpoint 正事件引用、不进入已观察碰撞计数，且阻止完整零碰撞通过。丢失原文、冲突副本同样不能被晋升为正事件；真实独立几何接触仍判失败。

平台仅在原档至少一帧带 checkpoint 时启用整段验证：逐帧重新计算并精确核对，缺项/篡改留 `safety-checkpoint-invalid`；返回 `safetyVerdictTrace` 和 `transitionRefs`，来源明确为归档原生帧重算。归档 append 检查结构及身份；seal 要求全有或全无，并以完整 frozen / timeline 独立重算、规范 JSON 精确比较，错误时不生成 seal。旧无字段档案不补写 trace。

验证：7 个关联平台评价文件 **109 passed + 34 subtests passed**，新增 tracker/checkpoint **14 项**；归档原 69 项加新 21 项，在最终共享时刻校验后 **90 passed**（归档代理复跑）。三个共享/评价/新测试 Python 文件 AST 通过。旧七个 policy Run 逐个纯函数复评，payload（去不可变评价引用包装）与原件逐字段完全相同，没有新增空 trace 或 pending=0，未改历史文件。

新静态接触校准 Run `f5641d92-8baa-410f-8463-238bfa297e53` 的 180 帧已只读核对：30 个真实事件均为主车对 `otherActorId=0` 的原生环境接触，两个冻结车辆的 OBB pair 零重叠、最小间隙约 10.081752m。对原始证据在内存重放 tracker，首次翻转为相对帧 103，此前全为暂定无观察，之后保持失败。此重放仅为派生校验，不是在原历史中补 checkpoint，也不能替代下一次正式采集/封存。几何仅证明冻结 ego/lead pair 分离，不声称静态建筑碰撞已有 OBB 覆盖。

本代理修改仅共享合同、平台评价器及新测试；归档切片由独立代理修改。未修改算法、阈值或历史，未启停服务或操作 CARLA；新正式 Run 与普通用户浏览器验收由主代理继续核对。`productionAccepted=false`。
