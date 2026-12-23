# 场景分支合并master（2026-12-23）

用户明确要求直接合并主线。master从25cc687快进到远程40cd136，再合并e36bf72，保留双方历史，不强制覆盖。

- 默认`/compose`保留主线完整编排、道路库/摩擦派生、原生/旧档案迁移、有界事务、离开保护、instancing和frame/placement/bundle审核。
- `/compose-standard`保留完整标准定义、保存/发布/历史恢复、精确版本替换、预检与真实esmini制作包。入口互链，renderer复用主线assetFrame/actorWorld及证据门禁。
- 主线既有`/api/v1/scene-export`及`scene-import`合同保留；新增完整制作包服务位于`/api/v1/scene-editor/exports`，实现按文件分离，测试patch跟随模块迁移，未改功能断言。
- 模型来源/只读预览、会话身份、跨标签身份固定、车辆标准定义与主线事务向导一并保留。未接入资产原生物理不放行运行。
- 标准环境仅在完整制作封套持久化；主线asset_frames和road_material_binding快照保留，发布合同机械重发校验通过。

验证：Web411项、类型检查、生产构建通过；模块API375项、追加身份/旧导出导入36项、静态入口3项通过；主平台相关80项及110子断言通过。差异与冲突标记检查通过。保留既有大chunk警告，不以软件验证代替CARLA或生产签收。

本次Git合并不重载现场。8010继续已验证的独立制品，CARLA/仿真网关未变；本机凭据启用另行验证。第三方原始许可空白保持原件，Git仅对精确来源许可路径配置相应whitespace属性。
