# 算法包接入（轻量版，不做 SaaS）

## 流程
注册算法版本（协议选 process，params 声明 runtime 与 package）
→ 契约校验（manifest 声明输入 frame/simulationTime/vehicle/sensors，
输出 throttle/brake/steer）→ 健康检查真实试运行 3 帧
→ 任务绑定算法版本 → 运行初始化争抢单执行槽（争抢不到 FIFO 排队，
可查位置）→ 加载算法子进程 → 逐帧输入车辆状态与传感器摘要
→ 算法输出油门/刹车/方向 → 写回车辆 → 超时/崩溃/非法输出降级
安全停车并记录事件 → 结束释放执行槽，队列下一个自动获得。

## 算法包格式
目录内放 `manifest.json` + 入口 `.py`，见 `example_algorithm/`。
协议 `aw-hil.algorithm-process/1`，JSON 行 stdin/stdout：
先收 `{"type":"init","params":{...}}` 回 `{"type":"ready"}`；
每帧收 `{"type":"step","frame":N,"simulationTime":s,"vehicle":{...},
"sensors":{...}}`，须在 timeoutMs 内回
`{"type":"control","frame":N,"control":{"throttle":0..1,"brake":0..1,
"steer":-1..1}}`。

包目录放在白名单根下（环境变量 `AW_HIL_ALGORITHM_PACKAGES`，
默认 `modules/algorithm_center/examples`），注册时 params.package 只写目录名。

## 现状与边界
- 内置基线算法与示例外部包的历史离线记录使用假车辆积分模型，
  不代表真实 CARLA。当前测试位于算法所属模块的 `tests/` 与独立仿真服务的 `tests/`，以实际运行结果为准。
- 执行槽与逐帧闭环位于 `modules/simulation/services/simulation-service/application/runtime/algorithm_process.py`，
  车辆适配器接口 state/sensors/apply/tick；接入真实 CARLA 时由
  simulation-runtime 提供适配器，算法进程不直接写世界。
- 未做：多租户、容器镜像、算力配额、远程算法服务。

## 真机验证步骤（GPU 工作站）
1. 拉取代码，启动后端与 CARLA，确认单车场景可运行。
2. 把示例包目录放进白名单根，注册算法：type=control、
   protocol=process、params={"runtime":"aw-hil.algorithm-process/1",
   "package":"example_algorithm","algorithmParams":{"targetSpeedMps":8}}，
   contract 按 manifest 声明填写。
3. 点健康检查，应显示试运行 3 帧通过。
4. 任务绑定该算法版本运行，观察车辆加速到目标速度；
   把 timeoutMs 改小或让算法 sleep，验证降级安全停车与事件记录。
5. 同时提交两个任务，验证第二个排队等待、第一个结束自动获得执行槽。
