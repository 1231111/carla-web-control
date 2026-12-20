# C1 单次复制任务

本包没有入站监听端口。按一个已确认的 Run 执行一次，结束后退出。只需要 Python 3.12 标准库。由本机任务管理器传入 [配置样例](config/service.env.example) 中的变量，单独运行 `python main.py --run-id <规范的Run-UUID>`。

- 源端只需 C1 摄入的只读身份。目标端使用 L1 写身份和不同的 L1 复核身份，两者指向同一服务。凭据保存在本机私有文件。
- `replication/domain.py` 核对热清单、网关确认和原始包，拒绝失败记录。部分覆盖仍标为 partial。
- `replication/application.py` 逐包上传，确认 L1 的精确清单与摘要，再用独立读身份逐包核对。
- `replication/infrastructure.py` 将最终回执写入 `AW_HIL_REPLICATION_RECEIPTS` 指向的私有绝对目录。卷须支持原子硬链接。相同回执可重放，不同回执拒绝覆盖。

成功时标准输出为 JSON 回执，失败退出码非零。未确认时先核对源和目标，可重新提交完全相同的 Run。此任务无权删除热数据、修改保留策略或推进测试状态。
