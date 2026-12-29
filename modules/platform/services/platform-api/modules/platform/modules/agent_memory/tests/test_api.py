"""HTTP boundary tests without the platform composition root or business data."""
from __future__ import annotations

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import asyncio
import json
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SERVICE_ROOT = next(path for path in Path(__file__).resolve().parents
                    if (path / "app/main.py").is_file())
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from modules.platform.modules.agent_memory.api.router import MAX_BODY_BYTES, build_router
from modules.platform.modules.agent_memory.domain.errors import MemoryError
from modules.platform.modules.agent_memory.domain.diagnostics import request_operation, request_trace
from modules.platform.modules.agent_memory.application.service import MemoryService
from modules.platform.modules.agent_memory.infrastructure.postgres import PostgresStore


IDENTITY = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
ACTOR = {"id": "operator-a", "name": "Operator", "role": "operator", "client": "platform"}


class StubService:
    """Keep the HTTP assertion independent from repository implementation."""

    def __init__(self):
        self.calls = []
        self.failure = None

    def __getattr__(self, method):
        def call(*args, **kwargs):
            self.calls.append((method, args, kwargs, threading.get_ident()))
            if self.failure:
                raise self.failure
            return {"method": method}
        return call


class MemoryApiTests(unittest.TestCase):
    def setUp(self):
        self.actor = dict(ACTOR)
        self.auth_error = None
        self.auth_calls = []
        self.http_threads = set()
        self.service = StubService()

        def principal(request, users):
            self.auth_calls.append(threading.get_ident())
            if self.auth_error:
                raise self.auth_error
            return self.actor

        runtime = SimpleNamespace(principal_from_request=principal, users={})
        app = FastAPI()
        @app.middleware("http")
        async def capture_loop_thread(request, call_next):
            self.http_threads.add(threading.get_ident())
            return await call_next(request)
        app.include_router(build_router(runtime, self.service))
        self.client = TestClient(app, raise_server_exceptions=True)

    def tearDown(self):
        self.client.close()

    def mutate(self, method, path, value, **kwargs):
        return self.client.request(method, "/api/v1/agent" + path, json=value,
                                   headers={"Idempotency-Key": "fixture:operation", **kwargs})

    def test_anonymous_never_reaches_service_even_for_invalid_body(self):
        self.actor = None
        response = self.client.post("/api/v1/agent/sessions", content=b"invalid")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["reason"], "agent_auth_required")
        self.assertEqual(self.service.calls, [])

    def test_identity_failure_does_not_use_cached_or_default_admin(self):
        self.auth_error = HTTPException(503, "identity unavailable")
        response = self.client.get("/api/v1/agent/sessions")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.service.calls, [])

    def test_scene_editor_audience_is_not_a_platform_agent_identity(self):
        self.actor["client"] = "scene-editor"
        response = self.client.get("/api/v1/agent/sessions")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.service.calls, [])

    def test_viewer_can_search_but_cannot_mutate_or_build_stored_context(self):
        self.actor["role"] = "viewer"
        response = self.client.post("/api/v1/agent/memories/search", json={"scope": "user"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.service.calls[-1][0], "search")
        count = len(self.service.calls)
        for path, value in (("/sessions", {"title": "t"}),
                            ("/contexts", {"sessionId": IDENTITY})):
            self.assertEqual(self.mutate("POST", path, value).status_code, 403)
        self.assertEqual(len(self.service.calls), count)

    def test_administrator_is_passed_as_actor_without_owner_override(self):
        self.actor.update(id="admin", role="admin")
        response = self.client.get("/api/v1/agent/memories/" + OTHER)
        self.assertEqual(response.status_code, 200)
        _, args, _, _ = self.service.calls[-1]
        self.assertEqual(args[0]["id"], "admin")
        self.assertEqual(args[1], OTHER)
        denied = self.mutate("POST", "/memories", {"scope": "user", "kind": "semantic",
            "content": "x", "ownerUserId": "victim"})
        self.assertEqual(denied.status_code, 422)

    def test_mutation_requires_one_valid_idempotency_key(self):
        for headers in ({}, {"Idempotency-Key": "has space"},
                        [("Idempotency-Key", "one"), ("Idempotency-Key", "two")]):
            response = self.client.post("/api/v1/agent/sessions", json={"title": "t"}, headers=headers)
            self.assertEqual(response.status_code, 428)
        self.assertEqual(self.service.calls, [])

    def test_valid_creation_uses_threadpool_and_no_store_access_on_main_thread(self):
        thread = threading.get_ident()
        response = self.mutate("POST", "/sessions", {"title": "会话"})
        self.assertEqual(response.status_code, 200)
        method, args, kwargs, called_thread = self.service.calls[-1]
        self.assertEqual((method, args[1], args[2], kwargs),
                         ("create_session", {"title": "会话"}, "fixture:operation", {}))
        self.assertNotEqual(called_thread, thread)
        self.assertNotIn(called_thread, self.http_threads)
        self.assertTrue(all(value not in self.http_threads for value in self.auth_calls))
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertTrue(response.json()["traceId"])

    def test_path_ids_must_be_canonical_uuid(self):
        for value in ("wrong", IDENTITY.upper().replace("1", "A", 1), "0" * 32):
            response = self.client.get("/api/v1/agent/memories/" + value)
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.service.calls, [])

    def test_pagination_rejects_unknown_duplicate_and_out_of_bounds_values(self):
        for query in ("limit=0", "limit=101", "offset=10001", "offset=-1", "limit=1&limit=2",
                      "ownerId=victim", "limit=1.0", "limit=true"):
            response = self.client.get("/api/v1/agent/sessions?" + query)
            self.assertEqual(response.status_code, 422, query)
        response = self.client.get("/api/v1/agent/sessions?limit=3&offset=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.service.calls[-1][2], {"limit": 3, "offset": 2})

    def test_session_operations_can_be_paged_after_bounded_recovery(self):
        response = self.client.get("/api/v1/agent/sessions/" + IDENTITY + "/operations?limit=10&offset=100")
        self.assertEqual(response.status_code, 200)
        method, args, kwargs, _ = self.service.calls[-1]
        self.assertEqual(method, "list_operations")
        self.assertEqual(args, (self.actor, IDENTITY))
        self.assertEqual(kwargs, {"limit": 10, "offset": 100})
        count = len(self.service.calls)
        response = self.client.get("/api/v1/agent/sessions/" + IDENTITY + "/operations?offset=-1")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(len(self.service.calls), count)

    def test_json_body_rejects_duplicate_nonfinite_unknown_and_wrong_type(self):
        for body in ('{"title":"one","title":"two"}', '{"title":NaN}', '[]',
                     '{"title":true}', '{"title":"t","unexpected":1}'):
            response = self.client.post("/api/v1/agent/sessions", content=body,
                headers={"Idempotency-Key": "fixture", "Content-Type": "application/json"})
            self.assertEqual(response.status_code, 422, body)
        self.assertEqual(self.service.calls, [])

    def test_json_request_is_bounded_and_uncompressed(self):
        response = self.client.post("/api/v1/agent/sessions", content="x" * (MAX_BODY_BYTES + 1),
            headers={"Idempotency-Key": "fixture", "Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)
        response = self.mutate("POST", "/sessions", {"title": "t"}, **{"Content-Encoding": "gzip"})
        self.assertEqual(response.status_code, 415)
        response = self.client.post("/api/v1/agent/sessions", content="{}",
            headers={"Idempotency-Key": "fixture", "Content-Type": "text/plain"})
        self.assertEqual(response.status_code, 415)
        self.assertEqual(self.service.calls, [])

    def test_revision_is_required_and_typed_for_update_and_delete(self):
        for value in ({"content": "x"}, {"content": "x", "expectedRevision": True}):
            self.assertEqual(self.mutate("PATCH", "/memories/" + IDENTITY, value).status_code, 422)
        response = self.mutate("DELETE", "/memories/" + IDENTITY, {"expectedRevision": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.service.calls[-1][0], "forget_memory")

    def test_all_mutation_routes_forward_actor_identity_contract_and_stable_key(self):
        cases = [
            ("POST", "/sessions/" + IDENTITY + "/tasks", {"title": "task"}, "create_task"),
            ("POST", "/memories", {"scope": "user", "kind": "semantic", "content": "fact"}, "create_memory"),
            ("POST", "/memories/" + IDENTITY + "/confirm", {"expectedRevision": 1}, "confirm_memory"),
            ("POST", "/conflicts/" + IDENTITY + "/resolve", {"expectedRevision": 1, "choice": "current"}, "resolve_conflict"),
            ("POST", "/contexts", {"sessionId": IDENTITY}, "build_context"),
            ("PUT", "/tasks/" + IDENTITY + "/checkpoint",
             {"expectedRevision": 0, "eventCursor": 0, "state": {}}, "put_checkpoint"),
            ("POST", "/operations", {"sessionId": IDENTITY, "tool": "read-scene",
             "payloadHash": "a" * 64, "contextId": OTHER}, "prepare_operation"),
            ("POST", "/operations/" + IDENTITY + "/dispatch", {"expectedRevision": 1}, "dispatch_operation"),
            ("POST", "/operations/" + IDENTITY + "/outcome",
             {"expectedRevision": 1, "outcome": "unknown", "receipt": {}}, "finish_operation"),
        ]
        for method, path, body, expected in cases:
            with self.subTest(method=method, path=path):
                response = self.mutate(method, path, body)
                self.assertEqual(response.status_code, 200, response.text)
                actual, args, kwargs, _ = self.service.calls[-1]
                self.assertEqual(actual, expected)
                self.assertEqual(args[0], self.actor)
                self.assertEqual(args[-2:], (body, "fixture:operation"))
                self.assertEqual(kwargs, {})

    def test_update_preserves_difference_between_missing_expiry_and_explicit_null(self):
        for expiry in ({}, {"expiresAt": None}):
            response = self.mutate("PATCH", "/memories/" + IDENTITY,
                                   {"expectedRevision": 1, "content": "x", **expiry})
            self.assertEqual(response.status_code, 200)
            body = self.service.calls[-1][1][2]
            self.assertEqual("expiresAt" in body, "expiresAt" in expiry)

    def test_expected_domain_failure_is_stable_and_store_error_is_redacted(self):
        self.service.failure = MemoryError(409, "revision_conflict", "版本已变化")
        response = self.client.get("/api/v1/agent/memories/" + IDENTITY)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["reason"], "revision_conflict")
        self.service.failure = OSError("postgresql://private-host/secret")
        response = self.client.get("/api/v1/agent/memories/" + IDENTITY)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private-host", response.text)
        self.assertNotIn("secret", response.text)

    def test_conflict_identifier_is_returned_for_explicit_resolution(self):
        error = MemoryError(409, "revision_conflict", "版本已变化")
        error.details = {"conflictId": IDENTITY}
        self.service.failure = error
        response = self.client.get("/api/v1/agent/memories/" + OTHER)
        self.assertEqual(response.json()["data"], {"conflictId": IDENTITY})

    def test_recovery_accepts_only_empty_body_and_stable_key(self):
        response = self.client.post("/api/v1/agent/sessions/" + IDENTITY + "/recover",
                                    headers={"Idempotency-Key": "recover"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.service.calls[-1][1], (self.actor, IDENTITY, "recover"))
        response = self.mutate("POST", "/sessions/" + IDENTITY + "/recover", {"force": True})
        self.assertEqual(response.status_code, 422)

    def test_default_service_is_lazy_and_configuration_failure_does_not_break_routes(self):
        runtime = SimpleNamespace(principal_from_request=lambda *_: dict(ACTOR), users={})
        with patch("modules.platform.modules.agent_memory.api.router.MemoryService.from_environment",
                   side_effect=MemoryError(503, "memory_not_configured", "未配置")) as factory:
            app = FastAPI()
            app.include_router(build_router(runtime))
            factory.assert_not_called()
            with TestClient(app) as client:
                response = client.get("/api/v1/agent/sessions")
            self.assertEqual(response.status_code, 503)
            factory.assert_called_once()

    def test_openapi_documents_memory_and_nested_source_contracts(self):
        paths = self.client.app.openapi()["paths"]
        operation = paths["/api/v1/agent/memories"]["post"]
        self.assertTrue(operation["requestBody"]["required"])
        schema = operation["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(set(schema["required"]), {"scope", "kind", "content"})
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["scope"]["enum"], ["user", "session", "task"])
        source = schema["properties"]["sourceRefs"]["items"]
        self.assertEqual(set(source["required"]), {"entityType", "entityId"})
        self.assertFalse(source["additionalProperties"])
        self.assertIn("run", source["properties"]["entityType"]["enum"])
        self.assertEqual(source["properties"]["sha256"]["anyOf"][0]["pattern"], "^[0-9a-f]{64}$")
        expiry = schema["properties"]["expiresAt"]["anyOf"]
        self.assertIn({"format": "date-time", "type": "string"}, expiry)
        self.assertIn({"type": "null"}, expiry)
        self.assertEqual(self.service.calls, [])
        self.assertEqual(self.auth_calls, [])

    def test_openapi_documents_all_body_routes_and_write_idempotency(self):
        paths = self.client.app.openapi()["paths"]
        body_methods = {"post", "put", "patch", "delete"}
        documented = []
        for path, operations in paths.items():
            for method, operation in operations.items():
                if method not in body_methods:
                    continue
                with self.subTest(path=path, method=method):
                    body = operation["requestBody"]
                    documented.append((path, method))
                    schema = body["content"]["application/json"]["schema"]
                    self.assertEqual(schema["type"], "object")
                    self.assertFalse(schema["additionalProperties"])
                    headers = [item for item in operation.get("parameters", [])
                               if item["in"] == "header" and item["name"] == "Idempotency-Key"]
                    if path.endswith("/memories/search"):
                        self.assertEqual(headers, [])
                    else:
                        self.assertEqual(len(headers), 1)
                        self.assertTrue(headers[0]["required"])
                        self.assertEqual(headers[0]["schema"]["maxLength"], 128)
                    self.assertEqual(body["required"], not path.endswith("/recover"))
        self.assertEqual(len(documented), 14)
        recover = paths["/api/v1/agent/sessions/{session_id}/recover"]["post"]["requestBody"]
        self.assertEqual(recover["content"]["application/json"]["schema"]["properties"], {})

    def test_openapi_body_definitions_have_no_unresolved_local_references(self):
        def check(value):
            if isinstance(value, dict):
                self.assertNotIn("$defs", value)
                self.assertNotIn("$ref", value)
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)
        for path, operations in self.client.app.openapi()["paths"].items():
            for method, operation in operations.items():
                if "requestBody" in operation:
                    with self.subTest(path=path, method=method):
                        check(operation["requestBody"])

    def test_openapi_documents_existing_pagination_on_all_list_routes(self):
        paths = self.client.app.openapi()["paths"]
        routes = ("/sessions", "/sessions/{session_id}/tasks", "/sessions/{session_id}/operations")
        for route in routes:
            with self.subTest(route=route):
                parameters = paths["/api/v1/agent" + route]["get"]["parameters"]
                query = {item["name"]: item for item in parameters if item["in"] == "query"}
                self.assertEqual(set(query), {"limit", "offset"})
                for name, default, minimum, maximum in (("limit", 50, 1, 100), ("offset", 0, 0, 10000)):
                    self.assertFalse(query[name]["required"])
                    schema = query[name]["schema"]
                    self.assertEqual(schema["type"], "integer")
                    self.assertEqual((schema["default"], schema["minimum"], schema["maximum"]),
                                     (default, minimum, maximum))

    def test_invalid_pagination_is_not_parsed_before_authentication(self):
        self.actor = None
        response = self.client.get("/api/v1/agent/sessions?limit=not-an-integer")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.service.calls, [])

    def test_request_diagnostics_restore_outer_context_on_success_and_failure(self):
        runtime = SimpleNamespace(principal_from_request=lambda *_: self.actor, users={})
        router = build_router(runtime, self.service)
        endpoint = next(route.endpoint for route in router.routes
                        if getattr(route, "path", None) == "/api/v1/agent/sessions" and "GET" in route.methods)

        async def invoke():
            trace_token = request_trace.set("outer-trace")
            operation_token = request_operation.set("outer-operation")
            try:
                for failure in (None, MemoryError(409, "revision_conflict", "版本已变化"), OSError("private detail")):
                    self.service.failure = failure
                    response = await endpoint(Request({"type": "http", "method": "GET", "headers": [],
                        "path": "/api/v1/agent/sessions", "query_string": b""}))
                    self.assertNotEqual(json.loads(response.body)["traceId"], "outer-trace")
                    self.assertEqual(request_trace.get(), "outer-trace")
                    self.assertEqual(request_operation.get(), "outer-operation")
            finally:
                request_operation.reset(operation_token)
                request_trace.reset(trace_token)

        asyncio.run(invoke())

    def test_concurrent_database_errors_correlate_to_response_without_sensitive_details(self):
        from psycopg.errors import SerializationFailure

        store = PostgresStore("host=localhost dbname=memory_test")
        self.service.list_sessions = MemoryService(store).list_sessions
        barrier = threading.Barrier(2)
        marker = "private-query-and-parameter-must-not-be-logged"

        def fail_connect():
            barrier.wait(timeout=5)
            raise SerializationFailure(marker)

        with patch.object(store, "_connect", side_effect=fail_connect), \
                self.assertLogs("agent_memory.postgres", level="ERROR") as captured, \
                ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(lambda _: self.client.get("/api/v1/agent/sessions"), range(2)))
        traces = {response.json()["traceId"] for response in responses}
        self.assertEqual(len(traces), 2)
        logs = [json.loads(record.getMessage()) for record in captured.records]
        self.assertEqual({item["traceId"] for item in logs}, traces)
        for response in responses:
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["reason"], "memory_store_unavailable")
            self.assertNotIn(marker, response.text)
        for record, item in zip(captured.records, logs):
            self.assertEqual(set(item), {"event", "traceId", "operation", "exceptionType", "sqlstate"})
            self.assertEqual(item["operation"], "list_sessions")
            self.assertEqual(item["exceptionType"], "SerializationFailure")
            self.assertEqual(item["sqlstate"], "40001")
            self.assertIsNone(record.exc_info)
            self.assertNotIn(marker, record.getMessage())
            self.assertNotIn(ACTOR["id"], record.getMessage())


if __name__ == "__main__":
    unittest.main()
