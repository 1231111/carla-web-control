# 阶段一 · 单车制动复测

**本地候选，真机待验。** productionAccepted=false。基线 99963e00e6f4b4339ea27a9e7c6d58d258c40d9d，开发时 master 与 origin/master 另有 a4794f4030238fad583638e6b4c23014c44f25e7，含原 32 项与用户状态文件。本次不改动该文件。原始 SHA-256 为 `105D3FDAD969556A3D085BAD0A395882AD5E0571F7A86EF01627CB0D3719D673`。

## 预登记对照

工作站记录根目录为 `D:\carla-stage1-20261218-092401`。原始时间戳以采集主机为准。参见[本轮设计](design.md)与[上轮登记](../dynamics-repair-99963e0/README.md)。用户复核后沿用原 32 项，另批准四组最小回归修复、阶段一准入与中断处置。以下文件名相对于相应模块。

| 分组与预登记 | 实际变更 |
| --- | --- |
| 账本 performance-plan.md | backend/application/runtime 下 execution_kernel.py、execution_service.py，backend/test_execution_service.py。消除容量检查重复复制 |
| 恢复 recovery.md、checkpoint-plan.md、checkpoint-design-final.md | services/platform-api 下 app/gateway_execution.py、app/gateway_recovery.py、app/main.py、test_gateway_execution_chain.py。过期、隔离、未知终态、Windows 原子发布 |
| 四车 fleet.md | backend/application/runtime/cloud_fleet.py、backend/test_shared_simulation.py。未确认停车或时钟时禁止执行后续物理写入 |
| 滑行 coast.md | backend/scripts 下 neutral_coast_bench.py、public_coastdown.py，backend/test_public_coastdown.py。历史版本及字节固定，实跑仍核对当前身份 |
| 旧预检与概览 stage1-design.md | services/platform-api/test_execution_preflight.py、apps/sim-workstation/src/app/views.test.ts。检查新记录冻结、旧记录终态与 Teleport 弹窗 |
| 访问 access-design.md、audit-review.md、loopback-review.md | services/platform-api 下 app/run_access.py、app/main.py、test_run_access.py、test_execution_preflight.py、test_management.py、test_fleet_runs.py。权限、审计关联、回环凭据隔离 |
| 工作站 access-frontend.md | apps/sim-workstation/src 下 api.ts、modules/system/views/SystemView.vue、runAccess.test.ts。操作员凭据暂存与撤销 |
| 规格 stage1-design.md | PRODUCT_SPEC.md §78、docs/requirements-matrix.md、本目录 design.md 和 README.md。B1138 注册仍为 partial，本轮没有增加受支持的物理参数 |

## 回归与自检

离线结果清单 `offline-sha256.json` 的 SHA-256 为 `D198FC66BFD69F0EC276DF1E60805B5FF012A6F5B7ECDA04120B31F08E5EC9E8`。按实际执行项计数，unittest 发现包含导入的测试类，不作为独立用例覆盖率。

| 门禁 | 证据及边界 |
| --- | --- |
| 设计与契约 | design.md、§78。保留原 API v1、历史输入及恢复文件格式。控制请求须显式配置身份 |
| 正确性 | gateway-full2 963 项，platform-full4 768 项，launcher-full1 99 项，cloud-full1 9 项，workstation-full2 1114 项通过。workstation-build2 类型检查和构建成功，Vite 有大分块告警 |
| 故障注入 | test_execution_service 覆盖账本上限、重复并发、时钟、乱序和持有者标记。test_gateway_execution_chain 覆盖超时丢响应、迟到续租、管理与网关重建、未知写入和磁盘故障。test_run_access 覆盖伪造、跨用户、磁盘满和并发健康探测。均为软件验证 |
| 失败追溯 | platform-full2 重启探测经代理收到空 502，proxy-failure.log 复现，回环直连。platform-full3 检查点替换权限错误，两盘单写亦复现。新实现保有写句柄直至同目录发布，生产读者允许切换，外部独占时仍失败。win-rename-ex.log 两盘各 2400 次写读。最终回归保留全部原断言与故障注入 |
| 安全与观测 | 记录 creationRequestId、ownerId、原请求、代次及回执，故障保留锁。部署凭据不入工作站持久化。全站 IAM、手动驾驶入口、TLS 与台架身份不在本次验收内 |
| 性能 | ledger-bench-new 初测合计 P95 增加 11.7%，snapshot-red 复现重复复制。ledger-bench-fixed 同机交替各 1920 步，750.1→710.5 µs。access-bench-02 共 15360 次，240 人策略含审计写 P95 2.6558 ms，519.55 次/秒，工作集增加 1105920 字节，未观测到该进程显存使用。未计 CARLA 推进 |
| 收敛 | 25 个去重路径。未扩大账本、未调整物理与采样阈值、未切换其他阶段。测试数据与历史档案分开 |

## 真机门禁

本地候选提交后以同一 SHA 启动 CARLA 1.0，完整连续五轮后才允许推送。未执行的工况、0.9.16 实跑、独立实车精度、全站安全和长期可靠性均不可据此确认。
