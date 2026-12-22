"""Convert one MIT Rocketbox avatar to a self-contained GLB without geometric fitting."""
from pathlib import Path
import bpy, json, hashlib, sys
from mathutils import Vector
ROOT = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
SOURCE = ROOT / 'Assets/Avatars/Adults/Male_Adult_01'
OUTPUT = ROOT / 'converted'
OUTPUT.mkdir(exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
assert bpy.ops.import_scene.fbx(filepath=str(SOURCE/'Export/Male_Adult_01.fbx'), use_anim=False) == {'FINISHED'}
# Original FBX stores author-machine texture paths. Resolve the exact same
# basenames from this model's official, hash-recorded texture directory.
relinked = []
for image in bpy.data.images:
    if image.source != 'FILE': continue
    local = SOURCE/'Textures'/Path(image.filepath).name
    assert local.is_file(), str(local)
    image.filepath = str(local); image.reload()
    assert tuple(image.size) == (2048,2048)
    if 'color' in local.name: image.colorspace_settings.name = 'sRGB'
    else: image.colorspace_settings.name = 'Non-Color'
    relinked.append({'file':local.name,'sha256':hashlib.sha256(local.read_bytes()).hexdigest(),'width':image.size[0],'height':image.size[1]})
for material in bpy.data.materials:
    if not material.use_nodes: continue
    shader = next(node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
    # Match the author's import guidance: Max diffuse textures are not to be
    # darkened by Unity/Principled's default flat diffuse multiplier.
    shader.inputs['Base Color'].default_value=(1,1,1,1)
    shader.inputs['Metallic'].default_value=0
    if material.name == 'm002_opacity':
        image = next(node for node in material.node_tree.nodes if node.type=='TEX_IMAGE' and node.image and Path(node.image.filepath).name=='m002_opacity_color.tga')
        for link in list(material.node_tree.links):
            if link.to_socket == shader.inputs['Alpha']: material.node_tree.links.remove(link)
        material.node_tree.links.new(image.outputs['Alpha'], shader.inputs['Alpha'])
        material.surface_render_method = 'DITHERED'
    for node in material.node_tree.nodes:
        if node.type=='TEX_IMAGE' and node.image: node.image.pack()
# Keep source mesh topology, authored object transforms, original unit metadata,
# rig, weights and full-resolution textures. No recentering, rescaling or decimation.
def bounds():
    dg=bpy.context.evaluated_depsgraph_get(); points=[]
    widgets={bone.custom_shape for arm in bpy.context.scene.objects if arm.type=='ARMATURE' for bone in arm.pose.bones if bone.custom_shape}
    for obj in bpy.context.scene.objects:
        if obj.type!='MESH' or obj in widgets: continue
        ev=obj.evaluated_get(dg); mesh=ev.to_mesh()
        points.extend([tuple(ev.matrix_world@v.co) for v in mesh.vertices]); ev.to_mesh_clear()
    assert points
    return {'min':[min(p[i] for p in points) for i in range(3)],'max':[max(p[i] for p in points) for i in range(3)]}
source_bounds=bounds();source_bones=sum(len(o.data.bones) for o in bpy.data.objects if o.type=='ARMATURE')
source_vertices=sum(len(o.data.vertices) for o in bpy.data.objects if o.type=='MESH')
assert source_bones==80 and source_vertices>1000
bpy.ops.wm.save_as_mainfile(filepath=str(OUTPUT/'rocketbox-male-adult-01.blend'))
status=bpy.ops.export_scene.gltf(filepath=str(OUTPUT/'rocketbox-male-adult-01.glb'),export_format='GLB',export_image_format='AUTO',export_texcoords=True,export_normals=True,export_materials='EXPORT',export_skins=True,export_animations=False,export_apply=False,export_cameras=False,export_lights=False,export_extras=False)
assert status=={'FINISHED'}
raw=(OUTPUT/'rocketbox-male-adult-01.glb').read_bytes()
bpy.ops.wm.read_factory_settings(use_empty=True)
assert bpy.ops.import_scene.gltf(filepath=str(OUTPUT/'rocketbox-male-adult-01.glb'))=={'FINISHED'}
read_bounds=bounds();read_bones=sum(len(o.data.bones) for o in bpy.data.objects if o.type=='ARMATURE')
assert read_bones>=source_bones
assert max(abs(source_bounds[k][i]-read_bounds[k][i]) for k in ('min','max') for i in range(3))<1e-4
report={'tool':bpy.app.version_string,'buildHash':bpy.app.build_hash.decode(),'sourceBoundsBlenderZUp':source_bounds,'readbackBoundsBlenderZUp':read_bounds,'sourceBoneCount':source_bones,'readbackBoneCount':read_bones,'sourceVertices':source_vertices,'relinkedTextures':relinked,'glbBytes':len(raw),'glbSha256':hashlib.sha256(raw).hexdigest(),'engineVerified':False,'productionAccepted':False,'changes':['Relink exact official texture basenames from author-machine paths','Pack original full-resolution textures','Use opacity texture alpha channel; preserve body/head opaque surfaces','No geometry rescale, recenter, decimation or rig fitting; no CARLA import']}
(OUTPUT/'conversion-report.json').write_text(json.dumps(report,indent=2),encoding='utf8')
print('AW_ROCKETBOX',json.dumps(report))
