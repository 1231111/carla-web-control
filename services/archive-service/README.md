# L1 长期归档服务

L1 接收 C1 复制任务提交的原始传感器包和 v1 清单，校验后在私有磁盘发布。回放客户端只能通过 HTTPS 读取已发布的证据。L1 不连接 CARLA、管理平台数据库或 C1 文件系统。

## 独立部署

使用 Python 3.12，在 L1 将归档服务制品解压到独立目录。制品根目录应包含 `main.py`、`cold_archive/`、`cluster_runtime/` 和 `requirements.txt`。在服务专用虚拟环境中执行以下命令安装依赖。

```sh
python -m pip install -r requirements.txt
```

按 `config/service.env.example` 在进程管理器中配置以下环境变量。程序从进程环境读取设置，示例文件不会自动加载。证书、私钥和令牌由部署方分别提供，不能写入制品。

| 变量 | 用途 |
|---|---|
| `AW_HIL_BIND_HOST`、`AW_HIL_BIND_PORT` | L1 的监听地址和端口。默认仅监听本机 18106，跨主机部署时显式设置内网地址 |
| `AW_HIL_TLS_CA_FILE` | 用于校验调用方客户端证书的 CA 文件 |
| `AW_HIL_TLS_CERT_FILE`、`AW_HIL_TLS_KEY_FILE` | 本服务的证书链和私钥文件。证书须匹配调用方配置的 L1 主机名 |
| `AW_HIL_ARCHIVE_DIR` | 本机持久化私有目录的绝对路径。仅授予 L1 的服务账户读写权限 |
| `AW_HIL_ARCHIVE_TOKEN_FILE`、`AW_HIL_ARCHIVE_READ_TOKEN_FILE` | 分离的写入和读取令牌文件。令牌必须不同 |

配置完成后，在制品根目录单独启动 L1。

```sh
python main.py
```

入口在提供服务之前取得目录独占锁。每个数据目录只启动一个实例，不得与摄入服务共用目录。调用方须同时提供客户端证书和对应的 Bearer 令牌。使用 `GET /internal/v1/capabilities` 核对服务角色为 `archive`、契约版本和就绪状态。就绪探针不证明实际介质可写或跨机吞吐达标。

## 复制与读取

下表的路径以 `/internal/v1/runs/{run_id}` 开头。Run ID 使用规范的 UUID。

| 方法及路径 | 操作 |
|---|---|
| `PUT /objects/{kind}/{frame}` | 用写令牌传送原始 v1 二进制包，包括大端头长、JSON 头和原始载荷。返回载荷 SHA-256 |
| `POST /manifests` | 用写令牌提交原始规范化 JSON 清单。逐包核对身份、长度、摘要和完整集合后原子发布，返回 Run ID 和清单摘要 |
| `GET /raw-manifest` | 用读令牌读取已发布清单 |
| `GET /streams/{kind}/packets/{frame}` | 用读令牌读取已校验的完整 v1 包 |

相同请求可重试。冲突的对象、已发布清单变更或遗漏已有包的清单会被拒绝。发布前对象不可读。只接收 `complete` 和 `partial` 清单，缺帧状态按原值保存。每个 Run 最多 3,600 包、1 GiB 原生载荷，单包载荷最多 32 MiB。写入同时预留 256 MiB 可用磁盘空间。重启后按已持久化的包头和文件大小恢复用量。

未发布或未索引的帧返回 404。若已发布清单缺少摘要、索引指向的包丢失或读取时校验失败，读取接口返回 503。先保留原目录，再从经验证的源证据核对，不应以清空目录或改写清单消除错误。复制确认不触发源数据删除，也不构成备份恢复或生产验收证明。

## 源码验证

从本服务源码目录运行以下命令。测试使用仓库中的历史字节夹具、临时目录和内存 HTTP 请求，无需启动现场服务。

```sh
python -B -m unittest discover -s tests -p "test_*.py" -v
```
