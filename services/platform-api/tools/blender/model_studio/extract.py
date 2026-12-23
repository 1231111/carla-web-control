# -*- coding: utf-8 -*-
"""AW-HIL 模型工作室 —— 后端复核：重新打开 .blend 并导出资产包（headless）

用法: blender --background --factory-startup --python extract.py -- <file.blend> <type> <out_dir>

只信这个脚本从 .blend 里读出来的事实（网格/骨骼/蒙皮/动画/材质/贴图/碰撞对象），
不采用插件上报的任何成功标记。
"""
import hashlib
import json
import math
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
BLEND = Path(argv[0])
TYPE = argv[1]
OUT_DIR = Path(argv[2])
OUT_DIR.mkdir(parents=True, exist_ok=True)
(OUT_DIR / "textures").mkdir(exist_ok=True)

bpy.ops.wm.open_mainfile(filepath=str(BLEND))
scene = bpy.context.scene
fps = scene.render.fps or 24

meshes = [o for o in scene.objects if o.type == "MESH"]
arms = [o for o in scene.objects if o.type == "ARMATURE"]


def world_bounds(objs):
    mn = [float("inf")] * 3
    mx = [float("-inf")] * 3
    found = False
    for ob in objs:
        if ob.type != "MESH":
            continue
        found = True
        for v in ob.data.vertices:
            w = ob.matrix_world @ v.co
            for i in range(3):
                mn[i] = min(mn[i], w[i])
                mx[i] = max(mx[i], w[i])
    if not found:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    return mn, mx


# 非碰撞网格 vs 碰撞网格（命名约定 COL_ 前缀）
col_objs = [o for o in meshes if o.name.upper().startswith("COL_")]
vis_objs = [o for o in meshes if o not in col_objs]

# 1) 导出 GLB / FBX（以复核时刻的 .blend 为准）
glb_path = OUT_DIR / "model.glb"
fbx_path = OUT_DIR / "model.fbx"
bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB", use_selection=False)
bpy.ops.export_scene.fbx(filepath=str(fbx_path), use_selection=False)
shutil.copyfile(BLEND, OUT_DIR / "source.blend")

# 2) 网格统计
tris = 0
deg = 0
for ob in vis_objs:
    me = ob.data
    me.calc_loop_triangles()
    tris += len(me.loop_triangles)
    for poly in me.polygons:
        if poly.area < 1e-9:
            deg += 1

# 3) 贴图：从材质节点取图片，拷贝到包内（相对路径）；缺失则留空让校验拦住
textures = []
mat_rows = []
for mat in bpy.data.materials:
    if not mat.use_nodes or mat.node_tree is None:
        continue
    tex_map = {}
    for node in mat.node_tree.nodes:
        if node.type != "TEX_IMAGE" or node.image is None:
            continue
        img = node.image
        name = Path(img.filepath_raw or img.name).name
        if not name.lower().endswith((".png", ".jpg", ".jpeg")):
            name = name + ".png"
        dest = OUT_DIR / "textures" / name
        saved = False
        try:
            if img.packed_file is not None:
                img.save_render(str(dest))
                saved = True
            elif img.filepath_raw and Path(img.filepath_raw).is_file():
                shutil.copyfile(img.filepath_raw, dest)
                saved = True
        except Exception:
            saved = False
        if saved and dest.is_file():
            try:
                size = img.size[0], img.size[1]
            except Exception:
                size = (0, 0)
            textures.append({"path": "textures/%s" % name, "width": int(size[0]), "height": int(size[1])})
            tex_map["baseColor"] = "textures/%s" % name
        else:
            tex_map["baseColor"] = "textures/%s" % name  # 文件缺失 -> 校验失败（materials）
    mat_rows.append({"name": mat.name, "textures": tex_map})
if not mat_rows:
    mat_rows = [{"name": "default", "textures": {}}]

# 4) 骨骼 / 蒙皮 / 动画
bones = []
skin_stats = {"weightedVertices": 0, "unweightedVertices": 0}
if TYPE == "pedestrian":
    if arms:
        arm = arms[0]
        for b in arm.data.bones:
            bones.append({"name": b.name, "parent": b.parent.name if b.parent else None})
        weighted = 0
        unweighted = 0
        for ob in vis_objs:
            for v in ob.data.vertices:
                if any(g.weight > 0 for g in v.groups):
                    weighted += 1
                else:
                    unweighted += 1
        skin_stats = {"weightedVertices": weighted, "unweightedVertices": unweighted}
    animations = []
    for act in bpy.data.actions:
        fr = act.frame_range
        frames = int(math.ceil(fr[1] - fr[0])) + 1 if fr and fr[1] > fr[0] else 0
        animations.append({"name": act.name, "frames": frames, "fps": int(fps)})
