"""Read-only catalogue integration with local temporary archives and in-process ASGI."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import FastAPI

from app import main
from app.fleet_runs import FleetRuns, _store
from app.replay_store import JsonFileReplayStore
from app.run_catalog import run_catalog_router
from app.run_repository import RunRepository
from modules.platform.modules.tasks.tests.test_run_repository import fleet_fixture
from modules.simulation.tests.test_run_traffic import plan, sealed


class CatalogTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", AW_HIL_FLEET_KEY="offline-fixture-credential-for-testing"))
        self.enterContext(patch.object(main, "users", {
            v: {"id": v, "role": v, "name": v} for v in ("operator", "viewer", "admin")}))
        self.repo = RunRepository(root / "repo")
        self.store = JsonFileReplayStore(root / "source")
        self.replay, self.task = sealed(self.store, plan())
        self.run = self.replay["runId"]
        self.task.update(runIds=[self.run], runSnapshotHashes={self.run: self.replay["simulationSnapshot"]["sha256"]})
        self.fleet = FleetRuns(directory=root / "fleet", send=Mock(side_effect=AssertionError("engine call")))
        self.multi, fleet_task = fleet_fixture()
        self.multi["reason"] = self.multi["archive"]["reason"]
        self.mid = self.multi["runId"]
        _store(self.fleet.path(self.mid), self.multi)
        self.tasks = {t["id"]: t for t in (self.task, fleet_task)}
        self.reports = {}
        self.audit = Mock()
        self.app = FastAPI()
        self.app.include_router(run_catalog_router(self.repo, lambda: self.store, self.fleet, lambda: self.tasks,
            lambda: self.reports, main._actor_from_request, main._require_perm, self.audit, main.ok))

    async def request(self, route="", body=None, *, role="viewer", expected=200):
        sent = []
        path, _, query = ("/api/v1/runs" + route).partition("?")

        async def receive():
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}

        async def send(data):
            sent.append(data)

        await self.app({"type": "http", "http_version": "1.1", "scheme": "http", "asgi": {"version": "3.0"},
                        "method": "GET" if body is None else "POST", "path": path, "raw_path": path.encode(),
                        "query_string": query.encode(), "client": ("127.0.0.1", 1),
                        "headers": [(b"content-type", b"application/json"), (b"x-aw-user", role.encode())]},
                       receive, send)
        response = json.loads(b"".join(msg.get("body", b"") for msg in sent))
        self.assertEqual(sent[0]["status"], expected, response.get("detail"))
        self.assertNotIn("offline-fixture-credential-for-testing", json.dumps(response))
        return response.get("data", response)

    async def test_on_demand_index_and_paginated_frame_views_never_call_gateway(self):
        self.assertEqual((await self.request())["total"], 0)
        single = await self.request(f"/{self.run}/timeline?offset=1&limit=1")
        self.assertEqual((single["mode"], single["frames"][0]["frame"]), ("single-ai", 102))
        fleet = await self.request(f"/{self.mid}/timeline?offset=3&limit=1")
        self.assertEqual(fleet["frames"][0]["alerts"], ["V2.speed_jump", "V2.isolated_speed"])
        self.assertEqual((await self.request(f"/{self.mid}/summary"))["frameCount"], 12)
        self.assertEqual((await self.request(f"?taskId={self.task['id']}"))["total"], 1)
        self.assertEqual((await self.request("?offset=1&limit=1"))["total"], 2)
        self.audit.assert_called()
        self.assertEqual(self.audit.call_count, 2)
        self.store._path(self.run).unlink()
        self.fleet.path(self.mid).unlink()
        first = await self.request(f"/{self.run}/frames/101")
        self.assertEqual(first["trafficFrame"]["step"], 1)
        second = await self.request(f"/{self.mid}/frames/104")
        self.assertEqual(len(second["vehicles"]), 4)
        self.assertEqual((first["runId"], first["mode"]), (self.run, "single-ai"))
        self.assertEqual((second["runId"], second["mode"]), (self.mid, "multi-vut"))
        self.assertEqual(second["objectSha256"], fleet["frames"][0]["objectSha256"])
        self.assertNotIn("archive", second)
        self.assertNotIn("receiptMac", json.dumps(second))
        await self.request(f"/{self.run}/frames/999", expected=404)
        self.assertEqual(self.audit.call_count, 2)
        self.fleet.send.assert_not_called()

    async def test_explicit_backfill_rejects_ambiguous_or_unbounded_requests(self):
        await self.request(f"/{self.run}/summary", role="unknown", expected=403)
        await self.request("/backfill", {"runIds": [self.run]}, expected=403)
        for ids in ([], ["../invalid"], [self.mid, self.mid], [str(uuid4()) for _ in range(17)]):
            await self.request("/backfill", {"runIds": ids}, role="operator", expected=422)
        await self.request("/invalid/timeline", expected=422)
        await self.request(f"/{self.run}/timeline?limit=501", expected=422)
        self.assertEqual(self.repo.runs()["total"], 0)
        self.tasks["other"] = deepcopy(self.task) | {"id": "other"}
        await self.request(f"/{self.run}/summary", expected=409)
        del self.tasks["other"]
        missing = str(uuid4())
        result = await self.request("/backfill", {"runIds": [self.run, missing, self.mid]}, role="operator")
        self.assertEqual(result["indexed"], 2)
        self.assertEqual([r.get("code") for r in result["results"]], [None, 404, None])
        self.assertEqual(self.audit.call_count, 3)
        self.fleet.send.assert_not_called()

    async def test_corruption_cannot_trigger_overwriting_or_unverified_import(self):
        self.multi["archive"]["receiptMac"] = "0" * 64
        _store(self.fleet.path(self.mid), self.multi)
        await self.request(f"/{self.mid}/timeline", expected=409)
        self.assertEqual(self.repo.runs()["total"], 0)
        summary = await self.request(f"/{self.run}/summary")
        path = self.repo.objects.path(summary["archiveSha256"])
        path.write_bytes(b"{}")
        await self.request(f"/{self.run}/timeline", expected=409)
        self.assertEqual(path.read_bytes(), b"{}")
        self.assertEqual(self.audit.call_count, 1)

    async def test_no_algorithm_credentials_or_private_report_fields_in_views(self):
        self.replay["frames"][0]["algorithmStep"] = {"secret": "private-fixture", "authorization": "Bearer private-fixture"}
        self.store.save(self.replay)
        self.reports["evaluation"] = {"runId": self.run, "taskId": self.task["id"], "id": "evaluation",
            "capabilityEvidence": {"simulationSnapshotHash": self.replay["simulationSnapshot"]["sha256"]},
            "status": "completed", "metrics": [{"metricId": "public", "value": 1, "detail": "private-fixture",
                                               "source": "private-fixture"}]}
        for route in (f"/{self.run}/frames/101", f"/{self.run}/summary", f"/{self.run}/timeline", ""):
            view = await self.request(route)
            self.assertNotIn("private-fixture", json.dumps(view))
        summary = await self.request(f"/{self.run}/summary")
        self.assertEqual(summary["metrics"], [{"metricId": "public", "value": 1, "evaluationId": "evaluation"}])
