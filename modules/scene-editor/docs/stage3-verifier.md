# 阶段3：正式 HTTP 验证器与 DEP-02 交付

范围来自 `stage3-run-design.md`：替换实验性直连SDK脚本为正式平台任务/Run验证，显式加入两包工具白名单，补协议故障测试及主仓外运行。没有连接现场8000/8001/8010或CARLA，没有部署和真机运行，productionAccepted=false。

## 保留原件与改动

开始改写前已将既有dirty脚本与git diff分别保存在主仓外 `C:/Users/abc/.codex/scene-authoring-program/stage3-verifier-baseline/carla_import_verify-20261222-154922-1079.py` 和同名 `.diff`，原脚本8151字节、diff1432字节；脚本SHA-256为 `902bbb5782bb099228fbe5f8be59f597ab13a390ab9861bd938e43e9d7cd12b5`。改写前再次核对当前脚本与备份摘要一致。

- `tools/carla_import_verify.py`：独立Python标准库客户端，只消费已冻结single-ai任务，不代建任务。权威preflight快照hash→创建Run→准备→原生回读→显式算法步→清理→释放；检查原Run、计划、完整交接proof及准备/清理证据。位置、航向、速度、天气及等效μ沿用既定容差。recordId与引擎runId分别留存。
- 每项POST只发一次，pending/断连/缺回执只GET原Run。创建响应丢失且无可靠recordId时停止，不猜测另一个Run。部分准备失败只有平台原ID终态、原租约空闲及受限恢复提示经过核对才发一次stop；纯预检已证明无写时仅release。清理成功不改原验证失败。未确认清理不release，未确认释放不重发。
- 报告路径先独占保留，既有文件不覆盖；原子checkpoint保留原Run及未决ID。凭据只从文件/环境读取且报告/输出去敏，拒重定向、重复/非有限JSON，响应和期限有界。返回码0为全部证据通过，1为失败/未知，2为配置/报告IO错误。启动前读`--help`不依赖主仓、SDK或虚拟环境。
- `tools/editor.py` COMMON显式新增脚本，`tests/test_tool_delivery.py` 独立列出两个包必须含它；不扩大本地工具、环境文件或二进制打包范围。
- `tests/test_carla_import_verify.py` 使用随机环回端口的真实HTTP测试服务器，全为明确隔离协议替身；覆盖完整CLI、在途初始化、丢响应、未知不重发、坏proof/位姿/摘要、帧跳变、清理失败、释放丢响应、部分失败恢复、纯预检释放、权限与凭据、JSON/响应边界和已有报告保护。
- 使用指南、README及scene-import/1文档明确区分离线ZIP准入与正式运行报告/2，不再要求脚本直连CARLA或blueprint-map替换。

## 已验和未验

工具/两包门禁初轮25项通过；最终自审另补空algorithmStep拒绝，验证实际control/observation/timing、有限控制范围及原输入帧/时间，不能以空对象证明算法执行。第一次HTTP测试中fixture在GET完成初始化后未清除其自己的gatewayOutcomeUnknown，1失败/10通过，修正fixture为与正式平台相同的终态清除，没有更改客户端未知锁。最新回归及两包主仓外协议复验日志保存在 `docs/evidence/production-completion/stage3/`。协调层含七项时限测试的最终相关回归165项通过，日志 `timing-final-tests.txt`。

主仓外制品验证只证明工具交付、ZIP/文件清单完整性、无主仓import以及隔离协议正确性。当前web/dist来源及平台/运行时其他未提交工作不在此子任务发布签收范围；最终阶段制品由主代理统一构建。真实GPU/CARLA、受信部署、物理精度与生产签收仍未验，不能把测试替身的engineVerified字段作为真机结果。
