# reports 测试入口

在仓库根目录执行 `node apps/sim-workstation/src/modules/reports/tests/run.mjs`。已有测试保留在业务文件旁，入口按模块范围运行；跨模块行为回归由宿主受影响测试覆盖。

报告页复用测评业务，其既有报告加载、失败反馈与导出测试保留于 evaluation/views/evaluation-pages.test.ts；模块入口实际运行这组测试。
