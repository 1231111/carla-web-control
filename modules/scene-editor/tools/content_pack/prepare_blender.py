"""Trusted Blender-only preparation of a distinct UE FBX; never edits source art.

UCX names associate the authored collision mesh with an explicit visual anchor.
Collision is excluded from displayed geometry instead of merging its box shell.
"""
import hashlib
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def bounds(objects):
    points = [obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    require(points, 'no-actual-mesh')
    return [max(p[i] for p in points)-min(p[i] for p in points) for i in range(3)]


def main():
    job = json.loads(Path(sys.argv[sys.argv.index('--')+1]).read_text(encoding='utf-8'))
    source, target = Path(job['source']), Path(job['fbx'])
    require(sha(source) == job['sourceSha256'] and not target.exists(), 'frozen-source-mismatch-or-target-exists')
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    for obj in list(bpy.data.objects):
        if obj.get('awhil_reference_guide') or obj.type in ('CAMERA', 'LIGHT'):
            bpy.data.objects.remove(obj, do_unlink=True)
    collisions = [o for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith('collision')]
    visual = [o for o in bpy.data.objects if o.type == 'MESH' and o not in collisions]
    require(collisions and visual, 'actual-visual-and-authored-collision-required')
    anchor = job['profile']['collisionAnchor']
    if job['kind'] in ('obstacle', 'building'):
        bpy.ops.object.select_all(action='DESELECT')
        for obj in visual: obj.select_set(True)
        bpy.context.view_layer.objects.active = visual[0]
        bpy.ops.object.join()
        visual = [bpy.context.view_layer.objects.active]
        visual[0].name = anchor
    require(anchor in {o.name for o in visual}, 'collision-anchor-missing')
    dims = bounds(visual)
    for index, obj in enumerate(collisions):
        obj.name = f'UCX_{anchor}_{index:02d}'
    bpy.ops.object.select_all(action='DESELECT')
    selected = visual+collisions+[o for o in bpy.data.objects if o.type == 'ARMATURE']
    for obj in selected: obj.select_set(True)
    bpy.context.view_layer.objects.active = visual[0]
    status = bpy.ops.export_scene.fbx(filepath=str(target), use_selection=True,
        object_types={'MESH', 'ARMATURE'}, apply_unit_scale=True, apply_scale_options='FBX_SCALE_UNITS',
        path_mode='COPY', embed_textures=True, bake_anim=job['kind']=='person', add_leaf_bones=False)
    require(status == {'FINISHED'} and target.is_file(), 'UE-FBX-export-failed')
    expected_names = {obj.name for obj in selected}
    bpy.ops.wm.read_factory_settings(use_empty=True)
    require(bpy.ops.import_scene.fbx(filepath=str(target)) == {'FINISHED'}, 'UE-FBX-independent-readback-failed')
    actual = {obj.name for obj in bpy.data.objects}
    require(expected_names <= actual, 'UE-FBX-lost-source-part-or-collision')
    actual_visual = [o for o in bpy.data.objects if o.type == 'MESH' and not o.name.startswith('UCX_')]
    reread = bounds(actual_visual)
    require(all(abs(a-b) <= max(.02, abs(a)*.01) for a,b in zip(dims,reread)), 'UE-FBX-scale-changed')
    require(sha(source) == job['sourceSha256'], 'source-was-modified')
    result = {'passed': True, 'sourceSha256': job['sourceSha256'], 'fbxSha256': sha(target),
              'visualDimensionsM': dims, 'readbackDimensionsM': reread,
              'collisionNames': sorted(n for n in actual if n.startswith('UCX_')),
              'blenderVersion': bpy.app.version_string, 'engineVerified': False, 'productionAccepted': False}
    Path(job['result']).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
