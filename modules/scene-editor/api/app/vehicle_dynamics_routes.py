"""Authenticated, bounded access to the platform's existing vehicle profiles.

This module stores no physics and never contacts CARLA. Parameter validation and
the target-version matrix remain authoritative in the platform resource writer.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import json
import math
import re

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .asset_routes import ID, USER, Failure as BodyFailure, unique, request_bytes, response_bytes

CONTRACT = "aw-hil.vehicle-dynamics/1"
BASE = "/api/v1/resources"
MAX_JSON = 1024 * 1024
BLUEPRINTS = {"tesla-model3": "vehicle.tesla.model3", "nissan-patrol": "vehicle.nissan.patrol"}


class DynamicsFailure(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def strict_json(raw, status=502):
    try:
        return json.loads(raw, object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError("非有限数字")))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise DynamicsFailure(status, "动力学服务 JSON 无效、重复字段或含非有限数字") from exc


def config_digest(config):
    # The exact platform execution_preflight.content_hash encoding.
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=True,
                                    allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def native_config(config, *, creating=False):
    if (type(config) is not dict or set(config) != {"model", "nativePhysics"}
            or type(config.get("model")) is not str or config["model"] not in BLUEPRINTS):
        raise DynamicsFailure(422, "请选择已有原生车型，配置仅含 model 与 nativePhysics")
    settings = config["nativePhysics"]
    if (type(settings) is not dict or settings.get("blueprintId") != BLUEPRINTS[config["model"]]
            or type(settings.get("source")) is not str
            or not re.fullmatch(r"[^\x00-\x1f\x7f]{1,160}", settings["source"])
            or not settings["source"].strip()):
        raise DynamicsFailure(422, "动力学蓝图或参数来源无效")
    schema = settings.get("schemaVersion")
    if schema not in ("aw-hil.native-mass/1", "aw-hil.native-dynamics/2"):
        raise DynamicsFailure(422, "动力学档案版本不受支持")
    field = "params" if schema.endswith("/2") else "massKg"
    allowed = {"schemaVersion", "blueprintId", "source", field}
    if "targetCarlaVersion" in settings:
        allowed.add("targetCarlaVersion")
        if settings["targetCarlaVersion"] not in ("1.0", "0.9.16"):
            raise DynamicsFailure(422, "目标 CARLA 版本须为 1.0 或 0.9.16")
    if set(settings) != allowed:
        raise DynamicsFailure(422, "动力学配置字段不符")
    if creating and (schema != "aw-hil.native-dynamics/2" or "targetCarlaVersion" not in settings):
        raise DynamicsFailure(422, "新建或更新请使用 native-dynamics/2 并声明目标 CARLA 版本")
    if field == "params" and (type(settings[field]) is not dict or not settings[field]):
        raise DynamicsFailure(422, "至少填写一个动力学参数")
    return settings


def profile_row(resource, version=None):
    if (type(resource) is not dict or resource.get("type") != "vehicle"
            or type(resource.get("id")) is not str or not ID.fullmatch(resource["id"])
            or type(resource.get("version")) is not int or resource["version"] < 1
            or resource.get("status") != "active"
            or type(resource.get("name")) is not str or not resource["name"].strip()):
        raise DynamicsFailure(502, "主平台动力学资源身份、类型或状态无效")
    current = resource["version"]
    version = current if version is None else version
    candidates = [resource, *resource.get("history", [])]
    rows = [row for row in candidates if type(row) is dict and type(row.get("version")) is int and row["version"] == version]
    if len(rows) != 1:
        raise DynamicsFailure(409 if len(rows) > 1 else 404, "动力学精确版本缺失或重复，禁止使用当前版替代")
    config = rows[0].get("config")
    try:
        settings = native_config(config)
        digest = config_digest(config)
    except DynamicsFailure as exc:
        raise DynamicsFailure(502, "主平台动力学配置无效：" + str(exc)) from exc
    if version == current:
        declared = ((resource.get("capabilities") or {}).get("nativePhysics") or {}).get("sha256")
        if declared != digest:
            raise DynamicsFailure(409, "动力学资源配置与主平台摘要不一致")
    return {"resourceId": resource["id"], "resourceVersion": version, "resourceType": "vehicle",
            "name": resource["name"], "config": deepcopy(config),
            "blueprintId": settings["blueprintId"], "sha256": digest}


class VehicleDynamicsLibrary:
    def __init__(self, client):
        self.client, self.written = client, False

    async def request(self, method, path, payload=None):
        if method != "GET":
            self.written = True
        async with self.client.stream(method, path, json=payload) as response:
            raw = await response_bytes(response, MAX_JSON)
            status = response.status_code
            if response.headers.get("content-type", "").split(";")[0] != "application/json":
                raise DynamicsFailure(502, "动力学服务回执类型无效")
            body = strict_json(raw)
            if type(body) is not dict or type(body.get("code")) is not int:
                raise DynamicsFailure(502, "动力学服务回执无效")
            if not 200 <= status < 300 or body["code"] != 0:
                # Only an explicit client rejection establishes that no write ran.
                if method != "GET" and 400 <= status < 500 and status != 408:
                    self.written = False
                code = body["code"] if 400 <= body["code"] < 500 else status if 400 <= status < 600 else 502
                message = body.get("message") or body.get("detail") or f"主平台拒绝动力学请求（{code}）"
                raise DynamicsFailure(code, str(message)[:1000])
            if type(body.get("data")) is not dict:
                raise DynamicsFailure(502, "动力学成功回执不完整")
            return body["data"]

    async def read(self, identity, version=None):
        if type(identity) is not str or not ID.fullmatch(identity):
            raise DynamicsFailure(400, "动力学资源编号无效")
        row = await self.request("GET", BASE + "/" + identity)
        if row.get("id") != identity:
            raise DynamicsFailure(502, "动力学资源读回编号不符")
        return profile_row(row, version)

    async def write(self, payload, identity=None):
        if type(payload) is not dict or set(payload) != ({"name", "config", "expectedVersion"} if identity else {"name", "config"}):
            raise DynamicsFailure(422, "动力学写入字段不符")
        name, config = payload["name"], payload["config"]
        if type(name) is not str or not 1 <= len(name.strip()) <= 256:
            raise DynamicsFailure(422, "请填写不超过 256 字的动力学档案名称")
        native_config(config, creating=True)
        name = name.strip()
        if identity:
            expected = payload["expectedVersion"]
            if type(expected) is not int or expected < 1:
                raise DynamicsFailure(422, "更新动力学档案须提供正整数 expectedVersion")
            previous = await self.read(identity)
            if previous["resourceVersion"] != expected:
                raise DynamicsFailure(409, "动力学档案已升版，请重新读取后编辑")
            if previous["blueprintId"] != config["nativePhysics"]["blueprintId"]:
                raise DynamicsFailure(409, "更换车辆蓝图须新建独立动力学档案")
            wanted_version = expected + (config != previous["config"])
            response = await self.request("PUT", BASE + "/" + identity,
                                          {"name": name, "config": config, "expectedVersion": expected})
        else:
            wanted_version = 1
            response = await self.request("POST", BASE, {"type": "vehicle", "name": name, "config": config})
        written = profile_row(response)
        identity = identity or written["resourceId"]
        if (written["resourceId"] != identity or written["resourceVersion"] != wanted_version
                or written["config"] != config or written["name"] != name):
            raise DynamicsFailure(502, "动力学写入回执与提交目标不一致")
        back = await self.read(identity, wanted_version)
        if back != written:
            raise DynamicsFailure(502, "动力学档案独立读回与写入回执不一致")
        return {**back, "storageVerified": True}


def create_vehicle_dynamics_router(platform_url: str, timeout: float, transport):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("动力学服务超时须为有限正数")
    router = APIRouter(prefix="/api/v1/scene-editor/vehicle-dynamics")

    async def execute(request, action, identity=None, version=None):
        library = None
        try:
            users, authorizations = request.headers.getlist("x-aw-user"), request.headers.getlist("authorization")
            if (len(users) != 1 or not USER.fullmatch(users[0]) or len(authorizations) > 1
                    or authorizations and not re.fullmatch(r"[ -~]+", authorizations[0])):
                raise DynamicsFailure(401, "车辆动力学接口需要唯一且有效的主平台登录身份")
            if request.query_params:
                raise DynamicsFailure(400, "动力学接口不接受额外查询参数")
            if identity is not None and not ID.fullmatch(identity):
                raise DynamicsFailure(400, "动力学资源编号无效")
            if version is not None and (not re.fullmatch(r"[1-9][0-9]{0,9}", version) or int(version) > 2**31 - 1):
                raise DynamicsFailure(400, "动力学版本须为正整数")
            headers = {"X-AW-User": users[0], "Accept-Encoding": "identity"}
            if authorizations:
                headers["Authorization"] = authorizations[0]
            if request.headers.get('x-aw-service-client'):
                headers['X-AW-Service-Client'] = request.headers['x-aw-service-client']
            payload = None
            if action in ("create", "update"):
                try:
                    async with asyncio.timeout(timeout):
                        payload = strict_json(await request_bytes(request, MAX_JSON), 400)
                except TimeoutError as exc:
                    raise DynamicsFailure(408, "动力学请求体接收超时，未转发写入") from exc
            async with httpx.AsyncClient(base_url=platform_url, timeout=timeout, headers=headers,
                                         transport=transport(), follow_redirects=False) as client:
                library = VehicleDynamicsLibrary(client)
                async with asyncio.timeout(timeout):
                    if action == "capabilities":
                        data = await library.request("GET", "/api/v1/dynamics/capability-matrix")
                        if (data.get("schemaVersion") != "aw-hil.dynamics-capability-matrix/1"
                                or type(data.get("parameters")) is not list or not data["parameters"]
                                or data.get("productionAccepted") is not False):
                            raise DynamicsFailure(502, "主平台动力学能力矩阵回执不完整")
                    elif action == "list":
                        result = await library.request("GET", BASE + "?type=vehicle")
                        rows = result.get("resources")
                        if type(rows) is not list:
                            raise DynamicsFailure(502, "主平台车辆资源目录无效")
                        profiles = [profile_row(row) for row in rows if type(row) is dict and "nativePhysics" in (row.get("config") or {})]
                        if len({row["resourceId"] for row in profiles}) != len(profiles):
                            raise DynamicsFailure(502, "主平台动力学目录资源编号重复")
                        data = {"profiles": profiles, "total": len(profiles)}
                    elif action == "read":
                        data = await library.read(identity, int(version) if version else None)
                    else:
                        data = await library.write(payload, identity)
            return {"code": 0, "message": "成功", "contract": CONTRACT, "data": data}
        except DynamicsFailure as exc:
            status, message = exc.status, str(exc)
        except BodyFailure as exc:
            status, message = exc.status, str(exc)
        except (httpx.HTTPError, TimeoutError):
            status, message = 502, "动力学主平台不可达或请求超时"
        except Exception:
            status, message = 502, "动力学服务回执或数据不完整"
        unknown = bool(library and library.written)
        if unknown:
            status, message = 502, "写入结果未知，请核对主平台，禁止自动重发。" + message
        return JSONResponse(status_code=status, content={"code": status, "message": message,
                            "contract": CONTRACT, "data": None, "outcomeUnknown": unknown})

    @router.get("/capabilities")
    async def capabilities(request: Request):
        return await execute(request, "capabilities")

    @router.get("")
    async def listing(request: Request):
        return await execute(request, "list")

    @router.post("")
    async def create(request: Request):
        return await execute(request, "create")

    @router.put("/{identity}")
    async def update(request: Request, identity: str):
        return await execute(request, "update", identity)

    @router.get("/{identity}/versions/{version}")
    async def read_version(request: Request, identity: str, version: str):
        return await execute(request, "read", identity, version)

    return router
