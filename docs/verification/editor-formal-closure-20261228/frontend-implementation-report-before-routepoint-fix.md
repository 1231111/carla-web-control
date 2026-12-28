# 缺口一：原编辑场景同版本正式通道——前端实现与交付记录

本报告仅证明本轮前端实现、定向软件验证及独立制品核对完成。普通操作员浏览器操作、正式 CARLA Run、同 Run 评价/封存/回放由主验收流程继续取证；本报告不授予 `gap1Accepted`，`productionAccepted=false`。未提交、未推送，未操作现场服务、账号、浏览器或 CARLA 世界，未改既有业务历史数据。

依据 `PRODUCT_SPEC.md` V1.2.96 §78.48，仅在现有场景编辑道路/资产选择和考试页面内补通道，不新建模块或另造资源库。后端实现另见 `docs/verification/business-closure-20261228/gap1-backend-source-lock.json` 与后端报告。

## 已实现的软件行为

- 原“选择真实道路”和“添加真实资产”流程增加当前 CARLA 原生来源。只消费服务端 `aw-hil.native-asset-catalog/1`：保持完整 source、目录 SHA、内容寻址 `carla-native-<manifest SHA>@1`、精确蓝图和地图灯绑定，不以名称、前端标签或自动补摘要授予原生资格。
- 通过当前地图出生点或固定地图灯位姿创建同一 SceneDocument。没有原生 GLB/地图几何时只显示明确的“原生位姿标记，无 GLB 模型预览”和坐标网格，不生成假车模或道路。
- 原生车辆、行人和道具复用现有选中、位姿、航向、组拖动和撤销；借用地图灯固定原位，位姿输入、移动、旋转、组移动、复制及对齐均有软件拒绝。自制 GLB 灯仍可制作编辑，不能因此被认定正式可运行。
- 原自定义剧本可复用已创建原生参与者，初始仅设置明确显示的必需 `collision-count <= 0` 安全判定，不自动生成事件或路线。用户仍需编辑和检查真实 NPC 路线、触发、行为和判定。
- 保持原保存、发布 API。保存后显示 scenarioId 与已读回草稿 SHA；发布后显示确切不可变 versionId。切换或新建场景清除前一场景的发布身份；不经考试页另发场景 UUID 替代原编辑版本。
- 当前运行合同禁止平台与被测对象双控主车。原生主车属性明确说明：正式运行要求 `ego.route=[]`，非空 route/behavior 由 `native_vut_double_control` 阻断；被测对象导航目标配置在正式任务 `task.route` 并独立冻结。本轮不扩主车路线合同、不忽略已保存路线。
- 原生地图 μ 必须明确输入，但仅为制作文档设计字段；UI 标明运行使用 `NATIVE_DEFAULTS`，未回读原生材质、未应用 μ，不作为 μ 相关验收证据。
- 保留服务端原始 SDK 版本字符串和 source SHA；仅将天气兼容字段映射为 `0.9.16` / `1.0` family。支持 `0.9.16-*`、`1.0.0`，不改写来源原件。
- Editor SSO 使用现有 exchange：立即移除授权 fragment，交换成功后等待真实 Router ready 并 replace 清洁地址，保留 scenarioId/versionId 和合法 return_hash。单次交换，generation/abort 防止离开/会话过期后的迟到成功，不使用固定延迟或 token 注入。
- 考试页既有官方简化助手同步消费同一目录，要求精确原生引用和来源。旧任意 assetId 不升级为 native；文件导入保持原件不改写；原 `nativeSource` 只读接口兼容保留。

自制内容包、原生蓝图/碰撞/灯态完整资格与标线原生能力未因本轮前端发生变化。未验证资产必须在后端预检/冻结被阻断；标线仍为原生未接入，不能静默忽略其相关判定。是否已在普通用户正式流程验证这些负例，必须查看主验收证据。

## 修改文件与验证对应

