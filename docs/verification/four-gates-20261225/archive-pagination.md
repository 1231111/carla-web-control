# 正式长时间线归档读取与代理期限修复

本轮四车正式 Run `0384c5f3-68b2-4ef4-9abf-936b43e6fcd7` 已封存 1600 帧；原公开 archive/replay/evaluation 均返回 503，原件仍保留在 `shared-positive-{archive,replay,evaluation}.json`。错误为 `Unexpected response type or size`：平台通过 Endpoint 一次获取整段 timeline，64MiB 上限小于本 Run 约 70.36MiB 的帧正文。不是 CARLA 运行失败，也没有修改其封存状态取得成功。`productionAccepted=false`。

## 实现

archive 服务新增只读 `aw-hil.exam-archive-manifest/1` 与 `aw-hil.exam-archive-page/1`；沿用当前 mTLS reader 资格，writer 和 sensor-only 凭据没有获得读取权限。原 freeze、append、seal、原完整 archive 接口及其记录不变。

清单包含原 seal（带逐帧 SHA）和 frozen，以原 canonical 字节计算 `sealSha256`。页请求必须带该摘要、索引 offset 与 1–32 的 limit，逐页校验相同 Run、原帧 ID/顺序/摘要、未丢失或多出文件、原 blob 字节和封存事件/incident。单帧仍为原 4MiB 上限；页正文最多约 4MiB，完整页有限 8MiB，清单有限 16MiB、索引有限 100000 帧。没有提高算法帧 256KiB 上限。

平台新增模块内 `exam_archive_reader.py` 并登记原 release 清单。现有公开完整 archive/replay/evaluation 通过相同读端按页取得并校验，传给原评价器的 timeline 和外部完整响应结构保持。聚合评价预算为 512MiB、100000 帧、120 秒循环期限加每次至多 30 秒网络期限；超限明确失败，不能声称所有 12000 帧四车任务均支持。分页面仍可独立读取，未改历史 frozen 或 seal。

公开分页接口在登录及 Run 所有者校验后调用独立 reader：

- `GET /api/v1/exam/runs/{runId}/archive/manifest`。
- `GET /api/v1/exam/runs/{runId}/archive/frames?sealSha256={manifest.sealSha256}&offset=0&limit=32`。

普通用户原“归档 / 回放索引”按钮现在取得清单及首 8 帧，上一页/下一页保持同封存并显示当前范围/总帧数，不把部分页伪装完整时间线。Run 输入变化同步清空旧状态；迟到响应、错 Run/封存/游标拒绝。保留同时新增的判卷摘要、失败/证据不足呈现和旧证据迟到保护。评价仍走原接口，客户端有限 180 秒。

## 代理实测发现与修复

后端实际读回评价约 29 秒，5173 原 `managementProxy` 只有 12 秒，因而继续报 `management_service_unavailable`。初次以 proxyReq socket hook 改期限的软件断言通过，但真实代理仍在 12 秒中断，已撤回该方式；没有将其描述为成功。

最终在现 Vite 两份配置前置精确匹配路由，分别创建有限独立 proxy options：现 Run evaluation/archive/replay/comparison 为 180 秒，manifest/frames 为 30 秒，普通 `/api` 保持 12 秒，engine 保持 32 秒。原 Host/Origin/重复身份/转发头防护复用。独立真实 Vite→真实 HTTP 上游延迟 13 秒测试确认收到 HTTP 200，避免只验证 mock setTimeout。现场配置由 Vite 观察自动重载，未操作 CARLA 世界。

## 验证

| 修改范围 | 实际结果与边界 |
|---|---|
| platform 分页 reader / 现 façade / comparison | 3 文件 51 passed；覆盖同封存重组、错身份/摘要/游标、重排/丢页/空进展、聚合预算、所有权先于网络及旧完整接口兼容 |
| archive 原件 / cloud / safety | 首轮 3 文件 31 passed；含真实大于 64MiB 的软件时间线逐有界页读取，不将 fixture 计作正式 Run |
| archive 原件 / 真实 mTLS 读权限补验 | 最终两文件 7 passed；read 凭据可取 manifest/page，writer 与 sensor-only 不可取，篡改帧或 blob 拒绝。首次 blob 测试路径漏 `.bin`，纠正测试路径后通过，没有放松校验 |
| 前端 API / 页面 / proxy / 平台路由 | 最终 4 文件 34 passed，包含真实 Vite 13 秒 HTTP 迟延测试、分页导航/切 Run 清理、原判卷摘要及迟到保护 |
| 类型 / 构建 | vue-tsc 通过，主站生产构建 2051 模块通过，保留既有背景图解析与大分块提示 |
| 真实封存只读复核 | [原件](archive-pagination-readonly-review.json)：1600 帧，帧正文 73778633 字节，51 次有界页/清单调用，16.71 秒；全部匹配原 seal，frozen 与 sealed SHA 前后不变。此为本地对象只读调用，明确不是 HTTP 或新 Run |
| 当前正式 Run 直接公开 API 评价 | [8000 原件](shared-positive-direct-evaluation-review.json)：正常 Redis 登录后 HTTP 200，29.27 秒，评价返回 complete / passed，生成不可变评价 revision。只代表该冻结考题所选指标，完整无碰撞仍受原生收齐缺失限制。会话登出 200，撤销再读 401 |
| 当前正式 Run 经5173真实代理评价 | [5173 原件](shared-positive-proxy-evaluation-review.json)：正常 Redis 登录后 HTTP 200，26.93 秒，超过原12秒仍完整收到评价；verdict=passed。会话登出200，撤销再读401 |

公开分页截图和最终打包成员摘要由主代理在本轮整合记录；最终现场结论不以本报告中的 fixture 或本地对象复核替代。此变更未启动新服务、未引入依赖、未提交/推送、未操作世界。

追加交付归属核对：最终打包检查发现新增 `exam_archive_reader.py` 错列于 `release.files`，违反模块源码只能由 `moduleBundles` 登记的现有约束。主代理已将同一实际文件登记移入 `moduleBundles.platform` 的 `modules/tasks/domain/exam_archive_reader.py`，没有复制实现或变更模块位置；对应失败检查定向复验 **1 passed、751 subtests passed**。此前整组为1失败、12通过、776子断言，保留该失败与纠正记录，不把首次结果描述为全过。
