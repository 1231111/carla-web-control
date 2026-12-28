# 平台证据链与六类纯评价器验证

本报告只证明软件协议、真实归档代码及评价计算，不证明 CARLA 实机、六类正式 Run 或生产验收。所有结果保持 `productionAccepted=false`。

## 修复与范围

- 正式归档接纳严格版本化的 `sceneScript` v2 帧，核验 Run、输入帧、原生确认帧、绝对仿真时间、冻结事件、动作回读和观测覆盖；旧未脚本 v1 不接纳额外脚本数据。
- 投影保留 `step.eventReceipts` 触发意图，并以独立种类标明非原生确认；只有顶层原生回执参与动作判定。使用 `recordedFrame` 原生时钟，避免把相对回放时间与原生绝对时间混比。
- 碰撞/闯红灯零事件必须有连续同 Run、同帧、同原生观测者的覆盖。监听器健康不等于回调排空水位；缺覆盖保持 unavailable/inconclusive。已观测事件只构成下界，只有下界超过阈值能直接判失败。
- 原生地图交通灯借用验证世界、地图、OpenDRIVE 摘要、Actor 原归属、初始状态及清理恢复，禁止把借用灯当新建灯销毁。
- `evaluation/api/exam.py` 公开 `evaluate_exam`、`validate_exam_criteria`、`metric_catalog`；跨模块宿主经公开端口调用，不导入评价私有领域实现。

## 冻结阈值合同

```json
{
  "contractVersion": "aw-hil.exam-criteria/1",
  "thresholds": {
    "perception": {
      "recall": {"operator": ">=", "value": 0.9, "unit": "ratio"},
      "position_rmse_m": {"operator": "<=", "value": 1, "unit": "m"}
    }
  },
  "parameters": {
    "perceptionMaxDistanceM": 2,
    "perceptionRegion": {
      "coordinate": "world",
      "min": {"x": -10, "y": -10, "z": -2},
      "max": {"x": 50, "y": 10, "z": 5},
      "categories": ["vehicle", "pedestrian"]
    }
  }
}
```

示例阈值只展示合同，不是已批准的产品验收值。任务必须冻结实际阈值；未知指标、方向、单位、非有限数或缺失类型拒绝。感知必须冻结 ROI、类别与匹配半径，评价不把全世界目标或光学不可见目标假称全景感知覆盖。ROI 外单独计数，不能默默算 FN。原生目标真值仅车辆/行人范围；其他静态障碍物未覆盖。

## 六类计算及保守门禁

- 感知：按类别和冻结距离门限作确定性最大基数一一匹配，不重复使用检测；TP/FP/FN、precision/recall、漏检/误检、位置/速度 RMSE、包角航向误差、ID 切换及连续跟踪。算法不声称全局最小代价分配。零分母和无可追踪连续帧返回 unavailable。
- 定位：同帧原生自车位姿、速度、航向误差；相对初始误差的最大漂移；只有明确丢失、冻结误差阈值和稳定恢复窗口才计算恢复时间。
- 规划：原生碰撞/闯红灯、目标中心距、保守包围球间距下界、减速度/jerk；轨迹每个时间点都需归档中精确原生真值，不外推缺失未来帧。
- 控制：所选目标速度误差、路线横向/航向误差、超调、实际停车路径长度及下一原生帧控制回读延迟；控制未实际回读不能整体通过。
- 端到端：同驾驶结果、超车起止回执、停车/速度/轨迹计算；直控须原生回读。缺原生安全覆盖时，即使延迟等指标达标也不能整体通过。
- 云控：四个冻结车辆的命令身份/时限、原生 ACK 绑定 commandHash/Run/frame；软件编排阶段 ACK 不充当原生 ACK；冲突区/顺序缺连续原生覆盖保持 unavailable。

## 验证结果

`platform-three-defects-before.txt` 保存修复前失败复现（3 个失败、1 个通过）。

最终对应测试：

