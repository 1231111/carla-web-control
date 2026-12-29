# 被测对象热插拔生产架构评审

日期：2026-12-28。目标引擎：CARLA 1.0。结论状态：**评审完成；生产级任意热插拔不通过**。

本次评审检查当前工作区源码、公共合同、页面入口、部署和历史证据，并由两名其他代理分别审查算法生命周期及仿真/控制交接。没有修改产品运行代码，没有启动业务服务、CARLA、外部被测算法或物理台架。本目录仅保存评审和隔离诊断证据，不代表已经修复发现。

## 1. 结论及“任意”的边界

现有架构支持符合公开输入输出合同、已注册并通过体检的被测对象在任务之间更换；运行中支持受限的直接控制器影子替换。它不支持六类对象在运行中任意加载、摘除或重编排，现有受限切换也有生产阻断缺陷。

“任意对象”应解释为任意遵守适配器和合同的实现，不能解释为任意二进制、协议或硬件无需适配即可加载。完整要求还必须区分注册、资源加载、影子接入、激活、摘除和注销；不能以内部 lease.release 替代所有生命周期动作。

| 能力 | 当前判定 | 实际边界 |
| --- | --- | --- |
| 感知、定位、规划、控制、端到端、云控统一接入 | 已实现合同与适配 | process/gRPC/container；HIL仅control直控。不是任意协议自动适配。 |
| 任务间更换版本，不重启平台/CARLA | 已实现 | 新任务冻结新精确版本；旧Run证据不变。 |
| Run内加载新直控候选但不接管 | 有受限实现 | 同类型/合同/输入选择/输出模式/deadline，额外资源可用。 |
| Run内替换control或输出control的end_to_end | 有实现，生产门禁不通过 | 同帧影子、连续稳定、下一精确帧单次令牌、切换事件归档；存在本报告P1。 |
| 四车各自替换车端控制器 | 沿用受限直控机制 | 不等于原子替换四车整体或云控对象。 |
| 感知/定位/规划/云控Run内通用替换 | 不支持 | 没有通用阶段热替换合同及执行路由。 |
| Run内新增/删除阶段或改变数据依赖 | 不支持 | 冻结拓扑与输入不变；缺动态图版本、依赖重验与过渡语义。 |
| 取消未激活影子候选 | 有实现，存在并发缺陷 | cancel不是摘除当前活跃控制器。 |
| 摘除活跃对象、其余阶段继续 | 不支持通用操作 | 现有路径是停止Run或替换受支持直控。 |
| 对已注册对象排空、下线、注销 | 公共生命周期不完整 | 没有对应公开offline/unregister/detach管理接口/UI；枚举offline是体检阻断状态。 |
| 物理HIL在线影子替换/物理拔插 | 明确不支持/未验 | physical_shadow_unsupported；需隔离硬件通道和联锁验收。 |
| 服务重启后恢复原热切换 | 不支持原位续行 | 仅恢复注册配置/组合，重新registered并要求体检；lease/shadow不恢复。 |
| 长期、高并发、目标GPU、确定实时切换 | 证据不足 | 0.05秒仿真步长不证明50ms端到端实时性。 |

接口范围依据：`exam_registry.py:34,200,221`、`exam_switching.py:40–66`、`ExamRuntime.prepare_shadow:246`、`CloudExamRouter:73`、platform tasks `api/exam.py:300`、`ExamCenterView.vue:464`。路径分别位于algorithm_center、simulation、platform和apps，详见下节链接。

## 2. 现有架构评价

```mermaid
flowchart LR
    UI[工作站] --> P[平台：身份/任务/版本冻结]
    P --> S[Simulation：唯一世界写者/帧边界/停车]
    P --> A[Algorithm：注册/体检/lease/适配器]
    S --> A
    A --> C[进程/容器/gRPC候选]
    A --> H[HIL网关：设备/映射/联锁]
    S --> CARLA[CARLA 1.0]
    S --> D[Archive：帧/切换事件/封存]
    P --> D
```

可保留的基础：管理与执行分离、simulation唯一写世界、算法独立进程/连接、版本与同帧校验、受限输入选择/真值隔离、异常拒绝与停车、先归档切换事件并核验生效帧、历史冻结不重写。热替换已经进入正式ExamRuntime主循环，并非只有独立演示接口。

主要不足是生命周期和资源所有权尚未形成一个可以跨并发请求、清理阶段和进程重启一致执行的事务。解决这些问题无需改变CARLA服务端源码，也无需重写整个服务架构。

旧 `docs/architecture-carla.md` 为2026-11-30文档，仍引用根services路径及早期平台直连设计，不能作为当前热插拔实现的事实源。本次以现有模块/代码和近期考试合同为准。

## 3. 生产阻断发现

P1表示应阻断生产热插拔放行的高优先级问题；P2表示需要整改的可靠性/完整性问题。这是代码与功能评审级别，不代表进行过外部攻击或真实台架故障试验。

### P1-1：冷加载持有控制器全局锁，停止意图不能及时进入

