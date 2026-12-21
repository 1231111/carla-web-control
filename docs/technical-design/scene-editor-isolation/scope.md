# 场景模块改造实施登记

授权来源为用户确认独立模块设计后要求按开源工具选型开始改造。基线 7e1ced5，远程与本地一致。

第一阶段只做同仓独立模块。迁移 apps/scene-editor、services/scene-editor-service、deploy/scene-editor 的所有受版本管理文件到 modules/scene-editor/web、api、deploy。新增内容限定 modules/scene-editor/**。旧目录的本机依赖缓存保留，不随源码打包。

一次性主站兼容调整限定 apps/sim-workstation/src/router.ts、src/app/scene-editor-redirect.test.ts、src/app/router.test.ts 中相关兼容入口检查。主工作站公共工具只读取并封成锁定制品，不修改其源码。规格与文档更新限定 PRODUCT_SPEC.md、docs/scene-editor-module.md、docs/progress.md、docs/assumptions.md、docs/requirements-matrix.md 及本设计目录。

允许修复场景模块自身的独立安装和验证问题。既有历史测试若与已发布的道路契约不符，按实际契约保留原失败并另列兼容测试，不能通过改判定标准消除失败。

本机既有抽屉收窄修改及其 scope、progress 记录保留。不得重启、连接控制或迁移现场引擎和业务数据。productionAccepted=false。

第一阶段通过后，真实资产流程仍限定模块内部。资产制作工具采用已核实仓库版本、许可证和实际产物，记录未实测的 CARLA 版本兼容与安装条件。正式引擎运行必须使用现有主平台和仿真网关身份、租约、冻结及原生回读契约，禁止编辑服务直接绕过它们调用外部运行器控制在用世界。
