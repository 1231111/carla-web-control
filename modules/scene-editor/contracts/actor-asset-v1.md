# ActorAsset/1 资产登记契约

资产登记使用平台唯一 `resources` 管理集合的专用 actor-asset 类型。场景编辑服务只转发认证请求与预览，不保存第二份资产库。请求需要可信认证入口注入唯一 `X-AW-User`，浏览器不得自报管理员身份。

`config` 必须完整符合 `aw-hil.actor-asset/1`。资产编号和版本是领域身份；更新必须递增一版并携带当前版本条件，历史配置永久保留。许可证、来源文件摘要、尺寸、碰撞和物理参数为登记数据，车辆必须列出轮胎宽度、侧偏刚度、弹簧刚度和悬架阻尼比的只读/未接入原因。

GLB 原件走独立有界 actor-asset-files 存储，不复用 OpenDRIVE 源文件接口。只接受自包含 glTF 2.0 二进制，禁止外部 buffer、纹理 URI。文件以 SHA-256 命名，原子写入后读回复算；丢失返回 410，篡改返回 409。原件与登记数据分别读回核对，任何一方失败不返回可用资产。登记顺序是先调用 `POST /api/v1/scene-editor/assets/files` 上传原始 GLB，并以 `X-Asset-Sha256` 声明摘要，收到 `storageVerified:true` 后再提交完整资产契约。

删除会扫描当前场景、全部发布版本的 `authoringDocument.document.actors`，包括交通灯和障碍物，以及任务/计划引用。存在引用只允许退役，不删历史和原件。通用资源路由不接受 actor-asset 类型，避免权限和删除保护旁路。
