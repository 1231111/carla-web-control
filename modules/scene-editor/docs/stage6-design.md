# 阶段 6 设计与预登记：正式 OpenSCENARIO 导出

阶段 5 已提交 `57e1558`，本阶段只增加正式导出和离线校验边界，不接 CARLA 世界，不调用 ScenarioRunner，不修改 Run、租约、动力学、云控或旧 `aw-hil.scene-pipeline/1` 路径。`productionAccepted=false`。

## 根因

旧 `pipeline.py` 把完整制作文档投影成固定车辆尺寸、固定天气/日期/摩擦和默认 60 秒，并把度直接写入需要弧度的 `WorldPosition`；路线、行为、静态对象和资产版本没有成为导出门禁。因此旧接口只能作为历史兼容路径，不能作为正式出口。

## 正式契约

新增 `aw-hil.scene-export/1`。请求必须包含主平台场景身份、不可变版本身份、制作文档及其 SHA-256、道路引用/原件 SHA、每个 Actor 的精确资产版本与导出目录字段。缺少资产目录、道路原件、车辆尺寸/轴距/性能或环境映射时返回定位错误，不继承默认值。导出的 `WorldPosition.h` 只在一个明确位置执行度到弧度转换；文档和道路仍保持原始米制/度制。

输出是固定成员 ZIP：`scene.xosc`、可选 `road.xodr`、`manifest.json`。道路原件逐字节保留，清单记录源场景/版本/文档/道路/资产/工具摘要和每个成员摘要。OpenSCENARIO 仅支持已实现子集；跟车、切入、横穿、逆行、闯红灯等没有可靠标准映射时明确拒绝，不能把动作名称当成执行语义。

## 校验与工具边界

常开校验使用有界 XML 解析、禁止 DTD/实体/网络、版本头、元素白名单、引用闭包、相对道路路径和文档/资产/道路摘要核对。`ESMINI_BIN` 未配置时返回 `not-configured`，不计通过；配置后只在隔离临时目录、数组参数、单个有界槽、总时限和输出上限内运行。ScenarioRunner 完整配置解析可能加载 CARLA 世界，阶段 6 不调用它；真机复读留阶段 7。

## 预登记文件

允许新增：`api/app/export_contract.py`、`xosc_export.py`、`xosc_validation.py`、`offline_tool_runner.py`、`export_routes.py` 及四组测试、`contracts/scene-export-v1.md`、本报告和进度/需求矩阵更新。`api/app/main.py` 只接入新路由；`pipeline.py` 不改旧输出和旧错误判定。Web 导出入口与阶段 8 一并实施，本阶段不增加页面假按钮。

## 门禁

非法 XML、未知元素、外部路径、重复实体、缺资产字段、道路 SHA 不符、丢失时长/位姿/速度/路线/行为、弧度转换错误和不支持动作均有拒绝测试；无 `ESMINI_BIN` 永不报告通过；ZIP 成员及清单 SHA 可独立复读。通过后仍只表示离线导出契约通过，不表示 CARLA 或招标性能通过。
