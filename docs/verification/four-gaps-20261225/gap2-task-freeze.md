# Gap2：任务冻结与普通用户输入

本切片只修改 platform/tasks 及主站考试页面，不修改 simulation、评价器或共享观测合同，不启动服务、不操作 CARLA、不提交/推送。所有测试为私有临时存储或组件/合同测试，不作为正式 Run 证据。`productionAccepted=false`。

新任务生成 `aw-hil.exam-run/2`，显式必填 `seed`，接受 0–4294967295 的整数（含0），缺失、布尔、字符串、负数或越界返回422。公开API在场景、算法或原生服务读取前验证种子；不再创建缺种子的 blocked 任务，也不接受客户端提供 `safetyObservation` 或 `determinism` 伪造审核/应用状态。旧冻结任务仍保留原字节与权限。

服务端从精确发布文档构建 `aw-hil.safety-plan/2`。每个碰撞参与者使用逻辑 `collision:{actorId}`、每个灯使用 `traffic-light:{actorId}`、每个剧本事件使用 `script-trigger:{eventId}`；期望清单与包含角色/种类/来源引用的 roster 在运行前冻结，不由收到的帧或物理 sensor ID 推导。每个被测车辆对每个其他场景碰撞参与者形成明确几何对。bbox **来源及策略**冻结为 `actor.bounding_box+snapshot.find`、oriented-bounding-box-overlap、`inflationFactor=1.0`、`overlapToleranceM=1e-7`；本切片不声称提前测量了车辆蓝图尺寸，实际每帧原生bbox/姿态与可复算记录由运行时负责。

`aw-hil.determinism/2` 冻结 task-author 种子及 Python `random.seed`、NumPy `numpy.random.seed` 应用请求。正式考试不使用 Traffic Manager，冻结为 `not-applicable`，不伪造TM已设种子。环境版本、实际应用、失败和恢复证据是运行时结果，不由页面填入，也不把冻结请求写成 applied/ready。相同种子复测仍生成新的任务/Run，原安全与确定性条件保持一致。

主站在原冻结表单添加一个整数种子输入和简短安全策略说明。任务行从服务器返回的v2冻结快照展示 seed、参与者、期望来源和几何核验组数；旧任务明确显示历史版本，无v2清单。非法种子先显示原因，不发冻结请求；原归档分页、判卷摘要与迟到回执保护保持。

按用户 gap2 正式迟到/丢失/重复验证要求，新增可选且不可变的 `observationFault`。类型只接受 late/drop/duplicate，逻辑ID必须是发布场景中的碰撞参与者；late额外允许`delayFrames`（1–60整数，默认1），duplicate额外允许`conflicting`（严格布尔，默认false），drop不允许附加字段。未知ID、交通灯、空值、多余键或非法类型拒绝。正常任务未提交该字段时，冻结plan完全没有该字段。页面将其置于“事件交付与观测故障”详情，默认正常不注入；明确标识人为改变真实原生回调的交付，不生成事件。实际故障只作用原生回调的运行时实现由simulation负责，本切片不伪造正碰撞。

用户后续验收收敛将交付策略一并冻结：新任务的`safetyObservation.eventDelivery`使用`aw-hil.safety-event-delivery/1`，宽限`graceFrames=2`默认（body可选`eventGraceFrames`，严格1–60整数），`beyondGrace=fail-and-insufficient`、`identicalDuplicates=deduplicate`、`conflictingDuplicates=insufficient`、`droppedEvents=insufficient`。其余策略不接受页面任意改写；旧任务不补写。collision保留为事件来源类，不作为每帧收齐分母；帧收据分母只含冻结几何/灯/触发来源，由simulation/shared合同消费，本切片没有修改回执或评价器。

| 修改范围 | 验证 |
|---|---|
| Tasks冻结/种子/身份/旧任务保留；公开API前置校验/原预检 | `test_exam_tasks.py`、`test_scene_execution_readiness.py`、`test_exam_facade_boundaries.py`：68 passed。涵盖无种子/非法种子无服务副作用、客户端不能注入清单、发布参与者/灯/事件精确清单、权威cyclist类型覆盖、同seed二次冻结、旧记录不可变、故障类型字段严格验证、宽限/延迟/冲突默认及边界；非法宽限在读取场景/独立服务前拒绝 |
| UI整数输入与服务器清单摘要、原考试API/页面 | `exam-center.test.ts`、`exam.test.ts`：25 passed。包含负数种子拒绝、seed123精确请求、seed0摘要与旧版本提示，以及人为故障空ID拒绝、late/ego明确冻结 |
| 类型与生产构建 | `npm run build`含vue-tsc通过，2051模块，入口`index-BFbB7SWt.js`，考试页`ExamCenterView-BkEPGCHb.js`。既有背景资源/大包提示保留 |
| 语法与差异 | Tasks源AST解析、定向`git diff --check`通过 |

本报告仅说明本切片实现与软件验证。正式同seed两轮、Python/NumPy实际应用、原生bbox、收齐回执、评价及归档回放仍由唯一运行时统一取证；不由页面或单测宣称gap2验收通过。
