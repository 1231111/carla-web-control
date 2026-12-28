# 正式共享路口 Run 只读复核

Run `0384c5f3-68b2-4ef4-9abf-936b43e6fcd7`，场景发布版本 `3bbebd3a-7769-4c60-b022-59548a74128b`。只读取archive-service正式封存文件，未改frozen、帧、seal、incident或业务历史。派生结果见[JSON](shared-native-readonly-review.json)。

封存1600帧 `811235035–811236634`，相邻样本时长约79.95秒；frozen摘要和1600条帧摘要全部匹配seal。云控 `shared-reservation-20261226-v1`，原控制参考 `reference-control-20261226-v1`。运行状态completed及cleanup confirmed，不代表生产验收。

| 原生车辆 | 入共享区帧 | 出共享区帧 | 最终速度 m/s |
|---|---:|---:|---:|
| vut-1 | 811235089 | 811235337 | 0 |
| vut-2 | 811235391 | 811235677 | 0 |
| vut-3 | 811235731 | 811235982 | 0 |
| vut-4 | 811236036 | 811236319 | 0 |

同Run连续原生中心点计算：4/4完成outside→entry→exit，优先顺序完全一致；中心采样冲突0、顺序违规0、最大同时占区1。原生最小车辆中心距约7.05m。6400/6400车帧的控制与F+1原生回读匹配，6400/6400分车导航输入等于冻结原件，双阶段ACK共12800/12800接受。四车steer始终0，实际轨迹距离冻结直线路段最大偏离均小于0.06m；这说明本次直线候选实际运行，不能推广为控制器已具备曲线导航跟随能力。

缺口二仍约束安全结论：此历史Run完整碰撞观测回执0/6400车帧，0条已观测事件不能判无碰撞通过。中心区占用和距离不是全车体扫掠证明。`productionAccepted=false`。

封存帧文件73,778,633字节，seal224,171字节，frozen366,457字节；原整包规范JSON74,370,884字节，超过64MiB响应预算。长归档修复由独立负责人添加有界分页，不能重新封存或删帧规避。

## 历史负例与本轮修正

原正式拒绝 `89c496e4-2342-405b-832d-5913a7c8b982`、超时 `117db485-f128-46af-a964-a96cb0269a74`、退出 `0facef45-939b-4043-8e49-5cce6f6f55e7` 均在20帧后failed、原生brakeConfirmed、cleanup confirmed。原失败reason均为 `ContractError: invalid_fields: output frame`，原样保留，不将其改写为预期故障通过。

复查发现候选header-only rejected符合现合同（拒绝不得带commands），问题在CloudExamRouter把registry的失败envelope（output=null）送入candidate validate_output，覆盖了合法拒绝/超时/退出原因。本轮只修cloud运行时：先识别版本化registry回执，保存algorithmReceipt、failureCode/failureDetail与合法candidate_output到同Run incident，再以原 `algorithm_rejected`/`timeout`/`crashed` 安全失败。没有修改候选算法、放宽输出合同或改历史；后续正式复测需重载运行时，新Run独立留痕。`tests/test_cloud_exam_runtime.py` 定向12通过，覆盖三种原因保留、incident、停止与清理。

## 判卷显示修正

考试页新增无按钮的判卷摘要，直接展示同Run overall/scene/algorithm与剧本指标状态、outcome/reason、关键帧；算法passed不能推导overall passed，缺项显示“未取得”。原始JSON默认折叠保留。Run ID变更立即清空旧状态/证据/gaps，未完成的旧请求不能覆盖新Run。主站相关组件/API20通过。分页负责人随后接管UI源继续扩展，最终构建与浏览器验收由主代理执行。

后续按正式碰撞/超车放弃评价的实际shape复核，剧本引用使用`frame`而非算法引用的`frameId`。摘要已同时识别两者，显示`actual`（含0），保留sourceFrameRefs首尾与sourceEventRefs关键事件帧，最多6个帧号；全部引用仍保留在原始结果。新增两项真实shape的组件回归，当前含分页关联的UI/API合计24项通过；最终构建仍由主代理执行。未改评价数字或判卷结论。
