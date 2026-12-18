# P0-1 后端预登记，含 P0-3 停车屏障和 P0-4 执行回执
登记时间 2026-12-17T17:32:51.7814861+08:00，父任务基线与检索范围见 scope.md。以下仅为网关服务和内核子项。管理服务与 HTTP 路由由主任务登记。
|文件|所属项与改动原因|预计上界（增删合计）|
|---|---|---:|
|backend/application/runtime/execution_service.py|P0-1 代次回收、重放水位和占用告警、预留位。P0-3 同锁核验未准入续租，防止旧请求迟到反写|300|
|backend/application/runtime/execution_kernel.py|P0-1 收据统计与停止后禁止续租。P0-3 停止占槽与续租竞态。P0-4 原有补偿回执保留准备检查细节|100|
|backend/bootstrap.py|P0-1 部署容量对照原命令与物理回执上限，显式说明边界|15|
|backend/test_execution_service.py|P0-1/3 先复现容量耗尽、跨轮重放、并发、保留位、报警和重启隔离，再验证五轮受控负载。P0-4 补偿附带诊断回执|350|
|backend/test_execution_kernel.py|P0-1/3 如有需要增加核心层停止、超时与续租竞态直接断言|80|
禁止范围外修改。现有断言不删不弱化，不增接口和持久化依赖。五环证据与首次红测输出将随本文件追加。

## 修复前证据链 2026-12-17T17:35:29.1119532+08:00
1. 现场。主轮 run1-metrics.json steps=152，baseline-partial.json frames=94、terminal=RUNNING、status=unknown，错误原文 gateway_outcome_unknown: execution request was sent but no trustworthy receipt was confirmed; use read-only reconciliation。attempt-02/baseline-retry1-reconciled-response.json 409 gateway_unsupported_contract。历史场次没有网关 503 原始包，不将复现当成现场原文。
2. 复现。根目录 .venv312\Scripts\python.exe -m unittest -v backend.test_execution_service.LeaseLedgerRegressionTests，保留 ledger-red.log。基线 6 项，1 通过、3 失败、2 错误。真实 ASGI 续租路由+原服务+原内核，执行器为无 CARLA 测试替身。首轮获取/保活/启动/152 步/释放 156 条，失败准备获取和释放 2 条，下一轮获取/保活/启动/94 步 97 条。失败原文 AssertionError: 503 != 200 : (2, 94, 255, {'status': 'rejected', 'code': 'request_capacity'})。同租约长期续租也会耗尽。原代次请求无限保留，未知续租不能明确确认，已执行续租的校验在旧服务中未生效，补偿后结果丢失 preparation（KeyError）。
3. 定位。原 main.py 2441/2461 非算法循环逐步 advance，gateway_execution.py 324–358/521 每步申请独立 renew。execution_service.py 72–103 所有取得、续租、释放共用进程级字典，成功释放没有回收。引擎管理客户端 engine_gateway.py 407–432 仅识别 /command 的容量拒绝，lease/renew 的 503 当普通 HTTP 错误，542–546 对已发写请求包装为结果未知，404 混作协议不可用。服务 command 一般路径在退出锁后才提交给内核，续租和停止之间无法原子排除迟到写入。执行内核对补偿异常附带的检查明细缺少保留分支。
4. 根因与边界。离线确认旧机制在第 256 笔普通请求准入前确定拒绝，独立重现真机故障触发点。租约释放后服务级两个字典都没有按 fence 回收，持续执行的内存占用单调累积到上限，不能只增加默认值。HTTP 结果误判属于管理端。缺少同锁只停屏障、停止后续租禁用和准备明细与恢复回执合并是可直接复现的额外问题，不能据此推断发动机未起步原因。
5. 同模式。限定目录 rg 检索 _ledger、_commands、_receipts、*_capacity、requestCount/commandCount/receiptCount、lease-request 与 idempotency。execution_service.py 的两个进程账本同修。execution_kernel.py 按新代次清空，不滚动淘汰本轮命令。opendrive_loads.py 存独立地图加载操作，carla_wal.py 为归档去重，各自不同事务，未改。引擎会话 engine_session.py 使用随机进程 gatewayId，重启时旧身份不可重新取得租约。内存服务不宣称跨网关重启恢复原有物理设置。

