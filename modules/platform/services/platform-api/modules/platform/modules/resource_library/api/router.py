"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/dynamics/capability-matrix')
    async def dynamics_capability_matrix(response: _runtime.Response):
        """CARLA 1.0 / 0.9.16 parameter capability matrix (single source of truth)."""
        response.headers['Cache-Control'] = 'no-store'
        return _runtime.ok(_runtime.capability_matrix())
    _runtime.dynamics_capability_matrix = dynamics_capability_matrix

    @router.get('/api/v1/dynamics/report/{run_id}')
    async def dynamics_report(run_id: str):
        report = _runtime._dynamics_report_for_run(run_id)
        if report is None:
            raise _runtime.HTTPException(404, f'Run {run_id} 无动力学报告证据')
        return _runtime.ok({'runId': run_id, 'dynamicsReport': report})
    _runtime.dynamics_report = dynamics_report

    @router.get('/api/v1/resources')
    async def list_resources(type: str | None=_runtime.Query(None)):
        out = [r for r in _runtime.resources.values() if r.get('type') != _runtime.ASSET_RESOURCE_TYPE]
        if type is not None:
            out = [r for r in out if r.get('type') == type]
        return _runtime.ok({'resources': out})
    _runtime.list_resources = list_resources

    @router.post('/api/v1/resources')
    async def create_resource(request: _runtime.Request, body: _runtime.ResourceCreate):
        actor = _runtime._require_perm(request, 'write')
        if body.type == _runtime.ASSET_RESOURCE_TYPE:
            return _runtime.err(409, 'actor-asset 必须通过专用资产接口登记')
        if body.type not in _runtime.RESOURCE_TYPES:
            return _runtime.err(400, f"type: must be one of {', '.join(_runtime.RESOURCE_TYPES)}")
        config = body.config or {}
        issues = _runtime._validate_resource_config(body.type, config)
        if issues:
            return _runtime.err(400, '; '.join(issues))
        now = _runtime._now()
        rec = {'id': str(_runtime.uuid.uuid4()), 'type': body.type, 'name': (body.name or '').strip() or 'Untitled Resource', 'version': 1, 'config': config, 'capabilities': _runtime._resource_capabilities(body.type, config), 'status': 'active', 'history': [], 'createdAt': now, 'updatedAt': now}
        _runtime.resources[rec['id']] = rec
        _runtime._mgmt_persist('resources', rec['id'], None)
        _runtime._audit(actor, 'create', 'resource', rec['id'], rec['name'])
        return _runtime.ok(rec)
    _runtime.create_resource = create_resource

    @router.get('/api/v1/resources/{resource_id}')
    async def get_resource(resource_id: str):
        rec = _runtime.resources.get(resource_id)
        if not rec:
            raise _runtime.HTTPException(404, f'resource {resource_id} not found')
        if rec.get('type') == _runtime.ASSET_RESOURCE_TYPE:
            raise _runtime.HTTPException(404, 'actor-asset 只能通过专用资产接口读取')
        refs = _runtime._resource_references(resource_id)
        return _runtime.ok({**rec, 'referenceCount': len(refs), 'referencedBy': refs})
    _runtime.get_resource = get_resource

    @router.get('/api/v1/resources/{resource_id}/export')
    async def export_resource(resource_id: str):
        rec = _runtime.resources.get(resource_id)
        if not rec:
            raise _runtime.HTTPException(404, f'resource {resource_id} not found')
        if rec.get('type') == _runtime.ASSET_RESOURCE_TYPE:
            raise _runtime.HTTPException(404, 'actor-asset 只能通过专用资产接口导出')
        payload = {'format': 'aw-hil-resource-export', 'formatVersion': 1, 'exportedAt': _runtime._now(), 'resource': rec}
        filename = _runtime.re.sub('[^A-Za-z0-9_.-]+', '_', rec.get('name') or resource_id) + '.json'
        return _runtime.JSONResponse(content=payload, headers={'Content-Disposition': f'attachment; filename="{filename}"'})
    _runtime.export_resource = export_resource

    @router.post('/api/v1/resources/import')
    async def import_resource(request: _runtime.Request, body: dict):
        actor = _runtime._require_perm(request, 'write')
        inner = body
        if isinstance(body.get('resource'), dict):
            inner = body['resource']
        elif 'resource' in body:
            return _runtime.err(400, "invalid import: 'resource' must be an object")
        if not isinstance(inner, dict):
            return _runtime.err(400, 'invalid import: body must be an object')
        unknown = sorted(set(inner) - {'id', 'type', 'name', 'config', 'version', 'status', 'history', 'createdAt', 'updatedAt', 'capabilities'})
        if unknown:
            return _runtime.err(400, 'invalid import: unknown field(s) ' + ', '.join(unknown))
        if inner.get('type') == _runtime.ASSET_RESOURCE_TYPE:
            return _runtime.err(409, 'actor-asset 必须通过专用资产接口导入')
        if inner.get('type') not in _runtime.RESOURCE_TYPES:
            return _runtime.err(400, f"type: must be one of {', '.join(_runtime.RESOURCE_TYPES)}")
        if inner.get('name') is not None and (not isinstance(inner['name'], str)):
            return _runtime.err(400, 'invalid import: name must be a string')
        config = inner.get('config') or {}
        issues = _runtime._validate_resource_config(inner['type'], config)
        if issues:
            return _runtime.err(400, '; '.join(issues))
        now = _runtime._now()
        rec = {'id': str(_runtime.uuid.uuid4()), 'type': inner['type'], 'name': (inner.get('name') or '').strip() or 'Imported Resource', 'version': 1, 'config': config, 'capabilities': _runtime._resource_capabilities(inner['type'], config), 'status': 'active', 'history': [], 'createdAt': now, 'updatedAt': now}
        _runtime.resources[rec['id']] = rec
        _runtime._mgmt_persist('resources', rec['id'], None)
        _runtime._audit(actor, 'import', 'resource', rec['id'], rec['name'])
        return _runtime.ok(rec)
    _runtime.import_resource = import_resource

    @router.put('/api/v1/resources/{resource_id}')
    async def update_resource(request: _runtime.Request, resource_id: str, body: _runtime.ResourceUpdate):
        actor = _runtime._require_perm(request, 'write')
        rec = _runtime.resources.get(resource_id)
        if not rec:
            raise _runtime.HTTPException(404, f'resource {resource_id} not found')
        if rec.get('type') == _runtime.ASSET_RESOURCE_TYPE:
            return _runtime.err(409, 'actor-asset 只能通过专用资产接口更新')
        if body.config is not None:
            issues = _runtime._validate_resource_config(rec['type'], body.config)
            if issues:
                return _runtime.err(400, '; '.join(issues))
            if rec['type'] == 'vehicle':
                try:
                    if 'nativePhysics' in rec['config'] or 'nativePhysics' in body.config:
                        if rec['version'] != body.expectedVersion:
                            raise ValueError('expectedVersion must match the current native mass revision')
                        if rec['config'].get('nativePhysics', {}).get('blueprintId') != body.config.get('nativePhysics', {}).get('blueprintId'):
                            raise ValueError('create a separate resource to change the native mass blueprint or model type')
                    _runtime.vehicle_physics.check_profile_update(rec['config'], body.config, rec['version'], body.expectedVersion)
                except ValueError as exc:
                    return _runtime.err(409, str(exc), status=409)
        if rec['type'] == 'vehicle' and body.config is not None and (body.config != rec['config']):
            next_history = ([{'version': rec['version']}] + rec.get('history', []))[:_runtime.RESOURCE_HISTORY_LIMIT]
            retained = {rec['version'] + 1, *(row['version'] for row in next_history)}
            blocked = [ref for ref in _runtime._resource_references(resource_id) if type(ref.get('resourceVersion')) is int and ref['resourceVersion'] not in retained]
            if blocked:
                return _runtime.err(409, '更新将淘汰被车辆资产或场景引用的动力学版本，请另建档案', status=409)
        previous = _runtime.copy.deepcopy(rec)
        if body.name is not None:
            rec['name'] = body.name.strip() or rec['name']
        if body.config is not None:
            if body.config != rec['config']:
                rec['history'] = ([{'version': rec['version'], 'config': rec['config'], 'updatedAt': rec['updatedAt']}] + rec.get('history', []))[:_runtime.RESOURCE_HISTORY_LIMIT]
                rec['version'] = rec['version'] + 1
                rec['config'] = body.config
                rec['capabilities'] = _runtime._resource_capabilities(rec['type'], body.config)
        rec['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('resources', resource_id, previous)
        _runtime._audit(actor, 'update', 'resource', resource_id, rec['name'])
        return _runtime.ok(rec)
    _runtime.update_resource = update_resource

    @router.delete('/api/v1/resources/{resource_id}')
    async def delete_resource(request: _runtime.Request, resource_id: str):
        actor = _runtime._require_perm(request, 'delete')
        rec = _runtime.resources.get(resource_id)
        if not rec:
            raise _runtime.HTTPException(404, f'resource {resource_id} not found')
        if rec.get('type') == _runtime.ASSET_RESOURCE_TYPE:
            return _runtime.err(409, 'actor-asset 只能通过专用资产接口退役')
        refs = _runtime._resource_references(resource_id)
        if refs:
            return _runtime.err(400, f'resource is referenced by {len(refs)} item(s): ' + '; '.join((f"{r['type']} '{r.get('name')}'" for r in refs[:5])))
        del _runtime.resources[resource_id]
        _runtime.management_store.delete('resources', resource_id)
        _runtime._audit(actor, 'delete', 'resource', resource_id, rec['name'])
        return _runtime.ok({'deleted': resource_id})
    _runtime.delete_resource = delete_resource
    return router
