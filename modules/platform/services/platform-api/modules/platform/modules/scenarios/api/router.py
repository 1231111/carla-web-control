"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    async def validate_assets_for_write(snapshot, existing=None):
        from ..contracts.official_scene_contract import is_native_editor_document
        from .official import current_native_source
        doc=(((snapshot or {}).get('metadata') or {}).get('authoringDocument') or {}).get('document')
        before=_runtime.copy.deepcopy(existing) if existing is not None else None
        source=await current_native_source(_runtime.gateway_client) if is_native_editor_document(doc) else None
        # Preserve the existing single-writer no-await admission/mutation
        # section. Moving registry/file admission to another thread would let
        # an asset retire between its check and this scenario's publication.
        _runtime._validate_scene_assets(snapshot, native_source=source)
        if existing is not None and (_runtime.scenarios.get(existing.get('id')) is not existing or existing!=before):
            raise _runtime.HTTPException(412,'场景在原生目录核验期间已变化，未写入，请重新加载并核对原文')

    @router.get('/api/v1/scenarios')
    async def list_scenarios(projectId: str | None=_runtime.Query(None), status: str | None=_runtime.Query(None), summary: bool=_runtime.Query(False), offset: int=_runtime.Query(0, ge=0, le=1000000), limit: int=_runtime.Query(100, ge=1, le=200)):
        out = [{**scenario, 'snapshotSchemaVersion': (scenario.get('snapshot') or {}).get('schemaVersion')} for scenario in _runtime.scenarios.values()]
        if projectId is not None:
            out = [s for s in out if s.get('projectId') == projectId]
        if status is not None:
            out = [s for s in out if s.get('status') == status]
        for scenario in out:
            _runtime._validate_scene_assets(scenario.get('snapshot'), verify_files=False)
        if summary is True:
            out.sort(key=lambda row: (row.get('name') or '', row['id']))
            total = len(out)
            keys = ('id', 'name', 'version', 'currentVersionId', 'map', 'status', 'updatedAt')
            rows = [{**{key: _runtime.copy.deepcopy(row.get(key)) for key in keys}, 'sourceKind': 'native' if _runtime.is_native(row.get('snapshot')) else 'authored' if _runtime.is_authored(row.get('snapshot')) else 'legacy'} for row in out[offset:offset + limit]]
            return _runtime.ok({'scenarios': rows, 'total': total, 'offset': offset, 'limit': limit})
        return _runtime.ok({'scenarios': out})
    _runtime.list_scenarios = list_scenarios

    @router.post('/api/v1/scenarios')
    async def create_scenario(request: _runtime.Request, body: _runtime.ScenarioCreate):
        actor = _runtime._require_perm(request, 'write')
        assign_err = _runtime._validate_scenario_assignment(body.projectId, body.code, body.status)
        if assign_err:
            return _runtime.err(400, assign_err)
        rerr = _runtime._validate_resource_ids(body.resourceIds)
        if rerr:
            return _runtime.err(400, rerr)
        now = _runtime._now()
        sc_id = str(_runtime.uuid.uuid4())
        if body.snapshot is not None:
            issues = _runtime.validate_scene_snapshot(body.snapshot)
            if issues:
                return _runtime.err(400, 'invalid snapshot: ' + '; '.join((f'{i.field}: {i.message}' for i in issues)))
            snap = _runtime.parse_scene_snapshot(body.snapshot)
            snap['sceneId'] = sc_id
            map_id = snap['map']['nativeName'].rsplit('/', 1)[-1] if _runtime.is_native(snap) else snap['map']['mapId']
            env = snap['nativeWeather'] if _runtime.is_native(snap) else snap['environment']
        else:
            map_id = (body.map or {}).get('mapId') or 'Town03'
            env = body.environment or {'weather': 'clear', 'roadFriction': 0.8}
            snap = _runtime.default_snapshot(sc_id, body.name or 'Untitled Scenario', map_id, weather=env.get('weather', 'clear'), road_friction=float(env.get('roadFriction', 0.8)), created_by='user', created_at=now).model_dump(mode='json')
        try:
            _runtime.check_authoring_fields(snap, body.model_dump(exclude_unset=True))
        except ValueError as exc:
            return _runtime.err(400, str(exc))
        code = body.code.strip() if body.code else _runtime._unique_scenario_code(body.projectId or None, _runtime._derive_scenario_code(body.name, sc_id))
        sc = {'id': sc_id, 'name': body.name or 'Untitled Scenario', 'category': body.category or 'urban', 'tags': body.tags or [], 'version': 1, 'engine': body.engine or 'CARLA', 'map': body.map or {'mapId': map_id}, 'environment': _runtime.copy.deepcopy(env) if _runtime.is_native(snap) else body.environment or {'weather': 'clear', 'roadFriction': 0.8}, 'snapshot': snap, 'currentVersionId': None, 'createdAt': now, 'updatedAt': now, 'projectId': body.projectId or None, 'code': code, 'status': body.status or 'active', 'resourceIds': body.resourceIds or []}
        if _runtime.is_authored(snap):
            _runtime.require_explicit_author(request)
            await validate_assets_for_write(snap)
            sc.update(_runtime.copy.deepcopy(_runtime.authoring_fields(snap)))
        snap['metadata']['name'] = sc['name']
        _runtime.scenarios[sc['id']] = sc
        rec = _runtime._new_version_record(sc)
        _runtime.scenario_versions.setdefault(sc['id'], []).append(rec)
        sc['currentVersionId'] = rec['id']
        try:
            _runtime._persist_scenario(sc['id'])
        except OSError as exc:
            _runtime.scenarios.pop(sc['id'], None)
            _runtime.scenario_versions.pop(sc['id'], None)
            return _runtime.err(500, f'failed to persist scenario: {exc}')
        _runtime._audit(actor, 'create', 'scenario', sc['id'], sc.get('name') or '')
        return _runtime.ok(sc)
    _runtime.create_scenario = create_scenario

    @router.post('/api/v1/scenarios/capture-existing')
    async def capture_existing_scenario(request: _runtime.Request, body: _runtime.CaptureExistingScenarioRequest):
        actor = _runtime._require_perm(request, 'write')
        name = body.name.strip()
        if not name or not _runtime.same_gateway(body.expectedGateway, body.expectedGateway):
            return _runtime.err(400, 'capture requires a name and complete current gateway/source/sensor identities')
        scenario_id = str(_runtime.uuid.uuid4())
        try:
            captured = await _runtime.gateway_client.execute_request('POST', '/api/engine/execution/capture', {'sceneId': scenario_id, 'name': name, 'expectedGateway': _runtime.copy.deepcopy(body.expectedGateway)})
        except _runtime.EngineGatewayError as exc:
            raise _runtime.HTTPException(503, 'native capture unavailable: ' + str(exc)) from None
        if type(captured) is not dict or set(captured) != {'snapshot', 'profileHash', 'observedAt', 'limitations'} or type(captured['profileHash']) is not str or (not _runtime.re.fullmatch('[0-9a-f]{64}', captured['profileHash'])) or (type(captured['observedAt']) not in (int, float)) or (not 0 <= captured['observedAt'] <= 2 ** 53 - 1) or (not _runtime.math.isfinite(captured['observedAt'])) or (type(captured['limitations']) is not list) or (len(captured['limitations']) > 64) or any((type(item) is not str or not item.strip() or len(item) > 1024 for item in captured['limitations'])):
            raise _runtime.HTTPException(502, 'native capture response is invalid; no scenario was saved')
        issues = _runtime.validate_scene_snapshot(captured['snapshot'])
        if issues or not _runtime.is_native(captured['snapshot']):
            raise _runtime.HTTPException(502, 'native capture snapshot failed strict validation; no scenario was saved')
        snapshot = _runtime.parse_scene_snapshot(captured['snapshot'])
        if snapshot['sceneId'] != scenario_id or snapshot['metadata']['name'] != name or snapshot['captureEvidence']['observedAt'] != captured['observedAt'] or (not _runtime.same_gateway(body.expectedGateway, snapshot['identity'])):
            raise _runtime.HTTPException(502, 'native capture identity or request binding differs; no scenario was saved')
        now = _runtime._now()
        native_name = snapshot['map']['nativeName']
        scenario = {'id': scenario_id, 'name': name, 'category': 'native-existing', 'tags': ['CARLA', 'native-capture'], 'version': 1, 'engine': 'CARLA', 'map': {'mapId': native_name.rsplit('/', 1)[-1], 'nativeName': native_name}, 'environment': _runtime.copy.deepcopy(snapshot['nativeWeather']), 'snapshot': snapshot, 'currentVersionId': None, 'createdAt': now, 'updatedAt': now, 'projectId': None, 'code': _runtime._unique_scenario_code(None, _runtime._derive_scenario_code(name, scenario_id)), 'status': 'active', 'resourceIds': [], 'capture': {'profileHash': captured['profileHash'], 'observedAt': captured['observedAt'], 'limitations': _runtime.copy.deepcopy(captured['limitations'])}}
        scenario['snapshotSchemaVersion'] = snapshot['schemaVersion']
        record = _runtime._new_version_record(scenario, created_by=actor.get('id') or 'user')
        scenario['currentVersionId'] = record['id']
        _runtime.scenarios[scenario_id] = scenario
        _runtime.scenario_versions[scenario_id] = [record]
        try:
            _runtime._persist_scenario(scenario_id)
        except OSError:
            _runtime.scenarios.pop(scenario_id, None)
            _runtime.scenario_versions.pop(scenario_id, None)
            raise _runtime.HTTPException(500, 'native capture could not be persisted; no business record was retained') from None
        _runtime._audit(actor, 'capture-existing', 'scenario', scenario_id, name)
        return _runtime.ok(scenario)
    _runtime.capture_existing_scenario = capture_existing_scenario

    @router.post('/api/v1/scenarios/import')
    async def import_scenario(request: _runtime.Request, body: dict):
        actor = _runtime._require_perm(request, 'write')
        inner = body
        if isinstance(body.get('scenario'), dict):
            wrapper_issues = _runtime._unknown_keys(body, {'scenario', 'versions', 'format', 'formatVersion', 'exportedAt'}, '')
            if wrapper_issues:
                return _runtime.err(400, 'invalid import: ' + '; '.join((f'{i.field}: {i.message}' for i in wrapper_issues)))
            inner = body['scenario']
        elif 'scenario' in body:
            return _runtime.err(400, "invalid import: 'scenario' must be an object")
        if not isinstance(inner, dict):
            return _runtime.err(400, 'invalid import: body must be an object')
        top_issues = _runtime._unknown_keys(inner, {'id', 'name', 'category', 'tags', 'version', 'engine', 'map', 'environment', 'snapshot', 'createdAt', 'updatedAt', 'currentVersionId', 'projectId', 'code', 'status', 'resourceIds', 'snapshotSchemaVersion', 'capture'}, '')
        if top_issues:
            return _runtime.err(400, 'invalid import: ' + '; '.join((f'{i.field}: {i.message}' for i in top_issues)))
        for field in ('id', 'name', 'category', 'code', 'projectId', 'engine', 'status'):
            value = inner.get(field)
            if value is not None and (not isinstance(value, str)):
                return _runtime.err(400, f'invalid import: {field} must be a string')
        requested_id = inner.get('id')
        if requested_id and (not _runtime.re.fullmatch('[\\w-](?:[\\w.-]{0,126}[\\w-])?', requested_id) or requested_id.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}):
            return _runtime.err(400, 'invalid import: id must be a portable scene identifier')
        for field in ('resourceIds', 'tags'):
            value = inner.get(field)
            if value is not None and (not isinstance(value, list) or any((not isinstance(item, str) for item in value))):
                return _runtime.err(400, f'invalid import: {field} must be an array of strings')
        for field in ('map', 'environment'):
            if inner.get(field) is not None and (not isinstance(inner[field], dict)):
                return _runtime.err(400, f'invalid import: {field} must be an object')
        assign_err = _runtime._validate_scenario_assignment(inner.get('projectId'), None, inner.get('status') or 'active')
        if assign_err:
            return _runtime.err(400, 'invalid import: ' + assign_err)
        rerr = _runtime._validate_resource_ids(inner.get('resourceIds'))
        if rerr:
            return _runtime.err(400, 'invalid import: ' + rerr)
        now = _runtime._now()
        id_reassigned = bool(requested_id) and requested_id in _runtime.scenarios
        final_id = str(_runtime.uuid.uuid4()) if id_reassigned else requested_id or str(_runtime.uuid.uuid4())
        sc = {'id': final_id, 'name': inner.get('name') or 'Imported Scenario', 'category': inner.get('category') or 'urban', 'tags': inner.get('tags') or [], 'version': 1, 'engine': inner.get('engine') or 'CARLA', 'map': inner.get('map') or {'mapId': 'Town03'}, 'environment': inner.get('environment') or {'weather': 'clear', 'roadFriction': 0.8}, 'createdAt': now, 'updatedAt': now, 'projectId': inner.get('projectId') or None, 'code': _runtime._unique_scenario_code(inner.get('projectId') or None, inner.get('code').strip() if inner.get('code') else _runtime._derive_scenario_code(inner.get('name'), final_id)), 'status': inner.get('status') or 'active', 'resourceIds': inner.get('resourceIds') or []}
        if inner.get('snapshot') is not None:
            issues = _runtime.validate_scene_snapshot(inner['snapshot'])
            if issues:
                return _runtime.err(400, 'invalid snapshot: ' + '; '.join((f'{i.field}: {i.message}' for i in issues)))
            snap = _runtime.parse_scene_snapshot(inner['snapshot'])
        else:
            try:
                snap = _runtime.default_snapshot(sc['id'], sc['name'], sc['map']['mapId'], weather=sc['environment'].get('weather', 'clear'), road_friction=float(sc['environment'].get('roadFriction', 0.8)), created_by='user', created_at=now).model_dump(mode='json')
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                return _runtime.err(400, f'invalid legacy scene map/environment: {exc}')
            issues = _runtime.validate_snapshot(snap)
            if issues:
                return _runtime.err(400, 'invalid legacy scene: ' + '; '.join((f'{i.field}: {i.message}' for i in issues)))
        try:
            _runtime.check_authoring_fields(snap, inner)
        except ValueError as exc:
            return _runtime.err(400, str(exc))
        if _runtime.is_authored(snap):
            _runtime.require_explicit_author(request)
            await validate_assets_for_write(snap)
            sc.update(_runtime.copy.deepcopy(_runtime.authoring_fields(snap)))
        snap['sceneId'] = sc['id']
        snap['metadata']['name'] = sc['name']
        sc['snapshot'] = snap
        if inner.get('snapshotSchemaVersion', snap['schemaVersion']) != snap['schemaVersion']:
            return _runtime.err(400, 'import snapshotSchemaVersion differs from the actual snapshot')
        if _runtime.is_native(snap):
            native_issues = _runtime.validate_scene_snapshot(snap)
            if native_issues:
                return _runtime.err(400, 'invalid native imported identity: ' + '; '.join((i.message for i in native_issues)))
            sc['map'] = {'mapId': snap['map']['nativeName'].rsplit('/', 1)[-1], 'nativeName': snap['map']['nativeName']}
            sc['environment'] = _runtime.copy.deepcopy(snap['nativeWeather'])
            sc['snapshotSchemaVersion'] = snap['schemaVersion']
            capture = inner.get('capture')
            if capture is not None:
                if type(capture) is not dict or set(capture) != {'profileHash', 'observedAt', 'limitations'} or type(capture['profileHash']) is not str or (not _runtime.re.fullmatch('[0-9a-f]{64}', capture['profileHash'])) or (capture['observedAt'] != snap['captureEvidence']['observedAt']) or (type(capture['limitations']) is not list) or (len(capture['limitations']) > 64) or any((type(text) is not str or not text.strip() or len(text) > 1024 for text in capture['limitations'])):
                    return _runtime.err(400, 'invalid native capture evidence in imported scenario')
                sc['capture'] = _runtime.copy.deepcopy(capture)
        sc['currentVersionId'] = None
        _runtime.scenarios[sc['id']] = sc
        rec = _runtime._new_version_record(sc)
        _runtime.scenario_versions.setdefault(sc['id'], []).append(rec)
        sc['currentVersionId'] = rec['id']
        try:
            _runtime._persist_scenario(sc['id'])
        except OSError as exc:
            _runtime.scenarios.pop(sc['id'], None)
            _runtime.scenario_versions.pop(sc['id'], None)
            return _runtime.err(500, f'failed to persist scenario: {exc}')
        _runtime._audit(actor, 'import', 'scenario', sc['id'], sc.get('name') or '')
        if id_reassigned:
            sc = {**sc, 'importedAsNewId': True}
        return _runtime.ok(sc)
    _runtime.import_scenario = import_scenario

    @router.get('/api/v1/scenarios/{scenario_id}/export')
    async def export_scenario(scenario_id: str):
        """Download a scenario as a JSON file (P12).
    
        Body: {"format": "aw-hil-scenario-export", "formatVersion": 1,
        "exportedAt": ..., "scenario": {...}, "versions": [...]} — the
        shape POST /scenarios/import accepts (versions are not restored
        on import, see A86). A file download, not the standard envelope:
        the raw JSON is the file content.
        """
        sc = _runtime.scenarios.get(scenario_id)
        if not sc:
            raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
        payload = {'format': 'aw-hil-scenario-export', 'formatVersion': 1, 'exportedAt': _runtime._now(), 'scenario': sc, 'versions': _runtime.scenario_versions.get(scenario_id, [])}
        filename = _runtime.re.sub('[^A-Za-z0-9_.-]+', '_', sc.get('name') or scenario_id) + '.json'
        return _runtime.JSONResponse(content=payload, headers={'Content-Disposition': f'attachment; filename="{filename}"'})
    _runtime.export_scenario = export_scenario

    @router.get('/api/v1/scenarios/{scenario_id}')
    async def get_scenario(scenario_id: str):
        sc = _runtime.scenarios.get(scenario_id)
        if not sc:
            raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
        _runtime._validate_scene_assets(sc.get('snapshot'), verify_files=False)
        return _runtime.ok({**sc, 'snapshotSchemaVersion': (sc.get('snapshot') or {}).get('schemaVersion')})
    _runtime.get_scenario = get_scenario

    @router.put('/api/v1/scenarios/{scenario_id}')
    async def update_scenario(request: _runtime.Request, scenario_id: str, body: _runtime.ScenarioUpdate):
        actor = _runtime._require_perm(request, 'write')
        sc = _runtime.scenarios.get(scenario_id)
        if not sc:
            raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
        try:
            if _runtime.is_authored(sc.get('snapshot')):
                _runtime.require_explicit_author(request)
            if any((getattr(body, key) is not None for key in ('snapshot', 'name', 'map', 'environment', 'engine'))):
                _runtime.require_authoring_match(sc.get('snapshot'), request.headers.get('if-match') if request is not None else None)
            if _runtime.is_authored(sc.get('snapshot')) and body.snapshot is not None and (not _runtime.is_authored(body.snapshot)):
                return _runtime.err(409, '不能通过旧编辑器移除制作文档，请在独立编辑器另存')
            if not _runtime.is_authored(sc.get('snapshot')) and _runtime.is_authored(body.snapshot):
                return _runtime.err(409, '历史场景只读迁移，制作场景必须另存为新场景')
            _runtime.check_authoring_fields(body.snapshot or sc.get('snapshot'), body.model_dump(exclude_unset=True))
        except ValueError as exc:
            text = str(exc)
            code, _, message = text.partition(':')
            status = int(code) if code in ('412', '428') else 400
            return _runtime.err(status, message if code in ('412', '428') else text, status=status)
        if _runtime.is_native(sc.get('snapshot')) and any((getattr(body, key) is not None for key in ('snapshot', 'map', 'environment', 'engine'))):
            return _runtime.err(400, 'native bind-existing scenes are captured records; the normalized editor cannot alter their source/world constraints')
        if body.projectId:
            proj = _runtime.projects.get(body.projectId)
            if not proj:
                return _runtime.err(400, f'projectId: project {body.projectId} not found')
            if proj.get('status') == 'archived':
                return _runtime.err(400, f"projectId: project '{proj.get('name')}' is archived")
        if body.projectId is not None or body.code is not None:
            new_project = body.projectId or None if body.projectId is not None else sc.get('projectId')
            code_to_check = body.code if body.code is not None else sc.get('code') or ''
            for sid, s in _runtime.scenarios.items():
                if sid != scenario_id and s.get('projectId') == new_project and (s.get('code') == code_to_check.strip()):
                    return _runtime.err(400, f"code: code '{code_to_check.strip()}' already exists in this project")
        if body.status is not None and body.status not in _runtime.SCENARIO_STATUSES:
            return _runtime.err(400, f"status: must be one of {', '.join(_runtime.SCENARIO_STATUSES)}")
        if body.resourceIds is not None:
            rerr = _runtime._validate_resource_ids(body.resourceIds)
            if rerr:
                return _runtime.err(400, rerr)
        previous = _runtime.copy.deepcopy(sc)
        if body.snapshot is not None:
            if _runtime.is_native(body.snapshot):
                return _runtime.err(400, 'a normalized scene cannot be converted through the old editor; explicitly capture an existing native scene')
            issues = _runtime.validate_snapshot(body.snapshot)
            if issues:
                return _runtime.err(400, 'invalid snapshot: ' + '; '.join((f'{i.field}: {i.message}' for i in issues)))
            snap = _runtime.SceneSnapshot.model_validate(body.snapshot).model_dump(mode='json')
            await validate_assets_for_write(snap, sc)
            snap['sceneId'] = scenario_id
            sc['snapshot'] = snap
        for key in ('name', 'category', 'tags', 'engine', 'map', 'environment'):
            val = getattr(body, key)
            if val is not None:
                sc[key] = val
        if _runtime.is_authored(sc.get('snapshot')):
            sc.update(_runtime.copy.deepcopy(_runtime.authoring_fields(sc['snapshot'])))
        if body.projectId is not None:
            sc['projectId'] = body.projectId or None
        if body.code is not None:
            sc['code'] = body.code.strip()
        if body.status is not None:
            sc['status'] = body.status
        if body.resourceIds is not None:
            sc['resourceIds'] = body.resourceIds
        sc['updatedAt'] = _runtime._now()
        try:
            _runtime._persist_scenario(scenario_id)
        except OSError as exc:
            _runtime.scenarios[scenario_id] = previous
            return _runtime.err(500, f'failed to persist scenario: {exc}')
        _runtime._audit(actor, 'update', 'scenario', scenario_id, sc.get('name') or '')
        return _runtime.ok(sc)
    _runtime.update_scenario = update_scenario

    @router.post('/api/v1/scenarios/{scenario_id}/validate')
    async def validate_scenario(scenario_id: str):
        sc = _runtime.scenarios.get(scenario_id)
        if not sc:
            raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
        if sc.get('snapshot') is not None:
            issues = _runtime.validate_scene_snapshot(sc['snapshot'])
        else:
            issues = []
            if not sc.get('name'):
                issues.append(_runtime.ValidationIssue(field='name', message='name is empty'))
            if not sc.get('category'):
                issues.append(_runtime.ValidationIssue(field='category', message='category is empty'))
            map_id = (sc.get('map') or {}).get('mapId')
            if map_id and map_id not in _runtime.MAP_IDS:
                issues.append(_runtime.ValidationIssue(field='map.mapId', message=f'unknown map {map_id}'))
            if not sc.get('engine'):
                issues.append(_runtime.ValidationIssue(field='engine', message='engine is empty'))
        return _runtime.ok({'valid': len(issues) == 0, 'issues': [{'field': i.field, 'message': i.message} for i in issues], 'scenarioId': scenario_id})
    _runtime.validate_scenario = validate_scenario

    @router.get('/api/v1/scenarios/{scenario_id}/versions')
    async def list_scenario_versions(scenario_id: str, summary: bool=_runtime.Query(False)):
        if scenario_id not in _runtime.scenarios:
            raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
        versions = list(_runtime.scenario_versions.get(scenario_id, []))
        for version in versions:
            _runtime._validate_scene_assets(version.get('snapshot'), verify_files=False)
        if summary is True:
            return _runtime.ok({'versions': [{key: row.get(key) for key in ('id', 'scenarioId', 'version', 'createdAt')} for row in versions], 'total': len(versions)})
        return _runtime.ok({'versions': versions})
    _runtime.list_scenario_versions = list_scenario_versions

    @router.get('/api/v1/scenarios/{scenario_id}/versions/{version_id}')
    async def get_scenario_version(scenario_id: str, version_id: str):
        if scenario_id not in _runtime.scenarios:
            raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
        for rec in _runtime.scenario_versions.get(scenario_id, []):
            if rec['id'] == version_id:
                _runtime._validate_scene_assets(rec.get('snapshot'), verify_files=False)
                return _runtime.ok(rec)
        raise _runtime.HTTPException(404, f'version {version_id} not found')
    _runtime.get_scenario_version = get_scenario_version

    @router.post('/api/v1/scenarios/{scenario_id}/versions')
    async def publish_version(request: _runtime.Request, scenario_id: str):
        actor = _runtime._require_perm(request, 'write')
        sc = _runtime.scenarios.get(scenario_id)
        if not sc:
            raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
        if _runtime.is_authored(sc.get('snapshot')):
            _runtime.require_explicit_author(request)
        try:
            _runtime.require_authoring_match(sc.get('snapshot'), request.headers.get('if-match') if request is not None else None)
        except ValueError as exc:
            text = str(exc)
            code, _, message = text.partition(':')
            status = int(code) if code in ('412', '428') else 400
            return _runtime.err(status, message if code in ('412', '428') else text, status=status)
        if sc.get('snapshot') is not None:
            issues = _runtime.validate_scene_snapshot(sc['snapshot'])
            if issues:
                return _runtime.err(400, 'cannot publish invalid snapshot: ' + '; '.join((f'{i.field}: {i.message}' for i in issues)))
            await validate_assets_for_write(sc['snapshot'], sc)
        sc['version'] = int(sc.get('version') or 1) + 1
        sc['updatedAt'] = _runtime._now()
        rec = _runtime._new_version_record(sc)
        _runtime.scenario_versions.setdefault(scenario_id, []).append(rec)
        sc['currentVersionId'] = rec['id']
        try:
            _runtime._persist_scenario(scenario_id)
        except OSError as exc:
            _runtime.scenario_versions[scenario_id] = _runtime.scenario_versions[scenario_id][:-1]
            sc['version'] = int(sc['version']) - 1
            sc['currentVersionId'] = _runtime.scenario_versions[scenario_id][-1]['id'] if _runtime.scenario_versions[scenario_id] else None
            return _runtime.err(500, f'failed to persist scenario: {exc}')
        _runtime._audit(actor, 'publish', 'scenario', scenario_id, f"version {rec['version']}")
        return _runtime.ok({'scenario': sc, 'version': sc['version'], 'id': sc['id'], 'versionRecord': rec})
    _runtime.publish_version = publish_version
    return router
