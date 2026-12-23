# 阶段1：权威版本导出与执行语义

日期2026-12-22；起点`9dc8200`（代码基线40cd136）。范围见`production-completion-program.md`及D01～D11。`productionAccepted=false`。

## 行为与改动

导出HTTP只接受`scenarioId/scenarioVersionId/options:{}`。服务端读取平台不可变版本，核验文档封套和兼容投影；再读取精确资产版本、实际模型/制作包字节、审核坐标、动力学精确配置与道路原件。所有读取共享原15秒预算，无重试、无第二场景库。客户端提交正文、资产目录或自报校验结论不能作为导出依据。

初速、路线、变速/停车与时间/速度/距离触发生成真实OSC1.0节点，包含等于边界；目标速度超资产能力整单拒绝。完整ASAM XSD本地校验，结构/XSD/esmini/ScenarioRunner分开报告。缺证据目录、错原件/坐标/动力学、非有限数、缺地图原件或未支持语义均明确拒绝，不以Property代替动作。

导出清单保留源场景/版本、快照与文档摘要、完整制作文档、资产目录/原件/坐标/制作包、动力学引用与配置摘要、生成器/XSD及校验结果和文件摘要。导入独立复读完整XSD、摘要闭包并重新编译核对语义；这只证明离线一致性，`authorityVerified=false/engineVerified=false`。正式运行仍须重新读取平台。

请求流式接收：导出4MiB、导入8MiB、旧XML2MiB；超限提前停止消费，不全量缓存；重复键/非有限JSON/非法UTF8拒绝。旧export URL共用权威链；旧execute HTTP旁路明确501/blocked，设置命令也不能绕过正式租约运行。

## 文件清单

- 权威与HTTP：新增`api/app/authoritative_export.py/bounded_http.py`；修改`export_routes.py/import_routes.py/main.py/export_contract.py`。
- 标准编译与导入：`xosc_export.py/xosc_validation.py/authoring_import.py`；新增完整`contracts/xosc-1.0.xsd/xosc-1.0.lock.json`。保留ASAM独立许可证头，非MPL重许可；`.gitattributes`保原件字节。
- 加法契约：`schemas.py/documents.py`、Web`assetTypes.ts/sceneDocument.ts`及平台机械发布快照和manifest，详见`stage1-schema.md`。旧记录未补字段或参数；标准环境目录只在完整封套中。
- 交付资源：`tools/editor.py`强制两包包含XSD与锁；`deploy/Dockerfile/.dockerignore`补契约资源。
- 回归：新增`test_authoritative_export.py/test_bounded_http.py/test_xosc_semantics.py`，更新导出/导入/服务/契约及Web契约测试，平台`test_authoring_contract.py`。

## 验证证据

全部在`docs/evidence/production-completion/stage1/`，原失败记录保留，不修改历史判据。

| 范围 | 实测 |
|---|---|
| API/工具完整回归 | 最终519通过、0跳过、2既有依赖警告；`api-final.txt`；首轮498通过后独立复审修复天气/速度/旧执行问题再完整重跑 |
| Web | 26文件378通过；`web-full.txt`，TX保护全部保留 |
| 平台相关 | 81通过；`platform-related.txt`，不是全平台通过 |
| 类型/构建 | 通过；`typecheck.txt/build.txt`；仓外输出，不覆盖现场dist，大包提示保留 |
| 机械发布 | `publish-check.txt`通过；XSD交付清单检查`package-xsd-check.txt`通过 |
| 真实平台HTTP链 | `verify-http.py/http-final.txt/http-results.json`：临时真实平台进程、唯一保存/精确版本、模型原件、编译/完整XSD/ZIP导入、草稿变化不改变旧版本源内容；未调用CARLA |
| 伪造与故障 | 客户端正文/目录拒绝、版本与hash/原件/坐标错配、上游媒体/超限/断连、非有限坐标/时长、XSD缺失/篡改、清单重算伪造、超能力速度、天气矛盾、分段μ/未映射动作拒绝；相应测试与`review-fixed.txt` |
| 独立软件复读 | 已锁scenariogeneration解析通过；只是本地独立解析，不标为esmini或ScenarioRunner |

真实HTTP仅使用程序生成三角形和明确标识的工程测试参数；测试身份仅在隔离临时平台，不证明产品认证，也不冒充车/人/灯建模样本。首次HTTP验证在环境目录新增字段同步期间缺字段失败，保留`http-first.txt`，修正测试输入后按相同判据通过。原平台全量13失败/主站3失败仍保留，未修改阈值或跳过。

## 已验与未验

EX-01/03/06本阶段软件边界关闭；EX-02仅明确支持子集闭合：车辆/行人/静物、初速/路线、变速/停车、三触发。跟车/切入/横穿/逆行/闯红灯、分段μ、无映射天气和道路状态仍拒绝，后续阶段按冻结设计补齐。内置地图无权威原件拒绝，不能输出缺件包。

本阶段新增目录的网页填写入口留到建模/前端阶段；旧画布自报正文导出不再可用，新版入口将在阶段6接统一权威版本链。工具隔离与esmini可信执行属阶段2；ScenarioRunner/CARLA/任务正式运行、实际UE资产与物理回读尚未验。没有部署8010，无新页面布局改动或截图验收，Docker实构建未验。全部软件门禁通过后本地提交并自动阶段2，不把本阶段称为终态完成。
