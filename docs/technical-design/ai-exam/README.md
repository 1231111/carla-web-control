# 六类 AI 考试实施与部署入口

本轮依据 [用户完整任务书与详细设计](平台基础能力详细设计-重构实施版-2026-12-25.md) 和根总规格 V1.2.84 §78.37。模块源码、数据、测试和部署入口继续位于 `modules/<功能>/services/<服务>/`；独立进程登记 [modules/processes.json](../../../modules/processes.json)。没有第二个 CARLA 世界写者，也没有把工程移回根 services。

## 工程与启动

| 模块工程 | 本轮职责 | 入口/配置 |
| --- | --- | --- |
| platform/platform-api | Redis会话、场景/任务冻结、对象版本选择、评价与归档读回、页面API | 工程 `run.sh` / `run.ps1`，`config/service.env.example` |
| simulation/simulation-service | 唯一CARLA原生写者、20Hz时钟、传感器/真值、逐帧对象路由、写入ACK/回读/清理 | 工程 `main.py`，`config/service.env.example` |
| algorithm_center/algorithm-service | 六类注册/体检、进程/远端/容器/台架适配、执行槽、影子比较 | 工程 `main.py`，`config/service.env.example` |
| cloud_control/cloud-control-service | 四车BSM→冻结约束命令、两阶段ACK、独立审计 | 工程 `main.py`，`contracts/exam.md` |
| data_storage/archive-service | 同Run二进制/真值/输出/原生回执、不可变切换事件、sealed读回 | 工程 `main.py`，`config/service.env.example` |
| hil_gateway/hil-gateway | 映射/体检/信号/联锁合同，无硬件明确blocked | 工程 `main.py`，本工程配置与README |
| apps/sim-workstation | 普通用户考试入口与历史证据展示 | Vue应用原构建/路由入口 |

每个服务在自己的环境安装已有 `requirements.txt`，使用该服务配置示例和自身数据目录。正式独立网络入口使用 mTLS、固定服务身份、独立高熵 Bearer，禁止浏览器持有服务凭据；不在文档给定固定口令。平台用户仍登录取得 Redis token，既有角色/所有权限制保持，admin无固定默认密码。启动前确认端口/数据目录没有第二写进程，CARLA控制运行只由simulation持有唯一世界租约。

先配置证书/凭据和独立数据目录，启动 archive、algorithm、cloud（四车需要）、HIL（需要时）；再启动simulation与平台，最后启动前端。CARLA真实版本/地图/客户端需匹配。云控和档案路径不能共用另一个环境已有数据。`deploy/check.py` 只检查本工程边界/公共契约摘要；`deploy/package.py --output <仓库外zip>` 构建独立包。干净目录解压后使用包内main和公共契约，不借本仓源码/测试；实际完整干净部署验收以总报告为准。

## 必需连接配置

公共Endpoint每个前缀都需 `_URL`、`_CA_FILE`、`_CERT_FILE`、`_KEY_FILE`、`_TOKEN_FILE`，值经受保护环境/文件注入。独立服务监听器用 `AW_HIL_BIND_HOST/PORT` 与 `AW_HIL_TLS_CA_FILE/CERT_FILE/KEY_FILE`。内部请求携带 `X-AW-Cluster-Version: aw-hil.cluster/1`。

| 所在进程 | 前缀/变量 | 权限与归属 |
| --- | --- | --- |
| 平台 | `AW_HIL_EXAM_ALGORITHM` | 对象管理、注册体检查询；不持有影子专用权限 |
| 平台 | `AW_HIL_EXAM_ARCHIVE_READ` | 读取sealed冻结/真值/输出；不可写原始证据 |
| 仿真 | `AW_HIL_EXAM_ALGORITHM` | 租槽与真实帧执行 |
| 仿真 | `AW_HIL_EXAM_ARCHIVE` | 写冻结、传感器blob、帧、incident/event、seal |
| 仿真 | `AW_HIL_EXAM_CLOUD` | 四车绑定、云控命令、双ACK和结束/失败释放 |
| 算法/仿真 | `AW_HIL_EXAM_SHADOW_TOKEN_FILE` | 独立runtime-only影子凭据，值/文件必须区别通用算法管理token，不能发前端 |
| 算法 | `AW_HIL_EXAM_ALGORITHM_DIR/SLOTS/CPU_CORES/MEMORY_MB/GPUS` | 持久对象注册与槽资源限额 |
| 档案 | `AW_HIL_ARCHIVE_DIR`、写token/read token | 独占本机归档目录、写证据/读完整证据分别授权 |
| 档案 | `AW_HIL_ARCHIVE_SENSOR_TOKEN_FILE` | 候选算法专用sensor-only读权限：只可读取精确blob URI，不可读取archive/replay/GT；与writer/read token不同 |
| 云控 | `AW_CLOUD_MODE=production`、`AW_CLOUD_DATA_DIR`、admin/四车keys | 正式模式拒绝测试注入凭据；新审计位于data/exam，旧签名接口仍独立保留 |

