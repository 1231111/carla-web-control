# 方案 A · 四台设备的服务边界和部署

2026-12-21 · V1.2.58 §78.8 · [本轮验证](../../docs/verification/cluster-service-projects/report.md) · [制品校验值](../../docs/verification/cluster-service-projects/packages.json) · [回退与对账](../../docs/verification/cluster-four-hosts/rollback.md)

《项目3.xlsx》配置单第 5、14、21、25 行分别列仿真计算服务器、AI 算法服务器、全闪缓存存储和归档存储，各一台。算法机为 I1。第 39 行四台可视化工作站和第 58 行监控终端属于客户端。下图画出本批已有代码路径。每个框独立发布。控制权、数据写入权和读取权限分开管理。

```mermaid
flowchart LR
  W["四席浏览器"] -->|HTTPS / WSS 443| UI
  subgraph S["S1 仿真计算服务器"]
    UI["工作站静态站点与现场入口"] -->|同源反向代理| P["平台 API 8000"]
    P -->|本机鉴权、租约、命令和只读下载| G["仿真网关 8001"]
    G -->|唯一世界写者| X["独立 CARLA 进程"]
  end
  subgraph I["I1 AI 算法服务器"]
    A["相机推理、制动决策 18101"]
    F["四车云控 18102"]
  end
  subgraph C["C1 全闪缓存存储"]
    H["原始数据摄入 18103"]
    R["只读回放 18104"]
    M["按 Run 复制任务 · 无监听端口"]
    R -->|只读| H
    M -->|读取清单、包和确认凭据| H
  end
  subgraph L["L1 归档存储"]
    D["不可覆盖的归档接口 18106"]
  end
  G -->|相机帧与检测、观测与制动建议| A
  G -->|签名 BSM、调度、签名 ACK| F
  G -->|绑定、逐包落盘、封存、确认| H
  G -->|清单和原生样本| R
  M -->|新建对象、提交清单、独立身份回读| D
  R -.->|显式指定冷读源| D
```

## 1　主机、端口和权限

只允许下表的发起方向，回执沿原连接返回。服务网、工作站网和设备管理网应分段。内部地址为部署示例，证书 SAN 必须与访问名一致。跨主机业务不挂载对方磁盘。现有本机接口只绑定回环，不向工作站暴露车辆控制端口。

| 入口 | 允许的调用方 | 授权范围与数据所有者 | 拒绝的行为 |
|---|---|---|---|
| S1 443 | 获授权的工作站 | 现场 HTTPS 网关托管静态资源，转发平台路径。监控终端仅获只读身份 | 直接透传内部端口、设备凭据、私有下载目录 |
| S1 8000 | 本机 HTTPS 入口 | 平台拥有项目、场景、算法版本、任务、权限、运行记录和测评。按原用户权限校验并冻结输入 | 不接受浏览器自报执行密钥，不绕过网关写世界 |
| S1 8001 | 本机平台 | 网关独占世界、会话、租约、控制仲裁、原生读回、时钟、采集队列与停止决策。单车与四车共享互斥门 | I1、C1、L1 和浏览器不能调 CARLA、发 tick 或接管车辆 |
| I1 18101 | S1 网关 | 持有固定模型与独立推理子进程，返回同帧预览和检测结果。另按冻结契约返回制动建议 | 无车控、文件路径、CARLA 凭据或其他算法的隐式替代 |
| I1 18102 | S1 四车网关 | 独占调度日志、待确认状态和防重记录。校验管理身份及逐车签名 | 禁止 TEST 密钥、代理头、外部故障注入、缺签名确认 |
| C1 18103 | S1 网关写入，C1 回放及复制作业只读 | 唯一热数据写者。每次绑定下发独立 Run 授权，每个包按 Run、种类、帧归属 | 写身份不能下载，读身份不能绑定、删除或封存，未封存包不可见 |
| C1 18104 | S1 网关 | 只提供能力、清单和样本查询。上游为明确指定的 ingest 或 archive | 不签发写凭据，不改目录，不在读取异常时拼接不同来源 |
| C1 复制任务 | 经授权的独立作业 | 读取已确认的热数据，向 L1 写入并独立读回，仅保存本机复制回执 | 无热盘删除、保留策略修改和车辆控制能力 |
| L1 18106 | C1 作业写入和独立复核，选配 C1 冷读 | 归档服务独占归档卷。新建对象，核验精确对象集合，发布后只读 | 同键不同内容、清单缺包或多包、覆写、删除 |

