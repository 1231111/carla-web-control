"""Compiled CARLA content and native evidence in the existing asset authority.

This module never imports CARLA. Archives are immutable derivatives under the
existing source store; exact-version metadata remains in the resource record.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import gzip
import json
import os
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile
import uuid

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from modules.platform.modules.resource_library.domain.actor_assets import AssetError, bounded_body
from modules.platform.modules.system.api.ports import run_access as _port_system_run_access
authenticate = _port_system_run_access.authenticate
from modules.platform.modules.tasks.api.ports import run_repository as _port_tasks_run_repository
_Objects = _port_tasks_run_repository._Objects

CONTRACT = 'aw-hil.carla-content/1'
SHA = re.compile(r'^[0-9a-f]{64}$')
MAX_ARCHIVE = 1024 * 1024 * 1024


def digest(value):
    return hashlib.sha256(evidence_bytes(value)).hexdigest()


def evidence_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def file_sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inspect_archive(path):
    """No extraction. Verify the real cooked pack and every manifest member."""
    # tarfile accepts an archive after the tar end marker even when the gzip
    # trailer is absent. Read through the actual compression boundary first so
    # a truncated transport cannot be registered under a seemingly valid tar.
    if not 0 < Path(path).stat().st_size <= MAX_ARCHIVE:
        raise ValueError('Compiled archive exceeds compressed byte budget')
    expanded = 0
    with gzip.open(path, 'rb') as stream:
        while chunk := stream.read(1024 * 1024):
            expanded += len(chunk)
            if expanded > 4 * MAX_ARCHIVE + 64 * 1024 * 1024:
                raise ValueError('Compiled archive exceeds decompression budget')
    manifests = []
    with tarfile.open(path, 'r:gz') as archive:
        entries = []
        names = set()
        total = 0
        for entry in archive:
            entries.append(entry)
            name = entry.name.removeprefix('./').rstrip('/')
            parts = PurePosixPath(name).parts
            if (not parts or name.startswith('/') or '\\' in name or ':' in name
                    or any(p in ('', '.', '..') for p in parts) or name in names
                    or not (entry.isdir() or entry.isfile())):
                raise ValueError('Compiled archive contains duplicate, linked or unsafe members')
            names.add(name)
            total += entry.size
            if len(names) > 20000 or total > 4 * MAX_ARCHIVE:
                raise ValueError('Compiled archive exceeds extraction/entry budget')
            if parts[-1] == 'carla-pack.json' and len(parts) == 2 and entry.isfile():
                if entry.size > 2 * 1024 * 1024:
                    raise ValueError('Content manifest too large')
                raw = archive.extractfile(entry).read()
                manifests.append((parts[0], json.loads(raw), hashlib.sha256(raw).hexdigest()))
        if len(manifests) != 1:
            raise ValueError('Expected one named cooked content-pack root')
        root, manifest, manifest_sha = manifests[0]
        if (manifest.get('name') != root or manifest.get('carla_version') != '1.0'
                or manifest.get('platform') != 'Win64' or not manifest.get('base_release')
                or not isinstance(manifest.get('files'), dict) or not manifest['files']):
            raise ValueError('Content manifest must match CARLA 1.0 / Win64 / base release')
        expected_names = {root + '/' + name for name in manifest['files']}
        actual_files = {e.name.removeprefix('./') for e in entries if e.isfile()}
        if actual_files != expected_names | {root + '/carla-pack.json'}:
            raise ValueError('Archive has missing or unlisted files')
        if not any('/Content/Paks/' in name and name.endswith('.pak') for name in actual_files):
            raise ValueError('No cooked pak; raw Blender files are not a content pack')
        if root + '/AssetRegistry.bin' not in actual_files:
            raise ValueError('Cooked content pack lacks AssetRegistry.bin')
        for entry in entries:
            if not entry.isfile() or entry.name.removeprefix('./') == root + '/carla-pack.json':
                continue
            relative = entry.name.removeprefix('./')[len(root) + 1:]
            declared = manifest['files'][relative]
            expected = declared.get('sha256') if isinstance(declared, dict) else declared
            if not isinstance(expected, str) or not SHA.fullmatch(expected.removeprefix('sha256:')):
                raise ValueError('Content member digest is missing')
            stream = archive.extractfile(entry)
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected.removeprefix('sha256:'):
                raise ValueError('Cooked content member digest mismatch')
        return {'name': root, 'version': manifest['version'], 'manifestSha256': manifest_sha,
                'targetCarlaVersion': '1.0', 'targetPlatform': 'Win64',
                'baseRelease': manifest['base_release'], 'files': len(actual_files),
                'archiveSha256': file_sha(path), 'bytes': Path(path).stat().st_size}


class AssetContent:
    def __init__(self, registry):
        self.registry = registry
        self.root = registry.files.root / 'carla-content'
        self.evidence = _Objects(self.root / 'evidence')

    def archive_path(self, sha):
        if not SHA.fullmatch(sha or ''):
            raise ValueError('Invalid content archive SHA-256')
        path = self.root / 'archives' / sha[:2] / (sha + '.tar.gz')
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != self.root.parent):
            raise ValueError('Content storage cannot redirect')
        return path

    def exact(self, asset_id, version):
        row = self.registry.get(asset_id, version)
        if row['status'] != 'active':
            raise AssetError(409, 'Asset version is retired')
        self.registry._verify_file(row['config'])
        self.registry.bundle_info(row['config'], (row.get('productionBundle') or {})['sha256'])
        return row

    def get(self, asset_id, version):
        row = self.exact(asset_id, version)
        content = deepcopy(row.get('carlaContent'))
        if content:
            pack = content['build']['pack']
            path = self.archive_path(pack['archiveSha256'])
            if file_sha(path) != pack['archiveSha256']:
                raise ValueError('Published compiled archive changed')
            self.evidence.verify(content['buildEvidenceSha256'])
            if content.get('native'):
                self.evidence.verify(content['native']['evidenceSha256'])
        return {'assetId': asset_id, 'version': version, 'sourceSha256': row['config']['source']['sha256'],
                'packageSha256': row['productionBundle']['sha256'], 'content': content,
                'engineVerified': bool(content and (content.get('native') or {}).get('engineVerified') is True),
                'productionAccepted': False}

    def register_build(self, asset_id, version, data, before_save):
        if type(data) is not dict:
            raise ValueError('Versioned actual build receipt required')
        row = self.exact(asset_id, version)
        build = data.get('build')
        if not isinstance(build, dict) or build.get('schemaVersion') != 'aw-hil.carla-content-build/1':
            raise ValueError('Versioned actual build receipt required')
        if any(key in value and value[key] is not False for value in (data,build)
                for key in ('engineVerified','productionAccepted')):
            raise ValueError('Offline build cannot supply engine or production acceptance flags')
        reference, pack = build.get('assetRef') or {}, build.get('pack') or {}
        if (reference.get('assetId') != asset_id or reference.get('version') != version
                or reference.get('sourceSha256') != row['config']['source']['sha256']
                or reference.get('packageSha256') != row['productionBundle']['sha256']):
            raise ValueError('Build does not identify the exact authoritative model version')
        checked = inspect_archive(self.archive_path(pack.get('archiveSha256')))
        if any(pack.get(key) != checked[key] for key in ('name', 'version', 'manifestSha256',
                'targetCarlaVersion', 'targetPlatform', 'baseRelease', 'archiveSha256')):
            raise ValueError('Build receipt differs from cooked archive')
        if (build.get('ueReadback', {}).get('passed') is not True
                or not SHA.fullmatch(build.get('ueReadback', {}).get('sha256', ''))
                or not isinstance(pack.get('blueprintIds'), list) or len(pack['blueprintIds'])!=1
                or any(not isinstance(bp, str) or not bp.strip() for bp in pack['blueprintIds'])
                or (row['config'].get('blueprintId') is not None and row['config']['blueprintId']!=pack['blueprintIds'][0])):
            raise ValueError('Actual UE asset readback and exact blueprint catalog required')
        existing = row.get('carlaContent')
        if existing:
            if existing['build'] != build:
                raise ValueError('An immutable compiled derivative already occupies this model version')
            return self.get(asset_id, version)
        receipt = {'build': deepcopy(build), 'buildEvidenceSha256': self.evidence.put_bytes(evidence_bytes(build)),
                   'native': None, 'engineVerified': False, 'productionAccepted': False}
        latest = self.registry._latest(asset_id)
        candidate = deepcopy(latest)
        selected = next(item for item in [candidate, *candidate['history']] if item['version'] == version)
        selected['carlaContent'] = receipt
        before_save({'assetId': asset_id, 'version': version, 'archiveSha256': pack['archiveSha256']})
        self.registry._save(candidate, latest)
        return self.get(asset_id, version)

    def register_native(self, asset_id, version, data, before_save):
        if type(data) is not dict or any(key in data for key in ('engineVerified','productionAccepted')):
            raise ValueError('Caller cannot supply engine or production acceptance flags')
        current = self.get(asset_id, version)
        if not current['content']:
            raise ValueError('No exact compiled content-pack evidence is registered')
        build = current['content']['build']
        row = self.registry.get(asset_id, version)
        self.registry.require_quality_review(row)
        blueprints = build['pack']['blueprintIds']
        if (len(blueprints)!=1 or not isinstance(blueprints[0],str)
                or row['config'].get('blueprintId') not in (None,blueprints[0])):
            raise ValueError('Native derivative must resolve the exact unique cooked blueprint')
        if (data.get('schemaVersion') != 'aw-hil.carla-native-qualification/1'
                or data.get('assetRef') != build['assetRef']
                or data.get('packSha256') != build['pack']['archiveSha256']
                or data.get('blueprintIds') != build['pack']['blueprintIds']
                or data.get('passed') is not True
                or data.get('steps') != ['version', 'mount', 'blueprints', 'spawn', 'control', 'readback', 'cleanup']):
            raise ValueError('Native evidence must prove the exact version and all qualification steps')
        evidence = deepcopy(data)
        expected = evidence.pop('evidenceSha256', None)
        if expected != digest(evidence):
            raise ValueError('Native evidence SHA-256 mismatch')
        existing = current['content'].get('native')
        if existing:
            original = {key:value for key,value in existing.items()
                if key not in ('engineVerified','productionAccepted')}
            if original!=data:
                raise ValueError('An immutable native qualification already occupies this model version')
            return current
        if self.evidence.put_bytes(evidence_bytes(evidence))!=expected:
            raise ValueError('Stored native evidence SHA-256 mismatch')
        evidence.update(evidenceSha256=expected, engineVerified=True, productionAccepted=False)
        latest = self.registry._latest(asset_id)
        candidate = deepcopy(latest)
        selected = next(item for item in [candidate, *candidate['history']] if item['version'] == version)
        selected['carlaContent']['native'] = evidence
        selected['carlaContent']['engineVerified'] = True
        selected['engineAssetBinding'] = {
            'sourceSha256': row['config']['source']['sha256'],
            'blueprintId': blueprints[0],
            'targetCarlaVersion': '1.0', 'reviewState': 'approved',
            'evidenceSha256': expected,
        }
        before_save({'assetId': asset_id, 'version': version,
                     'archiveSha256': build['pack']['archiveSha256'], 'engineVerified': True})
        self.registry._save(candidate, latest)
        return self.get(asset_id, version)


def create_actor_content_router(provider, gateway=None):
    router = APIRouter(prefix='/api/v1/resources/actor-assets')

    def access(request, write=False):
        platform = provider()
        actor = authenticate(request.headers, platform.users)
        if write and actor['role'] != 'operator':
            raise HTTPException(403, 'Content builds/qualification require platform operator permission')
        return platform, actor, AssetContent(platform._actor_asset_registry)

    def fail(exc):
        return JSONResponse(status_code=getattr(exc, 'status', 409), content={
            'contract': CONTRACT, 'code': getattr(exc, 'status', 409), 'message': str(exc),
            'data': None, 'outcomeUnknown': False, 'engineVerified': False, 'productionAccepted': False})

    @router.post('/carla-content/archives/{sha}')
    async def upload(sha: str, request: Request):
        temp = None
        try:
            platform, actor, store = access(request, True)
            target = store.archive_path(sha)
            if request.headers.get('content-type', '').split(';')[0] != 'application/gzip':
                raise ValueError('Only a verified cooked tar.gz content archive is accepted')
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temp = Path(stream.name)
                total = 0
                async with asyncio.timeout(120):
                    async for part in request.stream():
                        total += len(part)
                        if total > MAX_ARCHIVE:
                            raise ValueError('Cooked content archive exceeds 1 GiB upload limit')
                        stream.write(part)
                stream.flush(); os.fsync(stream.fileno())
            if not total or file_sha(temp) != sha:
                raise ValueError('Cooked archive bytes do not match SHA-256')
            report = await asyncio.to_thread(inspect_archive, temp)
            platform._audit(actor, 'carla-content-upload',
                            'actor-asset', sha, {'bytes': total}, required=True)
            try:
                os.link(temp, target)
            except FileExistsError:
                if file_sha(target) != sha:
                    raise ValueError('Occupied archive digest is corrupt; not overwritten')
            return {'contract': CONTRACT, 'code': 0, 'data': {**report, 'storageVerified': True}}
        except (AssetError, ValueError, OSError, EOFError, TimeoutError, tarfile.TarError) as exc:
            return fail(exc)
        finally:
            if temp: temp.unlink(missing_ok=True)

    @router.get('/{asset_id}/versions/{version}/carla-content')
    async def read(asset_id: str, version: int, request: Request):
        try:
            _, _, store = access(request)
            return {'contract': CONTRACT, 'code': 0, 'data': store.get(asset_id, version)}
        except (AssetError, ValueError, OSError, KeyError) as exc:
            return fail(exc)

    @router.post('/{asset_id}/versions/{version}/carla-content')
    async def register(asset_id: str, version: int, request: Request):
        try:
            platform, actor, store = access(request, True)
            data = json.loads(await bounded_body(request, 1024 * 1024))
            def admitted(detail):
                platform._audit(actor, 'carla-content-register', 'actor-asset', asset_id, detail, required=True)
            result = store.register_build(asset_id, version, data, admitted)
            return {'contract': CONTRACT, 'code': 0, 'data': result}
        except (AssetError, ValueError, OSError, KeyError) as exc:
            return fail(exc)

    @router.get('/{asset_id}/versions/{version}/carla-content/archive/{sha}')
    async def download(asset_id: str, version: int, sha: str, request: Request):
        try:
            _, _, store = access(request)
            data = store.get(asset_id, version)
            if not data['content'] or data['content']['build']['pack']['archiveSha256'] != sha:
                raise ValueError('Archive is not registered to this precise asset version')
            return FileResponse(store.archive_path(sha), media_type='application/gzip',
                                headers={'X-Content-Sha256': sha, 'Cache-Control': 'no-store'})
        except (AssetError, ValueError, OSError, KeyError) as exc:
            return fail(exc)

    @router.post('/{asset_id}/versions/{version}/carla-content/native-evidence')
    async def native(asset_id: str, version: int, request: Request):
        try:
            platform, actor, store = access(request, True)
            data = json.loads(await bounded_body(request, 1024 * 1024))
            if gateway is None:
                raise ValueError('Native gateway receipt reader is not configured')
            if (type(data) is not dict or set(data) != {'mountCommandId','qualificationCommandId'}
                    or any(not isinstance(data[key],str) or str(uuid.UUID(data[key]))!=data[key]
                           for key in ('mountCommandId','qualificationCommandId'))):
                raise ValueError('Native qualification accepts only two canonical original receipt IDs')
            mount = await gateway.content_pack_receipt(data['mountCommandId'])
            verification = await gateway.content_pack_receipt(data['qualificationCommandId'])
            if (type(mount) is not dict or mount.get('commandId')!=data['mountCommandId']
                    or type(verification) is not dict or verification.get('commandId')!=data['qualificationCommandId']):
                raise ValueError('Original native receipt identity mismatch')
            row = store.exact(asset_id, version)
            build = (row.get('carlaContent') or {}).get('build')
            proof = verification.get('qualification')
            if (mount.get('action')!='mount-content-pack' or mount.get('status')!='succeeded'
                    or verification.get('action')!='verify-content-pack' or verification.get('status')!='succeeded'
                    or verification.get('mountCommandId')!=mount.get('commandId')
                    or not isinstance(build,dict) or not isinstance(proof,dict)):
                raise ValueError('Original native pack receipts are not both confirmed')
            pack, native_pack = build.get('pack') or {}, verification.get('pack') or {}
            manifest = {key:pack.get(source) for key,source in (
                ('name','name'),('version','version'),('manifestSha256','manifestSha256'),
                ('targetCarlaVersion','targetCarlaVersion'),('baseRelease','baseRelease'))}
            if (any(native_pack.get(key)!=expected for key,expected in manifest.items())
                    or native_pack.get('platform')!='Windows' or mount.get('pack')!=native_pack
                    or proof.get('mountCommandId')!=mount.get('commandId')
                    or proof.get('sourceSha256')!=row['config']['source']['sha256']
                    or pack.get('blueprintIds')!=[proof.get('blueprintId')]
                    or row['config'].get('blueprintId') not in (None,proof.get('blueprintId'))
                    or proof.get('kind')!=row['config']['kind']
                    or proof.get('functionalChecksPassed') is not True
                    or proof.get('unknownNativeWrite') is not False
                    or proof.get('cleanupConfirmed') is not True or proof.get('settingsRestored') is not True
                    or proof.get('collisionContactVerified') is not False):
                raise ValueError('Native qualification does not cover this exact published model and cooked pack')
            required = {'nativeBlueprint','nativePlacement','nativeBounds'}
            required |= {'nativeVehiclePhysics','propulsion','steering','braking'} if row['config']['kind']=='vehicle' else set()
            required |= {'nativeSkeleton','walkerMovement','walkerStand','walkerWalk','walkerRun','boneAnimation','walkerStop'} if row['config']['kind']=='pedestrian' else set()
            required |= {'nativeSignalControl'} if row['config']['kind']=='traffic-light' else set()
            checks = proof.get('checks')
            if type(checks) is not dict or any(checks.get(key) is not True for key in required):
                raise ValueError('Required native Actor functional readbacks are missing')
            data = {'schemaVersion':'aw-hil.carla-native-qualification/1', 'assetRef':build['assetRef'],
                'packSha256':pack['archiveSha256'], 'blueprintIds':pack['blueprintIds'], 'passed':True,
                'steps':['version','mount','blueprints','spawn','control','readback','cleanup'],
                'mountReceiptSha256':digest(mount), 'qualificationReceiptSha256':digest(verification),
                'qualificationEvidenceSha256':proof['evidenceSha256'],
                'nativeChecks':{key:True for key in sorted(required)}}
            data['evidenceSha256'] = digest(data)
            result = store.register_native(asset_id, version, data,
                lambda detail: platform._audit(actor, 'carla-native-content-qualified', 'actor-asset', asset_id, detail, required=True))
            return {'contract': CONTRACT, 'code': 0, 'data': result}
        except (AssetError, ValueError, OSError, KeyError) as exc:
            return fail(exc)

    return router
