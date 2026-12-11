# AI-STAR Windows 增量交付候选

交付版本为总规格 V1.2.17，基线提交为 `d28f14d131cd5916a989803afa4a574c5bc5a1a8`。候选包含源代码、测试、验收证据及工作站生产构建。增量包中的 `overlay/` 路径相对于仓库根，`workstation-dist/` 为独立的工作站构建产物，`manifest.json` 记录基线、相对路径、字节数和 SHA-256。部署验证应在独立基线副本中应用覆盖文件。

候选包覆盖仓库增量和工作站构建。Python、Node.js、CARLA 安装包和本机运行配置由目标环境提供。生产构建使用现有的同源代理路径。服务凭证由目标环境管理，历史运行数据按站点备份流程保存。整体验收结论及尚缺能力见 [生产验收报告](verification/production-acceptance-2026-12-10.md)。

## 安装与复验

1. 在目标机器准备 Windows、Python 3.12、Node.js 和已解压的 CARLA 安装包。项目可选择 CARLA 1.0 或 0.9.16。本轮新增能力实测使用 CARLA 1.0。自定义安装位置使用现有的 `CARLA_ROOT_1_0` 或 `CARLA_ROOT_0_9`。按受控部署配置提供外部算法服务的完整端点，使用 `AW_HIL_SENSOR_ALGORITHM_ENDPOINTS`。
2. 核对基线和增量包清单，在独立副本应用 `overlay/`，按现有项目依赖配置安装。先运行 `start_all.bat --check` 确认服务和端口。进入隔离验收环境后运行 `start_all.bat --carla-version 1.0`。服务日志位于 `%LOCALAPPDATA%\AI-STAR\runtime\logs`。
3. 检查 CARLA RPC 2000、管理服务 8000、网关 8001 和工作站 5173。打开 `/sim-workstation`，在「统一运行」核对世界、自车和传感器身份。应用双方升级后，已初始化的兼容 Run 会显示最多 240 步。以配置允许的真实算法完成运行、停止、归档和测评。必要时按 [算法接入说明](sensor-algorithm-http.md) 设置雷达采样率。
4. 在目标硬件记录渲染 FPS、各阶段用时、全链推进间隔、传感器样本覆盖以及恢复和重启后的回放。分别判定 20 Hz 闭环、单场景 60 FPS 和测试规则的必过项。以目标负载的实测结果决定现场切换。

隔离实测程序为 [verify_sensor_algorithm.py](../backend/scripts/verify_sensor_algorithm.py)。用匹配的 CARLA 1.0 Python 环境运行，传入 `--carla-root`、`--continuous`、`--compare-confirmation` 和 `--continuous-steps 128` 可复验两种确认方式及扩展运行。省略 `--compare-confirmation`，将 `--continuous-steps` 设为 240，可独立检查批次上限。

命令账本跨 Run 占用额度，启用新批次前由服务读取当前余量。活动 Run 如需维护，先停止、复核归档和释放租约。活动 Run 在管理进程崩溃后的恢复仍是独立交付门禁。

## 回退

通过「停止并恢复设置」确认终态，并显式释放租约。保存 Run ID 和归档复核结果，保留运行数据及会话恢复清单。在计划维护窗口中，使用切换前保存的代码及部署配置恢复管理端、网关和工作站。启动器会复用已健康运行的服务，因此版本切换须由部署流程重启对应服务进程，再复查世界、自车和摄像头身份。若命令结果未知，先从原服务读回执对账，按照当前所有权状态处理恢复。