每个服务使用独立系统账号、私有配置、日志、证书和资源配额。S1 为仿真预留 CPU、GPU、内存及网卡，平台与静态站点不分配 GPU。I1 的制动和四车调度分进程限额。C1 摄入优先于回放与复制，复制串行逐包执行。C1 和 L1 入口分别对私有目录加系统排他锁并保留角色标记。单机锁不构成多机仲裁。设备若为封闭阵列，先确认可运行受控 Python 进程或具有经批准的计算环境。禁止直接把阵列卷当成跨机共享目录来运行这些服务。

## 2　沿一次 Run 检查通信

**准入与版本。** 网关保持原平台协议和执行密钥。新服务使用直连 HTTPS，客户端校验服务端名称、CA 和证书，服务端强制验证客户端证书。读写令牌分开。能力接口为 `GET /internal/v1/capabilities`，核对 service、instanceId、ready、contractVersions 中的 `aw-hil.cluster/1` 及 `productionAccepted=false`。云控沿用鉴权 `GET /health` 和原云端、策略版本。探针通过仅说明接口可达，存储余量在实际写入时另查。不能用探针作为投运证据。

**实时控制。** 平台只把已冻结任务交给 S1。制动任务明确注册 `params.brakePlugin` 的三个字段 `transport=rest`、`contractVersion=aw-hil.braking/1.0`、`endpoint=https://ai.i1:18101/internal/v1/braking/decide`。地址必须同时命中网关白名单和 I1 配置。请求携带原生世界、网关、车辆、Run 记录、算法版本、帧、观测与截止时刻。单帧最多一个在途请求，1 MiB 请求、16 KiB 响应、原 50 ms 总预算包含建连与校验。迟到结果不得跨帧使用。原有仲裁始终优先执行强制制动。超时仅在已有上一帧已确认控制且连续不足三次时允许沿用，缺上一帧、达到上限或回复非法则保护停车。I1 当前运行原有规则制动策略，输入来自地图和参与者真值。PID 驾驶和 WASM 仍在网关。任意第三方模型尚无通用调度接口。

**相机推理。** S1 配置 AW_HIL_CAMERA_MODE=remote，使用单独的连接向 I1 请求 GET /internal/v1/camera/ready。握手预算 20 秒，校核模型摘要、尺寸、阈值、执行方式和线程。POST /internal/v1/camera/infer 的单帧预算为 10 秒。报文为 4 字节网络序头长度、最多 64 KiB JSON 头和原始字节。请求为最多 64 MiB 的 BGRA，响应为检测结果和最多 8 MiB 的原尺寸 JPEG。S1 按请求 UUID、模型、采样时间、相机及父对象、代次、帧与几何版本核对，丢弃过时结果。回调中只保留最新待发图像，最多 5 Hz。I1 不排队，不持久化图像，故障不回退本机推理。以 2560 × 1440 和 5 Hz 计算，单路原图约需 590 Mbit/s，未含回包、归档、协议和重传。现场需单独核实链路容量和制动延时。

**四车云控。** S1 单独使用隔离空世界，I1 的 `production` 表示关闭注入的协议模式。保留 `POST /v1/runs/{runId}/schedule` 和 `/ack` 及 `GET /v1/runs/{runId}`。每车分别对原始 BSM 和 ACK 签名。S1 同批下发四车指令，只推进一次，用 F+1 读回核实 F 的调度。超时、漏签和错误帧不能凭重发推进世界。查询日志后按原整组停车和恢复规则处理。管理员查询与调度用管理身份。云端默认 ACK 看门狗 5000 ms，与制动的 50 ms 属于不同协议。

