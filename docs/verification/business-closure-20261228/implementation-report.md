# 缺口二普通操作员流程：本轮实现与软件验证报告

日期：2026-12-28。本轮依据根总规格 §78.47，补普通平台身份、既有官方考题页面的导入/故障次数/发布预算，以及同封存原帧的只读二维轨迹回放。`productionAccepted=false`，未提交、未推送。

**实现与相关软件检查已完成；普通用户浏览器、真实 CARLA 正式 Run、评价和归档回放是否同 Run 闭合，待主代理独立证据索引。** 本报告不签收缺口二，也不将账户准备、软件夹具或构建结果计为正式 Run 证据。

## 实现范围与文件

| 文件 | 本轮改动 |
|---|---|
| `apps/sim-workstation/src/modules/algorithms/models/exam.ts` | 增加官方场景文件导入预览模型和基础校验；故障构造支持显式 `all`，默认 `first` 继续省略 `occurrence`。 |
| `apps/sim-workstation/src/modules/algorithms/views/ExamCenterView.vue` | 在既有官方考题折叠区加入真实文件选择、原件摘要和错误/取消/过期保护；原故障区增加作用次数；以 typed computed 接入同 Run/seal 回放组件，原件分页独立于播放器。 |
| `apps/sim-workstation/src/modules/algorithms/views/exam-center.test.ts` | 增加真实 File/FileReader、预算边界、错误与竞态、原件发布、first/all 冻结及既有回归；再补 8 项回放挂载、身份、真实子组件和卸载取消集成测试。 |
| `apps/sim-workstation/src/modules/simulation/models/examArchiveReplay.ts` | 在仿真模块内提供只读封存解析与播放会话；核对清单、帧/世界/车辆/来源/回执、原生 OBB、仿真时钟及检查点；有界分页、取消和资源释放。 |
| `apps/sim-workstation/src/modules/simulation/models/examArchiveReplay.test.ts` | 23 项原帧解析、完整性拒绝、时间连续性、分页/取消/播放会话及既有正式原件读取测试。 |
| `apps/sim-workstation/src/modules/simulation/components/ExamArchiveReplay.vue` | 二维 ENU 原生 OBB/已读取轨迹视图、播放/暂停、逐帧/进度定位、真实事件及暂定判定显示。 |
| `apps/sim-workstation/src/modules/simulation/components/examArchiveReplay.test.ts` | 5 项真实组件投影、交互、错误/卸载与既有正式原件渲染测试。 |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/api/exam.py` | 仅官方场景发布接口使用独立封套及文档预算，保留鉴权、原生来源权威和既有合同校验。 |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_official_publish_budget.py` | 新增 10 项发布预算/权限/形状回归，合法长路线通过真实 domain 临时存储发布及精确版本读回。 |
| `deploy/windows/local_identity.py` | 复用现有 Windows DPAPI/ACL，给已存在的非 admin 平台用户提供独立受保护凭据与摘要策略。 |
| `deploy/windows/test_local_identity.py` | 补充普通身份持久保存、权限、损坏、冲突、原 admin 保护及仅摘要进入启动配置的测试。 |

功能继续落在现有 simulation 前端、考试页、platform 和 Windows 部署入口；没有平行模块、新服务、新依赖或新 API 路由。回放集成和独立构建/打包未操作进程、服务、账户、浏览器或 CARLA。

## 官方文档导入与故障配置

实际入口为 `input[type=file][aria-label="导入官方场景文档"]`，接受 `.json`。选择后检查文件大小不超过 4 MiB，并分别检查读取文本 UTF-8 字节及序列化文档字节预算；合同为 `aw-hil.scene-document/1`，基础检查覆盖名称、CARLA 地图引用、非空 Actor、唯一 ID、明确 blueprintId、有限 ENU 位姿、路线坐标及其他数值。页面检查不授予原生运行资格。

原件摘要展示文件名、场景名、地图、Actor ID/蓝图、精确资产引用、位姿、路线点数/首尾预览和场景判定。长路线只压缩显示，提交仍保留完整文档。用户仍使用原“按下方路线发布不可变考题”操作；导入文档不被简化 helper 覆盖，不改资产 ID、版本、摘要、位姿、路线、触发、行为或判定字段。JSON 解析及既有服务端 canonical 文档语义保持，本入口不提供逐字节文件归档或新增 JSON 解析合同。

