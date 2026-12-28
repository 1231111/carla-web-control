"""Deployment-authenticated native exam control; no browser credentials here."""
import hmac
import asyncio
import threading

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from cluster_runtime.transport import strict_json
from application.runtime.exam_clients import frozen_exam_hash


def create_exam_router(factory, *, execution_key, enabled, readiness=None):
    router = APIRouter(prefix="/api/engine/exam", tags=["AI考试运行"])
    lock = threading.RLock()
    current = None

    def authorize(request):
        if not enabled or not execution_key:
            raise HTTPException(503, "exam execution disabled")
        supplied = request.headers.getlist("x-aistar-execution-key")
        if len(supplied) != 1 or not hmac.compare_digest(supplied[0], execution_key):
            raise HTTPException(401, "deployment execution credential required")

    async def body(request):
        authorize(request)
        raw = bytearray()
        try:
            async with asyncio.timeout(3):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 4 * 1024 * 1024:
                        raise HTTPException(413, "exam plan too large")
                    raw.extend(chunk)
        except TimeoutError:raise HTTPException(408,"exam plan read deadline exceeded") from None
        try:value = strict_json(raw)
        except (ValueError,RecursionError):raise HTTPException(422,"strict finite JSON object required") from None
        if not isinstance(value, dict):
            raise HTTPException(422, "exam object required")
        return value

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

    @router.post("/runs/{run_id}/start")
    async def start(run_id: str, request: Request):
        nonlocal current
        plan = await body(request)
        if plan.get("runId") != run_id:
            raise HTTPException(422, "frozen Run identity differs")
        def perform():
            nonlocal current
            with lock:
                if current is not None:
                    retained = current.status()
                    if retained.get("runId") == run_id:
                        if retained.get("frozenSha256") != frozen_exam_hash(plan):
                            raise ValueError("Run identity reused with another frozen plan")
                        return retained
                    if retained.get("status") in {"preparing", "running"} or retained.get("requiresReconciliation"):
                        raise RuntimeError("world exam slot occupied or awaiting reconciliation")
                runtime = factory()
                result = runtime.start(plan)
                current = runtime
                return result
        try:
            return await run_in_threadpool(perform)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (RuntimeError, OSError) as exc:
            raise HTTPException(409, str(exc)) from None

    @router.get("/runs/{run_id}")
    async def status(run_id: str, request: Request):
        authorize(request)
        with lock:
            if current is None or current.status().get("runId") != run_id:
                raise HTTPException(404, "this world has no matching retained exam receipt")
            return current.status()

    @router.post("/runs/{run_id}/stop")
    async def stop(run_id: str, request: Request):
        authorize(request)
        with lock:
            if current is None:
                raise HTTPException(404, "no active exam")
            return current.stop(run_id)

    def shadow_route(action,method):
        async def invoke(run_id:str,request:Request):
            value=await body(request)
            def perform():
                with lock:
                    if current is None or current.status().get("runId")!=run_id:raise ValueError("Run不存在")
                    return getattr(current,method)(run_id,value)
            try:return await run_in_threadpool(perform)
            except (ValueError,KeyError) as exc:raise HTTPException(422,str(exc)) from None
            except RuntimeError as exc:raise HTTPException(409,str(exc)) from None
        router.add_api_route("/runs/{run_id}/"+action,invoke,methods=["POST"])
    shadow_route("shadow","prepare_shadow")
    shadow_route("shadow-activate","activate_shadow")
    shadow_route("shadow-cancel","cancel_shadow")

    return router
