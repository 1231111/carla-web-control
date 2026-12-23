# 本机已有管理员改密（2026-12-24）

用户要求修改已有 admin 的密码，并提供场景登录页因 43 字符下限拒绝输入的截图。同步调整本机 DPAPI 凭据校验、平台 Bearer 校验、场景登录与建模身份传递、工作站输入规则；不内置默认密码，不增加账号。`local_identity.py set-password` 隐藏输入、两次确认、原子替换受保护文件；初次 init 仍生成随机长凭据。

密码仍由原身份策略的 SHA-256 精确匹配；角色、匿名拒绝、同源/限流和逐请求平台复核不变。会话 cookie 仍随机生成、至少 43 字符、HttpOnly/SameSite=Strict、15 分钟期限。CARLA 执行密钥规则不变。

| 验证 | 结果 |
|---|---|
| Windows DPAPI/ACL 与显式改密测试 | 8 通过 |
| 场景会话边界 | 23 通过 |
| 平台身份与 Run 权限 | 10 通过、7 子断言通过 |
| 场景 Web 全量 | 49 文件、751 测试通过 |
| 从 e6fed68 提取的仅登录改动前端 | 类型检查、生产构建通过；保留体积警告 |
| 实际 8000 平台身份 | 新密码 200，旧凭据及错误密码 401，匿名资产 401 |
| 实际 8010 | 新密码登录、会话复核、建模草稿读取 200，退出成功；实际加载的脚本 minlength=1 |

重载前平台 idle、无 Run，网关无租约/在途命令，建模无待执行作业。仅登录改动部署在 `C:/Users/Administrator/.codex/releases/platform-api/20261224-admin-password` 与 `C:/Users/Administrator/.codex/releases/scene-editor/20261224-admin-password`，沿用原数据和已登记身份。平台运行副本基于 e6fed68，仅改 run_access；其 data 目录联接原 services/platform-api/data。编辑器以原已发布制品为基础，仅改两个身份文件和从基线构建的前端。旧制品保留，当前未完成内容包代码未部署。

运行时使用仓库已有场景 API 锁定依赖；原环境缺 httpx 等依赖，已按既有 requirements.lock 补齐。原 CARLA PID45220、网关 PID30196 保持，未创建 Run 或导入测试资产。实际密码、旧凭据及部署执行密钥未写入仓库。操作证据见 [live.json](live.json)。本轮为身份修复，不是内容包或生产验收。
