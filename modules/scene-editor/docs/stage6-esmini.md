# S6 esmini 真实校验器接入记录

锁定官方 esmini `v3.9.0`（build `6434`，tag commit
`efbf7ee1a46b52a3d84799282069e6daae942b2b`），许可证为 MPL-2.0。
Windows x64 发行包及来源：

- 发布页：<https://github.com/esmini/esmini/releases/tag/v3.9.0>
- 官方资产：<https://github.com/esmini/esmini/releases/download/v3.9.0/esmini-bin_Windows.zip>
- 包大小：43,877,513 字节。
- 官方包 SHA-256：`896d2169d4669f851aadd43cf6789f20dbdf39792f6c31ea54810b8a17b20fdd`。

官方压缩包已下载并核对 SHA，安全解压到仓库外工具目录。
`tools/esmini/upstream-lock.json` 锁定实际可执行文件和同目录两项 DLL 摘要；
它们不进入 Git 或场景模块发布包。运行配置通过已有 `ESMINI_BIN` 注入；
本轮实测只在隔离调用的进程环境设置，未修改现场配置、服务或端口。

`api/app/esmini_runner.py` 每次执行前核对可执行文件及 DLL 摘要，实际探测
`--version`、`--help`。官方二进制的查询命令返回 -1（Windows 可读为
4294967295），仅在版本 tag、build 及必需 CLI 文本同时吻合时接受。
已实测参数为 `--headless --osc scene.xosc --fixed_timestep 0.01
--csv_logger trajectory.csv --logfile_path engine.txt`，没有禁用控制器或替换场景语义。

Runner 只接收 XOSC/XODR 字节并使用隔离目录的固定文件名，拒绝外部脚本、
控制器、目录和任意文件路径。输入上限分别为 4/2 MiB；CSV 上限 16 MiB，
标准输出及引擎日志各上限 2 MiB；默认总墙钟时限 10 秒；双执行槽；
取消与超时先回收整个作业进程树，再清理目录。超时不会截短为几秒后
声称长场景通过：文档 duration 必须与 XOSC 完整停止条件一致。

完整通过要求进程退出 0、CSV 中实体集合等于 XOSC ScenarioObject、每实体
至少两帧、从 0 开始按 0.01 秒连续递增、每对象速度/位置/航向为有限数值、
末时钟覆盖完整 duration。结果包含 CSV 原文（有界）、摘要、字节数、帧数、
各对象首末速度/位姿和引擎日志摘要；调用方可将 CSV 放入导出包独立复核。

真实离线验证使用明确标识为“自定义设计”的车辆定义及真实 OpenDRIVE 字节：
初速 2 m/s，1 秒触发变为 4 m/s，3 秒停止。esmini 实际取得 302 帧，
时钟 0 至 3.01 秒，位置 X 从 5 至 15.04 米，Y=-1.75 米，速度 2 至 4 m/s。
首轮完整 runner 证据在本机临时目录 `aw-hil-s6-esmini-evidence-rkbb6smm`，
含 XOSC、XODR、CSV 和结果 JSON。逐帧 CSV 字节数 95,814；
摘要 `31b276b5553f3d5480c8656752804fc2f14d33744e0419a0b58e471b9970a7f3`。

这是 esmini 标准场景离线执行及独立回读证据，不是实车标定、CARLA
蓝图导入、车辆动力学精度或生产验收结论。