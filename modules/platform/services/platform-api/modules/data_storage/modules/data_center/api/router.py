"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/data-center/data-plane')
    async def data_center_data_plane():
        """阶段4：C1/L1 数据面只读聚合状态；未配置/分区时降级，不影响管理面。"""
        return _runtime.ok({'services': await _runtime.asyncio.to_thread(_runtime.data_plane.status), 'productionAccepted': False})
    _runtime.data_center_data_plane = data_center_data_plane

    @router.get('/api/v1/data-center/data-plane/runs/{run_id}/raw-manifest')
    async def data_center_data_plane_manifest(run_id: str):
        """阶段4：已封存原始清单只读查询（replay→archive→ingest）；无任一层持有 → 404。"""
        try:
            result = await _runtime.asyncio.to_thread(_runtime.data_plane.run_manifest, run_id)
        except ValueError:
            raise _runtime.HTTPException(400, f'invalid run id: {run_id}')
        if result is None:
            raise _runtime.HTTPException(404, f'sealed manifest not found: {run_id}')
        if result['source'] is None:
            raise _runtime.HTTPException(503, 'data plane unavailable')
        return _runtime.ok(result)
    _runtime.data_center_data_plane_manifest = data_center_data_plane_manifest

    @router.get('/api/v1/data-center/overview')
    async def data_center_overview():
        """数据总览：九类计数与总量（编目现场派生，无单独索引文件）。"""
        entries = _runtime.build_catalog(_runtime._data_center_ctx())
        view = _runtime.catalog_overview(entries)
        live = _runtime.manager.run_record
        view['liveRun'] = {'runId': live.get('runId'), 'state': live.get('state')} if live else None
        return _runtime.ok(view)
    _runtime.data_center_overview = data_center_overview

    @router.get('/api/v1/data-center/catalog')
    async def data_center_catalog(category: str | None=_runtime.Query(None), projectId: str | None=_runtime.Query(None), taskId: str | None=_runtime.Query(None), runId: str | None=_runtime.Query(None), from_: str | None=_runtime.Query(None, alias='from'), to: str | None=_runtime.Query(None), limit: int=_runtime.Query(50, ge=1, le=200), offset: int=_runtime.Query(0, ge=0)):
        """编目查询（分页；范围无数据返回空列表，不 404）。"""
        if category is not None and category not in ('Scene', 'Vehicle', 'Control', 'Trajectory', 'Sensor', 'Event', 'Log', 'Metric', 'Report'):
            raise _runtime.HTTPException(400, f'unknown catalog category: {category}')
        entries = _runtime.build_catalog(_runtime._data_center_ctx())
        filtered = _runtime.filter_catalog(entries, category=category, project_id=projectId, task_id=taskId, run_id=runId, from_iso=from_, to_iso=to)
        page, total = _runtime.paginate(filtered, limit, offset)
        return _runtime.ok({'entries': page, 'total': total, 'limit': limit, 'offset': offset})
    _runtime.data_center_catalog = data_center_catalog

    @router.get('/api/v1/data-center/lineage/{run_id}')
    async def data_center_lineage(run_id: str):
        """一 Run 的完整关联链；缺失环节标 missing；Run 未知 → 404。"""
        chain = _runtime.build_lineage(run_id, _runtime._data_center_ctx())
        if chain is None:
            raise _runtime.HTTPException(404, f'run not found: {run_id}')
        return _runtime.ok(chain)
    _runtime.data_center_lineage = data_center_lineage

    @router.get('/api/v1/data-center/archive-policies')
    async def list_archive_policies():
        """归档策略列表（创建时间升序）。"""
        out = sorted(_runtime.archive_policies.values(), key=lambda p: p.get('createdAt') or '')
        return _runtime.ok({'archivePolicies': out, 'total': len(out)})
    _runtime.list_archive_policies = list_archive_policies

    @router.post('/api/v1/data-center/archive-policies')
    async def create_archive_policy(request: _runtime.Request, body: _runtime.ArchivePolicyCreate):
        """新建归档策略（写操作；默认保留 90 天，可配置）。"""
        actor = _runtime._require_perm(request, 'write')
        retention = body.retentionDays if body.retentionDays is not None else _runtime.DEFAULT_RETENTION_DAYS
        if not isinstance(retention, int) or not 1 <= retention <= 3650:
            raise _runtime.HTTPException(400, 'retentionDays must be an integer 1-3650')
        scope = body.scope if isinstance(body.scope, dict) else {'type': 'all'}
        if scope.get('type') not in ('all', 'project'):
            raise _runtime.HTTPException(400, "scope.type must be 'all' or 'project'")
        if scope.get('type') == 'project' and (not scope.get('projectId')):
            raise _runtime.HTTPException(400, "scope.projectId is required for type 'project'")
        if scope.get('type') == 'project' and scope.get('projectId') not in _runtime.projects:
            raise _runtime.HTTPException(404, f"project not found: {scope.get('projectId')}")
        now = _runtime._now()
        policy = {'id': str(_runtime.uuid.uuid4()), 'scope': scope, 'retentionDays': retention, 'enabled': True if body.enabled is None else bool(body.enabled), 'createdAt': now, 'createdBy': actor.get('id')}
        _runtime.archive_policies[policy['id']] = policy
        _runtime._dc_persist('archive-policies', _runtime.archive_policies, policy['id'], None)
        _runtime._audit(actor, 'data-center.archive-policy.create', 'archive-policy', policy['id'], f'retentionDays={retention}')
        return _runtime.ok(policy)
    _runtime.create_archive_policy = create_archive_policy

    @router.delete('/api/v1/data-center/archive-policies/{policy_id}')
    async def delete_archive_policy(request: _runtime.Request, policy_id: str):
        """删除归档策略（仅 admin；不删已生成的归档清单）。"""
        actor = _runtime._require_perm(request, 'delete')
        if policy_id not in _runtime.archive_policies:
            raise _runtime.HTTPException(404, f'archive policy not found: {policy_id}')
        previous = _runtime.archive_policies.pop(policy_id)
        try:
            _runtime.data_center_store.delete('archive-policies', policy_id)
        except OSError as exc:
            _runtime.archive_policies[policy_id] = previous
            raise _runtime.HTTPException(500, f'failed to delete archive policy: {exc}')
        _runtime._audit(actor, 'data-center.archive-policy.delete', 'archive-policy', policy_id, '')
        return _runtime.ok({'deleted': policy_id})
    _runtime.delete_archive_policy = delete_archive_policy

    @router.get('/api/v1/data-center/archives')
    async def list_archives(limit: int=_runtime.Query(50, ge=1, le=200), offset: int=_runtime.Query(0, ge=0)):
        """归档清单列表（分页，归档时间倒序）。"""
        out = sorted(_runtime.archives.values(), key=lambda a: a.get('archivedAt') or '', reverse=True)
        page, total = _runtime.paginate(out, limit, offset)
        return _runtime.ok({'archives': page, 'total': total, 'limit': limit, 'offset': offset})
    _runtime.list_archives = list_archives

    @router.post('/api/v1/data-center/archive')
    async def archive_run(request: _runtime.Request, body: dict):
        """归档一终态 Run（写操作；生成清单，不复制帧数据）。
    
        仅终态 Run 可归档（运行中 → 409）；同一 Run 重复归档 → 400。
        """
        actor = _runtime._require_perm(request, 'write')
        try:
            _runtime.data_plane.require_local_writer('archive create')
        except PermissionError as exc:
            raise _runtime.HTTPException(409, str(exc))
        run_id = body.get('runId') if isinstance(body, dict) else None
        policy_id = body.get('policyId') if isinstance(body, dict) else None
        if not run_id:
            raise _runtime.HTTPException(400, 'runId is required')
        policy = None
        if policy_id:
            policy = _runtime.archive_policies.get(policy_id)
            if policy is None:
                raise _runtime.HTTPException(404, f'archive policy not found: {policy_id}')
        if any((a.get('runId') == run_id for a in _runtime.archives.values())):
            raise _runtime.HTTPException(400, f'run already archived: {run_id}')
        live, history = _runtime._find_terminal_run(run_id)
        replay = None
        try:
            replay = _runtime.replay_store.load(run_id)
        except (FileNotFoundError, ValueError):
            replay = None
        if live is None and history is None and (replay is None):
            raise _runtime.HTTPException(404, f'run not found: {run_id}')
        state = (live or {}).get('state') or (history or {}).get('runState') or (replay or {}).get('terminalState')
        if state in ('RUNNING', 'PAUSED', 'CREATED', 'VALIDATING', 'INITIALIZING', 'READY'):
            raise _runtime.HTTPException(409, f'only terminal runs can be archived (state: {state})')
        now = _runtime._now()
        manifest = _runtime.build_archive_record(run_id, policy, _runtime._data_center_ctx(), now)
        manifest['id'] = str(_runtime.uuid.uuid4())
        manifest['createdBy'] = actor.get('id')
        _runtime.archives[manifest['id']] = manifest
        _runtime._dc_persist('archives', _runtime.archives, manifest['id'], None)
        _runtime._audit(actor, 'data-center.archive', 'archive', manifest['id'], f'runId={run_id}')
        return _runtime.ok(manifest)
    _runtime.archive_run = archive_run

    @router.delete('/api/v1/data-center/archives/{archive_id}')
    async def delete_archive(request: _runtime.Request, archive_id: str):
        """删除归档清单（仅 admin；只删清单，不动原始场景/回放/测评记录）。"""
        actor = _runtime._require_perm(request, 'delete')
        try:
            _runtime.data_plane.require_local_writer('archive delete')
        except PermissionError as exc:
            raise _runtime.HTTPException(409, str(exc))
        if archive_id not in _runtime.archives:
            raise _runtime.HTTPException(404, f'archive not found: {archive_id}')
        previous = _runtime.archives.pop(archive_id)
        try:
            _runtime.data_center_store.delete('archives', archive_id)
        except OSError as exc:
            _runtime.archives[archive_id] = previous
            raise _runtime.HTTPException(500, f'failed to delete archive: {exc}')
        _runtime._audit(actor, 'data-center.archive.delete', 'archive', archive_id, f"runId={previous.get('runId')}")
        return _runtime.ok({'deleted': archive_id})
    _runtime.delete_archive = delete_archive

    @router.get('/api/v1/data-center/exports')
    async def list_exports(limit: int=_runtime.Query(50, ge=1, le=200), offset: int=_runtime.Query(0, ge=0)):
        """导出作业列表（分页，创建时间倒序；不含载荷）。"""
        out = sorted(_runtime.export_jobs.values(), key=lambda j: j.get('createdAt') or '', reverse=True)
        page, total = _runtime.paginate(out, limit, offset)
        return _runtime.ok({'exports': page, 'total': total, 'limit': limit, 'offset': offset})
    _runtime.list_exports = list_exports

    @router.post('/api/v1/data-center/exports')
    async def create_export(request: _runtime.Request, body: _runtime.ExportCreate):
        """新建导出作业（写操作；同步生成，失败记 failed 不抛 500）。
    
        scope：{runId? | taskId? | from?/to?}；format：json/csv/scenario/
        trajectory/metrics/logs/pdf。
        """
        actor = _runtime._require_perm(request, 'write')
        fmt = body.format
        if fmt not in _runtime.EXPORT_FORMATS:
            raise _runtime.HTTPException(400, f"unsupported export format: {fmt} (supported: {', '.join(_runtime.EXPORT_FORMATS)})")
        scope = body.scope if isinstance(body.scope, dict) else {}
        now = _runtime._now()
        trace_id = str(_runtime.uuid.uuid4())
        job = {'id': str(_runtime.uuid.uuid4()), 'scope': scope, 'format': fmt, 'status': 'ready', 'fileName': None, 'mediaType': None, 'fileSize': 0, 'recordCount': 0, 'missing': [], 'reason': None, 'traceId': trace_id, 'createdAt': now, 'createdBy': actor.get('id')}
        _runtime.export_jobs[job['id']] = job
        try:
            file_name, media_type, content, missing, count = _runtime.build_export(scope, fmt, _runtime._data_center_ctx(), trace_id)
            _runtime.data_center_store.save_payload(job['id'], content)
            job.update({'fileName': file_name, 'mediaType': media_type, 'fileSize': len(content), 'recordCount': count, 'missing': missing})
        except Exception as exc:
            _runtime.logger.warning('P18 export failed (job %s): %s', job['id'], exc, exc_info=True)
            job.update({'status': 'failed', 'reason': str(exc)})
            try:
                _runtime.data_center_store.delete_payload(job['id'])
            except OSError:
                pass
        _runtime._dc_persist('export-jobs', _runtime.export_jobs, job['id'], None)
        _runtime._audit(actor, 'data-center.export', 'export-job', job['id'], f"format={fmt} status={job['status']} records={job.get('recordCount', 0)}")
        return _runtime.ok(job)
    _runtime.create_export = create_export

    @router.get('/api/v1/data-center/exports/{job_id}')
    async def get_export(job_id: str):
        """取导出作业：ready → 文件流（Content-Disposition + 追踪头）；
        failed → 作业记录（含原因）；不存在 → 404。"""
        job = _runtime.export_jobs.get(job_id)
        if job is None:
            raise _runtime.HTTPException(404, f'export job not found: {job_id}')
        if job.get('status') != 'ready':
            return _runtime.ok(job)
        try:
            content = _runtime.data_center_store.load_payload(job_id)
        except FileNotFoundError:
            raise _runtime.HTTPException(404, f'export file not found: {job_id}')
        headers = {'Content-Disposition': f"attachment; filename={job.get('fileName') or 'export.bin'}", 'X-Trace-Id': job.get('traceId') or '', 'X-Export-Missing': str(len(job.get('missing') or []))}
        return _runtime.Response(content=content, media_type=job.get('mediaType') or 'application/octet-stream', headers=headers)
    _runtime.get_export = get_export

    @router.delete('/api/v1/data-center/exports/{job_id}')
    async def delete_export(request: _runtime.Request, job_id: str):
        """删除导出作业（仅 admin；记录 + 载荷文件一起删）。"""
        actor = _runtime._require_perm(request, 'delete')
        if job_id not in _runtime.export_jobs:
            raise _runtime.HTTPException(404, f'export job not found: {job_id}')
        previous = _runtime.export_jobs.pop(job_id)
        try:
            _runtime.data_center_store.delete('export-jobs', job_id)
            _runtime.data_center_store.delete_payload(job_id)
        except OSError as exc:
            _runtime.export_jobs[job_id] = previous
            raise _runtime.HTTPException(500, f'failed to delete export job: {exc}')
        _runtime._audit(actor, 'data-center.export.delete', 'export-job', job_id, f"format={previous.get('format')}")
        return _runtime.ok({'deleted': job_id})
    _runtime.delete_export = delete_export

    @router.post('/api/v1/data-center/cleanup')
    async def cleanup_data_center(request: _runtime.Request, body: _runtime.CleanupRequest):
        """数据中心清理（仅 admin）。
    
        默认（confirm 不为 true）只返回影响汇总（dryRun）；confirm=true
        才执行。执行时有运行中 Run → 409。只删过期归档清单与过期/失败
        导出作业文件，永不删原始场景/回放/测评记录。
        """
        actor = _runtime._require_perm(request, 'delete')
        now = _runtime._now()
        archive_sizes = {a.get('id'): _runtime.data_center_store.file_size('archives', a.get('id')) for a in _runtime.archives.values()}
        impact = _runtime.cleanup_impact(list(_runtime.archives.values()), list(_runtime.export_jobs.values()), now, archive_sizes)
        if not body.confirm:
            return _runtime.ok({**impact, 'dryRun': True, 'executed': False})
        try:
            _runtime.data_plane.require_local_writer('data-center cleanup')
        except PermissionError as exc:
            raise _runtime.HTTPException(409, str(exc))
        if _runtime._is_live_running():
            raise _runtime.HTTPException(409, 'cannot clean up while a Run is RUNNING or PAUSED')
        deleted_archives = 0
        deleted_jobs = 0
        freed = 0
        for archive_id in impact['archives']['ids']:
            rec = _runtime.archives.pop(archive_id, None)
            if rec is None:
                continue
            size = archive_sizes.get(archive_id) or 0
            try:
                _runtime.data_center_store.delete('archives', archive_id)
            except OSError as exc:
                _runtime.logger.warning('P18 cleanup: archive %s not deleted: %s', archive_id, exc)
                _runtime.archives[archive_id] = rec
                continue
            deleted_archives += 1
            freed += int(size)
        for job_id in impact['exportJobs']['ids']:
            rec = _runtime.export_jobs.pop(job_id, None)
            if rec is None:
                continue
            try:
                _runtime.data_center_store.delete('export-jobs', job_id)
                _runtime.data_center_store.delete_payload(job_id)
            except OSError as exc:
                _runtime.logger.warning('P18 cleanup: export job %s not deleted: %s', job_id, exc)
                _runtime.export_jobs[job_id] = rec
                continue
            deleted_jobs += 1
            freed += int(rec.get('fileSize') or 0)
        _runtime._audit(actor, 'data-center.cleanup', 'data-center', 'cleanup', f'deletedArchives={deleted_archives} deletedExportJobs={deleted_jobs} freedBytes={freed}')
        return _runtime.ok({**impact, 'dryRun': False, 'executed': True, 'deletedArchives': deleted_archives, 'deletedExportJobs': deleted_jobs, 'freedBytes': freed})
    _runtime.cleanup_data_center = cleanup_data_center
    return router
