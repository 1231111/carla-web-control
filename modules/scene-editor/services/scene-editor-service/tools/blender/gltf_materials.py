"""Retain glTF material extension data not handled by Blender 4.5's shader graph."""
from __future__ import annotations

import json
import struct
from hashlib import sha256

from geometry import glb_document, require


def image_bytes(doc, raw, index):
    image = doc["images"][doc["textures"][index]["source"]]
    view = doc["bufferViews"][image["bufferView"]]
    offset = view.get("byteOffset", 0)
    end = offset + view["byteLength"]
    require(view["buffer"] == 0 and 0 <= offset < end <= doc["buffers"][0]["byteLength"],
            "GLB 材质贴图超出缓冲区")
    start = 28 + struct.unpack_from("<I", raw, 12)[0]
    data = raw[start+offset:start+end]
    require(len(data) == view["byteLength"], "GLB 材质贴图损坏")
    return image["mimeType"], data


def glb_maps(path):
    doc, raw = glb_document(path), path.read_bytes()
    for mat in doc["materials"]:
        groups = [mat, mat.get("pbrMetallicRoughness", {}), *mat.get("extensions", {}).values()]
        for group in groups:
            for channel, item in group.items():
                if channel.endswith("Texture") and isinstance(item, dict):
                    yield mat["name"], channel, item, *image_bytes(doc, raw, item["index"])


def preserve_iridescence(source, target, spec):
    # KHR_materials_iridescence is not imported as Principled sockets by this
    # Blender build. Keep its scalar factors, texture, sampler and transform on
    # the same named material and remap all file-local indices.
    if source.suffix.lower() != ".glb":
        return []
    key = "KHR_materials_iridescence"
    src = glb_document(source)
    if key not in src.get("extensionsUsed", []):
        return []
    doc = glb_document(target)
    raw, original = target.read_bytes(), source.read_bytes()
    payload = bytearray(raw[28+struct.unpack_from("<I", raw, 12)[0]:])
    blocked = set(spec.get("neutralImageSha256", []))
    changes = []
    for mat in src["materials"]:
        ext = mat.get("extensions", {}).get(key)
        if ext is None:
            continue
        matches = [m for m in doc["materials"] if m["name"] == mat.get("name")]
        require(len(matches) == 1, "虹彩材质匹配失败")
        out = matches[0]
        for slot in ("iridescenceTexture", "iridescenceThicknessTexture"):
            if slot not in ext:
                continue
            info = ext[slot]
            index = info["index"]
            mime, data = image_bytes(src, original, index)
            require(sha256(data).hexdigest() not in blocked, "虹彩通道包含受限图像")
            tex = src["textures"][index].copy()
            if "sampler" in tex:
                samplers = doc.setdefault("samplers", [])
                samplers.append(src["samplers"][tex["sampler"]])
                tex["sampler"] = len(samplers)-1
            payload.extend(b"\0" * (-len(payload) % 4))
            doc["bufferViews"].append(dict(buffer=0, byteOffset=len(payload), byteLength=len(data)))
            payload.extend(data)
            doc["images"].append(dict(bufferView=len(doc["bufferViews"])-1, mimeType=mime))
            tex["source"] = len(doc["images"])-1
            doc["textures"].append(tex)
            info["index"] = len(doc["textures"])-1
            for name in info.get("extensions", {}):
                if name not in doc["extensionsUsed"]:
                    doc["extensionsUsed"].append(name)
        out.setdefault("extensions", {})[key] = ext
        changes.append(dict(material=out["name"], retainedExtension=key))
    require(changes, "输入声明虹彩材质但未提供材质")
    if key not in doc["extensionsUsed"]:
        doc["extensionsUsed"].append(key)
    if key in src.get("extensionsRequired", []):
        doc.setdefault("extensionsRequired", []).append(key)
    doc["buffers"][0]["byteLength"] = len(payload)
    payload.extend(b"\0" * (-len(payload) % 4))
    text = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    header = struct.pack("<4sIII4s", b"glTF", 2, 28+len(text)+len(payload), len(text), b"JSON")
    target.write_bytes(header + text + struct.pack("<I4s", len(payload), b"BIN\0") + payload)
    require(glb_document(target) == doc, "虹彩材质信息复读失败")
    return changes
