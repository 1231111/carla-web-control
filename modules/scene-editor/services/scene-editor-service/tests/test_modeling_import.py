"""Offline candidate admission boundaries; structural fixtures are not real assets."""
import importlib.util
import json
from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

SPEC = importlib.util.spec_from_file_location('modeling_import', Path(__file__).resolve().parents[1] / 'tools/modeling_import.py')
TOOL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TOOL)


def glb_fixture():
    binary = struct.pack('<9f', 0, 0, 0, 1, 0, 0, 0, 1, 0)
    doc = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(binary)}],
           'bufferViews': [{'buffer': 0, 'byteLength': len(binary)}],
           'accessors': [{'bufferView': 0, 'componentType': 5126, 'type': 'VEC3', 'count': 3}],
           'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
           'nodes': [{'name': 'obstacle', 'mesh': 0}]}
    raw = json.dumps(doc).encode()
    raw += b' ' * (-len(raw) % 4)
    body = struct.pack('<II', len(raw), 0x4E4F534A) + raw + struct.pack('<II', len(binary), 0x004E4942) + binary
    return struct.pack('<4sII', b'glTF', 2, len(body) + 12) + body


class ModelingImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='awhil-import-contract-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = {'source.blend': b'BLENDER' + bytes(20), 'model.glb': glb_fixture(),
                     'model.fbx': b'Kaydara FBX Binary  \x00' + bytes(20),
                     'parametric.json': b'{}', 'validation.json': b'{"passed":true}'}
        readback = {'passed': True, 'formats': {name: {'passed': True, 'bytes': len(self.data['model.'+name])}
                    for name in ('glb', 'fbx')}}
        self.data['report.json'] = json.dumps({'exportReadback': readback}).encode()
        manifest = {'contract': 'aw-hil.modeling/1', 'modelId': 'mdl-fixture', 'version': 1,
                    'type': 'obstacle', 'units': 'meter', 'forwardAxis': '+X', 'upAxis': '+Z',
                    'hashes': {name: sha256(self.data[name]).hexdigest() for name in
                               ('source.blend', 'model.glb', 'model.fbx', 'report.json')}}
        self.data['manifest.json'] = json.dumps(manifest).encode()

    def archive(self):
        path = self.root / 'candidate.zip'
        with zipfile.ZipFile(path, 'w') as package:
            for name, raw in self.data.items():
                package.writestr(name, raw)
        return path

    def test_valid_offline_contract_stays_blocked_without_native_evidence(self):
        result = TOOL.validate_candidate(self.archive())
        self.assertTrue(result['offlineValidation']['passed'])
        self.assertEqual(result['nativeImport']['status'], 'blocked')
        self.assertFalse(result['engineVerified'])
        self.assertFalse(result['productionAccepted'])
        self.assertEqual(len(result['nativeImport']['missing']), 4)

    def test_hash_tampering_is_rejected(self):
        self.data['model.glb'] += b'tampered'
        with self.assertRaisesRegex(ValueError, 'artifact-hash-mismatch'):
            TOOL.validate_candidate(self.archive())

    def test_missing_export_readback_is_rejected_even_with_matching_hash(self):
        self.data['report.json'] = b'{}'
        manifest = json.loads(self.data['manifest.json'])
        manifest['hashes']['report.json'] = sha256(self.data['report.json']).hexdigest()
        self.data['manifest.json'] = json.dumps(manifest).encode()
        with self.assertRaisesRegex(ValueError, 'export-readback-not-passed'):
            TOOL.validate_candidate(self.archive())

    def test_unlisted_path_and_glb_declared_length_are_rejected(self):
        self.data['../escape'] = b'bad'
        with self.assertRaisesRegex(ValueError, 'package-layout-invalid'):
            TOOL.validate_candidate(self.archive())
        with self.assertRaisesRegex(ValueError, 'glb-header-invalid'):
            TOOL.inspect_glb(glb_fixture() + b'bad', 'obstacle')

    def test_shipping_runtime_does_not_enable_native_import(self):
        (self.root / 'CarlaUnreal.exe').write_bytes(b'fixture only')
        result = TOOL.toolchain_probe(carla_root=self.root)
        self.assertTrue(result['carlaShippingRuntimeFound'])
        self.assertFalse(result['nativeImportAvailable'])
        self.assertFalse(result['executed'])


if __name__ == '__main__':
    unittest.main()
