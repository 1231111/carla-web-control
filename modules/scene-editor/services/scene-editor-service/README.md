# aw-hil 场景编辑器

本目录是独立安装和交付边界。编辑器维护画布与离线生成工具，主平台持有唯一的场景库、版本、权限和运行记录，仿真网关独占世界控制权。部署阶段保持 `productionAccepted=false`。

建模脚本、Blender 插件、草稿持久化及 UE/CARLA 离线候选核验的交付要求见 [建模部署边界](docs/modeling-deployment.md)。当前核准 Blender 执行锁适用于 Windows；Linux 容器的真实建模执行尚未核准。

[本阶段验证](docs/isolation-verification.md) · [地图与 Actor 制作路线](docs/asset-workflow.md) · [接口契约](contracts/API.md) · [使用流程](docs/user-guide.md) · [阶段 8 报告](docs/stage8.md)

## 主平台打开新版编辑器

独立服务启动后，访问服务根地址会进入 `/compose` 新编排页。主平台的“场景编辑”只跳转到本模块，不再在未配置时展示旧工作站。主平台开发环境将 `apps/sim-workstation/.env.example` 中的编辑器地址复制到同目录 `.env.local`；静态部署则在构建时注入实际公开地址 `VITE_SCENE_EDITOR_URL`。修改开发配置后需重载 Vite。

从场景库传入的 `scenarioId` 和可选 `versionId` 会交给现有主平台读回链；没有编号时新建空白场景，编号无效或读取失败会显示原因。旧主站页面仍在 `/scenario-editor/legacy`，模块旧画布只在 `/canvas-legacy`。正式入口不会选择这些旧页面作为替代。用户先在主平台登录，平台用 Redis 的 15 天会话检查登录态；进入此模块通过 Redis 单次、短期、限目标的 SSO code。目标服务每次保护请求均回平台核验当前角色和父会话。直接打开时仍可用既有用户编号/运行凭据登录，由平台换发 Redis 场景会话；凭据不由编辑器保存。模块保持独立进程和单独启动入口，主平台网页不负责启动或停止它；本机根目录 `start_all.bat` 可统一拉起该独立服务，并在前端构建缺失或源码变化时自动构建。`start_all.bat --rebuild-scene-editor` 强制重建前端，`start_all.bat --check` 仅检查现有服务。

## 从源码安装

使用带 venv 和 pip 的 Python 3.12、Node.js 24、npm 11。从本目录运行。Windows 可将 `python` 换成 `py -3.12`。安装需访问已批准的 npm 和 Python 软件源，或事先备齐相应缓存和轮包。

```sh
python tools/editor.py install --dev
python tools/editor.py test
python tools/editor.py build
```

工具在当前模块内创建 `.venv`，使用 `api/requirements-dev.lock` 引用的运行锁和 `web/package-lock.json`。先核对 `vendor/` 中的 SHA-256 与 npm 锁完整性，再执行 `npm ci`。全套测试包含 web 的 Vitest 和 API 与模块 tests 的 pytest，保留历史失败。构建先做 TypeScript 检查，再生成 `web/dist`。任一命令失败应停止发布。依赖升级时单独审核锁文件和来源，日常构建只消费 vendor 制品，不运行需要外部源码的 `tools/build-foundation.py`。

## 地址和身份

| 配置 | 生效位置 | 用途 |
| --- | --- | --- |
| `VITE_PLATFORM_WEB_URL` | 开发启动或静态构建前 | 主平台公开 HTTP(S) 源地址，供 `/workstation` 跳转到固定的 `/scenario-editor/legacy`，保留查询和锚点。缺失或无效时显示提示。 |
| `VITE_SCENE_EDITOR_URL` | 主平台前端构建 | 独立编辑器公开源地址。回退主站入口时恢复原值与原主站制品。 |
| `PLATFORM_API_URL` | 编辑器进程 | 主平台 API 源地址，默认 `http://127.0.0.1:8000`，容器默认 `http://host.docker.internal:8000`。 |
| `SCENE_EDITOR_UPSTREAM_TIMEOUT` | 编辑器进程 | 上游超时，默认 15 秒。 |
| `SCENE_EDITOR_PORT` | 启动脚本或 Compose 主机映射 | 默认只发布到本机 `127.0.0.1:8010`。 |
| `VITE_SCENE_EDITOR_SERVICE_URL` | Vite 开发与预览 | 代理到独立编辑器，默认 `http://127.0.0.1:8010`。 |

