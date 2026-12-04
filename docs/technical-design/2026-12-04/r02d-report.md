# 原生场景、PID基准闭环与工作站页内控制

日期：2026-12-04。根规格V1.2.3 §48–49。用户要求自行启动服务、形成可运行闭环，并明确CARLA控制应留在CARLA页面。

## 实际结果

- **服务恢复已执行。** 8001启动成功，监听PID21224；同一world `13359419336507122940`、ego34、camera42、LiDAR36/Radar37/GNSS38/IMU39保留，真实帧持续更新，YOLOX-S640实际加载。Vue5173持续监听。
- **原生准备现场只读通过。** 新代码直接读取同一CARLA，捕获5种原生传感器和1种观察型近距源，严格native快照校验及70项准备检查通过。世界settings未改，控制/tick写入0；证据`r02d-live-native-capture.json`、`r02d-live-native-preparation.json`，复现`verify_native_readonly.py`。这不是运行闭环执行证据。
- **完整功能链路的软件验证通过。** 原生捕获→原业务Scenario/Version→Run→网关→实际provider→实际PID基准类→真实形态的隔离World.step→停止制动/恢复settings→释放，使用实际controller/service/kernel/client/manager。官方PID模块另用已安装CARLA实际类型在隔离world运行验证；未伪造外部AI。
- **新增代码尚未正式加载。** 8000启动命令被工具自动审批拒绝；后续8001加载R02d闭环新代码的重载命令也被拒绝，均仅返回`blocked by policy`，无具体原因，命令未执行，未换工具/端口绕过。当前8001仍健康运行首次恢复时加载的R02c观察版本，runLifecycle=false；不能称正式接口已可跑闭环。被拒绝的重载整条命令未执行，因此没有再次停止健康服务。

## 修复的实际阻断

1. 旧SceneSnapshot1.0固定Town01/03/05、kinematic/bicycle及通用环境/噪声默认值，无法准确描述现Town10真实场景。保留旧语义，新增`carla-native-bind-existing/1.0`变体，复用同Scenario/Version/Run，不新增业务实体或服务。绑定精确地图、身份、原生质量、完整传感器属性及天气实测；`preserve-existing`明确保留现有位置，捕获姿态/速度只是观测。近距射线单列observe-only，不称声学超声。
2. 异步世界中缓存车辆帧与getter新帧不同不能填age=0。capture用只读`wait_for_tick`取得实际新帧事件，再计本地采集年龄；超预算/错源拒绝。controller保留单在途native read，超时/取消后原生读未结束不能堆新读取线程。
3. 真实CARLA WorldSettings不支持Python copy/pickle；现场只读验证发现并修复为由`carla.WorldSettings()`创建独立本地值，逐字段完整复制并核对后才修改同步配置。保留None步长和渲染/剔除/物理等所有可见字段，stop恢复原值。最后现场仅验证本地克隆，未调用apply_settings。
4. 当前没有9000/9001外部控制算法服务，检测S640也不输出驾驶命令。复用已安装CARLA官方VehiclePIDController，无新依赖，明确登记`control/none`且`params.runtime=carla-pid-baseline/v1`。每步真实自车/地图采样→PID→严格校验→guard/apply_control→tick→frame/simulationTime及algorithmStep证据。该基准使用地图/Actor真值，非被测感知/规划AI。
5. PID不自动猜路线。无航点、多分支、逆向车道、目标在车后、错源、无效控制/时钟均拒绝；前方真实车辆/行人与红黄灯触发制动。它是有限低速功能基准，不是完整安全驾驶算法。
6. 平台新增有界`baseline-loop`（1–60步且受绑定maxSteps限制），后台只按真实回执顺序advance，结束stop。没有前端20Hz计时写入；pause/stop等待当前原生操作结束，stop意图不可被pause覆盖。未知响应只GET对账不重POST，摘要按最后确认状态更新。
7. CARLA工作站`/sim-workstation`内提供可收起的控制面板，复用车辆手动/自动驾驶、运行生命周期和PID基准。默认关闭保留驾驶/点云空间，首次展开后保留组件状态；不跳管理平台、不iframe。旧`/closed-loop`仅保兼容外壳。页面展开/挂载不自动改变世界。

