# 归档持久执行准入切片

本切片在既有 archive-service 内增加持久执行准入、世界保留、只读恢复状态和显式释放。修改仅 `cold_archive/exam_archive.py`、`exam_api.py` 和新增测试；未修改历史 frozen/frame/seal，未操作生产服务、世界或账户。`productionAccepted=false`。[命令范围、源码摘要与结果](archive-durable-admission.json)。

新运行以完整冻结计划原子申请 claim，独立校验原 frozen 规范 JSON 的 4MiB 上限和 SHA；请求封套预算增加4096字节。先完成本地纯预检，只有 `accepted=true` 才获得一次执行许可。单一不可覆盖 `.execution/claims/<Run ID>.json` 是 Run 身份及世界保留的权威记录，`.execution/releases/<Run ID>.json` 是明确释放原件。Windows 使用 msvcrt 文件锁，POSIX 使用 flock，把同 Run / 同世界的检查与不可变发布串行化；内存或 archive 进程重建不会清掉保留。

已有 claim 的任何重试（包括相同 executionId）均拒绝再许可并返回当前持久状态。原已封存 Run 不再许可；旧未封存冻结即使0帧也视为结果未知。旧已提交帧或冻结原生来源能确定世界时阻挡该世界；世界未知时保守阻挡全部新世界，不关闭传感器、不猜旧进程死亡、不自动创建迁移释放记录。新冻结与 claim 发布之间失败也保留未知，不能重试凑成第二许可。

GET execution / execution-worlds 均纯读，不创建 claim 或目录。状态从已提交帧原件及封存摘要读取实际进度，不信任内存计数；未封存一律 recovery-required，不声称仍在运行或已经停止。已封存返回原 result、seal SHA 与实际终态，未确认 release 时仍 requiresReconciliation=true。原已封存无 claim 的历史档案照旧读取。已提交帧身份、世界、连续性或封存摘要损坏时拒绝放行。

finish 必须同时满足请求确认、精确 executionId、原 seal 可核验、seal.result.cleanup.confirmed=true 且 errors=[]，以及同世界恢复原件：6项 settings 字段完整、每项 matched 严格true、requested/observed类型和值一致（浮点容差1e-7）、同步模式恢复false、remainingParticipantIds=[]。仅此时发布绑定 claim SHA / frozen SHA / seal SHA 的不可覆盖 release。确认丢失可只读核对，不能用超时、心跳或自动重发获取新许可；不同执行身份或改变释放请求不借旧 release 成功。

鉴权沿用 mTLS/版本能力。claim/finish 仅writer；reader只GET；sensor不能读取恢复结果或调用写接口。共享 transport 由主代理仅增加writer对这两种精确状态GET路径的许可，writer仍不能读取归档/manifest/page/blob。真实 loopback mTLS 测试验证完整 claim→写帧→seal→精确状态回读→finish→世界释放，并验证三种身份的正负权限。

验证结果：新43项与原90项归档回归合组 **133 passed**，随后追加真实私有TLS进程测试 **1 passed**，合计44项新增测试。真实 Windows spawn 两进程竞争（同world不同Run、同Run不同execution）均仅1许可；同时覆盖claim/释放ACK未知、冻结发布中断、伪造释放、原生恢复不匹配、历史未知状态及4MiB原边界。3个Python文件AST通过。实际 archive 状态对象到平台 `read_execution` 的4阶段临时目录对照全部通过。保留两条既有 OpenTelemetry / Starlette 弃用提示，未引入依赖。

只读本机旧档盘点：当前原生考试 archive 根未封存 frozen Run=0、读取错误=0，`.execution`目录尚不存在；本次查询后也未创建该目录。这不是现场升级或原生强杀恢复验收。后续部署前应再次盘点，遇到未知历史须明确对账，不能为上线清空或伪造释放。

当前仍未实现自动原生残留清理/跨进程接管。单写者网关仍是部署不变量；本轮仅保证考试claim之间的存储级跨进程互斥，不宣称多网关legacy与exam原生写入原子性。status会流式校验全部已提交帧，长档和长历史的读取耗时尚未实测。文件fsync与原子发布不扩大为任意磁盘控制器断电保证。生产运行、CARLA强杀/恢复与用户验收均未在本切片执行。
