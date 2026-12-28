# 对象故障与 HIL 心跳软件验证

本报告只覆盖真实本机子进程/服务协议与注入CAN总线的软件故障验证，没有由子代理连接或写CARLA，没有把HIL软件总线当物理台架。原生Run失败/同世界恢复由主代理采集并另独立核验。

新增 `modules/algorithm_center/services/algorithm-service/tests/test_exam_runtime_failures.py`。候选均为独立真实Python子进程，先按原体检3帧/重启与lease暖机通过，只对正式Run请求注入故障：

| 失败触发 | 验证结果 |
| --- | --- |
| 正式帧无限等待 | 按被冻结1000ms预算timeout拒绝，子进程被终止，不沿用旧输出 |
| `os._exit(23)` | crashed拒绝，未得到新输出，不把体检输出冒充本帧 |
| 转向值2超范围 | invalid_number拒绝，output=null |
| 返回control/2 | contract_version拒绝，不能按control/1误用 |
| 已ready后、正式frame前kill真实worker | crashed/offline路径拒绝，进程已退出、adapter关闭 |
| 注册control/2 | 建对象前拒绝，不残留记录或可租槽 |

逐一核验拒绝回执的 Run/vehicle/frame、明确 safe-stop 控制 throttle0/brake1/steer0、已released、真实进程poll终态、池中无未释放槽、对象failed。相同不可变候选可重新实际check，重新租新的lease，不能借旧lease继续运行。另通过真实worker的HTTP服务边界提交非法正式输出，回执rejected且进程终止。测试服务未调用CARLA，不能据此称原生控制已经停车。

HIL新增CAN心跳中断测试：真实显式布局encoder/decoder通过注入Bus完成check/bind/frame，超过冻结heartbeatMs后既有watchdog进入 `heartbeat_missing`，发送映射急停帧、解析同请求ACK，再释放session/关闭Bus。它验证软件心跳/急停流程，模拟ACK的hardwareStopConfirmed只限该显式软件夹具，不能作物理ECU/供电/线束/急停联锁证明。

原始日志 `failure-paths-final.txt`：**20 passed、21 subtests passed**，8.80秒。范围为新对象运行故障4测试+4子场景、CAN传输/生命周期及既有HIL/Ethernet关联测试；警告为已有Python模块导入/FastAPI/依赖弃用提示。使用外部临时目录、-B、禁pytest缓存；没有运行未关联页面/前端全量，也没有改运行时或原生验证工具。

真实显式rejected及其后同世界正常Run见 `actual-recovery-pair.json`。该对照不覆盖所有原生timeout/crash/offline；其后主代理追加的真实异常Run须独立说明。项目整体仍有工况/观测/硬件/交付门禁，productionAccepted=false。

原生fault-timeout-01暴露算法deadline与HTTP网络deadline相同：client先read timeout，拿不到service随后形成的timeout/safe-stop/released回执。按主代理要求已补仅错误回执传输窗口：`ExamAlgorithmClient.exchange` 与shadow frame的HTTP预算为冻结候选deadline+0.5秒（最大30.5秒），候选请求deadline、registry执行deadline、runtime实际latency拒绝门禁不变。公共Endpoint仅这两类frame路径允许30.5，其他路径仍30。迟到的正常控制输出不会因网络预算加长获准执行。

新增真实独立mTLS算法服务+真实无限等待child测试，先check/lease暖机ready，冻结1000ms正式帧在服务端形成reason=timeout、output=null、精确safe-stop与released=true，client约1秒内成功取得错误回执，后续release返回replayed=true。另验证30秒候选的最大30.5秒传输预算与shadow路径，非frame路径不放宽。此追加3项与cloud真实mTLS关联组共 **4 passed**，见 `timeout-receipt-tls-final.txt`；没有调用CARLA或修改原生运行时/验证工具，原生timeout02由主代理另行复验。
