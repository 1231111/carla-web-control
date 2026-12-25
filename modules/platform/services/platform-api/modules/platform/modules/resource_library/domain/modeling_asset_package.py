"""Independent validation of immutable modeling deliveries in the sole bundle store."""
from __future__ import annotations

import hashlib
import io
import math
import stat
import struct
import zipfile

from modules.platform.modules.resource_library.infrastructure.actor_asset_files import require, validate_glb
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import Dimensions, Collision

CONTRACT = "aw-hil.modeling/1"
MAX_BYTES = 256 * 1024 * 1024
BASE_MEMBERS = {"manifest.json", "source.blend", "model.glb", "model.fbx", "report.json", "parametric.json", "validation.json"}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def geometry(manifest, report):
    require(manifest.get('units') == 'meter' and manifest.get('forwardAxis') == '+X'
            and manifest.get('upAxis') == '+Z', '建模包缺少明确米制与坐标声明')
    values = report.get('dimensions')
    require(type(values) is list and len(values) == 3 and all(type(v) in (int,float)
            and math.isfinite(v) and 0<v<=1000 for v in values), '建模包缺少真实有限外观尺寸')
    dimensions = Dimensions(lengthM=values[0], widthM=values[1], heightM=values[2]).model_dump(mode='json')
    bounds = report.get('collisionBounds')
    require(type(bounds) is dict and set(bounds)=={'min','max'}, '建模包缺少实际碰撞几何包络')
    low, high = bounds['min'], bounds['max']
    require(type(low) is list and type(high) is list and len(low)==len(high)==3
            and all(type(v) in (int,float) and math.isfinite(v) and abs(v)<=1000000 for v in low+high)
            and all(b>a for a,b in zip(low,high)), '建模碰撞几何包络无效')
    collision = Collision.model_validate({'shape':'box', 'dimensions':{
        'lengthM':high[0]-low[0], 'widthM':high[1]-low[1], 'heightM':high[2]-low[2]},
        'center':dict(zip(('x','y','z'),[(a+b)/2 for a,b in zip(low,high)]))}).model_dump(mode='json')
    license = manifest.get('license')
    require(type(license) is dict and license.get('verified') is True
            and all(type(license.get(key)) is str and license[key].strip() for key in ('id','source')),
            '建模包许可尚未确认，不得发布')
    return dimensions, collision, {'name':license['id'],'reference':license['source']}


