# Blender 4.5.18 资产流水线

流水线使用仓库外经官方 SHA/版本核验的 Blender 4.5.18 LTS 便携版。`SCENE_EDITOR_BLENDER` 未配置或工具文件不存在时返回 501，禁止伪造成功。只接受 GLB 或 Blender 工程原件，所有导入、分件检查、碰撞候选、PBR 材质检查和 GLB 导出均在无头 Blender 中完成。

车辆必须发现四个轮总成、左右车门、前盖和后舱盖；行人必须发现官方 MakeHuman 163 骨架和网格蒙皮；交通灯必须发现红/黄/绿独立材质。缺件或无骨骼直接失败，禁止用空物体补齐。导出只形成 CARLA 候选资产，未经过 CARLA 导入、蓝图登记和运行回读不得宣称可用。

本阶段使用外部预研目录的 CarConcept CC BY 4.0、MakeHuman CC0 数据和 Signalrenders EOI CC BY 4.0。逐项来源、SHA、作者和限制见 `C:/Users/abc/.codex/scene-authoring-program/tools/study/license-provenance.json`，不复制二进制和未经许可的中间文件到 Git。
