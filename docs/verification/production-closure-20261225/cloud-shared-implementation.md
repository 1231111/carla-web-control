# 共享冲突区四车：实现与验证范围

依据：用户本轮四项闭环要求中的缺口四。源码继续归cloud_control、platform、simulation与现scene-editor权威合同；没有另建业务模块，没有CARLA世界写入、进程重载、提交或推送。`productionAccepted=false`。

## 本轮实现

新增显式调度版本 `aw-hil.shared-conflict-reservation/1`，旧cooperative/1与默认参考进程保持原语义。新版本只读取已勾选的cloud_bsm和冻结优先次序/共享polygon：四车从区外开始，唯当前预约车辆proceed，待入车yield且目标速度0；真实BSM观测进入再退出后才释放下一辆，不能靠时间、ACK或完成标签放行。完成车辆出区收到stop/target0及clearance-stop事件，避免无限驶离；区形须预留车体清场余量，实际停车距离仍需原生验证。初始在区、非获准入区及已完成车重入会全组stop。先按上一帧许可核对占用，再释放预约；前车退出同帧后车提前闯入也必须全停。相同精确版本的外部候选输出由服务校验而不被替换；预约、入出区、让行与停车事件入现有持久审计，并在query给出coordination证据。

实现版本保持registry要求的identifier（不含斜杠），政策使用独立可选cloud-only `policyVersion`。新政策必须明确填 `aw-hil.shared-conflict-reservation/1`，由配置摘要覆盖，沿公开对象→任务objects→cloudBinding→runtime→cloud-service→归档精确匹配；不再由实现名称/版本推断。旧无policyVersion注册兼容；旧内部cooperative/1绑定保留。登记UI增加现有表单内cloud-only政策下拉，切对象类型时清空，未绑定时明确提示不认定共享预约；新增无按钮。

任务新增版本化 `aw-hil.cloud-vehicle-routes/1`，四车各自2–2048点，不共享主车路线。每条从同一个共享polygon外开始/结束且穿区；不覆盖已发布非空车辆路线。权威validator随现publisher同步平台/仿真副本与manifest。运行时要求控制器明确勾选route_waypoints，并仅投递对应VUT路线；未提供该字段的旧任务保持原行为，不自动猜路。界面新增四车独立路线点输入，默认留空；导航输入不是剧本直接操纵车辆。

原生评价新增 `shared_passage_completion_rate`（阈值需任务明确冻结，未设置默认门槛），从同Run连续原生四车位置计算每车outside→entry→exit。保留原冲突/顺序指标语义，新增每车entry/exit帧和逐帧占用时序；四个approach zone不能拼成一个共享工况。测量仍是车辆中心XY采样，不是完整车体扫掠或碰撞证明。

## 测试与检查

| 修改 | 实际结果 |
|---|---|
| cloud服务/预约/旧合同/双ACK/错误处理、实际mTLS与实际NDJSON进程 | `tests/test_exam_cloud_control.py tests/test_exam_cloud_tls.py tests/test_shared_candidate.py`：最终25通过、6子断言；真实mTLS测试负ACK与100ms deadline后迟到ACK，保留全stop/abort；进程固定体检与新Run状态隔离、出区停车、前车退出同帧后车违规进入的全停回归；实际zipapp隔离导入与reject/timeout/crash三种故障包装通过 |
| registry显式政策、实现摘要及兼容门禁 | `tests/test_exam_registry.py`：25通过、2子断言，包含cloud-only政策、旧无政策注册、含斜杠实现ID拒绝、实际包体检、包字节变更阻断lease |
| 平台分车路线冻结、原任务边界与共享真值测量 | `test_exam_tasks.py`+`test_cloud_conflict_truth.py`：20通过、15子断言 |
| 评价器共享通过率及已有六类判卷 | `test_cloud_conflict_truth.py`+`test_exam_evaluation.py`：32通过、31子断言（与上一组交叉，不累计） |
| 最终任务政策冻结 | `test_exam_tasks.py`：12通过，政策与已体检配置不一致拒绝；此组与上述任务集合交叉不累加 |
| 四车运行时分车路线、双ACK、失联/缺ACK安全收束及政策一致性 | `tests/test_cloud_exam_runtime.py`：最终9通过；模拟世界明确是软件fixture，不是CARLA运行证据 |
| 同Run归档政策一致性及原四车防替换 | `tests/test_exam_cloud_archive.py`：24通过；删改policyVersion拒绝，旧无政策合同仍可归档 |
| 主站四车路线、显式政策与现考试UI/API | `src/modules/algorithms/views/exam-center.test.ts`+`api/exam.test.ts`：最终18通过；含实际挂载表单cloud-only政策下拉与切类型清空 |
| 主站类型与构建 | `npm run build`通过，2051模块；保留既有背景图运行时解析与大分块提示 |
| 合同/差异 | `publish-contract.py --check`及修改文件diff check通过 |

