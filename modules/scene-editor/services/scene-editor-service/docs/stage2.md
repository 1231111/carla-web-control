# 阶段 2：roadgen 道路制作

## 完成项

新增独立道路制作服务和 `/roads` Web 页面。生成、导入、保存与导出都以真实 OpenDRIVE 原件为输入输出，页面视口从校验结果绘制道路中心线、车道边界、路面、人行道、路肩和标线。参数弹窗支持直路、弯路、十字、丁字、环岛和匝道并入，长度、半径、进口长度、车道数/宽度、路肩、人行道、标线、信号位置和默认/分段 μ 都走契约。拖动尺寸手柄只改变实际模板参数，变更后旧预览标记为过期，未重新生成不能保存或导出。

Windows 生成器使用官方 Pyodide 构建的 roadgen `0.47.3-dev.3`，不是未运行的稳定版名称。工具和 ASAM XSD 不进 Git 大文件，使用 `tools/roadgen/install.py` 按 `upstream-lock.json` 的 URL、长度和 SHA-256 安装到模块外 `SCENE_EDITOR_ROADGEN_HOME`。运行时同时核对 wheel、Pyodide/w s 文件及七份 ASAM OpenDRIVE 1.6.1 XSD。缺工具返回 501，执行槽满返回 503，超时返回 504；没有无界排队或自动重试。

roadgen 原始输出是 OpenDRIVE 1.7。服务只对已知兼容子集执行受限转换：保留原件摘要，调整元素顺序、补入显式摩擦材质及信号 `positionInertial`，产生独立的规范化 1.6 文件，再用真实 ASAM XSD 与语义校验器检查。任何不支持元素、DTD、外部实体、非有限值、重复引用、断路口/车道连接、几何不连续、车辆车道缺少左转/直行/右转路径、摩擦分段越界或弯道/匝道曲率折返都会拒绝。预览采样不改变原始 XODR。

生成/导入只返回 `storageVerified:false`。保存接口重新计算原件摘要，向平台唯一 source-file API 写入后逐字节读回，平台回执、版本、字节数和 SHA 全部匹配才返回 `storageVerified:true`。保存结果未知时返回 502 和 `outcomeUnknown:true`，不自动重发。场景编辑服务不保留第二道路库；`road.sourceFileId` 只有平台读回确认后才可绑定正式场景文档。页面明确 CARLA 加载、μ 物理生效和制动标定未验。

## 文件

模块新增 `api/app/{roadgen_engine,roadgen_geometry,roadgen_validate,road_routes}.py`、`api/test_road_routes.py`、`contracts/road-authoring-v1.md`、`tools/roadgen/{runner.cjs,generate.py,install.py,package.json,package-lock.json,upstream-lock.json}`、`web/src/{roads,RoadStudio,RoadViewport}.ts/vue` 及对应测试，接线更新 `api/app/main.py`、`api/app/site.py`、`web/src/main.ts`、兼容画布、Docker Compose 和发布打包清单。外部工具、wheel、XSD、Blender 和模型均未加入仓库。

## 验证

- API、契约、工具和真实 roadgen 联合测试 84 项通过，零跳过。新增道路 HTTP 契约 26 项，覆盖六模板目录、真实生成、XODR 1.7→1.6 摘要、外部原件字节回读、ASAM/S1 语义、断连接拒绝、身份、大小、缺工具、槽满、超时、写后未知和错误分类。
- 六模板独立实跑全部返回 HTTP 200、`validation.passed=true`：直路、弯路、十字、丁字、环岛、匝道分别生成 1、1、16、9、20、5 条道路；原件摘要见 `evidence/stage2-six-templates.txt`。该日志使用本机外部工具目录，不是 CARLA 现场加载证据。
- Web 23 项通过，类型检查和生产构建通过。构建保留 Three.js 大包体积提示，没有降分辨率、采样质量或帧率门禁。页面未在无 WebGL 环境伪造连接成功。

## 未完成和回退

路网尚未在用户 GPU/CARLA 环境加载，OpenDRIVE 的 CARLA 世界生成、信号灯 Actor、μ 等效写入/逐轮回读和制动距离标定待阶段 7。外部 XODR 只接受支持子集，其他版本需外部转换后重新审查。回退只需切换到上一版独立场景编辑制品，保留主平台原件和历史场景；不要删除已登记 source-file，也不要把 1.6 原件改写成旧兼容画布格式。productionAccepted=false。

## 同阶段复审收敛

`930c53e` 后的复审补强没有进入下一阶段。改为分别传输 WASM 几何参数与服务内摩擦/信号参数，64 KiB 输入限额不扩大；以可回读浮点格式保留 μ 精度；缺工具、版本或文件摘要错误返回 501。删除重复投影实现，沿用同一几何与信号校验。源码包和运行包均精确包含六份道路工具源码/锁，明确排除任何 node_modules。

浏览器原先发现 Vue 响应式对象克隆失败，现用独立文档控制器和最新输入代次消除。导入保留 BOM/CRLF 和严格 UTF-8，先复算原始字节摘要。保存捕获被提交的具体产物，核验回执后仅更新同一产物，迟到回执不能给新道路标记已保存。导出复算下载原字节摘要，过期或校验失败的预览不能保存。外部原件与模板制作模式分开，外部道路不显示模板手柄。虚线按实际米数切段，尺寸圆点的单击不改变参数。

收敛后后端/工具 **94 项**、Web **38 项**通过，零跳过，类型检查和构建通过；20 项引擎测试及 4 项打包测试包含其中。六个三车道模板连同路肩、人行道、μ 分段、直路 256 信号位置均经实际 roadgen、ASAM XSD 和 S1 `inspect_opendrive` 校验，摘要在 `evidence/stage2-s1-inspect.json`。含 BOM、中文与 CRLF 的 869 字节外部文件实际经 API/客户端导入及下载逐字节一致。

隔离模块服务的真实浏览器核对无错误和溢出，截图为 [道路参数](evidence/stage2-config.png)、[十字路口](evidence/stage2-cross.png)、[1280 布局](evidence/stage2-1280.png)。浏览器当次本机渲染约 27–31 帧/秒，只作编辑预览观测，不是性能门禁或招标指标。未降画质、分辨率或帧率。Docker 镜像接线更新包含 Node 24 和工具源码，但 Docker 实际构建/运行未验。
