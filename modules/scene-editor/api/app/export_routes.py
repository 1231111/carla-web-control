"""HTTP boundary for the versioned scene export contract."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .export_contract import EXPORT_CONTRACT, ExportError, error_response
from .offline_tool_runner import run_esmini
from .xosc_export import export_bundle, export_xosc
from .xosc_validation import validate_xosc

MAX_REQUEST_BYTES = 4 * 1024 * 1024


def create_export_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/scene-export", tags=["scene-export"])

    @router.get("/contract")
    async def contract():
        return {"contract": EXPORT_CONTRACT, "engineVerified": False,
                "routes": ["/api/v1/scene-export/validate", "/api/v1/scene-export/bundle",
                           "/api/v1/scene-export/esmini"]}

    async def body(request: Request):
        try:
            raw = await request.body()
            if len(raw) > MAX_REQUEST_BYTES:
                raise ExportError("request_size_limit", "导出请求超过 4 MiB")
            import json
            return json.loads(raw)
        except ExportError:
            raise
        except Exception as exc:
            raise ExportError("invalid_json", "导出请求 JSON 无法解析") from exc

    @router.post("/validate")
    async def validate(request: Request):
        try:
            raw, manifest = export_xosc(await body(request))
            result = validate_xosc(raw)
            return {"contract": EXPORT_CONTRACT, "engineVerified": False,
                    "export": {"sha256": manifest["members"]["scene.xosc"]}, "validation": result}
        except ExportError as exc:
            return JSONResponse(status_code=422, content=error_response(exc))

    @router.post("/bundle")
    async def bundle(request: Request):
        try:
            raw, manifest = export_bundle(await body(request))
            return Response(raw, media_type="application/zip", headers={
                "Content-Disposition": 'attachment; filename="scene-export.zip"',
                "X-Scene-Export": EXPORT_CONTRACT,
                "X-Scene-Xosc-Sha256": manifest["members"]["scene.xosc"],
            })
        except ExportError as exc:
            return JSONResponse(status_code=422, content=error_response(exc))

    @router.post("/esmini")
    async def esmini(request: Request):
        try:
            payload = await body(request)
            raw = payload.get("xoscBytesHex") if isinstance(payload, dict) else None
            if not isinstance(raw, str):
                raise ExportError("missing_xosc", "需要 xoscBytesHex")
            try:
                xosc = bytes.fromhex(raw)
            except ValueError as exc:
                raise ExportError("invalid_xosc", "xoscBytesHex 不是十六进制字节") from exc
            road_raw = payload.get("roadBytesHex")
            road = None
            if road_raw is not None:
                if not isinstance(road_raw, str):
                    raise ExportError("invalid_road_bytes", "roadBytesHex 不是字符串")
                try:
                    road = bytes.fromhex(road_raw)
                except ValueError as exc:
                    raise ExportError("invalid_road_bytes", "roadBytesHex 不是十六进制字节") from exc
            return run_esmini(xosc, road)
        except ExportError as exc:
            return JSONResponse(status_code=422, content=error_response(exc))

    return router