候选程序不应获得完整档案/真值reader凭据或平台写端凭据。感知/端到端只收冻结选中的传感器引用与观测状态，blob需要sensor-only reader获取原字节；`groundTruth` 包及目标真值只供评价与证据归档，不能作为候选输入。按合同勾选的 `ego_state` 和规划用 `traffic_light_observation` 是显式原生状态接口，后者不代表相机识别能力；它们不携带目标真值包。内部TLS服务证书和进程资源隔离不等于恶意第三方程序的完整操作系统沙箱；候选应运行在部署方隔离环境，未具备容器/HIL环境时状态必须blocked。

## 正式业务流程与API

浏览器只调用平台 `/api/v1/exam`，请求头带登录Redis token。流程为：

1. `GET /native-source` 独立读取CARLA版本、精确地图/OpenDRIVE摘要、原生蓝图和物理元数据；`POST /official-scenes` 仅提交SceneDocument与可选四车ID，平台冻结真实来源，不能由页面伪造native元数据。`GET /official-scenes` 与版本读取用于重开核验。自制资产旧v1/v2审核/内容包门禁仍保留，不用官方资产合同伪造上传模型已进引擎。
2. `GET /input-catalog`；管理员 `POST /algorithms` 注册类型/合同/实现/接入/输入选择/频率/超时/资源，`POST /algorithms/{id}/check` 实际体检，只有当前版本ready可绑定。进程、gRPC、容器、HIL适配未具备环境时明确blocked，不把固定体检帧当CARLA真实Run。
3. `GET /metric-catalog` 获得各指标ID/方向/单位；`POST /tasks` 选已发布场景精确版本、对象精确版本、sensorConfig、route/目标速度、明确量化evaluation与模式，冻结摘要。`testedAlgorithmIds` 可指定受测对象子集，support objects仍真实执行/全部归档/严格同帧，不用GT填上游输入、不把support运行算该类型独立验收。
4. `POST /tasks/{taskId}/start` 复核不可变版本及世界租约，simulation生成/注册回读官方原生参与者，按20Hz收集传感器与真值，候选按同Run/车辆/帧/时限返回；控制只由simulation校验写回，并读回F+1原生控制。任何超时/非法输出/跨帧拒绝、安全停车/清理、incident归档，不能沿用旧输出。
5. `GET /runs/{runId}`、`POST /runs/{runId}/stop` 查看/停止；`GET /runs/{runId}/archive|replay|evaluation` 从sealed同Run档案核对冻结、帧摘要、原始blob后判卷。completed只是执行结束，质量可以failed；缺覆盖为inconclusive，不能补零通过。
6. 运行中直控更换用 `POST /runs/{runId}/shadow` 冻结候选/稳定策略，`shadow-activate` 只武装已冻结影子，`shadow-cancel` 取消。运行时同帧比较连续稳定，再下一帧prepared/单次令牌切换；事件先持久化再释放旧租槽，实际effect帧/控制回读与两版本分段评价追溯，不修改旧frozen.json。候选故障不将影子输出冒充已执行控制。

六类公共合同分别为 `perception/1`、`localization/1`、`planning/1`、`control/1`、`end_to_end/1`、`cloud_control/1`。共同帧头为contractVersion/runId/vehicleId/frameId/simTimeSec/deadlineMs。世界ENU、车体前左上，米/秒/弧度；大数据使用带bytes/SHA/encoding的artifact引用。系统拒绝重复字段、NaN/Inf、超范围、时限/帧号/版本不符、真值输入。

