# 阶段5 Blender 子链复验报告

2026-12-22，基线`31aabe6`，实施范围依据`stage5-implementation-scope.md`。本子链通过工具准入、真实制作、缺件拦截、包独立复读及进程所有权回归；不代表人工质量审核、平台登记或CARLA原生导入通过。`engineVerified=false`、`productionAccepted=false`保持。

## 改动与边界

| 文件/函数 | 最终行为 |
|---|---|
| `api/app/blender_pipeline.py:62 blender_executable` | 仅名义准入；绝对非链接文件、固定4.5.18 LTS/build `4b433dc91dcc`/Windows x64锁和exe SHA全部一致。缺工具、无效锁、重复JSON键或错误摘要明确未接入，不执行未知工具。 |
| 同文件`:99 _probe_owned`、`:122 blender_status` | 真跑固定`--version`，同时核版本行、build、Windows Release、退出码、两路有界输出、树清理。探针使用隔离目录，与制作共用单槽；忙碌不额外起探针。未知清理保留目录和槽。 |
| 同文件`:309 export` | 复用阶段2`tool_process.run_process`的Windows非breakaway Job/POSIX组、stdin关闭、shell=False、每路512KiB、300秒总期限、取消及进程树确认。probe计入同一总期限。原来独立Popen/taskkill及混合磁盘日志删除。报告仍须按源/profile/许可/产物逐项复验；另加各路摘要/长度/SHA/截断状态及探针/执行退出码、耗时、cleanup证据。 |
| `api/app/blender_routes.py:79 _cleanup_unknown`、`:84 _retain_directory`、`:92 create_blender_router` | `/profiles`以真实探针决定available；制作仍由工作线程执行。失败/断连/取消先等同一工作者交还所有权；线程结束却树清理未知时不删输入、不放配额，延迟回调也遵守此门禁。结构化失败新增`cleanupConfirmed`。 |
| `api/app/tool_routes.py:_blender_status`、`test_tool_routes.py` | S5-D08同类状态入口经主代理登记授权补齐，移除单独`subprocess.run`首行探针，统一调用上述真实probe；busy/未知清理沿既有列表契约显示unavailable，不再绕过配额。 |
| `api/test_blender_pipeline.py`、`test_blender_routes.py`、新增`test_blender_status.py` | 真三级子树超时回收、双流超限、取消、零退出码但无报告、丢失清理回执、即时/延迟未知目录保留、报告暂存无覆盖、复验时取消、版本/SHA/build/损坏锁/伪ready等回归。 |

未改`tools/blender`脚本、三profile、Blender锁、许可证、runtime、道路、共享契约、8010配置或平台持久化数据。`run.py`同步CLI作为被编排的后代，受外层Job/进程组统一收束；直接离线CLI不是HTTP入口。没有安装下载、服务重启、CARLA连接/世界写入或人工审批伪造。

## 当前真实执行

先重新计算已有exe及三输入SHA，均与仓库锁/profile完全一致。已有工具为`C:\Users\abc\.codex\scene-authoring-program\tools\blender-4.5.18-windows-x64\blender.exe`，96,115,160字节，SHA `8959b9801e03f57181df777b851119c82259820bc765e43754bffb0468b4254f`。真实探针确认4.5.18 LTS/build `4b433dc91dcc`，cleanupConfirmed=true。只在本次进程设置环境变量，未修改现场配置。

原件复制到隔离目录`C:\Users\abc\.codex\scene-authoring-program\production-completion-stage5-blender-20261222T100056Z\inputs`，复制前后SHA复验相同。每类独立生成`candidate.glb`、`candidate.fbx`、`candidate.manifest.json`、`report.json`和`candidate.zip`。Blender独立重导入GLB/FBX校验分件/骨架或灯态、UV/材质贴图、尺寸、坐标与UCX盒碰撞；包再检查固定四成员、解压限额、CRC、长度及SHA，最后用`candidate_bundle`独立重读。

