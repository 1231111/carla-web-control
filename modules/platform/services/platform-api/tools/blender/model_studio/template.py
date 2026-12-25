# -*- coding: utf-8 -*-
"""AW-HIL 模型工作室 —— 空白模板生成（Blender headless）

用法: blender --background --factory-startup --python template.py -- <type> <out.blend>

模板只提供坐标约定（+X 前、+Y 右、+Z 上，单位米）、命名骨架与校验骨架，
**不预置任何成品网格/动画/材质** —— 建模工作由用户在 Blender 里从 0 完成。
"""
import sys
import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
TYPE = argv[0] if argv else "pedestrian"
OUT = argv[1] if len(argv) > 1 else "template.blend"

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
scene.unit_settings.length_unit = "METERS"
scene["aw_unit"] = "meter"
scene["aw_forward_axis"] = "+X"
scene["aw_up_axis"] = "+Z"
scene["aw_template_type"] = TYPE
scene.render.fps = 24


def add_empty(name, loc=(0, 0, 0), size=0.08, **props):
    obj = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(obj)
    obj.empty_display_size = size
    obj.location = Vector(loc)
    for k, v in props.items():
        obj[k] = v
    return obj


def add_armature(name, bones):
    arm = bpy.data.armatures.new(name + "Data")
    obj = bpy.data.objects.new(name, arm)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    made = {}
    for b in bones:
        eb = arm.edit_bones.new(b["name"])
        eb.head = Vector(b["head"])
        eb.tail = Vector(b["tail"])
        if b.get("parent"):
            eb.parent = made[b["parent"]]
        made[b["name"]] = eb
    bpy.ops.object.mode_set(mode="OBJECT")
    obj["aw_kind"] = "armature"
    return obj


if TYPE == "pedestrian":
    H = 1.72
    leg = H * 0.47
    spine_top = H * 0.62
    chest_top = H * 0.82
    bones = [
        {"name": "root", "parent": None, "head": (0, 0, 0), "tail": (0, 0, leg)},
        {"name": "spine", "parent": "root", "head": (0, 0, leg), "tail": (0, 0, spine_top)},
        {"name": "chest", "parent": "spine", "head": (0, 0, spine_top), "tail": (0, 0, chest_top)},
        {"name": "head", "parent": "chest", "head": (0, 0, chest_top), "tail": (0, 0, H)},
        {"name": "upper_arm.L", "parent": "chest", "head": (0.20, 0, chest_top), "tail": (0.46, 0, chest_top)},
        {"name": "upper_arm.R", "parent": "chest", "head": (-0.20, 0, chest_top), "tail": (-0.46, 0, chest_top)},
        {"name": "leg.L", "parent": "root", "head": (0.10, 0, leg), "tail": (0.10, 0, 0.04)},
        {"name": "leg.R", "parent": "root", "head": (-0.10, 0, leg), "tail": (-0.10, 0, 0.04)},
    ]
    add_armature("AW_Armature", bones)

elif TYPE == "vehicle":
    wheelbase, track, r = 2.78, 1.58, 0.34
    for name, loc in (("Wheel_fl", (wheelbase / 2, -track / 2, r)),
                      ("Wheel_fr", (wheelbase / 2, track / 2, r)),
                      ("Wheel_rl", (-wheelbase / 2, -track / 2, r)),
                      ("Wheel_rr", (-wheelbase / 2, track / 2, r))):
        add_empty(name, loc, 0.18, aw_role="wheel")
    add_empty("AW_BodyAnchor", (0, 0, 0.6), 0.2, aw_role="body_anchor")
    add_empty("LampFront_L", (2.1, -0.65, 0.75), 0.06, aw_role="lamp")
    add_empty("LampFront_R", (2.1, 0.65, 0.75), 0.06, aw_role="lamp")

elif TYPE == "traffic_light":
    add_empty("LampPoleBase", (0, 0, 0), 0.12, aw_role="pole_base")
    add_empty("LampArmEnd", (0, 2.8, 4.2), 0.12, aw_role="arm_end")
    for i, color in enumerate(("red", "yellow", "green")):
        add_empty("Lens_%s" % color, (0.12, 2.8, 4.2 - 0.15 - i * 0.32), 0.06,
                  aw_role="lens", aw_color=color)

elif TYPE in ("building", "obstacle"):
    add_empty("AW_Origin", (0, 0, 0), 0.2, aw_role="origin")
    add_empty("AW_SizeGuide", (1.0, 0.75, 1.0), 0.1, aw_role="size_guide")

else:
    raise SystemExit("unknown template type: %s" % TYPE)

note = bpy.data.texts.new("AW_HIL_TEMPLATE_NOTES")
note.write(
    "AW-HIL 模型工作室模板（%s）\n"
    "坐标：+X 前向 / +Y 右向 / +Z 向上；单位：米；原点落在地面 z=0。\n"
    "请从 0 建立网格/骨骼/蒙皮/动画/材质/碰撞，模板未预置任何成品内容。\n"
    "命名规则：主体 Body；骨骼 root/spine/chest/head/upper_arm.L|R/leg.L|R；\n"
    "车轮 Wheel_fl|fr|rl|rr；车灯 LampFront_L|R；灯面 Lens_red|yellow|green。\n"
    "完成后在侧栏「AW-HIL 模型工作室」面板中『保存草稿』并『提交校验』。\n" % TYPE
)

bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("AW_TEMPLATE_OK", TYPE, OUT)