### 同范围追加预登记 2026-12-17T17:42:33.9725283+08:00
P0-1/3 复核同机制隐患，仍限原 4 个实际文件和上界。execution_service.py 和 bootstrap.py 借现有运行时数据目录，在显式获取前后固化本轮所有权标记。重启发现未解除的旧标记以 MutationGate 禁止新控制，不重复写入、无驾驶权限；仅记录待人工核对。追加 test_execution_service.py 的重启中断、变更身份、未来 ID 水位、停止重放、预留位异常测试。execution_kernel.py 复用现有时钟界限。

证据增补 2026-12-17T17:43:55.2820781+08:00。ledger-red-2.log 的 10 项中，注入满账本释放拒绝触发 MutationDenied，第二不同 ID 停止被拒，未来 UUID 通过验证，网关重启没有所有权文件。旧实现只有进程内 gate/kernel，服务重建将丢失所有权，engine_session.py 以随机 gatewayId 虽能挡旧请求，无法防新身份重新占有。bootstrap.py 的 startup_auto_start_carla、手动控制与版本切换必须服从同一控制门，自动重连也须在持有标记时禁止。跨进程测试采用两个独立服务实例与新 gate，原生提供者替身，仅验证状态隔离。安全标记不保存可复活驾驶的对象或密钥。与实际设备故障等价性未验证。
边界复核 2026-12-17T17:46:28.1178454+08:00。ledger-red-3.log 已复现 3 项。空 binding 在 gate.claim 授权前抛 ValueError，被包装为未知状态阻断下次获取；kernel.release 只有 lease/fence 校验，无世界验证；重启锁此前只识别字段名不查格式。需要在既有边界校验协议、源身份与 marker。不绕过任何活动状态。
红测 ledger-red-4.log 2026-12-17T17:49:13.5730194+08:00 复现新窗口边界。原先让非持有者错误 ID 在满额时也能推动旧回执退窗，应限制为同代次持有者的有效续租和退出。已受理续租与预留停止槽相遇时，不得将已知回执错误混同为准入容量。
终态复核 2026-12-17T17:51:32.2887418+08:00。ledger-red-5.log 发现不同 ID 的重复停止直接返回终态但查询其回执为空，旧代命令仅有 binding_mismatch。应将终态别名登记在现有受限回执表，用原始 commandId 追溯，过往 fence 统一拒为 receipt_expired。拒绝超过账本的全新别名，保留原终态和原请求重放，不分配无限空间。

## 最终网关子项核对 2026-12-17T17:52:42.7048483+08:00
|文件|实际变更行（加/减）|上界|结果|
|---|---:|---:|---|
|backend/application/runtime/execution_service.py|235/38|300|代次回收、安全停止、世界标记|
|backend/application/runtime/execution_kernel.py|37/5|100|停止约束、所有权、准备诊断、计数|
|backend/bootstrap.py|9/1|15|共享容量预算、路径注入、禁自动接管|
|backend/test_execution_service.py|330/1|350|新增 16 项，未删改旧断言|
|backend/test_execution_kernel.py|0/0|80|由服务测试调用真实内核，未单独修改|
网关子项无超目录改动或超范围申请。原始证据目录只读。backend/data/platform_state.json 哈希保持 105D3FDAD969556A3D085BAD0A395882AD5E0571F7A86EF01627CB0D3719D673。无额外无关改动。

