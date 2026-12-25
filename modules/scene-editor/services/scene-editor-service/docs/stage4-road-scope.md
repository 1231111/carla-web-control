# 阶段4道路事实与最小落点（实施前登记）

基线 `590f964`，2026-12-22。只读检查源码并运行既有锁定roadgen、现有回归及隔离输入探针；此文件不是阶段4完成报告。本子任务尚未修改产品代码，不增加/删除模板，不开展任意手绘，不改Web/runtime/共享运行计划真源。未访问现场服务或CARLA，productionAccepted=false。

最高约束为根PRODUCT_SPEC §78.15及production-completion-program.md阶段4。六模板已有实现不能重复开发；标准文件、工具复读、原生世界语义与实际物理各自判定。

## 事实与证据

锁定工具目录 `C:/Users/abc/.codex/scene-authoring-program/tools/roadgen-0.47.3-dev.3`。证据脚本与结果为 `docs/evidence/production-completion/stage4/road-facts.py/.json`，实际原件保存在主仓外 `C:/Users/abc/.codex/scene-authoring-program/stage4-road-facts-pt5nmlu0`。每模板真实生成两次，第二次在实际基础道路上附一个明确位姿信号，三行车道/方向、1米路肩、1.5米人行道、虚线。未伪造引擎或建第二道路库。

| 能力 | 已有实现与位置 | 实物结果及缺口 |
|---|---|---|
| 六模板目录 | `api/app/road_routes.py:_templates:54`；`schemas.py:RoadParameters:57`；`tools/roadgen/generate.py:build_network:14` | straight/curve/cross/t-junction/roundabout/merge全部生成、完整ASAM1.6.1、几何、拓扑、材料、信号位姿校验通过。原始1.7和受限1.6独立SHA均保留。|
| 左/直/右连接 | `tools/roadgen/generate.py:47`两两双向connect；`roadgen_validate.py:_topology:162`及`_template:228`独立核对道路/车道端点、方向和全量模板连接 | 三车道十字路口36条机动车连接=左12/直12/右12；丁字18=左6/直6/右6；环岛36、匝道6。不需要再补新版左转生成器；需补独立按转角分类及篡改回归，不能只看总数量。|
| 标线/路肩/人行道 | `generate.py:19–34`；`roadgen_geometry.py:Road:174/207`；`roadgen_validate.py:_template:252` | 基础道路均实际含driving×3、shoulder、sidewalk；机动车道标线为broken。solid/broken/none范围已有schema及校验。人行道连接实物存在，路肩不作为可驾驶连接。不能将断面/预览通过当CARLA网格/碰撞已验。|
| 道路信号位姿 | `roadgen_engine.py:_append_signals:41`、`_convert:64`；`roadgen_validate.py:_signals:298` | 六模板均能写dynamic signal、道路s/t/hOffset及positionInertial，预览与原始位姿一致；信号位置越界/不一致有拒绝。当前仅Pose，无控制车道、灯组或灯相位语义；converter:57明确不猜validity。道路信号记录不等于原生灯Actor/运行灯态，更不能以TrafficLightStateAction发往未生成灯。|
| 外部XODR | `road_routes.py:_prepare:85`导入/保存/导出；`roadgen_validate.py:parse:60/inspect_xodr:331`；`roadgen_geometry.py:Road:174` | 已有UTF8/2MiB/节点深度/有限值/DTD实体拒绝、锁定完整XSD、平面恒宽受限几何、拓扑/方向/材料/信号校验。独立中文CRLF/BOM原件字节保真已有回归；探针损坏道路长度被明确拒绝。超出子集的外部文件拒绝，不删掉内容后成功。|
| 分段μ道路制作 | `roadgen_validate.py:friction_profiles:102/_check_friction:128`；`road_friction.py:actual_surface:11/derive_surface:36`；`road_routes.py:derive-friction:246` | XODR所有driving车道有匹配半开区间material，重叠/越界/缺道路拒绝；材料派生只改材料并新SHA，保留非材料/注释/PI及原件。当前实物分段0–10=.8/10–30=.3/30–120=.8通过道路校验。|
| 场景导出 | `authoritative_export.py:ExportLibrary.resolve:107/169`先权威读回道路并inspect；`xosc_export.py:_document:159`无条件拒绝非空segments | 六模板无segments均能导出含真实XODR原件ZIP及通过XOSC完整XSD。**均匀道路经actual_surface读回也产生显式[0,120,.8]，随后场景导出被unsupported_friction_segments拒绝**；真正变化分段也同样拒绝。不是生成/存储失败，是语义支持域与实际读取表达冲突。|
| 正式运行材料 | `authoring_run_contract.py:verify_plan:128/134`及机械快照的uniformRoadMu:true和not segments | 阶段3仅均匀μ，所有非空segments都挡，连完整均匀分段表达也挡。实际位置对应road/s与轮胎等效切换/原值恢复/回执需要root在唯一运行时实现；本子任务不以删拒绝或OSC全局摩擦值代替。|

