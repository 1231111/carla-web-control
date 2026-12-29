"""Authenticated, bounded HTTP facade for the PostgreSQL memory module."""
from __future__ import annotations

import asyncio
from functools import lru_cache
import json
import re
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from ..application.service import MemoryService
from ..contracts import requests as contracts
from ..domain.errors import MemoryError
from ..domain.diagnostics import request_operation, request_trace


MAX_BODY_BYTES = 128 * 1024
_KEY = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_PAGING = (("limit", 50, 1, 100), ("offset", 0, 0, 10000))


def _response(data=None, *, status=200, reason=None, message="success"):
    return JSONResponse({"code": 0 if status < 400 else status,
                         "contractVersion": "aw-hil.agent-memory/1",
                         "message": message, "data": jsonable_encoder(data),
                         "traceId": request_trace.get() or str(uuid4()), **({"reason": reason} if reason else {})},
                        status_code=status,
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate JSON field")
    return value


def _identifier(value):
    try:
        if str(UUID(value)) != value:
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise MemoryError(422, "memory_contract_invalid", "编号必须是规范 UUID") from None
    return value


def _key(request):
    values = request.headers.getlist("idempotency-key")
    if len(values) != 1 or _KEY.fullmatch(values[0]) is None:
        raise MemoryError(428, "idempotency_required", "请提供唯一的 1–128 字符 Idempotency-Key")
    return values[0]


async def _body(request, schema=None, *, allow_empty=False):
    media = request.headers.getlist("content-type")
    lengths = request.headers.getlist("content-length")
    expected = None
    if lengths:
        if (len(lengths) != 1 or len(lengths[0]) > 20
                or not lengths[0].isascii() or not lengths[0].isdecimal()):
            raise MemoryError(400, "memory_contract_invalid", "请求长度头无效")
        expected = int(lengths[0])
        if expected > MAX_BODY_BYTES:
            raise MemoryError(413, "memory_request_too_large", "记忆请求超过大小限制")
    if request.headers.getlist("content-encoding"):
        raise MemoryError(415, "memory_contract_invalid", "记忆请求不接受压缩正文")
    if not (allow_empty and expected in (None, 0) and not media):
        if len(media) != 1 or media[0].partition(";")[0].strip().lower() != "application/json":
            raise MemoryError(415, "memory_contract_invalid", "请求须为 application/json")
    raw = bytearray()
    try:
        async with asyncio.timeout(3):
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_BODY_BYTES:
                    raise MemoryError(413, "memory_request_too_large", "记忆请求超过大小限制")
                raw.extend(chunk)
    except TimeoutError:
        raise MemoryError(408, "memory_request_timeout", "读取记忆请求超时") from None
    if expected is not None and len(raw) != expected:
        raise MemoryError(400, "memory_contract_invalid", "请求长度与声明不符")
    try:
        def reject_constant(value):
            raise ValueError("non-finite JSON")
        value = {} if not raw and allow_empty else json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=reject_constant)
        if type(value) is not dict:
            raise ValueError("expected object")
        if schema is None:
            if value:
                raise ValueError("unexpected fields")
            return value
        return schema.model_validate(value).model_dump(mode="json", exclude_unset=True)
    except (ValueError, UnicodeError, RecursionError, ValidationError):
        raise MemoryError(422, "memory_contract_invalid", "请求字段、类型或取值无效") from None


def _page(request):
    pairs = request.query_params.multi_items()
    if len(pairs) != len(request.query_params) or set(request.query_params) - {"limit", "offset"}:
        raise MemoryError(422, "memory_contract_invalid", "分页参数重复或不受支持")
    try:
        values = {}
        for name, default, low, high in _PAGING:
            text = request.query_params.get(name, str(default))
            if not text.isascii() or not text.isdecimal() or len(text) > 5:
                raise ValueError()
            values[name] = int(text)
            if not low <= values[name] <= high:
                raise ValueError()
        return values
    except ValueError:
        raise MemoryError(422, "memory_contract_invalid", "分页参数超出范围") from None


def _openapi_page():
    # Publish metadata without moving query parsing before authentication.
    return {"parameters": [{"name": name, "in": "query", "required": False,
        "schema": {"type": "integer", "default": default, "minimum": low, "maximum": high}}
        for name, default, low, high in _PAGING]}


