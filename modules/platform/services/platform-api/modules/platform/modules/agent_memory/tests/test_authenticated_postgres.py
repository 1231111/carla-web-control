"""Existing bearer authentication through the assembled platform router to real PG."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from . import bootstrap  # noqa: F401 -- no platform composition root
from . import test_postgres as postgres_fixture

from fastapi import FastAPI, Query, Request
from fastapi.responses import Response
from fastapi.testclient import TestClient

from app import models
from modules.platform.api.router import build_router
from modules.platform.modules.system.domain.auth_sessions import AuthSessions, principal_from_request


class SessionRedis:
    """Redis session-store fixture; credential and principal logic stays real."""

    def __init__(self):
        self.values, self.expires = {}, {}
        self.available = True

    def _check(self):
        if not self.available:
            raise OSError("session store unavailable")
        for key, expiry in list(self.expires.items()):
            if expiry <= time.time():
                self.values.pop(key, None)
                self.expires.pop(key, None)

    def set(self, key, value, *, ex=None, nx=False):
        self._check()
        if nx and key in self.values:
            return None
        self.values[key] = value
        if ex is not None:
            self.expires[key] = time.time() + ex
        return True

    def get(self, key):
        self._check()
        return self.values.get(key)

    def ttl(self, key):
        self._check()
        return int(self.expires[key] - time.time()) if key in self.values else -2

    def exists(self, key):
        return int(self.get(key) is not None)


def _check_isolated_platform_host():
    """Subprocess-only check: real host middleware, no simulator lifecycle."""
    private = Path(sys.argv[2]).resolve()
    socketpair_code = getattr(getattr(socket, "_fallback_socketpair", None), "__code__", None)

    def require_private(path):
        if not isinstance(path, int) and not Path(path).resolve().is_relative_to(private):
            raise AssertionError("Host test attempted a write outside its temporary directory")

    def boundary(event, arguments):
        if event == "open" and arguments[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            require_private(arguments[0])
        elif event in {"os.mkdir", "os.remove", "os.rmdir", "sqlite3.connect"}:
            require_private(arguments[0])
        elif event == "os.rename":
            require_private(arguments[0])
            require_private(arguments[1])
        elif event == "socket.connect":
            caller = sys._getframe(1)
            # Windows asyncio uses the stdlib's private loopback socketpair.
            # Permit only that exact code object and its own bound listener.
            if (socketpair_code is not None and caller.f_code is socketpair_code
                    and arguments[1][0] in {"127.0.0.1", "::1"}
                    and arguments[1][:2] == caller.f_locals["lsock"].getsockname()[:2]):
                return
            raise AssertionError("Host test must not contact an external service")
        elif event in {"subprocess.Popen", "os.system", "os.posix_spawn"}:
            raise AssertionError("Host test must not contact or launch an external service")

    # Native libpq connections use only the explicitly guarded test DSN. Python
    # networking, subprocesses and writes outside the temporary root are denied.
    sys.addaudithook(boundary)
    from app import main
    from modules.platform.modules.system.domain import auth_sessions

    identities = ["memory-host-" + uuid4().hex for _ in range(2)]
    proofs = {identity: "fixture-host-proof-" + uuid4().hex for identity in identities}
    main.users.clear()
    main.users.update({identity: {"id": identity, "name": "Host fixture", "role": role}
                       for identity, role in zip(identities, ("operator", "admin"))})
    os.environ["AW_HIL_RUN_IDENTITIES"] = json.dumps({identity: {
        "sha256": hashlib.sha256(proof.encode()).hexdigest(), "role": "operator"}
        for identity, proof in proofs.items()})
    redis = SessionRedis()
    authority = AuthSessions(redis, lambda: main.users)
    tokens = {identity: authority.login(identity, proof)[0] for identity, proof in proofs.items()}
    client = TestClient(main.app, base_url="http://127.0.0.1")

    def request(method, path, body=None, *, identity=identities[0], status=200):
        headers = {"Authorization": "Bearer " + tokens[identity], "Origin": "http://127.0.0.1",
                   "Idempotency-Key": "host-test-" + uuid4().hex}
        result = client.request(method, "/api/v1/agent" + path, headers=headers, json=body)
        assert result.status_code == status, (method, path, result.status_code)
        return result.json().get("data")

    try:
        with patch.object(auth_sessions, "_shared_redis_client", return_value=redis):
            assert client.get("/api/v1/agent/sessions").status_code == 401
            session = request("POST", "/sessions", {"title": "Real host session"})
            task = request("POST", "/sessions/" + session["id"] + "/tasks", {"title": "Real host task"})
            memory = request("POST", "/memories", {"scope": "task", "sessionId": session["id"],
                "taskId": task["id"], "kind": "working", "content": "host fixture constraint", "status": "active"})
            context = request("POST", "/contexts", {"sessionId": session["id"], "taskId": task["id"]})
            assert memory["content"] in context["content"]
            request("GET", "/memories/" + memory["id"], identity=identities[1], status=404)
            request("GET", "/contexts/" + context["id"], identity=identities[1], status=404)
            updated = request("PATCH", "/memories/" + memory["id"], {
                "expectedRevision": memory["revision"], "content": "updated host fixture constraint"})
            assert request("GET", "/memories/" + memory["id"])["content"] == updated["content"]
            request("GET", "/contexts/" + context["id"], status=412)
            request("DELETE", "/memories/" + memory["id"], {"expectedRevision": updated["revision"]})
            request("GET", "/memories/" + memory["id"], status=404)
    finally:
        client.close()
        main.algorithm_catalog.repository.close()
    print("isolated-platform-host-memory-ok")


class AuthenticatedPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse the isolated-DSN/role guard and explicit migration setup, without
        # inheriting or importing another TestCase into discovery's globals.
        postgres_fixture.PostgresMemoryTests.setUpClass.__func__(cls)

    def setUp(self):
        prefix = "memory-auth-" + uuid4().hex
        self.owner, self.administrator = prefix + "-a", prefix + "-b"
        self.users = {
            self.owner: {"id": self.owner, "name": "Owner", "role": "operator"},
            self.administrator: {"id": self.administrator, "name": "Administrator", "role": "admin"},
        }
        # Synthetic credentials exercise the existing verifier; no new password
        # implementation or real platform credential is introduced here.
        credentials = {self.owner: "fixture-owner-proof", self.administrator: "fixture-admin-proof"}
        self.policy = {identity: {"sha256": hashlib.sha256(proof.encode()).hexdigest(), "role": "operator"}
                       for identity, proof in credentials.items()}
        settings = patch.dict(os.environ, {
            "AW_HIL_RUN_IDENTITIES": json.dumps(self.policy),
            "AW_HIL_MEMORY_DSN_FILE": os.environ["AW_HIL_MEMORY_TEST_DSN_FILE"],
        })
        settings.start()
        self.addCleanup(settings.stop)
        self.redis = SessionRedis()
        authority = AuthSessions(self.redis, lambda: self.users)
        self.tokens = {identity: authority.login(identity, proof)[0]
                       for identity, proof in credentials.items()}
        # Use the real platform router and its lazy environment-backed memory
        # store. Existing contract exports suffice; app.main and business stores
        # are not imported or opened by this composition fixture.
        runtime = SimpleNamespace(
            **{name: value for name, value in vars(models).items() if isinstance(value, type)},
            Query=Query, Request=Request, Response=Response, users=self.users, projects={},
            ok=lambda data: {"code": 0, "data": data},
            principal_from_request=lambda request, users:
                principal_from_request(request, users, authority=authority))
        app = FastAPI()
        app.include_router(build_router(runtime))
        self.client = self.enterContext(TestClient(app))

    def headers(self, identity=None, *, write=False):
        result = {"Authorization": "Bearer " + self.tokens[identity or self.owner]}
        if write:
            result["Idempotency-Key"] = "auth-test-" + uuid4().hex
        return result

    def post(self, path, body):
        response = self.client.post("/api/v1/agent" + path, json=body, headers=self.headers(write=True))
        self.assertEqual(response.status_code, 200)
        return response.json()["data"]

    def test_environment_backed_memory_routes_coexist_with_existing_platform_routes(self):
        projects = self.client.get("/api/v1/projects", headers=self.headers())
        self.assertEqual(projects.status_code, 200)
        self.assertEqual(projects.json()["data"], {"projects": []})
        session = self.post("/sessions", {"title": "Assembled platform session"})
        listed = self.client.get("/api/v1/agent/sessions?limit=5&offset=0", headers=self.headers())
        self.assertEqual(listed.status_code, 200)
        self.assertIn(session["id"], [row["id"] for row in listed.json()["data"]["sessions"]])
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/api/v1/scenarios", paths)
        self.assertIn("/api/v1/agent/contexts", paths)

    def test_real_platform_host_session_middleware_and_postgres_in_isolated_subprocess(self):
        environment = {name: value for name, value in os.environ.items()
                       if not name.startswith(("AW_HIL_", "AISTAR_", "AW_CLOUD_", "PG"))}
        with TemporaryDirectory(prefix="aw-memory-host-") as directory:
            private = Path(directory).resolve()
            for name in ("MANAGEMENT", "SCENARIO", "REPLAY", "EVALUATION", "DATA_CENTER",
                         "ACTOR_ASSET", "MODEL_STUDIO", "ALGORITHM_CENTER", "RUN"):
                environment["AW_HIL_" + name + "_DIR"] = str(private / name.lower())
            environment.update({
                "AW_HIL_ALGORITHM_PACKAGES": str(private / "algorithm-packages"),
                "AW_HIL_MEMORY_DSN_FILE": os.environ["AW_HIL_MEMORY_TEST_DSN_FILE"],
                "AW_HIL_REQUIRE_PLATFORM_SESSION": "1",
                "AW_HIL_CARLA_GATEWAY_URL": "http://127.0.0.1:1",
            })
            code = ("import sys; sys.path.insert(0,sys.argv[1]); "
                    "from modules.platform.modules.agent_memory.tests.test_authenticated_postgres "
                    "import _check_isolated_platform_host; _check_isolated_platform_host()")
            result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(bootstrap.SERVICE), str(private)],
                                    cwd=private, env=environment, capture_output=True,
                                    text=True, encoding="utf8", errors="replace", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("isolated-platform-host-memory-ok", result.stdout)

    def test_real_bearer_identity_scopes_memory_search_and_context(self):
        session = self.post("/sessions", {"title": "Authenticated session"})
        task = self.post("/sessions/" + session["id"] + "/tasks", {"title": "Private task"})
        memory = self.post("/memories", {"scope": "task", "sessionId": session["id"],
            "taskId": task["id"], "kind": "working", "content": "本任务已确认约束", "status": "active"})
        search = self.client.post("/api/v1/agent/memories/search", headers=self.headers(),
            json={"scope": "task", "sessionId": session["id"], "taskId": task["id"], "query": "本任务"})
        self.assertEqual(search.status_code, 200)
        self.assertEqual([item["id"] for item in search.json()["data"]["memories"]], [memory["id"]])
        context = self.post("/contexts", {"sessionId": session["id"], "taskId": task["id"]})
        self.assertIn(memory["content"], context["content"])
        for route in ("/memories/" + memory["id"], "/contexts/" + context["id"],
                      "/sessions/" + session["id"]):
            self.assertEqual(self.client.get("/api/v1/agent" + route,
                headers=self.headers(self.administrator)).status_code, 404)
        denied_search = self.client.post("/api/v1/agent/memories/search",
            headers=self.headers(self.administrator), json={"scope": "task", "sessionId": session["id"], "taskId": task["id"]})
        self.assertEqual(denied_search.status_code, 404)
        own = self.client.get("/api/v1/agent/memories/" + memory["id"], headers=self.headers())
        self.assertEqual(own.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/agent/sessions").status_code, 401)
        mismatched = {**self.headers(), "X-AW-User": self.administrator}
        self.assertEqual(self.client.get("/api/v1/agent/sessions", headers=mismatched).status_code, 401)

    def test_current_role_revocation_and_unavailable_session_store_fail_closed(self):
        session = self.post("/sessions", {"title": "Before role change"})
        self.users[self.owner]["role"] = "viewer"
        denied = self.client.post("/api/v1/agent/sessions/" + session["id"] + "/tasks",
            headers=self.headers(write=True), json={"title": "Must not create"})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.client.get("/api/v1/agent/sessions", headers=self.headers()).status_code, 200)
        original_policy = self.policy.pop(self.owner)
        os.environ["AW_HIL_RUN_IDENTITIES"] = json.dumps(self.policy)
        self.assertEqual(self.client.get("/api/v1/agent/sessions", headers=self.headers()).status_code, 401)
        self.policy[self.owner] = original_policy
        os.environ["AW_HIL_RUN_IDENTITIES"] = json.dumps(self.policy)
        self.redis.available = False
        self.assertEqual(self.client.get("/api/v1/agent/sessions", headers=self.headers()).status_code, 503)


if __name__ == "__main__":
    unittest.main()
