# 道路沥青贴图来源

- 文件：`clean_asphalt_diff_1k.jpg`、`clean_asphalt_nor_gl_1k.jpg`（1024×1024）
- 来源：Poly Haven "Clean Asphalt"，作者 Dimitrios Savva
  https://polyhaven.com/a/clean_asphalt
- 授权：CC0 1.0（公共领域），可免费商用、无需署名、可再分发
  https://polyhaven.com/license
- SHA-256：diff `ddf9224e9cfa3eb2998d9097e4cd34bd3630c85e0e6798e5a0a000415a684083`；
  normal `99cdf6b6f0b8a319d206e1d561bf2a5d9933d8d33e1d685f8e25388101d21310`
- 用途：独立场景编辑模块三维视口道路地面材质，仅编辑参照，不代表真实路面附着。

建筑立面、树木、路灯、信号灯为本项目程序化生成，无外部素材。
Kenney City Kit（CC0）为卡通风格，与平台真实感要求不符，未采用。

## 真实感升级新增贴图（2026-12-18，全部 Poly Haven CC0 1.0）

授权：CC0 1.0 公共领域，可免费商用、无需署名、可再分发
https://polyhaven.com/license 。本地处理：1k JPG 重新编码（质量 80），
内容未改。SHA-256 为本地文件哈希。

| 文件组 | 来源 | 作者 | 用途 |
|---|---|---|---|
| clean_asphalt_rough/ao_1k.jpg | https://polyhaven.com/a/clean_asphalt | Dimitrios Savva | 道路粗糙度/AO（补齐 diff/normal） |
| concrete_pavement_{diff,nor_gl,rough}_1k.jpg | https://polyhaven.com/a/concrete_pavement | Charlotte Baglioni | 人行道 |
| leafy_grass_{diff,nor_gl,rough}_1k.jpg | https://polyhaven.com/a/leafy_grass | Charlotte Baglioni | 草地/绿化带 |
| brick_wall_005_{diff,nor_gl,rough}_1k.jpg | https://polyhaven.com/a/brick_wall_005 | Dimitrios Savva / Dario Barresi | 建筑裙楼 |
| concrete_wall_004_{diff,nor_gl,rough}_1k.jpg | https://polyhaven.com/a/concrete_wall_004 | Charlotte Baglioni / Dario Barresi | 路缘/屋面/树皮基底 |

文件 SHA-256（前 16 位）：asphalt rough `8cb1f4dce9ce6661`、ao `91abf72304e0e568`；
pavement diff `6341d32810ff55bf`、nor `6f6e9424c8615418`、rough `b9b73d1d92e4303e`；
grass diff `07e534797b626d3e`、nor `2686c117a2a02e0d`、rough `3be15b6f82a890f0`；
brick diff `e695310dcaa6a80c`、nor `e92b8703b462eded`、rough `fcc53843a05de635`；
concrete diff `7c783558133ec5d5`、nor `bebe9709d5bc8e36`、rough `2789f86226d445e9`。

建筑立面窗户、树冠、路灯、信号灯、道路标线磨损为本项目程序化生成，
无外部素材；禁止卡通素材（Kenney 等）进入本模块。

## 真实感 v2 新增素材（2026-12-18，全部 Poly Haven CC0 1.0）

授权：CC0 1.0 公共领域，可免费商用、无需署名、可再分发
https://polyhaven.com/license 。1k JPG 重新编码（质量 80），派生文件注明处理。
SHA-256 为本地文件哈希（前 16 位）。

