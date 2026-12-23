# 阶段1：实际基线复核

起始2026-12-24：工作区干净，master=6256cc0。git fetch origin master后remote仍为e6fed68，HEAD包含该提交且领先3项本会话修复，无远端待合并提交。未使用旧审计代替本轮取证。

| 检查 | 本轮实际结果 |
|---|---|
| e6fed68建模发布 | 源码已使用平台唯一资产服务，先上传GLB/完整ZIP并读字节，登记后按精确版本独立GET；不再本地published目录代替 |
| 审核完整性 | 回执绑定源/每个交付成员/ZIP摘要；本轮实际Blender、篡改源、删GLB、权限/CAS/恢复及平台边界相关23测试通过 |
| 场景/任务绑定 | 现实现真实CAS保存/发布/读回/任务候选冻结，有持久相位；未映射候选executable=false，不能视为正式Run可执行 |
| 远端基线平台复验 | 将e6fed68源码解压仓外，同环境相关3文件58通过、82子断言 |
| 当前平台回归 | 起始50通过/10失败/79子断言；共享夹具错把actor-frame作为bundle的asset-frame；修正夹具后发现正式计划省略null导致包碰撞声明比较失败。已做schema规范化修复，相关4文件70通过/99子断言，未降低几何/摘要校验 |
| 当前运行时 | content_packs/qualification30通过；原长负载用例可能先返回pending，改为仅GET原command ID等终态，禁止重发 |
| 内容包构建 | CLI的BuildError导入不存在；5工具测试缺digest/profile_blockers；API测试导入错模块导致收集失败。有效候选回执缺kind，plan读取kind会失败；execute_build无条件BLOCKED；尚无真实工具执行链 |
| 原生登记 | 现有ActorAsset carlaContent可持久化；资格HTTP仅接受runtime原回执ID，不信浏览器自报通过；候选蓝图null与原生包需建立明确版本交接，目前缺正常产品路径 |
| 场景剧本 | 当前有route、time/distance/speed触发及7行为，不含场景级模板、停止线/信号控制/评价引用；不具备用户冻结的剧本中心布局和两个正式实例 |
| 实际部署 | 8000和8010是此前独立制品，8001进程仍持有早先backend目录；当前源码内容包修复未部署。需同版发布，不能以仓库代码替代现场 |
| 实际现场 | 平台health200、CARLA连接idle、run=null，资产0、草稿0；不构成业务闭环证明，具体进程/路径见baseline-live.json |
| 构建机 | 本机D:/carla和D:/UnrealEngine5_carla不存在；本机Shipping存在。尚无云机连接配置，已问连接方式；远端Content/UE5.8.4/3e446dd2b/磁盘未查证，不能写成远端缺失 |

阶段1完成的是实测复核和断点定位；资产阶段、CARLA及全链均未因此放行。V1.2.74冻结本轮任务、范围和六阶段门禁。接下来先收敛真实资产登记及失败路径，并修复阻断后续的内容包合同与执行器，不部署假成功。
