# 独立服务工程

八个后端工程分别发布。S1 的 Vue 站点另有一份静态包。这里按实际进程职责划分，CARLA 引擎和 SDK 仍由现场单独安装。

| 设备 | 工程与部署说明 | 构建角色 | 服务内容 | 监听 |
|---|---|---|---|---|
| S1 | [platform-api](platform-api/DEPLOY.md) | platform-api | 管理、任务、权限、运行记录、测评和工作站桥接 | 本机 8000 |
| S1 | [simulation-service](simulation-service/README.md) | gateway | CARLA 世界、控制仲裁、原生帧、传感器回调、运行保护 | 本机 8001 |
| I1 | [algorithm-service](algorithm-service/README.md) | algorithm-runtime | YOLOX 相机目标检测、已绑定版本的规则制动推理 | 18101 |
| I1 | [cloud-control-service](cloud-control-service/DEPLOY.md) | cloud-control | 四车签名调度与 ACK、云端审计 | 18102 |
| C1 | [ingestion-service](ingestion-service/README.md) | ingest | 原始数据准入、逐包持久化、清单封存和确认 | 18103 |
| C1 | [replay-service](replay-service/README.md) | replay | 只读热数据或明确指定的冷数据 | 18104 |
| C1 | [replication-service](replication-service/README.md) | replicate | 按 Run 复制、回读验证和保存回执 | 无入站监听 |
| L1 | [archive-service](archive-service/README.md) | archive | 长期保存、完整性核验和只读查询 | 18106 |

## 每个工程交付什么

- `main.py` 仅加载本服务。每个工程单独维护业务源码、`config/service.env.example`、`requirements.txt` 和 `release.json`。云控和平台沿用各自原有的业务包及测试布局。
- `release.json` 逐文件列出该工程必需的源码、模型和配置样例，并声明允许随包带走的公共库。源码位置见 [cluster_runtime](../cluster_runtime/)。各角色独立携带需要的版本，无需在服务器之间共享代码盘。`clusterRuntime` 戳记记录随包公共库的契约版本与逐模块 SHA-256，打包器校验戳记与源码一致，改动公共库后须用 `package_service.cluster_runtime_stamp(shared)` 重新生成戳记，否则打包拒绝。服务间请求带 `X-AW-Cluster-Version` 头，版本不一致的调用被拒绝，独立升级时先核对各机戳记。
- 同一台设备上的多个服务也分别安装到自己的目录，分别管理版本、虚拟环境、账号、配置和凭据。每个服务只读自己的配置。跨机业务只通过鉴权网络接口通信。

例如，单独交付仿真网关时，在仓库根执行下方命令。

```sh
python deploy/cluster/package_service.py gateway --output release/simulation-service.zip
```

制品解压后在本包根目录执行 `python main.py`。复制作业额外指定 `--run-id`。前端使用 `workstation` 角色并传入 `--dist` 指定独立构建目录。站点的 index.html 位于 ZIP 根目录。

详见[通信和部署](../deploy/cluster/README.md)、[制品清单](../docs/verification/cluster-service-projects/packages.json)及[验证结果](../docs/verification/cluster-service-projects/report.md)。
