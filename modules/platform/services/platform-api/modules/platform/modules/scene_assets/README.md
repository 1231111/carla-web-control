# 场景与资产只读目录

本模块由原有8000平台宿主装配，不新增进程、数据库、资源副本或执行授权。场景和资源的写入、版本发布、权限、原始字节与运行资格仍由原模块负责。

- `GET /api/v1/scene-assets/catalog`：`aw-hil.scene-assets-catalog/1`。支持可选`source`（scenario、official-scene、resource、actor-asset）、`kind`、精确`id`及`offset/limit`。`id`必须同时声明来源。最多200条一页；同源最多10000条目录，超过上限明确拒绝。不同来源同ID不合并。
- `GET /api/v1/scene-assets/resolve`：`aw-hil.scene-assets-reference/1`。必需`source/id/version`；普通场景与官方场景使用不可变版本ID，资源/ActorAsset使用精确正整数。没有隐式latest或版本缺失回退。

场景/资源端口绑定原owner发布的只读回调；官方场景保持原`management/exam/official-scenes`位置及owner/admin读取规则，目录不存在时不创建。ActorAsset调用已有registry的精确版本和public投影，资源目录排除actor-asset子类型以免重复列示。历史普通资源只返回当时保存的config/version/updatedAt，不套用当前capabilities或名称。

目录统一返回`engineVerified=false`、`productionAccepted=false`及`readiness.ready=false`，原因是`catalog-only-not-execution-preflight`。这表示目录查询不授予执行资格；不改变原始record中的来源证据或原有服务端预检。读取失败不伪装成空目录，跨源读取不返回部分成功。

只开放GET。普通已认证viewer/operator/admin可读；官方场景继续核对owner。未来消费者只持有窄只读provider，不取得runtime、registry或可写存储对象。旧写API、GT隔离、安全判卷和冻结语义不变。