## 接口与文件

新增8001只读原生捕获（POST用于显式操作和有界body）：`/api/engine/execution/capture`，body `{sceneId,name,expectedGateway}`，返回同一次采集的`{snapshot,profileHash,observedAt,limitations}`，执行密钥鉴权，世界零写。平台新增`POST /api/v1/scenarios/capture-existing`保存既有Scenario及版本；`POST /api/v1/engine/run/{id}/baseline-loop {maxSteps}`。

后端新增`native_scene.py`、`pid_baseline.py`及对应测试和实际链路测试；修改provider/compiler/service/controller/session/bootstrap。平台新增`native_scene_models.py`、`test_native_scene_models.py`、`test_baseline_loop.py`，修改同一网关client/main/models；新版原生快照只允许carla-gateway目标，不进旧编辑器/Demo。Vue新增统一Run面板、共享CARLA控制主体及工作站内嵌控制、typed API和测试。无新框架/依赖/数据库。

部署密钥随机生成于`%LOCALAPPDATA%\AI-STAR\runtime\execution-key.txt`，不入仓库、浏览器或日志。恢复/部署的准确命令已更新`manual-recovery.md`。启动审批限制未解决前，页面应如实显示接口/能力未加载，不能改成假成功。

## 验证与限制

测试日志见同目录：`r02d-backend-tests.log`、`r02d-final-backend-focused.log`、`r02d-platform-tests.log`、`r02d-platform-focused.log`、`r02d-vue-tests.log`、`r02d-vue-build.log`。最终变更后的精确数量由日志记录。平台全部进程内/ASGI，存储临时隔离，未运行会起监听的旧TestHttp；现场只读验证独立记录，未创建假业务数据。

- 后端完整discover：376/376，40.792秒；包含native捕获、settings本地工厂复制、capture取消保槽、实际PID模块链和旧回归。
- 平台适用进程内/ASGI：155/155，3.749秒；最后快照措辞定向11项及丢stop回执摘要定向8项另通过，编译通过。
- Vue完整：761/761，65文件，114.69秒；最终`npm run test -- --maxWorkers=2`限制并行降低机器负载，未改断言或5秒超时门槛。先前与构建并行的整组仅旧工作站首次挂载超过5秒（760通过/1超时），原日志保留`r02d-vue-tests-parallel-load.log`。
- Vue类型检查/生产构建：通过，10.57秒；既有大chunk提示保留。两桌面尺寸布局仅隔离wrapper/CSS规则检查，本轮无浏览器截图验收。
- 当前Vite实际模块和同源引擎代理只读HTTP验证200，包含本页toggle/drawer、共享控制模块及原world/ego/camera；`r02d-workstation-module-check.json`。最后真实状态仍connected=true/S640，`r02d-final-live-state.json`。

首次展开才挂载侧栏内容，之后收起保持状态，共享store仍只有所在view订阅。初次管理接口失败不虚构控制权锁；已经确认的lease、活动阶段或已提交结果未知继续锁定，后端MutationGate始终最终核验。同步循环超过最初10秒核验窗口仍能按当前同源状态暂停/停止；慢只读轮询可被写动作中止，不阻塞停车。

官方PID实际安装路径/代码SHA及输出见`r02d-pid-official-probe.json`，该探针使用真实官方模块和CARLA控制类型，world/ego明确隔离且未建立native client。实际地图车道只读检查见`r02d-live-route-observation.json`，当前ego朝向92.96°/车道90.39°且前向唯一航点，没有为测试更换车辆或地图。

目前没有正式服务上的真实tick执行证据、外部AI控制算法、实物HIL、完整九类原始归档或20Hz测量证据。租约最长30秒、未知/安全预占后的受控恢复和长时容量管理继续受原门禁约束。有界功能基准的成功不等于这些项目已验收。
