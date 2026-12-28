# 缺口二：多来源事件注入范围与终态 pending 修复

本文件记录实现切片及软件验证，不作为真实 CARLA 注入验收。`productionAccepted=false`，未提交或推送。本切片没有启动/操作 CARLA、重载服务、创建正式 Run、修改历史任务/归档或操作浏览器。正式 Run 与浏览器证据由主报告登记。

## 变更范围

`observationFault` 新增两个可选字段：

- `participantIds`：非空、唯一的已发布碰撞参与者 ID 列表；首项须等于原 `participantId`。省略时只选择原单一来源，不补写列表。
- `occurrence`：`first` 或 `all`，省略按 `first` 执行且不补写字段。`all` 对所选来源的每个不同真实原生回调执行冻结故障，包括本帧收据之后才收到的回调；原生相同回调仍先去重。不生成事件。

任务冻结和正式运行各自严格校验列表、参与者类型、顺序及字段；新增范围字段必须同时具有冻结的事件交付策略。全部选中来源须实际存在 ledger，配置前一次性检查，缺来源不得只配置部分来源后继续。冻结的来源清单、几何 pair、包围盒、阈值、算法输入和随机种子不变。

多来源结果逐项保留 `participantId`、`sourceId`、是否实际注入及每源故障证据；`all` 增加 `injectedEventCount`，没有真实回调时计数为零、`applied=false`。故障计数在原生传感器停止及终态采集后取样，避免遗漏清理期间最后到达的回调。省略 `participantIds` 的原单源证据形状保持；省略 `occurrence` 的证据形状保持。

全事件延迟缓存受既有容量限制，超过容量保留丢失和 overflow 诊断；终态诊断槽不足时显式增加 `diagnosticOverflowCount`，不静默省略。原生 payload、帧号、时间戳、冲量、来源和摘要保持；冲突副本仍明确标识为平台注入，不冒充原生回调。

## 终态修复

此前 `summary()` 会把尚未通过 `frame()` 实际交付的缓存事件包装为 `late`，可能使判卷误当成已交付。本轮新事件策略下，所有终态 `_deferred` 和 `_events` 原件统一标识 `channelDelivery.disposition=pending`，理由为 `event-delivery-pending-without-collected-frame`。元数据中的 `receivedAtFrameId` 此时仅表示诊断观测帧，不表示交付完成。

共享校验和评价端由对应负责人同步支持：pending 只留原件和完整性不足，不计作已交付碰撞正证据；独立几何或已交付事件的正碰撞仍判失败。无事件策略的历史合同保持原终态语义。未通过实际交付不能由封存动作补造成功。

## 修改与测试对应

| 文件 | 修改/验证 |
| --- | --- |
| `modules/simulation/services/simulation-service/application/runtime/collision_evidence.py` | first/all、真实注入计数、有界延迟缓存、终态 pending 与诊断遗漏计数 |
| `modules/simulation/services/simulation-service/application/runtime/exam_runtime.py` | 独立严格范围校验、多来源 ledger 接线、逐来源证据、停止传感器后取最终计数 |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/domain/exam_tasks.py` | 已发布 collider 列表、唯一性/首项/作用次数验证及不可变冻结 |
| `modules/simulation/services/simulation-service/tests/test_event_delivery_channel.py` | 多帧 all、迟到原生回调、原件不变、零回调不造事件、旧 first 形状、终态 pending、有界缓存与遗漏计数 |
| `modules/simulation/services/simulation-service/tests/test_event_delivery_integration.py` | 实际 Capture/Runtime helper 多来源接线、几何不变、全部来源缺失门禁、冻结字段拒绝、旧单源兼容 |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_exam_tasks.py` | 多来源/first/all 不可变冻结、非 collider/未发布/重复/错首项及错误类型拒绝 |