缺少原生来源、正在读文件、文件错误、地图不符、取消、过期读取时均禁发布，不静默回退。新选择、清空和卸载使旧读取失效；忙时在途文件对话框的 change/cancel 明确拒绝，清空文件框并保持当前发布快照。原生来源刷新先清旧来源，读取失败后不能沿用旧来源发布。恢复默认 helper 必须显式清空导入。

导入入口明确声明为已编辑的官方蓝图场景，不作为自制 GLB、UE 内容包或引擎成功证明。导入文档若处于四车模式，因没有显式四车被测清单而明确阻断；不猜测 testedVehicleIds，不发布普通单车计划冒充四车。未导入时原简化单车/四车 helper 保持。

故障作用次数选择器为 `aria-label="故障作用次数"`：默认 `first` 不增加旧请求字段；用户显式选择 `all` 才发送 `occurrence:"all"`。页面继续读取服务器冻结的真实清单和故障摘要；正常 Run 不发送观测故障，本轮未新增 participantIds 编辑器。

## 同封存二维轨迹回放

原考试页同一按钮现称“回放”，不再将分页 JSON 索引当作可播放轨迹。`ExamCenterView.vue` 仅负责组件的类型化绑定：当前证据种类为 replay、Run 一致、manifest/page 合同及 seal/帧数匹配时挂载，以 `runId:seal` 为 key。props 为 runId、manifest 和首次读取的 initialPage；解析、播放与缓存留在 simulation 模块，不放进页面组件。

播放器显示原件中的 ENU 位姿、原生 OBB 二维投影、已读取的连续轨迹、真实事件发生/交付帧和 safetyVerdictCheckpoint。明确标记非录像、非三维地图、不插值；几何只覆盖冻结参与者，不绘制未知建筑或将参与者分离外推为全地图无碰撞。暂定 `final=false` 检查点不显示为最终通过，缺少检查点也不补造转换。

模型核对冻结清单与帧引用，要求实际分页、Run/seal、原始帧号、simTime、车辆/世界、原生来源、完整回执和 OBB 一致。来源集合必须与冻结 expectedSources 唯一齐全，来源字段与本帧一致；同 Actor 重复 OBB 的中心、轴、原生 ID 及半尺寸也须一致。相邻帧/仿真时钟不连续、缺帧或身份不符即阻断，不插值或跳过坏证据。页面沿用 owner 鉴权的 manifest/frames 端点；服务器核验原件 SHA，浏览器核对封存引用和字段，不另存第二份档案或伪造 ReplayRecord。

只缓存至多 32 帧，单页至多 8 帧，事件书签至多 256 条。播放按已归档 simTime 取样，等待分页时暂停，不生成中间帧。切换 Run、改读评价/归档/版本对比或卸载时移除播放器，组件取消在途请求并清理播放资源，迟到响应不得恢复旧画面。

原 8 帧分页与 JSON/frameRefs 保留在“封存原件分页与 frameRefs（独立于播放器进度）”折叠区。播放器的 initialPage 保持稳定，翻原件页不重置播放进度；拖动播放器也不改原件页游标。相关选择器为：

- 原按钮文字 `回放`；播放器 `[aria-label="封存二维轨迹回放"]`。
- 时间轴 `封存帧进度`，播放/暂停 `播放归档回放` / `暂停归档回放`，逐帧 `上一原始帧` / `下一原始帧`。
- 投影 `原生OBB二维投影与已读取轨迹`，已读事件 `已读取事件定位`，按钮文字 `定位下一事件`。
- 原件折叠区 `[aria-label="证据原件与分页"]`，原件分页仍为 `[aria-label="归档分页"]`。

早先截图中的“回放索引”仍是当时页面文案，未重写旧截图。新的可播放视图仍待主代理真实普通用户浏览器核验，不以组件测试替代。

## 发布预算与后端权威

既有 `POST /api/v1/exam/official-scenes` 的请求封套上限为 `4 MiB + 64 KiB`；document 经服务端 canonical JSON 序列化后的 UTF-8 内容单独要求 `≤4 MiB`。超限返回 413，发生在读取原生来源或发布之前。会话及角色校验仍先于请求体读取，anonymous/viewer 不会因大包绕过权限。

请求只接受原有 document 与可选四车编号，客户端不得注入 nativeSource。平台发布时仍实时读取 CARLA 原生来源，并交给既有官方场景 domain 核验、绑定及不可变发布；场景版本/资产资格/任务冻结门禁没有放宽。

