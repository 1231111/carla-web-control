"""Authorised byte-only Blender jobs with cancellation and owned output cleanup."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
from pathlib import Path
import tempfile
import threading
import time

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.requests import ClientDisconnect

from .asset_routes import CONTRACT as PLATFORM_CONTRACT, USER, unique
from .blender_pipeline import (BlenderBusy, BlenderCleanupUnknown, BlenderUnavailable, MAX_ARTIFACT_BYTES,
                               MAX_SOURCE_BYTES, STOP_TIMEOUT_S, TIMEOUT_S,
                               _artifact, _json_file, blender_status, export, package_candidate, profile_path)

CONTRACT = 'aw-hil.blender-assets/1'
logger = logging.getLogger(__name__)


class AccessFailure(Exception):
    def __init__(self, status, message): super().__init__(message); self.status = status


class TemporaryFileResponse(FileResponse):
    """The response owns its directory, including send errors and cancellations."""
    def __init__(self, *args, directory, release=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.directory = directory
        self.release = release

    async def __call__(self, scope, receive, send):
        try: await super().__call__(scope, receive, send)
        finally:
            try: self.directory.cleanup()
            finally:
                if self.release: self.release()


async def drain_worker(job):
    """Repeated ASGI cancellation cannot delete files still owned by the worker."""
    deadline = time.monotonic() + STOP_TIMEOUT_S + 5
    while not job.done():
        remaining = deadline - time.monotonic()
        if remaining <= 0: return False
        try: await asyncio.wait((job,), timeout=remaining)
        except asyncio.CancelledError: continue
    if not job.cancelled(): job.exception()
    return True


async def wait_worker(request, job, cancelled):
    disconnect = asyncio.create_task(request.receive())
    try:
        done, _ = await asyncio.wait((job, disconnect), timeout=TIMEOUT_S,
                                     return_when=asyncio.FIRST_COMPLETED)
        if disconnect in done:
            cancelled.set()
            if disconnect.result().get('type') == 'http.disconnect': raise ClientDisconnect()
            raise RuntimeError('制作请求体结束后收到意外消息，作业已停止')
        if job in done: return job.result()
        cancelled.set()
        raise TimeoutError('制作作业总时限已到')
    except asyncio.CancelledError:
        cancelled.set()
        raise
    finally:
        disconnect.cancel()
        await asyncio.gather(disconnect, return_exceptions=True)


def _cleanup_unknown(job):
    # A returned/cancelled thread task alone says nothing about native children.
    return job.cancelled() or isinstance(job.exception(), BlenderCleanupUnknown)


def _retain_directory(directory, profile_id):
    # TemporaryDirectory's GC finalizer must not revoke an unknown child's
    # ownership after the request loses its reference to this object.
    directory._finalizer.detach()
    logger.error('Blender native cleanup unconfirmed; quota locked and inputs retained: profile=%s directory=%s',
                 profile_id, directory.name)


def create_blender_router(platform_url: str, timeout: float, transport):
    if not math.isfinite(timeout) or timeout <= 0: raise ValueError('制作授权超时须为有限正数')
    router = APIRouter(prefix='/api/v1/scene-editor/blender')
    admission = threading.BoundedSemaphore(1)

    async def authorise(request):
        identities = request.headers.getlist('x-aw-user')
        authorization = request.headers.getlist('authorization')
        if len(identities) != 1 or not USER.fullmatch(identities[0]) or len(authorization) > 1:
            raise AccessFailure(401, '资产制作需要唯一可信用户身份')
        headers = {'X-AW-User': identities[0], 'Accept-Encoding': 'identity'}
        if authorization: headers['Authorization'] = authorization[0]
        if request.headers.get('x-aw-service-client'): headers['X-AW-Service-Client'] = request.headers['x-aw-service-client']
        try:
            async with asyncio.timeout(timeout):
                async with httpx.AsyncClient(base_url=platform_url, timeout=timeout,
                                             transport=transport(), follow_redirects=False) as client:
                    async with client.stream('GET', '/api/v1/resources/actor-assets/authoring-access', headers=headers) as response:
                        if (response.headers.get('content-type', '').split(';')[0] != 'application/json'
                                or response.headers.get('content-encoding', 'identity').lower() != 'identity'):
                            raise AccessFailure(502, '制作权限回执类型无效')
                        raw = bytearray()
                        async for part in response.aiter_bytes():
                            if len(raw) + len(part) > 16384: raise AccessFailure(502, '制作权限回执超限')
                            raw.extend(part)
                        envelope = json.loads(raw, object_pairs_hook=unique)
                        if type(envelope) is not dict or envelope.get('contract') != PLATFORM_CONTRACT or type(envelope.get('code')) is not int:
                            raise AccessFailure(502, '制作权限契约未确认')
                        if response.status_code in (401, 403) and envelope['code'] == response.status_code:
                            raise AccessFailure(response.status_code, '主平台拒绝资产制作权限')
                        permission = envelope.get('data')
                        if (response.status_code != 200 or envelope['code'] != 0 or type(permission) is not dict
                                or set(permission) != {'canAuthor'} or permission['canAuthor'] is not True):
                            raise AccessFailure(502, '主平台未确认资产制作写权限')
        except (httpx.HTTPError, TimeoutError, ValueError, UnicodeError, RecursionError) as exc:
            raise AccessFailure(502, '主平台制作权限服务不可达或回执无效') from exc

    def failure(status, message, *, cleanup_confirmed=True):
        return JSONResponse(status_code=status, content={'code': status, 'message': message,
                            'contract': CONTRACT, 'engineVerified': False, 'productionAccepted': False,
                            'cleanupConfirmed': cleanup_confirmed})

    @router.get('/profiles')
    async def profiles(request: Request):
        try:
            await authorise(request)
            rows = []
            tool = await blender_status()
            tool_error = (None if tool.get('status') == 'ready' and tool.get('cleanupConfirmed') is True
                          else tool.get('detail') or 'Blender 真实版本或进程清理未确认')
            for profile_id, label in (('vehicle', '车辆'), ('pedestrian', '行人'), ('traffic-light', '交通灯')):
                try:
                    data, _ = _json_file(profile_path(profile_id), 256 * 1024)
                    rows.append({'id': profile_id, 'name': label, 'kind': data['kind'],
                                 'license': data['license'], 'sourceSha256': data['sourceSha256'],
                                 'available': tool_error is None, 'reason': tool_error})
                except BlenderUnavailable:
                    rows.append({'id': profile_id, 'name': label, 'available': False, 'reason': '未部署制作配置'})
            return {'code': 0, 'message': '成功', 'contract': CONTRACT,
                    'data': {'profiles': rows, 'contract': CONTRACT, 'engineVerified': False,
                             'tool': {key: tool.get(key) for key in ('status', 'version', 'build', 'cleanupConfirmed', 'detail')}}}
        except AccessFailure as exc: return failure(exc.status, str(exc))
        except (RuntimeError, ValueError, KeyError, OSError): return failure(500, '制作配置无效，未返回虚假可用状态')

    @router.post('/process')
    async def process(request: Request, profileId: str):
        directory, job, cancelled, leased = None, None, threading.Event(), False
        cleanup_confirmed = True
        try:
            await authorise(request)
            if not admission.acquire(blocking=False): raise BlenderBusy('资产制作或下载槽已满')
            leased = True
            profile_file = profile_path(profileId)
            profile, _ = _json_file(profile_file, 256 * 1024)
            names, hashes = request.headers.getlist('x-asset-filename'), request.headers.getlist('x-asset-sha256')
            if len(names) != 1 or len(names[0]) > 256 or any(c in names[0] for c in ('/', '\\', '\0')):
                raise ValueError('制作输入须携带唯一且不含路径的原件文件名')
            suffix = Path(names[0]).suffix.lower()
            if suffix not in ('.glb', '.fbx'): raise ValueError('请上传 GLB 或 FBX 原件')
            from re import fullmatch
            if len(hashes) != 1 or not fullmatch(r'[0-9a-f]{64}', hashes[0]): raise ValueError('制作输入须声明唯一原件 SHA-256')
            directory = tempfile.TemporaryDirectory(prefix='awhil-blender-http-')
            root = Path(directory.name)
            source = root / ('source' + suffix)
            digest, total = hashlib.sha256(), 0
            with source.open('xb') as stream:
                async with asyncio.timeout(30):
                    async for part in request.stream():
                        total += len(part)
                        if total > MAX_SOURCE_BYTES: return failure(413, '资产原件超过 128 MiB')
                        digest.update(part); stream.write(part)
            if not total or digest.hexdigest() != hashes[0]: raise ValueError('制作输入为空或原件摘要不一致')
            if profile.get('sourceSha256') != hashes[0]: raise ValueError('原件摘要与审核制作配置不一致')
            output, report, archive = root / 'candidate.glb', root / 'report.json', root / 'candidate.zip'
            def make_candidate():
                export(profile['kind'], str(source), str(output), str(report), profile_id=profileId, cancelled=cancelled)
                package_candidate(output, report, archive, kind=profile['kind'], source_sha256=hashes[0],
                                  profile=profile_file, cancelled=cancelled)
                return _artifact(archive, MAX_ARTIFACT_BYTES)
            job = asyncio.create_task(asyncio.to_thread(make_candidate))
            archived = await wait_worker(request, job, cancelled)
            response = TemporaryFileResponse(archive, directory=directory, release=admission.release, filename=f'{profileId}-candidate.zip',
                media_type='application/zip', headers={'X-Content-Type-Options': 'nosniff',
                    'X-Asset-Sha256': archived['sha256'], 'X-Asset-Contract': CONTRACT, 'X-Engine-Verified': 'false'})
            directory = None
            leased = False
            return response
        except AccessFailure as exc: status, message = exc.status, str(exc)
        except BlenderUnavailable as exc: status, message = 501, str(exc)
        except BlenderCleanupUnknown as exc: status, message = 503, str(exc)
        except BlenderBusy as exc: status, message = 503, str(exc)
        except ClientDisconnect: status, message = 499, '客户端已断开，制作已取消'
        except TimeoutError: status, message = 504, '资产制作超时，未确认导出'
        except (ValueError, KeyError) as exc: status, message = 422, str(exc)
        except (OSError, RuntimeError):
            logger.exception('Blender authoring failed: profile=%s', profileId)
            status, message = 500, '资产制作失败，未确认任何候选文件'
        finally:
            if job is not None and not job.done():
                cancelled.set()
                if not await drain_worker(job) and directory:
                    # Still-owned files are cleaned only after the bounded request exits
                    # and the worker eventually releases them; never delete live inputs.
                    owned = directory
                    logger.error('Blender worker termination not confirmed; cleanup deferred: profile=%s directory=%s', profileId, owned.name)
                    def finish(completed):
                        if _cleanup_unknown(completed):
                            _retain_directory(owned, profileId)
                            return
                        try: owned.cleanup()
                        finally: admission.release()
                    job.add_done_callback(finish)
                    directory = None
                    leased = False
                    cleanup_confirmed = False
            if job is not None and job.done() and _cleanup_unknown(job):
                cleanup_confirmed = False
                if directory: _retain_directory(directory, profileId)
                directory = None
                leased = False
            try:
                if directory: directory.cleanup()
            finally:
                if leased: admission.release()
        return failure(status, message, cleanup_confirmed=cleanup_confirmed)
    return router
