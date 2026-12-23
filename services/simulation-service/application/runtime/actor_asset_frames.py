# Published aw-hil.scene-document/1 contract. DO NOT EDIT; use tools/publish-contract.py.
"""Versioned actor placement declarations; no rendering state or engine claims."""
from __future__ import annotations
from copy import deepcopy
import math
import re

SHA_RE=re.compile(r'^[0-9a-f]{64}$')
def require(condition,message):
    if not condition:raise ValueError(message)

FRAME_CONTRACT='aw-hil.actor-frame/1'

def basis(value):
    require(type(value) is dict and set(value)=={'forward','left','up','origin'},'坐标基字段不完整')
    result={}
    for key,vector in value.items():
        require(type(vector) is list and len(vector)==3 and all(type(n) in (int,float) and abs(n)<=1_000_000 and math.isfinite(n) for n in vector),
                '坐标须为有限的三元向量')
        result[key]=[float(n) for n in vector]
    front,left,up=(result[k] for k in ('forward','left','up'))
    dot=lambda a,b:sum(x*y for x,y in zip(a,b))
    cross=[up[1]*front[2]-up[2]*front[1],up[2]*front[0]-up[0]*front[2],up[0]*front[1]-up[1]*front[0]]
    require(all(abs(dot(v,v)-1)<=1e-6 for v in (front,left,up)) and abs(dot(front,up))<=1e-6
            and all(abs(a-b)<=1e-6 for a,b in zip(cross,left)), '坐标不是右手正交单位基')
    return result

def validate_frame(value, glb_sha, *, recorded=True):
    require(type(value) is dict,'缺少可复现的资产坐标声明')
    fields={'schemaVersion','glbSha256','unit','handedness','glb','collision','source','engineVerified'}
    require(not set(value)-fields-({'recordedBy','recordedAt'} if recorded else set()) and fields<=set(value),
            '坐标声明字段不完整或包含未知字段')
    require(value['schemaVersion']==FRAME_CONTRACT and type(glb_sha) is str and SHA_RE.fullmatch(glb_sha)
            and value['glbSha256']==glb_sha, '坐标声明版本或GLB摘要不符')
    require(value['unit']=='m' and value['handedness']=='right' and value['engineVerified'] is False,
            '坐标必须米制右手且未宣称引擎验证通过')
    source=value['source']
    require(type(source) is dict and {'method','reference'}<=set(source) and not set(source)-{'method','reference','evidenceSha256'}
            and source['method'] in ('blender-profile','manual-review'), '坐标审核来源无效')
    require(type(source['reference']) is str and source['reference'].strip() and len(source['reference'])<=4096,
            '坐标审核依据为空或过长')
    evidence=source.get('evidenceSha256')
    require(evidence is None or type(evidence) is str and SHA_RE.fullmatch(evidence),'坐标证据摘要无效')
    result={k:deepcopy(value[k]) for k in ('schemaVersion','glbSha256','unit','handedness','source','engineVerified')}
    result.update(glb=basis(value['glb']),collision=basis(value['collision']))
    for key in ('recordedBy','recordedAt'):
        if key in value:
            require(type(value[key]) is str and value[key].strip() and len(value[key])<=256,'坐标登记人或时刻无效')
            if key=='recordedAt':
                from datetime import datetime
                try: datetime.fromisoformat(value[key].replace('Z','+00:00'))
                except ValueError as exc: raise ValueError('坐标登记时刻无效') from exc
            result[key]=value[key]
    return result

def derive_frame(bundle_info, glb_sha):
    frame=bundle_info.get('coordinateFrame')
    if frame is None:return None
    require(type(frame) is dict and frame.get('schemaVersion')=='aw-hil.asset-frame/1'
            and frame.get('reviewedSourceSha256')==bundle_info['sourceSha256']
            and frame.get('unit')=='m' and frame.get('handedness')=='right'
            and frame.get('collisionSpace')=='blender' and frame.get('originPolicy')=='asset-origin'
            and type(frame.get('directionEvidenceSha256')) is str and SHA_RE.fullmatch(frame['directionEvidenceSha256']),
            '制作包缺少完整可信坐标与来源绑定')
    value={'schemaVersion':FRAME_CONTRACT,'glbSha256':glb_sha,'unit':'m','handedness':'right',
           'glb':frame.get('glb'),'collision':frame.get('blender'),
           'source':{'method':'blender-profile','reference':'sha256:'+bundle_info['sha256']+'#report.json',
                     'evidenceSha256':bundle_info['sha256']},'engineVerified':False}
    result=validate_frame(value,glb_sha)
    for key in ('forward','left','up','origin'):
        x,y,z=result['collision'][key]
        converted=[x,z,-y]
        require(all(abs(a-b)<=1e-6 for a,b in zip(converted,result['glb'][key])),
                '制作包GLB与Blender坐标变换不一致')
    require(all(n==0 for space in ('glb','collision') for n in result[space]['origin']),
            '制作包声明保持原点，不可偷偷居中')
    checks=bundle_info.get('frameChecks')
    require(type(checks)is dict and set(checks)=={'glb','fbx'},'制作包缺少GLB和FBX的独立坐标复读记录')
    for format_name,check in checks.items():
        require(type(check)is dict and check,'制作包坐标复读记录为空')
        measurements=check.get('lenses')
        if measurements is not None:
            require(type(measurements)is dict and len(measurements)==3,'交通灯坐标记录没有三组灯面测量')
            measurements=list(measurements.values())
        else:measurements=[check]
        for measured in measurements:
            require(type(measured)is dict,'坐标复读测量无效')
            vectors=[]
            for field in ('measuredBlender','measuredGLB'):
                vector=measured.get(field)
                require(type(vector)is list and len(vector)==3 and all(type(v)in(int,float) and abs(v)<=1 and math.isfinite(v) for v in vector),
                        '坐标复读缺少有限单位方向')
                require(abs(sum(v*v for v in vector)-1)<=1e-5,'坐标复读方向不是单位向量')
                vectors.append(vector)
            blender,glb=vectors
            require(sum(a*b for a,b in zip(blender,result['collision']['forward']))>=.999999
                    and sum(a*b for a,b in zip(glb,result['glb']['forward']))>=.999999
                    and all(abs(a-b)<=1e-6 for a,b in zip([blender[0],blender[2],-blender[1]],glb)),
                    '坐标复读方向与声明轴不一致')
        if format_name=='fbx':
            declared=(frame.get('fbxExport') or {}).get('globalSettings')
            require(type(declared)is dict and declared and check.get('globalSettings')==declared,
                    'FBX实际导出轴或单位未获复读确认')
    return result

def same_axes(first,second):
    return all(first.get(k)==second.get(k) for k in ('schemaVersion','glbSha256','unit','handedness','glb','collision','engineVerified'))
