"""HTTP boundary for the versioned scene export contract."""
from __future__ import annotations

import asyncio
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .export_contract import EXPORT_CONTRACT, ExportError, error_response
from .authoritative_export import resolve_export_request
from .offline_tool_runner import run_esmini
from .xosc_export import export_bundle, export_xosc
from .xosc_validation import validate_xosc

MAX_REQUEST_BYTES = 4 * 1024 * 1024


def create_export_router(platform_url="http://127.0.0.1:8000", timeout=15, transport=lambda: None) -> APIRouter:
    router = APIRouter(prefix="/api/v1/scene-export", tags=["scene-export"])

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
            payload = await body(request)
            xosc, _ = await asyncio.to_thread(export_xosc, payload)
            road = bytes.fromhex(payload["roadBytes"]) if "roadBytes" in payload else None
            return run_esmini(xosc, road)
        except ExportError as exc:
            return JSONResponse(status_code=exc.status, content=error_response(exc))

    return router
