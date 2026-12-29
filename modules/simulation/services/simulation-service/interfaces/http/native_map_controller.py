"""Read-only native source and map preview routes, with shared deployment auth."""
import asyncio

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool


def attach_native_read_routes(router, factory, authorize, readiness):
    @router.get("/readiness")
    async def ready(request: Request):
        authorize(request)
        if readiness is None:
            raise HTTPException(503, "exam readiness provider unavailable")
        try:
            return await run_in_threadpool(readiness)
        except (ValueError, RuntimeError, OSError) as exc:
            raise HTTPException(503, str(exc)) from None

    @router.get("/native-source")
    async def native_source(request: Request):
        authorize(request)
        try:
            return await run_in_threadpool(lambda: factory().native_source())
        except (ValueError, RuntimeError, OSError) as exc:
            raise HTTPException(409, str(exc)) from None

    @router.get("/map-geometry/readback")
    async def map_geometry(request: Request):
        authorize(request)
        if request.query_params:
            raise HTTPException(422, "Native map readback does not accept source overrides")
        from application.runtime.native_map_geometry import capture_map_geometry
        try:
            async with asyncio.timeout(30):
                value = await run_in_threadpool(lambda: capture_map_geometry(factory()))
            return JSONResponse(value, headers={'Cache-Control': 'no-store'})
        except TimeoutError:
            raise HTTPException(503, "Native map readback timed out") from None
        except (ValueError, RuntimeError, OSError) as exc:
            raise HTTPException(409, str(exc)) from None

