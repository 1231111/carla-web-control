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

## base64 文本编码副本（分片）

`concept-sedan.glb.b64.part1`（4,004,154 字节）与
`concept-sedan.glb.b64.part2`（4,004,227 字节）是 `concept-sedan.glb`
的 base64 文本编码（76 字符换行）按行拆分的两片，顺序拼接后与
.glb 本体逐字节一致。

存在原因：本仓库部分推送走 GitHub 连接器快照，只支持文本文件，
二进制 .glb 无法随代码推送到远程，远程部署因此缺模型本体、
车辆预览显示“真实车辆模型加载失败”。文本编码副本可正常推送；
整文件编码 8,008,381 字节超过连接器单文件上限 6,084,883 字节，
故拆为每片约 4MB 的两片。

加载方式：前端公共工具 `src/shared/glbLoader.ts` 先尝试直接加载
`.glb`；失败时依次 fetch `.glb.b64.part1`、`.glb.b64.part2` 拼接，
base64 解码为 ArrayBuffer（校验 GLB 魔数）后用 GLTFLoader.parse
加载；任一片请求失败明确报错。远程缺 .glb 本体时车辆仍可显示；
本地有 .glb 时走直载。

手动解码：`cat concept-sedan.glb.b64.part1 concept-sedan.glb.b64.part2 | base64 -d > concept-sedan.glb`
