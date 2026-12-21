"""Headless Blender 4.5 asset pipeline. Runs only inside the configured study root."""
from __future__ import annotations
import argparse, hashlib, json, math, os, sys
from pathlib import Path
import bpy
from mathutils import Vector

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def meshes(): return [o for o in bpy.context.scene.objects if o.type == 'MESH']
def names(): return {o.name for o in bpy.context.scene.objects}
def materials(): return {m.name for m in bpy.data.materials}
def fail(message): raise RuntimeError(message)

def open_source(path, kind):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() == '.glb':
        if bpy.ops.import_scene.gltf(filepath=str(path), import_pack_images=True) != {'FINISHED'}: fail('GLB导入失败')
    elif path.suffix.lower() == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    else: fail('仅支持 GLB 或 Blender 工程原件')
    bpy.context.view_layer.update()
    if not meshes(): fail('资产不含可渲染网格')
    if kind == 'vehicle':
        required = ('BodyDoorL', 'BodyDoorR', 'BodyHood', 'BodyRearPanelsColor1', 'WheelFrontL', 'WheelFrontR', 'WheelRearL', 'WheelRearR')
        missing = [part for part in required if not any(part in name for name in names())]
        if missing: fail('车辆分件缺失：' + '、'.join(missing))
    elif kind == 'pedestrian':
        rigs = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
        if not rigs or max(len(r.data.bones) for r in rigs) < 163: fail('行人骨骼少于官方163骨')
        if not any(any(m.type == 'ARMATURE' for m in o.modifiers) for o in meshes()): fail('行人网格没有骨骼蒙皮修改器')
    elif kind == 'traffic-light':
        colors = ('red', 'amber', 'green')
        missing = [c for c in colors if not any(c in m.lower() for m in materials())]
        if missing: fail('交通灯三色材质缺失：' + '、'.join(missing))

def add_collision(kind):
    # Candidate collision is explicit and auditable. It is never silently used as a CARLA runtime asset.
    group = bpy.data.collections.new('AW_HIL_COLLISION_CANDIDATE'); bpy.context.scene.collection.children.link(group)
    bounds = []
    for obj in meshes():
        # Bound boxes belong to the mesh, not to a hypothetical unit cube.
        # Include modifiers and the current armature pose in the evaluated mesh.
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        box = [evaluated.matrix_world @ Vector(c) for c in evaluated.bound_box]
        bounds.extend(box)
    low = Vector((min(p.x for p in bounds), min(p.y for p in bounds), min(p.z for p in bounds)))
    high = Vector((max(p.x for p in bounds), max(p.y for p in bounds), max(p.z for p in bounds)))
    size = high - low
    if not all(math.isfinite(v) and v > 0 for v in size): fail('资产真实网格包围尺寸无效')
    bpy.ops.mesh.primitive_cube_add(location=(low + high) / 2)
    collider = bpy.context.object; collider.name = 'AW_HIL_COLLISION_BOX'; collider.scale = size / 2; bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    for collection in list(collider.users_collection): collection.objects.unlink(collider)
    group.objects.link(collider)
    # The collider is saved as an explicit candidate in the .blend work file.
    # It must not become an opaque box in the browser's visual GLB.
    collider.select_set(False)
    collider.hide_render = True
    collider.hide_viewport = True
    collider.hide_set(True)
    center = (low + high) / 2
    return {'shape': 'box', 'dimensions': {'lengthM': round(size.x, 6), 'widthM': round(size.y, 6), 'heightM': round(size.z, 6)}, 'center': {'x': round(center.x, 6), 'y': round(center.y, 6), 'z': round(center.z, 6)}, 'source': 'Blender 4.5.18 headless mesh bounds candidate'}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--kind', required=True, choices=('vehicle','pedestrian','traffic-light','obstacle')); ap.add_argument('--source', type=Path, required=True); ap.add_argument('--output', type=Path, required=True); ap.add_argument('--report', type=Path, required=True)
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    args = ap.parse_args(argv); args.output.parent.mkdir(parents=True, exist_ok=True); args.report.parent.mkdir(parents=True, exist_ok=True)
    open_source(args.source, args.kind); collision = add_collision(args.kind)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output.with_suffix('.blend')))
    bpy.ops.object.select_all(action='DESELECT')
    for obj in bpy.context.scene.objects:
        if not obj.name.startswith('AW_HIL_COLLISION_') and not obj.hide_get(): obj.select_set(True)
    if bpy.ops.export_scene.gltf(filepath=str(args.output), export_format='GLB', export_apply=True, use_selection=True) != {'FINISHED'}: fail('GLB导出失败')
    result = {'kind': args.kind, 'source': str(args.source), 'sourceSha256': sha(args.source), 'output': str(args.output), 'outputSha256': sha(args.output), 'dimensions': collision['dimensions'], 'collision': collision, 'meshCount': sum(not o.name.startswith('AW_HIL_COLLISION_') for o in meshes()), 'materials': sorted(materials()), 'blender': bpy.app.version_string, 'productionAccepted': False, 'engineVerified': False}
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'); print(json.dumps(result, ensure_ascii=False))
if __name__ == '__main__': main()