Python使用既有仓库外 `C:/Users/abc/AppData/Local/Temp/aw-hil-module-ownership-venv/Scripts/python.exe`，不向现场环境安装依赖。测试数据为一次性目录。测试没有调整质量阈值或改动感知/控制参考考生。

## 真实地图只读探测与尚未闭环

使用匹配CARLA1.0 SDK `C:/Users/abc/AppData/Local/AI-STAR/runtime/carla-python/1.0/Scripts/python.exe`读取当前Town10HD_Opt的原生junction/waypoint，发现junction189存在四方向直行候选。冻结了地图SHA、四条实际车道entry/exit、各前后6m点以及由实际端点包围并扩3m的共享区，见[只读地图探测](cloud-map-probe.json)。该探测没有tick/spawn/set_control；before/after帧不同是现异步服务器自行推进，不能声称世界冻结。

该候选仅说明路线几何可用于后续正式Run，不证明四车已开过路口。当前被测control参考只跟随planning_trajectory而不是route_waypoints；四条候选近似直行可不改考生进行验证，但实际原生控制能否走完、顺序通行、故障停车和逐帧归档须由唯一主代理占用世界后实测。不得为凑通过而换成脚本控车/改考生/调整阈值。普通用户真实浏览器四车流程也待主代理执行，不能用上述组件测试替代。

完整连续无碰撞安全结论仍依赖缺口二的可证明观测完整回执；本报告不把中心点占用0当作无碰撞通过，不签收生产。

## 候选执行物冻结与负例

当前algorithm-service的process实现摘要只涵盖argv中明确列出的绝对文件，旧入口脚本方式不能宣称覆盖外部import。本轮通过现有process合同封装zipapp解决本次候选的项目依赖闭包：`tools/build_exam_candidate.py --kind cloud|control --output <new.pyz>` 构造确定字节、create-only的包与内置逐文件摘要manifest，argv注册同时摘要解释器与整个包，换包字节必须新版本和重新体检。运行用 `python -I -S -B -u <new.pyz>`，隔离用户/site包、工作目录和PYTHONPATH。实际测试污染cwd/PYTHONPATH仍只执行包内项目代码。

cloud包包含原参考入口、独立纯reservation、输入目录/合同、显式负例包装。control包包含未修改reference_exam.py、完整未修改transport.py及合同/目录；transport的Endpoint路径不达service_app/serve，FastAPI/Starlette/Uvicorn为manifest明确标识的不可达server专用可选依赖。完整原始字节均测试逐字节相同，未截断transport或改reference算法；包内控制输出与原入口逐字段相同。无planning_trajectory时steer=0，因此只能作为原生直线路径候选，不能宣称跟随route已达标。Python标准库依赖解释器环境；没有声称该包冻结整个Windows OS或标准库安装。

精确无凭据注册body示例见[cloud-registration-payloads.json](cloud-registration-payloads.json)，`.cloud`和`.control`分别POST既有`/api/v1/exam/algorithms`，路径须与实际新建包匹配。为root后续正式负例运行，cloud包可明确加 `--fault reject|timeout|crash --after N`：仅明确health-fixture完整fixture标记包免触发、不计数；每个正式形状Run前N帧沿原策略输出，随后拒绝/超过本帧deadline/退出。故障argv必须独立注册实现版本并被冻结，不能冒充正式性能正例。实际三类子进程测试验证多次health不消耗N、前N帧正常、后续分别拒绝/无及时输出/退出；这些仍是协议负例，不是CARLA故障停车证据。

未做事项：没有创建正式Run、重载服务或占用CARLA；正式四车顺序、原生安全停车、重复一致性和普通用户截图仍由root实测后补证。安全无碰撞结论仍受缺口二原生观测完整性阻断，`productionAccepted=false`。

## 独立部署补验

cloud `release.json` 已明确包含新reservation、build_exam_candidate与fault_exam_cloud三文件，并刷新本服务shared源码摘要。构建器优先读取独立服务根目录内的cluster_runtime，完整仓库模式才回查上级；不依赖仓库绝对路径。独立cloud制品只承诺`--kind cloud`，`--kind control`在缺算法原入口时明确拒绝且不产生包；没有复制另一模块算法实现。

实际使用`package_service.build_package('cloud-control')`构造ZIP、解包到临时孤立目录，以`-I`导入policy/reservation并核对所有cloud/cluster来源位于解包目录；再用`-I -S`从该制品构建cloud zipapp并执行NDJSON固定体检，全部成功。定向包测试`deploy/cluster/test_package_service.py -k cloud_release_contains_reservation`：1通过、11未选；构建器关联`tests/test_shared_candidate.py`：6通过。未跑无关联服务测试，未重载现场或修改算法。
