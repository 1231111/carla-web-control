# 缺口一后端实施与软件门禁（2026-12-28）

本轮连接现有编辑器的原场景库与现有官方原生执行计划。源码门禁完成；真实 CARLA 正式 Run、普通用户浏览器及同 Run 评价/归档/回放由主代理继续现场验收。本报告不把私有软件夹具当正式运行证据，`productionAccepted=false`。

## 实施与身份

- 编辑器持有 canonical `official_scene_contract.py`；既有 publisher 发布到 platform/simulation 的版本化副本及 manifest，未另建资产/场景持久库。
- 已认证只读目录：平台 `/api/v1/resources/actor-assets/native-source`，编辑器代理 `/api/v1/scene-editor/assets/native-source`。现有 actor-assets 信封中的 `data.contractVersion=aw-hil.native-asset-catalog/1`。数据含完整真实 `source` 与全源 SHA；原生 `assetId=carla-native-<完整manifestSHA>`、版本 `1`、`assetDigest=<同SHA>`。无 GLB、外部原件、尺寸或当前实例资格声明。
- 明确原生来源 `provenance.source=carla-official-editor/1`，`sourceSha256=official_hash(完整source)`。保存/发布/预检/冻结/启动重新读源，源调用与验证处于异步 30 秒总预算；目录整体信封预算 8 MiB，数据留 64 KiB 信封空间，原 source/plan 原 4 MiB 预算保持。
- 支持具体 native vehicle/pedestrian/`static.prop.*` 和已有地图灯精确 nativeBinding；排除 `static.trigger.*`、`static.prop.mesh` 等需其他原件或写世界语义的模板。新自制资产不得使用原生命名空间，历史同名自制记录也不能授予原生资格。
- 编辑器保存/发布仍经唯一 scenario store、原 scenario ID/发布版本 ID/完整 snapshot/hash；构建运行闭包不二次发布 UUID、不填补原文摘要、路线或事件。任务 `scene.sourceKind=editor-carla-official`，运行计划沿用 `aw-hil.official-scene-plan/1`，继续原 SceneScriptRuntime 与精确 Actor 位姿/蓝图运行。
- 原生/自制可完整同文档保存发布。正式冻结自制仍逐项核真实登记/原件/坐标/质量/引擎包资格，未合格灯返回实际 `quality_review_missing` 或 engine 问题；全资格混合适配未接入仍明确阻断，不借 native 蓝图替代。
- 标线在原生/混合分流先返回 `road_marking_runtime_not_integrated`。主车 Actor 自动路线/行为/脚本与 DUT 双控制返回 `native_vut_double_control`，提示将导航显式作为任务 `route` 输入；NPC 路线/触发保持已发布原文。
- 手动天气设计允许保存，当前官方运行只回读并保留 native 默认天气。不同的手动天气正式冻结以 `native_weather_edit_not_integrated` 阻断；未新增天气写入/恢复能力。
- 历史 GET 不访问 CARLA，仍严格核原封套版本/SHA、canonical 文档、兼容投影、来源及精确引用；可读不等于当前世界可执行。旧 sealed plan 只读解释/字节不改；存量 official 记录若冒用了已注册 custom ID，新冻结和启动同样拒绝，正常旧官方标签兼容。

## 并发与完整性

保存 fresh source await 后，保留原单写进程的同步 registry/短文件门禁至内存/版本/持久化无 await 临界区。恢复后同时比较原场景 map identity 和完整原文；其他请求删除、替换对象或原地修改均 412，禁止写孤立 dict 后假成功。原件/包/质量门禁保持，未知写处理、If-Match、既有 Redis 身份和权限未弱化。

simulation 在新显式原生编辑来源下复核完整实际 source SHA（含 spawnPoints、地图灯完整目录和时长配置）；旧 sealed contract 读取不改。自然灯周期不进入 source，elapsed/state/frame 不用于来源 hash；配置时长或 world/weather/目录变化会按约束拒绝。

