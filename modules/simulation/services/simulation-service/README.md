# S1 仿真控制服务

本包运行一个独占 CARLA 世界写入权的网关。平台、算法、云控、采集、回放和归档均由各自进程提供。网关不负责拉起这些服务。

## 部署

1. 在本包根目录创建 Python 3.12 虚拟环境，执行 `python -m pip install -r requirements.txt`。按现场引擎版本单独安装匹配的 CARLA SDK。WASM 插件需要受信任的 Node 可执行文件。
2. 参照 [配置样例](config/service.env.example) 由本机服务管理器注入变量。指定持久化的 `AISTAR_DATA_DIR` 和本机 `CARLA_ROOT`。集群归档使用 `AW_HIL_RAW_ARCHIVE_MODE=remote`，不得同时设置旧本地归档目录。配置双方证书、密钥文件、写入与回放的不同令牌。
3. 单独部署时设置 AW_HIL_CAMERA_MODE=remote，按配置样例为 AW_HIL_ALGORITHM 提供 HTTPS 地址、证书和令牌。模型与线程配置须与 I1 一致。网关只保留采集、限流和同帧显示，模型与推理进程由 I1 持有。I1 不可用时相机检测报告故障，禁止用地图真值补框。
4. 运行 `python main.py`。入口监听本机 8001，平台通过本机授权接口访问。不要为同一世界设置多个工作进程。样例关闭引擎自启、自动连接和执行。

## 源码所有权

| 目录 | 职责 |
|---|---|
| interfaces | HTTP 与 WebSocket 接口、鉴权、命令和只读样本下载 |
| application/runtime | 租约、运行状态、帧时钟、控制仲裁、原始采集队列、算法与缓存客户端 |
| domain | 场景实体、车辆及业务模型 |
| infrastructure | CARLA、传感器、视频、相机检测客户端和本地存储适配 |
| shared | 本进程配置、错误及返回类型 |
| cluster_runtime | 发布时装入的公共契约、传输和数据格式库，源码在仓库公共目录内 |

I1 仅能返回决策。网关核验帧、世界、算法版本、时限和本机安全约束，再决定是否发出控制。断网不能更换存储所有者。停止必须核对世界恢复、控制权和封存回执。归档响应不明时保留原 Run 并只读对账。

## CARLA 1.0 内容包

`AW_HIL_CARLA_CONTENT_PACK_ROOT` 配置服务端准许的已 Cook 内容包根目录；未设置时挂载能力关闭。运行时复用现有 CARLA Client 和执行租约，服务端 `BaseRelease`、原生版本、平台、manifest SHA 及全部文件摘要必须一致，拒绝原始 FBX/GLB、链接、越界和未声明文件。根目录必须由部署进程维护为不可变目录，并在运行时与 CARLA 服务器上对应同一绝对路径。

读取 `POST /api/engine/execution/content-packs/observe`（空对象）需要既有执行凭据及空闲状态。写入沿用 `/command` 完整信封，动作 `mount-content-pack`、`verify-content-pack`、`unmount-content-pack`；前两项只允许 `LEASED`，卸载还允许已清理的 `STOPPED`。挂载入参为 `pack`（`relativePath`、`manifestSha256`、`targetCarlaVersion`、`baseRelease`、`name`、`version`）与 `expectedBlueprintIds`。卸载只接受同一次审验拥有的 `mountCommandId`。

原生调用前先持久化操作意图，调用超时或回执丢失保持未知，禁止重发和猜测回滚；使用原 `/receipt/{commandId}` 及持久只读 `/content-packs/receipt/{commandId}` 对账。`result.contentPack` 保留同一 `runRecordId`、`runId` 与失败证据，随既有命令回执归档。Actor 资格审验通过现有 `ActorScheduler`、`WorldClock` 生成、控制和逐帧核对，仅删除本次确认归属的 Actor，恢复原世界设置。功能探针不等同碰撞接触验证、实车标定或人工资产审核，正式运行资产门禁继续生效。

## 模块维护入口

本工程的 API、业务、契约、测试及部署入口由 [module.json](module.json) 定义。API 位于 `interfaces/http`，业务位于 `application`，测试归本工程 `tests/`。契约从 `contracts/` 发现，公共网络协议继续引用 `release.json` 中锁定版本和 SHA-256 的 `cluster_runtime`，不得复制修改成另一份协议。原 `main.py`、监听地址、配置和数据归属沿用。

在本工程目录执行：

```sh
python deploy/check.py
python deploy/check.py --test test_*.py
python deploy/package.py --output ../../release/simulation-service.zip
```

第一条只读检查本模块文件、Python 语法和公共契约摘要。测试可用精确文件名重复 `--test` 选择本轮受影响类；pytest 函数式契约测试加 `--runner pytest`，无匹配或零 unittest 用例均拒绝。打包入口固定本服务角色，复用原发布器且不会启动其他进程；测试留在源码工程，不进入生产运行包。独立运行包内仍可执行 `python deploy/check.py`，部署沿用本文件原配置及 `python main.py`。


本工程归属功能模块 `modules/simulation`，作为独立进程保留自己的API、业务、契约、测试和部署入口。旧 `services/simulation-service/data` 若已有本机数据仍保持原位置；源码迁移不会自动启动进程或迁移数据。