def validate_modeling_bundle(raw, document):
    require(type(raw) is bytes and 0<len(raw)<=MAX_BYTES, '建模包须为非空且不超过256MiB')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries=archive.infolist()
            require(7<=len(entries)<=9 and len({e.filename for e in entries})==len(entries)
                    and not archive.comment and sum(e.file_size for e in entries)<=MAX_BYTES,
                    '建模包成员数量、唯一性或解压大小无效')
            require(len(raw)>=22 and raw[-22:-18]==b'PK\x05\x06', '建模包结尾记录无效')
            end=struct.unpack_from('<4s4H2IH',raw,len(raw)-22)
            require(end[1:5]==(0,0,len(entries),len(entries)) and end[-1]==0
                    and end[6]+end[5]==len(raw)-22 and end[6]==archive.start_dir,
                    '建模包禁止前缀、跨盘和ZIP64')
            members={};ranges=[]
            for entry in entries:
                require(entry.filename in BASE_MEMBERS|{'dynamics.json','external-source.glb'}
                        and not entry.is_dir() and not stat.S_ISLNK(entry.external_attr>>16)
                        and not entry.flag_bits & ~0x800 and not entry.extra and entry.extract_version<=20
                        and entry.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)
                        and 0<entry.file_size<=MAX_BYTES, '建模包包含非法成员或格式')
                offset=entry.header_offset
                require(0<=offset and offset+30<=archive.start_dir, '建模包本地文件头越界')
                header=struct.unpack_from('<4s5H3I2H',raw,offset);name=entry.filename.encode('ascii')
                payload=offset+30+header[-2]+header[-1]
                require(header[0]==b'PK\x03\x04' and header[2]==entry.flag_bits and header[3]==entry.compress_type
                        and header[6]==entry.CRC and header[7]==entry.compress_size and header[8]==entry.file_size
                        and header[-2]==len(name) and header[-1]==0 and raw[offset+30:payload]==name
                        and payload+entry.compress_size<=archive.start_dir, '建模包本地文件头与中央目录不符')
                ranges.append((offset,payload+entry.compress_size))
                with archive.open(entry) as stream:members[entry.filename]=stream.read(entry.file_size+1)
                require(len(members[entry.filename])==entry.file_size,'建模包成员大小不符')
            cursor=0
            for start,end in sorted(ranges):
                require(start==cursor,'建模包成员不连续或重叠');cursor=end
            require(cursor==archive.start_dir,'建模包文件区无效')
    except (zipfile.BadZipFile,zipfile.LargeZipFile,EOFError,RuntimeError,NotImplementedError) as exc:
        raise ValueError('建模包ZIP格式无效') from exc
    require(BASE_MEMBERS<=set(members),'建模包缺少必需成员')
    manifest=document(members['manifest.json']);report=document(members['report.json'])
    validation=document(members['validation.json']);parameters=document(members['parametric.json'])
    require(manifest.get('contract')==CONTRACT and manifest.get('version')==1
            and manifest.get('engineBlueprintId') is None and manifest.get('engineVerified') is False
            and manifest.get('productionAccepted') is False,'建模包版本或真实性标识无效')
    kind={'person':'pedestrian','vehicle':'vehicle','traffic-light':'traffic-light','building':'obstacle','obstacle':'obstacle'}.get(manifest.get('type'))
    require(kind is not None,'建模包对象种类无效')
    required=BASE_MEMBERS|({'dynamics.json'} if kind=='vehicle' else set())
    if (manifest.get('sourceInfo') or {}).get('provider') in ('meshy','tripo'):required.add('external-source.glb')
    require(set(members)==required and manifest.get('hashes')=={name:sha(content) for name,content in members.items() if name!='manifest.json'},
            '建模包精确成员或逐项摘要不符')
    require(validation.get('passed') is True and validation.get('report')==report
            and type(validation.get('checks')) is list and validation['checks']
            and all(c.get('passed') is True for c in validation['checks']), '建模包校验回执未通过或报告不一致')
    readback=report.get('exportReadback') or {}
    require(readback.get('passed') is True and set(readback.get('formats') or {})=={'glb','fbx'}
            and all(row.get('passed') is True for row in readback['formats'].values()),'建模包缺少GLB/FBX独立复读')
    validate_glb(members['model.glb'])
    require(members['model.fbx'].startswith(b'Kaydara FBX Binary  \x00\x1a\x00'),'建模FBX须为二进制')
    require(members['source.blend'].startswith((b'BLENDER',b'\x28\xb5\x2f\xfd',b'\x1f\x8b')),'建模源文件头无效')
    require(parameters.get('type')==manifest['type'] and parameters.get('params')==manifest.get('params'), '建模参数与清单不一致')
    if kind=='vehicle':
        dynamics=document(members['dynamics.json'])
        require(dynamics==manifest.get('dynamicsSnapshot') and dynamics.get('modelId')==manifest.get('modelId')
                and dynamics.get('modelVersion')==1 and dynamics.get('effectiveness')=='configured_not_applied'
                and dynamics.get('engineVerified') is False,'建模动力学快照不一致或冒充生效')
    dims,collision,license=geometry(manifest,report)
    return {'sha256':sha(raw),'bytes':len(raw),'previewSha256':sha(members['model.glb']),
        'fbxSha256':sha(members['model.fbx']),'manifestSha256':sha(members['manifest.json']),
        'profileSha256':sha(members['parametric.json']),'sourceSha256':sha(members['source.blend']),
        'kind':kind,'dimensions':dims,'collision':collision,'license':license,
        'bundleContract':CONTRACT,'modelId':manifest.get('modelId'),'modelVersion':1,
        'coordinateFrame':None,'frameChecks':None,'manifest':manifest}
