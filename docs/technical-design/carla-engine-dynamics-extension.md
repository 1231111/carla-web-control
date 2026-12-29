# CARLA 动力学引擎扩展方案（未实施）

本文件仅记录需要修改 CARLA 服务端或其 Chaos 集成层的方案。没有修改、构建或启动 CARLA/Unreal，没有新增可调用的引擎 API，也不把下列提案当作当前能力。本轮无需改引擎的场景接线见 [native-scene-dynamics.md](native-scene-dynamics.md)。

## 1. 核对基线与限制

- 已只读核对 `D:\CARLA\source-3ea1661`，Git 提交为 `3ea166118d2c3c094b13b15c5b7a66a9a279998d`，工作树干净。该目录为稀疏检出：已物化 Docs 和部分 Unreal 模块；LibCarla、PythonAPI、CMake、Skills 等在该提交中存在，通过 `git show HEAD:<path>` 阅读，没有扩大检出范围。
- 下文 CARLA 相对路径均以该目录为根。`Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/` 简写为 `Carla/`。行号对应上述提交，不代表当前正在运行的二进制一定由该提交构建。
- `CMakeLists.txt:37` 声明 CARLA 1.0；`Docs/build_windows_ue5.md:1` 描述 UE 5.8 构建。`Carla/Vehicle/CarlaWheeledVehicle.cpp:1175` 中仍有 UE 5.5 注释，因此不能用注释推断实际 Chaos 实现或二进制版本。匹配 Unreal 引擎源码未在本次核对范围内，具体求解器字段、回调签名、setter 名称均须在实施前确认。
- 已读取该提交的 `Skills/ue58/build-carla-ue58/SKILL.md`。其执行脚本面向 Linux；Windows 构建步骤以本提交 `Docs/build_windows_ue5.md`、`CMakePresets.json` 和 `Unreal/CMakeLists.txt` 为依据。本轮不执行构建技能中的安装、下载或前置检查脚本。
- 文中“已确认”有代码依据；“拟新增”是待评审合同；“待确认”是实现门禁。不会承诺未经测量的采样率、受力精度、性能或兼容性。

## 2. 当前能力边界（已确认）

| 能力 | 当前真实路径 | 结论 |
| --- | --- | --- |
| 已接入整车参数及部分逐轮参数 | 平台 `modules/platform/services/platform-api/modules/platform/modules/resource_library/contracts/dynamics_contract.py`；网关 `modules/simulation/services/simulation-service/application/runtime/native_dynamics.py` | 显式稀疏参数、预检、应用、回读、漂移和恢复沿用现有事务；不等同于车辆标定完成 |
| 轮宽、侧偏刚度、弹簧刚度、悬架阻尼比回读 | `Carla/Vehicle/CarlaWheeledVehicle.cpp:875,877,898,900` | 从运行时轮对象或尚未初始化时的轮类默认值复制；这是配置回读 |
| 上述四类参数运行时写入 | `Carla/Vehicle/CarlaWheeledVehicle.cpp:1004` 的 `ApplyWheelPhysicsControl`；`Docs/python_api.md:4328` | 当前应用函数没有写入这些字段；不能因为 RPC/Python 对象中有字段就宣称生效。网关 `_WHEEL_READ_ONLY` 和运行合同继续拦截 |
| 逐轮遥测 | `Carla/Vehicle/VehicleTelemetryData.h:15`；`Carla/Vehicle/CarlaWheeledVehicle.cpp:1154` | 仅导出侧滑、纵滑和角速度；现有侧滑从弧度转为度。未导出逐轮力、轮载、接触点、接触材料 |
| RPC 遥测合同 | `LibCarla/source/carla/rpc/WheelTelemetryData.h:39,71`；`VehicleTelemetryData.h:111` | 使用定序 MsgPack 数组；不能直接替换字段或顺序以免破坏旧 SDK |
| 物理子步配置 | `Carla/Game/CarlaEngine.cpp:1489`；网关 `application/runtime/exam_runtime.py:475,799` | 可配置 substepping/maxSubsteps/maxSubstepDeltaTime；没有因此产生逐子步记录 |
| 帧级采集时机 | `Carla/Game/CarlaEngine.cpp:1392` | 世界快照和 `PostPhysTick` 在帧后处理；不能将一个世界帧插值成“真实物理子步” |
| 制动压力 | 网关 `application/runtime/actuator_models.py:139,143`；`emergency_stop.py:1` | 现值 `modelPressureKPa = appliedBrake × maxPressureKPa` 是未标定软件模型，明确 `calibrationVerified=False`；不是 CARLA 液压状态或测量值 |

