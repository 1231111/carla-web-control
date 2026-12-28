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


OPERATOR_ID = 'a876568c-812c-4c34-8090-3dcced896fe7'
VIEWER_ID = 'ce45f9db-8f52-4d8a-a526-71f00b8459d8'


def existing_user(tmp_path, monkeypatch, user_id=OPERATOR_ID, role='operator'):
    directory = tmp_path / 'management'
    users = directory / 'users'
    users.mkdir(parents=True, exist_ok=True)
    path = users / (user_id + '.json')
    path.write_text(json.dumps({'format': 'aw-hil-management-file', 'formatVersion': 1, 'kind': 'users',
        'record': {'id': user_id, 'name': 'Private identity test', 'role': role}}), encoding='utf8')
    monkeypatch.setenv('AW_HIL_MANAGEMENT_DIR', str(directory))
    return directory, path


def test_supplemental_identity_merges_digest_and_preserves_original_admin_bytes(tmp_path, monkeypatch, capsys):
    management, _ = existing_user(tmp_path, monkeypatch)
    admin = tmp_path / 'credentials/platform-admin.dpapi'
    identity.provision(admin)
    before = admin.read_bytes()
    supplemental = admin.with_name('platform-users.dpapi')
    assert identity.provision_user(OPERATOR_ID, path=supplemental) == supplemental
    secret = identity.read_user(OPERATOR_ID, supplemental)
    assert len(secret) >= 43 and identity.TOKEN.fullmatch(secret)
    assert secret.encode() not in supplemental.read_bytes()
    identity.verify_acl(supplemental); identity.verify_acl(supplemental.parent, directory=True)
    environment = {'AW_HIL_MANAGEMENT_DIR': str(management)}
    policy = identity.policy_overrides(environment, admin)
    assert json.loads(policy['AW_HIL_RUN_IDENTITIES']) == {
        'admin': {'role': 'operator', 'sha256': hashlib.sha256(identity._read(admin)['credential'].encode()).hexdigest()},
        OPERATOR_ID: {'role': 'operator', 'sha256': hashlib.sha256(secret.encode()).hexdigest()}}
    assert admin.read_bytes() == before
    assert secret not in repr(policy)
    assert secret not in capsys.readouterr().out
    original = supplemental.read_bytes()
    with pytest.raises(RuntimeError, match='already exists'):
        identity.provision_user(OPERATOR_ID, credential='replacement', path=supplemental)
    assert supplemental.read_bytes() == original and admin.read_bytes() == before


def test_supplemental_append_retains_prior_secret_and_role_and_rejects_reuse(tmp_path, monkeypatch):
    management, _ = existing_user(tmp_path, monkeypatch)
    existing_user(tmp_path, monkeypatch, VIEWER_ID, 'viewer')
    path = tmp_path / 'credentials/platform-users.dpapi'
    identity.provision_user(OPERATOR_ID, credential='fixture-operator-secret', path=path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match='already assigned'):
        identity.provision_user(VIEWER_ID, role='viewer', credential='fixture-operator-secret', path=path)
    assert path.read_bytes() == before
    identity.provision_user(VIEWER_ID, role='viewer', credential='fixture-viewer-secret', path=path)
    assert identity.read_user(OPERATOR_ID, path) == 'fixture-operator-secret'
    assert identity.read_user(VIEWER_ID, path) == 'fixture-viewer-secret'
    policy = json.loads(identity.policy_overrides({'AW_HIL_MANAGEMENT_DIR': str(management)}, path.with_name('absent-admin.dpapi'))['AW_HIL_RUN_IDENTITIES'])
    assert set(policy) == {OPERATOR_ID, VIEWER_ID} and policy[VIEWER_ID]['role'] == 'viewer'
    with pytest.raises(RuntimeError, match='No protected credential'):
        identity.read_user('unknown-user', path)


@pytest.mark.parametrize('user_id,role', [('admin', 'operator'), ('ADMIN', 'viewer'), ('../user', 'operator'),
    ('missing', 'operator'), (OPERATOR_ID, 'admin'), (OPERATOR_ID, 'viewer'), (OPERATOR_ID, [])])
