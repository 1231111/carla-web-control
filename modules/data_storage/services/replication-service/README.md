# C1 单次复制任务

本包没有入站监听端口。按一个已确认的 Run 执行一次，结束后退出。只需要 Python 3.12 标准库。由本机任务管理器传入 [配置样例](config/service.env.example) 中的变量，单独运行 `python main.py --run-id <规范的Run-UUID>`。

- 源端只需 C1 摄入的只读身份。目标端使用 L1 写身份和不同的 L1 复核身份，两者指向同一服务。凭据保存在本机私有文件。
- `replication/domain.py` 核对热清单、网关确认和原始包，拒绝失败记录。部分覆盖仍标为 partial。
- `replication/application.py` 逐包上传，确认 L1 的精确清单与摘要，再用独立读身份逐包核对。
- `replication/infrastructure.py` 将最终回执写入 `AW_HIL_REPLICATION_RECEIPTS` 指向的私有绝对目录。卷须支持原子硬链接。相同回执可重放，不同回执拒绝覆盖。

成功时标准输出为 JSON 回执，失败退出码非零。未确认时先核对源和目标，可重新提交完全相同的 Run。此任务无权删除热数据、修改保留策略或推进测试状态。

## 模块维护入口

本工程的 API、业务、契约、测试及部署入口由 [module.json](module.json) 定义。API 位于 `main.py`，业务位于 `replication`，测试归本工程 `tests/`。契约从 `contracts/` 发现，公共网络协议继续引用 `release.json` 中锁定版本和 SHA-256 的 `cluster_runtime`，不得复制修改成另一份协议。原 `main.py`、监听地址、配置和数据归属沿用。

在本工程目录执行：

```sh
python deploy/check.py
python deploy/check.py --test test_*.py
python deploy/package.py --output ../../release/replication-service.zip
```

第一条只读检查本模块文件、Python 语法和公共契约摘要。测试可用精确文件名重复 `--test` 选择本轮受影响类；pytest 函数式契约测试加 `--runner pytest`，无匹配或零 unittest 用例均拒绝。打包入口固定本服务角色，复用原发布器且不会启动其他进程；测试留在源码工程，不进入生产运行包。独立运行包内仍可执行 `python deploy/check.py`，部署沿用本文件原配置及 `python main.py`。


本工程归属功能模块 `modules/data_storage`，作为独立进程保留自己的API、业务、契约、测试和部署入口。旧 `services/replication-service/data` 若已有本机数据仍保持原位置；源码迁移不会自动启动进程或迁移数据。
