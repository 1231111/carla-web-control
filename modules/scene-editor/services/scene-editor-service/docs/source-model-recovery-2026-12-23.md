# 来源模型恢复与新候选（2026-12-23）

CesiumMan 和 Kenney 目录仅保留为来源/骨骼示例，不作为阶段任务要求的写实人或详细交通灯最终交付；不能据此宣称生产三类模型齐全。后续写实成人与原创交通灯候选见文末。

旧审核 `pedestrian`/`traffic-light` profile 未改。本机及 `U:/tool`、`D:/tool`、`D:/workspace`、`D:/project`、`U:/project`、`U:/projects`、`V:/tool`、`V:/download` 未发现其对应完整原件。

MakeHuman 固定提交的基网格、骨骼和权重已取得，三项字节 SHA 与旧 profile 完全一致，保存在本机 `C:/Users/Administrator/.codex/tools/scene-editor/recovered-source-20261223`。完整着装 `study.blend` 及已审核 FBX 缺失，服饰官方包读取返回 HTTP 466；不能用裸基网格代替完整着装行人。Signalrenders 官方模型元数据仍标明可下载、CC BY 4.0，但官方下载接口要求登录（HTTP 401）；未绕过登录或从显示缓存提取模型。

按本轮追加授权，另取以下公开的新候选，不替代旧样本身份：

| 候选 | 完整文件 | 字节 | SHA-256 |
| --- | --- | ---: | --- |
| CesiumMan | `web/public/models/source-catalog/cesium-man/CesiumMan.glb` | 438044 | `b7001eaeea8254bd44773bcd247e78696d94169388fbb2a1800fc69434e777d9` |
| Kenney 带杆交通灯 | `web/public/models/source-catalog/kenney-traffic-light/traffic-light.glb` | 31828 | `a62ca67bd509523464c817735a5768295c5f3a183fcf143cdfa6e6b0714c9bdf` |

Cesium 原件来自 [Khronos 官方样本库](https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/CesiumMan)，原始字节未改。作者 Cesium，模型 CC BY 4.0；模型上的 Cesium 标识另有商标条款，不授予额外标识使用权、不暗示背书。源 README、上游许可 metadata 及完整标识条款随文件保留。

