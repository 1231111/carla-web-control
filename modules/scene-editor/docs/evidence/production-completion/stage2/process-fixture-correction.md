# 真进程取消夹具握手修正

阶段2首轮最终API全量结果为2失败、643通过、2项既有警告，原始证据保留在 `api-final.txt`。两个失败均在 `test_tool_process.py` 的外部Event取消和asyncio任务取消用例：`grand.pid` 文件已由 `write_text` 创建，但数字尚未写入；父测试仅凭文件出现即发取消，孙进程在写入前被正确终止，后续 `int('')` 失败。

修正仅限真实测试夹具：父/子/孙先写各自 `.pending` 文件并关闭，再同目录原子替换发布 `.pid`。最终文件可见即表示完整PID已发布；取消仍根据真实孙进程状态触发，不增加固定等待。保留原超时、输出上限、进程回收与心跳判据，生产 `tool_process.py` 未因这次失败修改。

`assert_tree_gone` 额外明确检查最终PID内容为数字，继续逐个核对三进程均已退出。定向29项重跑结果见 `process-tests-after-fixture-fix.txt`；原先 `process-tests.txt` 与全量失败日志不覆盖。全量门禁仍须由主代理完整重跑，不能以定向通过替代。
