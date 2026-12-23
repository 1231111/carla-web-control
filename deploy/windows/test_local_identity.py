"""Real Windows DPAPI/ACL tests use disposable directories, never real identity files."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

from deploy.windows import local_identity as identity

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows native DPAPI and ACL')


def test_provision_is_protected_current_user_sealed_and_stable_across_loads(tmp_path, capsys):
    path = tmp_path / 'credentials/admin.dpapi'
    identity.provision(path)
    identity.verify_acl(path.parent, directory=True)
    identity.verify_acl(path)
    document = identity._read(path)
    token = document['credential']
    assert len(token) >= 43 and identity.TOKEN.fullmatch(token)
    sealed = path.read_bytes()
    assert token.encode() not in sealed
    policy = identity.policy_overrides({}, path)
    assert json.loads(policy['AW_HIL_RUN_IDENTITIES']) == {'admin': {
        'role': 'operator', 'sha256': hashlib.sha256(token.encode()).hexdigest()}}
    assert token not in repr(policy)
    assert identity.policy_overrides({}, path) == policy
    with pytest.raises(RuntimeError, match='already exists'):
        identity.provision(path)
    assert path.read_bytes() == sealed
    captured = capsys.readouterr()
    assert token not in captured.out and token not in captured.err


def test_explicit_policy_including_empty_wins_and_absent_file_does_not_create(tmp_path):
    missing = tmp_path / 'missing/admin.dpapi'
    assert identity.policy_overrides({}, missing) == {}
    assert not missing.parent.exists()
    with patch.object(identity, '_read', side_effect=AssertionError('must not load')):
        assert identity.policy_overrides({'AW_HIL_RUN_IDENTITIES': 'existing-policy'}, missing) == {}
        assert identity.policy_overrides({'AW_HIL_RUN_IDENTITIES': ''}, missing) == {}


def test_explicit_password_rotation_is_sealed_and_invalidates_previous_digest(tmp_path, capsys):
    path = tmp_path / 'credentials/admin.dpapi'
    identity.provision(path)
    old_policy = identity.policy_overrides({}, path)
    identity.set_password('local-test-password', path)
    assert identity._read(path)['credential'] == 'local-test-password'
    assert b'local-test-password' not in path.read_bytes()
    identity.verify_acl(path)
    policy = identity.policy_overrides({}, path)
    assert policy != old_policy
    assert json.loads(policy['AW_HIL_RUN_IDENTITIES'])['admin']['sha256'] == hashlib.sha256(b'local-test-password').hexdigest()
    before = path.read_bytes()
    for value in ('', 'contains space', 'x' * 129, None):
        with pytest.raises(ValueError):
            identity.set_password(value, path)
        assert path.read_bytes() == before
    captured = capsys.readouterr()
    assert 'local-test-password' not in captured.out + captured.err


def test_password_cli_requires_confirmation_without_printing_it(tmp_path, monkeypatch, capsys):
    path = tmp_path / 'credentials/admin.dpapi'
    identity.provision(path)
    before = path.read_bytes()
    monkeypatch.setattr(identity, 'credential_path', lambda: path)
    with patch.object(identity.getpass, 'getpass', side_effect=['fixture-password', 'different']):
        assert identity.main(['set-password']) == 1
    assert path.read_bytes() == before
    with patch.object(identity.getpass, 'getpass', side_effect=['fixture-password'] * 2):
        assert identity.main(['set-password']) == 0
    assert identity._read(path)['credential'] == 'fixture-password'
    captured = capsys.readouterr()
    assert 'fixture-password' not in captured.out + captured.err


def test_damaged_or_unrestricted_file_is_not_reset_or_silently_ignored(tmp_path):
    path = tmp_path / 'credentials/admin.dpapi'
    identity.provision(path)
    original = path.read_bytes()
    path.write_bytes(original[:-10] + b'corruption')
    with pytest.raises(RuntimeError):
        identity.policy_overrides({}, path)
    assert path.read_bytes() != original
    path.write_bytes(original)
    tool = Path(os.environ['SystemRoot']) / 'System32/icacls.exe'
    result = subprocess.run([str(tool), str(path), '/grant', '*S-1-1-0:(R)'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode == 0
    try:
        with pytest.raises(RuntimeError, match='ACL'):
            identity.policy_overrides({}, path)
    finally:
        identity.protect_acl(path)
    assert identity.policy_overrides({}, path)


def test_redirection_is_rejected_before_initialization(tmp_path):
    real = tmp_path / 'real'; real.mkdir()
    link = tmp_path / 'linked'
    tool = Path(os.environ['SystemRoot']) / 'System32/cmd.exe'
    result = subprocess.run([str(tool), '/c', 'mklink', '/J', str(link), str(real)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode == 0
    try:
        with pytest.raises(RuntimeError, match='reparse'):
            identity.provision(link / 'admin.dpapi')
        assert not (real / 'admin.dpapi').exists()
    finally:
        link.rmdir()


def test_cli_never_displays_secrets_or_copies_during_init_status(tmp_path, capsys):
    path = tmp_path / 'credentials/admin.dpapi'
    with patch.object(identity, 'credential_path', return_value=path), patch.object(identity, 'copy_credential') as copy:
        assert identity.main(['init']) == 0
        assert identity.main(['status']) == 0
        copy.assert_not_called()
        token = identity._read(path)['credential']
        assert identity.main(['copy']) == 0
        copy.assert_called_once_with(path)
        assert identity.main(['init']) == 1
    captured = capsys.readouterr()
    assert token not in captured.out and token not in captured.err


def test_launcher_injects_digest_only_and_leaves_existing_policy_priority(tmp_path):
    path = tmp_path / 'credentials/admin.dpapi'
    identity.provision(path)
    policy = identity.policy_overrides({}, path)
    spec = importlib.util.spec_from_file_location('isolated_platform_services', Path(__file__).with_name('platform_services.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    with patch.object(identity, 'policy_overrides', return_value=policy), patch.dict(sys.modules, local_identity=identity):
        command, cwd, environment = module.management_spec(Path('repo'), Path('python.exe'), 'carla', 'test-execution-key' * 3)
    assert environment['AW_HIL_RUN_IDENTITIES'] == policy['AW_HIL_RUN_IDENTITIES']
    token = identity._read(path)['credential']
    assert token not in repr(command) + repr(environment)
    assert '--workers' in command and command[-1] == '1'