Kenney 原件来自 [作者 City Kit Roads](https://kenney.nl/assets/city-kit-roads) 官方公开下载，2.2 包字节 SHA 为 `374a4552115cbd11b4ec5c930ee31a533562dc78a09af249a655d03f7ea3b959`。随包 `License.txt` 明确 CC0、可用于商业用途。原 GLB SHA 为 `6c9ee253b7370e1043168493b2e662b349484a0cdd02100cff04d9d8d1bd9abb`，引用包内外置 PNG；候选仅将原 PNG 原样嵌入内部 bufferView，不变更几何、UV、材质或变换。原 GLB、PNG 和许可证同时保留，可独立复算派生关系。它是低多边形设计素材，不是标定后的真实路口设备。

两个自包含 GLB 都通过平台现有 `validate_glb`，并由现有 Three.js `GLTFLoader` 真实解析。静态 `source.json` 记录逐顶点/骨骼变换后的源坐标 AABB、网格/三角形数及读取方法；Cesium 为 3273 顶点、4672 三角形、骨骼蒙皮和 1 个动画，交通灯为 360 顶点、212 三角形。AABB 是原始姿态的源单位数据，未审核真实尺度或朝向。

`asset-draft.json` 是明确标识的待审核表单，**不是合法 ActorAsset、不可直接提交**：资产编号/蓝图为空，米制尺寸及碰撞参数未填，不猜测比例、朝向或物理值。来源目录可预览这些真实网格，显式进入原有登记流程；不自动登记、不写生产库、不放行 CARLA。`engineVerified=false`、`productionAccepted=false`。来源文件的版权许可与运行中的真实传感器或引擎状态无关。

## 写实着装成人候选

Three.js Soldier 的官方示例明确称模型来自 Mixamo，GLB 没有单独版权授权，故没有套用 Three.js MIT 许可或将它纳入再分发。

改取 [Microsoft Rocketbox 的 Male_Adult_01](https://github.com/microsoft/Microsoft-Rocketbox/tree/0943055db6ec570bcef9f2c8b41c9e5467c808f9/Assets/Avatars/Adults/Male_Adult_01)。固定提交的官方 README 明确写出“**The library of avatars is now released under MIT License**”；不是只依据仓库代码的许可证。完整 `LICENSE.md`、README 及具体 FBX/七张纹理的来源 URL、字节数与 SHA 均随候选保留。原 FBX SHA 为 `8d1edb51b4dc3427ae2456f4407fc105532c145dd019e53cd42bab31cc948a29`。

锁定 Blender 4.5.18 官方包长度、SHA、build 和 EXE 摘要全部核验后，在外置目录安装并完成转换。Windows 最终目录重命名两次失败；单次复制核验完成后安装成功，通用安装器源码恢复原样，没有提交未经故障回归的 fallback。官方 ZIP 保留在外置 `download-cache`，不需要再次下载。

完整 PNG GLB 为 29,969,512 字节，保留在本机 `C:/Users/Administrator/.codex/tools/scene-editor/rocketbox-source-0943055d/converted`，连同原 FBX/全部原 TGA 和完整 `.blend` 不纳入运行包。最终网页候选仅对两张不透明底色色贴图作 **2048×2048 JPEG quality 88 有损编码**；另外五张 normal/specular/alpha 贴图保持原分辨率，经无损 PNG 优化后逐图 decoded RGBA SHA 与转换前相等。未删贴图、未降网格或骨骼、未改变缩放/原点。报告不能把两个 JPEG 声称为像素无损。

候选位于 `web/public/models/source-catalog/rocketbox-adult/rocketbox-male-adult-01.glb`，16,776,588 字节，SHA 为 `8dff04f8167be9f51d2f3f1103e3329a327a95d15512282186067fc266d38b08`，没有提高 16 MiB 上限。平台 GLB 校验通过：1 个网格、3 个材质 primitive。Blender 独立读回保留 80 根骨骼，原 FBX 与最终 GLB 的 AABB 最大误差约 1.1×10⁻⁶ 源坐标单位；导入器临时 Icosphere 骨骼显示辅助物不属于 GLB，不计入 payload 边界。Three.js 独立读回确认三片蒙皮 primitive、80 根骨骼及完整材质引用。没有动画或运行状态被伪造。

复现脚本在 `model-sources/rocketbox/`，完整来源及编码、Blender、Three 报告在候选目录。网页视觉效果由实际浏览器另验，骨骼可读不代表已完成 CARLA 行人骨架适配。

## 原创交通灯工程模型候选

另按本轮授权创建完整工程模型，替代将 Kenney 低多边形示例当作最终模型的做法。模型有金属支柱/底座、螺母、黑色灯头/背板、三个独立透镜与环形纹理、密封圈、曲面遮阳罩和 PBR 材质；没有借用第三方网格或纹理。

`aw-hil-traffic-light-design.glb` 为 1,025,272 字节，SHA `55f7bbe4b85c8df78d611bdd03ab6a5a6c5e088e91557f765ed784016e0465c2`。平台校验及 Three 独立读取通过：52 个网格、30,171 个顶点、24,932 个三角形、6 项材质及三个独立透镜。完整生成脚本与 `.blend` 位于 `model-sources/traffic-light/`，参数和来源说明随网页候选保存。

4.2 m 支柱等数字是本项目选择并在脚本明确记录的**工程设计值**，不是实测设备尺寸或认证参数。三色透镜保持未点亮材质，没有信号控制器或真实运行结论。模型属于本项目原创设计，使用和分发按项目资产规则，不擅自声称第三方宽松授权。两类新候选均未自动登记、未写入生产资产库，蓝图、物理碰撞和引擎适配待独立审核，生产验收仍未通过。
