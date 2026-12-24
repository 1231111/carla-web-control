"""AWHIL modeling workbench Blender script.

Modes (argv after --): blank|reference|add-reference|parametric|ai|external|inspect <job.json>
blank is pure from-scratch: no objects, collections, bones, locators or collision placeholders.
reference/add-reference is an explicit optional guide only and is excluded from validation/export.
ai executes a recorded semantic-API plan (local agent); external imports a provider GLB and
engineers it (inspect -> semantic repair -> validate). Both record every step in report.json.
Job: {type, params, blendPath, outDir, name, aiSpec?, aiPlan?, externalGlbPath?, sourceInfo?}
Writes report.json into outDir; parametric/ai/external/inspect also export model.glb/model.fbx.
Run headless: blender -b --python modeling.py -- parametric job.json

Semantic engineering API (exact coordinates, meters, +X forward, +Z up, origin on ground):
set_vehicle_dimensions / set_wheelbase / set_track / separate_wheels /
create_pedestrian_skeleton / add_animation(stand|walk|run) / separate_traffic_lights /
add_collision / validate_model. Parametric builders and the AI plan both go through it.
"""
import json, math, os, sys, copy, hashlib
import bpy
from mathutils import Vector

def job():
    argv = sys.argv[sys.argv.index('--') + 1:]
    with open(argv[1], encoding='utf-8') as f:
        return argv[0], json.load(f)

def clean():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    for block in (bpy.data.meshes, bpy.data.armatures, bpy.data.materials, bpy.data.actions,
                  bpy.data.cameras, bpy.data.lights, bpy.data.curves, bpy.data.images):
        for item in list(block):
            if item.users == 0:
                block.remove(item)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)
    bpy.context.scene.world = None
    for world in list(bpy.data.worlds):
        if world.users == 0:
            bpy.data.worlds.remove(world)
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1.0
    scene.render.fps = 24

def collection(name):
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col

def move(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)
    return obj