**采集和封存。** 令 K 为 `/internal/v1/runs/{规范 UUID}`。v1 数据包由 4 字节网络序头长度、规范 JSON 包头、原生字节组成。保留相机 BGRA8、激光雷达 XYZI 及雷达速度、方位、仰角、深度。网关在传感器回调中只做准入和有界排队，网络与磁盘操作在回调外执行。

| 顺序 | 请求 | 只有满足这些条件才能继续 |
|---|---|---|
| 1 | POST K/bind-start | 0.5 秒内核对角色、Run、记录、世界、传感器代次、采样计划，C1 排他建目录并签发一次性 Run 授权。每进程一个活动 Run |
| 2 | PUT K/streams/{kind}/packets/{frame} | 写令牌加 X-Run-Grant。校验帧、格式、字节数和 SHA-256，刷盘后返回完整包头。相同内容重复提交可核对，冲突拒绝。未确认帧在封存前经同地址 DELETE 排除 |
| 3 | POST K/raw-stage | 核对原生时钟、覆盖率、丢帧、身份和逐包回执，生成暂存清单与摘要。暂存阶段不能下载 |
| 4 | POST K/raw-seal | 服务器同时检查绝对截止时间和从本机暂存完成算起的单调时钟预算，取更严限制。网关沿用实际停止预算 0.75 秒。清单原子发布，超期或未知结果不报成功 |
| 5 | POST K/receipt | 网关核实封存回执后单独确认允许复制。授权、Run、清单摘要必须一致。丢回执时可能已有可供只读对账的热清单，缺确认禁止复制。未发布的绑定可用 K/abandon 放弃，保留隔离目录 |
| 6 | GET K/raw-manifest 和 GET K/streams/{kind}/packets/{frame} | 网关经只读回放服务查询，外部仍由原下载接口鉴权、分页和返回。单个在途读取，原 2 秒上限。无记录为 404，已索引文件缺失或损坏为 503 |
| 7 | GET K/receipt，PUT K/objects/{kind}/{frame}，POST K/manifests | C1 作业只复制摘要相符的 complete 或 partial，保留原覆盖率。L1 核对整个对象集合及摘要。独立读身份逐包读回相符，C1 才原子保存复制回执。失败不删除热数据 |

**容量和超时。** 采集队列含在途最多 48 包、96 MiB。单包原始载荷最大 32 MiB，每 Run 最多 3600 包、1 GiB 原始载荷，每卷默认保留 256 MiB。C1 最多 3 包并行，完整上传上限 1.5 秒，闲置授权在下一次访问检查时按 300 秒过期。L1 上传上限 10 秒，复制清单确认上限 30 秒。达到限额时拒绝继续写入，保留首错和已确认数据。制动专项按原保护逻辑阻止已知过载后继续推进。容量上限和吞吐需按实测画幅、频率和场景时长另行验算。

## 3　独立安装与交付

[源码工程索引](../../modules/README.md) 中每个服务独立维护 release.json、配置和依赖。使用 [单服务构建器](package_service.py) 指定一个角色，例如 `python deploy/cluster/package_service.py ingest --output release/ingestion-service.zip`。工作站另传 `--dist` 指向干净的 Vue 平台构建目录。对照 [SHA-256 清单](../../docs/verification/cluster-service-projects/packages.json) 核对制品，分别解压到独立版本目录。公共库已按需装入各包，无需部署代码仓库、共享源码盘或设置 PYTHONPATH。

每个后端使用单独的 Python 3.12 虚拟环境，在自己的包根目录执行 `python -m pip install -r requirements.txt`，由该角色的服务管理器注入配置。配置示例只供参考，程序不会自动加载。Windows 现场把示例中的类 Unix 路径改成本机绝对路径。CARLA、匹配的 SDK、驱动、现场 HTTPS 入口及密钥另行提供。下表每行只运行一个角色。

