# 普通操作员持久身份只读复核

复核通过，范围为受保护身份文件、启动器摘要策略及现有部署记录；`productionAccepted=false`。机器结果见 [identity-setup-review.json](identity-setup-review.json)。本次未创建账户、配置凭据、改角色、重载服务、操作浏览器或 CARLA，也未输出秘密。

普通平台用户 `06cadef7-d9c3-4ee1-99dc-3c30e00c5a56` 的用户记录角色确为 `operator`。其凭据独立保存在 `platform-users.dpapi`，当前 Windows 用户 DPAPI 可解读，文件与父目录 ACL 均验证通过；密文不含明文凭据，无更新锁或临时文件残留。原 `platform-admin.dpapi` 的 SHA-256 与配置前记录一致，原 schema 保持，复核前后两份文件字节都未变化。

连续三次纯函数重新读取得到相同的两身份策略。策略每项只有 `sha256` 和 `role`；普通用户摘要与受保护原件匹配，`management_spec` 生成的策略相同，命令行和生成环境均未包含普通用户明文秘密。显式 `AW_HIL_RUN_IDENTITIES` 仍优先，未变成自动覆盖。DPAPI绑定当前 Windows 用户，这不证明凭据可跨用户或跨机器迁移。

只读扫描了 Git 列出的源码、报告与配置等常见文本文件 11,220 份，普通用户秘密命中为0；17份超过8MiB的原始证据文件未扫，名单保留在JSON中，不宣称无限范围的秘密扫描。未检查运行中管理进程的环境：现有解释器无 `psutil`，本次未安装依赖或重启；此项明确为 `unverified`，不与已验证的启动器生成环境混淆。

[账户建立记录](operator-account-setup.json)、[凭据建立记录](operator-credential-setup.json)、[管理服务重载记录](management-policy-reload.json) 与 [普通页面登录记录](operator-login-ui.json) 的用户、角色及身份数量一致。标准UI登录是主代理已取得的证据，本复核未重复登录；重载首次助手参数错误与更正记录保留，不将首次尝试写成成功。

实现相关四组测试已为 **67 passed、3 subtests passed**，本次只读复核未重复测试。之前可选 `test_run_access.py` 首次收集因现场目录所有权锁被拒绝，未执行测试，不计入上述通过数。
