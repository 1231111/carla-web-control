"""Offline boundaries for compiled CARLA content-pack intake; no UE/CARLA writes."""
import gzip
import hashlib
import io
import json
import tarfile
import importlib.util
from pathlib import Path
import sys
import pytest
import zipfile
import asyncio
from copy import deepcopy

from app import carla_content

# Platform derivatives belong to the platform package, not to the editor's app.
_name = '_content_pipeline_platform'
if _name not in sys.modules:
    _root = Path(__file__).resolve().parents[5] / 'modules/platform/services/platform-api/app'
    _spec = importlib.util.spec_from_file_location(_name, _root / '__init__.py', submodule_search_locations=[str(_root)])
    _module = importlib.util.module_from_spec(_spec); sys.modules[_name] = _module; _spec.loader.exec_module(_module)
_authority = __import__(_name + '.actor_content', fromlist=['AssetContent'])
AssetContent, inspect_archive = _authority.AssetContent, _authority.inspect_archive
pipeline = carla_content.pipeline_module()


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


def test_invalid_package_is_rejected_before_allocating_a_build_plan(tmp_path):
    package = tmp_path / 'model.zip'
    package.write_bytes(b'not a published asset package')
    with pytest.raises(zipfile.BadZipFile):
        pipeline.plan_build(package, None, {}, {}, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_content_registry_rejects_native_flag_without_all_exact_evidence(tmp_path):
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
    store.files = type('Files', (), {'root': tmp_path, 'read': lambda self, sha: b'glb'})()
    store._verify_file = lambda *args: None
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


@pytest.mark.parametrize('declared_blueprint',[None,'vehicle.fixture.car'])
def test_real_content_evidence_storage_survives_readback_and_rejects_native_replacement(tmp_path,declared_blueprint):
    """Structural pack fixture exercises durable authority, not native acceptance."""
    class Store:
        def __init__(self):
            self.row = {'id':'row','assetId':'fixture','version':1,'status':'active','history':[],
                'config':{'blueprintId':declared_blueprint,'source':{'sha256':'a'*64}},
                'productionBundle':{'sha256':'b'*64}}
            self.files = type('Files', (), {'root':tmp_path})()
        def get(self,*_): return deepcopy(self.row)
        def _latest(self,*_): return deepcopy(self.row)
        def _verify_file(self,*_): pass
        def bundle_info(self,*_): return {}
        def require_quality_review(self,*_): pass
        def _save(self,candidate,previous):
            assert previous == self.row
            self.row = candidate
    registry = Store()
    authored_config=deepcopy(registry.row['config'])
    content = AssetContent(registry)
    archive = cooked_pack(tmp_path)
    checked = inspect_archive(archive)
    path = content.archive_path(checked['archiveSha256']);path.parent.mkdir(parents=True)
    path.write_bytes(archive.read_bytes())
    reference = {'assetId':'fixture','version':1,'sourceSha256':'a'*64,'packageSha256':'b'*64}
    pack = {key:checked[key] for key in ('name','version','manifestSha256','targetCarlaVersion',
        'targetPlatform','baseRelease','archiveSha256')}
    pack['blueprintIds']=['vehicle.fixture.car']
    build = {'schemaVersion':'aw-hil.carla-content-build/1','assetRef':reference,'pack':pack,
        'ueReadback':{'passed':True,'sha256':'c'*64},'notes':'结构夹具，不是原生验证'}
    for flagged in ({'build':{**build,'engineVerified':True}}, {'build':build,'productionAccepted':True}):
        with pytest.raises(ValueError,match='acceptance flags'):
            content.register_build('fixture',1,flagged,lambda _:None)
        assert 'carlaContent' not in registry.row
    read = content.register_build('fixture',1,{'build':build},lambda _:None)
    assert read['content']['buildEvidenceSha256']==_authority.digest(build)
    assert AssetContent(registry).get('fixture',1)==read
    native = {'schemaVersion':'aw-hil.carla-native-qualification/1','assetRef':reference,
        'packSha256':pack['archiveSha256'],'blueprintIds':pack['blueprintIds'],'passed':True,
        'steps':['version','mount','blueprints','spawn','control','readback','cleanup'],'notes':'结构存储夹具'}
    native['evidenceSha256']=_authority.digest(native)
    # The structural store is not quality/native evidence; this only checks
    # byte durability and immutable replacement semantics.
    read = content.register_native('fixture',1,native,lambda _:None)
    assert AssetContent(registry).get('fixture',1)==read
    assert content.evidence.fetch(native['evidenceSha256'])=={k:v for k,v in native.items() if k!='evidenceSha256'}
    assert content.register_native('fixture',1,native,lambda _:None)==read
    assert registry.row['config']==authored_config
    assert registry.row['engineAssetBinding']['blueprintId']=='vehicle.fixture.car'
    changed = {**native,'notes':'different receipt'};changed.pop('evidenceSha256')
    changed['evidenceSha256']=_authority.digest(changed)
    with pytest.raises(ValueError,match='immutable native qualification'):
        content.register_native('fixture',1,changed,lambda _:None)
    assert AssetContent(registry).get('fixture',1)==read


def test_pre_native_candidate_can_read_back_build_without_mutating_its_blueprint_or_passing_native_gate():
    validator = __import__(_name+'.actor_assets',fromlist=['validate_carla_content']).validate_carla_content
    config = {'assetId':'candidate','version':1,'source':{'sha256':'a'*64},'blueprintId':None}
    build = {'assetRef':{'assetId':'candidate','version':1,'sourceSha256':'a'*64,'packageSha256':'b'*64},
        'pack':{'targetCarlaVersion':'1.0','targetPlatform':'Win64','baseRelease':'carla-1.0-Win64',
            'manifestSha256':'c'*64,'archiveSha256':'d'*64,'blueprintIds':['vehicle.fixture.generated']}}
    content = {'build':build,'buildEvidenceSha256':_authority.digest(build),'native':None,
        'engineVerified':False,'productionAccepted':False}
    assert validator(content,config,None,None)==content
    assert config['blueprintId'] is None
    with pytest.raises(ValueError): validator({**content,'engineVerified':True},config,None,None)
    with pytest.raises(ValueError): validator(content,{**config,'blueprintId':'vehicle.different.car'},None,None)
    native = {'schemaVersion':'aw-hil.carla-native-qualification/1','assetRef':build['assetRef'],
        'packSha256':build['pack']['archiveSha256'],'blueprintIds':build['pack']['blueprintIds'],'passed':True,
        'steps':['version','mount','blueprints','spawn','control','readback','cleanup']}
    proof_sha = _authority.digest(native)
    native.update(evidenceSha256=proof_sha,engineVerified=True,productionAccepted=False)
    binding = {'sourceSha256':'a'*64,'blueprintId':'vehicle.fixture.generated','targetCarlaVersion':'1.0',
        'reviewState':'approved','evidenceSha256':proof_sha}
    qualified = {**content,'native':native,'engineVerified':True}
    assert validator(qualified,config,binding,{'decision':'approved'})==qualified
    assert config['blueprintId'] is None
    with pytest.raises(ValueError):
        validator(qualified,config,{**binding,'blueprintId':'vehicle.other.car'},{'decision':'approved'})


def test_content_writes_require_the_current_revision_and_exact_published_reference(tmp_path):
    from app.modeling import ModelingStore, ModelingError
    from app.modeling_jobs import ModelingJobs
    store = ModelingStore(tmp_path)
    jobs = ModelingJobs(store, None)
    content = carla_content.ContentJobs(store, jobs, None)
    draft = {'revision': 6, 'assetRef': {'assetId': 'mdl-fixture', 'version': 1,
        'sourceSha256': 'a'*64, 'packageSha256': 'b'*64}}
    expected = {'expectedRevision': 6, 'expectedAsset': dict(draft['assetRef'])}
    content.validate_expected(draft, expected)
    for changed in ({}, {**expected, 'expectedRevision': 5}, {**expected, 'expectedRevision': True},
                    {**expected, 'expectedAsset': {**draft['assetRef'], 'packageSha256': 'c'*64}}):
        with pytest.raises(ModelingError): content.validate_expected(draft, changed)


def test_blocked_content_job_finishes_the_original_operation_without_reexecution(tmp_path):
    from app.modeling import ModelingStore
    from app.modeling_jobs import ModelingJobs
    store = ModelingStore(tmp_path)
    operations = ModelingJobs(store, None)
    content = carla_content.ContentJobs(store, operations, None)
    draft = {'id': 'mdl-fixture', 'revision': 6, 'assetRef': {'assetId': 'mdl-fixture', 'version': 1,
        'sourceSha256': 'a'*64, 'packageSha256': 'b'*64}}
    async def preflight(*_):
        return {}, {}, {}, {}, [], {'content': None}
    content.preflight = preflight
    async def run():
        first = await content.submit(draft, {}, 'maker', 'verify', 'same-original-operation')
        await asyncio.gather(*list(content.running.values()))
        op = operations.operation('maker', 'same-original-operation')
        assert op['status'] == 'FAILED' and op['result']['status'] == 'BLOCKED'
        replay = await content.submit(draft, {}, 'maker', 'verify', 'same-original-operation')
        assert replay['jobId'] == first['jobId'] and not content.running
        assert len(list((store.root/'content-jobs').glob('*/job.json'))) == 1
    asyncio.run(run())
