# 地图与 Actor 资产制作路线

此文档登记后续阶段的真实资产交付设计。模块独立化不代表这些工具已经安装或导入链已经完成，当前仍为 productionAccepted=false。

## 已核实的候选

| 工具 | 核实结果 | 用法与边界 |
|---|---|---|
| Blender | 项目使用 GNU GPL，产出资产另依自身来源与许可核查 | 外部资产制作工具，用于几何、UV、材质、骨骼和碰撞准备。不能将 GPL 描述为宽松许可证，也不把工具许可直接套到所有输出文件。 |
| autowarefoundation/roadgen | 已核查发行 0.48.0 的来源提交 b3bf159afb9a60864b215bb924b9dd96aaf978b0，LICENSE 为 Apache-2.0 | 程序化道路候选，README 声明可输出同名 FBX、OpenDRIVE 和 CARLA 导入描述。实际导入仍需 CARLA 对应的 Unreal 工程与编译工具。 |
| jmscslgroup/OpenTwinMap | 已核查 f612a02ef0bfe0ff96cd4d388f423eaa6f51aef9，LICENSE 为 GPL-3.0，当前 README 为空 | 城市数据管线候选，先验证来源、地理坐标、区域数据许可与目标版本。没有足够证据把它列作现成主流程。 |

CARLA 的完整地图资产导入通常需要匹配的 FBX 与 OpenDRIVE，Unreal 内完成材质、碰撞、语义、蓝图及打包。OpenDRIVE standalone 可只用路网生成简化可运行道路，不需要 FBX。两条路线需分别标注验证结果。

车辆需要兼容骨架、Physics Asset、轮轴和车辆蓝图。静态道具不要求车辆骨骼。VHACD 是凸分解候选，是否使用取决于碰撞模型与目标引擎版本，不能作为所有资产的统一强制步骤。CAD 输出需要尺度、拓扑、法线、UV 和减面检查，再进入同一资产链。

## 模块内的后续实现边界

1. 制作工程保存道路参数或 Blender 原件，同时记录软件版本、坐标、单位、许可证与引用资产。GLB 仅作浏览器预览，原件和引擎产物各有明确用途。
2. 地图导出包包含同名路网及视觉几何、源参数、摘要和引擎版本约束。Actor 导出包包含分类、原件、几何、碰撞、骨架或静态属性、蓝图标识和质量检查。
3. 对工具通过有限时、可取消的隔离进程调用。不运行上传文件夹中附带的任意脚本，不自动覆盖 CARLA Content 或在用地图。
4. 工具生成成功只说明文件已产出。资源进入目标 CARLA 编译环境后，须分别验证可枚举地图、可查蓝图、碰撞和动态行为，不能以网页预览推定已可运行。
5. 测试场景引用确定的地图、Actor 版本、位置、速度、事件和环境。场景源件及版本仍保存在主平台唯一场景库，编辑器不另建一套权威库。
6. 正式加载、参与者创建、冻结和运行走主平台与仿真网关既有接口。取新 worldId、地图摘要和原生回读后再生成可运行场景。旧编辑器直起 ScenarioRunner 的路径尚未接入此流程，不可用作正式世界控制入口。

## 下一阶段验证清单

生成一条直道与一个路口，检查路网和几何配对、尺度及坐标，再在隔离 CARLA 世界加载并回读。制作一个静态道具及一辆可驱动车辆，验证蓝图、碰撞、轮轴、控制和恢复。随后保存并重开同一场景版本，验证界面位姿、速度和行为与引擎一致。工具不可用、超时、导出缺件、版本不符、世界忙时必须明确失败。

本机核查未发现 Blender 或 Rust 工具链。roadgen README 声明官方 Python 轮包为 Linux x86_64 与 aarch64，其他平台需源码构建。实际安装方案和 CARLA 编译环境应先落实，不能将未执行的 FBX 导出或 Unreal 导入登记为完成。

已查到的 roadgen 0.48.0 Linux x86_64 wheel 摘要为 9f34ff450bee2a7db15092fb86059c7d7379d2e5fe73bd0001572561ba8dc973，实际使用前还须按发布记录再次核对。建议工具安装在离线资产制作环境，不加入在线仿真服务依赖。自动生成的 Package.py 会修改导入目录并删除同包旧 Content，不允许未审查地直接在现场执行。

## 一手资料

- [CARLA OpenDRIVE standalone](https://carla.readthedocs.io/en/latest/adv_opendrive/)
- [CARLA 地图导入](https://carla.readthedocs.io/en/latest/tuto_M_custom_map_overview/)
- [CARLA 车辆导入](https://carla.readthedocs.io/en/latest/tuto_A_add_vehicle/)
- [CARLA UE5 文档](https://carla-ue5.readthedocs.io/en/latest/)
- [roadgen](https://github.com/autowarefoundation/roadgen)
- [Blender 许可源文件](https://github.com/blender/blender/blob/main/COPYING)
- [OpenTwinMap](https://github.com/jmscslgroup/OpenTwinMap)
