# 持久执行生命周期正式 Run 独立复核

Run `39103779-dada-484a-ba82-23862792d7eb`，Task `9510fa44-3862-41f7-b2a0-5985cce124d3`，executionId `f69f88f1-7cde-40d3-be9a-3a6d975f59c2`。只读核对真实原件、不可变准入/释放、80帧、封存、评价与同 Run 回放；仅新增派生报告。[结构化全部结果](formal-independent-review.json)。

| 项目 | 独立结果 |
|---|---|
| 启动前冻结 / 实际 | 80 / 80帧，seed29001 |
| 原生帧范围 | 1563217647–1563217726，严格+1、0.05秒连续 |
| 持久claim / release | 同Run / execution / world / frozen SHA；release的claim SHA和seal SHA精确绑定 |
| 帧及封存 | 80/80完整原件（含checkpoint）与seal SHA一致 |
| 几何 / 同步回执 | 80次独立SAT，零接触；80份mandatory完整 |
| 来源 / 算法输入 | 160份原生来源回执；80/80候选入参无GT/checkpoint |
| 原生控制 | 80/80 F+1回读匹配 |
| 检查点 / 评价 | 80/80运行时已封存checkpoint独立重算一致，评价引用完全相同；passed |
| 原生清理恢复 | cleanup confirmed/errors=[]；6项settings严格回读匹配、异步恢复、无残留参与者 |
| 同进程再次start | 返回原execution及80帧终态，未产生新claim，原SHA保持 |
| 三服务受控重启后再次start | 先从持久档案读到原completed/released，再次start仍原execution/80帧，原SHA保持 |
| 旧档兼容 | 旧7策略+3正式108+1校准共11档，当前archive读取与评价payload精确等于原件 |
| 审计错误 | 0 |

claim SHA `3c43f5f49787106d5f729c95ef6e7d7b66a7e5276053253ac219797c859b78d0`；release SHA `e83ddecbfd0924eb6df4a5ac20bff1084df9c0050bc5b9440f1b4b21e54f6858`；seal SHA `367c2e42a830d959514d76416ffacb583b03bc662891d80adf0ee6b36589ce1f`。本复核未回填或修改任何冻结、帧或原件；executionId按原始采集保存在准入/结果/释放链路，不进入算法输入。每个checkpoint均final=false且暂定no-collision-observed，不把暂定记录写成最终passed。碰撞event-only回执如实无原生drain证明，按冻结双路规则，完整参与者几何及干净来源证明本样本范围零接触。

同进程重复请求及重启后重复请求的HTTP200表示返回已存在终态，不是重新启动许可；两次均保持 executionId `f69f88f1-7cde-40d3-be9a-3a6d975f59c2`，只有一份持久claim，frameCount保持80。受控重启将platform/gateway/archive PID从 {'platform': 36116, 'gateway': 10276, 'archive': 24580} 变为 {'platform': [37728], 'gateway': [10284], 'archive': [30212]}，archive instance改变，世界保持 `14285400470314357154`；重启后在再次start之前，公开状态已通过持久回退返回原结果。claim/release/seal/frozen摘要均与磁盘原件一致。

本报告没有证明运行中强杀gateway后的原生残留恢复，也不把完成后受控重启当作该故障验收；几何结论不扩展为全地图静态碰撞或帧间扫掠。未修改源码、历史或现场，`productionAccepted=false`。
