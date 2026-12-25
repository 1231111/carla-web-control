import os
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import zipfile
import pytest
from app import blender_pipeline as pipeline
from app import tool_process
from app.blender_pipeline import BlenderUnavailable, export, register_candidate
from test_asset_routes import RAW


@pytest.fixture(autouse=True)
def isolated_blender_quota(monkeypatch):
    # Cleanup-unknown tests deliberately retain their application-owned quota.
    monkeypatch.setattr(pipeline, '_SLOT', threading.BoundedSemaphore(1))

def test_missing_blender_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv('SCENE_EDITOR_BLENDER', str(tmp_path/'missing-blender.exe'))
    from test_asset_routes import RAW
    (tmp_path/'car.glb').write_bytes(RAW)
    with pytest.raises(BlenderUnavailable, match='Blender'):
        export('vehicle', str(tmp_path/'car.glb'), str(tmp_path/'out.glb'), str(tmp_path/'report.json'))


def test_missing_source_is_reported_after_tool_is_present(monkeypatch, tmp_path):
    blender = os.environ.get('SCENE_EDITOR_BLENDER')
    if not blender:
        monkeypatch.setenv('SCENE_EDITOR_BLENDER', str(tmp_path/'blender.exe'))
    # A configured executable is deliberately not replaced by a fake process.
    source = tmp_path / 'missing.glb'
    with pytest.raises((BlenderUnavailable, ValueError, FileNotFoundError)):
        export('vehicle', str(source), str(tmp_path/'out.glb'), str(tmp_path/'report.json'))


def test_registration_requires_trusted_identity(tmp_path):
    with pytest.raises(ValueError, match='可信用户'):
        register_candidate(str(tmp_path / 'missing.glb'), {}, platform_url='http://127.0.0.1:1', user='')


def package_fixture(root, *, kind='traffic-light'):
    """Protocol fixtures only; the FBX marker never claims real Blender validity."""
    root.mkdir(parents=True, exist_ok=True)
    tools = root / 'tools'; tools.mkdir(exist_ok=True)
    source = root / 'source.glb'; source.write_bytes(RAW)
    profile = root / 'profile.json'
    profile_doc = {'schemaVersion': 'aw-hil.blender-profile/1', 'kind': kind,
                   'sourceSha256': hashlib.sha256(RAW).hexdigest(), 'mapping': {},
                   'license': {'name': 'CC0 协议夹具', 'reference': 'https://example.invalid/license'}}
    profile.write_text(json.dumps(profile_doc), encoding='utf-8')
    lock = {'version': 'protocol-fixture', 'executableSha256': 'e' * 64}
    (tools / 'blender-lock.json').write_text(json.dumps(lock), encoding='utf-8')
    output, report = root / 'candidate.glb', root / 'report.json'
    output.write_bytes(RAW); output.with_suffix('.fbx').write_bytes(b'FBX protocol fixture, not a Blender acceptance sample')
    artifact = lambda path: {'fileName': path.name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size}
    common = {'kind': kind, 'status': 'passed', 'sourceSha256': profile_doc['sourceSha256'],
              'profileSha256': hashlib.sha256(profile.read_bytes()).hexdigest(), 'license': profile_doc['license'],
              'blender': lock['version'], 'outputSha256': artifact(output)['sha256'],
              'fbxSha256': artifact(output.with_suffix('.fbx'))['sha256'],
              'dimensions': {'lengthM': 1, 'widthM': 1, 'heightM': 3},
              'collision': {'shape': 'box', 'dimensions': {'lengthM': 1, 'widthM': 1, 'heightM': 3},
                            'center': {'x': 0, 'y': 0, 'z': 0}},
              'engineVerified': False, 'productionAccepted': False,
              'artifacts': {'preview': artifact(output), 'fbx': artifact(output.with_suffix('.fbx'))}}
    manifest = output.with_suffix('.manifest.json')
    manifest.write_text(json.dumps({**common, 'schemaVersion': 'aw-hil.blender-manifest/1',
                                   'materialBindings': [], 'glTFMaterials': {}}), encoding='utf-8')
    receipt = {**common, 'schemaVersion': 'aw-hil.blender-report/1', 'executableSha256': lock['executableSha256'],
               'artifacts': {**common['artifacts'], 'manifest': artifact(manifest)}}
    report.write_text(json.dumps(receipt), encoding='utf-8')
    return {'output': output, 'report': report, 'profile': profile, 'tools': tools,
            'kind': kind, 'source_sha256': profile_doc['sourceSha256'], 'source': source}


