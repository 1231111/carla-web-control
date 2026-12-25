"""Resolve an immutable platform version and its exact export closure.

No persistent cache, no second scene store, no client supplied document/catalog.
Identity forwarding here is the existing functional gateway contract. Trusted
deployment is a separate gate; a caller header is not proof of authentication.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from hashlib import sha256
import math
import re
from urllib.parse import quote

import httpx
from fastapi import Request

from .asset_frames import validate_frame
from .bounded_http import read_json_limited
from .documents import read_document
from .export_contract import ExportError, canonical_bytes, digest_bytes, MAX_ROAD_BYTES
from .schemas import ActorAsset
from .roadgen_validate import RoadgenUnavailable
from .vehicle_dynamics_routes import VehicleDynamicsLibrary, DynamicsFailure

REFERENCE_ID = re.compile(r"^[\w-](?:[\w.-]{0,126}[\w-])?$")
USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:@-]{0,127}$")
MAX_JSON = 12 * 1024 * 1024
MAX_ASSET = 128 * 1024 * 1024
MAX_BUNDLE = 256 * 1024 * 1024


def version_generated_at(value):
    """A real immutable-version timestamp, never browser/environment/clock time."""
    try:
        if (type(value) is not str or len(value) > 64 or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", value)):
            raise ValueError("missing or ambiguous timezone timestamp")
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("timezone missing")
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as exc:
        raise ExportError("invalid_version_created_at", "权威不可变版本缺少有效且带时区的创建时间，不能固定导出身份",
                          "version.createdAt", status=409) from exc


def export_reference(payload):
    if (type(payload) is not dict or set(payload) - {"scenarioId", "scenarioVersionId", "options"}
            or not {"scenarioId", "scenarioVersionId"} <= payload.keys()):
        raise ExportError("authority_reference_required", "导出只接受主平台场景编号和不可变版本编号，禁止自报场景正文或资产目录")
    for key in ("scenarioId", "scenarioVersionId"):
        if type(payload[key]) is not str or not REFERENCE_ID.fullmatch(payload[key]):
            raise ExportError("invalid_identity", "场景或不可变版本编号无效", key)
    options = payload.get("options", {})
    if type(options) is not dict or options:
        raise ExportError("unsupported_export_option", "当前导出选项须为空；标准校验不可关闭", "options")
    return payload["scenarioId"], payload["scenarioVersionId"]


def identity_headers(request: Request):
    users, auth = request.headers.getlist("x-aw-user"), request.headers.getlist("authorization")
    if len(users) != 1 or not USER.fullmatch(users[0]) or len(auth) > 1:
        raise ExportError("identity_required", "导出需要唯一有效的主平台登录身份", status=401)
    headers = {"X-AW-User": users[0], "Accept-Encoding": "identity"}
    if auth:
        headers["Authorization"] = auth[0]
    if request.headers.get('x-aw-service-client'):
        headers['X-AW-Service-Client'] = request.headers['x-aw-service-client']
    return headers


def strict_json(raw):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate key")
            value[key] = item
        return value
    import json
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
        canonical_bytes(value)
        return value
    except (ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise ExportError("upstream_json_invalid", "主平台返回无效、重复字段或非有限JSON", status=502) from exc


class ExportLibrary:
    def __init__(self, client):
        self.client = client

    async def read(self, path, *, limit=MAX_JSON, json=True, expected_sha=None, media=None):
        content, count, digest = bytearray(), 0, sha256()
        async with self.client.stream("GET", path) as response:
            if response.status_code != 200:
                status = response.status_code if response.status_code in (401, 403, 404, 409, 410) else 502
                raise ExportError("upstream_rejected", f"主平台权威资源不可读（{status}）", path, status=status)
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ExportError("upstream_encoding", "主平台返回非约定压缩流", path, status=502)
            mime = response.headers.get("content-type", "").split(";")[0].lower()
            if (json and mime != "application/json") or (media and mime != media):
                raise ExportError("upstream_media", "主平台回执类型不符", path, status=502)
            async for part in response.aiter_bytes():
                count += len(part)
                if count > limit:
                    raise ExportError("upstream_size_limit", "主平台资源超过约定字节上限", path, status=502)
                digest.update(part)
                if json or expected_sha is None or media == "application/octet-stream":
                    content.extend(part)
        if count == 0 or (expected_sha is not None and digest.hexdigest() != expected_sha):
            raise ExportError("resource_hash_mismatch", "主平台原件为空或与冻结摘要不一致", path, status=409)
        if not json:
            return bytes(content)
        body = strict_json(bytes(content))
        if type(body) is not dict or type(body.get("code")) is not int or body["code"] != 0 or type(body.get("data")) is not dict:
            raise ExportError("upstream_envelope", "主平台权威资源回执不完整", path, status=502)
        return body["data"]

    async def resolve(self, sid, vid):
        version = await self.read(f"/api/v1/scenarios/{quote(sid, safe='')}/versions/{quote(vid, safe='')}")
        snapshot = version.get("snapshot")
        if (version.get("id") != vid or version.get("scenarioId") != sid
                or not re.fullmatch(r"v[1-9][0-9]*", str(version.get("version", "")))
                or type(snapshot) is not dict or snapshot.get("sceneId") != sid):
            raise ExportError("version_identity_mismatch", "主平台返回了错误的场景版本", status=409)
        generated_at = version_generated_at(version.get("createdAt"))
        try:
            document = read_document(snapshot)
        except ValueError as exc:
            raise ExportError("authoritative_document_invalid", f"权威制作文档无效：{exc}", "snapshot", status=409) from exc
        doc = document.model_dump(mode="json", exclude_none=True)
        assets, closures, checked, dynamics_checked = {}, {}, {}, {}
        for actor in document.actors:
            key = (actor.assetId, actor.assetVersion)
            if key not in checked:
                path = f"/api/v1/resources/actor-assets/{quote(actor.assetId, safe='')}"
                row = await self.read(path + f"?version={actor.assetVersion}", limit=1024 * 1024)
                try:
                    config = ActorAsset.model_validate({k: v for k, v in row.items() if k in ActorAsset.model_fields}).model_dump(mode="json", exclude_none=True)
                except ValueError as exc:
                    raise ExportError("asset_invalid", "权威资产目录未通过契约校验", f"actors[{actor.id}].asset", status=409) from exc
                if (row.get("assetId") != actor.assetId or type(row.get("version")) is not int
                        or row["version"] != actor.assetVersion or row.get("status") != "active"
                        or row.get("available") is not True or row.get("placementReady") is not True):
                    raise ExportError("asset_not_ready", "资产精确版本不可用或坐标未审核", f"actors[{actor.id}].asset", status=409)
                try:
                    frame = validate_frame(row.get("frameDeclaration"), config["source"]["sha256"])
                except ValueError as exc:
                    raise ExportError("asset_frame_invalid", str(exc), f"actors[{actor.id}].frameDeclaration", status=409) from exc
                digest = config["source"]["sha256"]
                await self.read(path + f"/versions/{actor.assetVersion}/files/{digest}", json=False,
                                expected_sha=digest, media="model/gltf-binary", limit=MAX_ASSET)
                closure = {"assetSha256": digest_bytes(canonical_bytes(config)), "sourceSha256": digest,
                           "frameDeclaration": frame}
                bundle = row.get("productionBundle")
                if bundle is not None:
                    if type(bundle) is not dict or bundle.get("available") is not True or not re.fullmatch("[0-9a-f]{64}", str(bundle.get("sha256", ""))):
                        raise ExportError("asset_bundle_invalid", "完整资产制作包不可用", f"actors[{actor.id}].productionBundle", status=409)
                    await self.read(path + f"/versions/{actor.assetVersion}/bundles/{bundle['sha256']}", json=False,
                                    expected_sha=bundle["sha256"], media="application/zip", limit=MAX_BUNDLE)
                    closure["productionBundle"] = {k: v for k, v in bundle.items() if k not in ("url", "available", "availabilityError")}
                checked[key] = config, closure
            config, closure = checked[key]
            if config["kind"] != actor.kind or config["blueprintId"] != actor.blueprintId:
                raise ExportError("asset_identity_mismatch", "资产种类或蓝图与场景精确引用不符", f"actors[{actor.id}].asset", status=409)
            reference = actor.dynamicsProfile.model_dump(mode="json") if actor.dynamicsProfile else None
            if config.get("dynamicsProfile") != reference:
                raise ExportError("dynamics_reference_mismatch", "场景动力学引用与资产版本不一致", f"actors[{actor.id}].dynamicsProfile", status=409)
            actual_closure = dict(closure)
            if reference:
                dynamics_key = (reference["resourceId"], reference["resourceVersion"])
                if dynamics_key not in dynamics_checked:
                    dynamics_checked[dynamics_key] = await VehicleDynamicsLibrary(self.client).read(*dynamics_key)
                profile = dynamics_checked[dynamics_key]
                if profile["blueprintId"] != actor.blueprintId:
                    raise ExportError("dynamics_blueprint_mismatch", "动力学档案蓝图与资产不符", f"actors[{actor.id}].dynamicsProfile", status=409)
                actual_closure["dynamics"] = {**reference, "configSha256": profile["sha256"]}
            assets[actor.id], closures[actor.id] = config, actual_closure
        road = doc["road"]
        road_bytes = None
        if road["source"] == "carla-map":
            raise ExportError("missing_road_original", "内置地图缺少可权威读回的OpenDRIVE原件，不能导出缺件场景包", "road", status=409)
        if road["source"] == "opendrive":
            digest = road["fileSha256"]
            road_bytes = await self.read(f"/api/v1/scenarios/source-files/{digest}/original", json=False,
                                         expected_sha=digest, media="application/octet-stream", limit=MAX_ROAD_BYTES)
            from .roadgen_validate import inspect_xodr
            await asyncio.to_thread(inspect_xodr, road_bytes, document.road)
        return {"scenarioId": sid, "scenarioVersionId": vid, "document": doc,
                "documentSha256": digest_bytes(canonical_bytes(doc)), "assets": assets,
                "road": {**road, "path": "road.xodr"},
                **({"roadBytes": road_bytes.hex()} if road_bytes is not None else {}),
                "sourceSnapshotSha256": digest_bytes(canonical_bytes(snapshot)),
                "authoritative": True, "assetClosures": closures, "generatedAt": generated_at}


async def resolve_authoritative_export(request, payload, platform_url, timeout, transport):
    sid, vid = export_reference(payload)
    headers = identity_headers(request)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("导出上游时限必须是有限正数")
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(base_url=platform_url, timeout=timeout, headers=headers,
                                         transport=transport(), follow_redirects=False) as client:
                return await ExportLibrary(client).resolve(sid, vid)
    except DynamicsFailure as exc:
        raise ExportError("dynamics_unavailable", str(exc), status=exc.status) from exc
    except RoadgenUnavailable as exc:
        raise ExportError("road_validation_unavailable", str(exc), "road", status=501) from exc
    except (httpx.HTTPError, TimeoutError) as exc:
        raise ExportError("upstream_unavailable", "主平台权威版本读取超时或断连", status=502) from exc
    except ValueError as exc:
        if isinstance(exc, ExportError):
            raise
        raise ExportError("authority_validation_failed", str(exc), status=409) from exc


async def resolve_export_request(request, platform_url, timeout, transport):
    """Reception and all authority reads share the original total deadline."""
    started = asyncio.get_running_loop().time()
    payload = await read_json_limited(request, 4 * 1024 * 1024, timeout)
    remaining = timeout - (asyncio.get_running_loop().time() - started)
    if remaining <= 0:
        raise ExportError("request_timeout", "导出请求超过总时限", status=408)
    return await resolve_authoritative_export(request, payload, platform_url, remaining, transport)
