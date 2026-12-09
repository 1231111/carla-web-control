"""Authenticated, bounded execution routes; registration never calls CARLA."""
from __future__ import annotations

import asyncio
import hmac
import json
import threading
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

try:
    from ...application.runtime.execution_kernel import ExecutionError
    from ...application.runtime.mutation_gate import MutationDenied
except ImportError:  # Existing bootstrap runs with backend on sys.path.
    from application.runtime.execution_kernel import ExecutionError
    from application.runtime.mutation_gate import MutationDenied

MAX_BODY = 65536


def valid_execution_key(value):
    return (isinstance(value, str) and 32 <= len(value) <= 4096 and value.isascii()
        and all(33 <= ord(char) <= 126 for char in value))


def create_engine_execution_router(service, *, execution_key: str, enabled: bool):
    router = APIRouter(prefix="/api/engine/execution", tags=["引擎执行"])
    available = enabled is True and valid_execution_key(execution_key)
    native_read_task = None

    def authorize(request):
        if not available:
            raise ExecutionError("execution_disabled", "Execution is disabled by deployment configuration", 503)
        supplied = request.headers.get("X-AIStar-Execution-Key", "")
        if not hmac.compare_digest(supplied.encode("utf-8"), execution_key.encode("utf-8")):
            raise ExecutionError("unauthorized", "Deployment execution credential is required", 401)

    async def body(request):
        authorize(request)
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY:
                raise ExecutionError("request_too_large", "Execution body exceeds 64 KiB", 413)
            chunks.append(chunk)
        def invalid_constant(value):
            raise ValueError("Non-finite JSON is forbidden")
        def unique_object(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("Duplicate JSON keys are forbidden")
                result[key] = value
            return result
        try:
            value = json.loads(b"".join(chunks), parse_constant=invalid_constant, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, RecursionError):
            raise ExecutionError("invalid_json", "A bounded finite JSON object is required", 400)
        if not isinstance(value, dict):
            raise ExecutionError("invalid_request", "JSON object required", 400)
        return value

    def failure(exc):
        return JSONResponse(status_code=exc.status, content={"status": "rejected", "code": exc.code})

    def post(path, operation, asynchronous=False, native_read=False):
        async def endpoint(request: Request):
            nonlocal native_read_task
            try:
                value = await body(request)
                if native_read:
                    if native_read_task is not None and not native_read_task.done():
                        raise ExecutionError("native_capture_busy", "One native capture is still running; no read was queued", 409)
                    task = asyncio.create_task(asyncio.to_thread(operation, value))
                    native_read_task = task
                    task.add_done_callback(lambda completed: None if completed.cancelled() else completed.exception())
                    try:
                        return await asyncio.wait_for(asyncio.shield(task), 2.)
                    except TimeoutError:
                        raise ExecutionError("native_capture_timeout", "Native capture exceeded the response deadline; its read slot remains held until it finishes", 503)
                return await operation(value) if asynchronous else operation(value)
            except ExecutionError as exc:
                return failure(exc)
            except MutationDenied as exc:
                return JSONResponse(status_code=409, content={"status": "rejected", "code": exc.code})
        endpoint.__name__ = "execution_" + path.strip("/").replace("/", "_")
        router.add_api_route(path, endpoint, methods=["POST"])

    post("/lease", service.lease)
    post("/lease/renew", service.renew)
    post("/lease/release", service.release)
    post("/command", service.command, True)
    post("/capture", service.capture, native_read=True)

    # Hold the same process-local gate as leases and manual controls while the
    # verified launcher is stopping this gateway. Release on a launcher crash.
    def reserve_switch(payload):
        if set(payload) != {"requestId"}:
            raise ExecutionError("invalid_request", "A UUID requestId is required", 400)
        try:
            request_id = str(uuid.UUID(str(payload["requestId"])))
        except ValueError:
            raise ExecutionError("invalid_request", "A UUID requestId is required", 400)
        owner = "version-switch/" + request_id
        ticket = service.gate.claim(owner)
        timer = threading.Timer(45., service.gate.release, args=(ticket,))
        timer.daemon = True
        timer.start()
        return {"ownerId": owner}

    post("/reserve-version-switch", reserve_switch)

    @router.get("/status")
    async def status(request: Request):
        try:
            authorize(request)
            return service.status()
        except ExecutionError as exc:
            return failure(exc)

    @router.get("/lease-request/{request_id}")
    async def lease_request(request_id: str, request: Request):
        try:
            authorize(request)
            value = service.lease_request(request_id)
            return value if value is not None else JSONResponse(status_code=404, content={"code": "receipt_not_found"})
        except ExecutionError as exc:
            return failure(exc)

    @router.get("/receipt/{command_id}")
    async def receipt(command_id: str, request: Request):
        try:
            authorize(request)
            value = service.receipt(command_id)
            return value if value is not None else JSONResponse(status_code=404, content={"code": "receipt_not_found"})
        except ExecutionError as exc:
            return failure(exc)

    return router
