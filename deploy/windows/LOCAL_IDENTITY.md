# 本机已有管理员凭据

本工具只为主平台已有的 `admin` 用户签发 `run_access` 用户凭据，不创建账号，不修改权限门禁。凭据策略角色为 `operator`，已有平台用户角色仍参与最终限制。该凭据可通过既有 Run 身份门禁；Run 仍须经过冻结、租约和原生控制校验。场景登录本身不发运行命令，也不授予管理员删除权限。

在运行工作站的同一 Windows 用户下，从仓库根目录显式执行：

```powershell
.\.venv312\Scripts\python.exe deploy\windows\local_identity.py init
.\.venv312\Scripts\python.exe deploy\windows\local_identity.py status
```

凭据保存于 `%LOCALAPPDATA%\AI-STAR\credentials\platform-admin.dpapi`。随机凭据采用 Windows DPAPI CurrentUser 加密，目录与文件的受保护 ACL 只允许当前 SID、SYSTEM 和 Administrators。工具拒绝链接/重解析路径、异常权限、损坏文件及重复签发。初始化、启动和状态查询均不输出或复制秘密。

用户需领取时自行执行以下命令，**该命令会替换剪贴板内容**。然后在本机编辑器登录页输入用户编号 `admin` 并粘贴凭据。

```powershell
.\.venv312\Scripts\python.exe deploy\windows\local_identity.py copy
```

命令行、日志、URL 和浏览器存储均不保存明文凭据；剪贴板仅在显式 `copy` 时写入。请按本机凭据管理习惯及时清理剪贴板和剪贴板历史。

已有启动器 `management_spec()` 在下次启动管理服务时从该受保护文件派生 `AW_HIL_RUN_IDENTITIES`，只注入 SHA-256 与既有角色。已经设置的部署环境策略优先，包含显式空策略时也不回退本机身份。凭据文件存在但无法核验时停止启动，不创建新凭据或匿名回退。重新启动不更换凭据；服务运行中不会自动改写策略。

已有本机账号可显式设置登录密码：

```powershell
.\.venv312\Scripts\python.exe deploy\windows\local_identity.py set-password
```

命令隐藏输入并要求两次确认，接受 1–128 个 ASCII 字母、数字、下划线或连字符。密码仍用 CurrentUser DPAPI 和原 ACL 保存，平台策略只存摘要；初次 `init` 仍生成随机长凭据。改密后需在无在途操作时重载管理与场景服务以撤销旧凭据、清空旧会话。会话 cookie 和 CARLA 网关执行密钥的长度规则不变。具体本机密码不写进仓库。

首次启用或撤销须由维护者核对在途 Run/写入及服务进程归属后重载管理服务，保持 CARLA 和仿真网关。工具不停止或启动任何服务，不自动启用执行、创建 Run 或操作世界。要撤销/轮换须独立安排当前会话和旧进程的退出，不可仅删除文件便认为运行进程中的策略已撤销。