通用配置请求默认 256 KiB、算法帧 256 KiB 与 canonical_hash 限制保持。本轮未修改通用 `exam_http.py`。新增合法长路线测试使用真实 domain 和临时场景存储；仅精确字节边界的 transport 测试替换 publish 调用，以隔离传输上限与场景语义。所有这些测试均为软件夹具，不是 CARLA 正式证据。

## 普通身份准备及边界

新增凭据保存在独立 `platform-users.dpapi` 中，使用 CurrentUser DPAPI 和受限父目录/文件 ACL。此工具只绑定现有平台用户记录，校验 ID、角色及原记录一致性，只允许非 admin 的 operator/viewer；工具本身不创建账户、不改原平台角色。默认随机凭据，无固定产品密码；原 `platform-admin.dpapi` 的格式和内容保持。

更新采用独占锁、受保护临时文件、校验及条件替换；重复用户、重复凭据、损坏/未知格式、ACL 失败、用户删除或角色变化均拒绝，不自动重置或忽略。启动策略仅提供 SHA-256 摘要和角色，显式 `AW_HIL_RUN_IDENTITIES` 继续优先；生成命令行/环境不包含明文凭据，Redis token 会话机制保持。

现有 [身份准备只读复核](identity-setup-review.md) / [机器结果](identity-setup-review.json) 核对受保护文件持久读回、原 admin 文件不变、摘要策略及有界明文扫描。这是准备与部署配置证据，不是本报告对浏览器或正式 Run 的验收。复核未检查运行中管理进程环境：现有环境无 psutil，未安装依赖，该项明确未验证；快照扫描也不覆盖外部文件或后续写入。DPAPI 绑定当前 Windows 用户，不证明跨用户或跨机器迁移。

## 修改与软件验证对应

以下结果为各实施代理已执行的本轮检查；后续回放集成另执行了最终前端联合检查及独立构建/打包。各组分别统计，身份 67、预算 161 与最终平台 270 存在范围重叠，不相加，也不将 161 项关联回归全部称为新增测试。

| 对应改动 | 检查范围与结果 | 结果来源 |
|---|---|---|
| 本机普通身份与启动/认证兼容 | local_identity、platform_services、auth_sessions、scene_identity 四组：**67 passed、3 subtests passed**，2 warnings。 | 实施代理原会话输出 chunk `6c45c4`；身份复核 JSON 的 softwareVerification。 |
| 官方发布独立预算及关联任务/归档/状态回退 | 6 个平台测试文件：**161 passed**，2 warnings；其中预算文件新增 10 项。 | 实施代理原会话输出 chunk `86b573`。 |
| 既有缺口二后端门禁及本轮实际修改接口 | 仿真 **264 passed / 74 subtests**，归档 **135 passed**，平台 **270 passed / 34 subtests**，各组退出 0。 | [backend-final-regression.json](backend-final-regression.json) 及对应三份 `*-final-regression.txt`。 |
| 最终导入、故障、API、页面及回放联合回归 | API **5** + 页面 **48** + 回放 model **23** + component **5** = **81 passed**；保留导入阶段旧 45 项，回放新增 36 项。 | 按最终“回放”文案执行，会话输出 chunk `c953c8`；旧 45 项记录为 `b38536`。 |
| 受影响前端应用类型 | `npx.cmd vue-tsc --noEmit` 退出 0；最终独立构建再次对锁源执行 vue-tsc，退出 0。 | 独立类型输出 `f7b61b`，最终构建输出 `2766a0`。 |
| 受影响前端应用独立构建 | 指定仓库外 outDir 的 `npm.cmd run build` 内含 vue-tsc；退出 0，**2055 modules transformed**。 | 构建输出 chunk `2766a0`，产物未取自仓库旧 dist。 |
| 工作站 ZIP | 标准 package_service 构建及独立逐项复核通过，**94 entries**，全部字节匹配新构建，无重复，实际 bundle 含回放选择器。 | 打包输出 `b79449`、只读复核输出 `e243d5`；路径和 SHA 见下。 |

先期身份/预算两个组未另行落盘原始 pytest JSON/日志；上表保留真实会话来源及下方精确重现命令。后续最终后端门禁已由主代理保存 JSON/文本原输出，按记录读取，不重复运行。平台 API 的 AST/whitespace 与指定路径 diff 检查由实施代理完成；前端指定路径 diff 检查无错误。