实际生成及二次导出约5.1–5.8秒/模板（包含两次工具启动与独立校验），只作本机离线基线。六模板XODR导出响应逐字节等于被核验原件，场景ZIP携带原件，不重写材料或信号。

## 新复现缺陷与遗留旁路

**S4-R01 均匀材料读回/导出冲突**：上述road-facts.json含 `uniformLoaded` 和 `varyingSurface`；均匀[0,120,.8]与变化三段都能通过inspect，export_bundle均返回`unsupported_friction_segments`，documentPath=`road.segments`。不得删除用户显式分段或改hash来隐瞒。应按root冻结的正式支持域分别核对全覆盖/均匀表达和真正分段；分段在XODR material保持真实语义，OSC RoadCondition明确仍为用户有来源的无量纲缩放，不能把μ转成全局scale冒充各位置材料。

**S4-R02 旧兼容校验/生成链未复用新真源**：`main.py:178/183`的`scene-pipeline/road-templates`与`generate-road`仍使用`road_templates.py`三模板，cross仅8条直/右连接且note明确左转未做；新版六模板已有完整左转，两者不能混称。`pipeline.py:validate_xodr:197`调用旧`road_templates.py:validate_road_xodr:177`局部结构校验而非新完整XSD。独立 `legacy-validator-repro.json` 实证：NaN道路长度、同时有width与不受支持border的外部原件均被旧链passed=true，新inspect分别以非有限字段/不支持border拒绝。兼容入口必须明确真实级别或收口同一受支持真源；不能继续把旧passed当标准通过。该修正涉及`main.py/pipeline.py/road_templates.py`，超原分配roadgen文件须root明确登记后实施，不能擅改旧契约输出形状。

**S4-R03 roadgen状态仍仅文件准入**：`tool_routes.py:_roadgen_status:39`核对已锁wheel/WASM/XSD摘要及shutil.which(node)后直接ready。探针把which返回不存在路径，仍ready，证明没有实际执行版本/可用性探针。`runner.cjs:main:19`真实生成会校版本，但工具工作台ready提前宣称。若纳入本阶段，应复用阶段2有界异步工具进程并保留原输入/单槽/预算；不增部署确认。

**S4-R04 道路子进程仍为旧同步适配**：`roadgen_engine.py:_run:89/104`使用subprocess.run，stderr PIPE无流式上限，TimeoutExpired只由subprocess杀父；`road_routes.py:execute:249`用to_thread隔离事件循环，HTTP15秒超时不会取消最长90秒的工具线程，槽虽仍持有但无显式作业查询/取消。阶段2新增tool_process可复用，不应再写另一套进程树封装。本次只登记事实，若修需root冻结如何保持既有roads HTTP契约及全局单槽（不扩队列/限额）。

## 建议最小落点（待root冻结）

