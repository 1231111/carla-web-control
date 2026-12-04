"""Rigid self-vehicle projection used only to reject image-model candidates.

No Actor detections are generated. All inputs are explicit source-bound local
geometry; missing/ambiguous geometry leaves model predictions untouched.
"""
from __future__ import annotations

import math

VEHICLE_LABELS = frozenset(('bicycle','car','motorcycle','bus','truck'))


def pose_dict(transform):
    return {group:{key:float(getattr(getattr(transform,group),key)) for key in keys}
            for group,keys in (('location',('x','y','z')),('rotation',('pitch','yaw','roll')))}


def _rotation(rotation):
    pitch,yaw,roll=(math.radians(float(rotation.get(k,0))) for k in ('pitch','yaw','roll'))
    cp,sp,cy,sy,cr,sr=math.cos(pitch),math.sin(pitch),math.cos(yaw),math.sin(yaw),math.cos(roll),math.sin(roll)
    return ((cp*cy,cy*sp*sr-sy*cr,-cy*sp*cr-sy*sr),
            (cp*sy,sy*sp*sr+cy*cr,-sy*sp*cr+cy*sr),(sp,-cp*sr,cp*cr))


def _area(polygon):
    return abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(polygon,polygon[1:]+polygon[:1])))/2 if len(polygon)>2 else 0.


def _hull(points):
    points=sorted(set(points))
    def cross(o,a,b): return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
    halves=[]
    for ordered in (points,points[::-1]):
        half=[]
        for point in ordered:
            while len(half)>=2 and cross(half[-2],half[-1],point)<=0: half.pop()
            half.append(point)
        halves.append(half[:-1])
    return halves[0]+halves[1]


def _clip(polygon,rectangle):
    result=list(polygon)
    for axis,bound,lower in ((0,rectangle[0],True),(0,rectangle[2],False),
                             (1,rectangle[1],True),(1,rectangle[3],False)):
        incoming,result=result,[]
        if not incoming: break
        previous=incoming[-1]
        previous_inside=previous[axis]>=bound if lower else previous[axis]<=bound
        for point in incoming:
            inside=point[axis]>=bound if lower else point[axis]<=bound
            if inside != previous_inside:
                t=(bound-previous[axis])/(point[axis]-previous[axis])
                result.append(tuple(previous[i]+t*(point[i]-previous[i]) for i in (0,1)))
            if inside: result.append(point)
            previous,previous_inside=point,inside
    return result


def project_ego(source, bbox, mount, width, height, horizontal_fov):
    base={'status':'unavailable','source':list(source),'method':'rigid_mount_bbox_projection',
          'image_width':width,'image_height':height}
    try:
        width,height=int(width),int(height)
        fov=float(horizontal_fov)
        if width<=0 or height<=0 or not math.isfinite(fov) or not 0<fov<180:
            raise ValueError('invalid camera intrinsics')
        center=[float(bbox['location'][k]) for k in ('x','y','z')]
        extent=[float(bbox['extent'][k]) for k in ('x','y','z')]
        origin=[float(mount['location'][k]) for k in ('x','y','z')]
        body_r,camera_r=_rotation(bbox['rotation']),_rotation(mount['rotation'])
        if not all(math.isfinite(v) for v in (*center,*extent,*origin,*sum(body_r,()),*sum(camera_r,()))) or not all(0<v<100 for v in extent):
            raise ValueError('invalid measured bbox or mount')
        camera_points=[]
        for x in (-extent[0],extent[0]):
            for y in (-extent[1],extent[1]):
                for z in (-extent[2],extent[2]):
                    local=(x,y,z)
                    delta=[center[i]+sum(body_r[i][j]*local[j] for j in range(3))-origin[i] for i in range(3)]
                    camera_points.append([sum(camera_r[j][i]*delta[j] for j in range(3)) for i in range(3)])
        if all(p[0]<=.05 for p in camera_points):
            return {**base,'status':'not_visible','reason':'ego bbox is behind the camera'}
        if any(p[0]<=.05 for p in camera_points):
            return {**base,'reason':'ego bbox intersects camera near plane; exclusion is ambiguous'}
        focal=width/(2*math.tan(math.radians(fov)/2))
        polygon=_clip(_hull([(width/2+focal*p[1]/p[0],height/2-focal*p[2]/p[0]) for p in camera_points]),(0,0,width,height))
        if _area(polygon)<=1:
            return {**base,'status':'not_visible','reason':'ego bbox is outside the image'}
        bounds=[min(p[0] for p in polygon),min(p[1] for p in polygon),
                max(p[0] for p in polygon),max(p[1] for p in polygon)]
        return {**base,'status':'ready','polygon':[list(p) for p in polygon],'bbox':bounds,
                'reason':None,'mount_source':'measured_rigid_attachment'}
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        return {**base,'reason':str(exc)}


def exclude_ego(detections, geometry, source, width, height):
    report={'status':'unavailable','method':'rigid_mount_bbox_projection','excluded_count':0,
            'reason':'source-bound rigid ego geometry is unavailable'}
    if not isinstance(geometry,dict): return detections,report
    report.update(status=geometry.get('status','unavailable'),reason=geometry.get('reason'))
    if (tuple(geometry.get('source') or ())!=tuple(source) or geometry.get('image_width')!=width or
            geometry.get('image_height')!=height):
        return detections,{**report,'status':'unavailable','reason':'ego geometry source or image dimensions do not match'}
    if geometry.get('status')!='ready': return detections,report
    try:
        polygon=[tuple(map(float,p)) for p in geometry['polygon']]
        ego_box=list(map(float,geometry['bbox']))
        if not all(math.isfinite(v) for p in polygon for v in p) or not all(math.isfinite(v) for v in ego_box):
            raise ValueError('nonfinite ego projection')
        ego_area=(ego_box[2]-ego_box[0])*(ego_box[3]-ego_box[1])
        if ego_area<=0 or _area(polygon)<=0: raise ValueError('empty ego projection')
        candidates=[]
        for index,item in enumerate(detections):
            if item.get('label') not in VEHICLE_LABELS: continue
            box=item.get('bbox') or []
            if len(box)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in box): continue
            area=max(0,box[2]-box[0])*max(0,box[3]-box[1])
            if area<=0: continue
            intersection=max(0,min(box[2],ego_box[2])-max(box[0],ego_box[0]))*max(0,min(box[3],ego_box[3])-max(box[1],ego_box[1]))
            iou=intersection/(area+ego_area-intersection)
            coverage=_area(_clip(polygon,box))/area
            # Both silhouette coverage and full geometric extent must agree.
            # A smaller/partially overlapping leading car is not an ego match.
            if iou>=.5 and coverage>=.85 and .45<=area/ego_area<=1.45:
                candidates.append((iou*coverage,index))
        if not candidates: return detections,{**report,'status':'ready'}
        candidates.sort(reverse=True)
        if len(candidates)>1 and candidates[0][0]-candidates[1][0]<.1:
            return detections,{**report,'status':'ambiguous','reason':'multiple vehicle candidates match ego projection; no prediction removed'}
        excluded=candidates[0][1]
        return [item for i,item in enumerate(detections) if i!=excluded],{**report,'status':'ready','excluded_count':1}
    except (ValueError,KeyError,TypeError,ZeroDivisionError):
        return detections,{**report,'status':'unavailable','reason':'invalid projected ego geometry'}