| 修改 | 测试 |
| --- | --- |
| v2 帧接纳、意图与原生回执区分、原生信号归属、真实 archive append→finish→重新加载→回放核验→评价 | `test_script_evidence_pipeline.py` |
| 缺碰撞/红灯覆盖不可判零，连续 Run/frame/source/sensor 检查 | `test_script_evaluation.py`、`test_script_evaluation_integration.py`、上述 pipeline |
| v2 模板扩展及 v1 边界 | `test_authoring_run_contract_v2.py` |
| 正式归档及旧格式回归 | `test_carla_run_archive.py` |
| 六类数值、ROI、匹配非重复、ID 中断、定位包角恢复、真实 v2 红灯字段、控制回读、时间缺帧、坏身份/版本/hash/NaN、阈值合同 | `test_exam_evaluation.py` |

最终运行：**73 passed、39 subtests passed**，6.39 秒。命令与原始输出见 `platform-stage1-and-six-evaluator.txt`；唯一警告来自 FastAPI 依赖的 OpenTelemetry 弃用提示。使用完整临时 venv、`-B`、`PYTHONDONTWRITEBYTECODE=1`、`pytest -p no:cacheprovider` 和外部 basetemp；未修改真实数据目录。

原运行时借用灯生产代码输出的计划/清理及四个原生确认帧经平台门禁互通，见 `platform-runtime-envelope-interoperability.json`。这些来自明确 native-interface 夹具，不是 CARLA 证据。借用灯完整 preparation 仍缺示例原件的 initializeCommand/sourceHandoffs，因此未宣称全链 prepare 通过。

此前单独扩大 `test_authoring_execution.py` 出现三个旧 subtest 文案断言失败：预期 `engine_asset_binding_invalid`，当前资产注册表提前返回 Actor/Cook 原生审核回执不一致；没有放宽审核或修改断言冒充通过。该扩大范围未纳入本轮 73 项通过数量。

## 未完成与风险

实际 CARLA 六类正式 Run、全栈/端到端/四车闭环、真实域控 HIL、干净目录独立部署仍须独立实测。当前碰撞回调无原生帧排空水位，规划/端到端不能报告完整碰撞零通过；原生自车尺寸未采集时 `minimum_gap_m` 不可用，只可报告明确为中心距的指标。云控没有原生冲突区观察者时不得以调度 ACK 推导无冲突。

单段规划依赖真实感知等支持阶段时，新增可选冻结 `testedAlgorithmIds` 精确非空对象子集，默认全部受测。纯评价对全部 support exchanges 仍执行身份/合同/时限校验，但只有受测类型产生质量 metrics；supportStages 单列 tested=false、版本/摘要及实际帧引用，support拒绝使下游整体证据不足。支持对象不使用评价真值填入候选输入，也不因作为支持运行过就算该类型已独立验收。该追加与切换账本关联验证 31项/16子测试通过；范围只包含受影响评价/账本，原始日志另由最终整合保存。

最终匹配边界复核将递归增广改为迭代增广，保持确定性最大基数、类别/距离门限和检测不复用，避免公开1024对象上限的合法稠密帧耗尽Python调用栈。新增有限低栈测试验证96对象稠密匹配完整，评价器单类最终20项/16子测试通过，见 `evaluator-boundary-final.txt`。与支持阶段及归档/账本关联组最终57项/16子测试通过，见 `archive-evaluator-support-final.txt`，测试组重叠不累计。

实际红灯档案复核发现只评对象criteria会漏掉已冻结剧本required停线规则。现confirmed v2 authoringFrame按原生F+1时钟投影进入既有 `evaluate_scene_script`，只用顶层native receipt，保留每rule阈值/actual/passed/frame/event refs与连续覆盖。`algorithmVerdict`与`sceneVerdict`分列，required场景失败优先overall/status failed，无观测/未触发保持inconclusive；不把支持阶段算独立受测，也不改历史frozen阈值。新增独立单测验证9.213>8失败、明确阈值10通过、缺回执不足。最终受影响eval/script/pipeline/ledger组 **54 passed、31 subtests passed**，见 `script-required-rule-final.txt`。

`actual-final-rule-reassessment.json` 保存当前scorer源码SHA、13实际档案SHA及分层结果。moving-red03旧报告时点inconclusive现因stop-before9.213309>8 required失败而overall failed；red-light01同9.721>8失败。原native执行completed保持，语义行为证据保留，不能把结束状态当规则通过。该差异在每个受影响报告scriptRuleReassessment保留，不伪造旧实现当时已判规则。
