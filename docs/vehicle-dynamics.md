# 车辆动力学试验与复算

本工具执行[总规格 §74.4](../PRODUCT_SPEC.md)的六项软件检查。使用[工程验收基线第 4 节](verification/hil-production-baseline-v1.md)的判据。[本轮结果](verification/vehicle-dynamics-2026-12-14.md)分别列出软件、历史仿真、原生试验和实车精度。工作站、现有网关、控制 Run 和驾驶中车辆不接入此工具。

## 先看已有曲线

[Model 3 空挡滑行对照](verification/public-dynamics-2026-12-15/coast.html)可切换原生、补偿、TUM 道路和测功机曲线。运行与限制见[独立试验说明](verification/public-dynamics-2026-12-15/README.md)。仅在独占隔离试验中按实测阻力加载。原 `coast` 工况保持自动挡松踏板，不能与确认空挡的记录混合计分。

[Model 3](verification/vehicle-dynamics-retest-2026-12-14/model3.html) 和 [Patrol](verification/vehicle-dynamics-retest-2026-12-14/patrol.html) 各有 120 次原生诊断。浏览器里的“独立留出”是计划分组，未附实车原件时不能用它证明独立性。[复验记录](verification/vehicle-dynamics-retest-2026-12-14.md)提供原始包、命令、修复前后对比和缺测项。

直接用浏览器打开[历史制动报告](verification/vehicle-dynamics-2026-12-14/history/report.html)，从下拉框选择车型和轮胎倍率，点击曲线读数。也可重新从固定的[旧档案](verification/native-wheel-grip-2026-12-11.json)生成一份。输出目录须为新目录。所有命令在仓库根目录使用已安装项目依赖的 Python 3.12。

```powershell
$py = '.venv312\Scripts\python.exe'
$tool = 'backend/scripts/vehicle_dynamics.py'
$root = Join-Path $env:TEMP ('hil-dynamics-' + [guid]::NewGuid().ToString('N'))
$history = & $py $tool history --out "$root\history" | ConvertFrom-Json
& $py $tool verify --dir "$root\history" --manifest-sha256 $history.manifestSha256
```

`history` 只读 2026-12-11 的四条低速记录，核对统一为 LF 的档案摘要。原始字节摘要另存。旧触发点为车道方向速度，后续为三维速率。旧停车时刻取连续三帧 ≤0.15 m/s 的第一帧，距离沿原车道方向投影。旧数据不能计入新工况，不从速度差分补造实测加速度。

## 冻结一批工况

```powershell
$profile = 'docs/verification/vehicle-physics-model3-2026-12-14.json'
$options = @('--profile', $profile)
$plan = & $py $tool plan @options --out "$root\plan" | ConvertFrom-Json
$plan
(Get-FileHash -LiteralPath "$root\plan\plan.json" -Algorithm SHA256).Hash.ToLowerInvariant()
```

将 `frozenSha256` 与试验顺序、主机、构建版本、参考原件清单、签名和排除规则在开启留出集前独立封存。运行时重复相同的 `@options`。计划文件包含车型、载荷标识、目标路面、完整原生配置、覆盖项、执行器参数、所有顺序和试验场及代码摘要。摘要变化会拒绝运行。软件不能独立证明冻结时间，留出集用于调参后必须另采。

[配置示例](vehicle-dynamics.example.json)可用 `$options = @('--profile', $profile, '--config', 'docs/vehicle-dynamics.example.json')` 另建计划。示例质量为[原生配置](verification/vehicle-physics-2026-12-14.md)的 1850 kg 加 75 kg，重心设置及四轮值取原生档案的公开精度。它只用于检查参数写入。未获得实车整备质量、轴荷或载荷引起的重心变化。不得把示例称为实车标定。

