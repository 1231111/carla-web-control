# I1 算法服务

I1 提供相机目标检测和已绑定 Run 的制动建议。相机检测使用原始 BGRA 图像，返回同帧的检测框和 JPEG 预览。制动推理独立运行。输入为 CARLA 原生地图和参与者真值，输出为归一化制动请求及原因。网关负责控制裁决、车速控制、转向和车辆写入。当前服务不具备实车控制、GPU 调度或模型训练能力。

## 单独部署

使用 Python 3.12，在本服务的解压目录创建独立虚拟环境并执行 `python -m pip install -r requirements.txt`。制品根目录应含 `main.py`、`api/`、`application/`、`domain/`、`infrastructure/` 与 `cluster_runtime/`。无需安装网关、CARLA SDK 或挂载共享磁盘。

参照 `config/service.env.example` 在当前进程环境中设置以下变量。程序不自动加载示例文件。

| 变量 | 用途 |
| --- | --- |
| `AW_HIL_BIND_HOST` | 服务监听地址。跨机时指定 I1 内网地址，默认仅监听回环地址。 |
| `AW_HIL_BIND_PORT` | 监听端口，默认 18101。 |
| `AW_HIL_TLS_CA_FILE` | 验证网关客户端证书的 CA 文件。 |
| `AW_HIL_TLS_CERT_FILE`、`AW_HIL_TLS_KEY_FILE` | I1 服务器证书和私钥。证书须匹配网关使用的主机名或 IP。 |
| `AW_HIL_ALGORITHM_TOKEN_FILE` | 独立服务令牌文件，内容为 32–4096 个无空格的可打印 ASCII 字符。 |

两端的 AISTAR_CAMERA_MODEL 和 AISTAR_CAMERA_INTRA_THREADS 须一致。默认 yolox_s 和 4 个 CPU 线程，允许显式选择 yolox_nano 及 1 至 4 个线程。两份官方 ONNX 权重分别按固定 SHA-256 校核。来源为 Megvii YOLOX 0.1.1rc0，见[上游发布](https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0)和[许可证](https://github.com/Megvii-BaseDetection/YOLOX/blob/main/LICENSE)。

在制品根目录运行 `python main.py` 即可单独启动 I1 算法进程。源码开发时在仓库根目录运行 `python modules/algorithm_center/services/algorithm-service/main.py`。导入 `main` 不会监听端口，应用工厂为 `create_app(token)`。

## 网关联调

网关配置 `AW_HIL_ALGORITHM_URL=https://<I1 主机名>:18101`，并将相同来源登记在 `AW_HIL_BRAKE_SERVICE_ORIGINS`。在网关本地配置 `AW_HIL_ALGORITHM_CA_FILE`、`AW_HIL_ALGORITHM_CERT_FILE`、`AW_HIL_ALGORITHM_KEY_FILE` 和 `AW_HIL_ALGORITHM_TOKEN_FILE`。网关使用自己的客户端证书和私钥。两端令牌内容需一致，文件路径各自独立。

绑定的 PID 版本须使用 `aw-hil.braking/1.0` REST 插件，完整端点为上述 HTTPS 来源追加 `/internal/v1/braking/decide`。更改地址后需创建并绑定新版本。接口均要求双向 TLS 和 Bearer 令牌。

| 调用 | 结果 |
| --- | --- |
| `GET /internal/v1/capabilities` | 校验服务标识 `algorithm-runtime` 和就绪状态。响应保留 `productionAccepted=false`。 |
| `POST /internal/v1/braking/decide` | 单帧 JSON，最多 1 MiB。校验 Run、算法版本、世界、自车、帧和截止时间，回显关联字段及制动决策。 |
| GET /internal/v1/camera/ready | 按需启动独立推理子进程，返回模型、摘要、输入输出形状、执行方式和线程数。 |
| POST /internal/v1/camera/infer | 只接受一个在途请求，按请求、相机、父对象、代次、帧和几何版本核对回包。 |

相机握手上限 20 秒，单帧上限 10 秒。推理子进程在服务退出时回收。故障不会改用其他模型或生成模拟检测。模型故障时需先恢复 I1 的推理能力，再于允许维护时重新建立 S1 的推理会话。原图不会在 I1 落盘。

制动插件的 50 ms 截止时间包含首次连接和服务身份检查。请同步两机时钟。通信失败不会重试或切回本地插件。只有已确认的上一条控制可在连续超时时保持最多两帧，第三次超时、无上一条控制的首次超时或无效输出均触发安全制动。部署前需在目标网络上独立实测响应时间。

## 代码与验证

相机接口位于 api/camera.py，应用层在 application/inference/camera.py 校核模型绑定。domain/perception 存放模型、推理与后处理，infrastructure/camera_process.py 负责进程和时限。独立制动决策不依赖相机检测结果。

`api/braking.py` 负责收包限制和错误响应，`application/inference/braking.py` 验证输入、绑定和输出，`domain/control/braking.py` 根据强制停车、信号灯及参与者危险程度裁决制动请求。纯协议和判据由共享的 `cluster_runtime` 提供。

在源码仓库根目录执行 `python -B -m unittest discover -s modules/algorithm_center/services/algorithm-service/tests -v`。测试使用隔离夹具，不连接现场，也不作为实车或生产性能验收证据。

## gRPC 逐帧通道

设置 `AW_HIL_GRPC_BIND_HOST`/`AW_HIL_GRPC_BIND_PORT`（示例 18111）后，同一进程额外启动 mTLS gRPC 双向流 `aw_hil.frame.v1.FrameChannel/Exchange`（契约 `cluster_runtime/frame_channel.proto`，`aw-hil.frame/1`）。仿真侧每帧发车辆状态与候选控制，算法侧同帧回控制；帧号必须严格递增，版本头与 Bearer 令牌复用现有服务凭据，消息上限 256 KiB。命令仍走 HTTPS，大文件仍走存储直传。默认处理为安全基线（强制/障碍制动，否则候选控制透传），绑定算法经同一 handler 签名替换。离线回环验证见 `deploy/cluster/test_grpc_frame.py`；四机时延未验。

## 模块维护入口

本工程的 API、业务、契约、测试及部署入口由 [module.json](module.json) 定义。API 位于 `api`，业务位于 `application`，测试归本工程 `tests/`。契约从 `contracts/` 发现，公共网络协议继续引用 `release.json` 中锁定版本和 SHA-256 的 `cluster_runtime`，不得复制修改成另一份协议。原 `main.py`、监听地址、配置和数据归属沿用。

在本工程目录执行：

```sh
python deploy/check.py
python deploy/check.py --test test_*.py
python deploy/package.py --output ../../release/algorithm-service.zip
```

第一条只读检查本模块文件、Python 语法和公共契约摘要。测试可用精确文件名重复 `--test` 选择本轮受影响类；pytest 函数式契约测试加 `--runner pytest`，无匹配或零 unittest 用例均拒绝。打包入口固定本服务角色，复用原发布器且不会启动其他进程；测试留在源码工程，不进入生产运行包。独立运行包内仍可执行 `python deploy/check.py`，部署沿用本文件原配置及 `python main.py`。

模块测试的公共固定协议样本位于 `cluster_runtime/testing.py`。独立测试源码交付时随公开测试支持携带，不携带其他服务 tests/tools，也不将该支持模块打入生产运行包。


本工程归属功能模块 `modules/algorithm_center`，作为独立进程保留自己的API、业务、契约、测试和部署入口。旧 `services/algorithm-service/data` 若已有本机数据仍保持原位置；源码迁移不会自动启动进程或迁移数据。