轮中心位置也不是轮胎接触点：`CarlaWheeledVehicle.cpp:912` 调用 `GetWheelWorldLocation`，`OldLocation` 在 `:916` 根据速度估算，不能用来替代真实接触命中或子步历史。

## 3. 模块与调用方向（拟新增）

```mermaid
flowchart LR
  P[平台精确版本档案/能力矩阵] --> G[既有唯一仿真写者/所有权守卫]
  G --> R[带版本的新扩展请求/回执]
  R --> C[CARLA 主服务器游戏线程验证]
  C --> Q[物理安全边界命令队列]
  Q --> S[匹配版本 Chaos 求解器]
  S --> B[有界不可变子步样本缓冲]
  B --> T[帧结束聚合/独立版本数据流]
  T --> G
  G --> A[同 Run 归档/完整性与缺口记录]
  H[可选液压模型] --> Q
  H --> B
```

不新增独立 `world.tick()`、独立车辆控制者或另一套平台状态。扩展只在网关已拥有该 Run、世界设置及 Actor 时接入。所有新写入及恢复仍复用 `authoring_transaction.py` 的 guard 和 `native_dynamics.py` 的准备/回读/恢复生命周期。不得从浏览器直接访问引擎。

## 4. 轮宽、侧偏刚度及弹簧阻尼运行时配置

### 4.1 已核对的源码入口

| 文件 | 已确认职责 | 计划改造 |
| --- | --- | --- |
| `Carla/Vehicle/WheelPhysicsControl.h:79,87,162,175` | 四项 UE 配置字段已存在 | 保留原字段语义；补明确校验和单位说明 |
| `LibCarla/source/carla/rpc/WheelPhysicsControl.h:23,25,44,46,217` | 字段、双向 UE 转换及定序序列化已存在 | 不改现有定序数组；扩展能力与回执另用新版本消息 |
| `PythonAPI/carla/src/Control.cpp:445,447,466,468` | 现有 Python 属性绑定 | 保留旧属性，新增扩展的显式查询/请求绑定（名称待设计确认） |
| `Carla/Server/CarlaServer.cpp:2204,2280` | 现有 get/apply physics RPC | 保留兼容路径；新请求验证能力、Actor、版本和幂等键后入队 |
| `Carla/Actor/CarlaActor.cpp:862` | 区分活跃车辆/休眠数据的配置读取 | 新运行时应用拒绝休眠、销毁、非车辆及轮数组未初始化状态 |
| `Carla/Vehicle/CarlaWheeledVehicle.cpp:949,990,1004` | 整车应用先重建物理，再应用轮参数 | 增加实例级覆写与求解器确认；重建后重放，失败恢复 |

### 4.2 setter 策略与门禁

当前已看到的 setter 包括 `SetWheelRadius`、`SetWheelFrictionMultiplier` 等（`:1042` 起）。**未在本次已核对源码中证实**轮宽、侧偏刚度、弹簧刚度、阻尼比有可直接使用的运行时 setter，方案不臆造 `SetWheelWidth` 等现成 API。

实施前先阅读匹配 Unreal/Chaos 源码，按每个字段选择：

1. 若存在受支持的物理线程命令/运行时设置接口，封装为 CARLA 实例级更新，在物理安全边界应用，并从求解器实际状态生成确认。
2. 若只能在初始化时读取轮配置，为该 Actor 建立私有配置副本，在准备阶段受控重建物理状态后应用。不得修改共享 wheel class 的默认对象，否则同蓝图的其他车辆会被污染。必须核对复制生命周期、求解器重建、骨骼/轮映射和销毁释放。
3. 若轮宽在当前求解器/射线轮模型中不参与受力，不得把“回读变了”作为物理能力通过。明确其仅影响配置或特定碰撞形状；若业务要求接触斑宽度作用，需要另外设计轮胎/接触模型，而非补一个字段赋值。

