# 同场景复测与封存 Run 比对

本轮新增复测工具和 evaluation 所属纯比对能力，属于软件合同验证。真实 Run 证据和结果由主代理另行登记；这里的协议测试不替代原生 CARLA 运行。`productionAccepted=false` 保持。

## 原件复用

`modules/simulation/services/simulation-service/tools/verify_ai_exam.py` 新增：

- `--reuse-scene-from <archive.json>`：只读已封存、完成且清理确认的 Run。校验冻结快照、逐帧摘要以及同目录 `blobs/` 的二进制摘要/字节数。完整原生 source 必须匹配当前同一个 world、map、蓝图、灯组时长等元数据。无修复、重新发布、替换缺失二进制或降级路径。
- `--implementation-version <version>`：显式注册新的候选声明版本。使用同一参考算法源码而只改声明版本只能证明复测流程，不能证明算法性能改善。`execution-intent.json` 保留参考源码 SHA-256 和该限制。

复用完整的原冻结 `scenario`、`authoringPlan`、`scenario.versionId`、route、传感器、量化阈值、帧数、输入选择和其他条件。只生成新 task/Run，并重新注册/体检候选；候选同序阶段的 type、inputs、deadline、outputMode 和硬件条件须相同。`source-reuse-receipt.json` 在冻结快照外记录来源摘要，冻结快照不加入来源路径等实验外信息。运行中切换记录和故障注入不在这个固定候选复测工具的支持范围。

示例（使用同一运行环境、显式保留 40 帧和 1 m/s）：

```text
verify_ai_exam.py --output <new-baseline> --mode control --scenario stationary --frames 40 --target-speed 1 --implementation-version compare-reference-1
verify_ai_exam.py --output <new-candidate> --mode control --scenario stationary --frames 40 --target-speed 1 --implementation-version compare-reference-2 --reuse-scene-from <new-baseline>/archive.json
```

## 只读比对

公共 port：`modules.platform.modules.evaluation.api.exam.compare_exam_archives(baseline, candidate)`。调用者须先完成权限和 `verify_archive` 封存核验；二进制读取/核验仍在 archive 服务边界进行。函数不接触 CARLA、不写业务数据、不修改判据。

比对完整冻结条件，只显式排除 run/task ID、候选 ID/声明版本/配置 hash，并将被测身份映射到同序阶段。cloudBinding 中仅排除相同的运行/实现身份。原件、版本、route、target、阈值、sensors、帧数、输入及频率、截止时间、硬件和未知未来字段都保留。差异返回 `status=notComparable` 和字段路径；不从原件中抽取相似场景，也不把未知条件归一化。

同一个 Run 不能冒充两次复测。执行失败/停止/清理未确认、证据缺帧或运行中控制器切换都不给性能差值。两个完成 Run 的算法质量 `failed`/`inconclusive` 原样保留；完成不等于质量通过。仅两个原始测量都可用且单位/阈值一致时输出 `candidate - baseline`；不可用值保留 `null`、原因、原始 frameRefs，不补零、不补通过，也不输出总胜者。

## 定向验证

- comparison 与现有 evaluation 测试：最终 46 passed / 16 subtests，包含 cloud 条件和切换拒绝。
- 工具：最终 28 passed，覆盖原生几何既有 3 项、原件/摘要/二进制/失败清理/source 漂移、未知候选条件、身份替换和显式四车约束；未连接或写入 CARLA。

真实验证：主代理执行 `version-comparison-base-01` 与 `version-comparison-candidate-01` 两个同场景控制考试，各 40 帧且清理确认。`actual-version-comparison.json` 保存原始比对；另一个只读代理重新校验封存摘要、原件/source、复用回执和纯函数全部结果，记录在 `actual-version-comparison-review.json`。两次完整条件 SHA-256 相同，场景版本和 authoringPlan 未重建，参考源码 SHA-256 同一。声明版本 `comparison-reference-1` 和 `comparison-reference-2` 仅用于证明更换版本复测流程。两者各自冻结控制判据通过；8 项测量可比，`stop_distance_m` 保持不可用。未声称算法性能提升。

## 显式四车约束

工具还新增 `--cloud-constraints <externalJSON>`，只允许 `--mode cloud-four`。文件必须包含现合同四个字段 `maxSpeedMps`、`allowedLanes`、`priorityOrder`、`conflictZones`；四车优先次序必须精确对应原生被测 IDs，区域必须非空、ENU 有限且非退化。直接调用现有 `CloudExamRouter.validate_binding` 检查，不创建示范区域。冻结完整外部值并输出摘要回执；同场景复用时文件不能改变原 Run 的约束。区域必须由调用者基于真实地图决定，本工具不把任意图形声明为实际冲突证据。

未覆盖：真实 HIL、生产压测、运行中切换 Run 之间的性能比对、算法性能提升。现有生产门禁和历史失败记录不变。