### 机制、边界和回归
- 选择按代次归并。旧持有者正式释放后保留本轮回执至下一显式申请。世界控制唯一且在途时不可释放，释放后旧 leaseId/fence 不可能再次授权。账本中已决续租按 UUIDv7 高水位有界回收，应急退出预留位拒绝后允许下一次明确退出，旧 ID 重放命中原回执，退窗拒绝 receipt_expired。仅服务锁内执行，普通写入字典和双端队列均摊 O(1)，换代 O(旧代次有界回执数)。管理端生成同进程递增 v7，网关禁止超过原有命令时钟窗的未来 ID。旧随机 UUID 无法依时间退窗，保留有界获取 ID 集，预算用尽拒绝旧格式获取并要求使用有序 ID，不丢弃旧 ID 后冒险重放。命令与内核回执不滚动淘汰本轮 ID。管理端在有余量时复用核验后的现有租约，完整保留每步身份检查。
- 容量计算。一个独占世界同时仅 1 个活动代次。最长 240 步，加获取、保活、启动与释放为 244 次请求；命令初始化、启动、推进、停止为 243 条。上取 256，原内核 512 可覆盖两个批次，命令与请求共用 2048 上限覆盖四倍身份、失败和对账余量，保持各自独立字典。即使将两个服务账本均压至 256 仍通过压力组，证明不依赖扩容。状态接口含 request/command/receipt 的 Count、Capacity、Evictions，以及 legacyAcquireCount、renewalHighWater，80% 记录警告。
- 幂等、竞争与故障。相同 ID 必须匹配原指纹；新 ID 重复 stop/release 识别同一持有者及成功终态，返回原状态，不再次写入，并按可用容量保留别名回执。已受理的续租不能以未受理处理。未知续租原持有者可携带 reconcileRenewId 请求 stop，锁内检查绑定、回执及退窗水位，内核同步占槽后二次校验。未决或已停止时禁止续租，GET 不产生写入，重复查询不重开驾驶。能力与来源仍由内核及提供者核实。车辆安全制动与参数恢复由原提供者负责，准备诊断可与回滚回执并存。不同 ID 终态别名也受账本上限约束，超限查原停止和释放回执。
- 所有权在成功取得后、返回前持久化到已有运行数据目录的 execution-owner.json。仅在取得与释放边界使用文件，单步不增加磁盘操作。重启检测到原标记或损坏记录会占用共同 MutationGate，禁自动连接和控制，新服务不能由历史文件重获驾驶权限。对账读 status.unreconciledOwner 并核对同一数据目录、旧进程确已停止、Gateway ID、原世界、Actor、租约、fence、原始参数、时钟和平台在途记录。无法证明安全时保持锁定并交人工处置，禁止自动删除或将重启当作成功恢复。只有在确认旧世界已无受控对象或原始参数、时钟和控制权已按记录安全恢复，并由运维归档核准后才可解除隔离。此为故障隔离边界，不具备自动恢复跨进程原生对象与内存物理设置的证据。
- ledger-check.log 最终 115 通过，0 失败，0 跳过。命令为 .venv312\Scripts\python.exe -m unittest -v backend.test_execution_service backend.test_execution_kernel backend.test_engine_session backend.test_gateway_bootstrap backend.test_pid_baseline_chain backend.test_mutation_gate backend.test_runtime_host。初始 152 步、失败准备、连续 5 轮 240 步每步强制续租，全部在同网关中运行；最后五轮请求、命令、内核回执每轮均为 244/243/243，已释放且无在途。并发 12 份同 ID 续租、在途 stop 与 renew 竞态、恢复中新获取、未送达与已受理续租、旧代次重放、未来伪造、伪造来源、满额及释放拒绝重试、恢复中途重启实例与标记损坏均有断言。重启以独立服务加新 gate 模拟，未执行真实杀进程。git diff --check 无错误。
- ledger-bench-final.json 为最终实现与基线交错各 8 轮 × 240 步。每步均双边强制同样的随机 UUID 续租，故不计管理端降低请求量的收益。每侧 1920 组，续租+推进均值 529.68→520.62 μs，P50 494.05→488.85 μs，P95 783.2→773.1 μs。仅续租 P50 106.0→116.2 μs，增加检查约 10.2 μs。无网络、无 CARLA，未计获取释放文件 I/O，不能用作真实闭环时延验收。先前样本 ledger-bench.json 也保留。

### 门禁自检
后端服务账本根因、复现、机制、同模式范围、退窗、幂等、并发、故障注入、采样性能、文档注释和子集回归有证据。未通过扩容单独解决问题，未修改业务阈值，未引入延时重试、无界请求、针对现场 ID 特判或吞异常。调用栈语义、中文提示、业务终态、全量回归和真机证据归主报告。历史运行中是否确收 HTTP 503 仍无直接原文。重启自动恢复原生物理状态及所有权未验证，安全隔离不能计作原生恢复成功。整体生产级门禁仍未通过，productionAccepted=false。
## 管理端对账补充 2026-12-17T18:49:48.1930061+08:00
主代理按 main.md 登记补充内核同锁最近已确认业务步骤引用，execution_kernel.py 最终 +44/-5。p03-clock-red.log 中管理端重启后残留 101 帧，最后一次真实业务回执为 104 帧。p03-clock-green.log 使用同代网关最后已提交业务命令 ID 查回 104 帧时钟供安全恢复，不补历史帧、不授予驾驶权。最终同口径离线基准 ledger-bench-clock.json 每侧 1920 组，续租+推进均值 516.75→515.56 μs，P50 489.85→492.50 μs，P95 730.8→739.2 μs。续租单独 P50 108.0→117.7 μs，推进单独 P50 368.25→363.2 μs。
