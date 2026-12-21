# 车辆预览三维工厂全景来源

- 文件：`factory-panorama.jpg`（4096×2048，约 990 KB），另附
  `factory-panorama.jpg.b64` 文本兜底（约 1.3 MB，远程缺图片本体时前端解码加载，
  与车辆模型 base64 分片同一交付方式；已验证解码与 jpg 逐字节一致）。
  SHA-256：`735b5c7c1110ca9698c7df0f7e970f0cf893d3774c0fd6019bf35a7da53175ef`
- 内容：真实汽车车间 360° 全景照片——拱形钢结构厂房、白色立柱、举升机、
  停放车辆与混凝土地面。前端用 GroundedSkybox 把全景投影成三维地面与厂房空间，
  车辆停在工厂地面上，拖动旋转时厂房随相机环绕一起转；同一全景作环境贴图，
  车漆/玻璃反射厂房光线。它是全景照片环境，不是几何建模的工厂模型。
- 来源：Poly Haven HDRI “Autoshop 01”，作者 Oliksiy Yakovlyev，
  https://polyhaven.com/a/autoshop_01
- 授权：CC0 1.0（公共领域），可免费商用、无需署名、可再分发；
  本文件与预览区信用行保留来源记录以便追溯。许可说明：https://polyhaven.com/license
- 本地处理：取官方 Tonemapped JPG（8192×4096），缩放到 4096×2048、JPEG 质量 82；
  未改变照片主体内容。运行时整体亮度乘 0.94 与平台深色界面协调。
- 用途：仅作车辆配置预览的三维工厂环境，不代表真实 CARLA 渲染或测试场景。
- 历史文件 `factory-assembly.jpg`（Pexels 装配线照片，Hyundai Motor Group）已不再使用，
  保留在仓库中仅因快照推送无法删除远程文件。

## 场景编辑照片级天空（2026-12-18）

- 文件：`sky-puresky.jpg`（4096×2048，约 386 KB）
  SHA-256：`9871e26a898460e6b452626e6cd05f9182acb0eefa43b7ec0703a66ad919ccd6`
- 内容：真实多云蓝天 360° 全景照片（纯天空），作场景编辑视口背景，
  同时作环境贴图给车漆/玻璃提供天空反射。
- 来源：Poly Haven HDRI “Kloofendal 48d Partly Cloudy (Pure Sky)”，
  作者 Greg Zaal / Jarod Guest，https://polyhaven.com/a/kloofendal_48d_partly_cloudy_puresky
- 授权：CC0 1.0（公共领域），可免费商用、无需署名、可再分发；
  https://polyhaven.com/license
- 本地处理：取官方 Tonemapped JPG（8192×4096），缩放到 4096×2048、
  JPEG 质量 82；未改变照片主体内容。