def validate(fixture):
    return pipeline.validate_package(fixture['output'], fixture['report'], kind=fixture['kind'],
                                     source_sha256=fixture['source_sha256'], profile=fixture['profile'])


def test_package_binds_manifest_report_profile_and_all_exact_files(monkeypatch, tmp_path):
    fixture = package_fixture(tmp_path); monkeypatch.setattr(pipeline, 'TOOLS', fixture['tools'])
    assert validate(fixture)['productionAccepted'] is False
    archive = tmp_path / 'candidate.zip'
    pipeline.package_candidate(fixture['output'], fixture['report'], archive, kind=fixture['kind'],
                                source_sha256=fixture['source_sha256'], profile=fixture['profile'])
    with zipfile.ZipFile(archive) as package:
        assert package.namelist() == ['candidate.glb', 'candidate.fbx', 'candidate.manifest.json', 'report.json']
        assert package.testzip() is None and package.read('candidate.glb') == RAW


@pytest.mark.parametrize('mode', ['missing-manifest', 'manifest-hash', 'artifact-bytes', 'artifact-name',
                                  'source', 'profile', 'manifest-contract', 'report-contract', 'kind',
                                  'executable', 'engine-claim', 'extra-artifact', 'empty-fbx', 'duplicate-json'])
def test_invalid_or_unbound_package_is_never_confirmed(monkeypatch, tmp_path, mode):
    fixture = package_fixture(tmp_path); monkeypatch.setattr(pipeline, 'TOOLS', fixture['tools'])
    report = fixture['report']; receipt = json.loads(report.read_bytes())
    if mode == 'missing-manifest': fixture['output'].with_suffix('.manifest.json').unlink()
    if mode == 'manifest-hash': fixture['output'].with_suffix('.manifest.json').write_bytes(b'{}')
    if mode == 'artifact-bytes': receipt['artifacts']['preview']['bytes'] += 1
    if mode == 'artifact-name': receipt['artifacts']['preview']['fileName'] = '../escape.glb'
    if mode == 'source': receipt['sourceSha256'] = '0' * 64
    if mode == 'profile': fixture['profile'].write_bytes(fixture['profile'].read_bytes() + b' ')
    if mode == 'manifest-contract':
        path = fixture['output'].with_suffix('.manifest.json'); value = json.loads(path.read_bytes())
        value['schemaVersion'] = 'other/1'; path.write_text(json.dumps(value), encoding='utf-8')
    if mode == 'report-contract': receipt['schemaVersion'] = 'other/1'
    if mode == 'kind': receipt['kind'] = 'vehicle'
    if mode == 'executable': receipt['executableSha256'] = '0' * 64
    if mode == 'engine-claim': receipt['engineVerified'] = 0
    if mode == 'extra-artifact': receipt['artifacts']['extra'] = receipt['artifacts']['preview']
    if mode == 'empty-fbx': fixture['output'].with_suffix('.fbx').write_bytes(b'')
    report.write_text(json.dumps(receipt), encoding='utf-8')
    if mode == 'duplicate-json': report.write_bytes(b'{"status":"passed","status":"failed"}')
    with pytest.raises(RuntimeError): validate(fixture)


