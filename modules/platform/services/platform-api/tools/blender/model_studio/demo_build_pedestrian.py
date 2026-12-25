# -*- coding: utf-8 -*-
"""演示：从空白人模板（template.py 产出）建出一个带骨骼/蒙皮/行走动画的人模型草稿。

用法: blender --background --factory-startup --python demo_build_pedestrian.py -- <template.blend> <out.blend>

它模拟用户在 Blender 里的操作（脚本化）：
  1) 在已有 AW_Armature（8 骨骼骨架）上建身体网格；
  2) 自动权重蒙皮；
  3) 建 walk 关键帧动画（24 帧）；
  4) 建材质 + 贴图；
  5) 建 COL_Body 碰撞体（命名约定）；
  6) 保存为新的 .blend。
模板本身没有任何成品内容，所有构件都在本脚本里从 0 生成。
"""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SRC, DST = argv[0], argv[1]

bpy.ops.wm.open_mainfile(filepath=SRC)
scene = bpy.context.scene
scene.render.fps = 24
out_dir = Path(DST).parent
tex_dir = out_dir / "textures"
tex_dir.mkdir(parents=True, exist_ok=True)

# 1) 身体网格（从 0 建）
H, leg, torso = 1.72, 0.86, 0.63
parts = []
bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.17, depth=torso, location=(0, 0, leg + torso / 2))
parts.append(bpy.context.active_object)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.115, location=(0, 0, leg + torso + 0.115), segments=16, ring_count=10)
parts.append(bpy.context.active_object)
for side in (1, -1):
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.07, depth=leg, location=(side * 0.10, 0, leg / 2))
    parts.append(bpy.context.active_object)
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.05, depth=0.62, location=(side * 0.46, 0, 1.44),
                                        rotation=(0, math.pi / 2, 0))
    parts.append(bpy.context.active_object)

bpy.ops.object.select_all(action="DESELECT")
for p in parts:
    p.select_set(True)
bpy.context.view_layer.objects.active = parts[0]
bpy.ops.object.join()
body = bpy.context.active_object
body.name = "Body"
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

# 2) 材质 + 贴图
img = bpy.data.images.new("cloth_albedo", width=64, height=64, alpha=False)
img.pixels = [0.23, 0.51, 0.96, 1.0] * (64 * 64)
img.filepath_raw = str(tex_dir / "cloth_albedo.png")
img.file_format = "PNG"
img.save()
mat = bpy.data.materials.new("cloth")
mat.use_nodes = True
bsdf = mat.node_tree.nodes.get("Principled BSDF")
tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
tex.image = bpy.data.images.load(str(tex_dir / "cloth_albedo.png"))
mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
body.data.materials.append(mat)

# 3) 蒙皮：把 body 绑到模板自带的 AW_Armature（自动权重）
arm = bpy.data.objects.get("AW_Armature")
if arm is None:
    raise SystemExit("template missing AW_Armature")
bpy.ops.object.select_all(action="DESELECT")
body.select_set(True)
arm.select_set(True)
bpy.context.view_layer.objects.active = arm
try:
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
except Exception:
    bpy.ops.object.parent_set(type="ARMATURE_NAME")
if any(not any(g.weight > 0 for g in v.groups) for v in body.data.vertices):
    vg = body.vertex_groups.get("chest") or body.vertex_groups.new(name="chest")
    vg.add([v.index for v in body.data.vertices], 1.0, "REPLACE")

# 4) walk 动画（24 帧）
frames = 24
scene.frame_start, scene.frame_end = 1, frames
arm.animation_data_create()
act = bpy.data.actions.new("walk")
arm.animation_data.action = act
for f in range(1, frames + 1):
    ph = 2 * math.pi * (f - 1) / frames
    for bname, amp in (("leg.L", 0.55), ("leg.R", -0.55), ("upper_arm.L", -0.4), ("upper_arm.R", 0.4)):
        pb = arm.pose.bones.get(bname)
        if pb:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler[0] = amp * math.sin(ph)
            pb.keyframe_insert("rotation_euler", frame=f)

# 5) 碰撞体（COL_ 命名约定）
bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.25, depth=H, location=(0, 0, H / 2))
col = bpy.context.active_object
col.name = "COL_Body"

# 6) 场景元数据
scene["aw_template_type"] = "pedestrian"
scene["aw_model_name"] = "演示行人"
scene["aw_author"] = "demo-builder"
scene["aw_license_spdx"] = "CC0-1.0"
scene["aw_license_source"] = "self-authored"

bpy.ops.wm.save_as_mainfile(filepath=DST)
print("AW_DEMO_BUILD_OK", DST)
