# C1 原始传感器数据摄入服务

服务标识为 `ingest`，默认监听 `127.0.0.1:18103`。C1 在自己的磁盘上保存 S1 网关提交的相机、激光雷达和毫米波雷达 v1 原始包，校验封存清单，并提供只读查询。回放、向 L1 复制、算法和 CARLA 分别由各自的进程管理。

## 单独部署和启动

使用 Python 3.12，在解压后的服务根目录安装依赖。

```sh
python -m pip install -r requirements.txt
```

按 `config/service.env.example` 在服务进程的环境中配置下表所列变量。示例文件供部署工具读取，入口不会自动加载它。证书、私钥和令牌文件由部署方提供，保存在发布目录外。

| 变量 | 用途 |
|---|---|
| `AW_HIL_BIND_HOST`、`AW_HIL_BIND_PORT` | 跨机访问时使用 C1 实际内网地址和该服务的独立端口。服务端证书的 SAN 需覆盖调用方使用的地址 |
| `AW_HIL_TLS_CA_FILE` | 用于验证客户端证书的 CA 文件 |
| `AW_HIL_TLS_CERT_FILE`、`AW_HIL_TLS_KEY_FILE` | 此服务的 TLS 证书链与私钥 |
| `AW_HIL_INGEST_DIR` | C1 专属可写目录的绝对路径。入口对目录加独占锁，并核对持久化的服务角色标记 |
| `AW_HIL_INGEST_TOKEN_FILE`、`AW_HIL_INGEST_READ_TOKEN_FILE` | 分别供写入和读取使用的不同令牌文件，各含 32 至 4096 个无空格的可打印 ASCII 字符 |

配置就绪后，只启动本服务。

```sh
python main.py
```

带客户端证书和服务令牌请求 `GET /internal/v1/capabilities`，核对服务标识 `ingest`、协议版本 `aw-hil.cluster/1`、`ready=true` 和 `productionAccepted=false`。该检查仅说明进程可响应，实际落盘能力通过写入、封存和回读验证。

## 写入与故障边界

- 进程同时接收一个活动 Run，写方先绑定原生世界、车辆、传感器和起始帧。后续请求携带这个 Run 的临时授权。最多同时上传 3 个包，每个上传请求的完整请求体限时 1.5 秒。
- 每包最大 32 MiB，每个 Run 最多 3600 包、载荷总量不超过 1 GiB。磁盘默认保留 256 MiB，网关要求更高时取更高值。同帧重复提交相同数据可重取回执，冲突内容拒绝覆盖。
- 暂存清单逐项对照已落盘的回执。发布时同时核对绝对截止时间和从暂存起算的单调时钟预算。读方只能读取已发布清单索引的帧。网关另行确认封存回执后，复制任务才可采用该证明。
- 未封存的 Run 在放弃、重启或闲置满 300 秒后隔离，不重用原目录或授权。出现结果未知时，保留原始文件并按原 Run 和摘要只读核对。禁止用重新绑定覆盖旧证据。此进程不自动回退到 S1 本地写入。

## 源码与定向测试

`main.py` 负责启动与目录锁，`ingestion/api.py` 负责协议路由，`ingestion/application.py` 协调授权、并行写入及封存，`ingestion/domain.py` 校验绑定、包和回执，`ingestion/infrastructure.py` 保存和核验清单摘要与网关确认记录。发布包自带 `cluster_runtime/`。仓库源码使用仓库根目录下的同一套共享模块。

在源码工程根目录运行以下命令。测试使用仓库中的固定 v1 样本和临时目录，不连接现场服务。

```sh
python -B -m unittest discover -s tests -p test_archive.py -v
```

## 模块维护入口

本工程的 API、业务、契约、测试及部署入口由 [module.json](module.json) 定义。API 位于 `ingestion/api.py`，业务位于 `ingestion/application.py`，测试归本工程 `tests/`。契约从 `contracts/` 发现，公共网络协议继续引用 `release.json` 中锁定版本和 SHA-256 的 `cluster_runtime`，不得复制修改成另一份协议。原 `main.py`、监听地址、配置和数据归属沿用。

在本工程目录执行：

```sh
python deploy/check.py
python deploy/check.py --test test_*.py
python deploy/package.py --output ../../release/ingestion-service.zip
```

第一条只读检查本模块文件、Python 语法和公共契约摘要。测试可用精确文件名重复 `--test` 选择本轮受影响类；pytest 函数式契约测试加 `--runner pytest`，无匹配或零 unittest 用例均拒绝。打包入口固定本服务角色，复用原发布器且不会启动其他进程；测试留在源码工程，不进入生产运行包。独立运行包内仍可执行 `python deploy/check.py`，部署沿用本文件原配置及 `python main.py`。

模块测试的公共固定协议样本位于 `cluster_runtime/testing.py`。独立测试源码交付时随公开测试支持携带，不携带其他服务 tests/tools，也不将该支持模块打入生产运行包。


本工程归属功能模块 `modules/data_storage`，作为独立进程保留自己的API、业务、契约、测试和部署入口。旧 `services/ingestion-service/data` 若已有本机数据仍保持原位置；源码迁移不会自动启动进程或迁移数据。
