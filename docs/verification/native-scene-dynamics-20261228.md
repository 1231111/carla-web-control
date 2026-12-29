# 原生场景动力学实现与验证记录

日期：2026-12-28。实施基线：[原生场景动力学设计](../technical-design/native-scene-dynamics.md)、根 AGENTS.md、PRODUCT_SPEC.md §78.51，以及用户“实现无需修改 CARLA 服务端源码的功能；需要修改源码的只列方案”的指令。

## 1. 实际交付和状态

| 能力 | 本轮结果 | 验证边界 |
| --- | --- | --- |
| 在原生编辑场景的车辆上选择/设计精确动力学档案 | 已完成且软件验证通过；编辑对象→资产详情→选择或新建动力学档案→应用修改→保存并发布 | 实际 Vue 组件、命令和 HTTP 软件集成；未进行真实浏览器人工验收 |
| 保存、发布、预检、冻结、启动传递车辆动力学 | 已完成且软件验证通过；权威资源精确版本及摘要进入新 `/2` 闭包 | 私有临时存储和 HTTP 测试；没有启动业务服务 |
| 写入、连续两帧回读、运行漂移检查、正常结束恢复 | 已完成且软件验证通过；复用既有唯一写者和 NativeDynamics | 原生接口夹具及 ExamRuntime→归档集成，不等于真实受力效果验证 |
| 两车部分失败、setter 异常、回读失败处理 | 已完成且软件验证通过 | 写入前失败可回滚；未知写入不重试、不假称恢复；清理自有 Actor |
| 原生道路摩擦语义 | 不隐式把 roadMu 叠加到车辆轮胎倍率 | 档案明确指定的轮胎倍率仍会应用；不宣称改变或测得地图接触材料 |
| CARLA 1.0 已有整车参数补齐 | 新增 15 个可选参数，合同、界面、映射、回读、恢复与报告展开已接通 | 真实 1.0 SDK 对象离线编码/回读通过；引擎联机未验证 |
| 旧场景、旧任务和默认物理 | 保持旧 `/1`、四车 `/1` 语义；不改历史文档或封存 | 固定摘要及旧入口回归通过 |
| 轮宽、侧偏刚度、弹簧刚度、悬架阻尼比运行时写入 | 未实施，仍拦截写入 | 仅提交引擎扩展方案 |
| 逐轮力、轮载、接触材料/点、真实物理子步、液压模型 | 未实施 | 仅提交引擎扩展方案；模型压力不能冒充原生液压量 |
| 真实 CARLA 场景运行验收 | 被本机资源条件阻塞 | 安全预检未满足既有内存要求，没有启动额外引擎 |
| 非零初速稳定满足原容差 | 既有问题未解决 | 没有恢复已暂停的准备段设计，也未放宽速度容差或改写用户场景 |

新增参数为：idleRpm、engineBrakeEffect、revDownRate、differentialType、frontRearSplit、changeUpRpm、changeDownRpm、transmissionEfficiency、chassisWidthM、chassisHeightM、downforceCoefficient、dragAreaM2、inertiaTensorScale、sleepThresholdMps、sleepSlopeLimit。差速器界面显示中文驱动类型并提交整数；惯量缩放须完整 XYZ 正数。CARLA 0.9.16 对这些新增字段仍为 needs-verification，不自动提升支持状态。

动力学资源仍沿用现有 Tesla Model 3 / Nissan Patrol 车型合同；本轮没有把其他原生蓝图或任意自制车辆伪装成这两种已接入车型。

## 2. 合同和执行变化

- SceneDocument 沿用 `{resourceId, resourceVersion, resourceType:"vehicle"}`，未创建第二套场景模型或动力学执行器。
- 仅带动力学引用的新原生编辑场景使用 `aw-hil.official-scene-plan/2`，冻结目录每项恰为 `{resourceId, resourceVersion, configSha256, config}`。配置摘要沿用平台 ASCII JSON 口径，包含中文来源时也保持一致。
- 保存/发布核对资源、精确版本、蓝图与登记摘要；冻结/启动重新核对。资源升版不会偷换旧任务；同版本历史被篡改后启动拒绝。历史文档离线读取不依赖实时 CARLA 或当前资源可用性。
- 原生 manifest 继续表示蓝图基线身份；覆盖由冻结配置和应用回执明确记录，不把已修改车辆报告为默认物理。
- 参数只有在准备、回读确认后才进入正式帧。运行回读失败和恢复失败继续使 Run 失败；未知写入不作盲目补发。
- 未改公共 HTTP 路由、旧版本字段含义、数据库、依赖声明、用户已发布场景或已有业务数据；生成合同由现有 publisher 同步。

