# 概念轿车预览模型（已去 logo）

`concept-sedan.glb` 来自 Khronos glTF Sample Assets 的 **Car Concept** 模型：
模型与贴图由 Eric Chadwick（Darmstadt Graphics Group GmbH）于 2024 年制作，
基于 Unity Fan 的公共领域（CC0）原始模型优化转换。模型为无品牌概念车，
高面数（约 21 万三角面）、PBR 材质、含内饰/发动机/制动盘/灯组细节。

- 上游：https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/CarConcept
- 原始文件：`Models/CarConcept/glTF-Binary/CarConcept.glb`（11,778,688 字节）
- 授权：Creative Commons Attribution 4.0 International（CC BY 4.0）
  https://creativecommons.org/licenses/by/4.0/

## 本目录副本的修改（按 CC BY 4.0 注明）

- **去除 logo**：车牌贴图替换为空白无字车牌；轮胎侧壁贴图中的
  Khronos / 3D Commerce 标志已涂除；方向盘徽标节点在界面运行时隐藏。
  修改后模型不含任何品牌 logo、车标或商标贴图。
- 保留上游原始贴图分辨率（最高 2048px），未做降采样；
  仅做 meshopt 几何压缩，文件 5,928,280 字节，节点命名与结构未改动。
- 界面运行时车漆提亮并加清漆层以适配深色工作站展厅渲染。

用途：车辆动力学/几何参数配置弹层的 3D 预览可视化（部位高亮、形变示意）。
它不是 Tesla Model 3 或任何在售车型的官方资产，不代表引擎内实际 Actor 外观，
其几何不得用作真实测量、感知或动力学结果。