[exam_controller.py:103](../../../modules/simulation/services/simulation-service/interfaces/http/exam_controller.py:103) 在路由RLock内调用prepare_shadow；[exam_runtime.py:255](../../../modules/simulation/services/simulation-service/application/runtime/exam_runtime.py:255) 进行候选configuration及远端冷加载。[stop路由:96](../../../modules/simulation/services/simulation-service/interfaces/http/exam_controller.py:96) 同步等待同一锁，可能阻塞async事件循环。[客户端:48](../../../modules/simulation/services/simulation-service/application/runtime/exam_clients.py:48) 对非frame影子操作使用30秒网络超时。

隔离内存ASGI复现：候选准备阻塞300ms，stop进入延后约306.1ms。该数字仅为软件复现，不是现场停车延迟测量。修复应缩短路由锁范围，将远端I/O移至锁外，以Run/代次校验收束结果；停车/取消意图具有独立、有限等待路径。

### P1-2：取消与提交切换没有共同串行化

[commit_shadow:152](../../../modules/algorithm_center/services/algorithm-service/application/exam_switching.py:152) 取得shadow及lease锁，但[cancel_shadow:189](../../../modules/algorithm_center/services/algorithm-service/application/exam_switching.py:189) 不取得同一shadow锁，直接改状态并释放候选。

确定性纯内存复现：cancel返回cancelled、activeUnaffected=true，同时commit返回成功，最终activeReleased=true、candidateReleased=true、shadowState=committed。即服务宣称切换完成但两个执行租约均失效。需统一同一切换事务/代次下的prepare、commit、cancel、release顺序，定义取消与提交的唯一胜者；锁后重验状态。

### P1-3：体检绕过执行槽与CPU/内存准入

[check:157](../../../modules/algorithm_center/services/algorithm-service/application/exam_registry.py:157) 直接创建adapter，未使用[lease:243](../../../modules/algorithm_center/services/algorithm-service/application/exam_registry.py:243) 的容量/资源预留。

确定性纯内存复现：slots=1、CPU=1核、memory=128MiB时，两对象并发体检的存活worker峰值为2，且都ready。生产中体检/冷启动/影子/运行/排空必须纳入同一预算，不能只约束正式帧；可另设受限体检配额，但须预留且不挤占当前Run承诺资源。

### P1-4：相对路径脚本没有进入实现版本冻结

[注册:55](../../../modules/algorithm_center/services/algorithm-service/application/exam_registry.py:55) 仅要求command[0]绝对路径；[implementation_artifacts:85](../../../modules/algorithm_center/services/algorithm-service/application/exam_registry.py:85) 只摘要绝对文件参数。

确定性纯内存复现：注册python + cwd/candidate.py，体检后更改相对脚本，仍可lease且configurationHash不变，工件目录只有python.exe。未运行该脚本。需显式不可变制品清单覆盖入口、模型及运行依赖；按冻结工作目录解析并固定真实制品，而不是把解释器摘要当作考生版本证明。

## 4. 可靠性及生命周期发现

| 级别 | 确认问题 | 证据/影响 | 整改方向 |
| --- | --- | --- | --- |
| P2 | commit成功后超时，候选清理责任丢失 | [exam_runtime.py:691](../../../modules/simulation/services/simulation-service/application/runtime/exam_runtime.py:691) 先做deadline门禁、693才登记新lease。内存正式循环复现成功提交返回延迟130ms（100ms预算），清理仅释放旧lease，候选未释放且requiresReconciliation=true。 | 在任何后置验证前接管候选资源所有权，失败统一回收并保留待核对状态。 |
| P2 | 资源未关闭就返还容量 | [release:294](../../../modules/algorithm_center/services/algorithm-service/application/exam_registry.py:294) 先released=true再close。复现slots=1旧adapter未关闭，新lease已成功。 | draining仍占预算；只有资源退出确认后转released，失败进入quarantined。 |
| P2 | 容器inspect超时使记录卡在checking | [exam_adapters.py:170](../../../modules/algorithm_center/services/algorithm-service/infrastructure/exam_adapters.py:170) TimeoutExpired未被registry.check捕获。模拟Docker返回复现异常与checking残留，无Docker调用。 | 统一适配器异常、失败终态及有界清理/重试条件；不得自动重复未知写入。 |
| P2 | 释放历史和影子记录缺长期回收 | registry只追加leases，release保留workers/config/latestFrames；[exam_switching.py:49](../../../modules/algorithm_center/services/algorithm-service/application/exam_switching.py:49) 累计1000条shadow后永久拒绝，terminal未清理。源码确认，未冒充压测。 | 持久审计与活动索引分离，终态清理/配额、owner失联对账；清理失败不虚报容量。 |
| P2/部署限制 | 同目录双实例缺所有权保护 | [registry:104](../../../modules/algorithm_center/services/algorithm-service/application/exam_registry.py:104) 与_save仅进程内锁。两实例注册复现磁盘丢一条记录。默认[serve:277](../../../cluster_runtime/transport.py:277)明确workers=1，不声称当前默认部署使用多worker。 | 当前先强制实例/目录互斥；需扩展时再引入耐久共享状态与fencing，禁止简单增加workers。 |
| P2 | 页面影子状态没有完整绑定Run | [ExamCenterView.vue:335](../../../apps/sim-workstation/src/modules/algorithms/views/ExamCenterView.vue:335) 换runId不清shadow；prepare await后无Run代次检查。代码检查确认，未浏览器复现；服务端仍拒绝跨Run。 | 固定{runId,vehicleId,shadowId,generation}；切Run清本地引用并保留未决操作追踪。 |

