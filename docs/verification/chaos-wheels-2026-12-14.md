# 车辆动力学专项 2 · Chaos 逐轮子步采集

2026-12-14 · 总规格 §74.3 · [现场观测和源码指纹](chaos-wheels-2026-12-14.json) · [上一轮分段定位](road-adhesion-town10-2026-12-14.md) · [项目验收基线 §4](hil-production-baseline-v1.md)

**结论**　独立记录器、跨语言文件校验和 CARLA 侧源码插入位置已验证。UE 侧为待编译候选实现。真实引擎子步记录 0 条，实际路面附着验收证据仍为 0/6。未写现场引擎，未调整轮胎、材质、天气、时钟、场景或控制。原生 RPC、Run 和回放协议不变。

## 所需源码与本机检查

| 组件 | 要求和结果 |
| --- | --- |
| CARLA | [固定提交 3ea1661](https://github.com/carla-simulator/carla/tree/3ea166118d2c3c094b13b15c5b7a66a9a279998d)。本机 `D:\CARLA\source-3ea1661` 已稀疏检出车辆、Actor、Game、Server 和文档等，用于核对采集位置。该目录仅为源码子集，完整编译前还需补齐其余源文件和匹配的地图资源。 |
| Unreal Engine | 需要有权访问的 [CarlaUnreal/UnrealEngine，ue58-dev-carla 分支](https://github.com/CarlaUnreal/UnrealEngine/tree/ue58-dev-carla) Git 检出根目录，内含 `Engine/Build/Build.version` 和 `Engine/Plugins/Experimental/ChaosVehiclesPlugin/Source/ChaosVehicles`。本机未找到，当前 Git 身份执行 ls-remote 返回 Repository not found。通常需要[关联 Epic 与 GitHub 并接受组织邀请](https://www.unrealengine.com/en-US/ue-on-github)。无需向项目上传账号、令牌、受许可的 UE 源文件或生成的覆盖目录。 |
| 版本核对 | 发行包 VERSION 的 UE 提交号为空。读取 EXE 的 CodeView 记录和 PDB 摘要，GUID 同为 `15A94D46-E74C-B613-556B-B8BD7188D4F2`，Age 同为 1。使用 llvm-pdbutil 的模块 596 和 598 文件表提取 8 项 Chaos SHA-256。全部与生成器锁定值相同。尚无实际 UE 树可比对，这些指纹不能恢复整棵引擎的提交号。分支头可能已变化。 |
| 构建环境 | 按[固定版本的 Windows 构建要求](https://github.com/carla-simulator/carla/blob/3ea166118d2c3c094b13b15c5b7a66a9a279998d/Docs/build_windows_ue5.md#L20-L25)准备 VS 2022、MSVC 14.38 或 14.44.35211 及以上、Windows SDK、Ninja、CMake、Git LFS 和开发者模式。现场有 CMake 4.4.0、LFS 和 LLVM 22.1.8，未找到所需 MSVC、Windows SDK 和独立 Ninja。D 盘核查时约余 249 GiB，仅 UE 的官方估算即约 225 GB，另需 CARLA、内容和打包空间。未自动安装或更改系统设置。 |

随包 `download-carla` 预检的 Git Bash Python 和 GitHub API 检查失败。改用项目 Python 3.12 与直接按提交号检出。初次网络中断后已通过缩小检出范围重试成功。随包 `build-carla-ue58` 指引针对 Linux，其引擎与资源预检仍阻塞。Windows 构建采用上述 Windows 版本要求。

## 代码路径和信号含义

1. [准备脚本](../../backend/scripts/prepare_chaos_wheels.py)检查 CARLA 提交和车辆文件，校验 UE 5.8 及 8 个文件原文的 SHA-256，允许 LF 与 CRLF 等价。仅对已知函数签名和调用点生成本机覆盖文件。遇到不匹配、重复注入、缺失调用点或已有输出时停止。未改写输入树。
2. [游戏线程接入](../../backend/engine/chaos/AwHilCarlaCapture.inl)在主服务器的车辆 Tick 绑定 Episode ID、Actor ID 和运动组件，车辆销毁或身份变化时作废未完成采集。启动参数默认为关闭。每个隔离进程只接受一次、一个明确指定的四轮 Actor。若该车从未出现、休眠或步数不足，不会产出完整文件，外部试验必须按计划截止时间判为缺失。
3. [物理线程接入](../../backend/engine/chaos/AwHilWheelBridge.h)在 [FChaosVehicleAsyncInput::Simulate](https://dev.epicgames.com/documentation/en-us/unreal-engine/API/Plugins/ChaosVehicles/FChaosVehicleAsyncInput?application_version=5.8) 作用域内关联组件，记录传入的 TotalSeconds 与 DeltaSeconds。在轮胎 Simulate 返回后立即读取 [FSimpleWheelSim](https://dev.epicgames.com/documentation/en-us/unreal-engine/API/Runtime/ChaosVehiclesCore/FSimpleWheelSim?application_version=5.8) 和同轮 TraceResult。实际 UE 源码到位后须核实该调用与求解器物理子步一一对应，时间为步起点且无重复模拟。绝对时间是 float，长时间分辨率不足即拒收。
4. [固定容量记录器](../../backend/engine/chaos/AwHilWheelCore.h)在物理线程只复制数据，逐步检查四个不同轮号、同一 dt、时钟顺序和有效数值。不等待文件或网络。2–4096 步后封存，禁止覆盖。游戏线程解析已封存材料弱引用，后台[编码](../../backend/engine/chaos/AwHilWheelJson.h)后以 `.pending` 暂存并尝试发布。结果只接受完整 JSON，临时文件、进程退出前未发布、访问冲突或写入失败均不能作为成功。此短批工具不提供长稳连续归档或断电恢复保证。

| 输出 | 采集位置与边界 |
| --- | --- |
| `contact`、`materialPath`、`pointCm` | InContact、阻挡命中的物理材料路径和 ImpactPoint。离地或初始穿透不借用上一步接触点。弱引用失效时材料为空。坐标为 UE 世界厘米，未进行大地图原点变换。 |
| `fxRaw`、`loadRaw` | GetForceFromFriction().X 和 GetWheelLoadForce()。分别为轮胎摩擦解算的局部 X 分量和轮载输入。待检查轮胎坐标、方向、单位、轮载修正及最终施力，禁止直接认定为真实 Fx、Fz 或按其比值发布实测 μ。 |
| `surfaceFriction` | GetSurfaceFriction() 读取的表面摩擦输入。未设置材料、未把轮胎倍率当作道路附着系数。 |
| `omegaRadS`、`radiusCm`、`groundSpeedCmS`、`slipRatio` | 取角速度、有效半径和 GetRoadSpeed()，候选约定为同一轮轴向有符号 cm/s。接地且速度绝对值 ≥100 cm/s 时计算 (ωR−v)/abs(v)，其余为 null。该低速保护只用于诊断，方向、地速单位及轮速取样阶段待与匹配源码及独立轮速计交叉核验。 |
| `sequence`、`startS`、`dtS` | 从 0 开始的采集序号及物理回调秒值。校验顺序、相邻区间及累积浮点舍入误差。序号不等于 CARLA 世界帧号，不能证明硬件时钟同步。 |

## 在隔离构建机复核

仅使用有许可的完整本机源树。下列 PowerShell 命令从平台仓库根目录执行。准备命令不带 `--out` 仅作检查。缺 UE 时退出 2，来源或输入错误退出 1。退出 0 仅指源码检查或覆盖文件准备成功。

```powershell
$py = '.venv312\Scripts\python.exe'
& $py backend/scripts/prepare_chaos_wheels.py --carla $env:CARLA_UE58_ROOT --unreal $env:CARLA_UNREAL_ENGINE_PATH --out D:\HIL\wheel-overlay
```

核对生成的 manifest.json 和各项摘要，将输出内 carla、unreal 两个子树按相对路径分别覆盖到**隔离的构建副本**。确认源码插入点、数据单位和时钟后，在该构建副本上重新编译匹配的引擎模块及 CARLA 服务器，核对实际加载二进制。覆盖目录会包含厂商源文件，禁止提交到此仓库。生产运行实例保持原样。

在隔离服务器启动参数中显式提供 `-AwHilWheelCapture=<32位小写十六进制编号> -AwHilWheelActor=<预登记Actor编号> -AwHilWheelSteps=<2至4096>`。获取同一世界和实际车辆身份，单独记录采集编号、地图、工况、版本和目标步数。完成后在 UE 的 `Saved/AwHilWheels/<采集编号>.json` 查找文件。校验命令中的期望值来自独立试验记录，不能从待验文件反填。

```powershell
& $py backend/scripts/verify_wheel_substeps.py $exportPath --capture-id $captureId --world-id $worldId --actor-id $actorId --steps $steps
```

[校验器](../../backend/scripts/verify_wheel_substeps.py)退出 0 仅指数据完整。退出 1 表示无效或身份冲突，退出 2 表示存在缺测、低速、非正轮载或离地。全部保留 `physicsVerified=false` 与 `forceUnitsVerified=false`。格式上限 32 MiB，重复键、NaN、漏步、时钟回退或分辨率不足、轮号混淆及滑移复算矛盾都不可通过。

## 本轮实测与未完成项

- 真实现场只读。Model 3、Actor 27，在世界帧 5200335 前后查询原生 `get_telemetry_data()`。四轮均只有 lat_slip、long_slip 和 omega。该版本 long_slip 取 [SlipMagnitude](https://github.com/carla-simulator/carla/blob/3ea166118d2c3c094b13b15c5b7a66a9a279998d/Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Vehicle/CarlaWheeledVehicle.cpp#L1154-L1202)，不能替代上述有符号滑移率。四个现场服务监听 PID 前后一致。
- `prepare_chaos_wheels.py --carla D:\CARLA\source-3ea1661` 实际返回 2。真实 CARLA 车辆文件锚点检查成功。未取得匹配的 UE 源码，尚未生成真实 UE 覆盖目录或编译引擎。生成器的匹配与拒绝路径以测试片段覆盖。
- `python backend/engine/chaos/tests/run_tests.py` 使用 LLVM-MinGW 22.1.8、C++17、-Wall -Wextra -Werror，独立编译运行记录器和使用替身类型的线程作用域。4096 步共 16384 条合成轮次可完整复核，缺测与错误车辆分别退出 2 和 1。网关全量 unittest 658 项通过。无前端和管理端代码改动。
- 仍需真实源码编译、子步与求解器时钟对照、物理量与独立测力对照、实测性能和材料切换恢复试验。逐轮接触材料经验证后方可用于分段物理施加。P0 既有结论和 P1-1 阻塞继续保留。
