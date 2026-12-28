# 普通操作员业务闭环与缺口二验收

当前：普通操作员三轮真实 CARLA Run、同封存轨迹回放、回归与两阶段独立复核全部通过，**缺口二收口通过，`gap2Accepted=true`**。按依赖顺序继续缺口一；`productionAccepted=false`，未提交、未推送。机器索引见 [evidence-index.json](evidence-index.json)。

## 实现与产品流程

本轮在现有模块补齐普通操作员身份、官方场景文件导入和同封存轨迹回放，没有另建服务或平行业务模块。原管理员身份和凭据保持，Redis token 会话、owner 权限和世界唯一写者保持。补充身份使用当前 Windows 用户 DPAPI 与 ACL，仅凭据摘要进入启动环境，不设置固定密码。

普通平台用户 `06cadef7-d9c3-4ee1-99dc-3c30e00c5a56`，名称“业务闭环验收操作员”，平台角色为 **operator**。通过真实 Chromium 标准登录表单进入页面，选择真实本地 JSON 文件，读取 CARLA 原生来源，发布自己的不可变场景，检查正式资格，再冻结和启动自己的任务。没有注入浏览器 token/存储、截获改写请求或用接口调用代替页面业务步骤。账号建立、部署配置和只读归档复算另列为准备/审计证据。

官方场景 `0f8dc46c-da58-4d6f-a747-50a8edf1337a`，精确版本 `d0ea51f2-8768-4621-ad27-90f0b6e60347`。两参与者 ego/lead 均为实际原生 `vehicle.tesla.model3`；本入口明确是官方蓝图文档，不作为自制资产内容包正式生效证明。文件及规范发布文档上限4MiB，官方发布请求另有64KiB封套预算，其余配置和算法帧预算保持。读取取消、失效、地图不符和当前未支持的四车导入均阻断，不静默使用简化场景替代。

Run 完成后在页面查看评价、原件归档和回放。新增播放器放在既有 simulation 前端模块，复用同 owner、同 seal 的 manifest/8帧分页端点，只读真实原生 ENU 位姿和 OBB，不连接世界控制通道、不插值、不补帧、不创建第二份归档。明确显示二维投影、非录像/非三维地图、仅冻结参与者覆盖；原件分页和播放器游标独立。切 Run、过期定位和卸载释放请求与定时器。

## 三轮正式证据

全部固定 seed **29001**、事件宽限 **2帧**、步长 **0.05s**，OBB 膨胀 **1.0**、容差 **1e-7m**；冻结期望来源不从实收数量反推，碰撞事件来源不进入每帧必到分母。对象为 `32d2d319-813c-4f08-a5ea-de7ec3b8423b / reference-control-20261226-v1`，没有修改算法或阈值。

| 工况 | Run ID | 帧数 | 页面整体 / 场景 / 算法结论 |
| --- | --- | --- | --- |
| 静止零碰撞，目标速度0 | `79ab1942-53ae-46e6-990b-54dc0e83afaa` | 80 | passed / passed / passed |
| 已知丢失，ego全部真实回调 | `c275e34e-689f-4e37-8742-625b22e026b3` | 108 | inconclusive / blocked / inconclusive |
| 延迟1帧，ego全部真实回调 | `0077dc5e-3c65-4803-b730-837dc43fc114` | 108 | failed / failed / failed |

丢失 Run 几何观测完整、重叠0，唯一真实回调在帧 `1602340855` 被注入丢弃，missing1、已交付事件0。页面和终判均不允许按零碰撞通过；剧本规则实际为 blocked，不写成 passed 或其他结论。

迟到 Run 几何重叠0、真实事件1。原生事件帧 `1603136657` / `215498.66609230265s`，实际交付帧 `1603136658` / `215498.7160923034s`，宽限截至 `1603136659` / `215498.76609230266s`。原帧检查点为 `no-collision-observed`、`final=false`，下一帧实际接收后转 failed；withinGrace1、graceExceeded0。因原生静态接触与参与者几何分离不一致，同时保留完整性不足。原事件位于 offset103，即从1计数第104个输入帧，没有先制造最终 passed 再改判。

两故障 Run 的108个相对帧原生位姿、OBB、控制与回读数值精确相同，归一化原始事件也相同；与此前同种子静态108帧 Run 的物理对照也一致。新旧场景版本不同，仅称物理对照，不称冻结字节相同。碰撞对象 `otherActorId=0` 是地图静态接触，几何只覆盖冻结 ego/lead，不宣称全地图几何均无碰撞。

每个 Run 的不可变物理目录为 `modules/data_storage/services/archive-service/data/exam/<Run ID>/`；任务、冻结摘要、评价 revision、seal、原生帧范围、原始事件与回放路径均在 [机器索引](evidence-index.json)、[三轮独立审计](operator-three-run-independent-review.md) 及其 JSON 中。此前七类正式故障证据保留在 [缺口二原索引](../four-gaps-20261225/gap2-final/final-evidence-index.json)，没有覆盖旧 frozen/frame/seal/revision。

