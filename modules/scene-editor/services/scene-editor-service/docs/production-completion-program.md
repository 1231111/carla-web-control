# 场景制作功能闭环：阶段0与实施落点

2026-12-22；依据用户本轮冻结设计（阶段0–7）。实际基线 `40cd136bf11b3eda443d433795bed6de2550afb9`，fetch后本地/远程0/0，已快进核对；分支 `codex/scene-authoring-production-20261222`。`productionAccepted=false`。

保留独立模块、平台唯一场景/资产库、运行时唯一世界写者及TX-01～04。功能阶段用隔离平台与测试身份验证；8010受信部署最后实施。已有验证脚本修改、运行状态数据和暂存PDF删除不混入提交，不覆盖。

## 事实偏离登记

- D01：`schemas.py:10–13`中`aw-hil.scene-document/1`是文档schema，`scene-editor-document/1`是来源标识，保留原语义。
- D02：旧`main.py:164/168`也同步调用`pipeline.validate_xosc/execute_xosc`，60/300秒子进程最坏约360秒；阶段1收敛旧入口请求/权威边界，阶段2统一编排，不只修新接口。
- D03：现provider仅bind-existing，kernel/gate绑定当前world/ego。阶段3须同一写者内新增准备/身份交接事务，不删阻断，不增第二写者。
- D04：附件最终表含DEP-03但正文未定义；不编造标准，受信身份与同版本部署按阶段7单列。
- D05：首轮后端40失败为测试进程未设置已安装roadgen路径；保留日志，设置既有锁定工具后287/287通过，无改测试/校验。
- D06：ActorAsset禁止性能/前后轴字段，但exporter强制要求。阶段1加法可选`openScenario`目录，含来源、性能、轴几何；旧记录缺字段不增字节，不补造车型默认值。缺导出目录明确拒绝，阶段5补填写入口。
- D07：Environment只有clockTime及归一化雾，标准环境还需日期、太阳照度/方向、能见度。阶段1加可选`openScenario`精确目录及来源，旧记录无字段不增字节；缺目录拒绝导出，不预填固定日期/太阳参数。Sun.intensity单位按锁定生成库/标准为lux。前端填写在阶段6补齐。
- D08：完整XSD必须进入独立两包及容器，故阶段1同步`tools/editor.py:files`契约目录后缀白名单，新增`.xsd`，并补Dockerfile的contracts复制与其dockerignore允许项（同时补原COPY已要求的roadgen文本工具目录）；不提前纳入阶段3尚未受控的CARLA实验脚本。Docker实构建仍单独判未验。
- D09：旧导出允许内置地图仅给Town路径而不带原件，会令外部复读缺件。阶段1内置地图缺权威OpenDRIVE原件时整单409，不伪造地图文件、不新建第二道路库；有原件的OpenDRIVE导出保持。阶段4再按既有权威道路绑定补能力。OSC无量纲路面缩放与XODR材料μ各有显式来源，前者不由μ冒算。
- D10：仓库autocrlf会改变ASAM原件XSD字节，故`.gitattributes`为该原件指定`-text`，保留原许可证头和已锁SHA，不转换或修改上游schema。
- D11：阶段1独立复审实证旧`execute-xosc`仍可匿名用SCENARIO_RUNNER_CMD绕租约写世界。作为权威边界前置修正，本阶段先封此HTTP旁路返回501/blocked，不执行命令；阶段2再移除底层任意命令实现、统一离线工具编排。不得将环境命令已配置当作正式运行能力。

## 阶段0门禁与证据

目录：`docs/evidence/production-completion/stage0/`。复现均为内存ASGI/进程替身/隔离测试，无现场写入。

