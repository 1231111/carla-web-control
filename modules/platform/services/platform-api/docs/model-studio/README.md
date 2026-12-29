# 模型工作室（Model Studio）

「从 0 建模」的权威后端 + Blender 集成。两条路线汇聚到同一状态机与同一份不可变资产包：

- **A 路线（blender）**：Blender 真建模工作台。平台用 headless Blender 生成**空白模板**（只有坐标/命名/骨架），用户从 0 建网格/骨骼/蒙皮/动画/材质/碰撞；提交时**后端 headless 重新打开 .blend 并导出资产包**，不采信插件上报的成功状态。
- **B 路线（parametric）**：Web 参数化。参数规格 JSON 是唯一数据源，`validate_params()` 拒绝越界/未知参数（不静默截断）；生成时由后端调用 Blender headless 按模板产出 GLB/FBX/贴图/manifest。

## 代码位置

| 路径 | 说明 |
|---|---|
| `app/model_studio.py` | 状态机、参数规格、校验门禁、存储（JSON 文件 + 乐观锁 + 幂等键）、路由 |
| `tools/blender/model_studio_plugin.py` | Blender 插件（侧栏面板：保存草稿 / 提交校验 / 查看校验结果 / 返回平台） |
| `tools/blender/model_studio/template.py` | 空白模板（pedestrian/vehicle/traffic_light/building/obstacle） |
| `tools/blender/model_studio/generate.py` | 参数化生成（type+spec → 资产包 + manifest） |
| `tools/blender/model_studio/extract.py` | 后端复核（打开 .blend → 导出资产包 + manifest） |
| `tools/blender/model_studio/demo_build_pedestrian.py` | 演示：从空白模板建出带骨骼/蒙皮/行走动画/碰撞的人模型（测试用） |
| `modules/platform/modules/resource_library/tests/test_model_studio.py` | 8 个协议测试 + 4 个真实 Blender 端到端测试 |

## 状态机

```
draft → editing → submitted → validating → validation_failed → editing
                                    └→ ready_for_review → approved → published → importing → engine_verified
                                                        └→ rejected → editing              └→ import_failed
```

- 草稿可改；`submitted` 后该修订被锁定（`submittedRevision`）。
- `validation_failed` 自动退回新的草稿修订号。
- 只有 `ready_for_review` 能被签核；警告项必须由签核人在 `checks` 中显式确认（`"accepted"`）。
- 只有 `approved` 后才能 `publish`；发布生成不可变版本文件 `versions/{id}/v{n}.json`（同版本号禁止覆写）。
- `published` 才能 `bind` 到场景，且必须指定精确版本号；草稿/待签核/校验失败模型一律 409。
- `engine_verified` 只能来自真实 CARLA 回读；本机缺 UE 编辑器/导入执行器时 → `import_failed` + `import_blocked` + `missing[]`。

## 接口（`/api/v1/model-studio`，沿用平台鉴权；读=`_actor_from_request`，写=write 权限，签核=admin/operator）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/types` | 五种类型 + 每个参数的 unit/min/max/default/说明 |
| POST | `/projects` | 创建草稿 `{type,name,sourceRoute,spec?}` |
| GET | `/projects` / `/projects/{id}` | 列表 / 详情 |
| PATCH | `/projects/{id}` | 改名称/参数 `{expectedRevision,name?,spec?}` |
| POST | `/projects/{id}/open-blender` | 生成空白模板并返回启动命令（Blender 未装时 blocked 说明） |
| POST | `/projects/{id}/blender/draft` | 插件保存草稿（带 sha256；外部修改则递增 draftRevision） |
| POST | `/projects/{id}/generate` | 参数化生成（需 Blender；未装时 409 `blender_unavailable`） |
| POST | `/projects/{id}/submit` | 提交校验（blender 路线后端会 headless 重开 .blend 导出） |
| GET | `/projects/{id}/validation` | 最近一次校验报告（逐项） |
| POST | `/projects/{id}/approve` | `{decision: approved|rejected, checks?, comment?}`（驳回需理由） |
| POST | `/projects/{id}/publish` | 发布不可变版本 |
| POST | `/projects/{id}/import-carla` | 导入 CARLA（环境不足 → `import_blocked` + `missing[]`） |
| GET | `/models/published` | 已发布模型版本目录 |
| POST | `/bindings` | `{sceneId, modelId, version}` 绑定已发布版本 |
| GET | `/bindings?sceneId=` | 查询绑定 |

**所有写接口**必须带 `Idempotency-Key`（缺 → 400；同 key 同 body 返回首次结果；同 key 不同 body → 409），
除 `POST /projects`、`open-blender`、`blender/draft`、`/bindings` 外还必须带 `expectedRevision`（乐观锁，冲突 409）。

## 校验门禁（`validate_package`，硬项 → 禁止签核/发布）

`files`（齐全+sha256）· `units`(meter) · `axes`(+X/+Z) · `bounds`（尺寸与包围盒一致、原点落地）·
`mesh`（非空、无退化面）· `budget`（面数）· `materials`（贴图文件存在）· `bones`（≥8、命名唯一、父级存在）·
`skinning`（无未加权顶点）· `animations`（帧数≥4、fps>0）· `wheels`（四轮名/镜像/轴距轮距一致）·
`collision`（按类型）· `traffic_light_faces`（红黄绿可单独驱动）· `texture_size`(≤4K) · `license`（SPDX+来源）。
警告项（如车灯部件未登记、信号相位未绑定）需签核人显式确认。

## 环境与运行

```powershell
# 1) Blender 4.5.18 LTS（官方包，398 MB，有 sha256 锁）
.venv312\Scripts\python.exe modules\scene-editor\tools\blender\install.py --home D:\tools\aw-blender-4.5.18
set SCENE_EDITOR_BLENDER=D:\tools\aw-blender-4.5.18\blender.exe

# 2) 测试（20 个，其中 12 个会调用真实 Blender）
cd modules\platform\services\platform-api
python -m unittest modules.platform.modules.resource_library.tests.test_model_studio -v
```

插件安装：Blender 编辑 → 偏好设置 → 插件 → 从磁盘安装 `tools/blender/model_studio_plugin.py`，
在 3D 视图侧栏「AW-HIL」标签打开面板，填写模型项目编号（`mdl-...`）。

## 已知未验证 / 未完成

- **Web 前端页面**：本仓库还没有把参数化工作台渲染进 `modules/scene-editor/web`（Vue）的界面；参数规格、校验、整条 API 已就绪。
- **CARLA/UE 导入执行器**：本机没有 UE 编辑器，也没有自动化导入命令，所以 `import-carla` 一律返回 `import_blocked` 并列出缺失条件。
- **预览图（正/侧/俯/透视）**：`generate.py` 尚未渲染四视图截图（headless 渲染需要 GPU/EEVEE 环境）。
- `productionAccepted` 仍为 `false`：没有真实 CARLA 运行回读证据。