## 3. 本轮实际修改文件

以下是本轮增量清单，不把开工前已有的 Agent Memory、启动脚本及其他未提交修改算入本轮。

| 文件（相对仓库根目录） | 用途 |
| --- | --- |
| `PRODUCT_SPEC.md` | V1.2.99 及 §78.51 实施范围 |
| `docs/technical-design/native-scene-dynamics.md` | 接入、兼容、失败边界和验收设计 |
| `docs/technical-design/carla-engine-dynamics-extension.md` | 仅方案的引擎改造位置、单位/线程/合同/构建/验收与回滚 |
| `docs/verification/native-scene-dynamics-20261228.md` | 本记录 |
| `modules/platform/services/platform-api/modules/platform/modules/resource_library/contracts/dynamics_contract.py` | 新参数、枚举/向量校验、能力及报告元数据 |
| `modules/platform/services/platform-api/modules/platform/modules/resource_library/domain/actor_assets.py` | 权威精确档案冻结；原生保存校验 |
| `modules/platform/services/platform-api/modules/platform/modules/resource_library/tests/test_dynamics_parameters.py` | 新参数合同/版本/报告测试 |
| `modules/platform/services/platform-api/modules/platform/modules/scenarios/contracts/official_scene_contract.py` | publisher 生成的合同副本 |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/domain/authoring_execution.py` | 原生场景冻结并复用已有档案解析 |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/domain/exam_tasks.py` | 新闭包版本的地图与输入处理 |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_editor_native_dynamics.py` | 保存到启动、版本固定、篡改及历史离线读取 |
| `modules/scene-editor/services/scene-editor-service/api/app/official_scene_contract.py` | canonical `/2` 合同和绑定校验 |
| `modules/scene-editor/services/scene-editor-service/api/test_native_dynamics_contract.py` | 新旧合同、精确引用及摘要测试 |
| `modules/scene-editor/services/scene-editor-service/contracts/platform-v1.manifest.json` | publisher 更新摘要 |
| `modules/scene-editor/services/scene-editor-service/web/src/ActorEditorDialog.vue` | 原生车辆动力学页签、取消及未知事务锁 |
| `modules/scene-editor/services/scene-editor-service/web/src/SceneComposer.vue` | 组件接入、独立读回及场景竞态保护 |
| `modules/scene-editor/services/scene-editor-service/web/src/sceneComposer.ts` | 显式原子命令和撤销/重做 |
| `modules/scene-editor/services/scene-editor-service/web/src/nativeActorDynamics.ts` | 异步精确读取及迟到回执保护 |
| `modules/scene-editor/services/scene-editor-service/web/src/VehicleDynamicsEditor.vue` | 新参数分组及惯量向量 |
| `modules/scene-editor/services/scene-editor-service/web/src/VehicleDynamicsSelect.vue` | 禁用时拒绝陈旧选择事件 |
| `modules/scene-editor/services/scene-editor-service/web/src/DynamicsValueInput.vue` | 差速器中文枚举下拉 |
| `modules/scene-editor/services/scene-editor-service/web/src/vehicleDynamics.ts` | 稀疏向量构造和档案读取复用 |
| `modules/scene-editor/services/scene-editor-service/web/src/nativeActorDynamics.test.ts` | 命令/历史/竞态测试 |
| `modules/scene-editor/services/scene-editor-service/web/src/sceneComponents.test.ts` | 实际场景组件的选择/应用/取消 |
| `modules/scene-editor/services/scene-editor-service/web/src/authoringTransactions.test.ts` | 未知结果重开锁定及枚举组件测试 |
| `modules/scene-editor/services/scene-editor-service/web/src/vehicleDynamics.test.ts` | 新参数向量及构造测试 |
| `modules/simulation/services/simulation-service/application/runtime/authoring_transaction.py` | 准备写入、回执及默认分支兼容 |
| `modules/simulation/services/simulation-service/application/runtime/exam_runtime.py` | 正式运行识别 `/2` |
| `modules/simulation/services/simulation-service/application/runtime/native_dynamics.py` | 15 参数映射、单位转换与对称回读 |
| `modules/simulation/services/simulation-service/application/runtime/dynamics_capability.py` | 网关能力镜像 |
| `modules/simulation/services/simulation-service/application/runtime/official_scene_contract.py` | publisher 生成的运行合同 |
| `modules/simulation/services/simulation-service/tests/test_native_dynamics.py` | 新参数预检/应用/漂移/恢复 |
| `modules/simulation/services/simulation-service/tests/test_native_editor_dynamics.py` | 原生场景接入、故障及正式运行归档 |

## 4. 已执行的软件测试

| 测试组 | 真实结果 |
| --- | --- |
| Simulation 六文件核心回归，最后使用服务锁定依赖的独立环境 | **113 passed**，1 个依赖弃用警告 |
| Simulation 扩大回归七文件（既有测试环境，FastAPI 0.165.0） | **75 passed**，2 个依赖弃用警告 |
| Platform 原生场景及新参数三文件 | **57 passed**，2 个依赖弃用警告 |
| Platform 既有任务/绑定/资产四文件，独立业务目录 | **100 passed**，4 个警告 |
| Scene editor 新合同＋旧 authoring v1＋资产路由 | **167 passed**，2 个依赖弃用警告 |
| Scene editor 旧 authoring v2 文件（未修改） | **4 passed / 1 failed**，见下文 |
| Scene editor 前端最后全量 `npm test` | **61 files / 984 tests passed** |
| 真实 CARLA 1.0 SDK 离线对象编码/提取 | **15 参数匹配**；未创建 Client、未连接服务器 |
| 平台和网关能力矩阵核对 | 两版本键及状态一致（平台 wheels 容器项除外） |

测试组有重叠，不将相加结果作为不同测试总数。没有用 Agent Memory 旧测试代替动力学验证。

复现命令（PowerShell，先在仓库根目录设置）：

```powershell
$repo = 'D:\AI-STAR v1\carla-web-control'
$testPython = 'C:\Users\abc\AppData\Local\Temp\aw-hil-memory-test-env\Scripts\python.exe'
$simPython = 'C:\Users\abc\AppData\Local\Temp\aw-hil-dynamics-sim-a3ca1528cb314fe9a27ab536fe839d8f\Scripts\python.exe'