| JSON 项 | 含义及限制 |
| --- | --- |
| `blueprintId` | 默认 `vehicle.tesla.model3`，另支持 `vehicle.nissan.patrol`。如附带 `--profile`，只接受同蓝图、通过[资源摘要校验](vehicle-physics.md)的 CARLA 1.0 原生导出档案。未提供时保留新车配置作为基准。 |
| `loadCase`、`surface` | 默认 `native-baseline`、`dry`。载荷名只绑定数据，不自动设置质量。湿路用 `wet`。隔离世界设置并回读天气湿度 0 或 100，保持无降水、无积水。仍需逐轮材料、作用力和附着仪器数据。 |
| `overrides` | 在原生档案之后应用。可选 `massKg`、`centerOfMassSettingM` 的 x/y/z 和 `wheels`。按 FL/FR/RL/RR 唯一定位。支持 `radiusM`、`frictionMultiplier`、`maxBrakeTorqueNm`、`maxHandbrakeTorqueNm`、`maxSteerAngleDeg` 及转向、行车制动、驻车、ABS、牵引力控制开关，字段见[参数事务](../backend/scripts/dynamics_physics.py)。轮宽不可写，轮心距只估算。重心为引擎配置量。 |
| `actuators` | 制动和转向独立给出延迟、上升和释放时间常数、每秒最大变化率和归一化限幅。示例列出全部默认值。`maxPressureKPa` 仅用于计算模型压力。未做实车拟合。 |
| `maneuvers`、`speedsKph`、`repeats` | 默认全量。可缩小到指定动作、整数速度和 1 至 5 次，用于诊断。前 2 次标定，后 3 次独立留出。重复编号不证明采集独立。 |

每个车型、载荷、目标路面各建一批。纵向为 3 个速度 × 4 种动作，横向为 3 种动作 × 两个方向 × 2 个目标。合计每批 24 组、120 次。完整两车型、两载荷、干湿组合为 8 批、960 次。逐组、逐次判定，禁止用平均值抵消失败。附着扫点、AEB 威胁工况和实物 ECU 另验。

## 隔离原生运行

仅 `run` 需要 Windows CARLA 1.0 Shipping 和完全匹配的 Python SDK。不要让旧版 wheel 优先加载。以下示例使用单独的临时 SDK 目录，不修改系统安装。

```powershell
$carlaRoot = 'D:\CARLA\Carla-1.0-Win64-Shipping'
$wheel = Join-Path $carlaRoot 'PythonAPI\carla\dist\carla-1.0-cp312-cp312-win_amd64.whl'
& $py -m pip install --no-index --no-deps --target "$root\sdk" $wheel
$env:PYTHONPATH = "$root\sdk;$env:PYTHONPATH"
& $py -c "import carla,importlib.metadata as m; print(carla.__file__,m.version('carla'))"
$result = & $py $tool run @options --out "$root\run" --carla-root $carlaRoot --port 27920 --frozen-sha256 $plan.frozenSha256 | ConvertFrom-Json
$trialExit = $LASTEXITCODE
$result
& $py $tool verify --dir "$root\run" --manifest-sha256 $result.manifestSha256
```

要回放实测输入，在 `run` 增加 `--references <实测清单.json>`，沿用相同冻结摘要。未配对的工况只做诊断。只允许空闲的连续三个端口，起始端口范围 24000–47996。程序只启动自己的 NullRHI 进程，检查进程归属、独立世界、同步步长和资源余量。启动须预留 8 GiB 可用物理内存及 10 GiB 可用提交额度，运行时保留 2 GiB 物理内存保护。没有对现有仿真实例的写入模式。

试验场为 1200 m × 200 m 的平坦 OpenDRIVE 道路。每次创建独立车辆，先停车，再读取原值。按需写入后最多推进 4 步，必须连续 2 次符合目标，试验结束检查漂移。写入超时也尝试回滚并复核。若失去车辆、进程或同步世界的所有权，禁止向其他对象补发。停车、清理、端口归属或物理回滚异常均停止。每次试验范围最多 60 仿真秒，预加速最多 30 仿真秒，初速偏差 ≤0.5 km/h。无速度注入。

| 动作 | 无实测输入时的诊断激励和结束条件 |
| --- | --- |
| `acceleration` | 静止起步，油门 0.7，到达 20、40、60 km/h 对应目标。恒定油门无法证明匀加速，验收须用实测输入。 |
| `coast` | 由指定初速松踏板，降至目标初速的 80%。 |
| `brake`、`emergency` | 请求分别为 0.35 和 1。速度持续 0.5 s 低于 0.1 m/s，停车距离取该段首点距触发点的累计轨迹长度。 |
| `step`、`slalom`、`steady` | 40 km/h，左、右各取 0.1 g 和 0.2 g。阶跃保持 2 s，蛇形为 6 s 内三周期正弦，稳态为 1.5 s 渐入并保持到第 6 s。回正后均记录 2 s。用估算轴距和最大转角计算初始幅值。同向峰值偏出目标 ±0.01 g 或蛇形无换向时标记覆盖不足。该范围仅筛查激励，不修改误差限值。 |