最终后端门禁首轮 archive/platform 的测试 runner 遗漏工作区 PYTHONPATH，收集失败而未执行测试；主代理仅修正子进程 PYTHONPATH 为工作区根目录后通过，没有修改断言或源码。原失败记录保留在 [backend-initial-collection-failure.json](backend-initial-collection-failure.json) 及对应文本；不把收集失败计为通过，也不删除该记录。

身份测试先前曾把可选 `test_run_access.py` 加入另一条首轮命令，收集阶段触及现场 catalog 所有权锁并被拒绝，未执行测试、未解除锁，不纳入 67 项通过数。最终四组按下述范围执行。

身份测试的 DPAPI/ACL 检查使用 Windows 原生 API，但文件和管理用户记录都在临时目录；auth_sessions 使用 FakeRedis/ASGI、scene_identity 使用既有临时/mock，platform_services 仅生成参数而不启进程。平台发布、任务及归档关联测试同样使用各自夹具，不写真实 CARLA 世界。

前端验证覆盖真实 File/FileReader、恰好 4 MiB、超限及 UTF-8 多字节预算，非法 JSON/合同/名称/Actor/蓝图/地图/位姿/非有限数值，原件精确发布、后端资格拒绝原因保留、来源刷新失败、四车导入阻断、取消/读取错误/过期/卸载，以及忙时在途原生 DOM 事件。旧简化发布、任务冻结/启动、服务器冻结摘要和分页证据回归保持。

页面新增 8 项回放集成覆盖：仅匹配的 replay 挂载/精确 props、改读证据和换 Run 卸载、4 类身份/合同/封存不符不挂载、同 Run 换 seal 新建实例、旧请求晚到不恢复，以及两项实际子组件集成。真实子组件测试使用明确的软件原帧夹具渲染 OBB/逐帧、验证播放器与原件分页游标独立，并确认切 Run 时实际 AbortSignal 已取消。回放模块另测试已有正式原件的解析/投影，这些读取与渲染检查仍不代替新播放器浏览器截图验收。

构建保留既有 factory-panorama 背景引用未在构建时解析、部分 bundle 超 500 kB 的告警；本轮未扩修资源或包体积，不据此宣称目标部署性能已验收。

## 精确测试命令

身份四组：工作目录为仓库根目录，原执行解释器为既有隔离测试环境。

```powershell
$supplementalIdentityTests = @'
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path.cwd() / 'modules/platform/services/platform-api'))
raise SystemExit(pytest.main([
    '-q',
    'deploy/windows/test_local_identity.py',
    'deploy/windows/test_platform_services.py',
    'modules/platform/services/platform-api/modules/platform/modules/system/tests/test_auth_sessions.py',
    'modules/platform/services/platform-api/modules/platform/modules/system/tests/test_scene_identity.py',
]))
'@
& 'C:/Users/abc/AppData/Local/Temp/aw-hil-module-ownership-venv/Scripts/python.exe' -B -c $supplementalIdentityTests
```

平台六组：工作目录同为仓库根目录。

```powershell
$officialPublishAssociated = @'
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path.cwd() / 'modules/platform/services/platform-api'))
base = Path('modules/platform/services/platform-api/modules/platform/modules/tasks/tests')
files = [
    'test_official_publish_budget.py',
    'test_scene_execution_readiness.py',
    'test_exam_facade_boundaries.py',
    'test_exam_tasks.py',
    'test_exam_archive_reader.py',
    'test_exam_execution_status.py',
]
raise SystemExit(pytest.main(['-q', *[str(base / name) for name in files]]))
'@
& 'C:/Users/abc/AppData/Local/Temp/aw-hil-module-ownership-venv/Scripts/python.exe' -B -c $officialPublishAssociated
```

最终前端：工作目录 `apps/sim-workstation`，分别执行以下命令。构建前核对目标绝对路径及各级目录无 reparse 重定向；只清空下述明确指定的独立 outDir。

```powershell
npm.cmd test -- src/modules/algorithms/api/exam.test.ts src/modules/algorithms/views/exam-center.test.ts src/modules/simulation/components/examArchiveReplay.test.ts src/modules/simulation/models/examArchiveReplay.test.ts
npx.cmd vue-tsc --noEmit
npm.cmd run build -- --outDir 'C:/Users/abc/Documents/Codex/implementations/carla-web-control-20261225/business-closure-20261228/workstation-dist' --emptyOutDir
```

