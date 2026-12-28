# 原生场景与异常恢复验证工具

本轮只扩展 `modules/simulation/services/simulation-service/tools/verify_ai_exam.py`、显式负例候选 `exam_fault_candidate.py` 和几何替身测试。没有由子代理连接、读取或写入 CARLA 世界；实际运行由主代理独占执行。本报告不是正式 Run 通过证据。

- `--inspect-native-scenarios` 只读列出每个原生灯的 `get_stop_waypoints()` 和由真实车道/标线许可确认的换道候选，不生成 Actor。
- 红灯要求显式 `--traffic-light-id` 与 `--stop-waypoint-index`。冻结线段来自该原生停止车道路点和真实宽度；主车请求位于该路点唯一同路同车道的前置路点。请求出生离地高度独立记录，超差仍由原生准备门禁拒绝。灯沿用精确 world/map/OpenDRIVE/actor 绑定，禁止自动改选近处灯。
- 超车要求显式原生出生点编号和方向。参照车在原生同车道前方路点生成，目标是同向非路口、车道与标线均许可的真实相邻车道；参照车由既有官方低速 PID 基准控制。主车透明候选没有被宣称具备超车质量，判定可失败或证据不足。
- `--plan-only` 输出正常官方不可变计划与 `native-scene-geometry.json`，后者摘要写入文档 provenance；这些只读计划不能冒充执行回执。
- `--candidate-fault reject|timeout|crash|invalid-output --fault-after N` 使用显式负例进程。健康体检仍明确采用 health-fixture，真实请求经过 N 帧后触发故障。失败 Run、拒绝/超时、清理和随后正常新 Run 分别保留，不自动重写成功。默认不注入故障。
- 规划单段 `--mode planning` 为 perception 支撑提供者后接唯一 planning 考生；所有交换保留，`testedAlgorithmIds` 和评价标准仅包含规划。
- `--shadow-after 3 --shadow-stable 2` 为直接控制输出预先注册不同实现版本的透明候选，独立 runtime-only 凭据启动影子接口；控制线程只在已完成足够原生帧后请求 prepare/activate。真正同帧比较、单用 token、不可变切换事件及原生控制生效沿用正式 runtime，不以工具请求成功当切换完成。输出候选体检、影子请求和归档切换数，必须以归档事件及后续 F+1 回读确认。与云四车或负例注入混用会明确拒绝。

验证：两工具 AST 解析通过；几何及唯一原生来源/非法邻道拒绝测试 3 passed。另在实际独立 mTLS 算法服务中，显式 reject 候选完成体检 ready，真实协议替身请求返回三次 ok、第四次 rejected，`reason=algorithm_rejected`、slot released=true。这是无 CARLA 的协议负例验证，不构成原生异常恢复通过。已通知主代理按只读检查、显式选择、独占执行的顺序运行并保存真实结果。

原生 moving-red-04 后主代理发现透明参考控制器会选择已经驶过且距车超过 2m 的起点，导致掉头；规划双点路线也会因最近终点而过早丢弃剩余路段。修复候选的路线几何为最近线段投影及同 Run 单调进度，lookahead 始终位于路线前方，保持原控制增益与冻结停车判据。新增算法模块 `test_reference_exam_route.py` 六例有意义回归（过起点、中段、双点终点及侧偏回正）6 passed；原生信号参考规则定向 3 passed，候选 AST 和差异检查通过。该候选修改须经新注册摘要用于后续真实 Run，不改变历史结果。
