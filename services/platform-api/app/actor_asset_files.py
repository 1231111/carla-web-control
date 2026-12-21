"""Bounded immutable GLB originals owned by the platform, never XML source files."""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import tempfile

MAX_ASSET_BYTES = 16 * 1024 * 1024
MAX_VALIDATED_COMPONENTS = 4 * 1024 * 1024
SHA_RE = re.compile(r"^[0-9a-f]{64}$")

def require(value, message):
    if not value: raise ValueError(message)

def integer(value, minimum=0): return type(value) is int and minimum <= value <= MAX_ASSET_BYTES

def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "glTF JSON 含重复字段")
        result[key] = value
    return result

def validate_glb(raw: bytes) -> dict:
    """Self-contained triangle-mesh subset. Reject unsupported decoding explicitly."""
    require(type(raw) is bytes and 28 <= len(raw) <= MAX_ASSET_BYTES, "Actor 原件须为非空且不超过 16 MiB 的 GLB")
    require(raw[:4] == b'glTF' and struct.unpack_from('<I', raw, 4)[0] == 2, "仅支持自包含 glTF 2.0 二进制原件")
    require(struct.unpack_from('<I', raw, 8)[0] == len(raw), "GLB 文件头长度不一致")
    chunks, offset = [], 12
    while offset < len(raw):
        require(offset + 8 <= len(raw), "GLB chunk 头不完整")
        length, kind = struct.unpack_from('<I4s', raw, offset); offset += 8
        require(length > 0 and length % 4 == 0 and length <= len(raw) - offset, "GLB chunk 长度、对齐或边界无效")
        chunks.append((kind, raw[offset:offset + length])); offset += length
    require(len(chunks) == 2 and chunks[0][0] == b'JSON' and chunks[1][0] == b'BIN\0', "GLB 必须依次包含唯一 JSON 和唯一 BIN chunk")
    try:
        document = json.loads(chunks[0][1].decode('utf-8'), object_pairs_hook=unique,
                              parse_constant=lambda _: (_ for _ in ()).throw(ValueError('非有限数字')))
    except (UnicodeError, ValueError, RecursionError) as exc: raise ValueError('GLB JSON 无效或含重复字段、非有限数字') from exc
    require(type(document) is dict and type(document.get('asset')) is dict and document['asset'].get('version') == '2.0', 'glTF asset.version 必须为 2.0')
    require(not document.get('extensionsRequired'), '暂不支持需要扩展解码的资产原件')
    def finite_tree(value, depth=0):
        require(depth <= 64, 'glTF JSON 嵌套过深')
        if type(value) in (int, float): require(-1.7976931348623157e308 <= value <= 1.7976931348623157e308, 'glTF 含非有限数字')
        elif isinstance(value, dict):
            require('uri' not in value, '资产须自包含，禁止任何外部 URI')
            for item in value.values(): finite_tree(item, depth + 1)
        elif isinstance(value, list):
            for item in value: finite_tree(item, depth + 1)
    finite_tree(document)
    binary = chunks[1][1]; buffers = document.get('buffers')
    require(type(buffers) is list and len(buffers) == 1 and type(buffers[0]) is dict, 'GLB 必须绑定唯一内部 buffer')
    length = buffers[0].get('byteLength')
    require(integer(length, 1) and 0 <= len(binary) - length <= 3, 'GLB BIN 与 buffer 长度不符')
    views = document.get('bufferViews', [])
    require(type(views) is list and 0 < len(views) <= 65536, 'GLB 缺少有界 bufferView')
    for index, row in enumerate(views):
        require(type(row) is dict and type(row.get('buffer')) is int and row['buffer'] == 0, f'bufferViews.{index} 引用无效')
        start, size, stride = row.get('byteOffset', 0), row.get('byteLength'), row.get('byteStride')
        require(integer(start) and integer(size, 1) and start + size <= length, f'bufferViews.{index} 超出 BIN 边界')
        require(stride is None or integer(stride, 4) and stride <= 252 and stride % 4 == 0, f'bufferViews.{index} 步长无效')
    accessors = document.get('accessors', [])
    require(type(accessors) is list and 0 < len(accessors) <= 65536, 'GLB 缺少有界 accessor')
    components = {5120: (1, 'b'), 5121: (1, 'B'), 5122: (2, 'h'), 5123: (2, 'H'), 5125: (4, 'I'), 5126: (4, 'f')}
    shapes = {'SCALAR': (1, 1), 'VEC2': (1, 2), 'VEC3': (1, 3), 'VEC4': (1, 4), 'MAT2': (2, 2), 'MAT3': (3, 3), 'MAT4': (4, 4)}
    descriptions = []; validated_components = 0
    for index, row in enumerate(accessors):
        require(type(row) is dict and 'sparse' not in row, f'accessors.{index} 不支持稀疏数据')
        view_id, component, count, kind = (row.get(k) for k in ('bufferView', 'componentType', 'count', 'type'))
        require(integer(view_id) and view_id < len(views) and type(component) is int and component in components and integer(count, 1) and type(kind) is str and kind in shapes, f'accessors.{index} 类型、数量或引用无效')
        width, fmt = components[component]; columns, dimension = shapes[kind]
        validated_components += count * columns * dimension
        require(validated_components <= MAX_VALIDATED_COMPONENTS, 'GLB accessor 解析量超过 4194304 个分量，禁止重复引用放大解析')
        column_size = dimension * width; padded = column_size if columns == 1 else (column_size + 3) // 4 * 4
        element = columns * padded; view = views[view_id]
        start, stride = row.get('byteOffset', 0), view.get('byteStride', element)
        require(integer(start) and start % width == 0 and (view.get('byteOffset', 0) + start) % width == 0 and stride >= element and stride % width == 0 and start + (count - 1) * stride + element <= view['byteLength'], f'accessors.{index} 字节边界或对齐无效')
        require('normalized' not in row or type(row['normalized']) is bool and component in (5120, 5121, 5122, 5123), f'accessors.{index} 归一化类型无效')
        absolute = view.get('byteOffset', 0) + start
        if component == 5126:
            for vertex in range(count):
                for column in range(columns):
                    values = struct.unpack_from('<' + fmt * dimension, binary, absolute + vertex * stride + column * padded)
                    require(all(math.isfinite(v) for v in values), f'accessors.{index} 含非有限数值')
        descriptions.append((count, kind, component, absolute, stride, fmt))
    def accessor(index):
        require(integer(index) and index < len(descriptions), 'mesh accessor 引用无效')
        return descriptions[index]
    mesh_list = document.get('meshes')
    require(type(mesh_list) is list and 0 < len(mesh_list) <= 4096, '资产至少需要一个真实网格')
    primitives = 0
    for mesh in mesh_list:
        require(type(mesh) is dict and type(mesh.get('primitives')) is list and mesh['primitives'], 'mesh 缺少 primitive')
        for primitive in mesh['primitives']:
            require(type(primitive) is dict and primitive.get('mode', 4) == 4 and type(primitive.get('attributes')) is dict, '仅支持三角形 primitive')
            count, kind, component, *_ = accessor(primitive['attributes'].get('POSITION'))
            require(kind == 'VEC3' and component == 5126 and count >= 3, '网格 POSITION 须为至少三个浮点三维顶点')
            for reference in primitive['attributes'].values(): require(accessor(reference)[0] == count, '网格顶点属性数量不一致')
            if 'indices' in primitive:
                n, k, c, start, stride, fmt = accessor(primitive['indices'])
                require(k == 'SCALAR' and c in (5121, 5123, 5125) and n % 3 == 0, '三角形索引格式无效')
                validated_components += n
                require(validated_components <= MAX_VALIDATED_COMPONENTS, 'GLB 索引解析量超过 4194304 个分量')
                for i in range(n): require(struct.unpack_from('<' + fmt, binary, start + stride * i)[0] < count, '三角形索引超出顶点范围')
            else: require(count % 3 == 0, '无索引三角形顶点数须为三的倍数')
            primitives += 1
    images = document.get('images', []); require(type(images) is list, 'images 须为列表')
    for image in images:
        require(type(image) is dict and integer(image.get('bufferView')) and image['bufferView'] < len(views) and image.get('mimeType') in ('image/png', 'image/jpeg', 'image/webp'), '纹理须绑定内部图像 bufferView')
    def collection(key, maximum=65536):
        rows = document.get(key, [])
        require(type(rows) is list and len(rows) <= maximum and all(type(row) is dict for row in rows), f'{key} 须为有界对象列表')
        return rows
    def reference(index, rows, message):
        require(integer(index) and index < len(rows), message)
    textures, samplers, materials = collection('textures'), collection('samplers'), collection('materials')
    for texture in textures:
        reference(texture.get('source'), images, 'texture 图像引用无效')
        if 'sampler' in texture: reference(texture['sampler'], samplers, 'texture sampler 引用无效')
    def texture_references(value):
        if type(value) is dict:
            for key, item in value.items():
                if key.endswith('Texture'):
                    require(type(item) is dict, 'material texture 须为对象')
                    reference(item.get('index'), textures, 'material texture 引用无效')
                texture_references(item)
        elif type(value) is list:
            for item in value: texture_references(item)
    texture_references(materials)
    for mesh in mesh_list:
        for primitive in mesh['primitives']:
            if 'material' in primitive: reference(primitive['material'], materials, 'mesh material 引用无效')
            targets = primitive.get('targets', [])
            require(type(targets) is list and all(type(target) is dict for target in targets), 'mesh 形变目标无效')
            for target in targets:
                for ref in target.values():
                    require(accessor(ref)[0] == accessor(primitive['attributes']['POSITION'])[0], 'mesh 形变目标顶点数不一致')
    nodes, scenes, skins = collection('nodes'), collection('scenes'), collection('skins')
    require(nodes and scenes, 'GLB 缺少可渲染的节点和场景')
    parents = {}
    for index, node in enumerate(nodes):
        if 'mesh' in node: reference(node['mesh'], mesh_list, 'node mesh 引用无效')
        if 'skin' in node: reference(node['skin'], skins, 'node skin 引用无效')
        require('matrix' not in node or not any(key in node for key in ('translation', 'rotation', 'scale')), 'node matrix 与 TRS 不能混用')
        for key, size in (('matrix',16), ('translation',3), ('rotation',4), ('scale',3)):
            if key in node: require(type(node[key]) is list and len(node[key]) == size and all(type(v) in (int,float) and math.isfinite(v) for v in node[key]), 'node 变换无效')
        children = node.get('children', [])
        require(type(children) is list, 'node children 须为列表')
        for child in children:
            reference(child, nodes, 'node children 引用无效')
            require(child != index and child not in parents, 'node 存在循环或多个父节点')
            parents[child] = index
    visited = set()
    for index in range(len(nodes)):
        chain, cursor = set(), index
        while cursor in parents and cursor not in visited:
            require(cursor not in chain, 'node 存在循环引用')
            chain.add(cursor); cursor = parents[cursor]
        visited.update(chain)
    for skin in skins:
        joints = skin.get('joints')
        require(type(joints) is list and joints, 'skin 缺少关节')
        require(all(integer(j) for j in joints) and len(joints) == len(set(joints)), 'skin 关节编号重复或无效')
        for joint in joints: reference(joint, nodes, 'skin 关节引用无效')
        if 'skeleton' in skin: reference(skin['skeleton'], nodes, 'skin skeleton 引用无效')
        if 'inverseBindMatrices' in skin:
            count, kind, component, *_ = accessor(skin['inverseBindMatrices'])
            require(kind == 'MAT4' and component == 5126 and count >= len(joints), 'skin 逆绑定矩阵无效')
    for scene in scenes:
        roots = scene.get('nodes', [])
        require(type(roots) is list, 'scene nodes 须为列表')
        require(all(integer(root) for root in roots) and len(roots) == len(set(roots)), 'scene 根节点重复或无效')
        for root in roots:
            reference(root, nodes, 'scene node 引用无效')
            require(root not in parents, 'scene 根节点不能有父节点')
    scene_id = document.get('scene', 0); reference(scene_id, scenes, '默认 scene 引用无效')
    pending, visible_mesh = list(scenes[scene_id].get('nodes', [])), False
    while pending:
        node = nodes[pending.pop()]; visible_mesh |= 'mesh' in node
        pending.extend(node.get('children', []))
    require(visible_mesh, '默认场景没有可渲染网格')
    for animation in collection('animations'):
        animation_samplers, channels = animation.get('samplers'), animation.get('channels')
        require(type(animation_samplers) is list and animation_samplers and all(type(s) is dict for s in animation_samplers) and type(channels) is list and channels, 'animation 缺少采样器或通道')
        for sampler in animation_samplers:
            count, kind, component, *_ = accessor(sampler.get('input'))
            require(kind == 'SCALAR' and component == 5126, 'animation 时间 accessor 无效')
            accessor(sampler.get('output'))
            require(sampler.get('interpolation', 'LINEAR') in ('LINEAR', 'STEP', 'CUBICSPLINE'), 'animation 插值无效')
        for channel in channels:
            require(type(channel) is dict and type(channel.get('target')) is dict, 'animation channel 无效')
            reference(channel.get('sampler'), animation_samplers, 'animation sampler 引用无效')
            reference(channel['target'].get('node'), nodes, 'animation node 引用无效')
            require(channel['target'].get('path') in ('translation', 'rotation', 'scale', 'weights'), 'animation 目标无效')
    return {'meshes': len(mesh_list), 'primitives': primitives, 'bytes': len(raw)}