请求到达时先一次性验证全部字段、轮数和 wheelIndex/几何位置映射，保存完整基线；不能在部分无效后继续应用。确认必须同时包含配置回读和求解器配置版本；后者不能仅从缓存或 `LastPhysicsControl` 产生。重建会改变接触、速度或悬架状态，默认仅在 Run 准备阶段允许，不能承诺连续驾驶中的无扰热更新。

### 4.3 单位合同

| 拟使用的扩展字段 | 对外单位/约束 | 已知引擎对应与待确认事项 |
| --- | --- | --- |
| `wheelWidthM` | m，有限正数，车辆适用范围由资源合同确定 | 现有 `wheel_width` 文档为 cm（`Docs/python_api.md:4355`），边界转换 ×100；真实受力用途须验明 |
| `corneringStiffnessNative` | 有限正原生参数；不宣称 N/rad | 当前头文件仅称 Tyre Cornering Ability、文档无物理单位；确认 Chaos 公式、角度/力单位后才能推出带 SI 单位的新字段 |
| `springRateNPerM` | N/m，有限正数 | `WheelPhysicsControl.h:173` 注释 N/m，生成文档 `:4399` 却称无量纲；必须核对匹配 Chaos 转换和静态挠度测试后开放，不能只按注释猜转换 |
| `suspensionDampingRatio` | 无量纲，0–1 | `WheelPhysicsControl.h:160` 及文档 `:4395`；不是 N·s/m 的阻尼系数，不把二者混用 |

这些名称是**新扩展提案**，不是对现有只读字段或 `native-dynamics/2` 的授权变更。确认单位和求解器接口后再提交正式合同，旧 `/2` 字段保持现义。

## 5. 逐轮力、轮载、接触点和物理材料采集

现有 `GetVehicleTelemetryData` 仅使用已核对的 `GetWheelState(i)` 和 `GetWheelAngularVelocity()`（`CarlaWheeledVehicle.cpp:1193`）。其注释说明旧 PhysX debug force/load 值不作为 UE5 有效遥测。不能恢复这些旧字段并读未更新的 Debug 属性，也不能用整车加速度分摊出“原生逐轮力”。

拟在匹配 Chaos 求解器计算轮胎力/悬架力、执行轮接触查询的位置采集**本步最终使用的值**，然后通过 CARLA 层导出。具体 Unreal 文件与字段须在取得匹配引擎源码后确认；若现有输出已携带某量，先复用，不重复物理计算。拟新增字段：

| 字段 | 语义/单位 | 有效性规则 |
| --- | --- | --- |
| `contactState` | `contact` / `airborne` / `unavailable` | 不用 false 混合“离地”和“没采到” |
| `contactPointWorldM` / `contactNormalWorld` | 同一次轮接触查询的世界位置 m / 无量纲单位法向 | 位置按 CARLA 世界坐标；与求解器输入一一对应，禁止以轮中心代替 |
| `tireForceWorldN` | 求解器最终轮胎接触力世界向量 N | 必须界定是否含法向分量；元数据固定 forceDefinition，不能跨版本改变 |
| `longitudinalForceN` / `lateralForceN` | 接触平面轮坐标投影 N | 坐标定义为 x 沿轮滚动前向，z 为接触法向，y=z×x；退化情况标无效 |
| `normalContactLoadN` | 实际接触法向载荷 N | 不能混用质量 kg、悬架弹簧力、配置 wheelLoadRatio；若只采到悬架力则另命名 `suspensionForceN` |
| `surfaceMaterialId` / `surfaceType` | 接触所用物理材料的稳定目录身份/表面类型 | 不导出 UObject 地址；由受控材质目录解析，换地图/重载需更新目录身份 |
| `materialFriction` / `effectiveFriction` | 材料配置摩擦值 / 求解器本步使用的有效值，无量纲 | 分开记录材质组合规则、轮倍率和其来源；没有有效值就 null，不把 roadMu 或倍率冒充接触测量 |

离地时位置/材质为 null；只有采集链确知本步接触力为零时力才写 0。采样失败一律 null+原因。每项或同源字段组带 `validity` 与 `source`，如 `solver`、`contact-query`、`model`、`unavailable`。接触材料必须来自与本步轮接触相同的查询结果；另做游戏线程射线只能标为辅助查询，不能替代真实轮接触证据。

必须实测并固化 Unreal 内部力、距离、时间、角度到 N/m/s/rad 的转换，不能把所有向量一律乘 0.01。旧遥测侧滑以度导出，新子步合同可选 rad，但必须显式新字段/单位，不改变旧 `lat_slip`。

