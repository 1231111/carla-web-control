# 阶段 6：正式 OpenSCENARIO 导出（离线门禁）

本阶段增加 `aw-hil.scene-export/1`，没有调用 CARLA、ScenarioRunner 或现场世界；`engineVerified=false`、`productionAccepted=false`。

## 已完成

- 结构化导出请求强制场景/不可变版本/文档摘要/道路绑定/精确 Actor 资产目录。
- 资产尺寸、车辆性能/轴/轴距、行人和障碍物质量缺失时拒绝，不继承旧 `pipeline.py` 的固定默认值。
- OpenSCENARIO 1.0 子集导出保留道路、时长、位姿、速度和路线；行为动作当前没有确定执行映射，全部显式拒绝，不写入伪动作元数据。航向只在 `WorldPosition.h` 处从度转换为弧度一次。
- 自定义道路逐字节放入 ZIP，清单记录场景、版本、文档、道路、资产和成员摘要；manifest 不自引用。
- XML 解析禁止 DTD/实体/网络，拒绝未知元素、重复实体、非法道路路径、悬挂引用和非 1.0 文件头。
- 未实现确定语义映射的跟车、切入、横穿、逆行、闯红灯行为明确拒绝，不静默丢弃。
- `ESMINI_BIN` 未配置返回 `not-configured` 且 `passed=null`；配置入口使用有限超时、输出上限和临时目录。没有 ScenarioRunner 执行入口。

## 证据

- 新增定向导出测试 9/9 通过，包含自定义道路暂存、输出超限终止和未配置门禁。
- 场景模块 API 全量 250 项通过，2 个既有依赖弃用警告。
- 新增生产 Python 文件 `py_compile` 和 `git diff --check` 通过。

## 未完成

esmini 二进制尚未下载/锁定/运行；ScenarioRunner 与 CARLA 真机复读留在阶段 7 受控环境。现有 `aw-hil.scene-pipeline/1` 保持兼容，不能将其结果当作本阶段正式导出证据。


2026-12-23合并说明：本报告保留主线离线导出合同历史；精确资产/动力学标准定义及真实esmini制作包续作见[并行标准制作报告](stage6-authoring-standard.md)。两者的测试时间与范围独立，不能由离线准入推断CARLA生产验收通过。
