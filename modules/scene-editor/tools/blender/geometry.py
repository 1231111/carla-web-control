"""Blender 4.5 geometry and interchange checks. Only self-contained binary files."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import PureWindowsPath
import struct

import bpy
from mathutils import Vector

from run import sha, unique


def require(condition, message):
    if not condition:
        raise ValueError(message)


def glb_document(path):
    raw = path.read_bytes()
    require(len(raw) >= 28 and struct.unpack_from("<4sII", raw) == (b"glTF", 2, len(raw)), "GLB 文件头无效")
    size, tag = struct.unpack_from("<I4s", raw, 12)
    require(tag == b"JSON" and 28 + size <= len(raw), "GLB JSON 块无效")
    data = json.loads(raw[20:20+size], object_pairs_hook=unique)
    count, tag = struct.unpack_from("<I4s", raw, 20 + size)
    require(tag == b"BIN\0" and count == len(raw) - 28 - size, "GLB 二进制块无效")
    require(data["asset"]["version"] == "2.0" and len(data["buffers"]) == 1, "要求 GLB 2.0 单缓冲区")
    resources = data["buffers"] + data.get("images", [])
    require(all("uri" not in item for item in resources), "禁止外部纹理或缓冲区")
    require(all("bufferView" in item for item in data.get("images", [])), "GLB 贴图必须内嵌")
    return data


def check_fbx(path):
    # Blender looks up file references even when the texture is packed.
    # Reject external file references prior to the import operator.
    from io_scene_fbx import parse_fbx

    tree, _ = parse_fbx.parse(str(path))
    objects = next(node for node in tree.elems if node.id == b"Objects")
    packed, wanted = set(), set()
    for o in objects.elems:
        if o.id not in (b"Video", b"Texture"):
            continue
        names = [p.props[0].decode() for p in o.elems if p.id.lower() == b"relativefilename"]
        require(len(names) == 1, "FBX 纹理须有唯一相对文件名")
        rel = PureWindowsPath(names[0])
        require(rel.parts and not rel.anchor and ".." not in rel.parts and ":" not in names[0]
                and not rel.is_reserved(), "FBX 纹理路径不安全")
        require(not path.parent.joinpath(*rel.parts).exists(), "FBX 不能依赖外部纹理")
        wanted.add(rel)
        if o.id == b"Video" and any(p.id == b"Content" and p.props[0] for p in o.elems):
            packed.add(rel)
    require(packed and packed == wanted, "FBX 缺少内嵌贴图")


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == ".glb":
        glb_document(path)
        result = bpy.ops.import_scene.gltf(filepath=str(path), import_pack_images=True, disable_bone_shape=True, bone_heuristic="BLENDER")
    elif path.suffix.lower() == ".fbx":
        check_fbx(path)
        result = bpy.ops.import_scene.fbx(filepath=str(path), use_image_search=False, use_anim=False,
                                         use_custom_props=False, ignore_leaf_bones=False)
    else:
        raise ValueError("只支持 GLB 和二进制 FBX")
    require(result == {"FINISHED"}, "Blender 无法导入资产")
    bpy.context.view_layer.update()
    require(meshes(), "资产没有可见网格")


def meshes():
    return {o.name: o for o in bpy.context.scene.objects if o.type == "MESH"}


def positions(objects):
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    result = {}
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        world = evaluated.matrix_world
        result[obj.name] = [world @ v.co for v in evaluated.data.vertices]
    return result


def bounds(positions_by_name):
    pts = [p for group in positions_by_name.values() for p in group]
    require(pts and all(math.isfinite(x) for p in pts for x in p), "网格顶点为空或非有限数")
    return Vector(map(min, zip(*pts))), Vector(map(max, zip(*pts)))


def vec(values):
    return [round(v, 7) for v in values]


def dimensions(box):
    size = box[1] - box[0]
    require(all(0.0001 < n < 1000 for n in size), "无效的模型米制范围")
    return dict(lengthM=round(size.y, 6), widthM=round(size.x, 6), heightM=round(size.z, 6))


def collision(box):
    return {"shape": "box", "dimensions": dimensions(box),
            "center": dict(zip("xyz", vec((box[0]+box[1])/2)))}


def collider_name(anchor):
    return "UCX_" + anchor + "_00"


def add_collider(box, anchor):
    require(anchor in meshes() and len(collider_name(anchor).encode()) <= 63, "碰撞主体无效")
    low, high = box
    bpy.ops.mesh.primitive_cube_add(size=1, location=(low+high)/2)
    obj = bpy.context.object
    obj.name = collider_name(anchor)
    obj.data.name = obj.name
    obj.scale = high-low
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return obj


def shader(mat):
    require(mat and mat.use_nodes, "材料未使用 PBR 着色器")
    nodes = [n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED" and n.outputs[0].is_linked]
    require(len(nodes) == 1, f"材质 {mat.name} 缺少唯一有效的 Principled BSDF")
    return nodes[0]


def texture_digest(image):
    require(image and image.packed_file and min(image.size) > 0, "缺失、空白或未嵌入的图像文件")
    return hashlib.sha256(image.packed_file.data).hexdigest()


def textures(material):
    shader(material)
    return {texture_digest(n.image) for n in material.node_tree.nodes if n.type == "TEX_IMAGE"}


def validate_visual(objects):
    material_names, images, layout = set(), set(), {}
    require(objects, "没有视觉网格")
    for name, obj in objects.items():
        m = obj.data
        require(len(m.vertices) >= 3 and len(m.loop_triangles) and sum(p.area for p in m.polygons) > 1e-12,
                f"空物体或退化网格：{name}")
        require(not obj.hide_render and not name.startswith("UCX_"), f"不可见或保留名称网格：{name}")
        require(m.uv_layers.active is not None, f"网格缺少 UV：{name}")
        for layer in m.uv_layers:
            require(all(math.isfinite(c) for loop in layer.data for c in loop.uv), f"UV 非有限：{name}")
        used = {p.material_index for p in m.polygons}
        require(used and max(used) < len(m.materials), f"网格缺少材质：{name}")
        for i in used:
            mat = m.materials[i]
            images.update(textures(mat))
            material_names.add(mat.name)
        layout[name] = {"triangles": len(m.loop_triangles), "uvLayers": len(m.uv_layers),
                        "materials": sorted(m.materials[i].name for i in used)}
    require(images, "模型缺少嵌入的 PBR 纹理")
    return {"meshes": layout, "meshCount": len(objects), "materials": sorted(material_names),
            "textureSha256": sorted(images), "triangles": sum(x["triangles"] for x in layout.values())}


def export_glb(path, attribution):
    result = bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", export_apply=False, export_skins=True,
        export_all_influences=True, export_animations=False, export_copyright=attribution,
        export_materials="EXPORT", export_texcoords=True, export_normals=True,
        export_cameras=False, export_lights=False)
    require(result == {"FINISHED"}, "GLB 导出失败")
    glb_document(path)


def export_fbx(path):
    # GLB imports have anonymous images. FBX de-duplicates images by path.
    for image in bpy.data.images:
        if image.packed_file:
            ext = ".jpg" if image.file_format == "JPEG" else ".png"
            image.filepath_raw = "//" + texture_digest(image)[:32] + ext
    result = bpy.ops.export_scene.fbx(
        filepath=str(path), object_types={"MESH", "ARMATURE"},
        use_mesh_modifiers=False, add_leaf_bones=False, use_custom_props=False,
        path_mode="COPY", embed_textures=True, bake_anim=False,
        apply_scale_options="FBX_SCALE_UNITS", axis_forward="-Y", axis_up="Z")
    require(result == {"FINISHED"}, "FBX 导出失败")


def artifact(path):
    return dict(fileName=path.name, sha256=sha(path), bytes=path.stat().st_size)
