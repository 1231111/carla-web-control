# Windows 本机考试启动故障修复（2026-12-25）

阶段编号/名称：V1.2.84 本机启动缺陷修复，沿用 §78.37 既有模块和服务边界。

## 问题与现场核对

用户报告 `start_all.bat` 在 Redis 就绪后报 `Local exam security bundle is incomplete or contains unexpected files; left unchanged`。该错误来自严格的安全目录文件集合校验。当前实现新增 `algorithmProbe` 客户端，旧四客户端布局会触发这一检查；新增身份的两份文件已纳入当前白名单。

本轮第一次只读检查时，现场安全包已经包含全部文件：无缺件或额外条目、manifest 摘要匹配当前 Windows 用户，ACL、证书有效期、证书链、私钥匹配均验证通过。本轮未保存到用户报错时的目录快照，因此不能认定原始现场具体缺了哪个文件；没有删除、补签、重建或轮换现场凭据。

实际重跑越过安全包检查并启动四考试服务后，平台 8000 退出。`management.log` 明确报 `ModuleNotFoundError: No module named 'cluster_runtime'`。原因是启动器直接使用 `uvicorn app.main:app`，绕过服务 `main.py` 中的源码公共契约路径引导。

## 完成项与文件

| 文件 | 修改及目的 |
| --- | --- |
| `modules/platform/services/platform-api/app/__init__.py` | 直接导入 API 包时复用既有精确源码 checkout 判断，补公共契约路径；独立包仍优先自身契约，不借任意祖先目录。 |
| `deploy/windows/local_exam_security.py` | 安全包集合不匹配时列出缺失的标准文件名和额外条目数量；未知文件名、token、私钥不输出，校验和拒绝行为保持。 |
| `deploy/windows/test_local_exam_security.py` | 同步五客户端身份断言；重现旧四客户端包，验证缺件诊断和三种检查/启动调用均保持文件字节、时间戳不变；额外文件诊断不泄露未知名称。 |
| `deploy/windows/test_platform_services.py` | 实际服务 cwd、无继承 PYTHONPATH 的完整平台导入及考试 OpenAPI 路径回归；独立包本地优先、缺包禁止借祖先目录。 |
| `deploy/windows/test_exam_services.py` | 删除检查时把本机配置清空的不一致 mock；准备和只读检查使用相同真实本机配置，保留源码漂移必须被拒绝的原断言。 |
| `deploy/windows/EXAM_STARTUP.md` | 补安全包诊断、只读验证命令及平台公共包导入故障说明。 |
| `docs/progress.md`、本报告 | 记录缺陷、测试对应关系、实机结果和未验证范围。 |

接口/模型变化：无。未改变 API、权限、Redis 登录、Run 状态机、世界唯一写者、模块部署归属或生产验收门禁。

## 测试、构建与回归

使用现有仓库外 `%TEMP%/aw-hil-module-ownership-venv/Scripts/python.exe`，未向启动环境安装测试依赖。

| 修改/关联范围 | 定向检查 | 结果 |
| --- | --- | --- |
| 安全包诊断、五身份和只读保持 | `test_local_exam_security.py`，真实 Windows ACL、OpenSSL、回环双向 TLS | 6 passed |
| 考试服务配置与身份、进程复用 | `test_exam_services.py` | 15 passed |
| 平台直接导入、独立包边界与就绪探测 | `test_platform_services.py` | 13 passed，3 subtests passed |
| 关联一键启动编排回归 | `test_start_all.py`，PYTHONPATH 指向 `deploy/windows` | 36 passed，13 subtests passed |
| 五份修改 Python 文件 | Python 3.12 语法编译，产物放仓库外临时目录 | PASS |
| 已跟踪修改 | `git diff --check` | PASS |

共 70 项测试、16 项子断言通过。未修改前端，未重复前端类型检查、构建或无关业务全量测试。

实际执行 `cmd.exe /c start_all.bat --no-browser --carla-version 1.0` 返回 0，打印 `Ready: http://127.0.0.1:5173/ai-exam`。随后 `start_all.bat --check --carla-version 1.0` 返回 0，2000、6379、8001、8000、5173、8010、18101、18106、18102、18107 全部 ready。考试页面、平台 health、认证 ready、独立编辑页面均实际 HTTP 200。

CARLA 保持原 PID 26184、原生世界 `14285400470314357154`。现场 31 份既有证书、私钥和 token 在实机验证前后逐文件 SHA-256 和修改时间完全相同。未修改管理员密码、未创建考试任务或 Run、未创建世界 Actor。

## 未完成项/风险与验收边界

原始报错时的目录快照不存在，不能追溯当时的具体缺件；若确有旧布局或损坏包，启动仍拒绝并明确诊断，不自动补签或轮换。现场当前完整包已验证可用。本次只证明本机启动与服务连接通过；没有真实台架设备则 HIL 仍 blocked，未以服务就绪代替正式 Run、算法效果或生产验收，`productionAccepted=false` 保持。

是否符合规格：符合本轮缺陷修复范围。未提交、未推送。用户可直接使用现已启动的考试入口；本报告不请求新的产品阶段验收。
