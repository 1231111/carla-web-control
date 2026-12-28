# 封存二维轨迹播放器独立只读源审查

实现可以进入真实普通用户浏览器验收；本报告只证明源审查通过，**不证明实际视觉回放已通过**。`visualPlaybackAccepted=false`、`gap2Accepted=false`、`productionAccepted=false`。原三轮物理审计报告不作回写。

审查范围是 `examArchiveReplay.ts`、`ExamArchiveReplay.vue` 及各自测试。没有连接 CARLA、操作服务或账户、操作浏览器，也没有修改产品源文件。测试数量采用负责实现代理的已执行结果（model23 + component5），本审查未重复运行测试；普通用户实际播放、暂停、定位和同 Run 截图由主代理另行取证。

逐段核对结果：

- 清单绑定 Run、seal、frozen、帧引用与冻结帧数；完成终态不得缺冻结帧，分页大小最多8帧。
- 冻结 expectedSources 逐项校验身份、来源类别、参与者、事件标识、帧号、仿真时刻和 observed 状态；来源数量及唯一集合同时校验，不由已收数量反推期望。碰撞事件不进入每帧必到分母。
- 原生 OBB 来源、world/frame/time/nativeActorId、正半尺寸、单位正交轴均校验；同一 actor 的重复 OBB 同时比较 center、halfExtents、axes 和 nativeId；8个原生角点投影为 ENU XY 凸包，SVG 仅反转显示 Y 轴。
- 主车原点与 OBB 中心分别保留；使用输入帧 F，未取 authoringFrame F+1。未为 static otherActorId=0 虚构地图建筑包围盒。
- 迟到事件保留发生帧与真实交付帧；pending/drop 诊断不得作为已交付正事件，交付帧保持空值；检查点 final=false 不被终判 passed 覆盖。
- 同页相邻帧及跨任意 seek 的世界和固定步长 anchor 校验，缓存最多32帧；轨迹仅连接连续原件采样点，不生成插值帧。
- 播放按相邻原生仿真时差推进，页面等待读取后不跳帧；seek/Run切换/暂停/销毁均取消定时器和请求，epoch 丢弃过期响应。缺失、乱序、跨 Run/seal/world/time 或矛盾内容均清除画面并阻断。
- nextEvent 逐个原生帧检查、按有界页读取，真实 late 分页测试保留 pending 与交付转换的区别。
- 页面明确“非录像 / 非三维地图 · 不插值”，只显示冻结参与者 OBB 覆盖；服务端原件 SHA 验证与浏览器引用校验的职责边界明确，未用浏览器 JSON 序列化冒充 Python canonical SHA。

审查时四份源文件 SHA256：

| 文件 | SHA256 |
| --- | --- |
| `models/examArchiveReplay.ts` | `a0986d1e33a2d73475ac2a52edf0a4316383417caa86dc48f68a954e8e2b758c` |
| `components/ExamArchiveReplay.vue` | `f12d2737fbbb06bcfdc794dd8c82953f9fcb62fdf9186d27191eed30c854ff31` |
| `models/examArchiveReplay.test.ts` | `9a8dc5f155d380af223dee7b6d9b771fd830bfd11f17f0e9fa2038271619c811` |
| `components/ExamArchiveReplay.test.ts` | `ca766287018c1cc6baa83046c5dcd9621da30a594b0441d6940208baedd89e49` |

以上路径均位于 `apps/sim-workstation/src/modules/simulation/`。本次限定审查未发现必须阻断实际浏览器验收的 P0/P1；主代理只有在普通 operator 同三份封存 Run 实际播放证据核对完成后，才能另写第二阶段视觉验收结论。