def test_cancelled_packaging_leaves_no_partial_delivery(monkeypatch, tmp_path):
    fixture = package_fixture(tmp_path); monkeypatch.setattr(pipeline, 'TOOLS', fixture['tools'])
    archive = tmp_path / 'cancelled.zip'; cancelled = threading.Event(); cancelled.set()
    with pytest.raises(RuntimeError, match='取消'):
        pipeline.package_candidate(fixture['output'], fixture['report'], archive, kind=fixture['kind'],
                                    source_sha256=fixture['source_sha256'], profile=fixture['profile'], cancelled=cancelled)
    assert not archive.exists()


def test_package_uncompressed_aggregate_limit_matches_the_authoritative_store(monkeypatch, tmp_path):
    fixture = package_fixture(tmp_path); monkeypatch.setattr(pipeline, 'TOOLS', fixture['tools'])
    paths = [fixture['output'], fixture['output'].with_suffix('.fbx'),
             fixture['output'].with_suffix('.manifest.json'), fixture['report']]
    total = sum(path.stat().st_size for path in paths)
    monkeypatch.setattr(pipeline, 'MAX_ARTIFACT_BYTES', total)
    pipeline.package_candidate(fixture['output'], fixture['report'], tmp_path / 'boundary.zip',
                                kind=fixture['kind'], source_sha256=fixture['source_sha256'], profile=fixture['profile'])
    monkeypatch.setattr(pipeline, 'MAX_ARTIFACT_BYTES', total - 1)
    refused = tmp_path / 'aggregate-too-large.zip'
    with pytest.raises(RuntimeError, match='解压总量'):
        pipeline.package_candidate(fixture['output'], fixture['report'], refused, kind=fixture['kind'],
                                    source_sha256=fixture['source_sha256'], profile=fixture['profile'])
    assert not refused.exists()


def test_archive_corruption_is_detected_on_independent_reopen(monkeypatch, tmp_path):
    fixture = package_fixture(tmp_path); monkeypatch.setattr(pipeline, 'TOOLS', fixture['tools'])
    archive = tmp_path / 'corrupt.zip'; original_zip = pipeline.zipfile.ZipFile
    class CorruptingZip(original_zip):
        def close(self):
            writing = self.fp is not None and self.mode == 'x'
            super().close()
            if writing:
                with archive.open('r+b') as stream:
                    with original_zip(archive) as stored:
                        member = stored.getinfo('candidate.glb')
                        offset = member.header_offset + 30 + len(member.filename.encode()) + len(member.extra)
                    stream.seek(offset); byte = stream.read(1); stream.seek(offset); stream.write(bytes([byte[0] ^ 255]))
    monkeypatch.setattr(pipeline.zipfile, 'ZipFile', CorruptingZip)
    with pytest.raises((zipfile.BadZipFile, RuntimeError, OSError)):
        pipeline.package_candidate(fixture['output'], fixture['report'], archive, kind=fixture['kind'],
                                    source_sha256=fixture['source_sha256'], profile=fixture['profile'])
    assert not archive.exists()


def fault_worker(monkeypatch, tmp_path, script='import time\ntime.sleep(120)\n'):
    tools = tmp_path / 'worker-tools'; tools.mkdir()
    (tools / 'run.py').write_text(script, encoding='utf-8')
    profile = tmp_path / 'profile.json'; profile.write_bytes(b'{}')
    source = tmp_path / 'source.glb'; source.write_bytes(RAW)
    monkeypatch.setattr(pipeline, 'TOOLS', tools)
    monkeypatch.setattr(pipeline, 'blender_executable', lambda: Path(sys.executable))
    monkeypatch.setattr(pipeline, 'profile_path', lambda _: profile)
    async def probed(*args, **kwargs):
        return {'status': 'ready', 'version': pipeline.LOCKED_VERSION, 'build': pipeline.LOCKED_BUILD,
                'cleanupConfirmed': True, 'probe': {'status': 'ran'}}
    monkeypatch.setattr(pipeline, '_probe_owned', probed)
    return source


def assert_slot_available():
    assert pipeline._SLOT.acquire(blocking=False)
    pipeline._SLOT.release()


