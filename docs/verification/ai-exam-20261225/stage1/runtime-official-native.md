# 仿真运行时：官方资产、同帧输入与四车约束

状态：已实现并完成接口替身回归；实际 CARLA 正式 Run 由主代理统一控制和报告。本报告不把替身测试、准备帧或独立原生复现写成正式 Run 成功，`productionAccepted=false`。

## 归属及实现

源码均留在所属功能模块的完整工程内：场景编辑器拥有 `api/app/official_scene_contract.py`；`tools/publish-contract.py` 向平台场景契约和仿真运行时发布独立快照。官方来源采用独立 `aw-hil.official-scene-plan/1`，不削弱上传模型的 authoring-plan/1、/2 审核、GLB、内容包或原生资格门禁。

官方来源包含实际服务器版本、世界、地图、OpenDRIVE 摘要、全部原生蓝图及完整属性/推荐值、原始标签、地图信号灯和实际出生点、原生天气。每个参与者的摘要明确标识原生目录元数据，不声称是 GLB。部署身份保护只读 `/api/engine/exam/native-source`。官方事务独立核对当前来源、绑定地图信号灯、复用原有 NPC/剧本/换道控制和唯一时钟；不写入天气、物理配置或路面摩擦。原生完整物理与摘要保留，静态配置校验另行排除原生轮子位置/速度观察量。`roadMu` 明确记录 unavailable/applied=false。

`map_lanes` 的地理投影来自静态原生地图 `(0,0)`、`(100,0)`、`(0,-100)` 三点，按世界/地图摘要缓存；没有读取自车或评价真值。定位、规划和控制的上游输出仍由同一帧输入合同传递。

ENU 倾角由 CARLA 原生旋转矩阵严格反射：`roll=+native.roll`、`pitch=-native.pitch`、`yaw=-native.yaw`；传感器安装转换采用其逆映射。测试以原生矩阵计算 `S R S` 与公开右手 RPY 矩阵逐项比较混合倾角，并覆盖加速度极向量、角速度轴向量与安装旋转进车体。纯剧本 yawDeg 控制链未改变。

四车采用独立 `aw-hil.official-four-vut-plan/1`，附四个精确 `testedVehicleIds`；正常 SceneDocument 的唯一主车规则保持。四个 VUT 的控制权显式注入同一个事务，不重复生成、不给剧本和交通基准双重控制权。每业务帧只执行一次云控交换，再将各车命令写入该车目标速度/约束输入，四个车端控制输出经唯一调度器和时钟写回。constraint-applied ACK 绑定全部命令摘要；native-readback ACK 只在四车控制均由 F+1 原生读回后发送。云服务回执、两阶段 ACK、云交换单独归入顶层 `cloudExchange`，车端交换保持每车身份。

异常终止使用云服务显式 abort 回执，保留未完成 ACK 阶段，不把 aborted 写成成功或补造原生 ACK。正常 close 的严格完成门禁保持。原生制动与清理仍单独确认。

当前正式四车约束通路支持 proceed/yield/stop。`control/1` 只有控制量，缺少车端语义 ACK 和真实车道完成证据；因此收到 change-lane 或非空 targetLane 会在约束 ACK、车端控制调用前拒绝，保留完整云交换 incident 并 abort/清理。没有让内部 NativeLaneChange 覆盖考生输出后伪称云换道完成。既有 ACK 格式/历史 reason 保持；constraint-applied 表示约束送达，native-readback 表示 F+1 控制量匹配，均不表示动作语义或换道完成。该新增拒绝路径定向 6 passed，不新增无来源的完成指标。

## 实测暴露的 SDK 边界及修复

主代理采集的原生证据见同目录上级 `native-spawn-reproduction-nullrhi.json`、`native-placement-reproduction.json`、`native-physics-reproduction.json`、`native-physics-dynamic-diff.json`。