def material(name, color, metallic=0.0, roughness=0.6, emission=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    # Default node display names follow Blender's UI language. Node RNA type is
    # stable across zh_CN/en_US preferences and user-renamed shader nodes.
    bsdf = next((node for node in mat.node_tree.nodes if node.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        raise ValueError('材质缺少 Principled BSDF 着色节点')
    bsdf.inputs['Base Color'].default_value = (*color, 1)
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Roughness'].default_value = roughness
    if emission:
        bsdf.inputs['Emission Color'].default_value = (*emission, 1)
        bsdf.inputs['Emission Strength'].default_value = 2.0
    return mat

def hex_rgb(value, fallback=(0.2, 0.4, 0.8)):
    try:
        v = str(value).lstrip('#')
        return tuple(int(v[i:i+2], 16) / 255 for i in (0, 2, 4))
    except Exception:
        return fallback

def box(name, loc, scale, mat, col, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.dimensions = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel:
        mod = obj.modifiers.new('bev', 'BEVEL'); mod.width = bevel; mod.segments = 2
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=mod.name)
    if mat: obj.data.materials.append(mat)
    return move(obj, col)

def cyl(name, loc, radius, depth, mat, col, rot=(0, 0, 0), vertices=24):
    bpy.ops.mesh.primitive_cylinder_add(location=loc, radius=radius, depth=depth, rotation=rot, vertices=vertices)
    obj = bpy.context.active_object; obj.name = name
    if mat: obj.data.materials.append(mat)
    return move(obj, col)

def sphere(name, loc, scale, mat, col):
    bpy.ops.mesh.primitive_uv_sphere_add(location=loc, segments=24, ring_count=16)
    obj = bpy.context.active_object; obj.name = name; obj.dimensions = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bpy.ops.object.shade_smooth()
    if mat: obj.data.materials.append(mat)
    return move(obj, col)

def empty(name, loc, col, display='PLAIN_AXES', size=0.2):
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = display; obj.empty_display_size = size; obj.location = loc
    col.objects.link(obj)
    return obj

def armature(name, bones, col):
    """bones: [(name, head, tail, parent)]"""
    data = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, data)
    col.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode='EDIT')
    made = {}
    for bname, head, tail, parent in bones:
        bone = data.edit_bones.new(bname)
        bone.head, bone.tail = head, tail
        if parent and parent in made:
            bone.parent = made[parent]
        made[bname] = bone
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj

def skin(obj, arm, bone):
    group = obj.vertex_groups.new(name=bone)
    group.add(list(range(len(obj.data.vertices))), 1.0, 'REPLACE')
    mod = obj.modifiers.new('Armature', 'ARMATURE'); mod.object = arm
    obj.parent = arm

PERSON_BONES = lambda h: [
    ('hips', (0, 0, h*0.52), (0, 0, h*0.62), None),
    ('spine', (0, 0, h*0.62), (0, 0, h*0.78), 'hips'),
    ('neck', (0, 0, h*0.78), (0, 0, h*0.86), 'spine'),
    ('head', (0, 0, h*0.86), (0, 0, h*1.0), 'neck'),
    ('upper_arm.L', (0, 0.22, h*0.80), (0, 0.45, h*0.62), 'spine'),
    ('forearm.L', (0, 0.45, h*0.62), (0, 0.55, h*0.45), 'upper_arm.L'),
    ('upper_arm.R', (0, -0.22, h*0.80), (0, -0.45, h*0.62), 'spine'),
    ('forearm.R', (0, -0.45, h*0.62), (0, -0.55, h*0.45), 'upper_arm.R'),
    ('thigh.L', (0, 0.11, h*0.52), (0, 0.13, h*0.28), 'hips'),
    ('shin.L', (0, 0.13, h*0.28), (0, 0.13, h*0.04), 'thigh.L'),
    ('thigh.R', (0, -0.11, h*0.52), (0, -0.13, h*0.28), 'hips'),
    ('shin.R', (0, -0.13, h*0.28), (0, -0.13, h*0.04), 'thigh.R'),
]

# ---------------------------------------------------------------- semantic API
WHEEL_LABELS = (('FL', 1, 1), ('FR', 1, -1), ('RL', -1, 1), ('RR', -1, -1))
LAMP_LABELS = ('red', 'yellow', 'green')

def _col(name):
    return bpy.data.collections.get(name) or collection(name)

def _find(name):
    return bpy.data.objects.get(name)

def _named(prefix):
    """Objects named prefix or prefix.NNN (Blender duplicate suffix), no reference guides."""
    return [o for o in bpy.data.objects
            if (o.name == prefix or o.name.startswith(prefix + '.'))
            and not o.get('awhil_reference_guide')]

def _model_meshes(include_collision=False):
    return [o for o in bpy.data.objects if o.type == 'MESH'
            and not o.get('awhil_reference_guide')
            and (include_collision or not o.name.startswith('collision'))]

def _bounds(objs):
    mins, maxs = [1e9] * 3, [-1e9] * 3
    for obj in objs:
        for corner in obj.bound_box:
            world = obj.matrix_world @ Vector(corner)
            for i in range(3):
                mins[i] = min(mins[i], world[i]); maxs[i] = max(maxs[i], world[i])
    return mins, maxs

def _dims(objs):
    if not objs:
        return None
    mins, maxs = _bounds(objs)
    return [maxs[i] - mins[i] for i in range(3)]

def _set_box(obj, loc, dims):
    obj.location = loc
    obj.dimensions = dims
    bpy.context.view_layer.update()
    return obj

def _ensure_material(name, color, metallic=0.0, roughness=0.6, emission=None):
    return bpy.data.materials.get(name) or material(name, color, metallic, roughness, emission)

def _scale_group_to(objs, target):
    """Non-uniformly scale root objects so combined bounds equal target dims,
    recentered on x/y=0 and grounded at z=0. Used for imported external meshes."""
    objs = [o for o in objs if o.type == 'MESH']
    if not objs:
        raise ValueError('没有可缩放的网格')
    bpy.context.view_layer.update()
    mins, maxs = _bounds(objs)
    current = [max(maxs[i] - mins[i], 1e-6) for i in range(3)]
    factors = [float(target[i]) / current[i] for i in range(3)]
    center = [(mins[i] + maxs[i]) / 2 for i in range(3)]
    roots = [o for o in objs if o.parent not in objs]
    for root in roots:
        loc = root.location
        root.location = ((loc.x - center[0]) * factors[0],
                         (loc.y - center[1]) * factors[1],
                         (loc.z - mins[2]) * factors[2])
        root.scale = (root.scale.x * factors[0], root.scale.y * factors[1],
                      root.scale.z * factors[2])
    bpy.context.view_layer.update()
    return {'fromDimensions': current, 'toDimensions': [float(t) for t in target],
            'factors': factors, 'actualDimensions': _dims(objs)}

def set_vehicle_dimensions(length, width, height):
    """Exact vehicle envelope. Named body parts are repositioned precisely; an
    imported mesh without a named body is group-scaled to the envelope."""
    length, width, height = float(length), float(width), float(height)
    body = _find('body')
    if body is None:
        result = _scale_group_to(_model_meshes(), (length, width, height))
        result.update({'length': length, 'width': width, 'height': height, 'appliedTo': 'group'})
        return result
    _set_box(body, (0, 0, height * 0.36), (length, width, height * 0.52))
    cabin = _find('cabin')
    if cabin:
        _set_box(cabin, (-length * 0.05, 0, height * 0.72),
                 (length * 0.52, width * 0.88, height * 0.42))
    roof = _find('roof')
    if roof:
        _set_box(roof, (-length * 0.05, 0, height - 0.03),
                 (length * 0.46, width * 0.82, 0.06))
    for prefix, x, z, dz in (('headlamp', length / 2 - 0.03, height * 0.42, 0.12),
                             ('taillamp', -length / 2 + 0.03, height * 0.44, 0.10)):
        for lamp in _named(prefix):
            side = 1 if lamp.location.y >= 0 else -1
            _set_box(lamp, (x, side * width * 0.32, z), (0.06, width * 0.24, dz))
    collision = _find('collision_body')
    if collision:
        _set_box(collision, (0, 0, height / 2), (length, width, height))
    bpy.context.view_layer.update()
    return {'length': length, 'width': width, 'height': height, 'appliedTo': 'body-parts',
            'actualDimensions': _dims(_model_meshes(include_collision=True))}

def _wheel_parts(label):
    return (_find('wheel_' + label), _find('hub_' + label),
            _find('wheel_locator_' + label))

def _wheel_positions():
    positions = {}
    for label, _sx, _sy in WHEEL_LABELS:
        wheel = _find('wheel_' + label)
        if wheel:
            positions[label] = [round(v, 4) for v in wheel.location]
    return positions

def set_wheelbase(wheelbase):
    """Move existing wheel/hub/locator centers to x=+-wheelbase/2 exactly."""
    wheelbase = float(wheelbase)
    moved = []
    for label, sx, _sy in WHEEL_LABELS:
        for obj in _wheel_parts(label):
            if obj:
                obj.location.x = sx * wheelbase / 2
                moved.append(obj.name)
    if not moved:
        raise ValueError('四轮部件不存在，请先 separate_wheels')
    bpy.context.view_layer.update()
    return {'wheelbase': wheelbase, 'moved': moved, 'wheelPositions': _wheel_positions()}

def set_track(track):
    """Move existing wheel/hub/locator centers to y=+-track/2 exactly
    (hubs keep their outward face offset)."""
    track = float(track)
    moved = []
    for label, _sx, sy in WHEEL_LABELS:
        wheel, hub, locator = _wheel_parts(label)
        if wheel:
            wheel.location.y = sy * track / 2; moved.append(wheel.name)
        if locator:
            locator.location.y = sy * track / 2; moved.append(locator.name)
        if hub and wheel:
            hub.location.y = sy * (track / 2 + wheel.dimensions.z / 2 + 0.015)  # local z = axle depth
            moved.append(hub.name)
    if not moved:
        raise ValueError('四轮部件不存在，请先 separate_wheels')
    bpy.context.view_layer.update()
    return {'track': track, 'moved': moved, 'wheelPositions': _wheel_positions()}

def separate_wheels(wheelbase, track, radius, width):
    """Ensure four separate wheel objects (+hubs+locators) at exact centers.
    Existing wheels are resized/repositioned; missing ones are created. A merged
    external body mesh is left untouched and the separate wheels are added."""
    wheelbase, track, radius, width = map(float, (wheelbase, track, radius, width))
    body, rig = _col('Body'), _col('Rig')
    rubber = _ensure_material('rubber', (0.03, 0.03, 0.03), roughness=0.95)
    hub_mat = _ensure_material('hub', (0.65, 0.68, 0.72), metallic=0.9, roughness=0.3)
    created, adjusted = [], []
    for label, sx, sy in WHEEL_LABELS:
        x, y = sx * wheelbase / 2, sy * track / 2
        wheel, hub, locator = _wheel_parts(label)
        if wheel is None:
            wheel = cyl('wheel_' + label, (x, y, radius), radius, width, rubber,
                        body, (math.pi / 2, 0, 0), 32)
            created.append(wheel.name)
        else:
            wheel.rotation_euler = (math.pi / 2, 0, 0)
            _set_box(wheel, (x, y, radius), (radius * 2, radius * 2, width))  # local axes, axle=local z
            adjusted.append(wheel.name)
        hub_y = y + sy * (width / 2 + 0.015)
        if hub is None:
            hub = cyl('hub_' + label, (x, hub_y, radius), radius * 0.55, 0.02,
                      hub_mat, body, (math.pi / 2, 0, 0), 24)
            created.append(hub.name)
        else:
            hub.rotation_euler = (math.pi / 2, 0, 0)
            _set_box(hub, (x, hub_y, radius), (radius * 1.1, radius * 1.1, 0.02))
        if locator is None:
            empty('wheel_locator_' + label, (x, y, radius), rig, 'CIRCLE', radius)
            created.append('wheel_locator_' + label)
        else:
            locator.location = (x, y, radius)
    bpy.context.view_layer.update()
    return {'wheelbase': wheelbase, 'track': track, 'radius': radius, 'width': width,
            'created': created, 'adjusted': adjusted, 'wheelPositions': _wheel_positions()}

def create_pedestrian_skeleton(height):
    """Ensure the pedestrian armature with exact bone head/tail coordinates for
    the given height; an existing armature is re-posed to the same coordinates."""
    height = float(height)
    rig = _col('Rig')
    arm = next((o for o in bpy.data.objects if o.type == 'ARMATURE'
                and not o.get('awhil_reference_guide')), None)
    if arm is None:
        arm = armature('Armature', PERSON_BONES(height), rig)
        created = True
    else:
        created = False
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode='EDIT')
        made = {}
        for bname, head, tail, parent in PERSON_BONES(height):
            bone = arm.data.edit_bones.get(bname) or arm.data.edit_bones.new(bname)
            bone.head, bone.tail = head, tail
            bone.parent = made.get(parent) if parent else None
            made[bname] = bone
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()
    return {'armature': arm.name, 'height': height, 'created': created,
            'bones': [b.name for b in arm.data.bones]}

def add_animation(name, arm=None):
    """Create/replace a stand|walk|run action with exact keyframes on the
    pedestrian armature. Stand is a held zero pose, not a missing action."""
    if name not in ('stand', 'walk', 'run'):
        raise ValueError('动画只支持 stand/walk/run')
    arm = arm or next((o for o in bpy.data.objects if o.type == 'ARMATURE'
                       and not o.get('awhil_reference_guide')), None)
    if arm is None:
        raise ValueError('行人骨骼不存在，请先 create_pedestrian_skeleton')
    existing = bpy.data.actions.get(name)
    if existing:
        if arm.animation_data and arm.animation_data.action == existing:
            arm.animation_data.action = None
        bpy.data.actions.remove(existing)
    action = bpy.data.actions.new(name)
    arm.animation_data_create(); arm.animation_data.action = action
    swing = {'stand': 0.0, 'walk': 0.28, 'run': 0.45}[name]
    frames = (1, 25) if name == 'stand' else (1, 9, 17) if name == 'run' else (1, 13, 25)
    phases = (0.0, 0.0) if name == 'stand' else (0.0, math.pi, math.pi * 2)
    for frame, phase in zip(frames, phases):
        for bone_name, sign in (('thigh.L', 1), ('thigh.R', -1),
                                ('upper_arm.L', -0.6), ('upper_arm.R', 0.6),
                                ('shin.L', -0.5), ('shin.R', 0.5)):
            pose = arm.pose.bones.get(bone_name)
            if pose is None:
                continue
            pose.rotation_mode = 'XYZ'
            pose.rotation_euler = (sign * swing * math.sin(phase), 0, 0)
            pose.keyframe_insert('rotation_euler', frame=frame)
    for pose in arm.pose.bones:
        pose.rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()
    return {'animation': name, 'armature': arm.name, 'frames': list(frames),
            'swingRad': swing}

