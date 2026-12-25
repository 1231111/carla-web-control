"""Readiness fixtures are software protocol tests, never real Blender proof."""
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import threading
from unittest.mock import AsyncMock

import pytest
from app import blender_pipeline as pipeline


@pytest.fixture(autouse=True)
def isolated_quota(monkeypatch):
    monkeypatch.setattr(pipeline, '_SLOT', threading.BoundedSemaphore(1))


def installation(monkeypatch, tmp_path):
    executable = tmp_path / 'fixture-blender.exe'
    executable.write_bytes(b'non-executable Blender admission fixture')
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    lock = {'version': pipeline.LOCKED_VERSION, 'build': pipeline.LOCKED_BUILD,
            'platform': 'Windows x64', 'executableSha256': digest}
    (tmp_path / 'blender-lock.json').write_text(json.dumps(lock))
    monkeypatch.setattr(pipeline, 'TOOLS', tmp_path)
    monkeypatch.setattr(pipeline, 'LOCKED_EXECUTABLE_SHA256', digest)
    monkeypatch.setenv('SCENE_EDITOR_BLENDER', str(executable))
    original = tempfile.mkdtemp
    monkeypatch.setattr(pipeline.tempfile, 'mkdtemp', lambda **kwargs: original(dir=tmp_path, **kwargs))
    return executable, lock


def probe_result(**changes):
    return {'status': 'ran', 'exitCode': 0, 'cleanupConfirmed': True, 'durationMs': 1,
            'stdout': 'Blender 4.5.18 LTS\n\tbuild hash: 4b433dc91dcc\n\tbuild platform: Windows\n\tbuild type: Release\n',
            'stderr': '', **changes}


def test_unconfigured_tool_never_spawns_or_claims_ready(monkeypatch):
    monkeypatch.delenv('SCENE_EDITOR_BLENDER', raising=False)
    spawn = AsyncMock(); monkeypatch.setattr(pipeline, 'run_process', spawn)
    result = asyncio.run(pipeline.blender_status())
    assert result['status'] == 'unavailable' and 'SCENE_EDITOR_BLENDER' in result['detail']
    assert result['cleanupConfirmed'] is True
    spawn.assert_not_awaited()


@pytest.mark.parametrize('mode', ['bytes', 'version', 'build', 'hash', 'platform'])
def test_byte_and_fixed_lock_identity_are_required_before_probe(monkeypatch, tmp_path, mode):
    executable, lock = installation(monkeypatch, tmp_path)
    if mode == 'bytes': executable.write_bytes(b'changed installation')
    else:
        lock[{'hash': 'executableSha256'}.get(mode, mode)] = 'unlocked'
        (tmp_path / 'blender-lock.json').write_text(json.dumps(lock))
    spawn = AsyncMock(); monkeypatch.setattr(pipeline, 'run_process', spawn)
    result = asyncio.run(pipeline.blender_status())
    assert result['status'] == 'unavailable' and result['cleanupConfirmed'] is True
    spawn.assert_not_awaited()


@pytest.mark.parametrize('content', [b'{', b'{"version":"4.5.18 LTS","version":"other"}', b'[]'])
def test_unreadable_or_ambiguous_lock_is_explicitly_unavailable(monkeypatch, tmp_path, content):
    installation(monkeypatch, tmp_path)
    (tmp_path / 'blender-lock.json').write_bytes(content)
    spawn = AsyncMock(); monkeypatch.setattr(pipeline, 'run_process', spawn)
    result = asyncio.run(pipeline.blender_status())
    assert result['status'] == 'unavailable' and result['cleanupConfirmed'] is True
    assert pipeline._SLOT.acquire(blocking=False)
    spawn.assert_not_awaited()


def test_ready_runs_fixed_version_probe_with_isolated_cwd_and_bounded_streams(monkeypatch, tmp_path):
    executable, _ = installation(monkeypatch, tmp_path)
    spawn = AsyncMock(return_value=probe_result()); monkeypatch.setattr(pipeline, 'run_process', spawn)
    result = asyncio.run(pipeline.blender_status())
    assert result['status'] == 'ready' and result['version'] == '4.5.18 LTS' and result['build'] == '4b433dc91dcc'
    args, kwargs = spawn.await_args
    assert args[0] == [str(executable), '--version']
    assert kwargs['timeout'] == 5 and kwargs['max_output'] == 64 * 1024
    assert Path(kwargs['cwd']).parent == tmp_path and not Path(kwargs['cwd']).exists()
    assert 'PYTHONPATH' not in kwargs['env']
    assert pipeline._SLOT.acquire(blocking=False)


@pytest.mark.parametrize('changes', [
    {'stdout': 'Blender 4.5.18 LTS\n'}, {'stdout': probe_result()['stdout'].replace('4b433dc91dcc', 'different')},
    {'stdout': probe_result()['stdout'].replace('Windows', 'Linux')},
    {'stdout': probe_result()['stdout'] + 'Blender 4.5.18 LTS\n'},
    {'exitCode': 1}, {'status': 'timeout'}, {'status': 'cancelled'}, {'status': 'output-limit'},
])
def test_exit_zero_alone_or_unmatched_probe_cannot_report_ready(monkeypatch, tmp_path, changes):
    installation(monkeypatch, tmp_path)
    monkeypatch.setattr(pipeline, 'run_process', AsyncMock(return_value=probe_result(**changes)))
    result = asyncio.run(pipeline.blender_status())
    assert result['status'] == 'unavailable' and result['cleanupConfirmed'] is True
    assert pipeline._SLOT.acquire(blocking=False)


def test_probe_cleanup_unknown_retains_directory_and_blocks_further_probe(monkeypatch, tmp_path):
    installation(monkeypatch, tmp_path)
    spawn = AsyncMock(return_value=probe_result(cleanupConfirmed=False))
    monkeypatch.setattr(pipeline, 'run_process', spawn)
    result = asyncio.run(pipeline.blender_status())
    retained = Path(result['preservedArtifactDirectory'])
    assert result['status'] == 'unavailable' and result['cleanupConfirmed'] is False and retained.is_dir()
    assert asyncio.run(pipeline.blender_status())['status'] == 'busy'
    assert spawn.await_count == 1 and not pipeline._SLOT.acquire(blocking=False)
    # This fixture never created a process; removing it is test-only cleanup.
    shutil.rmtree(retained)


def test_active_job_prevents_even_a_second_version_probe(monkeypatch):
    assert pipeline._SLOT.acquire(blocking=False)
    spawn = AsyncMock(); monkeypatch.setattr(pipeline, 'run_process', spawn)
    assert asyncio.run(pipeline.blender_status())['status'] == 'busy'
    spawn.assert_not_awaited()
