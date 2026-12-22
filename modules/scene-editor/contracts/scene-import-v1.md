# `aw-hil.scene-import/1`

这是阶段 7 的只读导入准入契约。它只验证阶段 6 的固定 ZIP，不建立第二场景库、不创建 Run，也不表示 CARLA 已加载。

## 输入与校验

`POST /api/v1/scene-import/validate` 接受 ZIP 二进制。包最多 8 MiB，最多三个未压缩成员：`manifest.json`、`scene.xosc` 和可选一个 `.xodr`。成员名只能是相对 POSIX 路径，禁止重复、压缩、绝对路径、父目录和额外文件。

清单必须是 `aw-hil.scene-export/1`，包含场景编号、不可变版本、资产目录和成员 SHA-256。`scene.xosc` 通过阶段 6 的 OpenSCENARIO 1.0 子集守卫；自定义道路必须与 `RoadNetwork/LogicFile` 路径和摘要逐字节一致，内置 `carla-map/` 不附带道路原件。响应的 `engineVerified` 恒为 `false`，状态为 `validated-offline`。

## 真机脚本

`tools/carla_import_verify.py` 在用户 GPU 工作站运行。它先执行上述离线准入，再连接指定 CARLA RPC，按明确蓝图生成道路世界和 Actor，逐个回读位置/航向，最后销毁本次生成的 Actor 并确认清理。行人和障碍物需要 `--blueprint-map` 显式映射，缺失时拒绝猜测。

脚本输出 JSON 检查项 `PASS/FAIL`、`engineVerified`、`cleanupVerified` 和 `productionAccepted=false`。没有 CARLA Python API、道路加载失败、蓝图缺失、生成失败、回读超差或清理失败均返回失败码；脚本不会启动 CARLA、不会改变 Run 或租约，也不会自动重试未知结果。