1. 保留六模板、尺寸、车道数、标线、人行道/路肩、signals Pose契约；只补实物回读和独立oracle回归：`api/test_roadgen_engine.py`、`test_road_routes.py`、新`test_stage4_roads.py`。道路原文及原/规范化两个SHA分别保留。
2. root先冻结分段μ支持域与唯一运行时原生roadId/s回读、等效下发/恢复及逐步回执。获准后本子任务改`api/app/xosc_export.py:_document/export_bundle`与相关`authoring_import.py`（导出闭包复读要求）及`test_xosc_semantics/test_authoritative_export`：原件材料/引用一致才放行；ZIP真实含XODR，保留OSC无量纲缩放与接触μ/等效的分级。不改共享schema/plan快照真源。
3. 信号只承诺已有真实XODR位姿；灯Actor映射/相位需root给出可证原生支持后才补字段，不猜控制车道和默认灯色，不把XSD通过说成动态灯控通过。
4. S4-R02兼容链与S4-R03/R04工具真探针/进程归属是同类缺陷建议root登记最小修正清单，再明确分配。不要新增第三生成器或宽松validator。

现有道路/相关导出基线122项通过，2条既有依赖弃用警告；`road-baseline-tests.txt`保留完整命令结果。运行命令：在module/api下设置SCENE_EDITOR_ROADGEN_HOME为上述安装目录，用module/.venv Python执行pytest `test_roadgen_engine.py test_road_routes.py test_road_friction.py test_road_templates.py test_xosc_semantics.py -q`。此基线全绿不覆盖上述新增失败probe；缺陷原件与输出分别保存，不能据此宣称阶段4或真机已完成。

## root冻结后的必要加法登记

- S4-D04旧兼容入口：root明确保留三模板生成字节、合同与下载，summary原validation.passed只代表legacy-structural并新增standardValidation实际结果。validate-xodr顶层passed由完整validator真实结果决定，旧局部诊断放legacyStructuralValidation；NaN/border不能再返回成功。`main.py`仅新增下载响应的校验级别与标准结果头，不更换旧产物或补造左转。test_contracts/road_templates/scene_editor_service按这个语义迁移，固定cross原SHA不变。
- S4-D05原工具owner复用：roadgen_engine使用stage2 tool_process，不再subprocess.run；runner.cjs固定--probe/--generate及服务端锁定目录，stdin禁用，几何参数只由独占cwd的parameters.json读取且64KiB不变。真实加载同一锁定Pyodide/WASM/wheel并读版本，生成时复用同一次加载做版本准入，不再启动两次WASM。绝对Node24路径及实际EXE、发布runner/generate/lock、全部安装锁定文件前后SHA核验。
- S4-D06 tool_process最小加法：run_process增加可选env参数，默认None保持已有调用；参数有限字符串校验并在worker前复制，Popen同Windows Job/suspended流程及POSIX group原样采用该env。Roadgen仅传服务端白名单PATH/SystemRoot/TEMP/TMP/TMPDIR，剥离NODE_OPTIONS/NODE_PATH预加载，不能来自客户端。新增实际Unicode环境/父环境不变及无效env不启动测试，不输出敏感环境值。
- S4-D07 期限与所有权：道路总事务≤15秒、单槽固定1；执行预算先扣既有owner五秒回收窗口，HTTP正文接收也占同期限。probe与生成共享槽，不加queue。run_process前登记cleanup未知；HTTP断连/重复cancel只传Event，shield同一内部owner到进程树及验证线程真正结束。cleanup未知保留原目录、证据及槽，HTTP503带toolCleanup；未确认不能临时目录自动删除或放槽。纯验证可能延迟响应但不开放新槽、不返回超时成功、不留后台90秒世界外写者。

原subprocess.run两个mock测试迁移至新的run_process异步边界，仍核拒绝非零/超时目录清理与不重试；busy路由mock改async接受固定timeout/cancel_event。曾试图保留旧mock的运行时patch检测/TypeError重调被root拒绝，已完整删除；当前产品没有测试检测、第二执行路径或重发。此修正明确改变调用边界，不能靠旧mock不执行真owner来证明新回收链。
