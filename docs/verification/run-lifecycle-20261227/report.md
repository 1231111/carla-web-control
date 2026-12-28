# 正式 Run 生命周期优化第一切片

日期：2026-12-27。范围为既有 simulation / platform / data_storage 与共享传输的启动幂等、持久执行对账及失败阻断。**本切片已实现并完成软件回归、真实 CARLA 完成态重启验证；不代表运行中强杀后的自动原生恢复已通过。productionAccepted=false，未提交、未推送。** 缺口二普通平台用户页面验收仍待授权，不进入缺口一/三/四。

## 问题与结果

原考试入口仅拒绝当前进程内的活动线程，旧已完成任务仍可能重新创建运行时，在再次写世界后才因封存已存在被归档拒绝。进程退出后，内存运行状态和世界票据也无法独立恢复；状态接口主要依赖已封存档案，未封存或回执未知时缺少对账入口。

现在每个正式 Run 在任何原生变更前必须取得一次持久准入：精确绑定 Run ID、executionId、worldId 和原冻结摘要。相同 Run 的任何重试都不再授权第二次执行。同世界尚有未释放准入时阻断新执行。旧封存仍可读、不可重跑；旧未封存、缺新准入原件的运行保守标记恢复待核，不因0帧推断从未写世界。

启动、写帧、封存或释放回执未知都不重放原生操作；通过不可变原件只读对账。写帧已落盘但回执丢失时，分别记录实际提交帧和 `acknowledgedFrames`，不再次控制、步进或写帧。只有真实参与者清理、世界六项设置读回、算法/云控资源释放及精确封存结果核对后，才释放持久占用。任一不明确即保留占用与 `requiresReconciliation`。

配置考试归档端口的 gateway 公共 mutation 准入还会查询新鲜原生世界身份，阻止 legacy/spawn/reset/队列绕过未确认执行。远端查询在元数据锁外，返回后在锁内重验 epoch/source；并发急停无需等待归档RPC。独立源绑定紧急制动仍可用。单 simulation 写进程仍是部署不变量，不把只读查询描述为多 gateway 手动写入的跨进程原子仲裁。

## 代码与合同归属

| 模块 / 文件 | 变化与目的 |
|---|---|
| simulation `application/runtime/exam_runtime.py` | 只读旧执行、一次性准入、精确未知ACK对账、真实清理/设置读回、封存释放门禁、死线程待恢复状态 |
| simulation `application/runtime/exam_clients.py` | 版本化内部端口、独立4MiB冻结配置散列、公共世界占用只读核验 |
| simulation `application/runtime/mutation_gate.py`、`bootstrap.py` | legacy/排队/正式运行共同准入；新鲜世界身份；锁外远端查询与锁内重验 |
| simulation `interfaces/http/exam_controller.py` | 同Run同冻结直接返回已有执行；相同Run改变冻结拒绝，不新建运行时 |
| archive `cold_archive/exam_archive.py`、`exam_api.py` | OS跨进程准入锁、不可变claim/release、流式核对已提交帧、旧未知运行保守阻断及严格释放复验 |
| platform `tasks/api/exam.py`、`tasks/domain/exam_archive_reader.py` | gateway不可读时核验持久状态；仅新接口404兼容旧封存；所有权校验在先 |
| `cluster_runtime/transport.py` | 仅archive两类execution GET向writer开放；完整archive/manifest/page/blob读取能力不扩大，sensor不能读取执行记录或申请准入 |
| 定向测试 | 新增 simulation生命周期、archive准入、platform状态三文件；更新两个运行fixture以继续走真实新合同，没有在生产代码跳过准入 |
| 九角色 `release.json` | 同步共享传输源摘要，保证未来打包可复核；只有本轮三个角色重载，不声称其他运行进程已升级 |

内部增量端口仍用原 mTLS 能力：

- `POST /internal/v1/exam/runs/{runId}/execution/claim`
- `GET /internal/v1/exam/runs/{runId}/execution`
- `POST /internal/v1/exam/runs/{runId}/execution/finish`
- `GET /internal/v1/exam/execution-worlds/{worldId}`

`aw-hil.exam-execution-claim/1` 携完整原冻结配置；配置自身仍限制4MiB，封套预算独立，算法帧256KiB限制不变。状态合同 `aw-hil.exam-execution-status/1` 保存原封存结果、摘要、实际已提交帧、待核及释放标记。持久claim/release位于原archive私有数据根的 `.execution/`，不是新服务或第二份场景/评价事实源；旧 frozen/frame/seal 不重写。

## 测试与构建

| 修改对应范围 | 最终实测 |
|---|---|
| 仿真原安全链、事件、准入、共同门禁、急停/复位、切换及HTTP边界 | **264 passed，74 subtests passed** |
| 归档旧69＋检查点21＋新增准入44＋原独立TLS | **135 passed** |
| 平台评价/任务/预检/权限/分页/新状态回退 | **260 passed，34 subtests passed** |
| 共享传输真实临时mTLS与独立打包 | **14 passed，777 subtests passed** |
| 主站原API/页面消费者 | **28 passed**；前端源码未改，不重复无关构建 |
| 本次实际三个后端交付包 | 仓库外重建/解包、原件摘要、manifest及Python AST边界检查全部通过 |

