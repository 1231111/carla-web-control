# P1-1 公开路面纵向摩擦系数复核

2026-12-15。已核对三份实测原件并离线复算。**乘用车生产验收仍受阻，六个峰值附着工况已验证 0 个。** 本次只检查公开样本的来源、缺测和分布，未向 CARLA 写入路面或车辆参数。

## 来源与许可

Matúš Kováč、Matej Brna、Peter Pisca（University of Žilina，2026-07-14）。[Raw 3D laser scan point clouds and pendulum test value (PTV) and Traction Watcher One (TWO) friction measurements from 45 asphalt pavement test sections](https://doi.org/10.5281/zenodo.20606458)。Zenodo，[发布记录及校验值](https://zenodo.org/api/records/20606458)，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。仅收录三份随附 CSV，原始字节未改动，保留上游署名。分段统计和缺测清单由本项目另行计算，不代表原作者背书。相关论文见 [Measurement 290, 122984](https://doi.org/10.1016/j.measurement.2026.122984)。

下载时逐份核对 Zenodo 元数据 MD5。离线脚本另以 SHA-256 绑定本次复算输入。原始 CSV 为 ASCII，CRLF，分号分隔，无表头。

| 文件及直链 | 字节 | 发布方 MD5 | 本次 SHA-256 |
| --- | ---: | --- | --- |
| [two.csv](https://zenodo.org/api/records/20606458/files/two.csv/content) | 12208 | `0fe65749d93da9bcbf47c7f1743af408` | `c7eab18bc3b66f7d6802aa638ddffc21dca6812a9083aefe63a78dfdbff3dcca` |
| [pendulum_tempcorr.csv](https://zenodo.org/api/records/20606458/files/pendulum_tempcorr.csv/content) | 14400 | `88b573821d3334a21e341f82d05d7692` | `cec08b4a39536a9b771ffaf83fbe1590b63c992a9546f1ea54e2c00704eef408` |
| [pendulum_notempcorr.csv](https://zenodo.org/api/records/20606458/files/pendulum_notempcorr.csv/content) | 14400 | `0758c6068e62bc243e3236466f186327` | `824f0edd4c8647b43cd61129941c56c15f5bbdaa1c9e2f24229e2908e735ac65` |

第一列为测点标识。例如 `01P0203` 对应路段 01、参考钢板两侧中的位置 02、第 03 点。按发布说明，`two.csv` 第二列为 Traction Watcher One 实测纵向摩擦系数 μ，无量纲。两份摆式试验文件第二列是 EN 13036-4 的 PTV，分别有、无温度修正。复核只使用 PTV 文件的测点编号，未将 PTV 换算为 μ。

## 结果与边界

两份摆式记录都覆盖 45 段 × 2 个位置 × 10 点。TWO 记录覆盖 44 段、879 个唯一测点，缺第 35 段全部 20 点及 `21P0209`。缺测未填补。各测点等权的算术平均为 0.510518，最小 0.07，最大 0.83。两个最大值来自 `07P0103` 和 `28P0201`。完整分段结果和缺测编号见 [report.json](report.json)。

| 工程目标 μ | 0.1 | 0.3 | 0.5 | 0.7 | 0.8 | 0.9 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 读数恰好相等的点数 | 8 | 16 | 23 | 23 | 5 | 0 |
| 读数在目标 ±0.05 闭区间的点数 | 33 | 140 | 181 | 219 | 63 | 0 |

按十进制原值计算，区间端点可同时属于两组。表格描述取值分布，不进行误差判定。未生成标定集或留出集，未将同路段相邻点当成独立重复。

依据[工程基线第 4 节](../hil-production-baseline-v1.md)，验收需要相同车型、轮胎、载荷、速度、滑移率定义与路面下，按接地轮实测纵向力和法向力求峰值 |Fx|/Fz，并与独立测量及未改变路段比较。这批 CSV 缺少上述逐轮力、滑移扫描、原生接触材质、仿真对照、试验不确定度和独立工况重复。跨测点最大值不能代替单胎随滑移率变化的峰值，也不能推定 Model 3 或 Patrol 的干湿路面标定。

## 复算

在仓库根目录使用 Python 3.12 标准库。脚本只读本地原件，输出 JSON 至标准输出。若原件缺失、改变或解析出错，返回 1。成功复算后因验收证据不足返回 2。

```powershell
.venv312\Scripts\python.exe -B backend/scripts/public_friction_check.py
$env:PYTHONPATH = (Resolve-Path backend).Path
.venv312\Scripts\python.exe -B -m unittest test_public_friction_check -v
```

5 项回归通过，覆盖报告复现、缺测保留、精确边界、损坏记录、缺失和被改动的原件。
