# 阶段 3 收敛：Actor 资产管理

软件门禁已通过，允许继续复验阶段 4。沿用用户任务书“与基线比较、新增失败为零”的口径；主平台全量并未全部通过。`productionAccepted=false`，本次没有连接现场 CARLA、修改动力学或评价招标性能。

## 完成与数据边界

资产的唯一权威记录仍在平台 `resources` 集合。每个资产编号从版本 1 开始、递增一版、带 expectedVersion；全部历史保留，实测从 1 更新到 22 后仍可读第 1 版。Windows 安全文件名由资产编号摘要确定。精确版本原件路径绑定该版 SHA；缺失、篡改、非法网格均拒绝，不采用任意 URL 或占位模型。

GLB 必须自包含，真实网格、accessor/BIN 边界、节点/骨骼/动画/材质引用、索引和有限浮点均校验；字节与解析工作有明确上限。请求接收与上游调用有总时限，不重试、不跟随重定向。写入为 copy-on-write，原件 flush/fsync 后不可覆盖发布；记录先 flush/fsync，再原子替换，首次创建不可覆盖已有文件。因此加载器跳过的损坏档案也不能被同编号重绑覆盖。此保证不等于设备断电耐久性已验。

身份、权限及必需审计复用平台服务。没有身份、重复头、非法角色拒绝。数据已落盘而审计/回执未确认时返回结果未知，保留已写数据，禁止自动重发。通用资源接口不能绕过专用版本与引用保护。当前/全部发布场景中的静态灯与障碍物也保护资产，有引用不能退役。创建、导入、快照更新、发布验证精确资产版本、种类、蓝图及原件；仅标签/归档等管理更新保留原流程，不改变绑定。

文件 JSON 的管理写入依赖唯一进程，Windows、Docker、run.sh 三入口已显式指定 workers=1。没有实现多写入者或多节点管理服务，不以文档承诺代替分布式事务。

Web 已有中文登记弹窗、文件上传、许可证/来源、四项只读参数、新版本、历史选择与退役。每次写后单独 GET 读回文档及原件，逐字节与 SHA 核对。列表/详情/模型请求有取消、代次守卫、类型/ETag/限额/摘要核验；迟到模型和共享 GPU 资源释放。`available` 只表示原件完整且未退役，蓝图及引擎状态明确待验证。

## 验证

| 范围 | 实际结果与证据 |
|---|---|
| 独立候选树后端/工具全量 | 139 通过，0 跳过；[输出](evidence/stage3-candidate-api-final.txt) |
| 独立候选树 Web 全量 | 61 通过，0 跳过；[输出](evidence/stage3-candidate-web.txt) |
| 独立候选树类型检查/构建 | 通过；[构建](evidence/stage3-candidate-build.txt)，保留既有大 chunk 警告 |
| 平台资产单元/HTTP故障 | 29 项覆盖文件、版本、持久化/审计失败、权限、非法结构、限额/超时，纳入全量 |
| 场景写端和 fsync | 原制作契约及实际 HTTP 精确引用/丢件/历史静态引用/损坏身份保护，纳入全量 |
| 真实进程重启 | 两次 uvicorn、同一隔离数据目录；第 1/2 版与两份原件完整保留、坏档案新建409且旧字节不变；[独立证据](evidence/stage3-process-restart.json) |
| 场景网关 | 41 项契约/故障，最终 discovery+assets 定向 46 项通过；[输出](evidence/stage3-discovery-assets.txt) |
| 真实模型浏览器 | CarConcept 11,778,688 字节，页面上传→v1→v2→不可变v1，1920×1080/640无横向溢出或脚本错误；[结果](evidence/stage3-browser-results.json) |
| 主平台后端全量 | 842 项，13 个既有失败断言、1 个既有导入错误，0 跳过；[最终输出](evidence/stage3-platform-regression.txt) |
| 主平台 Web 全量/构建 | 1151 项：1148通过、原有3项失败；类型/构建通过；[测试](evidence/stage3-platform-web-full.txt)、[构建](evidence/stage3-platform-web-build.txt) |
| Windows 启动单元测试 | 9 项通过；三入口明确单 worker，不修改端口 |

独立候选树以 `25cc687` 的完整源码为底，只覆盖本阶段登记文件；没有带入未验阶段 4/5 的本地改动。模块 Web 61 与工作区 62 的差别是工作区尚有阶段 5 测试检查点，后者不计本阶段证据。依赖从锁文件在候选树 npm ci 安装，后端使用已锁定的独立模块测试环境。

失败没有删除或改断言。后端 13 个既有失败断言为管理计划 expected 字段 1、交通评估 1、Windows loadavg 11（包含子例）；业务闭环测试因环境缺 httpx2 导入失败，旧基线已复现，参见阶段 1 baseline 证据。前端为 router 两条旧业务导航与 provenance 的 CRLF 摘要。一次中间全量另有 evaluation 测试启动时非 JSON 健康回执，保留 [原日志](evidence/stage3-platform-final.txt)；未修改测试，独立 6 项复验及最终完整 842 项中均未复现，原因未证实，登记为启动测试间歇风险，不能抹去。

截图：[登记弹窗](evidence/stage3-browser-registration.png)、[真实模型](evidence/stage3-browser-preview-1920.png)、[历史第1版](evidence/stage3-browser-history-v1.png)、[窄屏](evidence/stage3-browser-preview-640.png)。模型来源、作者和 CC BY 4.0 条款在页面显示，蓝图字段为 unverified.carconcept，未称其为真实 CARLA 蓝图。

## 改动与回退

预登记见 program.md。准确实现文件：平台 app/actor_assets.py、actor_asset_files.py、main.py、management_store.py，test_actor_assets.py、test_authoring_contract.py、test_actor_asset_integration.py、test_actor_asset_restart.py；平台 Dockerfile、run.sh，deploy/windows/platform_services.py；模块 api/app/asset_routes.py、main.py、test_asset_routes.py；contracts/actor-asset-v1.md；Web AssetLibrary.vue、AssetPreview.vue、assetTypes.ts、assetTypes.test.ts、assetPreviewModel.ts；本报告、规格/进度/追踪及 evidence/stage3-*。没有修改场景文档模型、Run、租约、动力学、云控或业务闭环。

生产未切换，无现场数据需要倒回。若新资产入口故障：停止独立编辑器服务/关闭入口，保留当前权威平台及全部资源/原件，使用既有场景入口；不得将平台降到不识别新资产记录的旧版本，更不得恢复旧数据覆盖新版本。完整制品的发布和回滚演练仍属阶段 8，本阶段不宣称已完成部署回滚。

未验：CARLA 蓝图存在性、模型物理材质/碰撞及运行回读；Blender 分件/绑骨导出登记全链；跨机认证部署、断电耐久性、集群性能和生产签收。阶段 4 仍须独立通过，阶段 5 保持暂停。
