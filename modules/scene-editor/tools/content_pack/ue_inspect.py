"""Read actual UE donor classes/components in an isolated CARLA project.

No asset saves, world spawns, CARLA RPCs or registry edits. The report is
diagnostic input for an exact import profile, never an engine qualification.
"""
import json
import os
from pathlib import Path
import traceback

import unreal

job = json.loads(Path(os.environ['AWHIL_CONTENT_INSPECTION']).read_text(encoding='utf-8'))
result = {'schemaVersion':'aw-hil.ue-donor-inspection/1','status':'RUNNING',
    'engineVersion':str(unreal.SystemLibrary.get_engine_version()),'assets':[],
    'engineVerified':False,'productionAccepted':False}


def save():
    Path(job['result']).write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')


def reference(value):
    if value is None or type(value) in (str,int,float,bool): return value
    if callable(getattr(value,'get_path_name',None)):
        return {'class':type(value).__name__,'path':str(value.get_path_name())}
    return str(value)


def component_facts(component):
    row = {'name':component.get_name(),'class':type(component).__name__,
        'path':str(component.get_path_name()),'properties':{}}
    for name in ('skeletal_mesh','static_mesh','anim_class','wheel_setups','physics_asset',
            'relative_location','relative_rotation','collision_profile_name'):
        try:
            value=component.get_editor_property(name)
            if name=='wheel_setups':
                value=[{key:reference(wheel.get_editor_property(key))
                    for key in ('bone_name','wheel_class','additional_offset')} for wheel in value]
            else:value=reference(value)
            row['properties'][name]=value
        except Exception:
            pass  # Different component classes expose different UE properties.
    return row


try:
    save()
    registry=unreal.AssetRegistryHelpers.get_asset_registry()
    for folder in job['folders']:
        registry.scan_paths_synchronous([folder],force_rescan=True)
        assets=registry.get_assets_by_path(folder,recursive=True)
        result.setdefault('catalog',[]).append({'folder':folder,'assetCount':len(assets),
            'assets':[{'package':str(a.package_name),'name':str(a.asset_name),
                'class':str(a.asset_class_path)} for a in assets]})
        save()
    subsystem=unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
    library=unreal.SubobjectDataBlueprintFunctionLibrary
    for path in job['assets']:
        asset=unreal.load_asset(path)
        row={'path':path,'loaded':asset is not None}
        result['assets'].append(row)
        save()
        if asset is None:continue
        row['class']=type(asset).__name__
        if isinstance(asset,unreal.Blueprint):
            cls=asset.generated_class();cdo=unreal.get_default_object(cls)
            row.update(generatedClass=str(cls.get_path_name()),cdoClass=type(cdo).__name__,
                cdoMethods=[name for name in dir(cdo) if any(key in name for key in ('traffic','state','vehicle','mesh'))],
                components=[])
            for handle in subsystem.k2_gather_subobject_data_for_blueprint(asset):
                data=library.get_data(handle)
                component=library.get_object_for_blueprint(data,asset)
                if component is not None:row['components'].append(component_facts(component))
        elif isinstance(asset,unreal.Skeleton):
            row['skeletonMethods']=[name for name in dir(asset) if any(k in name for k in ('bone','reference','pose','preview'))]
        save()
    result['status']='INSPECTED'
    save()
except Exception:
    result.update(status='FAILED',error=traceback.format_exc());save();raise
