"""Redis-backed bearer-token auth tests; no listener or real credentials."""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_auth_sessions.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import hashlib
import json
import time
import pytest
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.auth_sessions import AuthSessions, GRANT_PREFIX, SESSION_PREFIX, SESSION_TTL, create_auth_router, PlatformSessionMiddleware, SessionFailure

USER = "fixture-operator"
RAW = "r" * 43
OTHER = "t" * 43


class FakeRedis:
    def __init__(self, clock=time.time):
        self.clock, self.values, self.expires, self.available = clock, {}, {}, True
    def _check(self):
        if not self.available: raise OSError("Redis unavailable")
    def ping(self): self._check(); return True
    def set(self, key, value, *, ex=None, nx=False):
        self._check(); self._prune()
        if nx and key in self.values: return None
        self.values[key] = value
        if ex is not None: self.expires[key] = self.clock() + ex
        return True
    def get(self, key): self._check(); self._prune(); return self.values.get(key)
    def ttl(self, key):
        self._check(); self._prune()
        if key not in self.values: return -2
        return int(self.expires[key] - self.clock()) if key in self.expires else -1
    def exists(self, key): return int(self.get(key) is not None)
    def delete(self, *keys):
        self._check(); count = 0
        for key in keys:
            count += key in self.values; self.values.pop(key, None); self.expires.pop(key, None)
        return count
    def eval(self, script, numkeys, *values):
        self._check(); key, *args = values
        if "INCR" in script:
            self._prune(); count = int(self.values.get(key, "0")) + 1; self.values[key] = str(count)
            if count == 1: self.expires[key] = self.clock() + 60
            return count
        value = self.get(key)
        if value is None: return None
        expected, sep, parent = value.partition("\n")
        if not sep or expected != args[0]: return None
        self.delete(key); return parent
    def _prune(self):
        for key, expiry in list(self.expires.items()):
            if expiry <= self.clock(): self.values.pop(key, None); self.expires.pop(key, None)


def build(*, clock=time.time, run_role="operator", user_role="operator", protected=False):
    redis = FakeRedis(clock)
    users = {USER: {"id": USER, "name": "测试操作员", "role": user_role}}
    authority = AuthSessions(redis, lambda: users, clock=clock)
    app = FastAPI()
    app.include_router(create_auth_router(lambda: users, authority=authority))
    app.add_middleware(PlatformSessionMiddleware, users=lambda: users, authority=authority)
    client = TestClient(app, base_url="http://127.0.0.1")
    policy = {USER: {"sha256": hashlib.sha256(RAW.encode()).hexdigest(), "role": run_role}}
    return client, authority, redis, users, policy


def bearer(token): return {"Authorization": "Bearer " + token}
@pytest.fixture(autouse=True)
def require_header_tokens():
    with patch.dict("os.environ", AW_HIL_REQUIRE_PLATFORM_SESSION="1"):
        yield
def login(client):
    return client.post("/api/v1/auth/login", headers={"Origin": "http://127.0.0.1"},
                       json={"userId": USER, "credential": RAW})


def test_login_returns_token_and_redis_stores_15d_sha256_record_not_credential():
    client, authority, redis, _, policy = build()
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        response = login(client)
    data = response.json()["data"]
    assert response.status_code == 200 and data["expiresInSeconds"] == SESSION_TTL == 1296000
    assert isinstance(data["token"], str) and response.headers.get("set-cookie") is None
    key = authority._key(data["token"])
    assert 0 < redis.ttl(key) <= SESSION_TTL
    assert RAW not in redis.get(key)
    assert json.loads(redis.get(key))["credentialDigest"] == hashlib.sha256(RAW.encode()).hexdigest()


