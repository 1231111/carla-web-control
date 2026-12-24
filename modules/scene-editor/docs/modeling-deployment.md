# 建模部署与原生导入边界

本说明覆盖独立包与离线候选核验，不表示 CARLA/UE 导入或生产验收完成。

## 独立交付

源码包与运行包都显式包含 `tools/blender/modeling.py`、`tools/blender/awhil_modeling_addon.py`、既有 Blender 制作辅助脚本、版本锁及 `tools/modeling_import.py`。源码包另含真实复读测试。工具二进制、API key、登录凭据、`.modeling` 草稿与本机工具配置不进发布包。沿用 `tools/editor.py package/verify/extract` 的清单和逐文件摘要核验流程。

新安装的 Windows 原生启动脚本将建模状态默认放在 `%LOCALAPPDATA%/aw-hil/scene-editor/modeling`；Unix 启动脚本使用 `${XDG_STATE_HOME:-$HOME/.local/state}/aw-hil/scene-editor/modeling`。可通过 `SCENE_EDITOR_MODELING_HOME` 指定已有绝对目录；未设置变量且当前模块存在旧 `.modeling` 目录时继续使用该目录，避免让既有草稿消失。跨版本目录升级时显式将变量指向原存储，或停机后将完整目录迁入新位置并核对。脚本不自动搬移或覆盖旧数据。

真实建模执行继续使用已核准的 Blender 4.5.18 LTS Windows x64 可执行文件摘要。通过进程配置 `SCENE_EDITOR_MODELING_BLENDER` 或既有 `SCENE_EDITOR_BLENDER` 指定绝对路径；API key 由进程管理器注入，不写入制品。Blender GUI 只在安装并运行服务的交互式工作站上打开；远程浏览器和 Linux headless 容器不代表用户本机已打开 Blender。插件回连使用 `SCENE_EDITOR_PUBLIC_ORIGIN`，需指向同一受保护实例。

Docker 镜像包含同版建模脚本和插件，`SCENE_EDITOR_MODELING_HOME=/var/lib/aw-hil/modeling` 使用独立命名卷，升级镜像不会重建草稿目录；不要在保留数据时执行 `docker compose down --volumes`。目录属主为容器 UID/GID 65534。当前核准锁只有 Windows EXE，因此 Linux Docker 的 Blender 建模执行明确未接入，返回不可用；不得挂载任意 Linux Blender、修改摘要绕过门禁后称已验证。官方 Linux 发行物及依赖、平台锁、完整运行仍须另行核准与实测。本轮未启动或重载生产服务。

## 实际交付文件复读

Blender 生成报告后导出真实 GLB 与嵌入纹理的 FBX，再分别清空进程内场景并重新导入实际文件。`report.exportReadback` 按格式记录网格、尺寸、材质、碰撞、车辆四轮及轮位、行人骨骼/蒙皮/动画、交通灯灯面与纹理可读结果。GLB 导入器自动创建的骨骼显示球不属于文件节点，复读时移除该显示辅助对象。源 `.blend` 在复读前保存，复读场景不回写源文件。

任一格式复读失败时不能生成可签核交付包。这些检查证明文件序列化和独立读回，不能证明自动蒙皮正确、视觉质量、蓝图绑定或车辆动力学生效。

## 离线原生导入候选

在已生成并冻结的模型交付包上运行（生成包不等于已进入主平台资产库）：

```powershell
python tools/modeling_import.py --package C:/delivery/model-package.zip --delivery C:/delivery/delivery.json --report C:/delivery/model-import-report.json --carla-root U:/tool/Carla-1.0-Win64-Shipping
```

该工具只用 Python 标准库，不解压、不发网络请求、不启动子进程或接触 CARLA 世界。它拒绝多余/重复/越界/链接 ZIP 成员、摘要差异、非发布版本、非法坐标契约、无导出复读报告、无车辆精确动力学绑定，以及 GLB 长度/缓冲区/顶点/外链纹理问题。通过后生成 `aw-hil.modeling-import-candidate/1` 报告，仍固定 `nativeImport.status=blocked`、`engineVerified=false`、`productionAccepted=false`。退出码 2 表示离线候选有效但原生门禁未通过，1 表示离线失败，0 保留给尚未实现的正式原生验收。

可显式传 `--unreal-editor` 与 `--unreal-project`，只记录文件是否存在，不会因此转为导入成功。本机发现 CARLA 1.0 Shipping 运行时及 VERSION 文件；PATH、常见安装目录和该发行目录未发现 UnrealEditor、RunUAT 或 `.uproject`，不能用发行运行时替代开发工程。

后续原生接入必须提供：匹配 CARLA 版本的 UE 工程导入回执；蓝图、骨骼/车轮与 PhysicsAsset 实际绑定；Cook/Pak 部署及挂载；通过现有平台已冻结任务、正式 Run 和唯一租约完成 Actor 创建及动力学写入回读。最后一步复用 `tools/carla_import_verify.py` 和平台运行链，不新建直连写世界通道。外部生成资产的授权与人工质量审核仍由发布门禁判定，离线候选报告保留来源许可，不替用户接受许可。

## 本轮验证

真实 Blender 隔离用例：车辆、行人、交通灯各自导出 GLB/FBX 并独立重开通过，损坏 GLB 被拒绝。包清单测试覆盖两种包、完整性、回退及不夹带配置；候选工具的协议测试使用明确标注的结构夹具，不能算真 UE、Meshy/Tripo 或 CARLA 实机验证。Docker 实际镜像构建和启动未验证。
