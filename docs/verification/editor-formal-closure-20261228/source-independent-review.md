# 缺口一同编辑版本正式通道独立源码审查

源码门禁审查通过，可以进入普通operator现场验收；当前 **sourceReviewAccepted=true、formalRunAccepted=false、gap1Accepted=false、productionAccepted=false**。本报告不把私有软件夹具、源审查或已通过的缺口二Run当作缺口一正式证据。

依据总规格V1.2.96 §78.48，逐段审查canonical合同、发布副本、平台资源与场景写者、任务冻结/启动、simulation原生来源复核、编辑器代理与制作UI、主站官方helper及SSO启动。只读取源码、测试原件及既有封存文件；未操作服务、账户、浏览器、CARLA、业务记录或产品源文件。独立执行[audit_editor_source.py](audit_editor_source.py)退出0，记录[源SHA及机器结果](source-independent-review.json)。

## 门禁与身份

目录接口在现resource_library及scene-editor代理内，使用原有认证；不接受客户端world/source覆盖，完整目录与精确引用由平台真实网关读取、代理重新构造核对。全源/plan保留4MiB原预算，目录信封有界8MiB且为信封预留64KiB；源调用及纯源校验共用30s预算。目录没有GLB、模型尺寸、原生实例已验收或engineVerified宣称。

官方引用必须是`carla-native-<完整manifestSHA>@1`且assetDigest相同，显式`provenance.source=carla-official-editor/1`与全源sourceSha256；具体原生blueprint/nativeBinding重新对照真实目录。自制库含退役ID不能被重新解释为原生，新登记保留原生命名空间。friction trigger、generic mesh和未知static模板未投影成native-defaults资产。

平台仍是唯一场景持久写者。原native编辑文档正常保存/发布时，native逐项核新鲜来源，custom仍核精确GLB/坐标/包与动力学绑定。离线历史GET不读引擎，仍核canonical文档、原封套版本/SHA、metadata来源与兼容投影；其结果不给当前执行资格，没有新SnapshotProof或平行场景库。

正式闭包从唯一发布snapshot读取原scenarioId、versionId、完整snapshot/document SHA，沿用现official-plan，不调用独立OfficialScenes.publish另发UUID，不补digest、路线或事件改变原文。freeze重读来源，读取算法后再次比完整来源；start重新解析同一发布版本并逐项比较冻结scene/closure。simulation在首次原生写入前再验真实完整source；旧封存合同保留原解释，未重写历史。

自然灯周期不破坏source版本：独立读`capture_native_source`、`map_actor_manifest`与`timing_manifest`确认，来源只收灯的控制器/组身份、固定位置/OBB和red/green/yellow配置时长，**不含state、elapsed、frame或模拟时间**。配置时长、weather、world、蓝图、spawnPoints或地图变化则明确阻断，未合成心跳或放宽摘要规则。

## 发现与修复复核

| 发现 | 最终已核修复 |
| --- | --- |
| P1：fresh source等待时并发删除/替换场景，原对象内容不变，可能写孤立dict却返回成功 | 等待后同时核当前map对象身份与完整原文；原registry/文件准入、内存/versions/持久化保留单worker无await临界区。delete/replace×update/publish四负例要求412且无新持久版本 |
| P2：离线GET只验doc形状，未独立核封套SHA/metadata/投影 | native分支通过现scenarios公开port调用纯read_document；三种损坏离线拒绝，网关未被调用 |
| P1：旧official记录可携带自制ID标签，历史可读不应继续许可新执行 | 新preflight/freeze和旧task.start均拒registered custom ID碰撞；旧记录GET与冻结task仍按原字节可读，正常非碰撞legacy标签不受影响 |
| P2：真实SDK版本别名被前端精确枚举误拒 | 保留raw serverVersion与source原字节，仅nativeWeather目标使用与后端一致的startsWith版本族；支持1.0.0/0.9.16后缀，不重算或改写原目录 |

上述修复已逐段复读，无剩余必须阻断现场验收的P0/P1。后端18件锁源清单已逐文件核大小/SHA相等，canonical来源SHA为`0b80e186f4d46e254fd2d9c6b44fdd5f9b82d9616c5cf5f3fb251787074822a7`。

## 前端真实性及交互

原生地图/资产放在原道路与资产选择流程，显示真实目录/出生点；没有原生GLB或地图几何时仅给明确标注的ENU位姿箭头，未生成相似车模或假道路。业务数据继续保存在SceneDocument，Three仅投影实体ID。

借用地图灯保持固定原生pose/nativeBinding：普通属性、组移动、复制和对齐均明确拒绝，不生成可移动“原生灯”；自制灯原有GLB设计流程仍保留。目录刷新/关闭通过AbortController与generation拒过期响应，来源漂移不静默重绑。成功SSO交换后的片段清理等待真实router.isReady，保留精确场景/版本与合法return_hash，不重复交换或固定延迟。

