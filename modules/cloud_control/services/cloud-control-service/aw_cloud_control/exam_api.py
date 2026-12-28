"""Versioned mTLS cloud-exam boundary assembled by the existing listener."""
from __future__ import annotations

import asyncio
import json
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from cluster_runtime.transport import VERSION, VERSION_HEADER, strict_json

from .protocol import check


def build_exam_router(exam, authorize, admin_key):
    router = APIRouter(prefix="/internal/v1/exam/cloud", tags=["cloud-exam"])

    async def perform(request, operation, run_id=None, expected_run=None):
        authorize(request, admin_key)
        check(request.headers.getlist(VERSION_HEADER.lower()) == [VERSION], "cluster_contract_version", 409)
        if run_id is None:
            check(request.headers.get("content-type", "").split(";")[0].lower() == "application/json", "json_required", 415)
            raw = bytearray()
            try:
                async with asyncio.timeout(3):
                    async for chunk in request.stream():
                        check(len(raw)+len(chunk) <= 256*1024, "body_too_large", 413)
                        raw.extend(chunk)
                value = strict_json(bytes(raw))
                check(type(value) is dict, "json_object_required")
                if expected_run is not None:
                    check(value.get("runId") == expected_run, "cloud abort URL/Run differs")
            except (ValueError, RecursionError, TimeoutError) as error:
                raise HTTPException(400, "invalid_or_incomplete_cloud_json") from error
        else:
            value = run_id
        try:
            result = await asyncio.to_thread(exam.execute, operation, value)
        except (ValueError, KeyError, TypeError) as error:
            raise HTTPException(422, str(error)[:1024]) from error
        except OSError as error:
            raise HTTPException(503, "cloud_exam_audit_unavailable") from error
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @router.post("/runs")
    async def bind(request: Request):
        return await perform(request, "bind")

    @router.get("/runs/{run_id}")
    async def query(request: Request, run_id: str):
        return await perform(request, "query", run_id)

    @router.post("/runs/{run_id}/close")
    async def close(request: Request, run_id: str):
        return await perform(request, "close", run_id)

    @router.post("/runs/{run_id}/abort")
    async def abort(request: Request, run_id: str):
        return await perform(request, "abort", expected_run=run_id)

    @router.post("/frame")
    async def frame(request: Request):
        return await perform(request, "frame")

    @router.post("/commands")
    async def external(request: Request):
        return await perform(request, "external")

    @router.post("/acks")
    async def acknowledge(request: Request):
        return await perform(request, "ack")

    return router