Set-Location $repo
@'
from pathlib import Path
import os, sys
repo = Path.cwd()
service = repo / 'modules/simulation/services/simulation-service'
sys.path[:0] = [str(service), str(service / 'tests'), str(repo / 'tools'), str(repo)]
os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
import pytest
files = ['test_native_editor_dynamics.py', 'test_native_dynamics.py',
         'test_official_native_source.py', 'test_authoring_transaction.py',
         'test_neutral_initial_speed.py', 'test_exam_script_integration.py']
raise SystemExit(pytest.main(['-q', '-p', 'no:cacheprovider', '--basetemp',
    str(Path(sys.prefix) / 'pytest-tmp')] + [str(service / 'tests' / name) for name in files]))
'@ | & $simPython -I -B -

Set-Location "$repo\modules\platform\services\platform-api"
& $testPython -B -m pytest modules/platform/modules/tasks/tests/test_editor_native_dynamics.py modules/platform/modules/tasks/tests/test_editor_native_execution.py modules/platform/modules/resource_library/tests/test_dynamics_parameters.py -q -p no:cacheprovider

# 旧测试会 import app.main，必须先隔离全部持久化目录。
$privateRoot = Join-Path $env:TEMP ('native-dynamics-regression-' + [guid]::NewGuid().ToString('N'))
foreach ($kind in @('MANAGEMENT','SCENARIO','REPLAY','EVALUATION','DATA_CENTER','RUN','ALGORITHM_CENTER','ACTOR_ASSET','MODEL_STUDIO')) {
  [Environment]::SetEnvironmentVariable(('AW_HIL_' + $kind + '_DIR'), (Join-Path $privateRoot $kind), 'Process')
}
$env:AW_HIL_CARLA_GATEWAY_URL = 'http://127.0.0.1:1'
& $testPython -B -m pytest modules/platform/modules/tasks/tests/test_authoring_execution.py modules/platform/modules/tasks/tests/test_exam_tasks.py modules/platform/modules/tasks/tests/test_dynamics_binding.py modules/platform/modules/resource_library/tests/test_actor_vehicle_dynamics.py -q -p no:cacheprovider