## 修改与验证对应

| 修改 | 验证 |
|---|---|
| 原 editor ID/version/hash → official closure，路线/script保真、同source与失败门禁 | `test_editor_native_execution.py`：私有 FastAPI/真实临时 GLB/注册表/唯一 scenario 与 task store，未启动服务/引擎 |
| 资产代理 exact catalog、认证、篡改及来源覆盖拒绝 | scene-editor `api/test_asset_routes.py`：54 passed |
| native whole-source runtime 重验与旧 sealed contract 不改 | simulation `tests/test_official_native_source.py`：17 passed |
| 既有 request budget、权限、seed/同帧冻结、状态归档、readiness、资产文件/动力学 hooks、场景写接口/序列化兼容 | 全 AW_HIL 私有目录范围批：264 passed、91 subtests；最后 identity review 追加后对应三文件 63 passed（互有重叠，不累加） |
| 发布副本/独立模块 | publisher `--check`、语法编译、scenarios/resource_library/tasks `deploy/check.py --import` 均通过；不启动服务 |

机器可读记录：[平台完整范围](gap1-backend-platform-final.xml)、[最后审查范围](gap1-backend-last-review.xml)、[编辑器代理](gap1-backend-editor.xml)、[仿真原生契约](gap1-backend-simulation.xml)。最终文件 hash 见 [源码锁定清单](gap1-backend-source-lock.json)。

## 已保留的旧失败与隔离记录

首次关联执行误包含延迟导入 `app.main` 的 dynamics Hooks，在默认目录的既有 algorithm owner lock 处被拒绝，237 passed 后 3 个环境失败；未停止现场 writer。随后全部 AW_HIL 存储目录隔离重跑，保留该 Hooks 类并全部通过。第一次私有批结束临时清理因私有 repository lease 未关闭报 Win32；后续执行显式关闭该私有 lease 后清理，最终范围无此错误。主代理独立核对原 326 个业务历史文件摘要未变。

扩大运行旧 `test_authoring_contract.py` 全文件时另有三个旧断言/夹具失败，未改断言或放宽门禁。使用本轮前真正的 platform 包 `e2570697c429ed1097210566cc5c643fa938110faa8dfea286dadfa6faf9cd82`，393 件包内容逐字节复核，业务源码全部来自该包，仅复制未修改测试及不执行的 `run.sh` 测试定位锚，全部私有目录、网关指向本机关闭端口后，同 3 node 均以同错误复现：

1. `custom` 模板已有支持，旧测试仍期待先报 `script_runtime_unverified`，实际随后报需要 OpenDRIVE。
2. `test_direct_run_without_mode_cannot_execute_compatibility_projection` 的 setup 使用同步 gateway Mock 被 await，并带空 authoringPlan，产生额外 `gateway_available/simulation_snapshot` 错误。
3. `test_initialize_rechecks_an_existing_created_run_before_lease` 同一 setup 问题。

这些失败保持为已存在的广域测试限制，不记为通过，也不在本轮改业务去迁就。对照原件：[基线来源与复制测试摘要](gap1-backend-before-source.json)、[基线失败输出](gap1-backend-before-source.txt)、[基线 JUnit](gap1-backend-before-source.xml)；本轮扩大运行失败保留于 [本轮 JUnit](gap1-backend-platform.xml)。有意义的原 Writer、序列化、envelope 与 dynamics Hooks 已纳入通过的定向范围。

## 未闭环与限制

此刻无新正式 Run ID、帧级档案或普通用户截图可由本后端实施报告授予通过；须由现场同源链逐项验收。自制内容包/原生资格、标线语义、混合原生自制适配、手动原生天气写入仍按明确门禁阻断。本轮未操作账号、凭据、CARLA 世界、服务重载或历史数据；未提交/推送。正式证据与最终签收齐全前 `productionAccepted=false`。