else:
    animations = []

# 5) 车轮（vehicle）：对象名 Wheel_fl|fr|rl|rr
wheels = []
if TYPE == "vehicle":
    for o in scene.objects:
        nm = o.name.lower()
        if nm.startswith("wheel_"):
            key = nm[len("wheel_"):][:2]
            if key in ("fl", "fr", "rl", "rr"):
                pos = o.matrix_world.translation
                dims = o.dimensions
                radius = max(dims.x, dims.z) / 2 if max(dims.x, dims.z) > 0 else 0.0
                wheels.append({"name": key, "position": [round(pos.x, 4), round(pos.y, 4), round(pos.z, 4)],
                               "radius": round(radius, 4)})

# 6) 交通灯灯面对象 Lens_<color>*
tl_faces = []
if TYPE == "traffic_light":
    for o in scene.objects:
        nm = o.name.lower()
        if nm.startswith("lens_"):
            for c in ("red", "yellow", "green"):
                if ("lens_%s" % c) in nm:
                    tl_faces.append({"color": c, "object": o.name, "controllable": True})

# 7) 包围盒
mn, mx = world_bounds(vis_objs)
dims = {"length": round(mx[0] - mn[0], 4), "width": round(mx[1] - mn[1], 4), "height": round(mx[2] - mn[2], 4)}
origin = [0.0, 0.0, round(mn[2], 4)]

parts = [{"name": o.name, "role": "body"} for o in vis_objs[:12]]

# 8) 碰撞体（来自 COL_ 对象）
collision = {}
if col_objs:
    cmn, cmx = world_bounds(col_objs)
    collision = {"type": "mesh", "objects": [o.name for o in col_objs],
                 "bounds": {"min": [round(v, 4) for v in cmn], "max": [round(v, 4) for v in cmx]}}

lic_spdx = str(scene.get("aw_license_spdx", "CC0-1.0"))
lic_source = str(scene.get("aw_license_source", "self-authored"))

manifest = {
    "schemaVersion": "aw-hil.model-package/1",
    "modelId": "pending", "version": 1, "type": TYPE,
    "name": scene.get("aw_model_name", BLEND.stem),
    "author": scene.get("aw_author", "blender-user"),
    "createdAt": datetime.now(timezone.utc).isoformat(),
    "sourceRoute": "blender",
    "license": {"spdx": lic_spdx, "source": lic_source},
    "units": "meter" if scene.unit_settings.system == "METRIC" else "unknown",
    "forwardAxis": str(scene.get("aw_forward_axis", "+X")),
    "upAxis": str(scene.get("aw_up_axis", "+Z")),
    "origin": origin,
    "bounds": {"min": [round(v, 4) for v in mn], "max": [round(v, 4) for v in mx]},
    "dimensions": dims,
    "meshes": {"count": len(vis_objs), "triangles": tris, "degenerateTriangles": deg},
    "parts": parts,
    "materials": mat_rows,
    "textures": textures,
    "collision": collision,
    "engineBlueprintId": None,
    "engineVerified": False,
}
if TYPE == "pedestrian":
    manifest["bones"] = bones
    manifest["skinning"] = skin_stats
    manifest["animations"] = animations
if TYPE == "vehicle":
    if wheels:
        manifest["wheels"] = wheels
        f = [w for w in wheels if w["name"] in ("fl", "fr")]
        r = [w for w in wheels if w["name"] in ("rl", "rr")]
        if len(f) == 2 and len(r) == 2:
            fx = (f[0]["position"][0] + f[1]["position"][0]) / 2
            rx = (r[0]["position"][0] + r[1]["position"][0]) / 2
            manifest["wheelbase"] = round(abs(fx - rx), 4)
            manifest["frontTrack"] = round(abs(f[0]["position"][1] - f[1]["position"][1]), 4)
            manifest["rearTrack"] = round(abs(r[0]["position"][1] - r[1]["position"][1]), 4)
if TYPE == "traffic_light":
    manifest["trafficLight"] = {"faces": tl_faces}

files = []
for p in sorted(OUT_DIR.rglob("*")):
    if p.is_file() and p.name != "manifest.json":
        files.append({"path": p.relative_to(OUT_DIR).as_posix(),
                      "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "size": p.stat().st_size})
manifest["files"] = files
(OUT_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
print("AW_EXTRACT_OK", TYPE, "meshes", len(vis_objs), "tris", tris, "bones", len(bones), "anims", len(animations))
