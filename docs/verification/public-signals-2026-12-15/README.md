# 公开实车信号核对（2026-12-15）

本次只核对公开样本的时间轴、制动压力读数、四轮轮速、方向盘角、横摆角速度与质心侧偏角。独立脚本不向 CARLA、车辆参数库或验收工具写入数据。Tesla Model 3 与 Nissan Patrol 均未据此获得生产验收。

## 来源与处理

Abinav Kalyanasundaram、Karthikeyan Chandra Sekaran、Michael Lange、Philipp Stäuber、Wolfgang Utschick、Michael Botsch（2025），[Real-world Vehicle State Estimation Dataset (ReV-StED), v1](https://doi.org/10.5281/zenodo.15270060)，Zenodo，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。字段和单位依据作者的[数据字典](https://github.com/MB-Team-THI/UAHL-RevStED/blob/main/ReV-StED%20Description.xlsx)。

从[第 7 份原件](https://zenodo.org/records/15270060/files/Recording_7_ReVSTED.csv?download=1)选取制动及转向均有变化的连续区间。去掉表头后，按 1 起算保留第 1201 至 1801 行，选取并重排为[节选](revsted-7-excerpt.csv)表头的 15 列。保留每个数值的原始文本，用 LF 换行，无插值、平滑、对时补偿或补帧。原件 23,284,187 字节，已与 Zenodo 公布的 MD5 核对。[结果](result.json)记录原件和节选的 SHA-256、区间及计算值。

## 结果与边界

601 帧覆盖 12 秒，相邻时间戳均相差 20 ms。此处 50 Hz 是数据表频率，不能证明每个传感器的实际采样率。低于[项目动力学验收基线](../hil-production-baseline-v1.md)的 100 Hz 要求。

| 同一时间戳上的前项减后项 | 平均差 | 均方根差 | 最大绝对差 |
|---|---:|---:|---:|
| INS 与 Correvit 质心侧偏角（°） | −0.050409 | 0.268925 | 0.752798 |
| INS 与 Correvit 质心纵向速度（m/s） | −0.016539 | 0.035768 | 0.085145 |
| OBD 与水平坐标系 IMU 横摆角速度（°/s） | 0.462662 | 0.789521 | 2.340000 |

INS 使用惯性和卫星融合估计速度。Correvit 使用光学测速并转换到质心。分别用各自的质心速度计算 `atan2(vy, vx)` 并转成度，与对应侧偏角在小数点后九位内一致。这只能核对公式和列映射。两通道之差无法单独证明任一传感器的绝对精度。

OBD 制动压力 445 帧为正，按作者字典为 0 至 8.818182 kPa。量级需要原车标定和单位复核，未擅自放大或换算。缺少同步制动请求、独立压力计、四轮轮端力与路面测量，无法标定建压延迟、轮胎滑移或附着系数。方向盘角不能代替路轮转角。

## 离线复算

在仓库根目录用 Python 3.12 标准库执行。省略 `--check` 可打印 JSON。错误的表头、缺帧、乱序、非有限数、摘要或复算结果不一致均返回非零状态。

```powershell
python backend/scripts/public_signal_check.py --check
python -m unittest discover -s backend -p test_public_signal_check.py -v
```

若本地已有完整原件，可同时核验 SHA-256 并从头提取，与仓库节选逐字节比较。

```powershell
python backend/scripts/public_signal_check.py --source .\Recording_7_ReVSTED.csv --check
```
