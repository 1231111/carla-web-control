"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/engine/status')
    async def engine_status(request: _runtime.Request=None):
        record = _runtime.manager.run_record
        connected, capabilities, reason = await _runtime._engine_view()
        if request is not None and (not getattr(request.state, 'run_actor', None)):
            if record is not _runtime.manager.run_record or _runtime.manager._creating_run or _runtime.manager._gateway_action_busy or _runtime.manager._active_gateway_loop() or (record is not None and (not _runtime.run_access.released_terminal(record))):
                raise _runtime.HTTPException(409, 'run_probe_busy: 管理端运行状态有变，禁止自动恢复车辆')
            record = {'state': record['state']} if record else None
        execution = (record or {}).get('gatewayExecution') or {}
        return _runtime.ok({'connected': connected, 'adapter': 'carla-gateway', 'engine': 'CARLAGateway', 'status': record['state'].lower() if record else 'idle', 'capabilities': capabilities, 'run': await _runtime.manager.snapshot() if execution.get('clock') else None, 'runRecord': record, 'mapId': None, 'source': 'carla-gateway', 'reason': reason})
    _runtime.engine_status = engine_status

    @router.get('/api/v1/engine/capabilities')
    async def engine_capabilities():
        connected, capabilities, reason = await _runtime._engine_view()
        return _runtime.ok({'adapter': 'carla-gateway', 'connected': connected, 'capabilities': capabilities, 'transportEnabled': _runtime.gateway_execution_enabled(), 'reason': reason})
    _runtime.engine_capabilities = engine_capabilities

    @router.post('/api/v1/engine/connect')
    async def engine_connect(body: _runtime.EngineConnect):
        """Observe the configured gateway. The platform never opens a native CARLA client."""
        if body.adapter not in ('carla-gateway', 'carla'):
            raise _runtime.HTTPException(410, 'This adapter has been retired. Use carla-gateway.')
        if body.host is not None or body.port is not None or body.mapId is not None:
            raise _runtime.HTTPException(400, 'Host, port and map are managed by the CARLA gateway.')
        connected, capabilities, reason = await _runtime._engine_view()
        return _runtime.ok({'connected': connected, 'adapter': 'carla-gateway', 'engine': 'CARLAGateway', 'capabilities': capabilities, 'reason': reason})
    _runtime.engine_connect = engine_connect

    @router.post('/api/v1/engine/disconnect')
    async def engine_disconnect():
        raise _runtime.HTTPException(410, 'Engine connection is managed by the CARLA gateway.')
    _runtime.engine_disconnect = engine_disconnect

    @router.get('/api/v1/engine/maps')
    async def list_maps():
        return _runtime.ok({'maps': _runtime.MAPS})
    _runtime.list_maps = list_maps

    @router.post('/api/v1/engine/maps/load')
    async def load_map(body: _runtime.MapLoad):
        raise _runtime.HTTPException(410, 'Map loading is managed by the CARLA gateway.')
    _runtime.load_map = load_map

    @router.get('/api/v1/engine/run/state')
    async def run_state():
        return _runtime.ok(await _runtime.manager.snapshot())
    _runtime.run_state = run_state

    @router.post('/api/v1/engine/preflight')
    async def engine_execution_preflight(body: _runtime.ExecutionPreflightRequest):
        return _runtime.ok(await _runtime.manager.execution_preflight(body.model_dump()))
    _runtime.engine_execution_preflight = engine_execution_preflight

    @router.post('/api/v1/engine/run')
    async def run_create(request: _runtime.Request, body: _runtime.RunCreate):
        """P13: create a Run bound to an immutable snapshot (VALIDATING ->
        INITIALIZING -> READY). The returned record carries the binding
        (scenarioId / version / snapshotId / snapshotHash) and, when the
        precheck fails, the full issue list in `precheck` (state CREATED).
        """
        actor = _runtime._require_perm(request, 'write')
        task = _runtime.test_tasks.get(body.taskId)
        if _runtime.is_fleet(task):
            if set(await request.json()) != {'taskId', 'expectedSimulationSnapshotHash'}:
                raise _runtime.HTTPException(409, '不得临时覆盖四车任务参数')
            if (_runtime.projects.get(task['projectId']) or {}).get('status') in (None, 'archived'):
                raise _runtime.HTTPException(409, '项目不可用')
            result = await _runtime.fleet_runs.create(task, body.expectedSimulationSnapshotHash, _runtime._mgmt_persist)
            _runtime._audit(actor, 'bind', 'fleet-run', result['id'], body.taskId)
            return _runtime.ok(result)
        record = await _runtime.manager.create_run(body.model_dump(exclude_unset=body.taskId is not None))
        return _runtime.ok(record)
    _runtime.run_create = run_create

    @router.get('/api/v1/engine/run/{run_id}', name='run_detail')
    async def run_detail_http(run_id: str):
        """P13: Run detail with binding, state history and precheck result."""
        envelope = await _runtime.run_detail(run_id)
        record = envelope['data']
        loop_name = 'brakeLoop' if record.get('brakeLoop') else 'algorithmLoop'
        loop = record.get(loop_name)
        if not loop or not loop.get('stageTimingsMs'):
            return envelope
        series = {key: loop[key] for key in ('stepWallMs', 'stageTimingsMs', 'walStepWallMs') if key in loop}
        stripped = {**loop, **{key: [] for key in series}}
        encoded = _runtime.jsonable_encoder({**envelope, 'data': {**record, loop_name: stripped}})
        encoded['data'][loop_name].update(series)
        return _runtime.JSONResponse(encoded)
    _runtime.run_detail_http = run_detail_http

    @router.post('/api/v1/engine/run/{run_id}/initialize')
    async def run_gateway_initialize(request: _runtime.Request, run_id: str):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.gateway_action('initialize', record_id=run_id))
    _runtime.run_gateway_initialize = run_gateway_initialize

    @router.get('/api/v1/engine/run/{run_id}/reconcile')
    async def run_gateway_reconcile(run_id: str):
        return _runtime.ok(await _runtime.manager.reconcile_gateway(run_id))
    _runtime.run_gateway_reconcile = run_gateway_reconcile

    @router.post('/api/v1/engine/run/{run_id}/advance')
    async def run_gateway_advance(request: _runtime.Request, run_id: str, body: dict):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.gateway_action('advance', body, record_id=run_id))
    _runtime.run_gateway_advance = run_gateway_advance

    @router.post('/api/v1/engine/run/{run_id}/release')
    async def run_gateway_release(request: _runtime.Request, run_id: str):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.release_gateway(run_id))
    _runtime.run_gateway_release = run_gateway_release

    @router.post('/api/v1/engine/run/{run_id}/emergency-stop')
    async def run_emergency_stop(request: _runtime.Request, run_id: str, body: dict):
        _runtime._require_perm(request, 'write')
        if body:
            raise _runtime.HTTPException(400, '工况只使用已冻结的控制策略')
        return _runtime.ok(await _runtime.asyncio.shield(_runtime.manager.start_emergency_stop(run_id)))
    _runtime.run_emergency_stop = run_emergency_stop

    @router.post('/api/v1/engine/run/{run_id}/abort-stop-test')
    async def abort_stop_test(request: _runtime.Request, run_id: str, body: dict):
        _runtime._require_perm(request, 'write')
        record = _runtime.manager.run_record
        if body or not record or record['id'] != run_id or (not _runtime.emergency_stop.plan(record.get('simulationSnapshot'))):
            raise _runtime.HTTPException(409, '制动试验已变化，请重新核对')
        if await _runtime.manager._request_gateway_loop_action('stop'):
            return _runtime.ok(record)
        return _runtime.ok(await _runtime.manager.gateway_action('stop', record_id=run_id))
    _runtime.abort_stop_test = abort_stop_test

    @router.post('/api/v1/engine/run/{run_id}/baseline-loop')
    async def run_gateway_baseline_loop(request: _runtime.Request, run_id: str, body: dict):
        _runtime._require_perm(request, 'write')
        if set(body) != {'maxSteps'}:
            raise _runtime.HTTPException(400, 'baseline loop body requires exactly maxSteps')
        return _runtime.ok(await _runtime.manager.start_baseline_loop(run_id, body['maxSteps']))
    _runtime.run_gateway_baseline_loop = run_gateway_baseline_loop

    @router.post('/api/v1/engine/run/{run_id}/algorithm-loop')
    async def run_gateway_algorithm_loop(request: _runtime.Request, run_id: str, body: dict):
        _runtime._require_perm(request, 'write')
        if set(body) not in ({'maxSteps'}, {'maxSteps', 'archiveMode'}):
            raise _runtime.HTTPException(400, 'algorithm loop requires maxSteps and optional archiveMode')
        return _runtime.ok(await _runtime.manager.start_algorithm_loop(run_id, body['maxSteps'], body.get('archiveMode', 'strict')))
    _runtime.run_gateway_algorithm_loop = run_gateway_algorithm_loop

    @router.post('/api/v1/engine/run/{run_id}/retry')
    async def run_retry(request: _runtime.Request, run_id: str):
        """P13: retry a FAILED Run (FAILED -> VALIDATING -> ... -> READY)."""
        _runtime._require_perm(request, 'write')
        record = await _runtime.manager.retry_run(run_id)
        return _runtime.ok(record)
    _runtime.run_retry = run_retry

    @router.post('/api/v1/engine/run/participants/{participant_id}/trigger')
    async def run_trigger_participant(request: _runtime.Request, participant_id: str):
        """P13: manually trigger a waiting 'manual' participant (RUNNING/PAUSED)."""
        _runtime._require_perm(request, 'write')
        raise _runtime.HTTPException(410, 'Participant scripts are managed by the CARLA gateway.')
    _runtime.run_trigger_participant = run_trigger_participant

    @router.post('/api/v1/engine/run/start')
    async def run_start(request: _runtime.Request, body: _runtime.RunStart):
        _runtime._require_perm(request, 'write')
        data = await _runtime.manager.start_run({'executionTarget': body.executionTarget, 'algorithmVersionId': body.algorithmVersionId, 'expectedGateway': body.expectedGateway, 'scenarioId': body.scenarioId, 'versionId': body.versionId, 'npcCount': body.npcCount, 'seed': body.seed, 'timeScale': body.timeScale, 'durationSec': body.durationSec, 'dynamicsModel': body.dynamicsModel or 'carla', 'mode': body.mode, 'dynamicsBinding': body.dynamicsBinding, 'resourceVersions': body.resourceVersions, 'participants': body.participants})
        return _runtime.ok(data)
    _runtime.run_start = run_start

    @router.post('/api/v1/engine/run/pause')
    async def run_pause(request: _runtime.Request):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.pause_run())
    _runtime.run_pause = run_pause

    @router.post('/api/v1/engine/run/resume')
    async def run_resume(request: _runtime.Request):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.resume_run())
    _runtime.run_resume = run_resume

    @router.post('/api/v1/engine/run/stop')
    async def run_stop(request: _runtime.Request):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.stop_run())
    _runtime.run_stop = run_stop

    @router.post('/api/v1/engine/run/step')
    async def run_step(request: _runtime.Request):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.step_once())
    _runtime.run_step = run_step

    @router.post('/api/v1/engine/run/restart')
    async def run_restart(request: _runtime.Request):
        _runtime._require_perm(request, 'write')
        return _runtime.ok(await _runtime.manager.restart_run())
    _runtime.run_restart = run_restart

    @router.put('/api/v1/engine/environment')
    async def set_environment(request: _runtime.Request):
        raise _runtime.HTTPException(410, 'Environment controls are managed by the CARLA gateway.')
    _runtime.set_environment = set_environment

    @router.put('/api/v1/engine/vehicle/control')
    async def set_vehicle_control(body: _runtime.VehicleControl):
        raise _runtime.HTTPException(410, 'Vehicle controls are managed by the CARLA gateway.')
    _runtime.set_vehicle_control = set_vehicle_control
    return router
