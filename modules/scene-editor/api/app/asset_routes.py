"""Authenticated ActorAsset gateway. It never stores a second registry."""
from __future__ import annotations
import httpx
import json
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response


def create_asset_router(platform_url: str, timeout: float, transport):
    router = APIRouter(prefix="/api/v1/scene-editor/assets")
    async def proxy(request: Request, path: str = ""):
        if not request.headers.get("x-aw-user"):
            return JSONResponse(status_code=401, content={"code": 401, "message": "资产接口需要有效的主平台登录身份", "data": None})
        body = await request.body()
        headers = {k: v for k, v in request.headers.items() if k in ("x-aw-user", "authorization", "content-type", "if-match", "x-asset-sha256")}
        try:
            async with httpx.AsyncClient(base_url=platform_url, timeout=timeout, transport=transport(), follow_redirects=False) as client:
                response = await client.request(request.method, "/api/v1/resources/actor-assets" + path,
                                                params=dict(request.query_params), content=body or None, headers=headers)
        except httpx.HTTPError as exc:
            return JSONResponse(status_code=502, content={"code": 502, "message": f"资产服务不可用：{type(exc).__name__}", "data": None})
        content = response.content
        if response.status_code == 200 and response.headers.get("content-type", "").startswith("application/json"):
            try:
                payload = json.loads(content)
                rows = payload.get("data", {}).get("assets", []) if request.method == "GET" and path == "" else []
                if request.method == "GET" and path and isinstance(payload.get("data"), dict): rows = [payload["data"]]
                for row in rows:
                    if isinstance(row, dict):
                        for key in ("previewUrl", "originalUrl"):
                            value = row.get(key)
                            if isinstance(value, str) and value.startswith("/api/v1/resources/actor-assets/"):
                                row[key] = "/api/v1/scene-editor/assets/" + value.rsplit("/api/v1/resources/actor-assets/", 1)[1]
                content = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
            except (ValueError, TypeError):
                pass
        return Response(content=content, status_code=response.status_code,
                        media_type=response.headers.get("content-type", "application/json"),
                        headers={k: v for k, v in response.headers.items() if k.lower() in ("etag", "content-disposition")})
    @router.get("")
    async def assets(request: Request): return await proxy(request)
    @router.post("")
    async def create(request: Request): return await proxy(request)
    @router.post("/files")
    async def upload_unbound(request: Request): return await proxy(request, "/files")
    @router.get("/{asset_id}")
    async def asset(request: Request, asset_id: str): return await proxy(request, "/" + asset_id)
    @router.put("/{asset_id}")
    async def update(request: Request, asset_id: str): return await proxy(request, "/" + asset_id)
    @router.delete("/{asset_id}")
    async def delete(request: Request, asset_id: str): return await proxy(request, "/" + asset_id)
    @router.post("/{asset_id}/files")
    async def upload(request: Request, asset_id: str): return await proxy(request, "/" + asset_id + "/files")
    @router.get("/{asset_id}/files/{digest}")
    async def download(request: Request, asset_id: str, digest: str): return await proxy(request, "/" + asset_id + "/files/" + digest)
    @router.get("/{asset_id}/versions/{version}/files/{digest}")
    async def download_version(request: Request, asset_id: str, version: int, digest: str): return await proxy(request, "/" + asset_id + "/versions/" + str(version) + "/files/" + digest)
    return router
