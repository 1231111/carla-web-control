# 阶段1：导出目录加法契约与旧记录兼容

2026-12-22，依据生产闭环程序 D06/D07。此子任务只实现权威数据契约及往返，不实现网页参数表单、不修改运行时、不部署现场服务。`productionAccepted=false`。

## 实际落点

| 文件 / 函数 | 改动与原因 |
| --- | --- |
| `api/app/schemas.py` / `OpenScenarioPerformance`、`OpenScenarioAxle`、`OpenScenarioVehicle`、`ActorAsset` | 可选 `openScenario` 车辆目录，显式来源、性能与两轴几何；无车型默认值，非车辆拒绝。性能/轮径/轮距为有限正数；转向角为0至π/2弧度；轴位置为有限米制值。 |
| `api/app/schemas.py` / `OpenScenarioSun`、`OpenScenarioEnvironment`、`Environment` | 可选环境目录，目录内全部证据必填：来源、明确云况、真实本地日历日期时间、太阳和雾视觉距离，以及无量纲路面缩放。太阳方位0至2π、高度−π/2至π/2（弧度）；太阳照度为非负lux；雾视觉距离与路面缩放为有限正数。`clockTime`若有须与日期时分一致。 |
| `api/app/documents.py` / `to_snapshot` | 环境目录只进入完整 `authoringDocument` 封套；普通 `SceneSnapshot.environment` 继续排除该扩展。平台既有环境模型拒绝未知字段，因此不可全量投影新目录。 |
| `web/src/assetTypes.ts`、`web/src/sceneDocument.ts` | 增加类型、严格校验、深拷贝往返；不猜测来源/日期/云况/物理数值，不将roadMu当作OpenSCENARIO摩擦缩放。 |
| `api/test_contracts.py`、`web/src/assetTypes.test.ts`、`web/src/sceneDocument.test.ts` | 有效往返、非法类型/非有限值/缺证据/未知字段/非车辆/非法日期时区/clockTime冲突/旧记录摘要。 |
| `services/platform-api/test_authoring_contract.py` | 新环境完整封套经真实平台 `validate_snapshot` 与 `SceneSnapshot` 扩展后回读相等；篡改太阳证据仍拒绝。 |
| `services/platform-api/app/authoring_schema_v1.py`、`authoring_document_v1.py`、`contracts/platform-v1.manifest.json` | 仅由 `tools/publish-contract.py` 机械发布；发布一致性检查通过。 |

`openScenario`整个目录缺失时序列化不增加字段；显式null也不补证据。旧资产规范JSON摘要固定为 `ab801eb00dc8e589404b88b073bcb546e6a485eb19b5a5f33ce1c3c8574e4a88`，旧环境摘要固定为 `cc9545f90d4328dba453e95243784909dbf66902d8a64836158100333628d4ec`。这两项值在本轮加字段前实际采集，不是修改后的自洽值。

太阳照度单位按锁定 `scenariogeneration 0.16.7` 的 `utils.py` Sun 文档核对为lux。轴 `maxSteering` 特别使用OpenSCENARIO弧度，不与编辑器Pose的度混用。路面缩放是OpenSCENARIO无量纲量，由目录来源给依据，与道路物理μ分别保留。

## 验证

| 范围 | 结果 | 日志 |
| --- | --- | --- |
| 模块 `test_contracts.py` | 76通过；2项既有依赖弃用警告 | `evidence/production-completion/stage1/schema-api.txt` |
| Web两个契约文件 | 142通过 | `evidence/production-completion/stage1/schema-web.txt` |
| Web类型检查 | 通过 | `evidence/production-completion/stage1/schema-typecheck.txt` |
| 平台authoring与车辆动力学兼容 | 31通过 | `evidence/production-completion/stage1/schema-platform.txt` |
| 机械发布检查及指定文件diff检查 | 通过 | `publish-contract.py --check`；`git diff --check` |
| RUN-01原定向基线补留日志 | 93通过 | `evidence/production-completion/stage0/run-baseline.txt`；头部明确日志为带本轮schema工作树的补跑，非伪称纯阶段0快照 |

这里没有将目录保存计作OpenSCENARIO工具通过或CARLA参数生效。资产/环境表单留待已授权后续阶段；当前正式导出缺证据目录须明确拒绝。全量模块与生产构建由阶段1总门禁汇总，平台既有失败不改判据。
