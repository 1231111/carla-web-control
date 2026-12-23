"""Read-only authoring import admission; no CARLA or persistence side effects."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .authoring_import import IMPORT_CONTRACT, MAX_BUNDLE_BYTES, validate_import_bundle
from .bounded_http import read_limited
from .export_contract import ExportError, error_response


def create_import_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/scene-import", tags=["scene-import"])

    @router.get("/contract")
    async def contract():
        return {"contract": IMPORT_CONTRACT, "engineVerified": False,
                "routes": ["/api/v1/scene-import/validate"]}

    @router.post("/validate")
    async def validate(request: Request):
        try:
            return validate_import_bundle(await read_limited(request, MAX_BUNDLE_BYTES))
        except ExportError as exc:
            return JSONResponse(status_code=exc.status, content=error_response(exc))

    return router

