# 缺口一：公开 API 真实失败路径

本次通过正常 Redis 登录调用本机公开 HTTP API。证据原件为同目录 `gap1-live-api-failure-path.json`，其中不含凭据或会话令牌。未重启服务、未操作 CARLA、未修改历史场景、未登记替代资产或编造审核通过。`productionAccepted=false`。

## 实际目录与绑定

- 平台与场景服务登录均 HTTP 200。
- 资产目录仅有交通灯 `aw-hil-traffic-light-design`，精确版本 `1`，原件 GLB 摘要 `55f7bbe4b85c8df78d611bdd03ab6a5a6c5e088e91557f765ed784016e0465c2`。放置坐标声明已登记，`engineVerified=false`，无原生蓝图、原生绑定、内容包资格或质量评审。车辆资产数量为零。
- 真实已保存道路目录和绑定读取均 HTTP 200。绑定原件摘要为 `3dd7e9d24ce36aa3915b4c9d4682232b90686791592f885ef469292ab858075d`；请求直接使用服务返回的道路引用，未捏造道路摩擦值或生成新道路。
- 五个既有场景均为历史或原生只读记录，当前没有完整制作文档；被测对象目录为空。

## 新场景保存失败

以本轮新名称“四门禁核验-真实未验证交通灯-20261226”，使用上述真实道路与真实交通灯精确资产引用，分别调用：

1. `POST /api/v1/scene-editor/documents/validate`：HTTP 422。
2. `POST /api/v1/scene-editor/documents`：HTTP 422。

两次均返回字段 `document`、原因“场景必须且只能有一辆主车”、`outcomeUnknown=false`。资产目录没有车辆，不能把交通灯标为主车，不能造一个车辆资产编号，也不能用官方相似蓝图替代用户资产。因此这是本环境到达的最早真实门禁，没有继续发布不完整场景。

前后场景 ID 集合与任务 ID 集合均保持一致；没有生成新场景 ID、发布版本 ID、任务 ID 或 Run ID。

## 已有历史版本预检

浏览器可选择的既有记录为 `City Intersection Cruise`：

- 场景 ID：`8816be46-c978-52d7-9afa-9a48a9d7f58a`。
- 精确版本：`e7fd6610-bac9-4b40-903e-67c8e0fd230a`。
- 公开预检：`GET /api/v1/exam/scenarios/8816be46-c978-52d7-9afa-9a48a9d7f58a/versions/e7fd6610-bac9-4b40-903e-67c8e0fd230a/preflight`。
- HTTP 200，合同 `aw-hil.scene-execution-readiness/1`，`readyToFreeze=false`，阻断码 `authoring_document_missing`，并附下一步说明。

该结果证明历史不完整版本不能通过正式任务预检。它不等于“完整制作场景绑定未验证资产”已完成公开 API 冻结验收。

## 尚未闭合

没有新制作场景可供发布，也没有真实被测对象可供冻结，因此未发送依赖这些前提的正式任务冻结请求。未完成新场景保存→发布→任务冻结→真实 CARLA 正式 Run→评价归档回放的正向链路；未把单元测试、隔离夹具或历史预检当作正式 Run 证据。需要先有真实登记且资格可核验的车辆资产、原生执行资产及被测对象；内容包制作与新建模仍在本轮排除范围内。

## 会话清理

两服务 `DELETE` 会话接口均 HTTP 200。平台令牌撤销后，再读取会话为 HTTP 401。所有会话在探测脚本 `finally` 中清理，未保留活动探测会话。