## 6. 真实物理子步记录、线程与完整性

采样点应位于**实际执行的车辆物理步完成后**。先核对同步/异步 Chaos 路径、子步调度与多车调度，确认“世界物理步”与“车辆内部积分步”的层级；用 `sampleDomain` 区分，不能将内部积分步与世界帧混为一谈。现有 `OnPostTick` 仅用于收集已发布样本和发包，不能靠 Python 多次 RPC 或按 maxSubsteps 生成样本。

拟采用下列同步策略：

- 游戏线程验证请求、目录和 Actor 生命周期；在安全边界把不可变配置命令交给物理线程。每辆车单调 `physicsGeneration` 与 `configRevision`，重建、地图变更或 Actor 重生后旧命令/样本失效。
- 每个物理生产者写自己的预分配有界缓冲；不能默认所有车辆只有一个生产线程。采用每生产者单生产者队列或已验证的有界多生产者队列，消费者按原生序号归并；发布使用正确的 acquire/release 可见性，不能读写同一可变对象。
- 物理回调只复制数值/稳定 ID，不发 RPC、不写文件、不取平台锁、不创建 UObject、不解析材料名称。材料 ID 映射在游戏线程维护，物理侧只读安全快照。
- 帧结束发布不可变批次，明确各子步时间及归属帧。配置应用回执带 `effectivePhysicsStep`，避免在同一帧错误关联前后两份配置。
- 有界队列溢出记录 `firstMissingSequence`、`droppedCount` 和 `complete=false`；不能静默丢样后仍报告数据完整。记录要求为完整证据的 Run 一旦有缺口立即判采集失败，走既有受控停止/归档路径；不阻塞物理线程等待磁盘。
- 单 Actor 销毁、休眠、世界重载时停止新生产，等待当前回调完成再释放；先使 generation 失效，再清理消费队列。历史样本继续关联原 episode/actor generation，防止 ID 复用污染。

## 7. 扩展消息合同与兼容（拟新增，尚无 API）

保留旧 `get_telemetry_data`、`apply_physics_control`、旧 MsgPack 数组及档案；不直接在已有定序数组中插入字段。使用独立的扩展协议版本及能力协商；具体 RPC、流和 Python 方法名称在实施设计中确认。本节仅定义所需信息：

| 消息 | 必需字段及语义 |
| --- | --- |
| 能力清单 | `protocolVersion`、`serverBuildId`、`engineBuildId`、`physicsBackend`、`features`、每字段单位、sampleDomain、轮数/采集限制；必须由构建真实能力产生，版本字符串 1.0 不是扩展能力证明 |
| 配置请求 | `requestId`、`episodeId`、`actorId`、`physicsGeneration`、`expectedConfigRevision`、稀疏 wheel overrides、`requiredCapabilities`；requestId 同载荷幂等，不同载荷冲突 |
| 配置回执 | requestId、状态 `rejected/pending/applied/restored/unknown`、错误码、before/after 摘要、实际配置版本、effectivePhysicsStep、原生回读；RPC 超时不等于未执行，只能查询原 requestId，不自动重发 |
| 子步样本批次 | `schemaVersion`、serverBuildId、episodeId、actorId、physicsGeneration、sequence 范围、`worldFrame`、`physicsStep`、`substepIndex`、`simulationTimeS`、`deltaS`、`configRevision`、sampleDomain、逐轮数据、validity/source、complete/缺口 |
| 归档索引 | runId、场景/动力学资源精确版本摘要、引擎/SDK 摘要、采样合同、首尾序号、块摘要、缺口列表和结束原因；runId 由受信网关关联，不接受客户端任意覆盖 |

浮点必须有限，计数和 ID 有大小边界，单批轮数/样本数/字节数受限；无值用 null/有效性位，不能 NaN 或用 0 伪装。枚举未知值明确拒绝或标 unavailable，不解释为默认值。应用拒绝至少区分 `unsupported_capability`、`invalid_parameter`、`actor_not_ready`、`generation_mismatch`、`revision_conflict`；采集另区分 `sample_unavailable`、`buffer_overflow`、`world_reloaded`。以上为拟新增错误语义，不冒充现有错误码。

