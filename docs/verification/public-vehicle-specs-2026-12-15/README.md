# Model 3 与途乐的公开实测对照

2026-12-15 · CARLA 1.0 · 仅作差异诊断 · **生产验收阻塞**

三组对照中，仿真加速均较慢，仿真紧急制动距离均较长。**尚不能据此归因于车辆模型**。仿真采用固定油门 0.70 和带延迟的制动模型，公开报道缺少同一触发基准的实测踏板输入。途乐还存在明显的轴距、轮胎和质量差异。应先核对蓝图与目标实车配置，再用同载荷、同路面、同请求的独立实测轨迹验证。

## 60 km/h 标量对照

| 公开测试发布日期和车型 | 方向 | 公开值 | 仿真均值 | 仿真减公开 | 相对差 |
|---|---|---:|---:|---:|---:|
| 2020-03-18 Model 3 | 0 → 60 | 2.97 s | 4.963 s | +1.993 s | +67.11% |
| 同组 | 60 → 0 | 12.84 m | 15.617 m | +2.777 m | +21.63% |
| 2021-03-20 Model 3 | 0 → 60 | 3.1 s | 4.963 s | +1.863 s | +60.11% |
| 同组 | 60 → 0 | 13.66 m | 15.617 m | +1.957 m | +14.33% |
| 2012-04-18 途乐 | 0 → 60 | 3.6 s | 7.173 s | +3.573 s | +99.26% |
| 同组 | 60 → 0 | 17.3 m | 21.137 m | +3.837 m | +22.18% |

相对差按（仿真均值 − 公开值）÷ 公开值 × 100% 计算，最后舍入。正数表示仿真耗时或距离更大。加速和制动分别使用 [summary.json](../vehicle-dynamics-retest-2026-12-14/summary.json) 中的 `acceleration-60-accelerationTimeS` 和 `emergency-60-stoppingDistanceM`。每个指标各含 5 次仿真重复。两篇 Model 3 报道共用一批仿真，形成 3 组对照，共涉及 20 个仿真工况记录。每组仿真重复值相同，无法据此估计真实道路试验的离散程度。

### 比较边界

- 取 2026-12-14 转向激励修正后的 [sedan-fixed](../vehicle-dynamics-retest-2026-12-14/sedan-fixed.tar.xz) 与 [suv-fixed](../vehicle-dynamics-retest-2026-12-14/suv-fixed.tar.xz) 归档，两批均为 `native-baseline` 载荷、`dry` 场景标签，未改写物理参数。路面附着系数、胎温、胎压、试验载荷与公开测试无法配对。
- 仿真步长 0.05 s。加速从请求起按相邻速度样本线性插值至 60 km/h。Model 3 和途乐的实际起始速度分别为 0 和 0.128 km/h。紧急制动初速分别为 59.525 和 59.544 km/h。未对初速差做外推修正。
- 制动请求为 1.0，仿真设定延迟 50 ms、上升时间常数 100 ms、变化率上限 6/s。距离从请求开始累计，截止到首次持续 0.5 s 低于 0.1 m/s 的区间起点。媒体报道缺少同一口径的触发时刻、停车阈值、原始压力、速度序列及仪器不确定度。这些差值无法分离制动执行器和轮胎模型各自的影响。
- 原图同时列出的 100 km/h 结果仅作抄录核对，不换算到其他速度。报道未提供独立配对的 20、40 km/h 工况或滑行、横向轨迹。两个仿真批次的 `referenceCount` 均为 0，公开标量未导入验收参考库。

## 车型、载荷与几何核对

| 项目 | Model 3 两篇报道 | Model 3 仿真 | 途乐报道 | 途乐仿真 |
|---|---|---|---|---|
| 质量 | 整备及实测质量未核定 | 1,850 kg | 整备 2,760 kg，实测质量未知 | 2,355 kg |
| 轴距 | 2,875 mm | 约 2,875 mm | 3,075 mm | 约 3,279 mm |
| 前后轮胎规格或轮宽 | 235/45 R18 | 235 mm | 265/70 R18 | 310 mm |
| 名义半径或仿真半径 | 334.35 mm | 336.25 mm | 414.10 mm | 450.00 mm |

仿真轴距为各车 10 条工况的轮心距离估计均值。仿真质量、四轮宽度与半径取自物理参数回读。公开轮胎名义半径按轮辋英寸数 × 25.4 ÷ 2 + 胎宽 × 扁平比计算，实际受载滚动半径仍需测量。对照表中 Model 3 轮宽相同、半径差 +1.90 mm。途乐仿真较报道整备质量轻 405 kg，轴距估计多 204 mm，轮宽多 45 mm，半径多 35.90 mm。公开车辆的乘员、仪器和配重质量均未核定。

