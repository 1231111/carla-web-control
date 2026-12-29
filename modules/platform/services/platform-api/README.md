# AW-HIL Platform API

平台服务负责场景、算法、任务、Run 编排、工作站实时桥接、数据归档和测评。单车和四车共用 CARLA 仿真运行时，由其负责引擎连接与控制。

## 启动

Windows 使用仓库根目录的 `start_all.bat`。独立启动管理服务可使用 `modules/platform/services/platform-api/run.sh`，默认端口 8000。平台登录和场景 SSO 要求 `AW_HIL_AUTH_REDIS_URL` 指向可用 Redis，并启用 `AW_HIL_REQUIRE_PLATFORM_SESSION=1`；Windows 根入口和 `run.sh` 默认设置，Docker Compose 提供带 AOF 的本机 Redis。Redis 不可达时登录和受保护 API fail-closed，不回退内存会话或默认 admin。首次登录复用既有用户编号及管理员签发的运行凭据；Redis 不保存原始凭据。通过 `AW_HIL_CARLA_GATEWAY_URL` 配置可访问的 8001 网关。启用 Run 执行时设置 `AW_HIL_ENABLE_GATEWAY_EXECUTION=1`，并从部署环境提供与网关一致的执行凭据。

工作站的 `VITE_BACKEND_URL` 只指向平台。开发与预览使用 `vite.platform.config.ts`，工作站实时 HTTP 与 WebSocket 都由平台转发。前端不得携带运行时凭据。四车隔离开关、专属目录及共用运行时启动命令见[隔离部署手册](../../docs/cloud-fleet-deployment.md)。

## 归档与历史迁移

`/api/v1/runs` 提供统一目录、摘要、时间线与原生帧详情。管理员或操作员可用 `POST /api/v1/runs/backfill` 分批回填已核验的历史档案。对象与 SQLite 关系索引位于 `AW_HIL_MANAGEMENT_DIR/run-repository`，备份时连同源档和审计一起保留。详见[部署与迁移说明](../../docs/run-deployment-migration.md)。

## 验证

```bash
curl -f http://localhost:8000/health
curl -f http://localhost:8000/api/v1/engine/status
curl -f http://localhost:8000/api/v1/engine/gateway
curl -f http://localhost:8000/api/v1/precision/report
```

网关不可用时，管理 API 仍提供业务数据。Run 仅接受 `carla-gateway`，开始前核对场景、算法版本及原生会话来源。传感器精度报告在缺少标定证据时显示未实测。场景草稿和已有历史归档通过正常业务接口查询。

OpenAPI 见 `http://localhost:8000/docs`。真实车辆控制入口在工作站的 CARLA 面板。

## Agent 记忆

平台内可选的 PostgreSQL 记忆模块提供用户、会话和任务隔离的记忆读写、词法检索、上下文快照、版本冲突、检查点和未知操作恢复；Planner/Executor 只提供接入合同。配置、迁移、权限、API 和测试说明见 [Agent memory](modules/platform/modules/agent_memory/README.md)，独立制品部署见 [DEPLOY.md](DEPLOY.md)。未配置 PostgreSQL 不影响平台启动，不会连接默认数据库或执行车辆操作。

## 后端测试源码

测试与共用fixture只保留在各自 `modules/**/tests/`。根目录的旧测试转发已移除，模块测试入口继续通过所属 `deploy/check.py --test --runner pytest` 发现同一份测试。平台服务的测试入口为 `modules/platform/modules/system/tests/test_standalone_entry.py`。

同名独立服务工程与平台内管理模块承担不同运行职责，进程以仓库 `modules/processes.json` 为准。`app/*.py` 当前保留运行中使用的兼容导入，它们与canonical实现解析为同一模块对象。此次测试转发清理未删除CARLA版本选择、运行协议或历史业务数据。