## 普通用户页面和可播放回放

[截图索引](browser/screenshot-index.json) 映射普通用户、Run、步骤、原帧与路径；本轮共46张页面截图、17张完整播放器截图，全部由真实浏览器现场生成。截图01–03为共同登录/身份步骤，04–05为三轮共同导入/发布资格步骤。06–12、13–19、20–27分别覆盖三轮冻结、启动、评价、归档和原件分页；28为普通用户读取管理员私有 Run 返回403，旧结果已清除。

29–32实际播放零碰撞 Run，0→11跨页播放后暂停，定位末帧79及原始帧1；33–36实际播放丢失 Run，0→10后暂停，定位 dropped 原始帧 offset103和末帧107；37–41实际播放迟到 Run，0→11后暂停，定位实际交付/翻转帧 offset104、回退到事件原始帧 offset103，再查看末帧107。暂停后515ms仍为同一原始帧。42在 late 正播放 index5 时切 Run，旧播放器数立即为0；43显示新 zero Run 首帧，492ms后仍为新 Run 原件，没有恢复旧画面。

44–46另外逐轮从0连续播放到末帧自动暂停，未通过seek代替完整播放：zero为80帧/10页，drop和late各108帧/14页；所有页offset依次为0、8、16……，覆盖全部296帧。实际页面用时分别6789ms、9289ms、8786ms，包括分页等待读取；不宣称达到无等待实时播放性能。开始/结束和逐页记录见 [continuous-playback-checks.json](browser/continuous-playback-checks.json)。

逐点 DOM 记录见 [visual-replay-observations.json](browser/visual-replay-observations.json)，播放中切换记录见 [visual-run-switch.json](browser/visual-run-switch.json)。[最终视觉独立复核](visual-playback-independent-review.md) 已逐项核对实际页面投影点、原生ID、航向、帧号、时间、事件与检查点；17份投影独立复算最大误差3.972e-15m，38页296帧与封存匹配，318份既有物理文件SHA保持。源码单测没有代替浏览器验收。

## 测试、构建与部署

| 修改/门禁范围 | 结果 |
| --- | --- |
| 身份、启动器关联认证/场景身份四组 | 67 passed、3 subtests |
| 官方发布预算与任务/权限等关联六组 | 161 passed |
| 最终仿真门禁 | 264 passed、74 subtests |
| 最终归档门禁 | 135 passed |
| 最终平台评价/任务/权限及新预算门禁 | 270 passed、34 subtests |
| 前端API、考试页、回放模型及组件联合 | 81 passed（5+48+23+5） |
| 主站类型检查与隔离生产构建 | 通过，2055模块 |

上述测试组有交集，不将67、161、270等相加。精确命令和11份锁源摘要见 [实现报告](implementation-report.md)，最终后端记录见 [backend-final-regression.json](backend-final-regression.json)。归档/平台首次因本轮运行器漏共享库 PYTHONPATH 而收集失败、未执行；仅修正运行器环境后重跑通过，初始输出另存，没有改测试断言。既有框架弃用、资源和大包构建提示保留，不为清理提示扩大范围。

仅管理服务重载至 PID38892；CARLA26184、gateway10284、archive30212、Redis24312及其余服务保持。读回世界仍 `14285400470314357154`、异步、fixedDeltaSeconds=null，无车辆/行人/传感器残留，见 [原生空闲记录](after-three-run-native-idle.json)。三轮各自 cleanup、世界设置恢复和持久 release 均已独立核验。

仓库外平台包和工作站包保存在 `C:/Users/abc/Documents/Codex/implementations/carla-web-control-20261225/business-closure-20261228/`，包摘要与逐项核对见实现报告和 [platform-package-review.json](platform-package-review.json)。现场管理进程和浏览器运行的是重载/热更新后的 checkout，不冒称已经从独立ZIP部署启动。

## 尚未闭合与风险

缺口二门禁通过后，下一项是缺口一的场景编辑器保存→发布→任务冻结→正式 Run，并验证未验证资产/未接入标线依赖的明确阻断；不能用本轮官方文件导入替代自制资产接入或内容包验证。缺口三主车自主超车两轮正例及中止、缺口四共享路口四车及异常安全处置仍未按本轮依赖顺序验收。

真实台架、感知成绩提升、内容包制作、140项动力学与目标硬件性能继续在本阶段范围外。HIL 不写成已实物验收；感知召回率约16.9%没有改算法或阈值掩盖。活动仿真进程强杀后的自动原生恢复仍未实现/验收。补充身份进程环境未用额外依赖读取验证，DPAPI跨Windows身份/跨机迁移也未验，均见身份独立审计。

四项及用户最终验收齐全前始终 `productionAccepted=false`；本轮未提交、未推送。
