# 阶段4：道路与编排正式软件门禁报告

2026-12-22；阶段3基线`590f964`。本阶段软件与离线工具门禁完成，未连接现场CARLA、未验证接触材料/轮胎力、未改变生产验收状态，`productionAccepted=false`。

## 已实现

六种新版道路模板保留既有实现：直路、弯路、十字、丁字、环岛、汇入。双向连接包括左/直/右，标线、路肩、人行道和信号位姿继续来自锁定roadgen；不把旧三模板兼容pipeline冒充新版能力。道路原件、标准化SHA、预览、拓扑和材料在同一HTTP事务内复读。

道路导出先用完整OpenDRIVE材料守卫独立验证权威原件。均匀材料读回生成的显式全覆盖segments不再被无条件误挡；真实变化分段保留原件字节和材料区间，XOSC/ZIP仅在材料、道路引用、XSD和闭包一致时导出。OSC中的道路摩擦缩放继续是有来源的标准语义，不能替代逐段材料或接触物理。外部XODR坏长度、边界、DTD、非有限值、非法border和拓扑均拒绝。旧三模板兼容接口保留原产物字节与结构诊断，新增`validationLevel=legacy-structural`和真实`standardValidation`；`validate-xodr`顶层结果取完整校验，不再把旧局部passed当标准通过。

分段μ作为support2加法契约接入：旧support1与历史计划字节/摘要不变；新计划含同一权威原件派生的`roadMaterialIndex`，由平台和运行时独立重算逐字比对。运行时按每一业务帧使用真实四轮世界位置与原生非路口行驶车道waypoint，按半开区间选择μ；不投影吸附、不猜车道、junction/off-road/换帧即拒绝。逐轮倍率更新复用同一动力学事务，单次物理写、无隐式tick，F+1读回；保留原完整物理签名、原值恢复和两帧清理。`roadGripFrame/2`保留原件/世界/帧、逐轮中心/投影/区间/基线/目标/实际回读，`physicalContactVerified=false`。真实接触材料、Fx/Fz和精度仍未验。交通灯仍只承诺XODR静态位姿，原生灯Actor/车道/相位没有放行。

画布缺口已修：视口收到完整已解析业务Actor投影，渲染资产仍由唯一资产版本/坐标门禁决定；选中对象缺失或陈旧时移动/旋转/复制/对齐/删除整手拒绝，不能静默改部分对象。unknown状态禁止持久编辑、撤销重做、换源和材料派生，但可选择查看/取消预览；saving中的既有本地编辑语义保留。真实pointer移动/旋转/路线点增加拖动删除/框选/行为触发/撤销重做→CAS保存→独立GET读回已覆盖。视口错误清除与服务/事务错误分离，模型暂时未载入的提示不会遮蔽真实错误，也不会把缺模型补成占位成功。

## 验证结果

证据在`docs/evidence/production-completion/stage4/`：

- 道路/导出/兼容/进程专项198通过；shared材料索引146通过；六模板加真实分段OpenSCENARIO离线复读7/7，每项21帧CSV、SHA和清理证明通过。证据`road-implementation-tests*`、`road-esmini.json`、`material-index-review-final.txt`。离线播放器不证明CARLA路线跟踪、原生资产或物理接触。
- 分段运行时95通过，平台126通过；完整support2初始化、两帧跨区间更新、零倍率、off-road/junction/foreign-tick/dynamics drift/unknown write、原值恢复、归档/回放与篡改拒绝均有证据。`stage4-segmented-runtime-report.md`、`runtime-segmented-final.txt`、`platform-segmented-final.txt`、`segmented-platform-published-replay.json`及negative cases。
- Web最终443通过，类型检查和生产构建通过；前台真实浏览器在1920×1080 CSS、pixelRatio2、3840×2160缓冲、100对象、13227012三角形、97–98 draw calls下稳定样本约46–56 FPS（早期后台/加载样本约1 FPS保留，未隐藏）。真实HTTP隔离场景保存、拖动、撤销、重做、保存读回和重开坐标一致；截图与JSON在`browser-100-actors.json`、`100-actors-final-1920.jpg`。该样本使用既有CC BY 4.0 Electric Fastback预览模型，仅编辑/渲染性能，不是原生CARLA资产或物理证据。
- 阶段3回归保持：正式运行链、平台互验、验证器和普通工具门禁未因阶段4改动而放宽。现有阶段3现场未验/productionAccepted=false边界继续有效。

## 未完成与风险

原生CARLA信号控制、接触材料、逐轮接触力和物理精度仍待GPU/引擎窗口。道路工具正式事务保持15秒总期限、单槽和进程树清理；超时/取消/未知清理不释放槽且保留目录，不扩大队列。100对象性能低于任何未声明目标时不做招标或生产推论。真实现场8010未部署本阶段制品。阶段5继续Blender模型制作/人工审核/资产登记与引擎绑定证据；阶段6前端产品化；阶段7受信部署最后实施。
