"""AW-HIL original engineering design; authored dimensions, not measured equipment."""
import bpy,math,json,hashlib,sys
from pathlib import Path
from mathutils import Vector
OUT=Path(sys.argv[sys.argv.index('--')+1]).resolve();OUT.mkdir(exist_ok=True,parents=True)
if any((OUT/name).exists() for name in ('aw-hil-traffic-light-design.blend','aw-hil-traffic-light-design.glb',
                                       'workbench-source.blend','workbench-source.json')):
 raise ValueError('Refuse to overwrite an existing authored design or delivery')
P={'poleHeightM':4.2,'poleRadiusM':.057,'baseWidthM':.32,'baseHeightM':.055,
'headWidthM':.34,'headHeightM':1.08,'headDepthM':.22,'headCenterHeightM':3.38,
'lensRadiusM':.105,'lensSpacingM':.31,'visorDepthM':.16,'cylinderSegments':64}
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene;scene.unit_settings.system='METRIC';scene.unit_settings.scale_length=1
materials={}
def mat(name,color,metallic,roughness):
 m=bpy.data.materials.new(name);m.use_nodes=True;bs=m.node_tree.nodes.get('Principled BSDF');bs.inputs['Base Color'].default_value=(*color,1);bs.inputs['Metallic'].default_value=metallic;bs.inputs['Roughness'].default_value=roughness;materials[name]=m;return m
pole=mat('Galvanized_steel_design',(.32,.36,.39),.82,.37)
black=mat('Black_housing_design',(.018,.022,.024),.28,.38)
rubber=mat('Dark_lens_gasket',(.012,.012,.012),0,.72)
colors={'red':(.19,.008,.006),'amber':(.23,.075,.003),'green':(.006,.10,.035)}
lens={n:mat(n+'_unlit_lens_design',c,.05,.20) for n,c in colors.items()}
def assign(obj,name,material):
 obj.name=name
 if material is not None:obj.data.materials.append(material)
def bevel(obj,width,segments=3):
 mod=obj.modifiers.new('Manufactured_edge_radius_design','BEVEL');mod.width=width;mod.segments=segments
 obj.modifiers.new('Weighted_vertex_normals','WEIGHTED_NORMAL')
def box(name,location,dimensions,material,radius=.005):
 bpy.ops.mesh.primitive_cube_add(size=1,location=location);o=bpy.context.object;o.dimensions=dimensions;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);assign(o,name,material)
 if radius:bevel(o,radius)
 return o
def cyl(name,radius,depth,location,material,axis='Z',vertices=64):
 bpy.ops.mesh.primitive_cylinder_add(vertices=vertices,radius=radius,depth=depth,location=location);o=bpy.context.object
 if axis=='X':o.rotation_euler[1]=math.pi/2
 elif axis=='Y':o.rotation_euler[0]=math.pi/2
 assign(o,name,material);bevel(o,.0015,2)
 for p in o.data.polygons:p.use_smooth=True
 return o
box('Bolted_mounting_base',(0,0,P['baseHeightM']/2),(P['baseWidthM'],P['baseWidthM'],P['baseHeightM']),pole,.012)
cyl('Steel_pole',P['poleRadiusM'],P['poleHeightM'],(0,0,P['poleHeightM']/2),pole)
for x in (-.115,.115):
 for y in (-.115,.115):
  cyl('Anchor_bolt_washer',.019,.004,(x,y,.058),pole,vertices=32)
  cyl('Hex_anchor_nut',.013,.016,(x,y,.067),pole,vertices=6)
# Lamp faces +X. Axis and source-scale proof is the authored script, not an inferred model orientation.
hx=.23;hz=P['headCenterHeightM']
box('Signal_back_housing',(hx,0,hz),(P['headDepthM'],P['headWidthM'],P['headHeightM']),black,.024)
box('Signal_backplate',(hx-.095,0,hz),(.025,P['headWidthM']+.12,P['headHeightM']+.12),black,.018)
for z in (hz-.38,hz+.38):
 cyl('Head_mount_clamp',.073,.06,(0,0,z),pole)
 box('Head_mount_arm',(.09,0,z),(.19,.045,.045),pole,.006)
