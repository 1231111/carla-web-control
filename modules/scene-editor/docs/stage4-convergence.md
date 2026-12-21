# 阶段 4 收敛：Blender 制作、权威留存与真实读回

离线软件门禁通过，允许恢复阶段 5。`engineVerified=false`、`productionAccepted=false`；本阶段没有启动或控制 CARLA，不代表 UE 蓝图打包、车辆动力学、集群性能或生产验收通过。阶段4.md及早期三份错误报告只保留为历史非合格证据。

## 完成链路

Web 从已审核 profile 选择 GLB/FBX → 真实 Blender 4.5.18 LTS 无头导入 → 分件/绑骨/姿态恢复/材质与碰撞检查 → 导出 GLB、二进制 FBX、制作清单和报告 → 分别重新导入双格式核验 → 四成员候选 ZIP → 主平台原件与完整包上传并独立读回 → 版本登记 → 精确版本 GLB/ZIP 逐字节回读。两服务重启后再次读回，不在编辑器建立第二资产库。

profile 明确源摘要、作者、许可、变更、实际部件/骨骼/轴与枢轴。没有空物体或可见方块补件；盒体仅作为真实几何包围生成的 UCX 碰撞候选，不混进预览。HTTP 禁止本地路径/脚本/.blend，可信 MakeHuman 工程仅在离线、摘要锁定的准备步骤使用。缺工具、缺权限、缺件、超时、断连及交付失败均明确失败并清理资源。

| 真实样本 | 实际检查结果 |
|---|---|
| CarConcept，CC BY 4.0 | 97 网格、213347 三角面、12 骨；四轮、前轮转向、方向盘、两门、前/后盖共11项实际试转/恢复；11张原纹理和42条FBX纹理连接保留，3张受限标识图移除；方向盘/轮轴以真实轮盘面核对 |
| MakeHuman 官方系统资产，CC0 | 6 网格、29726 三角面、163 骨；全部顶点归一化权重，5个关节姿态覆盖全部网格并恢复；6张纹理。未核实衣物图案由同图集背部素布替换，保持RGB；51个访问器与meshes/nodes/skins/materials一致，配方外0像素变化，其余5张纹理原样 |
| Signalrenders EOI8 灯头，CC BY 4.0 | 7 网格、3135 三角面；三色独立发光件和ON/OFF纹理逐项亮灭/恢复，6张纹理。仅灯头，不虚构杆件；双面灯面以法线符号和正/反射线遮挡证明真实观测侧 |

出处、作者、版权、变更与限制完整保留在 profile、GLB copyright 和版本包清单/报告。Web“许可与署名”只读展示完整原文；source.origin仍为来源URL，256字上限未改变，没有截断条款。

三份锁定产物声明 `aw-hil.asset-frame/1`：GLB前+Z/上+Y/左+X、米制右手、原点保持；碰撞属于Blender前-Y/上Z/左X框架，FBX实际轴与单位独立复读。坐标元数据增强前后3份GLB逐字节不变。12项ENU四方位、八角点/碰撞中心数学检查误差小于1e-6米；这不等于CARLA位姿回读，也不能把未知第三方模型朝向猜成该框架。

## 根因与故障边界

完整包在平台单一资产存储持久化，版本包装增加可选productionBundle，ActorAsset/1领域模型不改。ZIP固定四项，严格本地头/中央目录/文件数/类型/路径/CRC/大小/SHA及报告清单交叉绑定。资产的源GLB、类型、尺寸、碰撞和许可须与包一致；更新继承旧包也先复核。缺包/坏包不能写入成功，发布后回读或清理失败为502结果未知，不删除已发布文件、不自动重发。

原实物先暴露422：官方KHR_texture_transform未实现；随后暴露索引首次读取双计费。已补通用正式扩展字段与实际primitive/变体UV引用校验，未知必需扩展仍拒绝；每个accessor先计一次、首次索引由声明覆盖、重复索引再计，4M预算未增加。再暴露15秒复合登记超时：原件和ZIP重复结构解析。现存储实例仅缓存128项成功结构描述符；每次仍真实全读磁盘并重算SHA，缺件/篡改立即失败，新进程全验。没有缓存字节/持久化结论，没有调大限额、时限或队列。

执行槽、请求/上游/作业总时限、进程树回收、普通断连/重复取消、发送失败清理及未知结果均有故障测试。操作系统无法确认子进程终止时明确失败并记录，仍被活任务使用的目录不能提前删除。

## 实证门禁

