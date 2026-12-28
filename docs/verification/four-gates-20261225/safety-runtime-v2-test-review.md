# 连续安全观测 v2：采集链与归档回归

本报告仅记录软件实现与夹具验证，不是正式 CARLA Run 证据。未连接、写入或推进 CARLA 世界，未重载服务，未创建正式任务，未提交或推送。`productionAccepted=false` 保持。

## 修改与验证对应

| 修改 | 文件 | 验证 |
| --- | --- | --- |
| 既有考试、云控与原生来源测试迁移到服务端冻结的 `/2` roster、sources、pairs 与 seed；碰撞传感器覆盖全部 collider，仍不进入算法输入 | simulation-service/tests/test_exam_script_integration.py、test_cloud_exam_runtime.py、test_official_native_source.py | 与原生来源、传感器预检及帧采集关联回归一起运行 |
| 实际 `NativeFrameCapture.bind_safety/collect`，实际 `ExamRuntime._collision_frame/_complete_safety_sources`，共享验证器独立核对冻结计划与逐帧原件 | simulation-service/tests/test_exam_safety_runtime_integration.py | 14 项软件夹具测试；不替换 Capture 为占位类 |
| 归档支持 `exam-run/2`，冻结 safety plan、逐帧独立重算 OBB SAT、保留完整回执与不完整证据；已完成结果独立核对确定性应用回执 | archive-service/cold_archive/exam_archive.py | archive v2 及旧版/云控/切换/安全回执关联回归 |
| NPC 终态迟到碰撞诊断必须按冻结 collision participant/source 精确绑定；v1 旧门禁保持 | archive-service/cold_archive/exam_archive.py、tests/test_exam_archive_v2.py | NPC late 原件保留、冷重开与 manifest 复读；伪造参与者/来源/Run 拒绝 |

## 实际采集链测试

- 来源来自冻结 roster；即使 `world.get_actors()` 为空，仍记录主车、NPC、交通灯、等待中的脚本触发器及固定 OBB pair。
- 零回调不能缩减来源清单。`frameReceipt.receivedCount` 统计来源观测及 pair，不把碰撞事件数量当作来源收齐数量。
- 连续三帧保留相同来源与逐帧完整回执；原生事件回执始终 `complete=false`、`completionProof=null`、`drainedThroughFrameId=null`。
- 分离与重叠的原始 OBB 交给共享验证器重算；`inflationFactor=2` 只在计算时放大，归档原始半尺寸不变。
- 缺主车快照拒绝整帧；缺 NPC 或交通灯快照记录固定缺失来源；缺零事件 ledger 不会被其他来源数量掩盖。
- late、drop、duplicate 分别保留自身异常、序号与原事件。几何来源可用与事件路径干净分别判断，异常阻止无碰撞通过。
- 主车及 NPC 最后一帧迟到回调留在终态原件，不回写已采集帧。跨帧读取拒绝。

## 归档门禁

`exam-run/2` 逐帧验证 safety plan SHA、冻结来源与 pair、world/frame/参与者/native ID、原始 OBB、SAT 计算结果及 `frameReceipt` 来源/数量/缺失/完整性。有效但不完整的观测保留为证据不足，结构伪造或计算篡改拒绝。

`completed` 的确定性回执必须为 `aw-hil.determinism-evidence/2`，精确绑定请求摘要与 seed，Python/NumPy 的方法、seed 和 `applied is True`，非空 Python/NumPy/CARLA 版本，TrafficManager 未使用声明，以及同步 `.05s` 时钟。16 类篡改/未确认回执拒绝且不产生 seal。`failed`、`blocked`、`stopped` 保留原始局部证据，不补写成功应用声明。

归档核验保证记录自洽及不可变，不独立证明种子曾在真实引擎应用；真实应用与版本必须由正式运行原件佐证。

## 测试结果

Python：`C:/Users/abc/AppData/Local/Temp/aw-hil-module-ownership-venv/Scripts/python.exe`；`PYTHONPATH` 指向仓库根目录。

仿真 8 个相关文件：**109 passed**。

```text
test_exam_script_integration.py
test_cloud_exam_runtime.py
test_official_native_source.py
test_exam_sensor_preflight.py
test_exam_frames.py
test_native_safety_geometry.py
test_safety_observation_receipts.py
test_exam_safety_runtime_integration.py
```

归档 5 个相关文件：**69 passed**。

```text
test_exam_archive.py
test_safety_receipt_archive.py
test_exam_cloud_archive.py
test_exam_switch_archive.py
test_exam_archive_v2.py
```

6 个归属 Python 文件 AST 解析通过，定向 `git diff --check` 通过。仿真组只出现已有的 OpenTelemetry/Starlette 弃用提示。未修改前端，不重复前端构建。

## 验收边界

上述结果是软件夹具与兼容性回归，不能替代正式 Run、原生迟到/丢失工况、普通用户浏览器流程与截图、同 Run 评价归档回放。正式证据与服务部署状态由主报告登记，未在此填造 Run ID。
