"""Scene-editor SSO boundary backed by the platform's Redis sessions.

The browser receives an opaque, editor-scoped bearer token after login or SSO
and sends it in Authorization on each protected API request. No cookie or
process-local account/session table is used. Platform Redis remains authority.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import re
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

CONTRACT = "aw-hil.scene-editor-session/1"
BASE = "/api/v1/scene-editor/session"
SSO = BASE + "/sso"
CLIENT = "scene-editor"
TTL = 1_296_000
USER = re.compile(r"[A-Za-z0-9_.@-]{1,128}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43,128}")
CREDENTIAL = re.compile(r"[A-Za-z0-9_-]{1,128}")


class SessionFailure(Exception):
    def __init__(self, status, reason, message):
        self.status, self.reason, self.message = status, reason, message


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate JSON field")
    return data


@dataclass(frozen=True)
class Session:
    """Per-request verified identity; never retained beyond the request."""

    user: str
    token: str = field(repr=False)
    name: str = ""
    role: str = "viewer"
    expires_in: int = 0
    client: str = CLIENT


def response(status, *, data=None, reason=None, message=None):
    return JSONResponse({"code": 0 if status == 200 else status, "contract": CONTRACT,
                         "data": data, "reason": reason, "message": message,
                         "outcomeUnknown": False}, status_code=status,
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


def _origin(value, *, secure=True):
    parsed = urlsplit(value)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
            or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("invalid editor origin")
    if secure and parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("editor SSO requires HTTPS or loopback HTTP")
    return parsed.scheme + "://" + parsed.netloc.lower()


class EditorSessions:
    def __init__(self, platform_url, timeout, transport, *, public_origin=""):
        _origin(platform_url, secure=False)
        self.platform_url, self.timeout, self.transport = platform_url, min(timeout, 5), transport
        self.public_origin = _origin(public_origin) if public_origin else ""

    def source(self, connection, *, write=False):
        headers = connection.headers
        if len(headers.getlist("host")) != 1 or len(headers.getlist("origin")) > 1:
            raise SessionFailure(403, "source-invalid", "场景登录请求来源无效")
        try:
            expected = self.public_origin or _origin(f"{connection.url.scheme}://{headers['host']}")
        except ValueError:
            raise SessionFailure(403, "https-required", "请使用 HTTPS 或本机回环地址登录") from None
        origin = headers.get("origin")
        if ((origin is not None and origin != expected) or (write and origin is None)
                or headers.get("sec-fetch-site") not in (None, "same-origin", "none")):
            raise SessionFailure(403, "source-invalid", "登录请求仅允许来自当前场景编辑器页面")
        return expected

    def token(self, connection, *, required=True):
        values = connection.headers.getlist("authorization")
        if len(values) > 1:
            raise SessionFailure(401, "session-expired", "场景会话无效，请重新登录")
        if not values:
            if required:
                raise SessionFailure(401, "session-expired", "请先登录场景编辑器")
            return None
        scheme, separator, token = values[0].partition(" ")
        if scheme.lower() != "bearer" or not separator or not TOKEN.fullmatch(token.strip()):
            raise SessionFailure(401, "session-expired", "场景会话无效或已过期，请重新登录")
        return token.strip()

    def no_token(self, connection):
        if connection.headers.getlist("authorization"):
            raise SessionFailure(401, "identity-ambiguous", "登录请求不能混用既有会话，请重新登录")

    async def upstream(self, method, path, *, headers=None, body=None, limit=8192):
        try:
            _origin(self.platform_url)
        except ValueError:
            raise SessionFailure(503, "identity-transport-insecure", "跨机身份验证必须配置 HTTPS 主平台地址") from None
        try:
            async with httpx.AsyncClient(base_url=self.platform_url, timeout=self.timeout,
                    transport=self.transport(), follow_redirects=False, trust_env=False) as client:
                async with asyncio.timeout(self.timeout):
                    async with client.stream(method, path, headers=headers or {}, json=body) as result:
                        if result.status_code in (401, 403):
                            raise SessionFailure(401, "identity-invalid", "主平台登录态无效、已到期或权限已撤销")
                        if result.status_code == 503:
                            raise SessionFailure(503, "identity-store-unavailable", "主平台 Redis 身份会话服务暂不可用")
                        if result.status_code == 404:
                            raise SessionFailure(503, "identity-route-unavailable", "主平台 SSO 接口尚未部署，请更新并重载管理服务")
                        if result.status_code != 200 or result.headers.get("content-type", "").split(";")[0] != "application/json":
                            raise SessionFailure(503, "identity-upstream-invalid", "主平台身份验证回执无效")
                        raw = bytearray()
                        async for chunk in result.aiter_bytes():
                            raw.extend(chunk)
                            if len(raw) > limit:
                                raise SessionFailure(503, "identity-upstream-invalid", "主平台身份验证回执超过上限")
                        return json.loads(raw, object_pairs_hook=unique)
        except SessionFailure:
            raise
        except Exception:
            raise SessionFailure(503, "identity-upstream-unavailable", "主平台身份服务不可达，请恢复服务后重试") from None

    @staticmethod
    def actor(result, *, require_authenticated=False):
        data = result.get("data") if isinstance(result, dict) else None
        user = data.get("user") if isinstance(data, dict) else None
        if (not isinstance(result, dict) or result.get("code") != 0 or not isinstance(data, dict)
                or (require_authenticated and data.get("authenticated") is not True) or not isinstance(user, dict)
                or set(user) != {"id", "name", "role"} or not isinstance(user["id"], str)
                or not USER.fullmatch(user["id"]) or not isinstance(user["name"], str)
                or len(user["name"]) > 256 or user["role"] not in ("admin", "operator", "viewer")
                or isinstance(data.get("expiresInSeconds"), bool)
                or not isinstance(data.get("expiresInSeconds"), int)
                or not 0 < data["expiresInSeconds"] <= TTL):
            raise SessionFailure(503, "identity-upstream-invalid", "主平台 SSO 身份回执不完整")
        return data, user

    async def resolve(self, token, expected_user=None):
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise SessionFailure(401, "session-expired", "场景会话已退出或过期，请重新登录")
        headers = {"Authorization": "Bearer " + token, "X-AW-Service-Client": CLIENT}
        if expected_user is not None:
            headers["X-AW-User"] = expected_user
        result = await self.upstream("GET", "/api/v1/auth/session/resolve", headers=headers)
        data, user = self.actor(result, require_authenticated=True)
        if expected_user is not None and user['id'] != expected_user:
            raise SessionFailure(401, "session-expired", "场景用户与 token 不匹配，请重新登录")
        return Session(user["id"], token, user["name"], user["role"], data["expiresInSeconds"])

    async def issue_session(self, result):
        data, user = self.actor(result)
        token = data.get("token")
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise SessionFailure(503, "identity-upstream-invalid", "主平台没有返回有效的场景会话")
        session = await self.resolve(token, expected_user=user["id"])
        if session.user != user["id"] or session.role != user["role"]:
            raise SessionFailure(503, "identity-upstream-invalid", "主平台场景会话身份不匹配")
        return response(200, data={"authenticated": True, "mode": "sso", "token": token,
                                   "userId": session.user, "name": session.name, "role": session.role,
                                   "expiresInSeconds": session.expires_in})

    def router(self):
        router = APIRouter()

        @router.get(BASE)
        async def status(request: Request):
            try:
                self.source(request)
                token = self.token(request)
                expected = request.headers.getlist("x-aw-scene-user")
                if len(expected) > 1:
                    raise SessionFailure(401, "session-expired", "场景用户身份无效，请重新登录")
                session = await self.resolve(token, expected_user=expected[0] if expected else None)
                return response(200, data={"authenticated": True, "mode": "sso", "userId": session.user,
                    "name": session.name, "role": session.role, "expiresInSeconds": session.expires_in})
            except SessionFailure as exc:
                return response(exc.status, reason=exc.reason, message=exc.message)

        @router.post(BASE)
        async def login(request: Request):
            try:
                origin = self.source(request, write=True)
                self.no_token(request)
                raw = bytearray()
                async with asyncio.timeout(5):
                    async for chunk in request.stream():
                        raw.extend(chunk)
                        if len(raw) > 4096:
                            raise ValueError()
                if request.headers.get("content-type", "").split(";")[0] != "application/json":
                    raise ValueError()
                body = json.loads(raw, object_pairs_hook=unique)
                if (not isinstance(body, dict) or set(body) != {"userId", "credential"}
                        or not isinstance(body["userId"], str) or not USER.fullmatch(body["userId"])
                        or not isinstance(body["credential"], str) or not CREDENTIAL.fullmatch(body["credential"])):
                    raise ValueError()
                result = await self.upstream("POST", "/api/v1/auth/sso-login",
                    headers={"X-AW-Service-Client": CLIENT},
                    body={"client": CLIENT, **body})
                return await self.issue_session(result)
            except SessionFailure as exc:
                return response(exc.status, reason=exc.reason, message=exc.message)
            except (ValueError, UnicodeError, RecursionError, TimeoutError):
                return response(400, reason="login-invalid", message="请输入有效的用户编号和管理员签发的既有运行凭据")

        @router.post(SSO)
        async def sso(request: Request):
            try:
                origin = self.source(request, write=True)
                self.no_token(request)
                raw = bytearray()
                async with asyncio.timeout(5):
                    async for chunk in request.stream():
                        raw.extend(chunk)
                        if len(raw) > 1024:
                            raise ValueError()
                if request.headers.get("content-type", "").split(";")[0] != "application/json":
                    raise ValueError()
                body = json.loads(raw, object_pairs_hook=unique)
                if not isinstance(body, dict) or set(body) != {"code"} or not isinstance(body["code"], str) or not TOKEN.fullmatch(body["code"]):
                    raise ValueError()
                result = await self.upstream("POST", "/api/v1/auth/sso-redeem",
                                             body={"client": CLIENT, "code": body["code"]})
                return await self.issue_session(result)
            except SessionFailure as exc:
                return response(exc.status, reason=exc.reason, message=exc.message)
            except (ValueError, UnicodeError, RecursionError, TimeoutError):
                return response(400, reason="sso-code-invalid", message="单点登录凭证无效或已过期，请从主平台重新进入")

        @router.delete(BASE)
        async def logout(request: Request):
            try:
                self.source(request, write=True)
                token = self.token(request)
                await self.upstream("POST", "/api/v1/auth/sso-revoke", headers={
                    "Authorization": "Bearer " + token, "X-AW-Service-Client": CLIENT,
                }, body={"client": CLIENT})
                return response(200, data={"authenticated": False})
            except SessionFailure as exc:
                # A Redis failure is not treated as a successful revocation.
                return response(exc.status, reason=exc.reason, message=exc.message)

        return router


class EditorSessionMiddleware:
    def __init__(self, app, authority):
        self.app, self.authority = app, authority

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        protected = scope["type"] == "http" and path.startswith("/api/v1/") and path not in (
            "/api/v1/scene-editor/contract", "/api/v1/scene-editor/identity/verify")
        if (scope["type"] != "http" or not protected
                or path == SSO and scope["method"] == "POST"
                or path == BASE and scope["method"] == "POST"):
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        try:
            token = self.authority.token(connection)
            self.authority.source(connection, write=scope["method"] not in ("GET", "HEAD"))
            expected = connection.headers.getlist("x-aw-scene-user")
            if (path != BASE and (len(expected) != 1 or not USER.fullmatch(expected[0]))) or len(expected) > 1:
                raise SessionFailure(401, "session-expired", "场景用户身份未绑定，请重新登录")
            session = await self.authority.resolve(token, expected_user=expected[0] if expected else None)
            if path == BASE:
                return await self.app(scope, receive, send)
            if scope["method"] not in ("GET", "HEAD") and session.role == "viewer":
                raise SessionFailure(403, "identity-readonly", "当前场景身份只允许读取")
            headers = [(name, value) for name, value in scope["headers"]
                       if name.lower() not in {b"x-aw-user", b"authorization", b"x-aw-platform-session", b"x-aw-service-client"}]
            headers.extend([(b"x-aw-user", session.user.encode("ascii")),
                            (b"authorization", ("Bearer " + session.token).encode("ascii")),
                            (b"x-aw-service-client", CLIENT.encode("ascii"))])
            scope = {**scope, "headers": headers}
        except SessionFailure as exc:
            return await response(exc.status, reason=exc.reason, message=exc.message)(scope, receive, send)
        await self.app(scope, receive, send)
