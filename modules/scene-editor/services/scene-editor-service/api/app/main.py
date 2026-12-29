"""Scene-editor contract gateway.

The platform-api remains the single source of truth for scenarios and
versions. This service is the independently deployable editor boundary:
it forwards the scenario contract, preserves identity headers and
upstream status codes, and fails closed (502) when upstream is down.
"""
from __future__ import annotations
import os
import asyncio
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from .tool_configuration import configure_tools
from .bounded_http import read_limited, read_json_limited
from .export_contract import ExportError, error_response
from .authoritative_export import resolve_export_request
from .xosc_export import export_xosc as authoritative_xosc

configure_tools()

from . import pipeline, road_templates
from .document_routes import create_document_router
from .road_routes import create_road_router
from .native_map_geometry import create_native_map_router
from .asset_routes import create_asset_router
from .tool_routes import create_tool_router

from .blender_routes import create_blender_router
from .modeling_routes import create_modeling_router
from .export_routes import create_export_router
from .import_routes import create_import_router
from .tool_job_routes import create_tool_job_router
from .vehicle_dynamics_routes import create_vehicle_dynamics_router
from .export_readiness import create_export_readiness_router
from .authoring_export_routes import create_authoring_export_router
from .editor_session import EditorSessions, EditorSessionMiddleware

CONTRACT = "aw-hil.scene-editor/1"
PLATFORM_API_URL = os.environ.get("PLATFORM_API_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT = float(os.environ.get("SCENE_EDITOR_UPSTREAM_TIMEOUT", "15"))
FORWARD_HEADERS = ("x-aw-user", "authorization", "x-aw-service-client", "content-type")
app = FastAPI(title="scene-editor-service", version="1.0.0")
_transport: httpx.AsyncBaseTransport | None = None

def set_transport(t):  # test seam
    global _transport; _transport = t

editor_sessions = EditorSessions(PLATFORM_API_URL, TIMEOUT, lambda: _transport,
    public_origin=os.environ.get("SCENE_EDITOR_PUBLIC_ORIGIN", ""))
app.add_middleware(EditorSessionMiddleware, authority=editor_sessions)
app.include_router(editor_sessions.router())

app.include_router(create_document_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_road_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_native_map_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_asset_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_tool_router())

app.include_router(create_blender_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_modeling_router(TIMEOUT, PLATFORM_API_URL, lambda: _transport))
app.include_router(create_export_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_import_router())
app.include_router(create_tool_job_router())
app.include_router(create_vehicle_dynamics_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_export_readiness_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))
app.include_router(create_authoring_export_router(PLATFORM_API_URL, TIMEOUT, lambda: _transport))

@app.get("/health")
async def health():
    return {"status": "ok", "contract": CONTRACT, "upstream": PLATFORM_API_URL}

@app.get("/api/v1/scene-editor/contract")
async def contract():
    return {"contract": CONTRACT, "scenarioSource": "platform-api",
            "pipeline": pipeline.PIPELINE_CONTRACT, "route": pipeline.ROUTE,
            "routes": ["/api/v1/scene-editor/session", "/api/v1/scenarios", "/api/v1/scenarios/{id}",
                       "/api/v1/scenarios/{id}/versions",
                       "/api/v1/scene-pipeline/export-xosc",
                       "/api/v1/scene-pipeline/validate-xosc",
                       "/api/v1/scene-pipeline/execute-xosc",
                       "/api/v1/scene-pipeline/validate-xodr",
                       "/api/v1/scene-pipeline/road-templates",
                       "/api/v1/scene-pipeline/generate-road",
                       "/api/v1/scene-editor/roads/templates",
                       "/api/v1/scene-editor/roads/generate",
                       "/api/v1/scene-editor/roads/import",
                       "/api/v1/scene-editor/roads/store",
                       "/api/v1/scene-editor/roads/export",
                       "/api/v1/scene-editor/roads/library",
                       "/api/v1/scene-editor/roads/bound/{sha256}",
                       "/api/v1/scene-editor/roads/derive-friction",
                       "/api/v1/scene-editor/roads/native-map-geometry",
                       "/api/v1/scene-editor/assets",
                       "/api/v1/scene-editor/assets/files",
                       "/api/v1/scene-editor/assets/files/{sha256}",
                       "/api/v1/scene-editor/assets/bundles",
                       "/api/v1/scene-editor/assets/bundles/{sha256}",
                       "/api/v1/scene-editor/assets/{assetId}/versions/{version}/bundles/{sha256}",
                       "/api/v1/scene-editor/assets/{assetId}/versions/{version}/files/{sha256}",
                       "/api/v1/scene-editor/assets/{assetId}/versions/{version}/quality-review",
                       "/api/v1/scene-editor/blender/profiles",
                       "/api/v1/scene-editor/modeling/specs",
                       "/api/v1/scene-editor/modeling/drafts",
                       "/api/v1/scene-editor/modeling/drafts/{id}/blender-session",
                       "/api/v1/scene-editor/modeling/drafts/{id}/submit",
                       "/api/v1/scene-editor/modeling/published",
                       "/api/v1/scene-editor/blender/process",
                       "/api/v1/scene-export/contract",
                       "/api/v1/scene-export/validate",
                       "/api/v1/scene-export/bundle",
                       "/api/v1/scene-export/esmini",
                       "/api/v1/scene-editor/tool-jobs/{jobId}",
                       "/api/v1/scene-editor/tool-jobs/{jobId}/cancel",
                       "/api/v1/scene-import/contract",
                       "/api/v1/scene-import/validate",
                       "/api/v1/scene-editor/vehicle-dynamics",
                       "/api/v1/scene-editor/vehicle-dynamics/capabilities",
                       "/api/v1/scene-editor/vehicle-dynamics/{id}/versions/{version}",
                       "/api/v1/scene-editor/exports/preflight",
                       "/api/v1/scene-editor/exports/package"]}

