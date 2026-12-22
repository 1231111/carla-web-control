# 阶段 7 设计与预登记：CARLA 导入运行链

阶段 6 离线导出契约已通过，阶段 7 本轮只增加导入准入和用户 GPU 真机验证脚本。当前机器没有 CARLA 运行环境，禁止启动现场或把离线结果写成引擎通过。productionAccepted=false。

## 边界

- `aw-hil.scene-import/1` 只读接收阶段 6 固定 ZIP，验证成员白名单、路径、SHA、XOSC 1.0 子集、道路原件和场景身份；不保存第二份场景库，不创建 Run，不接租约/动力学/云控。
- `tools/carla_import_verify.py` 在用户 GPU 机器执行真实 CARLA API：连接、按 XOSC 实体查找蓝图、生成道路世界（仅自定义 XODR）/读取现有地图、生成 Actor、逐个回读位姿和速度、失败时清理已生成 Actor。所有检查输出 JSON PASS/FAIL。
- 资产蓝图必须在 XOSC 中明确且能被 CARLA 蓝图库查到；缺失时拒绝，不按名称猜测或静默替换。行人/障碍物若没有明确蓝图映射通过 `--blueprint-map` 提供，缺映射即失败。
- 真实 CARLA、道路加载、Actor 回读、清理和任务联动必须在 GPU 机器执行；本阶段只提供可执行脚本和离线拒绝测试。

## 故障与清理

导入包损坏、路径穿越、哈希不符、XOSC 结构错误、蓝图缺失、道路加载失败、Actor 生成失败、位姿偏差和回读异常均为 FAIL。脚本记录已生成 Actor ID，在 `finally` 中逐个 `destroy()`，再回读 `is_alive`；清理失败使总结果 FAIL。未知连接/超时不自动重发。

## 预登记文件

新增 `api/app/authoring_import.py`、`import_routes.py`、对应测试、`contracts/scene-import-v1.md`、`docs/stage7-design.md`、`docs/stage7.md`、`tools/carla_import_verify.py`。仅修改 `api/app/main.py` 接入只读验证路由；不修改旧 `pipeline.py`、Run、租约、动力学、云控或平台执行网关。

## 门禁

离线导入测试全过、脚本静态编译通过；真机脚本未执行前只能写“未验”。真机报告必须同时包含连接、道路、每个 Actor 生成/回读、清理和 overall PASS/FAIL，且不设置 `productionAccepted=true`。