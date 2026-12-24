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


def rig_facts(visual, profile, kind):
    if kind not in ('vehicle', 'person'):
        return None
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    require(len(arms) == 1, 'one-actual-source-armature-required')
    arm = arms[0]
    bones = {b.name for b in arm.data.bones}
    weighted = set()
    for obj in visual:
        require(any(m.type == 'ARMATURE' and m.object == arm for m in obj.modifiers),
                'unskinned-source-visual:' + obj.name)
        groups = {g.index:g.name for g in obj.vertex_groups}
        for vertex in obj.data.vertices:
            for group in vertex.groups:
                if group.weight > 0 and groups[group.group] in bones:
                    weighted.add(groups[group.group])
    if kind == 'vehicle':
        wheels = profile['wheelBones']
        require(set(wheels.values()) <= bones & weighted, 'four-actually-skin-bound-wheel-bones-required')
        for key,name in profile['wheelMeshes'].items():
            obj = next((o for o in visual if o.name == name), None)
            require(obj is not None, 'reviewed-wheel-mesh-missing:' + key)
            names = {g.index:g.name for g in obj.vertex_groups}
            require(any(g.weight > 0 and names[g.group] == wheels[key] for v in obj.data.vertices for g in v.groups),
                    'wheel-mesh-not-bound-to-reviewed-wheel-bone:' + key)
        centers = {key:arm.matrix_world @ arm.data.bones[name].head_local for key,name in wheels.items()}
        direction = (centers['FL']+centers['FR']-centers['RL']-centers['RR']).normalized()
        require(direction.dot(Vector((1,0,0))) > .98, 'source-wheel-geometry-does-not-prove-declared-positive-X-forward')
        require(centers['FL'].y > centers['FR'].y and centers['RL'].y > centers['RR'].y,
                'source-wheel-left-right-placement-mismatch')
    else:
        required = set(profile.get('sharedSkeletonBones') or [])
        require(required and required <= bones, 'reviewed-CARLA-shared-skeleton-bones-required')
        animations = profile.get('animations') or {}
        require(set(animations) == {'stand','walk','run'} and set(animations.values()) <= {a.name for a in bpy.data.actions},
                'source-stand-walk-run-animation-actions-required')
    return {'bones':sorted(bones), 'weightedBones':sorted(weighted)}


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
    rig = rig_facts(visual, job['profile'], job['kind'])
    for index, obj in enumerate(collisions):
        obj.name = f'UCX_{anchor}_{index:02d}'
    bpy.ops.object.select_all(action='DESELECT')
    skeletal = job['kind'] in ('vehicle', 'person')
    # An unskinned UCX object is a second skeletal mesh in UE's FBX importer.
    # Keep source collision in a separate, pinned derivative instead of letting
    # it become visible bodywork or dropping it from the build.
    selected = visual+([] if skeletal else collisions)+[o for o in bpy.data.objects if o.type == 'ARMATURE']
    collision_path = target.with_name(target.stem+'-collision.fbx') if skeletal else None
    collision_facts = {o.name:{'dimensionsM':bounds([o]),'vertices':len(o.data.vertices),
        'polygons':len(o.data.polygons)} for o in collisions}
    if collision_path:
        require(not collision_path.exists(), 'collision-FBX-target-exists')
        for obj in collisions: obj.select_set(True)
        status=bpy.ops.export_scene.fbx(filepath=str(collision_path),use_selection=True,
            object_types={'MESH'},apply_unit_scale=True,apply_scale_options='FBX_SCALE_UNITS',
            bake_anim=False,axis_forward='-Y',axis_up='Z')
        require(status=={'FINISHED'} and collision_path.is_file(),'collision-FBX-export-failed')
        bpy.ops.object.select_all(action='DESELECT')
    for obj in selected: obj.select_set(True)
    bpy.context.view_layer.objects.active = visual[0]
    status = bpy.ops.export_scene.fbx(filepath=str(target), use_selection=True,
        object_types={'MESH', 'ARMATURE'}, apply_unit_scale=True, apply_scale_options='FBX_SCALE_UNITS',
        path_mode='COPY', embed_textures=True, bake_anim=job['kind']=='person', add_leaf_bones=False,
        axis_forward='-Y', axis_up='Z')
    require(status == {'FINISHED'} and target.is_file(), 'UE-FBX-export-failed')
    expected_names = {obj.name for obj in selected}
    bpy.ops.wm.read_factory_settings(use_empty=True)
    require(bpy.ops.import_scene.fbx(filepath=str(target)) == {'FINISHED'}, 'UE-FBX-independent-readback-failed')
    actual = {obj.name for obj in bpy.data.objects}
    require(expected_names <= actual, 'UE-FBX-lost-source-part-or-collision')
    actual_visual = [o for o in bpy.data.objects if o.type == 'MESH' and not o.name.startswith('UCX_')]
    reread = bounds(actual_visual)
    recovered_rig = rig_facts(actual_visual, job['profile'], job['kind'])
    require(rig == recovered_rig, 'UE-FBX-skin-or-skeleton-changed')
    require(all(abs(a-b) <= max(.02, abs(a)*.01) for a,b in zip(dims,reread)), 'UE-FBX-scale-changed')
    require(sha(source) == job['sourceSha256'], 'source-was-modified')
    collision_readback = {}
    if collision_path:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        require(bpy.ops.import_scene.fbx(filepath=str(collision_path))=={'FINISHED'},
                'collision-FBX-independent-readback-failed')
        for obj in bpy.data.objects:
            if obj.type=='MESH':
                collision_readback[obj.name]={'dimensionsM':bounds([obj]),'vertices':len(obj.data.vertices),
                    'polygons':len(obj.data.polygons)}
        require(set(collision_readback)==set(collision_facts),'collision-FBX-parts-changed')
        for name, expected in collision_facts.items():
            actual=collision_readback[name]
            require(actual['vertices']==expected['vertices'] and actual['polygons']==expected['polygons']
                and all(abs(a-b)<.0001 for a,b in zip(actual['dimensionsM'],expected['dimensionsM'])),
                'collision-FBX-geometry-changed:'+name)
    result = {'passed': True, 'sourceSha256': job['sourceSha256'], 'fbxSha256': sha(target),
              'visualDimensionsM': dims, 'readbackDimensionsM': reread,
              'collisionNames': sorted(collision_facts),
              'collisionFbx':str(collision_path) if collision_path else None,
              'collisionFbxSha256':sha(collision_path) if collision_path else None,
              'collisionReadback':collision_readback,
              'rig': rig,
              'blenderVersion': bpy.app.version_string, 'engineVerified': False, 'productionAccepted': False}
    Path(job['result']).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