async def _proxy(request: Request, path: str):
    headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_HEADERS}
    headers['Accept-Encoding']='identity'
    body = bytearray()
    try:
        async with asyncio.timeout(TIMEOUT):
            async for chunk in request.stream():
                if len(body)+len(chunk)>4*1024*1024:
                    return JSONResponse(status_code=413,content={'code':413,'message':'场景请求超过4MiB','data':None})
                body.extend(chunk)
            async with httpx.AsyncClient(transport=_transport, timeout=TIMEOUT,follow_redirects=False) as client:
                async with client.stream(request.method, f"{PLATFORM_API_URL}{path}",
                    params=list(request.query_params.multi_items()), content=bytes(body) or None, headers=headers) as upstream:
                    content=bytearray()
                    if upstream.headers.get('content-encoding','identity').lower()!='identity':
                        return JSONResponse(status_code=502,content={'code':502,'message':'主场景库返回非约定压缩流','data':None})
                    async for chunk in upstream.aiter_bytes():
                        if len(content)+len(chunk)>16*1024*1024:
                            return JSONResponse(status_code=502,content={'code':502,'message':'主场景库回执超过16MiB','data':None})
                        content.extend(chunk)
                    status=upstream.status_code
                    mime=upstream.headers.get('content-type','application/json')
                    response_headers={k:v for k,v in upstream.headers.items()
                        if k.lower() in ('content-disposition','x-aw-workstation-proxy')}
    except (httpx.HTTPError,TimeoutError) as exc:
        return JSONResponse(status_code=502, content={
            "code": 502, "message": f"场景库服务不可用: {exc.__class__.__name__}",
            "data": None, "contract": CONTRACT})
    return Response(content=bytes(content),status_code=status,media_type=mime,headers=response_headers)

@app.api_route("/api/v1/scenarios", methods=["GET", "POST"])
async def scenarios(request: Request):
    return await _proxy(request, "/api/v1/scenarios")

@app.api_route("/api/v1/scenarios/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def scenario_item(request: Request, rest: str):
    return await _proxy(request, f"/api/v1/scenarios/{rest}")


# --- B route: self canvas -> generate -> validate -> execute ---
@app.post("/api/v1/scene-pipeline/export-xosc")
async def export_xosc(request: Request):
    """Compatibility URL, using the same authoritative export boundary."""
    try:
        payload = await resolve_export_request(request, PLATFORM_API_URL, TIMEOUT, lambda: _transport)
        raw, _ = await asyncio.to_thread(authoritative_xosc, payload)
    except ExportError as exc:
        return JSONResponse(status_code=exc.status, content=error_response(exc))
    return Response(content=raw, media_type="application/xml", headers={
        "Content-Disposition": 'attachment; filename="scene.xosc"',
        "X-Scene-Pipeline": pipeline.PIPELINE_CONTRACT})

@app.post("/api/v1/scene-pipeline/validate-xosc")
async def validate_xosc(request: Request):
    try:
        return pipeline.validate_xosc(await read_limited(request, 2*1024*1024, TIMEOUT))
    except ExportError as exc:
        return JSONResponse(status_code=exc.status, content=error_response(exc))

@app.post("/api/v1/scene-pipeline/execute-xosc")
async def execute_xosc(request: Request):
    try:
        await read_limited(request, 2*1024*1024, TIMEOUT)
    except ExportError as exc:
        return JSONResponse(status_code=exc.status, content=error_response(exc))
    # A configured command is not an execution lease. This historical endpoint
    # must never create a second CARLA world writer outside the formal Run chain.
    return JSONResponse(status_code=501, content={"contract": pipeline.PIPELINE_CONTRACT,
        "status": "blocked", "passed": False, "engineVerified": False,
        "detail": "场景正式运行必须通过测试任务冻结、运行时租约与回读；禁止此旧接口直接启动ScenarioRunner"})

@app.post("/api/v1/scene-pipeline/validate-xodr")
async def validate_xodr(request: Request):
    try:
        return pipeline.validate_xodr(await read_limited(request, 2*1024*1024, TIMEOUT))
    except ExportError as exc:
        return JSONResponse(status_code=exc.status, content=error_response(exc))

@app.get("/api/v1/scene-pipeline/road-templates")
async def road_template_list():
    return {"contract": road_templates.ROAD_CONTRACT,
            "templates": road_templates.TEMPLATES}

@app.post("/api/v1/scene-pipeline/generate-road")
async def generate_road(request: Request):
    """Generate OpenDRIVE from a phase-1 road template (offline validated)."""
    try:
        body = await read_json_limited(request, 4*1024*1024, TIMEOUT)
    except ExportError as exc:
        return JSONResponse(status_code=exc.status, content=error_response(exc))
    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"code": 400,
            "message": "请求须为对象", "data": None})
    try:
        result = road_templates.generate_road(
            str(body.get("template") or ""), body.get("params") or {})
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"code": 400,
            "message": str(exc), "data": None})
    if body.get("format") == "summary":
        return {k: v for k, v in result.items() if k != "xodr"}
    return Response(content=result["xodr"], media_type="application/xml",
        headers={"Content-Disposition": 'attachment; filename="road.xodr"',
                 "X-Road-Template": road_templates.ROAD_CONTRACT,
                 "X-Road-Validation-Level": result["validationLevel"],
                 "X-Road-Standard-Passed": str(result["standardValidation"]["passed"]).lower(),
                 "X-Road-Sha256": result["sha256"]})
