# 阶段5：建模与 Actor 资产闭环事实审计

2026-12-22，阶段4提交`31aabe6`后只读审计。本文登记现状、真实缺口和最小落点；未修改 Blender、资产、运行时或道路源码，未进入实现。`productionAccepted=false`。

## 已有实现

| 环节 | 文件/函数 | 实际行为与边界 |
|---|---|---|
| Blender工具锁定 | `tools/blender/blender-lock.json`、`upstream-lock.json`；审计基线 `api/app/blender_pipeline.py:47 blender_executable` | 锁定 Blender 4.5.18 LTS Windows x64，archive SHA `a3071355…a6c34`，可执行摘要 `8959b980…4254f`。本机已有仓外锁定便携版，96,115,160字节、SHA精确一致；哈希通过后真实版本探针确认4.5.18 LTS、build `4b433dc91dcc`。仅当前环境变量未设置，不能据此推断工具不存在或需要重新选型。 |
| 制作授权/有界进程 | `api/app/blender_routes.py:authorise, process, wait_worker` | 复用平台 `/actor-assets/authoring-access` 权限；唯一用户、无重定向、单槽、16MiB输入/64MiB候选包、总时限300s、客户端断连/取消/超时回收作业树及临时目录。工具没有安装时不会伪造成功。 |
| 无头制作 | `api/app/blender_pipeline.py:export, validate_package, package_candidate`；`tools/blender/run.py, preparation.py, geometry.py, materials.py, rigging.py, export_pipeline.py` | GLB/FBX输入进入锁定工具；profile限制车辆四轮/车门/盖件、行人163骨架/蒙皮、交通灯三独立材质（规则在profile与Blender脚本）。报告/清单绑定源SHA、profile SHA、尺寸、碰撞、产物、许可和`engineVerified=false/productionAccepted=false`；ZIP固定四成员并复算SHA/CRC。 |
| 三类profile/许可 | `tools/blender/profiles/{vehicle,pedestrian,traffic-light}.json` | vehicle: CarConcept，CC-BY-4.0，source SHA `c2720980…8966b`；pedestrian: MakeHuman资产数据，CC0-1.0，source SHA `0de6587a…b46b7`；traffic-light: Signalrenders，CC-BY-4.0，source SHA `a86d844e…bb592`。仓外三件真实原件逐字节SHA均与当前profile一致，v13历史Blender报告/产物重新摘要复核全部一致；历史报告不是本阶段重新执行或人工质量审核。 |
| 候选登记 | `api/app/blender_pipeline.py:register_candidate`；`api/app/asset_routes.py:create_asset_router` | 登记前完整读回原GLB/候选ZIP、平台写回后精确版本GET及原件/包字节再核对；未知结果不重发。平台唯一资源库、版本CAS、退役/历史引用保护、许可证/尺寸/碰撞/只读动力学字段由asset routes/平台资源注册守卫承担。 |
| Web资产库 | `web/src/AssetLibrary.vue`、`assetTypes.ts` | 支持列表/版本、GLB上传、Blender候选包登记、许可全文读回、坐标审核、精确包下载、更新/退役确认；页面明确“制作包候选，仍待CARLA导入核验”“登记资料，待引擎验证”。缺包、退役、`placementReady=false`不可添加场景。 |
| 人工坐标审核 | `web/src/AssetFrameReview.vue`、`api/app/asset_frames.py` | 人工必须声明GLB/碰撞前向、上向、原点和依据并勾选“尚未经引擎验证”；平台写成新资产版本并独立读回。Blender制作包的坐标由`derive_frame`从报告/包派生且人工不可覆盖；坐标数学检查不是CARLA位姿回读。 |
| 场景引用保护 | `web/src/sceneComposer.ts`、`sceneDocument.ts`、`assetTypes.ts` | 只接受精确assetId+version、种类/蓝图/坐标/制作包可用版本；复制/换绑/保存前保持资产身份；平台场景/历史/任务引用扫描保护退役。预览层没有第二资产库，也不将Three对象当真相。 |

## 真实阻塞与缺口

**P5-A 本阶段尚未重新执行真实制作（审计时点）。** `SCENE_EDITOR_BLENDER`未设置，但本机已有锁定工具、三件profile精确匹配原件及真实v13历史报告。工具SHA通过后已执行`--version`探针，证据为`evidence/production-completion/stage5/existing-blender-version.txt`；逐文件摘要及来源见`existing-assets-inspection.json`。v13报告的全部工具脚本/profile摘要与审计基线一致，产物长度/SHA复核均通过。最小落点为在隔离目录使用既有工具/原件重新执行三profile，保留report、manifest、ZIP摘要和负例；不需安装下载、改版本或重新选择许可证。未配置运行环境时接口继续明确未接入。

**P5-B “人工审核门禁”目前是坐标审核，不是候选模型质量审核。** `validate_package`只核报告中`status=passed`、源/profile/许可/尺寸/碰撞/产物和两个真实性布尔值；没有独立的人工`reviewState/approvedBy/approvedAt/evidenceSha256`或针对分件、材质、碰撞、骨骼的人工签核实体。`AssetFrameReview`要求人工坐标依据，但有制作包时只读派生坐标，不能表达“模型质量审核已批准”。最小落点须先冻结人工门禁字段和审核者来源；不可把自动Blender报告或勾选坐标审核冒充完整人工审批。

