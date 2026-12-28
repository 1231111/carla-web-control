# 普通操作员同 Run 可播放回放独立验收

第二阶段可播放二维轨迹回放审查通过，`visualPlaybackAccepted=true`，`productionAccepted=false`。本报告只核三份普通 operator 正式 Run 的真实浏览器播放及其同源归档一致性；不回写[阶段一物理审计](operator-three-run-independent-review.md)的历史结论，不修改总体 gap2 验收索引，总门禁由主代理统一收口。

审计以实际浏览器截图、DOM、页面网络捕获及模块内已封存原件为依据。复核期间没有操作账户、浏览器、服务或 CARLA，也没有写入 frozen/frame/seal/revision；只新增本审计脚本与报告。实际页面操作和截图由主代理执行，独立复核者亲自读取12张关键图像，不以接口调用替代页面过程。

## 同三份正式 Run

平台身份 `06cadef7-d9c3-4ee1-99dc-3c30e00c5a56`，平台角色 **operator**，名称“业务闭环验收操作员”。场景 `0f8dc46c-da58-4d6f-a747-50a8edf1337a`、精确版本 `d0ea51f2-8768-4621-ad27-90f0b6e60347`、seed29001、0.05s固定步长与原报告一致。没有产生替代 Run。

| 工况 / Run ID | 首帧→末帧 | 连续读取 | 实际连续播放耗时 | 页面及封存终判 |
| --- | --- | --- | --- | --- |
| zero `79ab1942-53ae-46e6-990b-54dc0e83afaa` | 1601151919→1601151998 | 10页 / 80帧 | 6789ms，末帧自动暂停 | passed |
| drop `c275e34e-689f-4e37-8742-625b22e026b3` | 1602340752→1602340859 | 14页 / 108帧 | 9289ms，末帧自动暂停 | inconclusive；场景blocked |
| late `0077dc5e-3c65-4803-b730-837dc43fc114` | 1603136554→1603136661 | 14页 / 108帧 | 8786ms，末帧自动暂停 | failed，完整性insufficient |

原生仿真跨度分别3950/5350/5350ms；实测页面耗时包含分页等待，未将等待缩短为跳帧。44–46的连续播放均从index0点击播放至终点，不通过seek代替全程播放。每份页面响应按offset0、8、16…顺序取原件，三轮38页296帧与相应封存文件逐字段、逐文件SHA完全相等。

## 页面交互和具体判定

zero 的29/30记录首帧index0到实际播放后index11，31记录原生range End定位index79，32记录Home后下一帧index1。drop的33/34从index0到实际播放后index10，35定位真实丢失事件帧index103，36定位末帧index107。late的37/38从index0到播放后index11，39定位迟到交付/检查点转换帧index104，40回到原事件帧index103，41定位末帧index107。44–46另证三轮完整连续播放与自动暂停。

38的暂停状态在**515ms**后仍为index11、原生帧1603136565、playing=false；所有9份含afterCapture的记录均验证帧号、时刻、播放状态前后一致。42记录late在index5且playing=true时修改Run输入，播放器立即移除（playerCount0）；43恢复zero首帧后492ms仍为index0，旧late播放未恢复。28的普通用户读取他人私有Run被403拒绝，已在阶段一人工核图和原始页面响应中验证，本阶段未重新操作权限。

- drop帧**1602340855**的页面实际显示 `dropped / collision:ego`、发生帧1602340855、**交付帧“未交付”**、原生对象181→0，事件累计0、几何接触0、`no-collision-observed / insufficient`。没有将诊断里的真实原事件冒充已交付正事件，也没有给无碰撞通过。
- late原事件帧**1603136657**的页面检查点为 `no-collision-observed / provisional-complete / final=false`；不能称为最终passed，也不能将其状态写成pending。
- 实际交付帧**1603136658**显示原事件发生帧1603136657、交付帧1603136658及对应仿真时刻；事件累计变1，检查点显示 **failed / insufficient、本帧判定转换、final=false**。终判failed与同Run不可变评价一致。事件发生到交付仅通道迟到，原生碰撞载荷及几何数据未改。

## 独立数值核对

