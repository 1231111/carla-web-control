"""Modeling workbench HTTP boundary (Blender true modeling + Web parametric)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from .bounded_http import read_json_limited
from .export_contract import ExportError
from .modeling import (BLENDER_ADDON, CONTRACT, ModelingError, ModelingStore,
                       dynamics_specs_payload,
                       blender_executable, blender_version, run_blender_job,
                       specs_payload, validate_params, _atomic_json, _now, _sha)
from .modeling_ai import (AiError, fetch_external_glb, plan_external, plan_local,
                          provider_status, validate_ai_spec)
from .modeling_dynamics import DynamicsConfigError, validate_dynamics

MAX_BLEND_BYTES = 64 * 1024 * 1024


async def _prepare_ai_submit(store: ModelingStore, draft: dict, cancel_event=None):
    """Plan an AI submit. Local agent: prompt -> params + recorded semantic plan.
    External provider: official API GLB download first (501 when unconfigured,
    recorded as a failed plan step), then a Blender engineering plan."""
    try:
        spec = validate_ai_spec(draft.get("aiSpec"))
    except AiError as exc:
        raise ModelingError(exc.status, str(exc)) from exc
    draft["aiSpec"] = spec
    provider, prompt = spec["provider"], spec["prompt"]
    if provider == "local-agent":
        planned_params, steps, notes = plan_local(draft["type"], draft["params"], prompt)
        checked = validate_params(draft["type"], planned_params)
        if draft["type"] == "vehicle":
            try:
                draft["dynamics"] = validate_dynamics(draft.get("dynamics"), checked)
            except DynamicsConfigError as exc:
                raise ModelingError(
                    422, f"AI 规划参数与车辆动力学配置冲突，未静默修改：{exc}") from exc
        draft["params"] = checked
        draft["aiPlan"] = steps
        draft["sourceInfo"] = {"provider": "local-agent",
                               "providerLabel": "本地智能体（语义 API 规划）",
                               "prompt": prompt, "planningNotes": notes,
                               "generatedAt": _now(),
                               "detail": "本地规则规划语义 API 步骤，Blender 精确坐标生成并校验/自动修复；非外部生成模型"}
        draft["blenderStartMode"] = "ai-local-agent"
        return "ai", {"aiPlan": steps}
    dest = store.draft_dir(draft["id"]) / "external" / "model.glb"
    try:
        source_info = await asyncio.to_thread(fetch_external_glb, provider, prompt, dest, cancel_event=cancel_event)
    except AiError as exc:
        draft["aiPlan"] = [{"index": 1, "op": "fetch_external",
                            "args": {"provider": provider}, "status": "failed",
                            "detail": str(exc)}]
        draft["sourceInfo"] = {"provider": provider, "prompt": prompt,
                               "configured": exc.status != 501,
                               "detail": str(exc)}
        store.save(draft)
        raise ModelingError(exc.status, str(exc)) from exc
    steps = [{"index": 1, "op": "fetch_external", "args": {"provider": provider},
              "status": "succeeded",
              "detail": f"已调用 {provider} 官方 API 生成并下载 GLB"
                        f"（{source_info.get('downloadedBytes')} 字节，sha256={source_info.get('sha256')}）"}]
    steps += plan_external(draft["type"], draft["params"])
    draft["aiPlan"] = steps
    draft["sourceInfo"] = source_info
    draft["blenderStartMode"] = f"ai-{provider}"
    return "external", {"aiPlan": steps[1:], "externalGlbPath": str(dest)}


def create_modeling_router(timeout: float = 15.0, platform_url='http://127.0.0.1:8000', transport=None):
    import shutil
    import uuid
    from .modeling import canonical_sha, require_revision
    from .modeling_jobs import ModelingJobs, EDITABLE
    from .modeling_platform import ModelingPlatform, PlatformFailure
    from .carla_content import ContentJobs
    router = APIRouter(prefix='/api/v1/scene-editor/modeling')
    store = ModelingStore()
    jobs = ModelingJobs(store, _prepare_ai_submit)
    platform = ModelingPlatform(platform_url, timeout, transport)
    content_jobs = ContentJobs(store, jobs, platform)

    def fail(exc, *, unknown=False):
        unknown = unknown or getattr(exc, 'outcome_unknown', False) or '未决' in str(exc) or 'outcome unknown' in str(exc).lower()
        return JSONResponse(status_code=exc.status, content={
            'code': exc.status, 'message': str(exc), 'contract': CONTRACT,
            'outcomeUnknown': unknown, 'engineVerified': False, 'productionAccepted': False, 'data': None})

    def ok(data, status=200):
        return JSONResponse(status_code=status, content={'code': 0, 'message': '成功', 'contract': CONTRACT, 'data': data})

    async def principal(request, action='read'):
        try:
            return await platform.verify(request.headers, action=action)
        except PlatformFailure as exc:
            raise ModelingError(exc.status, str(exc)) from exc

    def owned(draft_id, who, *, review=False):
        draft = store.load(draft_id)
        if draft['author'] != who['userId'] and not (review and who['role'] == 'operator' and draft['status'] in ('ready_for_review', 'approved')):
            raise ModelingError(403, '当前用户不是草稿所有者，也没有此交付物的审核权限')
        return draft

    async def body(request):
        try:
            data = await read_json_limited(request, 1024 * 1024, timeout)
        except ExportError as exc:
            raise ModelingError(exc.status, str(exc)) from exc
        if not isinstance(data, dict):
            raise ModelingError(422, '请求须为 JSON 对象')
        return data

    def begin(request, who, action, data):
        key = request.headers.get('idempotency-key', '')
        row, fresh = jobs.begin(who['userId'], key, action, data)
        if not fresh:
            if row['status'] == 'FAILED':
                error = row.get('error') or {}
                raise ModelingError(error.get('status', 409), error.get('message', 'Operation failed'))
            if row['status'] == 'SUCCEEDED':
                return key, row['result']
            raise ModelingError(409, '原操作仍未决，请按相同操作编号只读对账，禁止重新执行')
        return key, None

    @router.get('/specs')
    async def specs(request: Request):
        try:
            await principal(request)
            try:
                executable = blender_executable()
                tool = {'available': True, 'version': blender_version(executable)}
            except ModelingError as exc:
                tool = {'available': False, 'version': None, 'detail': str(exc)}
            return ok({'types': specs_payload(), 'dynamics': dynamics_specs_payload(), 'blender': tool,
                       'aiProviders': provider_status(), 'carlaImport': {'status': 'blocked', 'detail': 'UE import, Cook and native readback required'}})
        except ModelingError as exc:
            return fail(exc)

    @router.get('/operations/{operation_id}')
    async def operation(request: Request, operation_id: str):
        try:
            who = await principal(request)
            row = jobs.operation(who['userId'], operation_id)
            if row['status'] == 'PENDING' and row['action'] in ('content-build', 'content-verify') and row.get('jobId'):
                content_job = content_jobs.get(row['jobId'], who['userId'])
                if content_job['status'] in ('SUCCEEDED', 'FAILED', 'BLOCKED', 'CANCELLED'):
                    if content_job['status'] == 'SUCCEEDED':
                        jobs.finish(who['userId'], operation_id, content_job)
                    else:
                        jobs.finish(who['userId'], operation_id, content_job,
                                    error={'status': 409, 'message': content_job.get('error') or content_job['status']})
                    row = jobs.operation(who['userId'], operation_id)
                else:
                    row = {**row, 'observation': content_job}
            if row['status'] == 'PENDING' and row['action'] == 'submit' and row.get('jobId'):
                job = jobs.load(row['jobId'])
                if job['status'] in ('SUCCEEDED', 'FAILED', 'CANCELLED'):
                    draft = store.load(job['draftId'])
                    if job['status'] == 'SUCCEEDED' and (draft.get('generated') or {}).get('jobId') == job['jobId']:
                        jobs.finish(who['userId'], operation_id, store.public(draft))
                    elif job['status'] != 'SUCCEEDED':
                        jobs.finish(who['userId'], operation_id, job,
                                    error=job.get('error') or {'status': 409, 'message': 'Generation did not complete'})
                    row = jobs.operation(who['userId'], operation_id)
            if row['status'] == 'PENDING' and row['action'] == 'blender-session':
                for path in (store.root / 'sessions').glob('*/session.json'):
                    state = json.loads(path.read_text(encoding='utf-8'))
                    if state.get('draftId') == row['draftId'] and state.get('operationId') == operation_id:
                        if state['status'] in ('READY', 'EXITED'):
                            result = {'draftId': row['draftId'], 'revision': state['revision'], 'pid': state['pid'],
                                      'guiStatus': state['status'], 'detail': 'Plugin UI readiness independently confirmed'}
                            jobs.finish(who['userId'], operation_id, result)
                            row = jobs.operation(who['userId'], operation_id)
                        elif state['status'] == 'FAILED':
                            jobs.finish(who['userId'], operation_id, None,
                                        error={'status': 503, 'message': state.get('reason', 'GUI startup failed')})
                            row = jobs.operation(who['userId'], operation_id)
                        break
            if row['status'] == 'PENDING' and row['action'] in ('create', 'duplicate', 'update', 'review'):
                with store.transaction():
                    candidates = store.list_drafts() if row['action'] in ('create', 'duplicate') else [store.load(row['draftId'])]
                    found = next((draft for draft in candidates if
                        (row['action'] in ('create', 'duplicate') and draft['author'] == who['userId'] and draft.get('creationRequestId') == operation_id)
                        or (row['action'] in ('update', 'review') and draft.get('lastOperation') == {'action': row['action'], 'operationId': operation_id})), None)
                    if found:
                        jobs.finish(who['userId'], operation_id, found)
                        row = jobs.operation(who['userId'], operation_id)
            if row['status'] == 'PENDING' and row['action'] == 'bind' and row.get('phaseState'):
                # Read-only reconciliation; never resume the remaining writes.
                state = row['phaseState']
                observation = await platform.bind(request.headers, reference=state['assetRef'],
                    data={k: v for k, v in row['request'].items() if k != 'draftId'},
                    operation_id=operation_id, checkpoint=lambda _: None, state=state, reconcile_only=True)
                row = {**row, 'observation': observation}
                if observation.get('phase') == 'SUCCEEDED' and observation.get('outcomeUnknown') is False:
                    jobs.finish(who['userId'], operation_id, observation)
                    row = jobs.operation(who['userId'], operation_id)
            if row['status'] == 'PENDING' and row['action'] == 'publish' and row.get('phaseState', {}).get('assetRef'):
                try:
                    reference = await platform.read_asset(request.headers, row['phaseState']['assetRef'])
                    # The authoritative asset + package have been read back;
                    # persisting a local receipt adds no second asset writer.
                    with store.transaction():
                        draft = store.load(row['draftId'])
                        _, delivery = jobs.delivery(draft)
                        if reference['packageSha256'] != delivery['packageSha256']:
                            raise ModelingError(409, 'Publication reconciliation package mismatch')
                        reference = {k: v for k, v in reference.items() if k not in ('asset', 'packageManifest')}
                        draft.update(status='published', assetRef=reference, publishedVersion=reference['version'])
                        draft['revision'] += 1
                        result = store.save(draft)
                        jobs.finish(who['userId'], operation_id, result)
                        row = jobs.operation(who['userId'], operation_id)
                except PlatformFailure as exc:
                    # Not found after an ambiguous write does not prove that the
                    # original writer will not complete. Preserve the same lock.
                    row = {**row, 'observation': {'status': 'UNCONFIRMED', 'message': str(exc)}}
            return ok({k: v for k, v in row.items() if k != 'owner'})
        except (ModelingError, PlatformFailure) as exc:
            return fail(exc, unknown=getattr(exc, 'outcome_unknown', False))

    @router.get('/jobs/{job_id}')
    async def job(request: Request, job_id: str):
        try:
            who = await principal(request)
            row = jobs.load(job_id)
            owned(row['draftId'], who, review=True)
            return ok({k: v for k, v in row.items() if k != 'owner'})
        except ModelingError as exc:
            return fail(exc)

    @router.post('/jobs/{job_id}/cancel')
    async def cancel(request: Request, job_id: str):
        try:
            who = await principal(request, 'write')
            row = jobs.load(job_id)
            owned(row['draftId'], who)
            data = await body(request)
            key, replay = begin(request, who, 'cancel', {'draftId': row['draftId'], 'jobId': job_id, **data})
            if replay is not None: return ok(replay)
            result = jobs.cancel(row)
            jobs.finish(who['userId'], key, result)
            return ok(result)
        except ModelingError as exc:
            return fail(exc)

    @router.get('/drafts')
    async def list_drafts(request: Request):
        try:
            who = await principal(request)
            return ok({'drafts': [d for d in store.list_drafts() if d['author'] == who['userId'] or
                                 who['role'] == 'operator' and d['status'] in ('ready_for_review', 'approved')]})
        except ModelingError as exc:
            return fail(exc)

    @router.post('/drafts')
    async def create_draft(request: Request):
        key = who = None
        try:
            who = await principal(request, 'write')
            data = await body(request)
            with store.transaction():
                key, replay = begin(request, who, 'create', data)
                if replay is not None:
                    return ok(replay, 201)
                draft = store.create_draft(name=data.get('name') or '', kind=data.get('type') or '',
                                           route=data.get('route') or 'parametric', params=data.get('params') or {},
                                           author=who['userId'], dynamics=data.get('dynamics'), ai_spec=data.get('aiSpec'), creation_request=key,
                                           source_declaration_value=data.get('sourceDeclaration'))
                jobs.finish(who['userId'], key, draft)
            return ok(draft, 201)
        except ModelingError as exc:
            if key and who: jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc)

    @router.get('/drafts/{draft_id}')
    async def get_draft(request: Request, draft_id: str):
        try:
            return ok(store.public(owned(draft_id, await principal(request), review=True)))
        except ModelingError as exc:
            return fail(exc)

    @router.put('/drafts/{draft_id}')
    async def update_draft(request: Request, draft_id: str):
        key = who = None
        try:
            who = await principal(request, 'write')
            data = await body(request)
            with store.transaction():
                owned(draft_id, who)
                key, replay = begin(request, who, 'update', {'draftId': draft_id, **data})
                if replay is not None: return ok(replay)
                result = store.update_draft(draft_id, name=data.get('name'), params=data.get('params'),
                                            expected_revision=data.get('expectedRevision'),
                                            dynamics=data.get('dynamics'), ai_spec=data.get('aiSpec'), operation_key=key,
                                            source_declaration_value=data.get('sourceDeclaration'))
                jobs.finish(who['userId'], key, result)
            return ok(result)
        except ModelingError as exc:
            if key and who: jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc)

    @router.post('/drafts/{draft_id}/duplicate')
    async def duplicate(request: Request, draft_id: str):
        key = who = None
        try:
            who = await principal(request, 'write')
            data = await body(request)
            with store.transaction():
                draft = owned(draft_id, who)
                key, replay = begin(request, who, 'duplicate', {'draftId': draft_id, **data})
                if replay is not None: return ok(replay, 201)
                require_revision(draft, data.get('expectedRevision'))
                result = store.duplicate(draft_id, who['userId'], creation_request=key)
                jobs.finish(who['userId'], key, result)
            return ok(result, 201)
        except ModelingError as exc:
            if key and who: jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc)

    @router.put('/drafts/{draft_id}/source-blend')
    async def upload_blend(request: Request, draft_id: str):
        temp = None
        try:
            who = await principal(request, 'write')
            before = owned(draft_id, who)
            value = request.headers.get('x-expected-revision', '')
            expected = int(value) if value.isascii() and value.isdigit() else None
            require_revision(before, expected)
            if before['status'] not in EDITABLE:
                raise ModelingError(409, '当前状态禁止替换源文件')
            hashes = request.headers.getlist('x-asset-sha256')
            if len(hashes) != 1 or len(hashes[0]) != 64:
                raise ModelingError(422, '必须携带源文件 SHA-256')
            target = store.draft_dir(draft_id) / 'source.blend'
            temp = target.with_name('upload-' + uuid.uuid4().hex + '.blend')
            total, digest = 0, hashlib.sha256()
            async with asyncio.timeout(timeout):
                with temp.open('wb') as stream:
                    async for chunk in request.stream():
                        total += len(chunk)
                        if total > MAX_BLEND_BYTES:
                            raise ModelingError(413, '.blend exceeds 64 MiB')
                        digest.update(chunk)
                        stream.write(chunk)
                    stream.flush()
                    os.fsync(stream.fileno())
            if not total or digest.hexdigest() != hashes[0]:
                raise ModelingError(422, '.blend为空或摘要不一致')
            with store.transaction():
                draft = owned(draft_id, who)
                require_revision(draft, expected)
                if draft['status'] not in EDITABLE:
                    raise ModelingError(409, '上传期间状态改变，未覆盖源文件')
                temp.replace(target)
                draft.update(sourceSha256=digest.hexdigest(), status='editing')
                store.invalidate(draft)
                draft['revision'] += 1
                return ok(store.save(draft))
        except ModelingError as exc:
            return fail(exc)
        except TimeoutError:
            return fail(ModelingError(408, 'Source upload timed out; source not committed'))
        finally:
            if temp: temp.unlink(missing_ok=True)

    @router.post('/drafts/{draft_id}/submit')
    async def submit(request: Request, draft_id: str):
        try:
            who = await principal(request, 'write')
            data = await body(request)
            draft = owned(draft_id, who)
            return ok(jobs.submit(draft, who['userId'], request.headers.get('idempotency-key', ''),
                                  data.get('expectedRevision'), data.get('sourceSha256')), 202)
        except ModelingError as exc:
            return fail(exc)

    @router.post('/drafts/{draft_id}/review')
    async def review(request: Request, draft_id: str):
        key = who = None
        try:
            who = await principal(request, 'review')
            data = await body(request)
            with store.transaction():
                draft = owned(draft_id, who, review=True)
                key, replay = begin(request, who, 'review', {'draftId': draft_id, **data})
                if replay is not None: return ok(replay)
                require_revision(draft, data.get('expectedRevision'))
                if draft['status'] != 'ready_for_review' or data.get('decision') not in ('approved', 'rejected'):
                    raise ModelingError(409, 'Only a validated delivery can be reviewed')
                _, receipt = jobs.delivery(draft)
                if data.get('deliverySha256') != receipt['deliverySha256']:
                    raise ModelingError(409, 'Review must identify the exact displayed delivery SHA-256')
                draft['review'] = {'decision': data['decision'], 'reviewer': who['userId'],
                                   'note': str(data.get('note') or '')[:500], 'at': _now(),
                                   'deliverySha256': receipt['deliverySha256'], 'files': receipt['files'],
                                   'packageSha256': receipt['packageSha256'], 'reviewedRevision': draft['revision']}
                draft['status'] = data['decision']
                draft['lastOperation'] = {'action': 'review', 'operationId': key}
                draft['revision'] += 1
                result = store.save(draft)
                jobs.finish(who['userId'], key, result)
            return ok(result)
        except ModelingError as exc:
            if key and who: jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc)

    @router.post('/drafts/{draft_id}/publish')
    async def publish(request: Request, draft_id: str):
        key = who = None
        try:
            who = await principal(request, 'publish')
            data = await body(request)
            with store.transaction():
                draft = owned(draft_id, who, review=True)
                key, replay = begin(request, who, 'publish', {'draftId': draft_id, **data})
                if replay is not None: return ok(replay)
                require_revision(draft, data.get('expectedRevision'))
                if draft['status'] != 'approved':
                    raise ModelingError(409, 'Only an approved delivery may be registered')
                root, receipt = jobs.delivery(draft)
                if (draft.get('review') or {}).get('deliverySha256') != receipt['deliverySha256']:
                    raise ModelingError(409, 'Approval does not identify this delivery')
                draft['status'] = 'publishing'
                store.save(draft)
            if not hasattr(platform, 'publish'):
                raise ModelingError(501, 'Authoritative asset publication is not configured')
            def checkpoint(state):
                with store.transaction():
                    row = jobs.operation(who['userId'], key)
                    row['phaseState'] = state
                    _atomic_json(jobs.operation_path(who['userId'], key), row)
            reference = await platform.publish(request.headers, draft=draft, root=root, operation_id=key,
                                               checkpoint=checkpoint)
            with store.transaction():
                current = store.load(draft_id)
                current.update(status='published', assetRef=reference, publishedVersion=reference['version'])
                current['revision'] += 1
                result = store.save(current)
                jobs.finish(who['userId'], key, result)
            return ok(result)
        except PlatformFailure as exc:
            if not exc.outcome_unknown and key and who:
                with store.transaction():
                    draft = store.load(draft_id)
                    draft['status'] = 'approved'
                    store.save(draft)
                    jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc, unknown=exc.outcome_unknown)
        except ModelingError as exc:
            if key and who and not getattr(exc, 'outcome_unknown', False):
                with store.transaction():
                    draft = store.load(draft_id)
                    if draft['status'] == 'publishing':
                        draft['status'] = 'approved'
                        store.save(draft)
                    jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc)

    @router.get('/drafts/{draft_id}/model.glb')
    async def model_glb(request: Request, draft_id: str):
        try:
            draft = owned(draft_id, await principal(request), review=True)
            root, receipt = jobs.delivery(draft)
            if request.query_params.get('jobId') != draft['generated']['jobId']:
                raise ModelingError(409, 'Preview must identify its generation job')
            return FileResponse(root / 'build/model.glb', media_type='model/gltf-binary',
                                headers={'X-Model-Sha256': receipt['files']['model.glb'],
                                         'X-Model-Job': draft['generated']['jobId'], 'Cache-Control': 'no-store'})
        except ModelingError as exc:
            return fail(exc)

    @router.get('/drafts/{draft_id}/package')
    async def package(request: Request, draft_id: str):
        try:
            draft = owned(draft_id, await principal(request), review=True)
            root, receipt = jobs.delivery(draft)
            return FileResponse(root / 'package.zip', filename=draft_id + '-model-package.zip',
                                media_type='application/zip', headers={'X-Package-Sha256': receipt['packageSha256'], 'Cache-Control': 'no-store'})
        except ModelingError as exc:
            return fail(exc)

    @router.get('/published')
    async def published(request: Request):
        try:
            who = await principal(request)
            # Receipts are navigation hints only; the platform is read every time.
            refs = []
            for draft in store.list_drafts():
                if draft.get('assetRef') and draft['author'] == who['userId']:
                    if not hasattr(platform, 'read_asset'):
                        raise ModelingError(501, 'Authoritative asset readback is unavailable')
                    refs.append(await platform.read_asset(request.headers, draft['assetRef']))
            return ok({'models': refs})
        except (ModelingError, PlatformFailure) as exc:
            return fail(exc)

    @router.post('/published/{model_id}/v{version}/bind')
    async def bind(request: Request, model_id: str, version: int):
        key = who = None
        try:
            who = await principal(request, 'bind')
            data = await body(request)
            draft = owned(model_id, who)
            if draft['status'] != 'published' or draft.get('publishedVersion') != version or not draft.get('assetRef'):
                raise ModelingError(409, 'Only an authoritative exact published asset can be bound')
            if not hasattr(platform, 'bind'):
                raise ModelingError(501, 'Persistent scene/task binding is unavailable; nothing was bound')
            with store.transaction():
                key, replay = begin(request, who, 'bind', {'draftId': model_id, **data})
                if replay is not None: return ok(replay)
            def checkpoint(state):
                with store.transaction():
                    row = jobs.operation(who['userId'], key)
                    row['phaseState'] = state
                    _atomic_json(jobs.operation_path(who['userId'], key), row)
            result = await platform.bind(request.headers, reference=draft['assetRef'], data=data,
                                         operation_id=key, checkpoint=checkpoint)
            jobs.finish(who['userId'], key, result)
            return ok(result)
        except (ModelingError, PlatformFailure) as exc:
            if key and who and not getattr(exc, 'outcome_unknown', False):
                jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc, unknown=getattr(exc, 'outcome_unknown', False))

    @router.post('/published/{model_id}/v{version}/import-carla')
    async def import_carla(request: Request, model_id: str, version: int):
        try:
            who = await principal(request, 'write')
            draft = owned(model_id, who)
            if draft['status'] != 'published' or draft.get('publishedVersion') != version:
                raise ModelingError(404, 'Authoritative published version not found')
            content_jobs.validate_expected(draft, await body(request))
            return JSONResponse(status_code=202, content={'code': 202, 'contract': CONTRACT,
                'engineVerified': False, 'productionAccepted': False,
                'message': '异步预检与构建已受理；未过UE/Win64/CARLA 1.0输入门禁时不会执行原生写入',
                'data': await content_jobs.submit(draft, request.headers, who['userId'], 'build',
                                                  request.headers.get('idempotency-key', ''))})
        except ModelingError as exc:
            return fail(exc)

    @router.get('/published/{model_id}/v{version}/content-pipeline')
    async def content_pipeline(request: Request, model_id: str, version: int):
        try:
            who = await principal(request)
            draft = store.load(model_id)
            if draft['status'] != 'published' or draft.get('publishedVersion') != version:
                raise ModelingError(404, '精确发布模型版本不存在')
            if draft['author'] != who['userId'] and who['role'] != 'operator':
                raise ModelingError(403, '无权读取当前模型构建状态')
            return ok(await content_jobs.status(draft, request.headers, who['userId']))
        except (ModelingError, PlatformFailure) as exc:
            return fail(exc, unknown=getattr(exc, 'outcome_unknown', False))

    @router.post('/published/{model_id}/v{version}/native-qualify')
    async def native_qualify(request: Request, model_id: str, version: int):
        try:
            who = await principal(request, 'write')
            data = await body(request)
            draft = owned(model_id, who)
            if draft['status'] != 'published' or draft.get('publishedVersion') != version:
                raise ModelingError(404, '精确发布模型版本不存在')
            content_jobs.validate_expected(draft, data)
            content_jobs.validate_qualify_request(draft, data)
            result = await content_jobs.submit(draft, request.headers, who['userId'], 'verify',
                                               request.headers.get('idempotency-key', ''))
            return ok(result, 202)
        except ModelingError as exc:
            return fail(exc)

    @router.post('/drafts/{draft_id}/blender-session')
    async def blender_session(request: Request, draft_id: str):
        from .modeling_gui import launch_gui
        key = who = None
        try:
            who = await principal(request, 'write')
            data = await body(request)
            with store.transaction():
                draft = owned(draft_id, who)
                key, replay = begin(request, who, 'blender-session', {'draftId': draft_id, **data})
                if replay is not None: return ok(replay)
                require_revision(draft, data.get('expectedRevision'))
                if draft['status'] not in EDITABLE:
                    raise ModelingError(409, 'Only editable drafts can launch Blender')
                for existing in (store.root / 'sessions').glob('*/session.json'):
                    state = json.loads(existing.read_text(encoding='utf-8'))
                    if state.get('draftId') == draft_id and state.get('status') in ('STARTING', 'READY', 'UNKNOWN'):
                        raise ModelingError(409, '此草稿已有未关闭或清理未确认的 Blender 会话，请先核对原窗口', outcome_unknown=True)
                reference_guide = data.get('referenceGuide', False)
                if not isinstance(reference_guide, bool):
                    raise ModelingError(422, 'referenceGuide must be an explicit boolean')
                draft.update(status='submitted')
                store.save(draft)
            source = store.draft_dir(draft_id) / 'source.blend'
            if not source.is_file():
                await asyncio.to_thread(run_blender_job, 'blank', draft, store)
            with store.transaction():
                draft = store.load(draft_id)
                draft.update(status='editing', sourceSha256=_sha(source))
                draft['revision'] += 1
                store.invalidate(draft)
                store.save(draft)
                session = store.root / 'sessions' / uuid.uuid4().hex
                session.mkdir(parents=True)
                blend = session / 'source.blend'
                shutil.copyfile(source, blend)
                # Windows environ lookup is case-insensitive, iteration keys are
                # not. Dropping SYSTEMROOT/WINDIR breaks native graphics loading.
                env = {k: os.environ[k] for k in ('PATH', 'SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'DISPLAY', 'XAUTHORITY',
                       'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE', 'HOMEPATH') if k in os.environ}
                base = os.environ.get('SCENE_EDITOR_PUBLIC_ORIGIN', 'http://127.0.0.1:8010')
                env.update({'AWHIL_MODELING_API': base, 'AWHIL_MODELING_DRAFT': draft_id,
                            'AWHIL_MODELING_USER': who['userId'],
                            'AWHIL_MODELING_REVISION': str(draft['revision']),
                            'AWHIL_MODELING_OPERATION': key,
                            'AWHIL_MODELING_TOKEN': request.headers['authorization'][7:],
                            'AWHIL_MODELING_PLATFORM': base.rstrip('/') + '/modeling?draftId=' + draft_id})
            if reference_guide:
                # Optional guides alter only the GUI working copy. They cannot
                # mutate an approved source or satisfy delivery validation.
                working = ModelingStore(session / 'reference-work')
                guide_source = working.draft_dir(draft_id) / 'source.blend'
                guide_source.parent.mkdir(parents=True)
                shutil.copyfile(blend, guide_source)
                await asyncio.to_thread(run_blender_job, 'add-reference', draft, working)
                blend = guide_source
            gui = await launch_gui(blender_executable(), blend, BLENDER_ADDON, env, session)
            result = {'draftId': draft_id, 'revision': draft['revision'], 'pid': gui['pid'],
                      'guiStatus': gui['status'],
                      'referenceGuideRequested': reference_guide,
                      'referenceGuideAdded': reference_guide,
                      'startMode': 'blank-from-scratch' if not draft.get('generated') else 'uploaded-source',
                      'detail': 'Blender UI event loop and plugin confirmed ready; edits require authenticated revision-checked upload'}
            with store.transaction():
                jobs.finish(who['userId'], key, result)
            return ok(result)
        except (ModelingError, OSError) as exc:
            if not isinstance(exc, ModelingError): exc = ModelingError(501, 'Blender GUI failed to start')
            if key and who and not getattr(exc, 'outcome_unknown', False):
                with store.transaction():
                    draft = store.load(draft_id)
                    if draft['status'] == 'submitted':
                        draft['status'] = 'editing'
                        store.save(draft)
                    jobs.finish(who['userId'], key, None, error={'status': exc.status, 'message': str(exc)})
            return fail(exc)

    return router
