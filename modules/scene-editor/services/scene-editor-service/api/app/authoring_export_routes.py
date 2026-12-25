"""Bounded read-only authoring package export."""
from __future__ import annotations
import asyncio, hashlib, io, json, logging, math, os, re, tempfile, threading
from pathlib import Path
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from scenariogeneration import xosc
from .asset_routes import USER, unique
from .schemas import SceneDocument
from .documents import canonical_bytes
from .export_readiness import ExportAdmission, ReadinessFailure, MAX_DOCUMENT_BYTES, strict_json
from .authoring_export import compile_document, package, verify_package, validate_xosc_bytes, ExportFailure, CONTRACT
from .roadgen_validate import inspect_xodr
from .esmini_runner import run_esmini, EsminiError

EXPORT_CONTRACT = "aw-hil.authoring-export/1"
MAX_JSON = 1024 * 1024
logger = logging.getLogger(__name__)


async def _run_esmini_cancelable(xosc_bytes: bytes, road: bytes, duration_s: float):
    """Run the blocking engine with an explicit cancellation signal.

    Cancelling an ``asyncio.to_thread`` future alone does not stop the owned
    subprocess.  The event is observed by ``run_esmini`` and the cancelled
    request waits for the worker to reap its process before it exits.
    """
    cancelled = threading.Event()
    worker = asyncio.create_task(asyncio.to_thread(
        run_esmini, xosc_bytes, road, duration_s, cancelled=cancelled))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        cancelled.set()
        while not worker.done():
            try:
                await asyncio.wait((worker,))
            except asyncio.CancelledError:
                # A second ASGI cancellation must not abandon a live process.
                continue
        if not worker.cancelled():
            worker.exception()
        raise

def create_authoring_export_router(platform_url: str, timeout: float, transport):
    if not math.isfinite(timeout) or timeout <= 0: raise ValueError("导出服务超时须为有限正数")
    router = APIRouter(prefix="/api/v1/scene-editor/exports")

    @router.post("/package")
    async def export_package(request: Request):
        try:
            users, auth = request.headers.getlist("x-aw-user"), request.headers.getlist("authorization")
            if (len(users) != 1 or not USER.fullmatch(users[0]) or len(auth) > 1
                    or auth and not re.fullmatch(r"[ -~]+", auth[0])):
                raise ReadinessFailure("identity-required", "导出需要唯一且有效的主平台登录身份", 401)
            if request.query_params or request.headers.getlist("content-type") != ["application/json"] or 'content-encoding' in request.headers:
                raise ReadinessFailure("invalid-export-request", "导出只接受未压缩的 document JSON，不接受路径或命令", 400)
            async with asyncio.timeout(timeout):
                raw = bytearray()
                async for part in request.stream():
                    if len(raw) + len(part) > MAX_DOCUMENT_BYTES: raise ReadinessFailure("request-size-limit", "制作文档超过4 MiB", 413)
                    raw.extend(part)
                body = strict_json(raw)
                if set(body) != {"document"}: raise ReadinessFailure("invalid-export-request", "只接受完整 document", 400)
                document = SceneDocument.model_validate(body["document"])
                if len(canonical_bytes(document)) > MAX_DOCUMENT_BYTES: raise ReadinessFailure("request-size-limit", "标准化文档超过4 MiB", 413)
                headers = {"X-AW-User": users[0], "Accept-Encoding": "identity"}
                if auth: headers["Authorization"] = auth[0]
                if request.headers.get('x-aw-service-client'): headers['X-AW-Service-Client'] = request.headers['x-aw-service-client']
                async with httpx.AsyncClient(base_url=platform_url, timeout=timeout, headers=headers, transport=transport(), follow_redirects=False) as client:
                    admission = ExportAdmission(client)
                    if document.road.source != 'opendrive': raise ReadinessFailure('builtin-road-original-missing','内置地图无可复核XODR原件',422)
                    road = await admission.get(f"/api/v1/scenarios/source-files/{document.road.sourceFileId}/original", limit=2*1024*1024, mime="application/octet-stream")
                    if hashlib.sha256(road).hexdigest()!=document.road.fileSha256: raise ReadinessFailure('road-original-hash-mismatch','道路原件摘要不符',409)
                    inspect_xodr(road, document.road)
                    assets, dynamics, asset_bytes = {}, {}, {}
                    for actor in document.actors:
                        if actor.kind == "vehicle" and actor.dynamicsProfile is None:
                            raise ReadinessFailure(
                                "missing-dynamics-binding",
                                "车辆没有版本化动力学档案，禁止绕过导出准入直接生成场景包",
                                422,
                            )
                        key = f"{actor.assetId}@{actor.assetVersion}"
                        if key in assets:
                            prior = assets[key]
                            if (prior.get("kind") != actor.kind
                                    or prior.get("blueprintId") != actor.blueprintId
                                    or prior.get("dynamicsProfile") != (
                                        actor.dynamicsProfile.model_dump(mode="json")
                                        if actor.dynamicsProfile else None)):
                                raise ReadinessFailure("asset-reference-mismatch", "同一精确资产版本的实例引用不一致", 409)
                            continue
                        row = await admission.asset(actor)
                        assets[key] = row.model_dump(mode='json',exclude_none=True)
                        digest = row.source.sha256
                        asset_bytes[key] = admission.asset_originals[(actor.assetId,actor.assetVersion)]
                        if hashlib.sha256(asset_bytes[key]).hexdigest()!=digest: raise ReadinessFailure('asset-original-hash-mismatch','模型原件摘要不符',409)
                        if actor.dynamicsProfile:
                            dkey = f"{actor.dynamicsProfile.resourceId}@{actor.dynamicsProfile.resourceVersion}"
                            if dkey not in dynamics: dynamics[dkey] = await admission.dynamics(actor.dynamicsProfile,actor.blueprintId)
                    xosc_bytes = compile_document(document, assets, road)
                    validate_xosc_bytes(xosc_bytes)
                    try:
                        validation = await _run_esmini_cancelable(
                            xosc_bytes, road, document.durationS)
                    except EsminiError as exc:
                        raise ExportFailure('esmini-validation-unavailable',str(exc),'tools.esmini') from exc
                    if validation.get('passed') is not True:
                        raise ExportFailure('esmini-validation-failed',validation.get('detail')or'esmini未确认完整场景校验','tools.esmini')
                    blob, manifest = package(document, xosc_bytes, road, asset_bytes, dynamics,asset_metadata=assets,validation=validation)
                    verify_package(blob)
            digest = hashlib.sha256(blob).hexdigest()
            return Response(blob, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="authoring-export.zip"',
                "X-Authoring-Contract": EXPORT_CONTRACT, "X-Authoring-Sha256": digest,
                "X-Engine-Verified": "false", "X-Production-Accepted": "false"})
        except ValidationError:
            return JSONResponse(status_code=422, content={"code":422,"message":"制作文档未通过严格契约校验","data":None,"outcomeUnknown":False})
        except (ReadinessFailure, ExportFailure) as exc:
            return JSONResponse(status_code=getattr(exc, "status", 422), content={"code":getattr(exc,"status",422),"message":str(exc),"data":None,"outcomeUnknown":False})
        except (httpx.HTTPError, TimeoutError):
            return JSONResponse(status_code=502, content={"code":502,"message":"主平台原件读取或导出超时，未生成导出包","data":None,"outcomeUnknown":False})
        except Exception:
            logger.exception("标准导出编译或独立复读失败，未生成可交付包")
            return JSONResponse(status_code=422, content={"code":422,"message":"导出编译或独立复读失败，未生成可交付包","data":None,"outcomeUnknown":False})
    return router