[audit_visual_playback.py](audit_visual_playback.py)只读执行退出0；[逐帧DOM机器结果](visual-playback-dom-review.json)记录17份DOM、3个Run、38页296个真实原生帧及63份PNG摘要。复核Run/seal/frozen/frameRef、原生world/frame/time、两个actor/nativeID、OBB正半尺寸、航向线、signedGap与检查点逐项一致。

独立从每个原生OBB的8角点计算ENU XY凸包，与17份SVG实际polygon逐顶点比对，最大误差 **3.972054645195637e-15m**；同时核对原生中心、轴向航向线及打开详情中的独立主车原点/航向。1e-9m只用于此显示坐标浮点比对，不改变冻结的几何判定容差1e-7m、膨胀1.0或任何评价阈值。

首阶段记录的**318份物理/任务/评价/归属文件全部SHA保持相同**，阶段二读前读后原件摘要也不变。归档路径仍为 `modules/data_storage/services/archive-service/data/exam/<Run ID>/`，不是浏览器重新生成的帧。播放器服务端原件SHA验证与浏览器身份/引用校验的边界与[源审查](replay-source-independent-review.md)一致。

[回放后原生空闲只读记录](after-visual-playback-native-idle.json)另核同world `14285400470314357154`、synchronousMode=false、fixedDeltaSeconds=null、participants为空；没有把归档播放变成原生世界重演。

## 人工读取的关键图像

亲自读取并记录SHA的12份图像如下；其余截图均核存在及摘要，未冒称逐张人工看过。完整路径与SHA见[独立视觉验收JSON](visual-playback-independent-review.json)。

| 图像 | 人工核验内容 |
| --- | --- |
| [29-zero-visual-initial-panel.png](browser/29-zero-visual-initial-panel.png) | 同zero Run/seal、首帧、两个原生OBB及姿态详情 |
| [34-drop-visual-play-pause-panel.png](browser/34-drop-visual-play-pause-panel.png) | drop真实播放后帧1602340762、原生姿态变化 |
| [35-drop-visual-diagnostic-panel.png](browser/35-drop-visual-diagnostic-panel.png) | 真实drop发生帧、未交付、完整性不足 |
| [38-late-visual-play-pause-panel.png](browser/38-late-visual-play-pause-panel.png) | late实际播放后暂停帧1603136565 |
| [39-late-visual-arrival-flip-panel.png](browser/39-late-visual-arrival-flip-panel.png) | 发生帧与交付帧不同、failed/insufficient及转换 |
| [40-late-visual-before-arrival-panel.png](browser/40-late-visual-before-arrival-panel.png) | 交付前final=false的暂定检查点 |
| [41-late-visual-seek-end-panel.png](browser/41-late-visual-seek-end-panel.png) | late末帧仍failed/insufficient，累计事件1 |
| [42-switch-playing-run-cleared.png](browser/42-switch-playing-run-cleared.png) | 修改Run后旧播放器清除 |
| [43-switch-zero-restored-panel.png](browser/43-switch-zero-restored-panel.png) | 新zero首帧恢复、旧late未覆盖 |
| [44-zero-visual-full-playback-panel.png](browser/44-zero-visual-full-playback-panel.png) | zero全程末帧80/80及自动暂停 |
| [45-drop-visual-full-playback-panel.png](browser/45-drop-visual-full-playback-panel.png) | drop全程末帧108/108及完整性不足 |
| [46-late-visual-full-playback-panel.png](browser/46-late-visual-full-playback-panel.png) | late全程末帧108/108及failed/insufficient |

## 范围与未验证项

本播放器是封存原生OBB/轨迹的**只读二维ENU回放**，页面明确“非录像 / 非三维地图 · 不插值”；不冒充完整CARLA地图、录像或3D重建。原生otherActorId=0的静态地图接触没有虚构建筑几何，几何覆盖仍为冻结参与者对。本阶段没有再构造损坏seal的浏览器注入；对应解析阻断由源审查和负例单测覆盖。

编辑场景正式Run门禁、主车超车、共享路口四车、真实台架均不在本视觉报告的通过范围；未宣称四项全部闭合。生产总验收仍false，未提交推送。首阶段“视觉待验收”的历史记录保留，由本第二阶段报告补足实际可播放证据。