- 新 SDK episode 的 frame=0/空 Actor 缓存须通过同一 world 的 bounded `wait_for_tick` 初始化，不重复新建世界句柄，不从只读路径 tick。
- spawn 成功回包在第一确认帧之前可能返回零 transform 和 registry alive=false。事务先验证完整 spawn 回包，再由唯一 WorldClock 推进准备注册帧，核对 snapshot/registry 后执行原位姿容差检查。未放宽位置、角度或初速度阈值。
- 行人胶囊原生高度修正不被自动篡改为作者请求；准备观测快照分别保留 requested 与 observed，超差阻断，主代理按实测发布新场景版本。
- CARLA 的空 `VectorOfVector2D` 是真实合法空序列。物理读回支持 bounded 原生 iterable，保留 `[]`，不可读/非有限字段报告精确属性路径。
- 原生出生落地属于准备过程：最多 100 个独占准备帧，实际制动控制和速度连续三帧满足既定静止阈值后才 ready；每帧记录 `preparationSteps`，`formalExamFrame=false`，不以固定 sleep 代替判断。
- 实测 `wheels[].old_location`、`wheels[].velocity` 是动态观察量，完整原文仍归档；它们不参加静态配置保持比较。质量、轮胎等配置变化仍阻断。
- 行人控制回读不一致保留精确 Actor、帧、expected/observed 与属性路径差异，不放宽速度或方向门槛。原生控制由已注入的 `client.apply_batch_sync(commands, False)` 确认下发后再进入唯一 WorldClock，避免把非确认异步调用当成已在该帧执行；替身对照可复现 direct 异步队列落后而 acknowledged batch 正常，实际下一轮验证由主代理报告。
- 原生灯 `get_state()` 返回上一确认 ActorSnapshot。脚本设灯仅写意图，只有 F+1 状态匹配才形成已执行回执；借用灯恢复先请求原状态，再用唯一 WorldClock 推进并确认。自然计时器翻转或冻结状态被外改会明确拒绝，不调用会冻结整组的 `freeze()`。旧 v2 动作回读与 custody 字段保持，恢复确认时钟独立保存在 raw `borrowedSignalRestoreClock`。

后续原生场景实测边界：NPC 速度目标按前一命令累计，并以连续确认帧的真实 dt 限制加速度；避免以尚未起步的实测速度不断重置到最低目标。原生相邻 `next()` 目标按实际 waypoint 对象传给官方 PID，普通作者路线仍保留原严格空间复读，不能把原生对象再次空间重投影到另一条路。两项均保留真实速度/姿态/三连续车道完成判据。

灯保持追加实现（对应 moving-red-05 失败）：官方 SDK 的灯状态和时长 getter 返回 ActorSnapshot；`set_state` 不能证明重置内部阶段 elapsed，原红灯时长 2s 会早于剧本 20s 翻转。新增 `native_signal_hold.py` 冻结同组各原生 ID/OpenDRIVE/pole/静态时长目录，选中灯在准备阶段延长自身三个状态时长到真实 elapsed+场景时长+0.1s，并在后续事件中明确记录剩余 horizon。它不调用 freeze、不改同组其他灯状态；每确认帧核对实际选中状态/时长和其他 head 时长，检测到共享控制器旁效应即失败，清理恢复所有实际改变的原时长并读回。prepare/per-frame/cleanup 独立披露 timingWritten、有效 horizon 与恢复证据。SDK 没有 elapsed setter，`elapsedPhaseRestored=false`，不声称天然时间相位恢复。旧源没有 timing 目录仍可读，新的官方信号持续动作缺目录会在写前拒绝。定向 40 passed，追加 preparation-horizon 单类 4 passed；无子代理原生世界访问。