def test_output_directory_failure_never_leaks_the_execution_slot(monkeypatch, tmp_path):
    source = fault_worker(monkeypatch, tmp_path)
    target = tmp_path / 'blocked'; original = Path.mkdir
    def mkdir(path, *args, **kwargs):
        if path == target: raise OSError('disk full')
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'mkdir', mkdir)
    with pytest.raises(OSError): export('vehicle', str(source), str(target / 'out.glb'), str(target / 'report.json'))
    assert_slot_available()


@pytest.mark.parametrize('mode', ['cancel', 'timeout', 'crash'])
def test_real_fault_worker_is_reaped_and_slot_is_reusable(monkeypatch, tmp_path, mode):
    source = fault_worker(monkeypatch, tmp_path, 'raise SystemExit(3)' if mode == 'crash' else 'import time\ntime.sleep(120)')
    processes = []; spawn = subprocess.Popen
    def capture(*args, **kwargs):
        process = spawn(*args, **kwargs); processes.append(process); return process
    monkeypatch.setattr(tool_process.subprocess, 'Popen', capture)
    cancelled = threading.Event()
    if mode == 'cancel': cancelled.set()
    if mode == 'timeout': monkeypatch.setattr(pipeline, 'TIMEOUT_S', .1)
    with pytest.raises((RuntimeError, TimeoutError)):
        export('vehicle', str(source), str(tmp_path / 'out.glb'), str(tmp_path / 'report.json'), cancelled=cancelled)
    assert (processes or mode == 'cancel') and all(process.poll() is not None for process in processes)
    assert_slot_available()


def test_timeout_reaps_real_blender_wrapper_child_and_grandchild(monkeypatch, tmp_path):
    from test_tool_process import tree_script, assert_tree_gone
    command = tree_script(tmp_path)
    source = fault_worker(monkeypatch, tmp_path, Path(command[1]).read_text())
    monkeypatch.setattr(pipeline, 'TIMEOUT_S', 3)
    with pytest.raises(TimeoutError):
        export('vehicle', str(source), str(tmp_path / 'out.glb'), str(tmp_path / 'report.json'))
    assert_tree_gone(tmp_path)
    assert_slot_available()


@pytest.mark.parametrize('stream', [1, 2])
def test_blender_each_log_stream_is_bounded_and_killed(monkeypatch, tmp_path, stream):
    from test_tool_process import alive
    script = f"import os,time,pathlib\npathlib.Path('worker.pid').write_text(str(os.getpid()))\nos.write({stream},b'x'*600000)\ntime.sleep(60)\n"
    source = fault_worker(monkeypatch, tmp_path, script)
    with pytest.raises(RuntimeError, match='512 KiB'):
        export('vehicle', str(source), str(tmp_path / 'out.glb'), str(tmp_path / 'report.json'))
    assert not alive(int((tmp_path / 'worker.pid').read_text()))
    assert_slot_available()


def test_unknown_native_cleanup_preserves_quota_and_input(monkeypatch, tmp_path):
    source = fault_worker(monkeypatch, tmp_path)
    async def unknown(*args, **kwargs):
        return {'status': 'error', 'exitCode': None, 'stdout': '', 'stderr': '', 'cleanupConfirmed': False}
    monkeypatch.setattr(pipeline, 'run_process', unknown)
    with pytest.raises(pipeline.BlenderCleanupUnknown, match='清理未确认'):
        export('vehicle', str(source), str(tmp_path / 'out.glb'), str(tmp_path / 'report.json'))
    assert source.exists() and not pipeline._SLOT.acquire(blocking=False)


@pytest.mark.parametrize('phase', ['probe', 'execution'])
def test_lost_process_receipt_is_cleanup_unknown_and_never_frees_quota(monkeypatch, tmp_path, phase):
    source = fault_worker(monkeypatch, tmp_path)
    async def lost(*args, **kwargs): raise RuntimeError('Injected lost native receipt')
    monkeypatch.setattr(pipeline, '_probe_owned' if phase == 'probe' else 'run_process', lost)
    with pytest.raises(pipeline.BlenderCleanupUnknown, match='未交还清理回执'):
        export('vehicle', str(source), str(tmp_path / 'out.glb'), str(tmp_path / 'report.json'))
    assert source.exists() and not pipeline._SLOT.acquire(blocking=False)


