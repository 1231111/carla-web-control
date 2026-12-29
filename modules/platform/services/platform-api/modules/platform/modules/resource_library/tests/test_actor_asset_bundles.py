"""Structural candidate-package integrity and exact-version authority over ASGI.

Tiny FBX bytes here cover the storage contract only; real Blender/FBX roundtrip
evidence is recorded separately and is never inferred from this fixture.
"""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from fastapi import FastAPI, HTTPException
from app.actor_asset_bundles import ActorAssetBundleStore, validate_bundle
from app.actor_asset_files import ActorAssetFileStore
from app.actor_assets import ActorAssetRegistry, AssetError, create_actor_asset_router
from app.management_store import JsonFileManagementStore
from app.management_store import ManagementPublicationUnknown
from modules.platform.modules.resource_library.tests.test_actor_assets import asset, glb, asgi_request

def sha(raw): return hashlib.sha256(raw).hexdigest()

def candidate(raw=None, *, change=None,frame=None):
    preview = raw or glb()
    fbx = b'Kaydara FBX Binary  \0\x1a\0' + struct.pack('<I',7400) + b'contract-fixture'
    value = asset(sha(preview))
    def artifact(name, content): return {'fileName':name,'sha256':sha(content),'bytes':len(content)}
    common = {'status':'passed','kind':'vehicle','sourceSha256':'a'*64,'profileSha256':'b'*64,
        'outputSha256':sha(preview),'fbxSha256':sha(fbx),'colliderSha256':'c'*64,
        'dimensions':value['dimensions'],'collision':value['collision'],
        'license':value['license'],'mapping':{},'pbr':{},'engineVerified':False,'productionAccepted':False,
        'artifacts':{'preview':artifact('candidate.glb',preview),'fbx':artifact('candidate.fbx',fbx)}}
    if frame is not None:
        measured={'measuredBlender':[0,-1,0],'measuredGLB':[0,0,1]}
        common.update(coordinateFrame=frame,frameChecks={'glb':measured,
            'fbx':{**measured,'globalSettings':{'UpAxis':2,'UnitScaleFactor':100}}})
    manifest = json.dumps({**common,'schemaVersion':'aw-hil.blender-manifest/1'}).encode()
    report = {**deepcopy(common),'schemaVersion':'aw-hil.blender-report/1'}
    report['artifacts']['manifest'] = artifact('candidate.manifest.json',manifest)
    if change: change(report)
    parts = {'candidate.glb':preview,'candidate.fbx':fbx,'candidate.manifest.json':manifest,
             'report.json':json.dumps(report).encode()}
    output = io.BytesIO()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_STORED) as package:
        for name, content in parts.items(): package.writestr(name,content)
    return output.getvalue(), preview, value

class BundleFileTests(unittest.TestCase):
    def test_first_record_cleanup_failure_is_unknown_and_does_not_delete_published_record(self):
        with tempfile.TemporaryDirectory() as directory:
            store=JsonFileManagementStore(directory);value={'id':'reserved','version':1}
            with patch('app.management_store.os.unlink',side_effect=OSError('cleanup failed')):
                with self.assertRaises(ManagementPublicationUnknown):
                    store.save('resources',value,must_not_exist=True)
            self.assertEqual(value,store.load('resources','reserved'))
    def test_four_members_and_cross_bound_hashes_roundtrip(self):
        raw,preview,_=candidate(); info=validate_bundle(raw)
        self.assertEqual(sha(raw),info['sha256']);self.assertEqual(sha(preview),info['previewSha256'])
        with tempfile.TemporaryDirectory() as directory:
            files=ActorAssetBundleStore(directory);files.write(raw,sha(raw));files.write(raw,sha(raw))
            self.assertEqual(raw,ActorAssetBundleStore(directory).read(sha(raw)))
            self.assertEqual(1,len(list(Path(directory).glob('*.zip'))))
    def test_invalid_report_and_mismatched_artifacts_rejected(self):
        for change in (lambda r:r.update(engineVerified=True),lambda r:r.update(productionAccepted=True),
                       lambda r:r.update(schemaVersion='unsupported'),lambda r:r.update(profileSha256='z'*64),
                       lambda r:r.update(artifacts=[]),lambda r:r.update(collision=None),
                       lambda r:r['artifacts'].update(extra={'fileName':'unknown'}),
                       lambda r:r.update(coordinateFrame={'schemaVersion':'mismatched'}),
                       lambda r:r['artifacts']['preview'].update(bytes=float(r['artifacts']['preview']['bytes'])),
                       lambda r:r['artifacts']['preview'].update(sha256='0'*64),
                       lambda r:r['artifacts']['manifest'].update(bytes=1)):
            raw,_,_=candidate(change=change)
            with self.subTest(change=change),self.assertRaises(ValueError):validate_bundle(raw)
    def test_duplicate_path_extra_member_crc_corruption_and_wrong_format_rejected(self):
        raw,_,_=candidate()
        invalid=[b'not a zip',raw[:-30]]
        for name in ('../escape','report.json','extra.bin'):
            out=io.BytesIO(raw)
            with zipfile.ZipFile(out,'a') as package: package.writestr(name,b'extra')
            invalid.append(out.getvalue())
        damaged=bytearray(raw); start=raw.find(b'Kaydara FBX');damaged[start]=ord('X');invalid.append(bytes(damaged))
        for value in invalid:
            with self.subTest(length=len(value)),self.assertRaises(ValueError):validate_bundle(value)

class BundleHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);root=Path(self.temp.name)
        self.resources={};self.files=ActorAssetFileStore(root/'glb');self.bundles=ActorAssetBundleStore(root/'zip')
        self.store=JsonFileManagementStore(root/'management');self.audit=[]
        self.registry=ActorAssetRegistry(self.resources,lambda r,p:self.store.save('resources',r),lambda _:[],self.files,self.bundles)
        def auth(request,action):
            if request.headers.get('x-aw-user')!='admin':raise HTTPException(403,'权限不足')
            return {'id':'admin'}
        self.app=FastAPI();self.app.include_router(create_actor_asset_router(self.registry,auth,lambda *a,**k:self.audit.append(a)))
        self.base='/api/v1/resources/actor-assets'
    async def call(self,method,path='',body=b'',headers=None):
        status,raw,head=await asgi_request(self.app,method,self.base+path,body,{'X-AW-User':'admin',**(headers or {})})
        return status,json.loads(raw) if head.get(b'content-type',b'').startswith(b'application/json') else raw,head
    async def seed(self):
        package,raw,value=candidate();self.files.write(raw,sha(raw))
        code,data,_=await self.call('POST','/bundles',package,{'X-Asset-Sha256':sha(package)})
        self.assertEqual(200,code,data);self.assertTrue(data['data']['storageVerified'])
        code,data,_=await self.call('POST','',{'asset':value,'bundleSha256':sha(package)})
        self.assertEqual(200,code,data)
        return package,raw,value,data['data']
    async def test_register_exact_version_bundle_history_and_restart(self):
        package,raw,value,row=await self.seed();meta=row['productionBundle']
        self.assertEqual(sha(package),meta['sha256']);self.assertTrue(meta['available'])
        code,read,headers=await self.call('GET',f"/test-car/versions/1/bundles/{sha(package)}")
        self.assertEqual((200,package),(code,read));self.assertEqual(b'application/zip',headers[b'content-type'])
        changed=deepcopy(value);changed['version']=2;changed['name']='测试车辆第二版'
        self.assertEqual(200,(await self.call('PUT','/test-car',{'asset':changed,'expectedVersion':1}))[0])
        loaded={r['id']:r for r in self.store.list('resources')}
        restarted=ActorAssetRegistry(loaded,lambda r,p:None,lambda _:[],self.files,self.bundles);restarted.validate_loaded()
        for version in (1,2):
            recovered=restarted.public(restarted.get('test-car',version))
            self.assertEqual(meta['sha256'],recovered['productionBundle']['sha256'])
    async def test_wrong_asset_kind_geometry_or_source_cannot_bind(self):
        package,raw,value=candidate();self.files.write(raw,sha(raw));self.bundles.write(package,sha(package))
        for alter in (lambda a:a['dimensions'].update(lengthM=9),lambda a:a['collision']['center'].update(x=1),
                      lambda a:a.update(kind='pedestrian'),lambda a:a['license'].update(name='未经核对的许可')):
            changed=deepcopy(value);alter(changed)
            code,body,_=await self.call('POST','',{'asset':changed,'bundleSha256':sha(package)})
            self.assertEqual(409,code,body);self.assertFalse(body['outcomeUnknown'])
        self.assertEqual({},self.resources)
    async def test_missing_or_corrupt_bundle_is_visible_and_not_substituted(self):
        package,_,_,_=await self.seed();path=self.bundles.path(sha(package));path.write_bytes(package+b'x')
        code,row,_=await self.call('GET','/test-car?version=1')
        self.assertEqual(200,code);self.assertFalse(row['data']['productionBundle']['available'])
        self.assertEqual(409,(await self.call('GET',f'/test-car/versions/1/bundles/{sha(package)}'))[0])
        path.unlink()
        self.assertEqual(410,(await self.call('GET',f'/test-car/versions/1/bundles/{sha(package)}'))[0])
    async def test_implicit_bundle_retention_revalidates_changed_geometry_and_license_before_write(self):
        _,_,value,_=await self.seed()
        before=deepcopy(self.resources)
        for mutate in (lambda a:a['dimensions'].update(lengthM=9),lambda a:a['license'].update(name='改错的许可')):
            changed=deepcopy(value);changed['version']=2;mutate(changed)
            code,body,_=await self.call('PUT','/test-car',{'asset':changed,'expectedVersion':1})
            self.assertEqual(409,code,body);self.assertFalse(body['outcomeUnknown'])
            self.assertEqual(before,self.resources)
    async def test_bound_digest_and_upload_hash_cannot_be_bypassed(self):
        package,_,_,_=await self.seed()
        self.assertEqual(409,(await self.call('GET','/test-car/versions/1/bundles/'+'0'*64))[0])
        code,body,_=await self.call('POST','/bundles',package,{'X-Asset-Sha256':'0'*64})
        self.assertEqual(422,code,body);self.assertFalse(body['outcomeUnknown'])
    async def test_bundle_lost_after_record_write_is_unknown_not_storage_verified(self):
        package,_,value,_=await self.seed()
        def persist(row,previous):
            self.store.save('resources',row)
            self.bundles.path(sha(package)).unlink()
        self.registry.persist=persist
        changed=deepcopy(value);changed['version']=2
        code,body,_=await self.call('PUT','/test-car',{'asset':changed,'expectedVersion':1})
        self.assertEqual(502,code,body);self.assertTrue(body['outcomeUnknown'])
        self.assertEqual(2,self.registry.get('test-car')['version'])
        self.assertEqual(2,self.store.list('resources')[0]['version'])
        with self.assertRaises(AssetError) as stopped:
            self.registry.validate_scene({'metadata':{'authoringDocument':{'document':{'actors':[
                {'assetId':'test-car','assetVersion':2,'kind':'vehicle','blueprintId':'vehicle.test'}]}}}})
        self.assertEqual(410,stopped.exception.status)

if __name__=='__main__':unittest.main()
