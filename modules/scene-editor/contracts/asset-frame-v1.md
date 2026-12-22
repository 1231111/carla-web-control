# Actor 坐标版本包装 /1

ActorAsset/1领域模型不变。资产版本包装新增可选frameDeclaration；SceneDocument/1仍只引用assetId+assetVersion，不复制第二份模型状态。声明缺失时原资产/旧场景可只读查看，但新摆放和制作场景写入拒绝猜朝向。

schemaVersion为aw-hil.actor-frame/1，glbSha256精确绑定当前版本原件，unit=m，handedness=right，engineVerified恒false。glb与collision分别含forward/left/up/origin四个有限三元向量；前三轴正交单位基，left=up×forward，原点显式而非自动居中。source包含method(blender-profile/manual-review)、非空reference及可选evidenceSha256。recordedBy/recordedAt只能由平台写入，客户端不得伪报。

有完整S4制作包时，平台每次读盘+SHA后从包内profile绑定的coordinateFrame派生GLB和Blender碰撞两套基，source绑定精确包摘要及report.json；旧资产包读取派生不回写历史。不能用人工声明覆盖制作包轴或来源，缺包/坏包不能继续摆放。非Blender资产由审核者明确选择模型与碰撞各自前/上向和原点、提供依据，登记新版本并审计；没有依据就保留待审核，不能按长宽或模型名猜。

登记POST或更新PUT的同一资产请求可选frameDeclaration，仍带expectedVersion和已核验原件。同GLB未显式改声明时可保留旧坐标；换GLB不继承旧坐标，必须显式审核或从新制作包派生。完整历史保留，精确版本GET返回该版声明。客户端写后独立GET核字段、GLB字节和SHA，未知结果不重发。

坐标实现归modules/scene-editor/api/app/asset_frames.py，主平台actor_asset_frames.py由publish-contract.py机械发布，manifest逐SHA检查，不人工维护第二实现。Web纯校验器用于入口拒绝和类型化状态，不依赖Three；渲染使用公共已验证声明，将GLB局部→Actor前/左/上→ENU位姿→Three统一矩阵转换。碰撞中心经独立collision基，不能直接把x/y/z当ENU。人工审核和坐标数学验证均不代表CARLA原生位姿/物理回读。