**P5-C CARLA/UE导入、蓝图生成和碰撞/物理回读没有实现。** `ActorAsset.engineVerified`恒为false，资产页面和制作包均明确待引擎验证；`blender_pipeline.register_candidate`只写主平台唯一资产库，不调用CARLA、不创建蓝图、不读取包围盒/碰撞/物理。阶段3 authoring run虽有`engineAssetBinding`审核元数据，但不是GLB制作包已烘焙到CARLA的证据。最小落点必须在阶段5或后续CARLA窗口单列：精确资产版本→目标CARLA蓝图/生成→原生Actor尺寸/碰撞/物理回读→清理，失败不得将`engineVerified`改真。

**P5-D 蓝图标识仍由登记表单填写/平台回执保存。** `VehicleActorDialog.vue`允许输入“来自实际 CARLA 蓝图库，不能凭空填写”的`blueprintId`，但没有实时蓝图库查询或CARLA枚举回读；`asset_routes.py`只核契约格式及版本身份。车辆动力学只支持已有Model3/Patrol资源档案，其他蓝图由`vehicle_dynamics_routes.py`拒绝；行人和交通灯没有等价原生蓝图存在性检查。最小落点是接入正式CARLA资产核验时将蓝图枚举/目标版本/尺寸绑定，当前继续显示待引擎核验并拒绝宣称可用。

**P5-E 候选ZIP中的FBX/PBR映射不是UE/CARLA生效证据。** 契约允许`requiresShaderMapping=true`并明确材质通道需要UE导入器映射；前端只展示包/许可和完整性，未进入Unreal工程，也没有材质/碰撞/Physics Asset回读。不得把`candidate.glb`浏览预览、FBX存在或GLTF材质报告当作UE PBR/蓝图成功。

**P5-F 真实历史样本存在，但本阶段全链门禁尚未闭合。** v13结果记录车辆97网格/213347三角面/11图像/42材质绑定、行人6网格/29726三角面/6图像、交通灯7网格/3135三角面/6图像，并有GLB、FBX、清单、报告和真实Blender日志，产物摘要复核一致；25项历史负例有通过记录。`test_blender_pipeline.py`的`package_fixture`及Web夹具仍只是协议测试，不能替代真实制作。历史自动报告、坐标检查及浏览器预览不能替代当前重新执行、独立人工质量门禁或CARLA生成回读。

## 既有真实工具与原件（只读核验）

工具根目录为`C:\Users\abc\.codex\scene-authoring-program\tools`。Blender位于`blender-4.5.18-windows-x64\blender.exe`，完整SHA为`8959b9801e03f57181df777b851119c82259820bc765e43754bffb0468b4254f`。原件分别为：

| 类型 | 根目录下路径 | 字节数 | SHA-256 |
|---|---|---:|---|
| 车辆 | `study\car\CarConcept.glb` | 11778688 | `c272098089d78c5cd9fd9f24ff50ee8acf8d932c55f2d55fc10adb6c8998966b` |
| 行人 | `stage4\neutral-rgb\pedestrian.fbx` | 14291180 | `0de6587a9c1225c19ac17253687def1cdd58b1b24c3b8e2f6f31a008277b46b7` |
| 交通灯 | `study\signal\EOI8.glb` | 3596824 | `a86d844e21f31c67bfcccf8d3d7d42d7dd2c35d903f093ce33e473c312cbb592` |

历史报告位于`stage4\v13\{kind}\report.json`。`study\license-provenance.json`与来源许可原件存在：CarConcept保留CC-BY署名并单列Khronos/3D Commerce商标限制；MakeHuman仅资产数据CC0、软件AGPL不混称CC0，服饰图案已中性化；Signalrenders保留CC-BY署名、链接和变更说明。Blender工具许可证GPL-3.0-or-later与模型许可分开。

## 最小实施与验收落点（待主代理冻结）

1. 先在隔离制作机配置锁定 Blender 4.5.18，执行三个profile并留存原件SHA、报告/清单/ZIP成员摘要、失败与清理证据；不修改在线仿真服务依赖。
2. 冻结并实现独立人工质量审核契约（模型分件、骨骼/蒙皮、碰撞、PBR/材质和坐标），审核结果与具体资产版本/候选包SHA绑定；未审核版本继续不可进正式场景。坐标审核和自动报告不能代替该门禁。
3. 在正式CARLA窗口实现精确版本蓝图存在性、Actor生成、尺寸/碰撞/物理回读和清理；每类至少一车、一行人、一交通灯留原生证据，保持`productionAccepted=false`直到用户GPU验收。
4. 保持平台唯一资源库、版本CAS、退役保护、许可证字段、四项只读动力学字段和unknown写入保护；候选包或GLB预览绝不改变`engineVerified=false`。

## 只读验证结果

- API定向 `test_blender_pipeline.py test_blender_register.py test_blender_routes.py test_asset_routes.py`：135 passed，2个既有依赖弃用警告；真实Blender未运行，环境未配置时的501门禁通过。证据：`docs/evidence/production-completion/stage5/asset-baseline.txt`。
- Web定向 `blenderAssets.test.ts assetTypes.test.ts assetFrame.test.ts assetFrameDeclaration.test.ts`：107 passed。证据：`docs/evidence/production-completion/stage5/asset-web-baseline.txt`。
- 平台既有资产/候选包回归有65项通过的历史记录；本次审计未重跑此平台集合，FBX/ZIP协议fixture不能作为真实Blender或CARLA证据。

范围外：不改runtime、道路、共享authoring contract、Three视口或阶段6整体UI。本文是实现前审计快照；后续已冻结实现与新执行证据见`stage5-implementation-scope.md`、`stage5-blender-report.md`，不可把本段的“未重新执行”沿用为后续结论。
