"""Immutable Blender candidates: structural integrity, never engine attestation."""
from __future__ import annotations
import hashlib
import io
import json
import stat
import struct
import zipfile
import zlib
from modules.platform.modules.resource_library.infrastructure.actor_asset_files import ActorAssetFileStore, SHA_RE, require, unique, validate_glb
from modules.platform.modules.scenarios.contracts.authoring_schema_v1 import Dimensions, Collision

MAX_BUNDLE_BYTES = 256 * 1024 * 1024
MEMBERS = {'candidate.glb', 'candidate.fbx', 'candidate.manifest.json', 'report.json'}
FIELDS = ('sha256','bytes','previewSha256','fbxSha256','manifestSha256','profileSha256','sourceSha256')

def digest(raw): return hashlib.sha256(raw).hexdigest()

def document(raw):
    require(len(raw) <= 1024 * 1024, '候选报告或清单超过 1 MiB')
    try:
        data = json.loads(raw, object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError('非有限数字')))
        require(type(data) is dict, '候选报告或清单须为对象')
        json.dumps(data, allow_nan=False)
        return data
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('候选报告或清单不是有效 JSON') from exc

def validate_bundle(raw: bytes) -> dict:
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BUNDLE_BYTES, '制作候选包须为非空且不超过 256 MiB 的 ZIP')
    # The modeling workbench publishes its own immutable complete delivery.
    # Both subtypes share this one content-addressed store and version index.
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as probe:
            modeling = 'manifest.json' in probe.namelist()
    except (zipfile.BadZipFile,zipfile.LargeZipFile):
        modeling = False
    if modeling:
        from modules.platform.modules.resource_library.domain.modeling_asset_package import validate_modeling_bundle
        return validate_modeling_bundle(raw, document)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            require(len(entries) == 4 and {e.filename for e in entries} == MEMBERS,
                    '候选包必须包含唯一 GLB、FBX、制作清单和报告四个成员')
            require(not archive.comment and sum(e.file_size for e in entries) <= MAX_BUNDLE_BYTES,
                    '候选包注释或解压总量超出契约')
            require(len(raw)>=22 and raw[-22:-18]==b'PK\x05\x06', '候选包结尾记录无效')
            end=struct.unpack_from('<4s4H2IH',raw,len(raw)-22)
            require(end[1:5]==(0,0,4,4) and end[-1]==0 and end[6]+end[5]==len(raw)-22
                    and end[6]==archive.start_dir, '候选包禁止跨盘、ZIP64、前缀或无效中央目录')
            members = {}
            ranges=[]
            for entry in entries:
                mode = entry.external_attr >> 16
                require(not entry.is_dir() and not stat.S_ISLNK(mode) and not entry.flag_bits & ~0x800
                        and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        and 0 < entry.file_size <= MAX_BUNDLE_BYTES and not entry.extra and entry.extract_version<=20,
                        '候选包含加密、链接、扩展格式或无效大小成员')
                offset=entry.header_offset
                require(0<=offset and offset+30<=archive.start_dir, '候选包本地文件头越界')
                header=struct.unpack_from('<4s5H3I2H',raw,offset)
                name=entry.filename.encode('ascii')
                payload=offset+30+header[-2]+header[-1]
                require(header[0]==b'PK\x03\x04' and header[2]==entry.flag_bits and header[3]==entry.compress_type
                        and header[6]==entry.CRC and header[7]==entry.compress_size and header[8]==entry.file_size
                        and header[-2]==len(name) and header[-1]==0 and raw[offset+30:payload]==name
                        and payload+entry.compress_size<=archive.start_dir, '候选包本地文件头与中央目录不一致')
                ranges.append((offset,payload+entry.compress_size))
                with archive.open(entry) as stream:
                    data = stream.read(entry.file_size + 1)  # zipfile verifies CRC and local header.
                require(len(data) == entry.file_size, '候选包成员字节数不符')
                members[entry.filename] = data
            cursor=0
            for start,end in sorted(ranges):
                require(start==cursor, '候选包成员重叠或包含非契约填充数据')
                cursor=end
            require(cursor==archive.start_dir, '候选包文件区与中央目录不连续')
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError('候选 ZIP 结构、CRC 或成员格式无效') from exc
    validate_glb(members['candidate.glb'])
    require(members['candidate.fbx'].startswith(b'Kaydara FBX Binary  \x00\x1a\x00'), '候选 FBX 不是二进制格式')
    report, manifest = (document(members[name]) for name in ('report.json','candidate.manifest.json'))
    for row, schema in ((report,'aw-hil.blender-report/1'), (manifest,'aw-hil.blender-manifest/1')):
        require(row.get('schemaVersion') == schema and row.get('status') == 'passed'
                and row.get('kind') in ('vehicle','pedestrian','traffic-light')
                and row.get('engineVerified') is False and row.get('productionAccepted') is False,
                '候选报告/清单版本、类型或真实性标识无效')
        for key in ('sourceSha256','profileSha256','outputSha256','fbxSha256','colliderSha256'):
            require(type(row.get(key)) is str and SHA_RE.fullmatch(row[key]), '候选报告缺少完整摘要')
        Dimensions.model_validate(row.get('dimensions'))
        Collision.model_validate(row.get('collision'))
        require(type(row.get('artifacts')) is dict, '候选报告缺少产物清单')
        require(set(row['artifacts'])==({'preview','fbx','manifest'} if row is report else {'preview','fbx'}),
                '候选产物清单必须完整且不能包含额外角色')
        license=row.get('license')
        require(type(license) is dict and all(type(license.get(k)) is str and license[k].strip()
                for k in ('name','reference')), '候选报告缺少许可证及来源引用')
    require(all(report.get(key) == manifest.get(key) for key in
                ('sourceSha256','profileSha256','outputSha256','fbxSha256','colliderSha256','kind',
                 'dimensions','collision','license','mapping','pbr','coordinateFrame','frameChecks')), '候选清单与报告不一致')
    expected = {'preview':'candidate.glb','fbx':'candidate.fbx','manifest':'candidate.manifest.json'}
    for role, name in expected.items():
        for row in (report, manifest) if role != 'manifest' else (report,):
            item = row.get('artifacts',{}).get(role,{})
            require(type(item) is dict and set(item)=={'fileName','sha256','bytes'}
                    and type(item.get('bytes')) is int and item.get('fileName') == name and item.get('bytes') == len(members[name])
                    and item.get('sha256') == digest(members[name]), '候选产物与清单/报告摘要不符')
    preview, fbx, manifest_digest = (digest(members[n]) for n in
                                   ('candidate.glb','candidate.fbx','candidate.manifest.json'))
    require(report['outputSha256'] == preview and report['fbxSha256'] == fbx, '候选模型摘要与报告不符')
    return {'sha256':digest(raw),'bytes':len(raw),'previewSha256':preview,'fbxSha256':fbx,
            'manifestSha256':manifest_digest,'profileSha256':report['profileSha256'],
            'sourceSha256':report['sourceSha256'],'kind':report['kind'],
            'license':{k:report['license'][k] for k in ('name','reference')},
            'coordinateFrame':report.get('coordinateFrame'),
            'frameChecks':report.get('frameChecks'),
            'dimensions':Dimensions.model_validate(report['dimensions']).model_dump(mode='json'),
            'collision':Collision.model_validate(report['collision']).model_dump(mode='json')}

class ActorAssetBundleStore(ActorAssetFileStore):
    suffix = '.zip'
    max_bytes = MAX_BUNDLE_BYTES
    validator = staticmethod(validate_bundle)
