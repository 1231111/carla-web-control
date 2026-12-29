# 当前源码与废弃文件清理

状态：**源码清理及静态检查已完成；全量软件回归仍有基线失败，本地旧缓存批量删除被阻断。** 用户随后明确要求提交代码，本次仅授权本地Git提交，不代表验收通过、发布或重载现场服务。`productionAccepted=false`，提交号以Git记录为准。

基线为远端master `6a36e1dd082b2f10d552a97353d07c2804f00318`。已执行fetch核对，开工HEAD一致且工作区清洁；读取根AGENTS、当前README、模块/进程/发行清单及上一阶段验证。用户明确要求清理前后端无用代码，只保留最终实现。本报告不将独立服务、历史业务版本或验收证据当作重复代码删除。

## 实际清理

共删除**126个Git跟踪文件，原文件合计20,769,618字节**。这是删除文件原大小，不是净仓库或本机释放空间；Git历史与被阻断的本机残留不包含在该数值中。[逐文件清单及基线摘要](deletions.json)可核对。

| 类别 | 删除数 | 删除依据与当前保留位置 |
| --- | ---: | --- |
| 旧构建副本 | 32 | 根`frontend/dist`11文件及`apps/sim-workstation/dist`21文件；当前源码在`apps/sim-workstation/src`、资产源在`public`，运行/发布先构建 |
| 退役前端代码、旧配置与专属测试 | 25 | 无当前生产消费者的画布、视口、旧工作站面板、占位/面包屑、旧算法整页、质量回执wrapper、直连引擎Vite配置和模型预览兼容入口 |
| 后端测试转发与fixture转发 | 68 | 根67个test转发及1个fixture转发；保留`modules/**/tests`唯一实现，消费者直接使用所属测试与fixture |
| 一次性文档生成脚本 | 1 | 无入口、测试或发行清单依赖，且硬编码本地作者路径；项目调研文档保留 |

有效行为未随旧UI测试删除：算法选择深链接入实际`AlgorithmCenterView`，定位记录不自动健康检查；质量回执恢复/漂移等断言迁到当前`DynamicsEvidence`；当前驾驶/点云渲染器与场景模型保持。旧Canvas专属固定场景/坐标测试随旧画布删除，当前SceneViewport、GLB审核和真实资产制作测试继续保留。详见[前端范围与基线取证](frontend-cleanup.json)。

后端根转发移除后，跨测试fixture改用唯一canonical来源，服务模块声明指向真实测试文件。为满足800/80，本轮实际涉及的大测试按业务合同/清理、管理模型和网关租约/传感器/WAL职责拆分；测试没有复制出第二实现。1532项前后逐case映射缺失0、新增0，见[测试身份对照](backend-case-identity.json)。不做文件I/O、只用于推导原平台目录的历史路径锚不等于存活旧源码，未为清理名称而扩大改造。

默认Vite入口仅转发到唯一`vite.platform.config.ts`，不再保留直连8001的另一个配置。模块清单去除空目录声明。根`frontend`、`backend`以及构建目录保持忽略，防止重新提交旧副本。Docker从src/public构建；工作站发行器要求当次隔离构建且拒绝checkout旧dist。

## 保留边界

- `modules/processes.json`登记的独立服务、HIL进程及各自数据归属保留。同名平台管理模块与独立运行服务职责不同。
- `cluster_runtime`公共协议库和锁定的编辑器vendor基础包仍为实际打包依赖，不能按同名或版本号删除。
- 当前使用的`app/*.py`兼容导入解析到canonical的同一模块对象，不是第二份业务实现；本轮删除的是无必要的根测试转发。未借此修改CARLA安装、选择协议或运行合同。
- 资产原件/许可证、不可变场景版本、任务冻结、历史成绩、Run封存/回放和验收证据保留。既有报告及明确历史验证脚本不冒充当前运行入口。
- 当前依赖环境、凭据与业务数据未清理；未停止、切换或重启现场8000/8001/8010及其他服务，未修改CARLA世界。

## 验证证据

各组有交集，不累加为独立总数。测试使用已有依赖，未新增产品依赖。

