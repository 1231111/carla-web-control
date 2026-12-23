"""HTTP boundary for the versioned scene export contract."""
from __future__ import annotations

import asyncio
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from contextlib import asynccontextmanager
import os

from .export_contract import EXPORT_CONTRACT, ExportError, error_response
from .authoritative_export import resolve_export_request, identity_headers
from .offline_tool_runner import run_esmini_async
from .tool_jobs import ToolJobManager
from .tool_lock import nominal_admission, ToolUnavailable
from .xosc_export import export_bundle, export_xosc
from .xosc_validation import validate_xosc

MAX_REQUEST_BYTES = 4 * 1024 * 1024


def create_export_router(platform_url="http://127.0.0.1:8000", timeout=15, transport=lambda: None) -> APIRouter:
    @asynccontextmanager
    async def lifespan(app):
        manager = ToolJobManager()
        app.state.scene_tool_jobs = manager
        try:
            yield
        finally:
            app.state.scene_tool_shutdown = await manager.close()

    router = APIRouter(prefix="/api/v1/scene-export", tags=["scene-export"], lifespan=lifespan)

    @router.get("/contract")
    async def contract():
        return {"contract": EXPORT_CONTRACT, "engineVerified": False,
                "authority": "platform-immutable-version", "requestFields": ["scenarioId", "scenarioVersionId", "options"],
                "routes": ["/api/v1/scene-export/validate", "/api/v1/scene-export/bundle",
                           "/api/v1/scene-export/esmini"]}

    async def body(request: Request):
        return await resolve_export_request(request, platform_url, timeout, transport)

    @router.post("/validate")
    async def validate(request: Request):
        try:
            raw, manifest = await asyncio.to_thread(export_xosc, await body(request))
            result = await asyncio.to_thread(validate_xosc, raw)
            return {"contract": EXPORT_CONTRACT, "engineVerified": False,
                    "export": {"sha256": manifest["members"]["scene.xosc"]}, "validation": result}
        except ExportError as exc:
            return JSONResponse(status_code=exc.status, content=error_response(exc))

    @router.post("/bundle")
    async def bundle(request: Request):
        try:
            raw, manifest = await asyncio.to_thread(export_bundle, await body(request))
            return Response(raw, media_type="application/zip", headers={
                "Content-Disposition": 'attachment; filename="scene-export.zip"',
                "X-Scene-Export": EXPORT_CONTRACT,
                "X-Scene-Xosc-Sha256": manifest["members"]["scene.xosc"],
            })
        except ExportError as exc:
            return JSONResponse(status_code=exc.status, content=error_response(exc))

    @router.post("/esmini")
    async def esmini(request: Request):
        try:
            owner = identity_headers(request)["X-AW-User"]
            if not os.environ.get("ESMINI_BIN", "").strip():
                raise ExportError("tool_not_configured", "esmini未配置，离线真校验未接入", status=501)
            try:
                tool_evidence = await nominal_admission()
            except (ToolUnavailable, OSError, ValueError, KeyError, TypeError) as exc:
                raise ExportError("tool_not_admitted", "esmini未通过固定版本与文件准入，禁止执行", status=501) from exc
            payload = await body(request)
            xosc, manifest = await asyncio.to_thread(export_xosc, payload)
            road = bytes.fromhex(payload["roadBytes"]) if "roadBytes" in payload else None
            manager = request.app.state.scene_tool_jobs
            async def runner(cancelled, phase):
                return await run_esmini_async(xosc, road, cancel_event=cancelled, phase_callback=phase)
            job = await manager.submit(owner, runner, manifest["members"]["scene.xosc"],
                                       {"tool": "esmini", "probeStatus": "pending", **tool_evidence})
            job["statusUrl"] = "/api/v1/scene-editor/tool-jobs/" + job["jobId"]
            job["cancelUrl"] = job["statusUrl"] + "/cancel"
            return JSONResponse(status_code=202, content=job)
        except ExportError as exc:
            return JSONResponse(status_code=exc.status, content=error_response(exc))

    return router