| 类型/源SHA | 实测网格/三角面 | ZIP字节 | ZIP SHA-256 |
|---|---:|---:|---|
| CarConcept车辆 `c2720980…8966b` | 97 / 213347 | 19238367 | `a23aafdb9fdb23108635c56fb650ef3c5964dae5d7a5b5cfe008c8079da2b795` |
| MakeHuman行人 `0de6587a…b46b7` | 6 / 29726 | 26299809 | `29bbf9a61fb4fe856d9f756da2f5b45ee6ff3dc157f638b6fbeb802a0f934a59` |
| Signalrenders交通灯 `a86d844e…bb592` | 7 / 3135 | 5678300 | `0dd5290e9aa28379c69fa20f872ed6ac4c1791de80b15d263739f58bcda37573` |

三件探针和执行均cleanupConfirmed=true，实际工具脚本与锁在最终独立复读时摘要仍一致。完整原件、报告、ZIP保留在上述仓外目录，大二进制未纳入提交。来源许可和原件/profile完整SHA见`existing-assets-inspection.json`及`real-blender-results.json`；原有CC-BY署名/商标限制、MakeHuman资产CC0和软件AGPL区别均未改。

## 当前真实负例

在同一隔离根`negative`内仅修改profile副本或输入路径，固定命令经同一进程树编排执行。18/18按预期拒绝：缺Blender、错exe SHA、错源SHA、缺许可作者、缺轮映射、空可动网格、缺UV、错行人骨数、缺行人网格、复用灯面、错灯颜色、缺坐标声明、坐标源未绑定、错单位、错左向、错原点、错FBX轴、试图覆盖既有产物。每例退出1、中文原因和分类匹配、cleanupConfirmed=true，无半份GLB/FBX/清单或工作子目录；覆盖例旧字节保持。每例profile、失败报告、双流及进程回执均保留，仓库profiles无改动。此为故障注入，不是给新profile审批。

## 验证证据

- 最终定向API回归：`blender-final-tests.txt`，182 passed、0 failed、2个既有依赖弃用警告，21.01秒（模块venv运行`pytest test_tool_routes.py test_blender_pipeline.py test_blender_status.py test_blender_routes.py test_blender_register.py test_asset_routes.py -q`）。
- 模块API全量首轮：`api-final.txt`，979 passed、0 failed、2既有警告，150.45秒；显式锁定`SCENE_EDITOR_ROADGEN_HOME`为已有`roadgen-0.47.3-dev.3`及`PYDANTIC_DISABLE_PLUGINS=__all__`，未调用CARLA。此轮进程在S5-D08修改前已加载模块；修改后以最终182项相关回归补验，不重复整轮。阶段4`module-full-road-final.txt`为837 passed/1 failed的历史输出，该64-lane失配本轮已消除，新增失败为零；不混称为主平台全量。
- `existing-blender-version.txt`、`existing-assets-inspection.json`：实施前既有工具/来源/历史报告摘要审计；不拿历史结果冒充本次执行。
- `real-blender-results.json`：本次三样真实制作、每件原件/profile/GLB/FBX/清单/报告/ZIP长度摘要、许可、尺寸碰撞、帧/PBR及实际探针/进程回执。
- `real-blender-negative-results.json`：本次18项真实负例、预期中文原因、完整过程路径和树清理证据。
- `blender-package-final-readback.json`：最终代码独立重读三包、CRC/成员SHA、原件描述符及实际工具脚本仍一致。

证据均位于`docs/evidence/production-completion/stage5/`。本子链只改Python/文档，无Web产物；总体类型检查、生产构建和平台全量回归由阶段5主报告归集，不在此宣称全平台通过。

## 未验与门禁

三件自动报告不是独立人工模型质量审核；尚未将这些新包登记到现场平台或写审核状态。UE/CARLA蓝图烘焙、PBR shader映射、原生碰撞/Physics Asset/动力学回读、真实Actor运行及用户GPU签收仍未验；FBX报告的`requiresShaderMapping=true`如实保留。当前三件只能称制作候选。正式场景门禁须由平台独立审核及原生绑定闭环控制，不能据此改`engineVerified`或`productionAccepted`。