| 项 | 结果与证据 |
|---|---|
| EX-01/02/03 | 客户端正文200、资产字段冲突、初速/路线动作0、非有限xyz/时长结构仍过、缺完整XSD/闭包；`export-repro.py/.txt` |
| EX-04/05/06 | 工具阻塞心跳、并发槽失效、仅exit0误判、Python标esmini ready、正文全读后拒绝；`tool-repro.py/.txt` |
| RUN-01 | 创建及初始化均在租约前拒绝制作文档；`platform-related-baseline-unittest.txt` |
| DEP-01/02 | 三启动入口缺workers，环境可设3；两包缺指南验证脚本；`tool-repro.py/.txt` |
| Web | 26文件301通过；`web-baseline.txt` |
| API/工具 | 配置后287通过/2既有警告；`api-configured-baseline.txt`；首轮40失败另保留 |
| 类型/构建 | 通过；`typecheck-baseline.txt/build-baseline.txt`；构建仓外临时目录，未覆盖现场dist |
| 平台相关 | unittest 80通过；`platform-related-baseline-unittest.txt`；root venv缺pytest的首次命令不计通过 |
| 全平台 | 既有主站3项/平台13项失败仍在；未称全平台全绿 |

## 冻结实施落点

逐阶段自验、报告、提交后自动继续；清单外改动先登记。

| 阶段 | 文件/函数 | 必要验收 |
|---|---|---|
| 1 | 新`authoritative_export.py/bounded_http.py`；`export_routes/main/import_routes`；`schemas`和机械发布快照；`xosc_export/xosc_validation/authoring_import` | 权威历史版本/精确资产/道路/动力学逐项读回；拒客户端目录；真实初速/路线/动作；完整XSD与四级校验；闭包和有界正文 |
| 2 | `offline_tool_runner/pipeline/tool_routes/tool_configuration/main`及任务协调器、三启动入口 | 异步查询/取消、单槽/进程树回收、版本探针及产物复验、编辑响应测量 |
| 3 | 平台`execution_preflight/simulation_snapshot/gateway_execution`与现有运行时`execution_service/kernel/provider/mutation_gate`；`tools/editor.py/carla_import_verify.py` | 冻结闭包、同写者租约/生成/读回/执行/清理；离线故障；真机窗口另确认，未验不放行 |
| 4 | `roadgen_* /road_routes/RoadStudio/sceneComposer/SceneComposer/ActorEditorDialog` | 六模板、连接信号材料、导出回读、100Actor测量；不擅自新增任意手绘范围 |
| 5 | `blender_pipeline/blender_routes/tools/blender/*/AssetLibrary/VehicleActorDialog/assetTypes`和平台资产守卫 | 锁定Blender与有许可样本；人工审核/坐标/版本保护；1车1人1灯；引擎未接入如实标明 |
| 6 | 模块页面/样式与独立打包工具 | 中文、视口主导、紧凑列表弹窗、截图、类型构建、主仓外安装启动 |
| 7 | 现有身份/代理/部署（开工补精确落点） | 入口形态需用户决策；权限审计、同版本8010及回滚；测试身份不进产品 |

阶段0提交9dc8200，阶段1提交b865e85（API519/Web378/平台81），阶段2提交182ae91（API645、真实esmini/权威HTTP作业与取消、独立两包verify）。阶段3软件门禁通过：模块724/Web417/平台213、锁定环境运行时1130通过及1既有失败/1来源条件跳过，最终定向60、实际跨包回执互验和两包各15项正式HTTP协议测试，类型构建与机械发布通过；详见stage3-formal-run-report.md。真实资产审核缺失仍阻断，CARLA真机/物理未验；阶段4–7继续，8010仍未因此升级，productionAccepted=false。

阶段4软件门禁已通过：道路/兼容/进程专项198、材料索引146、runtime95、platform126、Web443；锁定esmini六模板+分段离线复读7/7；真实浏览器100Actor与交互保存/独立读回证据已留。support2分段μ是轮心车道投影的等效轮胎倍率，接触材料/物理精度/原生信号仍未验。报告stage4-formal-road-editor.md。阶段5继续建模资产闭环，8010与受信部署最后。
