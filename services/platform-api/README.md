# AW-HIL Platform API

管理服务负责场景、算法、任务、Run 编排、数据归档和测评。CARLA 网关负责引擎连接与控制。

## 启动

Windows 使用仓库根目录的 `start_all.bat`。独立启动管理服务可使用 `services/platform-api/run.sh`，默认端口 8000。通过 `AW_HIL_CARLA_GATEWAY_URL` 配置可访问的 8001 网关。启用 Run 执行时设置 `AW_HIL_ENABLE_GATEWAY_EXECUTION=1`，并从部署环境提供与网关一致的执行凭证。

## 验证

```bash
curl -f http://localhost:8000/health
curl -f http://localhost:8000/api/v1/engine/status
curl -f http://localhost:8000/api/v1/engine/gateway
curl -f http://localhost:8000/api/v1/precision/report
```

网关不可用时，管理 API 仍提供业务数据。Run 仅接受 `carla-gateway`，开始前核对场景、算法版本及原生会话来源。传感器精度报告在缺少标定证据时显示未实测。场景草稿和已有历史归档通过正常业务接口查询。

OpenAPI 见 `http://localhost:8000/docs`。真实车辆控制入口在工作站的 CARLA 面板。