精确命令、组范围和锁源SHA见 [final-regression.json](final-regression.json)。子组与原门禁有交叉，不累加成全仓库总数。保留既有OpenTelemetry/Starlette弃用提示。

新增测试覆盖真实Windows双进程同世界/同Run竞争只有一次许可、已落盘丢ACK、线程启动失败、写帧/封存/释放未知、旧未封存/损坏原件、严格恢复六字段、reader/writer/sensor权限和真实loopback mTLS。软件fixture明确不是CARLA或物理HIL证据。[归档切片报告](archive-durable-admission.md)。

集成中修正了合法配置误用算法帧散列、writer GET新状态被拒、远端准入持锁影响急停三处问题；增加>256KiB配置、真实mTLS角色边界及四类并发急停回归。一个既有切换fixture缺传感器目录属性，改用已有合法碰撞蓝图fixture后继续验证，未放宽原生预检。

新包及仓库外检查结果见 [packages.json](packages.json)。包来自本轮最终源，包含后续新增的安全合同；不含凭据、本机数据或依赖环境。该结果不等于目标Linux/Docker/GPU主机已经安装验收。

## 真实 CARLA 正式验证

Run **`39103779-dada-484a-ba82-23862792d7eb`**，Task `9510fa44-3862-41f7-b2a0-5985cce124d3`，执行身份 **`f69f88f1-7cde-40d3-be9a-3a6d975f59c2`**。

固定 seed **29001**、80帧、目标速度0，场景 `a2bc488c-2a33-474f-9429-93e1dc8491fc / 6e7fc97c-898a-4d19-8d1d-0de1a2b2aebd`，对象 `32d2d319-813c-4f08-a5ea-de7ec3b8423b / reference-control-20261226-v1`。官方资产、原阈值和双路安全合同保持；该静止控制Run用于生命周期验证，不宣称驾驶能力达标。

| 操作 | 真实结果 |
|---|---|
| 正常冻结与启动 | 一份持久claim；80帧completed，零碰撞评价passed，清理/六项设置读回确认后生成一份release |
| 同进程再次启动同Task | 返回相同executionId，claim/release/seal摘要不变，仍80帧，没有第二次执行许可 |
| 三服务受控重启后先GET状态 | 平台通过归档持久状态回退返回真实completed、released=true、requiresReconciliation=false |
| 重启后再次启动同Task | 返回相同executionId及原封存结果；claim/release/seal/frozen摘要全部不变，仍80帧 |
| 重启后评价 | 与重启前评价逐字段精确相同，包括不可变评价revision |

[Run与全部原件索引](evidence-index.json)、[同进程核验](same-process-idempotency-review.json)、[重启核验](restart-idempotency-review.json)。物理不可变目录 `modules/data_storage/services/archive-service/data/exam/39103779-dada-484a-ba82-23862792d7eb/`，准入/释放原件在同根 `.execution/claims/`、`.execution/releases/` 下按Run ID命名。

[独立审计](formal-independent-review.md)确认80/80帧摘要、SAT/必到来源、无GT算法输入、F+1控制回读、检查点/不可变评价revision均精确匹配，auditErrors为空。两次重复请求只有一份原claim、四份原件SHA不变；旧7策略+3正式108帧+1校准共11档以当前代码全量只读读取和复评，结果仍与原件一致。没有把完成态重启冒称为运行中强杀恢复。

两次仅重载 platform8000 / gateway8001 / archive18106，核验PID/创建时间/完整命令/空闲世界及凭据。CARLA、Redis、算法、云控、HIL、编辑器保持；[首次重载](reload.json)、[完成态重启](restart-reload.json)。[最终原生状态](final-native-idle.json)确认仍是世界 `14285400470314357154`、异步、无vehicle/walker/sensor残留。

## 未完成与下一步

1. 未对真实运行中的仿真进程实施强杀并证明原生残留自动恢复。本切片提供持久待核和失败阻断，不会自动销毁未知Actor、抢回租约、重新spawn或重放控制。未知状态仍需后续显式、来源严格绑定的恢复流程及真实故障取证。
2. 长历史执行状态核对会扫描/验证已提交帧，存在明确容量与期限边界；大档案流式完整评价仍是下一项代码优化，不能扩大内存/超时掩盖。
3. GPU容器实际设备分配、不可信算法OS隔离、目标性能及集群部署未在本切片实施。
4. 缺口二普通平台用户页面验收仍待账户授权，未创建账户或改admin凭据；四项业务依旧按二→一→三→四，不因本切片完成而跳阶段。

本轮只读盘点旧未封存Run为0，未自动清理历史；[盘点](legacy-unsealed-audit.json)。`productionAccepted=false`，未经用户确认不提交推送。
