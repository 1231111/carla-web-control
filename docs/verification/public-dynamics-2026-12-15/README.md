# Model 3 空挡滑行与公开试验对照

2026-12-15 · P1-1 · [总规格 §74.4](../../../PRODUCT_SPEC.md) · [工程基线 §4](../hil-production-baseline-v1.md) · [交互曲线](coast.html) · [逐次结果](results.json)

新增独立的空挡滑行试验。在 CARLA 1.0 中，固定阻力模型后，三档滑行耗时相对 TUM 道路曲线的最大绝对偏差由 **78.75% 降至 6.03%**。本次测的是从一个速度降到该速度 80% 所用的时间。原有松油门试验没有强制切空挡，旧结果保留，单独比较。

| 区间 km/h | TUM 道路 s | 原生空挡 s | 补偿后三次平均 s | 三次相对道路偏差 | TUM 测功机 s | 三次相对测功机最大绝对偏差 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 → 16 | 10.506 | 4.086 | 10.740 | +2.21% 至 +2.24% | 9.779 | 9.84% |
| 40 → 32 | 17.594 | 4.160 | 16.533 | −6.03% | 17.119 | 3.43% |
| 60 → 48 | 19.762 | 4.200 | 19.735 | −0.14% | 20.858 | 5.39% |

用原始时间戳寻找第一次向下越过起始值和结束值的时刻，只在相邻样本间线性计算穿越时刻，不平移轨迹寻找最小误差。测功机速度有量化噪声，20 km/h 处向下穿越三次，首末相差 0.26 s。[结果](results.json)列出每次首末穿越时间和次数。相对差为仿真时间除以对照时间再减一。显示精度仅供复算。

**适用范围**　道路记录参与了拟合。测功机 CSV 未参与拟合，但论文说明测功机阻力由该道路试验转移而来，两者并非独立采集的留出集。三个速度、每档三次为仿真重复。10 Hz 道路合成曲线、约 50 Hz 测功机曲线均缺少逐次同钟控制和不确定度。不能据此签署 100 Hz 实车精度，不能把补偿等同于车辆原生物理参数已标定、轮端力实测、D 挡再生制动或实际路面附着。

## 真实来源与车辆适配

