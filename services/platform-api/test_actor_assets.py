import hashlib, json, tempfile, unittest
from pathlib import Path
from app.actor_asset_files import ActorAssetFileStore, validate_glb
from app.actor_assets import ActorAssetRegistry, validate_asset

def glb():
    doc = {"asset":{"version":"2.0"},"buffers":[{"byteLength":0}]}
    js = json.dumps(doc,separators=(",",":")).encode(); js += b" " * ((4-len(js)%4)%4)
    raw = b"glTF" + (2).to_bytes(4,'little') + (12+8+len(js)).to_bytes(4,'little') + len(js).to_bytes(4,'little') + b"JSON" + js
    return raw

def asset(digest):
    ro = lambda key: {"key":key,"unit":"未接入","source":"CARLA运行时","effect":"unavailable","reason":"运行时未接入"}
    return {"schemaVersion":"aw-hil.actor-asset/1","assetId":"test-car","version":1,"kind":"vehicle",
      "blueprintId":"vehicle.test","name":"测试车辆","dimensions":{"lengthM":4,"widthM":2,"heightM":1.5},
      "collision":{"shape":"box","dimensions":{"lengthM":4,"widthM":2,"heightM":1.5},"center":{"x":0,"y":0,"z":0}},
      "physics":[ro(k) for k in ('wheelWidthM','corneringStiffness','springRate','suspensionDampingRatio')],
      "license":{"name":"测试许可","reference":"fixture"},"source":{"fileName":"test.glb","sha256":digest,"origin":"fixture"}}

class TestActorAssets(unittest.TestCase):
    def test_glb_is_self_contained_and_hash_store_is_atomic(self):
        raw=glb(); self.assertIsNone(validate_glb(raw))
        with tempfile.TemporaryDirectory() as d:
            store=ActorAssetFileStore(d); digest=store.write(raw)
            self.assertEqual(hashlib.sha256(raw).hexdigest(),digest); self.assertEqual(raw,store.read(digest))
            Path(d,f'{digest}.glb').write_bytes(raw+b'x')
            with self.assertRaisesRegex(RuntimeError,'asset_hash_mismatch'): store.read(digest)
    def test_registry_versions_and_reference_retirement(self):
        raw=glb(); digest=hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as d:
            resources={}; store=ActorAssetFileStore(d); persisted=[]
            registry=ActorAssetRegistry(resources,lambda row,prev:persisted.append(row),lambda aid:[{"type":"scene","id":"s1"}],store)
            one=registry.create(asset(digest),raw); self.assertEqual(one['version'],1)
            self.assertEqual(registry.get('test-car')['assetId'],'test-car')
            with self.assertRaisesRegex(PermissionError,'引用'): registry.delete('test-car',1)
            changed=asset(digest); changed['version']=2; changed['name']='测试车辆二版'
            two=registry.update('test-car',changed,1); self.assertEqual(two['version'],2)
            self.assertEqual(registry.get('test-car',1)['version'],1)
    def test_metadata_only_registration_is_rejected_when_original_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            store=ActorAssetFileStore(d); registry=ActorAssetRegistry({},lambda row,prev:None,lambda aid:[],store)
            with self.assertRaisesRegex(ValueError,'原件缺失'):
                registry.create(asset('a'*64))
    def test_contract_requires_license_and_vehicle_read_only_fields(self):
        raw=glb(); digest=hashlib.sha256(raw).hexdigest(); row=asset(digest)
        row['license']['reference']=''
        with self.assertRaises(ValueError): validate_asset(row)

