"""Characterize the existing draft-only modeling binding without live stores."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from modules.platform.modules.resource_library.api.ports import modeling_binding


class MemoryStore:
    def __init__(self):
        self.saved = []
        self.fail = False

    def save(self, kind, row):
        if self.fail:
            raise OSError("isolated write failure")
        self.saved.append((kind, deepcopy(row)))


class ModelingCandidateBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.task = {"id": "task-1", "projectId": "project-1", "status": "draft", "updatedAt": "old",
                     "runIds": [], "frozenInputs": {"algorithmHash": "old-algorithm"}}
        self.version = {"id": "version-1", "snapshot": {"fixture": "immutable-scene"}}
        self.store = MemoryStore()
        self.runtime = SimpleNamespace(
            users={}, test_tasks={"task-1": self.task}, management_store=self.store,
            _task_derived_status=lambda row: row["status"],
            _resolve_scenario_version=lambda version: ({"projectId": "project-1"}, self.version),
            _freeze_task_inputs=lambda row: {"task": {"id": row["id"]}},
            _now=lambda: "new", _audit=lambda *args, **kwargs: None,
            _task_view=deepcopy, ok=lambda row: {"code": 0, "data": row})
        self.body = {"scenarioVersionId": "version-1", "expectedUpdatedAt": "old", "assetId": "asset-1",
                     "assetVersion": 1, "expectedSceneHash": modeling_binding.content_hash(self.version["snapshot"]),
                     "operationId": "operation-1"}
        self.actor = {"id": "operator", "role": "operator"}
        self.app = FastAPI()
        self.app.include_router(modeling_binding.create_modeling_binding_router(lambda: self.runtime))
        self.auth = patch.object(modeling_binding, "authenticate", side_effect=lambda *args: self.actor)
        self.document = patch.object(modeling_binding, "read_document", return_value=SimpleNamespace(
            actors=[SimpleNamespace(assetId="asset-1", assetVersion=1)]))
        self.auth.start()
        self.document.start()
        self.addCleanup(self.auth.stop)
        self.addCleanup(self.document.stop)

    def request(self, body=None):
        async def call():
            async with AsyncClient(transport=ASGITransport(app=self.app), base_url="http://isolated") as client:
                return await client.post("/api/v1/test-tasks/task-1/modeling-binding", json=body or self.body)
        return asyncio.run(call())

    def test_binding_persists_first_preserves_algorithm_hash_and_replay_is_idempotent(self):
        response = self.request()
        self.assertEqual(200, response.status_code)
        row = response.json()["data"]
        self.assertFalse(row["modelingCandidateBinding"]["executable"])
        self.assertEqual("old-algorithm", row["frozenInputs"]["algorithmHash"])
        self.assertEqual("version-1", row["scenarioVersionId"])
        self.assertEqual(1, len(self.store.saved))
        self.assertEqual(200, self.request().status_code)
        self.assertEqual(1, len(self.store.saved))

    def test_existing_run_stale_revision_or_other_scene_never_writes(self):
        for changes in ({"runIds": ["old-run"]}, {"updatedAt": "changed"}, {"status": "submitted"}):
            with self.subTest(changes=changes):
                saved = deepcopy(self.task)
                self.task.update(changes)
                self.assertEqual(409, self.request().status_code)
                self.task.clear()
                self.task.update(saved)
        self.assertEqual([], self.store.saved)

    def test_unknown_store_result_keeps_original_in_memory_and_does_not_retry(self):
        before = deepcopy(self.task)
        self.store.fail = True
        response = self.request()
        self.assertEqual(503, response.status_code)
        self.assertTrue(response.json()["outcomeUnknown"])
        self.assertEqual(before, self.runtime.test_tasks["task-1"])

    def test_viewer_and_changed_operation_are_rejected(self):
        self.actor = {"id": "viewer", "role": "viewer"}
        self.assertEqual(403, self.request().status_code)
        self.actor = {"id": "operator", "role": "operator"}
        self.assertEqual(200, self.request().status_code)
        self.assertEqual(409, self.request({**self.body, "assetVersion": 2}).status_code)
