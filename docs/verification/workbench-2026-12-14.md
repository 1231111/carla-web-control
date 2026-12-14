# 仿真工作台与接口清理验收记录

2026-12-14 · V1.2.38 · 总规格 §75

## 变更范围

按用户确认的桌面无后缀 HTML 重构 Vue 管理端。侧栏只显示仿真工作台、测试任务、场景库、算法模型和测评报告。系统管理、资源监控及技术需求追踪从右上角头像进入。既有管理路由和兼容地址可直接访问。

- `apps/sim-workstation/src/app/`、`src/router.ts`、`index.html` 更新管理布局、路由、主题、搜索和数据摘要。场景、任务、模型支持搜索后定位，任务表单由用户提交。
- `src/modules/dashboard/views/` 使用真实相机、五步流程、七个配置入口和可折叠的检查器、监控与四路传感器小窗。模型名称只在登记版本与运行快照吻合时显示。未观测到的天气、告警和进度不填入示例数值。
- `src/modules/live-engine/` 复用现有会话、驾驶画面、点云和遥测。保留独立工作站和显式操作。管理页仅观察，切换页面不发起车控。
- `src/modules/{tasks,scenarios,algorithms,evaluation}/` 调整业务页和筛选。项目、测试计划、资源、测评指标、规则及数据中心保留独立页面。
- `src/modules/{simulation,workstation,closed-loop,cloud-control}/` 清理失效的控制与轮询。无实时帧时仍可编辑、撤销和保存草稿。历史回放数据隔离，离开页面释放订阅和定时器。
- 更新相关 Vitest 测试、Vite 代理、Docker 构建文件、部署说明及受版本控制的 `dist/`。未添加依赖，未修改业务服务、引擎或持久化数据模型。

## 前端 API

从 `src/api.ts` 移除以下 14 个方法。后端接口和既有记录保留。

| 原因 | 方法 |
| --- | --- |
| 业务页面未使用的详情读取 | getTestPlan、getMetric、getEvaluationRule、getEvaluation、getUser |
| 没有界面调用的独立请求 | validateScenario、publishScenarioVersion |
| 旧服务已退役 | triggerParticipant、setEnvironment、setVehicleControl、getSensorConfig、setSensorConfig、scanSensors |
| 固定拒绝的旧重启入口 | restartRun |

另移除旧 Run WebSocket、直连相机与点云请求、合成 BSM 轮询及导出和管理端旧 WebSocket 代理。保留 `/api`、`/engine-api`、`/engine-ws`、场景保存与本地校验、版本读取和历史回放。网关模式不再每 500 毫秒重复读运行帧。

## 验证与边界

- `npm.cmd test -- --maxWorkers=4` 通过 82 个测试文件、949 项用例。覆盖菜单、权限显示、选择定位、请求取消、失败状态、无快照编辑、历史回放和退役请求防回归。
- `npm.cmd run build` 通过 Vue 类型检查和 Vite 生产构建。Vite 仍提示入口和 GLTFLoader 产物超过 500 kB。未执行 Docker 部署。
- Chromium 实机只读检查覆盖相机、点云、监控、检查器、全屏、四个业务入口、任务新建表单、搜索定位、头像系统管理和独立工作站。该轮检查前后地图、自车和相机标识相同。未发送写请求，未启动 Run、切图、连接或重建车辆。
- 生产包预览复测 1366×768、1920×1080、390×844，工作台无横向溢出。配置弹窗、场景详情、头像菜单、回放列表均可用。拦截管理及引擎请求时显示不可用状态，缺失统计显示破折号。未出现页面脚本异常或写请求。
- 后续现场网关报告 CARLA 连接超时，页面显示未连接。未重启外部服务。测试结果仅覆盖前端变更，不判定实时仿真或动力学精度验收通过。
