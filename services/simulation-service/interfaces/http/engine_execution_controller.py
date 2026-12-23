"""Authenticated, bounded execution routes; registration never calls CARLA."""
from __future__ import annotations

import asyncio
import hmac
import json
import threading
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

try:
    from ...application.runtime.execution_kernel import ExecutionError
    from ...application.runtime.mutation_gate import MutationDenied
    from ...application.runtime.opendrive_loads import MAX_OPENDRIVE_BYTES
    from ...application.runtime.raw_archive_contracts import MAX_SAMPLE_BYTES, RAW_SENSOR_KINDS, RawArchiveReads
except ImportError:  # Existing bootstrap runs with backend on sys.path.
    from application.runtime.execution_kernel import ExecutionError
    from application.runtime.mutation_gate import MutationDenied
    from application.runtime.opendrive_loads import MAX_OPENDRIVE_BYTES
    from application.runtime.raw_archive_contracts import MAX_SAMPLE_BYTES, RAW_SENSOR_KINDS, RawArchiveReads

MAX_BODY = 65536


def valid_execution_key(value):
    return (isinstance(value, str) and 32 <= len(value) <= 4096 and value.isascii()
        and all(33 <= ord(char) <= 126 for char in value))


def create_engine_execution_router(service, *, execution_key: str, enabled: bool,
                                   raw_archive: RawArchiveReads | None = None, opendrive_loads=None):
    router = APIRouter(prefix="/api/engine/execution", tags=["引擎执行"])
    available = enabled is True and valid_execution_key(execution_key)
    native_read_task = None
    archive_read_task = None

    def authorize(request):
        if not available:
            raise ExecutionError("execution_disabled", "Execution is disabled by deployment configuration", 503)
        supplied = request.headers.getlist("X-AIStar-Execution-Key")
        if len(supplied) != 1 or not hmac.compare_digest(supplied[0].encode("utf-8"), execution_key.encode("utf-8")):
            raise ExecutionError("unauthorized", "Deployment execution credential is required", 401)

    def decode_object(raw):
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
            value = json.loads(raw, parse_constant=invalid_constant, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, RecursionError):
            raise ExecutionError("invalid_json", "A bounded finite JSON object is required", 400)
        if not isinstance(value, dict):
            raise ExecutionError("invalid_request", "JSON object required", 400)
        return value

    async def body(request):
        authorize(request)
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_BODY:
                raise ExecutionError("request_too_large", "Execution body exceeds 64 KiB", 413)
            payload.extend(chunk)
        return decode_object(payload)

    def failure(exc, envelope=None):
        if exc.code in ("request_capacity", "command_capacity", "receipt_expired") and isinstance(envelope, dict):
            return JSONResponse(status_code=exc.status, content={
                "status": "rejected", "code": exc.code,
                "requestId": envelope.get("commandId") or envelope.get("requestId"),
                "fence": envelope.get("fence"),
                "reason": "请求已超出保留窗口" if exc.code == "receipt_expired" else "执行账本无可用位置，请求未受理",
                "nextAction": "核对原租约与回执，禁止重放旧请求，仅允许原持有者安全退出"})
        return JSONResponse(status_code=exc.status, content={"status": "rejected", "code": exc.code})

    def post(path, operation, asynchronous=False, native_read=False):
        async def endpoint(request: Request):
            nonlocal native_read_task
            value = None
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
                return failure(exc, value)
            except MutationDenied as exc:
                return JSONResponse(status_code=409, content={"status": "rejected", "code": exc.code})
        endpoint.__name__ = "execution_" + path.strip("/").replace("/", "_")
        router.add_api_route(path, endpoint, methods=["POST"])

    post("/lease", service.lease)
    post("/lease/renew", service.renew)
    post("/lease/release", service.release)
    post("/command", service.command, True)
    post("/capture", service.capture, native_read=True)

    if hasattr(service, "preparation_source"):
        post("/preparation-source", service.preparation_source, native_read=True)
    if hasattr(service, "content_pack_observation"):
        post("/content-packs/observe", service.content_pack_observation, native_read=True)

    @router.get("/content-packs/receipt/{command_id}")
    async def content_pack_receipt(command_id: str, request: Request):
        try:
            authorize(request)
            value = service.content_pack_receipt(command_id)
            if value is None:
                raise ExecutionError("receipt_not_found", "Read absence is not evidence that a native operation was not applied", 404)
            return JSONResponse(value, headers={"Cache-Control": "no-store"})
        except ExecutionError as exc:
            return failure(exc)

    @router.put("/authoring-inputs/{lease_id}/{fence}/{digest}")
    async def stage_authoring_input(lease_id: str, fence: int, digest: str, request: Request):
        try:
            authorize(request)
            kinds = request.query_params.getlist("kind")
            if len(kinds) != 1 or kinds[0] not in ("plan", "road"):
                raise ExecutionError("invalid_authoring_input", "One plan/road input kind is required", 400)
            kind = kinds[0]
            limit = (4 if kind == "plan" else 2) * 1024 * 1024
            expected_media = "application/json" if kind == "plan" else "application/xml"
            if request.headers.get("content-type", "").split(";")[0] != expected_media:
                raise ExecutionError("invalid_authoring_media", "Authoring input media type does not match its kind", 415)
            raw = bytearray()
            async with asyncio.timeout(15):
                async for part in request.stream():
                    if len(raw) + len(part) > limit:
                        raise ExecutionError("authoring_input_too_large", "Authoring input exceeds its original bounded budget", 413)
                    raw.extend(part)
            return service.stage_authoring_input(lease_id, fence, digest, kind, bytes(raw))
        except TimeoutError:
            return failure(ExecutionError("authoring_input_timeout", "Authoring input reception timed out", 408))
        except ExecutionError as exc:
            return failure(exc)
        except MutationDenied as exc:
            return JSONResponse(status_code=409, content={"status": "rejected", "code": exc.code})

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

    def missing_receipt(identifier):
        # Absence is a read result. It is never evidence that a delayed write cannot arrive.
        return JSONResponse(status_code=404, content={"code": "receipt_not_found", "requestId": identifier,
            "fence": None, "reason": "未找到该请求的回执，不能据此推断未执行",
            "nextAction": "核对持有者、代次和在途命令，禁止重发"})

    @router.get("/lease-request/{request_id}")
    async def lease_request(request_id: str, request: Request):
        try:
            authorize(request)
            value = service.lease_request(request_id)
            return value if value is not None else missing_receipt(request_id)
        except ExecutionError as exc:
            return failure(exc)

    @router.get("/receipt/{command_id}")
    async def receipt(command_id: str, request: Request):
        try:
            authorize(request)
            value = service.receipt(command_id)
            return JSONResponse(value, headers={"Cache-Control": "no-store"}) if value is not None else missing_receipt(command_id)
        except ExecutionError as exc:
            return failure(exc)

    @router.post("/maps/opendrive/{sha256}/{request_id}")
    async def load_opendrive(sha256: str, request_id: str, request: Request):
        try:
            authorize(request)
            if opendrive_loads is None:
                raise ExecutionError("opendrive_unavailable", "Native OpenDRIVE generation is unavailable", 503)
            if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/xml":
                raise ExecutionError("invalid_opendrive_content_type", "Expected application/xml", 415)
            source = request.headers.get("X-AIStar-Expected-Gateway", "")
            if not 0 < len(source) <= 8192 or not source.isascii():
                raise ExecutionError("invalid_identity", "Bounded gateway identity header is required", 400)
            identity = decode_object(source)
            payload = bytearray()
            async for chunk in request.stream():
                if len(payload) + len(chunk) > MAX_OPENDRIVE_BYTES:
                    raise ExecutionError("request_too_large", "OpenDRIVE body exceeds 2 MiB", 413)
                payload.extend(chunk)
            return await asyncio.to_thread(opendrive_loads.submit, request_id, sha256, bytes(payload), identity)
        except ExecutionError as exc:
            return failure(exc)
        except MutationDenied as exc:
            return JSONResponse(status_code=409, content={"status": "rejected", "code": exc.code})

    @router.get("/maps/opendrive/{sha256}/{request_id}")
    async def opendrive_receipt(sha256: str, request_id: str, request: Request):
        try:
            authorize(request)
            if opendrive_loads is None:
                raise ExecutionError("opendrive_unavailable", "Native OpenDRIVE generation is unavailable", 503)
            value = opendrive_loads.get(request_id, sha256)
            if value is None:
                raise ExecutionError("receipt_not_found", "OpenDRIVE receipt is absent", 404)
            return JSONResponse(value, headers={"Cache-Control": "no-store"})
        except ExecutionError as exc:
            return failure(exc)

    async def read_archive(operation, *arguments):
        nonlocal archive_read_task
        if raw_archive is None:
            raise ExecutionError("raw_archive_unavailable", "Raw sensor archive is unavailable", 503)
        if archive_read_task is not None and not archive_read_task.done():
            raise ExecutionError("raw_archive_busy", "One archive read is already in progress", 503)
        task = asyncio.create_task(asyncio.to_thread(getattr(raw_archive, operation), *arguments))
        archive_read_task = task
        task.add_done_callback(lambda completed: None if completed.cancelled() else completed.exception())
        try:
            return await asyncio.wait_for(asyncio.shield(task), 2.)
        except TimeoutError:
            raise ExecutionError("raw_archive_timeout", "The archive read exceeded its deadline", 503) from None
        except FileNotFoundError:
            raise ExecutionError("raw_sample_not_found", "The finalized Run or sample is absent", 404) from None
        except ConnectionError:
            raise ExecutionError("raw_archive_unavailable", "The archive service is unavailable", 503) from None
        except (OSError, ValueError, KeyError, TypeError):
            raise ExecutionError("raw_archive_corrupt", "The stored evidence could not be verified", 503) from None

    def check_raw_identity(run_id, kind):
        try:
            valid_run = str(uuid.UUID(run_id)) == run_id
        except ValueError:
            valid_run = False
        if not valid_run or kind not in RAW_SENSOR_KINDS:
            raise ExecutionError("invalid_raw_sample", "Invalid Run or sensor kind", 400)

    @router.get("/raw-sensors/{run_id}/{kind}")
    async def raw_index(run_id: str, kind: str, request: Request, offset: int = 0, limit: int = 50):
        try:
            authorize(request)
            check_raw_identity(run_id, kind)
            if not 0 <= offset <= 3600 or not 1 <= limit <= 50:
                raise ExecutionError("invalid_raw_page", "Invalid archive index page", 400)
            manifest = await read_archive("manifest", run_id)
            sensor = next((row for row in manifest["sensors"] if row["kind"] == kind), None)
            if sensor is None:
                raise ExecutionError("raw_sample_not_found", "The sensor is absent from this Run", 404)
            rows = sensor["samples"]
            return {"runId": run_id, "kind": kind, "status": manifest["status"],
                    "total": len(rows), "offset": offset, "samples": rows[offset:offset + limit]}
        except ExecutionError as exc:
            return failure(exc)

    @router.get("/raw-sensors/{run_id}/{kind}/{frame}")
    async def raw_sample(run_id: str, kind: str, frame: int, request: Request):
        try:
            authorize(request)
            check_raw_identity(run_id, kind)
            if not 0 <= frame < 2**53:
                raise ExecutionError("invalid_raw_sample", "Invalid Run, sensor kind or frame", 400)
            sample, payload = await read_archive("read_sample", run_id, kind, frame)
            if (len(payload) > MAX_SAMPLE_BYTES or sample["frame"] != frame or sample["bytes"] != len(payload)):
                raise ExecutionError("raw_archive_corrupt", "The sample manifest differs from the payload", 503)
            return Response(payload, media_type="application/octet-stream", headers={
                "Cache-Control": "no-store", "X-AIStar-SHA256": sample["sha256"],
                "X-AIStar-Raw-Format": sample["metadata"]["format"],
                "X-AIStar-Simulation-Time": str(sample["timestamp"]),
            })
        except ExecutionError as exc:
            return failure(exc)

    return router