四车模式使用独立 `aw-hil.official-four-vut-plan/1`，保留SceneDocument唯一ego约束，另冻结testedVehicleIds四个精确车辆。云控每原生帧只执行一次aggregate exchange，各车车端controller独立租槽/回读；云控不直接下发踏板。双ACK及failed-abort合同见 [云控模块合同](../../../modules/cloud_control/services/cloud-control-service/contracts/exam.md)。

HIL CAN设备必须先登记原signal-map，再在transport.encoding提供精确 `aw-hil.hil-can-map/1`；可选python-can只在CAN接入时加载，不是新增必装依赖。位布局、完整身份/Run/时钟与监控/急停分片格式见 [CAN合同](../../../modules/hil_gateway/services/hil-gateway/contracts/can.md)。没有厂商批准布局、库、真实接口或硬件回读时blocked，virtual只可软件测试，不能用默认DBC或固定ready掩盖缺硬件。

HIL正式帧另外在既有exchange receipts保存 `aw-hil.hil-frame-evidence/1`：冻结设备/配置/映射摘要、原始输入输出信号、六字段设备帧头、状态/监控和实际急停回执。结构完整但帧头错误只可received-invalid拒绝证据；超时未收到原始状态则unavailable/null，缺急停ACK的hardwareStopConfirmed=false。评价第一次结果保留，重判另写内容摘要版本，并在API返回evaluationReference。详细范围、mTLS软件桩限制和测试见 [补充报告](../../verification/ai-exam-20261225/stage1/hil-evidence-and-evaluation-revisions.md)。

## 评价与验收状态

evaluation使用 `aw-hil.exam-criteria/1`，每受测类型明确阈值；感知必须冻结距离门限与世界ROI/类别，不能将全世界目标当传感器可见目标。没有目标分母、未来轨迹真值、定位恢复窗口、原生自车尺寸或完整事件覆盖时对应指标unavailable。当前碰撞event callback没有逐帧原生排空水位，不因监听器健康就判零；云控空冲突区或仅软件ACK不能推导无冲突。真实台架缺失则HIL blocked。

软件修复/计算/归档/云控/切换定向验证及实际Run独立核验见 [stage1证据目录](../../verification/ai-exam-20261225/stage1/)、[进度](../../progress.md)。目前六类及全栈/端到端已有实际执行证据逐项增加，质量结果有failed、inconclusive和限定阈值passed；不能把“已实现”或参考算法执行完成写成生产全通过。`productionAccepted=false`，普通用户单类流程、六服务干净目录和同场景换版本复测已有实际证据；完整工况、目标部署与物理HIL仍按[实施报告](../../verification/ai-exam-20261225/implementation-report.md)保留未闭环项。


同场景复测仍通过选择原场景精确版本、重新选择已体检对象版本、冻结新任务执行。`GET /runs/{baselineRunId}/comparison/{candidateRunId}` 先校验两条记录所有者，再从sealed档案比较完整冻结条件，未知字段也参与；场景、路线、传感器、输入频率、阈值或帧数不一致时返回notComparable，不补齐不可用指标。页面“对比RunID”读取完整结果。评价重新判卷按内容摘要另存不可变revision，旧Run证据与旧评价保留。

云控冲突测量读取同Run四车原生自车真值和冻结ENU区域，按20Hz采样计算车中心共同占用episode与实际进入次序，不信任`cloudCoverage`自填计数。这不是碰撞或扫掠体积证明；区域为空、初始已在区内、同帧进入、重复进入或每区不足两车时顺序不可用。真实四车140帧记录见[独立复核](../../verification/ai-exam-20261225/stage1/actual-cloud-four-02-truth-review.json)。

原生交通灯持续控制必须冻结同组真实timing目录，运行显式写入并逐F+1回读保持时长，结束恢复原timing与选中灯态；SDK没有elapsed phase写回能力，`elapsedPhaseRestored=false`保留。操作与证据边界见[说明](../../verification/ai-exam-20261225/native-signal-timing-custody-guide.md)。
