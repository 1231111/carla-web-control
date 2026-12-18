# 主线修复预登记 2026-12-17T17:29:52.9622411+08:00
master 和 origin/master 为 99963e00e6f4b4339ea27a9e7c6d58d258c40d9d，ff-only 拉取成功。原有 backend/data/platform_state.json SHA-256 105D3FDAD969556A3D085BAD0A395882AD5E0571F7A86EF01627CB0D3719D673。证据 D:\dynamics-real-machine-20261217-163352 全程只读。
只排查仓库同故障类。通过 git grep 或 rg 检索运行时代码及直接测试、规格，排除生成物、归档副本、第三方依赖和无关功能。定位后逐项追加文件级预登记，先红测和根因确认，再修改实现。
P0-1 backend/application/runtime、backend/bootstrap.py、backend/interfaces/http、services/platform-api/app 对执行租约、命令和收据的容量、代次、淘汰、续租与重放。P0-2 同路径与 apps/sim-workstation/src 检查执行状态、HTTP 404/503、契约错误、对账与呈现。P0-3 同路径检查原持有者恢复、驾驶权限、在途写、持久化与异常终态。P0-4 同路径查车辆物理准备、复位、启动控制、制动自检和失败报告。P1-1/2 同路径查专项、任务、运行终态映射、通用与专项测评、报告与界面。P1-3 只读 backend、deploy/windows 的传感器和流生命周期与本次真实日志。以上仅含对应测试目录和 docs/verification 交付记录，不交叉改造无关服务。