开发时可在 `web/` 单独执行 `npm run dev`（5174）或 `npm run preview`（4174）。开发网仅在受控环境中开放。公开地址不携带口令、令牌或密钥。

配置既有 HTTPS 入口，把独立域名根路径指向 8010。鉴权层先验证身份，剥离客户端自报的 `X-AW-User`，按平台既有机制注入受信身份并传递授权信息。拒绝未授权的保存与执行，禁止匿名管理员回退。现有网关转发场景请求，身份和权限的最终判定由平台完成。不要把端口直接暴露给未受信客户端。上游不可用时场景请求返回 502，画布仍可打开。

## 启动、检查与停止

安装和构建完成后，按系统选择一条前台命令。

```sh
sh deploy/start_scene_editor.sh
```
```powershell
.\deploy\start_scene_editor.bat
```

启动脚本用模块的 Python 环境运行 `app.site:app`，自动设置 `SCENE_EDITOR_STATIC_DIR` 指向同版本的 `web/dist`。8010 同进程服务静态文件和 API，不依赖 Vite。按 Ctrl+C 正常停止，受托管环境用原进程管理器停止该实例，确认进程退出后再切换版本。开发仅需 API 时可按 [API 说明](api/README.md) 启动 `app.main:app`。

核查 `/health` 和 `/api/v1/scene-editor/contract` 返回 JSON，`/`、`/pipeline`、`/workstation` 返回页面，未知 `/api/v1/missing` 返回 404。健康检查只证明网关响应，平台可达性需另用已授权身份读场景列表。验证旧编辑器跳转、上游错误和停止行为，保留日志。

从源码包使用容器时，在本目录运行以下命令。构建上下文仅含本模块选定文件。容器使用非 root 用户、只读根文件系统和临时目录。Linux 下若主平台只监听回环地址，需将上游改为容器有权访问的内部服务地址。

```sh
docker compose -f deploy/docker-compose.yml config --quiet
docker compose -f deploy/docker-compose.yml up --build -d
docker compose -f deploy/docker-compose.yml ps
docker compose -f deploy/docker-compose.yml down
```

## 打包、验证和回退

在受控构建目录分别生成源码包和运行包。运行包需要当前源码生成的 `web/dist`。两份 ZIP 均附带 `.sha256` 和 `.files.json`，包内包含相同的文件清单 `MANIFEST.json`。运行包包含 API、运行依赖锁、静态资源、资产许可、vendor 制品及来源、启动和校验工具。源码包还可独立重建。包内不含已安装依赖、现场数据和部署凭据。

```sh
python tools/editor.py pack-source releases/editor-source.zip
python tools/editor.py pack-runtime releases/editor-runtime.zip
```

在部署机使用已信任的工具副本，预先把受信发布记录中的 SHA-256 放到环境变量 `DIGEST`。以下示例使用 POSIX shell。与包同来源的校验值可检测传输损坏，不能代替来源认证。

```sh
python tools/editor.py verify releases/editor-runtime.zip --sha256 "$DIGEST"
python tools/editor.py extract releases/editor-runtime.zip releases/v2 --sha256 "$DIGEST"
python releases/v2/tools/editor.py install
python tools/editor.py verify releases/v2
```

