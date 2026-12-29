# 废弃页面直接删除与功能替代

状态：源码删除及软件回归已实施；阶段一真实用户页面与同种子Run未验收。未暂存、提交、推送、发布或重载后端，`productionAccepted=false`。

用户在接受阶段零后追加“把废弃得页面直接删除掉”，因此旧页面兼容期已被明确覆盖。基线仍为远端master `20006271c9ba52e6a44b27418afe8ee9af5518c3`；本轮继续同一阶段一工作区，未覆盖用户改动。

## 删除与替代映射

| 删除的Vue页面/专属实现 | 当前功能位置 | 保留与限制 |
| --- | --- | --- |
| `modules/scenarios/views/ScenariosView.vue` | `/scene-assets?source=scenario` | 搜索、项目、编码、状态和资源关联迁到中心详情；制作携带精确版本；原生捕获场景不进草稿编辑器 |
| `modules/resource-library/views/ResourceLibraryView.vue` | `/scene-assets?source=resource`及kind过滤 | 新建、JSON导入、引用、配置升版、导出、引用拒绝删除和物理档案迁入详情/登记弹层；车辆参数仍在任务配置 |
| `modules/live-engine/views/LiveControlView.vue` | `/?panel=control` | 当前Dashboard与LiveCarlaControls承接；写权限、来源租约、未知态保护、失焦释放保留 |
| `modules/live-engine/views/LiveWorkstationView.vue` | `/` | 复用实时视口与store；旧页布局直接删除，不将其旧外观标作新页已验收 |
| `modules/closed-loop/views/ClosedLoopView.vue` | `/?panel=control`及`/?panel=monitor` | 保留当前控制组件、Run状态与ACK模型；云控仍独立页面 |
| `modules/workstation/views/Workstation.vue`、`src/views/Workstation.vue`转发壳 | `/`负责运行，`/scenario-editor`负责制作 | 仍有消费者的视口、对象模型、工具与store保留；不整模块删除 |
| 独立编辑器`LegacyEditor.vue`、`legacyEditor.ts` | `/compose`等当前制作路由 | 删除返回主平台legacy页的循环跳转链；sceneEntry精确场景/版本解析保留 |
| 独立编辑器`CanvasEditor.vue` | `/compose` | 删除专属旧画布，当前compose使用的共享core工具不删除 |

主平台源码路径相对于 `apps/sim-workstation/src/`；独立编辑器相对于 `modules/scene-editor/services/scene-editor-service/web/src/`。

共删除9份Vue页面、1份专属跳转器及5份旧测试文件（15份源码文件）。其中运行集成测试迁到宿主 `src/app/live-runtime.test.ts`；旧页面布局测试随对应页面删除。场景/资源行为迁到新目录、管理表单与真实父子集成测试，物理展示迁到资源owner组件测试，不通过删安全断言制造绿色结果。

## 页面URL与消费者

主平台删除15条注册：`/scenarios`、`/resource-library`、`/vehicles`、`/sensors`、`/environments`、`/scene-assets/scenarios/manage`、`/scene-assets/resources/manage`、`/simulation`、`/closed-loop`、`/sim-workstation`、`/test-plans`、`/evaluation`、`/metrics`、`/evaluation-rules`、`/scenario-editor/legacy`。

独立编辑器删除 `/workstation` 与 `/canvas-legacy`。前端旧URL不再注册重定向，进入未找到页；独立静态站点的对应路径不再SPA回退。原HTTP API `/api/v1/scenarios`、资源CRUD、数据、版本和控制合同不删除。

菜单、搜索、服务能力入口和任务运行控制链接使用当前URL。需求追溯与能力注册的历史记录保留原 `pagePath/productPath`，由公开导航解析器生成当前功能链接，保留历史证据。启动器和前端就绪探测同步使用当前工作站地址，进程与自车恢复行为不变。

## 验证记录

删除前特征与迁移后软件检查均实际执行，后端与安全的既有结果见[阶段报告](report.md)。

