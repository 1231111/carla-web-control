# CARLA 工作站测试配置与制动 API

对应总规格 V1.2.5 §51–52、技术设计 B0075/B0081/B0087/B0089 及图10–11。

| 工作站入口 | 实现 | 运行边界 |
|---|---|---|
| 制动算法 | 内置提前制动、HTTP(S) 插件，同一版本化 JSON 接口；新建/更新、选入历史版本、冻结 Run 绑定、审计逐步回执 | 已确认过的本地控制优先保护；真实回环服务在隔离世界验证。正式后台尚未加载 |
| 交通流 | 精确车辆蓝图、批量数量、道路前方距离、间距和目标车速，网关原生生成并交给 Traffic Manager | 有界批量投放，无持续按小时到达率发生器；预期速度由 TM 执行 |
| 行人剧本 | 初始横向位置、数量、间距；1–12段等待、匀速、转向，按 CARLA 仿真秒推进；剧本完成停止行走，可移除本批 | 航向相对投放时自车。同一群体共享一套剧本；尚未经当前用户世界实测 |
| 场景导入 | 平台 JSON 保存到原场景/版本模型；匹配网关、地图世界、车和传感器的原生版本可在 Run 中选用；标准 XML 可预览/保存/下载原件 | XOSC 剧情和 XODR 路网尚无从原件实例化进该世界的运行入口 |

实现文件集中在工作站 `modules/live-engine` 的三个新面板、配置模型/服务、工作站入口和 Run 面板。网关使用 `application/runtime/{participant_plans,braking_contract,brake_service_client,pid_baseline,carla_runtime_provider}.py`、`interfaces/http/participant_controller.py`、`infrastructure/carla/participant_adapter.py` 和 bootstrap 装配；业务端复用原 Scenario/Algorithm/Run，通过 `braking_plugin_contract.py`、`standard_scene_files.py` 和原 main/preflight 接线。

制动契约详见同目录 `braking-api.md`，包括可下载 Schema、完整请求/响应、单位、截止、错帧与安全处理。前端仅提交配置或显式动作。保持单个世界写入所有者，制动回执记录外部返回、本地请求、最终实际下发与源帧。新接口 `/api/scenario/participants`、`/apply`、`/stop` 查询/建立/清理批次；保留 requestId 和 Actor ID 核对重复请求及部分失败。

## 验证

- Vue 全量 807/807，生产类型检查与构建通过；日志 `workstation-config-vue.log`、`workstation-config-build.log`。最终 Schema 随静态资源分发。此轮验证了组件点击、选择和服务接口，无浏览器截图验收。
- 后端 discover 全量 421/421，适用平台运行/预检/文件存储等回归 103/103，日志 `workstation-config-backend.log`、`workstation-config-platform.log`。
- 实际本机 HTTP 传输：同一已注册算法保存三个版本，同一场景分别建 Run，v1/v2 分别施加 0.2/0.7，错帧版本在第1步请求全制动并中止进一步推进，各 Run 确认 STOPPED、恢复原设置并释放租约。该链路使用隔离的世界句柄。另用已安装的官方 CARLA PID 验证两个 HTTP 插件输出，测试期间未连接现场车辆。
- 场景导入：隔离业务存储核对原生 JSON 身份及新版本；CARLA 自带 Town10HD_Opt.xodr 的108条道路和9个路口，上传下载原件字节一致。
- 当前运行服务只读检查：5173 可提供工作站与 Schema；8001 原世界连接正常、ego 34、runLifecycle=false，新的参与者路由返回404；8000 项目代理返回503。旧网关重载与业务服务启动此前被自动审批拒绝，仅返回 blocked by policy。正式闭环、现场参与者运动、外部 HIL 和持续20 Hz 均未验收。部署恢复步骤见同目录 `manual-recovery.md`。
