# 正式 Run 碰撞来源与场景判卷缺陷修复

范围：2026-12-26 原始正式 Run 的只读复审及 simulation / platform 最小补强。未修改算法、冻结阈值、CARLA 服务端、既有业务数据或历史归档。真实证据复审数字保存在同目录 `collision-source-native-review.json`。

## 原 Run 结论

`e80855ba-9644-4f78-86b2-2374c4b9c31a`，400 帧，809431235–809431634，19.9500003 秒。主车位移 7.7407208 m、最高速度 2.5214883 m/s；前车包围盒中心位移约 0.445 m、最高速度 1.2079804 m/s。所有算法输入 target_speed=3 m/s，throttle 为 0.1435535–0.35，brake / steer 始终为 0，全部实际原生 controlReadback 与被测输出一致。运动/几何显示接触推挤，但缺原生碰撞回调，不能回填为已经证明的碰撞。

400 帧 collision sensorId 全为 null，expectedSources 并非空，而是 `[carla-collision:missing]`，原因为 `native-collision-sensor-missing`。根因为执行器只创建 selectedInputs 与 SENSOR_IDS 的交集，collision 是评价来源、不属于算法输入，因而根本没有挂传感器。原归档保持 inconclusive，不改历史成绩。

## 修复

新任务冻结自动写入 `evaluationSensors.collision`，使用版本 `aw-hil.evaluation-sensor-binding/1`，精确声明 CARLA 原生事件蓝图 `sensor.other.collision`、每被控车辆一份、algorithmInput=false。旧冻结任务缺该契约不能重新启动，需重新冻结新任务；旧归档仍可读取、回放、评价，没有迁移或改写历史。

simulation 在世界 claim、archive freeze、spawn 前核验该绑定与真实蓝图清单，记录 manifestSha256；单车或四车执行时分别创建并核对 sensor 类型及原生父级，启动监听，归档 `evaluationSensorBindings` 的车辆、原生 actor、sensor、source ID 和蓝图清单摘要。传感器仍属于原有 Exam 资源列表并参与释放。collision 没有加入 SENSOR_IDS、输入目录或算法请求。

第二个缺陷是场景 collision-count 原只看 F+1 的 sceneScript eventReceipts，没有消费输入帧 F 的已验证碰撞和终末迟到回调。platform 增加独立的正碰撞下界合并：须通过同 Run/车辆/源类别/原生 actor/原始时间与输入帧核对，且观察下界确实超过冻结 at-most 阈值，才把场景规则及总 verdict 判 failed。使用原始 F 的帧与事件引用，不伪造 F+1 剧本事件。迟到及末帧事件保留，duplicate 不重复计数；fixture、错时间、错 actor 不成为正式证据。零碰撞及低于阈值的下界仍不足以通过，不改变 complete=false 或原生水位限制。

## 对应验证

- simulation：preflight、frames、exam_script_integration、cloud_exam_runtime、official_native_source、safety_observation_receipts 六文件，**87 passed**。覆盖来源缺失/替换、禁止算法输入、同 Run/车辆/帧、传感器父级、单车与四车独立绑定及成功/失败资源清理。
- platform：exam_collision_script、exam_evaluation、exam_tasks 三文件，**46 passed，16 subtests**。新增链路从正式归档结构的显式软件协议夹具经过实际 ExamArchive freeze → append → seal → 重开并校验摘要 → evaluate_exam，覆盖 on-time、late、SDK 浮点时戳迟到、duplicate、末帧 terminal；不把这些夹具叫作 CARLA 正式运行。迟到时间使用与采集器一致的 1e-6 秒容差核对，引用仍保留归档 F 时间和原始 nativeTimestampSec。
- 五份运行源 AST 解析、差异空白检查通过。未运行无关前端测试；本变更无前端文件。

## 超车放弃独立复审

`e3deacb9-1e0f-42ae-883d-91bbaec091d2`：140 帧，810348639–810348778，主车位移及最高速度均为 0。810348640 记录 overtaking-start，810348740 在 5.0000000745 秒到冻结完成期限记录 overtaking-abandoned；横移 0、净距 -16.6946 m。连续 101 个区间帧引用支持未开始换道而放弃的失败结论。正式 Run 完成且 cleanup confirmed；场景判 failed / outcome=overtaking-abandoned 正确。该证据是失败路径，不是完成超车。

## 交付边界

代码及协议测试已实现。最小重载为 platform-api 与 simulation gateway；不需要重启 CARLA、algorithm 或 archive。主代理负责协调已有 Run 清理、重载和最终 release 清单摘要刷新。

原生 event-only API 仍没有可验证的逐帧 drain watermark，连续零碰撞正式通过依然 blocked。不把传感器挂载成功、软件 ACK、固定等待或软件夹具当作事件收齐。productionAccepted=false。

## 修复后正式碰撞 Run 的独立复核

真实正式 Run `d745ebdf-f861-42b7-bcb4-5b74ec09df57`，场景版本 `6e7fc97c-898a-4d19-8d1d-0de1a2b2aebd`，对象 `32d2d319-813c-4f08-a5ea-de7ec3b8423b` / `reference-control-20261226-v1`，配置摘要 `a30e62f4534ea1376ce7522b3851fb72753bc29e68e4f976cb627538a7f72d71`。400 帧范围 815559414–815559813，状态 completed，cleanup confirmed。原件为本目录 `collision-positive-v2-archive.json`、`collision-positive-v2-evaluation.json`、`collision-positive-v2-replay.json`；复核结果另存 `collision-positive-v2-independent-review.json`，未写回原件。

独立重算冻结 SHA-256 及全部 400 帧摘要一致。原生评价传感器 72 精确附属于被测主车 71，sourceId=carla-collision:72，蓝图 sensor.other.collision，manifest SHA `e1cb3a67580763f11ce4f6d2b5d3c1b3afe7a3dc872e2438eff0b06c1edc0cec`。正式区间收到 307 条同帧碰撞 callback，碰撞对手 73；首条在 815559505 / 104349.23722418025 秒，冲量 ENU x=-2978.68603515625。全部事件 actor/source/帧/时间与 scene metric 的 307 个 sourceEventRefs 逐项一致。collision-zero actual=307，semantics=observed-lower-bound，observationComplete=false；algorithmVerdict=passed、sceneVerdict=failed、总 verdict=failed，符合“实际碰撞不得被响应率通过遮盖”的判据。

归档还保留 1 条终末 late 诊断：815559814，即最后正式输入帧的下一帧，序号 308，原因 callback-without-collected-formal-frame。该帧不在正式 timeline 中，因此只留痕、不算入正式下界 307；不能称为已经取得“正式区间迟到注入”验收证据。该 Run 没有 duplicate、overflow 或丢失注入工况。全部 400 个 receipt complete=false，未捏造 drain watermark。回放 frames 与归档 timeline 完全相同。sceneScript eventReceipts 仍为空的错误保留在结果中，status=incomplete；独立原生正碰撞规则已能明确 failed，并未伪造 F+1 event 修平其他缺项。

## 直接验证工具兼容

`tools/verify_ai_exam.py` 新建计划同步 evaluationSensors，并在 reusable_archive / reuse_frozen 对旧缺绑定任务明确拒绝；不会给历史冻结副本补写来源。对应 `test_verify_ai_exam_tools.py` **30 passed**，验证新绑定隔离、旧归档字节不变和新旧候选复用条件；同时将显式云约束软件夹具补齐其现有 scenario 对象，不改变运行判据。此工具改动不涉及服务重载。
