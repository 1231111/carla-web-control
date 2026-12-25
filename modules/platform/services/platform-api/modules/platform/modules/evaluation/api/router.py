"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/metrics')
    async def list_metrics():
        return _runtime.ok({'metrics': [_runtime._public_metric(_runtime.metric_latest[mid]) for mid in sorted(_runtime.metric_latest)]})
    _runtime.list_metrics = list_metrics

    @router.post('/api/v1/metrics')
    async def create_metric(request: _runtime.Request, body: _runtime.MetricCreate):
        actor = _runtime._require_perm(request, 'write')
        metric_id = (body.id or '').strip()
        if not metric_id:
            return _runtime.err(400, 'id: required')
        if metric_id in _runtime.metric_latest:
            return _runtime.err(400, f"id: metric '{metric_id}' already exists")
        if not (body.category or '').strip():
            return _runtime.err(400, 'category: required')
        if not (body.name or '').strip():
            return _runtime.err(400, 'name: required')
        if body.threshold is None:
            return _runtime.err(400, 'threshold: required')
        if body.rule not in _runtime._METRIC_RULES:
            return _runtime.err(400, f"rule: must be one of {', '.join(_runtime._METRIC_RULES)}")
        if body.type not in _runtime._METRIC_TYPES:
            return _runtime.err(400, f"type: must be one of {', '.join(_runtime._METRIC_TYPES)}")
        now = _runtime._now()
        rec = {'id': _runtime._metric_key(metric_id, 1), 'metricId': metric_id, 'version': 1, 'category': body.category, 'name': body.name, 'type': body.type, 'description': body.description or '', 'dataSource': body.dataSource or '', 'formula': body.formula or '', 'unit': body.unit or '', 'threshold': body.threshold, 'rule': body.rule, 'validity': body.validity or 'valid', 'createdAt': now, 'updatedAt': now}
        try:
            _runtime.evaluation_store.save('metrics', rec)
        except OSError as exc:
            raise _runtime.HTTPException(500, f'failed to persist metrics: {exc}')
        _runtime.metric_defs[metric_id, 1] = rec
        _runtime.metric_latest[metric_id] = rec
        _runtime._audit(actor, 'create', 'metric', metric_id)
        return _runtime.ok(_runtime._public_metric(rec))
    _runtime.create_metric = create_metric

    @router.get('/api/v1/metrics/{metric_id}')
    async def get_metric(metric_id: str, version: int | None=_runtime.Query(None, ge=1)):
        if version is not None:
            rec = _runtime.metric_defs.get((metric_id, version))
            if not rec:
                raise _runtime.HTTPException(404, f"metric '{metric_id}' version {version} not found")
            return _runtime.ok(_runtime._public_metric(rec))
        rec = _runtime.metric_latest.get(metric_id)
        if not rec:
            raise _runtime.HTTPException(404, f"metric '{metric_id}' not found")
        return _runtime.ok(_runtime._public_metric(rec))
    _runtime.get_metric = get_metric

    @router.put('/api/v1/metrics/{metric_id}')
    async def update_metric(request: _runtime.Request, metric_id: str, body: _runtime.MetricUpdate):
        actor = _runtime._require_perm(request, 'write')
        current = _runtime.metric_latest.get(metric_id)
        if not current:
            raise _runtime.HTTPException(404, f"metric '{metric_id}' not found")
        if body.rule is not None and body.rule not in _runtime._METRIC_RULES:
            return _runtime.err(400, f"rule: must be one of {', '.join(_runtime._METRIC_RULES)}")
        if body.type is not None and body.type not in _runtime._METRIC_TYPES:
            return _runtime.err(400, f"type: must be one of {', '.join(_runtime._METRIC_TYPES)}")
        changes = {}
        for field in ('category', 'name', 'type', 'description', 'dataSource', 'formula', 'unit', 'threshold', 'rule', 'validity'):
            value = getattr(body, field)
            if value is not None and value != current.get(field):
                changes[field] = value
        if not changes:
            return _runtime.err(400, 'no changes: update changes nothing')
        version = int(current.get('version', 1)) + 1
        now = _runtime._now()
        rec = dict(current, **changes)
        rec['id'] = _runtime._metric_key(metric_id, version)
        rec['metricId'] = metric_id
        rec['version'] = version
        rec['updatedAt'] = now
        try:
            _runtime.evaluation_store.save('metrics', rec)
        except OSError as exc:
            raise _runtime.HTTPException(500, f'failed to persist metrics: {exc}')
        _runtime.metric_defs[metric_id, version] = rec
        _runtime.metric_latest[metric_id] = rec
        _runtime._audit(actor, 'update', 'metric', metric_id, f"version {version} ({', '.join(sorted(changes))})")
        return _runtime.ok(_runtime._public_metric(rec))
    _runtime.update_metric = update_metric

    @router.get('/api/v1/evaluation-rules')
    async def list_evaluation_rules():
        rules = sorted(_runtime.eval_rules.values(), key=lambda r: r.get('createdAt') or '', reverse=True)
        return _runtime.ok({'evaluationRules': rules})
    _runtime.list_evaluation_rules = list_evaluation_rules

    @router.post('/api/v1/evaluation-rules')
    async def create_evaluation_rule(request: _runtime.Request, body: _runtime.RuleCreate):
        actor = _runtime._require_perm(request, 'write')
        metrics = body.metrics or []
        if not metrics or not isinstance(metrics, list):
            return _runtime.err(400, 'metrics: must be a non-empty list')
        unknown = [m for m in metrics if m not in _runtime.metric_latest]
        if unknown:
            return _runtime.err(400, f"metrics: unknown metric(s): {', '.join(unknown)}")
        required = body.required or []
        if not isinstance(required, list):
            return _runtime.err(400, 'required: must be a list')
        outside = [m for m in required if m not in metrics]
        if outside:
            return _runtime.err(400, f"required: not in metrics: {', '.join(outside)}")
        max_n = 0
        for rule in _runtime.eval_rules.values():
            try:
                max_n = max(max_n, int(str(rule.get('version') or '').lstrip('v')))
            except ValueError:
                continue
        now = _runtime._now()
        rule = {'id': str(_runtime.uuid.uuid4()), 'version': f'v{max_n + 1}', 'metrics': list(metrics), 'required': list(required), 'note': body.note or '', 'createdAt': now, 'updatedAt': now}
        try:
            _runtime.evaluation_store.save('evaluation-rules', rule)
        except OSError as exc:
            raise _runtime.HTTPException(500, f'failed to persist evaluation-rules: {exc}')
        _runtime.eval_rules[rule['id']] = rule
        _runtime._audit(actor, 'create', 'evaluation-rule', rule['id'], f"version {rule['version']}")
        return _runtime.ok(rule)
    _runtime.create_evaluation_rule = create_evaluation_rule

    @router.get('/api/v1/evaluation-rules/{rule_id}')
    async def get_evaluation_rule(rule_id: str):
        rule = _runtime.eval_rules.get(rule_id)
        if not rule:
            raise _runtime.HTTPException(404, f"evaluation rule '{rule_id}' not found")
        return _runtime.ok(rule)
    _runtime.get_evaluation_rule = get_evaluation_rule

    @router.post('/api/v1/runs/{run_id}/evaluate')
    async def evaluate_run_endpoint(request: _runtime.Request, run_id: str, body: _runtime.EvaluateRequest | None=None):
        actor = _runtime._require_perm(request, 'write')
        live, history = _runtime._find_terminal_run(run_id)
        if live is None and history is None:
            raise _runtime.HTTPException(404, f'run {run_id} not found')
        state = (live or {}).get('state') or (history or {}).get('runState')
        if state not in _runtime.RUN_TERMINAL:
            raise _runtime.HTTPException(409, f'state: cannot evaluate a run in state {state} (expected a terminal state)')
        record = await _runtime._execute_evaluation(run_id, actor.get('id'), body)
        _runtime._audit(actor, 'evaluate', 'evaluation', record['id'], f"run {run_id} verdict {record['verdict']}")
        return _runtime.ok(record)
    _runtime.evaluate_run_endpoint = evaluate_run_endpoint

    @router.get('/api/v1/evaluations/{evaluation_id}')
    async def get_evaluation(evaluation_id: str):
        rec = _runtime.evaluations.get(evaluation_id)
        if not rec:
            raise _runtime.HTTPException(404, f"evaluation '{evaluation_id}' not found")
        return _runtime.ok(rec)
    _runtime.get_evaluation = get_evaluation

    @router.get('/api/v1/evaluations')
    async def list_evaluations(runId: str | None=_runtime.Query(None), taskId: str | None=_runtime.Query(None)):
        items = sorted(_runtime.evaluations.values(), key=lambda r: r.get('createdAt') or '', reverse=True)
        if runId is not None:
            items = [r for r in items if r.get('runId') == runId]
        if taskId is not None:
            items = [r for r in items if r.get('taskId') == taskId]
        return _runtime.ok({'evaluations': items})
    _runtime.list_evaluations = list_evaluations

    @router.get('/api/v1/test-tasks/{task_id}/evaluation')
    async def get_task_evaluation(task_id: str):
        task = _runtime.test_tasks.get(task_id)
        if not task:
            raise _runtime.HTTPException(404, f'test task {task_id} not found')
        per_run: list[dict] = []
        for run_id in task.get('runIds') or []:
            runs_evals = [e for e in _runtime.evaluations.values() if e.get('runId') == run_id]
            runs_evals.sort(key=lambda e: e.get('createdAt') or '', reverse=True)
            latest = runs_evals[0] if runs_evals else None
            per_run.append({'runId': run_id, 'evaluationId': latest.get('id') if latest else None, **({'brakeStatus': latest['emergencyStop']['status']} if latest and (latest.get('emergencyStop') or {}).get('runId') == run_id else {}), 'verdict': latest.get('verdict') if latest else 'not_evaluated', 'counts': latest.get('counts') if latest else None, 'ruleVersion': latest.get('ruleVersion') if latest else None, 'createdAt': latest.get('createdAt') if latest else None})
        evaluated = [p for p in per_run if p['verdict'] != 'not_evaluated']
        verdict = _runtime._task_evaluation_verdict(per_run)
        return _runtime.ok({'taskId': task_id, 'verdict': verdict, 'runs': per_run, 'evaluatedRuns': len(evaluated), 'totalRuns': len(per_run)})
    _runtime.get_task_evaluation = get_task_evaluation
    return router
