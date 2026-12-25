# -*- coding: utf-8 -*-
"""AW-HIL 模型工作室 —— 参数化生成（Blender headless）

用法: blender --background --factory-startup --python generate.py -- <spec.json> <out_dir>

spec.json: {"type": "...", "spec": {...}}
产出: model.glb / model.fbx / model.blend / textures/*.png / manifest.json
"""
import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SPEC_PATH = Path(argv[0])
OUT_DIR = Path(argv[1])
PAYLOAD = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
TYPE = PAYLOAD["type"]
S = PAYLOAD["spec"]

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
scene.unit_settings.length_unit = "METERS"
scene.render.fps = 24
OUT_DIR.mkdir(parents=True, exist_ok=True)
(OUT_DIR / "textures").mkdir(exist_ok=True)


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def make_texture(path: Path, rgb):
    size = 64
    img = bpy.data.images.new("tex_%s" % path.stem, width=size, height=size, alpha=False)
    px = []
    for y in range(size):
        for x in range(size):
            k = 0.86 + 0.10 * (((x // 8) + (y // 8)) % 2)
            px.extend([min(1.0, rgb[0] * k), min(1.0, rgb[1] * k), min(1.0, rgb[2] * k), 1.0])
    img.pixels = px
    img.filepath_raw = str(path)
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def make_material(name, rgb, tex_path=None, rough=0.6, metal=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if tex_path is not None:
        img = bpy.data.images.load(str(tex_path))
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = img
        mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def assign(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def add_cube(name, dims, loc, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    ob = bpy.context.active_object
    ob.name = name
    ob.scale = dims
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return ob


def add_cylinder(name, radius, depth, loc, rot=(0, 0, 0), verts=16):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=depth, location=loc, rotation=rot)
    ob = bpy.context.active_object
    ob.name = name
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return ob


def add_sphere(name, radius, loc):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, location=loc, segments=16, ring_count=10)
    ob = bpy.context.active_object
    ob.name = name
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return ob


def join(objs, name):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    ob.name = name
    ob.data.name = name
    return ob


def world_bounds(objs):
    mn = [float("inf")] * 3
    mx = [float("-inf")] * 3
    for ob in objs:
        if ob.type != "MESH":
            continue
        for v in ob.data.vertices:
            w = ob.matrix_world @ v.co
            for i in range(3):
                mn[i] = min(mn[i], w[i])
                mx[i] = max(mx[i], w[i])
    return mn, mx


def mesh_stats(objs):
    count = 0
    tris = 0
    deg = 0
    for ob in objs:
        if ob.type != "MESH":
            continue
        count += 1
        me = ob.data
        me.calc_loop_triangles()
        tris += len(me.loop_triangles)
        for poly in me.polygons:
            if poly.area < 1e-9:
                deg += 1
    return count, tris, deg


def skin_stats(mesh_ob):
    weighted = 0
    unweighted = 0
    for v in mesh_ob.data.vertices:
        if any(g.weight > 0 for g in v.groups):
            weighted += 1
        else:
            unweighted += 1
    return weighted, unweighted


def make_armature(name, bones):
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
    return obj


# ---------------------------------------------------------------------------
mesh_objs = []
materials = []
parts = []
collision = {}
extras = {}
armature_obj = None

if TYPE == "pedestrian":
    H = S["height"]
    build = S["build"]
    SW = S["shoulderWidth"]
    headH = S["headRatio"] * H
    legL = S["legLength"]
    armL = S["armLength"]
    torsoH = max(0.25, H - legL - headH)
    torsoR = SW * 0.42 * build
    legR = 0.075 * build
    armR = 0.045 * build
    rgb = hex_rgb(S["clothColor"])
    tex = OUT_DIR / "textures" / "cloth_albedo.png"
    make_texture(tex, rgb)
    cloth = make_material("cloth", rgb, tex)
    materials.append({"name": "cloth", "textures": {"baseColor": "textures/cloth_albedo.png"}})

    parts_objs = []
    for side in (1, -1):
        parts_objs.append(add_cylinder("Leg_%s" % ("L" if side > 0 else "R"), legR, legL,
                                       (side * 0.10 * build, 0, legL / 2)))
    torso = add_cylinder("Torso", torsoR, torsoH, (0, 0, legL + torsoH / 2))
    torso.scale = (1.0, 0.68, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    parts_objs.append(torso)
    parts_objs.append(add_sphere("Head", headH / 2, (0, 0, legL + torsoH + headH / 2)))
    for side in (1, -1):
        parts_objs.append(add_cylinder("Arm_%s" % ("L" if side > 0 else "R"), armR, armL,
                                       (side * (SW / 2 + armL / 2), 0, legL + torsoH * 0.85),
                                       rot=(0, math.pi / 2, 0)))
    body = join(parts_objs, "Body")
    assign(body, cloth)
    mesh_objs.append(body)
    parts.extend([{"name": "Body", "role": "body"}])

    shoulderZ = legL + torsoH * 0.85
    bones = [
        {"name": "root", "parent": None, "head": (0, 0, 0), "tail": (0, 0, legL)},
        {"name": "spine", "parent": "root", "head": (0, 0, legL), "tail": (0, 0, legL + torsoH * 0.5)},
        {"name": "chest", "parent": "spine", "head": (0, 0, legL + torsoH * 0.5), "tail": (0, 0, legL + torsoH)},
        {"name": "head", "parent": "chest", "head": (0, 0, legL + torsoH), "tail": (0, 0, H)},
        {"name": "upper_arm.L", "parent": "chest", "head": (SW / 2, 0, shoulderZ), "tail": (SW / 2 + armL, 0, shoulderZ)},
        {"name": "upper_arm.R", "parent": "chest", "head": (-SW / 2, 0, shoulderZ), "tail": (-SW / 2 - armL, 0, shoulderZ)},
        {"name": "leg.L", "parent": "root", "head": (0.10 * build, 0, legL), "tail": (0.10 * build, 0, 0.02)},
        {"name": "leg.R", "parent": "root", "head": (-0.10 * build, 0, legL), "tail": (-0.10 * build, 0, 0.02)},
    ]
    armature_obj = make_armature("Armature", bones)
    bpy.ops.object.select_all(action="DESELECT")
    body.select_set(True)
    armature_obj.select_set(True)
    bpy.context.view_layer.objects.active = armature_obj
    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    except Exception:
        bpy.ops.object.parent_set(type="ARMATURE_NAME")
    # 确保每个顶点都有权重（自动权重失败时按整体绑定到 chest）
    me = body.data
    if any(not any(g.weight > 0 for g in v.groups) for v in me.vertices):
        for gname in ("chest",):
            vg = body.vertex_groups.get(gname) or body.vertex_groups.new(name=gname)
            vg.add([v.index for v in me.vertices], 1.0, "REPLACE")

    # 动画：walk / idle / run
    anim_name = S["animation"]
    amp = {"walk": 0.55, "run": 0.95, "idle": 0.12}[anim_name]
    frames = 24
    scene.frame_start = 1
    scene.frame_end = frames
    armature_obj.animation_data_create()
    action = bpy.data.actions.new(anim_name)
    armature_obj.animation_data.action = action
    targets = {"leg.L": (amp, 0.0), "leg.R": (-amp, 0.0),
               "upper_arm.L": (-amp * 0.8, 0.0), "upper_arm.R": (amp * 0.8, 0.0)}
    for f in range(1, frames + 1):
        phase = 2 * math.pi * (f - 1) / frames
        for bname, (a, _) in targets.items():
            pb = armature_obj.pose.bones.get(bname)
            if pb is None:
                continue
            pb.rotation_mode = "XYZ"
            pb.rotation_euler[0] = a * math.sin(phase)
            if anim_name == "run":
                pb.rotation_euler[0] *= 1.2
            pb.keyframe_insert("rotation_euler", frame=f)
    extras["bones"] = [{"name": b["name"], "parent": b["parent"]} for b in bones]
    extras["animations"] = [{"name": anim_name, "frames": frames, "fps": 24}]
    collision = {"type": "capsule", "radius": max(torsoR, 0.2), "height": H}

elif TYPE == "vehicle":
    L, W, H = S["length"], S["width"], S["height"]
    wb, ft, rt = S["wheelbase"], S["frontTrack"], S["rearTrack"]
    wr, ww = S["wheelRadius"], S["wheelWidth"]
    rgb = hex_rgb(S["bodyColor"])
    tex = OUT_DIR / "textures" / "body.png"
    make_texture(tex, rgb)
    paint = make_material("paint", rgb, tex, rough=0.35, metal=0.2 if S["bodyMaterial"] == "metal" else 0.0)
    rub = make_material("rubber", (0.05, 0.05, 0.05))
    lamp_mat = make_material("lamp", (1.0, 0.95, 0.8))
    materials.append({"name": "paint", "textures": {"baseColor": "textures/body.png"}})
    materials.append({"name": "rubber", "textures": {}})
    materials.append({"name": "lamp", "textures": {}})

    bodyH = H * 0.72
    body = add_cube("Body", (L, W, bodyH), (0, 0, H - bodyH / 2))
    bpy.context.view_layer.objects.active = body
    body.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    assign(body, paint)
    mesh_objs.append(body)
    parts.append({"name": "Body", "role": "body"})

    for nm, (x, y) in {"fl": (wb / 2, -ft / 2), "fr": (wb / 2, ft / 2),
                       "rl": (-wb / 2, -rt / 2), "rr": (-wb / 2, rt / 2)}.items():
        wheel = add_cylinder("Wheel_%s" % nm, wr, ww, (x, y, wr), rot=(math.pi / 2, 0, 0))
        assign(wheel, rub)
        mesh_objs.append(wheel)
        parts.append({"name": "Wheel_%s" % nm, "role": "wheel"})

    for side, nm in ((1, "L"), (-1, "R")):
        lamp = add_cube("LampFront_%s" % nm, (0.06, 0.20, 0.10),
                        (L / 2 - 0.03, side * W * 0.32, H * 0.55))
        assign(lamp, lamp_mat)
        mesh_objs.append(lamp)
        parts.append({"name": "LampFront_%s" % nm, "role": "lamp"})

    extras["wheels"] = [
        {"name": "fl", "position": [wb / 2, -ft / 2, wr], "radius": wr},
        {"name": "fr", "position": [wb / 2, ft / 2, wr], "radius": wr},
        {"name": "rl", "position": [-wb / 2, -rt / 2, wr], "radius": wr},
        {"name": "rr", "position": [-wb / 2, rt / 2, wr], "radius": wr},
    ]
    extras["wheelbase"] = wb
    extras["frontTrack"] = ft
    extras["rearTrack"] = rt
    collision = {"type": "box", "length": L, "width": W, "height": bodyH}

elif TYPE == "traffic_light":
    ph, arm, heads, dia = S["poleHeight"], S["armLength"], S["headCount"], S["lensDiameter"]
    dirs = {"right": 1, "left": -1, "front": 0}
    side = dirs.get(S["mountDir"], 1)
    pole_mat = make_material("pole", (0.35, 0.37, 0.40), rough=0.4, metal=0.5)
    housing = make_material("housing", (0.08, 0.08, 0.09))
    lens_colors = {"red": (1.0, 0.1, 0.1), "yellow": (1.0, 0.85, 0.1), "green": (0.1, 0.8, 0.2)}
    lens_mats = {c: make_material("lens_%s" % c, rgb) for c, rgb in lens_colors.items()}
    materials.append({"name": "pole", "textures": {}})
    materials.append({"name": "housing", "textures": {}})
    for c in ("red", "yellow", "green"):
        materials.append({"name": "lens_%s" % c, "textures": {}})

    pole = add_cylinder("Pole", 0.08, ph, (0, 0, ph / 2))
    assign(pole, pole_mat)
    mesh_objs.append(pole)
    parts.append({"name": "Pole", "role": "pole"})
    if arm > 0:
        arm_ob = add_cube("Arm", (0.10, arm, 0.10), (0, side * arm / 2, ph))
        assign(arm_ob, pole_mat)
        mesh_objs.append(arm_ob)
        parts.append({"name": "Arm", "role": "arm"})

    faces = []
    for h_idx in range(int(heads)):
        hx = 0.0
        hy = side * arm if arm > 0 else 0.0
        hz = ph - 0.2 - h_idx * 0.9
        head = add_cube("Head_%d" % (h_idx + 1), (0.34, 0.30, 0.95), (hx, hy, hz))
        assign(head, housing)
        mesh_objs.append(head)
        parts.append({"name": "Head_%d" % (h_idx + 1), "role": "head"})
        for j, color in enumerate(("red", "yellow", "green")):
            lz = hz + 0.30 - j * 0.30
            lens = add_cylinder("Lens_%s_%d" % (color, h_idx + 1), dia / 2, 0.05,
                                (hx + 0.175, hy, lz), rot=(0, math.pi / 2, 0), verts=16)
            assign(lens, lens_mats[color])
            mesh_objs.append(lens)
            faces.append({"color": color, "object": lens.name, "head": h_idx + 1,
                          "controllable": True, "material": "lens_%s" % color})
            parts.append({"name": lens.name, "role": "lens", "color": color})
    extras["trafficLight"] = {"faces": faces,
                              "phaseTemplate": S["phaseTemplate"],
                              "signalBinding": {"phaseTemplate": S["phaseTemplate"],
                                                "controller": "to-bind-on-import"}}
    collision = {"type": "compound", "post": {"radius": 0.08, "height": ph},
                 "head": {"count": int(heads)}}

else:  # building / obstacle
    L, W, H = S["length"], S["width"], S["height"]
    rgb = (0.55, 0.57, 0.60) if TYPE == "building" else (0.8, 0.55, 0.2)
    wall = make_material("wall" if TYPE == "building" else "body", rgb, rough=0.8)
    materials.append({"name": wall.name, "textures": {}})
    body = add_cube("Body", (L, W, H), (0, 0, H / 2))
    assign(body, wall)
    mesh_objs.append(body)
    parts.append({"name": "Body", "role": "body"})
    if TYPE == "building" and S.get("openings"):
        frames = make_material("window", (0.25, 0.35, 0.5), rough=0.2)
        materials.append({"name": "window", "textures": {}})
        floors = int(S.get("floors", 1))
        band_h = 0.6
        for i in range(floors):
            z = (i + 0.55) * (H / floors)
            if z + band_h / 2 > H:
                break
            band = add_cube("WindowBand_%d" % i, (L * 0.86, W * 0.86 + 0.02, band_h), (0, 0, z))
            assign(band, frames)
            mesh_objs.append(band)
            parts.append({"name": band.name, "role": "window"})
    collision = {"type": "box", "length": L, "width": W, "height": H}

# ---------------------------------------------------------------------------
# 导出
glb_path = OUT_DIR / "model.glb"
fbx_path = OUT_DIR / "model.fbx"
blend_path = OUT_DIR / "model.blend"

bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB", use_selection=False)
bpy.ops.export_scene.fbx(filepath=str(fbx_path), use_selection=False)
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

mn, mx = world_bounds(mesh_objs)
mesh_count, tris, deg = mesh_stats(mesh_objs)
dims = {"length": round(mx[0] - mn[0], 4), "width": round(mx[1] - mn[1], 4), "height": round(mx[2] - mn[2], 4)}

# 落地修正说明：所有生成体都是 z>=0 落地，并保证 origin 取包围盒最低点
origin = [0.0, 0.0, round(mn[2], 4)]

manifest = {
    "schemaVersion": "aw-hil.model-package/1",
    "modelId": "pending", "version": 1, "type": TYPE,
    "name": "%s-%s" % (TYPE, S.get("animation") or S.get("bodyColor") or "model"),
    "author": "aw-hil-model-studio",
    "createdAt": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
    "sourceRoute": "parametric",
    "license": {"spdx": "CC0-1.0", "source": "AW-HIL 参数化模板（自有）", "note": "由仓库内模板脚本生成"},
    "units": "meter", "forwardAxis": "+X", "upAxis": "+Z",
    "origin": origin,
    "bounds": {"min": [round(v, 4) for v in mn], "max": [round(v, 4) for v in mx]},
    "dimensions": dims,
    "meshes": {"count": mesh_count, "triangles": tris, "degenerateTriangles": deg},
    "parts": parts,
    "materials": materials,
    "collision": collision,
    "textures": [{"path": "textures/%s" % p.name, "width": 64, "height": 64}
                 for p in sorted((OUT_DIR / "textures").glob("*.png"))],
    "engineBlueprintId": None,
    "engineVerified": False,
}
if TYPE == "pedestrian":
    manifest["bones"] = extras["bones"]
    manifest["animations"] = extras["animations"]
    wv, uv = skin_stats(mesh_objs[0])
    manifest["skinning"] = {"weightedVertices": wv, "unweightedVertices": uv}
elif TYPE == "vehicle":
    for k in ("wheels", "wheelbase", "frontTrack", "rearTrack"):
        manifest[k] = extras[k]
elif TYPE == "traffic_light":
    manifest["trafficLight"] = extras["trafficLight"]

# files（不含 manifest.json 自身）
files = []
for p in sorted(OUT_DIR.rglob("*")):
    if not p.is_file():
        continue
    rel = p.relative_to(OUT_DIR).as_posix()
    if rel in ("manifest.json",):
        continue
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    files.append({"path": rel, "sha256": h, "size": p.stat().st_size})
manifest["files"] = files

(OUT_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
print("AW_GENERATE_OK", TYPE, "tris", tris, "dims", dims, "origin", origin)