运行包的安装只需 Python。提取操作拒绝已存在目标、路径越界、大小写冲突、链接和摘要错误。先校验再原子切换到新的版本目录。目录验证覆盖清单文件，独立生成的虚拟环境另由 pip 校验。不要在原目录覆盖安装。安装过程依赖软件源，校验和提取可离线完成。

保留上一版目录及其依赖和入口配置。假定 `v1` 为先前已校验且已安装的运行包，首次接管时记录它。下列切换和回滚命令分步执行，单人串行维护状态目录。启动前先正常停止旧进程并确认监听端口已释放。

```sh
python tools/editor.py activate releases/v1 --state releases/state
python tools/editor.py activate releases/v2 --state releases/state
sh deploy/start_scene_editor.sh releases/v2
```

按上文复验。回退时停止新实例，执行以下两步，恢复相应 HTTPS 路由及原主平台入口配置，重新检查页面、身份、契约和场景读取。Windows 使用相同参数调用 bat。保存原包、清单、切换前后的 `active.json`、测试和启动日志。无需迁移或回写场景库。

```sh
python tools/editor.py rollback --state releases/state
sh deploy/start_scene_editor.sh releases/v1
```

`activate` 和 `rollback` 只更新选中的版本记录，启动时显式传入输出中的 `selected` 目录。回退前核对上版清单摘要和所有列明文件，验证失败时保持原记录。旧版若在模块拆分前发布，需改用原有独立保存的旧部署制品及原启动方式。

跨版本新增工具后，新包仍要求当前完整工具清单。历史版须先经其已验收校验器完成初次activate并在active.json锁定清单SHA；新版rollback只对这个已锁定历史目录逐文件重验，不拿新版新增文件要求旧版。历史清单/文件有任何变动均拒绝，指针不变；不能给未曾登记的缺件新包套用历史模式，也不回退平台权威资产/场景存储。

## 功能边界

正式制作场景验证器已随源码包和运行包交付：`tools/carla_import_verify.py` 使用平台 HTTP 的已冻结任务/正式 Run/唯一租约链，不能用离线 ZIP 或直连 CARLA 代替。独立命令、原 ID 未知结果对账和逐项报告说明见 [使用流程](docs/user-guide.md)。隔离协议测试不代表真机或生产验收。

- 新版制作入口为 `/compose`，道路制作为 `/roads`，真实模型制作与登记为 `/assets`，工具状态为 `/tools`。保存草稿后须明确发布不可变版本，导出只能选择主平台精确版本，当前未保存修改不包含在旧版本中。页面可用不代表现场8010已升级；部署状态以阶段7回执为准。
- 标准导出使用可执行初速、路线、受支持的触发/动作和环境字段，并包含道路、资产/版本、坐标及动力学证据闭包。缺目录或不支持语义整单拒绝；结构/XSD/esmini/ScenarioRunner分级展示。离线通过不证明CARLA世界加载、蓝图创建或物理接触生效。
- 资产须有真实原件、来源、许可证、坐标和精确版本。Blender自动检查、人工质量审核、CARLA原生绑定分别判定；没有人工批准和原生绑定不能正式运行。未支持蓝图可登记待接入候选，不套用其他车型档案。四项封存动力学保持只读/未接入，路面μ是等效轮胎倍率。
- 部署默认不配置 `ESMINI_BIN`。离线工具须按固定版本安装、文件摘要与真实探针准入，再从权威场景版本提交异步作业；旧直接ScenarioRunner命令入口无论是否配置环境变量都返回blocked，正式执行由平台和唯一运行时租约完成。
- roadgen 六模板制作已接入 `/roads`，使用官方 Windows/Pyodide 实物版本 `0.47.3-dev.3`，原始 1.7 与规范化 1.6 原件及摘要分别保留。首次安装工具见下方；Blender模型制作与人工审核软件链已独立验证，真实原生导入/物理仍待验。独立部署验证不涉及集群性能和生产验收。

### 道路制作工具