def test_exit_zero_with_no_bound_report_is_not_success(monkeypatch, tmp_path):
    source = fault_worker(monkeypatch, tmp_path, 'print("zero is not validation")')
    with pytest.raises(RuntimeError, match='JSON 原件缺失'):
        export('vehicle', str(source), str(tmp_path / 'out.glb'), str(tmp_path / 'report.json'))
    assert_slot_available()


def protocol_export_worker(monkeypatch, tmp_path):
    fixture = package_fixture(tmp_path / 'protocol-template')
    output = tmp_path / 'delivery' / 'candidate.glb'
    report = output.parent / 'report.json'
    monkeypatch.setattr(pipeline, 'TOOLS', fixture['tools'])
    monkeypatch.setattr(pipeline, 'blender_executable', lambda: Path(sys.executable))
    monkeypatch.setattr(pipeline, 'profile_path', lambda _: fixture['profile'])
    async def probed(*args, **kwargs):
        return {'status': 'ready', 'cleanupConfirmed': True, 'detail': 'protocol fixture only'}
    async def make(*args, **kwargs):
        for path in (fixture['output'], fixture['output'].with_suffix('.fbx'),
                     fixture['output'].with_suffix('.manifest.json'), fixture['report']):
            shutil.copyfile(path, output.parent / path.name)
        return {'status': 'ran', 'exitCode': 0, 'cleanupConfirmed': True, 'durationMs': 1,
                'stdout': 'a' * 10000, 'stderr': 'protocol fixture only'}
    monkeypatch.setattr(pipeline, '_probe_owned', probed)
    monkeypatch.setattr(pipeline, 'run_process', make)
    return fixture, output, report


def test_verified_export_records_bounded_process_summary_and_repackages(monkeypatch, tmp_path):
    fixture, output, report = protocol_export_worker(monkeypatch, tmp_path)
    result = export(fixture['kind'], str(fixture['source']), str(output), str(report))
    summary = result['toolExecution']['process']
    assert summary['stdout'] == 'a' * 8192 and summary['stdoutTruncated'] is True
    assert summary['stdoutBytes'] == 10000 and summary['stdoutSha256'] == hashlib.sha256(b'a' * 10000).hexdigest()
    assert summary['cleanupConfirmed'] is True and result['engineVerified'] is False
    pipeline.package_candidate(output, report, output.with_suffix('.zip'), kind=fixture['kind'],
                                source_sha256=fixture['source_sha256'], profile=fixture['profile'])
    assert not report.with_suffix('.execution.json').exists()
    assert_slot_available()


def test_execution_evidence_staging_refuses_existing_file_without_deleting_it(monkeypatch, tmp_path):
    fixture, output, report = protocol_export_worker(monkeypatch, tmp_path)
    output.parent.mkdir()
    staged = report.with_suffix('.execution.json'); staged.write_bytes(b'previous-confirmed-evidence')
    with pytest.raises(FileExistsError):
        export(fixture['kind'], str(fixture['source']), str(output), str(report))
    assert staged.read_bytes() == b'previous-confirmed-evidence'
    assert_slot_available()


def test_cancellation_during_artifact_validation_never_returns_passed(monkeypatch, tmp_path):
    fixture, output, report = protocol_export_worker(monkeypatch, tmp_path)
    cancelled = threading.Event()
    validate_original = pipeline.validate_package
    def stop_during(*args, **kwargs):
        receipt = validate_original(*args, **kwargs)
        cancelled.set()
        return receipt
    monkeypatch.setattr(pipeline, 'validate_package', stop_during)
    with pytest.raises(RuntimeError, match='复验期间已取消'):
        export(fixture['kind'], str(fixture['source']), str(output), str(report), cancelled=cancelled)
    assert_slot_available()
