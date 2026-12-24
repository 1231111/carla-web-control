# 阶段4：CARLA内容构建进展（2026-12-24）

阶段编号/名称：4，CARLA资产闭环（进行中，未通过）。

已完成：

- 云机已通过固定SSH密钥核验，真实检查到 `D:\carla`、UE5.8.4、CARLA Content和RTX4090；没有运行中的UE/CARLA构建进程被误判为成功。
- 官方1.0发布页提供的 Windows metadata 已下载到云机独立工作目录并通过字节摘要校验：压缩包 `c38378a62552ed256e54474b454531b58d9b126c348f18eaeedbdb4ec9163ca2`，base release `carla-1.0-Win64`；同时核对 Windows AssetRegistry 和 DevelopmentAssetRegistry。
- 修复构建执行器真实阶段生命周期：阶段名不再被实施摘要循环覆盖；实际子进程失败、取消、进程树清理和日志持久化均有回归测试；UE插件描述符按字节恢复；只在编辑器命令行启用内容包并扫描挂载路径。
- 构建配置区分目标运行版、CARLA源码工具和目标运行观测回执；不再用源码目录或同名字符串冒充目标运行包兼容性。
- 平台内容证据落盘使用与接口一致的UTF-8 canonical bytes；同一资产版本的构建/原生证据不可被不同回执覆盖；候选蓝图为空时可保存离线构建读回，但不会产生正式引擎绑定。

测试结果：

- `python -m unittest discover -s modules/scene-editor/tools/content_pack -p test_pipeline.py`：18 passed。
- `python -m pytest modules/scene-editor/api/test_modeling_content_pipeline.py -q`：9 passed。
- `python -m unittest discover -s services/platform-api -p test_actor_assets.py -v`：37 passed；资产审核测试另24 passed。
- `python -m compileall`（构建工具和平台内容模块）：通过；`git diff --check`：通过。

未完成/阻断：

- 云机隔离工程复制第一轮因CARLA工程中的受控生成链接 `Plugins/Carla/Definitions.def` 被通用链接门禁阻断；原作业已失败且进程清理确认，阻断证据在 `cloud-isolated-copy-result.json`。代码已仅允许该精确链接复制，修订后的复制尚未重新完成。
- 尚未完成真实UE资产导入、完整编辑器读回、官方Cook、目标CARLA 1.0实际挂载和蓝图目录回读。
- 车的独立碰撞/传感器网格与Chaos车辆功能、人的CARLA共享骨架与行走动画、交通灯独立红黄绿控制均没有原生Actor证据。
- 两个正式剧本Run、逐帧算法控制、评价、归档、回放和干净目录部署均未执行。

真实性：本阶段修复和测试是构建准入/失败路径证据，不是CARLA原生运行证据；`engineVerified=false`、`productionAccepted=false`。

## 后续补强（2026-12-24）

- 目标运行版的官方 `CARLA_1.0_release-metadata.tar.gz` 已核对为同一 `carla-1.0-Win64`，Windows registry 3527328 字节、Development registry 8334266 字节；压缩包摘要和发布页见同目录 JSON。
- 云机已发现 CARLA 和 CarlaTools 两个插件各有 Definitions/Includes/Libraries/Options 四个源码构建链接，隔离复制规则已限定到这些精确链接及其 `D:\carla\Build\Unreal` 目标；旧复制作业逐次失败均保留清理回执。
- Blender 4.5.18 LTS 在云机下载、解压并独立核对 EXE SHA-256 `8959b980...`，但这仍只是建模工具可用性，不是UE/CARLA资格。
- 平台资产唯一蓝图派生、CARLA版本/平台严格别名、原生行人站走跑和交通灯原生状态校验已加回归测试；均不设置 `engineVerified` 或 `productionAccepted`。

## 云机隔离与工具链准入（2026-12-24）

- 隔离工程复制完成：573494文件，59605701286字节，源工程未写入，受控进程清理确认。
- 真实工具链 probe 全部通过：官方 pack 工具、UE5.8.4 Editor/UAT、Win64/Shipping、目标 CARLA 1.0 观测回执、同一 BaseRelease 的 AssetRegistry/DevelopmentAssetRegistry、Blender 4.5.18。
- 三份真实发布包独立读回并校验：车 `80923c...` 28146518 字节、灯 `6f3a4e...` 651051 字节、人 `35cb6e...` 104819126 字节。缺少原生 profile 的计划准入均返回 BLOCKED，原因包括唯一蓝图、碰撞锚点、车轮/骨骼、交通灯状态契约缺失；没有启动 UE/Cook。
- 仍未完成：UE 导入与新进程读回、Cook/Pak、目标 CARLA 1.0 实际挂载、蓝图目录回读、车/人/灯原生 Actor 功能、两个正式 Run、评价归档回放和独立部署。`engineVerified=false`、`productionAccepted=false`。
