"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/test-plans')
    async def list_test_plans(projectId: str | None=_runtime.Query(None), status: str | None=_runtime.Query(None)):
        out = list(_runtime.test_plans.values())
        if projectId is not None:
            out = [p for p in out if p.get('projectId') == projectId]
        if status is not None:
            out = [p for p in out if p.get('status') == status]
        return _runtime.ok({'testPlans': out})
    _runtime.list_test_plans = list_test_plans

    @router.post('/api/v1/test-plans')
    async def create_test_plan(request: _runtime.Request, body: _runtime.TestPlanCreate):
        actor = _runtime._require_perm(request, 'write')
        if not body.projectId or body.projectId not in _runtime.projects:
            return _runtime.err(400, f'projectId: project {body.projectId} not found')
        if _runtime.projects[body.projectId].get('status') == 'archived':
            return _runtime.err(400, 'projectId: project is archived')
        cases, norm_issues = _runtime._normalize_plan_cases_or_err(body.cases or [])
        issues = norm_issues + _runtime._validate_plan_cases(cases)
        if issues:
            return _runtime.err(400, '; '.join(issues))
        now = _runtime._now()
        rec = {'id': str(_runtime.uuid.uuid4()), 'projectId': body.projectId, 'name': (body.name or '').strip() or 'Untitled Test Plan', 'cases': cases, 'status': 'draft', 'version': 1, 'createdAt': now, 'updatedAt': now}
        _runtime.test_plans[rec['id']] = rec
        _runtime._mgmt_persist('test-plans', rec['id'], None)
        _runtime._audit(actor, 'create', 'test-plan', rec['id'], rec['name'])
        return _runtime.ok(rec)
    _runtime.create_test_plan = create_test_plan

    @router.get('/api/v1/test-plans/{plan_id}')
    async def get_test_plan(plan_id: str):
        rec = _runtime.test_plans.get(plan_id)
        if not rec:
            raise _runtime.HTTPException(404, f'test plan {plan_id} not found')
        return _runtime.ok(rec)
    _runtime.get_test_plan = get_test_plan

    @router.put('/api/v1/test-plans/{plan_id}')
    async def update_test_plan(request: _runtime.Request, plan_id: str, body: _runtime.TestPlanUpdate):
        actor = _runtime._require_perm(request, 'write')
        rec = _runtime.test_plans.get(plan_id)
        if not rec:
            raise _runtime.HTTPException(404, f'test plan {plan_id} not found')
        if rec.get('status') == 'archived':
            return _runtime.err(400, 'test plan is archived and cannot be modified')
        if body.status is not None and body.status not in _runtime.PLAN_STATUSES:
            return _runtime.err(400, f"status: must be one of {', '.join(_runtime.PLAN_STATUSES)}")
        normalized_cases = None
        if body.cases is not None:
            normalized_cases, norm_issues = _runtime._normalize_plan_cases_or_err(body.cases)
            issues = norm_issues + _runtime._validate_plan_cases(normalized_cases)
            if issues:
                return _runtime.err(400, '; '.join(issues))
        previous = _runtime.copy.deepcopy(rec)
        if body.name is not None:
            rec['name'] = body.name.strip() or rec['name']
        if normalized_cases is not None:
            rec['cases'] = normalized_cases
            rec['version'] = int(rec.get('version') or 1) + 1
        if body.status is not None:
            rec['status'] = body.status
        rec['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('test-plans', plan_id, previous)
        _runtime._audit(actor, 'update', 'test-plan', plan_id, rec['name'])
        return _runtime.ok(rec)
    _runtime.update_test_plan = update_test_plan

    @router.delete('/api/v1/test-plans/{plan_id}')
    async def delete_test_plan(request: _runtime.Request, plan_id: str):
        actor = _runtime._require_perm(request, 'delete')
        rec = _runtime.test_plans.get(plan_id)
        if not rec:
            raise _runtime.HTTPException(404, f'test plan {plan_id} not found')
        refs = [t for t in _runtime.test_tasks.values() if t.get('testPlanId') == plan_id]
        if refs:
            return _runtime.err(400, f'test plan is referenced by {len(refs)} task(s): ' + '; '.join((f"'{t.get('name')}'" for t in refs[:5])))
        del _runtime.test_plans[plan_id]
        _runtime.management_store.delete('test-plans', plan_id)
        _runtime._audit(actor, 'delete', 'test-plan', plan_id, rec['name'])
        return _runtime.ok({'deleted': plan_id})
    _runtime.delete_test_plan = delete_test_plan

    @router.post('/api/v1/test-plans/{plan_id}/generate-tasks')
    async def generate_tasks_from_plan(request: _runtime.Request, plan_id: str, body: dict):
        """Generate one task per plan case, inheriting the dynamics binding.
    
        Inheritance order: generation-request executionConfig (template) <
        case executionConfig < case-level dynamicsBinding/resourceVersions.
        Formal generated tasks without an inherited binding are rejected
        before any task is created; a later failure rolls back created tasks.
        """
        actor = _runtime._require_perm(request, 'write')
        plan = _runtime.test_plans.get(plan_id)
        if not plan:
            raise _runtime.HTTPException(404, f'test plan {plan_id} not found')
        if plan.get('status') == 'archived':
            return _runtime.err(400, '测试计划已归档，不能生成任务')
        if set(body) - {'algorithmVersionId', 'executionConfig', 'evaluationConfig', 'namePrefix'}:
            return _runtime.err(400, '生成参数只支持 algorithmVersionId、executionConfig、evaluationConfig、namePrefix')
        cases, norm_issues = _runtime._normalize_plan_cases_or_err(plan.get('cases') or [])
        if norm_issues:
            return _runtime.err(400, '; '.join(norm_issues))
        if cases != (plan.get('cases') or []):
            previous_plan = _runtime.copy.deepcopy(plan)
            plan['cases'] = cases
            plan.setdefault('version', 1)
            _runtime._mgmt_persist('test-plans', plan_id, previous_plan)
        if not cases:
            return _runtime.err(400, '测试计划没有用例，不能生成任务')
        template = body.get('executionConfig') or {}
        if not isinstance(template, dict):
            return _runtime.err(400, 'executionConfig: must be an object')
        bodies = []
        for i, case in enumerate(cases):
            if not isinstance(case, dict) or not isinstance(case.get('executionConfig') or {}, dict):
                return _runtime.err(400, f'cases[{i}].executionConfig: must be an object')
            cfg = _runtime._overlay_execution_config(_runtime.copy.deepcopy(template), case.get('executionConfig') or {})
            _runtime._overlay_execution_config(cfg, {key: case[key] for key in ('dynamicsBinding', 'resourceVersions') if key in case})
            if _runtime._has_cloud_markers(cfg):
                return _runtime.err(400, f'cases[{i}]: 计划生成暂不支持四车云控任务，请在云控入口逐车绑定动力学档案创建')
            try:
                binding = _runtime.binding_from_config(cfg)
                if binding is not None:
                    _runtime.freeze_binding_resources(binding, _runtime.resources)
            except ValueError as exc:
                return _runtime.err(400, f'cases[{i}].dynamicsBinding: {exc}')
            name = case.get('name') or f"{plan.get('name') or '测试计划'}-用例{i + 1}"
            if body.get('namePrefix'):
                name = f"{body['namePrefix']}{name}"
            bodies.append(_runtime.TestTaskCreate(projectId=plan['projectId'], name=name, scenarioVersionId=case.get('scenarioVersionId'), algorithmVersionId=case.get('algorithmVersionId') or body.get('algorithmVersionId'), testPlanId=plan_id, executionConfig=cfg, evaluationConfig=case.get('evaluationConfig') or body.get('evaluationConfig')))
        created = []
        for i, task_body in enumerate(bodies):
            result = await _runtime._create_test_task_record(actor, task_body)
            if isinstance(result, _runtime.JSONResponse):
                for rec in created:
                    _runtime.test_tasks.pop(rec['id'], None)
                    _runtime.management_store.delete('test-tasks', rec['id'])
                detail = _runtime.json.loads(result.body)['message']
                return _runtime.err(400, f'cases[{i}]: {detail}')
            identity = _runtime.business_loop.plan_case_identity(plan, cases[i])
            previous = _runtime.copy.deepcopy(result)
            result['planCase'] = identity
            result['requirementIds'] = list(identity['requirementIds'])
            result.setdefault('frozenInputs', {})['planCase'] = _runtime.copy.deepcopy(identity)
            result['frozenInputsHash'] = _runtime.content_hash(result['frozenInputs'])
            result['updatedAt'] = _runtime._now()
            _runtime._mgmt_persist('test-tasks', result['id'], previous)
            created.append(result)
        _runtime._audit(actor, 'generate', 'test-plan', plan_id, f'{len(created)} task(s)')
        return _runtime.ok({'testPlanId': plan_id, 'count': len(created), 'tasks': [_runtime._task_view(rec) for rec in created]})
    _runtime.generate_tasks_from_plan = generate_tasks_from_plan

    @router.get('/api/v1/test-tasks')
    async def list_test_tasks(projectId: str | None=_runtime.Query(None), status: str | None=_runtime.Query(None)):
        out = [_runtime._task_view(t) for t in _runtime.test_tasks.values()]
        if projectId is not None:
            out = [t for t in out if t.get('projectId') == projectId]
        if status is not None:
            out = [t for t in out if t.get('status') == status]
        return _runtime.ok({'testTasks': out})
    _runtime.list_test_tasks = list_test_tasks

    @router.post('/api/v1/test-tasks')
    async def create_test_task(request: _runtime.Request, body: _runtime.TestTaskCreate):
        actor = _runtime._require_perm(request, 'write')
        result = await _runtime._create_test_task_record(actor, body)
        return result if isinstance(result, _runtime.JSONResponse) else _runtime.ok(_runtime._task_view(result))
    _runtime.create_test_task = create_test_task

    @router.put('/api/v1/test-tasks/{task_id}')
    async def update_test_task(request: _runtime.Request, task_id: str, body: _runtime.TestTaskUpdate):
        """Edit a draft task (full replacement, same shape as create).
    
        Only a draft that has never run may change: once submitted, the frozen
        binding is history. Formal configs must (re)bind dynamics profiles —
        this is also how a historical formal-unbound draft is repaired.
        Four-VUT cloud tasks are not edited here; recreate them in the cloud
        entrance so V1-V4 bindings and the fleet snapshot stay consistent.
        """
        actor = _runtime._require_perm(request, 'write')
        task = _runtime.test_tasks.get(task_id)
        if not task:
            raise _runtime.HTTPException(404, f'测试任务不存在：{task_id}')
        if body.expectedUpdatedAt is not None and body.expectedUpdatedAt != task.get('updatedAt'):
            return _runtime.err(409, '任务已被其他操作更新（版本冲突），请刷新后核对再编辑', status=409)
        status = _runtime._task_derived_status(task)
        if task.get('status') != 'draft' or status != 'draft' or task.get('runIds') or task.get('runSnapshotHashes'):
            return _runtime.err(409, f'仅草稿且未运行的任务可编辑；已提交/运行/已产生 Run 的任务绑定已冻结，请另建任务（当前状态：{status}）', status=409)
        if _runtime.is_fleet(task) or _runtime._has_cloud_markers(task.get('executionConfig')) or _runtime._has_cloud_markers(body.executionConfig):
            return _runtime.err(409, '四车云控任务不在任务页编辑：逐车动力学绑定与冻结快照须一致，请在云控入口重新创建任务', status=409)
        result = _runtime._build_single_test_task_record(body, existing=task)
        if isinstance(result, _runtime.JSONResponse):
            return result
        previous = _runtime.copy.deepcopy(task)
        _runtime.test_tasks[task_id] = result
        _runtime._mgmt_persist('test-tasks', task_id, previous)
        _runtime._audit(actor, 'update', 'test-task', task_id, result['name'])
        return _runtime.ok(_runtime._task_view(result))
    _runtime.update_test_task = update_test_task

    @router.get('/api/v1/test-tasks/{task_id}')
    async def get_test_task(task_id: str):
        task = _runtime.test_tasks.get(task_id)
        if not task:
            raise _runtime.HTTPException(404, f'test task {task_id} not found')
        return _runtime.ok(_runtime._task_view(task))
    _runtime.get_test_task = get_test_task

    @router.get('/api/v1/test-tasks/{task_id}/preflight')
    async def test_task_execution_preflight(task_id: str):
        if _runtime.is_fleet(_runtime.test_tasks.get(task_id)):
            return _runtime.ok(await _runtime.fleet_runs.preflight(_runtime.test_tasks[task_id]))
        return _runtime.ok(await _runtime.manager.execution_preflight({'taskId': task_id}))
    _runtime.test_task_execution_preflight = test_task_execution_preflight

    @router.post('/api/v1/test-tasks/{task_id}/submit')
    async def submit_test_task(request: _runtime.Request, task_id: str):
        actor = _runtime._require_perm(request, 'write')
        task = _runtime.test_tasks.get(task_id)
        if not task:
            raise _runtime.HTTPException(404, f'test task {task_id} not found')
        status = _runtime._task_derived_status(task)
        if status not in ('draft', 'completed', 'failed', 'cancelled', 'incomplete'):
            raise _runtime.HTTPException(409, f'state: cannot submit a task in state {status} (expected draft or a terminal state)')
        record = await _runtime._submit_test_task(task)
        _runtime._audit(actor, 'submit', 'test-task', task_id, f"run {record.get('runId')}")
        return _runtime.ok(_runtime._task_view(task))
    _runtime.submit_test_task = submit_test_task

    @router.post('/api/v1/test-tasks/{task_id}/cancel')
    async def cancel_test_task(request: _runtime.Request, task_id: str):
        actor = _runtime._require_perm(request, 'write')
        task = _runtime.test_tasks.get(task_id)
        if not task:
            raise _runtime.HTTPException(404, f'test task {task_id} not found')
        if _runtime.is_fleet(task):
            raise _runtime.HTTPException(409, '请在云控页停止四车 Run 并核对恢复回执')
        status = _runtime._task_derived_status(task)
        if status not in ('submitted', 'running', 'paused'):
            raise _runtime.HTTPException(409, f'state: cannot cancel a task in state {status} (expected submitted/running/paused)')
        previous = _runtime.copy.deepcopy(task)
        live = _runtime.manager.run_record
        if live and live.get('runId') in (task.get('runIds') or []) and (live['state'] in ('RUNNING', 'PAUSED')):
            await _runtime.manager.stop_run()
        task['status'] = 'cancelled'
        task['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('test-tasks', task_id, previous)
        _runtime._audit(actor, 'cancel', 'test-task', task_id, task.get('name') or '')
        return _runtime.ok(_runtime._task_view(task))
    _runtime.cancel_test_task = cancel_test_task

    @router.post('/api/v1/test-tasks/{task_id}/retry')
    async def retry_test_task(request: _runtime.Request, task_id: str):
        actor = _runtime._require_perm(request, 'write')
        task = _runtime.test_tasks.get(task_id)
        if not task:
            raise _runtime.HTTPException(404, f'test task {task_id} not found')
        status = _runtime._task_derived_status(task)
        if status not in ('completed', 'failed', 'cancelled', 'incomplete'):
            raise _runtime.HTTPException(409, f'state: cannot retry a task in state {status} (expected a terminal state)')
        record = await _runtime._submit_test_task(task)
        _runtime._audit(actor, 'retry', 'test-task', task_id, f"run {record.get('runId')}")
        return _runtime.ok(_runtime._task_view(task))
    _runtime.retry_test_task = retry_test_task
    return router