打开 `/roads`，在“道路参数”中选择直路、弯路、十字路口、丁字路口、环岛或匝道并入，调整对应长度、半径、车道数和宽度。参数变化会重新调用 roadgen，待“几何校验通过”后点击“查看路网”。可拖动蓝色控制点调整模板尺寸，滚轮缩放，拖动空白旋转视角。生成结果可导出 OpenDRIVE，或交接至“用于场景编排”。当前支持模板参数编辑，尚未实现任意手绘路网。

若提示道路服务不可用，先确认独立场景 API 已启动，再点击“重新连接道路服务”。仅启动 Vite 页面不会启动 API。通过 `tools/configure.py --roadgen-home <绝对路径>` 保存的本机工具配置会在 API 下次启动时读取，配置文件不进入发布包。

工具运行目录必须在模块源码/制品之外，Node.js 24 在 PATH 中。先执行安装，再设置运行环境，生成/导入/导出前都会核验实际工具与 ASAM XSD。无需另启道路服务。

```powershell
py -3.12 tools/roadgen/install.py --home C:/aw-hil-tools/roadgen-0.47.3-dev.3
$env:SCENE_EDITOR_ROADGEN_HOME='C:/aw-hil-tools/roadgen-0.47.3-dev.3'
deploy/start_scene_editor.bat
```

离线安装可追加 `--cache <目录> --offline`，缓存需有 `wheel/`、`xsd/` 及已预热的 npm 缓存。安装不会修改系统环境，不下载来源不明文件；文件长度或摘要不一致即失败。ASAM 条款与上游文件头保留，安装所需的官方地址、提交及摘要在 `tools/roadgen/upstream-lock.json`。

容器部署将已安装工具目录以只读卷挂至 `/var/lib/aw-hil/roadgen`。设置 `SCENE_EDITOR_ROADGEN_HOME_HOST` 为宿主安装目录，容器使用 Node 24；本轮没有可用 Docker 引擎，镜像实际构建/启动仍待验。缺工具明确返回 501。主平台写入需由可信认证入口注入身份，浏览器不会自报管理员身份。

## 开源工具工作台

打开 /tools 可核查四个工具的本机状态并进入制作操作。roadgen 由现有锁定的 Pyodide 发行包生成 OpenDRIVE；Blender 制作复用下文的审核配置、完整包与资产登记流程。旧 `/tools/blender/convert` 通用转换原型返回 `410 unsupported`，避免绕过审核配置或丢失完整制作包。scenariogeneration 状态用于标准文件生成，esmini 只在显式配置后参与离线校验。

工具安装在模块目录之外。Blender 安装目录必须使用官方 ZIP，安装脚本会核对大小、SHA-256、压缩包路径和版本。

Windows 示例

py -3.12 tools/blender/install.py --home C:/aw-hil-tools/blender-4.5.18
py -3.12 tools/roadgen/install.py --home C:/aw-hil-tools/roadgen-0.47.3-dev.3 --cache C:/aw-hil-cache/roadgen --offline
py -3.12 tools/configure.py --blender C:/aw-hil-tools/blender-4.5.18/blender.exe --roadgen-home C:/aw-hil-tools/roadgen-0.47.3-dev.3

也可以由进程管理器直接注入 SCENE_EDITOR_BLENDER 和 SCENE_EDITOR_ROADGEN_HOME。未配置的工具显示未配置，制作返回明确错误。浏览器会校验完整候选包、释放旧预览；登记复用主平台原件、完整包及精确资产版本的保存与独立读回，失败结果不会自动重试。

道路制作页的已校验结果可以临时交接到 /compose，编排画布会按真实车道边缘绘制路网并在平台原件再次读回一致时写入文档道路引用。临时交接不建立第二个场景库。CARLA 地图加载、蓝图生成、碰撞和动态行为仍需单独验证。

### Blender 资产制作

