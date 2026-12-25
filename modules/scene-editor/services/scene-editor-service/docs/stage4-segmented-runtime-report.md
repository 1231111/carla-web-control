# 阶段 4 分段路面等效运行与归档验证

范围依据 `stage4-completion-design.md`。本报告仅覆盖分段 μ 的正式运行接线、逐轮几何等效回执与平台归档；现场服务、数据、当前 CARLA 世界均未操作。`productionAccepted=false`，轮胎接触材料、接地标志、Fx/Fz 和独立测摩擦仍未验证。

## 最终实现

- 旧 `authoring-plan/1` 的 support1 和均匀 μ 原字段保持；只有非空分段选择新增 support2，并冻结从同一道路权威原件派生的 `roadMaterialIndex`。平台冻结重算、运行时从暂存的同 SHA 原件独立重算并逐字比较，不另建道路索引存储。
- 准备源保留 support1，新增可选 `segmentedAuthoringSupport2`。平台按冻结计划选择对应能力，旧服务不能把仅均匀 μ 能力用于分段任务。
- 沿用 road 级、唯一从零起始车道段、该 road 所有行驶车道共用材料区间的语义。区间左闭右开，邻接直接切换，未覆盖范围采用明确 base；按 OpenDRIVE s 判定，与车辆行驶方向无关。
- 每辆车每个业务输入帧分别读取四轮原生世界轮心，CARLA 1.0 使用 `location` 米，0.9.16 使用 `position` 厘米换米。按当前唯一帧核对前后时钟，`get_waypoint(project_to_road=False, Driving)` 不吸附最近车道；offroad、路口、错车道或错帧拒绝继续。
- 固定基线来自精确动力学档案显式倍率或准备前原生回读。逐轮 target 为 baseline×所选 μ/0.8，所有可能区间提前核对原生 0–10 范围，不连乘、不重抓 baseline、不限幅。
- 初始化沿用原动力学 2–4 帧确认；最后初速度确认后逐轮有效 μ 与初始目标不同时明确拒绝并清理，不循环准备。业务更新在原 NativeDynamics 事务中只改逐轮倍率，保留 original、其余配置与原 source SHA；无隐式 tick，在唯一 F+1 业务帧核对真实读值。
- 新 `roadGripFrame/2` 同时保留输入 F、应用 F+1、实际读回帧、四轮原生位置、road/section/lane/s、区间、固定基线、前目标、目标和实际倍率。F+1 的新位置仅记录为观测，不能倒称为 F→F+1 已使用的材料。`physicalContactVerified=false`。
- 发现旧完整物理恢复签名含动态世界轮心位置，移动后可能误拒清理。仅排除已确认只读的 `location/position/wheel_index`；四轮顺序仍单独校验，其余完整可恢复配置签名不减少。两版本移动后恢复均有回归。
- 平台逐项重算区间、目标与源 SHA 后接收准备/业务回执；归档、独立加载和回放复核保留每帧证明、前目标连续性和终态清理交接。没有扩大既有 64 KiB 回执、日志或命令预算。

## 验证与原始证据

最终 runtime 定向 **95 passed，0 failed，0 skipped，3.51 秒**；平台定向 **126 passed，0 failed，0 skipped，2 个既有警告，11.41 秒**。测试包含旧均匀 μ 路径、两个 SDK 版本的轮心单位/顺序、逐轮跨界/逆向/邻接、零倍率、唯一业务 tick、固定基线、准备跨界拒绝、参数漂移、offroad/路口/外部 tick、未知写保留归属及完整配置恢复。

`ExecutionService + Kernel + MutationGate + CarlaRuntimeProvider + AuthoringBackend` 使用明确 SDK 替身执行正式生命周期，生成合法 UUID 与发布编解码器计算的场景摘要。连续两业务帧证明第一帧观测到越界、第二帧才按新输入区间把前轮倍率 .25 更新为 .5，后轮保持原区间。平台用实际运行时原始回执完成 `CarlaRunArchive.append → finish → JsonFileReplayStore.load → verify_replay`，不修改 UUID/摘要/持久化门禁；修改 requestedMu、segmentIndex 或下一帧 previousTarget 均拒绝。

证据目录 `evidence/production-completion/stage4/`：

- `runtime-segmented-final.txt`、`platform-segmented-final.txt`：最终定向原始日志。
- `segmented-road-interoperability.json`：实际隔离协调器的初始化、两帧业务回执和停止清理。
- `segmented-zero-interoperability.json`：逐轮显式零倍率与原生 1.0 基线完整恢复，平台独立复验。
- `segmented-platform-published-replay.json`：平台真实发布及独立加载的两帧回放，保留完整逐轮和终态证明。
- `segmented-road-negative-cases.json`：offroad、junction、foreign tick、drift、unknown write 的明确拒绝与归属证据。
- `segmented-provider-offroad.json`：正式协调器 offroad 初始化拒绝、零物理写和 ownership 保留。

上述接口替身不计 CARLA 真机、路面实际接触物理、精度或性能验收。一次早期两帧组合测试在停止阶段返回 Windows `PermissionError(13)`，同输入单项及最终整组未再复现；测试增加 traceback 输出便于后续定位，未重试原生写、未放宽持有者持久化、未把失败计为通过。

## 保留边界

每车每帧增加四轮车道投影和物理读回 RPC，50 ms 墙钟性能未验。CARLA 真机原生模型审核、物理材料及道路接触、动态信号灯控制、受信部署及生产签收均不因本轮软件验证而通过。
