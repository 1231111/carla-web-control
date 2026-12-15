# B1140 自建云控与四车同场复验

2026-12-15 · 总规格 §76.3 · 基线 `master/a1dd96d`。用户要求将阶段 D 的云控和四车环境提前。隔离部署已具备正常任务、四车原生闭环及异常处置能力，登记为 `partial`。未部署的单车环境保持 `blocked`。本记录不改变任何生产指标，`productionAccepted=false`。

## 产品路径与服务边界

五入口及旧路径沿用[阶段 A 迁移表](../structure-a-2026-12-15/README.md)。仿真工作台选多车模式并打开云控配置，配置项目、四辆车、步数与可选的隔离 BSM 计划。测试任务保存并回读，预检后创建 Run。算法与云控页面显式启动或停止，测评报告按 Run ID 回放、分页、查看逐车偏差和导出摘要。场景与资产保持原职责，当前四车场景固定绑定空世界原生地图摘要，不支持任意业务场景导入。旧合成 BSM、旧注入入口没有恢复。未删除历史接口、单车记录或现有模块。

- [云控服务](../../../services/cloud-control-service/README.md)单进程独立部署。签名 BSM 和 ACK 按 VUT、Run、原生帧绑定。云控校验状态并下发目标速度、跟车距离、优先级、横向偏移和动作。生产模式拒绝隔离注入。测试计划仅通过隔离回环接口送达。服务记录 HMAC 审计链，重启从持久日志恢复。
- [专用网关](../../../backend/fleet_gateway.py)独占隔离 CARLA 1.0。正式运行时创建四车，读取物理快照，调用云控，批量下发后推进，逐车比较控制实测值，发送确认。清理及恢复时钟后才释放。偏差为实测水平速度减目标速度，RMSE 包含起步段。
- [管理服务](../../../services/platform-api/app/fleet_runs.py)复用 `/api/v1/test-tasks`、预检和 `/api/v1/engine/run`。新增 `/api/v1/cloud-control/readiness`、`/runs` 和同一前缀下按 Run ID 的详情、启动、停止、回放。平台禁止通过单车链路重发。证据存于专有运行目录，逐帧文件和冻结快照随封存凭据核验，平台重新计算报告。历史单车库无需迁移。详见[隔离部署、接口与恢复](../../cloud-fleet-deployment.md)。

## 实跑结果

Windows、CARLA 1.0 Shipping 和同版 CPython 3.12 客户端，Town10HD_Opt。复验程序只负责启动独立进程、通过产品接口编排、核验和导出，未替代服务调度或写入车辆。专用 RPC 24940，云控、网关、管理 API 分别为 24943、24944、24945。每次使用新目录及随机专用凭据。两辆 Model 3、两辆 Patrol 交错排列。传入坐标为 CARLA 世界坐标，单位 m。NullRHI 不提供画面和相机证据，固定仿真步长 0.05 s 不能证明墙钟实时性。

| 组别 | 运行结果 | 回读与限制 |
| --- | --- | --- |
| [正常及十种异常](matrix/summary.json) | 11 × 18 步，792/792 指令确认 | 正常组零告警。V2 第 6 步十种注入均有字段或交付变化、对应独立告警、四车当步全制动和末段连续至少三帧正常调度 |
| [操作员停止](matrix/operatorStop.json) | 240 步计划在第 10 步封存，40 条确认 | 原因为 `operator-stop`，重复停止拒绝，任务未计完整 |
| [云控进程退出](matrix/cloudExit.json) | 第 8 步后调度中断，已确认 32 条，Run 保留 FAILED | 制动、清场、恢复时钟，旧 Run 禁止重发，重启服务后新任务可运行。未证明同一 Run 自动续跑 |
| [扩展正常](extended/normal.json) | 240 步，960/960，943 次通行、17 次跟车 | 各车里程 38.50–51.83 m，速度 RMSE 2.209–3.282 m/s，零告警。包含起步段，不能据此判定策略精度 |
| [扩展冲突](extended/conflict.json) | 240 步，960/960，938 次通行、18 次跟车、4 次停车 | 通过 V2 报文复制 V1 坐标形成冲突，未移动或传送原生 Actor，未制造真实碰撞 |

13 个完整 Run 共 678 步、2,712 条控制回执。两次故意中断另计。15 份记录均在管理端和云服务重启、原网关离线后检查原 Run。每组清理均核实制动、销毁和两次无存活车辆回读。[矩阵](matrix/summary.json)及[扩展汇总](extended/summary.json)含文件摘要、原生地图身份和资源记录。

注入分别为 [X](matrix/position.json)、[Y](matrix/positionY.json)、[速度](matrix/speed.json)、[时间戳跳变](matrix/timestamp.json)、[重复](matrix/duplicate.json)、[过期](matrix/delay.json)、[丢包](matrix/drop.json)、[乱序](matrix/reorder.json)、[单次断连](matrix/disconnect.json)、[冲突](matrix/conflict.json)。过期通过时间戳偏移实现，丢包和单次断连在云控输入端均表现为一次未收到报文。单次异常不会证明实际链路中断持续时间或重连能力。独立检出排除 `isolated_*` 标记及无关车辆告警，检测与调度恢复分别判断。

