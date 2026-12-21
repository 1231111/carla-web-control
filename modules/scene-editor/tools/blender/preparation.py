"""Offline preparation of a hash-locked, clothed CC0 study. Never for uploads."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import zlib

import bpy
import numpy as np
from io_scene_fbx import encode_bin, parse_fbx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fbx_materials import child, encoded
from geometry import require
from run import sha


PROJECT_SHA256 = "f5fa9224fcb9d735f1918c7f82165da1acf19dcf4c5fc737f93c243103adba18"


def png_chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def png_rgb(pixels):
    height, width, _ = pixels.shape
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = b"".join(b"\0" + row.tobytes() for row in pixels)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr) + png_chunk(b"sRGB", b"\0")
            + png_chunk(b"IDAT", zlib.compress(rows, 9)) + png_chunk(b"IEND", b""))


def neutral_fabric(recipe):
    # Pixel-space recipe is specific to a reviewed atlas. The donor is the
    # matching unprinted back panel, using the same fibre pattern and colour.
    images = [im for im in bpy.data.images if im.packed_file
              and sha256(im.packed_file.data).hexdigest() == recipe["originalSha256"]]
    require(len(images) == 1, "待处理的衣物图集缺失或重复")
    image = images[0]
    require(list(image.size) == recipe["size"] and image.colorspace_settings.name == "sRGB"
            and not image.is_float, "衣物图集尺寸或像素格式不符")
    w, h = image.size
    pixels = np.empty(w*h*4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    rgb = np.rint(pixels.reshape(h, w, 4)[::-1] * 255).astype(np.uint8)
    original = rgb.copy()
    x, y = recipe["destinationCenter"]
    u, v = recipe["donorCenter"]
    radius, feather = recipe["radius"], recipe["feather"]
    size = radius + feather
    require(radius > 0 and feather > 0 and min(x, y, u, v) >= size
            and max(x, u)+size < w and max(y, v)+size < h, "无效的布料取样区域")
    donor = original[v-size:v+size+1, u-size:u+size+1, :3]
    patch = rgb[y-size:y+size+1, x-size:x+size+1, :3]
    row, col = np.ogrid[-size:size+1, -size:size+1]
    blend = np.clip((size - np.hypot(row, col))/feather, 0, 1)[:, :, None]
    patch[:] = np.rint(donor*blend + patch*(1-blend))
    require(np.array_equal(patch[blend[:, :, 0] == 1], donor[blend[:, :, 0] == 1]), "衣物图案未完全替换")
    # Only fill unused atlas space. The author, origin, CC0 notice and changes
    # are retained in the source profile and in the exported manifest.
    x0, y0, x1, y1 = recipe["margin"]["box"]
    sx, sy = recipe["margin"]["source"]
    rgb[y0:y1, x0:x1, :3] = original[sy:sy+y1-y0, sx:sx+x1-x0, :3]
    # Preserve the opaque RGB source layout. Adding an all-white alpha plane
    # changes FBX importer material settings even though every pixel is opaque.
    require(image.packed_file.data[24:26] == b"\x08\x02" and np.all(rgb[:, :, 3] == 255),
            "衣物原件并非不透明 RGB8 图集")
    data = png_rgb(rgb[:, :, :3])
    return data, int(np.any(original != rgb, axis=2).sum())


def prepare(study, output):
    cfg = json.loads((HERE / "profiles" / "pedestrian.json").read_bytes())
    recipe = cfg["preparation"]["fabric"]
    source = study / "pedestrian" / "study.blend"
    require(sha(source) == PROJECT_SHA256 == cfg["mapping"]["projectSha256"], "受信制作工程摘要不匹配")
    require(output.suffix.lower() == ".fbx" and not output.exists(), "需要新的 .fbx 输出路径")
    require(bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False) == {"FINISHED"},
            "行人样本制作工程无法打开")
    require(all(im.packed_file for im in bpy.data.images if im.source == "FILE"), "工程缺少打包纹理")
    data, count = neutral_fabric(recipe)
    replacement = sha256(data).hexdigest()
    require(replacement == cfg["mapping"]["garmentSha256"] and count == recipe["changedPixels"],
            "布料替换结果与已核准样本不符")
    # Replace exactly one packed Video. Do not transform any positions, UVs,
    # skin weights, material slots or other embedded files during this step.
    with TemporaryDirectory(dir=output.parent) as tmp:
        file = Path(tmp) / output.name
        status = bpy.ops.export_scene.fbx(
            filepath=str(file), object_types={"MESH", "ARMATURE"}, path_mode="COPY",
            embed_textures=True, bake_anim=False, add_leaf_bones=False, use_mesh_modifiers=False,
            use_custom_props=False, apply_scale_options="FBX_SCALE_UNITS")
        require(status == {"FINISHED"}, "制作工程导出失败")
        tree, version = parse_fbx.parse(str(file))
        slots = []
        for obj in child(tree, b"Objects").elems:
            if obj.id not in (b"Texture", b"Video"):
                continue
            rel = child(obj, b"RelativeFilename").props[0]
            child(obj, b"Filename" if obj.id == b"Video" else b"FileName").props[0] = rel
            for prop in child(obj, b"Properties70").elems:
                if prop.props[0] == b"Path":
                    prop.props[-1] = rel
            slots.extend(c for c in obj.elems if c.id == b"Content" and c.props[0])
        affected = [s for s in slots if sha256(s.props[0]).hexdigest() == recipe["originalSha256"]]
        require(len(affected) == 1, "原始衣物图集内嵌次数异常")
        affected[0].props[0] = data
        expected = {sha256(s.props[0]).hexdigest() for s in slots}
        encode_bin.write(str(file), encoded(tree), version)
        check, _ = parse_fbx.parse(str(file))
        actual = {sha256(c.props[0]).hexdigest() for obj in child(check, b"Objects").elems
                  for c in obj.elems if c.id == b"Content" and c.props[0]}
        require(actual == expected and replacement in actual and recipe["originalSha256"] not in actual,
                "衣物图集复读失败")
        with output.open("xb") as fp:
            fp.write(file.read_bytes())
    print(json.dumps(dict(garmentSha256=replacement, changedPixels=count,
                          projectSha256=PROJECT_SHA256, sourceSha256=sha(output))))


if __name__ == "__main__":
    prepare(*(Path(p).resolve() for p in sys.argv[sys.argv.index("--") + 1:]))