资产库的“Blender制作”入口选择已部署审核配置、上传匹配摘要的 GLB/FBX，并真实运行无头制作。检查通过后显示候选模型和报告，复用登记表单补中文名、资产编号及待引擎核验的蓝图标识。制作资料（来源许可、尺寸、碰撞等）与包绑定，不能随意改成与报告矛盾的值。候选 GLB、FBX、制作清单、报告 ZIP 都保存在平台唯一资产存储，登记后可按精确版本独立读回；不会另建编辑器资产库。

Windows 需先在源码/制品外安装官方便携版 `4.5.18 LTS`，核对 `tools/blender/blender-lock.json` 中官方 ZIP/EXE 摘要，不修改系统 PATH。启动前为当前进程设置：

```powershell
$env:SCENE_EDITOR_BLENDER='C:/aw-hil-tools/blender-4.5.18-windows-x64/blender.exe'
deploy/start_scene_editor.bat
```

审核配置为 `tools/blender/profiles/*.json`，锁定原件摘要、许可和实际部件/轴/枢轴映射；上传任意模型不能绕过缺件校验。车辆四轮/转向/门/盖、行人蒙皮骨骼、交通灯三色件分别实际试转/恢复或亮灭，再导出两格式并独立复读。CLI 参数如下，输出目录必须新建且无同名产物：

```powershell
py -3.12 tools/blender/run.py --blender $env:SCENE_EDITOR_BLENDER --kind vehicle --profile tools/blender/profiles/vehicle.json --source C:/audited-models/CarConcept.glb --output C:/authoring-job/candidate.glb --report C:/authoring-job/report.json
```

HTTP 不接受客户端脚本、本地路径或 `.blend`。MakeHuman 可信制作工程的离线准备步骤单列在 preparation.py，核验固定工程/图集后去除未核实图案、保持 RGB、UV/蒙皮和其他纹理；输入不是任意上传的 `.blend`。配置锁定的已审核原件及制作产物应由部署者另外分发，新大二进制不入 Git。

完整包契约见 [Blender制作与留存](contracts/blender-authoring-v1.md)。输入上限16MiB、候选包及解压总量64MiB、单作业槽；无工具501、忙503、超时504，取消/断连回收作业后清理。平台角色服务不可用或权限不足时默认拒绝。Docker 当前为 Linux 基础镜像，不能运行 Windows 便携 EXE；未核验 Linux Blender 构建前该容器的制作能力明确未接入，不把宿主 Windows EXE 挂进去冒充可运行。

导出的 FBX 如含 `glTF_*` 补充 PBR 通道，必须按清单在 UE 材质导入阶段映射；`requiresShaderMapping=true` 是待接入标识。候选包制作、登记和只读预览不代表 CARLA 蓝图已打包、可生成 Actor 或动力学已验收。`productionAccepted=false`。

### 手动创建车辆 Actor

打开 `/assets` 点击“创建车辆”，或直接访问 `/assets?create=vehicle`。三个步骤依次填写真实 GLB 与来源许可、米制尺寸与碰撞声明、车辆动力学。动力学可以选择已有精确版本，也可按服务器能力矩阵手动设计整车、质心、动力总成、转向和四轮参数；曲线与齿比使用表格，只有明确勾选的字段写入。没有内置的真实车型参数默认值。

先保存动力学档案，再保存车辆资产并独立读回。在 `/compose` 中选择车辆点放，实例继承该资产版本的动力学引用；修改设计需先登记车辆新版本，旧版本保持原引用。原生动力学档案当前支持 Model 3、Patrol，其他蓝图不能套用这两种车型参数。四项轮胎/悬架参数只读或未接入，设计值不等于 CARLA 已生效。模型须由制作流程明确轴向、原点和米制单位，编辑器不会猜测第三方模型的物理坐标。

接口与验证边界见 [手动车辆设计](docs/manual-vehicle-authoring.md) 和 [动力学引用契约](contracts/vehicle-dynamics-v1.md)。本次隔离双服务浏览器验证不改现场 8000/8001 或 CARLA；使用现有部署流程发布同一版本的主平台与场景模块后，才能通过受信身份入口使用新字段。

