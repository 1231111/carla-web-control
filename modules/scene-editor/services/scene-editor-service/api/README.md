# 场景编辑网关

网关提供场景接口转发、标准文件生成及离线校验。场景和版本只存于主平台。网关不持有主平台源码，不保存另一套场景数据。

## 独立安装与验证

使用 Python 3.12 新建并激活独立虚拟环境，在本目录执行下列命令。部署只需前两行。测试锁引用运行锁。

```sh
python -m pip install -r requirements.lock
python -m pip check
python -m pip install -r requirements-dev.lock
python -m pip check
python -m pytest -ra
```

`requirements.txt` 保留原始直接依赖，`requirements.lock` 固定本次解析得到的运行依赖版本。两个锁文件在 Windows x86_64、Python 3.12 的干净环境中验证。其他系统需重新验证二进制依赖可用性。

## 入口和配置

开发环境仅提供 API 时，在本目录执行 `python -I -B -m uvicorn app.main:app --app-dir . --host 127.0.0.1 --port 8010`。

发布时将 `SCENE_EDITOR_STATIC_DIR` 配置为受信任的前端构建目录绝对路径，例如模块内 `web/dist` 的完整路径。在本目录执行 `python -I -B -m uvicorn app.site:app --app-dir . --host 127.0.0.1 --port 8010`。外部访问按部署环境配置网络边界。构建目录只放公开资源和相应许可证，禁止放置密钥、日志和业务数据。

| 配置 | 默认值 | 用途 |
|---|---|---|
| `PLATFORM_API_URL` | `http://127.0.0.1:8000` | 主平台 HTTP 服务根地址，路径由网关补齐 |
| `SCENE_EDITOR_UPSTREAM_TIMEOUT` | 15 秒 | HTTPX 的上游请求超时配置 |
| `SCENE_EDITOR_STATIC_DIR` | 空 | 仅 `app.site:app` 使用。空值或相对路径不提供静态站点 |
| `ESMINI_BIN` | 未配置 | 可选离线校验程序 |
| `SCENARIO_RUNNER_CMD` | 未配置 | 外部执行器。共享仿真环境应保持未配置，避免绕过平台世界控制权 |

`GET /health` 只检查网关进程。上游不可用时应明确返回失败。测试使用隔离的 HTTP 上游夹具，不能替代真实身份登录、保存回读、esmini 或 CARLA 实测。正式运行仍走主平台冻结、租约、仿真网关和原生回读。详见[接口契约](../contracts/API.md)。