- Nico Rosenberger、Philipp Rosner、Philip Bilfinger、Jan Schöberl、Olaf Teichert、Jakob Schneider、Kareem Abo Gamra、Christian Allgäuer、Brian Dietermann、Markus Schreiber、Manuel Ank、Thomas Kröger、Alexander Köhler、Nikolaos Wassiliadis、Markus Lienkamp，TUM，2024。[Quantifying the state of the art of electric powertrains in battery electric vehicles: comprehensive analysis of the Tesla Model 3 on vehicle level](https://doi.org/10.14459/2024mp1735494)，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。
- 本仓库收录 10 份原始 CSV。按发布者 [Checksums.sha512](https://dataserv.ub.tum.de/public.php/dav/files/m1735494/Checksums.sha512) 逐份核验。[文件路径、原始摘要及下载根地址](tum/sources.json)包含全部来源。[道路文件](https://dataserv.ub.tum.de/public.php/dav/files/m1735494/Dataset_article/5_Vehicle_Coastdown/Tesla_Model3_Coastdown_Street%20.csv)本地文件名去掉扩展名前的空格，[测功机文件](https://dataserv.ub.tum.de/public.php/dav/files/m1735494/Dataset_article/5_Vehicle_Coastdown/Tesla_Model3_Coastdown_Dynamometer.csv)保留原名。所有 CSV 字节未改。统计、工况截取、模型拟合、对照图与评价由本项目生成，未获原作者背书。
- [配套论文](https://doi.org/10.3390/wevj15060268) 第 4–6 页、表 A1 和附录 B 描述 2020 年末标准续航升级版后驱 LFP，235/45 R18 98Y，轮胎实测半径 346.8 mm。称重空车 1755 kg。文中另列含驾驶员质量 1845 kg，与 1755 + 75 的算术结果有差异，表 A1 及能量核算还有其他载荷口径。CARLA 的 1850 kg、轮半径设置 336.25 mm 单列，未套用上述任一载荷。蓝图名称不能证明年款或动力版本相同。
- 论文试验在 1.5 km 平直铺装跑道进行，空挡，20 min 预热，风速 2 m/s，按四个速度段双向各三次。公开道路 CSV 仅有一条共 2039 点的曲线，不拆成独立重复。测功机 10906 点，间隔 17–23 ms。两文件都只有时间与速度。
- 另核对标称 60 km/h 的 8 份能量回收原件共 243 点，仅 1 Hz。保留速度、加速踏板、输入杆和驱动扭矩范围。未将输入杆位置换算为液压，未用文件名推定实际制动初速，未将 high / low 当作项目紧急 / 常规制动。它们不参与空挡模型拟合。

## 如何改进仿真

1. [试验程序](../../../backend/scripts/neutral_coast_bench.py)复用专用进程、独占端口及一次性车辆。以控制指令预加速至目标上方，再请求手动 0 挡。现场档位回读序列为 1、1、0、0，保留过渡帧，连续两帧稳定后记录。滑行时逐帧核验空挡、油门、制动和转向为零。确认车辆停稳、恢复设置、销毁后才进入下一次。
2. 先在三个速度分别测原生车、关闭引擎制动、关闭引擎制动并施加 400 N 阻力，共 9 次。在隔离车辆上将 `brake_effect` 从约 0.05 暂置 0，变更及恢复均需连续两次读回匹配。原生静态参数摘要和完整试验身份一并检查。保持原有 20 Hz、子步设置和内存保护。
3. [离线计算](../../../backend/scripts/public_coastdown.py)只读 [探测批次](native/probe.json.xz) 和道路速度。取 15–60 km/h 的 932 个相邻区间，以速度中点和正向减速度拟合二次式。用关闭引擎制动后的 240 个仿真区间估计剩余原生阻力，再用 240 个加载区间估算单位力的响应。单位为 m/s、m/s²、N。响应系数约 0.00054032 (m/s²)/N。
4. [冻结模型](native/model.json)按 `F = (a_道路 − a_剩余) / 响应系数` 得到 `F(v) ≈ 140.7594 − 9.0191 v − 0.32982 v²`。正值施加反向阻力，负值用沿速度方向的力抵消引擎过大的固有阻力。预备段超过 60 km/h 时按 60 取值。限制补偿绝对值 ≤200 N、模型净减速度 0.05–0.30 m/s²，并检查每帧速度严格递减。原生接口只确认受理命令，无法直接读轮胎作用力。全程不设置目标车速、不重放速度轨迹。
5. 在新进程、新世界内[重跑 9 次](native/road.json.xz)。在全部 3348 个观测点中保留车辆运动学、仿真时间和后续指令回读。补偿只在该脚本的 `road` 试验生效。未改原驾驶、键盘、算法、Run、既有动力学试验入口、实时预算或任何生产门限。

[批次索引](native/index.json)保留先前两次失败和一次探索。第一批要求首帧即为空挡，实际换挡需要过渡。第二批 20 km/h 探测减速越出计算范围，触发保护。均确认已停车、销毁和释放。后续将一次性探测与正式测时分开，探测全程在安全速度域内。最终仅 `probe` 和 `road` 进入对照。所有批次使用 CARLA 1.0 NullRHI，未评价真实时间抖动、渲染或 ECU。

## 复算与复验

项目根目录、Python 3.12、已安装项目依赖。以下检查只读并使用仓库中的压缩归档，无需启动 CARLA。

```powershell
$py = '.venv312\Scripts\python.exe'
& $py backend/scripts/public_coastdown.py check
& $py docs/verification/public-dynamics-2026-12-15/render.py --check
& $py backend/scripts/public_signal_check.py --check
& $py docs/verification/public-vehicle-specs-2026-12-15/compare.py --check
& $py backend/scripts/public_friction_check.py
& $py backend/scripts/public_tire_forces.py
```

最后两个命令在样本已核对但缺少生产证据时退出 2。复验若需重新创建隔离仿真，按[既有运行说明](../../vehicle-dynamics.md)设置 1.0 SDK 和 `CARLA_ROOT`。这组命令不会停止工作站。结果目录须为新目录。任何一步报错应保留原档并停止。

```powershell
$root = Join-Path $env:TEMP ('neutral-' + [guid]::NewGuid().ToString('N'))
$bench = 'backend/scripts/neutral_coast_bench.py'
$audit = 'backend/scripts/public_coastdown.py'
& $py $bench probe --carla-root $env:CARLA_ROOT --out "$root\probe"
if ($LASTEXITCODE -ne 0) { throw 'Probe failed' }
$hash = & $py $audit fit --probe "$root\probe\run.json" --out "$root\model.json"
if ($LASTEXITCODE -ne 0) { throw 'Model fit failed' }
& $py $bench road --carla-root $env:CARLA_ROOT --model "$root\model.json" --model-sha256 $hash --out "$root\road"
if ($LASTEXITCODE -ne 0) { throw 'Road-load run failed' }
& $py $audit compare --probe "$root\probe\run.json" --model "$root\model.json" --road "$root\road\run.json"
```

## 工作站恢复与其他证据

停机前确认工作站空闲、无活动 Run、AI 与自动驾驶关闭、车辆静止且全刹。网关停止回执一度报告进程仍在退出，随后通过进程、端口及网关状态确认释放才启动试验。完成后通过原网关恢复 2000 端口的 Town10HD_Opt。原世界 `8371279895112423407` 已结束，新世界 `11610377522416312625` 按空世界条件重新创建自车，位置变化。确认 0 m/s、全刹、无活动 Run、五路传感器帧号前进。超声未接入。[两次状态观测](restoration.json)。

- [两车型三组公开加速和制动对照](../public-vehicle-specs-2026-12-15/README.md)保留 6 张原图的地址与摘要，揭示途乐轴距、轮胎和质量差异。输入与制动触发未知，不用这些数值反向改写执行器。
- [沥青摩擦测量](../public-friction-2026-12-15/README.md)含 879 个有效点和 21 个缺测，逐一报告原件与单位。
- [实车制动压力与侧偏角通道](../public-signals-2026-12-15/README.md)核对另一数据集的 601 帧原始信号。两套质心侧偏角的均方根差为 0.269°。OBD 压力单位量级存疑，未推定换算倍数或填充到 Model 3 和 Patrol。
- [Virginia Tech 冰面轮胎台架](../public-tire-2026-12-15/README.md)读取 20604 点纵向和垂向力原始通道。测量文件与试验矩阵的编号存在差异，保留原始读数。未将设定滑移率作为测得滑移率，未向 CARLA 轮胎转写峰值 μ。
