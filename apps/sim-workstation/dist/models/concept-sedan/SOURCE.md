# 电动快背轿车预览模型（无品牌）

`concept-sedan.glb` 是平台轿车模型的既有文件槽位；自 2026-12-16 起，
槽位内模型已由 Khronos Car Concept 替换为 vinish.dev 的
**Electric Fastback**。保留旧路径和文件名是为了兼容现有前端加载地址、
base64 回退机制与已部署链接，不表示模型仍为旧概念车。

- 模型页：https://vinish.dev/free-3d-models/realistic-cars
- 原始文件：https://models.vinish.dev/realistic-cars/electric-fastback.glb
- 作者：vinish.dev
- 授权：Creative Commons Attribution 4.0 International（CC BY 4.0）
  https://creativecommons.org/licenses/by/4.0/
- 必需署名：`"Electric Fastback" by vinish.dev (https://vinish.dev/free-3d-models/), CC BY 4.0`
- 本地文件：3,637,804 字节
- SHA-256：`d7dae8863d0b6fc4fd42a6201b19f86cb67f3e3497fbe385d602396941939929`
- 规格：无品牌原创电动快背轿车，车长约 4.60 m、车高约 1.40 m；
  含完整内饰、玻璃、灯组、制动盘/卡钳与轮胎纹理，渲染约 129,600 三角面。
- 节点：`Body`、`Wheel_FL`、`Wheel_FR`、`Wheel_RL`、`Wheel_RR`、
  `Steering_Wheel`；车头朝 +Z，四轮为独立节点，可分别转向、移动和高亮。
- 材质：PBR，车漆带 `KHR_materials_clearcoat` 清漆层；玻璃、灯组、
  合金轮毂、制动盘和卡钳均为独立命名材质。

## 本平台的修改（按 CC BY 4.0 注明）

GLB 本体保持上游原始字节不变。界面运行时做以下修改：

- 车漆由上游青色改为石墨银，并增强清漆、金属感和环境反射；
- 上游虚构车牌贴图被移除，只保留空白牌面；
- 参数配置时对四轮、制动盘/卡钳、车身和动力舱部位做高亮或形变示意；
- 仿真视口中自车使用石墨银，NPC 轿车按其配置颜色改车漆，车牌同样清空。

模型不含真实汽车品牌、车标或商标设计。它不是 Tesla Model 3 或任何在售
车型的官方资产，不代表引擎内实际 Actor 外观，其几何不得用作真实测量、
感知或动力学结果。用途仅为车辆配置预览和仿真视口的车辆外观可视化。

## base64 文本编码副本（分片）

`concept-sedan.glb.b64.part1`（2,457,147 字节）与
`concept-sedan.glb.b64.part2`（2,457,083 字节）是 `concept-sedan.glb`
的 base64 文本编码（76 字符换行）按行拆分的两片，顺序拼接后与
.glb 本体逐字节一致；每片均低于 4 MB。

存在原因：本仓库部分推送走 GitHub 连接器快照，只支持文本文件，
二进制 .glb 无法随代码推送到远程。文本编码副本可正常推送，
避免远程部署缺模型本体时车辆预览加载失败。

加载方式：前端公共工具 `src/shared/glbLoader.ts` 先尝试直接加载
`.glb`；失败时依次 fetch `.glb.b64.part1`、`.glb.b64.part2` 拼接，
base64 解码为 ArrayBuffer（校验 GLB 魔数）后用 GLTFLoader.parse
加载；任一片请求失败明确报错。

手动解码：`cat concept-sedan.glb.b64.part1 concept-sedan.glb.b64.part2 | base64 -d > concept-sedan.glb`
