# 场景编辑独立模块设计

## 边界
- 前端 `apps/scene-editor`：独立 Vite 应用、独立构建与部署，复用工作站编辑器源码（不复制分叉）。
- 后端 `services/scene-editor-service`：独立 FastAPI 服务，场景契约网关；场景库事实源仍为主平台 `platform-api`，不双写、不建第二套场景库。
- 主平台兼容：未配置 `VITE_SCENE_EDITOR_URL` 时 `/scenario-editor` 用内置页；配置后保留 query/hash 跳转独立部署。

## 契约
- 契约版本 `aw-hil.scene-editor/1`，`GET /health`、`GET /api/v1/scene-editor/contract`。
- 场景列表/创建/详情/更新/校验/版本列表/版本详情/导入/导出经编辑服务转发主平台 `/api/v1/scenarios*`，透传身份头与状态码；上游不可用明确 502，不伪造成功、不静默回退本地数据。
- 编辑器其余引擎接口仍走主平台代理；场景写入只经编辑服务契约。

## 部署
- `deploy/scene-editor/docker-compose.yml` 独立起编辑服务(8010)+编辑前端(5174)。
- 环境：`PLATFORM_API_URL`、`SCENE_EDITOR_PORT`、`VITE_SCENE_EDITOR_SERVICE_URL`、`VITE_BACKEND_URL`。
- 主平台设置 `VITE_SCENE_EDITOR_URL=http://<host>:5174` 后入口跳转独立模块。

## 验收
后端契约测试、前端跳转单测、独立构建、截图；真机编辑保存版本回读待工作站验证，productionAccepted=false。

## B 产品化路线（2026-12-18 用户选定，替代 drawtonomy 二开）
drawtonomy 本体非开源、Truevision 免费仅非商业，均不进交付链。修正全开源链：
| 阶段 | 实现 | 许可证 | 状态 |
|---|---|---|---|
| 编辑 | 自研网页画布 `apps/scene-editor/src/CanvasEditor.vue` | 自有 | 已落地：参与者增删拖拽、位姿/速度编辑、保存场景库 |
| 生成 | scenariogeneration 生成 OpenSCENARIO，锁定 1.0 子集 | MPL-2.0 | 已落地：`osc_minor_version=0`，超出子集元素校验拦截 |
| 校验 | esmini | MPL-2.0 | env 门控：`ESMINI_BIN` 配置后真校验，未配置明确未接入 |
| 执行 | CARLA ScenarioRunner（CARLA 1.0 对应 ue58-dev 分支） | MIT | env 门控：`SCENARIO_RUNNER_CMD` 配置后真执行，未配置 501 |
| 道路编辑 | 待选型（GPL 隔离部署） | 待核实 | 接口预留，仅 .xodr 校验 |

管线契约 `aw-hil.scene-pipeline/1`（`services/scene-editor-service/app/pipeline.py`）：
- `POST /api/v1/scene-pipeline/export-xosc`：画布/平台场景经 scenariogeneration 生成 .xosc（revMajor=1, revMinor=0）；无位置参与者跳过计数不编造；生成库未安装返回 501 未接入。
- `POST /api/v1/scene-pipeline/validate-xosc`：结构校验 + 1.0 子集守卫（版本>1.0 或子集外元素拦截报错）；esmini 未配置时 `fullyValidated=false/passed=false`，不计通过。
- `POST /api/v1/scene-pipeline/execute-xosc`：未配置运行器返回 501 未接入，不伪造运行。
- `POST /api/v1/scene-pipeline/validate-xodr`：道路编辑预留接口。
待接入：esmini 与 ScenarioRunner 二进制部署及真机执行验证、道路编辑器选型定版、画布道路几何编辑（当前画布为参与者位姿编辑，道路引用 .xodr）。

## 三维编辑视口（2026-12-18）

自研画布升级 Three.js 3D：道路（Poly Haven Clean Asphalt CC0 贴图）、
车道线/斑马线/人行道、程序化建筑立面/树木/路灯/信号灯、真实车辆
GLB（轿车 CC BY 4.0、SUV Apache-2.0，来源见各 SOURCE.md）、工厂全景
CC0 仅作反射环境。拖拽车辆改位姿、轨道旋转缩放、选中环标识；
生成/校验/执行管线不变。道路为编辑参照，几何仍引用地图 .xodr。
Kenney City Kit（CC0）卡通风格与真实感要求不符，未采用。

### 真实感升级（2026-12-18，用户反馈不够真实）
照片级 CC0 天空全景作背景+环境反射（替代纯色天空与工厂全景反射）、
沥青 diff/normal/rough/AO 全 PBR、照片人行道/草地/砖裙楼/混凝土路缘、
立面窗框玻璃反射渐变与斜射反光/百叶/雨痕/楼板线/粗糙度与凹凸图、
屋顶女儿墙与设备、底商玻璃与招牌带、枝干+簇状扰动树冠（禁棒棒糖树）、
曲臂路灯灯头透镜、信号灯遮光罩与行人灯、磨损标线/油渍/井盖/排水篦、
车漆清漆与环境反射增强、车辆接触阴影、指数雾效景深、ACES 色调映射、
4096 软阴影、机位拉近车辆为主体。素材许可证见 public/*/SOURCE.md，
全部 CC0 或既有车辆模型授权，禁止卡通块素材。
