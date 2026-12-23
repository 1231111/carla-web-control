"""Prepare a distinct full-quality source using a digest-pinned reviewed rig.

No automatic retarget, weight replacement, geometry reduction or texture resize.
Authored in-place motions are source assets, never simulated Run evidence.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Quaternion, Vector


def require(value, message):
    if not value: raise ValueError(message)


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def facts(obj):
    vertices = b''.join(__import__('struct').pack('<3f', *v.co) for v in obj.data.vertices)
    weights = [[(g.group, g.weight) for g in v.groups] for v in obj.data.vertices]
    return {'vertices': len(obj.data.vertices), 'polygons': len(obj.data.polygons),
            'verticesSha256': hashlib.sha256(vertices).hexdigest(),
            'weightsSha256': hashlib.sha256(json.dumps(weights).encode()).hexdigest(),
            'images': sorted((im.name, list(im.size), hashlib.sha256(im.packed_file.data).hexdigest())
                             for im in bpy.data.images if im.packed_file)}


def main():
    parser = argparse.ArgumentParser()
    for name in ('source', 'profile', 'output', 'report'):
        parser.add_argument('--'+name, required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    require(not args.output.exists() and not args.report.exists(), 'immutable-output-already-exists')
    profile = json.loads(args.profile.read_bytes())
    require(profile['schemaVersion']=='aw-hil.person-source-preparation/1' and sha(args.source)==profile['sourceSha256'],
            'reviewed-person-source-digest-mismatch')
    require(bpy.app.version_string=='4.5.18 LTS' and bpy.app.build_hash.decode()=='4b433dc91dcc','unapproved-Blender-build')
    bpy.ops.wm.open_mainfile(filepath=str(args.source), load_ui=False, use_scripts=False)
    arm, mesh = bpy.data.objects.get(profile['armature']), bpy.data.objects.get(profile['mesh'])
    require(arm and arm.type=='ARMATURE' and len(arm.data.bones)==profile['boneCount'] and mesh and mesh.type=='MESH',
            'reviewed-original-rig-or-mesh-missing')
    require(not bpy.data.actions and not arm.animation_data, 'source-already-has-unreviewed-animation')
    require(set(profile['bones'].values()) <= {b.name for b in arm.data.bones}, 'reviewed-anatomical-bones-missing')
    require(any(m.type=='ARMATURE' and m.object==arm for m in mesh.modifiers), 'original-skin-binding-missing')
    before = facts(mesh)
    rotation = Matrix([profile[k] for k in ('sourceForward','sourceLeft','sourceUp')]).to_4x4()
    require(abs(rotation.to_3x3().determinant()-1)<1e-6, 'reviewed-source-basis-is-not-right-handed')
    for obj in list(bpy.context.scene.objects):
        if obj.type not in ('MESH','ARMATURE'):
            bpy.data.objects.remove(obj, do_unlink=True)
        elif obj.parent is None:
            obj.matrix_world=rotation@obj.matrix_world
    bpy.context.view_layer.update()
    minimum = min((mesh.matrix_world@Vector(c)).z for c in mesh.bound_box)
    for obj in bpy.context.scene.objects:
        if obj.parent is None: obj.matrix_world=Matrix.Translation((0,0,-minimum))@obj.matrix_world
    bpy.context.view_layer.update()
    mapped = {role:arm.pose.bones[name] for role,name in profile['bones'].items()}
    bases = {role:(arm.matrix_world@arm.data.bones[bone.name].matrix_local).to_quaternion()
             for role,bone in mapped.items()}
    def local_world_rotation(role, axis, radians):
        base=bases[role]
        return base.inverted()@Quaternion(Vector(axis),radians)@base
    def joint(role):
        return arm.matrix_world@arm.data.bones[mapped[role].name].head_local
    rest={}
    for side in ('left','right'):
        role=side+'UpperArm'
        direction=(joint(side+'Forearm')-joint(role)).normalized()
        desired=Vector((0,.06 if side=='left' else -.06,-1)).normalized()
        world=direction.rotation_difference(desired)
        rest[role]=bases[role].inverted()@world@bases[role]
    arm.animation_data_create()
    scene=bpy.context.scene
    scene.render.fps=30
    measurements={}
    for name,spec in profile['animations'].items():
        action=bpy.data.actions.new(name);action.use_fake_user=True;arm.animation_data.action=action
        for frame in range(1,spec['frames']+1):
            phase=2*math.pi*(frame-1)/(spec['frames']-1)
            for bone in mapped.values():
                bone.rotation_mode='QUATERNION';bone.rotation_quaternion=Quaternion();bone.location=(0,0,0)
            for side,sign in (('left',1),('right',-1)):
                swing=math.sin(phase)*sign
                for role,degrees in ((side+'Thigh',-swing*spec['hipSwingDeg']),
                        (side+'Shin',3+max(0,swing)*(spec['kneeFlexDeg']-3)),
                        (side+'Foot',-max(0,swing)*spec['kneeFlexDeg']*.35)):
                    mapped[role].rotation_quaternion=local_world_rotation(role,(0,1,0),math.radians(degrees))
                role=side+'UpperArm'
                mapped[role].rotation_quaternion=rest[role]@local_world_rotation(role,(0,1,0),math.radians(swing*spec['armSwingDeg']))
                mapped[side+'Forearm'].rotation_quaternion=local_world_rotation(side+'Forearm',(0,1,0),math.radians(-12 if name!='run' else -55))
            mapped['hips'].location=(0,0,0)
            # Pose translations are in the reviewed bone's local coordinates.
            offset=Vector((0,0,spec['bobM']*(1-math.cos(phase*2))/2))
            mapped['hips'].location=(arm.matrix_world@arm.data.bones[mapped['hips'].name].matrix_local).to_3x3().inverted()@offset
            for bone in mapped.values():
                bone.keyframe_insert('rotation_quaternion',frame=frame)
                bone.keyframe_insert('location',frame=frame)
        track=arm.animation_data.nla_tracks.new();track.name=name
        track.strips.new(name,1,action);track.mute=True
        measurements[name]={'frames':[1,spec['frames']],'fps':30,'action':action.name,
                            'provenance':profile['animationProvenance']}
    arm.animation_data.action=bpy.data.actions['stand']
    scene.frame_start=1;scene.frame_end=61;scene.frame_set(1)
    bpy.context.view_layer.update()
    # Collision is an authored envelope kept as a named nonvisual object.
    points=[mesh.matrix_world@Vector(c) for c in mesh.bound_box]
    low=Vector([min(p[i] for p in points) for i in range(3)]);high=Vector([max(p[i] for p in points) for i in range(3)])
    bpy.ops.mesh.primitive_cube_add(size=1,location=(low+high)/2)
    collider=bpy.context.object;collider.name='collision_body';collider.dimensions=high-low
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);collider.hide_render=True
    scene.unit_settings.system='METRIC';scene.unit_settings.scale_length=1
    scene['awhil_units']='meter';scene['awhil_forward_axis']='+X';scene['awhil_up_axis']='+Z'
    scene['awhil_start_mode']='reviewed-external-person-source'
    scene['awhil_semantic_map']=json.dumps({'schemaVersion':'aw-hil.model-semantics/1','type':'person',
        'bones':profile['bones'],'animations':{name:name for name in profile['animations']},
        'defaultAnimation':'stand','framesPerSecond':30,
        'serializedAnimationNames':{'glb':{name:name for name in profile['animations']},
            'fbx':{name:profile['armature']+'|'+profile['armature']+'|'+name for name in profile['animations']}}})
    scene['awhil_preparation']=json.dumps({'profile':profile,'profileSha256':sha(args.profile),
        'originalMesh':before,'animationDesign':measurements,'decimation':False,'textureResize':False,
        'engineVerified':False,'productionAccepted':False})
    after=facts(mesh)
    require(before==after,'original-geometry-weights-or-full-resolution-textures-changed')
    args.output.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output),compress=True)
    result={'schemaVersion':'aw-hil.person-source-preparation-result/1','sourceSha256':sha(args.source),
        'profileSha256':sha(args.profile),'preparedSourceSha256':sha(args.output),'bytes':args.output.stat().st_size,
        'preservedOriginal':before,'animations':measurements,'engineVerified':False,'productionAccepted':False}
    args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