class ActorAssetFileStore:
    def __init__(self, root: str | Path): self.root = Path(root).absolute()

    def path(self, digest: str) -> Path:
        require(type(digest) is str and bool(SHA_RE.fullmatch(digest)), '资产摘要格式无效')
        require(not self.root.is_symlink() and not getattr(self.root, 'is_junction', lambda: False)(), '资产目录不能是符号链接或连接点')
        return self.root / f'{digest}.glb'

    def write(self, raw: bytes, expected: str) -> str:
        validate_glb(raw); path = self.path(expected); digest = hashlib.sha256(raw).hexdigest()
        require(digest == expected, '资产原件摘要不一致'); self.root.mkdir(parents=True, exist_ok=True)
        if path.exists() or path.is_symlink():
            require(self.read(digest) == raw, '同摘要资产原件不一致'); return digest
        descriptor, temporary = tempfile.mkstemp(dir=str(self.root), prefix='.asset-', suffix='.tmp')
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            try: os.link(temporary, path)
            except FileExistsError: require(self.read(digest) == raw, '资产并发上传内容不一致')
            require(self.read(digest) == raw, '资产落盘读回不一致')
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
        return digest

    def read(self, digest: str) -> bytes:
        path = self.path(digest)
        if path.is_symlink() or not path.is_file(): raise FileNotFoundError(digest)
        with path.open('rb') as stream: raw = stream.read(MAX_ASSET_BYTES + 1)
        if hashlib.sha256(raw).hexdigest() != digest: raise RuntimeError('asset_hash_mismatch')
        validate_glb(raw); return raw