Set-Location "$repo\modules\scene-editor\services\scene-editor-service\api"
& $testPython -B -m pytest test_native_dynamics_contract.py test_authoring_run_contract.py test_asset_routes.py -q -p no:cacheprovider
& $testPython -B -m pytest test_authoring_run_contract_v2.py -q -p no:cacheprovider

Set-Location "$repo\modules\scene-editor\services\scene-editor-service\web"
npm test
npm run typecheck
npm run build -- --outDir C:/Users/abc/AppData/Local/Temp/carla-scene-dynamics-build-20261228-1615

Set-Location "$repo\apps\sim-workstation"
npm run build -- --outDir C:/Users/abc/AppData/Local/Temp/native-dynamics-workstation-build-20261228-1610

Set-Location $repo
& $testPython -B tools/verify_module_boundaries.py
& $testPython -B modules/scene-editor/services/scene-editor-service/tools/publish-contract.py --check
git diff --check
```

Simulation 最后核心测试使用 Python 3.12.14，FastAPI 0.115.6、Starlette 0.41.3、Pydantic 2.10.4、NumPy 2.2.6、grpcio 1.68.1、protobuf 5.29.3，匹配服务 requirements；pytest 8.4.2、httpx 0.28.1。Platform 测试环境 FastAPI 0.165.0 匹配其现有 requirements。没有升级仓库依赖文件。

75 项扩大回归实际执行参数为 `-B -m pytest tests/test_authoring_backend.py tests/test_authoring_provider_chain.py tests/test_segmented_provider_chain.py tests/test_cloud_exam_runtime.py tests/test_exam_execution_lifecycle.py tests/test_dynamics_report.py tests/test_authoring_run_contract_v2.py -q -p no:cacheprovider`，cwd 为 simulation-service，解释器为 `$testPython`。这是执行记录；其中旧 segmented 测试会写仓库证据，重跑前必须先隔离它的输出，见下文。

离线 SDK 探针的实际核心命令如下（不创建 Client）：

```powershell
Set-Location $repo
@'
import sys, json, importlib.metadata
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'modules/simulation/services/simulation-service'))
sys.path.append(r'C:\Users\abc\AppData\Local\Temp\aw-hil-memory-test-env\Lib\site-packages')
import carla
from application.runtime.native_dynamics import _encode, _extract, _params_match, validate_params
from tests.test_native_dynamics import EXTRA_PARAMS
assert importlib.metadata.version('carla') == '1.0'
params = validate_params(EXTRA_PARAMS)
control = carla.VehiclePhysicsControl()
_encode(control, params)
assert _params_match(_extract(control, params), params)
print(json.dumps({'sdkVersion': '1.0', 'parametersMatched': len(params),
    'chassisWidthCm': control.chassis_width, 'chassisHeightCm': control.chassis_height,
    'sleepThresholdCmS': control.sleep_threshold,
    'differentialTypeIsInt': type(control.differential_type) is int,
    'clientCreated': False, 'serverConnected': False}))
