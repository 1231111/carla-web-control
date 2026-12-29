# 本机启动器每次先停服务再启动

按用户最新要求完成：**BAT→PowerShell负责八个应用服务的停止/退出确认及重新初始化流程；普通启动不再因旧服务源码或配置不同而要求手工停进程。** 最终关联回归、连续两轮实机和只检查模式通过。此为本机启动行为验收，不是正式仿真/四项业务或生产验收；`productionAccepted=false`，本轮未提交推送。

## 修改及边界

- `start_all.bat`选择Python后进入`deploy/windows/restart_services.ps1`，保留参数，统一UTF-8输出。BAT是入口，PowerShell真正停止进程并监督初始化直到退出，Python继续既有依赖/身份/应用初始化，及现协议的Run停止/清理读回。没有保留另一份Python默认杀服务实现。
- PowerShell先捕获全部八个端口的PID、创建时间及固定进程对象，再停止5173/8010/8000入口，保持仿真依赖至Run清理尝试完成，随后停止8001/18101/18102/18107/18106。实时核对创建时间/端口，等待退出与端口释放，不追加终止竞争中新出现的监听者。
- 固定保留CARLA2000、Redis6379；不按Python/Node名称全杀、不删除数据或凭据。旧receipt/revision不再决定这些服务是否可停止。
- 正常Python入口同样转交PowerShell监督，不另开一条复用旧服务路径。监督进程持重启锁到初始化退出；Python仍使用原启动锁，两锁分离。内部交接核nonce、监督PID/原生创建时间、仓库和报告，验证后清除交接环境变量，避免传给应用/算法进程。
- `--check`、`--help`、`carla-only`绕过应用停止流程。Python清理协议会尝试停止当前exam Run，核terminal、原生清理、世界恢复、seal/release及独立归档精确回读；无响应/无法认证/超时按用户强制策略继续结束服务，但记录forced-unconfirmed，旧持久占用/原生残留不伪造成已释放，正式门禁保持。

## 软件验证

最终执行`test_start_all.py`、`test_exam_services.py`、`test_restart_services.py`、`test_platform_services.py`：**84 passed、30 subtests passed**。JUnit共114记录、零失败/错误/跳过；含12个PowerShell测试，检查实际PS解析、模拟端口/PID竞争、固定句柄/顺序/保护、只检查绕过、初始化失败、环境恢复、临时文件互斥锁与连续原子报告写入。

原有业务源、算法、评价标准及前端没有改变，不额外运行无关联仿真或前端回归。本轮首次使用部署venv执行pytest发现其未安装pytest，未运行测试；改用仓库既有专用测试venv后完成上述验证，未向部署环境安装测试依赖。`git diff --check`通过。

首开发现场轮实际完成服务启动，但旧PowerShell5.1在最后更新报告时因`File.Replace(...,$null)`返回错误；[原日志](round1.log)保留，未冒称整次成功。最终使用`[NullString]::Value`修复，并补连续两次真实临时文件写入回归。最终源码另做以下两轮。

## 最终两轮实机

从仓库外目录通过真实`cmd.exe /d /c call start_all.bat --no-browser --carla-version 1.0`执行，两轮均使用[同一锁定源](source-lock.json)。没有用单测替代实际服务操作。

| 结果 | 第一次最终源（round2） | 再次执行（round3） |
| --- | --- | --- |
| 启动退出码 / 报告startupExitCode | 0 / 0 | 0 / 0 |
| 八个服务旧PID终止且全换新PID | 是 | 是，前态精确等于上一轮后态 |
| CARLA PID / Redis PID | 26184 / 24312保持 | 26184 / 24312保持 |
| 历史341文件 / 受保护35文件 | 全部SHA未变 | 全部SHA未变 |
| 旧网关状态 | idle，未声称执行了新清理 | idle，未声称执行了新清理 |
| 实测总耗时 | 160.812s | 167.344s |

实测包含逐服务退出/就绪、身份与依赖检查；未完成启动性能优化，不宣称快速重启或目标环境性能达标。两次原始日志、PID/报告与结果见[证据索引](evidence-index.json)、[两轮结果](two-round-results.json)。独立代理纯文件复核了逐端口captured/stopped/after、两轮衔接、日志Ready及world、当前历史/凭据原始字节SHA；没有解密或输出明文凭据。

最终只读`start_all.bat --check --carla-version 1.0`退出0，十个相关端口全部ready、前后PID精确相同，没有重启进程，见[只检查结果](readonly-check-result.json)。独立SDK仅执行原生读取，world仍`14285400470314357154`、异步、fixedDelta=null、无车辆/行人/传感器残留，见[原生空闲读回](final-native-idle.json)。

## 未验证项

真实活跃Run中断后的安全清理/封存释放、真实挂起网关强制结束后的原生残留场景仅有软件路径覆盖，未用本轮两次空闲重启外推实测通过。当前初始化速度业务缺陷、真实HIL和四项生产业务验收结论均未改变。原生恢复未获确认仍应明确待对账，而不是删除占用或伪造成功。