def test_supplemental_invalid_or_missing_user_and_role_rejected_before_credential_write(tmp_path, monkeypatch, user_id, role):
    existing_user(tmp_path, monkeypatch)
    path = tmp_path / 'not-created/platform-users.dpapi'
    with pytest.raises((ValueError, RuntimeError)):
        identity.provision_user(user_id, role=role, path=path)
    assert not path.parent.exists()


@pytest.mark.parametrize('credential', ['', 'with space', 'x' * 129, 123])
def test_supplemental_invalid_credential_does_not_create_or_modify_file(tmp_path, monkeypatch, credential):
    existing_user(tmp_path, monkeypatch)
    path = tmp_path / 'not-created/platform-users.dpapi'
    with pytest.raises(ValueError):
        identity.provision_user(OPERATOR_ID, credential=credential, path=path)
    assert not path.parent.exists()


def test_supplemental_corruption_and_acl_failure_are_not_reset_or_ignored(tmp_path, monkeypatch):
    management, _ = existing_user(tmp_path, monkeypatch)
    existing_user(tmp_path, monkeypatch, VIEWER_ID, 'viewer')
    path = tmp_path / 'credentials/platform-users.dpapi'
    identity.provision_user(OPERATOR_ID, path=path)
    original = path.read_bytes()
    path.write_bytes(original[:-12] + b'corruption')
    damaged = path.read_bytes()
    for operation in (lambda: identity.read_user(OPERATOR_ID, path),
                      lambda: identity.policy_overrides({'AW_HIL_MANAGEMENT_DIR': str(management)}, path.with_name('missing.dpapi')),
                      lambda: identity.provision_user(VIEWER_ID, role='viewer', path=path)):
        with pytest.raises(RuntimeError): operation()
        assert path.read_bytes() == damaged
    path.write_bytes(original)
    with patch.object(identity, 'verify_acl', side_effect=RuntimeError('fixture ACL denied')):
        with pytest.raises(RuntimeError, match='ACL'): identity.read_user(OPERATOR_ID, path)
        with pytest.raises(RuntimeError, match='ACL'):
            identity.policy_overrides({'AW_HIL_MANAGEMENT_DIR': str(management)}, path.with_name('missing.dpapi'))
    assert path.read_bytes() == original


@pytest.mark.parametrize('change', ['missing', 'role'])
def test_supplemental_existing_user_removed_or_role_changed_fails_closed(tmp_path, monkeypatch, change):
    management, user = existing_user(tmp_path, monkeypatch)
    path = tmp_path / 'credentials/platform-users.dpapi'
    identity.provision_user(OPERATOR_ID, path=path)
    before = path.read_bytes()
    if change == 'missing': user.unlink()
    else:
        document = json.loads(user.read_text()); document['record']['role'] = 'viewer'
        user.write_text(json.dumps(document))
    with pytest.raises(RuntimeError): identity.read_user(OPERATOR_ID, path)
    with pytest.raises(RuntimeError):
        identity.policy_overrides({'AW_HIL_MANAGEMENT_DIR': str(management)}, path.with_name('absent.dpapi'))
    assert path.read_bytes() == before


def test_supplemental_update_lock_and_failed_publish_keep_original_file(tmp_path, monkeypatch):
    existing_user(tmp_path, monkeypatch)
    existing_user(tmp_path, monkeypatch, VIEWER_ID, 'viewer')
    path = tmp_path / 'credentials/platform-users.dpapi'
    identity.provision_user(OPERATOR_ID, path=path)
    before = path.read_bytes()
    lock = path.with_name(path.name + '.lock'); lock.write_bytes(b'fixture-owned-lock')
    with pytest.raises(RuntimeError, match='locked'):
        identity.provision_user(VIEWER_ID, role='viewer', path=path)
    assert path.read_bytes() == before and lock.read_bytes() == b'fixture-owned-lock'
    lock.unlink()
    with patch.object(identity.os, 'replace', side_effect=OSError('fixture publication denied')):
        with pytest.raises(OSError): identity.provision_user(VIEWER_ID, role='viewer', path=path)
    assert path.read_bytes() == before and not lock.exists()
    assert sorted(item.name for item in path.parent.iterdir()) == ['platform-users.dpapi']