'@ | & 'C:\Users\abc\AppData\Local\AI-STAR\runtime\carla-python\1.0\Scripts\python.exe' -I -B -
```

首次运行的真实失败也保留在结论中：

1. 新平台测试误取列表第一个 v1 与新发布 v2 比较，修正为检查整个版本列表没有被运行改写，之后 57 项通过；没有放宽业务断言。
2. 早期隔离环境缺 NumPy，运行/归档回归 8 failed / 102 passed；补齐既有锁定版本后该组 110 passed，追加三个故障用例并以锁定服务环境复验为 113 passed。
3. 旧平台绑定测试直接导入 composition root 时命中业务目录所有者锁而 collection 失败；没有解除该锁或停止服务。改用上述独立目录后 100 passed。
4. 旧 `test_authoring_run_contract_v2.py:98` 仍要求 `custom` 模板报错，而未修改的 HEAD 合同已将 `custom` 列为支持模板。该文件实测 4 passed / 1 failed；未删测试、未更改合同或断言制造通过。
5. 扩大回归中的旧 `test_segmented_provider_chain.py` 会写仓库的两份历史证据 JSON。本轮产生的输出已移存临时目录，确认这两份文件在开工时无修改后还原其原始版本，最终无 diff；未把新夹具输出替换为历史证据。以后该测试应先隔离输出路径。其余用户原有修改未覆盖。

## 5. 构建、发布合同与制品检查

已执行三个服务各自的 `python -B deploy/check.py`：platform-api 409 个声明运行文件、simulation-service 152 个文件/19 个共享合同、scene-editor source/foundation 均通过。`tools/verify_module_boundaries.py`、publisher `--check`、`git diff --check` 均通过。

已在临时目录实际构建：

- platform-api：`python -B deploy/package.py --output <新临时zip>`；制品 416 成员。
- simulation-service：同形命令；制品 172 成员。
- scene-editor：`python -B deploy/package.py source --output <新临时zip>`；源码包 517 文件。该包验证发生在最后差速器 UI 小修改前，不声称它是最新运行前端制品。
- scene-editor 最新 runtime：把当前 `editor.files('source')` 成员及最后的 1615 临时前端构建复制到新临时服务树，执行该树 `deploy/package.py runtime --output <新临时zip>`；**317 文件，通过**。产物为 `C:\Users\abc\AppData\Local\Temp\native-dynamics-editor-final-_lcrjuwz\scene-editor-runtime.zip`，SHA-256 `06677a465f500a2d01e22e163cee1bc4778acb85f02d98a52c67835a05f7f544`。未改仓库 dist。

该 runtime ZIP 又执行 `tools/editor.py verify <zip> --sha256 06677a465f500a2d01e22e163cee1bc4778acb85f02d98a52c67835a05f7f544`，317 文件及清单/摘要验证通过。

Platform/simulation 两制品的所有 Python 文件 AST 解析通过，并从独立解包目录以 `-I -B` 实际导入新合同、精确档案冻结器、参数验证器、AuthoringTransaction 与 ExamRuntime，导入通过且没有启动服务。

两个前端生产构建均通过，输出为独立临时 outDir，未覆盖工作区 dist。构建有大于 500 kB 的 chunk 提示；工作站还提示既有 `/backgrounds/factory-panorama.jpg` 运行时解析警告，未把警告称为无风险。已生成最新 scene-editor runtime ZIP，但未部署、未切换当前业务服务制品。

## 6. 独立审查和未验证风险

另一代理只读审查后端闭包/权限边界、版本篡改、字段单位、应用/回读/恢复及新旧版本兼容；另一次审查前端精确读取、session/revision 竞态、取消/未知结果、只读与自制资产边界。均未发现已确认 P0/P1 缺陷；前端该审查范围内也无已确认 P2/P3。审查建议的三个故障路径已由主代理补测通过。差速器最后的小改由实际组件测试及全量构建验证；未冒称独立审查覆盖了此后每个字节。

真实引擎预检执行了现有 `dynamics_native.preflight`，返回可用物理内存 **7,428,128,768 bytes**、可用提交额度 **6,521,901,056 bytes**，未达既有 **8 GiB / 10 GiB** 要求；`engineStarted=false`。没有连接用户现场世界、重启服务、控制车辆或释放其他应用内存。离线 SDK 验证不是运动、受力或实车标定证据。

因此本轮可确认“代码已接入并通过软件验证”，不能确认“用户真实场景已跑通”。上线/现场验收仍需要资源足够的隔离 CARLA 1.0、匹配 SDK、同一精确场景及动力学档案、真实 UI 操作，并逐项检查准备回执、正式帧、终态恢复和归档。既有非零初速偏差也必须继续显式阻断，不能依靠本次参数接线放行。

需要改引擎的功能严格保持未实施，详见[引擎动力学扩展方案](../technical-design/carla-engine-dynamics-extension.md)。方案已列真实源码位置、必须确认的 Chaos 单位/接口、线程安全、构建、版本协商、验收与回滚；外部 CARLA 源码工作树仍干净。
