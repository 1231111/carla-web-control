"""Offline native traffic contract tests. All telemetry below is a test fixture."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from app import evaluation, simulation_snapshot
from app.carla_run_archive import CarlaRunArchive, recover_carla_archives, task_replay_summary
from app.execution_preflight import content_hash
from app.replay_store import JsonFileReplayStore
from app.run_traffic import (BLUEPRINTS, SCHEMA, behaviors, build_coverage, traffic_coverage,
                             unavailable_traffic_coverage, validate_plan)
from modules.data_storage.modules.replay.tests.test_carla_run_archive import run_fixture, step_receipt
from modules.platform.modules.scenarios.tests.test_native_scene_models import native_snapshot


def plan(category="sedan", probability=100):
    actor = {"id": "npc-1", "category": category, "blueprint": BLUEPRINTS[category],
             "behavior": "cross" if category == "pedestrian" else "lead-brake",
             "distanceM": 15, "speedMps": 1.5, "triggerStep": 2, "durationSteps": 2, "probabilityPct": probability}
    return {"schemaVersion": SCHEMA, "seed": 42, "actors": [actor]}


def observations(p, count=3):
    spec = p["actors"][0]
    event = behaviors(p)[0]
    who = {k: spec[k] for k in ("id", "category", "behavior", "blueprint")}
    walker = spec["category"] == "pedestrian"
    stop = ({"direction": {"x": 0., "y": 1., "z": 0.}, "speed": 0., "jump": False} if walker
            else {"throttle": 0., "brake": 1., "steer": 0.})
    moving = stop | ({"speed": 1.5} if walker else {"throttle": .2, "brake": 0.})
    state = {**who, "actorId": 66, "x": 2., "y": 3., "z": 0., "speedMps": 0., "yawDeg": 0.}
    prep = {"frame": 100, "preparationTicks": 5, "actors": [
        {**state, "draw": event["draw"], "selected": event["selected"], "control": deepcopy(stop)}]}
    frames = []
    for step in range(1, count + 1):
        active = event["selected"] and 2 <= step <= 3
        ctl = stop if active != walker else moving
        frames.append({"frame": 100 + step, "step": step, "actors": [
            {**state, "active": active, "control": deepcopy(ctl), "y": 3 + step / 10}]})
    cleanup = {"restored": True, "destroyedActorIds": [66], "frame": 103 + count,
               "brakeConfirmed": True, "brakeTicks": 1, "errors": [],
               "cleanupChecks": [{"frame": n + count, "remaining": []} for n in (102, 103)]}
    return prep, frames, cleanup


def fixture(p):
    record, start = run_fixture()
    native = native_snapshot()
    native["map"]["opendriveSha256"] = "c" * 64
    alg = {"id": "fixture", "version": 1, "params": {}}
    binding = record["executionBinding"]
    binding.update(gateway=native["identity"],
                   algorithm={"snapshot": alg, "reference": "fixture@v1", "snapshotHash": content_hash(alg)})
    binding["scene"].update(snapshot=native, scenarioId=native["sceneId"], version=1, snapshotHash=content_hash(native))
    cfg = {"executionTarget": "carla-gateway", "mode": "single-ai", "trafficPlan": p}
    task = {"id": str(uuid4()), "projectId": "offline", "executionConfig": cfg,
            "scenarioVersionId": binding["scene"]["versionId"], "algorithmVersionId": "fixture@v1"}
    rule = {"id": "fixture", "version": 1, "metrics": ["safety.min_nearest_distance"]}
    metrics = {"safety.min_nearest_distance": {"threshold": 1., "rule": "ge"}}
    settings = simulation_snapshot.freeze_evaluation({}, rule, metrics)
    snapshot = simulation_snapshot.build_snapshot(binding, cfg, task, [], settings)
    binding["simulationSnapshotHash"] = snapshot["sha256"]
    record.update(simulation_snapshot.RUN_DEFAULTS)
    record.update(version=1, scenarioId=native["sceneId"], taskId=task["id"], simulationSnapshot=snapshot,
                  versionId=task["scenarioVersionId"], algorithmVersionId=task["algorithmVersionId"],
                  snapshotHash=content_hash(native))
    return record, start, task


def journal(store, p, count=3):
    record, start, task = fixture(p)
    prep, observations_, cleanup = observations(p, count)
    archive = CarlaRunArchive(store, record, start | {"trafficPreparation": prep})
    for row in observations_:
        command = step_receipt(record, row["frame"], 500. + row["step"] * .05)
        command["result"]["recordedFrame"]["ego"]["actorId"] = 34
        command["result"]["trafficFrame"] = row
        archive.append(command)
    return archive, cleanup, task


def sealed(store, p, count=3):
    archive, cleanup, task = journal(store, p, count)
    return archive.finish("stop", "2026-12-01T00:00:00Z", traffic_cleanup=cleanup), task


class TrafficTests(TestCase):
    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.store = JsonFileReplayStore(Path(self.tmp))

    def test_contract_and_seed_draws(self):
        for category in BLUEPRINTS:
            p = plan(category)
            self.assertEqual(build_coverage(p, *observations(p))["status"], "verified")
        for change in ({"category": "electric-two-wheeler"}, {"blueprint": "vehicle.unknown"},
                       {"distanceM": 7.999}, {"probabilityPct": True}, {"durationSteps": 1201},
                       {"speedMps": float("nan")}, {"triggerStep": 0}, {"behavior": "cruise"}, {"extra": 1}):
            p = plan()
            p["actors"][0].update(change)
            with self.assertRaises(ValueError):
                validate_plan(p)
        p = plan()
        p["actors"].append(p["actors"][0] | {"id": "npc-2", "distanceM": 26.9})
        with self.assertRaises(ValueError):
            validate_plan(p)
        p["actors"][1]["distanceM"] = 27.
        self.assertIs(validate_plan(p), p)
        with self.assertRaises(ValueError):
            validate_plan(p | {"seed": 2**32})
        for category in ("bicycle", "pedestrian"):
            p = plan(category)
            p["actors"][0]["speedMps"] = 5.1
            with self.assertRaises(ValueError):
                validate_plan(p)

    def test_snapshot_rejects_rehashed_drift_and_mixed_plans(self):
        record, _, _ = fixture(plan())
        for component in ("behaviors", "traffic", "task"):
            snap = deepcopy(record["simulationSnapshot"])
            parts = snap["components"]
            row = parts[component]
            if component == "behaviors":
                row["value"][0]["selected"] = False
            elif component == "traffic":
                row["value"]["seed"] += 1
            else:
                row["value"]["executionConfig"]["faults"] = {}
            row["sha256"] = content_hash(row["value"])
            snap["sha256"] = content_hash({k: v for k, v in snap.items() if k != "sha256"})
            with self.assertRaises(ValueError):
                simulation_snapshot.verify_snapshot(snap)

    def test_publish_replay_and_evaluation(self):
        replay, _ = sealed(self.store, plan())
        report = traffic_coverage(self.store.load(replay["runId"]))
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["activeFrames"], 2)
        self.assertEqual(replay["frames"][0]["participants"][0]["y"], -3.1)
        self.assertEqual(task_replay_summary(replay)["dataStatus"], "complete")
        cfg = replay["simulationSnapshot"]["components"]["evaluation"]["value"]
        out = evaluation.evaluate(cfg["metrics"], cfg["rule"], {
            "replay": replay, "carlaNative": True, "runId": replay["runId"]})
        self.assertEqual(out["trafficCoverage"], report)
        self.assertEqual(out["metrics"][0]["value"], 6.1)
        self.assertNotEqual(out["verdict"], "passed")

    def test_interrupt_and_partial_coverage(self):
        for probability, count, status in [(0, 3, "unverified"), (100, 2, "partial"), (100, 0, "unverified")]:
            archive, cleanup, _ = journal(self.store, plan("pedestrian", probability), count)
            with patch("app.carla_run_archive._publish", side_effect=OSError("offline interrupted publication")):
                with self.assertRaises(OSError):
                    archive.finish("stopped", "2026-12-01", traffic_cleanup=cleanup)
            recover_carla_archives(self.store)
            replay = self.store.load(archive.run_id)
            self.assertEqual(traffic_coverage(replay)["status"], status)
            self.assertEqual(task_replay_summary(replay)["dataStatus"], "incomplete")
        self.assertFalse(unavailable_traffic_coverage(plan())["restored"])

    def test_tampering_is_not_silently_ignored(self):
        replay, _ = sealed(self.store, plan())
        for path, value in [
            (("recording", "trafficPlanHash"), "a" * 64),
            (("recording", "trafficCoverage", "activeFrames"), 99),
            (("recording", "trafficCleanup", "cleanupChecks", 0, "remaining"), [66]),
            (("recording", "trafficPreparation", "actors", 0, "actorId"), 34),
            (("frames", 1, "trafficFrame", "actors", 0, "active"), False),
            (("frames", 1, "trafficFrame", "actors", 0, "control", "brake"), 0.),
            (("frames", 1, "trafficFrame", "actors", 0, "actorId"), 77),
            (("frames", 1, "trafficFrame", "step"), 1),
            (("frames", 1, "participants", 0, "x"), -31),
        ]:
            with self.subTest(path=path):
                bad = deepcopy(replay)
                row = bad
                for field in path[:-1]:
                    row = row[field]
                row[path[-1]] = value
                with self.assertRaises(ValueError):
                    self.store.save(bad)
        archive, _, _ = journal(self.store, plan())
        with self.assertRaises(ValueError):
            archive.finish("stop", "2026-12-01")
