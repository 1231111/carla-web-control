# S1 管理平台服务

制品包含独立入口 `main.py`、业务模块 `app/`、依赖清单及配置示例。使用 Python 3.12 和专用虚拟环境。在制品根目录安装依赖。

```sh
python -m pip install -r requirements.txt
```

按 `config/service.env.example` 在进程管理器中注入环境变量。程序不自动加载示例文件。首次启动前配置独立的管理、场景、测评、数据中心及回放目录。各目录由本服务持有，不能指向其他服务的存储。原有记录应按已批准的数据迁移流程单独处理。

- `AW_HIL_WORKSTATION_ORIGINS` 应匹配工作站的实际来源。由 S1 的前置代理将 `/api`、`/engine-api` 和 `/engine-ws` 转发到本服务，保留原始 Host 和 Origin。WebSocket 需要支持升级。
- `AW_HIL_CARLA_GATEWAY_URL` 指向 S1 上单独运行的仿真网关。平台不会启动或更换引擎。独立制品不接入 Windows 集中启动器，本机 CARLA 版本切换接口返回 503。
- 网关执行和四车执行默认关闭。按授权分别配置执行开关、`AW_HIL_RUN_IDENTITIES`、`AW_HIL_CARLA_EXECUTION_KEY` 与独立的 `AW_HIL_FLEET_KEY`。密钥只由部署环境注入。
- 如使用本地进程算法，在 `AW_HIL_ALGORITHM_PACKAGES` 指定受信任的白名单根目录。独立制品不查找仓库示例。注册时仍校验包目录、清单及入口边界。算法试跑会执行该目录中的代码。

配置完成后，在制品根目录单独启动本服务。

```sh
python main.py
```

入口使用一个工作进程，在 `127.0.0.1:8000` 提供原有 FastAPI 应用。通过回环地址的 `GET /health` 检查管理服务。引擎连接、运行权限、归档能力和业务验收仍需分别核验。