制动和转向按延迟后的零阶保持请求驱动一阶模型，按速率限制和时间常数分段求解，反向先卸载再建立。每次工况状态清零。实测请求在每步取当前或过去最近样本，制动与转向按原始时间积算步内变化。油门在制动生效时抑制。CARLA 每 50 ms 下发一次，F 帧请求和 F+1 帧控制回读分列。不能据此声称还原了步内硬件波形或证明实时期限。

### 诊断转向修正

原生试验中，单用轴距和转角计算的请求幅值偏小。按车型和动作分别拟合，每项取原批次左、右和两个强度的前两次，共 8 个同向峰值。令 `p` 为同向峰值（g），`t` 为目标（g），拟合 `k = Σ(p × t) / Σ(p²)`。在归一化限幅和执行器模型之前将估算幅值乘以 `k`。不在线自调，不更改横向加速度、轮角或误差判据。

[系数表](../backend/scripts/diagnostic_steering.json)记录原清单、计划、试验场、物理配置摘要及批次号。[拟合和选择](../backend/scripts/dynamics_steering.py)只读取原计划和横向标定记录，不打开汇总或留出文件。仅 `native-baseline`、`dry`、默认执行器、50 ms 步长、相同试验场且无覆盖值时选择，若显式传入档案还须匹配登记摘要。新计划写入 `diagnosticSteering`，不适用时为空。每次原生行程写入 `diagnosticSteeringGain`。纵向和实测回放恒为 1。选中的诊断系数与原生静态回读不匹配时中止该次试验并清理。重新生成新计划后按新摘要运行，旧版证据仍可用 `verify` 校验。

## 配对资料

UTF-8 JSON 文件名相对清单同目录，禁止路径跳转。摘要为原文件逐字节 SHA-256 小写十六进制。所有相对时间为秒，起点是登记的原始触发时刻 0。坐标须先按校准证书转换至 CARLA 约定的车辆前向和右向，转向右正，横摆按 Z 轴。严禁事后平移时间或拿控制量填充缺测。

- 实测清单 `aw-hil.dynamics-reference/1` 包含 `schemaVersion, blueprintId, loadCase, surface, frozenSha256, records`。每条记录为 `caseId, file, sha256`。`caseId` 取计划内的 `id`。清单 ≤1 MiB，单个原件 ≤32 MiB，总计 ≤256 MiB。
- 实测原件 `aw-hil.dynamics-measurement/1` 包含 `schemaVersion, blueprintId, loadCase, surface, caseId, repeat, split, captureId, date, roadSegmentId, triggerUtc, uncertainty, samples, commands`。`split` 取 `calibration` 或 `holdout`。日历日期须与 UTC 触发时间同日。批内检查重复采集 ID、重复轨迹及跨组日期和路段复用。跨批次独立性、设备序列号、原始签名和校准证书另行审查。
- `samples` 逐点包含 `tS, speedMps, accelMps2, distanceM, yawRateDegS, sideslipDeg, roadWheelDeg, brakePressureKPa, lateralAccelMps2`。单位见字段后缀。缺测填 `null`。距离从触发点起累计。压力为独立压力通道，侧偏为质心处角度。附加仪器列保留在原件。`commands` 每点含 `tS, throttle, brake, steer`，同长同戳，踏板 0–1，转向 −1 至 1。必须 ≥100 Hz 且覆盖测试结束，回正窗口转向请求为零。
- `uncertainty` 按下表误差键填写同单位约 95% 覆盖扩展不确定度，百分比项用百分点。缺少不确定度、超过限值三分之一均不得通过。以未舍入误差加不确定度与上限比较，原始误差已超限时保留失败。

| 误差键 | 工程上限 |
| --- | --- |
| `speedRmseMps`、`accelRmseMps2` | 0.5 m/s、0.5 m/s² |
| `coastTimeErrorPct`、`stoppingDistanceErrorM` | 10%、max(0.5 m，参考距离的 10%) |
| `pressure10ErrorMs`、`pressure90ErrorMs` | 各 50 ms，各次末 0.5 s 时间加权平均压力为稳态值 |
| `roadWheelRmseDeg`、`yawRateRmseDegS`、`sideslipRmseDeg` | 0.5°、1°/s、0.5° |
| `yawGainErrorPct` | 5%，稳定转向最后 1 s 非零路轮角样本的平均横摆角速度与平均轮角之比 |

### 离线复算外部仿真

