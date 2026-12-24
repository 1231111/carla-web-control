"""UE 5.8 editor adapter. Paths/components come only from a reviewed frozen job.

Static props and shared-skeleton walkers reuse the shipped in-editor APIs. Vehicle
and traffic-light adapters duplicate an explicitly named donor in a new plugin,
replace only mapped components, and require saved-asset readback in a new process.
This file never connects to CARLA or writes base project registries/native code.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import runpy
import traceback

import unreal

JOB = Path(os.environ['AWHIL_CONTENT_JOB'])
job = json.loads(JOB.read_text(encoding='utf-8'))
profile = job['profile']
root = '/'+job['packName']
state = {'contract': 'aw-hil.content-build/1', 'action': job['action'],
         'kind': job['kind'], 'packageSha256': job['packageSha256'],
         'engineVersion': str(unreal.SystemLibrary.get_engine_version()),
         'steps': [], 'engineVerified': False, 'productionAccepted': False}


def require(value, message):
    if not value: raise RuntimeError(message)


def record(step, **values):
    state['steps'].append({'step': step, **values})
    Path(job['result']).write_text(json.dumps(state, indent=2), encoding='utf-8')


def prop(obj, name):
    # No fallback property guessing: the reviewed profile must name a property
    # actually available on this exact engine/donor class.
    return obj.get_editor_property(name)


def component(cdo, name):
    result = prop(cdo, name)
    require(result is not None, 'configured-native-component-is-missing:'+name)
    return result


def dimensions(asset):
    bounds = asset.get_bounds().box_extent
    return [float(bounds.x)*.02, float(bounds.y)*.02, float(bounds.z)*.02]


def load_assets(folder):
    return [(str(path), unreal.load_asset(path)) for path in
        unreal.EditorAssetLibrary.list_assets(folder, recursive=True, include_folder=False)]


def tool(name):
    row = job['tools'][name]
    path = Path(row['path'])
    require(hashlib.sha256(path.read_bytes()).hexdigest() == row['lockedSha256'], 'upstream-editor-script-changed')
    return path


def native_catalog(mesh_path=None, blueprint_class=None):
    value = copy.deepcopy(profile['catalog'])
    key = {'vehicle': 'Vehicles', 'person': 'Walkers', 'traffic-light': 'Blueprints',
           'obstacle': 'Props', 'building': 'Props'}[job['kind']]
    require(set(value) == {key} and isinstance(value[key], list) and len(value[key]) == 1,
            'exactly-one-reviewed-catalog-entry-required')
    entry = value[key][0]
    path_key = {'vehicle':'Class', 'person':'Class', 'traffic-light':'Path',
                'obstacle':'Mesh', 'building':'Mesh'}[job['kind']]
    require(path_key not in entry, 'catalog-native-asset-path-must-come-from-actual-UE-readback')
    entry[path_key] = mesh_path or blueprint_class
    if job['kind'] in ('obstacle', 'building'):
        actual_id = 'static.prop.'+entry['Name'].lower()
    elif job['kind'] == 'person':
        actual_id = 'walker.pedestrian.'+entry['Id']
    elif job['kind'] == 'vehicle':
        actual_id = 'vehicle.'+entry['Make'].lower()+'.'+entry['Model'].lower()
    else:
        actual_id = 'blueprint.'+entry['Name'].lower()
    require(actual_id == profile['blueprintId'], 'native-catalog-ID-does-not-match-reviewed-ID')
    return value


def imported_static():
    result_path = JOB.with_name('upstream-prop-result.json')
    upstream_job = JOB.with_name('upstream-prop-job.json')
    upstream_job.write_text(json.dumps({'result':str(result_path), 'scale':profile['importScale'],
        'combine':False, 'collision':True, 'props':[{'fbx':job['fbx'],
            'dest':root+'/Static/'+('TrafficLight' if job['kind']=='traffic-light' else 'Static')+'/'+job['packName'],
            'scale':profile['importScale']}]}), encoding='utf-8')
    os.environ['CARLA_PROP_JOB'] = str(upstream_job)
    runpy.run_path(str(tool('prop')), run_name='awhil_trusted_prop_editor')
    result = json.loads(result_path.read_text(encoding='utf-8'))
    require(not result.get('errors') and len(result.get('imported',[])) == 1, 'upstream-static-import-failed')
    dest = result['imported'][0]['dest']
    meshes = [(path,asset) for path,asset in load_assets(dest) if isinstance(asset,unreal.StaticMesh)]
    require(meshes, 'UE-produced-no-static-meshes')
    record('static_meshes_imported', meshes=[p for p,_ in meshes])
    return meshes


def skeletal_import():
    require(hashlib.sha256(Path(job['fbx']).read_bytes()).hexdigest() == job['fbxSha256'],
            'prepared-FBX-digest-mismatch')
    skeleton = unreal.load_asset(profile['skeleton']) if profile.get('skeleton') else None
    if job['kind'] == 'person': require(skeleton is not None, 'shared-walker-skeleton-missing')
    options = unreal.FbxImportUI()
    for key,value in {'import_mesh':True,'import_as_skeletal':True,'import_materials':True,'import_textures':True,
                      'import_animations':False,'mesh_type_to_import':unreal.FBXImportType.FBXIT_SKELETAL_MESH}.items():
        options.set_editor_property(key,value)
    if skeleton is not None: options.set_editor_property('skeleton',skeleton)
    options.skeletal_mesh_import_data.set_editor_property('import_uniform_scale',float(profile['importScale']))
    # The skeletal derivative contains the complete skinned visual assembly.
    # Source collision has its own pinned FBX; it must not become bodywork.
    options.skeletal_mesh_import_data.set_editor_property('import_meshes_in_bone_hierarchy', True)
    options.skeletal_mesh_import_data.set_editor_property('update_skeleton_reference_pose',False)
    task=unreal.AssetImportTask()
    dest=root+'/Static/'+('Pedestrian' if job['kind']=='person' else 'Car')+'/'+job['packName']
    for key,value in {'filename':job['fbx'],'destination_path':dest,'automated':True,'save':True,
                      'replace_existing':False,'options':options}.items(): task.set_editor_property(key,value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    meshes=[(path,asset) for path,asset in load_assets(dest) if isinstance(asset,unreal.SkeletalMesh)]
    require(len(meshes)==1,'exactly-one-imported-skeletal-mesh-required')
    path,mesh=meshes[0]
    if skeleton is not None:
        require(str(prop(mesh,'skeleton').get_path_name())==profile['skeleton'],'mesh-did-not-bind-reviewed-skeleton')
    record('skeletal_mesh_imported',path=path)
    return path,mesh


def duplicate_donor():
    new_bp=root+'/Blueprints/BP_'+job['packName']
    require(not unreal.EditorAssetLibrary.does_asset_exist(new_bp),'destination-blueprint-already-exists')
    require(unreal.EditorAssetLibrary.duplicate_asset(profile['donorBlueprint'],new_bp),'donor-blueprint-duplication-failed')
    blueprint=unreal.load_asset(new_bp)
    cdo=unreal.get_default_object(blueprint.generated_class())
    require(type(cdo).__name__==profile['expectedCdoClass'],'donor-CDO-class-mismatch')
    return new_bp,blueprint,cdo


def inspect_saved(blueprint_path=None,mesh_path=None):
    result={'meshPath':mesh_path,'blueprintPath':blueprint_path}
    if mesh_path:
        mesh=unreal.load_asset(mesh_path)
        require(mesh is not None,'saved-mesh-missing')
        result['meshClass']=type(mesh).__name__
        result['dimensionsM']=dimensions(mesh)
        expected=job['expectedDimensionsM']
        require(all(abs(a-b)<=max(.05,abs(b)*.03) for a,b in zip(result['dimensionsM'],expected)),
                'UE-mesh-units-or-axes-bounds-do-not-match-source')
        require((len(mesh.static_materials) if isinstance(mesh,unreal.StaticMesh) else len(mesh.materials))>0,
                'saved-mesh-has-no-materials')
    if blueprint_path:
        blueprint=unreal.load_asset(blueprint_path)
        require(blueprint is not None,'saved-blueprint-missing')
        cdo=unreal.get_default_object(blueprint.generated_class())
        require(type(cdo).__name__==profile['expectedCdoClass'],'saved-blueprint-CDO-class-changed')
        result['cdoClass']=type(cdo).__name__
        result['blueprintClass']=str(blueprint.generated_class().get_path_name())
        if job['kind'] in ('vehicle','person'):
            comp=component(cdo,profile['meshComponent'])
            assigned=prop(comp,'skeletal_mesh')
            require(assigned is not None and str(assigned.get_path_name())==mesh_path,'saved-CDO-mesh-binding-mismatch')
            result['skeletonPath']=str(prop(assigned,'skeleton').get_path_name())
            if job['kind']=='person':require(result['skeletonPath']==profile['skeleton'],'saved-shared-skeleton-mismatch')
            if job['kind']=='vehicle':
                physics=prop(assigned,'physics_asset')
                require(physics is not None,'vehicle-has-no-generated-PhysicsAsset')
                result['physicsAsset']=str(physics.get_path_name())
                require(result['physicsAsset'].startswith(root+'/'),'inherited-donor-PhysicsAsset-is-forbidden')
                movement=component(cdo,profile['vehicleMovementComponent'])
                wheels=prop(movement,'wheel_setups')
                actual={str(prop(wheel,'bone_name')) for wheel in wheels}
                require(actual==set(profile['wheelBones'].values()),'vehicle-wheel-bindings-do-not-match-source')
                result['wheelBones']=sorted(actual)
                # Presence and identity are verified. Runtime Chaos behaviour and
                # dynamics write/readback remain the runtime-owned gate.
        if job['kind']=='traffic-light':
            result['meshBindings']={}
            for name,path in job.get('resolvedBindings',{}).items():
                assigned=prop(component(cdo,name),'static_mesh')
                require(assigned is not None and str(assigned.get_path_name())==path,'saved-lamp-mesh-binding-mismatch')
                result['meshBindings'][name]=path
            for name in profile['lampContract']['components'].values(): component(cdo,name)
            for method in profile['lampContract']['stateMethods']:
                require(callable(getattr(cdo,method,None)),'native-lamp-state-method-missing:'+method)
            result['lampContract']=profile['lampContract']
    return result


def do_import():
    if job['kind'] in ('obstacle','building'):
        meshes=imported_static()
        require(len(meshes)==1,'static-prop-visual-must-be-one-prepared-mesh')
        path,mesh=meshes[0]
        body=prop(mesh,'body_setup')
        require(body is not None,'static-mesh-body-setup-missing')
        geometry=prop(body,'agg_geom')
        shapes=sum(len(prop(geometry,key)) for key in ('box_elems','sphere_elems','sphyl_elems','convex_elems'))
        require(shapes>0,'authored-UCX-collision-did-not-import')
        state.update(inspect_saved(mesh_path=path),catalog=native_catalog(mesh_path=path))
    elif job['kind']=='person':
        # Use upstream shared-skeleton donor duplication with plugin namespace.
        result_path=JOB.with_name('upstream-walker-result.json')
        upstream_job=JOB.with_name('upstream-walker-job.json')
        blueprint=root+'/Blueprints/BP_'+job['packName']
        upstream_job.write_text(json.dumps({'action':'import','name':job['packName'], 'fbx':job['fbx'],
            'dest':root+'/Static/Pedestrian/'+job['packName'],'skeleton':profile['skeleton'],
            'donor_blueprint':profile['donorBlueprint'],'blueprint':blueprint,'scale':profile['importScale'],
            'materials':True,'quit':False,'result':str(result_path)}),encoding='utf-8')
        os.environ['CARLA_WALKER_JOB']=str(upstream_job)
        runpy.run_path(str(tool('walker')),run_name='awhil_trusted_walker_editor')
        result=json.loads(result_path.read_text(encoding='utf-8'))
        require(not result.get('error') and result.get('skeleton_shared') is True,'shared-skeleton-import-failed')
        state.update(inspect_saved(blueprint,result['mesh_path']),catalog=native_catalog(blueprint_class=result['blueprint_class']))
    else:
        blueprint_path,blueprint,cdo=duplicate_donor()
        if job['kind']=='vehicle':
            mesh_path,mesh=skeletal_import()
            component(cdo,profile['meshComponent']).set_editor_property('skeletal_mesh',mesh)
            movement=component(cdo,profile['vehicleMovementComponent'])
            wheels=prop(movement,'wheel_setups')
            require(len(wheels)==4,'four-native-wheel-setups-required')
            for wheel,label in zip(wheels,('FL','FR','RL','RR')):
                wheel.set_editor_property('bone_name',unreal.Name(profile['wheelBones'][label]))
            movement.set_editor_property('wheel_setups',wheels)
        else:
            meshes=imported_static()
            by_name={Path(path.split('.')[0]).name:path for path,_ in meshes}
            resolved={}
            for component_name,source_part in profile['meshBindings'].items():
                require(source_part in by_name,'expected-lamp-source-mesh-not-produced:'+source_part)
                path=by_name[source_part]
                component(cdo,component_name).set_editor_property('static_mesh',unreal.load_asset(path))
                resolved[component_name]=path
            job['resolvedBindings']=resolved
            state['resolvedBindings']=resolved
            mesh_path=None
        require(unreal.EditorAssetLibrary.save_asset(blueprint_path,only_if_is_dirty=False),'blueprint-save-failed')
        measured=inspect_saved(blueprint_path,mesh_path)
        state.update(measured,catalog=native_catalog(blueprint_class=measured['blueprintClass']))
    state['status']='IMPORTED'
    record('imported_saved_assets',status=state['status'])


def geometry_facts(path):
    mesh = unreal.load_asset(path)
    require(isinstance(mesh, unreal.SkeletalMesh), 'saved-skeletal-mesh-missing')
    facts = inspect_saved(mesh_path=path)
    facts['skeletonPath'] = str(prop(mesh, 'skeleton').get_path_name())
    facts['materialSlots'] = [str(slot.material_slot_name) for slot in mesh.materials]
    facts['physicsAsset'] = reference_path(prop(mesh, 'physics_asset'))
    return facts


def do_import_geometry():
    """Persist and measure source geometry before attempting native Actor binding.

    This is an intermediate build result: it carries no blueprint/catalog and
    cannot qualify an asset or satisfy the executor's final IMPORTED gate.
    """
    require(job['kind'] in ('vehicle', 'person'), 'skeletal-geometry-kind-required')
    path, _ = skeletal_import()
    state.update(geometry_facts(path), status='GEOMETRY_IMPORTED')
    record('source_geometry_saved', blueprintBound=False)


def do_verify_geometry():
    expected = job['expected']
    actual = geometry_facts(expected['meshPath'])
    for key, value in actual.items():
        require(value == expected.get(key), 'fresh-geometry-readback-difference:' + key)
    state.update(actual, status='GEOMETRY_VERIFIED')
    record('fresh_process_geometry_readback', blueprintBound=False)


def reference_path(value):
    return None if value is None else str(value.get_path_name())


def do_verify():
    expected=job['expected']
    job['resolvedBindings']=expected.get('resolvedBindings',{})
    actual=inspect_saved(expected.get('blueprintPath'),expected.get('meshPath'))
    for key,value in actual.items():
        require(value==expected.get(key),'fresh-process-readback-difference:'+key)
    state.update(actual,status='VERIFIED',catalog=expected['catalog'])
    record('fresh_process_readback_verified')


try:
    require(str(unreal.SystemLibrary.get_engine_version()).startswith('5.8.'),'target-UE-version-not-5.8')
    unreal.AssetRegistryHelpers.get_asset_registry().scan_paths_synchronous([root],force_rescan=True)
    record('started')
    {'import':do_import,'verify':do_verify,'import-geometry':do_import_geometry,
        'verify-geometry':do_verify_geometry}[job['action']]()
except Exception:
    state.update(status='FAILED',error=traceback.format_exc())
    record('failed')
    raise
finally:
    if job.get('editorMode')=='full-editor': unreal.SystemLibrary.quit_editor()
