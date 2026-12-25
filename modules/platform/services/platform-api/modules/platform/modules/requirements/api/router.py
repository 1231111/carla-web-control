"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/requirements')
    async def list_requirements(projectId: str | None=_runtime.Query(None), status: str | None=_runtime.Query(None)):
        out = list(_runtime.requirements.values())
        if projectId is not None:
            out = [r for r in out if r.get('projectId') == projectId]
        if status is not None:
            out = [r for r in out if r.get('status') == status]
        return _runtime.ok({'requirements': out})
    _runtime.list_requirements = list_requirements

    @router.post('/api/v1/requirements')
    async def create_requirement(request: _runtime.Request, body: _runtime.RequirementCreate):
        actor = _runtime._require_perm(request, 'write')
        if not body.projectId or body.projectId not in _runtime.projects:
            return _runtime.err(400, f'projectId: project {body.projectId} not found')
        status = body.status or 'draft'
        if status not in _runtime.business_loop.REQUIREMENT_STATUSES:
            return _runtime.err(400, f"status: must be one of {', '.join(_runtime.business_loop.REQUIREMENT_STATUSES)}")
        if body.code and any((r.get('projectId') == body.projectId and r.get('code') == body.code for r in _runtime.requirements.values())):
            return _runtime.err(400, f'code: {body.code} already exists in project')
        now = _runtime._now()
        rec = {'id': str(_runtime.uuid.uuid4()), 'projectId': body.projectId, 'code': (body.code or '').strip() or None, 'title': (body.title or '').strip() or '未命名需求', 'description': body.description or '', 'status': status, 'version': 1, 'createdAt': now, 'updatedAt': now}
        _runtime.requirements[rec['id']] = rec
        _runtime._mgmt_persist('requirements', rec['id'], None)
        _runtime._audit(actor, 'create', 'requirement', rec['id'], rec['title'])
        return _runtime.ok(rec)
    _runtime.create_requirement = create_requirement

    @router.get('/api/v1/requirements/{requirement_id}')
    async def get_requirement(requirement_id: str):
        rec = _runtime.requirements.get(requirement_id)
        if not rec:
            raise _runtime.HTTPException(404, f'requirement {requirement_id} not found')
        return _runtime.ok(rec)
    _runtime.get_requirement = get_requirement

    @router.put('/api/v1/requirements/{requirement_id}')
    async def update_requirement(request: _runtime.Request, requirement_id: str, body: _runtime.RequirementUpdate):
        actor = _runtime._require_perm(request, 'write')
        rec = _runtime.requirements.get(requirement_id)
        if not rec:
            raise _runtime.HTTPException(404, f'requirement {requirement_id} not found')
        if body.status is not None and body.status not in _runtime.business_loop.REQUIREMENT_STATUSES:
            return _runtime.err(400, f"status: must be one of {', '.join(_runtime.business_loop.REQUIREMENT_STATUSES)}")
        previous = _runtime.copy.deepcopy(rec)
        for field in ('code', 'title', 'description', 'status'):
            value = getattr(body, field)
            if value is not None:
                rec[field] = value.strip() if isinstance(value, str) else value
        rec['version'] = int(rec.get('version') or 1) + 1
        rec['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('requirements', requirement_id, previous)
        _runtime._audit(actor, 'update', 'requirement', requirement_id, rec['title'])
        return _runtime.ok(rec)
    _runtime.update_requirement = update_requirement

    @router.delete('/api/v1/requirements/{requirement_id}')
    async def delete_requirement(request: _runtime.Request, requirement_id: str):
        actor = _runtime._require_perm(request, 'delete')
        rec = _runtime.requirements.get(requirement_id)
        if not rec:
            raise _runtime.HTTPException(404, f'requirement {requirement_id} not found')
        refs = [p for p in _runtime.test_plans.values() if any((requirement_id in (c.get('requirementIds') or []) for c in p.get('cases') or []))]
        if refs:
            return _runtime.err(400, f'requirement is referenced by {len(refs)} test plan(s)')
        del _runtime.requirements[requirement_id]
        _runtime.management_store.delete('requirements', requirement_id)
        _runtime._audit(actor, 'delete', 'requirement', requirement_id, rec['title'])
        return _runtime.ok({'deleted': requirement_id})
    _runtime.delete_requirement = delete_requirement

    @router.get('/api/v1/requirements/{requirement_id}/traceability')
    async def requirement_traceability(requirement_id: str):
        rec = _runtime.requirements.get(requirement_id)
        if not rec:
            raise _runtime.HTTPException(404, f'requirement {requirement_id} not found')
        return _runtime.ok(_runtime.business_loop.traceability(rec, list(_runtime.test_plans.values()), list(_runtime.test_tasks.values()), list(_runtime.defects.values())))
    _runtime.requirement_traceability = requirement_traceability

    @router.get('/api/v1/defects')
    async def list_defects(projectId: str | None=_runtime.Query(None), status: str | None=_runtime.Query(None)):
        out = list(_runtime.defects.values())
        if projectId is not None:
            out = [d for d in out if d.get('projectId') == projectId]
        if status is not None:
            out = [d for d in out if d.get('status') == status]
        return _runtime.ok({'defects': out})
    _runtime.list_defects = list_defects

    @router.post('/api/v1/defects')
    async def create_defect(request: _runtime.Request, body: _runtime.DefectCreate):
        actor = _runtime._require_perm(request, 'write')
        if not body.projectId or body.projectId not in _runtime.projects:
            return _runtime.err(400, f'projectId: project {body.projectId} not found')
        severity = body.severity or 'major'
        if severity not in _runtime.business_loop.DEFECT_SEVERITIES:
            return _runtime.err(400, f"severity: must be one of {', '.join(_runtime.business_loop.DEFECT_SEVERITIES)}")
        for rid in body.requirementIds or []:
            if rid not in _runtime.requirements:
                return _runtime.err(400, f'requirementIds: requirement {rid} not found')
        if body.taskId and body.taskId not in _runtime.test_tasks:
            return _runtime.err(400, f'taskId: task {body.taskId} not found')
        now = _runtime._now()
        rec = {'id': str(_runtime.uuid.uuid4()), 'projectId': body.projectId, 'title': (body.title or '').strip() or '未命名缺陷', 'description': body.description or '', 'severity': severity, 'status': 'open', 'requirementIds': list(body.requirementIds or []), 'taskId': body.taskId, 'runId': body.runId, 'owner': body.owner, 'remediation': None, 'retestTaskId': None, 'retestVerdict': None, 'reason': None, 'history': [{'status': 'open', 'at': now, 'by': actor.get('id')}], 'createdAt': now, 'updatedAt': now}
        _runtime.defects[rec['id']] = rec
        _runtime._mgmt_persist('defects', rec['id'], None)
        _runtime._audit(actor, 'create', 'defect', rec['id'], rec['title'])
        return _runtime.ok(rec)
    _runtime.create_defect = create_defect

    @router.get('/api/v1/defects/{defect_id}')
    async def get_defect(defect_id: str):
        rec = _runtime.defects.get(defect_id)
        if not rec:
            raise _runtime.HTTPException(404, f'defect {defect_id} not found')
        return _runtime.ok(rec)
    _runtime.get_defect = get_defect

    @router.put('/api/v1/defects/{defect_id}')
    async def update_defect(request: _runtime.Request, defect_id: str, body: _runtime.DefectUpdate):
        actor = _runtime._require_perm(request, 'write')
        rec = _runtime.defects.get(defect_id)
        if not rec:
            raise _runtime.HTTPException(404, f'defect {defect_id} not found')
        if body.severity is not None and body.severity not in _runtime.business_loop.DEFECT_SEVERITIES:
            return _runtime.err(400, f"severity: must be one of {', '.join(_runtime.business_loop.DEFECT_SEVERITIES)}")
        if body.retestTaskId and body.retestTaskId not in _runtime.test_tasks:
            return _runtime.err(400, f'retestTaskId: task {body.retestTaskId} not found')
        if body.retestVerdict is not None and body.retestVerdict not in ('passed', 'failed'):
            return _runtime.err(400, 'retestVerdict: must be passed or failed')
        target = body.status or rec['status']
        verdict = body.retestVerdict if body.retestVerdict is not None else rec.get('retestVerdict')
        problem = _runtime.business_loop.defect_transition(rec['status'], target, retest_verdict=verdict, reason=body.reason if body.reason is not None else rec.get('reason'))
        if problem:
            return _runtime.err(409, problem, status=409)
        previous = _runtime.copy.deepcopy(rec)
        for field in ('title', 'description', 'severity', 'owner', 'remediation', 'retestTaskId', 'retestVerdict', 'reason'):
            value = getattr(body, field)
            if value is not None:
                rec[field] = value
        if target != rec['status']:
            rec['status'] = target
            rec.setdefault('history', []).append({'status': target, 'at': _runtime._now(), 'by': actor.get('id'), 'remediation': rec.get('remediation'), 'retestTaskId': rec.get('retestTaskId'), 'retestVerdict': rec.get('retestVerdict')})
        rec['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('defects', defect_id, previous)
        _runtime._audit(actor, 'update', 'defect', defect_id, f"{rec['title']} -> {rec['status']}")
        return _runtime.ok(rec)
    _runtime.update_defect = update_defect

    @router.get('/api/v1/acceptances')
    async def list_acceptances(projectId: str | None=_runtime.Query(None)):
        out = list(_runtime.acceptances.values())
        if projectId is not None:
            out = [a for a in out if a.get('projectId') == projectId]
        return _runtime.ok({'acceptances': out})
    _runtime.list_acceptances = list_acceptances

    @router.post('/api/v1/acceptances')
    async def create_acceptance(request: _runtime.Request, body: _runtime.AcceptanceCreate):
        actor = _runtime._require_perm(request, 'write')
        if not body.projectId or body.projectId not in _runtime.projects:
            return _runtime.err(400, f'projectId: project {body.projectId} not found')
        if not (body.signer or '').strip():
            return _runtime.err(400, 'signer: 验收签字人必填')
        project_requirements = [r for r in _runtime.requirements.values() if r.get('projectId') == body.projectId]
        project_defects = [d for d in _runtime.defects.values() if d.get('projectId') == body.projectId]
        blockers = _runtime.business_loop.acceptance_blockers(project_requirements, project_defects)
        if blockers:
            return _runtime.err(409, '验收门禁未通过：' + '；'.join(blockers), status=409)
        now = _runtime._now()
        rec = {'id': str(_runtime.uuid.uuid4()), 'projectId': body.projectId, 'name': (body.name or '').strip() or '项目验收', 'signer': body.signer.strip(), 'note': body.note or '', 'status': 'signed', 'requirementIds': [r['id'] for r in project_requirements], 'defectIds': [d['id'] for d in project_defects], 'signedAt': now, 'createdAt': now, 'updatedAt': now}
        _runtime.acceptances[rec['id']] = rec
        _runtime._mgmt_persist('acceptances', rec['id'], None)
        _runtime._audit(actor, 'sign', 'acceptance', rec['id'], f"{rec['name']} signer={rec['signer']}")
        return _runtime.ok(rec)
    _runtime.create_acceptance = create_acceptance

    @router.get('/api/v1/acceptances/{acceptance_id}')
    async def get_acceptance(acceptance_id: str):
        rec = _runtime.acceptances.get(acceptance_id)
        if not rec:
            raise _runtime.HTTPException(404, f'acceptance {acceptance_id} not found')
        return _runtime.ok(rec)
    _runtime.get_acceptance = get_acceptance
    return router