def separate_traffic_lights(pole_height, arm_length, head_count=1, lamp_radius=0.14):
    """Ensure separate red/yellow/green lamp-face objects per head at exact
    positions on the +X face of each housing, plus lamp locators."""
    pole_height, arm_length, lamp_radius = map(float, (pole_height, arm_length, lamp_radius))
    head_count = int(head_count)
    body, rig = _col('Body'), _col('Rig')
    housing_mat = _ensure_material('housing', (0.05, 0.05, 0.06), roughness=0.7)
    colors = {'red': (0.85, 0.08, 0.08), 'yellow': (0.95, 0.75, 0.10),
              'green': (0.10, 0.80, 0.25)}
    created, adjusted, positions = [], [], {}
    for head in range(head_count):
        x = arm_length if head_count == 1 else arm_length * head / max(head_count - 1, 1)
        top = pole_height - 0.25
        housing = _find(f'head_{head}')
        housing_loc = (x, 0, top - lamp_radius * 2.6)
        housing_dims = (lamp_radius * 2.6, lamp_radius * 2.4, lamp_radius * 6.4)
        if housing is None:
            housing = box(f'head_{head}', housing_loc, housing_dims, housing_mat, body, 0.03)
            created.append(housing.name)
        else:
            _set_box(housing, housing_loc, housing_dims); adjusted.append(housing.name)
        for i, label in enumerate(LAMP_LABELS):
            z = top - lamp_radius - i * lamp_radius * 2.2
            lamp_x = x + lamp_radius * 1.35
            mat = _ensure_material(f'lamp_{label}', colors[label], emission=colors[label])
            lamp = _find(f'lamp_{label}_{head}')
            if lamp is None:
                lamp = cyl(f'lamp_{label}_{head}', (lamp_x, 0, z), lamp_radius, 0.05,
                           mat, body, (0, math.pi / 2, 0), 32)
                created.append(lamp.name)
            else:
                lamp.rotation_euler = (0, math.pi / 2, 0)
                _set_box(lamp, (lamp_x, 0, z), (lamp_radius * 2, lamp_radius * 2, 0.05))  # local axes, face=local z
                adjusted.append(lamp.name)
            locator = _find(f'lamp_locator_{label}_{head}')
            if locator is None:
                empty(f'lamp_locator_{label}_{head}', (x + lamp_radius * 1.4, 0, z),
                      rig, 'SPHERE', lamp_radius)
            else:
                locator.location = (x + lamp_radius * 1.4, 0, z)
            positions[f'{label}_{head}'] = [round(lamp_x, 4), 0, round(z, 4)]
    for obj in list(bpy.data.objects):
        parts = obj.name.rsplit('_', 1)
        if (obj.name.startswith(('lamp_', 'head_')) and parts[-1].isdigit()
                and int(parts[-1]) >= head_count and not obj.get('awhil_reference_guide')):
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.view_layer.update()
    return {'headCount': head_count, 'lampRadius': lamp_radius, 'created': created,
            'adjusted': adjusted, 'lampPositions': positions}

def add_collision(kind, params):
    """Replace collision placeholders with one exact collision body for the kind."""
    params = params or {}
    col = _col('Collision')
    for obj in list(bpy.data.objects):
        if obj.name.startswith('collision') and not obj.get('awhil_reference_guide'):
            bpy.data.objects.remove(obj, do_unlink=True)
    if kind == 'person':
        h, build = float(params.get('height', 1.75)), float(params.get('build', 1.0))
        obj = cyl('collision_capsule', (0, 0, h / 2), 0.30 * build, h * 0.92, None, col)
    elif kind == 'traffic-light':
        pole_h = float(params.get('poleHeight', 4.2))
        obj = cyl('collision_pole', (0, 0, pole_h / 2), 0.14, pole_h, None, col)
    else:
        length = float(params.get('length', 1.0)); width = float(params.get('width', 1.0))
        height = float(params.get('height', 1.0))
        obj = box('collision_body', (0, 0, height / 2), (length, width, height), None, col)
    bpy.context.view_layer.update()
    return {'collision': obj.name, 'dimensions': [round(v, 4) for v in obj.dimensions],
            'location': [round(v, 4) for v in obj.location]}

def validate_model(kind, params=None):
    """Read back the actual scene and check it against the semantic contract.
    Each failed check names the repair op that can fix it, when one exists."""
    params = params or {}
    checks = []

    def check(name, passed, detail, repair=None):
        checks.append({'name': name, 'passed': bool(passed), 'detail': detail,
                       'repair': repair})

    bpy.context.view_layer.update()
    meshes = _model_meshes(include_collision=True)
    body_meshes = _model_meshes()
    check('网格存在', bool(body_meshes), f'meshCount={len(body_meshes)}')
    dims = _dims(meshes)
    bounds = None
    if meshes:
        mins, maxs = _bounds(meshes)
        bounds = {'min': mins, 'max': maxs}
        check('尺寸为正', all(d > 0.01 for d in dims), f'dimensions={dims}')
        check('原点落地', mins[2] >= -0.05, f'minZ={mins[2]:.3f}m', repair='ground_align')
    materials = sorted({m.name for o in body_meshes for m in o.data.materials if m})
    check('材质存在', bool(materials), f'materials={materials}', repair='ensure_material')
    collision = [o.name for o in meshes if o.name.startswith('collision')]
    check('碰撞体存在', bool(collision), f'collision={collision}', repair='add_collision')

    def dim_check(label, axis, expected, tol, repair):
        if dims is None or expected is None:
            return
        check(label, abs(dims[axis] - float(expected)) <= tol,
              f'expected={expected} actual={dims[axis]:.3f} tol={tol}', repair=repair)

    if kind == 'vehicle':
        dim_check('车长回读', 0, params.get('length'), 0.08, 'set_vehicle_dimensions')
        expected_width = None
        if params.get('width') is not None:
            expected_width = max(float(params['width']),
                                 float(params.get('track', 0)) + float(params.get('wheelWidth', 0)))
        dim_check('车宽回读', 1, expected_width, 0.08, 'set_vehicle_dimensions')
        dim_check('车高回读', 2, params.get('height'), 0.08, 'set_vehicle_dimensions')
        positions = _wheel_positions()
        check('四轮部件', len(positions) == 4, f'wheels={sorted(positions)}',
              repair='separate_wheels')
        if len(positions) == 4 and params.get('wheelbase') is not None:
            wb, track, radius = (float(params['wheelbase']), float(params['track']),
                                 float(params['wheelRadius']))
            bad_x = [k for k, sx, _ in WHEEL_LABELS
                     if abs(positions[k][0] - sx * wb / 2) > 0.02]
            bad_y = [k for k, _, sy in WHEEL_LABELS
                     if abs(positions[k][1] - sy * track / 2) > 0.02]
            bad_z = [k for k in positions if abs(positions[k][2] - radius) > 0.02]
            check('轮位轴距', not bad_x, f'wheelPositions={positions} bad={bad_x}',
                  repair='set_wheelbase')
            check('轮位轮距', not bad_y, f'wheelPositions={positions} bad={bad_y}',
                  repair='set_track')
            check('轮心高度', not bad_z, f'radius={radius} bad={bad_z}',
                  repair='separate_wheels')
    elif kind == 'person':
        dim_check('身高回读', 2, params.get('height'), 0.08, 'set_person_height')
        arm = next((o for o in bpy.data.objects if o.type == 'ARMATURE'
                    and not o.get('awhil_reference_guide')), None)
        bones = {b.name for b in arm.data.bones} if arm else set()
        required = {'hips', 'spine', 'neck', 'head', 'upper_arm.L', 'forearm.L',
                    'upper_arm.R', 'forearm.R', 'thigh.L', 'shin.L', 'thigh.R', 'shin.R'}
        check('行人骨骼', required <= bones, f'missing={sorted(required - bones)}',
              repair='create_pedestrian_skeleton')
        wanted = params.get('animation') or 'walk'
        actions = [a.name for a in bpy.data.actions]
        check('行人动画', wanted in actions, f'expected={wanted} actions={actions}',
              repair='add_animation')
    elif kind == 'traffic-light':
        dim_check('灯杆高度回读', 2, params.get('poleHeight'), 0.15,
                  'separate_traffic_lights')
        heads = int(params.get('headCount', 1))
        lamps = {label: [_find(f'lamp_{label}_{h}') for h in range(heads)]
                 for label in LAMP_LABELS}
        present = all(all(lamps[label]) for label in LAMP_LABELS)
        check('三色灯面分离', present,
              f'lamps={ {k: [o.name if o else None for o in v] for k, v in lamps.items()} }',
              repair='separate_traffic_lights')
        if present:
            ordered = all(lamps['red'][h].location.z > lamps['yellow'][h].location.z
                          > lamps['green'][h].location.z for h in range(heads))
            facing = all(lamps[label][h].location.x > 0 for label in LAMP_LABELS
                         for h in range(heads))
            check('灯面顺序与朝向', ordered and facing,
                  f'orderedRedYellowGreen={ordered} facingPlusX={facing}',
                  repair='separate_traffic_lights')
    else:
        dim_check('长度回读', 0, params.get('length'), 0.08, 'set_dimensions')
        dim_check('宽度回读', 1, params.get('width'), 0.08, 'set_dimensions')
        dim_check('高度回读', 2, params.get('height'), 0.08, 'set_dimensions')
    return {'passed': all(c['passed'] for c in checks), 'checks': checks,
            'dimensions': dims, 'bounds': bounds}

