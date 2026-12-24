# Redis 平台登录与场景 SSO 软件验证记录

- 规格：PRODUCT_SPEC V1.2.72 §78.25。
- 行为：主平台每次路由读取 `/api/v1/auth/session`；缺失、过期、撤销或权限策略改变进入 `/login`。平台登录复用既有用户编号和运行凭据；不新增密码账号。opaque HttpOnly cookie 固定 1,296,000 秒。登录会话记录按 token SHA-256 key 存 Redis，含用户/角色、runRole、凭据摘要、签发和到期信息；明文凭据不持久化。受保护平台 API 由 `AW_HIL_REQUIRE_PLATFORM_SESSION=1` 中间件检查会话/当前权限，浏览器写操作校验 Origin。
- SSO：主平台针对 `scene-editor` 签发一个 Redis-backed 60 秒单次 code。浏览器只在 URL fragment 短暂携带 code，编辑器后端消费 code 并接收平台签发的目标专用子 session；编辑器将其置于 HttpOnly cookie，并对每次受保护请求实时调用平台解析。子 session 受父平台会话、角色/权限变化与固定到期约束。编辑器退出撤销自己的子 session，不撤销主平台登录。当前注册 client 只有场景编辑器。
- Redis：`redis:7.4-alpine` Compose 服务限定发布 `127.0.0.1:6379`，AOF `everysec` 持久卷。Windows `start_all` 先探测外置 Redis；本机默认不可用时尝试启动 Compose 的 `auth-redis`。Redis 失败则停止启动，不提供内存登录或匿名管理员 fallback。

## 软件验证

- 平台身份、SSO、Run access、资产与工作站桥接：`services/platform-api` 相关 5 组，66 项通过。新增 fake-Redis 覆盖会话 TTL、token 缺失、credential 摘要吊销、用户角色降级、限流、single-use/client audience、子会话跟随父会话失效、跨 Origin 拒绝、middleware、Redis 故障 fail-closed。
- 场景编辑身份接口：22 项通过。主站 SSO exchange、旧直接凭据入口、每请求平台解析、用户绑定、viewer 只读、退出撤销及来源安全通过。
- 场景编辑器前端：全量 43 个文件、714 项通过；类型检查通过。公开模型来源预览保留。
- 主平台前端：认证/路由、会话失效跳登录、系统固定身份、布局相关 7 组 51 项通过；`npm run build`（包含 `vue-tsc`）通过。构建保留既有 missing background asset 和大 chunk 体积提示。
- Windows 启动器：`deploy/windows` 全量 130 项通过；Compose `config --quiet` 通过。
- 仓库主平台前端全量 111 文件，1,164 项通过、1 项失败：`src/modules/live-engine/renderer/provenance.test.ts` 中既存的 `LidarScene.js` 锁定 SHA 期待 `5d088…a2cfb`，实际文件 SHA 为 `f37922…ae21`。本次未修改 renderer 文件，也未调整/移除该 baseline；认证相关 suites 均通过。

## 现场限制及当前状态

- 当前 `127.0.0.1:6379` 没有 Redis listener；Docker daemon 目前不可用。`docker compose config --quiet` 仅说明 Compose 文件语法有效，不能证明镜像拉取或 Redis 容器实跑。
- 当前正在运行的 `8000` 老进程对新 `/api/v1/auth/ready` 返回 404，未加载本次代码；未重启管理服务。后台真实 `8000/8010` 尚未接入这版 Redis/SSO，会话浏览器 E2E 未做。当前用户 `abc` 的本机管理员运行凭据状态仍未配置；不会自动签发。
- 源码已为 `start_all`、`run.sh`、Compose 声明强制平台 session。运行前须先提供可用 Redis，然后在没有活动 Run/在途管理写入时受控重载 8000；再配置/领取既有用户凭据后实测登录与 SSO。未验证真实 Redis 持久化重启、运行会话轮换或跨主机 HTTPS 部署。
- 不改场景 API/模型、唯一场景存储、CARLA 写者与 Run 所有权语义；`productionAccepted` 与其他阶段门禁不变。
