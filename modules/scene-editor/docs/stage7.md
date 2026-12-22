# 阶段 7：CARLA 导入运行链（离线准入与真机脚本）

本阶段完成离线导入准入和 GPU 真机验证脚本，未连接 CARLA。`engineVerified=false`、`productionAccepted=false`。

## 完成项

- `aw-hil.scene-import/1` 验证阶段 6 ZIP 的成员白名单、未压缩约束、路径安全、摘要、XOSC 子集、道路引用和资产目录。
- 新增只读 `/api/v1/scene-import/validate`，不保存数据、不创建 Run、不接租约/动力学/云控。
- `carla_import_verify.py` 提供连接、道路生成、明确蓝图解析、Actor 生成、位置/航向回读和 finally 清理；缺 CARLA 客户端时只输出失败，不冒充通过。

## 证据

- 导出与导入定向测试 15 项通过（阶段 6 导出 9 + 阶段 7 导入 6）。
- 新增导入模块、路由和真机脚本 `py_compile` 通过。
- 尚未在 GPU/CARLA 机器运行脚本，未生成真机 PASS/FAIL 报告；该天然停点需用户提供 CARLA 运行窗口。

## 未完成

CARLA 世界加载、Actor 真实生成/位姿速度回读、失败清理实测、ScenarioRunner 复读和测试任务联动均未验。不能以本阶段离线结果宣称 CARLA 接入或招标性能达标。
