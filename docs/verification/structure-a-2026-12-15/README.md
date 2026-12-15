# 阶段 A 结构收敛与真实 Run 复核

## 迁移与边界

总规格 §76.1 覆盖 §75 中的旧标题、§42 的独立入口约束。§74.4 的隔离试验仍独立，正式 Run 的参数应用必须另有事务证据。原主分支基线 `c7a0498`。无新数据库或依赖。

| 一级入口 | 原模块与兼容路径 |
|---|---|
| 仿真工作台 | dashboard 作为工作台首页，workstation、live-engine、simulation 保留编辑器与驾驶视口。`/closed-loop` 重定向运行控制，仅打开视图 |
| 测试任务 | tasks 与 projects 联动，按项目筛选任务及计划，从任务恢复工作台绑定 |
| 场景与资产 | scenarios、resource-library、resources 归入同组，保留原资源版本与导入 |
| 算法与云控 | algorithms、cloud-control 归同组，多车执行在正式服务与四车回读前阻塞 |
| 测评报告 | evaluation、reports、data-center、requirements 汇合，Run ID 可跨页筛选，100 条历史原文和 17 项当前能力分开标注 |

移除重复导航和独立闭环页面入口。系统管理在头像，原业务代码、深链和数据均保留。工作台七槽和多车云控槽采用草稿、取消、任务提交回读、只读预检及显式创建 Run。创建仍为 CREATED，初始化成功才有引擎确认。未确认写入仅做只读核对。

管理 API 维护任务、版本、能力注册表 `GET /api/v1/capability-registry` 与测评。独立仿真运行时负责世界独占、回读与执行。算法只接收数据和返回控制。数据服务沿用平台的 carla_run_archive、carla_wal、replay_store、data_center 和 evaluation_store 模块，与原生归档通过 Run ID 关联，不另启数据库或网络服务。自建云控为后续独立部署服务，BSM 测试注入留在仿真测试侧。硬件未接入。

部署时先更新 CARLA 1.0 网关，再更新平台 API 与前端。保留原数据目录，旧 Run 和旧回放保持原契约，旧场景无需重写。新模式应重新采集原生场景，按项目、算法、场景、评价版本创建测试任务。读取 `/api/v1/test-tasks/{id}/preflight` 的 `binding.simulationSnapshot.sha256`，以 `taskId` 和 `expectedSimulationSnapshotHash` 创建 Run。版本冲突拒绝写入。Run 初始化重新核对地图、世界、自车、传感器和天气。回放与自动测评对照同一快照，JSON 保留明细，PDF 列出摘要及条款映射。摘要用于一致性核对，不能证明证据独立性。旧报告无冻结数据时不得用当前注册表补齐。

## 验证

- 平台 `python -m unittest discover -s services/platform-api` 581 项，网关 `python -m unittest discover -s backend` 776 项。Python 3.12，临时目录，匹配的 CARLA 1.0 客户端。
- 前端 `npm.cmd run test -- --minWorkers=1 --maxWorkers=3 --reporter=dot`，84 个文件 969 项。`npm.cmd run build` 包含 vue-tsc 和 Vite。存在大于 500 kB 的构建块警告。`node scripts/verify-navigation.cjs` 在 Chrome 的 1920×1080 与 1366×768 隔离数据下通过。首次新增报告路由测试缺少 meta，补全挂载上下文后全量通过。
- [原会话只读回读](native-map.json)来自 CARLA 1.0 Town10HD_Opt，Model 3 原生质量 1850 kg。校验两次原生采集和第三次 OpenDRIVE 内容摘要。此值不是实车称重。
- 关闭空闲工作站引擎后，以 `python backend/scripts/verify_sensor_algorithm.py --carla-root "$env:CARLA_ROOT" --port 24840 --guard-resources --algorithm-http keep-alive --client-workers 2 --startup-timeout 120 --continuous --continuous-steps 35 --archive-mode realtime-wal` 运行隔离实例。严格模式改用 `--archive-mode strict`，暂停模式用 `--pause-resume` 替换两个连续循环选项。独立临时数据目录，真实 CARLA、LiDAR 和毫米波雷达，NullRHI，确定性 HTTP 测试算法。经正式任务、原生场景、算法版本、预检、Run、初始化、控制、归档及自动测评接口执行，重启管理端复核关联与原始帧摘要。
- [严格模式](strict.json)正常组 35 步，34 次控制，行驶 4.947 m，最慢 50.038 ms，1 次超过内部预算。[实时 WAL](wal.json)同样 35 步，最慢 47.243 ms，0 次超期。两种模式另各跑 7 步过期帧工况，均安全停车。[暂停恢复](pause-resume.json)12 帧，连续且未缺失。
- 新增重启任务聚合核对时，[首次额外断言失败](restart-assertion-failure.json)。故障组 7 帧均保存，但最后一次命令触发安全停止，未完成预定算法序列，原判据将其标为 incomplete。修正验证器误要求故障组正常完成的错误，保留归档完整性、零缺失、独立停车次数和任务状态检查。[复验](restart-recheck.json)正常组 35 步完整、故障组 7 步中断，结果符合预期。原有实时和生产门槛未改。

以上验证限单车软件在环和结构兼容。无真实被测模型、交付硬件渲染、四车调度、实车留出集或长稳证据。`productionAccepted=false`。
