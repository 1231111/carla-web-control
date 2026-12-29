"""Offline immutable catalogue tests. No startup hooks, deployment paths, ports, or CARLA."""

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from app import fleet_evidence
from app.capability_registry import registry_snapshot
from app.execution_preflight import content_hash
from app.fleet_runs import receipt_mac
from app.replay_store import JsonFileReplayStore
from app.run_repository import RunRepository
from app.dynamics_binding import binding_from_config, freeze_binding_resources
from modules.platform.modules.tasks.tests.test_fleet_runs import PLAN, PROFILES, config, receipt, source
from modules.simulation.tests.test_run_traffic import plan, sealed


def fleet_fixture():
    src, run = source(), str(uuid4())
    task = {"id": str(uuid4()), "projectId": "isolated-fixture", "executionConfig": config(PLAN),
            "scenarioVersionId": src["scenarioVersionId"], "runIds": [run]}
    binding = binding_from_config(task["executionConfig"])
    dynamics = {"binding": binding, "resources": freeze_binding_resources(
        binding, deepcopy(PROFILES),
        dict(zip(("V1", "V2", "V3", "V4"), task["executionConfig"]["cloudControl"]["blueprints"])))}
    snap = fleet_evidence.snapshot(task, src, registry_snapshot(), dynamics)
    task["frozenInputs"] = {"fleetSnapshot": snap}
    task["frozenInputsHash"] = content_hash(task["frozenInputs"])
    task["runSnapshotHashes"] = {run: snap["sha256"]}
    evidence = receipt(run, snap)
    evidence["receiptMac"] = receipt_mac(evidence)
    return {"id": run, "runId": run, "simulationSnapshot": snap, "taskId": task["id"], "state": "STOPPED",
            "archive": evidence, "report": fleet_evidence.evaluate(run, snap, evidence),
            "completedSteps": len(evidence["frames"]), "productionAccepted": False}, task


class RepositoryTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", AW_HIL_FLEET_KEY="fixture-only-repository-test-key-123"))
        root = Path(self.enterContext(TemporaryDirectory()))
        self.repo = RunRepository(root / "repository")
        self.store = JsonFileReplayStore(root / "source")
        self.replay, self.task = sealed(self.store, plan())
        self.run = self.replay["runId"]
        self.evaluation = {"id": str(uuid4()), "runId": self.run, "taskId": self.task["id"],
                           "capabilityEvidence": {"simulationSnapshotHash": self.replay["simulationSnapshot"]["sha256"]},
                           "metrics": [{"metricId": "safety.min_nearest_distance", "value": 6.1}]}

    def test_sources_share_a_timeline_and_remain_unchanged(self):
        original = self.store._path(self.run).read_bytes()
        single = self.repo.ingest_single(self.replay, task=self.task, evaluation=self.evaluation)
        self.assertEqual(single["frameCount"], 3)
        self.assertEqual(single["eventCount"], 2)
        self.assertEqual(single["metrics"][0]["value"], 6.1)
        self.assertEqual(single["archiveSha256"], content_hash(self.replay))
        self.assertFalse(single["productionAccepted"])
        self.assertEqual(self.repo.archive(self.run), self.replay)
        record, task = fleet_fixture()
        multi = self.repo.ingest_fleet(record, task)
        self.assertEqual(multi["frameCount"], 12)
        self.assertEqual(multi["alertCount"], 2)
        self.assertEqual(multi["eventCount"], 1)
        self.assertEqual(len(multi["metrics"]), 8)
        self.assertEqual(self.repo.runs()["total"], 2)
        self.assertEqual(self.repo.runs(self.task["id"])["runs"], [single])
        other = RunRepository(self.repo.directory)
        page = other.timeline(record["runId"], offset=3, limit=1)
        self.assertEqual(page["frames"][0]["alerts"], ["V2.speed_jump", "V2.isolated_speed"])
        self.assertEqual(page["frames"][0]["events"], ["V2.injection.speed"])
        self.assertEqual(other.frame(record["runId"], 104), record["archive"]["frames"][3])
        self.assertEqual(other.frame(self.run, 102), self.replay["frames"][1])
        self.assertEqual(other.timeline(self.run)["frames"][1]["events"], ["npc-1.lead-brake"])
        self.assertEqual(original, self.store._path(self.run).read_bytes())
        self.assertEqual(other.timeline(self.run, offset=10)["frames"], [])
        with self.assertRaises(KeyError):
            other.frame(self.run, 104)
        with self.assertRaises(KeyError):
            other.summary(str(uuid4()))
        with self.assertRaises(ValueError):
            other.timeline(self.run, limit=0)

    def test_reject_unbound_forged_and_overwritten_records(self):
        record, task = fleet_fixture()
        record["archive"]["receiptMac"] = "0" * 64
        with self.assertRaises(ValueError):
            self.repo.ingest_fleet(record, task)
        replay = deepcopy(self.replay)
        replay["frames"][0]["trafficFrame"]["actors"][0]["actorId"] = 777
        with self.assertRaises(ValueError):
            self.repo.ingest_single(replay)
        with self.assertRaises(ValueError):
            self.repo.ingest_single(self.replay, task=self.task | {"id": "other"})
        with self.assertRaises(ValueError):
            self.repo.ingest_single(self.replay, evaluation=self.evaluation | {"runId": str(uuid4())})
        self.assertEqual(self.repo.runs()["total"], 0)
        first = self.repo.ingest_single(self.replay)
        self.assertEqual(self.repo.ingest_single(self.replay), first)
        with self.assertRaises(ValueError):
            self.repo.ingest_single(self.replay | {"createdAt": "changed"})
        after = self.repo.ingest_single(self.replay, evaluation=self.evaluation)
        self.assertEqual(len(after["metrics"]), 1)
        self.assertEqual(first["archiveSha256"], after["archiveSha256"])
        with self.assertRaises(ValueError):
            self.repo.ingest_single(self.replay, evaluation=self.evaluation | {"metrics": []})
        self.assertEqual(self.repo.summary(self.run), after)

    def test_concurrent_reimport_and_readers(self):
        summary = self.repo.ingest_single(self.replay)

        def read_or_write(index):
            if index % 3 == 0:
                return self.repo.ingest_single(self.replay)["frameCount"]
            if index % 3 == 1:
                return self.repo.timeline(self.run)["total"]
            return self.repo.summary(self.run)["frameCount"]

        with ThreadPoolExecutor(max_workers=5) as pool:
            self.assertEqual(list(pool.map(read_or_write, range(15))), [3] * 15)
        self.assertEqual(self.repo.runs()["runs"], [summary])

    def test_corrupted_object_is_not_overwritten_or_delivered(self):
        summary = self.repo.ingest_single(self.replay)
        index = self.repo.timeline(self.run)["frames"][0]
        path = self.repo.objects.path(index["objectSha256"])
        path.write_bytes(b"{}")
        for query in (lambda: self.repo.frame(self.run, 101), lambda: self.repo.timeline(self.run),
                      lambda: self.repo.ingest_single(self.replay)):
            with self.assertRaises(ValueError):
                query()
        self.assertEqual(path.read_bytes(), b"{}")
        self.repo.objects.path(summary["archiveSha256"]).unlink()
        with self.assertRaises(ValueError):
            self.repo.archive(self.run)

    def test_index_corruption_blocks_reads(self):
        self.repo.ingest_single(self.replay, evaluation=self.evaluation)
        for sql in ("UPDATE frames SET object_sha='0' WHERE step=1",
                    "UPDATE frames SET simulation_time=0 WHERE step=1",
                    "DELETE FROM frames WHERE step=1", "DELETE FROM events", "DELETE FROM assets",
                    "UPDATE metrics SET value_json='null'", "UPDATE runs SET mode='multi-vut'"):
            with self.subTest(sql=sql), closing(sqlite3.connect(self.repo.database)) as db:
                # Use a fresh copy of the index for each independent mutation.
                with closing(sqlite3.connect(":memory:")) as backup:
                    db.backup(backup)
                    db.execute(sql)
                    db.commit()
                    with self.assertRaises(ValueError):
                        self.repo.timeline(self.run)
                    backup.backup(db)

    def test_unconfirmed_objects_never_publish_a_run(self):
        with patch("app.run_repository.os.link", side_effect=OSError("offline storage failure")):
            with self.assertRaises(OSError):
                self.repo.ingest_single(self.replay)
        self.assertEqual(self.repo.runs()["total"], 0)