| 检查 | 真实结果/证据 |
| --- | --- |
| 主平台删除后受影响回归 | 27文件、352/352通过；[原始JSON](page-removal-tests.json)，包含新中心、父子保存刷新、原生禁编辑、历史只读、任务与运行控制、共享视口、追溯链接 |
| 根宿主原页面行为替代 | 5文件35/35通过，随后纳入352项；原场景名称搜索/项目/状态/精确编辑、原生禁编辑、资源真实模型能力和空态均保留 |
| 服务说明页死链接特征 | 先因`/scenarios`失败，再改当前URL后1/1通过；最终纳入352项 |
| 资源物理展示迁移 | 3/3通过，纳入352项；四轮、历史、0/关闭/缺测与未知格式fallback |
| AST删除引用/公开边界/800/80 | 精确改动范围检查；自动扫描两个前端全部存活import/export/dynamic import，拒绝指向已删源码；最终证据见[门禁JSON](quality-gate.json) |
| 最后导航与任务控制链接/真实管理集成 | 3文件17/17通过；[JSON](page-removal-final-tests.json)，与352项有交集，不累加；补足最后任务运行控制链接修改 |
| 独立编辑器及站点 | Web987/987、站点3/3通过；[Web记录](retired-editor-web-tests.json)、[站点记录](retired-editor-site-tests.json)，含实际命令及认证/404边界 |
| 启动与就绪检查 | 31/31通过；[记录](launcher-current-route-tests.json)，只执行隔离测试和提取的BAT片段，不启动全平台 |
| 类型、构建及独立门禁 | 主平台vue-tsc与2008模块隔离构建通过；79源码/15删除项门禁通过，工具17/17、独立6/6通过；[旁审](page-removal-review.md) |

352项运行命令（工作目录`apps/sim-workstation`）：

```powershell
node node_modules/vitest/vitest.mjs run src/app/router.test.ts src/app/scene-editor-redirect.test.ts src/app/layout src/app/views.test.ts src/app/scene-assets-host.test.ts src/app/live-runtime.test.ts src/modules/scene-assets src/modules/resource-library/views/vehicle-physics-detail.test.ts src/modules/resource-library/stores/resourceLibrary.test.ts src/modules/scenarios/stores/scenarios.test.ts src/modules/requirements src/modules/service-consoles src/modules/algorithms/views/algorithm-page.test.ts src/modules/closed-loop/views/pages.test.ts src/modules/workstation src/modules/simulation/views/viewports.test.ts src/modules/simulation/views/viewport-p04.test.ts --maxWorkers=1 --reporter=default --reporter=json --outputFile=../../docs/verification/six-center-stage1/page-removal-tests.json
```

jsdom保留已有缺WebGL上下文、RouterLink测试夹具与node-drop emits提示；对应降级断言通过，不将其当真实三维或浏览器证据。

## 未完成与阻断

- 普通operator页面流程和多分辨率截图：未验证。浏览器实际访问`/scene-assets`仍进入主平台登录页；未使用编辑器已有管理员会话代替普通用户，未注入token或伪造页面数据。
- 新8000目录接口加载、现场SSO与同场景同种子Run结论对照：未验证；未重载现有后端或修改CARLA世界。
- 既有后端基线1项失败仍保留：148项中147通过，1项authoring错误优先级断言不符，详见原始日志；未通过放宽断言消除。
- 其他五中心完整业务合并、道路原件/旧建模候选统一编目、精确版本自动带入任务：未完成；不能以本次删除或菜单命名宣称平台全部重构完成。
- 交互差异：旧场景项目/状态服务端筛选、资源能力文本搜索没有同等的新目录筛选入口。当前目录按来源/类型筛选并搜索当前页名称/编号，项目/状态仍可在详情编辑；不宣称所有旧筛选完整等价。旧工作站对象树/属性/历史面板及双列全屏布局已退役，不能将其旧测试结果当作新布局验收。

HIL硬件确认边界、simulation世界唯一写者、配置/冻结/Run分离、安全观察与判卷、未验证资产阻断、GT禁选及历史成绩/证据保持。全部阶段证据齐全前不改`productionAccepted`。