若在 F+1 已由唯一 WorldClock 确认后，车道语义检查失败，事务先消费该确认时钟再保留失败，不把已知推进错作 foreign tick。清理从真实 F+1 继续，每帧 acknowledged batch stop、唯一推进、原生控制/速度回读；没有第二条异步制动与事务抢写。新增故意在已确认帧把车道路点置空的故障替身，断言原动作失败、下一清理帧安全完成且真实未知推进仍不可重试。相关 authoring/lane/script/exam/cloud 定向 70 passed，原第一帧 change-lane-start 严格断言保留并通过。

## 测试与限制

最终原生定位与恢复修复后，按主代理要求合并一次完整关联集合：[runtime-final-combined.txt](runtime-final-combined.txt)：262 passed、42 subtests passed、1 个已复现既有内容资格失败；覆盖新官方来源/四车/传感器准入/原生灯观测/坐标/车道/速度目标/清理/影子/验证工具及原有事务/provider。未修改或跳过既有失败断言。此组作为本代理最终软件验证结果，不与下面历次组数累加。

实际 Run 的独立纯文件复核另见 [overtaking-06-native-review.json](../overtaking-06-native-review.json) 与 [moving-red-03-native-review.json](../moving-red-03-native-review.json)。前者确证原生 NPC 换道三帧稳定完成并保持目标车道，但主车静止、没有被测超车完成；后者确证真实起步、速度触发红灯、原生灯观测进入规划、制动及线前停车，但停车距线 9.213m 超出冻结 8m 阈值。二者均不冒充整体质量验收。

后续 [moving-red-06-native-review.json](../moving-red-06-native-review.json) 重算冻结及 320 帧 SHA：真实速度触发原生红灯、选中灯态进入规划、车辆停车前缘距线 1.855m，满足冻结 8m 判据；301 次保持动作均 F+1 原生确认，300 次 red 与 1 次初始 green，其他组灯时长逐帧不变。selected 灯原红/绿/黄时长、state 和 frozen 标志经唯一恢复帧读回，未 freeze、未改其他 head 状态；native elapsed 相位明确不可恢复。该 Run 软件与所述场景链验证成立，碰撞连续覆盖和总体生产验收仍未放行。

追加传感器准入（主代理审查后）：`exam_sensor_preflight.py` 在世界 claim/spawn 前核对原生蓝图、字段可修改性、类型、明确的提供者范围、显式 20 Hz 与安装坐标；SDK 实际有效属性与请求不一致则拒绝。有效字符串和 mount 通过深拷贝传给执行线程，生成使用已经核验的值，不重新编码请求或偷改 tick。完整 requested/effective/目录摘要保留为 preflight 回执。新增范围/不可修改/非法类型/SDK 拒绝或 clamp/前置零写入及线程不可变交接测试，关联 36 passed。NativeFrameCapture 原有前后同帧门禁追加末端跨帧拒绝测试，帧采集类 9 passed。此后按主代理要求没有重复扩大全量；12 个运行时、契约和工具源码 AST 检查通过。

对应测试包括 `test_official_native_source.py`（官方契约、身份、来源漂移、默认物理、完整单车执行及清理）、`test_cloud_exam_runtime.py`（四车同钟、双 ACK、错误 ACK、独立版本）、`test_native_source_ready.py`（SDK 缓存/原生序列/属性路径）、`test_exam_georeference.py`（地图轴向/摘要/退化投影）及既有剧本、换道、借灯、事务、后端和 provider 回归。

最终关联组合：[原始结果](runtime-official-combined.txt)：216 passed、42 subtests passed、1 failed。失败为既有 `test_content_pack_qualification.py::test_real_provider_dispatches_verify_component_and_returns_archivable_cleanup` 返回 unknown；在隔离 Python 进程以 Git HEAD 原版 `_native_signature` 替换后，同一测试仍返回 unknown。没有修改断言、跳过或将失败改称通过。内容包独立资格未由本轮放行。

契约发布 `--check` 通过，`git diff --check` 无空白错误。前端、完整部署包和实际正式 Run 结果由主代理汇总；本运行时替身验证不能代替 CARLA 端到端、相机渲染、碰撞零事件连续覆盖或生产验收。
