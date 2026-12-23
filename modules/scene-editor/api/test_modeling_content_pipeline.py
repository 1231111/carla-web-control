"""Offline boundaries for compiled CARLA content-pack intake; no UE/CARLA writes."""
import gzip
import hashlib
import io
import json
import tarfile

from app.carla_content import AssetContent, inspect_archive
from app import carla_content
from tools.content_pack import pipeline


def cooked_pack(tmp_path):
    files = {
        'AssetRegistry.bin': b'checked registry',
        'Content/Paks/Win64/CarlaUnreal-Win64.pak': b'checked cooked pak',
        'Config/BlueprintParameters.json': b'{"Blueprints":[]}',
    }
    manifest = {'name': 'FixturePack', 'version': '1.0.0', 'carla_version': '1.0',
                'base_release': 'release-1.0-fixture', 'engine': {'version': '5.8.1', 'commit': 'fixture'},
                'platform': 'Win64', 'maps': [], 'catalogs': [],
                'files': {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
    raw_manifest = json.dumps(manifest, sort_keys=True).encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:gz') as archive:
        for name, payload in {'carla-pack.json': raw_manifest, **files}.items():
            info = tarfile.TarInfo('FixturePack/' + name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    path = tmp_path / 'pack.tar.gz'
    path.write_bytes(out.getvalue())
    return path


def test_exact_cooked_archive_verified_against_carla_manifest(tmp_path):
    path = cooked_pack(tmp_path)
    result = inspect_archive(path)
    assert result['name'] == 'FixturePack'
    assert result['targetCarlaVersion'] == '1.0' and result['targetPlatform'] == 'Win64'
    assert result['files'] == 4
    assert result['archiveSha256'] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_raw_zip_or_modified_cooked_member_is_never_a_content_pack(tmp_path):
    path = cooked_pack(tmp_path)
    raw = path.read_bytes()
    bad = tmp_path / 'modified.tar.gz'
    bad.write_bytes(raw[:-12])
    try:
        inspect_archive(bad)
    except (ValueError, OSError, EOFError, tarfile.TarError):
        pass
    else:
        raise AssertionError('truncated content pack must reject')
    raw_zip = tmp_path / 'raw-fbx.tar.gz'
    with tarfile.open(raw_zip, 'w:gz') as archive:
        info = tarfile.TarInfo('Model.fbx')
        info.size = 8
        archive.addfile(info, io.BytesIO(b'raw FBX!'))
    try:
        inspect_archive(raw_zip)
    except ValueError:
        pass
    else:
        raise AssertionError('raw Blender FBX must not satisfy a cooked CARLA pack')


def test_carla_pack_cli_presence_never_implies_ue_cook_ready(tmp_path):
    result = pipeline.probe_toolchain({'carlaRoot': 'U:/tool/Carla-1.0-Win64-Shipping',
        'platform': 'Win64', 'configuration': 'Shipping'})
    assert result['ready'] is False
    checks = {row['code']: row['passed'] for row in result['checks']}
    assert checks['carla-1.0-release'] is True
    assert checks['ue-editor-uat-project'] is False
    assert checks['exact-base-release-metadata'] is False
    assert checks['semantic-asset-import-adapter'] is False
    assert result['engineVerified'] is False


def test_plan_without_build_inputs_is_blocked_before_any_write(tmp_path, monkeypatch):
    package = tmp_path / 'model.zip'
    package.write_bytes(b'not a published asset package')
    result = pipeline.plan_build(package, None, {}, {}, tmp_path / 'out')
    assert result['status'] == 'BLOCKED' and result['writeStarted'] is False
    assert result['engineVerified'] is False and result['productionAccepted'] is False
    assert not (tmp_path / 'out' / 'pack.tar.gz').exists()


def test_content_registry_rejects_native_flag_without_all_exact_evidence():
    class Store:
        def __init__(self):
            self.resources = {'row': {'assetId': 'model-1', 'version': 1,
                'status': 'active', 'config': {'source': {'sha256': 'a' * 64}},
                'productionBundle': {'sha256': 'b' * 64},
                'carlaContent': {'build': {'assetRef': {'assetId': 'model-1', 'version': 1,
                    'sourceSha256': 'a' * 64, 'packageSha256': 'b' * 64},
                    'pack': {'archiveSha256': 'c' * 64, 'blueprintIds': ['Vehicle.Blueprint']} }}}}
            self._saved = False
        def get(self, asset_id, version):
            row = self.resources['row']
            return {'status': row['status'], **row}
        def _latest(self, asset_id):
            return self.resources['row']
        def _save(self, candidate, current):
            self._saved = True
    class Evidence:
        def __init__(self, root): pass
        def verify(self, sha): pass
        def put(self, value): return hashlib.sha256(b'evidence').hexdigest()
    store = Store()
    store.files = type('Files', (), {'read': lambda self, sha: b'glb'})()
    store.bundle_info = lambda *args: {}
    content = AssetContent(store)
    bad = {'schemaVersion': 'aw-hil.carla-native-qualification/1', 'passed': True,
           'engineVerified': True, 'productionAccepted': True}
    try:
        content.register_native('model-1', 1, bad, lambda _: None)
    except ValueError:
        pass
    else:
        raise AssertionError('caller-provided success flag cannot promote a model')
    assert store._saved is False
