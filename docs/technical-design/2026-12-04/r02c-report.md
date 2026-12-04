# R02c 统一写入门禁与显式执行适配

日期：2026-12-04。授权：用户继续按技术评分设计重构，沿用已裁决真实性、画质、29指标/8必过项规则。根规格V1.2.2 §47，源DOCX及追踪关系不变。

## 交付结果

本切片完成实际代码接线及隔离软件验证；**当前真实场景准备和现场执行尚未通过，平台整体重构未完成**。没有启动新业务进程或操作当前CARLA。

1. bootstrap共用MutationGate，旧HTTP/WS/AI/场景/相机/传感器/生命周期控制入口实际持票；旧排队任务带epoch/source/deadline，换所有者后不能迟到写新世界。自动驾驶/AI持续控制与安全停车禁止新租约，旧碰撞回调不能控制新ego。
2. 8001执行controller→ExecutionService→ExecutionKernel→CarlaRuntimeProvider实际连接。默认关闭，显式部署开关及服务间密钥缺一不可；租约、fence、来源/传感器代际、截止和有界幂等回执共同校验。
3. 8000原EngineManager接入同一个有界网关client。明确initialize确认READY、start确认后公布执行runId/RUNNING；pause/resume/step/advance/stop/release按回执确认。未知结果保留原请求，仅GET对账，不重POST、不降Demo、不进入旧录制/模拟测评。
4. bind-existing纯编译逐字段比较，不加载地图、出生/替换Actor或改源画质。原生provider先准备核对，再保存原settings并进入0.05秒同步模式；显式step/advance才tick，实际帧与simulationTime必须恰好前进。stop提交制动并恢复保存settings，确认后才能释放；不销毁原传感器。

## 文件范围

新增后端：

- `backend/application/runtime/mutation_gate.py`
- `backend/application/runtime/scene_preparation.py`
- `backend/application/runtime/carla_runtime_provider.py`
- `backend/application/runtime/execution_service.py`
- `backend/interfaces/http/engine_execution_controller.py`
- 四份对应`backend/test_*.py`测试。

修改后端：`bootstrap.py`、`runtime/execution_kernel.py`、`runtime/engine_session.py`、`ego_vehicle_control_service.py`、HTTP `task_controller.py`/`ego_vehicle_controller.py`；既有AST隔离fixture适配与会话测试。门禁在注册入口或底层service处接线，无生产fallback。

平台新增：`app/gateway_execution.py`、`test_gateway_execution.py`、`test_gateway_execution_chain.py`。修改`app/engine_gateway.py`、`app/execution_preflight.py`、`app/main.py`。本切片未改Vue产品页面/业务数据模型/SceneSnapshot版本，未新增框架/服务/数据库。

文档更新：总规格§47、README、progress/assumptions/requirements-matrix、迁移计划，本报告及协议/验证日志。

## 审查修复与回归重点

- 已拒绝command也记录ID及内容指纹，状态变化后同ID晚重试保持拒绝，修改body复用ID冲突。
- gate释放成功后才清kernel lease；释放竞争失败保留双方状态，可显式对账，不能留下孤立gate owner。
- 同步暂停后的帧年龄增长不等于断线。新initialize要求新鲜测量，持租约的显式操作及只读对账/释放按同源连接和租约核验，原生provider重新核实际帧；不通过getter刷新旧帧年龄。
- 超时/取消保留原生在途槽，真实线程结束前不能转交控制权；已发生写的异常不伪装成“零写拒绝”。
- 准备成功报告先检查64KiB回执大小，再尝试修改settings。已存在外部同步模式拒接管。
- stop先GET确认当前有效租约后直接提交，不依赖普通renew槽；容量满时预留stop及后续release仍可执行。此项实际service容量3隔离回归通过。

## 测试与构建

软件测试不代表CARLA现场、传感器精度、20Hz或硬件验收。准确命令和结果保存在同目录日志。

- 后端：349/349，29.917秒；`r02c-backend-tests.log`（完整discover，含gate/compiler/native provider/controller/service/kernel）。最终部署密钥配置对齐后会话/controller/service定向26/26通过，见`r02c-final-focused-tests.log`，编译通过。
- 业务平台：142/142，1.281秒；`r02c-platform-tests.log`（明确列出所选进程内/ASGI类；未运行会监听端口的旧TestHttp套件，业务存储临时隔离）。最终legacy提示文案及密钥配置对齐后定向链路41/41通过，见`r02c-final-platform-focused-tests.log`。
- Vue：733/733，61文件；`r02c-vue-tests.log`。
- Vue类型检查与生产构建：通过，7.75秒/1852模块；`r02c-vue-build.log`，已有chunk体积提示保留。

跨模块测试实际经过EngineManager→GatewayExecutionAdapter→native HTTP字节编码/解析→进程内ASGI controller→ExecutionService/kernel/gate→隔离provider；响应丢失后只GET且原start只执行一次。另以真实CarlaRuntimeProvider的默认collector接入测试World，证明规范化场景准备不满足时明确拒绝且零settings/control/tick写入。原生provider的完整正向生命周期使用明确补全的隔离profile，**没有把fake profile当生产实测**。

## 未完成与门禁

- **生产准备不具备通用可执行性。** 现SceneSnapshot目录仅Town01/03/05，当前真实Town10HD_Opt未支持；默认kinematic/bicycle不是已验证的CARLA原生模型。collector未提供原生对应语义的环境标签、路面摩擦、轴距、通用噪声约束和近距“超声”等缺项。现有已保存场景可能全部被prepare拒绝；后续必须完成原生场景模型及参数映射，不能只启开关后宣称可用。
- 外部算法仅完整版本/hash绑定，未执行插件，算法运行及20Hz六步循环未交付；rawRecording/algorithmExecution=false，总executionReady=false。九类原始归档、同Run测评/回放、真实硬件与P19/P21仍未完成。
- lease TTL上限30秒；平台每次显式动作可续期，没有自动心跳。活动lease过期、碰撞安全预占或native UNKNOWN后的受控恢复仍未实现，保留所有权并拒新执行。当前接口默认关闭，不作为无人值守连续运行交付。
- admission256/command256/每租约kernel128回执有界、不淘汰，容量满明确阻断；为当前owner有效停止/释放保留槽。不以新ID或后台自动重POST绕过。
- 没有真实外部client的全局CARLA访问控制，门禁覆盖本进程入口；原生provider检测外部tick/settings/source变化后拒绝继续。
- 当前只读端口检查仅Vue5173监听，8000/8001无监听，CARLA PID13404存在。先前自动审批拒绝新版后台启动，仅返回`blocked by policy`，未给具体原因；本轮未重试或换工具。恢复说明见`manual-recovery.md`。

本切片符合默认关闭、真实不回退和缺测不冒充的规格；软件自验通过后记录交付。当前真实准备、部署及端到端门禁未通过，不能标R02整体、P19/P21或招标验收完成。