`compare` 不启动 CARLA。指定与试验相同的 `@options`，配对原件和外部仿真必须分别取证。示例中的路径和摘要由试验记录确定。

```powershell
& $py $tool compare @options --frozen-sha256 $plan.frozenSha256 --references $measurementManifest --capture $simulationFile --capture-sha256 $registeredDigest --out "$root\compare"
```

外部文件 `aw-hil.dynamics-capture/1` ≤64 MiB。顶层字段为 `schemaVersion, source, batchId, frozenSha256, blueprintId, loadCase, surface, worldId, records`。来源固定为 `external-simulation`，批次 ID 用 32 位小写十六进制，世界 ID 用无符号 64 位十进制字符串。每条含 `caseId, referenceSha256, actorId, triggerFrame, samples`，原件摘要须对应实测记录。使用同一世界、不同车辆、计划有序子集，帧区间不得重叠。

仿真点含上述九个信号及 `frame, simulationS`，仅实测制动压力、质心侧偏角和路轮转角允许缺测。除末点外另有 `requestedThrottle, requestedBrake, requestedSteer, commandConfirmedFrame`，须符合原指令和下一帧确认。严格 20 Hz，核查首帧、逐帧、累计时差、初速和首次事件完成。拒绝轨迹重复、将参考直接复制为仿真、未知字段和插补命令。最小测试文件的构造方法见[合成夹具](../backend/test_dynamics_capture.py)，夹具不作交付测量。

## 审核结果

每个工况单独归档 JSON。批次生成 `report.json`、`report.html`、`traces.csv`、`manifest.json`，保留未执行清单。`run` 和 `compare` 另存 `plan.json` 与 `test-pad.xodr`。没有最终清单或摘要不符的目录不得使用。单独封存控制台返回的 `manifestSha256`。写入中断后保留原目录，新建目录复验。

- 曲线以实测时间网格对仿真分段线性插值，不外推。报告显示 RMSE、绝对误差均值、P95、P99、最大值和对应时刻。逐点超过 RMSE 限值只作排查，时间及相邻仿真帧在 JSON 中。原始数据按帧导出，图表遇缺测断线。
- `numericStatus` 表示数值比对，`status` 包含试验异常和资料完整性。`groups` 保留每组标定、留出结果及留出误差离散度。未签署独立物理和计量证据前，整批 `productionAccepted` 始终为 `false`。`modelPressureKPa`、`originSlipDeg` 不进入实测压力和质心侧偏项。
- 退出码 0 用于计划生成或完整性核验成功，2 表示检查已归档但生产判定阻塞，1 表示超限、运行或资料错误。命令行用法错误按 argparse 返回 2 且无报告。完整性通过只证明归档与外部登记的摘要一致。

## 统一动力学绑定（2026-12-17）

所有正式入口共用一种绑定形状，写在 `executionConfig.dynamicsBinding`：

```json
{"schemaVersion": "aw-hil.dynamics-binding/1",
 "mode": "single | per-vehicle | uniform",
 "vehicles": [{"vehicleKey": "ego | V1 | V2 | V3 | V4",
               "resourceId": "<车辆资源 id>", "resourceVersion": 1,
               "resourceType": "vehicle"}]}
```

