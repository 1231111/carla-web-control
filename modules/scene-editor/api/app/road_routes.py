"""Stateless OpenDRIVE authoring. Only the platform owns persisted source files."""
from __future__ import annotations

import asyncio
from hashlib import sha256
import logging
import math
import re
from typing import Callable

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field, ValidationError

from .document_routes import Failure, SCENARIOS, _body, _strict_json, validation_issues
from .roadgen_engine import RoadgenBusy, RoadgenUnavailable, generate
from .roadgen_validate import inspect_xodr
from .schemas import ContractModel, Friction, FrictionSegment, RoadParameters, RoadReference, Sha256

CONTRACT = "aw-hil.road-authoring/1"
SOURCE_FILES = SCENARIOS + "/source-files"
MAX_XODR_BYTES = 2 * 1024 * 1024  # S1 admission limit, smaller than the general source archive.
MAX_RECEIPT_BYTES = 8192
logger = logging.getLogger(__name__)


class WriteRejected(Failure):
    """Only a definitive upstream refusal rules out a committed source file."""


class Surface(ContractModel):
    roadMu: Friction
    segments: list[FrictionSegment] = Field(default_factory=list, max_length=4096)


class GenerateRoad(Surface):
    parameters: RoadParameters


class ImportRoad(Surface):
    xodr: str = Field(min_length=1)
    sha256: Sha256 | None = None


class CheckedRoad(ContractModel):
    xodr: str = Field(min_length=1)
    road: RoadReference


def _templates():
    designs = (
        ("straight", "直路", {"lengthM": 120}),
        ("curve", "弯路", {"lengthM": 90, "radiusM": 60}),
        ("cross", "十字路口", {"approachLengthM": 80}),
        ("t-junction", "丁字路口", {"approachLengthM": 80}),
        ("roundabout", "环岛", {"radiusM": 60, "approachLengthM": 80}),
        ("merge", "匝道并入", {"lengthM": 160}),
    )
    for key, name, dimensions in designs:
        params = RoadParameters(template=key, lanesPerDirection=1, laneWidthM=3.5,
                                marking="solid", **dimensions)
        default = GenerateRoad(parameters=params, roadMu=0.8)
        yield {"id": key, "name": name, "defaults": default.model_dump(exclude_none=True)}


def _success(data: dict):
    return {"code": 0, "message": "成功", "data": {
        **data, "contract": CONTRACT, "engineVerified": False}}


def _original(xml: str, expected: str | None):
    raw = xml.encode("utf-8")
    if len(raw) > MAX_XODR_BYTES:
        raise Failure(413, "道路原件超过仿真服务的 2 MiB 上限")
    digest = sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise Failure(409, "道路原件与声明的 SHA-256 不一致")
    return raw, digest


def _prepare(action: str, body: dict):
    if action == "generate":
        request = GenerateRoad.model_validate(body)
        result = generate(request.parameters, request.roadMu, request.segments)
        road = RoadReference.model_validate(result["road"])
        raw, digest = _original(result["xodr"], result["xodrSha256"])
        if (not raw or road.fileSha256 != digest or road.parameters != request.parameters
                or road.roadMu != request.roadMu or road.segments != request.segments
                or not result["sourceTool"] or not result["sourceToolVersion"]
                or not result["sourceXodr"]
                or sha256(result["sourceXodr"].encode("utf-8")).hexdigest() != result["sourceXodrSha256"]
                or result["validation"]["passed"] is not True or not result["preview"]["roads"]):
            raise RuntimeError("生成器原件、参数、校验或预览不一致")
        return _success({**result, "storageVerified": False})

    if action == "import":
        request = ImportRoad.model_validate(body)
        raw, digest = _original(request.xodr, request.sha256)
        road = RoadReference(source="opendrive", sourceFileId=digest, fileSha256=digest,
                             roadMu=request.roadMu, segments=request.segments)
    else:
        request = CheckedRoad.model_validate(body)
        road = request.road
        if road.source != "opendrive":
            raise Failure(422, "只接受绑定 OpenDRIVE 原件的道路引用")
        raw, digest = _original(request.xodr, road.fileSha256)
    validation, preview = inspect_xodr(raw, road)
    if validation["passed"] is not True or not preview["roads"]:
        raise Failure(422, "道路未通过离线校验或无法生成预览")
    if action == "import":
        return _success({"road": road.model_dump(exclude_none=True), "sha256": digest,
                         "xodr": request.xodr, "validation": validation, "preview": preview,
                         "storageVerified": False})
    if action == "export":
        return Response(content=raw, media_type="application/xml", headers={
            "Content-Disposition": f'attachment; filename="road-{digest}.xodr"',
            "X-Road-Sha256": digest, "X-Road-Contract": CONTRACT,
            "X-Content-Type-Options": "nosniff"})
    return raw, road