另需明确：gRPC只释放本端channel，并不负责停止远端算法进程；重启仅恢复注册配置/组合，不恢复lease/shadow；没有通用lease TTL/owner心跳回收。硬件摘除必须通过HIL安全状态/ACK及物理联锁，不能由普通进程close代替。

## 5. 可复用的目标方案

不新建平行运行时。职责继续留在platform/algorithm_center/simulation/data_storage/hil_gateway现有模块。

1. 平台提供完整、权限受控、可查询的注册/加载/影子/激活/排空/摘除/注销生命周期；公共字段与状态必须版本化，保护历史冻结。
2. Algorithm统一计算体检、启动、活动、影子、排空和隔离占用；配置与实际制品摘要绑定。stage lease使用明确owner、generation、operationId，提供只读查询和未知结果对账。
3. Simulation保持唯一控制权仲裁和世界写入。切换只发生在确认的帧边界，同帧只允许一个活跃输出。取消、提交和停止共享状态机，但外部I/O不能占住停止路径。
4. 对运行中阶段替换，先定义各类型状态迁移/重置、输入可用性、上下游暂停或拒绝、warmup和激活条件。感知/定位/规划/云控不能套用油门/制动/转向差值作为通用稳定判据。
5. 摘除活跃阶段时，先确定有资格的替代路由或进入安全停止；必要阶段缺失不得静默跳过、复用旧帧或伪造成功。运行中增删阶段需新拓扑版本及依赖验证，另行设计合同。
6. Archive保存切换请求、准备/提交/生效/取消/未知/清理事实，Run历史不重写；资源清理与世界释放分别确认，重启先reconcile再准入。

## 6. 生产验收门禁

- 先解决全部P1，再验证已实现直控热切换；不能以新界面或增加适配器替代这些修复。
- 每个支持的对象类型/适配器分别验加载、影子、激活、摘除、重新加载，符合能力矩阵；不支持明确拒绝。
- 重复/并发prepare、commit、cancel、stop以及ACK丢失时，只能存在一个确定的控制权结果；不重发未知控制写入。
- 候选故障、清理失败、服务失联/重启时不得放弃资源所有权或虚报released；确认无残留进程/容器/设备占用。
- 同一帧实际应用输出、候选身份、配置/制品摘要、切换事件、F+1原生回读、封存和回放必须一致。
- 体检/影子负载下独立测停止准入延迟、帧截止命中率、切换停顿、资源峰值和长稳增长；具体门限按目标硬件冻结后验，不凭本次软件复现承诺性能。
- HIL增加物理设备、隔离通道、供电/心跳/急停联锁验收；软件ACK不作为硬件拔插证明。

## 7. 本次实际验证与限制

- Simulation：`test_exam_switching_runtime.py`、`test_exam_switch_integration.py`、`test_exam_controller_boundaries.py`，真实执行结果 **9 passed，1项依赖弃用警告**；纯软件/临时目录，不连接CARLA。
- 本目录 `reproduce.py`：6项隔离诊断，结果在 `result.json`。用纯内存adapter和模拟Docker返回，未启动服务、引擎或外部候选；完整执行退出0。命令：`python -I -B reproduce.py <仓库绝对路径> <新结果JSON路径>`，需现有项目依赖。
- 其他代理对内存ASGI停止阻塞和内存正式循环候选超时清理作了独立复现；数字及边界如上，不是现场性能试验。
- 历史总报告称100帧Run发生过16帧旧版/84帧新版切换，但当前checkout缺少其链接的 `stage1/actual-shadow-control-01-evaluation.json`；本次不能独立复验该历史原生结论。
- 没有真实GPU模型/跨主机/物理HIL/长稳容量验收。没有修改本次发现对应的运行代码，也没有发布、部署、创建提交或改变生产验收状态。

交付判断：**架构基础可复用；任务间热插拔已有；Run内直控热替换受限且待整改；任意对象运行中加载/摘除不满足。上述软件架构整改不需要修改CARLA 1.0服务端源码。**

## 8. 后续完成度核对的证据补充

后续核对已沿native-run-index定位到外部原件，并离线校验历史shadow Run的100帧、16/84版本分段、唯一切换事件、F+1控制回读与逐帧seal摘要。因此第7节“本次不能独立复验该历史原生结论”是本报告初审时的范围限制，不再作为当前证据结论。当前可确认该历史直控Run真实执行；本报告列明的生产缺陷仍未修复。详见[设计完成度核对及原件位置](implementation-status.md)。