def test_supplemental_policy_override_wins_without_loading_any_local_identity(tmp_path):
    with patch.object(identity, '_read', side_effect=AssertionError('admin must not load')), \
         patch.object(identity, '_read_users', side_effect=AssertionError('supplemental must not load')):
        for policy in ('', 'explicit-policy'):
            assert identity.policy_overrides({'AW_HIL_RUN_IDENTITIES': policy}, tmp_path / 'admin', tmp_path / 'users') == {}


@pytest.mark.parametrize('change', ['schema', 'admin', 'role', 'empty-users', 'unknown-field', 'duplicate-credential'])
def test_supplemental_invalid_sealed_schema_fails_closed_without_rewriting(tmp_path, monkeypatch, change):
    management, _ = existing_user(tmp_path, monkeypatch)
    existing_user(tmp_path, monkeypatch, VIEWER_ID, 'viewer')
    path = tmp_path / 'credentials/platform-users.dpapi'
    identity.provision_user(OPERATOR_ID, path=path)
    document = identity._read_users(path)
    if change == 'schema': document['schemaVersion'] = 'aw-hil.local-users/0'
    elif change == 'admin': document['users']['admin'] = document['users'].pop(OPERATOR_ID)
    elif change == 'role': document['users'][OPERATOR_ID]['role'] = 'admin'
    elif change == 'empty-users': document['users'] = {}
    elif change == 'unknown-field': document['unprotected'] = True
    else: document['users'][VIEWER_ID] = {**document['users'][OPERATOR_ID], 'role': 'viewer'}
    path.write_bytes(identity.USER_MAGIC + identity._dpapi(json.dumps(document).encode()))
    before = path.read_bytes()
    with pytest.raises(RuntimeError): identity.read_user(OPERATOR_ID, path)
    with pytest.raises(RuntimeError):
        identity.policy_overrides({'AW_HIL_MANAGEMENT_DIR': str(management)}, path.with_name('absent.dpapi'))
    assert path.read_bytes() == before


def test_supplemental_does_not_replace_admin_file_or_reuse_its_credential(tmp_path, monkeypatch):
    existing_user(tmp_path, monkeypatch)
    admin = tmp_path / 'credentials/platform-admin.dpapi'
    identity.provision(admin)
    before = admin.read_bytes()
    with pytest.raises(ValueError, match='admin credential file'):
        identity.provision_user(OPERATOR_ID, path=admin)
    with pytest.raises(ValueError, match='already assigned'):
        identity.provision_user(OPERATOR_ID, credential=identity._read(admin)['credential'],
                                path=admin.with_name('platform-users.dpapi'))
    assert admin.read_bytes() == before
    assert not admin.with_name('platform-users.dpapi').exists()


def test_supplemental_redirected_path_is_rejected_before_publish(tmp_path, monkeypatch):
    existing_user(tmp_path, monkeypatch)
    path = tmp_path / 'credentials/platform-users.dpapi'
    with patch.object(identity, '_not_redirected', side_effect=RuntimeError('fixture reparse denied')):
        with pytest.raises(RuntimeError, match='reparse'):
            identity.provision_user(OPERATOR_ID, path=path)
        with pytest.raises(RuntimeError, match='reparse'):
            identity.policy_overrides({}, tmp_path / 'absent.dpapi', path)
    assert not path.exists()


def test_supplemental_generic_policy_authenticates_operator_as_operator_without_admin_access(tmp_path, monkeypatch):
    from modules.platform.modules.system.domain.run_access import authenticate
    from starlette.datastructures import Headers

    management, _ = existing_user(tmp_path, monkeypatch)
    path = tmp_path / 'credentials/platform-users.dpapi'
    identity.provision_user(OPERATOR_ID, path=path)
    secret = identity.read_user(OPERATOR_ID, path)
    policy = identity.policy_overrides({'AW_HIL_MANAGEMENT_DIR': str(management)}, path.with_name('absent.dpapi'))
    with patch.dict(os.environ, policy):
        principal = authenticate(Headers({'X-AW-User': OPERATOR_ID, 'Authorization': 'Bearer ' + secret}),
                                 {OPERATOR_ID: {'id': OPERATOR_ID, 'name': 'private user', 'role': 'operator'}})
    assert principal == {'id': OPERATOR_ID, 'name': 'private user', 'role': 'operator'}
    assert 'credential' not in principal and secret not in repr(policy)