完整 27 件源码清单和每件 SHA-256 见同目录 `frontend-implementation.json`，均位于原编辑器 Web 或原工作站 algorithms 模块；本代理未改后端源码。

| 修改范围 | 对应验证 |
|---|---|
| 原生目录/选择器/制作模型/保存发布身份、现 Actor 与视口投影 | 编辑器 16 文件、367 项关联测试通过；涵盖文档/API/选择器/来源、视口、组交互及原保存发布流程 |
| SSO fragment 与 Router 启动时序 | 上述组内 editorIdentity、editorIdentityGate、sceneEntry 测试，使用真实 Router 的 gate 测试通过 |
| 最后一处主车路线运行限制说明 | 原 sceneComponents 69 项再次通过，包含原生创建流程中的双控制阻断与 task.route 提示；与前 367 项重叠，不累加 |
| 考试助手 canonical 目录兼容、raw SDK family、既有归档回放回归 | 工作站 API/考试页/归档回放模型和组件 4 文件、95 项通过 |
| 两个受影响应用 | 编辑器 `npm run build`（含 vue-tsc）1785 模块通过；工作站 build（含类型检查）2055 模块通过 |

准确命令、工作目录及工具结果标识均保存在 JSON。既有构建提示仅为大 chunk；工作站另有既存 factory-panorama 构建期引用提示。没有降低断言或扩大为算法成绩改动。

## 独立交付制品

产物目录：`C:/Users/abc/Documents/Codex/implementations/carla-web-control-20261225/editor-formal-closure-20261228/`。

| 产物 | 核对结果 |
|---|---|
| `scene-editor-dist/` 与实际 `web/dist/` | 127 文件集合及逐件 SHA 完全一致；index 最后原子替换，只逐件删除已审查 17 个旧 hash JS/CSS，未递归删除目录 |
| `workstation.zip` | 现 `deploy/cluster/package_service.py` 生成，94 entries；CRC、无重复、文件集合及逐件 SHA 与 fresh dist 的 release_inputs 完全一致 |
| `scene-editor-runtime.zip` | 等后端锁源后由现 `deploy/package.py runtime` 生成，315 payload / 316 entries；现 verify_archive、CRC、manifest/sidecar、所有现输入及后端 18 件锁源 SHA 核对通过 |

- 实际 editor `index.html` SHA：`443c401cbc3209b32e434302eb2b2b6f37a09ab6c38e08b5549319daacf65162`。
- `workstation.zip` SHA：`716a2ab825bf96884f851d823a750e1d9e3b0e8ae0b334ef36c129efea0b2915`。
- `scene-editor-runtime.zip` SHA：`38ed2ede2e7fb012ea0042fbc19cdeba1818c9cad52ddd179076d425aef475c3`。
- scene runtime manifest SHA：`0ed01c29ba8821407deea7312171090a9c08b0df2689fe34ba3b9eeb98731021`。
- 后端 source-lock 文件 SHA：`df4d52053e36e77b64eaa43532865a81f84224d5573fa8e439cc62b683a0dc88`，打包时 18 件仍与锁源一致。

产物目录中的 `frontend-editor-dist-copy.json`、`frontend-workstation-package.json`、`frontend-scene-runtime-package.json` 保存逐件结果。构建 JS 已检查原生选择、确切保存发布身份、主车运行限制及既有二维封存回放入口。

## 已实现未闭环与待验证

已实现：原编辑文档原生来源、精确引用、保存发布身份、目录兼容、SSO 时序和制品交付。待主流程完成：受控部署、普通 operator 从编辑器保存/发布到原版本任务冻结和正式 Run，评价/封存/真实轨迹回放同 Run 核对，以及完整原生主车加未验证自制灯的保存发布后冻结拒绝与标线负例。未实现/不在本轮：新 GLB/UE 内容包、原生标线、主车自主超车扩项、真实台架和目标硬件性能。

本软件验证不代替上述正式取证；`gap1Accepted=false`、`productionAccepted=false` 保持，后续 UI 缺陷由本代理继续跟进。
