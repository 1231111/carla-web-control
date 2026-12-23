"""Validate a modeling package offline; never import into a live CARLA world.

Exit 0 is reserved for native acceptance (not implemented). Exit 2 means the
offline candidate is valid but UE/CARLA evidence is still blocked; exit 1 fails
offline admission. This tool performs no network, extraction or subprocess call.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import zipfile

CONTRACT = 'aw-hil.modeling-import-candidate/1'
MAX_BYTES = 256 * 1024**2
REQUIRED = {'manifest.json', 'parametric.json', 'validation.json', 'report.json',
            'source.blend', 'model.glb', 'model.fbx'}
ALLOWED = REQUIRED | {'dynamics.json', 'external-source.glb'}
BLOCKERS = (
    ('ue-import', '缺少目标 CARLA UE 工程内实际导入回执'),
    ('blueprint-physics', '缺少蓝图、骨骼/车轮与 PhysicsAsset 实际绑定证据'),
    ('cook-deploy', '缺少目标版本 Cook/Pak、部署及服务端挂载回执'),
    ('actor-readback', '缺少通过平台唯一 Run/租约链完成 Actor 创建与动力学写入回读'),
)


def require(passed, code):
    if not passed:
        raise ValueError(code)


def finite_json(raw):
    def pairs(items):
        result = dict(items)
        require(len(result) == len(items), 'duplicate-json-key')
        return result
    def invalid(_value):
        raise ValueError('nonfinite-json')
    require(len(raw) <= 8 * 1024**2, 'json-too-large')
    result = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
    # Also catches numbers such as 1e999, which parse_constant does not see.
    json.dumps(result, allow_nan=False)
    return result


def inspect_glb(raw, kind, semantic_map=None):
    require(len(raw) >= 20, 'glb-too-short')
    magic, version, length = struct.unpack_from('<4sII', raw)
    require(magic == b'glTF' and version == 2 and length == len(raw), 'glb-header-invalid')
    chunks, offset = [], 12
    while offset < length:
        require(offset + 8 <= length, 'glb-chunk-header-invalid')
        size, tag = struct.unpack_from('<II', raw, offset)
        offset += 8
        require(size % 4 == 0 and offset + size <= length, 'glb-chunk-size-invalid')
        chunks.append((tag, raw[offset:offset+size]))
        offset += size
    require(chunks and chunks[0][0] == 0x4E4F534A and len(chunks) <= 2 and
            (len(chunks) == 1 or chunks[1][0] == 0x004E4942), 'glb-chunk-layout-invalid')
    doc = finite_json(chunks[0][1])
    require(isinstance(doc, dict) and doc.get('asset', {}).get('version') == '2.0', 'gltf-version-invalid')
    require(bool(doc.get('meshes')) and any(m.get('primitives') for m in doc['meshes']), 'gltf-mesh-missing')
    required, used = doc.get('extensionsRequired', []), doc.get('extensionsUsed', [])
    require(type(required) is list and type(used) is list and all(type(v) is str for v in required + used)
            and len(set(required)) == len(required) and len(set(used)) == len(used)
            and set(required) <= set(used) and set(required) <= {'KHR_texture_transform'},
            'gltf-required-extension-needs-review')
    # The authority and Blender both support this core UV transform extension.
    # Validate its exact standard fields; no extension removal or texture baking
    # is used to force a realistic asset through admission.
    transforms = set()
    for material in doc.get('materials', []):
        groups = [material, material.get('pbrMetallicRoughness', {}), *material.get('extensions', {}).values()]
        for group in groups:
            if type(group) is not dict:
                continue
            for key, info in group.items():
                if not key.endswith('Texture') or type(info) is not dict:
                    continue
                transform = info.get('extensions', {}).get('KHR_texture_transform')
                if transform is None:
                    continue
                require('KHR_texture_transform' in used and type(transform) is dict and
                        not set(transform) - {'offset','scale','rotation','texCoord'}, 'gltf-texture-transform-invalid')
                transforms.add(id(transform))
                for name in ('offset', 'scale'):
                    if name in transform:
                        require(type(transform[name]) is list and len(transform[name]) == 2 and
                                all(type(v) in (int,float) and math.isfinite(v) for v in transform[name]),
                                'gltf-texture-transform-nonfinite')
                if 'rotation' in transform:
                    require(type(transform['rotation']) in (int,float) and math.isfinite(transform['rotation']),
                            'gltf-texture-transform-nonfinite')
                coord = transform.get('texCoord', info.get('texCoord', 0))
                require(type(coord) is int and 0 <= coord <= 7, 'gltf-texture-transform-UV-invalid')
                material_index = doc['materials'].index(material)
                for mesh in doc['meshes']:
                    for primitive in mesh['primitives']:
                        if primitive.get('material') == material_index:
                            require('TEXCOORD_' + str(coord) in primitive.get('attributes', {}),
                                    'gltf-texture-transform-UV-missing')
    def check_extension_location(value):
        if type(value) is dict:
            if 'KHR_texture_transform' in (value.get('extensions') or {}):
                require(id(value['extensions']['KHR_texture_transform']) in transforms,
                        'gltf-texture-transform-location-invalid')
            for item in value.values(): check_extension_location(item)
        elif type(value) is list:
            for item in value: check_extension_location(item)
    check_extension_location(doc)
    buffers = doc.get('buffers') or []
    require(len(buffers) == 1 and not buffers[0].get('uri') and len(chunks) == 2 and
            isinstance(buffers[0].get('byteLength'), int) and
            0 < buffers[0]['byteLength'] <= len(chunks[1][1]) <= buffers[0]['byteLength'] + 3,
            'gltf-embedded-buffer-invalid')
    for view in doc.get('bufferViews', []):
        start, size = view.get('byteOffset', 0), view.get('byteLength')
        require(view.get('buffer', 0) == 0 and type(start) is int and type(size) is int and
                start >= 0 and size > 0 and start + size <= buffers[0]['byteLength'], 'gltf-buffer-view-invalid')
    accessors = doc.get('accessors') or []
    for mesh in doc['meshes']:
        for primitive in mesh.get('primitives', []):
            position = (primitive.get('attributes') or {}).get('POSITION')
            require(type(position) is int and 0 <= position < len(accessors), 'gltf-position-accessor-missing')
            accessor = accessors[position]
            view_id, count = accessor.get('bufferView'), accessor.get('count')
            require(type(view_id) is int and 0 <= view_id < len(doc.get('bufferViews', [])) and
                    accessor.get('componentType') == 5126 and accessor.get('type') == 'VEC3' and
                    type(count) is int and count >= 3, 'gltf-position-accessor-invalid')
            view = doc['bufferViews'][view_id]
            stride, start = view.get('byteStride', 12), accessor.get('byteOffset', 0)
            require(type(stride) is int and stride >= 12 and type(start) is int and start >= 0 and
                    start + (count - 1) * stride + 12 <= view['byteLength'], 'gltf-position-range-invalid')
            points = (struct.unpack_from('<3f', chunks[1][1], view.get('byteOffset', 0) + start + i * stride)
                      for i in range(count))
            require(all(math.isfinite(v) for point in points for v in point), 'gltf-position-nonfinite')
    for image in doc.get('images', []):
        require(not image.get('uri') and type(image.get('bufferView')) is int and
                0 <= image['bufferView'] < len(doc.get('bufferViews', [])), 'gltf-external-or-invalid-image')
    names = {node.get('name') for node in doc.get('nodes', [])}
    if kind == 'vehicle':
        wheels = ((semantic_map or {}).get('wheels') or {})
        expected = {w.get('mesh') for w in wheels.values()} if wheels else {'wheel_FL', 'wheel_FR', 'wheel_RL', 'wheel_RR'}
        require(len(expected) == 4 and expected <= names, 'gltf-wheel-parts-missing')
    if kind == 'person':
        require(bool(doc.get('skins')) and bool(doc.get('animations')), 'gltf-skin-or-animation-missing')
    return {'version': version, 'bytes': len(raw), 'meshes': len(doc['meshes']),
            'nodes': len(doc.get('nodes', [])), 'skins': len(doc.get('skins', [])),
            'animations': len(doc.get('animations', [])), 'images': len(doc.get('images', []))}


def toolchain_probe(unreal_editor=None, unreal_project=None, carla_root=None):
    """Filesystem evidence only; a shipping runtime cannot compile/cook assets."""
    editor = unreal_editor or os.environ.get('SCENE_EDITOR_UNREAL_EDITOR') or shutil.which('UnrealEditor-Cmd')
    project = unreal_project or os.environ.get('SCENE_EDITOR_UNREAL_PROJECT')
    runtime = carla_root or os.environ.get('CARLA_ROOT')
    found = bool(editor and Path(editor).is_file())
    project_found = bool(project and Path(project).is_file() and Path(project).suffix == '.uproject')
    runtime_found = bool(runtime and Path(runtime).is_dir() and any(
        (Path(runtime) / name).is_file() for name in ('CarlaUnreal.exe', 'CarlaUE4.exe', 'CarlaUnreal.sh', 'CarlaUE4.sh')))
    return {'unrealEditorFileFound': found, 'unrealProjectFileFound': project_found,
            'carlaShippingRuntimeFound': runtime_found, 'executed': False,
            'nativeImportAvailable': False,
            'detail': '文件探测不代表版本匹配或导入能力；发行版 CARLA 运行时不能替代 UE 开发工程'}


def validate_candidate(package, *, delivery=None, unreal_editor=None, unreal_project=None, carla_root=None):
    package = Path(package)
    require(package.is_file() and not package.is_symlink() and package.stat().st_size <= MAX_BYTES,
            'package-missing-link-or-too-large')
    with zipfile.ZipFile(package) as archive:
        rows = archive.infolist()
        names = [row.filename for row in rows]
        require(len(rows) <= len(ALLOWED) and len(names) == len(set(names)) and
                REQUIRED <= set(names) <= ALLOWED, 'package-layout-invalid')
        require(sum(row.file_size for row in rows) <= MAX_BYTES, 'package-uncompressed-too-large')
        for row in rows:
            require(not row.is_dir() and PurePosixPath(row.filename).name == row.filename and
                    not stat.S_ISLNK(row.external_attr >> 16) and not row.flag_bits & 1,
                    'package-entry-invalid')
        data = {name: archive.read(name) for name in names}
    manifest = finite_json(data['manifest.json'])
    require(manifest.get('contract') == 'aw-hil.modeling/1', 'modeling-contract-invalid')
    require(re.fullmatch(r'[a-z0-9][a-z0-9-]{2,63}', str(manifest.get('modelId', ''))) is not None,
            'model-id-invalid')
    require(type(manifest.get('version')) is int and manifest['version'] > 0, 'published-version-required')
    require(manifest.get('units') == 'meter' and manifest.get('forwardAxis') == '+X' and
            manifest.get('upAxis') == '+Z', 'model-coordinate-contract-invalid')
    kind = manifest.get('type')
    require(kind in ('vehicle', 'person', 'traffic-light', 'building', 'obstacle'), 'model-type-invalid')
    expected_hashes = manifest.get('hashes') or {}
    require({'source.blend', 'model.glb', 'model.fbx', 'report.json'} <= expected_hashes.keys(),
            'artifact-hashes-incomplete')
    for name, digest in expected_hashes.items():
        require(name in data and isinstance(digest, str) and sha256(data[name]).hexdigest() == digest,
                'artifact-hash-mismatch')
    delivery_sha = None
    package_sha = sha256(package.read_bytes()).hexdigest()
    if delivery is not None:
        receipt = finite_json(Path(delivery).read_bytes())
        delivery_sha = receipt.pop('deliverySha256', None)
        canonical = json.dumps(receipt, sort_keys=True, ensure_ascii=False,
                               allow_nan=False, separators=(',', ':')).encode('utf-8')
        require(sha256(canonical).hexdigest() == delivery_sha and
                receipt.get('packageSha256') == package_sha, 'delivery-receipt-mismatch')
        require(receipt.get('files') == {name: sha256(raw).hexdigest() for name, raw in data.items()},
                'delivery-member-mismatch')
    require(data['source.blend'].startswith(b'BLENDER') or data['source.blend'].startswith(b'\x28\xb5\x2f\xfd'),
            'blend-header-invalid')
    require(data['model.fbx'].startswith(b'Kaydara FBX Binary  \x00'), 'fbx-header-invalid')
    validation, report = finite_json(data['validation.json']), finite_json(data['report.json'])
    require(validation.get('passed') is True, 'model-validation-not-passed')
    readback = report.get('exportReadback') or {}
    require(readback.get('passed') is True and set(readback.get('formats', {})) == {'glb', 'fbx'} and
            all(readback['formats'][name].get('passed') is True and
                readback['formats'][name].get('bytes') == len(data['model.' + name])
                for name in ('glb', 'fbx')), 'export-readback-not-passed')
    if kind == 'vehicle':
        require('dynamics.json' in data, 'vehicle-dynamics-missing')
        dynamics = finite_json(data['dynamics.json'])
        require(dynamics.get('modelId') == manifest['modelId'] and
                dynamics.get('modelVersion') == manifest['version'] and
                dynamics.get('effectiveness') == 'configured_not_applied', 'dynamics-binding-invalid')
    return {'contract': CONTRACT, 'modelId': manifest['modelId'], 'version': manifest['version'], 'kind': kind,
            'packageSha256': package_sha, 'deliverySha256': delivery_sha,
            'offlineValidation': {'passed': True, 'glb': inspect_glb(data['model.glb'], kind, report.get('semanticMap')),
                                  'exportReadback': True, 'artifactHashes': True},
            'license': manifest.get('license'), 'sourceInfo': manifest.get('sourceInfo'),
            'toolchain': toolchain_probe(unreal_editor, unreal_project, carla_root),
            'nativeImport': {'status': 'blocked', 'missing': [{'code': code, 'detail': detail} for code, detail in BLOCKERS],
                             'verificationTool': 'tools/carla_import_verify.py',
                             'verificationBoundary': '导入部署后仍须使用已冻结任务及正式 Run/唯一租约，禁止直连写世界'},
            'engineVerified': False, 'productionAccepted': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--delivery', type=Path, help='外置 delivery.json；不要求包内清单自引用包摘要')
    parser.add_argument('--unreal-editor', type=Path)
    parser.add_argument('--unreal-project', type=Path)
    parser.add_argument('--carla-root', type=Path)
    args = parser.parse_args()
    require(not args.report.exists(), 'report-already-exists')
    try:
        result = validate_candidate(args.package, delivery=args.delivery, unreal_editor=args.unreal_editor,
                                    unreal_project=args.unreal_project, carla_root=args.carla_root)
        code = 2
    except (OSError, ValueError, TypeError, KeyError, AttributeError, struct.error,
            zipfile.BadZipFile, RuntimeError) as exc:
        result = {'contract': CONTRACT, 'offlineValidation': {'passed': False},
                  'error': str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
                  'engineVerified': False, 'productionAccepted': False}
        code = 1
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, allow_nan=False, indent=2)
    print(json.dumps({'report': str(args.report), 'offlinePassed': result['offlineValidation']['passed'],
                      'nativeStatus': 'blocked', 'engineVerified': False}))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
