"""Requirements factory tested without importing the platform runtime or engine."""
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.platform.modules.business_loop.domain import business_loop
from modules._shared.testing import create_context
from modules.platform.modules.requirements.api.router import build_router
from modules.platform.modules.requirements.contracts import requests


class TestRequirementRouterFactory(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix="aw-hil-requirement-module-")
        self.addCleanup(self.directory.cleanup)
        self.context = create_context(self.directory.name)
        self.context.business_loop = business_loop
        for name in ("RequirementCreate", "RequirementUpdate", "DefectCreate", "DefectUpdate", "AcceptanceCreate"):
            setattr(self.context, name, getattr(requests, name))
        self.context.projects["test-project"] = {"id": "test-project", "name": "Synthetic test project"}
        app = FastAPI()
        app.include_router(build_router(self.context))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def create(self, **changes):
        return self.client.post("/api/v1/requirements", json={
            "projectId": "test-project", "code": "REQ-TEST", "title": "Test requirement", **changes})

    def test_create_and_filter_read_the_same_real_persisted_requirement(self):
        response = self.create()
        self.assertEqual(response.status_code, 200)
        record = response.json()["data"]
        self.assertEqual(self.context.management_store.load("requirements", record["id"]), record)
        self.assertEqual(self.client.get("/api/v1/requirements?projectId=test-project&status=draft").json()["data"],
                         {"requirements": [record]})
        self.assertEqual(self.client.get("/api/v1/requirements?projectId=other").json()["data"],
                         {"requirements": []})

    def test_viewer_write_and_operator_delete_use_existing_backend_permissions(self):
        record = self.create().json()["data"]
        path = "/api/v1/requirements/" + record["id"]
        self.assertEqual(self.client.put(path, headers={"X-AW-User": "viewer"},
                                         json={"title": "forbidden"}).status_code, 403)
        self.assertEqual(self.client.delete(path, headers={"X-AW-User": "operator"}).status_code, 403)
        self.assertEqual(self.context.management_store.load("requirements", record["id"]), record)

    def test_invalid_status_is_rejected_before_persistence(self):
        response = self.create(status="invented-pass")
        self.assertEqual(response.status_code, 400)
        self.assertIn("status:", response.json()["message"])
        self.assertEqual(self.context.requirements, {})
        self.assertEqual(self.context.management_store.list("requirements"), [])

    def test_referenced_requirement_cannot_be_deleted(self):
        record = self.create().json()["data"]
        self.context.test_plans["test-plan"] = {"cases": [{"requirementIds": [record["id"]]}]}
        response = self.client.delete("/api/v1/requirements/" + record["id"])
        self.assertEqual(response.status_code, 400)
        self.assertIn("referenced", response.json()["message"])
        self.assertEqual(self.context.management_store.load("requirements", record["id"]), record)

    def test_failed_update_restores_memory_and_preserves_persisted_version(self):
        record = self.create().json()["data"]
        initial_audit_count = len(self.context.audit)
        with patch.object(self.context.management_store, "save", side_effect=OSError("test disk full")):
            response = self.client.put("/api/v1/requirements/" + record["id"], json={"title": "new title"})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.context.requirements[record["id"]], record)
        self.assertEqual(self.context.management_store.load("requirements", record["id"]), record)
        self.assertEqual(len(self.context.audit), initial_audit_count)

    def test_strict_contract_rejects_unknown_field_and_missing_read_is_404(self):
        self.assertEqual(self.create(forceVerified=True).status_code, 422)
        self.assertEqual(self.context.requirements, {})
        self.assertEqual(self.client.get("/api/v1/requirements/missing").status_code, 404)
