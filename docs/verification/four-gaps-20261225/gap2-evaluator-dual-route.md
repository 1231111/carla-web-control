# 缺口二：双路安全观测校验与评价

本轮只修改共享安全合同及平台评价域/定向测试，未修改runtime、Tasks、算法、阈值、UI或历史Run。运行时、冻结和归档由各负责人按同一合同接线。`productionAccepted=false`。

## 当前判定规则

按最新用户双路规则，完整连续原生几何快照、精确冻结来源、事件通道无碰撞与无异常，可以判零接触；不要求CARLA event-only通道提供不存在的drain watermark。任一路原生碰撞事件或可复算OBB重叠都判安全失败，不由较宽的质量阈值掩盖。缺帧、缺来源、错配、迟到、重复、丢失、溢出和两路接触不一致另外保留证据不足；安全失败和证据不足可以同时出现。

旧receipt/1、历史几何行继续可读，没有原始OBB/冻结来源的旧历史不会被补写或升级为几何完整证明。以前报告中的“没有事件drain则不能判零”属于当时路径限制；本轮新完整几何路径不再依赖事件drain，历史原件和当时结论保留。

## 合同与校验

共享权威实现为`cluster_runtime/safety_observation.py`。`validate_safety_plan`核对`aw-hil.safety-plan/2`的participant roster、来源类别、每个collider/交通灯/trigger来源、几何策略和被测车对全部场景collider的精确配对。seed/determinism合同独立位于冻结Run，由Tasks/runtime负责人接线，不嵌入安全计划。

逐帧`aw-hil.safety-observation/2`保存world/Run/车辆/帧/时间、安全计划SHA、原始ego OBB、所有冻结来源的receipt和每个pair的两份原始OBB。bboxPolicy等于冻结geometry策略去除expectedPairs；expectedPairs严格等于全局冻结pairs按本vehicle过滤。原始OBB核对native actor身份、world/时钟、正半尺寸和正交单位轴；按冻结inflation与容差重新运行3D SAT，比较overlap/status、signedGap、penetrationDepth和separatingAxis。修改结果标签不能隐藏原始盒可复算的正接触，原始盒损坏也不能获得零通过。

每个source receipt核对logical ID、participant、sourceClass、帧/时间、sequence/completeness、实际事件数和原生绑定。碰撞source保存完整单participant receipt/1及events；主truth的聚合碰撞receipt还须与各participant来源、数量和events一致。交通灯/trigger辅助清单必须等于冻结kind清单，不能从收到的行反推期望来源。

`aw-hil.safety-frame-receipt/2`保存精确expectedSources（冻结全部来源ID与本车pair ID）、receivedCount、missingSources及complete；共享校验器重新计算并拒绝伪造数量/空缺失清单。单车零pair也必须保存egoBox和全部source收据，不能以空集合冒充已观测。

## 评价行为

`exam_evaluation.py`分别保留几何覆盖、event clean、接触计数、两路一致性和异常诊断。按连续0.05s及固定native source identity核验整段；非VUT碰撞sensor和末帧terminal异常也进入同Run评价。late/drop/duplicate/overflow诊断中保留的有效原生event计入去重接触下界，不能因为事件未出现在原主数组而被忽略。

新exam-run/2对所有被测车执行独立安全门禁，中心共享区占用与所选质量指标不能替代该门禁。collision script规则只统计真正overlap行，separated行不会变成碰撞；完整清场几何与clean事件可以在无callback的情况下得到collision-zero=0，保留全部帧引用。真实正接触即使冻结threshold大于事件数也仍为安全失败。旧无新合同的历史按原可用性读取，不制造几何证明。

## 已运行验证

| 修改与验证范围 | 结果 |
|---|---|
| 新双路原始OBB/冻结来源/零与正碰撞/迟到重复丢失/非VUT terminal/空pair/辅助来源/错配/清单/帧缺失及跨车辆安全门禁 | `test_safety_geometry_v2.py`：24通过 |
| 新几何、原考试评价、碰撞scene归档链、script评价与中心区真实性回归 | 5个相关文件76通过、34子断言；随后只新增上行1项跨车辆回归通过，源码未变（集合交叉不累计） |
| 原共享geometry与receipt兼容回归 | simulation侧2个相关文件18通过；未据此宣称真实CARLA证据 |
| 差异检查 | 修改范围`git diff --check`通过 |

测试均为明确的软件合同夹具及真实本机进程测试环境，不是正式CARLA Run。根代理后续重载、真实碰撞/迟到/丢失/连续无接触Run、seed重复及归档回放独立复核仍须另列证据；本文不提前写正式通过。
