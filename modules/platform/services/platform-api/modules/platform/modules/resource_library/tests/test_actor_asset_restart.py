"""Two real uvicorn processes prove durable asset history and corrupt-ID fencing."""
from __future__ import annotations

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_actor_asset_restart.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from app.actor_assets import CONTRACT, asset_resource_id
from test_actor_assets import asset, glb


class AssetProcessRestartTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='awhil-asset-process-restart-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.process = None
        self.log = None
        self.starts = []
        self.addCleanup(self.stop_server)
        self.environment = dict(os.environ)
        directory_keys = {
            'AW_HIL_SCENARIO_DIR', 'AW_HIL_MANAGEMENT_DIR', 'AW_HIL_REPLAY_DIR',
            'AW_HIL_EVALUATION_DIR', 'AW_HIL_DATA_CENTER_DIR', 'AW_HIL_ACTOR_ASSET_DIR',
        }
        directory_keys.update(key for key in self.environment
                              if key.startswith('AW_HIL_') and key.endswith('DIR'))
        for key in directory_keys:
            path = self.root / key.lower()
            path.mkdir()
            self.environment[key] = str(path)
        self.environment['AW_HIL_ENABLE_GATEWAY_EXECUTION'] = '0'
        self.environment['PYTHONDONTWRITEBYTECODE'] = '1'
        self.environment['WEB_CONCURRENCY'] = '1'
        self.management = Path(self.environment['AW_HIL_MANAGEMENT_DIR'])
        self.originals = Path(self.environment['AW_HIL_ACTOR_ASSET_DIR'])

    def start_server(self):
        self.assertIsNone(self.process)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(('127.0.0.1', 0))
            self.port = probe.getsockname()[1]
        self.base = f'http://127.0.0.1:{self.port}'
        self.log_path = self.root / f'process-{len(self.starts) + 1}.log'
        self.log = self.log_path.open('wb')
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        self.process = subprocess.Popen(
            [sys.executable, '-B', '-m', 'uvicorn', 'app.main:app',
             '--host', '127.0.0.1', '--port', str(self.port), '--workers', '1',
             '--no-proxy-headers'], cwd=Path(_LEGACY_FILE).resolve().parent,
            env=self.environment, stdout=self.log, stderr=subprocess.STDOUT,
            creationflags=flags)
        self.starts.append({'pid': self.process.pid, 'port': self.port})
        deadline = time.monotonic() + 20
        last_error = None
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.fail('隔离平台进程提前退出：' + self.read_log())
            try:
                status, _, _ = self.request('GET', '/health', timeout=0.5)
                own_bind = f'Uvicorn running on http://127.0.0.1:{self.port}' in self.read_log()
                if status == 200 and own_bind:
                    self.assertIsNone(self.process.poll())
                    return
            except (OSError, urllib.error.URLError) as error:
                last_error = error
            # Poll an observed readiness condition; never assume a fixed boot delay.
            threading.Event().wait(0.05)
        self.fail(f'隔离平台未就绪：{last_error}\n{self.read_log()}')

    def read_log(self):
        if self.log:
            self.log.flush()
        return self.log_path.read_text(encoding='utf-8', errors='replace')

    def stop_server(self):
        if self.process is not None:
            process, self.process = self.process, None
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            self.assertIsNotNone(process.returncode, '测试平台子进程未被回收')
        if self.log:
            self.log.close()
            self.log = None

    def request(self, method, path, body=None, *, timeout=5, digest=None):
        headers = {'X-AW-User': 'admin'}
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        elif isinstance(body, bytes):
            headers['Content-Type'] = 'model/gltf-binary'
        if digest is not None:
            headers['X-Asset-Sha256'] = digest
        request = urllib.request.Request(self.base + path, data=body,
                                         headers=headers, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = response.read()
            if response.headers.get_content_type() == 'application/json':
                data = json.loads(data)
            return response.status, data, response.headers

    def upload(self, raw):
        digest = hashlib.sha256(raw).hexdigest()
        status, receipt, _ = self.request('POST', '/api/v1/resources/actor-assets/files', raw, digest=digest)
        self.assertEqual(200, status, receipt)
        self.assertEqual(CONTRACT, receipt['contract'])
        self.assertEqual({'sha256': digest, 'bytes': len(raw), 'storageVerified': True}, receipt['data'])
        return digest

    def read_version(self, asset_id, version, expected_raw):
        status, receipt, _ = self.request('GET', f'/api/v1/resources/actor-assets/{asset_id}?version={version}')
        self.assertEqual(200, status, receipt)
        self.assertEqual(CONTRACT, receipt['contract'])
        row = receipt['data']
        self.assertEqual(asset_id, row['assetId'])
        self.assertEqual(version, row['version'])
        self.assertEqual([1, 2], row['versionNumbers'])
        self.assertIs(row['available'], True)
        self.assertIsNone(row['availabilityError'])
        digest = hashlib.sha256(expected_raw).hexdigest()
        self.assertEqual(digest, row['source']['sha256'])
        fixed_url = f'/api/v1/resources/actor-assets/{asset_id}/versions/{version}/files/{digest}'
        self.assertEqual(fixed_url, row['originalUrl'])
        status, original, headers = self.request('GET', fixed_url)
        self.assertEqual(200, status)
        self.assertEqual(expected_raw, original)
        self.assertEqual(digest, hashlib.sha256(original).hexdigest())
        self.assertEqual(f'"{digest}"', headers['ETag'])
        self.assertEqual('model/gltf-binary', headers.get_content_type())
        self.assertEqual(expected_raw, (self.originals / f'{digest}.glb').read_bytes())
        return row

    def test_two_processes_preserve_versions_originals_and_corrupt_identity(self):
        valid_id, corrupt_id = 'restart-verified', 'restart-corrupt-reserved'
        raw_one = glb()
        raw_two = glb(binary=struct.pack('<9f', 0, 0, 0, 2, 0, 0, 0, 2, 1))
        self.assertNotEqual(hashlib.sha256(raw_one).digest(), hashlib.sha256(raw_two).digest())
        self.start_server()
        sha_one, sha_two = self.upload(raw_one), self.upload(raw_two)
        first = asset(sha_one, asset_id=valid_id)
        second = asset(sha_two, version=2, asset_id=valid_id)
        second['name'] = '重启前第二版测试车辆'
        status, receipt, _ = self.request('POST', '/api/v1/resources/actor-assets', {'asset': first})
        self.assertEqual(200, status, receipt)
        self.assertIs(receipt['data']['storageVerified'], True)
        status, receipt, _ = self.request('PUT', '/api/v1/resources/actor-assets/' + valid_id,
                                         {'asset': second, 'expectedVersion': 1})
        self.assertEqual(200, status, receipt)
        self.assertIs(receipt['data']['storageVerified'], True)
        before = [self.read_version(valid_id, 1, raw_one), self.read_version(valid_id, 2, raw_two)]
        confirmed_path = self.management / 'resources' / (asset_resource_id(valid_id) + '.json')
        confirmed_bytes = confirmed_path.read_bytes()
        corrupt_path = self.management / 'resources' / (asset_resource_id(corrupt_id) + '.json')
        corrupt_bytes = b'{"format":"aw-hil-management-file","record":BROKEN,\n'
        corrupt_path.write_bytes(corrupt_bytes)
        self.stop_server()

        self.start_server()
        self.assertEqual(2, len(self.starts))
        self.assertNotEqual(self.starts[0]['pid'], self.starts[1]['pid'])
        after = [self.read_version(valid_id, 1, raw_one), self.read_version(valid_id, 2, raw_two)]
        self.assertEqual(before, after)
        self.assertEqual(confirmed_bytes, confirmed_path.read_bytes())
        status, latest, _ = self.request('GET', '/api/v1/resources/actor-assets/' + valid_id)
        self.assertEqual(200, status, latest)
        self.assertEqual(after[1], latest['data'])
        status, rejection, _ = self.request('POST', '/api/v1/resources/actor-assets',
                                           {'asset': asset(sha_one, asset_id=corrupt_id)})
        corrupt_status = status
        self.assertEqual(409, status, rejection)
        self.assertEqual(CONTRACT, rejection['contract'])
        self.assertIs(rejection['outcomeUnknown'], False)
        self.assertIn('禁止覆盖', rejection['message'])
        self.assertEqual(corrupt_bytes, corrupt_path.read_bytes())
        self.assertEqual(confirmed_bytes, confirmed_path.read_bytes())
        status, listing, _ = self.request('GET', '/api/v1/resources/actor-assets')
        self.assertEqual(200, status, listing)
        self.assertEqual([valid_id], [row['assetId'] for row in listing['data']['assets']])
        self.assertEqual(1, listing['data']['total'])
        self.assertEqual(200, self.request('GET', '/health')[0])
        self.stop_server()
        print(json.dumps({'evidence': 'actor-asset-real-process-restart', 'processes': self.starts,
                          'historyVersions': [row['version'] for row in after],
                          'originalSha256': [sha_one, sha_two], 'corruptCreateStatus': corrupt_status,
                          'corruptBytesUnchanged': corrupt_path.read_bytes() == corrupt_bytes,
                          'confirmedRecordUnchanged': confirmed_path.read_bytes() == confirmed_bytes,
                          'productionAccepted': False}, ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
