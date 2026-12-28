"""Real Windows ACL, OpenSSL chain and loopback TLS; disposable credentials only."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import threading

import pytest

from deploy.windows import local_exam_security as security


pytestmark = pytest.mark.skipif(os.name != 'nt', reason='native Windows protected local credentials')


@pytest.fixture(scope='module')
def bundle(tmp_path_factory):
    state=tmp_path_factory.mktemp('local-exam-security')
    paths=security.prepare(state)
    return state,paths


def snapshot(directory):
    return {p.name:(p.read_bytes(),p.stat().st_mtime_ns)for p in directory.iterdir()}


def test_real_credential_bundle_is_role_separated_acl_restricted_and_reused_without_output(bundle,capsys):
    state,paths=bundle;directory=Path(paths['directory']);before=snapshot(directory)
    assert security.prepare(state)==paths
    assert security.check(state)==paths
    assert security.prepare(state,readonly=True)==paths
    assert snapshot(directory)==before
    assert set(paths['servers'])=={'algorithm','archive','cloud','hil'}
    assert set(paths['clients'])=={'platform','simulation','algorithm','launcher','algorithmProbe'}
    tokens=[Path(p).read_bytes()for p in paths['tokenFiles'].values()]
    assert len(tokens)==11 and len(set(tokens))==11
    assert all(len(token)==64 for token in tokens)
    security.local_identity.verify_acl(directory,directory=True)
    for path in directory.iterdir():security.local_identity.verify_acl(path)
    output=capsys.readouterr()
    for token in tokens:
        assert token.decode()not in repr(paths)+output.out+output.err
    assert all(b'PRIVATE KEY'not in value.encode()for value in paths['tokenFiles'].values())


def test_readonly_missing_has_no_side_effect_and_checkout_location_is_forbidden(tmp_path):
    missing=tmp_path/'missing'
    for action in (security.check,lambda p:security.prepare(p,readonly=True)):
        with pytest.raises(security.SecurityError,match='not configured'):action(missing)
        assert not missing.exists()
    with pytest.raises(security.SecurityError,match='outside the source checkout'):
        security.prepare(security._REPO/'test-secret-forbidden')
    assert not (security._REPO/'test-secret-forbidden').exists()


def test_legacy_bundle_reports_missing_probe_identity_without_changing_credentials(bundle,tmp_path):
    state,paths=bundle;directory=Path(paths['directory']);manifest_path=directory/'manifest.json'
    manifest_bytes=manifest_path.read_bytes();manifest=json.loads(manifest_bytes)
    probe_files=('client-algorithmProbe.key','client-algorithmProbe.pem')
    try:
        # Reproduce a valid earlier layout, including its original file list.
        for name in probe_files:
            (directory/name).rename(tmp_path/name)
            del manifest['sha256'][name]
        manifest_path.write_text(json.dumps(manifest),encoding='utf8')
        before=snapshot(directory)
        for action in (security.check,security.prepare,lambda p:security.prepare(p,readonly=True)):
            with pytest.raises(security.SecurityError)as failure:action(state)
            message=str(failure.value)
            assert 'missing files: client-algorithmProbe.key, client-algorithmProbe.pem' in message
            assert 'unexpected entry count: 0; left unchanged' in message
            assert snapshot(directory)==before
    finally:
        for name in probe_files:
            if (tmp_path/name).exists():(tmp_path/name).rename(directory/name)
        manifest_path.write_bytes(manifest_bytes)
    assert security.check(state)==paths


def test_loopback_server_and_client_mutual_tls_use_real_new_certificates(bundle):
    _,paths=bundle
    server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version=ssl.TLSVersion.TLSv1_2
    server.load_cert_chain(**dict(certfile=paths['servers']['algorithm']['certFile'],keyfile=paths['servers']['algorithm']['keyFile']))
    server.load_verify_locations(paths['caFile']);server.verify_mode=ssl.CERT_REQUIRED
    listener=socket.socket();listener.settimeout(5);listener.bind(('127.0.0.1',0));listener.listen()
    errors=[];observed=[]
    def serve():
        try:
            conn,_=listener.accept()
            with server.wrap_socket(conn,server_side=True)as peer:
                peer.settimeout(5);observed.append(peer.getpeercert());assert peer.recv(4)==b'ping';peer.sendall(b'pong')
        except Exception as error:errors.append(type(error).__name__)
        finally:listener.close()
    thread=threading.Thread(target=serve,daemon=True);thread.start()
    client=ssl.create_default_context(cafile=paths['caFile'])
    client.load_cert_chain(paths['clients']['simulation']['certFile'],paths['clients']['simulation']['keyFile'])
    with socket.create_connection(('127.0.0.1',listener.getsockname()[1]),timeout=5)as raw:
        with client.wrap_socket(raw,server_hostname='localhost')as peer:
            assert ('DNS','localhost')in peer.getpeercert()['subjectAltName']
            assert ('IP Address','127.0.0.1')in peer.getpeercert()['subjectAltName']
            peer.sendall(b'ping');assert peer.recv(4)==b'pong'
    thread.join(5);assert not thread.is_alive()and not errors and len(observed)==1


def test_changed_token_incomplete_bundle_and_untrusted_acl_fail_without_rotation(bundle):
    state,paths=bundle;directory=Path(paths['directory']);token=Path(paths['tokenFiles']['shadow']);original=token.read_bytes()
    token.write_bytes(b'x'*64)
    try:
        for action in (security.check,security.prepare):
            with pytest.raises(security.SecurityError,match='changed'):action(state)
            assert token.read_bytes()==b'x'*64
    finally:token.write_bytes(original)
    extra=directory/'unexpected.txt';extra.write_bytes(b'not a credential')
    try:
        before=snapshot(directory)
        with pytest.raises(security.SecurityError,match='unexpected entry count: 1')as failure:security.prepare(state)
        assert extra.name not in str(failure.value)
        assert snapshot(directory)==before
    finally:extra.unlink()
    command=Path(os.environ['SystemRoot'])/'System32/icacls.exe'
    result=subprocess.run([str(command),str(token),'/grant','*S-1-1-0:(R)'],capture_output=True,
        timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode==0
    try:
        with pytest.raises(security.SecurityError):security.prepare(state)
        assert token.read_bytes()==original
    finally:security.local_identity.protect_acl(token)
    assert security.check(state)==paths


def test_expired_certificate_is_not_reissued_even_when_manifest_hash_is_consistent(bundle,tmp_path):
    state,paths=bundle;directory=Path(paths['directory']);manifest_path=directory/'manifest.json'
    cert=Path(paths['servers']['hil']['certFile']);original=cert.read_bytes();manifest_bytes=manifest_path.read_bytes()
    # Re-sign this isolated fixture certificate with the same test-created CA
    # but zero validity days.  This is real expiry verification, not a mock.
    output=tmp_path/'expired.pem'
    security._run(security._openssl(),['x509','-in',cert,'-CA',paths['caFile'],'-CAkey',directory/'ca.key',
        '-set_serial','0x123456','-days','0','-out',output],'isolated expiry fixture')
    cert.write_bytes(output.read_bytes())
    manifest=json.loads(manifest_bytes);manifest['sha256'][cert.name]=hashlib.sha256(cert.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest),encoding='utf8')
    try:
        expired=cert.read_bytes()
        for action in (security.check,security.prepare):
            with pytest.raises(security.SecurityError,match='expired'):action(state)
            assert cert.read_bytes()==expired
    finally:
        cert.write_bytes(original);manifest_path.write_bytes(manifest_bytes)
    assert security.check(state)==paths
