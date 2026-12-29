"""Coordinate declarations bind versions, never infer orientation from dimensions."""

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
import unittest
from pathlib import Path
from app.actor_asset_bundles import ActorAssetBundleStore
from app.actor_asset_frames import derive_frame,validate_frame
from app.actor_assets import AssetError,ActorAssetRegistry
import modules.platform.modules.resource_library.tests.test_actor_assets as asset_tests
from modules.platform.modules.resource_library.tests.test_actor_asset_bundles import candidate
from modules.platform.modules.resource_library.tests.test_actor_assets import asset

def manual(digest):
    return {'schemaVersion':'aw-hil.actor-frame/1','glbSha256':digest,'unit':'m','handedness':'right',
        'glb':{'forward':[0,0,1],'left':[1,0,0],'up':[0,1,0],'origin':[1,2,3]},
        'collision':{'forward':[0,-1,0],'left':[1,0,0],'up':[0,0,1],'origin':[4,5,6]},
        'source':{'method':'manual-review','reference':'人工按模型和碰撞坐标图审核，未做引擎验证'},'engineVerified':False}

def frame_checks():
    measured={'measuredBlender':[0,-1,0],'measuredGLB':[0,0,1]}
    return {'glb':deepcopy(measured),'fbx':{**deepcopy(measured),'globalSettings':{'UpAxis':2,'UnitScaleFactor':100}}}

class FrameTests(unittest.TestCase):
    def test_right_handed_orthogonal_bases_and_hash_are_mandatory(self):
        good=manual('a'*64);self.assertEqual(good,validate_frame(good,'a'*64))
        for change in (lambda f:f.update(glbSha256='0'*64),lambda f:f.update(engineVerified=True),
                       lambda f:f['glb'].update(left=[-1,0,0]),lambda f:f['glb'].update(up=[0,0,1]),
                       lambda f:f['glb'].update(origin=[float('nan'),0,0]),lambda f:f['source'].update(reference=''),
                       lambda f:f['glb'].update(forward=[True,0,0]),lambda f:f.update(unknown=1)):
            bad=deepcopy(good);change(bad)
            with self.subTest(change=change),self.assertRaises(ValueError):validate_frame(bad,'a'*64)
    def test_package_coordinate_is_derived_without_rewriting_source(self):
        digest='a'*64;frame=manual(digest)
        for space in ('glb','collision'):frame[space]['origin']=[0,0,0]
        info={'sha256':'b'*64,'sourceSha256':'c'*64,'coordinateFrame':{'schemaVersion':'aw-hil.asset-frame/1',
            'reviewedSourceSha256':'c'*64,'directionEvidenceSha256':'d'*64,'unit':'m','handedness':'right',
            'originPolicy':'asset-origin','collisionSpace':'blender','glb':frame['glb'],'blender':frame['collision'],
            'fbxExport':{'globalSettings':frame_checks()['fbx']['globalSettings']}},'frameChecks':frame_checks()}
        original=deepcopy(info);derived=derive_frame(info,digest)
        self.assertEqual(original,info);self.assertEqual(frame['glb'],derived['glb'])
        self.assertEqual('blender-profile',derived['source']['method'])
        self.assertEqual('b'*64,derived['source']['evidenceSha256'])
        for bad in (None,{}, {'glb':frame_checks()['glb']}):
            invalid=deepcopy(info);invalid['frameChecks']=bad
            with self.assertRaises(ValueError):derive_frame(invalid,digest)

class VersionFrameTests(unittest.TestCase):
    setUp=asset_tests.RegistryTests.setUp
    def test_manual_declaration_has_immutable_history_and_restart_identity(self):
        original=self.registry.create(asset(self.digest),frame=manual(self.digest),recorder='reviewer')
        declaration=original['frameDeclaration'];self.assertEqual('reviewer',declaration['recordedBy'])
        changed=manual(self.digest);changed['glb']['origin']=[0,0,0]
        self.registry.update('test-car',asset(self.digest,2),1,frame=changed,recorder='reviewer-2')
        self.assertEqual(declaration,self.registry.get('test-car',1)['frameDeclaration'])
        restarted=ActorAssetRegistry({r['id']:r for r in self.store.list('resources')},lambda r,p:None,lambda _:[],self.files)
        restarted.validate_loaded();self.assertEqual(declaration,restarted.get('test-car',1)['frameDeclaration'])
        self.assertEqual([0,0,0],restarted.public(restarted.get('test-car',2))['frameDeclaration']['glb']['origin'])
    def test_scene_placement_requires_explicit_declared_axes(self):
        self.registry.create(asset(self.digest))
        snapshot={'metadata':{'authoringDocument':{'document':{'actors':[
            {'assetId':'test-car','assetVersion':1,'kind':'vehicle','blueprintId':'vehicle.test'}]}}}}
        self.registry.validate_scene(snapshot)
        with self.assertRaises(AssetError):self.registry.validate_scene(snapshot,require_frame=True)
        self.registry.update('test-car',asset(self.digest,2),1,frame=manual(self.digest))
        snapshot['metadata']['authoringDocument']['document']['actors'][0]['assetVersion']=2
        self.registry.validate_scene(snapshot,require_frame=True)
    def test_changed_original_does_not_inherit_old_orientation(self):
        self.registry.create(asset(self.digest),frame=manual(self.digest))
        from modules.platform.modules.resource_library.tests.test_actor_assets import glb
        import struct
        raw=glb(binary=struct.pack('<9f',0,0,0,2,0,0,0,2,1));digest=hashlib.sha256(raw).hexdigest()
        self.files.write(raw,digest);self.registry.update('test-car',asset(digest,2),1)
        self.assertIsNone(self.registry.get('test-car',2)['frameDeclaration'])
        self.assertIsNotNone(self.registry.get('test-car',1)['frameDeclaration'])
    def test_package_frame_is_derived_and_manual_override_rejected_before_publish(self):
        frame=manual(self.digest)
        for space in ('glb','collision'):frame[space]['origin']=[0,0,0]
        source_frame={'schemaVersion':'aw-hil.asset-frame/1','unit':'m','handedness':'right',
            'originPolicy':'asset-origin','collisionSpace':'blender','reviewedSourceSha256':'a'*64,
            'directionEvidenceSha256':'d'*64,'glb':frame['glb'],'blender':frame['collision'],
            'fbxExport':{'globalSettings':frame_checks()['fbx']['globalSettings']}}
        package,_,value=candidate(frame=source_frame)
        self.registry.bundles=ActorAssetBundleStore(Path(self.temp.name)/'bundles')
        digest=hashlib.sha256(package).hexdigest();self.registry.bundles.write(package,digest)
        row=self.registry.create(value,bundle_sha=digest,recorder='admin')
        public=self.registry.public(self.registry.get('test-car',1))
        self.assertEqual('blender-profile',public['frameDeclaration']['source']['method'])
        self.assertEqual(frame['glb'],public['frameDeclaration']['glb'])
        self.assertTrue(public['placementReady']);self.assertEqual('admin',row['frameDeclaration']['recordedBy'])
        changed=deepcopy(value);changed['version']=2
        with self.assertRaises(AssetError):self.registry.update('test-car',changed,1,frame=frame,recorder='bad-review')
        self.assertEqual(1,self.registry.get('test-car')['version'])

if __name__=='__main__':unittest.main()
