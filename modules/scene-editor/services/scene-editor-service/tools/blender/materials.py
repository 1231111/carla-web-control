"""Explicit material processing and independent three-colour lamp checks."""
from __future__ import annotations

import bpy
import numpy as np
from mathutils import Matrix

from geometry import bounds, positions, require, shader, texture_digest, textures


def join_alpha(material):
    # The native FBX importer may create separate image nodes for the colour
    # and alpha of the same PNG. Share that sampler only if both UVs agree.
    inputs = shader(material).inputs
    base, alpha = inputs["Base Color"].links, inputs["Alpha"].links
    if not base or not alpha or alpha[0].from_socket.name != "Alpha":
        return False
    rgb, mask = base[0].from_node, alpha[0].from_node
    if rgb == mask or rgb.type != "TEX_IMAGE" or mask.type != "TEX_IMAGE":
        return False
    if any(n.inputs["Vector"].is_linked for n in (rgb, mask)):
        return False
    if any(getattr(rgb, k) != getattr(mask, k) for k in ("projection", "extension", "interpolation")):
        return False
    if texture_digest(rgb.image) != texture_digest(mask.image) or rgb.image.alpha_mode != mask.image.alpha_mode:
        return False
    material.node_tree.links.new(rgb.outputs["Alpha"], inputs["Alpha"])
    if not any(s.is_linked for s in mask.outputs):
        material.node_tree.nodes.remove(mask)
    return True


def clean_materials(objects, spec):
    blocked = set(spec.get("neutralImageSha256", []))
    changes = []
    for mat in {m for obj in objects.values() for m in obj.data.materials if m}:
        if join_alpha(mat):
            changes.append({"material": mat.name, "joinedImageAlpha": True})
    if blocked:
        found = set()
        for mat in {m for obj in objects.values() for m in obj.data.materials if m}:
            bsdf = shader(mat)
            for node in list(mat.node_tree.nodes):
                if node.type != "TEX_IMAGE":
                    continue
                digest = texture_digest(node.image)
                if digest not in blocked:
                    continue
                for out in node.outputs:
                    for link in list(out.links):
                        slot = link.to_socket.name
                        if slot == "Emission Color":
                            bsdf.inputs["Emission Strength"].default_value = 0
                            bsdf.inputs[slot].default_value = (0, 0, 0, 1)
                        elif slot == "Base Color":
                            bsdf.inputs[slot].default_value = (0.013, 0.013, 0.013, 1)
                        elif link.to_node.type == "NORMAL_MAP":
                            for normal in list(bsdf.inputs["Normal"].links):
                                mat.node_tree.links.remove(normal)
                        else:
                            raise ValueError("未识别的受限纹理用途：" + slot)
                changes.append({"material": mat.name, "removedImage": digest})
                found.add(digest)
                mat.node_tree.nodes.remove(node)
        require(found == blocked, "受限纹理映射与输入不符")
        for image in list(bpy.data.images):
            if image.packed_file and texture_digest(image) in blocked:
                bpy.data.images.remove(image, do_unlink=True)
    for name in spec.get("planarUV", []):
        require(name in objects, "待补 UV 网格缺失：" + name)
        m = objects[name].data
        require(not m.uv_layers and not any(textures(mat) for mat in m.materials),
                "禁止改写已有 UV 或替贴图表面猜测 UV")
        low, high = bounds({name: [v.co for v in m.vertices]})
        span = high-low
        axes = sorted(range(3), key=lambda n: span[n], reverse=True)[:2]
        require(min(span[n] for n in axes) > 1e-8, "无法创建平面 UV：" + name)
        layer = m.uv_layers.new()
        for loop in m.loops:
            v = m.vertices[loop.vertex_index].co
            layer.data[loop.index].uv = tuple((v[n]-low[n])/span[n] for n in axes)
        changes.append({"mesh": name, "uv": "planar", "axes": axes})
    return changes


def choose_head(objects, spec):
    selected = set(spec["meshes"])
    require(selected and selected.issubset(objects), "缺少灯体或灯面网格")
    subset = [objects[n] for n in selected]
    low, high = bounds(positions(subset))
    origin = (low+high)/2
    origin.z = low.z
    transforms = {obj.name: obj.matrix_world.copy() for obj in subset}
    for obj in subset:
        obj.parent = None
        obj.data = obj.data.copy()
        obj.data.transform(Matrix.Translation(-origin) @ transforms[obj.name])
        obj.matrix_world = Matrix.Identity(4)
    for obj in list(bpy.context.scene.objects):
        if obj.name not in selected:
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.view_layer.update()