## 发现与修复

1. [首次结果](failed-control/summary.json)仅记录 4 步和 16 条确认。第五步控制回读不一致，首次未导出失败详情。改用同步批量控制且不隐式推进，原控制比较容差 0.0001 不变。
2. [第二次结果](failed-removal/normal-failed.json)完成 72 条确认，清理未确认。[连续八帧诊断](failed-probe/normal-failed.json)显示按 ID 查询仍返回对象，快照和世界列表已空。改为先核对销毁成功，再连续核对两帧，不接受任何存活代理、快照残留或世界车辆。最多八帧，未知原生操作不重发。
3. 管理端全量回归首次报 Windows 文件替换拒绝。增加同进程短锁、未变状态免写、临时共享冲突仅重试同一已同步临时文件的原子替换。持久错误阻断下发。修复后 635 项全量及本目录 15 份离线复算通过。该项管理端修复在实跑之后完成，未再次停机。
4. [现场恢复](workstation-restored.json)使用用户授权的新会话。原 2000 端口工作站与四车进程不共用世界。恢复 Medium、960×540、30 FPS 离屏配置，确认 2000、8001、8000、5173 就绪，Model 3 全刹静止，五路传感器在线，未启用四车写入。旧世界未保留。

## 验证与复现

命令使用项目 Python 3.12、隔离数据目录、匹配 wheel，测试搜索路径包含 backend、services/platform-api 和 deploy/windows。详见[环境手册](../../cloud-fleet-deployment.md)。本目录不含密钥。`verify.py` 核对公开摘要并调用正式评价逻辑复算，不替代部署时基于原密钥的封存认证。复验脚本退出后只保留导出件，持续运行部署应独立备份原日志、网关和平台库。

| 命令或参数 | 结果 |
| --- | --- |
| `python -m unittest discover -s backend` | 830 通过 |
| `python -m unittest discover -s services/platform-api` | 635 通过，含四车专项 20 项 |
| `python -m unittest discover -s services/cloud-control-service` | 9 通过 |
| `python -m unittest discover -s deploy/windows` | 46 通过 |
| 工作台 `npm run test -- --minWorkers=1 --maxWorkers=1 --reporter=dot` | 86 文件、1,007 项通过 |
| `npm run build`，`node scripts/verify-navigation.cjs` | 类型检查和生产构建通过，主包与 GLTFLoader 仍有体积告警。Chrome 1920×1080、1366×768 通过，含扩展冲突实测导出记录的离线展示、告警、四车确认及翻页 |
| `backend/scripts/verify_cloud_fleet.py`，公共参数参见部署手册，分两次添加 `--interruptions`、`--cases normal conflict --steps 240` | 13 组及 2 组均按预期处置 |
| `python -B docs/verification/cloud-fleet-2026-12-15/verify.py` | 15 份证据复算通过 |

## 阶段与逐项判定

[阶段 A](../structure-a-2026-12-15/README.md)已完成结构回归。[阶段 B](../single-b-2026-12-15/README.md)已有部分实测。C 尚缺完整场景语义。D 本次新增云控、网关、四车任务、测评和部署验证。E 未验收。本轮修改范围含上述模块、工作台云控及相关入口、注册表、测试、构建产物、总规格和追踪文档。未改现场持久化格式或单车归档确认语义。

| 条款 | 当前产品路径和证据 | 未关闭项 |
| --- | --- | --- |
| B1134 | 场景与资产、冻结地图，实跑核对 OpenDRIVE 摘要 | 四类道路标准及异常路况的物理效果 |
| B1135 | 参与者编辑及既有原生交通，四车回读仅覆盖两种 VUT | 全类型、违规行为、种子复现与运动标定 |
| B1136 | 单车天气原生绑定，见[附着专项](../public-friction-2026-12-15/README.md) | 雪、沙尘、分段真实附着和六个 μ 点逐轮子步回读 |
| B1137 | 单车原生绑定及八种隔离算法输入异常，见阶段 B | 套件重建、相机与超声物理故障、实测标定 |
| B1138 | 双车型、单车质量事务和本次四车运动回读 | 轴距、轮胎、完整动力参数、质心侧偏及独立实测 |
| B1139 | 编辑器、模板草稿和标准文件检查 | 道路创建与标准格式执行往返 |
| B1140 | 本页四车任务、调度、注入、回读及复算 | 原生路口让行与通行顺序覆盖、完整路线调整、设备级断连、持续工况和策略精度。横向调整目前限车道内 |
| 场景库 | 场景与资产已有检索、版本及导入 | 各道路类别、复杂天气和违规场景的可执行组合 |
| 技术资料与生产 | 本次交付独立服务源码、部署和复验说明 | 第三方移交权、独立复建、目标硬件 60 FPS、网络及缓存 1 ms、7×24、一个月试运行、实物 ECU |
