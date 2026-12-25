"""Project module HTTP behavior using its factory and real isolated JSON storage."""
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.platform.modules.projects.api.router import build_router
from modules._shared.testing import create_context


class TestProjectRouterFactory(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(prefix="aw-hil-project-module-")
        self.addCleanup(self.directory.cleanup)
        self.context = create_context(self.directory.name)
        app = FastAPI()
        app.include_router(build_router(self.context))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_operator_create_roundtrip_uses_owned_contract_and_real_store(self):
        response = self.client.post("/api/v1/projects", headers={"X-AW-User": "operator"},
                                    json={"code": "TEST-OWNED", "name": " Project fixture "})
        self.assertEqual(response.status_code, 200)
        record = response.json()["data"]
        self.assertEqual(record["name"], "Project fixture")
        self.assertEqual(self.context.management_store.load("projects", record["id"]), record)
        self.assertEqual(self.client.get("/api/v1/projects/" + record["id"]).json()["data"],
                         {**record, "scenarioCount": 0, "testPlanCount": 0, "testTaskCount": 0})

    def test_permission_rejection_precedes_memory_and_disk_mutation(self):
        response = self.client.post("/api/v1/projects", headers={"X-AW-User": "viewer"},
                                    json={"code": "FORBIDDEN"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.context.projects, {})
        self.assertEqual(self.context.management_store.list("projects"), [])
        self.assertEqual(self.context.audit, [])

    def test_contract_rejects_unknown_field_before_route_executes(self):
        response = self.client.post("/api/v1/projects", json={"name": "Fixture", "ownerId": "spoof"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.context.projects, {})

    def test_persistence_failure_rolls_back_created_record_and_omits_success_audit(self):
        with patch.object(self.context.management_store, "save", side_effect=OSError("test disk unavailable")):
            response = self.client.post("/api/v1/projects", json={"code": "DISK-FAIL"})
        self.assertEqual(response.status_code, 500)
        self.assertIn("failed to persist projects", response.json()["detail"])
        self.assertEqual(self.context.projects, {})
        self.assertEqual(self.context.audit, [])

    def test_missing_project_preserves_public_not_found_response(self):
        response = self.client.get("/api/v1/projects/missing")
        self.assertEqual(response.status_code, 404)
        self.assertIn("missing", response.json()["detail"])

    def test_independent_factory_contexts_do_not_share_project_table(self):
        self.client.post("/api/v1/projects", json={"code": "FIRST"})
        with TemporaryDirectory(prefix="aw-hil-project-module-second-") as directory:
            other_context = create_context(directory)
            other_app = FastAPI()
            other_app.include_router(build_router(other_context))
            with TestClient(other_app) as other:
                self.assertEqual(other.get("/api/v1/projects").json()["data"], {"projects": []})
        self.assertEqual(len(self.context.projects), 1)
