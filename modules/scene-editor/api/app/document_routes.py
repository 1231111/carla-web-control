"""Authoring API. Writes are never retried and require a fresh platform readback."""
from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import math
import re
from typing import Callable
from xml.parsers import expat

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .documents import MAX_DOCUMENT_BYTES, canonical_bytes, make_envelope, migrate_snapshot, scenario_fields, validate_script_lane_refs
from .schemas import ActorAsset, ContractModel, RoadReference, SceneDocument, Sha256

MAX_XML_BYTES = 16 * 1024 * 1024
SCENARIOS = "/api/v1/scenarios"


class CreateDocument(ContractModel):
    document: SceneDocument


class PublishDocument(ContractModel):
    baseSha256: Sha256


class UpdateDocument(CreateDocument, PublishDocument):
    pass


class Failure(Exception):
    def __init__(self, status: int, message: str, *, issues=None):
        super().__init__(message)
        self.status = status
        self.issues = issues or []


def validation_issues(error: ValidationError) -> list[dict]:
    messages = {
        "missing": "缺少必填字段", "extra_forbidden": "不支持此字段",
        "literal_error": "不支持的值或版本", "finite_number": "必须是有限数值",
        "string_pattern_mismatch": "格式无效或内容为空", "int_type": "须提供整数",
        "float_type": "须提供数值", "list_type": "须提供列表", "string_type": "须提供文字",
        "greater_than": "须大于 {gt}", "less_than": "须小于 {lt}",
        "greater_than_equal": "不能小于 {ge}", "less_than_equal": "不能大于 {le}",
        "too_short": "列表元素太少", "too_long": "列表元素太多",
        "string_too_short": "内容过短", "string_too_long": "内容过长",
    }
    issues = []
    for item in error.errors(include_input=False, include_url=False)[:50]:
        ctx = item.get("ctx", {})
        text = messages.get(item["type"], "字段类型或内容无效").format(**ctx)
        if item["type"] == "value_error" and "error" in ctx:
            text = str(ctx["error"])
        path = ".".join(map(str, item["loc"])) or "document"
        issues.append({"field": path[:256], "message": text})
    return issues


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("同一对象中存在重复字段")
        result[key] = value
    return result


def _strict_json(raw):
    try:
        value = json.loads(raw, object_pairs_hook=_unique)
        canonical_bytes(value)  # Reject non-finite numbers and invalid Unicode, even in legacy data.
        return value
    except (ValueError, RecursionError, OverflowError) as exc:
        raise Failure(400, "须提供有效的 JSON，禁止重复字段、非法字符或非有限数值") from exc


async def _body(request):
    buffer = bytearray()
    async for part in request.stream():
        if len(buffer) + len(part) > MAX_DOCUMENT_BYTES:
            raise Failure(413, "制作文档超过 4 MiB，原始资产请单独登记")
        buffer.extend(part)
    return _strict_json(buffer)


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[\w-](?:[\w.-]{0,126}[\w-])?", value):
        raise Failure(400, "场景或版本编号无效")
    return value


def _source_lengths(raw: bytes) -> dict:
    """Check bound references without expanding XML entities or loading external resources."""
    parser = expat.ParserCreate()
    lengths = {}
    depth = 0

    def forbid(*_):
        raise ValueError("道路源文件禁止外部实体或文档类型声明")

    def start(tag, attrs):
        nonlocal depth
        if depth == 0 and tag != "OpenDRIVE":
            raise ValueError("源文件不是 OpenDRIVE")
        if depth == 1 and tag == "road":
            rid = attrs.get("id")
            length = float(attrs.get("length", "nan"))
            if not rid or rid in lengths or not math.isfinite(length) or length <= 0:
                raise ValueError("道路编号或长度无效")
            lengths[rid] = length
        depth += 1

    def end(_):
        nonlocal depth
        depth -= 1

    parser.StartDoctypeDeclHandler = forbid
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.Parse(raw, True)
    if not lengths:
        raise ValueError("源文件不含道路")
    return lengths


