# CARLA 制动插件业务闭环实测

2026-12-04 17:35（北京时间）。验收要求为从工作站提交示例文件、确认版本、用该版本完成一次 CARLA Run，再按同一 Run ID 找到控制回执、回放、测评和报告。本次未通过。

## 当前工作站

| 操作 | 观测 |
| --- | --- |
| 访问 `/sim-workstation`，下载 `/contracts/example-brake.wasm` | 两个请求均为 HTTP 200。文件 2729 字节，SHA-256 为 `b9f58418104ab9778e84958ceb96ff0b8f404aa29d6d4527932a1072bee96405`。 |
| 保存文件版本 | 复用工作站的 `makeWasmBrakePlugin` 和 `brakingAlgorithmInput` 构造请求，以 `Closure-check-2026-12-04T09:35:13.469Z` 为名向正在运行的 5173 发送一次 `POST /api/v1/algorithms`。请求体 5672 字节，耗时 12009 ms，返回 HTTP 503，原因为 `management_service_unavailable`。响应中没有算法 ID 或版本号。随后读取算法列表仍为 503。 |
| 核对 CARLA 网关 | `/engine-api/engine/session` 返回 HTTP 200。世界 `13359419336507122940`，自车 34，相机 42，观测帧 1138736。网关报告 `observe=true`、`runLifecycle=false`、`synchronousStep=false`、`rawRecording=false`。 |

保存未获确认，现场未创建 Run，未发送车辆控制。8000 与 8001 的监听进程均为 PID 21224。此前 8000 管理服务启动及 8001 网关重载被自动审批以 `blocked by policy` 拒绝，未提供具体原因。

## 隔离环境的后续业务步骤

使用相同示例文件、临时磁盘上的管理和回放存储、平台 Run 执行逻辑、ASGI 网关调用及 Node WASM 进程。CARLA 世界与车辆使用测试夹具。基础用例为 `test_baseline_loop.BaselineLoopTests.test_uploaded_example_file_reaches_frozen_run_and_applies_brake`，本次额外读取回执并按实际 Run ID 查询回放与测评。

- Run ID 为 `f7cb759c-729d-4722-8843-7e5754410bb9`，记录 ID 为 `9c7ec6cc-d8cb-4b82-a9ec-cbec095a950c`，插件绑定 `045ec5d7-b6d8-46ec-b0c5-ab76196ea020@v1`。登记 v2 后该 Run 仍执行 v1。
- 输入帧 100 的推进回执确认帧 101，输入帧 101 的回执确认帧 102。两步均为 `succeeded`，请求和施加的制动值均为 0.35，油门均为 0。结束时停车制动为 1，状态为 `STOPPED`，租约已释放。
- 在同一临时环境的真实回放读取逻辑中，按这个 Run ID 查询返回 404。按该 ID 查询测评得到 0 条。报告页依赖测评记录，本次无法提供该 Run 的报告。另一独立复验 Run `ee60183b-da50-436a-b01a-8b536f3880d5` 得到相同结果。
- 前端 Worker 接口的五项测试全部通过。本次现场测试从工作站同源 HTTP 入口执行，未模拟浏览器点击。

网关 Run 停止确认的实现位于 `services/platform-api/app/main.py` 的 `_gateway_confirmed` 停止分支（第 1707 行）。同文件 `_auto_evaluate_run` 对 `carla-gateway` 直接返回（第 2786 行起）。恢复服务后仍需实现按真实 Run 采集、回放和测评，再用现场 Run ID 复验报告。
