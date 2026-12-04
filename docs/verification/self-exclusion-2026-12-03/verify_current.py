"""One read-only existing-camera/geometry check. Never imports bootstrap."""
from __future__ import annotations

import base64
from datetime import datetime,timezone
import glob
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.parse
import urllib.request

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from backend.infrastructure.carla.camera_geometry import relative_camera_mount
from backend.infrastructure.perception.ego_exclusion import project_ego,exclude_ego,pose_dict,_clip,_area

OUT=Path(__file__).resolve().parent
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def request(path):
    with opener.open('http://127.0.0.1:8001'+path,timeout=8) as response:
        return response.read(),dict(response.headers)


def main():
    report={'recorded_at':datetime.now(timezone.utc).isoformat(),'verified':False,
            'scope':'Existing GET + CARLA read-only geometry getters; offline new filter only; does not prove API8001 has loaded this code',
            'actions':['GET detection','GET exact paired JPEG/latest metadata','get_world/get_actor/get_snapshot/get_transform/bounding_box/attributes'],
            'source_pixels_modified':False}
    started=time.perf_counter()
    try:
        raw,_=request('/api/camera/detection'); initial=json.loads(raw)
        ids={k:initial.get(k) for k in ('camera_id','parent_id','generation')}
        if any(type(v) is not int for v in ids.values()) or type(initial.get('image_frame')) is not int:
            raise RuntimeError('No source-bound current model image available')
        query=urllib.parse.urlencode({'frame':initial['image_frame'],'latest':1,**ids})
        jpeg,headers=request('/api/camera/detection/frame.jpg?'+query)
        encoded=next((v for k,v in headers.items() if k.lower()=='x-aistar-detection'),None)
        if not encoded: raise RuntimeError('Response has no atomically paired detection metadata')
        metadata=json.loads(base64.b64decode(encoded).decode('utf-8'))
        if any(metadata.get(k)!=v for k,v in ids.items()): raise RuntimeError('Paired response source changed')
        source=(ids['camera_id'],ids['parent_id'],ids['generation'],True)
        try:
            import carla
        except ImportError:
            sys.path.extend(glob.glob(r'D:\CARLA\CARLA_0.9.16\PythonAPI\carla\dist\carla-*.whl'))
            import carla
        client=carla.Client('127.0.0.1',2000); client.set_timeout(3.)
        world=client.get_world()
        if str(world.id)!='13359419336507122940': raise RuntimeError('World differs from authorized existing session')
        ego,camera=world.get_actor(ids['parent_id']),world.get_actor(ids['camera_id'])
        if ego is None or camera is None or camera.parent is None or camera.parent.id!=ego.id:
            raise RuntimeError('Current camera is not attached to the stated ego')
        if not ego.type_id.startswith('vehicle.') or camera.type_id!='sensor.camera.rgb':
            raise RuntimeError('Current source Actor types do not match')
        mount=None; attempts=[]
        for _ in range(4):
            before=world.get_snapshot().frame
            camera_transform,ego_transform=camera.get_transform(),ego.get_transform()
            after=world.get_snapshot().frame
            attempts.append([before,after])
            if before==after:
                mount=relative_camera_mount(camera_transform,ego_transform)
                break
        if mount is None: raise RuntimeError('No stable client episode for measured rigid mount')
        bbox_obj=ego.bounding_box
        bbox={**pose_dict(bbox_obj),'extent':{k:float(getattr(bbox_obj.extent,k)) for k in ('x','y','z')}}
        attributes=dict(camera.attributes)
        width,height=int(attributes['image_size_x']),int(attributes['image_size_y'])
        if width!=metadata.get('image_width') or height!=metadata.get('image_height'):
            raise RuntimeError('Current native source size differs from paired image')
        geometry=project_ego(source,bbox,mount,width,height,float(attributes['fov']))
        current=json.loads(request('/api/camera/detection')[0])
        if any(current.get(k)!=v for k,v in ids.items()) or client.get_world().id!=world.id:
            raise RuntimeError('Source/world changed during read-only verification')
        before_values=metadata.get('detections')
        if not isinstance(before_values,list): raise RuntimeError('No model detections field')
        after_values,filter_report=exclude_ego(before_values,geometry,source,width,height)
        matches=[]
        for item in before_values:
            box=item.get('bbox') or []
            if len(box)!=4 or geometry.get('status')!='ready': continue
            expected=geometry['bbox']; area=(box[2]-box[0])*(box[3]-box[1])
            ego_area=(expected[2]-expected[0])*(expected[3]-expected[1])
            intersection=max(0,min(box[2],expected[2])-max(box[0],expected[0]))*max(0,min(box[3],expected[3])-max(box[1],expected[1]))
            matches.append({'label':item.get('label'),'bbox':box,'confidence':item.get('confidence'),
                            'projection_bbox_iou':intersection/(area+ego_area-intersection),
                            'projection_silhouette_coverage':_area(_clip(geometry['polygon'],box))/area,
                            'detection_to_projection_area':area/ego_area,'removed':item not in after_values})
        OUT.mkdir(parents=True,exist_ok=True)
        (OUT/'paired-original.jpg').write_bytes(jpeg)
        (OUT/'paired-detection.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        report.update(verified=geometry['status']=='ready',world_id=str(world.id),**ids,
                      image_frame=metadata['image_frame'],image_dimensions=[width,height],
                      jpeg_sha256=hashlib.sha256(jpeg).hexdigest(),jpeg_bytes=len(jpeg),
                      model_status=metadata.get('status'),model_age_ms=metadata.get('age_ms'),
                      geometry_read_frame_attempts=attempts,actual_bbox=bbox,actual_mount=mount,
                      projection=geometry,filter_report=filter_report,before_count=len(before_values),
                      after_count=len(after_values),before=before_values,after=after_values,matches=matches,
                      limits=['Geometry is only a rejection mask, never a new detected Actor',
                              'Rigid mount enables projection without mixing asynchronous world poses with this image',
                              'No guaranteed resolution of fully overlapping/ambiguous vehicle instances',
                              'The running backend was neither reloaded nor changed by this script'])
    except Exception as exc:
        report['error']=str(exc)
    report['elapsed_ms']=round((time.perf_counter()-started)*1000,2)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'readonly-result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__': main()
