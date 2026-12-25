"""Real triangle GLB, durable temporary store and in-process HTTP contracts."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_actor_assets.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import asyncio
import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from fastapi import FastAPI, HTTPException
from app.actor_asset_files import ActorAssetFileStore, MAX_ASSET_BYTES, validate_glb
from app.actor_assets import (ActorAssetRegistry, AssetError, CONTRACT, MAX_JSON_BYTES,
                              asset_resource_id, create_actor_asset_router, validate_asset)
from app.management_store import JsonFileManagementStore

def glb(document=None,binary=None):
    binary=binary if binary is not None else struct.pack('<9f',0,0,0,1,0,0,0,1,1)
    document=deepcopy(document) if document is not None else {
      'asset':{'version':'2.0'},'buffers':[{'byteLength':len(binary)}],
      'bufferViews':[{'buffer':0,'byteOffset':0,'byteLength':len(binary)}],
      'accessors':[{'bufferView':0,'componentType':5126,'count':3,'type':'VEC3'}],
      'meshes':[{'primitives':[{'attributes':{'POSITION':0}}]}],
      'nodes':[{'mesh':0}],'scenes':[{'nodes':[0]}],'scene':0}
    raw=json.dumps(document,separators=(',',':'),ensure_ascii=False).encode();raw+=b' '*((-len(raw))%4)
    binary+=b'\0'*((-len(binary))%4)
    return b'glTF'+struct.pack('<II',2,12+8+len(raw)+8+len(binary))+struct.pack('<I4s',len(raw),b'JSON')+raw+struct.pack('<I4s',len(binary),b'BIN\0')+binary

def unpack_document(raw):
    size=struct.unpack_from('<I',raw,12)[0]
    return json.loads(raw[20:20+size]),raw[28+size:]


def textured_glb_parts(component=5126, normalized=None):
    """Real triangle, UV coordinates and embedded 1x1 PNG; no external texture."""
    document, vertices = unpack_document(glb())
    fmt = {5126:'f',5120:'b',5121:'B',5122:'h',5123:'H',5125:'I'}[component]
    uv = struct.pack('<6'+fmt, 0,0,1,0,0,1)
    image = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jZ1kAAAAASUVORK5CYII=')
    binary = vertices + uv + image
    document['buffers'][0]['byteLength'] = len(binary)
    document['bufferViews'].extend([{'buffer':0,'byteOffset':len(vertices),'byteLength':len(uv)},
                                  {'buffer':0,'byteOffset':len(vertices)+len(uv),'byteLength':len(image)}])
    accessor = {'bufferView':1,'componentType':component,'count':3,'type':'VEC2'}
    if normalized is not None: accessor['normalized'] = normalized
    document['accessors'].append(accessor)
    document['images'] = [{'bufferView':2,'mimeType':'image/png'}]
    document['textures'] = [{'source':0}]
    document['materials'] = [{'pbrMetallicRoughness':{'baseColorTexture':{
        'index':0, 'extensions':{'KHR_texture_transform':{'offset':[.25,.5],'scale':[2,-1],'rotation':.125}}}}}]
    primitive = document['meshes'][0]['primitives'][0]
    primitive['material'] = 0; primitive['attributes']['TEXCOORD_0'] = 1
    document['extensionsRequired'] = ['KHR_texture_transform']
    document['extensionsUsed'] = ['KHR_texture_transform']
    return document,binary

def asset(digest,version=1,asset_id='test-car',kind='vehicle'):
    readonly=lambda key:{'key':key,'unit':'未接入','source':'CARLA蓝图只读能力','effect':'unavailable','reason':'运行时忽略写入，未获取原生数值'}
    return {'schemaVersion':'aw-hil.actor-asset/1','assetId':asset_id,'version':version,'kind':kind,
      'blueprintId':'vehicle.test' if kind=='vehicle' else 'traffic.traffic_light','name':'测试车辆' if kind=='vehicle' else '测试信号灯',
      'dimensions':{'lengthM':4,'widthM':2,'heightM':1.5},
      'collision':{'shape':'box','dimensions':{'lengthM':4,'widthM':2,'heightM':1.5},'center':{'x':0,'y':0,'z':0}},
      'physics':[readonly(k) for k in ('wheelWidthM','corneringStiffness','springRate','suspensionDampingRatio')] if kind=='vehicle' else [],
      'license':{'name':'CC0 测试几何','reference':'https://creativecommons.org/publicdomain/zero/1.0/'},
      'source':{'fileName':'triangle.glb','sha256':digest,'origin':'本测试构建的三角形'}}

class FileTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.files=ActorAssetFileStore(self.root);self.raw=glb();self.digest=hashlib.sha256(self.raw).hexdigest()
    def test_real_mesh_has_vertex_bin_and_roundtrips(self):
        self.assertEqual(1,validate_glb(self.raw)['primitives'])
        self.files.write(self.raw,self.digest);self.files.write(self.raw,self.digest)
        self.assertEqual(self.raw,ActorAssetFileStore(self.root).read(self.digest))
        self.assertEqual(1,len(list(self.root.glob('*.glb'))))
    def test_empty_or_metadata_only_is_rejected(self):
        for raw in (b'',b'glTFcandidate',glb({'asset':{'version':'2.0'},'buffers':[{'byteLength':36}]})):
            with self.subTest(raw=raw[:12]),self.assertRaises(ValueError):validate_glb(raw)
    def test_bad_header_duplicate_chunks_and_alignment_rejected(self):
        for raw in (b'xxxx'+self.raw[4:],self.raw[:4]+struct.pack('<I',1)+self.raw[8:],self.raw+b'x',self.raw[:12]+struct.pack('<I',5)+self.raw[16:]):
            with self.subTest(raw=raw[:20]),self.assertRaises(ValueError):validate_glb(raw)
    def test_external_uri_sparse_and_invalid_accessor_boundaries(self):
        original,binary=unpack_document(self.raw)
        changes=[lambda d:d['buffers'][0].update(uri='file:///secret'),
          lambda d:d.update(images=[{'uri':'https://untrusted/texture.png'}]),
          lambda d:d['accessors'][0].update(sparse={}),
          lambda d:d['accessors'][0].update(count=4),
          lambda d:d['bufferViews'][0].update(byteOffset=100),
          lambda d:d['accessors'][0].update(componentType=True),
          lambda d:d['meshes'][0]['primitives'][0]['attributes'].update(POSITION=99)]
        for change in changes:
            d=deepcopy(original);change(d)
            with self.subTest(change=change),self.assertRaises(ValueError):validate_glb(glb(d,binary))
    def test_nonfinite_geometry_is_rejected(self):
        with self.assertRaises(ValueError):validate_glb(glb(binary=struct.pack('<9f',float('nan'),0,0,1,0,0,0,1,1)))
    def test_scene_graph_skin_material_texture_and_animation_references_are_checked(self):
        original,binary=unpack_document(self.raw)
        changes=[lambda d:d['accessors'][0].update(type=[]),
          lambda d:d['nodes'][0].update(mesh=99),
          lambda d:d['nodes'][0].update(children=[0]),
          lambda d:d.update(nodes=[{'mesh':0,'children':[1]},{'children':[0]}]),
          lambda d:d.update(nodes=[{'mesh':0,'children':[1,1]},{}]),
          lambda d:d['scenes'][0].update(nodes=[0,0]),
          lambda d:d.update(scene=99),
          lambda d:d.update(nodes=[{}]),
          lambda d:d['nodes'][0].update(translation=[0,0,10**310]),
          lambda d:d['nodes'][0].update(skin=0),
          lambda d:d.update(skins=[{'joints':[99]}]),
          lambda d:d['meshes'][0]['primitives'][0].update(material=0),
          lambda d:d.update(textures=[{'source':0}]),
          lambda d:d.update(materials=[{'pbrMetallicRoughness':{'baseColorTexture':{'index':0}}}]),
          lambda d:d.update(images=[{'bufferView':99,'mimeType':'image/png'}]),
          lambda d:d.update(animations=[{'samplers':[{'input':0,'output':0}],'channels':[{'sampler':0,'target':{'node':0,'path':'rotation'}}]}])]
        for change in changes:
            d=deepcopy(original);change(d)
            with self.subTest(change=change),self.assertRaises(ValueError):validate_glb(glb(d,binary))
    def test_triangle_index_boundaries_are_verified(self):
        doc,binary=unpack_document(self.raw)
        doc['buffers'][0]['byteLength']=42
        doc['bufferViews'].append({'buffer':0,'byteOffset':36,'byteLength':6})
        doc['accessors'].append({'bufferView':1,'componentType':5123,'count':3,'type':'SCALAR'})
        doc['meshes'][0]['primitives'][0]['indices']=1
        self.assertEqual(1,validate_glb(glb(doc,binary+struct.pack('<3H',0,1,2)))['primitives'])
        with self.assertRaisesRegex(ValueError,'超出顶点'):validate_glb(glb(doc,binary+struct.pack('<3H',0,1,3)))
    def test_duplicate_chunks_and_duplicate_json_keys_are_rejected(self):
        json_length=struct.unpack_from('<I',self.raw,12)[0]
        chunk=self.raw[12:20+json_length]
        duplicated=self.raw+chunk
        duplicated=duplicated[:8]+struct.pack('<I',len(duplicated))+duplicated[12:]
        with self.assertRaises(ValueError):validate_glb(duplicated)
        document=b'{"asset":{"version":"2.0"},"asset":{"version":"2.0"}}'
        document+=b' '*(-len(document)%4);binary=struct.pack('<9f',0,0,0,1,0,0,0,1,1)
        raw=b'glTF'+struct.pack('<II',2,28+len(document)+len(binary))+struct.pack('<I4s',len(document),b'JSON')+document+struct.pack('<I4s',len(binary),b'BIN\0')+binary
        with self.assertRaises(ValueError):validate_glb(raw)
    def test_repeated_accessor_parse_amplification_is_rejected_explicitly(self):
        doc,binary=unpack_document(self.raw)
        doc['accessors']=[deepcopy(doc['accessors'][0])for _ in range(4)]
        with patch('app.actor_asset_files.MAX_VALIDATED_COMPONENTS',27):
            with self.assertRaisesRegex(ValueError,'解析量超过'):validate_glb(glb(doc,binary))
    def test_first_index_decode_is_charged_once_and_repeated_uses_remain_bounded(self):
        document,binary=unpack_document(self.raw)
        document['buffers'][0]['byteLength']=42
        document['bufferViews'].append({'buffer':0,'byteOffset':36,'byteLength':6})
        document['accessors'].append({'bufferView':1,'componentType':5123,'count':3,'type':'SCALAR'})
        primitive=document['meshes'][0]['primitives'][0];primitive['indices']=1
        raw_indices=binary+struct.pack('<3H',0,1,2)
        # Nine POSITION components plus three declared indices: exact budget 12.
        with patch('app.actor_asset_files.MAX_VALIDATED_COMPONENTS',12):
            self.assertEqual(1,validate_glb(glb(document,raw_indices))['primitives'])
            document['meshes'][0]['primitives'].append(deepcopy(primitive))
            with self.assertRaisesRegex(ValueError,'索引解析量超过'):validate_glb(glb(document,raw_indices))
        with patch('app.actor_asset_files.MAX_VALIDATED_COMPONENTS',15):
            self.assertEqual(2,validate_glb(glb(document,raw_indices))['primitives'])
            document['meshes'][0]['primitives'].append(deepcopy(primitive))
            with self.assertRaisesRegex(ValueError,'索引解析量超过'):validate_glb(glb(document,raw_indices))
    def test_expected_hash_required_mismatch_missing_and_corrupt(self):
        for digest in (None,'../escape','0'*64):
            with self.subTest(digest=digest),self.assertRaises(ValueError):self.files.write(self.raw,digest)
        self.files.write(self.raw,self.digest);self.files.path(self.digest).write_bytes(self.raw+b'x')
        with self.assertRaisesRegex(RuntimeError,'asset_hash_mismatch'):self.files.read(self.digest)
        with self.assertRaises(FileNotFoundError):self.files.read('0'*64)
    def test_failed_atomic_publish_does_not_leave_confirmed_object(self):
        with patch('app.actor_asset_files.os.link',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):self.files.write(self.raw,self.digest)
        self.assertFalse(self.files.path(self.digest).exists());self.assertEqual([],list(self.root.iterdir()))
    def test_required_texture_transform_with_real_internal_texture_roundtrips(self):
        for component,normalized in ((5126,None),(5126,False),(5121,True),(5123,True)):
            document,binary=textured_glb_parts(component,normalized)
            raw=glb(document,binary);digest=hashlib.sha256(raw).hexdigest()
            with self.subTest(component=component,normalized=normalized):
                self.assertEqual(1,validate_glb(raw)['primitives'])
                self.files.write(raw,digest);self.assertEqual(raw,self.files.read(digest))
    def test_texture_transform_defaults_optional_usage_and_effective_uv_override(self):
        document,binary=textured_glb_parts()
        info=document['materials'][0]['pbrMetallicRoughness']['baseColorTexture']
        info['extensions']['KHR_texture_transform']={}
        self.assertEqual(1,validate_glb(glb(document,binary))['primitives'])
        document.pop('extensionsRequired')
        info['extensions']['KHR_texture_transform']={'texCoord':1}
        document['meshes'][0]['primitives'][0]['attributes'].pop('TEXCOORD_0')
        document['meshes'][0]['primitives'][0]['attributes']['TEXCOORD_1']=1
        self.assertEqual(1,validate_glb(glb(document,binary))['primitives'])
    def test_required_extension_declaration_is_strict_and_unknown_extensions_rejected(self):
        original,binary=textured_glb_parts()
        invalid=[None,{},'KHR_texture_transform',[True],[{}],[''],['KHR_texture_transform']*2,
                 ['KHR_draco_mesh_compression'],['KHR_texture_transform','unknown_extension']]
        for required in invalid:
            document=deepcopy(original);document['extensionsRequired']=required
            with self.subTest(required=required),self.assertRaises(ValueError):validate_glb(glb(document,binary))
        for used in (None,{},'KHR_texture_transform',[],['KHR_texture_transform']*2):
            document=deepcopy(original);document['extensionsUsed']=used
            with self.subTest(used=used),self.assertRaises(ValueError):validate_glb(glb(document,binary))
    def test_texture_transform_only_accepts_official_finite_fields(self):
        original,binary=textured_glb_parts()
        invalid=[None,[],{'unknown':0},{'offset':[0]},{'offset':[0,0,0]},{'offset':[True,0]},
                 {'offset':['0',0]},{'scale':[0,float('inf')]},{'rotation':True},
                 {'rotation':float('nan')},{'rotation':10**310},{'texCoord':True},
                 {'texCoord':-1},{'texCoord':0.5},{'texCoord':'0'}]
        for transform in invalid:
            document=deepcopy(original)
            document['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['extensions']['KHR_texture_transform']=transform
            with self.subTest(transform=transform),self.assertRaises(ValueError):validate_glb(glb(document,binary))
        document=deepcopy(original)
        document['materials'][0]['extensions']={'KHR_texture_transform':{}}
        with self.assertRaises(ValueError):validate_glb(glb(document,binary))
    def test_texture_uv_channel_is_checked_for_every_associated_primitive(self):
        original,binary=textured_glb_parts()
        changes=[lambda d:d['meshes'][0]['primitives'][0]['attributes'].pop('TEXCOORD_0'),
                 lambda d:d['accessors'][1].update(type='VEC3'),
                 lambda d:d['accessors'][1].update(count=2),
                 lambda d:d['materials'][0]['pbrMetallicRoughness']['baseColorTexture'].update(texCoord=True),
                 lambda d:d['materials'][0]['pbrMetallicRoughness']['baseColorTexture'].update(texCoord=-1),
                 lambda d:d['meshes'][0]['primitives'].append({'attributes':{'POSITION':0},'material':0})]
        for change in changes:
            document=deepcopy(original);change(document)
            with self.subTest(change=change),self.assertRaises(ValueError):validate_glb(glb(document,binary))
        for component,normalized in ((5121,None),(5121,False),(5123,None),(5120,True),(5122,True),(5125,False),(5126,True)):
            document,binary=textured_glb_parts(component,normalized)
            with self.subTest(component=component,normalized=normalized),self.assertRaises(ValueError):validate_glb(glb(document,binary))
    def test_variant_material_extensions_use_their_primitives_actual_uvs(self):
        document,binary=textured_glb_parts()
        document['extensionsUsed']+=['KHR_materials_variants','KHR_materials_iridescence']
        document['extensions']={'KHR_materials_variants':{'variants':[{'name':'备用材质'}]}}
        document['materials'].append({'extensions':{'KHR_materials_iridescence':{'iridescenceThicknessTexture':{
            'index':0,'extensions':{'KHR_texture_transform':{'texCoord':1,'scale':[.5,.5]}}}}}})
        primitive=document['meshes'][0]['primitives'][0]
        primitive['extensions']={'KHR_materials_variants':{'mappings':[{'material':1,'variants':[0]}]}}
        with self.assertRaises(ValueError):validate_glb(glb(document,binary))
        primitive['attributes']['TEXCOORD_1']=1
        self.assertEqual(1,validate_glb(glb(document,binary))['primitives'])
        for change in (lambda p:p['extensions']['KHR_materials_variants']['mappings'][0].update(material=99),
                       lambda p:p['extensions']['KHR_materials_variants']['mappings'][0].update(variants=[1]),
                       lambda p:p['extensions']['KHR_materials_variants']['mappings'].append({'material':1,'variants':[0]})):
            invalid=deepcopy(document);change(invalid['meshes'][0]['primitives'][0])
            with self.subTest(change=change),self.assertRaises(ValueError):validate_glb(glb(invalid,binary))

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=JsonFileManagementStore(Path(self.temp.name)/'management');self.files=ActorAssetFileStore(Path(self.temp.name)/'files')
        self.resources={};self.refs=[];self.persist_fail=False
        def persist(row,previous):
            if self.persist_fail:raise OSError('storage full')
            self.store.save('resources',row)
        self.registry=ActorAssetRegistry(self.resources,persist,lambda _:self.refs,self.files)
        self.raw=glb();self.digest=hashlib.sha256(self.raw).hexdigest();self.files.write(self.raw,self.digest)
    def test_road_marking_is_stored_with_real_glb_and_reopened_without_obstacle_coercion(self):
        marking=asset(self.digest,asset_id='fixture-crosswalk',kind='road-marking')
        marking.update(name='契约测试斑马线',blueprintId=None)
        marking['collision']['shape']='none'
        saved=self.registry.create(marking)
        self.assertEqual('road-marking',saved['config']['kind'])
        reopened=ActorAssetRegistry(self.resources,lambda *_:None,lambda _:[],ActorAssetFileStore(self.files.root))
        reopened.validate_loaded()
        self.assertEqual('none',reopened.get('fixture-crosswalk')['config']['collision']['shape'])
        self.assertEqual(self.raw,reopened.files.read(self.digest))
        for kind in ('obstacle','traffic-light','pedestrian','cyclist'):
            with self.subTest(kind=kind),self.assertRaises(AssetError):
                validate_asset({**marking,'kind':kind})
    def test_first_version_single_identity_and_portable_filename(self):
        first=self.registry.create(asset(self.digest));self.assertNotIn(':',first['id'])
        self.assertTrue((self.store.base_dir/'resources'/f"{first['id']}.json").is_file())
        for row in (asset(self.digest,3),asset(self.digest)):
            with self.assertRaises(AssetError):self.registry.create(row)
        self.assertEqual(1,len(self.resources))
    def test_version_one_survives_twenty_two_versions_and_restart(self):
        original=self.registry.create(asset(self.digest))
        for version in range(2,23):self.registry.update('test-car',asset(self.digest,version),version-1)
        for version in range(1,23):
            row=self.registry.get('test-car',version);public=self.registry.public(row)
            self.assertEqual(version,public['version']);self.assertEqual('test-car',public['assetId'])
            self.assertEqual(list(range(1,23)),public['versionNumbers']);self.assertTrue(public['available'])
        resources={r['id']:r for r in self.store.list('resources')}
        restarted=ActorAssetRegistry(resources,lambda a,b:None,lambda _:[],self.files)
        self.assertEqual(original['config'],restarted.get('test-car',1)['config'])
    def test_missing_or_stale_condition_and_retired_rebinding_rejected(self):
        self.registry.create(asset(self.digest))
        for expected,status in ((None,428),(2,412),(True,412)):
            with self.assertRaises(AssetError)as caught:self.registry.update('test-car',asset(self.digest,2),expected)
            self.assertEqual(status,caught.exception.status)
        self.registry.delete('test-car',1)
        self.assertFalse(self.registry.public(self.registry.get('test-car'))['available'])
        with self.assertRaises(AssetError):self.registry.update('test-car',asset(self.digest,2),1)
        with self.assertRaises(AssetError):self.registry.create(asset(self.digest))
    def test_failed_persist_keeps_memory_disk_and_history_unchanged(self):
        before=self.registry.create(asset(self.digest));read_before=self.registry.get('test-car');self.persist_fail=True
        with self.assertRaises(AssetError):self.registry.update('test-car',asset(self.digest,2),1)
        self.assertEqual(read_before,self.registry.get('test-car'))
        self.assertEqual(before,self.store.load('resources',before['id']))
        with self.assertRaises(AssetError):self.registry.delete('test-car',1)
        self.assertEqual(before,self.resources[before['id']])
    def test_missing_original_cannot_register_or_update(self):
        with self.assertRaises(AssetError):self.registry.create(asset('0'*64))
        self.registry.create(asset(self.digest))
        with self.assertRaises(AssetError):self.registry.update('test-car',asset('0'*64,2),1)
    def test_scene_exact_version_kind_blueprint_and_static_history_reference(self):
        self.registry.create(asset(self.digest,kind='traffic-light',asset_id='signal'))
        actor={'assetId':'signal','assetVersion':1,'kind':'traffic-light','blueprintId':'traffic.traffic_light'}
        snapshot={'metadata':{'authoringDocument':{'document':{'actors':[actor]}}}}
        self.registry.validate_scene(snapshot)
        actor['assetDigest']=self.digest
        self.registry.validate_scene(snapshot,verify_files=False)
        for patch_value in ({'assetVersion':2},{'kind':'vehicle'},{'blueprintId':'traffic.fake'},{'assetDigest':'0'*64}):
            bad=deepcopy(snapshot);bad['metadata']['authoringDocument']['document']['actors'][0].update(patch_value)
            with self.assertRaises(AssetError):self.registry.validate_scene(bad)
            if 'assetDigest' in patch_value:
                with self.assertRaises(AssetError):self.registry.validate_scene(bad,verify_files=False)
        self.refs.append({'type':'published-scenario','id':'s1','version':'v1'})
        with self.assertRaises(AssetError):self.registry.delete('signal',1)
    def test_sequential_stale_writers_only_confirm_once(self):
        self.registry.create(asset(self.digest));self.registry.update('test-car',asset(self.digest,2),1)
        with self.assertRaises(AssetError)as caught:self.registry.update('test-car',asset(self.digest,2),1)
        self.assertEqual(412,caught.exception.status);self.assertEqual(2,self.registry.get('test-car')['version'])
    def test_startup_corrupt_identity_and_history_are_rejected_without_migration(self):
        row=self.registry.create(asset(self.digest));self.registry.validate_loaded()
        for change in (lambda r:r.update(id='actor-asset:test-car:v1'),lambda r:r.update(history=[{}]),lambda r:r.update(version=True)):
            corrupt=deepcopy(row);change(corrupt);self.resources[row['id']]=corrupt
            with self.assertRaises(AssetError):self.registry.validate_loaded()
            with self.assertRaises(AssetError):self.registry.create(asset(self.digest))
            with self.assertRaises(AssetError):self.registry.update('test-car',asset(self.digest,2),1)
            self.assertEqual(corrupt,self.resources[row['id']]);self.assertEqual(row,self.store.load('resources',row['id']))
    def test_corrupt_duplicate_identity_is_never_selected_arbitrarily(self):
        row=self.registry.create(asset(self.digest));self.resources['duplicate']=deepcopy(row)
        with self.assertRaises(AssetError):self.registry.get('test-car')
        with self.assertRaises(AssetError):self.registry.update('test-car',asset(self.digest,2),1)

async def asgi_request(app,method,path,body=b'',headers=None):
    route,_,query=path.partition('?');sent=[];received=False
    if isinstance(body,dict):body=json.dumps(body).encode()
    pairs=[(b'content-type',b'application/json')]+[(k.lower().encode(),v.encode())for k,v in (headers.items()if isinstance(headers,dict)else headers or [])]
    async def receive():
        nonlocal received
        if not received:received=True;return {'type':'http.request','body':body,'more_body':False}
        return {'type':'http.disconnect'}
    async def send(message):sent.append(message)
    await app({'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','method':method,'scheme':'http','path':route,'raw_path':route.encode(),'query_string':query.encode(),'headers':pairs,'client':('fixture',1),'server':('fixture',80)},receive,send)
    start=next(m for m in sent if m['type']=='http.response.start');raw=b''.join(m.get('body',b'')for m in sent if m['type']=='http.response.body')
    return start['status'],raw,dict(start['headers'])

class HttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);root=Path(self.temp.name)
        self.resources={};self.files=ActorAssetFileStore(root/'files');self.store=JsonFileManagementStore(root/'management');self.audit=[];self.audit_fail=False
        self.registry=ActorAssetRegistry(self.resources,lambda row,previous:self.store.save('resources',row),lambda _:[],self.files)
        def auth(request,action):
            user=request.headers['x-aw-user']
            if user not in ('admin','operator','viewer'):raise HTTPException(401,'用户未登记')
            if action!='read'and(user=='viewer'or action=='delete'and user!='admin'):raise HTTPException(403,'权限不足')
            return {'id':user}
        def audit(*args,**kwargs):
            if self.audit_fail:raise OSError('audit full')
            self.audit.append(args)
        self.app=FastAPI();self.app.include_router(create_actor_asset_router(self.registry,auth,audit))
        self.raw=glb();self.digest=hashlib.sha256(self.raw).hexdigest();self.base='/api/v1/resources/actor-assets'
    async def call(self,method,path='',body=b'',user='admin',headers=None):
        h={'X-AW-User':user}if user else{};h.update(headers or{})
        status,raw,response_headers=await asgi_request(self.app,method,self.base+path,body,h)
        data=json.loads(raw)if response_headers.get(b'content-type',b'').startswith(b'application/json')else raw
        return status,data,response_headers
    async def upload_create(self):
        code,body,_=await self.call('POST','/files',self.raw,headers={'X-Asset-Sha256':self.digest});self.assertEqual(200,code,body)
        code,body,_=await self.call('POST','',{'asset':asset(self.digest)});self.assertEqual(200,code,body)
        return body['data']
    async def test_blender_authoring_access_reuses_platform_write_permission(self):
        for user,expected in ((None,401),('unknown',401),('viewer',403),('operator',200),('admin',200)):
            status,body,_=await self.call('GET','/authoring-access',user=user)
            self.assertEqual(expected,status,body)
            self.assertEqual(CONTRACT,body['contract'])
            if status==200:self.assertEqual({'canAuthor':True},body['data'])
            else:self.assertFalse(body['outcomeUnknown'])
        self.assertEqual([],self.audit)
    async def test_upload_register_get_and_version_bound_original_are_real(self):
        row=await self.upload_create();self.assertTrue(row['storageVerified']);self.assertTrue(row['available'])
        code,raw,headers=await self.call('GET',f'/test-car/versions/1/files/{self.digest}')
        self.assertEqual((200,self.raw),(code,raw));self.assertEqual(f'"{self.digest}"'.encode(),headers[b'etag'])
        self.assertEqual(2,len(self.audit))
    async def test_exact_file_digest_cannot_read_another_asset(self):
        await self.upload_create();other=glb(binary=struct.pack('<9f',0,0,0,2,0,0,0,2,1));digest=hashlib.sha256(other).hexdigest();self.files.write(other,digest)
        code,_,_=await self.call('GET',f'/test-car/versions/1/files/{digest}');self.assertEqual(409,code)
        code,_,_=await self.call('GET',f'/test-car/files/{digest}');self.assertEqual(404,code)
    async def test_identity_duplicates_unknown_and_roles_are_rejected(self):
        for method,path,body,user in [('GET','',b'',None),('POST','',{'asset':asset(self.digest)},'viewer'),('GET','',b'','unknown')]:
            code,_,_=await self.call(method,path,body,user);self.assertIn(code,(401,403))
        code,_,_=await asgi_request(self.app,'GET',self.base,headers=[('X-AW-User','admin'),('X-AW-User','operator')]);self.assertEqual(401,code)
        self.assertEqual([],self.audit);self.assertEqual({},self.resources)
    async def test_json_and_file_limits_reject_before_acknowledgement(self):
        for path,body,h,expected in [('/files',b'x'*(MAX_ASSET_BYTES+1),{'X-Asset-Sha256':'0'*64},413),('',b' '*(MAX_JSON_BYTES+1),{},413),('',b'{"asset":{},"asset":{}}',{},400),('/files',self.raw,{},400),('/files',self.raw,{'X-Asset-Sha256':'0'*64},409)]:
            code,data,_=await self.call('POST',path,body,headers=h);self.assertEqual(expected,code,data);self.assertFalse(data['outcomeUnknown'])
        self.assertEqual([],self.audit)
    async def test_missing_corrupt_and_retired_readback_cannot_be_usable(self):
        await self.upload_create();self.files.path(self.digest).write_bytes(self.raw+b'x')
        code,data,_=await self.call('GET','/test-car');self.assertEqual(200,code);self.assertFalse(data['data']['available'])
        code,_,_=await self.call('GET',f'/test-car/versions/1/files/{self.digest}');self.assertEqual(409,code)
        self.files.path(self.digest).unlink()
        code,_,_=await self.call('GET',f'/test-car/versions/1/files/{self.digest}');self.assertEqual(410,code)
    async def test_audit_failure_after_commit_is_unknown_and_not_rolled_back(self):
        self.audit_fail=True
        code,data,_=await self.call('POST','/files',self.raw,headers={'X-Asset-Sha256':self.digest})
        self.assertEqual(502,code);self.assertTrue(data['outcomeUnknown']);self.assertEqual('file:'+self.digest,data['operation'])
        self.assertEqual(self.raw,self.files.read(self.digest));self.assertEqual([],self.audit)
    async def test_update_condition_is_atomic_and_get_old_version_complete(self):
        await self.upload_create()
        code,data,_=await self.call('PUT','/test-car',{'asset':asset(self.digest,2),'expectedVersion':1});self.assertEqual(200,code,data)
        code,data,_=await self.call('PUT','/test-car',{'asset':asset(self.digest,2),'expectedVersion':1});self.assertEqual(412,code);self.assertFalse(data['outcomeUnknown'])
        code,data,_=await self.call('GET','/test-car?version=1');self.assertEqual(200,code);self.assertEqual(1,data['data']['version']);self.assertEqual([1,2],data['data']['versionNumbers'])
    async def test_duplicate_version_conditions_cannot_be_ambiguous(self):
        await self.upload_create()
        code,data,_=await self.call('GET','/test-car?version=1&version=2');self.assertEqual(400,code)
        code,data,_=await self.call('DELETE','/test-car?expectedVersion=1&expectedVersion=2');self.assertEqual(400,code)
        self.assertEqual('active',self.registry.get('test-car')['status'])
    async def test_slow_request_body_times_out_before_any_write(self):
        class SlowRequest:
            async def stream(self):
                await asyncio.Event().wait()
                yield b''
        from app.actor_assets import bounded_body
        with patch('app.actor_assets.BODY_TIMEOUT_SECONDS',0.01):
            with self.assertRaises(AssetError)as caught:await bounded_body(SlowRequest(),MAX_JSON_BYTES)
        self.assertEqual(408,caught.exception.status);self.assertFalse(caught.exception.unknown)
        self.assertEqual({},self.resources);self.assertEqual([],self.audit)

if __name__=='__main__':unittest.main()
