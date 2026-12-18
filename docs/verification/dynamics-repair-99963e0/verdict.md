# P1 专项终态与评测预登记 2026-12-17T17:34:26.1003947+08:00
基线 99963e00e6f4b4339ea27a9e7c6d58d258c40d9d，范围按 scope.md。仅以下文件可写，先追加测试及红测日志再改产品。每个修改分支仅用于区分任务意图、证据充分性或专项与通用适用性。
## P1-1，预计 ≤7 文件，≤330 新增行
- services/platform-api/app/main.py 处理已确认 stop、受限恢复、任务聚合和失败报告，避免物理停车替代业务结论。
- services/platform-api/app/carla_run_archive.py 在正式归档与恢复中记录制动结束意图，在发布前校验同一终态，恢复后与任务摘要一致。
- services/platform-api/app/emergency_stop.py 从制动结束意图与原始帧、碰撞、档案证据产生单一业务结果。
- services/platform-api/test_brake_outcome.py 新增正常、取消、故障、异常重放、发布失败测试。
- apps/sim-workstation/src/modules/dashboard/models/brakeReport.ts 支持失败与明确取消。
- apps/sim-workstation/src/modules/dashboard/views/BrakeTrial.vue 避免错误地将失败报告显示为工况完成，识别新终态。
- apps/sim-workstation/src/modules/dashboard/views/BrakeReport.vue 展示专项终态与原因。
## P1-2，预计 ≤8 文件，≤230 新增行
- services/platform-api/app/main.py 通用规则结果与专项报告同源归档，任务评测按 Run 返回独立的专项状态。
- services/platform-api/app/emergency_stop.py 提取专项附带的通用参考结论与超限明细，不变更阈值。
- services/platform-api/test_brake_outcome.py 验证专项和通用独立、普通工况保持。
- apps/sim-workstation/src/api.ts 完善任务评测接口可选字段。
- apps/sim-workstation/src/modules/dashboard/models/brakeReport.ts 承载通用评测引用信息。
- apps/sim-workstation/src/modules/dashboard/views/BrakeReport.vue 并列显示通用超限指标、阈值及参考性质，保留专项独立结论与导出。
- apps/sim-workstation/src/modules/evaluation/views/EvaluationView.vue 评测结果、报告及任务汇总区分不同结论。
- apps/sim-workstation/src/modules/evaluation/views/evaluation-pages.test.ts 专项与通用报告共同展示、普通工况回归。
排查范围为 scope.md 的同类运行态、终态、任务汇总、回放、指标、报告与前端显示。后端已有通用 FAILED 后受限恢复的两条旧 STOPPED 断言由 P0-3 主代理登记并更新，保留物理 STOPPED 校验并增加失败态不可逆校验。
## 预登记补充 2026-12-17T17:38:37.0825226+08:00
主代理转达用户已批准增加 services/platform-api/app/data_center.py 文件。新发现 PDF 报告与血缘摘要仅展示原有 verdict，需在专项评测时同时显示专项状态、保留通用参考及明细。仅此文件新增 ≤20 行，同项总文件数 ≤9，不改导出 API 和格式。原有后端 P1-2 测试文件增加红测。
## 根因五环 2026-12-17T17:39:24.7852284+08:00，实施前
P1-1 原文见 D:\dynamics-real-machine-20261217-163352\attempt-02\run1-complete-task-response.json，run1-evaluations-response.json（摘要 verdict-original.json），同一 Run 专项 completed、Run STOPPED、任务 cancelled。离线 test_brake_outcome 通过实际 EngineManager._apply_gateway_confirmation 复现完成、保护失败及发布故障都显示 STOPPED，见 verdict-repro.log。路径从 main.py 的 _run_gateway_loop 对正常完成/异常/人工中止都执行物理 stop，到 _apply_gateway_confirmation 在验证归档前提交 STOPPED，再到 carla_run_archive._publish 写死 STOPPED，_task_derived_status 最终将 STOPPED 全部对应为取消。根因是将物理停车等同于用户取消，既丢失意图又提前提交业务终态。运行历史、任务回读、重启恢复、测评报告均受影响。通用网关、传感器故障和同场交通使用 STOPPED 作为已停止回执，禁止盲改它们。制动任务不混用这些控制器。只为正式制动归档保留结束原因，在完成帧、动态恢复、碰撞和归档验证后由单一判定生成终态。失败恢复保留业务 FAILED，物理 STOPPED 单独核对。
P1-2 同一原始测评的 control.max_accel=8.698>3.5 与 control.accel_smoothness=13.881>5 得到 failed。离线复现缺少 generalAssessment、专项卡片无通用参考结论和超限阈值，PDF 与血缘只有总体 verdict，见 verdict-repro.log、verdict-ui-red.log、verdict-pdf-red.log。main._execute_evaluation 调用通用判定和 emergency_stop.report，两个结果原本已有独立来源，但持久化时未标注专项适用范围，任务汇总只读取原始 verdict，EvaluationView、BrakeReport、data_center 的 PDF 与血缘无法识别是参考，易将通用超限误作制动失败。保留原始规则数值/阈值/判定，明确专项与其绑定的参考结论。检索清单见 verdict-scan.log。ReportsView 复用 EvaluationView，JSON 与 run_repository 原样存评测，CSV 只导出单项指标，不修改。
## 实施对照及自检 2026-12-17T17:47:41.0935971+08:00
|缺陷|预登记与实际|范围及最小性|
|---|---|---|
|P1-1|预登记 7 个文件，本项实际 7 个，登记清单中的全部文件各使用一次，新增行在 330 内|main.py 负责将物理停车、归档成功后的业务终态和失败报告分离。carla_run_archive.py 只为专项保留制动结束意图并在发布与恢复时复核。emergency_stop.py 从意图和已验证证据计算唯一业务终态。brakeReport.ts、BrakeTrial.vue、BrakeReport.vue 消费专项状态并避免在完成报告前结束轮询。test_brake_outcome.py 验证终态、重放、失败注入。|
|P1-2|预登记 8 个文件加用户授权的 data_center.py，共 9 个，实际 9 个，新增行在 230 内|main.py 保留原始 verdict 和逐 Run 制动专项。emergency_stop.py 复用原始通用测评及真实超限明细。api.ts、brakeReport.ts、BrakeReport.vue、EvaluationView.vue 让结果页、任务聚合、报告及专项导出有不同适用域。data_center.py 同步 PDF 和血缘说明。test_brake_outcome.py 与 evaluation-pages.test.ts 回归。|
- 范围已锁定。补充文件只有 data_center.py，发现后先停下该文件的实施，经用户确认并补登后增加红测再实现，未涉及 CSV 判据或导出格式。无未授权扩展。未发现影响本项的无关故障。同故障类审查见 verdict-scan.log。传感器故障、交通和普通网关停止保持原语义。旧历史档案无显式中止原因，保留原始终态，不改写历史记录。
- 不变量：新建制动任务物理停车由租约阶段 STOPPED 独立确认，专项只有已核验归档且合格才是 COMPLETED。已记录的人工中止对应 STOPPED 和 cancelled。保护停止、证据不全、发布失败及原业务失败走 FAILED。业务终态不可重开。重复已确认 stop 不再发布，重读核验归档终态，不从通用测评反推任务。专项与通用参考使用同 Run 原始数据。全程 productionAccepted=false。权属、幂等写、并发、恢复和驾驶权限由 P0-1 至 P0-3 路径负责，本专项不授予或续租。
- P1-1 红测 verdict-repro.log，P1-2 红测 verdict-repro.log、verdict-ui-red.log 与 verdict-pdf-red.log。P1 定向回归 verdict-green.log 92 项通过，0 失败，0 跳过。verdict-ui-green.log 18 项通过，0 失败，0 跳过，有既有路由未匹配警告。verdict-vue-tsc-final.log 类型检查成功。中途并跑的 verdict-regression.log 包含其他项改造中的 3 个 P0 红测与 2 个待 P0 强化的旧断言，未将其计入通过，完整最终全量结果以主代理记录为准。
- 原归档只读离线复核首次取错封装层导致 KeyError，保留 verdict-readonly-unit.log。改读 record 后在内存副本注入三种意图，verdict-readonly-unit-retry.log 证明同一输入分别得到 COMPLETED/completed、STOPPED/cancelled、FAILED/failed，未改任何证据文件，非本次真机测试。证据清单 SHA-256 7C2E74153CC641817B0DDFA6BB71B1F939522A4C5C94F97A136E8689AA8789F0。
- 自检：两项根因五环、修复层、同模式排查、失败分支、工况独立性与终态幂等已验证。增加的分支只区分明确意图、证据充分性、受限恢复和旧档案。未扩容、重试、吞异常、硬编码场景 ID、降判据、删除旧断言、增加等待、重启或重建 Actor。旧版通用指标、阈值及超限原文保留。不承诺历史记录自动归一、物理实车精度或新真机通过。并发实机、服务崩溃和连续多轮全链路须主代理独立核验，未将这些跨项门禁标记通过。未提交，无分支。
