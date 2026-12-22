# 阶段2：离线工具作业与所有权

起点b865e85，阶段2落点见stage2-tool-design.md。`productionAccepted=false`，现场8010未切换。

## 实施

- `tool_jobs.py/tool_job_routes.py/export_routes.py`：权威引用提交202、所有者查询/幂等取消、同app生命周期回收；单活动、等待0、有限终态登记。未知清理保槽，取消意图不当成功。
- `tool_process.py`：标准库异步进程监督；Windows挂入不可逃逸Job后才恢复执行，POSIX独立组；双流各512KiB、有限运行/取消/父子孙收束。真实等待收尾才给cleanupConfirmed。
- `tool_lock.py/offline_tool_runner.py`：固定官方包/文件SHA/参数、实际版本探针；探针和执行共享单槽。CSV/dat限8MiB、输入复核有界，记录核实体/时间/有限值/速度动作与时长，退出0不能单独判通过。多次取消在probe/进程/复验三个窗口均转换为同一意图，持有原任务直到进程/线程和文件所有权收束；未知保留目录。
- `pipeline.py`移除旧同步外部命令：旧validate只结构/XSD、旧execute始终blocked，不能通过环境变量成为第二CARLA写者。
- `site.py`显式转发API生命周期，修正式Starlette Mount不传播startup/shutdown的问题；未另建协调器。
- 三启动入口固定workers=1；工具安装器/锁/原MPL许可证进入两包，二进制不进Git。容器有工具契约资源，但Windows锁不代表Linux可运行。

## 证据与检查

目录`evidence/production-completion/stage2/`。

| 范围 | 实际结果 |
|---|---|
| 模块API/工具全量 | 最终645通过、0跳过、2既有依赖警告，`api-accepted.txt`；首轮642通过；中间643通过/2失败原件`api-final.txt`保留，测试PID发布竞态用原子就绪信号修复，非删断言 |
| 真进程回收 | `process-tests.txt`：29项；正常/非零/输出超限/超时/父子孙/父先退/两次取消/Job准入与关闭故障/句柄不增长 |
| 工具/API组合 | `combined-final.txt`122通过；独立`combined-isolation-fixed.txt`137通过；不相加当独立总数 |
| API与生产wrapper | `job-routes.txt`23项，main/site同协调器提交/GET/取消/关闭、跨owner404、忙/未知阻槽、无配置/未锁501；3秒夹具期间health/场景请求有毫秒实测 |
| 真实工具 | `probe-runner.py/.json`：官方esmini3.13.0，真实TAG/REV、非零版本退出码、12s/241帧、stop@5s回读、产物SHA及清理；不是模型/物理验收 |
| 真实平台链 | `verify-http.py/http-results.json/http-final.txt`：临时真实平台权威场景→作业202→真实esmini→记录1201帧/60s，stop@10s读回；健康+场景GET各合计约100–170ms（仅本机功能响应量测）；另一真实作业取消/清理确认 |
| 构建/类型 | `typecheck.txt/build.txt`通过；Web源码未新增UI，不重复声明截图产品验收 |
| 独立制品 | `packages.json`实际source/runtime打包及verify，运行包用本轮仓外构建；安装与现场切换未在此宣称完成 |

版本探针实际退出4294967295是该固定Windows发行行为，必须同时核精确TAG/REV及文件锁，非放宽到任意非零。CSV有模型缺失warning保留，scope明确routeTracking/nativeAssets/physicalAccuracy=false；不把默认模型当真实资产。

原组合测试曾卡住：故意cleanup未知保全局槽的测试未隔离影响后例；用测试作用域独立Semaphore并恢复别名，产品仍保未知锁。取消probe被误分unavailable及验证线程未收束提前删目录均通过独立复现后修复，原日志保留。临时探查目录的CSV曾被dat2csv工具覆盖；最终证据来自新临时目录重新运行csv_logger，不冒用旧文件。

## 未验与剩余

本轮关闭EX-04/05、DEP-01软件门禁；esmini只验已声明子集的离线记录，ScenarioRunner离线解析未锁定、CARLA正式制作场景链仍未接入。POSIX分组代码存在但本机Windows回收证据不能代替Linux实测。Docker镜像未实际构建。新作业前端展示在阶段6接入。真实任务/租约、资产蓝图/碰撞/动力学、受信入口与8010部署仍依阶段3–7完成。