@pytest.mark.parametrize("route,scope", [("login", "platform"), ("sso-login", "scene-editor")])
@pytest.mark.parametrize("password", ["p", "fixture-short", "p" * 128])
def test_explicit_passwords_require_matching_policy_and_issue_full_length_sessions(route,scope,password):
    client, authority, redis, _, policy = build()
    policy[USER]["sha256"] = hashlib.sha256(password.encode()).hexdigest()
    body = {"userId": USER, "credential": password}
    if scope == "scene-editor": body["client"] = scope
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        response = client.post("/api/v1/auth/" + route, headers={"Origin": "http://127.0.0.1"}, json=body)
        assert response.status_code == 200
        token = response.json()["data"]["token"]
        assert len(token) >= 43 and token != password
        assert authority.lookup(token, client=scope)[0]["id"] == USER
        record = json.loads(redis.get(authority._key(token)))
        assert record["credentialDigest"] == hashlib.sha256(password.encode()).hexdigest()
        assert "credential" not in record
        wrong = client.post("/api/v1/auth/" + route, headers={"Origin": "http://127.0.0.1"},
                            json={**body, "credential": "wrong-fixture"})
        unknown = client.post("/api/v1/auth/" + route, headers={"Origin": "http://127.0.0.1"},
                              json={**body, "userId": "unknown-fixture"})
        assert wrong.status_code == unknown.status_code == 401


@pytest.mark.parametrize("route", ["login", "sso-login"])
def test_password_input_keeps_ascii_length_and_type_boundaries(route):
    client, _, _, _, policy = build()
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        for password in ("", "p" * 129, "has space", "\u4e2d", None, ["fixture"]):
            body = {"userId": USER, "credential": password}
            if route == "sso-login": body["client"] = "scene-editor"
            response = client.post("/api/v1/auth/" + route, headers={"Origin": "http://127.0.0.1"}, json=body)
            assert response.status_code == 400


def test_short_passwords_cannot_be_used_as_session_tokens_even_with_a_matching_redis_record():
    client, authority, redis, _, policy = build()
    @client.app.get("/api/v1/protected-fixture")
    async def protected(request: Request): return {"user": request.state.platform_session_actor["id"]}
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        token = login(client).json()["data"]["token"]
        short = "fixture-short"
        redis.set(authority._key(short), redis.get(authority._key(token)), ex=SESSION_TTL)
        assert client.post("/api/v1/auth/verify", json={"token": short}).status_code == 401
        assert client.get("/api/v1/auth/session", headers=bearer(short)).status_code == 401
        assert client.get("/api/v1/protected-fixture", headers=bearer(short)).status_code == 401
        assert client.get("/api/v1/auth/session/resolve", headers={**bearer(short), "X-AW-Service-Client": "scene-editor"}).status_code == 401
        assert client.post("/api/v1/auth/sso-redeem", json={"code": short, "client": "scene-editor"}).status_code == 401
        with pytest.raises(SessionFailure) as error: authority.lookup(short, client="platform")
        assert error.value.status == 401


def test_verify_only_accepts_token_and_returns_valid_user_or_401():
    client, _, _, _, policy = build()
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        token = login(client).json()["data"]["token"]
        assert client.post("/api/v1/auth/verify", json={}).status_code == 401
        ok = client.post("/api/v1/auth/verify", json={"token": token})
        invalid = client.post("/api/v1/auth/verify", json={"token": OTHER})
        malformed = client.post("/api/v1/auth/verify", json={"token": token, "userId": USER})
    assert ok.status_code == 200 and ok.json()["data"]["valid"] is True
    assert ok.json()["data"]["user"]["id"] == USER
    assert invalid.status_code == 401 and malformed.status_code == 400


def test_all_protected_requests_reject_missing_invalid_expired_or_redis_outage():
    now = [1000.0]
    client, authority, redis, _, policy = build(clock=lambda: now[0])
    @client.app.get("/api/v1/protected-fixture")
    async def protected(request: Request): return {"user": request.state.platform_session_actor["id"]}
    @client.app.get("/engine-api/protected-fixture")
    async def engine_protected(request: Request): return {"user": request.state.platform_session_actor["id"]}
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        token = login(client).json()["data"]["token"]
        assert client.get("/api/v1/protected-fixture").status_code == 401
        assert client.get("/api/v1/protected-fixture", headers=bearer(OTHER)).status_code == 401
        assert client.get("/api/v1/protected-fixture", headers=bearer(token)).json() == {"user": USER}
        assert client.get("/engine-api/protected-fixture").status_code == 401
        assert client.get("/engine-api/protected-fixture", headers=bearer(token)).json() == {"user": USER}
        assert client.get("/api/v1/protected-fixture", headers={"Cookie": "aw_hil_session=" + token}).status_code == 401
        assert client.delete("/api/v1/auth/session").status_code == 401
        assert client.post("/api/v1/auth/sso-revoke", json={"client": "scene-editor"}).status_code == 401
        now[0] += SESSION_TTL + 1
        assert client.post("/api/v1/auth/verify", json={"token": token}).status_code == 401
    redis.available = False
    assert client.get("/api/v1/auth/ready").status_code == 503


