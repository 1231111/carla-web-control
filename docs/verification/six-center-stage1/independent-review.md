# 阶段 1 独立静态审查

本审查由质量代理完成，未修改业务实现。范围为 `scene_assets` 后端目录及公共读取 ports、建模任务绑定迁入 tasks、动力学报告查询迁入 evaluation；并反馈前端新目录联动问题。不是普通用户真实登录、服务端热加载、页面或真实 Run 验收。

## 已核对

- 新目录仅 GET，明确 viewer/operator/admin 三种读取角色，认证先于 provider 调用；query 名称及重复项被拒绝。来源、原始 ID、精确版本是联合引用，不采用“找不到就最新版本”。
- 正式场景仍经过原 `OfficialScenes.get()` 的 owner 校验，原始版本合同、摘要校验保留。普通场景和资源仍保持原平台共享读取边界，没有在本阶段凭空新增 owner 过滤，也没有把其表复制成新的可写存储。
- 目录和 resolve 固定 `engineVerified=false`、`productionAccepted=false`、readiness false。registry 的原始审核/可用性字段仍从 owner 公共投影获取，目录可读不等于运行获准。
- 场景、资源和 ActorAsset 精确版本返回 detached 数据；历史资源没有混入当前版本能力字段。目录聚合没有 Run 启动、车辆控制、上传、登记或签字写入口。
- 建模草稿任务：原路由保留鉴权和有界严格解析；公共 command 把运行时 provider 限制在 tasks owner 内。对照旧实现，operation/fingerprint/owner 幂等、草稿与已有 Run 拦截、expectedUpdatedAt、场景摘要、精确资产版本、项目归属检查保留。无 await 的 audit → 存储 → 内存顺序及存储 unknown 响应保持。
- 动力学查询：新公共 query 接收窄只读 callbacks，不持有完整 runtime；fleet → 同 Run replay → evaluation 的选择次序保持。旧 HTTP 适配函数保留，不让资源定义模块拥有评分证据。直接返回的历史报告增加 deepcopy，避免调用方改写原记录。

独立执行两处迁移的 8 项契约测试通过。完整环境和命令见 `quality-baseline.md`。原有后端模块边界脚本通过，早前scoped lint为47文件；最终复核为49份新改源码通过，见quality-gate.json，不是全库800/80或全前端公共边界通过。

## 审查中已反馈并修正的问题

- 前端新场景资产页生成的 editorPage 没有原消费者，ActorAsset 使用了与编辑器实际不符的 assetVersion 参数；已反馈由前端 owner 修正为真实固定白名单入口和精确版本参数。
- 工作站没有消费新链接的精确场景/资源版本参数，原按钮文案会制造已绑定错觉；已反馈调整为手动选择核对边界。
- router/layout 测试 suite 回调超出 80 行，门禁真实拒绝；实现负责人自然拆分，未放宽阈值。
- 场景资产测试曾跨中心导入资源私有 fixture/infrastructure；集成测试已迁回资源 owner，目录中心只调用公开读取 port。

## 仍存在的限制

- 新目录分页之前仍会枚举来源目录；单源 10000 项检查发生在 provider 返回之后，ActorAsset 原 registry 可能执行同步校验。没有容量基准，不宣称大目录延迟或长期运行通过。
- 原建模绑定路由使用的运行身份方式、宿主内 provider 和共享普通资源读取是兼容保留，不表示六中心最终身份/授权重构已经完成。
- 既有宿主前端跨模块私有 store/component 导入保留为明确欠债。新增中心不可复制该做法。
- gap-2 安全观察、不可变历史、自动评分与人工验收签字权限未在本阶段改动。后者独立权限隔离仍属于后续设计/实现事项。
- 新目录静态及进程内测试不代替真实会话和服务加载；生产和物理验收状态继续为 false。