def _identity(request: Request):
    users = request.headers.getlist("x-aw-user")
    auth = request.headers.getlist("authorization")
    if (len(users) != 1 or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}", users[0])
            or len(auth) > 1 or auth and not re.fullmatch(r"[ -~]+", auth[0])):
        raise Failure(401, "保存道路需要唯一且有效的主平台用户身份")
    return {"X-AW-User": users[0], **({"Authorization": auth[0]} if auth else {}),
            "Accept-Encoding": "identity"}


async def _bounded(response: httpx.Response, limit: int):
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise Failure(502, "主平台响应不是约定的原始字节流")
    data = bytearray()
    async for chunk in response.aiter_bytes():
        if len(data) + len(chunk) > limit:
            raise Failure(502, "主平台返回内容超出约定长度")
        data.extend(chunk)
    return data


async def _store(client: httpx.AsyncClient, raw: bytes, road: RoadReference):
    digest = road.fileSha256
    try:
        async with client.stream("POST", SOURCE_FILES, params={"name": f"road-{digest}.xodr"},
                                 headers={"Content-Type": "application/xml"}, content=raw) as response:
            status = response.status_code
            if 400 <= status < 500 and status not in (408, 499):
                raise WriteRejected(status, f"主平台拒绝保存道路原件（{status}）")
            if status != 200:
                raise Failure(502, f"主平台保存回执异常（{status}）")
            receipt = _strict_json(await _bounded(response, MAX_RECEIPT_BYTES))
            summary = receipt.get("data") if isinstance(receipt, dict) else None
            if (not isinstance(summary, dict) or type(receipt.get("code")) is not int or receipt["code"] != 0
                    or summary.get("id") != digest or summary.get("format") != "OpenDRIVE"
                    or summary.get("revision") != "1.6" or type(summary.get("bytes")) is not int
                    or summary["bytes"] != len(raw)):
                raise Failure(502, "主平台回执与道路原件不一致")
        async with client.stream("GET", f"{SOURCE_FILES}/{digest}/original") as response:
            if response.status_code != 200:
                raise Failure(502, "无法从主平台读回道路原件")
            stored = await _bounded(response, len(raw))
        if sha256(stored).hexdigest() != digest or stored != raw:
            raise Failure(502, "主平台读回的道路原件与写入目标不一致")
    except (httpx.HTTPError, TimeoutError) as exc:
        raise Failure(502, "主平台写入或读回超时、断连") from exc
    return _success({"road": road.model_dump(exclude_none=True), "sha256": digest,
                     "storageVerified": True})


def create_road_router(platform_url: str, timeout: float,
                       transport: Callable[[], httpx.AsyncBaseTransport | None]) -> APIRouter:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("道路接口超时必须是有限正数")
    router = APIRouter(prefix="/api/v1/scene-editor/roads")

    async def execute(request, action):
        writing = False
        try:
            headers = _identity(request) if action == "store" else None
            async with asyncio.timeout(timeout):
                body = await _body(request)
                result = await asyncio.to_thread(_prepare, action, body)
            if action != "store":
                return result
            raw, road = result
            async with httpx.AsyncClient(base_url=platform_url, headers=headers, timeout=timeout,
                                         transport=transport(), follow_redirects=False) as client:
                async with asyncio.timeout(timeout):
                    writing = True
                    return await _store(client, raw, road)
        except ValidationError as exc:
            failure = Failure(422, "请修正道路参数或引用", issues=validation_issues(exc))
        except Failure as exc:
            failure = exc
        except RoadgenUnavailable as exc:
            failure = Failure(501, str(exc))
        except RoadgenBusy as exc:
            failure = Failure(503, str(exc))
        except TimeoutError:
            failure = Failure(504, "道路处理或主平台调用超时")
        except ValueError as exc:
            failure = Failure(422, str(exc))
        except (RuntimeError, KeyError, TypeError, httpx.HTTPError):
            logger.exception("road authoring action failed: %s", action)
            failure = Failure(500, "道路制作服务处理异常")
        unknown = writing and not isinstance(failure, WriteRejected)
        status = 502 if unknown else failure.status
        message = f"保存结果未知，请先核对主平台原件，禁止自动重发。{failure}" if unknown else str(failure)
        return JSONResponse(status_code=status, content={
            "code": status, "message": message, "issues": failure.issues, "outcomeUnknown": unknown})

    @router.get("/templates")
    async def templates():
        return _success({"templates": list(_templates()), "maxXodrBytes": MAX_XODR_BYTES})

    @router.post("/generate")
    async def generate_road(request: Request):
        return await execute(request, "generate")

    @router.post("/import")
    async def import_road(request: Request):
        return await execute(request, "import")

    @router.post("/store")
    async def store_road(request: Request):
        return await execute(request, "store")

    @router.post("/export")
    async def export_road(request: Request):
        return await execute(request, "export")

    return router
