# 技术设计重构R00与R01报告

本轮已完成设计基线、正式CARLA会话观察契约和跨服务/页面核验代码。软件门禁通过，正式部署被自动安全策略阻止，因此整体重构与R01现场验收尚未完成。8000/8001目前停止；CARLA原世界仍保留，恢复清单和手动恢复命令已交付。

## 设计与范围

原文件SHA256为`a04b8099bf2eee120bf59a53c7f524fc0dcd832e9adde993db64b5d36a84fc37`，提取180个正文/表格块和20张图，逐条映射56项技术响应。用户批准四层架构与CARLA，并裁决图9不采用自动Demo回退及JPEG质量70；保留29指标/8必过项，执行类按4项追踪。根规格升为V1.2.0 §45，完整迁移顺序在`refactor-plan.md`。

## 已实现

- 8001独立`EngineSessionService`和controller，只读当前本地缓存，正式`GET /api/engine/session`；明确启动实例、64位十进制世界ID、真实源、缓存时钟/年龄、独立传感器来源和实际检测模型。断线、来源不符、旧代际、缺值和缓存失败明确反馈。没有Run创建、世界RPC或控制动作。
- 8000独立`EngineGatewayClient`和router，`GET /api/v1/engine/gateway`复用平台envelope；2秒总截止、单在途零队列、256KiB正文/16KiB头上限、取消释放、DNS任务有界。严格版本和字段校验，拒绝bool身份/非有限数/数字世界ID/重复JSON键；不重定向、不缓存旧会话、不回退旧接口或Demo。
- Vue现有车辆运行页增加`EngineGatewayPanel`，通过管理服务核对真实来源；精确保留世界字符串，刷新单在途，4秒截止，换源/失联/卸载晚回拒收。保留手动/自动驾驶和独立工作站布局。
- 观察能力与执行能力分离。当前只有observe为true，统一Run、同步步进、暂停、原始数据归档及算法执行均如实为false；`executionReady=false`。没有假造Run、测评、HIL接入或20Hz达标。

## 文件

8001新增`backend/application/runtime/{__init__,engine_session}.py`、`backend/interfaces/http/engine_session_controller.py`、`backend/test_engine_session.py`，`backend/bootstrap.py`仅增加依赖注入和路由接线。

8000新增`services/platform-api/app/engine_gateway.py`、`engine_gateway_controller.py`、`services/platform-api/test_engine_gateway.py`，`app/main.py`仅增加import与路由注册。

Vue新增`modules/live-engine/services/engineGateway.ts`及测试、`components/EngineGatewayPanel.vue`及测试，调整`LiveControlView.vue`和既有集成测试隔离stub。未新增依赖、框架、数据库或运行服务种类。

文档包含原文/图像提取、需求映射、JSON Schema、迁移计划、本报告、手动恢复说明及规格/README/进展/假设/追踪更新。未改原Word；未删除或覆盖既有业务数据，未重置已有用户修改或Git暂存。

## 测试与构建

| 项目 | 结果 |
|---|---|
| backend全量 | 257/257，通过，37.625秒；`r01-backend-tests.log` |
| 8000新网关与Run/管理/回放/测评/数据中心 | 163/163，通过，43.557秒；子代理实际执行，未保存为另一个全量日志 |
| Vue全量 | 724/724，通过；`r01-vue-tests.log` |
| Vue类型/生产构建 | 通过，Vite21.07秒；`r01-vue-build.log`，保留既有大chunk警告 |
| 8001来源/恢复/遥测/隔离聚焦 | 85/85，通过，含新会话14项 |
| Python编译与差异检查 | 修改Python文件编译通过，目标文件diff检查通过 |

管理侧旧HTTP测试初跑受到Windows系统代理干扰；仅在测试进程禁用urllib代理后重跑163项通过。没有修改用户代理设置、放宽断言或删除测试。隔离测试只证明软件契约与回归，不证明真实20Hz、硬件性能或正式部署。

## 部署状态与恢复

部署前重新捕获并验证当前世界/ego/camera/全部传感器，保存`r01-session-resume.json`。核对管理端没有活动Run后，停止原8001 PID33044与原8000 PID5380；原CARLA PID13404保留。随后启动新业务服务的命令被自动安全审批以`blocked by policy`拒绝，未提供具体原因，命令未执行。本轮没有重试被拒绝动作、替换工具或通过UI绕过。

拦截后只读核实8000/8001均无监听，CARLA仍运行。用户需按`manual-recovery.md`在本机PowerShell恢复两个业务进程；世界身份、传感器配置、正式跨服务契约及页面显示仍需恢复后实测。R01现场门禁未通过，停止推进会改变运行所有权的R02，避免在业务服务不可用时继续迁移。

## 未完成与所需输入

后续R02–R05包括真实Run所有权/状态确认、算法执行与20Hz闭环、按Run原始归档/完整性/测评、标准场景交换/云控/调度/权限加密/部署移交。实际硬件型号、协议、算法程序或服务地址和输入输出样例尚未提供；已向用户询问首批接入目标。没有这些资源不能将平台称为已完成实物HIL闭环。当前S640约2Hz只是先前感知显示采样，不等于20Hz。

R00设计基线完成，R01软件通过、部署受阻；整体平台重构未完成，不宣称P19/P21或招标全项验收。
