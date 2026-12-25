# 阶段3：原生制作事务、共享校验与启动接线复审

2026-12-22。本文仅记录阶段3原生适配子任务；平台冻结、正式协调器、HTTP与全量汇总由主代理报告。`productionAccepted=false`。全部执行证据来自隔离协议替身或已安装SDK的值类型；没有连接、重启或写入现场CARLA。

## 落点与完成项

| 文件 | 责任与边界 |
|---|---|
| `services/simulation-service/application/runtime/authoring_transaction.py` | 注入既有world、ego、guard、scheduler及唯一clock。ENU→CARLA的y/yaw取反；精确资产/蓝图/目标版本核对；Actor生成、环境/动力学下发、同帧回读、行为与清理。constructor/prepare失败保留可核对custody。 |
| `…/authoring_pid.py`、`…/pid_baseline.py` | 复用既有官方PID来源解析与原增益/控制上限。只返回非主车控制，不下发、不tick；明确路线，不吸附猜车道。既有0–10 km/h基准范围外拒绝。 |
| `…/authoring_backend.py`（主代理集成） | 复用注入client、所有权票据与SimulationRuntime/WorldClock；空世界/原件/语义核对、分步身份交接、传感器监听、部分失败清理与回执预算。未新建CARLA Client或第二写者。 |
| `modules/scene-editor/api/app/authoring_run_contract.py` | 共享纯校验：原生天气必须显式完整；雨/雾仅以归一化值×100核对；天气与dry/wet语义一致；显式档案倍率及μ/0.8换算后均须在原生0–10范围内。机械发布由主代理完成。 |
| `modules/scene-editor/web/src/sceneDocument.test.ts`、API与runtime定向测试 | 旧文档无新可选字段时不增字段/不改哈希；原生目录严格字段/数值/往返；事务归属、错误、恢复及真实bootstrap适配器接线。 |
| `services/simulation-service/bootstrap.py`（主代理修复） | 本地句柄adopt、既有传感器配置与回调登记。新camera几何缓存显式接收新ego/camera/world句柄，避免交接前读取旧state.camera。 |

所有native写入须经过当前opaque guard：backend保护世界生成、Actor/传感器spawn及listen/stop/destroy；设置/tick经唯一WorldClock；控制经ActorScheduler；天气/物理事务分别重验guard。adopt只更新本地缓存，不进入旧任务队列、不执行SDK RPC。已确认的传感器先保存custody，再登记/监听，登记失败可清理；未知native结果保留所有权，禁止重发生成、物理写入或盲目释放。

动力学与路面μ合并为同一次`NativeDynamics`事务，保留精确资源配置哈希；省略的轮胎基线只能从实际Actor读取。恢复原SDK物理对象后核对完整可读属性。`wheelWidthM`、`corneringStiffness`、`springRate`、`suspensionDampingRatio`继续封存只读。μ明确是等效轮胎倍率，不是逐轮地面接触材料。

## 环境支持域

- `clear`要求降水/雾/云量为零；`cloudy`要求正云量且无降水/雾；`rain`要求正降水；`fog`要求正雾；`night`要求负太阳高度。只用零/正值/符号检查，不增加气象分类阈值。雨雾数值仅容许十进制乘法的浮点表示误差，零不等于正值。
- `dry`/`wet`分别要求原生wetness为零/正值。雪、冰、积水、沙尘及未定义阈值的dawn/dusk拒绝执行；非零原生`dust_storm`同样拒绝。独立`timeOfDay`/`lighting`没有映射，拒绝静默忽略。
- `clockTime`及`openScenario`保留为导出目录；没有把日期或OSC太阳照度lux猜算为CARLA参数。已知原生光学字段的下发/读回只构成功能证据，不构成照度或物理标定。

## 失败复现与验证记录

以下是相互重叠的定向批次，不能相加当作独立测试总数。原始失败未删除，未放宽断言换取通过。

