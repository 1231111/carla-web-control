"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__request_opendrive_operation(_runtime):
    async def _request_opendrive_operation(method, source_id, request_id, **kwargs):
        if not _runtime.gateway_execution_enabled():
            raise _runtime.HTTPException(503, 'opendrive_execution_disabled')
        if method == 'GET':
            return await _runtime.gateway_client.opendrive_request(method, source_id, request_id)
        execution = (_runtime.manager.run_record or {}).get('gatewayExecution') or {}
        if _runtime.local_versions.switching() or _runtime._run_blocks_version_change() or execution.get('lease') is not None or (execution.get('pending') is not None):
            raise _runtime.HTTPException(409, 'opendrive_run_or_engine_change_active')
        _runtime.manager._gateway_action_busy = True
        try:
            return await _runtime.gateway_client.opendrive_request(method, source_id, request_id, **kwargs)
        finally:
            _runtime.manager._gateway_action_busy = False
    return _request_opendrive_operation


def bind__current_opendrive_source(_runtime):
    async def _current_opendrive_source():
        session = (await _runtime.gateway_client.observe())['session']
        return {'gatewayId': session['gatewayId'], 'worldId': session['source']['worldId']}
    return _current_opendrive_source


def bind__engine_view(_runtime):
    async def _engine_view():
        try:
            session = (await _runtime.gateway_client.observe())['session']
        except _runtime.EngineGatewayError as exc:
            return (False, {}, exc.reason)
        return (session['connected'], session['capabilities'], None)
    return _engine_view


