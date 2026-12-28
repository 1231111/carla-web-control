# 云控正式四车合同软件验证

已在 `modules/cloud_control/services/cloud-control-service/` 内实现 API、业务、契约和测试。入口仍为既有独立 mTLS 进程；原签名 BSM 与隔离注入权限保持。新考试合同见该服务 `contracts/exam.md`，仿真公共客户端 `ExamCloudClient` 通过 `AW_HIL_EXAM_CLOUD` 连接。

新接口 `/internal/v1/exam/cloud/{runs,frame,commands,acks}` 提供不可变 Run 绑定、内部既有协同策略、外部被测云控输出校验、约束应用与下一原生帧回读双 ACK。四车精确身份、版本、配置摘要引用、选入 BSM、冻结速度/车道/优先顺序/冲突区随 Run 固定；输出只含车辆目标约束，不含油门刹车。缺 ACK、顺序/时钟/序号异常或显式拒绝触发下一帧四车安全停车。每次变更经本模块专属 `AW_CLOUD_DATA_DIR/exam/cloud-v1.jsonl` 审计追加与 fsync，重启校验链并恢复待决状态；写入不确定后不再发令。

ACK 明确区分 `vehicle-constraint-router` 软件约束应用与 `carla-control-readback` 运行时报告的原生下一帧控制回读。服务本身不具有 CARLA 写权限，不能独立证明原生状态，返回 `evidenceLevel=service-validated-runtime-reported-acks`、`productionAccepted=false`。

纯评价器已适配四车 `testedVehicleIds` 与顶层单个 `cloudExchange`。车端只归档各自 control exchange；云控每帧只计一次，保留真实服务 auditHash、两阶段 ACK 原件/回执，并对照每车自己的控制输出与原生 F+1 回读。仅有软件 ACK、跨帧/hash/source错误或一车控制未应用不能得到完整 ACK 比率。缺原生冲突区/顺序观察者时，云控整体仍为证据不足。

新增 `test_exam_cloud_control.py` 覆盖内部交点让行与真实策略复用、冻结限速、双 ACK 状态机、坏 Run/frame/车辆/hash/source、负 ACK、超时停车、序号异常、同帧幂等/冲突、外部输出版本/非法车道/范围/NaN/踏板拒绝、冻结约束/真值禁入、审计恢复/损坏、单写者、存储失败、pending ACK 重启到期，以及生产直连 TLS/Bearer/版本/代理头/重复 JSON 字段。使用临时目录和软件协议夹具，没有把测试中的原生标签当 CARLA 或硬件证据。

最新联合定向回归：**95 passed、55 subtests passed**，10.17 秒，见 `platform-evaluator-and-cloud-final.txt`。范围为云控新旧测试、六类评价器及 stage1 归档/脚本回归；两条警告为依赖弃用提示。六类评价器 17 项、云控新旧 21 项，其余为 stage1 证据/归档测试。没有构建新前端应用或新增依赖。独立服务发布文件/共享契约锁由总集成代理更新后再执行干净发布包验证。

正式 CARLA 四车 Run、云控真实原生回读和冲突区观测、硬件 HIL、干净目录部署尚需总集成实测，不能以本报告替代。

后续异常复核补显式 `POST /runs/{runId}/abort`：发生原生/算法失败而 ACK 尚未齐全时，正常 close 仍拒绝；运行时可带失败原因请求 aborted，审计保留未决阶段及缺失 ACK、`nativeStopClaimed=false`、`safetyStopRequired=true`。它只释放云端命令分配，不声称停车或清理CARLA；唯一原生写者仍负责安全停止/清理。客户端 `ExamCloudClient.abort(runId,reason)` 已追加。新增未决 native ACK abort/重复/阻断新帧测试，云控新旧最终 **22 passed、16 subtests passed**，见 `cloud-abort-final.txt`，未重跑无关应用。

追加真实独立 mTLS 进程验证：正式 cloud listener、runtime `ExamCloudClient`、绑定、四车命令、query回执、两阶段 ACK、正常close、pending close409和显式abort往返通过。新增受鉴权 `/internal/v1/capabilities` 便于现有公共Endpoint核验服务角色/实例/ready/版本。云控关联最终 **23 passed、16 subtests passed**，见 `cloud-tls-final.txt`；该测试没有 CARLA 世界和车辆控制，仍不是四车原生成功证据。