最新两份事件采集/接线测试共 **61 passed**，包含上述 pending 及容量修复。任务冻结与 readiness 共 **70 passed**；之后未修改任务冻结代码。六份归属 Python AST 解析通过，定向 `git diff --check` 通过。前端未修改，不重复前端构建。

在 pending 联动前，本轮执行过原仿真 109 项加当时新增 57 项，共 **166 passed**，以及原归档 **69 passed**。这两组作为中途结果保留；最终源锁定后的本切片门禁见下文。不得据软件测试放行缺口二正式验收。

七份既有 `policy-{zero,baseline,late-within,late-beyond,drop,duplicate-same,duplicate-conflict}` 冻结均经 `validate_exam_plan` 和 `_require_formal_safety` 兼容核验；验证前后规范化内容相同，文件未重写。

## 最终锁源后的关联回归

共享 pending/在线判定 trace、平台评价及主代理运行时 trace hook 完成锁源后，执行以下两组。测试 fixture 没有修改以绕过 hook，未启动服务或正式 Run。

| 组 | 最终结果 |
| --- | --- |
| 原仿真 8 文件 109 项 + 当前事件采集/实际接线 2 文件 61 项 | **170 passed**，1.81 秒，退出码 0 |
| 任务冻结、readiness、既有 facade 边界 3 文件 | **83 passed**，2.28 秒，退出码 0 |

两组仅有已有 OpenTelemetry 与 Starlette/httpx 弃用提示。归档最终 90 项由对应主验收/归档负责人执行，本切片依主代理要求不重复，不将他人结果列为本切片亲自执行。

仿真组工作目录：`D:\AI-STAR v1\carla-web-control\modules\simulation\services\simulation-service`。

```powershell
$env:PYTHONPATH='D:\AI-STAR v1\carla-web-control'
& 'C:\Users\abc\AppData\Local\Temp\aw-hil-module-ownership-venv\Scripts\python.exe' -m pytest tests/test_exam_script_integration.py tests/test_cloud_exam_runtime.py tests/test_official_native_source.py tests/test_exam_sensor_preflight.py tests/test_exam_frames.py tests/test_native_safety_geometry.py tests/test_safety_observation_receipts.py tests/test_exam_safety_runtime_integration.py tests/test_event_delivery_channel.py tests/test_event_delivery_integration.py -q
```

平台组工作目录：`D:\AI-STAR v1\carla-web-control\modules\platform\services\platform-api`。

```powershell
$env:PYTHONPATH='D:\AI-STAR v1\carla-web-control'
& 'C:\Users\abc\AppData\Local\Temp\aw-hil-module-ownership-venv\Scripts\python.exe' -m pytest modules/platform/modules/tasks/tests/test_exam_tasks.py modules/platform/modules/tasks/tests/test_scene_execution_readiness.py modules/platform/modules/tasks/tests/test_exam_facade_boundaries.py -q
```

精确命令、退出码、测试数量及锁源文件 SHA-256 同时保存在 `gap2-multi-source-final-regression.json`。这是软件门禁，不是正式工况或浏览器验收证据。

## 只读审计及未验证项

原 `policy-baseline`（Run `2b975da2-7e69-4f82-960e-d92cce4a5703`）第 91 个正式帧已报 OBB 重叠，`signedGapM=-0.021842920603272198`；ego/lead 首次双向原生回调均在第 92 帧，彼时 OBB 已分离。原迟到只延迟 ego 首事件，而 lead 同帧仍正常交付；原 drop 只丢 ego 首事件，lead 仍交付。完整 Run 更早已有几何碰撞，因此这组原件不能证明“原先无正证据、窗口内到达后改判”或“整段无几何/已交付事件正证据时，已知丢失判不足”。不截取或重封旧档来充当新正式 Run。

新的真实场景、启动前冻结的完整帧数、注入 Run、窗口内/外实际交付、在线判定轨迹、归档复读及普通用户截图仍以主验收正式原件为准。本切片测试为明确的软件 fixture，不冒充真实碰撞或浏览器操作。