| 文件组 | 来源 | 作者 | 用途 |
|---|---|---|---|
| rectangular_facade_tiles_{diff,nor_gl,arm}_1k.jpg | https://polyhaven.com/a/rectangular_facade_tiles | Charlotte Baglioni | 现代幕墙砖立面/远景楼 |
| plastered_wall_02_{diff,nor_gl,arm}_1k.jpg | https://polyhaven.com/a/plastered_wall_02 | Charlotte Baglioni | 抹灰立面（两种色调） |
| grey_plaster_02_{diff,nor_gl,arm}_1k.jpg | https://polyhaven.com/a/grey_plaster_02 | Rob Tuytel | 风化混凝土立面 |
| brick_wall_10_{diff,nor_gl,arm}_1k.jpg | https://polyhaven.com/a/brick_wall_10 | Dimitrios Savva | 深色砖立面 |
| bark_brown_01_{diff,nor_gl,arm}_1k.jpg | https://polyhaven.com/a/bark_brown_01 | Rob Tuytel | 行道树树皮 |
| urban_grass_{diff,nor_gl,arm}_1k.jpg | https://polyhaven.com/a/grass_ground | Charlotte Baglioni | 草地；diff 经色调处理（干黄→城市草坪绿，照片细节保留），nor/arm 仅重编码 |
| leaf_hedge_diff_1k.jpg | https://polyhaven.com/a/forest_leaves_03 | Rob Tuytel / Dimitrios Savva | 绿篱/花坛；经色调处理（枯叶棕→绿） |
| mulch_diff_1k.jpg | https://polyhaven.com/a/forest_leaves_03 | Rob Tuytel / Dimitrios Savva | 树穴覆盖物/绿化带土边（原色仅重编码） |
| leaf-cluster-a.webp / leaf-cluster-b.webp | forest_leaves_03（同上）+ https://polyhaven.com/a/shrub_01 | Rob Tuytel / Dimitrios Savva；Rico Cilliers | 树冠 alpha 叶簇卡片：落叶照片色调转绿作底、噪声侵蚀 alpha 轮廓、叠加 shrub_01 照片单叶切图，768px WebP |

哈希：facade_tiles diff `553c03503c46bc82`、nor `b77a996099cd9989`、arm `762e026a32b456df`；
plastered_02 diff `cca177f9b68b05c1`、nor `98ed35ff412ae23f`、arm `73639e01a16d2b05`；
grey_plaster diff `9f95567877e6b925`、nor `4bd1c8890b9b5c36`、arm `65670154cc451263`；
brick_10 diff `dd965814965f7c36`、nor `9d358960a4a3e422`、arm `1585848d5f0f8a40`；
bark diff `f06d3c1886dba8b4`、nor `74a42123464cee27`、arm `667b9c9819f085d3`；
urban_grass diff `262484552cf5a7d0`、nor `82a5443b3cd81953`、arm `377e465348dae1fe`；
leaf_hedge `4efc4a4e3d3e343c`；mulch `ea865747eb612a0e`；
leaf-cluster-a `b7d6753efaae8abb`、b `a0354186515ca88b`。

未采用 Poly Haven 整树模型（tree_small_02/jacaranda_tree 等 glTF 几何
40–208 MB，不适合网页视口）；树冠改用上述 CC0 照片叶簇 alpha 卡片交叉
层叠 + 真实树皮枝干。建筑窗洞/阳台/底商招牌/路牌/公交站为本项目程序化
几何与画布绘制（招牌为通用业态名，无真实品牌），墙面为上表照片 PBR。

## 真实感 v3 新增素材（2026-12-18）
- facade001/005/006_{color,normalgl,roughness}.jpg：ambientCG Facade001/005/006
  1K JPG（Color/NormalGL/Roughness），作者 Lennart Demes（ambientCG），
  https://ambientcg.com/view?id=Facade001 （005/006 同理），CC0 1.0 可商用。
  用途：办公建筑照片幕墙立面，替代程序化窗格。
- public/models/street_lamp_01、shrub_03、shrub_04：Poly Haven 同名模型
  1k glTF（https://polyhaven.com/a/street_lamp_01 等），CC0 1.0 可商用。
  用途：真实路灯与灌木模型，替代程序化路灯/绿篱卡片。
- 未采用：Poly Haven jacaranda_tree（bin 约 208MB 过大）、Kenney 卡通素材。
