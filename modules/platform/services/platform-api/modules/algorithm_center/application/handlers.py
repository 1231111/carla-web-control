"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations
from .catalog import AlgorithmCatalogError

def bind__algorithm_compat_result(_runtime):
    def _algorithm_compat_result(callback):
        try:
            return callback()
        except AlgorithmCatalogError as exc:
            if exc.status == 404:
                raise _runtime.HTTPException(404, exc.message) from exc
            return _runtime.err(exc.status, exc.message, status=exc.status if exc.status == 409 else 400)
    return _algorithm_compat_result


def bind_list_algorithms(_runtime):
    async def list_algorithms():
        return _runtime.ok({'algorithms': _runtime.algorithm_catalog.list(include_current_file=False)})
    return list_algorithms


def bind_create_algorithm(_runtime):
    async def create_algorithm(request, body):
        actor = _runtime._require_perm(request, 'write')
        result = _runtime._algorithm_compat_result(lambda: _runtime.algorithm_catalog.create(body.model_dump(exclude_unset=True)))
        if isinstance(result, _runtime.JSONResponse):
            return result
        _runtime._audit(actor, 'create', 'algorithm', result['id'], result['name'])
        return _runtime.ok(result)
    return create_algorithm


def bind_get_algorithm(_runtime):
    async def get_algorithm(algorithm_id):
        return _runtime.ok(_runtime._algorithm_compat_result(lambda: _runtime.algorithm_catalog.get(algorithm_id)))
    return get_algorithm


def bind_update_algorithm(_runtime):
    async def update_algorithm(request, algorithm_id, body):
        actor = _runtime._require_perm(request, 'write')
        result = _runtime._algorithm_compat_result(lambda: _runtime.algorithm_catalog.update(algorithm_id, body.model_dump(exclude_unset=True)))
        if isinstance(result, _runtime.JSONResponse):
            return result
        record, _, _ = result
        _runtime._audit(actor, 'update', 'algorithm', algorithm_id, record['name'])
        return _runtime.ok(record)
    return update_algorithm


def bind_health_check_algorithm(_runtime):
    async def health_check_algorithm(request, algorithm_id):
        actor = _runtime._require_perm(request, 'write')
        result = _runtime._algorithm_compat_result(lambda: _runtime.algorithm_catalog.health_check(algorithm_id))
        if isinstance(result, _runtime.JSONResponse):
            return result
        record, checks, _ = result
        _runtime._audit(actor, 'health-check', 'algorithm', algorithm_id, f"health={record['health']}")
        return _runtime.ok({'algorithm': record, 'checks': checks})
    return health_check_algorithm


