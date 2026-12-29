"""Deployment-authenticated native exam control; no browser credentials here."""
import threading

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from application.runtime.exam_clients import frozen_exam_hash
from .exam_requests import exam_readers
from .native_map_controller import attach_native_read_routes


def create_exam_router(factory, *, execution_key, enabled, readiness=None):
    router = APIRouter(prefix="/api/engine/exam", tags=["AI考试运行"])
    lock = threading.RLock()
    current = None

    authorize, body = exam_readers(execution_key, enabled)

    attach_native_read_routes(router, factory, authorize, readiness)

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
