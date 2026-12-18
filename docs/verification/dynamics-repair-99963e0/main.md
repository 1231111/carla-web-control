# P0 主线文件级预登记 2026-12-17T17:34:30.5393224+08:00
见 scope.md。排查同故障类已覆盖仓库原生执行映射、管理端网关和工作站，OpenDRIVE 走独立已有拒绝分支，不更改；原生运行会话 404 表示部署不支持，回执查询用独立契约。其他账本及状态映射由专项登记。
1. P0-1 仅 services/platform-api/app/gateway_execution.py（获取、续租和释放 UUIDv7、advance 复用现有剩余时间门槛，约 35 行）及 services/platform-api/test_gateway_execution_chain.py（覆盖限额、确认状态、续约频率）。后端文件另见 ledger.md。
2. P0-2 backend/interfaces/http/engine_execution_controller.py（执行准入及查询响应），services/platform-api/app/engine_gateway.py（严格 HTTP 解析及中文处置），services/platform-api/app/gateway_execution.py（对账分支与请求身份），services/platform-api/app/main.py（错误和 failureReport 同源），services/platform-api/test_gateway_execution_chain.py（实网关 ASGI 链故障注入）、apps/sim-workstation/src/modules/dashboard/views/BrakeTrial.vue（专项错误及显式只读对账和恢复入口）、apps/sim-workstation/src/api.ts（类型）与同目录视图测试 BrakeTrial.test.ts。预计实现净增 180 内。
3. P0-3 services/platform-api/app/gateway_execution.py（核对代次、身份、在途、原持有者受限 stop），services/platform-api/app/main.py（失败处理、保活、同步、重复 stop/release、失败报告持久化），services/platform-api/test_gateway_execution_chain.py（故障、竞态、重放、重建；两条旧失败恢复改为业务 FAILED 加上租约 STOPPED 核验）。必要的重启安全封锁仅限上述文件与 services/platform-api/app/gateway_recovery.py（原子恢复检查点，不能重获驾驶权），backend/application/runtime/execution_service.py、execution_kernel.py 已归 ledger.md 登记，涉及原子 stop 屏障。预计新增实现 280 行内，测试 240 行内。不能按猜测重建引擎状态。
4. P0-4 除 motion.md 登记外，仅在上述 gateway_execution.py 传递经验证准备拒绝明细和 main.py 失败报告，加直接链路回归。预登记原生复现脚本在仓库外 proof/native.py（单车独占临时会话，禁止碰用户进程，非正式验收）。
5. 共同交付记录 docs/verification/dynamics-repair-99963e0/README.md （五环、预登记对照、测试与限制）及该目录登记原文 scope.md、main.md、ledger.md、motion.md、verdict.md。按总规格同步 PRODUCT_SPEC.md 中执行链规则，仅更新对应章节和版本号。无其他文件修改。
## 实现前五环核验 2026-12-17T17:41:33.0480119+08:00
- P0-1 上轮 152 + 失败轮 + 94 后未知。ledger-red.log 真实 ExecutionService 第 255 笔后 503 request_capacity，main-red.log 实际 ASGI 路径 8 步后 10 笔而非 2 笔。main._run_gateway_loop 仅 algorithmLoop 启用连续，gateway_execution._renew 每步请求加上 execution_service._admit 永不回收，使整个进程历史占满。相同 lease/命令/内核账本、普通/算法/制动路径均核查。上轮没有原生 503 本文只证明代码等价复现。
- P0-2 真机 baseline-retry1-reconciled-response.json 等 409。main-red.log 通过 ASGI 实际断流再读，engine_execution_controller 返回 receipt_not_found，engine_gateway._request 未读响应先判断 404，_execution_request 仅区分 command_capacity，导致 503 也被归为已发送结果未知。lease-request 与 receipt 同缺陷，map 与普通探活不同契约。网关未携带 ID/代次或处置语义，管理端无可信拒绝及上层恢复入口。
- P0-3 真机 baseline-safety-abort-response.json 与 last-task-response.json，main-red.log 两种丢包复现。main.py 未知统一锁住 stop，GET 没有未准入证明；有回执时返回 READY 可重新驾驶。检查 gateway_execution 的 acquire/renew/release/command、manager keepalive、权限、终态、控制循环与网关重启。GET 只读，未知原样保留，必须在同一代次核验和服务锁内拒绝迟到续租；仅确认停止允许释放。正常续租不可被恢复路径替代。
## P0-3 同类恢复分支核对 2026-12-17T18:25:29.2985592+08:00
在已登记的 gateway_execution.py、main.py 与 test_gateway_execution_chain.py 内补充 p03-late-red.log。实测 ASGI 丢弃 start 后重建管理实例，对账竟在 FAILED 上执行 RUNNING；release 回执丢失后对账缺 released；续租迟到被底层正确发现，管理层却丢失原 pending，使下一次 stop 仍带过时屏障。根因是恢复对账结果未区分原生动作确认和业务授权、原续租上下文缺失。连同在途 status、重启无 pending 等同路径检查。测试新增约 65 行，沿用登记边界。
## P1-1 同模式终态 2026-12-17T18:27:26.4010572+08:00
原登记 main.py 内 retry_run 与 _gateway_precheck 共用同一 FAILED 记录，api1 中四项旧预检用例经继承执行 12 次，全部因 FAILED → VALIDATING 触发拒绝。此前旧机测试曾临时改动未登记 test_execution_preflight.py，已撤回，git diff 为空。新建尝试应使用新身份、同一份冻结输入，不改历史失败，不带入执行凭据，未完成对账/释放拒绝。其余创建、重启与停止入口同类核对，禁止重开旧终态。本阶段仅 main.py，旧测试文件等待授权。
## P0-3 已登记的制动界面复核 2026-12-17T18:34:37.4072999+08:00
trial-active-red.log 的两项失败复现专项 active 期间主动停止被禁用、初始化回滚后重开看不到仅 LEASED 的记录。定位 BrakeTrial.vue 共用 busy 禁用轮询中的受限停车，重开识别只认步骤回执。仅在现有文件中以轮询所有权排除迟到响应，按冻结专项识别准备阶段。相关独立 UI 红测在 BrakeTrial.test.ts，单列 UI 新增两个用例，不影响正常测试状态与阈值。
## P0-3 管理进程在业务步间重启 2026-12-17T18:37:35.0951337+08:00
预登记的 execution_kernel.py、gateway_execution.py 与 test_gateway_execution_chain.py 范围内，按原时钟约束验证步骤后的检查点。根因候选为生命周期检查点与最新已提交业务帧之间的差异。若复现，只通过同租约最后一次成功业务命令的实际回执恢复时钟，不补帧，不改变归档完整性，不给驾驶授权。故障重建和在途阻断进入红测。沿用原文件登记，预计本组测试加 25 行。
## P0-3 释放与恢复 2026-12-17T18:40:04.7809690+08:00
p03-disposition-red.log 复现两项误导记录。恢复后只写 restored，丢失 release 响应时无法分辨仍在持有和释放已确认。无租约时检查点写盘失败未发 POST 却因进入 FAILED 而记录 recoveryRequired。当前 main.py 的直接释放、对账释放与失败报告统一，分列物理恢复和已确认释放；test_gateway_execution_chain.py 原有重启测试继续断言 release，追加丢包及首次检查点拒绝。原登记测试规模内。
## 复核 2026-12-17T18:49:48.1940696+08:00
p03-late-green.log、p03-clock-green.log、p03-disposition-green.log 和 trial-active-green.log 已过，最终测试 test_gateway_execution_chain.py 增 238 删 2，原恢复断言改为不可逆 FAILED 并另核原生 STOPPED 和恢复事实。另有独立前端 BrakeTrial.test.ts 94 行，仅 3 个操作链路。预检文件按原索引长度与 Git blob 逐字节恢复为 LF 23031 字节，未留入工作区变更。管理重启在原网关仍在场时可只读对账；网关本身已消失、核不清原生物理状态、止帧后原生恢复进度未知等情况不可借用旧身份写入。未获扩展许可前保留阻塞，不通过整体恢复门禁。