当前主车Actor自动route/behavior与外部DUT双控制仍未接入，保存后正式预检以`native_vut_double_control`明确阻断并指向任务route导航；没有偷偷清空原编辑路线。NPC路线、剧本触发、行为和判定按发布原文进入冻结。手动不同天气允许设计保存，但正式`native_weather_edit_not_integrated`阻断；roadMu明确是未读回/未应用的设计值。custom正式资格、混合运行未接入及road-marking优先专用阻断均保留。

## 验证与边界

独立执行publisher `--check`通过，canonical→platform/simulation副本与清单逐字节一致，未跨服务导入私有编辑器源。另纯读取既有三份operator Run `79ab1942-53ae-46e6-990b-54dc0e83afaa`、`c275e34e-689f-4e37-8742-625b22e026b3`、`0077dc5e-3c65-4803-b730-837dc43fc114`的旧official-plan，当前合同验证结果完全相等，frozen文件SHA保持原值。这是兼容性核验，不是缺口一新Run。

独立读取实现代理生成的JUnit原件（未重复运行其测试）：平台最终355条JUnit记录全部通过，对应264测试及91子断言；最后身份/门禁追加范围63通过；编辑器代理54通过；simulation17通过，四份均failures/errors/skipped为0，范围有重叠不累加。源审查提出的并发、离线损坏及legacy别名负例已在对应测试源与JUnit中核到。前端代理报告最后组件69/69、最终编辑器类型/1785模块构建通过；此前关联367、主站95及主站类型/2055模块构建通过，同样不累加重复范围。

扩大旧authoring合同文件的3个已存在断言/夹具失败单列保留；独立读取真实旧包对照JUnit，3条均同样失败，未记为通过，也未为它们降低本轮门禁。细节与原件见[后端实施报告](../business-closure-20261228/gap1-backend-implementation.md)。

**仍需现场证据**：普通operator在编辑器真实保存→发布→选取原精确版本→冻结→真实CARLA正式Run→同Run评价/封存/可播放回放；原版本不可变及新版本不替换旧任务；官方ego+当前真实未验自制灯完整保存发布后，在正式预检/冻结因真实quality/engine条件失败且无task/run增长。软件测试里的临时GLB/registry不替代这些实际记录；真实标线原件不足继续列未验证。

此报告不授予自制内容包/原生蓝图、标线、主车超车、共享四车或真实台架通过，也不进入后续缺口施工。生产总验收始终false，未提交/推送。

## 追加：真实UI发现的路线点修复

主代理现场发现属性面板由空路线新增点时将pose.yawDeg带入Point，严格文档标准化拒绝保存。实现代理只将ScriptProperties的新增点改为显式`{x,y,z}`，增删按钮自身标记dirty；独立复读确认保留readonly/static保护、主车控制门禁和原actor航向。详细对象弹窗原本就只复制XYZ，未改其产品实现，文档normalizer及后端没有放宽。

独立读新增两条完整组件交互：原生NPC空route→按钮新增两点/坐标输入→应用→增删/应用/撤销及dirty→custom/time/set-speed0剧本→现有真实sceneDocumentApi标准化/POST/精确版本GET读回；目录/HTTP仍明确软件夹具，不算普通浏览器或CARLA正式证据。实现代理最终关联范围变为**16文件369通过、组件71通过、类型/1785模块构建通过**，替代前述过程367/69，重复范围不累加；本次独立复核没有重复运行其测试。

[追加机器记录](routepoint-hotfix-independent-review.json)确认最新27件前端锁源SHA逐件相同，和旧锁比较仅ScriptProperties.vue、sceneComponents.test.ts两件改变；5件主站源码及18件后端锁源均未变。当前frontend-implementation.json SHA为`e77b9a47d6f34d46390e23b4c33a92502f2ce03ae14477847de785189951e1ca`、sourceRows SHA为`797b3a55db63a363b19a16369ea1daf857095cf008c5b662e07eb4121819ee4b`。

实际editor index SHA `cfb6d9a328299da616150ad29a43d83dffe38c28b01c704bc48888ef32b27aaa`已独立核对。修复后的scene runtime ZIP SHA `2f22c5f4eff0123cebcfa1daf7e267ff7b4b7ade91b2b8b27d159070145ad7da`与原workstation ZIP SHA `716a2ab825bf96884f851d823a750e1d9e3b0e8ae0b334ef36c129efea0b2915`均实际读文件核摘要、CRC及成员唯一性（316/94条）通过。无新增源码阻断项，原锁及原包保留为历史；仍须主代理继续真实浏览器复验及正式同Run验收。