for index,name in enumerate(('red','amber','green')):
 z=hz+P['lensSpacingM']*(1-index);front=hx+P['headDepthM']/2
 cyl(name+'_rubber_retainer',P['lensRadiusM']+.017,.025,(front+.007,0,z),rubber,'X')
 cyl(name+'_full_lens_mesh',P['lensRadiusM'],.014,(front+.024,0,z),lens[name],'X')
 # Distinct mesh grooves suggest a molded optical lens without inventing photometry.
 for r in (.025,.045,.065,.085,.10):
  bpy.ops.mesh.primitive_torus_add(major_radius=r,minor_radius=.0011,major_segments=64,minor_segments=6,location=(front+.032,0,z),rotation=(0,math.pi/2,0));assign(bpy.context.object,name+'_lens_groove',lens[name])
 # Open lower sector: black curved visor provides side/top shading, no rectangular placeholder plane.
 verts=[];faces=[];steps=48;radius=P['lensRadiusM']+.018
 for i in range(steps+1):
  angle=math.radians(-20+220*i/steps);y=math.cos(angle)*radius;zz=z+math.sin(angle)*radius
  verts.extend([(front+.003,y,zz),(front+P['visorDepthM'],y,zz)])
 for i in range(steps):faces.append((2*i,2*i+1,2*i+3,2*i+2))
 mesh=bpy.data.meshes.new(name+'_visor_mesh');mesh.from_pydata(verts,[],faces);mesh.update();o=bpy.data.objects.new(name+'_curved_sun_visor',mesh);scene.collection.objects.link(o);assign(o,o.name,black);m=o.modifiers.new('Sheet_thickness_design','SOLIDIFY');m.thickness=.003
 for dz in (-.115,.115):
  for yy in (-.135,.135):cyl(name+'_housing_screw',.004,.005,(front+.005,yy,z+dz),pole,'X',16)
scene['source']='AW-HIL original authored engineering design'
scene['parameterSource']='Author-selected design dimensions in metres; not a measured or certified traffic signal'
scene['engineVerified']=False;scene['productionAccepted']=False
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'aw-hil-traffic-light-design.blend'))
assert bpy.ops.export_scene.gltf(filepath=str(OUT/'aw-hil-traffic-light-design.glb'),export_format='GLB',export_apply=True,export_animations=False,export_cameras=False,export_lights=False)=={'FINISHED'}
raw=(OUT/'aw-hil-traffic-light-design.glb').read_bytes();assert len(raw)<=16*1024*1024
report={'schemaVersion':'aw-hil.original-model-design/1','source':'AW-HIL project engineering design','parameters':P,'designFrame':{'unit':'m','forward':'+X','left':'+Y','up':'+Z','origin':'pole base center on mounting surface'},'notMeasured':True,'lightState':'three lenses remain unlit authored materials; no signal controller','glbBytes':len(raw),'glbSha256':hashlib.sha256(raw).hexdigest(),'tool':bpy.app.version_string,'buildHash':bpy.app.build_hash.decode(),'engineVerified':False,'productionAccepted':False}
(OUT/'design-parameters.json').write_text(json.dumps(report,indent=2),encoding='utf8');print('AW_SIGNAL_DESIGN',json.dumps(report))
# Preserve the original design and source-catalog preview above. The editable
# workbench source is a distinct delivery with explicit semantics and collision.
visual=[o for o in scene.objects if o.type=='MESH']
points=[o.matrix_world@Vector(corner) for o in visual for corner in o.bound_box]
low=[min(p[i] for p in points) for i in range(3)];high=[max(p[i] for p in points) for i in range(3)]
collision=box('collision_body',tuple((a+b)/2 for a,b in zip(low,high)),tuple(b-a for a,b in zip(low,high)),None,0)
collision.hide_render=True
scene['awhil_units']='meter';scene['awhil_forward_axis']='+X';scene['awhil_up_axis']='+Z'
scene['awhil_start_mode']='original-engineering-design'
semantics={'schemaVersion':'aw-hil.model-semantics/1','type':'traffic-light',
           'lamps':{'red':'red_full_lens_mesh','yellow':'amber_full_lens_mesh','green':'green_full_lens_mesh'}}
scene['awhil_semantic_map']=json.dumps(semantics)
source=OUT/'workbench-source.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(source),compress=True)
delivery={'schemaVersion':'aw-hil.original-model-workbench-source/1',
 'originalDesignSha256':hashlib.sha256((OUT/'aw-hil-traffic-light-design.blend').read_bytes()).hexdigest(),
 'sourceBlendSha256':hashlib.sha256(source.read_bytes()).hexdigest(),'sourceBytes':source.stat().st_size,
 'semantics':semantics,'bounds':{'min':low,'max':high},'measuredEquipment':False,
 'lightState':'unlit engineering surfaces; native signal controller not yet connected',
 'engineVerified':False,'productionAccepted':False}
(OUT/'workbench-source.json').write_text(json.dumps(delivery,indent=2),encoding='utf-8')