| 批次 | 结果与证据 |
|---|---|
| backend首次复审 | 5失败/1通过；`evidence/production-completion/stage3/backend-first.txt`。修正首轮控制/清理/身份等集成问题后，事务/PID/backend及相关动力学/交通定向由107项扩展到109项通过；以`native-transaction-final.txt`的109通过/1既有弃用警告为最终留证。 |
| 共享环境/显式μ首次 | 28失败/50通过；`environment-contract-first.txt`。证实旧校验会放过雨雾比例矛盾、天气/路面不一致、dawn/dusk及显式倍率超界。 |
| 共享校验最终 | 新增dust拒绝后独立契约79通过；与documents/contracts/dynamics routes合跑194通过/2既有依赖弃用警告，`environment-contract-configured-final.txt`。`environment-contract-final.txt`保留未加载已安装roadgen配置时的1失败/192通过；实际回执501，补既有工具路径后通过，未改保存判据。 |
| Web目录 | `sceneDocument.test.ts`104通过，`native-weather-web.txt`；类型检查exit 0，`native-weather-typecheck.txt`。严格校验缺失/未知/非有限/越界字段，目录深拷贝往返及旧文档字段保持。旧Python文档SHA固定回归为`d862cdfed5a1bc6de1e92082a08cb6edf9d7089b6d4a3180cc382cf85d81bbdc`。 |
| 真实bootstrap隔离首次 | 1失败/46通过，`bootstrap-wiring-first.txt`。新camera在sensors-created交接前登记，几何缓存错误读取state.camera=None，留下unavailable记录。 |
| bootstrap修复后 | 47通过，`bootstrap-wiring-final.txt`。覆盖实际requirements导入/Pillow值操作、五个adopt阶段零RPC、EngineSession generation一致、camera/lidar/radar/collision四回调精确来源、过期camera源拒绝、新camera刚体几何。 |
| μ测试拆分 | 显式profile已可前置判定：构造时ValueError，World.writes为空。省略profile轮值、实际原生FL基线10及μ=.9：readback后拒绝`authoring_mu_native_range`，没有physics写入，已知准备事务仍可确认清理。两例包含于上述47项。 |

bootstrap进程使用临时`AISTAR_DATA_DIR`、关闭AUTO_START/AUTO_CONNECT，并patch `carla.Client`与`socket.create_connection`禁止任何连接。SDK仅提供Transform/Location/BoundingBox等值类型；任何未提供的原生句柄方法访问都会令测试失败。安装环境为锁定项目依赖及CARLA 0.9.16值类型；未以此宣称1.0或0.9.16真机互通。

## 复审剩余项与真实性限制

1. 原生基线的μ限幅边界风险已关闭：原先`_same`的1e-6表示容差会将真正超界与限幅结果视作一致（基线8.888889、μ=.9的未限幅值为10.000000125000001）。现作者事务先严格检查未限幅值在原生0–10范围内，再核对等效函数结果，不修改既有road_grip的其他调用。新增接近上界与明显超界两种原生基线用例，连同显式前置及正常μ用例4项通过，无physics写入；结果见阶段3总报告。新增全链零倍率读回及原值恢复用例也通过，0值作为原生合法范围，不被误当缺测。
2. 正式CARLA原件加载、资产生成/碰撞/初速、天气/物理写入回读及清理仍缺GPU机器证据。蓝图名、显式测试review记录、GLB预览和协议替身不证明模型已烘焙到CARLA。
3. 支持域仍为single-ai、OpenDRIVE权威原件、均匀μ、车辆/行人/交通灯/障碍物及set-speed/stop和time/speed/distance触发；主车不能再由场景路线/行为形成第二控制器。动态信号、分段μ、其他动作及场景传感器编辑没有被放行。
4. 大回执在原生修改前按既有64KiB边界拒绝，未抬高预算；不据小型协议fixture宣称100 Actor运行、持续20Hz、实物HIL或物理精度达标。未启动阶段4，未部署8010，未重写后端或引入依赖。

是否符合规格：已实现部分的软件边界和真实性标识符合冻结设计；阶段3总门禁、真机窗口及最终生产验收以主代理报告与实际证据为准，`productionAccepted=false`保持。
