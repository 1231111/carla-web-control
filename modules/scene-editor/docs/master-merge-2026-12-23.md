# 场景分支合并master（2026-12-23）

用户明确要求直接合并主线。master从25cc687快进到远程40cd136，再合并e36bf72，保留双方历史，不强制覆盖。

- 默认`/compose`保留主线完整编排、道路库/摩擦派生、原生/旧档案迁移、有界事务、离开保护、instancing和frame/placement/bundle审核。
- `/compose-standard`保留完整标准定义、保存/发布/历史恢复、精确版本替换、预检与真实esmini制作包。入口互链，renderer复用主线assetFrame/actorWorld及证据门禁。
- 主线既有`/api/v1/scene-export`及`scene-import`合同保留；新增完整制作包服务位于`/api/v1/scene-editor/exports`，实现按文件分离，测试patch跟随模块迁移，未改功能断言。
- 模型来源/只读预览、会话身份、跨标签身份固定、车辆标准定义与主线事务向导一并保留。未接入资产原生物理不放行运行。
- 标准环境仅在完整制作封套持久化；主线asset_frames和road_material_binding快照保留，发布合同机械重发校验通过。

验证：Web411项、类型检查、生产构建通过；模块API375项、追加身份/旧导出导入36项、静态入口3项通过；主平台相关80项及110子断言通过。差异与冲突标记检查通过。保留既有大chunk警告，不以软件验证代替CARLA或生产签收。

本次Git合并不重载现场。8010继续已验证的独立制品，CARLA/仿真网关未变；本机凭据启用另行验证。第三方原始许可空白保持原件，Git仅对精确来源许可路径配置相应whitespace属性。


## 同步远程307885d的第二轮合并

首次推送遇master已新增7个提交而被拒；已拉取307885d并合并，保留权威不可变版本导出、3.13.0工具进程/作业锁、正式运行软件链、分段道路、资产质量审核和新版导出对话框。补充standardDefinition字段保持独立可选合同，不替换openScenario/nativeWeather；旧3.9.0制作包验证器使用独立锁和专用路径配置，不混用3.13.0证据。

最终前端711项、类型和构建通过。平台相关111项及140子断言通过，2项失败与远程已有platform-contract-after-publish/platform-baseline-recheck记录完全同源（Mock无法await和无效authoringPlan导致旧测试额外失败），未修改判据掩盖。模块API首轮1119通过/13失败；使用Node24及已批准roadgen路径定向复验后道路11项和deadline1项恢复。剩余1项远程原样工具进程孤儿清理断言仍失败（cleanupConfirmed与存活检查不一致），未改时限/断言、不称全绿；新增两个esmini锁隔离及合同/标准定义111项通过。此问题不被Git合并掩盖，现场不部署新工具进程实现。Git合并不启动新引擎，不将软件契约和离线结果提升为CARLA现场验收。
