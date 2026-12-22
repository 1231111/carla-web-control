# 真实场景编辑实施计划

依据用户任务书 SHA256 a4e8331b7e041a08c48fbdb648d2727c92679b34dcb68ca5987c649d1b52a217。阶段 0–8 依次验收，自验通过继续。用户已授权逐阶段本地提交，最终先拉取合并再推送。Blender 选用经官方摘要核验的 4.5.18 LTS Windows 便携版，使用现有已授权车辆及许可证可核验的真实小样，不采用卡通占位资产。

## 阶段 0 基线

当前已提交基线 56db896 含此前独立模块改造。20 项 Web 测试、24 项 Python/工具测试、类型检查与构建全部通过，0 跳过。主平台 1151 项中 1148 通过、3 个既有失败，分别为 router.test.ts 两项 business-loop 菜单断言及 provenance.test.ts 的 CRLF 固定摘要。场景模块启动、独立包安装、构建和静态页面已在主仓外实际验证，见 isolation-verification.md。原始日志存于本轮证据目录，报告须引用摘要。不会修改既有失败断言或时间限制。

## 分阶段范围

| 阶段 | 目标和允许范围 | 判定 |
|---|---|---|
| 0 | docs/program.md、阶段证据、规格与进度登记 | 独立安装/构建/启动可复现，基线失败有清单 |
| 1 | api/app/documents.py、schemas.py、document_routes.py，contracts/*、对应测试；主平台 scene_models.py、native_scene_models.py 与必要的 authoring envelope 兼容测试 | 版本契约、严格中文校验、无损旧格式迁移、唯一平台存储并读回 |
| 2 | api/app/roadgen_*、tools/roadgen_*、六模板、XODR XSD、Web 道路预览数据及测试 | 六模板、左转、几何/车道/路口/摩擦完整，篡改拒绝，S1 inspect 准入 |
| 3 | api/app/assets*、contracts/assets*、Web 资产列表与模型预览、资产测试 | 真实来源和许可、版本、引用删除保护、缺失拒绝 |
| 4 | tools/blender*、api/app/blender*、小样清单和测试 | 1车/1行人/1灯的实际无头导出和校验，缺件拒绝 |
| 5 | web/src 场景文档、路网/模型画布、属性与行为编排及测试 | 保存重开字段一致、撤销重做、100 Actor 实测 |
| 6 | api/app/pipeline.py、validation/export*、工具配置、Web 状态和测试 | XOSC1.0、esmini实际输出、XODR/XOSC复读一致 |
| 7 | 模块运行适配及验证脚本；主平台/仿真服务新增独立 authoring 导入契约及必要运行接线 | 离线全过、脚本逐项PASS/FAIL，真机未跑明确未验 |
| 8 | Web 产品化、模块打包工具、部署与流程图说明、报告 | 中文、可用、截图、独立包及回滚、无新增失败 |

阶段 1 使用结构化的可选场景制作文档封套，不能将 JSON 隐藏在描述字段。原平台场景库仍是唯一权威源，历史版本不重写，原生场景保持其冻结和只读约束。对主平台任何模型扩展先写契约及测试，版本和内容摘要显式保存，不伪造已加载地图。阶段 3 资产与原件索引也通过主平台现有资源/文件接口扩展，禁止另建权威场景库。

所有阶段仅允许上述功能直接相关文件和 PRODUCT_SPEC.md、docs/progress.md、docs/assumptions.md、docs/requirements-matrix.md。新增准确文件列表在每阶段报告登记，超出预期先说明理由。运行工具和新大型二进制位于模块之外，不进 Git。已有受版本管理素材迁移保留 blob 和许可，不重复制造来源。

阶段 1 兼容接线补登记：api/app/main.py；tools/publish-contract.py；contracts/platform-v1.manifest.json；主平台 app/authoring_schema_v1.py、authoring_document_v1.py、authoring_access.py、main.py、execution_preflight.py、scene_models.py；test_authoring_contract.py；release.json；根 .gitattributes。原因是平台须独立验证完整契约、持久化并原子拒绝过期写入，防止模块只能保存在档案而丢字段；运行入口禁止未接入编排被旧投影冒充执行。发布快照由唯一模块契约机械生成且逐摘要校验，人工不双写逻辑。未修改原生冻结/租约/动力学实现。

生产验收始终 false，CARLA 1.0/UE5.8 与 0.9.16 的兼容分别取证。世界写者、租约、身份、代次、停止与清理规则继续生效。

阶段 3 根因收敛补登记（前序门禁仍未通过）：主平台 app/actor_assets.py、actor_asset_files.py、main.py、management_store.py；test_actor_assets.py、test_actor_asset_integration.py、test_authoring_contract.py；模块 api/app/asset_routes.py、test_asset_routes.py；contracts/actor-asset-v1.md；web/src/AssetLibrary.vue、AssetPreview.vue、assetTypes.ts、assetPreviewModel.ts 及对应测试。管理存储只增加替换前 flush/fsync，保证原子发布前文件内容已刷盘，故障测试核对旧记录不变；不据此宣称断电或存储设备可靠性通过。场景写端必须验证资产精确版本与原件，原契约测试补真实三角形 GLB 登记 fixture，不改原判据。资产数据、历史和原件只有平台一份，通用资源接口禁止旁路，必需审计失败返回结果未知。未达门禁不继续画布/运行接入。

阶段 3 部署补登记：services/platform-api/Dockerfile、run.sh、deploy/windows/platform_services.py 显式指定单 worker；平台文件 JSON 的条件写入依赖唯一管理进程，必须阻止 WEB_CONCURRENCY 环境变量隐式启用多 worker。此修改不变更端口、控制语义或存储位置，多节点管理写入仍未接入。

阶段 3 最终补登记：services/platform-api/test_actor_asset_restart.py、模块 api/app/main.py 的契约发现端点和 evidence/stage3-*。真实两次进程重启核验版本与字节；原子创建拒绝覆盖加载器无法读取的损坏资源。场景库原有仅标签/归档的管理更新不改绑定且保留原语义，精确资产准入在创建/导入/快照更新/发布时执行。

阶段 4 收敛预登记：tools/blender/run.py、export_pipeline.py、geometry.py、rigging.py、materials.py、fbx_materials.py、gltf_materials.py、preparation.py、blender-lock.json、profiles/*.json；api/app/blender_pipeline.py、blender_routes.py、main.py，test_blender_pipeline.py、test_blender_register.py、test_blender_routes.py；Web BlenderAssetDialog.vue、blenderAssets.ts及对应测试，AssetLibrary.vue仅新增制作入口并复用既有登记弹窗；tools/editor.py完整收录工具，部署启动配置与README明确便携工具挂载。平台app/actor_assets.py只补authoring-access复用既有写权限、test_actor_assets.py补对应契约测试。拒绝执行客户端路径或脚本，只接受部署profile与匹配原件；制作输出为候选，四成员包和产物均核验，三样本真复读与真实平台登记分别留证。未知许可图案先中和并记录，不入库未经核实图案；FBX附加材质通道需后续UE映射时必须明确待接入，不宣称CARLA导入通过。未达门禁不继续阶段5。

阶段 4 完整制品留存补登记：平台 app/actor_asset_bundles.py、actor_asset_files.py、actor_assets.py、main.py、test_actor_asset_bundles.py；模块api/app/asset_routes.py及对应测试、contracts/blender-authoring-v1.md；Web AssetPreview.vue/assetPreviewModel.ts复用候选只读预览，assetTypes.ts保留并提交可选包引用。原因是仅保存GLB会使临时作业的FBX/清单/报告失去权威回读来源。ActorAsset/1领域模型不变，资源存储包装及版本历史增加可选productionBundle；登记请求可选bundleSha256，平台独立核验固定四成员ZIP、成员字节/CRC/SHA及报告/清单交叉绑定。完整包仍在平台同一资产文件存储层，禁止第二资产库。

阶段 4 实物缺口收敛补登记：tools/blender/frames.py及三份profile的坐标审核与报告/清单框架，保持三样本GLB逐字节不变；actor_asset_files.py/test_actor_assets.py正式支持经过schema与实际UV引用校验的KHR_texture_transform，未知required扩展仍拒绝。4M解码/逻辑声明预算不变，修正首次索引重复计费；文件结构证据使用实例级有界LRU复用，每次读原件仍全量读盘、重算SHA，进程重启全验，不缓存字节或持久化结论。原因是实物分别暴露422、双计费拒绝和15秒复合调用超时；原失败证据保留，不改时限、不扩大队列、不降画质、不减少读回。

阶段 4 持久化失败分类补登记：平台app/management_store.py及test_actor_asset_cache.py。首次原子发布成功后清理/落盘回读失败，不得谎称未写入；资产路由转结果未知并保留已发布文件。写后包失效同样返回未知，不能只检查GLB可用就确认完整制品。LRU11项故障/并发/淘汰测试及已发布后异常测试覆盖这一故障类，不改变非资产业务流程。

阶段 4 回滚根因补登记：tools/editor.py、tests/test_editor_tools.py与README。实际S4→S3回滚被新增COMMON项错误阻断，已登记原失败。仅对active.json已锁定SHA的历史清单，回退时验证原清单及全部文件，不套用新版新增工具集合；新包verify/提取/首次activate仍要求当前完整13件工具。旧manifest或任一旧文件变动必须拒绝且不改切换指针；不会执行未信任的历史校验脚本，不倒退权威存储。

阶段 2 页面/交付补登记：web/src/roadRendering.ts、roadRendering.test.ts、RoadStudio.vue、RoadViewport.vue、roads.ts、roads.test.ts；api/app/main.py、site.py、test_site.py；tools/editor.py、tests/test_editor_tools.py；deploy/Dockerfile、docker-compose.yml；README.md。用于真实几何预览、导入字节保真、异步回执与当前产物严格关联、模板/外部原件模式分离及工具源码进入两类制品。最终截图来自隔离真实模块服务和实际 roadgen 产物，不连接现场 CARLA。


2026-12-23实际入口修复补登记：模块`api/app/editor_session.py`、`web/src/EditorIdentityGate.vue`、`editorIdentity.ts`及装配；平台`app/scene_identity.py`及main路由；模块`SourceModelLibrary.vue`、`sourceModels.ts`、`web/public/models/source-catalog/*`、资产库来源入口；编排聚焦与显式版本替换。原因是实际8010旧版、身份断链使资产401，源模型在别机报告并未部署到本机。沿用既有平台身份验证器及唯一资产库，来源目录只读且登记需原权限。完整天气定义只投影到authoringDocument，避免泄漏旧快照字段导致保存400。边界/验证见本轮报告；CARLA及生产门禁不变。

原创交通灯`model-sources/traffic-light/`和MIT Rocketbox转换`model-sources/rocketbox/`随源码包交付，运行包只含GLB和完整许可/原件来源/报告；不将原始大型FBX/TGA工具库或Blender程序打入仓库。来源目录主入口使用写实成人和详细灯具，先前骨骼/低多边形示例仅保留来源记录，不替代最终模型。