`Carla/Server/CarlaServer.cpp:336` 的同步绑定以及 `LibCarla/source/carla/rpc/Server.h:38,165` 证明同步 RPC 在 SyncRunFor 调用线程处理；已有游戏线程处理再接物理命令队列。不能在异步 RPC worker 直接访问车辆/物理材料。

平台继续按现有已登录用户/数据权限验证资源和 Run，网关按当前所有权票据验证车辆写入及恢复。引擎端验证 episode/Actor/代次并仅允许主服务器执行；现有 apply 和 telemetry 已使用 `REQUIRE_PRIMARY_SERVER()`（`:2233,2285` 附近）。令牌所有权并不能替代 CARLA RPC 网络隔离：部署到受控本机或私网，不能把其端口公开为未经授权的车辆入口。

CARLA 0.9.16 需要单独引擎实现、单位和契约测试，不能继承本 UE5 方案的 supported 状态。没有扩展能力握手的普通 CARLA 1.0 也继续拒绝新增功能；不能通过 hasattr 或写后缓存回读升级能力矩阵。

## 8. 液压压力：必须先建模型

已核对的车辆遥测/控制没有液压管路、主缸、轮缸压力状态。把归一化 brake 乘满量程只能得到工程模型量；即使把计算搬进 C++ 也不会自动成为物理液压量。

若业务确需液压过程，单独建立版本化模型，明确输入、参数、状态和校准：

1. 输入为踏板或目标制动力，模型包含延迟、主缸/助力、管路顺应性、阀和轮缸、泄漏/饱和、温度及 ABS 控制边界，按需求取最小可辨识范围。
2. 状态至少区分主缸/各轮缸压力 Pa、液体/执行器状态；输出通过经校准的压力→夹紧力→制动力矩路径进入同一物理步。仅轮缸面积还不足以确认摩擦片接触数、有效半径与温度摩擦模型，公式和参数来源须给出。
3. 不与 stock brake 同时叠加。必须在实际可用的执行路径中选一个制动权威，核对扭矩组合、驻车制动、ABS 和紧急停止优先级；既有安全停止可绕过模型的行为须保留并出事件。
4. 新状态仅命名 `simulatedHydraulicPressurePa` 等，附 modelVersion、calibrationId、calibrationVerified；仍不是实车传感器测量。真实硬件压力另建输入合同/时钟与质量标识，不共用 `source=solver`。
5. 对每次子步保存模型状态，支持确定性回放；参数变化需新版本，重置/中止/恢复规则明确。模型不可识别、刚性导致积分不稳定或标定资料缺失时保持未支持，不用任意工程默认值制造通过。

该阶段涉及模型与制动执行路径的另行设计。本轮仅保留现有 `modelPressureKPa` 原语义，不修改其单位、校准状态或安全控制行为。

## 9. 实施与构建顺序（未执行）

1. 固定 CARLA 提交、匹配 Unreal/Chaos 提交、内容包、编译器和 Python ABI；读取实际构建树技能/规则。当前工作区是稀疏检出且没有 Build，先在独立受控源码树补齐所需目录和 LFS 内容，不改当前运行安装目录，不自动覆盖现有分发包。
2. 在匹配 Unreal 源码中确认四项参数的真实应用路径、轮胎力/法向力定义、接触查询材料和物理回调。形成带文件/行号的补充证据后才冻结接口；发现单位或物理能力与本方案假设冲突则暂停该能力。
3. 先实现能力协商与配置事务，验证四项每 Actor 覆写；再实现接触/受力采集和跨线程快照；再实现真实子步批次/归档；液压模型最后单独实施。每阶段具有关闭开关，未通过不升级平台能力矩阵。
4. 修改位置预计涉及上述 Vehicle/Actor/Server 文件，以及已核对的 `LibCarla/source/carla/rpc/{WheelPhysicsControl,WheelTelemetryData,VehicleTelemetryData}.h`、`LibCarla/source/carla/client/Vehicle.cpp`、`PythonAPI/carla/src/{Actor,Control}.cpp`。新类型和流注册位置待正式合同选型；不宣称已有新方法。需要原生 recorder 支持时另审 `Carla/Recorder/CarlaRecorderPhysicsControl.cpp`，不能默认帧级 recorder 已保存新子步。
5. Windows 使用 VS 2022 x64 Native Tools、匹配 UE5.8 构建和本地磁盘，按 `Docs/build_windows_ue5.md:48` 操作。CMake 本提交要求至少 3.27.2（技能的 Linux 环境要求更高），以实际工具链检查为准。以下是未来独立树中的模板命令，**本轮均未执行**；引擎路径和 Python 环境必须先明确，不能把占位符直接运行：

