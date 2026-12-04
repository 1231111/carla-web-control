# R02运行目标与执行边界

R02继续实现可离线验证的软件，不改变当前CARLA世界、不重试此前被策略拒绝的后台启动。本轮增加任务目标、不可变预检候选及未激活的执行内核；正式网关执行、场景实例化、外部算法、20Hz与原始数据归档仍需后续接入和实测。

## 任务与Run目标

`Task.executionConfig.executionTarget`和Run创建/开始请求中的`executionTarget`为`demo`或`carla-gateway`。Vue新建任务默认CARLA，可显式选择Demo。旧记录/请求缺值保留兼容语义，目标为null、`targetOrigin=legacy`，页面显示“未声明（兼容旧管理引擎）”；这不等于真实CARLA目标。

CARLA目标在Demo自动连接、旧场景参数转换、引擎初始化、运行、步进、模拟测量和录制前分流。当前预检有未满足的执行能力，因此显式创建的管理Run只进入CREATED→VALIDATING→CREATED，不产生执行runId、不改变世界，不生成冒充真实运行的回放或测评。任务提交失败保留原Task状态与runIds。

Run既有场景绑定、`executionBinding`和目标不可通过开始请求修改。终态CARLA记录不得因省略目标变为Demo；切换演示需要显式创建Demo目标。非法重试/重启应先检查状态再行动，不能先改变历史后返回错误。创建与开始分别单在途零排队；第二请求409，防止覆盖绑定或重复调用执行器。

## 只读预检

`POST /api/v1/engine/preflight`接收以下JSON，复用平台envelope。它虽然使用POST传递配置，语义是只读，不创建Run或修改Task/世界。

```json
{
  "executionTarget": "carla-gateway",
  "scenarioId": "已有场景ID",
  "versionId": "已发布版本记录ID",
  "algorithmVersionId": "已有算法ID@v1",
  "expectedGateway": {
    "gatewayId": "R01返回的UUID",
    "source": {"worldId": "13359419336507122940", "egoId": 34, "cameraId": 42},
    "sensors": [{"kind": "camera", "sensorId": 42, "parentId": 34, "generation": 1}]
  }
}
```

ID及代际均只是格式示例，不能作为当前真实身份使用。省略`expectedGateway`时只生成当次观察候选；提供时必须完整核对网关实例、world/ego/camera与传感器ID/代际，不能只比车辆数字。frame、simulationTime和年龄正常前进不构成来源变化。

`GET /api/v1/test-tasks/{id}/preflight`从已有任务读取场景版本、算法引用及执行配置，复用同一预检；界面只有显式点击才读取。响应data包含：

```text
executionTarget: demo | carla-gateway | null
executionReady: false
checks: [{name, passed, detail}]
binding: {
  scene: {scenarioId, versionId, snapshot, snapshotHash, ...} | null,
  algorithm: {reference, snapshot, snapshotHash} | null,
  gateway: {gatewayId, source, sensors, clock, observedAt} | null
}
checkedAt: 实际检查UTC epoch秒
```

检查分别覆盖目标、场景绑定、完整算法版本、声明契约、算法运行接入、网关可达与连接、来源身份、真实时钟新鲜度、网关生命周期及平台执行链路。HTTP成功表示得到检查报告；单项通过不等于可执行。`executionReady`当前恒false，真实接口未部署、网关忙/错误/能力不足均明确阻止，不回退Demo或旧接口。

预检共用R01的单一`EngineGatewayClient`，继承2秒总截止、单在途、体积限制和取消释放。任务页面另有4秒截止，换任务/刷新数据/卸载取消并拒绝晚返回，失败清空候选，不把旧报告当新检查。哈希、算法版本、world字符串和Actor身份严格校验，不能将其它任务的绑定展示为当前任务。

## 不可变算法版本与哈希

算法配置为`id/version/type/protocol/contract/params/environment`及已有可执行配置扩展；health和观测时间不作为版本配置。type、协议、契约、参数或环境变化均形成新完整版本快照。旧历史条目若缺参数/环境等完整内容，执行绑定明确失败，不拿当前配置冒充旧版本。

场景与算法快照深拷贝后用SHA256标识，规范JSON键排序、紧凑分隔、`ensure_ascii=True`、拒绝非有限值；场景哈希与既有Run口径一致。先前版本无内容不能靠版本号字符串补齐。重试保留原候选：原来缺失的场景/算法/网关不从现在的库或世界自动补绑定，来源变化只拒绝，需新建Run重新明确候选。

## 未激活的ExecutionKernel

`backend/application/runtime/execution_kernel.py`不注册HTTP执行路由、不接bootstrap、不取得CARLA代理。默认`UnsupportedRuntimeProvider`拒绝租约；所以其存在不改变R01的能力false，也不证明所有旧HTTP/WS/AI/legacy写入口已经受同一控制门禁保护。

内核只引用平台已有Run ID，持有一个租约、单调递增fence、有界幂等回执和provider确认的执行阶段，不另建Task/Run业务表。绑定使用平台Run record/execution ID、场景版本/hash、算法版本/hash和网关/源/传感器身份。后续adapter须从上述预检候选显式映射；内核不自行发现或认领世界。

租约阶段起于LEASED；initialize获得provider确认后为READY，再允许start→RUNNING、pause→PAUSED、resume→RUNNING、step保持PAUSED、stop→STOPPED。调用者提供expectedState仅用于拒绝过时请求，不能单方面宣称执行成功。命令携带commandId、leaseId、fence、绑定、action、expectedState、deadlineAt与payload。

同命令同内容返回原回执，不重复写；同ID不同内容409。回执不在活动租约内淘汰以放行旧命令；容量满拒绝新命令，并预留stop槽。单在途零排队，provider必须在实际写世界前调用guard重查身份、能力、租约和期限。网关重启、换世界、Actor/传感器代际变更及租约过期永久失效旧凭据。

等待超时或取消不等于原生调用已停止。实际调用未结束前保留在途槽；结果未知时保留租约并要求后续显式对账恢复，不能假装停车或释放所有权。provider线程中的普通异常及SystemExit/KeyboardInterrupt均保守归为UNKNOWN；不能留下pending/READY供新指令重复执行。真实完成晚于deadline可记录实际确认及晚完成标记，不冒充按时响应。

仿真计时只消费同源真实frame/simulationTime及原年龄。重复帧不累加0.05秒，回退、缺失和过期分别标识，不用轮询频率造仿真时长。

## 真实接通前的门禁

需先恢复8000/8001并完成R01现场契约核对，再统一所有真实世界写入口的控制门禁、实现实际RuntimeProvider、场景编译/实例化和平台Run确认。外部算法或控制器的程序/服务地址、输入输出、协议与硬件目标尚待提供；不能用隔离provider或Demo结果作实物HIL验证。手动恢复步骤仍见`manual-recovery.md`。
