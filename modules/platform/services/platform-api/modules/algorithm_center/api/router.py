"""Authenticated algorithm-center API routes (also used by the legacy facade)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from ..application.catalog import AlgorithmCatalog, AlgorithmCatalogError
from ..contracts.v1 import AlgorithmCreate, AlgorithmUpdate


def _response(data, message="success"):
    return {"code": 0, "message": message, "data": data}


def _error(code, message):
    return JSONResponse(status_code=code, content=jsonable_encoder({"code": code, "message": message, "data": {}}))


def _domain_call(callback, error_response=_error):
    try:
        return callback()
    except AlgorithmCatalogError as exc:
        if exc.status == 404:
            raise HTTPException(404, exc.message) from exc
        return error_response(exc.status, exc.message)


def build_algorithm_router(catalog: AlgorithmCatalog, *, require_permission, audit,
                           now, ok_response=None, error_response=None,
                           audit_entity="algorithm") -> APIRouter:
    router = APIRouter()
    ok_response = ok_response or (lambda data, message="success": _response(data, message))
    error_response = error_response or _error

    @router.get("")
    async def list_algorithms():
        return ok_response({"algorithms": catalog.list(include_current_file=False)})

    @router.post("")
    async def create_algorithm(request: Request, body: AlgorithmCreate):
        actor = require_permission(request, "write")
        result = _domain_call(lambda: catalog.create(body.model_dump(exclude_unset=True)), error_response)
        if isinstance(result, JSONResponse):
            return result
        audit(actor, "create", audit_entity, result["id"], result["name"])
        return ok_response(result)

    @router.get("/{algorithm_id}")
    async def get_algorithm(algorithm_id: str):
        result = _domain_call(lambda: catalog.get(algorithm_id), error_response)
        if isinstance(result, JSONResponse):
            return result
        return ok_response(result)

    @router.put("/{algorithm_id}")
    async def update_algorithm(request: Request, algorithm_id: str, body: AlgorithmUpdate):
        actor = require_permission(request, "write")
        result = _domain_call(lambda: catalog.update(algorithm_id, body.model_dump(exclude_unset=True)), error_response)
        if isinstance(result, JSONResponse):
            return result
        record, previous, _ = result
        audit(actor, "update", audit_entity, algorithm_id, record["name"])
        return ok_response(record)

    @router.post("/{algorithm_id}/health-check")
    async def health_check(request: Request, algorithm_id: str):
        actor = require_permission(request, "write")
        result = _domain_call(lambda: catalog.health_check(algorithm_id), error_response)
        if isinstance(result, JSONResponse):
            return result
        record, checks, _ = result
        audit(actor, "health-check", audit_entity, algorithm_id, f"health={record['health']}")
        return ok_response({"algorithm": record, "checks": checks})

    return router