def test_sso_one_use_audience_scope_and_parent_logout_revocation_are_redis_enforced():
    client, authority, redis, _, policy = build()
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        parent = login(client).json()["data"]["token"]
        grant = client.post("/api/v1/auth/sso-grants", headers={**bearer(parent), "Origin": "http://127.0.0.1"},
                            json={"client": "scene-editor"})
        assert grant.status_code == 200
        code = grant.json()["data"]["code"]
        assert 0 < redis.ttl(GRANT_PREFIX + hashlib.sha256(code.encode()).hexdigest()) <= 60
        child = client.post("/api/v1/auth/sso-redeem", json={"code": code, "client": "scene-editor"})
        assert child.status_code == 200
        token = child.json()["data"]["token"]
        assert authority.lookup(token, client="scene-editor")[0]["id"] == USER
        resolver = client.get("/api/v1/auth/session/resolve", headers={**bearer(token), "X-AW-Service-Client": "scene-editor"})
        assert resolver.status_code == 200 and resolver.json()["data"]["user"]["id"] == USER
        assert client.get("/api/v1/auth/session/resolve", headers={"X-AW-Service-Client": "scene-editor"}).status_code == 401
        assert client.post("/api/v1/auth/sso-redeem", json={"code": code, "client": "scene-editor"}).status_code == 401
        assert client.delete("/api/v1/auth/session", headers={**bearer(parent), "Origin": "http://127.0.0.1"}).status_code == 200
        assert client.post("/api/v1/auth/verify", json={"token": parent}).status_code == 401
        with pytest.raises(SessionFailure) as error:
            authority.lookup(token, client="scene-editor")
        assert error.value.status == 401


def test_direct_sso_login_returns_child_token_and_revoke_uses_bearer():
    client, authority, _, _, policy = build(user_role="admin")
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        response = client.post("/api/v1/auth/sso-login", json={"userId": USER, "credential": RAW, "client": "scene-editor"})
        token = response.json()["data"]["token"]
        revoked = client.post("/api/v1/auth/sso-revoke", headers=bearer(token), json={"client": "scene-editor"})
    assert response.status_code == 200 and response.headers.get("set-cookie") is None
    assert response.json()["data"]["user"]["role"] == "operator"
    assert revoked.status_code == 200
    with pytest.raises(SessionFailure): authority.lookup(token, client="scene-editor")


def test_rotated_credentials_and_role_downgrades_apply_to_existing_token():
    client, authority, _, users, policy = build()
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        token = login(client).json()["data"]["token"]
        users[USER]["role"] = "viewer"
        assert authority.lookup(token, client="platform")[0]["role"] == "viewer"
        policy[USER]["sha256"] = hashlib.sha256(OTHER.encode()).hexdigest()
        with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
            assert client.post("/api/v1/auth/verify", json={"token": token}).status_code == 401


def test_login_validates_existing_credentials_source_and_rate_limit():
    client, _, _, _, policy = build()
    with patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=json.dumps(policy)):
        bad = client.post("/api/v1/auth/login", headers={"Origin": "http://127.0.0.1"}, json={"userId": USER, "credential": OTHER})
        cross = client.post("/api/v1/auth/login", headers={"Origin": "http://attacker.invalid"}, json={"userId": USER, "credential": RAW})
        for _ in range(10): client.post("/api/v1/auth/login", headers={"Origin": "http://127.0.0.1"}, json={"userId": USER, "credential": OTHER})
        limited = client.post("/api/v1/auth/login", headers={"Origin": "http://127.0.0.1"}, json={"userId": USER, "credential": RAW})
    assert bad.status_code == 401 and cross.status_code == 403 and limited.status_code == 429
    assert RAW not in bad.text and RAW not in cross.text