```powershell
cmake --preset Release -DCARLA_UNREAL_ENGINE_PATH=<匹配的引擎绝对路径>
cmake --build Build/Release
cmake --build Build/Release --target carla-python-api-install
cmake --build Build/Release --target carla-unreal
cmake --build Build/Release --target carla-unreal-editor
cmake --build Build/Release --target package-development
```

`carla-python-api-install` 会安装到所选 Python 环境，应先激活专用测试环境。package-development 为便于检查日志的测试制品。正式发布前再生成 Shipping；编辑器、服务器、LibCarla 和 Python wheel 必须来自同一版本。`CarlaSetup.bat` 可能安装依赖、下载并构建引擎，不作为本轮或不明环境下可直接执行的命令。构建后检查实际二进制、插件、wheel 摘要和能力清单，不能只看退出码。

## 10. 验收、故障与回滚门禁

| 范围 | 必须执行的验收 | 失败处理 |
| --- | --- | --- |
| 参数配置 | 四项逐一做请求→原生求解器版本确认→物理响应验证→恢复；未选字段不变；同蓝图第二辆车不受影响；非法值/轮数/代次零写入；重建后不丢覆写 | 无原生确认时标 unknown/failed，停止 Run；恢复未确认不得标 restored |
| 单位与受力 | 静态负载/挠度、已知转向和制动、倾斜路面、单轮离地、两种物理材料；与求解器同一步数据对照；轮载不能用 kg 或 m*g/4 冒充动态测量 | 数值方向/单位/来源不符则关闭对应字段能力，保留原始证据 |
| 子步时钟 | 不同 fixedDelta、substep 开关和上限；真实回调数与序号吻合；时间单调、sum(deltaS) 与覆盖物理区间一致；命令生效步可定位 | 不得插值补帧，缺口/重复/过期样本导致完整性验收失败 |
| 并发与资源 | 多车生产、并发重复请求/版本冲突、buffer 溢出、慢消费者、Actor 销毁/休眠/重生、地图重载、断连和取消；长期运行内存/队列有界 | generation 失效、可观测缺口、停止采集、明确清理，禁止悬空指针和跨代数据 |
| 液压模型 | 可识别的校准集、保留验证集、零输入/饱和/释放/故障与安全制动，能量/压力边界、时间步收敛、同输入重放 | 缺校准或数值不稳定保持 calibrationVerified=false，不进入生产能力 |
| 兼容与安全 | 普通 1.0、扩展 1.0、0.9.16 与旧 SDK 组合；旧数据回放不改义；错误/畸形/过大请求；所有权丢失/越权资源拒绝 | 新能力失败关闭且不降级成假支持；旧客户端继续旧合同 |
| 制品 | LibCarla 单测、Python 单测、匹配构建 smoke、编辑器打开、Development 和 Shipping 启动、平台/网关端到端 | 任一步未执行如实记未验证；不发布/不覆盖既有安装 |

性能验收先在固定机器、车辆数、子步设置和采样字段下测量 CPU、内存、帧耗时、样本延迟与丢失率，再由业务确认门限。本方案不给未经测量的容量指标。

发布采用并行测试安装和精确 server/SDK 配对、能力默认关闭。出现崩溃、跨车污染、未确认恢复、单位错误、序号缺口或旧合同不兼容时停止发布；保存失败 Run 和块摘要，关闭新增能力并切回已验证的 server+SDK+内容包组合。回滚必须保留新格式历史归档并禁止旧读取器误解释，不重写既有档案，不靠重置数据库或放宽断言处理。是否允许销毁重建 Actor 作为故障补偿需另行授权，不能冒充物理状态恢复。

## 11. 本轮验证记录

实际执行了源码/文档只读检索、`git rev-parse HEAD`、`git status --short`、`git sparse-checkout list`、`git ls-tree`、`git show` 和 `git grep`；没有执行本文件中的构建、引擎修改、仿真或物理验收。源码核对只证明当前边界与方案入口，不证明任何拟新增能力已完成。
