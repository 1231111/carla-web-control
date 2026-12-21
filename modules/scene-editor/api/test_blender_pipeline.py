import os
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import zipfile
import pytest
from app import blender_pipeline as pipeline
from app.blender_pipeline import BlenderUnavailable, export, register_candidate
from test_asset_routes import RAW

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


@pytest.mark.parametrize('mode', ['cancel', 'timeout', 'crash', 'stop-error'])
def test_real_fault_worker_is_reaped_and_slot_is_reusable(monkeypatch, tmp_path, mode):
    source = fault_worker(monkeypatch, tmp_path, 'raise SystemExit(3)' if mode == 'crash' else 'import time\ntime.sleep(120)')
    processes = []; spawn = subprocess.Popen
    def capture(*args, **kwargs):
        process = spawn(*args, **kwargs); processes.append(process); return process
    monkeypatch.setattr(pipeline.subprocess, 'Popen', capture)
    cancelled = threading.Event()
    if mode in ('cancel', 'stop-error'): cancelled.set()
    if mode == 'timeout': monkeypatch.setattr(pipeline, 'TIMEOUT_S', .01)
    if mode == 'stop-error':
        stop = pipeline._stop_tree
        def error_after_reap(process): stop(process); raise RuntimeError('injected cleanup failure after reap')
        monkeypatch.setattr(pipeline, '_stop_tree', error_after_reap)
    with pytest.raises((RuntimeError, TimeoutError)):
        export('vehicle', str(source), str(tmp_path / 'out.glb'), str(tmp_path / 'report.json'), cancelled=cancelled)
    assert processes and all(process.poll() is not None for process in processes)
    assert_slot_available()


def test_tree_stop_error_still_reaps_the_parent_and_reports_uncertainty(monkeypatch):
    process = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(120)'], start_new_session=os.name != 'nt')
    try:
        if os.name == 'nt':
            monkeypatch.setattr(pipeline.subprocess, 'run', lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired('taskkill', 10)))
        else:
            monkeypatch.setattr(pipeline.os, 'killpg', lambda *a: (_ for _ in ()).throw(OSError('injected kill failure')))
        with pytest.raises(RuntimeError, match='未获系统确认'): pipeline._stop_tree(process)
        assert process.poll() is not None
    finally:
        if process.poll() is None: process.kill(); process.wait(timeout=5)
