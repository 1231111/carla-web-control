"""Owned read/cancel boundary for the single offline tool coordinator."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .authoritative_export import identity_headers
from .export_contract import ExportError, error_response


def create_tool_job_router():
    router = APIRouter(prefix="/api/v1/scene-editor/tool-jobs")

    @router.get("/{job_id}")
    async def read(request: Request, job_id: str):
        try:
            owner = identity_headers(request)["X-AW-User"]
            return request.app.state.scene_tool_jobs.get(owner, job_id)
        except ExportError as exc:
            return JSONResponse(status_code=exc.status, content=error_response(exc))

    @router.post("/{job_id}/cancel")
    async def cancel(request: Request, job_id: str):
        try:
            owner = identity_headers(request)["X-AW-User"]
            return await request.app.state.scene_tool_jobs.cancel(owner, job_id)
        except ExportError as exc:
            return JSONResponse(status_code=exc.status, content=error_response(exc))

    return router