class Library:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.written = False

    async def request(self, method, path, data=None, *, headers=None):
        if method != "GET":
            self.written = True
        async with self.client.stream(method, SCENARIOS + path, json=data, headers=headers) as upstream:
            if upstream.headers.get('content-encoding','identity').lower()!='identity':
                raise Failure(502,'主场景库返回非约定压缩流')
            content=bytearray()
            async for part in upstream.aiter_bytes():
                if len(content)+len(part)>MAX_DOCUMENT_BYTES*3: raise Failure(502,'主场景库文档回执超出12MiB上限')
                content.extend(part)
            response=httpx.Response(upstream.status_code,headers=upstream.headers,content=bytes(content))
        if not response.is_success:
            if method != "GET" and 400 <= response.status_code < 500 and response.status_code != 408:
                self.written = False  # explicit rejection, no automatic replay
            status = response.status_code if 400 <= response.status_code < 600 else 502
            if status in (412, 428):
                raise Failure(status, "主平台基线已变化或缺少版本条件，请刷新草稿后重新核对")
            raise Failure(status, f"主场景库拒绝请求或不可用（{status}）")
        envelope = _strict_json(response.content)
        if (not isinstance(envelope, dict) or type(envelope.get("code")) is not int
                or envelope["code"] != 0 or not isinstance(envelope.get("data"), dict)):
            raise Failure(502, "主场景库回执不完整")
        return envelope["data"]

    async def check_road(self, road: RoadReference, document=None):
        if road.source != "opendrive":
            return
        async with self.client.stream("GET", f"{SCENARIOS}/source-files/{road.sourceFileId}/original") as response:
            if response.status_code != 200:
                raise Failure(422 if response.status_code == 404 else 502, "无法读回主平台道路源文件")
            raw = bytearray()
            async for part in response.aiter_bytes():
                if len(raw) + len(part) > MAX_XML_BYTES:
                    raise Failure(413, "道路源文件超过 16 MiB")
                raw.extend(part)
        if sha256(raw).hexdigest() != road.fileSha256:
            raise Failure(409, "道路源文件哈希与制作文档不一致")
        try:
            lengths = _source_lengths(raw)
        except (ValueError, expat.ExpatError, LookupError) as exc:
            raise Failure(422, "道路源文件无法解析或道路编号、长度无效") from exc
        for index, part in enumerate(road.segments):
            if part.roadId not in lengths or part.endM > lengths[part.roadId]:
                raise Failure(422, f"摩擦分段 {index + 1} 引用了不存在的道路或超过道路长度")
        from .roadgen_validate import inspect_xodr
        try:
            def inspect():
                inspect_xodr(bytes(raw), road)
                if document is not None: validate_script_lane_refs(document.model_dump(mode='json', exclude_none=True), bytes(raw))
            await asyncio.to_thread(inspect)
        except ValueError as exc: raise Failure(422,'道路原件与完整引用不一致：'+str(exc)) from exc

    async def check_vehicle_dynamics(self, document: SceneDocument):
        """Read the exact pinned asset when this document declares dynamics.

        The platform's single writer also checks actors with omitted references,
        so an old client cannot bypass a vehicle asset's required default profile.
        """
        checked = {}
        for actor in document.actors:
            if actor.dynamicsProfile is None:
                continue
            key = (actor.assetId, actor.assetVersion)
            if key not in checked:
                async with self.client.stream("GET", f"/api/v1/resources/actor-assets/{actor.assetId}",
                        params={"version": actor.assetVersion}, headers={"Accept-Encoding": "identity"}) as response:
                    if response.status_code != 200:
                        raise Failure(409, "车辆资产的精确版本或动力学档案无法读回核对")
                    if (response.headers.get("content-encoding", "identity").lower() != "identity"
                            or response.headers.get("content-type", "").split(";")[0] != "application/json"):
                        raise Failure(502, "车辆资产回执类型或编码不符")
                    raw = bytearray()
                    async for part in response.aiter_bytes():
                        if len(raw) + len(part) > 1024 * 1024:
                            raise Failure(502, "车辆资产回执超过 1 MiB")
                        raw.extend(part)
                value = _strict_json(raw)
                row = value.get("data") if isinstance(value, dict) and value.get("code") == 0 else None
                if (not isinstance(row, dict) or row.get("assetId") != actor.assetId
                        or row.get("version") != actor.assetVersion or row.get("kind") != "vehicle"
                        or row.get("blueprintId") != actor.blueprintId or row.get("available") is not True):
                    raise Failure(409, "车辆资产、蓝图或动力学绑定未确认")
                checked[key] = row.get("dynamicsProfile")
            if checked[key] != actor.dynamicsProfile.model_dump(mode="json"):
                raise Failure(409, "场景车辆动力学引用与资产精确版本的默认档案不一致")

    async def read(self, sid, vid=None):
        path = "/" + _identifier(sid)
        if vid is not None:
            path += "/versions/" + _identifier(vid)
        row = await self.request("GET", path)
        snapshot = row.get("snapshot")
        if (row.get("id") != (vid or sid) or not isinstance(snapshot, dict)
                or snapshot.get("sceneId") != sid or (vid and row.get("scenarioId") != sid)):
            raise Failure(502, "场景库返回了错误的场景或版本")
        if vid and not re.fullmatch(r"v[1-9][0-9]*", str(row.get("version", ""))):
            raise Failure(502, "场景库返回的历史版本标识不完整")
        try:
            data = migrate_snapshot(snapshot)
        except ValueError as exc:
            raise Failure(502, "主场景库快照无效或与制作文档不一致") from exc
        data.update(scenarioId=sid, versionId=vid, version=row.get("version"), engineVerified=False)
        if "document" in data:
            data["readOnly"] = vid is not None
            await self.check_vehicle_dynamics(SceneDocument.model_validate(data["document"]))
        return data

    async def write(self, payload, sid=None, *, publish=False):
        if sid is not None:
            base = await self.read(sid)
            if base["readOnly"]:
                raise Failure(409, "历史或原生场景只读，请另存为新场景")
            if base["sha256"] != payload.baseSha256:
                raise Failure(409, "主平台草稿已变化，请重新加载后再编辑")
            # The prior read improves feedback only. The authoritative writer checks this atomically.
            headers = {"If-Match": f'"{payload.baseSha256}"'}
        document = SceneDocument.model_validate(base["document"]) if publish else payload.document
        target = make_envelope(document)
        if len(canonical_bytes(target)) > MAX_DOCUMENT_BYTES:
            raise Failure(413, "标准化后的制作文档超过 4 MiB")
        await self.check_road(document.road, document)
        await self.check_vehicle_dynamics(document)
        if publish:
            result = await self.request("POST", f"/{sid}/versions", headers=headers)
            record = result.get("versionRecord")
            if not isinstance(record, dict) or record.get("scenarioId") != sid:
                raise Failure(502, "发布回执缺少版本记录")
            vid = _identifier(record.get("id"))
        elif sid is None:
            result = await self.request("POST", "", scenario_fields(document))
            sid = _identifier(result.get("id"))
            vid = _identifier(result.get("currentVersionId"))
        else:
            result = await self.request("PUT", f"/{sid}", scenario_fields(document, sid), headers=headers)
            if result.get("id") != sid:
                raise Failure(502, "更新回执中的场景编号不符")
            vid = None  # PUT updates the current draft only.
        readback = await self.read(sid, vid)
        if readback.get("sha256") != target["sha256"] or readback.get("document") != target["document"]:
            raise Failure(502, "读回的场景文档与写入目标不一致")
        return {**readback, "storageVerified": True}


