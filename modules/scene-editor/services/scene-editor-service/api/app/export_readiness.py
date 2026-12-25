"""Read-only export admission diagnostics; a complete XOSC compiler is pending.

Every asset, road and physics reference is resolved from the sole platform.
This endpoint neither exports a lossy file nor contacts a simulation world.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .asset_routes import USER, unique
from .document_routes import validation_issues
from .documents import canonical_bytes, canonical_sha256
from .roadgen_validate import RoadgenUnavailable, inspect_xodr
from .schemas import ActorAsset, SceneDocument
from .vehicle_dynamics_routes import profile_row, DynamicsFailure

CONTRACT = "aw-hil.authoring-export-readiness/1"
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_JSON_BYTES = 1024 * 1024
MAX_GLB_BYTES = 16 * 1024 * 1024
MAX_ROAD_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 96 * 1024 * 1024
MAX_DIAGNOSTIC_BYTES = 1024 * 1024


async def _run_esmini_cancelable(run_esmini, xosc_bytes: bytes, road: bytes,
                                 duration_s: float):
    """Cancel the owned engine process before abandoning a preflight request."""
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
                continue
        if not worker.cancelled():
            worker.exception()
        raise


class ReadinessFailure(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code, self.status = code, status


def strict_json(raw):
    try:
        value = json.loads(raw, object_pairs_hook=unique,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError("非有限数字")))
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ReadinessFailure("invalid-json", "JSON 无效、重复字段或含非有限数字", 400) from exc


def bounded_diagnostics(value):
    # Match JSONResponse's UTF-8 representation. Never silently truncate issue
    # lists: doing so could hide the reason a large scene cannot be exported.
    size = len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8"))
    if size > MAX_DIAGNOSTIC_BYTES:
        raise ReadinessFailure("export-diagnostics-size-limit", "导出诊断回执超过 1 MiB，请缩小场景后重新检查；未截断或确认检查通过", 413)
    return value


def esmini_status():
    from .esmini_runner import probe, EsminiError
    try:
        identity = probe()
        return {"status": "version-locked", "version": identity["version"],
                "sha256": identity["sha256"],
                "message": "锁定发行版本、可执行文件与运行库摘要已核验；本场景尚未运行"}
    except (EsminiError, OSError, ValueError):
        return {"status": "not-configured", "version": None,
                "message": "esmini未配置或锁定工具探测失败，未运行本场景"}


class ExportAdmission:
    def __init__(self, client):
        self.client, self.slot, self.total = client, asyncio.Semaphore(4), 0
        self.asset_originals = {}

    async def get(self, path, *, limit, mime="application/json", contract=None):
        async with self.slot:
            async with self.client.stream("GET", path) as response:
                if response.status_code != 200:
                    raise ReadinessFailure("platform-read-rejected", f"主平台拒绝精确原件或版本读取（{response.status_code}）",
                                           response.status_code if 400 <= response.status_code < 500 else 502)
                if (response.headers.get("content-encoding", "identity").lower() != "identity"
                        or response.headers.get("content-type", "").split(";")[0] != mime):
                    raise ReadinessFailure("invalid-response-type", "主平台回执媒体类型或编码不符", 502)
                raw = bytearray()
                async for part in response.aiter_bytes():
                    self.total += len(part)
                    if len(raw) + len(part) > limit or self.total > MAX_TOTAL_BYTES:
                        raise ReadinessFailure("response-size-limit", "精确资产或道路原件超过单件或总读取限额", 413)
                    raw.extend(part)
                if mime != "application/json":
                    return bytes(raw)
                payload = strict_json(raw)
                if type(payload.get("code")) is not int or payload["code"] != 0 or not isinstance(payload.get("data"), dict):
                    raise ReadinessFailure("invalid-platform-receipt", "主平台成功回执未确认精确对象", 502)
                if contract is not None and payload.get("contract") != contract:
                    raise ReadinessFailure("invalid-platform-contract", "主平台精确资产回执版本不符", 502)
                return payload["data"]

    async def asset(self, actor):
        path = f"/api/v1/resources/actor-assets/{actor.assetId}"
        row = await self.get(path + f"?version={actor.assetVersion}", limit=MAX_JSON_BYTES,
                             contract="aw-hil.actor-assets/1")
        try:
            value = ActorAsset.model_validate({key: row[key] for key in ActorAsset.model_fields if key in row})
        except (ValidationError, KeyError) as exc:
            raise ReadinessFailure("invalid-asset-contract", "主平台资产字段不符合唯一制作契约") from exc
        if (value.assetId != actor.assetId or value.version != actor.assetVersion or value.kind != actor.kind
                or value.blueprintId != actor.blueprintId or value.dynamicsProfile != actor.dynamicsProfile
                or row.get("status") != "active" or row.get("available") is not True):
            raise ReadinessFailure("asset-reference-mismatch", "资产精确版本、蓝图、类型、动力学或可用状态与文档不符", 409)
        digest = value.source.sha256
        raw = await self.get(path + f"/versions/{actor.assetVersion}/files/{digest}",
                             limit=MAX_GLB_BYTES, mime="model/gltf-binary")
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ReadinessFailure("asset-original-hash-mismatch", "资产 GLB 原件摘要与精确资产版本不一致", 409)
        # The sole asset endpoint already validates GLB structure. This boundary
        # validates the returned actual bytes and reuses the published metadata.
        if (len(raw) < 12 or raw[:4] != b"glTF" or int.from_bytes(raw[4:8], "little") != 2
                or int.from_bytes(raw[8:12], "little") != len(raw)):
            raise ReadinessFailure("invalid-asset-original", "精确资产原件不是完整 GLB", 409)
        self.asset_originals[(actor.assetId, actor.assetVersion)] = raw
        return value

    async def dynamics(self, reference, blueprint):
        resource = await self.get("/api/v1/resources/" + reference.resourceId, limit=MAX_JSON_BYTES)
        if resource.get("id") != reference.resourceId:
            raise ReadinessFailure("dynamics-reference-mismatch", "动力学资源编号读回不符", 409)
        try:
            row = profile_row(resource, reference.resourceVersion)
        except DynamicsFailure as exc:
            raise ReadinessFailure("invalid-dynamics-profile", str(exc), exc.status) from exc
        if row["blueprintId"] != blueprint:
            raise ReadinessFailure("dynamics-blueprint-mismatch", "精确动力学档案与 Actor 蓝图不一致", 409)
        return row


def design_issues(document):
    issues = []
    def add(field, code, message):
        issues.append({"field": field, "code": code, "message": message})
    if document.script is not None:
        add("document.script", "script-semantics-not-mapped", "此版本剧本的事件/停止线/判定尚未映射标准执行器；禁止丢弃后导出")
    for index, actor in enumerate(document.actors):
        field = f"document.actors.{index}"
        if not actor.blueprintId:
            add(field + ".blueprintId", "engine-blueprint-missing", "候选尚未映射引擎蓝图，不能导出可执行标准场景")
        if actor.kind == "vehicle":
            add(field + ".assetId", "missing-design-data",
                "该精确资产版本缺少标准车辆类别及来源；不能把所有车辆固定成 car")
            add(field + ".assetId", "missing-design-data",
                "该精确资产版本缺少标准参考系、原点及模型映射；碰撞中心不能直接冒充标准包围盒中心")
            add(field + ".assetId", "missing-design-data",
                "该精确资产版本缺少有来源的前后轴定义：最大转角、轮径、轮距与局部轴位；不能用轮转小样角或未变换的世界轮心代替")
            add(field + ".assetId", "missing-design-data",
                "该精确资产版本缺少有来源的最大速度、加速度和减速度；不能用初速、参数上界或质量推定")
            if actor.dynamicsProfile is None:
                add(field + ".dynamicsProfile", "missing-dynamics-binding", "车辆没有版本化动力学档案，不能导出为已绑定物理配置")
        elif actor.kind == "road-marking":
            add(field + ".kind", "road-marking-semantics-not-mapped",
                "路面标线尚无保真 XOSC 映射，禁止导出为障碍物或静默丢弃")
        elif actor.kind in ("pedestrian", "cyclist", "obstacle", "traffic-light"):
            add(field + ".assetId", "missing-design-data",
                "XOSC 对象分类、质量、模型框架及引用尚缺有来源的导出元数据，禁止把所有 Actor 转成通用车辆")
        for action_index, behavior in enumerate(actor.behaviors):
            prefix = field + f".behaviors.{action_index}"
            if behavior.trigger.type == "distance":
                add(prefix + ".trigger", "distance-semantics-incomplete",
                    "距离触发尚未定义参考点、空间投影及包围盒间距规则，禁止猜测中心或外壳距离")
            if behavior.action in ("set-speed", "stop") and behavior.targetId is not None:
                add(prefix + ".targetId", "behavior-semantics-incomplete",
                    "变速或停车动作携带另一对象目标，尚无明确执行语义，禁止忽略目标")
            if behavior.action in ("follow", "cut-in", "cross", "wrong-way", "run-red-light"):
                add(prefix + ".action", "behavior-semantics-incomplete",
                    f"{behavior.action} 尚缺可无歧义映射到 XOSC 1.0 的目标距离、轨迹、车道或信号控制参数，禁止静默丢弃或猜测")
    env = document.environment
    if env.standardDefinition is None:
        add('document.environment.standardDefinition','missing-design-data','缺少标准环境日期、太阳、能见距离、降水与来源定义，禁止固定天气')
    if env.weather == "dust" or env.fog is not None:
        add("document.environment.fog", "missing-design-data", "雾/扬尘缺少有来源的可视距离（米）及 XOSC 映射，不能从比例任意换算")
    if env.weather in ("rain", "snow"):
        value = env.rain if env.weather == "rain" else env.snow
        if value is None:
            add("document.environment." + env.weather, "missing-design-data", "降水天气缺少明确强度，不能自动套用固定值")
    if env.timeOfDay is not None or env.lighting is not None or env.weather in ("night", "dawn", "dusk"):
        if env.clockTime is None:
            add("document.environment.clockTime", "missing-design-data", "光照/时段缺少明确时间，不使用固定中午或自造日出时刻")
    return issues


async def assess_export(document, client):
    checks, issues = [], design_issues(document)
    bounded_diagnostics({"code": 0, "message": "导出准入检查完成，阶段 6 尚未通过", "data": {
        "contract": CONTRACT, "ready": False, "checks": [], "issues": issues,
        "engineVerified": False, "productionAccepted": False}})
    admission = ExportAdmission(client)
    asset_rows,dynamics_rows,road_original={},{},None
    def passed(name, detail, **extra):
        checks.append({"name": name, "passed": True, "detail": detail, **extra})
    def failed(field, error):
        issues.append({"field": field, "code": error.code, "message": str(error)})
        checks.append({"name": field, "passed": False, "detail": str(error)})
    passed("document-contract", "完整制作文档已通过现有严格契约校验", sha256=canonical_sha256(document))
    if document.road.source == "opendrive":
        try:
            raw = await admission.get(f"/api/v1/scenarios/source-files/{document.road.sourceFileId}/original",
                                      limit=MAX_ROAD_BYTES, mime="application/octet-stream")
            if hashlib.sha256(raw).hexdigest() != document.road.fileSha256:
                raise ReadinessFailure("road-original-hash-mismatch", "道路原件摘要与文档引用不符", 409)
            validation, _ = await asyncio.to_thread(inspect_xodr, raw, document.road)
            if validation.get("passed") is not True:
                raise ReadinessFailure("road-inspection-failed", "道路离线校验未通过")
            passed("road-original", "已读回道路原件并核对 XSD、几何/拓扑、生成参数及摩擦声明", sha256=document.road.fileSha256)
            road_original=raw
        except RoadgenUnavailable as exc:
            failed("document.road", ReadinessFailure("road-tool-not-configured", str(exc), 501))
        except ValueError as exc:
            failed("document.road", ReadinessFailure("road-inspection-failed", str(exc)))
        except ReadinessFailure as exc:
            failed("document.road", exc)
    else:
        failed("document.road", ReadinessFailure("builtin-road-original-missing",
            "内置 CARLA 地图尚无随制作版本固定的 XODR 原件，不能用地图名伪造可移植道路文件"))
    unique_actors = {}
    for index, actor in enumerate(document.actors):
        key = (actor.assetId, actor.assetVersion)
        prior = unique_actors.get(key)
        if prior is not None and (prior[1].dynamicsProfile != actor.dynamicsProfile
                or prior[1].kind != actor.kind or prior[1].blueprintId != actor.blueprintId):
            failed(f"document.actors.{index}.dynamicsProfile", ReadinessFailure("asset-reference-mismatch",
                   "同一资产精确版本的实例不能使用不同种类、蓝图或动力学引用", 409))
        unique_actors.setdefault((actor.assetId, actor.assetVersion), (index, actor))
    for start in range(0, len(unique_actors), 4):
        batch = list(unique_actors.values())[start:start+4]
        tasks = [asyncio.create_task(admission.asset(actor)) for _, actor in batch]
        try:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            for task in tasks:
                if not task.done(): task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for (index, actor), result in zip(batch, results):
            field = f"document.actors.{index}.assetId"
            if isinstance(result, ReadinessFailure):
                failed(field, result)
            elif isinstance(result, Exception):
                failed(field, ReadinessFailure("asset-read-failed", "精确资产读取失败或超时，未确认原件"))
            else:
                asset_rows[(actor.assetId,actor.assetVersion)]=result
                if actor.kind == "vehicle" and result.standardDefinition is not None:
                    instance_fields = {
                        f"document.actors.{i}.assetId"
                        for i, instance in enumerate(document.actors)
                        if instance.assetId == actor.assetId
                        and instance.assetVersion == actor.assetVersion
                    }
                    issues[:] = [issue for issue in issues if not (
                        issue["field"] in instance_fields
                        and issue["code"] == "missing-design-data")]
                    passed(f"standard-definition:{actor.assetId}@{actor.assetVersion}",
                           "车辆标准类别、参考系、包围盒、前后轴、性能及来源已随精确资产版本读回")
                passed(f"asset:{actor.assetId}@{actor.assetVersion}", "精确资产元数据和实际 GLB 字节摘要已核对", sha256=result.source.sha256)
    profiles = {}
    for index, actor in enumerate(document.actors):
        if actor.dynamicsProfile is not None:
            key = (actor.dynamicsProfile.resourceId, actor.dynamicsProfile.resourceVersion)
            prior = profiles.get(key)
            if prior is not None and prior[1].blueprintId != actor.blueprintId:
                failed(f"document.actors.{index}.dynamicsProfile", ReadinessFailure("dynamics-blueprint-mismatch",
                       "同一动力学精确版本不能绑定不同车辆蓝图", 409))
            profiles.setdefault((actor.dynamicsProfile.resourceId, actor.dynamicsProfile.resourceVersion), (index, actor))
    for index, actor in profiles.values():
        try:
            result = await admission.dynamics(actor.dynamicsProfile, actor.blueprintId)
            dynamics_rows[(actor.dynamicsProfile.resourceId,actor.dynamicsProfile.resourceVersion)]=result
            passed(f"dynamics:{result['resourceId']}@{result['resourceVersion']}", "精确动力学版本、蓝图及主平台配置摘要已核对", sha256=result["sha256"])
        except ReadinessFailure as exc:
            failed(f"document.actors.{index}.dynamicsProfile", exc)
    ready=False
    if not issues:
        from .authoring_export import compile_document,validate_xosc_bytes,ExportFailure,package,verify_package
        from .esmini_runner import run_esmini,EsminiError
        try:
            metadata={f'{key[0]}@{key[1]}':row.model_dump(mode='json',exclude_none=True) for key,row in asset_rows.items()}
            xosc_bytes=compile_document(document,metadata,road_original)
            validate_xosc_bytes(xosc_bytes)
            result=await _run_esmini_cancelable(
                run_esmini, xosc_bytes, road_original, document.durationS)
            checks.append({'name':'esmini',**{key:value for key,value in result.items() if key != 'csvText'}})
            if result.get('passed') is not True: raise ExportFailure('esmini-validation-failed',result.get('detail')or'实际场景校验未通过','tools.esmini')
            originals={f'{key[0]}@{key[1]}':raw for key,raw in admission.asset_originals.items()}
            dyn={f'{key[0]}@{key[1]}':row for key,row in dynamics_rows.items()}
            blob,_=package(document,xosc_bytes,road_original,originals,dyn,asset_metadata=metadata,validation=result)
            verify_package(blob);ready=True
        except ExportFailure as exc:
            issues.append({'field':exc.field or 'export.compiler','code':exc.code,'message':str(exc)})
        except EsminiError as exc:
            issues.append({'field':'tools.esmini','code':'tool-not-configured','message':str(exc)})
    else:
        tool=await asyncio.to_thread(esmini_status)
        checks.append({'name':'esmini','passed':False,**tool})
        issues.append({'field':'tools.esmini','code':'tool-not-configured' if tool['status']=='not-configured' else 'scene-validation-not-run','message':tool['message']})
    return {"contract": CONTRACT, "ready": ready,"readyForExport":ready, "checks": checks, "issues": issues,
            "engineVerified": False, "productionAccepted": False}


def create_export_readiness_router(platform_url: str, timeout: float, transport):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("导出预检超时须为有限正数")
    router = APIRouter(prefix="/api/v1/scene-editor/exports")

    @router.post("/preflight")
    async def preflight(request: Request):
        try:
            users, authorizations = request.headers.getlist("x-aw-user"), request.headers.getlist("authorization")
            if (len(users) != 1 or not USER.fullmatch(users[0]) or len(authorizations) > 1
                    or authorizations and not re.fullmatch(r"[ -~]+", authorizations[0])):
                raise ReadinessFailure("identity-required", "导出预检需要唯一且有效的主平台登录身份", 401)
            if request.query_params:
                raise ReadinessFailure("unsupported-query", "预检不接受本机路径或额外查询参数", 400)
            if (request.headers.getlist("content-type") != ["application/json"]
                    or "content-encoding" in request.headers):
                raise ReadinessFailure("unsupported-content-type", "预检只接受未压缩的 application/json 制作文档", 415)
            async with asyncio.timeout(timeout):
                raw = bytearray()
                async for part in request.stream():
                    if len(raw) + len(part) > MAX_DOCUMENT_BYTES:
                        raise ReadinessFailure("request-size-limit", "制作文档请求超过 4 MiB", 413)
                    raw.extend(part)
                payload = strict_json(raw)
                if set(payload) != {"document"}:
                    raise ReadinessFailure("invalid-request-fields", "预检只接受完整 document，不接受本机路径或执行命令", 400)
                document = SceneDocument.model_validate(payload["document"])
                if len(canonical_bytes(document)) > MAX_DOCUMENT_BYTES:
                    raise ReadinessFailure("request-size-limit", "标准化制作文档超过 4 MiB", 413)
                headers = {"X-AW-User": users[0], "Accept-Encoding": "identity"}
                if authorizations: headers["Authorization"] = authorizations[0]
                if request.headers.get('x-aw-service-client'): headers['X-AW-Service-Client'] = request.headers['x-aw-service-client']
                async with httpx.AsyncClient(base_url=platform_url, timeout=timeout,
                                             headers=headers, transport=transport(), follow_redirects=False) as client:
                    result = await assess_export(document, client)
            return bounded_diagnostics({"code": 0, "message": "导出准入检查完成，阶段 6 尚未通过", "data": result})
        except ValidationError as exc:
            status, issue = 422, {"field": "document", "code": "invalid-document", "message": "制作文档未通过现有契约校验"}
            details = validation_issues(exc)
        except ReadinessFailure as exc:
            status, issue, details = exc.status, {"field": "request", "code": exc.code, "message": str(exc)}, []
        except (httpx.HTTPError, TimeoutError):
            status, issue, details = 502, {"field": "platform", "code": "read-timeout", "message": "主平台精确原件读取不可达或超时，未进行任何写入"}, []
        except Exception:
            status, issue, details = 502, {"field": "platform", "code": "invalid-readback", "message": "主平台原件或契约回执无效，未进行任何写入"}, []
        return JSONResponse(status_code=status, content={"code": status, "message": issue["message"],
            "data": {"contract": CONTRACT, "ready": False, "checks": [], "issues": [issue],
                     "fieldIssues": details, "engineVerified": False, "productionAccepted": False},
            "outcomeUnknown": False})

    return router