def _ground_align():
    meshes = _model_meshes(include_collision=True)
    if not meshes:
        raise ValueError('没有网格可落地对齐')
    mins, _maxs = _bounds(meshes)
    roots = [o for o in bpy.data.objects if o.parent is None
             and not o.get('awhil_reference_guide')]
    for root in roots:
        root.location.z -= mins[2]
    bpy.context.view_layer.update()
    return {'shiftedZ': -mins[2]}

def _ensure_materials():
    mat = _ensure_material('awhil_default', (0.55, 0.58, 0.62), roughness=0.8)
    fixed = []
    for obj in _model_meshes():
        if not obj.data.materials:
            obj.data.materials.append(mat); fixed.append(obj.name)
    return {'material': mat.name, 'fixed': fixed}

def _set_person_height(height):
    meshes = _model_meshes()
    if not meshes:
        raise ValueError('没有行人网格可缩放')
    dims = _dims(meshes)
    factor = float(height) / max(dims[2], 1e-6)
    result = _scale_group_to(meshes, (dims[0] * factor, dims[1] * factor, float(height)))
    return result

def _set_dimensions(length, width, height):
    return _scale_group_to(_model_meshes(), (float(length), float(width), float(height)))

def set_metadata(kind, name, start_mode, reference_guide=False):
    scene = bpy.context.scene
    scene['awhil_model_type'] = kind; scene['awhil_model_name'] = name
    scene['awhil_units'] = 'meter'; scene['awhil_forward_axis'] = '+X'; scene['awhil_up_axis'] = '+Z'
    scene['awhil_start_mode'] = start_mode
    scene['awhil_reference_guide'] = bool(reference_guide)

def blank(kind, name):
    """Pure from-scratch file: metadata only, no model/guide content at all."""
    clean()
    set_metadata(kind, name, 'blank-from-scratch', False)

def _mark_reference(obj):
    obj['awhil_reference_guide'] = True
    obj.hide_render = True
    return obj

def add_reference_guide(kind):
    """Optional guide chosen explicitly by the user; never part of the model."""
    if any(obj.get('awhil_reference_guide') for obj in bpy.data.objects):
        bpy.context.scene['awhil_reference_guide'] = True
        return False
    guide = collection('AWHIL辅助参考（非模型）')
    guide['awhil_reference_guide'] = True
    if kind == 'person':
        _mark_reference(armature('awhil_reference_armature', PERSON_BONES(1.75), guide))
        _mark_reference(empty('awhil_reference_collision_capsule', (0, 0, 0.9), guide, 'SPHERE', 0.35))
    elif kind == 'vehicle':
        for label, x, y in (('FL', 1.4, 0.8), ('FR', 1.4, -0.8), ('RL', -1.4, 0.8), ('RR', -1.4, -0.8)):
            _mark_reference(empty('awhil_reference_wheel_' + label, (x, y, 0.33), guide, 'CIRCLE', 0.33))
        _mark_reference(empty('awhil_reference_collision_body', (0, 0, 0.6), guide, 'CUBE', 1.0))
    elif kind == 'traffic-light':
        for i, label in enumerate(('red', 'yellow', 'green')):
            _mark_reference(empty('awhil_reference_lamp_' + label, (0, 0, 3.4 - i * 0.35), guide, 'SPHERE', 0.14))
        _mark_reference(empty('awhil_reference_collision_pole', (0, 0, 1.7), guide, 'CYLINDER', 0.15))
    else:
        _mark_reference(empty('awhil_reference_collision_body', (0, 0, 0.5), guide, 'CUBE', 0.5))
    _mark_reference(empty('awhil_reference_origin_ground', (0, 0, 0), guide))
    bpy.context.scene['awhil_reference_guide'] = True
    return True

def reference(kind, name):
    clean()
    set_metadata(kind, name, 'reference-guide-optional', True)
    add_reference_guide(kind)

def build_person(p):
    h = float(p.get('height', 1.75)); build = float(p.get('build', 1.0))
    body, rig, col_col = collection('Body'), collection('Rig'), collection('Collision')
    cloth = material('cloth', hex_rgb(p.get('color', '#2b6cb0')), roughness=0.85)
    skin_mat = material('skin', (0.85, 0.62, 0.48), roughness=0.7)
    pants = material('pants', (0.16, 0.18, 0.24), roughness=0.9)
    create_pedestrian_skeleton(h)
    arm = _find('Armature')
    parts = [
        (box('torso', (0, 0, h*0.68), (0.20*build, 0.34*build, h*0.34), cloth, body, 0.05), 'spine'),
        (sphere('head', (0, 0, h*0.93), (0.22, 0.20, h*0.15), skin_mat, body), 'head'),
        (cyl('upper_arm.L', (0, 0.34*build, h*0.71), 0.055*build, h*0.24, cloth, body, (0.5, 0, 0)), 'upper_arm.L'),
        (cyl('forearm.L', (0, 0.50*build, h*0.53), 0.045*build, h*0.22, skin_mat, body, (0.25, 0, 0)), 'forearm.L'),
        (cyl('upper_arm.R', (0, -0.34*build, h*0.71), 0.055*build, h*0.24, cloth, body, (-0.5, 0, 0)), 'upper_arm.R'),
        (cyl('forearm.R', (0, -0.50*build, h*0.53), 0.045*build, h*0.22, skin_mat, body, (-0.25, 0, 0)), 'forearm.R'),
        (cyl('thigh.L', (0, 0.12*build, h*0.40), 0.075*build, h*0.26, pants, body), 'thigh.L'),
        (cyl('shin.L', (0, 0.13*build, h*0.16), 0.055*build, h*0.26, pants, body), 'shin.L'),
        (cyl('thigh.R', (0, -0.12*build, h*0.40), 0.075*build, h*0.26, pants, body), 'thigh.R'),
        (cyl('shin.R', (0, -0.13*build, h*0.16), 0.055*build, h*0.26, pants, body), 'shin.R'),
        (box('foot.L', (0.05, 0.13*build, 0.035), (0.26, 0.10, 0.07), pants, body, 0.02), 'shin.L'),
        (box('foot.R', (0.05, -0.13*build, 0.035), (0.26, 0.10, 0.07), pants, body, 0.02), 'shin.R'),
    ]
    # feet: box loc is (x,y,z); fix y from build above already in loc[1]
    for obj, bone in parts:
        skin(obj, arm, bone)
    add_collision('person', p)
    add_animation(str(p.get('animation', 'walk')), arm)

