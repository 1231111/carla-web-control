# Virginia Tech 冰面单胎试验通道复核

2026-12-15。已复算第 1 份 MAT 文件的纵向、垂向及滤波读数。**单位、工况身份和实测滑移率证据不足，峰值附着系数留空。** 该记录只供测量通道解析回归，不参与 Model 3、Patrol 或路面验收，不生成标定集或留出集。

## 原件与许可

Dmitrij Schleinin、Dzmitrij Savitski、Emilio Jimenez、Corina Sandu、Valentin Ivanov（2017-10-11）。[Dataset of tyre tests on ice - Part 1](https://doi.org/10.5281/zenodo.1009017)，Zenodo，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。发布方说明为 Virginia Tech Terramechanic 台架冰面轮胎试验。当前证据没有确定试件品牌、轮胎尺寸和对应车型。

从[源压缩包](https://zenodo.org/api/records/1009017/files/Tyre_ice_tests_Part1.zip/content)按 HTTP 字节范围取得目录和以下四个成员。路径以 `Tyre_ice_tests_Part1/` 为基准。核对 ZIP 成员 CRC，保留原始文件字节，图移至本目录。[发布记录](https://zenodo.org/api/records/1009017)提供整包 MD5，本次没有下载和核验整包。各成员 SHA-256 见 [report.json](report.json)。解析、统计和限制判断由本项目完成。

| 源成员 | 作用 |
| --- | --- |
| [1.mat](1.mat) | MATLAB v5 小端压缩结构体 res |
| [Test_matrix.xlsx](Test_matrix.xlsx) | 试验编号、名称和名义设定，第 1 条在表头下一行 |
| [readme.pdf](readme.pdf) | 发布方说明文件编号对应试验编号，图仅供初步观察 |
| [Graph/EVE_trk_1p5_5000.png](EVE_trk_1p5_5000.png) | 该组牵引示意图，纵向力坐标标 N，滑移率坐标标 % |

## 复算结果

矩阵第 1 行数据为牵引试验，胎压 1.5 bar、外倾角 0°、名义法向载荷 5 kN、设定滑移率 0%、1%、2%、3%。矩阵名称为 `P_0_1_2_3_1p5_5000_EVE_1`，MAT 内为 `P_0_1_2_3_1p5_5000_EVE2_1`。保留差异，未将矩阵设定自动绑定为实测值。

七个数值通道各有 20,604 条有限数。Time 单调递增，从 0 到 128.76875，数值间隔约 0.00625。未确认时间单位，不换算采样频率。全记录原值统计如下，未截取所谓稳态区间。

| 通道 | 最小值 | 最大值 | 均值 |
| --- | ---: | ---: | ---: |
| WhlLongFrc | −2303.865 | 334.624 | −630.378 |
| WhlLongFrcFilt | −2173.782 | 121.053 | −634.507 |
| WhlVertFrc | 3141.159 | 5099.830 | 4919.884 |
| WhlVertFrcFilt | 3140.985 | 5036.253 | 4919.285 |

图中纵向力取正，原始纵向通道保留负值。垂向读数与 5 kN 按 N 表示的数量级接近，但未见原始通道单位表、坐标定义、标定及接地点转换。故未反转符号、未声明原始值单位为 N，未以 5000 充当逐行法向力。WhlPos 和 WhlPosFilt 缺少速度参考与滑移率定义，不据此计算 κ。按[项目基线第 4 节](../hil-production-baseline-v1.md)所需的峰值 |Fx|/Fz、对应 κ、车型同源性和独立误差均未判通过。

## 本地复算

从仓库根目录运行。标准库只读脚本仅支持核验过的这一版文件和结构。原件缺失或摘要不符返回 1，复算完成但生产验收阻塞返回 2。

```powershell
.venv312\Scripts\python.exe -B backend/scripts/public_tire_forces.py
$env:PYTHONPATH = (Resolve-Path backend).Path
.venv312\Scripts\python.exe -B -m unittest test_public_tire_forces -v
```
