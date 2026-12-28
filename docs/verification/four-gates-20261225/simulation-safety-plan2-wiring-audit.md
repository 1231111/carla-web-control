# simulation 原生双路安全采集接线审计（等待 aw-hil.safety-plan/2）

本文件是 gap2 simulation 的只读接线审计和实施落点，暂不定义新合同、不修改运行代码、不写世界、不重载服务。aw-hil.safety-plan/2 字段和 roster 由主代理冻结后，按本落点接入。

## 当前运行链事实

ExamRuntime._execute 目前按以下顺序运行：

1. 只生成 tested_ids 中的被控车辆。
2. 创建 AuthoringTransaction。
3. 在 authoring.prepare() 之前，按算法 selectedInputs ∩ SENSOR_IDS 创建被控车辆的输入传感器，并额外创建每辆被控车的 evaluation-only sensor.other.collision。
4. authoring.prepare() 才生成冻结场景中的交通车辆、行人和借用信号灯；这些参与者没有 Exam-owned collision sensor。
5. 每辆被控车一个 NativeFrameCapture。collect() 只为该被控车的 collision sensor 生成旧 safety receipt；真值对象通过 world.get_actors() 枚举，位置使用 snapshot.find(actor.id) 的 transform，但包围盒的 location/rotation/extent 来自 live actor 对象，且没有 3D OBB overlap 结果。
6. AuthoringTransaction.observe() 生成 F+1 sceneScript。交通灯来自固定 self.specs 的 actor，但状态通过 live actor.get_state() 读取；script event 只记录已发生 receipt，没有冻结 roster 的缺失源列表。

当前正式 Exam 路径没有调用 TrafficManager。NPC/交通参与者由 AuthoringTransaction 的 baseline_factory（正式超车使用 authoring_pid_factory）和 ActorScheduler 逐帧控制；Exam 使用 set_target_velocity、PID/lane-change controller、apply_batch/apply_control。set_autopilot、get_trafficmanager 只存在于旧 gateway/bootstrap/独立工具链，不能作为本双路证据来源或默认写者。

## 现有缺口

- 评价传感器只挂在 tested ego；authoring 生成的每个 vehicle/walker participant 没有 collision sensor。
- NativeFrameCapture 的对象集合是 live world.get_actors() 推导出来的，期待来源会随收到的 actor 改变；没有冻结 participant roster 的 expected/missing 语义。
- 没有 ego vs each participant 的三维 OBB overlap；也没有把 bbox local center、local rotation 与 actor snapshot transform 组合后转换为 ENU 的证据。
- live actor bbox 不是“该帧唯一 native snapshot.find 证据”的一部分；缺失 snapshot.find 时当前对象只会被省略，不能记录 missing。
- traffic-light 列表来自当前 specs，但没有与 safety-plan/2 的固定 sourceId roster 统一；缺少灯源 missing receipt。
- script trigger 只保留实际产生的 eventReceipts，没有固定 trigger source roster、expectedSources 和 per-trigger missing。
- 旧 collision receipt 仍是 event-only 旁证，不能宣称 native drain watermark 或连续零碰撞。

## 拟定实现落点（合同冻结后）

### 1. 运行时 roster 和传感器接线

在 ExamRuntime._execute 中保留现有 ego 输入传感器创建；调用 authoring.prepare() 完成所有冻结 actors 的原生注册后，再由一个 simulation-owned SafetySourceRegistry 按冻结 roster 解析：

- 每个冻结 vehicle/walker participant 创建一个 evaluation-only sensor.other.collision，父级必须是该 participant 的实际 native actor。
- 记录 participantId -> nativeActorId -> sensorId -> sourceId，核对 blueprint、父级、worldId、map/source 版本和 manifest 摘要。
- 传感器 listener 在第一帧前启动；清理时与现有 actors 资源列表同一生命周期停止/销毁。
- 不把 collision sensor 放入任何 selectedInputs 或算法请求。
- NativeFrameCapture 继续保留旧单车 collision receipt 作为旁证；双路 registry 负责全 participant 事件和固定 source roster。具体字段名、sourceClass 和完备性语义使用 root 的 aw-hil.safety-plan/2，不另造合同。