def signal_rgb(image, color):
    # Measure actual non-transparent pixels. In HSV degrees wrap red over 0.
    import colorsys
    samples = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(samples)
    pixels = samples.reshape(-1, 4)
    require(np.isfinite(pixels).all() and pixels[:, 3].sum() > 0, "灯面为空或非有限值")
    rgb = np.average(pixels[:, :3], axis=0, weights=pixels[:, 3]).tolist()
    hue, sat, value = colorsys.rgb_to_hsv(*rgb)
    hue *= 360
    matches = {"red": hue < 30 or hue >= 330, "amber": 30 <= hue < 65, "green": 65 <= hue < 180}
    require(sat > 0 and value > 0 and matches[color], "发光贴图颜色与配置不符：" + color)
    return rgb


def verify_lights(objects, spec):
    slots = spec["slots"]
    require(set(slots) == {"red", "amber", "green"}, "三色灯面配置不完整")
    require(len({s["lens"] for s in slots.values()}) == 3, "三色灯面必须独立")
    require(len({s[k] for s in slots.values() for k in ("off", "on")}) == 6, "三色灯亮灭材质须相互独立")
    states = {}
    for color, slot in slots.items():
        obj = objects.get(slot["lens"])
        off, on = [bpy.data.materials.get(slot[k]) for k in ("off", "on")]
        require(obj and off and on and len(obj.data.polygons) > 0, "缺少灯面或亮灭材质：" + color)
        require(obj.data.materials[0] == off and all(f.material_index == 0 for f in obj.data.polygons),
                "灯面没有绑定声明的灭灯材质：" + color)
        strength = shader(on).inputs["Emission Strength"].default_value
        off_strength = shader(off).inputs["Emission Strength"].default_value
        require(strength > 0 and off_strength == 0, "发光强度不符合亮灭约束：" + color)
        color_input = shader(on).inputs["Emission Color"]
        require(textures(on) and textures(off) and color_input.is_linked, "亮灭贴图或发光接线缺失：" + color)
        require(color_input.links[0].from_node.type == "TEX_IMAGE", "发光颜色未连接原始纹理：" + color)
        image = color_input.links[0].from_node.image
        mean_rgb = signal_rgb(image, color)
        original = {n: o.material_slots[0].material for n, o in objects.items()}
        try:
            obj.data.materials[0] = on
            bpy.context.view_layer.update()
            changes = [n for n, o in objects.items() if o.material_slots[0].material != original[n]]
            require(changes == [obj.name] and obj.material_slots[0].material == on, "灯面联动或切换失败")
        finally:
            obj.data.materials[0] = off
            bpy.context.view_layer.update()
        require(all(o.material_slots[0].material == original[n] for n, o in objects.items()), "灯面无法复位")
        states[color] = {**slot, "onEmission": strength, "offEmission": off_strength,
                         "emissiveSha256": texture_digest(image), "meanRGB": mean_rgb, "restored": True}
    require(len({s["emissiveSha256"] for s in states.values()}) == 3, "灯面共用同一亮灯纹理")
    return states


def attach_variants(objects, spec):
    prefs = bpy.context.preferences.addons["io_scene_gltf2"].preferences
    prefs.KHR_materials_variants_ui = True
    variants = bpy.context.scene.gltf2_KHR_materials_variants_variants
    variants.clear()
    for i, (color, item) in enumerate(spec["slots"].items()):
        mesh = objects[item["lens"]].data
        row = variants.add()
        row.name = color
        row.variant_idx = i
        binding = mesh.gltf2_variant_mesh_data.add()
        binding.material_slot_index = 0
        binding.material = bpy.data.materials[item["on"]]
        binding.variants.add().variant.variant_idx = i


def attach_fbx_materials(objects):
    # FBX has no native KHR_materials_variants. Retain every alternate material
    # on its actual mesh as an additional slot with no faces assigned at rest.
    for obj in objects.values():
        mesh = obj.data
        for variant in getattr(mesh, "gltf2_variant_mesh_data", ()):
            require(variant.material, "材质变体缺少对应材质：" + obj.name)
            if mesh.materials.find(variant.material.name) < 0:
                mesh.materials.append(variant.material)