1. [2020 年 Model 3 配置表，第 6 页](https://www.autohome.com.cn/drive/202003/978784-6.html) 列 2019 款标准续航后驱升级版、三元锂 52 kWh。[正文，第 2 页](https://www.autohome.com.cn/drive/202003/978784-2.html) 的 202 kW 与配置表的 175 kW 存在差异，电机参数保留疑问。
2. [2021 年 Model 3 配置表，第 7 页](https://www.autohome.com.cn/drive/202103/1126903-7.html) 列 2021 款标准续航后驱升级版。[第 1 页](https://www.autohome.com.cn/drive/202103/1126903.html) 说明实车为小改款前版本。加速测试电量在 95% 以上，电池化学体系未核定，不能标注为磷酸铁锂。
3. [2012 年途乐配置表，第 7 页](https://www.autohome.com.cn/drive/201204/321904-7.html) 列进口 5.6L V8 旗舰版、VK56VD 和 7 挡自动变速器。[CARLA 1.0 车型目录](https://github.com/carla-simulator/carla/blob/1.0/Docs/catalogue_vehicles.md#nissan---patrol) 的普通 `vehicle.nissan.patrol` 未指定实车年款和动力总成。资产代次无法证明车型代次。未使用 `vehicle.nissan.patrol_2021` 或其他市场规格替代实测车。

## 公开来源和原图核验

下列原图均来自汽车之家。2026-12-15 按图中标注的 60 km/h 行人工核对读数，并计算原始图片文件的 SHA-256。哈希只校验文件内容，试验过程、仪器溯源和车型身份仍须独立确认。仓库仅保留链接、摘要和数值。

| 报道 | 原图 | SHA-256 |
|---|---|---|
| [2020 Model 3 第 2 页](https://www.autohome.com.cn/drive/202003/978784-2.html) | [加速](https://www3.autoimg.cn/newsdfs/g28/M05/32/C3/620x0_0_autohomecar__ChsEfV5x7LeAEPo8AACcY2KZxpw188.JPG) | `f88a714691306081919a66c000aa103937484fa26dbb796c22f919c51b680893` |
| [2020 Model 3 第 3 页](https://www.autohome.com.cn/drive/202003/978784-3.html) | [制动](https://www3.autoimg.cn/newsdfs/g28/M07/32/11/620x0_0_autohomecar__ChsEnl5x7LeAWv1rAAC3qn_zSCk961.JPG) | `22dab3c02e7e3596258b90ddc68f998e0abdd3023be5de6c1c6cbdeb15bd7291` |
| [2021 Model 3 第 2 页](https://www.autohome.com.cn/drive/202103/1126903-2.html) | [加速](https://www2.autoimg.cn/newsdfs/g7/M14/9D/3B/620x0_0_autohomecar__ChsEvmBRrbqALcOsAAEGfaSPpGs928.jpg) | `aa2979ef9bee7c087c4412f56d3415cf07ce6f6f2d644a471363395d7f2841a7` |
| [2021 Model 3 第 3 页](https://www.autohome.com.cn/drive/202103/1126903-3.html) | [制动](https://www2.autoimg.cn/newsdfs/g7/M15/9D/43/620x0_0_autohomecar__ChwEmWBRrbqATRt_AAE9iFLXd5k903.jpg) | `d4294c76b2a3eb70968fc734b51b840a78a32e20fe6bfa7565da4ed21f21f154` |
| [2012 途乐第 6 页](https://www.autohome.com.cn/drive/201204/321904-6.html) | [加速](https://img.autohome.com.cn/2012/4/17/17-18-45-16-657316341.jpg) | `a8627fd5b91ce5e95e7b662b115d88900ff7f1b6406cf3bb62a65ce98d35e382` |
| [2012 途乐第 6 页](https://www.autohome.com.cn/drive/201204/321904-6.html) | [制动](https://img.autohome.com.cn/2012/4/17/17-18-45-59-371624422.jpg) | `0414a9eb02f6509199c59efd192be9e2b94607f9818665d3bde91827d2f67801` |

## 离线复算

从仓库根目录运行 Python 3.12 标准库脚本，无需连接 CARLA 或联网。

```sh
python -B docs/verification/public-vehicle-specs-2026-12-15/compare.py --check
```

[compare.py](compare.py) 核对 [sources.json](sources.json) 和原仿真摘要的 SHA-256，文本换行统一为 LF。随后按摘要核对两份压缩包的原始字节，逐项读取各指标 5 个工况的采样点，独立计算并核对均值及极值。浮点一致性检查绝对容差为 1e−10，仅用于计算复核。再计算差值，与 [comparison.json](comparison.json) 核对。去掉 `--check` 可在标准输出查看完整结果。

若另有六张原始图，可将文件按各链接末尾原文件名放在同一目录，附加 `--originals 目录路径` 核对哈希。未提供该选项时使用已抄录数值复算，脚本不会解析图像或下载内容。校验成功只说明归档与复算结果一致，`productionAccepted` 始终为 `false`。