最小代码落点：application/runtime/exam_runtime.py（prepare 后 roster/sensor 接线、cleanup）、application/runtime/exam_frames.py（capture/真值调用 registry）、新的 application/runtime/native_safety_geometry.py（纯几何和无世界写的 roster 计算）。

### 2. 纯 3D OBB 几何

native_safety_geometry.py 只接收确认的 native snapshot、actor 静态 bbox 几何和冻结 actor/native identity，不调用 world.get_actors() 发现来源，不读取 live actor transform 作为帧状态，不写 CARLA。

对每个冻结 participant：

1. state = snapshot.find(nativeActorId)；缺失则返回明确 missing-snapshot-state，不能用 live pose、上一帧或零值替代。
2. CARLA bbox local center 用 actor native transform 旋转后平移到 native world；bbox local rotation 与 actor rotation 组合，local extent 形成三个半轴。
3. 使用 ENU 反射 F=diag(1,-1,1)：centerENU=F*centerNative，R_ENU=F*R_native*F；输出 center、halfExtents、三个 unit axes、source/frame/time。
4. 计算主车与每个 participant 的 3D OBB overlap/clearance。建议使用分离轴测试：两盒共 15 个轴（双方 3 个轴及 9 个叉乘轴），输出 overlap、最小 signed separation/penetration、axis、数值容差和 geometry source refs。
5. 几何结果绑定同一 Run、snapshot.frame、snapshot.timestamp、worldId、ego native actor、participant native actor；任一 source 缺失时该 pair 为 missing，不能回退成 no-overlap。

纯模块测试必须覆盖：

- actor yaw + bbox local yaw 旋转后的轴方向；
- bbox local center offset 经过 actor transform 后的位置；
- 仅 z 方向分离的 3D 不重叠；
- 旋转盒相交与分离；
- snapshot.find 缺 ego / participant 时明确 missing；
- ENU y 反射前后 source/frame/time 仍一致。

### 3. 固定 source roster

SafetySourceRegistry 从冻结 safety-plan/2 读取三类 roster，不从收到的消息反推 expected：

- collision participant sources：所有冻结 vehicle/walker participant；
- traffic-light sources：冻结绑定的 native signal actor/sourceId；
- script-trigger sources：冻结 script event/rule 的 sourceId。

每帧写出 expected roster、received source IDs、missing source IDs 和 source identity/readback。world snapshot 缺 actor、sensor listener 未启动、traffic-light 状态不可读、script trigger 未确认都记录 missing/incomplete；不能静默缩小 expected 列表。traffic-light/script 的旧 sceneScript 结果继续保留，但新增双路 receipt 作为同帧 native source evidence。

### 4. 帧接线

在 ExamRuntime._execute 的每个输入帧：

1. snapshot 作为唯一帧入口；
2. 先让 registry 读取所有固定 participant 的 snapshot.find 状态并生成 OBB pair rows；
3. 收集 traffic-light 固定 roster 的同帧状态；
4. 收集 script trigger 固定 roster 的同帧确认；
5. 将双路 safety evidence 放入 groundTruth/authoringFrame 的新增 safety-plan/2 位置，保留旧 collision receipt 原样；
6. world.get_snapshot().frame 在采集前后必须仍等于输入 frame，否则整帧 evidence rejected。

## 回归边界

本轮只允许修改 simulation runtime、纯几何模块和 simulation tests。不得修改 platform evaluator、cluster_runtime safety contract、算法阈值、CARLA server C++、TrafficManager 默认策略、HIL。待 root 提供 aw-hil.safety-plan/2 后再把上述落点映射为正式字段；在此之前不提交另一套合同或运行接线。