def _openapi_contract(model=None, *, write=True, required=True):
    """Publish the same contracts without moving body parsing before auth.

    Models are deliberately not FastAPI body parameters: the authenticated
    principal must be checked before reading/validating client content. Inline
    local Pydantic definitions so document-root references remain valid when
    FastAPI embeds the schema inside an operation's requestBody.
    """
    schema = model.model_json_schema() if model else {"type": "object", "properties": {},
                                                     "additionalProperties": False}
    definitions = schema.pop("$defs", {})

    def inline(value, trail=()):
        if isinstance(value, list):
            return [inline(item, trail) for item in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            reference = value["$ref"]
            prefix = "#/$defs/"
            name = reference[len(prefix):] if reference.startswith(prefix) else None
            if name not in definitions or name in trail:
                raise ValueError("Memory request schema must use nonrecursive local definitions")
            resolved = inline(definitions[name], (*trail, name))
            siblings = {key: inline(item, trail) for key, item in value.items() if key != "$ref"}
            return {"allOf": [resolved], **siblings} if siblings else resolved
        return {key: inline(item, trail) for key, item in value.items()}

    extra = {"requestBody": {"required": required,
                             "content": {"application/json": {"schema": inline(schema)}}}}
    if write:
        extra["parameters"] = [{"name": "Idempotency-Key", "in": "header", "required": True,
            "description": "Stable key for this operation; the same key with different input is rejected.",
            "schema": {"type": "string", "minLength": 1, "maxLength": 128,
                       "pattern": "^[A-Za-z0-9_.:-]{1,128}$"}}]
    return extra


def build_router(runtime, service=None):
    """No connection, migration, worker, or anonymous compatibility on import."""
    router = APIRouter(prefix="/api/v1/agent", tags=["Agent记忆"])

    @lru_cache(maxsize=1)
    def resolve_service():
        return service if service is not None else MemoryService.from_environment()

    async def authorize(request, write):
        actor = await run_in_threadpool(runtime.principal_from_request, request, runtime.users)
        if actor is None:
            raise MemoryError(401, "agent_auth_required", "请先登录平台")
        if (actor.get("client") != "platform" or not isinstance(actor.get("id"), str)
                or not actor["id"] or actor.get("role") not in {"admin", "operator", "viewer"}):
            raise MemoryError(403, "memory_scope_denied", "当前身份不能访问 Agent 记忆")
        if write and actor["role"] not in {"admin", "operator"}:
            raise MemoryError(403, "memory_scope_denied", "当前账户只允许读取记忆")
        return actor

    async def execute(request, method, *, write=False, schema=None, identity=None,
                      paginated=False, empty=False):
        trace_token = request_trace.set(str(uuid4()))
        operation_token = request_operation.set(method)
        try:
            actor = await authorize(request, write)
            if identity is not None:
                identity = _identifier(identity)
            key = _key(request) if write else None
            data = await _body(request, schema, allow_empty=empty) if schema or empty else None
            page = _page(request) if paginated else {}
            arguments = [actor]
            if identity is not None:
                arguments.append(identity)
            if data is not None and not empty:
                arguments.append(data)
            if write:
                arguments.append(key)
            def perform():
                return getattr(resolve_service(), method)(*arguments, **page)
            return _response(await run_in_threadpool(perform))
        except MemoryError as exc:
            return _response(getattr(exc, "details", None), status=exc.status,
                             reason=exc.reason, message=exc.message)
        except HTTPException as exc:
            status = exc.status_code if exc.status_code in {401, 403, 503} else 401
            reason = ("agent_auth_required" if status == 401 else
                      "memory_scope_denied" if status == 403 else
                      "identity_unavailable")
            message = ("请先登录平台" if status == 401 else
                       "当前身份不能访问 Agent 记忆" if status == 403 else
                       "身份服务暂不可用")
            return _response(status=status, reason=reason, message=message)
        except RequestValidationError:
            return _response(status=422, reason="memory_contract_invalid", message="请求格式无效")
        except (ConnectionError, OSError):
            return _response(status=503, reason="memory_store_unavailable", message="记忆存储暂不可用")
        finally:
            request_operation.reset(operation_token)
            request_trace.reset(trace_token)

    @router.post("/sessions", openapi_extra=_openapi_contract(contracts.SessionCreate))
    async def create_session(request: Request):
        return await execute(request, "create_session", write=True, schema=contracts.SessionCreate)

    @router.get("/sessions", openapi_extra=_openapi_page())
    async def list_sessions(request: Request):
        return await execute(request, "list_sessions", paginated=True)

    @router.get("/sessions/{session_id}")
    async def get_session(session_id: str, request: Request):
        return await execute(request, "get_session", identity=session_id)

    @router.post("/sessions/{session_id}/tasks", openapi_extra=_openapi_contract(contracts.TaskCreate))
    async def create_task(session_id: str, request: Request):
        return await execute(request, "create_task", write=True, identity=session_id, schema=contracts.TaskCreate)

    @router.get("/sessions/{session_id}/tasks", openapi_extra=_openapi_page())
    async def list_tasks(session_id: str, request: Request):
        return await execute(request, "list_tasks", identity=session_id, paginated=True)

    @router.get("/sessions/{session_id}/operations", openapi_extra=_openapi_page())
    async def list_operations(session_id: str, request: Request):
        return await execute(request, "list_operations", identity=session_id, paginated=True)

    @router.post("/memories/search", openapi_extra=_openapi_contract(contracts.SearchRequest, write=False))
    async def search(request: Request):
        return await execute(request, "search", schema=contracts.SearchRequest)

    @router.post("/memories", openapi_extra=_openapi_contract(contracts.MemoryCreate))
    async def create_memory(request: Request):
        return await execute(request, "create_memory", write=True, schema=contracts.MemoryCreate)

    @router.get("/memories/{memory_id}")
    async def get_memory(memory_id: str, request: Request):
        return await execute(request, "get_memory", identity=memory_id)

    @router.patch("/memories/{memory_id}", openapi_extra=_openapi_contract(contracts.MemoryUpdate))
    async def update_memory(memory_id: str, request: Request):
        return await execute(request, "update_memory", write=True, identity=memory_id, schema=contracts.MemoryUpdate)

    @router.post("/memories/{memory_id}/confirm", openapi_extra=_openapi_contract(contracts.RevisionRequest))
    async def confirm_memory(memory_id: str, request: Request):
        return await execute(request, "confirm_memory", write=True, identity=memory_id, schema=contracts.RevisionRequest)

    @router.delete("/memories/{memory_id}", openapi_extra=_openapi_contract(contracts.RevisionRequest))
    async def forget_memory(memory_id: str, request: Request):
        return await execute(request, "forget_memory", write=True, identity=memory_id, schema=contracts.RevisionRequest)

    @router.get("/conflicts/{conflict_id}")
    async def get_conflict(conflict_id: str, request: Request):
        return await execute(request, "get_conflict", identity=conflict_id)

    @router.post("/conflicts/{conflict_id}/resolve", openapi_extra=_openapi_contract(contracts.ConflictResolve))
    async def resolve_conflict(conflict_id: str, request: Request):
        return await execute(request, "resolve_conflict", write=True, identity=conflict_id, schema=contracts.ConflictResolve)

    @router.post("/contexts", openapi_extra=_openapi_contract(contracts.ContextCreate))
    async def build_context(request: Request):
        return await execute(request, "build_context", write=True, schema=contracts.ContextCreate)

    @router.get("/contexts/{context_id}")
    async def get_context(context_id: str, request: Request):
        return await execute(request, "get_context", identity=context_id)

    @router.get("/tasks/{task_id}/checkpoint")
    async def get_checkpoint(task_id: str, request: Request):
        return await execute(request, "get_checkpoint", identity=task_id)

    @router.put("/tasks/{task_id}/checkpoint", openapi_extra=_openapi_contract(contracts.CheckpointPut))
    async def put_checkpoint(task_id: str, request: Request):
        return await execute(request, "put_checkpoint", write=True, identity=task_id, schema=contracts.CheckpointPut)

    @router.post("/operations", openapi_extra=_openapi_contract(contracts.OperationPrepare))
    async def prepare_operation(request: Request):
        return await execute(request, "prepare_operation", write=True, schema=contracts.OperationPrepare)

    @router.get("/operations/{operation_id}")
    async def get_operation(operation_id: str, request: Request):
        return await execute(request, "get_operation", identity=operation_id)

    @router.post("/operations/{operation_id}/dispatch", openapi_extra=_openapi_contract(contracts.RevisionRequest))
    async def dispatch_operation(operation_id: str, request: Request):
        return await execute(request, "dispatch_operation", write=True, identity=operation_id, schema=contracts.RevisionRequest)

    @router.post("/operations/{operation_id}/outcome", openapi_extra=_openapi_contract(contracts.OperationFinish))
    async def finish_operation(operation_id: str, request: Request):
        return await execute(request, "finish_operation", write=True, identity=operation_id, schema=contracts.OperationFinish)

    @router.post("/sessions/{session_id}/recover", openapi_extra=_openapi_contract(required=False))
    async def recover(session_id: str, request: Request):
        return await execute(request, "recover", write=True, identity=session_id, empty=True)

    return router
