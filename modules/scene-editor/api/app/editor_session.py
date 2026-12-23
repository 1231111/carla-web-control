"""Bounded process-local scene sessions, proven by the platform on every use.

The browser receives an opaque HttpOnly cookie. Credentials remain in memory,
are never logged or forwarded to tools/engines, and disappear on expiry/restart.
Existing trusted-proxy headers without a session keep their original behavior.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

CONTRACT = "aw-hil.scene-editor-session/1"
BASE = "/api/v1/scene-editor/session"
COOKIE = "aw_scene_session"
TTL = 900
MAX_SESSIONS = 128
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


@dataclass
class Session:
    user: str
    credential: str = field(repr=False)
    expires: float = 0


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
        raise ValueError("editor login requires HTTPS or loopback HTTP")
    return parsed.scheme + "://" + parsed.netloc.lower()


class EditorSessions:
    def __init__(self, platform_url, timeout, transport, *, public_origin="", clock=time.monotonic):
        _origin(platform_url, secure=False)
        self.platform_url, self.timeout, self.transport = platform_url, min(timeout, 5), transport
        self.public_origin = _origin(public_origin) if public_origin else ""
        self.clock, self.sessions, self.attempts = clock, {}, {}

    def source(self, connection, *, write=False):
        headers = connection.headers
        if len(headers.getlist("host")) != 1 or len(headers.getlist("origin")) > 1:
            raise SessionFailure(403, "source-invalid", "场景登录请求来源无效")
        try:
            expected = self.public_origin or _origin(f"{connection.url.scheme}://{headers['host']}")
        except ValueError:
            raise SessionFailure(403, "https-required", "请使用 HTTPS 或本机回环地址登录场景编辑器") from None
        origin = headers.get("origin")
        if ((origin is not None and origin != expected) or (write and origin is None)
                or headers.get("sec-fetch-site") not in (None, "same-origin", "none")):
            raise SessionFailure(403, "source-invalid", "场景身份操作仅允许来自当前编辑器页面")
        return expected

    def cookie(self, connection):
        values = []
        for line in connection.headers.getlist("cookie"):
            for part in line.split(";"):
                name, separator, value = part.strip().partition("=")
                if name == COOKIE and separator:
                    values.append(value)
        if len(values) > 1 or values and not TOKEN.fullmatch(values[0]):
            raise SessionFailure(401, "session-invalid", "场景会话无效，请重新登录")
        return values[0] if values else None

    def prune(self):
        now = self.clock()
        for key, session in list(self.sessions.items()):
            if session.expires <= now:
                del self.sessions[key]
        for key, (_, since) in list(self.attempts.items()):
            if now - since >= 60:
                del self.attempts[key]

    def lookup(self, token):
        self.prune()
        key = hashlib.sha256(token.encode()).hexdigest()
        value = self.sessions.get(key)
        if value is None:
            raise SessionFailure(401, "session-expired", "场景会话已过期或服务已重启，请重新登录")
        return key, value

    async def upstream(self, method, path, headers, *, limit=8192):
        try:
            async with httpx.AsyncClient(base_url=self.platform_url, timeout=self.timeout,
                    transport=self.transport(), follow_redirects=False, trust_env=False) as client:
                async with asyncio.timeout(self.timeout):
                    async with client.stream(method, path, headers=headers) as result:
                        if result.status_code in (401, 403):
                            raise SessionFailure(401, "identity-invalid", "用户身份或凭据无效，或权限已撤销")
                        if result.status_code == 503:
                            raise SessionFailure(503, "identity-policy-unavailable", "主平台身份策略未配置或暂不可用，请联系管理员配置既有用户的运行凭据")
                        if result.status_code == 404:
                            raise SessionFailure(503, "identity-route-unavailable", "主平台身份验证接口尚未部署，请更新并重载管理服务")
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
            raise SessionFailure(503, "identity-upstream-unavailable", "主平台身份服务不可达或验证失败，请检查服务后重试") from None

    async def verify(self, user, credential):
        try:
            _origin(self.platform_url)
        except ValueError:
            raise SessionFailure(503, "identity-transport-insecure", "跨机身份验证必须配置 HTTPS 主平台地址；既有受信代理入口仍可使用") from None
        result = await self.upstream("POST", "/api/v1/scene-editor/identity/verify",
                {"X-AW-User": user, "Authorization": "Bearer " + credential})
        actor = result.get("data") if isinstance(result, dict) else None
        if (not isinstance(result, dict) or result.get("code") != 0 or result.get("contract") != CONTRACT or not isinstance(actor, dict)
                or set(actor) != {"userId", "name", "role"} or actor["userId"] != user
                or not isinstance(actor["name"], str) or len(actor["name"]) > 256
                or actor["role"] not in ("operator", "viewer")):
            raise SessionFailure(503, "identity-upstream-invalid", "主平台身份验证契约不匹配")
        return actor

    def mixed(self, connection):
        if connection.headers.getlist("x-aw-user") or connection.headers.getlist("authorization"):
            raise SessionFailure(401, "identity-ambiguous", "不能混用场景会话与请求自报身份，请退出后重新登录")

    async def principal(self, connection, *, write=False):
        token = self.cookie(connection)
        if not token:
            return None
        self.source(connection, write=write)
        self.mixed(connection)
        key, session = self.lookup(token)
        try:
            actor = await self.verify(session.user, session.credential)
        except SessionFailure as exc:
            if exc.status == 401:
                self.sessions.pop(key, None)
            raise
        if self.clock() >= session.expires or self.sessions.get(key) is not session:
            raise SessionFailure(401, "session-expired", "场景会话已过期，请重新登录")
        if write and actor["role"] == "viewer":
            raise SessionFailure(403, "identity-readonly", "当前场景身份只允许读取，请使用具有编辑权限的既有凭据")
        if write and connection.scope.get("method") == "DELETE":
            raise SessionFailure(403, "identity-delete-denied", "场景运行凭据不授予管理员删除权限，请使用既有受信管理入口")
        return session, actor

    def router(self):
        router = APIRouter()

        @router.get(BASE)
        async def status(request: Request):
            try:
                self.source(request)
                current = await self.principal(request)
                if current:
                    session, actor = current
                    return response(200, data={"authenticated": True, "mode": "session", **actor,
                        "expiresInSeconds": max(0, int(session.expires - self.clock()))})
                users, auth = request.headers.getlist("x-aw-user"), request.headers.getlist("authorization")
                if len(users) == 1 and USER.fullmatch(users[0]) and len(auth) <= 1:
                    headers = {"X-AW-User": users[0]}
                    if auth:
                        headers["Authorization"] = auth[0]
                    result = await self.upstream("GET", "/api/v1/resources/actor-assets", headers, limit=4 * 1024 * 1024)
                    if not isinstance(result, dict) or result.get("code") != 0 or result.get("contract") != "aw-hil.actor-assets/1":
                        raise SessionFailure(503, "identity-upstream-invalid", "受信入口身份未获主平台确认")
                    return response(200, data={"authenticated": True, "mode": "trusted-proxy", "userId": users[0]})
                if users or auth:
                    raise SessionFailure(401, "identity-invalid", "受信入口身份无效")
                return response(200, data={"authenticated": False})
            except SessionFailure as exc:
                return response(exc.status, reason=exc.reason, message=exc.message)

        @router.post(BASE)
        async def login(request: Request):
            try:
                origin = self.source(request, write=True)
                self.mixed(request)
                self.cookie(request)  # reject ambiguous cookies before any verification
                self.prune()
                key = request.client.host if request.client else "unknown"
                count, since = self.attempts.get(key, (0, self.clock()))
                if count >= 10 or key not in self.attempts and len(self.attempts) >= MAX_SESSIONS:
                    raise SessionFailure(429, "login-rate-limited", "登录尝试过多，请稍后重试")
                self.attempts[key] = (count + 1, since)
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
                actor = await self.verify(body["userId"], body["credential"])
                old = self.cookie(request)
                old_key = hashlib.sha256(old.encode()).hexdigest() if old else None
                if len(self.sessions) >= MAX_SESSIONS and old_key not in self.sessions:
                    raise SessionFailure(503, "session-capacity", "场景会话数量已达上限，请稍后登录")
                token = secrets.token_urlsafe(32)
                self.sessions[hashlib.sha256(token.encode()).hexdigest()] = Session(body["userId"], body["credential"], self.clock() + TTL)
                if old_key:
                    self.sessions.pop(old_key, None)
                self.attempts.pop(key, None)
                result = response(200, data={"authenticated": True, "mode": "session", **actor, "expiresInSeconds": TTL})
                result.set_cookie(COOKIE, token, max_age=TTL, path="/api/v1", httponly=True,
                                  secure=origin.startswith("https:"), samesite="strict")
                return result
            except SessionFailure as exc:
                return response(exc.status, reason=exc.reason, message=exc.message)
            except (ValueError, UnicodeError, RecursionError, TimeoutError):
                return response(400, reason="login-invalid", message="请输入有效的用户编号和管理员签发的既有运行凭据")

        @router.delete(BASE)
        async def logout(request: Request):
            try:
                self.source(request, write=True)
                self.mixed(request)
                token = self.cookie(request)
                if token:
                    self.sessions.pop(hashlib.sha256(token.encode()).hexdigest(), None)
                result = response(200, data={"authenticated": False})
                result.delete_cookie(COOKIE, path="/api/v1", httponly=True, samesite="strict")
                return result
            except SessionFailure as exc:
                return response(exc.status, reason=exc.reason, message=exc.message)

        return router


class EditorSessionMiddleware:
    def __init__(self, app, authority):
        self.app, self.authority = app, authority

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        protected = any(path == prefix or path.startswith(prefix + "/") for prefix in
                        ("/api/v1/scenarios", "/api/v1/scene-pipeline", "/api/v1/scene-editor",
                         "/api/v1/scene-export", "/api/v1/scene-import"))
        if scope["type"] != "http" or not protected or path == BASE:
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        try:
            current = await self.authority.principal(connection, write=scope["method"] not in ("GET", "HEAD"))
            if (current is None and connection.headers.getlist("x-aw-scene-user")
                    and not connection.headers.getlist("x-aw-user") and not connection.headers.getlist("authorization")):
                raise SessionFailure(401, "session-expired", "场景会话已退出或过期，当前编辑内容已保留，请重新登录")
            if current:
                session, _ = current
                expected = connection.headers.getlist("x-aw-scene-user")
                if len(expected) != 1 or expected[0] != session.user:
                    raise SessionFailure(409, "identity-changed", "其他页面已更换场景登录身份，当前编辑内容已保留；请使用原用户重新登录后再操作")
                scope = {**scope, "headers": [*scope["headers"],
                    (b"x-aw-user", session.user.encode("ascii")),
                    (b"authorization", ("Bearer " + session.credential).encode("ascii"))]}
        except SessionFailure as exc:
            return await response(exc.status, reason=exc.reason, message=exc.message)(scope, receive, send)
        await self.app(scope, receive, send)