def create_document_router(platform_url: str, timeout: float,
                           transport: Callable[[], httpx.AsyncBaseTransport | None]) -> APIRouter:
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("场景库超时必须是有限正数")
    router = APIRouter(prefix="/api/v1/scene-editor/documents")

    async def execute(request, action, sid=None, vid=None):
        library = None
        try:
            if action in {"create", "update", "publish"}:
                identities = request.headers.getlist("x-aw-user")
                if len(identities) != 1 or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}", identities[0]):
                    raise Failure(401, "缺少有效的主平台用户身份，禁止匿名保存")
                if len(request.headers.getlist('authorization'))>1:raise Failure(401,'认证头不能重复')
            async with asyncio.timeout(timeout):
                raw = await _body(request) if request.method != "GET" else None
            if action == "validate":
                value = make_envelope(SceneDocument.model_validate(raw))
                if len(canonical_bytes(value)) > MAX_DOCUMENT_BYTES:
                    raise Failure(413, "标准化后的制作文档超过 4 MiB")
            elif action in ("asset", "road"):
                model = ActorAsset if action == "asset" else RoadReference
                value = model.model_validate(raw).model_dump(exclude_none=True)
            elif action == "migrate":
                value = migrate_snapshot(raw)
            else:
                headers = {k: v for k, v in request.headers.items() if k in ("x-aw-user", "authorization", "x-aw-service-client")}
                headers['Accept-Encoding']='identity'
                async with httpx.AsyncClient(base_url=platform_url, headers=headers, timeout=timeout,
                                             transport=transport(), follow_redirects=False) as client:
                    library = Library(client)
                    async with asyncio.timeout(timeout):
                        if action == "read":
                            value = await library.read(sid, vid)
                        else:
                            model = {"create": CreateDocument, "update": UpdateDocument,
                                     "publish": PublishDocument}[action]
                            value = await library.write(model.model_validate(raw), sid,
                                                        publish=action == "publish")
            return {"code": 0, "message": "成功", "data": value}
        except ValidationError as exc:
            failure = Failure(422, "请修正场景契约中的字段", issues=validation_issues(exc))
        except Failure as exc:
            failure = exc
        except (httpx.HTTPError, TimeoutError):
            failure = Failure(502, "主场景库不可达或请求超时")
        except ValueError as exc:
            failure = Failure(422, str(exc))
        except RuntimeError as exc:
            from .roadgen_validate import RoadgenUnavailable
            if isinstance(exc,RoadgenUnavailable): failure=Failure(501,str(exc))
            else: failure=Failure(500,'制作契约处理失败，未确认成功')
        unknown = bool(library and library.written)
        status = 502 if unknown else failure.status
        message = f"写入结果未知，请先核对主场景库，禁止自动重发。{failure}" if unknown else str(failure)
        return JSONResponse(status_code=status, content={
            "code": status, "message": message, "issues": failure.issues, "outcomeUnknown": unknown,
        })

    @router.post("/validate")
    async def validate(request: Request):
        return await execute(request, "validate")

    @router.post("/validate-asset")
    async def validate_asset(request: Request):
        return await execute(request, "asset")

    @router.post("/validate-road")
    async def validate_road(request: Request):
        return await execute(request, "road")

    @router.post("/migrate")
    async def migrate(request: Request):
        return await execute(request, "migrate")

    @router.post("")
    async def create(request: Request):
        return await execute(request, "create")

    @router.get("/{scenario_id}")
    async def read(request: Request, scenario_id: str):
        return await execute(request, "read", scenario_id)

    @router.put("/{scenario_id}")
    async def update(request: Request, scenario_id: str):
        return await execute(request, "update", scenario_id)

    @router.post("/{scenario_id}/versions")
    async def publish(request: Request, scenario_id: str):
        return await execute(request, "publish", scenario_id)

    @router.get("/{scenario_id}/versions/{version_id}")
    async def version(request: Request, scenario_id: str, version_id: str):
        return await execute(request, "read", scenario_id, version_id)

    return router