- `single`：单车 AI、工作站任务、制动、交通、传感器故障、计划生成任务、直创原生 Run，只绑 `ego` 一辆。旧 `resourceVersions=[{"type":"vehicle","id":...,"version":...}]` 归一化为同一绑定；`resourceIds` 未版本化引用不能满足正式绑定。
- `per-vehicle`：云控四车按顺序逐车绑定 V1–V4，可用不同档案/版本；`uniform` 一份档案展开到四车，冻结时保存展开后的逐车形式。
- 正式入口（声明 `mode` 或含 `brakeTest`/`trafficPlan`/`faults`/`cloudControl`/`bsm`）未绑定时创建即拦截，中文报错。无模式无标记的草稿可暂不绑定（`dynamicsBindingStatus: legacy-unbound`）；历史已存正式任务可读但标记 `formal-unbound-blocked`，提交/预检/初始化/新建四车 Run 均拦截，须重新创建带绑定任务。历史 Run 归档仍可核验读取，报告标 `legacy-unbound`，不伪造应用证据。
- 计划生成：`POST /api/v1/test-plans/{plan_id}/generate-tasks`，请求模板 `executionConfig` 被每个 case 继承，case 自己的 `executionConfig`/`dynamicsBinding`/`resourceVersions` 优先；`dynamicsBinding` 与 `resourceVersions` 中的车辆项是同一声明的两种写法，高优先级层声明任一种即替换低优先级层的车辆绑定（非车辆资源引用保留），不误报冲突。正式生成任务缺绑定时整批拦截、不创建任何任务，后续失败回滚已创建任务。计划生成暂不支持四车云控任务。
- 编辑任务：`PUT /api/v1/test-tasks/{task_id}` 与创建同形全量替换，仅草稿且未运行（无 Run）可编辑，正式任务仍须绑定（历史正式未绑定草稿可借此补绑定并重新冻结）；`expectedUpdatedAt` 乐观并发守卫，版本冲突 409；已提交/运行/已产生 Run 与四车云控任务拒绝编辑（409，中文说明），须另建任务。
- 直创 Run（`POST /api/v1/engine/run`）带 `mode`/`dynamicsBinding`/`resourceVersions`；已采集原生场景的直创属正式入口必须绑定。`start` 时若再声明绑定必须与冻结绑定一致，禁止临时换档案。
- 冻结快照自包含档案完整配置与摘要；资源历史淘汰不影响已冻结 Run。档案保存升版：配置变化版本 +1、旧版进历史、`expectedVersion` 冲突返回 409、蓝图不可通过升版偷换。
- 四车初始化在车辆沉降后、交通参与者准备前逐车应用并两帧回读，失败回滚已应用车辆；停止时先清理交通、制动，再逐车恢复回读后销毁。回执在 preparation/cleanup 的 `dynamicsReceipts`（每项带 `vehicleKey`）。单车交通任务先准备交通参与者再应用动力学（准备帧期间 NPC 保持制动），停止先清理交通再恢复。
- 任务视图字段：`dynamicsBinding`（归一化后）、`dynamicsBindingStatus`（`bound`/`formal-unbound-blocked`/`legacy-unbound`）、必要时 `dynamicsBindingError`。

## 版本能力矩阵与 targetCarlaVersion

档案 `nativePhysics` 可选 `targetCarlaVersion: "1.0" | "0.9.16"`；旧档案无此字段兼容保存，初始化由网关按运行版本裁决。矩阵单一事实源在平台 `dynamics_contract.CAPABILITY_MATRIX`，`GET /api/v1/dynamics/capability-matrix` 输出每参数中文名、单位及两版状态（`supported`/`unsupported`/`needs-verification`）与证据说明；网关侧镜像由平台测试断言一致。

- CARLA 1.0：契约内参数均 `supported`，仍以网关对运行中引擎对象的逐字段预检为准，字段缺失写入前失败、不伪造。
- CARLA 0.9.16 有代码证据支持的仅 `massKg`、`useAutomaticGears`、`gearChangeTimeS`、`wheels.frictionMultiplier`、`wheels.radiusM`、`wheels.maxHandbrakeTorqueNm`；`wheels.absEnabled` 明确不支持；其余标 `needs-verification`（需真机核验）。
- 保存声明目标版本时，不支持/需核验参数保守拦截并中文列出。网关初始化二次校验：档案目标版本与运行服务端版本族不一致、或运行版本下参数被矩阵拦截、或声明目标但无法确认运行版本，均在写入前拒绝。回执新增 `targetCarlaVersion`、`carlaServerVersion`。

## 多参数报告

`dynamicsReport`（`aw-hil.dynamics-report/1`）出现在测评记录、数据中心 JSON/PDF 导出、制动报告、四车报告，并可经 `GET /api/v1/dynamics/report/{run_id}` 读取。每车含档案 id/版本/摘要/蓝图/来源/目标版本，`parameters[]` 逐参数（车轮逐位置展开如 `wheels.FL.frictionMultiplier`）给出 `key`、`labelZh`、`unit`、`baseline`（应用前回读）、`target`（冻结档案目标）、`readback`（应用后回读）、`restored`（恢复后回读）及 `applied`/`readbackMatched`/`restoredMatched`。状态：`applied-and-restored`、`legacy-mass-only`（旧质量回执兼容）、`bound-not-applied`、`incomplete`、`legacy-unbound`。旧 `dynamicsReceipts` 字段保留。PDF 字体仅 ASCII，参数用英文 key，中文名在 JSON/API。回读一致只证明引擎配置被写入并读回，不证明实车标定精度；`productionAccepted` 仍为 `false`，真实 CARLA 写入/回读与 0.9.16 字段核验待 GPU 工作站完成。
