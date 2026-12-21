# 开放许可 SUV 网格与研究设备示意

资产：`apps/sim-workstation/public/models/research-suv/ego-research-suv.glb`（原 React `frontend/` 副本已于重构阶段1删除）。

本资产使用真实可旋转三维车体网格，来源是 [Autoware Foundation sample_vehicle_launch](https://github.com/autowarefoundation/sample_vehicle_launch) 的 `sample_vehicle_description/mesh/lexus.dae` 与 `lexus.jpg`。该仓库声明 Apache License 2.0，原始 LICENSE / NOTICE 已随交付保留，原始文件未改动。DAE 元数据列出 VCGLab / MeshLab；本项目不将该原始模型称为自建或用户参考照片的原模型。

原始 DAE、JPG、LICENSE、NOTICE、URDF 只保留在 `docs/models/research-suv-source/`。浏览器交付目录保留 LICENSE / NOTICE、转换后 GLB、修改后的贴图及 `source.json`。完整源 URL、字节数与 SHA256 在 source.json 内逐项列出，未从付费或需要登录的来源取得模型。

## 转换与修改

使用项目已经安装的 Three.js ColladaLoader、GLTFExporter 与 GLTFLoader，在独立本地浏览器转换并重新载入成品，不新增依赖。原复现脚本 `frontend/scripts/prepare-research-suv.cjs` 已随旧前端删除，转换过程与参数见下文及 source.json。转换脚本只访问本地 Vite 和归档源文件，不联系项目 API/CARLA。

源坐标实际长轴为 X，Y 向上，车头朝 -X；依据原 URDF `rpy=(pi/2,0,pi)` 及独立车头/车尾截面核对，执行 Y 轴 -π/2 旋转，将车头转换为 -Z，保持 Y 向上。水平居中，底部最小 Y 归零。未对车身形状重新建模或降采样，车体原始 **143748 个三角形保留**。同位置/同 UV 顶点合并后重算法线，保持 UV 岛边界，改善原始面片阴影。

按用户去品牌要求，仅移除原纹理的两枚可见 Autoware 徽记（矩形 `[399,831,483,907]` 与 `[659,820,741,896]`，填相邻车身色 RGB231），原始 JPG 字节不变。原车头徽记用贴合真实格栅表面的无字金属盖覆盖。没有将原参考图片投影到车身，也没有用平面贴图替代车辆几何。

新增的四个金属辐条轮毂、薄车顶平台、四支脚和圆柱雷达均为三维示意附件。轮毂位置依据源模型轮胎 UV 岛/几何核对；平台厚度 0.055m，四支脚分别射线锚定源模型实际车顶曲面，避免把鲨鱼鳍最高点误当作整片车顶。附件不代表当前 CARLA 车辆的实测设备安装。

## 坐标、尺寸与性能

| 项目 | 值 |
| --- | --- |
| 车头 / 上方 / 地面 | -Z / +Y / 最小 Y=0 |
| 底盘范围 min | `[-1.063189983,0,-2.432940006]` |
| 底盘范围 max | `[1.063189983,1.580829114,2.432940006]` |
| 参考车体宽 / 高 / 长 | `2.126379967 / 1.580829114 / 4.865880013m` |
| 包含设备总高 | `1.899329114m` |
| 最终 Mesh / 三角形 | `21 / 149712` |
| GLB 字节数 | `5334328` |
| GLB SHA256 | `b12610667f9ee1b6b5095df8bf5845c315507948a7a80018a6009bf46090ab5b` |

上述尺寸是模型几何范围，不是当前真实车辆或传感器测量。`ego-research-suv` 节点的 `userData.chassisBounds` 排除新增设备，供渲染器按宽长较小比例等比缩放并与实测 bbox 底部对齐。车体外观不冒称当前 Tesla，也不冒称用户参考图的 Volvo 同款精确模型。模型不参与感知、动力学、碰撞或测评数据生成，点云坐标和数量独立于模型。

## 验证范围

转换脚本使用 GLTFLoader 重新读取导出的 GLB 后拍摄 `docs/verification/research-suv-2026-12-03/converted-suv-{front,side,rear}.png`，确认真实前后外形、深色车窗、轮胎/辐条、薄平台及圆柱设备可以从不同角度观察。曾发现的 CanvasTexture Y 翻转已修正；最终预览读取的是导出成品，不只验证转换前的源场景。

后续 renderer 生命周期、bbox 等比拟合、点云保真及两桌面尺寸现场只读验证由主代理与独立 QA 汇总。近景模型图只说明外观和三维方向，不作为真实车辆/传感器或实时性能证据。