打包：工作目录为仓库根目录，使用既有独立包构建器，不启动服务。

```powershell
& 'C:/Users/abc/AppData/Local/Temp/aw-hil-module-ownership-venv/Scripts/python.exe' -B deploy/cluster/package_service.py workstation --dist 'C:/Users/abc/Documents/Codex/implementations/carla-web-control-20261225/business-closure-20261228/workstation-dist' --output 'C:/Users/abc/Documents/Codex/implementations/carla-web-control-20261225/business-closure-20261228/workstation.zip'
```

独立产物为 [workstation.zip](</C:/Users/abc/Documents/Codex/implementations/carla-web-control-20261225/business-closure-20261228/workstation.zip>)：**7,560,816 bytes**，SHA-256 `8552969aebfb352876cbe22b3ef59245ff4852dbc8370075ffde2b4fcb38bf01`。只读复核重新求 release_inputs，核对 ZIP CRC、唯一且精确的 94 项清单及每项 SHA 与新 dist 一致；`assets/ExamCenterView-CYkzHPaV.js` 含真实播放器选择器。该制品未部署或替换现场服务；打包通过不代表浏览器或生产验收通过。

## 锁定源码 SHA-256

以下为本报告编写时只读计算，与各实施代理锁源摘要一致；摘要对应源码，不是凭据摘要或正式证据 seal。

| 文件 | SHA-256 |
|---|---|
| `apps/sim-workstation/src/modules/algorithms/models/exam.ts` | `8aff1f82785311eea14d1ac090ff02df75dfb9c0e8bd5e3ce34709633bc71654` |
| `apps/sim-workstation/src/modules/algorithms/views/ExamCenterView.vue` | `b7ec9e3dee754b89787ea3175a6130f2de6bc9fb94098805727512a8c2ac7c82` |
| `apps/sim-workstation/src/modules/algorithms/views/exam-center.test.ts` | `971ca8ebe7f6cacd0461fd25f5d680569bcca7d20ba3e535ea34224b830d7d99` |
| `apps/sim-workstation/src/modules/simulation/models/examArchiveReplay.ts` | `a0986d1e33a2d73475ac2a52edf0a4316383417caa86dc48f68a954e8e2b758c` |
| `apps/sim-workstation/src/modules/simulation/models/examArchiveReplay.test.ts` | `9a8dc5f155d380af223dee7b6d9b771fd830bfd11f17f0e9fa2038271619c811` |
| `apps/sim-workstation/src/modules/simulation/components/ExamArchiveReplay.vue` | `f12d2737fbbb06bcfdc794dd8c82953f9fcb62fdf9186d27191eed30c854ff31` |
| `apps/sim-workstation/src/modules/simulation/components/examArchiveReplay.test.ts` | `ca766287018c1cc6baa83046c5dcd9621da30a594b0441d6940208baedd89e49` |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/api/exam.py` | `76dfc7acb74deae0271d0b0025a5c8d51503ffe2605d3ba29fae19320401b634` |
| `modules/platform/services/platform-api/modules/platform/modules/tasks/tests/test_official_publish_budget.py` | `dc0b6c2d05805aae41a8aa17b4bd4b8b87426195ea2b9939d2789a616df86e6c` |
| `deploy/windows/local_identity.py` | `ac4979999eeaab73bdb7f81c4f7e69d162b682ca46f72081c8bfa6b22ffdcfca` |
| `deploy/windows/test_local_identity.py` | `16933eb78fbe662e0bd145a43319c07bded8305673d407a09c1d968f5266e146` |

## 正式验收待办

**待主代理同 Run 证据索引**：真正普通平台身份的标准页面流程、实际文件选择、原生来源、发布/选择的精确场景版本、冻结任务及故障次数、正式 Run ID、逐帧记录、评价 revision/结论、封存 seal、归档回放分页路径和对应截图，并逐项核对页面与不可变原件一致。

本报告仅交付上述实现及软件验证结果，不填写普通用户浏览器或 CARLA 验收通过，不判定缺口二已闭合。仍未开展后续缺口一制作全链、主车自主超车和共享路口四车验收；真实台架、感知算法成绩、内容包制作、140 项动力学及目标硬件性能继续在本阶段范围外。`productionAccepted=false`。