| 检查 | 实际结果 |
| --- | --- |
| 删除引用、800/80、公开边界、清单与发行输入 | **85个新改源码、126删除项通过**；Python存活源码扫描1221份，9个服务发行输入完整；[门禁JSON](quality-gate.json) |
| 新清理门禁负例 | **12/12通过**；覆盖Python删除导入、同名独立进程、已有fixture同对象迁移与新私有边、受保护删除、缺发行文件及缺声明入口；旧stage1工具及证据不改 |
| 主站受影响回归 | **44/44通过**，另布局12/12及代理8/8通过；范围及命令见前端记录与[独立审查](independent-review.md) |
| 主站全量 | **1234项：1205通过、29失败**；122文件中119通过、3失败；[原始Vitest JSON](frontend-tests.json) |
| 独立编辑器全量 | **59文件、980/980通过**；旧Canvas专属7项退役，现制作/资产/审核断言保留 |
| 两端类型检查与生产构建 | 通过；主站2008模块、编辑器1772模块，输出均在Temp，不发布或启动 |
| 工作站隔离发行包 | 83成员完整，退役页面chunk为0；[包检查](workstation-package.json)，SHA-256 `6252a1c38cb7bbe085bcc98c8e23569d0b794c99e6001c441136bc98f7b23942` |
| 后端测试发现 | 前后均1532，无缺失/新增case；根转发已删除 |
| 后端全量回归 | 删除前1301通过、155失败、47错误、29跳过；删除后1312通过、144失败、47错误、29跳过；同case新增failure/error为0，[逐case比较](backend-regression-comparison.json)，完整前后TXT/XML保留 |
| 既有模块边界、模块维护入口与差异检查 | `verify_module_boundaries.py`通过，受影响前端模块check通过，`git diff --check`通过（仅LF/CRLF提示） |

主站实际命令（工作目录`apps/sim-workstation`）：

```powershell
node node_modules/vitest/vitest.mjs run --maxWorkers=1 --reporter=default --reporter=json --outputFile=../../docs/verification/source-cleanup/frontend-tests.json
node node_modules/vue-tsc/bin/vue-tsc.js --noEmit
node node_modules/vite/bin/vite.js build --config vite.platform.config.ts --outDir C:/Users/abc/AppData/Local/Temp/aw-hil-source-cleanup-platform-6a36e1d
```

主站全量29项失败已独立取证：28项依赖的真实回放JSON在基线和工作区均不存在；原测试与相关实现没有本轮差异，临时取出基线重跑仍同样ENOENT。另1项原始字节哈希因Windows checkout的CRLF与Git LF不同而失败；规范化内容与基线一致，临时取出原LF基线的2项provenance测试通过。没有合成真实证据、修改哈希期待、删除失败断言或跳过这些测试。

后端隔离回归会启动测试自己的临时HTTP夹具和子进程，不是现场服务。目录均指向临时存储、执行网关不可达，未使用现场凭据。既有失败包括sensor-rest合同409、旧响应形状、归档状态和临时HTTP夹具未就绪；29项PostgreSQL测试因无专用DSN按原测试合同跳过。

后端前后均为1532项、5324个断言节点，缺失/新增均0。11项既有传感器档案测试本次从失败变为通过，未修改相应生产业务或断言，不据此声称清理修复业务；仍按夹具/运行状态波动保留限制。[后端清理记录](backend-cleanup.json)列出确切命令、运行器、模块维护和发行包证据。

构建保留既有背景图运行时解析和大chunk提示；没有据构建成功声称视觉、HIL或CARLA原生验收通过。独立编辑器输出与完整命令见`frontend-cleanup.json`，主站构建/打包记录见[root-cleanup.json](root-cleanup.json)。

## 被阻断与未完成

已先核对10个本机旧产物路径的绝对边界、无reparse链接、无当前进程依赖，并记录文件数/大小。对它们的PowerShell批量递归删除被自动审批拒绝，只返回 **blocked by policy**，未提供更具体原因。该命令未执行，未改用其他递归删除或移动方式绕过。

因此根frontend/backend的ignored旧依赖、旧Python备份、旧提交校验源码副本/ZIP、旧`.module-builds`等本机残留**仍存在**。仅32个明确列名、Git可恢复的旧构建文件已逐文件删除；本机目录清理不能据此算完成。清理前盘点见[本机清单](local-artifacts-before.json)，实际执行边界见[阻断记录](local-artifacts-result.json)。

源码清理不解决基线测试/缺取证问题，也不代替阶段一普通operator真实页面、多分辨率截图、服务加载和同种子Run对照。验证结束时完整质量门禁未绿、尚未提交；用户随后明确要求将本轮清理提交为独立可回滚的本地Git提交。该提交不改变上述失败和阻断，不推送远端、不进入下一阶段、不改`productionAccepted`。不能宣称本机已经只剩最终版本或全仓所有兼容代码均已移除。