| 范围 | 结果及证据 |
|---|---|
| 独立候选树模块后端/工具全量 | 231通过、0跳过；[最终日志](evidence/stage4-candidate-api-final.txt) |
| 独立候选树Web全量、类型与构建 | 108通过、0跳过，类型/构建通过；[测试](evidence/stage4-candidate-web.txt)、[构建](evidence/stage4-candidate-build.txt)。工作区109项含1项尚未验收的S5测试，不计入S4 |
| 平台资产/缓存/完整包故障 | 65通过；[候选树日志](evidence/stage4-candidate-assets-final.txt)，含18项缓存/发布后故障与ASGI恢复 |
| 工具拒绝与FBX破坏 | 25项预期拒绝、2项FBX篡改拒绝；[错误输入](evidence/stage4-v13-negative.json)、[篡改](evidence/stage4-fbx-tamper.json) |
| 三样本真实双HTTP链 | 默认15秒未改；完整8步登记车3.668691秒、人1.646024秒、灯0.691698秒；两端重启前后24组GLB/ZIP逐字节一致、100条HTTP均200；[完整证据](evidence/stage4-http-chain.json) |
| 真实工具/坐标 | [v13摘要与检查](evidence/stage4-v13-results.json)、[方向测量](evidence/stage4-orientation.json)、[四方位数学核验](evidence/stage4-cardinal.json) |
| 真实Web全链 | 缺工具明示→真实制作→候选预览→登记→独立包回读→v2→v1→重开库下载一致→完整署名；410故障无下载；[结果](evidence/stage4-browser-results.json) |
| 主平台全量 | 878项，仍为基线13个失败断言+1个httpx2导入错误，0跳过；[日志](evidence/stage4-platform-direct-full.txt)。主前端1151项1148通过/原有3失败、类型/构建通过；[测试](evidence/stage4-platform-web-full.txt)、[构建](evidence/stage4-platform-web-build.txt) |
| 独立包/启动/回滚 | 两包逐文件验证、全新锁依赖安装及pip check通过，S3→S4→S3→S4四次实际启服；[证据](evidence/stage4-packages.json) |

S4独立候选树基于0340e35，只覆盖S4登记文件，排除尚未验收的SceneComposer.vue/sceneComposer.test.ts改动。两类模块包内完整包含13个Blender脚本/配置。源码包186文件SHA597e4776f0a90d8f92369619d24651f10ab6c144a0b2372ae668d1687a3acafa；运行包143文件SHA3acb5cce90d537e9daa246272cd507f802a6f9a0ef72330d8ca38e2d36e54082。包是代码候选的独立复验证据，本报告/后生成证据随Git另交，阶段8将按最终代码重打交付包；ZIP/工具EXE/新模型二进制不入Git。

原失败全部保留：[422](evidence/stage4-initial-422.json)、[原15秒超时](evidence/stage4-initial-timeout.json)、[校验耗时定位](evidence/stage4-validation-profile.json)、初次跨版回滚失败。中间全量有evaluation健康回执非JSON；实测urllib环回走环境代理，隔离测试/子进程设置NO_PROXY=127.0.0.1,localhost后全量恢复仅原有失败。未改测试断言、标准或全局系统代理；原[异常日志](evidence/stage4-platform-full.txt)保留，不把仅重跑成功冒充已捕获代理故障响应来源。

## 回退、改动和未验

真实回滚暴露新版COMMON错误要求旧版新增工具，已根治。新包校验/提取/首次激活仍要求当前全部工具；只有active.json先前已锁定SHA的历史目录可按旧清单全部文件复核。旧清单/任一旧文件变动拒绝且指针不变，初次旧版激活使用已验收的旧校验器。实际四次启动中平台保持同一S4进程，只有7个GET、0写入；所有临时进程正常退出，现场库未变。

准确范围见program.md：模块Blender工具9个.py/4个.json、API制作/网关及其测试、资产Web的8个源/测试文件、打包/回滚与测试、契约/说明/本报告；平台actor_assets/files/bundles、main、management_store与对应测试。没有修改Run、租约、动力学、云控、评测判定或业务闭环。新增文件/接口均在同阶段补登记，没有将未核实图案、外部任意脚本或第二数据源引入交付。

截图：[制作候选](evidence/stage4-browser-candidate-1920.png)、[登记](evidence/stage4-browser-registration-1920.png)、[重开库完整包](evidence/stage4-browser-reopened-bundle-1920.png)、[署名](evidence/stage4-browser-license-1920-top.png)、[版权限制](evidence/stage4-browser-license-1920-bottom.png)、[窄屏](evidence/stage4-browser-candidate-640.png)、[未接入](evidence/stage4-browser-unavailable-1920.png)。均为隔离真实服务，未冒充引擎画面。

未验：UE/CARLA资产打包与Actor生成/位姿/物理回读、真机兼容性、集群性能及生产安全部署。车辆FBX三种glTF补充材质通道须在UE导入端显式映射，requiresShaderMapping=true；不能把文件可复读称为UE材质已接通。后续阶段继续完成场景编排及执行契约，生产签收仍为false。
