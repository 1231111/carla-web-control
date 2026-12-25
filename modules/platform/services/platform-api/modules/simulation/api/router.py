"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/capability-registry')
    async def capability_registry(response: _runtime.Response):
        response.headers['Cache-Control'] = 'no-store'
        return _runtime.ok(_runtime.registry_snapshot())
    _runtime.capability_registry = capability_registry

    @router.get('/api/v1/precision/sensors/config')
    async def get_sensor_config():
        raise _runtime.HTTPException(410, 'synthetic Demo sensor configuration was removed; use the native CARLA sensor profile')
    _runtime.get_sensor_config = get_sensor_config

    @router.post('/api/v1/precision/sensors/config')
    async def set_sensor_config(body: dict):
        raise _runtime.HTTPException(410, 'synthetic Demo sensor configuration was removed; use the native CARLA sensor profile')
    _runtime.set_sensor_config = set_sensor_config

    @router.post('/api/v1/precision/sensors/scan')
    async def sensor_scan(body: dict | None=None):
        raise _runtime.HTTPException(410, 'synthetic Demo sensor scans were removed; use native sensor frames or a Run archive')
    _runtime.sensor_scan = sensor_scan

    @router.get('/api/v1/precision/determinism')
    async def determinism():
        raise _runtime.HTTPException(410, 'synthetic Demo determinism runs were removed; use a native CARLA Run')
    _runtime.determinism = determinism

    @router.get('/api/v1/precision/bsm')
    async def bsm_list(limit: int=_runtime.Query(1000)):
        raise _runtime.HTTPException(410, 'synthetic Demo BSM records were removed; use native Run telemetry')
    _runtime.bsm_list = bsm_list

    @router.get('/api/v1/precision/bsm/export')
    async def bsm_export(fmt: str=_runtime.Query('json', alias='format')):
        raise _runtime.HTTPException(410, 'synthetic Demo BSM records were removed; use native Run telemetry')
    _runtime.bsm_export = bsm_export

    @router.get('/api/v1/precision/report')
    async def precision_report(source: _runtime.Literal['carla-gateway'] | None=None):
        async with _runtime.manager.lock:
            record = _runtime.manager.run_record or {}
            if record.get('executionTarget') == 'carla-gateway':
                execution = record.get('gatewayExecution') or {}
                clock = execution.get('clock')
                status = 'unknown' if record.get('gatewayOutcomeUnknown') is True else 'confirmed' if clock else 'unavailable'
                return _runtime._native_precision_report('carla-gateway', run_id=record.get('runId'), observation={'status': status, 'scope': 'run_receipt', 'clock': clock}, clock=clock if status == 'confirmed' else None, archive_coverage=_runtime.raw_sensor_coverage(record))
        return await _runtime._observe_gateway_precision()
    _runtime.precision_report = precision_report

    @router.websocket('/ws/v1/run/{run_id}')
    async def ws_run(ws: _runtime.WebSocket, run_id: str):
        await ws.accept()
        await ws.send_json({'type': 'error', 'message': 'Read native Run state through the CARLA execution API.'})
        await ws.close(code=4409)
    _runtime.ws_run = ws_run
    from ..modules.live_engine.api.router import build_router as build_live_engine
    router.include_router(build_live_engine(_runtime))
    return router