| 设备和制品 | 解压后的入口 | 独立配置 |
|---|---|---|
| S1 workstation.zip | HTTPS 站点根目录即解压目录，页面路由回退至 index.html | 保留 Host、Origin。将 /api/、/engine-api/、/engine-ws、/ws/v1/run/ 转到本机 8000，WS 保留升级，禁止外来代理头或执行密钥 |
| S1 simulation-service.zip | `python main.py` | [配置示例](../../modules/simulation/services/simulation-service/config/service.env.example) |
| S1 platform-api.zip | `python main.py` | [配置示例](../../modules/platform/services/platform-api/config/service.env.example) |
| I1 algorithm-service.zip | `python main.py` | [配置示例](../../modules/algorithm_center/services/algorithm-service/config/service.env.example) |
| I1 cloud-control-service.zip | `python main.py` | [配置示例](../../modules/cloud_control/services/cloud-control-service/config/service.env.example) |
| C1 ingestion-service.zip | `python main.py` | [配置示例](../../modules/data_storage/services/ingestion-service/config/service.env.example) |
| C1 replay-service.zip | `python main.py` | [配置示例](../../modules/data_storage/services/replay-service/config/service.env.example) |
| C1 replication-service.zip | `python main.py --run-id <已确认的 Run UUID>` | [配置示例](../../modules/data_storage/services/replication-service/config/service.env.example) |
| L1 archive-service.zip | `python main.py` | [配置示例](../../modules/data_storage/services/archive-service/config/service.env.example) |

仅下发本角色需要的密钥。模板中的同名令牌代表同一个授权值的独立本机副本，令牌应为 32 至 4096 字节可打印、无空格的 ASCII 随机值，文件仅服务账号可读。客户端和服务端证书分别签发，入站 CA 按允许的调用方约束，拒绝共享私钥。云控依照原契约单独注入管理员及四车密钥。平台与网关共享专用执行密钥，另有独立四车密钥。用户令牌只存身份配置规定的摘要，不转给 I1 或存储服务。禁止在命令行、日志或压缩包中放入真实密钥。

配置模板默认关闭实际执行、四车和引擎自启。网关选择 remote 时必须完整配置摄入和回放，且不得再设置本地原始归档目录。没有外部存储配置的旧安装仍可按原方式工作。已启用 remote 的进程在对端不可用时不会改写本地。冷读须明确设定 `AW_HIL_REPLAY_TIER=archive`，并把全部上游配置改为 L1 的只读身份。更换源之前先核实目标 Run 清单与回执。

## 4　运行与验收

- **上线前**核实存储设备的计算环境、独占卷、原子替换、文件刷盘及回执目录硬链接能力。先验证 L1 和 C1 各自身份及私有写入，再验证回放、算法、云控，最后由空闲 S1 按冻结配置准入。先停止接收新 Run，再排空在途写入和控制，完成只读对账后才能升级写者。服务分别启停，不使用跨主机启动脚本。
- **运行中**按 Run、recordId、gatewayId、requestId、frame、manifestSha256 关联日志。关注制动超时及保护停车、云控待 ACK 数、队列峰值与首错、封存时长、复制积压、磁盘余量、证书到期、主机时钟偏差。值班人员可用能力接口、云控健康、网关 CARLA_RAW_ARCHIVE 日志和复制回执核对。监控平台接入及告警投递仍待现场配置。
- **故障处理**见[回退与对账](../../docs/verification/cluster-four-hosts/rollback.md)。断网、磁盘满、证书错误、服务重启、丢回执、冷热摘要不一致都不得改成成功。设备各一台，无高可用承诺。L1 接口拒绝覆写，硬件不可变保留、异地副本和灾备恢复仍须现场验证。
- **剩余边界**按[12 月 18 日总体设计](../../docs/technical-design/cluster-91ac9ef/README.md)保留。平台主数据、严格帧、WAL、四车原生证据、历史评估和数据中心仍由现有模块持有。18105 平台状态服务、18107 设备对象服务和 18110 监控采集未交付，不开放这些端口。平台独立包不携带 Windows 集中启动器，旧本机 CARLA 版本管理接口会返回 503。现场实际验收仍为 `productionAccepted=false`。