def build_vehicle(p):
    length, width, height = float(p['length']), float(p['width']), float(p['height'])
    wheelbase, track = float(p['wheelbase']), float(p['track'])
    radius, wwidth = float(p['wheelRadius']), float(p['wheelWidth'])
    body, rig, col_col = collection('Body'), collection('Rig'), collection('Collision')
    paint = material('paint', hex_rgb(p.get('color', '#b91c1c')), metallic=0.6, roughness=0.35)
    glass = material('glass', (0.08, 0.12, 0.16), metallic=0.4, roughness=0.15)
    lamp = material('headlamp', (1, 0.95, 0.8), emission=(1, 0.95, 0.8))
    tail = material('taillamp', (0.6, 0.05, 0.05), emission=(0.8, 0.05, 0.05))
    box('body', (0, 0, height*0.36), (length, width, height*0.52), paint, body, 0.08)
    box('cabin', (-length*0.05, 0, height*0.72), (length*0.52, width*0.88, height*0.42), glass, body, 0.10)
    box('roof', (-length*0.05, 0, height - 0.03), (length*0.46, width*0.82, 0.06), paint, body, 0.03)
    for side in (1, -1):
        box('headlamp', (length/2 - 0.02, side*width*0.32, height*0.42), (0.06, width*0.24, 0.12), lamp, body, 0.02)
        box('taillamp', (-length/2 + 0.02, side*width*0.32, height*0.44), (0.06, width*0.24, 0.10), tail, body, 0.02)
    set_vehicle_dimensions(length, width, height)
    separate_wheels(wheelbase, track, radius, wwidth)
    set_wheelbase(wheelbase)
    set_track(track)
    add_collision('vehicle', p)

def build_traffic_light(p):
    pole_h, arm_len = float(p['poleHeight']), float(p['armLength'])
    heads = int(p.get('headCount', 1)); lamp_r = float(p.get('lampRadius', 0.14))
    body, rig, col_col = collection('Body'), collection('Rig'), collection('Collision')
    metal = material('pole_metal', (0.25, 0.28, 0.32), metallic=0.8, roughness=0.4)
    cyl('pole', (0, 0, pole_h/2), 0.09, pole_h, metal, body)
    if arm_len > 0.05:
        cyl('arm', (arm_len/2, 0, pole_h), 0.06, arm_len, metal, body, (0, math.pi/2, 0))
    separate_traffic_lights(pole_h, arm_len, heads, lamp_r)
    add_collision('traffic-light', p)