## 锁定esmini离线作业（功能阶段）

使用现有Python在模块目录运行，安装目录必须在源码之外：

```powershell
python tools/esmini/install.py --home C:\aw-hil-tools\esmini-3.13.0 --archive C:\downloads\esmini-bin_Windows.zip
$env:ESMINI_BIN='C:\aw-hil-tools\esmini-3.13.0\bin\esmini.exe'
```

发行包、必需文件、版本与许可证摘要见tools/esmini/upstream-lock.json。仅当前已核Windows x86_64发行受支持；Docker/Linux不可把Windows EXE当作ready。安装器不修改PATH、不重启现场。状态ready须完整文件SHA及实际版本探针，探针实测退出码4294967295并具有精确TAG/REV，不能以退出0或文件存在代替。

POST `/api/v1/scene-export/esmini`只接权威场景/版本，202返回jobId/statusUrl/cancelUrl；GET状态URL、POST取消URL均校验同一所有者。进程内单活动槽、等待0，三部署入口显式workers=1。终态记录64条/3600秒/8MiB，未确认清理的作业不淘汰、不释放执行槽。正式Starlette静态wrapper与API运行相同生命周期协调器。

工具输出双流各512KiB、CSV/dat各8MiB、有界运行60秒；超限/超时/取消通过所属进程树回收。通过还要求锁定CSV版本、实体/时钟/有限值/起始与触发速度独立回读、达到声明时长和清理确认。退出0但产物无效仍失败。CSV路线跟踪、真实模型、物理精度不因离线播放器通过变为已验。


### 本机直开编辑器的身份与模型

直开8010可使用显式登录界面连接主平台既有用户及运行凭据。平台需已配置 `AW_HIL_RUN_IDENTITIES`，并部署 `/api/v1/scene-editor/identity/verify`；编辑器不创建账号、不默认管理员。凭据只保留在服务进程内，浏览器只持有15分钟HttpOnly、SameSite会话，每次访问复验。服务重启后重新登录，过期时保留当前页面编辑内容。每页固定草稿所属用户，另一标签页换用户或退出后会拒绝后续API请求，不能将原草稿静默提交到新身份。跨机凭据验证要求HTTPS，反向代理可用`SCENE_EDITOR_PUBLIC_ORIGIN`配置固定公开源。旧受信代理方式继续兼容。

登录页“查看车辆、行人、交通灯建模”和资产库“模型来源”展示有许可及摘要的真实网格原件；这份只读来源目录不等于主平台已登记资产，不产生场景对象或运行数据。原样预览保留源坐标，不猜米制比例、前向或CARLA蓝图。用于登记时复用原有表单，明确补充单位/尺寸、碰撞与蓝图；车辆仍需动力学档案。主入口现展示MIT授权的Rocketbox写实着装成人和本项目详细交通灯工程模型。行人保留80骨骼和7张原分辨率贴图，两张底色色图转JPEG88有损编码；交通灯尺寸来自明示工程设计。CesiumMan和Kenney旧候选仅保留来源记录，不作为最终模型；任何来源模型均未代替CARLA及生产验收。

在编排中可查看全部模型或聚焦选中模型。已有Actor显式采用同一资产的其他精确版本，保留对象编号、位姿、路线及行为，蓝图和动力学绑定整体随新版本；确认后支持撤销，不自动升级。版本变化后须重新核对模型原点、坐标和位置。



本次master合并保留两套版本化离线导出接口：`/api/v1/scene-export`沿用主线原合同；`/api/v1/scene-editor/exports`核对主平台原件、精确资产和动力学，并以真实esmini/CSV及独立验包放行完整制作包。`/api/v1/scene-import/validate`继续为离线准入，不宣称已控制CARLA。
