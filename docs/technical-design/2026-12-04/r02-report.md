# R02运行目标与执行内核软件报告

本轮继续完成R02a目标锁定、只读预检、不可变候选和R02b执行内核的软件实现及隔离验证。真实执行provider没有启用，8000/8001没有恢复；本轮没有启动服务、重试被拒启动命令或改变CARLA世界，不能称R02真实闭环已接通。

## 完成项

任务创建明确选择`carla-gateway`或`demo`，Vue默认CARLA；列表和详情展示目标，旧任务缺目标显示未声明。Task将目标和算法引用传入既有Run。真实目标提前分流，保持CREATED预检失败，不调用Demo或旧CARLAAdapter初始化/运行，不生成执行ID、回放或模拟测评数据。未知adapter拒绝，不能靠拼写错误落Demo。已有CARLA记录缺省新目标的create/start也拒绝降级。

新增`POST /api/v1/engine/preflight`和`GET /api/v1/test-tasks/{id}/preflight`，只读取配置和正式会话接口，复用R01共享单在途client。报告逐项列出场景、算法、连接、来源、时钟和执行链路检查，`executionReady=false`。候选完整冻结场景快照、算法版本配置和网关身份；缺项为null，重试不从现在的库或世界悄悄补绑。前端校验候选属于当前任务，4秒截止、换任务/卸载取消、拒晚回，中文检查项可读。

算法type/协议/契约/参数/环境变更均保存完整旧版本并递增版本；缺完整旧快照明确拒绝，不用当前内容冒旧版本。哈希与原场景Run规范一致，含中文场景的两个快照哈希一致。health等观测字段不混入配置哈希。

执行内核只引用平台已有Run ID，持单世界租约、fence、期限和有界回执。LEASED经provider确认initialize后才READY；重复命令同内容只返回回执，异内容拒绝；单在途零排队，容量预留stop。实际写前重查来源/代际/能力/期限。超时、取消和fatal线程异常结果未知时保留所有权，实际原生工作未结束不能释放槽；未接生产controller、bootstrap或真实provider，默认拒租约。

## 审查修复

- 修复非法retry/restart先修改预检/历史后报错：先执行状态门禁，非法动作零副作用。
- 修复终态CARLA记录省略目标时新建legacy Demo的旁路：必须明确新目标。
- 修复并发create覆盖候选及并发READY→start两次调用adapter：创建/开始单在途，adapter锁内重新核验对象/状态/绑定；第二请求直接409。
- adapter已提交后取消、HTTP异常、普通异常或缺/空/非法runId回执均FAILED且结果未知，停止新的创建/启动/重连准入，不声称已停车或自动重试。解除需后续明确对账流程。
- provider线程写后SystemExit/KeyboardInterrupt不能留下pending/READY；统一UNKNOWN并保留租约，新start与普通release被拒。

## 文件和接口

| 范围 | 新增或修改 |
|---|---|
| 管理后端 | 新`app/execution_preflight.py`、`test_execution_preflight.py`；改`app/main.py`、`models.py`、R01`engine_gateway.py`与controller共享client |
| 引擎后端 | 新`backend/application/runtime/execution_kernel.py`、`backend/test_execution_kernel.py`；没有生产接线 |
| Vue | `src/api.ts`补类型/预检GET；tasks store/页面及3个测试文件补目标、预检、来源/版本和生命周期守卫 |
| 文档 | 规格V1.2.1 §46、`r02-interface.md`、跨模块fixture证据、本报告、日志、README及追踪文档 |

没有新增框架、依赖、数据库、服务种类、重复Task/Run实体或生产执行端点。单纯端口数字不是产品页面：8000为平台业务所有者，8001为真实CARLA所有者，5173为用户统一入口；本轮继续收敛历史重复运行逻辑。

## 验证

| 检查 | 结果和边界 |
|---|---|
| backend全量 | 281/281，通过，21.503秒；`r02-backend-tests.log`，含新内核24项 |
| 管理后端R02/R01及既有相关进程内回归 | 125/125，通过，0.247秒；`r02-platform-tests.log`列准确命令/类。没有启动旧TestHttp类或监听服务 |
| Vue全量 | 733/733，通过，61文件；`r02-vue-tests.log` |
| Vue最后文案映射聚焦 | task-pages5/5通过，无执行逻辑变化 |
| 最终类型/生产构建 | 通过，Vite7.34秒；`r02-vue-build.log`，保留既有大chunk警告 |
| 独立跨模块fixture | 实际会话producer→网关validator→预检模块兼容、uint64不丢精度、算法深拷贝、正常帧前进、传感器换代拒绝、执行始终关闭均通过；`r02-cross-module-fixture.json`显式标离线fixture |
| Python编译/差异空白检查 | 目标文件通过 |

隔离fixture的provider、场景、算法和源身份均为测试数据，不是在线实测、真实AI算法、实物HIL或性能证据。281/125/733是不同范围的软件测试计数，不是指标得分。

## 当前状态和后续门禁

只读核对8000/8001仍无监听，原CARLA PID13404仍存在。此前策略拒绝后台启动的事实保持，本轮没有重新尝试；用户可按`manual-recovery.md`手动恢复服务。当前页面需要服务才能加载任务与会话；代码通过不等于已上线。

R02a/b软件完成，真实执行门禁未完成。下一步需恢复并现场核对R01、统一所有HTTP/WS/AI/legacy写入口的控制权门禁、实际RuntimeProvider和场景编译/实例化，再验证Run状态确认和真实时钟。实际算法服务/程序或被测控制器的型号、协议、输入输出样例仍待提供。没有这些资源不宣称20Hz、完整按Run原始归档、HIL硬件或招标全项验收；不继续在当前不可用服务上激活控制执行。
