"""Authenticated management and frame execution on the existing service app."""
from __future__ import annotations
import asyncio
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from cluster_runtime.exam_contracts import ContractError, MAX_FRAME_BYTES, EXAM_VERSION
from cluster_runtime.input_catalog import CATALOG_VERSION, get_input_catalog
from cluster_runtime.transport import strict_json

PREFIX = "/internal/v1/exam"

async def body(request):
    if request.headers.getlist("content-type") != ["application/json"] or "content-encoding" in request.headers:
        raise HTTPException(415, "uncompressed application/json required")
    lengths = request.headers.getlist("content-length")
    if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal(): raise HTTPException(400, "single content length required")
    size = int(lengths[0])
    if not 0 < size <= MAX_FRAME_BYTES: raise HTTPException(413, "request size exceeds bound")
    raw = bytearray()
    try:
        async with asyncio.timeout(2):
            async for chunk in request.stream():
                if len(raw) + len(chunk) > size: raise HTTPException(413, "length mismatch")
                raw.extend(chunk)
    except TimeoutError: raise HTTPException(408, "body deadline") from None
    if len(raw) != size: raise HTTPException(400, "truncated JSON")
    try: return strict_json(bytes(raw))
    except ValueError: raise HTTPException(400, "strict JSON required") from None

async def invoke(function, *args):
    try: return await run_in_threadpool(function, *args)
    except KeyError: raise HTTPException(404, "object not found") from None
    except ContractError as exc:
        raise HTTPException(409 if exc.code in {"slot_pool_busy", "resource_exhausted", "not_ready", "slot_busy", "algorithm_busy", "lease_released"} else 422,
                            {"code": exc.code, "message": exc.detail}) from None

def add_exam_routes(app, registry, *, shadow_authorizer=None):
    app.state.exam_registry = registry

    @app.get(PREFIX + "/input-catalog")
    async def catalog():
        return {"contractVersion": CATALOG_VERSION, "inputs": get_input_catalog(), "productionAccepted": False}

    @app.get(PREFIX + "/algorithms")
    async def algorithms(): return {"algorithms": await invoke(registry.list_algorithms)}

    @app.post(PREFIX + "/algorithms")
    async def register(request: Request): return await invoke(registry.register, await body(request))

    @app.get(PREFIX + "/algorithms/{algorithm_id}")
    async def get(algorithm_id: str): return await invoke(registry.get, algorithm_id)

    @app.post(PREFIX + "/algorithms/{algorithm_id}/check")
    async def check(algorithm_id: str): return await invoke(registry.check, algorithm_id)

    @app.post(PREFIX + "/compositions")
    async def composition(request: Request): return await invoke(registry.create_composition, await body(request))

    @app.get(PREFIX + "/compositions")
    async def compositions(): return {"compositions": list(registry.compositions.values())}

    @app.post(PREFIX + "/slots/lease")
    async def lease(request: Request): return await invoke(registry.lease, await body(request))

    @app.post(PREFIX + "/slots/{lease_id}/frame")
    async def frame(lease_id: str, request: Request): return await invoke(registry.execute, lease_id, await body(request))

    @app.post(PREFIX + "/slots/{lease_id}/release")
    async def release(lease_id: str): return await invoke(registry.release, lease_id)

    # A generic management credential must never gain the ability to replace
    # the runtime's live lease. Deployment must explicitly supply a runtime-only
    # authorization port after wiring the same-frame writer and archive ledger.
    if shadow_authorizer is not None:
        @app.post(PREFIX + "/slots/{lease_id}/shadow")
        async def shadow_begin(lease_id: str, request: Request):
            await shadow_authorizer(request)
            return await invoke(registry.begin_shadow, lease_id, await body(request))

        @app.post(PREFIX + "/slots/{lease_id}/shadow/{shadow_id}/frame")
        async def shadow_frame(lease_id: str, shadow_id: str, request: Request):
            await shadow_authorizer(request)
            return await invoke(registry.shadow_frame, lease_id, shadow_id, await body(request))

        @app.post(PREFIX + "/slots/{lease_id}/shadow/{shadow_id}/commit")
        async def shadow_commit(lease_id: str, shadow_id: str, request: Request):
            await shadow_authorizer(request)
            return await invoke(registry.commit_shadow, lease_id, shadow_id, await body(request))

        @app.post(PREFIX + "/slots/{lease_id}/shadow/{shadow_id}/cancel")
        async def shadow_cancel(lease_id: str, shadow_id: str, request: Request):
            await shadow_authorizer(request)
            return await invoke(registry.cancel_shadow, lease_id, shadow_id)

    @app.on_event("shutdown")
    def shutdown(): registry.close()
