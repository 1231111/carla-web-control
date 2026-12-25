# `aw-hil.scene-import/1`

这是阶段 7 的只读导入准入契约。它只验证阶段 6 的固定 ZIP，不建立第二场景库、不创建 Run，也不表示 CARLA 已加载。

## 输入与校验

`POST /api/v1/scene-import/validate` 接受 ZIP 二进制。包最多 8 MiB，最多三个未压缩成员：`manifest.json`、`scene.xosc` 和可选一个 `.xodr`。成员名只能是相对 POSIX 路径，禁止重复、压缩、绝对路径、父目录和额外文件。

清单必须是 `aw-hil.scene-export/1`，包含场景编号、不可变版本、资产目录和成员 SHA-256。`scene.xosc` 通过阶段 6 的 OpenSCENARIO 1.0 子集守卫；自定义道路必须与 `RoadNetwork/LogicFile` 路径和摘要逐字节一致，内置 `carla-map/` 不附带道路原件。响应的 `engineVerified` 恒为 `false`，状态为 `validated-offline`。

## 真机脚本

`tools/carla_import_verify.py` 已替换为平台 HTTP 正式任务/Run 验证器。离线 ZIP 准入不授予世界写入权，也不成为运行时权威输入。验证器只接受已冻结任务编号和显式有限步数，先 GET 任务及 preflight，再将 `binding.simulationSnapshot.sha256` 作为 `expectedSimulationSnapshotHash` 创建正式 Run；准备、启动、算法推进、停止、释放均经平台原有接口。唯一 simulation-runtime 持有租约与 CARLA SDK，脚本不导入 SDK、不连接 CARLA RPC、不创建第二世界写者。

脚本报告契约为 `aw-hil.scene-import-verification/2`，与只读 `scene-import/1` 分开。逐项检查冻结计划/文档/快照摘要、四阶段原命令/租约/栅栏交接证明、道路原件与原生语义、逐 Actor 精确资产/蓝图/坐标/速度/动力学、原生天气、等效轮胎 μ、算法帧、连续无残留帧和清理交接。使用既定位置0.02米、航向0.1度、初速0.05米/秒、天气1e-4容差，不提供放宽选项。

`cleanupVerified` 仅表示已回读原生恢复/销毁，准备输入按 `same-lease-release` 在正式释放时清空；`leaseReleased` 单独表示原租约释放已核对。全部通过才 `engineVerified=true`，`productionAccepted` 始终为 false。部分失败恢复不改变原 Run 失败结论。每个 POST 只发送一次，未知结果只 GET 原 Run/原回执；找不到回执不重发。报告保留业务 recordId 与引擎 runId，二者不混用。

源码包及运行包均包含独立标准库脚本。凭据来自环境或文件，不写入报告；禁止跨地址重定向，HTTP/JSON大小与等待有界。命令、退出码和真实验证边界见 [使用流程](../docs/user-guide.md)。本轮只验证隔离 HTTP 协议与包内运行，未连接 CARLA 或部署新8010制品，真机结果仍未验。