def build_building(p):
    length, width, height = float(p['length']), float(p['width']), float(p['height'])
    floors = int(p.get('floors', 4))
    body, rig, col_col = collection('Body'), collection('Rig'), collection('Collision')
    wall = material('wall', hex_rgb(p.get('color', '#8a8f98')), roughness=0.9)
    window = material('window', (0.35, 0.55, 0.75), metallic=0.3, roughness=0.2, emission=(0.15, 0.25, 0.4))
    box('building', (0, 0, height/2), (length, width, height), wall, body, 0.05)
    cols = max(2, int(length // 2.2))
    for floor in range(floors):
        z = height * (floor + 0.55) / floors
        for c in range(cols):
            x = -length/2 + length * (c + 0.5) / cols
            box('window', (x, width/2 + 0.02, z), (1.1, 0.05, height/floors*0.5), window, body)
            box('window', (x, -width/2 - 0.02, z), (1.1, 0.05, height/floors*0.5), window, body)
    add_collision('building', p)

def build_obstacle(p):
    length, width, height = float(p['length']), float(p['width']), float(p['height'])
    body, rig, col_col = collection('Body'), collection('Rig'), collection('Collision')
    base = material('barrier', hex_rgb(p.get('color', '#e5e7eb')), roughness=0.8)
    stripe = material('stripe', (0.85, 0.15, 0.10), roughness=0.7)
    box('barrier', (0, 0, height/2), (length, width, height), base, body, 0.03)
    n = max(2, int(length // 0.5))
    for i in range(n):
        x = -length/2 + length * (i + 0.5) / n
        box('stripe', (x, width/2 + 0.01, height/2), (length/n*0.45, 0.03, height*0.8), stripe, body)
    add_collision('obstacle', p)

BUILDERS = {'person': build_person, 'vehicle': build_vehicle, 'traffic-light': build_traffic_light,
            'building': build_building, 'obstacle': build_obstacle}

# ------------------------------------------------------------ AI plan execution
def _repair_args(op, kind, params):
    if op == 'set_vehicle_dimensions':
        return {'length': params['length'], 'width': params['width'], 'height': params['height']}
    if op == 'set_wheelbase':
        return {'wheelbase': params['wheelbase']}
    if op == 'set_track':
        return {'track': params['track']}
    if op == 'separate_wheels':
        return {'wheelbase': params['wheelbase'], 'track': params['track'],
                'radius': params['wheelRadius'], 'width': params['wheelWidth']}
    if op == 'create_pedestrian_skeleton':
        return {'height': params['height']}
    if op == 'add_animation':
        return {'name': params.get('animation', 'walk')}
    if op == 'separate_traffic_lights':
        return {'poleHeight': params['poleHeight'], 'armLength': params['armLength'],
                'headCount': params.get('headCount', 1), 'lampRadius': params.get('lampRadius', 0.14)}
    if op == 'set_person_height':
        return {'height': params['height']}
    if op == 'set_dimensions':
        return {'length': params['length'], 'width': params['width'], 'height': params['height']}
    return {}

def _dispatch(op, args, kind, params, data):
    args = args or {}
    if op == 'build_base':
        BUILDERS[kind](params)
        return {'parts': sorted(o.name for o in _model_meshes())}
    if op == 'import_external':
        return import_external_glb(data['externalGlbPath'], kind, params)
    if op == 'inspect_external':
        meshes = _model_meshes(include_collision=True)
        return {'meshCount': len(meshes), 'parts': sorted(o.name for o in meshes),
                'dimensions': _dims(meshes),
                'bones': [b.name for o in bpy.data.objects if o.type == 'ARMATURE'
                          for b in o.data.bones],
                'materials': sorted({m.name for o in meshes for m in o.data.materials if m})}
    if op == 'set_vehicle_dimensions':
        return set_vehicle_dimensions(args['length'], args['width'], args['height'])
    if op == 'set_wheelbase':
        return set_wheelbase(args['wheelbase'])
    if op == 'set_track':
        return set_track(args['track'])
    if op == 'separate_wheels':
        return separate_wheels(args['wheelbase'], args['track'], args['radius'], args['width'])
    if op == 'create_pedestrian_skeleton':
        result = create_pedestrian_skeleton(args['height'])
        if data.get('_external'):
            result['skinning'] = _skin_external_to_skeleton()
        return result
    if op == 'add_animation':
        return add_animation(args.get('name', 'walk'))
    if op == 'separate_traffic_lights':
        return separate_traffic_lights(args['poleHeight'], args['armLength'],
                                       args.get('headCount', 1), args.get('lampRadius', 0.14))
    if op == 'add_collision':
        return add_collision(kind, params)
    if op == 'set_person_height':
        return _set_person_height(args['height'])
    if op == 'set_dimensions':
        return _set_dimensions(args['length'], args['width'], args['height'])
    if op == 'ground_align':
        return _ground_align()
    if op == 'ensure_material':
        return _ensure_materials()
    if op == 'validate_model':
        return validate_model(kind, params)
    raise ValueError('未知语义操作 ' + str(op))

def _skin_external_to_skeleton():
    """Bind imported person meshes to the new skeleton (whole-mesh spine weight;
    recorded honestly, not automatic weight painting)."""
    arm = next((o for o in bpy.data.objects if o.type == 'ARMATURE'
                and not o.get('awhil_reference_guide')), None)
    if arm is None:
        return {'bound': [], 'detail': '无骨骼，未绑定'}
    bound = []
    for obj in _model_meshes():
        if any(m.type == 'ARMATURE' for m in obj.modifiers):
            continue
        skin(obj, arm, 'spine')
        bound.append(obj.name)
    return {'bound': bound, 'detail': '外部网格整体绑定 spine 骨（非自动权重）'}

def import_external_glb(path, kind, params):
    """Import a provider GLB and normalize it for engineering: drop cameras/lights,
    ensure materials/collections, ground+center it. Semantic repair runs after."""
    if not path or not os.path.isfile(path):
        raise ValueError('外部 GLB 文件不存在，无法工程化')
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    imported = [o for o in bpy.data.objects if o not in before]
    removed = []
    for obj in list(imported):
        if obj.type in ('CAMERA', 'LIGHT'):
            removed.append(obj.name)
            bpy.data.objects.remove(obj, do_unlink=True)
    _col('Body'); _col('Rig'); _col('Collision')
    material_fix = _ensure_materials()
    meshes = _model_meshes()
    if not meshes:
        raise ValueError('外部 GLB 导入后没有网格')
    ground = None
    mins, _maxs = _bounds(_model_meshes(include_collision=True))
    if abs(mins[2]) > 0.001:
        ground = _ground_align()
    bpy.context.view_layer.update()
    return {'importedObjects': sorted(o.name for o in imported if o.name in bpy.data.objects),
            'removedCamerasLights': removed, 'materialFix': material_fix,
            'groundAlign': ground, 'dimensionsAfterImport': _dims(_model_meshes())}

def execute_ai_plan(kind, params, plan, data):
    """Execute recorded plan steps through the semantic API; validate, auto-repair
    repairable failures (dimensions/wheel positions/lamp faces/collision/...),
    re-validate. Every step, repair and failure is recorded; never fakes success."""
    steps = []

    def record(op, args, status, detail, result=None, repair_for=None):
        step = {'index': len(steps) + 1, 'op': op, 'args': args or {}, 'status': status,
                'detail': detail}
        if result is not None:
            step['result'] = result
        if repair_for:
            step['repairFor'] = repair_for
        steps.append(step)
        return step

    validation = None
    for planned in plan or []:
        op = planned.get('op')
        args = planned.get('args') or {}
        try:
            result = _dispatch(op, args, kind, params, data)
        except Exception as exc:
            record(op, args, 'failed', f'{exc.__class__.__name__}: {exc}',
                   repair_for=planned.get('repairFor'))
            validation = validate_model(kind, params)
            record('validate_model', {}, 'failed' if not validation['passed'] else 'succeeded',
                   '计划步骤失败后回读校验：' + ('仍未通过' if not validation['passed'] else '已通过'),
                   result={'passed': validation['passed'],
                           'failedChecks': [c['name'] for c in validation['checks'] if not c['passed']]})
            return steps, validation
        if op == 'validate_model':
            validation = result
            record(op, args, 'succeeded' if validation['passed'] else 'failed',
                   '语义校验' + ('通过' if validation['passed'] else '未通过，进入自动修复'),
                   result={'passed': validation['passed'],
                           'failedChecks': [c['name'] for c in validation['checks'] if not c['passed']]})
        else:
            record(op, args, 'succeeded', planned.get('detail') or f'语义操作 {op} 已执行',
                   result=result)
    if validation is None:
        validation = validate_model(kind, params)
        record('validate_model', {}, 'succeeded' if validation['passed'] else 'failed',
               '计划未含校验步骤，补执行语义校验',
               result={'passed': validation['passed'],
                       'failedChecks': [c['name'] for c in validation['checks'] if not c['passed']]})
    for _round in range(3):
        if validation['passed']:
            break
        repairs = []
        for failed_check in validation['checks']:
            if not failed_check['passed'] and failed_check.get('repair'):
                if failed_check['repair'] not in [r[0] for r in repairs]:
                    repairs.append((failed_check['repair'], failed_check['name']))
        if not repairs:
            record('auto_repair', {}, 'failed',
                   '校验未通过且无可自动修复项：' +
                   ', '.join(c['name'] for c in validation['checks'] if not c['passed']))
            break
        for op, check_name in repairs:
            args = _repair_args(op, kind, params)
            try:
                result = _dispatch(op, args, kind, params, data)
                record(op, args, 'succeeded', f'自动修复「{check_name}」',
                       result=result, repair_for=check_name)
            except Exception as exc:
                record(op, args, 'failed', f'自动修复「{check_name}」失败：{exc}',
                       repair_for=check_name)
        validation = validate_model(kind, params)
        record('validate_model', {}, 'succeeded' if validation['passed'] else 'failed',
               '自动修复后复验' + ('通过' if validation['passed'] else '仍未通过'),
               result={'passed': validation['passed'],
                       'failedChecks': [c['name'] for c in validation['checks'] if not c['passed']]})
    return steps, validation

def semantic_readback(kind, mapping):
    """Verify explicit source mappings against geometry and skin weights.

    Names are declarations bound by the reviewed .blend digest; they are never
    inferred from a similar rig or substituted from a donor vehicle.
    """
    if mapping is None:
        return None
    checks, evidence = [], {}
    def check(name, passed, detail):
        checks.append({'name': name, 'passed': bool(passed), 'detail': detail})
    check('映射类型', isinstance(mapping, dict) and mapping.get('schemaVersion') == 'aw-hil.model-semantics/1'
          and mapping.get('type') == kind, str(kind))
    if not checks[-1]['passed']:
        return {'passed': False, 'checks': checks}
    if kind in ('vehicle', 'person'):
        arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
        check('单一原件骨架', len(arms) == 1, str([o.name for o in arms]))
        if len(arms) != 1:
            return {'passed': False, 'checks': checks}
        arm = arms[0]
        bones = {b.name for b in arm.data.bones}
        weighted, weights_by_mesh = set(), {}
        for obj in _model_meshes():
            if not any(m.type == 'ARMATURE' and m.object == arm for m in obj.modifiers):
                continue
            names = {g.index:g.name for g in obj.vertex_groups}
            assigned = {names[g.group] for v in obj.data.vertices for g in v.groups if g.weight > 0 and names[g.group] in bones}
            weighted.update(assigned)
            weights_by_mesh[obj.name] = assigned
        evidence['weightedBones'] = sorted(weighted)
        if kind == 'vehicle':
            wheels = mapping.get('wheels') or {}
            check('四轮语义映射', set(wheels) == {'FL','FR','RL','RR'} and all(
                type(w) is dict and w.get('bone') in weights_by_mesh.get(w.get('mesh'),set()) for w in wheels.values()), str(wheels))
            if checks[-1]['passed']:
                centers = {key:arm.matrix_world @ arm.data.bones[w['bone']].head_local for key,w in wheels.items()}
                check('四轮不重复', len({w['bone'] for w in wheels.values()}) == 4 and len({w['mesh'] for w in wheels.values()}) == 4, str(wheels))
                forward = (centers['FL']+centers['FR']-centers['RL']-centers['RR']).normalized()
                check('轮位证明正X前向', forward.dot(Vector((1,0,0))) > .98 and centers['FL'].y > centers['FR'].y
                      and centers['RL'].y > centers['RR'].y, str(list(forward)))
                evidence['wheelPositions'] = {key:[float(v) for v in center] for key,center in centers.items()}
                evidence['wheelDimensionsM'] = {key:_dims([_find(w['mesh'])]) for key,w in wheels.items()}
        else:
            roles = mapping.get('bones') or {}
            required = {'hips','spine','head','leftUpperArm','rightUpperArm','leftThigh','rightThigh','leftShin','rightShin'}
            check('行人语义骨骼与蒙皮', set(roles) >= required and set(roles.values()) <= bones
                  and all(roles.get(key) in weighted for key in ('hips','spine','leftThigh','rightThigh')), str(roles))
            animations = mapping.get('animations') or {}
            check('站走跑原件动画', set(animations) == {'stand','walk','run'} and
                  set(animations.values()) <= {a.name for a in bpy.data.actions}, str(animations))
            if checks[-1]['passed']:
                original_action, original_frame = arm.animation_data.action, bpy.context.scene.frame_current
                original_slot = arm.animation_data.action_slot
                original_nla = arm.animation_data.use_nla
                evidence['animationSamples'] = {}
                try:
                    arm.animation_data.use_nla = False
                    for role,name in animations.items():
                        action = bpy.data.actions[name]
                        bind_action(arm,action)
                        start,end = action.frame_range
                        samples=[]
                        for fraction in (0,.25,.5,.75,1):
                            frame = start+(end-start)*fraction
                            bpy.context.scene.frame_set(int(frame),subframe=frame-int(frame))
                            samples.append({key:list(arm.matrix_world@arm.pose.bones[roles[key]].head)
                                            for key in ('hips','leftShin','rightShin','head')})
                        evidence['animationSamples'][role] = {'durationS':(end-start)/bpy.context.scene.render.fps,
                            'samples':samples,'actualActionName':name}
                        movement=max((Vector(sample[key])-Vector(samples[0][key])).length
                            for sample in samples for key in ('hips','leftShin','rightShin'))
                        check('原件动画实际关节运动:'+role, movement > (.0001 if role=='stand' else .02), str(movement))
                finally:
                    arm.animation_data.action = original_action
                    if original_slot is not None: arm.animation_data.action_slot = original_slot
                    arm.animation_data.use_nla = original_nla
                    bpy.context.scene.frame_set(original_frame)
    elif kind == 'traffic-light':
        lamps = mapping.get('lamps') or {}
        check('独立三色灯面', set(lamps) == {'red','yellow','green'} and len(set(lamps.values())) == 3
              and all(_find(name) is not None and _find(name).type == 'MESH' for name in lamps.values()), str(lamps))
        if checks[-1]['passed']:
            evidence['lampMaterials'] = {key:[m.name for m in _find(name).data.materials if m] for key,name in lamps.items()}
            check('灯面独立材质', all(evidence['lampMaterials'].values()), str(evidence['lampMaterials']))
    return {'passed': all(c['passed'] for c in checks), 'checks': checks, **evidence}


def bind_action(arm, action):
    arm.animation_data_create()
    arm.animation_data.action = action
    if len(action.slots) > 1:
        raise ValueError('动画包含多个未明确映射的目标槽位：'+action.name)
    if action.slots:
        arm.animation_data.action_slot = action.slots[0]
    bpy.context.view_layer.update()


def texture_signatures(meshes):
    # Blender imports may duplicate the same image for color-space use. Prove
    # the pixels and resolution of each used source texture, rather than equate
    # mutable datablock names/counts with texture preservation.
    import numpy as np
    images = {node.image for obj in meshes for material in obj.data.materials if material and material.use_nodes
              for node in material.node_tree.nodes if node.type=='TEX_IMAGE' and node.image
              and any(output.is_linked for output in node.outputs)}
    result = set()
    for image in images:
        values = np.empty(len(image.pixels),dtype=np.float32)
        image.pixels.foreach_get(values)
        if not np.isfinite(values).all(): raise ValueError('贴图含非有限像素：'+image.name)
        result.add((int(image.size[0]),int(image.size[1]),hashlib.sha256(values.tobytes()).hexdigest()))
    return [list(row) for row in sorted(result)]


def report(kind, params=None, semantic_map=None):
    meshes, empties, arms = [], [], []
    reference_objects = sorted(obj.name for obj in bpy.data.objects
                               if obj.get('awhil_reference_guide'))
    mins, maxs = [1e9]*3, [-1e9]*3
    for obj in bpy.data.objects:
        if obj.get('awhil_reference_guide'):
            continue
        if obj.type == 'MESH':
            meshes.append(obj)
            for corner in obj.bound_box:
                world = obj.matrix_world @ Vector(corner)
                for i in range(3):
                    mins[i] = min(mins[i], world[i]); maxs[i] = max(maxs[i], world[i])
        elif obj.type == 'EMPTY':
            empties.append(obj.name)
        elif obj.type == 'ARMATURE':
            arms.append(obj)
    bones = [b.name for a in arms for b in a.data.bones]
    actions = [{'name': a.name, 'frameRange': list(a.frame_range)} for a in bpy.data.actions]
    materials = sorted({m.name for o in meshes for m in o.data.materials if m})
    collision = [o.name for o in bpy.data.objects
                 if o.name.startswith('collision') and not o.get('awhil_reference_guide')]
    collision_points = []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in meshes:
        if obj.name not in collision:
            continue
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            collision_points.extend(tuple(evaluated.matrix_world @ vertex.co) for vertex in mesh.vertices)
        finally:
            evaluated.to_mesh_clear()
    collision_bounds = ({'min': [min(p[i] for p in collision_points) for i in range(3)],
                         'max': [max(p[i] for p in collision_points) for i in range(3)]}
                        if collision_points else None)
    has_mesh = bool(meshes)
    if semantic_map is None and bpy.context.scene.get('awhil_semantic_map'):
        semantic_map = json.loads(bpy.context.scene['awhil_semantic_map'])
    semantic = semantic_readback(kind, semantic_map)
    measured_geometry = None
    if kind == 'vehicle':
        wheel_positions = (semantic or {}).get('wheelPositions') or _wheel_positions()
        wheel_dims = (semantic or {}).get('wheelDimensionsM') or {
            key:_dims([_find('wheel_'+key)]) for key,_,_ in WHEEL_LABELS if _find('wheel_'+key)}
        if set(wheel_positions) == set(wheel_dims) == {'FL','FR','RL','RR'}:
            measured_geometry = {
                'length':maxs[0]-mins[0], 'width':maxs[1]-mins[1], 'height':maxs[2]-mins[2],
                'wheelbase':sum(wheel_positions[k][0] for k in ('FL','FR'))/2-sum(wheel_positions[k][0] for k in ('RL','RR'))/2,
                'track':sum(wheel_positions[k][1] for k in ('FL','RL'))/2-sum(wheel_positions[k][1] for k in ('FR','RR'))/2,
                'wheelRadius':sum(max(d[0],d[2])/2 for d in wheel_dims.values())/4,
                'wheelWidth':sum(d[1] for d in wheel_dims.values())/4}
    return {
        'type': kind, 'blenderVersion': bpy.app.version_string,
        'startMode': bpy.context.scene.get('awhil_start_mode'),
        'objectCount': len(bpy.data.objects),
        'collectionNames': sorted(c.name for c in bpy.data.collections),
        'referenceGuidePresent': bool(reference_objects),
        'referenceObjects': reference_objects,
        'meshCount': len(meshes), 'parts': sorted(o.name for o in meshes),
        'empties': sorted(empties), 'bones': bones, 'animations': actions,
        'materials': materials, 'collision': collision,
        'collisionBounds': collision_bounds,
        'collisionGeometry': 'box-envelope of named collision meshes',
        'units': 'meter', 'sourceAxes': {'forward': '+X', 'up': '+Z'},
        'coordinateFrame': {'units': 'meter', 'forwardAxis': '+X', 'upAxis': '+Z', 'space': 'model-world'},
        'bounds': {'min': mins, 'max': maxs} if has_mesh else None,
        'dimensions': [maxs[i] - mins[i] for i in range(3)] if has_mesh else None,
        'vertexCount': sum(len(o.data.vertices) for o in meshes),
        'polygonCount': sum(len(o.data.polygons) for o in meshes),
        'wheelPositions': _wheel_positions(),
        'semanticMap': semantic_map, 'semanticReadback': semantic,
        'measuredGeometry': measured_geometry,
        'framesPerSecond': bpy.context.scene.render.fps,
        'imageDimensions': sorted([list(im.size) for im in bpy.data.images if im.source=='FILE']),
        'texturePixelSignatures': texture_signatures(meshes),
        'lampPositions': {o.name: [round(v, 4) for v in o.location]
                          for o in meshes if o.name.startswith('lamp_')},
        'semanticValidation': validate_model(kind, params) if has_mesh else None,
    }

def export_all(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    glb = os.path.join(out_dir, 'model.glb')
    fbx = os.path.join(out_dir, 'model.fbx')
    bpy.ops.object.select_all(action='DESELECT')
    exportable = [o for o in bpy.data.objects if not o.get('awhil_reference_guide')]
    for obj in exportable:
        obj.select_set(True)
    if exportable:
        bpy.context.view_layer.objects.active = exportable[0]
    bpy.ops.export_scene.gltf(filepath=glb, export_format='GLB', export_apply=True,
                              use_selection=True)
    bpy.ops.export_scene.fbx(filepath=fbx, use_selection=True, apply_unit_scale=True,
                              bake_anim=True, add_leaf_bones=False,
                              path_mode='COPY', embed_textures=True)
    return glb, fbx

def readback_export(path, format_name, kind, params, expected):
    """Reopen the delivered file in an empty Blender scene, never the source scene.

    This verifies serialization, not UE import or physical fidelity. Source .blend
    was saved before export and is never overwritten by these disposable scenes.
    """
    checks = []

    def check(name, passed, detail):
        checks.append({'name': name, 'passed': bool(passed), 'detail': detail})

    try:
        if not os.path.isfile(path) or os.path.getsize(path) < 20:
            raise ValueError('导出文件缺失或为空')
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.scene.render.fps = expected.get('framesPerSecond',24)
        if format_name == 'glb':
            imported = bpy.ops.import_scene.gltf(filepath=path)
            # Blender's glTF importer creates an Icosphere custom bone display
            # in glTF_not_exported. It is absent from the delivered GLB nodes.
            shapes = {bone.custom_shape for obj in bpy.data.objects if obj.type == 'ARMATURE'
                      for bone in obj.pose.bones if bone.custom_shape is not None}
            for shape in shapes:
                bpy.data.objects.remove(shape, do_unlink=True)
        elif format_name == 'fbx':
            imported = bpy.ops.import_scene.fbx(filepath=path)
        else:
            raise ValueError('不支持的复读格式')
        check('独立文件重新导入', imported == {'FINISHED'}, format_name)
        semantic_map = copy.deepcopy(expected.get('semanticMap'))
        if semantic_map and semantic_map.get('defaultAnimation'):
            semantic_map['animations'] = semantic_map.get('serializedAnimationNames',{}).get(format_name,semantic_map['animations'])
            wanted = semantic_map['animations'][semantic_map['defaultAnimation']]
            if wanted not in bpy.data.actions:
                raise ValueError('交付文件缺少明确绑定的默认动画：'+wanted)
            for arm in [o for o in bpy.data.objects if o.type=='ARMATURE']:
                bind_action(arm,bpy.data.actions[wanted])
                arm.animation_data.use_nla=False
        bpy.context.scene.frame_set(1)
        actual = report(kind, params, semantic_map)
        check('实际网格存在', actual['meshCount'] > 0, f"meshCount={actual['meshCount']}")
        dims, original = actual['dimensions'] or [], expected.get('dimensions') or []
        check('导出尺寸保持', len(dims) == len(original) == 3 and
              all(math.isfinite(a) and abs(a - b) <= max(0.02, abs(b) * 0.01)
                  for a, b in zip(dims, original)), f'expected={original} actual={dims}')
        check('导出材质保留', bool(actual['materials']), str(actual['materials']))
        check('导出碰撞部件保留', set(expected.get('collision') or []) <= set(actual['collision']),
              str(actual['collision']))
        if expected.get('semanticMap'):
            semantic = actual.get('semanticReadback') or {}
            check('导出语义映射与蒙皮', semantic.get('passed') is True, str(semantic.get('checks')))
            original = expected.get('semanticReadback') or {}
            if kind == 'vehicle':
                before, after = original.get('wheelPositions') or {}, semantic.get('wheelPositions') or {}
                check('映射轮心复读一致', set(before) == set(after) == {'FL','FR','RL','RR'} and
                      all(abs(a-b) < .02 for key in before for a,b in zip(before[key],after[key])), str(after))
            if kind == 'person':
                before, after = original.get('animationSamples') or {}, semantic.get('animationSamples') or {}
                check('站走跑时长与逐相位关节保持', set(before)==set(after)=={'stand','walk','run'} and all(
                    abs(before[key]['durationS']-after[key]['durationS'])<.002 and
                    all(abs(a-b)<.02 for sa,sb in zip(before[key]['samples'],after[key]['samples'])
                        for joint in sa for a,b in zip(sa[joint],sb[joint])) for key in before), str({k:v['durationS'] for k,v in after.items()}))
        elif kind == 'vehicle':
            wheels = {p for p in expected.get('parts', []) if p.startswith('wheel_')}
            check('导出四轮保留', len(wheels) >= 4 and wheels <= set(actual['parts']),
                  str(sorted(wheels & set(actual['parts']))))
            positions = actual['wheelPositions']
            before = expected.get('wheelPositions') or {}
            check('导出轮位保持', len(before) == 4 and before.keys() <= positions.keys() and
                  all(abs(a - b) <= 0.02 for key in before
                      for a, b in zip(positions.get(key, []), before[key])),
                  f'expected={before} actual={positions}')
        if kind == 'person':
            bones = set(expected.get('bones') or [])
            check('导出骨骼保留', bool(bones) and bones <= set(actual['bones']),
                  f"missing={sorted(bones - set(actual['bones']))}")
            check('导出动画保留', bool(actual['animations']) if expected.get('animations') else True,
                  str(actual['animations']))
            skinned = [o.name for o in bpy.data.objects if o.type == 'MESH'
                       and any(m.type == 'ARMATURE' and m.object for m in o.modifiers)]
            check('导出蒙皮存在', bool(skinned), str(skinned))
        if kind == 'traffic-light' and not expected.get('semanticMap'):
            lamps = {p for p in expected.get('parts', []) if p.startswith('lamp_')}
            check('导出灯面保留', len(lamps) >= 3 and lamps <= set(actual['parts']), str(sorted(lamps)))
        missing_images = [im.name for im in bpy.data.images if im.source == 'FILE'
                          and not im.packed_file and not os.path.isfile(bpy.path.abspath(im.filepath))]
        check('导出纹理可读', not missing_images, f'missing={missing_images}')
        if expected.get('texturePixelSignatures'):
            check('完整贴图像素与分辨率保持',
                  {tuple(row) for row in expected['texturePixelSignatures']} <= {tuple(row) for row in actual['texturePixelSignatures']},
                  f"expected={expected['texturePixelSignatures']} actual={actual['texturePixelSignatures']}")
        return {'passed': all(c['passed'] for c in checks), 'checks': checks,
                'bytes': os.path.getsize(path), 'report': actual}
    except Exception as exc:
        check('独立文件重新导入', False, f'{format_name}: {type(exc).__name__}')
        return {'passed': False, 'checks': checks}


def readback_exports(glb, fbx, kind, params, expected):
    formats = {name: readback_export(path, name, kind, params, expected)
               for name, path in (('glb', glb), ('fbx', fbx))}
    return {'passed': all(row['passed'] for row in formats.values()), 'formats': formats,
            'engineVerified': False, 'productionAccepted': False}

def main():
    mode, data = job()
    kind, params, name = data['type'], data.get('params') or {}, data.get('name') or kind
    out_dir = data['outDir']; os.makedirs(out_dir, exist_ok=True)
    ai_steps, ai_validation = None, None
    if mode == 'blank':
        blank(kind, name)
    elif mode == 'reference':
        reference(kind, name)
    elif mode == 'add-reference':
        bpy.ops.wm.open_mainfile(filepath=data['blendPath'])
        set_metadata(kind, name, bpy.context.scene.get('awhil_start_mode') or 'existing-source', True)
        add_reference_guide(kind)
    elif mode == 'parametric':
        clean()
        scene = bpy.context.scene
        scene['awhil_model_type'] = kind; scene['awhil_model_name'] = name
        scene['awhil_units'] = 'meter'; scene['awhil_forward_axis'] = '+X'; scene['awhil_up_axis'] = '+Z'
        scene['awhil_params'] = json.dumps(params, ensure_ascii=False)
        scene['awhil_start_mode'] = 'parametric'
        BUILDERS[kind](params)
    elif mode in ('ai', 'external'):
        clean()
        ai_spec = data.get('aiSpec') or {}
        provider = ai_spec.get('provider') or ('local-agent' if mode == 'ai' else 'external')
        set_metadata(kind, name, f'ai-{provider}', False)
        scene = bpy.context.scene
        scene['awhil_params'] = json.dumps(params, ensure_ascii=False)
        scene['awhil_ai_provider'] = provider
        scene['awhil_ai_prompt'] = str(ai_spec.get('prompt') or '')[:500]
        data['_external'] = mode == 'external'
        ai_steps, ai_validation = execute_ai_plan(kind, params, data.get('aiPlan') or [], data)
    elif mode == 'inspect':
        bpy.ops.wm.open_mainfile(filepath=data['blendPath'])
    else:
        raise ValueError('unknown mode ' + mode)
    blend_path = data.get('blendPath') or os.path.join(out_dir, 'source.blend')
    if mode != 'inspect':
        bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    result = report(kind, params)
    scene = bpy.context.scene
    result['sourceFrameDeclared'] = (scene.get('awhil_units') == 'meter' and
        scene.get('awhil_forward_axis') == '+X' and scene.get('awhil_up_axis') == '+Z' and
        abs(scene.unit_settings.scale_length - 1) < 1e-8)
    result['mode'] = mode
    if ai_steps is not None:
        result['aiPlan'] = ai_steps
        result['aiValidation'] = ai_validation
        result['aiSpec'] = data.get('aiSpec')
        result['sourceInfo'] = data.get('sourceInfo')
    if mode in ('parametric', 'ai', 'external', 'inspect') and result['meshCount']:
        glb, fbx = export_all(out_dir)
        result['exports'] = {'glb': os.path.basename(glb), 'fbx': os.path.basename(fbx)}
        result['exportReadback'] = readback_exports(glb, fbx, kind, params, result)
    with open(os.path.join(out_dir, 'report.json'), 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    if result.get('exportReadback', {}).get('passed') is False:
        raise RuntimeError('导出文件独立复读失败，未确认交付资产有效；见 report.json')
    print('AWHIL_MODELING_OK', json.dumps({'meshCount': result['meshCount'], 'dimensions': result['dimensions']}))

if __name__ == '__main__':
    main()
