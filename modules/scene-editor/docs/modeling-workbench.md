# 建模工作台（A+B）

入口：场景编辑顶部「建模工作台」，或直接打开 `/modeling`。

## 两条路线

- **Blender 纯空白从0建模（无模板）**：新建草稿时选此路线，点「打开 Blender 纯空白建模」。无源文件时服务端生成纯空白 `source.blend`：无车身、无骨骼、无轮位/灯位、无碰撞占位、无集合模板，仅项目元数据；启动时加载平台插件。人、车、交通灯、建筑、障碍物都一样，用户从 0 建网格/骨骼/蒙皮/动画/材质/碰撞。已有源文件时打开原文件，不覆盖。
- **辅助参考（可选，非从0）**：原引导骨架只在用户主动点工作台「添加辅助参考」或 Blender 面板按钮时添加。它不是模型、不是从0模板，提交校验与 GLB/FBX 导出都会排除，不能靠辅助骨骼/轮位/碰撞通过校验。
- **Web 参数化建模**：在浏览器改人（身高/体型/动画）、车（长宽高/轴距/轮距/轮径/轮宽）、交通灯（杆高/横臂/灯头/灯面）、建筑（长宽高/层数）、障碍物参数与颜色，3D 预览实时更新，支持撤销/重做、保存草稿、复制变体。提交后后端调用 Blender headless 按参数生成真实资产并回读尺寸校验，预览不算验收。

## 闭环

草稿 → 提交生成与校验（网格/尺寸/落地/材质/碰撞/骨骼动画/四轮/三色灯面逐项报告）→ 人工签核 → 发布不可变版本 → 精确版本绑定接口 → 下载资产包（`source.blend`、`model.glb`、`model.fbx`、`manifest.json`、`parametric.json`、`validation.json`，车辆另含 `dynamics.json`）。

CARLA/UE 导入（蓝图生成、PhysicsAsset、Cook/Pak、服务端挂载、Actor 回读）尚未接入，接口明确返回 501 blocked，`engineVerified=false`，不得正式运行。

## 配置

- `SCENE_EDITOR_MODELING_BLENDER`：Blender 可执行文件绝对路径（未配置时回退 `SCENE_EDITOR_BLENDER` 或 PATH 中的 `blender`）。未接入时接口返回 501，不假装可用。
- `SCENE_EDITOR_MODELING_HOME`：草稿/发布版本存储目录，默认 `modules/scene-editor/.modeling`。
- `SCENE_EDITOR_PUBLIC_ORIGIN`：Blender 插件回连平台的地址，默认 `http://127.0.0.1:8010`。

接口前缀 `/api/v1/scene-editor/modeling`，沿用场景编辑登录身份（`x-aw-user` 由会话/受信入口注入）。

## 车辆动力学

车辆草稿新增动力学配置区，参数名、范围和目标版本能力复用平台 `native-dynamics/2` 契约：质量、重心、风阻、动力/传动、转向曲线、逐轮轮胎摩擦/半径、制动、驱动与 ABS/牵引力开关。界面按车身与质心、气动、动力与传动、转向、轮胎、制动、悬架分组，并标注可配置、待真机核验、未接入、只读、需改 CARLA 源码。轮胎宽度由几何决定；侧偏刚度、弹簧刚度、悬架阻尼比在官方服务端未下发到物理，禁止填写冒充生效；防倾杆、车身惯量张量、迎风面积未接入平台契约。

可复制已有 Model 3/Patrol 动力学档案的精确版本参数并记录 `referenceProfile` 来源，但不套用其蓝图。保存草稿时校验参数来源、目标 CARLA 版本能力和几何一致性（重心范围、逐轮半径与建模轮半径）。提交校验、签核、发布时生成 `aw-hil.modeling-dynamics/1` 快照，含几何、稀疏参数、来源、参考档案、SHA-256，并精确绑定 `modelId + version` 写入 `manifest.json`、`dynamics.json` 和资产包。场景/任务绑定接口返回模型版本、`dynamicsSnapshot` 与 `dynamicsBinding`。

新建模车辆尚无 CARLA 蓝图，动力学状态固定为 `configured_not_applied`、`engineVerified=false`，正式任务绑定仍被阻断；UE 导入后须逐字段预检、写入并回读才算生效。

## AI 建模（第三条路线）

新建草稿可选 `route=ai`，带 `aiSpec{prompt, provider}`，`provider` 只支持 `local-agent/meshy/tripo`。草稿字段含 `aiSpec`、`aiPlan`（每步 op/args/status/detail/result，含自动修复步骤与 `repairFor`）、`sourceInfo`（来源记录，不含任何 API key 与签名下载地址）。

- **本地智能体 `local-agent`**：本地规则规划器读提示词（颜色、SUV/皮卡/轿车、车长/轴距/身高/杆高等尺寸、跑/走/站、双/三灯头），在参数校验范围内调整工程参数（超范围明确拒绝、不静默截断），生成语义 API 计划并在 Blender 中逐步执行。它不是外部生成模型，不冒充。
- **语义工程 API**（`tools/blender/modeling.py`，米、+X 前、+Z 上、原点落地）：`set_vehicle_dimensions`、`set_wheelbase`、`set_track`、`separate_wheels`、`create_pedestrian_skeleton`、`add_animation(stand/walk/run)`、`separate_traffic_lights`、`add_collision`、`validate_model`，均按精确坐标建部件/骨骼/动画并回读校验。参数化生成与 AI 模式都走这层。校验失败时可修复项（尺寸、轮位、灯面、碰撞、骨骼、动画、材质、落地）自动修复后复验，每步记录；修不好明确失败，草稿进入 `validation_failed`。
- **外部 provider `meshy/tripo`**：仅当环境变量 `MESHY_API_KEY` / `TRIPO_API_KEY` 已配置才调用官方 text-to-3D API（Meshy preview→refine 轮询 `model_urls.glb`；Tripo `text_to_model` 任务轮询 `output.pbr_model/model`），下载 GLB（校验 glTF 魔数与大小）后在 Blender 工程化：import、inspect、去相机/灯光、落地、尺寸缩放、四轮/灯面分离、行人骨骼+动画、碰撞、校验与自动修复。无 key 时提交明确返回 501 并把失败步骤记入 `aiPlan`，不冒充已生成。key 只进 `Authorization` 头，不写日志/草稿/manifest，错误信息中抹除。可选 `SCENE_EDITOR_MODELING_AI_TIMEOUT_SECONDS`（默认 900）、`SCENE_EDITOR_MODELING_AI_POLL_SECONDS`（默认 5）。外部资产授权须按 provider 条款核对，`sourceInfo.licenseNote` 有标注；原始 GLB 随资产包以 `external-source.glb` 保存。
- **接口**：`GET /drafts/{id}/model.glb` 回传 `build/model.glb`（`model/gltf-binary`，带 `X-Model-Sha256`，未生成 404）；`GET /specs` 含 `aiProviders` 可用性（只报是否配置，不露 key）。资产包 `manifest.json`/`parametric.json` 含 `aiSpec`、`aiPlan`、`sourceInfo` 与来源路线。
- **上传源文件**：`PUT /drafts/{id}/source-blend` 支持 `X-Expected-Revision`，与当前 revision 不一致（上传前或上传期间被他人修改）返回 409 且不覆盖；不带该头保持旧行为。鉴权兼容现有两条路径：浏览器会话 cookie（token）由中间件验证后注入 `X-AW-User` + `Authorization: Bearer`，受信入口/Blender 插件直送 `X-AW-User`（可带单个 Bearer）；只有 `Authorization` 无 `X-AW-User` 不可验证，拒绝。
