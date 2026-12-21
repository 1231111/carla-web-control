"""Retain PBR maps that Blender's legacy FBX Phong exporter cannot express.

Attach actual embedded Video + Texture objects via material properties. Preserve
the UV set and channel semantics in the manifest. Check them again from disk
separately from Blender's native FBX importer (which ignores extension slots).
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from hashlib import sha256

from io_scene_fbx import data_types, encode_bin, parse_fbx

from geometry import require
from gltf_materials import glb_maps


def child(node, key):
    return next(e for e in node.elems if e.id == key)


def encoded(node):
    new = encode_bin.FBXElem(node.id)
    for code, value in zip(node.props_type, node.props):
        name = next(k.lower() for k, c in vars(data_types).items() if k.isupper() and c == code)
        getattr(new, "add_" + name)(value)
    new.elems = [encoded(e) for e in node.elems]
    return new


def node(kind, args, codes):
    return parse_fbx.FBXElem(kind, list(args), bytearray(codes), [])


def graph(tree):
    objects = child(tree, b"Objects").elems
    edges = child(tree, b"Connections").elems
    material = {o.props[0]: o.props[1].split(b"\0")[0].decode() for o in objects if o.id == b"Material"}
    videos = {o.props[0]: o for o in objects if o.id == b"Video"}
    media = {}
    for video in videos.values():
        for content in video.elems:
            if content.id == b"Content" and content.props[0]:
                media[child(video, b"RelativeFilename").props[0]] = sha256(content.props[0]).hexdigest()
    textures = {edge.props[2]: media[child(videos[edge.props[1]], b"RelativeFilename").props[0]]
                for edge in edges if edge.props[0] == b"OO" and edge.props[1] in videos}
    bindings = {(material[edge.props[2]], edge.props[3].decode()): textures[edge.props[1]]
                for edge in edges if edge.props[0] == b"OP" and edge.props[1] in textures}
    return {name: key for key, name in material.items()}, bindings


def add_pbr(fbx, glb):
    tree, version = parse_fbx.parse(str(fbx))
    objects = child(tree, b"Objects").elems
    connections = child(tree, b"Connections").elems
    mats, bindings = graph(tree)
    next_id = max(o.props[0] for o in objects) + 1
    definitions = child(tree, b"Definitions")
    videos = {}
    extra = Counter()
    expected = []
    for name, channel, item, mime, data in glb_maps(glb):
        require(name in mats, f"FBX 材料不存在：{name}")
        digest = sha256(data).hexdigest()
        native_slot = {"baseColorTexture": "DiffuseColor", "normalTexture": "NormalMap",
                       "emissiveTexture": "EmissiveColor"}.get(channel)
        prop = native_slot or "glTF_" + channel
        native = bindings.get((name, prop)) == digest
        if not native:
            # The core FBX shader doesn't support packed metallic/roughness or
            # separate UV1 occlusion. Keep named properties for the UE importer.
            require((name, prop) not in bindings, "FBX 材质通道冲突")
            require(mime in ("image/png", "image/jpeg"), "FBX 只支持嵌入 PNG 或 JPEG 贴图")
            suffix = ".png" if mime == "image/png" else ".jpg"
            rel = (fbx.stem + ".fbm\\" + digest[:32] + suffix).encode()
            if digest not in videos:
                video = deepcopy(child(child(tree, b"Objects"), b"Video"))
                video.props[:2] = [next_id, digest[:24].encode() + b"\0\x01Video"]
                child(video, b"Content").props[0] = data
                objects.append(video)
                videos[digest] = video
                next_id += 1
                extra[b"Video"] += 1
            video = videos[digest]
            child(video, b"RelativeFilename").props[0] = rel
            tex = deepcopy(child(child(tree, b"Objects"), b"Texture"))
            tex.props[:2] = [next_id, channel.encode() + b"\0\x01Texture"]
            child(tex, b"TextureName").props[0] = tex.props[1]
            child(tex, b"Media").props[0] = video.props[1]
            child(tex, b"RelativeFilename").props[0] = rel
            child(tex, b"Properties70").elems.clear()
            objects.append(tex)
            extra[b"Texture"] += 1
            connections.append(node(b"C", (b"OO", video.props[0], next_id), b"SLL"))
            connections.append(node(b"C", (b"OP", next_id, mats[name], prop.encode()), b"SLLS"))
            if prop.startswith("glTF_"):
                material = next(o for o in objects if o.props[0] == mats[name])
                child(material, b"Properties70").elems.append(
                    node(b"P", (prop.encode(), b"Color", b"", b"AU", 1., 1., 1.), b"SSSSDDD"))
            next_id += 1
            bindings[name, prop] = digest
        expected.append(dict(material=name, texture=channel, fbxProperty=prop, sha256=digest,
                             uvSet=item.get("texCoord", 0), metadata=item,
                             supplemental=not native))
    for o in objects:
        if o.id in (b"Video", b"Texture"):
            rel = child(o, b"RelativeFilename").props[0]
            child(o, b"Filename" if o.id == b"Video" else b"FileName").props[0] = rel
            for p in child(o, b"Properties70").elems:
                if p.props[0] == b"Path":
                    p.props[-1] = rel
    for entry in definitions.elems:
        if entry.id == b"ObjectType" and entry.props[0] in extra:
            child(entry, b"Count").props[0] += extra[entry.props[0]]
    child(definitions, b"Count").props[0] += sum(extra.values())
    encode_bin.write(str(fbx), encoded(tree), version)
    return expected


def verify_pbr(fbx, expected):
    tree, _ = parse_fbx.parse(str(fbx))
    _, bindings = graph(tree)
    require(expected, "FBX 材质贴图清单为空")
    stored = {sha256(c.props[0]).hexdigest() for obj in child(tree, b"Objects").elems
              for c in obj.elems if c.id == b"Content" and c.props[0]}
    require(stored == {row["sha256"] for row in expected}, "FBX 含未登记的图像或有图像缺失")
    for row in expected:
        key = row["material"], row["fbxProperty"]
        require(bindings.get(key) == row["sha256"], "FBX 贴图数据或材质关联异常：" + row["material"])
    return {"bindings": len(expected), "embeddedImages": len({r["sha256"] for r in expected}),
            "supplementalSlots": sorted({r["fbxProperty"] for r in expected if r["supplemental"]})}
