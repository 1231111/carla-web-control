# I1 四车云控服务

本制品在 I1 独立运行。根目录包含 `main.py`、`aw_cloud_control/`、`cluster_runtime/`、依赖清单及配置示例。使用 Python 3.12 和本服务专用虚拟环境，在制品根目录安装依赖。

```sh
python -m pip install -r requirements.txt
```

参考 `config/service.env.example`，由进程管理器设置环境变量。程序不自动加载该文件，证书和密钥由部署环境单独提供。

- `AW_HIL_BIND_HOST` 设置为 I1 内网地址，`AW_HIL_BIND_PORT` 默认为 18102。配置 `AW_HIL_TLS_CA_FILE`、`AW_HIL_TLS_CERT_FILE`、`AW_HIL_TLS_KEY_FILE`，分别用于客户端证书校验、服务端证书链和服务端私钥。证书须匹配客户端配置的 I1 主机名。
- 将 `AW_CLOUD_MODE` 设为 `production`，使用独占的 `AW_CLOUD_DATA_DIR` 持久化审计日志。按运行要求配置 `AW_CLOUD_ACK_TIMEOUT_MS`，默认 5000 毫秒。
- 分别注入 `AW_CLOUD_ADMIN_KEY` 及 `AW_CLOUD_V1_KEY` 至 `AW_CLOUD_V4_KEY`。五个密钥必须互不相同，每个包含 32 至 4096 个无空格的可打印 ASCII 字符。禁止设置 `AW_CLOUD_TEST_KEY`。跨主机入口禁用故障注入。

配置完成后，在制品根目录仅启动云控进程。

```sh
python main.py
```

调用方使用双向 TLS 直连，携带管理令牌访问 `GET /health`。服务拒绝代理转发身份头。核对模式、协议和策略版本。调度与确认还会分别验证四辆车的消息签名，查询使用 `GET /v1/runs/{run_id}`。健康检查不代表四车实测或生产验收通过。


本工程归属功能模块 `modules/cloud_control`，作为独立进程保留自己的API、业务、契约、测试和部署入口。旧 `services/cloud-control-service/data` 若已有本机数据仍保持原位置；源码迁移不会自动启动进程或迁移数据。

## 封装六类考试云控候选

独立制品包含 `aw_cloud_control/reservation.py`、候选入口/显式负例包装、构建器及其 `cluster_runtime` 项目依赖。无需算法服务源码或仓库工作目录即可在制品根目录构建云控包：

```sh
python -I -S tools/build_exam_candidate.py --kind cloud --output /absolute/new-cloud-candidate.pyz
python -I -S -B -u /absolute/new-cloud-candidate.pyz --shared-reservation
```

输出须为新文件。注册使用合法 `implementationVersion` 和独立的 `policyVersion=aw-hil.shared-conflict-reservation/1`，解释器与整个候选包由既有process实现摘要冻结。独立云控制品不携带算法服务源码；`--kind control` 仅支持在完整源码仓库读取原始算法参考入口，独立制品会明确拒绝该选项。

正式负例可将同一包用独立版本及明确argv `--fault reject|timeout|crash --after N` 登记，验证被测云控失效后的原生安全处置。这是被测进程的显式故障包装，不是开放服务端故障注入入口；固定体检不触发，故障候选不作为性能正例。制品导入、包构建与体检均不代表CARLA正式Run通过或生产验收。
