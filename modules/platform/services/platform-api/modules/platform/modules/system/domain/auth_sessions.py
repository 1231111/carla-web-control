"""Redis-backed browser sessions and short-lived service hand-off tickets.

Only an opaque random token is presented to the browser. Redis keys contain a
SHA-256 digest; credentials are verified with the existing run-access policy
and are never persisted here. Redis is required and all failures are closed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from functools import lru_cache
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers

from modules.platform.modules.system.domain import run_access

SESSION_TTL = 15 * 24 * 60 * 60
GRANT_TTL = 60
SESSION_PREFIX = "awhil:auth:session:"
GRANT_PREFIX = "awhil:auth:sso:"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43,128}")
# Explicit user passwords follow the existing run-access policy. Generated
# session tokens and SSO grants retain the independent long-token rule above.
CREDENTIAL = re.compile(r"[A-Za-z0-9_-]{1,128}")
USER = re.compile(r"[A-Za-z0-9_.@-]{1,128}")
CLIENTS = {"scene-editor"}
CONTRACT = "aw-hil.platform-session/1"


class SessionFailure(Exception):
    def __init__(self, status: int, reason: str, message: str):
        self.status, self.reason, self.message = status, reason, message


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def redis_from_environment():
    """Create a strict Redis client lazily so non-auth health routes can boot."""
    url = os.environ.get("AW_HIL_AUTH_REDIS_URL", "").strip()
    if not url:
        raise SessionFailure(503, "session-store-unavailable", "Redis 登录会话服务未配置，请检查 AW_HIL_AUTH_REDIS_URL")
    try:
        from redis import Redis
        client = Redis.from_url(url, decode_responses=True, socket_connect_timeout=.75,
                                socket_timeout=.75, health_check_interval=30)
        client.ping()
        return client
    except SessionFailure:
        raise
    except Exception:
        raise SessionFailure(503, "session-store-unavailable", "Redis 登录会话服务不可达，已拒绝匿名访问") from None


@lru_cache(maxsize=1)
def _shared_redis_client():
    return redis_from_environment()


def _origin(request: Request) -> str:
    host_values = request.headers.getlist("host")
    origin_values = request.headers.getlist("origin")
    if len(host_values) != 1 or len(origin_values) != 1:
        raise SessionFailure(403, "source-invalid", "登录请求来源无效")
    try:
        configured = os.environ.get("AW_HIL_AUTH_PUBLIC_ORIGIN", "").strip()
        target = urlsplit(configured or f"{request.url.scheme}://{host_values[0]}")
        origin = urlsplit(origin_values[0])
        if (target.scheme not in ("http", "https") or not target.hostname or target.username or target.password
                or target.path not in ("", "/") or target.query or target.fragment
                or origin.scheme != target.scheme or origin.netloc.lower() != target.netloc.lower()
                or origin.username or origin.password or origin.path not in ("", "/")
                or origin.query or origin.fragment):
            raise ValueError()
        if target.scheme == "http" and target.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError()
        if request.headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            raise ValueError()
        return origin.scheme + "://" + origin.netloc.lower()
    except ValueError:
        raise SessionFailure(403, "source-invalid", "登录请求必须来自相同来源；非本机部署需要 HTTPS") from None


def _response(status: int, *, data=None, reason=None, message=None):
    return JSONResponse({"code": 0 if status < 400 else status, "contract": CONTRACT,
                         "data": data, "reason": reason, "message": message}, status_code=status,
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


def _strict_json(raw: bytes) -> dict:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate field")
        return result
    value = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise ValueError("expected object")
    return value


class AuthSessions:
    def __init__(self, redis_client, users: Callable[[], dict[str, dict]], *, clock=time.time):
        self.redis = redis_client
        self.users = users
        self.clock = clock

    @staticmethod
    def _key(token: str) -> str:
        return SESSION_PREFIX + _digest(token)

    @staticmethod
    def _grant_key(code: str) -> str:
        return GRANT_PREFIX + _digest(code)

    def _run_auth(self, user_id: str, credential: str) -> tuple[dict, dict]:
        try:
            proof = run_access.authenticate(Headers({"X-AW-User": user_id,
                                                     "Authorization": "Bearer " + credential}), self.users())
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise SessionFailure(401, "identity-invalid", "用户编号或运行凭据无效，或权限已撤销") from None
            raise SessionFailure(exc.status_code, "identity-policy-unavailable", "平台身份策略不可用") from None
        user = self.users().get(user_id)
        if not user:
            raise SessionFailure(401, "identity-invalid", "用户不存在或权限已撤销")
        role = "viewer" if proof["role"] == "viewer" or user.get("role") == "viewer" else user.get("role")
        if role not in ("admin", "operator", "viewer"):
            raise SessionFailure(401, "identity-invalid", "用户角色无效")
        return {"id": user_id, "name": user.get("name", user_id), "role": role}, proof

    def _store(self, actor: dict, run_role: str, credential_digest: str, *, client="platform",
               parent=None, ttl=SESSION_TTL) -> tuple[str, dict]:
        if not 0 < ttl <= SESSION_TTL:
            raise SessionFailure(401, "session-expired", "平台会话已过期，请重新登录")
        expires = int(self.clock()) + int(ttl)
        record = {"userId": actor["id"], "name": actor["name"], "role": actor["role"],
                  "runRole": run_role, "credentialDigest": credential_digest,
                  "client": client, "expiresAt": expires}
        if parent:
            record["parent"] = parent
        for _ in range(3):
            token = secrets.token_urlsafe(32)
            try:
                stored = self.redis.set(self._key(token), json.dumps(record, separators=(",", ":")), ex=int(ttl), nx=True)
            except Exception:
                raise SessionFailure(503, "session-store-unavailable", "Redis 登录会话服务不可达，已拒绝登录") from None
            if stored:
                return token, record
        raise SessionFailure(503, "session-store-unavailable", "Redis 无法分配登录会话，请稍后重试")

    def lookup(self, token: str, *, client: str | None = None) -> tuple[dict, int, str]:
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise SessionFailure(401, "session-expired", "登录状态无效或已过期，请重新登录")
        key = self._key(token)
        try:
            raw = self.redis.get(key)
        except Exception:
            raise SessionFailure(503, "session-store-unavailable", "Redis 登录会话服务不可达，已拒绝访问") from None
        if raw is None:
            raise SessionFailure(401, "session-expired", "登录状态无效或已过期，请重新登录")
        try:
            record = json.loads(raw)
            required = {"userId", "name", "role", "runRole", "credentialDigest", "client", "expiresAt"}
            if not isinstance(record, dict) or not required.issubset(record) or record["client"] not in ("platform", *CLIENTS):
                raise ValueError()
            if client is not None and record["client"] != client:
                raise SessionFailure(401, "session-audience-invalid", "登录票据不属于此应用")
            ttl = int(self.redis.ttl(key))
            if ttl <= 0 or int(record["expiresAt"]) <= int(self.clock()):
                raise SessionFailure(401, "session-expired", "登录状态无效或已过期，请重新登录")
            parent = record.get("parent")
            if parent:
                # Child SSO sessions are valid only while the original platform
                # session remains in Redis; logout and expiry revoke both.
                if not isinstance(parent, str) or not self.redis.exists(SESSION_PREFIX + parent):
                    raise SessionFailure(401, "session-expired", "主平台登录状态已失效，请重新登录")
            actor = self._current_actor(record)
            return actor, ttl, key
        except SessionFailure:
            raise
        except Exception:
            raise SessionFailure(503, "session-store-invalid", "Redis 登录会话记录无效，已拒绝访问") from None

    def login(self, user_id: str, credential: str):
        actor, proof = self._run_auth(user_id, credential)
        credential_digest = hashlib.sha256(credential.encode("ascii")).hexdigest()
        token, record = self._store(actor, proof["role"], credential_digest)
        return token, actor, record

    def direct_sso_login(self, user_id: str, credential: str, client: str):
        if client not in CLIENTS:
            raise SessionFailure(400, "client-invalid", "目标应用不在允许的 SSO 客户端清单中")
        actor, proof = self._run_auth(user_id, credential)
        if actor["role"] == "admin":
            actor["role"] = "operator"
        credential_digest = hashlib.sha256(credential.encode("ascii")).hexdigest()
        token, record = self._store(actor, proof["role"], credential_digest, client=client)
        return token, actor, record

    def _current_actor(self, record: dict) -> dict:
        user_id, digest = record.get("userId"), record.get("credentialDigest")
        if not isinstance(user_id, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SessionFailure(503, "session-store-invalid", "Redis 登录会话记录无效，已拒绝访问")
        try:
            policy = run_access._policy().get(user_id)
        except HTTPException as exc:
            raise SessionFailure(503, "identity-policy-unavailable", "平台身份策略不可用，已拒绝访问") from None
        if not policy or not hmac.compare_digest(digest, policy["sha256"]):
            raise SessionFailure(401, "identity-revoked", "用户凭据或平台权限已撤销，请重新登录")
        user = self.users().get(user_id)
        if not user:
            raise SessionFailure(401, "session-expired", "用户已停用，请重新登录")
        levels = {"viewer": 0, "operator": 1, "admin": 2}
        role, current_role = record.get("role"), user.get("role")
        if role not in levels or current_role not in levels:
            raise SessionFailure(503, "session-store-invalid", "Redis 登录会话角色无效，已拒绝访问")
        if levels[current_role] < levels[role]:
            role = current_role
        if policy["role"] == "viewer":
            role = "viewer"
        run_role = record.get("runRole")
        if run_role not in ("operator", "viewer"):
            raise SessionFailure(503, "session-store-invalid", "Redis 运行会话角色无效，已拒绝访问")
        if policy["role"] == "viewer" or current_role == "viewer":
            run_role = "viewer"
        return {"id": user_id, "name": user.get("name", record.get("name", user_id)),
                "role": role, "runRole": run_role, "client": record.get("client")}

    def check_login_rate(self, address: str):
        if not address or len(address) > 256:
            address = "unknown"
        key = "awhil:auth:login-attempt:" + hashlib.sha256(address.encode("utf-8", "replace")).hexdigest()
        script = """
        local count = redis.call('INCR', KEYS[1])
        if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
        return count
        """
        try:
            count = int(self.redis.eval(script, 1, key))
        except Exception:
            raise SessionFailure(503, "session-store-unavailable", "Redis 登录会话服务不可达，已拒绝登录") from None
        if count > 10:
            raise SessionFailure(429, "login-rate-limited", "登录尝试过多，请稍后重试")

    def sso_grant(self, token: str, client: str) -> tuple[str, int]:
        actor, ttl, parent = self.lookup(token, client="platform")
        if client not in CLIENTS:
            raise SessionFailure(400, "client-invalid", "目标应用不在允许的 SSO 客户端清单中")
        code = secrets.token_urlsafe(32)
        try:
            created = self.redis.set(self._grant_key(code), client + "\n" + parent.removeprefix(SESSION_PREFIX),
                                     ex=GRANT_TTL, nx=True)
        except Exception:
            raise SessionFailure(503, "session-store-unavailable", "Redis SSO 服务不可达") from None
        if not created:
            raise SessionFailure(503, "session-store-unavailable", "Redis 无法分配 SSO 票据")
        return code, min(ttl, GRANT_TTL)

    def redeem(self, code: str, client: str):
        if not isinstance(code, str) or not TOKEN.fullmatch(code) or client not in CLIENTS:
            raise SessionFailure(401, "sso-grant-invalid", "SSO 票据无效、过期或目标应用不匹配")
        key = self._grant_key(code)
        script = """
        local value = redis.call('GET', KEYS[1])
        if not value then return nil end
        local split = string.find(value, '\\n', 1, true)
        if not split or string.sub(value, 1, split - 1) ~= ARGV[1] then return nil end
        redis.call('DEL', KEYS[1])
        return string.sub(value, split + 1)
        """
        try:
            parent_suffix = self.redis.eval(script, 1, key, client)
        except Exception:
            raise SessionFailure(503, "session-store-unavailable", "Redis SSO 服务不可达") from None
        if parent_suffix is None:
            raise SessionFailure(401, "sso-grant-invalid", "SSO 票据无效、过期或已使用")
        parent_key = SESSION_PREFIX + str(parent_suffix)
        try:
            parent_raw = self.redis.get(parent_key)
            parent_ttl = int(self.redis.ttl(parent_key))
        except Exception:
            raise SessionFailure(503, "session-store-unavailable", "Redis 登录会话服务不可达") from None
        if parent_raw is None or parent_ttl <= 0:
            raise SessionFailure(401, "session-expired", "主平台登录状态已过期，请重新登录")
        try:
            source = json.loads(parent_raw)
            parent_actor = self._current_actor(source)
            actor = {"id": parent_actor["id"], "name": parent_actor["name"], "role": parent_actor["role"]}
            run_role = parent_actor["runRole"]
            credential_digest = source["credentialDigest"]
            if source["client"] != "platform":
                raise ValueError()
            if actor["role"] == "admin":
                actor["role"] = "operator"
        except Exception:
            raise SessionFailure(401, "session-expired", "主平台登录状态无效，请重新登录") from None
        session_token, record = self._store(actor, run_role, credential_digest, client=client,
                                            parent=str(parent_suffix), ttl=min(parent_ttl, SESSION_TTL))
        return session_token, actor, record

    def revoke(self, token: str):
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            return
        try:
            self.redis.delete(self._key(token))
        except Exception:
            raise SessionFailure(503, "session-store-unavailable", "Redis 登录会话服务不可达，无法确认退出状态") from None

    def revoke_scoped(self, token: str, client: str):
        if client not in CLIENTS:
            raise SessionFailure(400, "client-invalid", "目标应用不在允许的 SSO 客户端清单中")
        actor, _, key = self.lookup(token, client=client)
        self.revoke(token)
        return actor


async def _read_body(request: Request, required: set[str] | None) -> dict:
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise SessionFailure(400, "request-invalid", "登录请求格式无效")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 4096:
            raise SessionFailure(413, "request-too-large", "登录请求超过大小限制")
    try:
        result = _strict_json(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise SessionFailure(400, "request-invalid", "登录请求格式无效") from None
    if required is not None and set(result) != required:
        raise SessionFailure(400, "request-invalid", "登录请求字段无效")
    return result


def _bearer(request: Request, *, required=True) -> str | None:
    values = request.headers.getlist("authorization")
    if not values and not required:
        return None
    if len(values) != 1:
        raise SessionFailure(401, "session-expired", "请在 Authorization header 提供有效会话 token")
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43,128})", values[0])
    if not match:
        raise SessionFailure(401, "session-expired", "登录 token 无效或已过期，请重新登录")
    return match[1]


def create_auth_router(users: Callable[[], dict[str, dict]], authority: AuthSessions | None = None,
                       redis_factory: Callable[[], Any] = _shared_redis_client) -> APIRouter:
    router = APIRouter(prefix="/api/v1/auth")

    def service() -> AuthSessions:
        if authority is not None:
            return authority
        return AuthSessions(redis_factory(), users)

    @router.get("/ready")
    async def readiness():
        try:
            store = service().redis
            store.ping()
            return _response(200, data={"status": "ready", "sessionTtlSeconds": SESSION_TTL,
                                       "ssoClients": sorted(CLIENTS)})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)
        except Exception:
            return _response(503, reason="session-store-unavailable", message="Redis 登录会话服务不可达")

    @router.post("/login")
    async def login(request: Request):
        try:
            origin = _origin(request)
            body = await _read_body(request, {"userId", "credential"})
            if (not isinstance(body["userId"], str) or not USER.fullmatch(body["userId"])
                    or not isinstance(body["credential"], str) or not CREDENTIAL.fullmatch(body["credential"])):
                raise SessionFailure(400, "request-invalid", "请输入有效的用户编号和管理员签发的运行凭据")
            sessions = service()
            sessions.check_login_rate(request.client.host if request.client else "unknown")
            token, actor, record = sessions.login(body["userId"], body["credential"])
            result = _response(200, data={"authenticated": True, "user": actor,
                "token": token,
                "expiresAt": datetime.fromtimestamp(record["expiresAt"], timezone.utc).isoformat(),
                "expiresInSeconds": SESSION_TTL})
            return result
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.post("/verify")
    async def verify(request: Request):
        # This bootstrap API accepts exactly one parameter: the opaque token.
        # All other protected requests carry it in Authorization: Bearer.
        try:
            body = await _read_body(request, None)
            if set(body) - {"token"}:
                raise SessionFailure(400, "request-invalid", "验证接口只接受 token 参数")
            if not isinstance(body.get("token"), str) or not TOKEN.fullmatch(body["token"]):
                raise SessionFailure(401, "session-expired", "登录 token 无效或已过期，请重新登录")
            actor, remaining, _ = service().lookup(body["token"], client="platform")
            return _response(200, data={"valid": True,
                "user": {key: actor[key] for key in ("id", "name", "role")},
                "expiresAt": datetime.fromtimestamp(int(time.time()) + remaining, timezone.utc).isoformat(),
                "expiresInSeconds": remaining})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.get("/session")
    async def status(request: Request):
        try:
            token = _bearer(request)
            actor, remaining, _ = service().lookup(token, client="platform")
            return _response(200, data={"authenticated": True,
                "user": {key: actor[key] for key in ("id", "name", "role")},
                "expiresAt": datetime.fromtimestamp(int(time.time()) + remaining, timezone.utc).isoformat(),
                "expiresInSeconds": remaining})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.delete("/session")
    async def logout(request: Request):
        try:
            token = _bearer(request)
            _origin(request)
            sessions = service()
            sessions.lookup(token, client="platform")
            sessions.revoke(token)
            return _response(200, data={"authenticated": False})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.get("/session/resolve")
    async def resolve_service_session(request: Request):
        # This endpoint is server-to-server. It receives the opaque child token
        # from the editor and rechecks its current Redis parent/expiry on every
        # protected proxy request; it never returns credentials.
        tokens = request.headers.getlist("authorization")
        clients = request.headers.getlist("x-aw-service-client")
        identities = request.headers.getlist("x-aw-user")
        match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43,128})", tokens[0]) if len(tokens) == 1 else None
        if not match or clients != ["scene-editor"] or len(identities) > 1 or request.headers.getlist("origin"):
            return _response(401, reason="session-expired", message="受信场景服务会话无效")
        try:
            actor, remaining, _ = service().lookup(match[1], client="scene-editor")
            if identities and identities[0] != actor["id"]:
                raise SessionFailure(401, "session-expired", "受信场景服务用户与会话不匹配")
            return _response(200, data={"authenticated": True,
                "user": {key: actor[key] for key in ("id", "name", "role")},
                "expiresAt": datetime.fromtimestamp(int(time.time()) + remaining, timezone.utc).isoformat(),
                "expiresInSeconds": remaining})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.post("/sso-grants")
    async def create_grant(request: Request):
        try:
            _origin(request)
            body = await _read_body(request, {"client"})
            token = _bearer(request)
            code, expires = service().sso_grant(token, body["client"])
            return _response(200, data={"code": code, "expiresInSeconds": expires})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.post("/sso-login")
    async def direct_sso_login(request: Request):
        # The legacy direct-editor credential screen may exchange its already
        # authorized credential for a scoped Redis session without retaining it.
        try:
            body = await _read_body(request, {"userId", "credential", "client"})
            if (not isinstance(body["userId"], str) or not USER.fullmatch(body["userId"])
                    or not isinstance(body["credential"], str) or not CREDENTIAL.fullmatch(body["credential"])
                    or body["client"] not in CLIENTS):
                raise SessionFailure(400, "request-invalid", "登录请求字段无效")
            sessions = service()
            sessions.check_login_rate(request.client.host if request.client else "unknown")
            token, actor, record = sessions.direct_sso_login(body["userId"], body["credential"], body["client"])
            return _response(200, data={"token": token,
                "user": {key: actor[key] for key in ("id", "name", "role")},
                "expiresAt": datetime.fromtimestamp(record["expiresAt"], timezone.utc).isoformat(),
                "expiresInSeconds": max(0, record["expiresAt"] - int(time.time()))})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.post("/sso-revoke")
    async def revoke_sso_session(request: Request):
        # Only the editor's audience-bound token may be revoked here; the
        # editor cannot revoke the parent platform session or another client.
        try:
            token = _bearer(request)
            body = await _read_body(request, {"client"})
            service().revoke_scoped(token, body["client"])
            return _response(200, data={"revoked": True})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    @router.post("/sso-redeem")
    async def redeem(request: Request):
        try:
            body = await _read_body(request, {"code", "client"})
            token, actor, record = service().redeem(body["code"], body["client"])
            # The scoped token is returned to the target service backend only.
            # Browser hand-off code is consumed before any token is returned.
            return _response(200, data={"token": token,
                "user": {key: actor[key] for key in ("id", "name", "role")},
                "expiresAt": datetime.fromtimestamp(record["expiresAt"], timezone.utc).isoformat(),
                "expiresInSeconds": max(0, record["expiresAt"] - int(time.time()))})
        except SessionFailure as exc:
            return _response(exc.status, reason=exc.reason, message=exc.message)

    return router


def resolve_session_token(token: str, users: dict[str, dict], *, client: str | None = None,
                          authority: AuthSessions | None = None) -> dict:
    """Fail-closed principal lookup shared by platform route guards and S2S proxy."""
    try:
        current = authority or AuthSessions(_shared_redis_client(), lambda: users)
        actor, _, _ = current.lookup(token, client=client)
        return actor
    except SessionFailure as exc:
        raise HTTPException(exc.status, detail=exc.reason + ": " + exc.message) from None


def principal_from_request(request: Request, users: dict[str, dict], *, authority: AuthSessions | None = None) -> dict | None:
    """Resolve the one bearer token used by every protected HTTP request."""
    tokens = request.headers.getlist("authorization")
    if not tokens:
        return None
    if len(tokens) != 1:
        raise HTTPException(401, "session_token_ambiguous: 请重新登录")
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43,128})", tokens[0])
    if not match:
        raise HTTPException(401, "session_token_invalid: 请重新登录")
    token = match[1]
    services = request.headers.getlist("x-aw-service-client")
    if services:
        identities = request.headers.getlist("x-aw-user")
        if (services != ["scene-editor"] or len(identities) != 1 or request.headers.getlist("origin")):
            raise HTTPException(401, "scene_editor_session_invalid: SSO 服务会话来源无效")
        actor = resolve_session_token(token, users, client="scene-editor", authority=authority)
        if identities[0] != actor["id"]:
            raise HTTPException(401, "scene_editor_session_invalid: SSO 会话用户不匹配")
        return actor
    actor = resolve_session_token(token, users, client="platform", authority=authority)
    ids = request.headers.getlist("x-aw-user")
    if ids and ids != [actor["id"]]:
        raise HTTPException(401, "session_identity_mismatch: 请求身份与登录会话不匹配")
    return actor


class PlatformSessionMiddleware:
    """Opt-in enforcement for browser and scoped SSO calls across all APIs."""
    def __init__(self, app, users: Callable[[], dict[str, dict]], authority: AuthSessions | None = None):
        self.app, self.users, self.authority = app, users, authority

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        required = os.environ.get("AW_HIL_REQUIRE_PLATFORM_SESSION", "0").strip().lower() in ("1", "true", "yes")
        public = {"/api/v1/auth/ready", "/api/v1/auth/login", "/api/v1/auth/verify",
                  "/api/v1/auth/sso-redeem", "/api/v1/auth/sso-login",
                  "/api/v1/auth/sso-revoke", "/api/v1/auth/session", "/api/v1/auth/session/resolve",
                  "/api/v1/scene-editor/identity/verify"}
        protected = (required and scope.get("type") == "http"
                     and (path.startswith("/api/v1/") or path.startswith("/engine-api/"))
                     and path not in public)
        if not protected:
            return await self.app(scope, receive, send)
        try:
            request = Request(scope, receive=receive)
            actor = principal_from_request(request, self.users(), authority=self.authority)
            if actor is None:
                raise HTTPException(401, "session-expired: 请先登录平台")
            service_request = request.headers.getlist("x-aw-service-client") == ["scene-editor"]
            if request.method not in ("GET", "HEAD", "OPTIONS") and not service_request:
                _origin(request)
            updated = dict(scope)
            state = dict(scope.get("state") or {})
            state["platform_session_actor"] = actor
            updated["state"] = state
            return await self.app(updated, receive, send)
        except SessionFailure as exc:
            result = _response(exc.status, reason=exc.reason, message=exc.message)
            return await result(scope, receive, send)
        except HTTPException as exc:
            reason = str(exc.detail).split(":", 1)[0]
            result = _response(exc.status_code, reason=reason, message="登录状态无效或请求来源不匹配")
            return await result(scope, receive, send)
