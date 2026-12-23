# 阶段2开工落点：离线工具隔离

起点b865e85；依据用户冻结阶段2，EX-04/05、DEP-01。现有roadgen/Blender单槽及产物验证保留；本轮统一esmini和旧pipeline旁路，不另建世界写者。`productionAccepted=false`。

| 文件/函数 | 具体职责 | 门禁 |
|---|---|---|
| 新`api/app/tool_process.py` | 异步有限子进程，POSIX独立组/Windows Job Object所有权，stdout/stderr各512KiB、超时/取消/退出树收束 | 真子进程子孙回收、输出超限、父先退/子持管道、清理未确认不放槽 |
| 新`tool_lock.py`、`tools/esmini/*` | 已核GitHub版本/摘要/许可证锁，绝对路径+版本探针+完整依赖文件验证；固定参数 | 文件存在/任意命令不算ready，未锁或变更拒绝，探针有界 |
| `offline_tool_runner.py` | 有限纯离线esmini流程，暂存权威XODR/XOSC，运行记录独立复验 | 退出0但无产物/坏产物/无完成时长/少实体不通过 |
| 新`tool_jobs.py` | 单活动槽、等待0、有限终态记录，提交/查询/取消及shutdown；按所有者隔离 | 202后状态可查，第二任务503，取消幂等，未知清理保持锁 |
| `export_routes.py/tool_routes.py/main.py` | 权威引用提交202、作业GET/取消POST、状态探针；app生命周期回收 | 工具期间health/场景读取实测、跨用户拒绝 |
| `pipeline.py` | 移除旧同步外部程序执行；旧validate仅结构/XSD，旧execute始终blocked | 即使配置SCENARIO_RUNNER_CMD也零spawn；正式执行仅阶段3租约链 |
| `tool_configuration.py/deploy/*/tools/editor.py/README` | 工具路径与锁配置、三入口workers=1、交付资源 | WEB_CONCURRENCY=3仍worker1；新锁资源独立包可用 |
| 新`test_tool_process.py/test_tool_jobs.py/test_tool_lock.py`及现tool/pipeline/export tests | 真子进程故障、API并发、可信探针/产物语义、原Blender/roadgen回归 | 无跳过掩盖；软件替身不计真实工具通过 |

提交入口沿用POST`/scene-export/esmini`（sceneId/version权威引用）；返回202含jobId、状态/取消URL、输入摘要与工具证据。GET`/scene-editor/tool-jobs/{id}`和POST同路径`/cancel`。状态QUEUED→RUNNING→VALIDATING→SUCCEEDED/FAILED/TIMED_OUT/CANCELLED；QUEUED只是已准入准备期，不建等待队列。活动1，终态记录有限且可回收，活动/未确认记录不淘汰。

ScenarioRunner的`--openscenario`会控制CARLA，不得作为离线复读命令接入。真正只解析的受审命令未锁前标未接入。旧HTTP运行已在阶段1封闭，底层任意命令本阶段移除。

偏离登记S2-D01：实际部署`app.site`是Starlette挂载FastAPI，Mount不转发子lifespan，故新增作业协调器在正式wrapper未启动。最小修正`site.py`显式进入/退出`api.router.lifespan_context`，并增加实际wrapper启动/关闭回归；不新增第二协调器。S2-D02：真实取消在版本probe期间曾错误分类unavailable/FAILED（清理为true），已留`http-first.txt`，必须按已确认取消回执分类，不能把取消意图当清理证据。

esmini候选已读官方release API：v3.13.0，2026-12-21发布；Windows bin压缩包45,883,934字节，官方API SHA256 `c9912e8ba663deb0696da7b26bd354504198e2c1068a1501d1826b994cf94f28`。阶段2安装到源码外，核实际版本/运行记录格式后才写ready；候选尚非已验。许可证/来源逐项锁定，二进制不入Git、不捆绑未知模型。
