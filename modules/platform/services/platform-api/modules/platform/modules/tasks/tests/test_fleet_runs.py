"""B1140 platform contracts via ASGI only. Synthetic receipts are isolated test fixtures."""
from __future__ import annotations

# Tests and fixtures use their owning module; subprocesses retain the platform
# source root so deployment checks do not select a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_PLATFORM_ROOT = _REPOSITORY_ROOT / "modules/platform/services/platform-api"
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))


import asyncio
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from app import main
from app.execution_preflight import content_hash
from app.fleet_evidence import CLOUD, POLICY, VEHICLES, VUTS, evaluate, validate_config
from app.fleet_runs import FleetRuns
from app.management_store import JsonFileManagementStore
from app.run_repository import RunRepository
from modules.platform.modules.system.tests.test_run_access import credentials


STOP = {"throttle": 0., "brake": 1., "steer": 0.}
DRIVE = {"throttle": .45, "brake": 0., "steer": 0.}
PLAN = {"vutId": "V2", "step": 4, "kind": "speed", "value": 99}


PROFILES = {
    "dyn-model3": {"id": "dyn-model3", "type": "vehicle", "version": 1, "history": [],
                   "config": {"model": "tesla-model3", "nativePhysics": {
                       "schemaVersion": "aw-hil.native-dynamics/2",
                       "blueprintId": "vehicle.tesla.model3", "source": "fixture",
                       "params": {"massKg": 1550.0}}}},
    "dyn-patrol": {"id": "dyn-patrol", "type": "vehicle", "version": 1, "history": [],
                   "config": {"model": "nissan-patrol", "nativePhysics": {
                       "schemaVersion": "aw-hil.native-dynamics/2",
                       "blueprintId": "vehicle.nissan.patrol", "source": "fixture",
                       "params": {"massKg": 2650.0}}}},
}
BASELINE_MASS = {"vehicle.tesla.model3": 1500.0, "vehicle.nissan.patrol": 2600.0}


def config(plan=None):
    return {"mode": "multi-vut", "executionTarget": "carla-gateway", "bsm": deepcopy(plan),
            "dynamicsBinding": {"schemaVersion": "aw-hil.dynamics-binding/1", "mode": "per-vehicle",
                                "vehicles": [{"vehicleKey": v, "resourceType": "vehicle",
                                              "resourceId": "dyn-model3" if i % 2 == 0 else "dyn-patrol",
                                              "resourceVersion": 1}
                                             for i, v in enumerate(VUTS)]},
            "cloudControl": {"cloudVersion": CLOUD, "policyVersion": POLICY,
                             "steps": 12, "blueprints": list(VEHICLES) * 2}}


def dynamics_receipts(snap, phase, last_frame):
    rows = []
    for row in snap["dynamicsResources"]:
        profile = row["value"]["nativePhysics"]
        target = profile["params"]["massKg"]
        baseline = BASELINE_MASS[profile["blueprintId"]]
        readback = target if phase == "applied" else baseline
        rows.append({"vehicleKey": row["vehicleKey"], "resourceId": row["id"],
                     "resourceVersion": row["version"], "resourceSha256": row["sha256"],
                     "blueprintId": profile["blueprintId"], "state": phase,
                     "beforeMassKg": baseline, "targetMassKg": target,
                     "readbackMassKg": readback, "driftDetected": False,
                     "preparationFrames": [
                         {"frame": last_frame - 1, "simulationTime": (last_frame - 1) * .05,
                          "readbackMassKg": readback},
                         {"frame": last_frame, "simulationTime": last_frame * .05,
                          "readbackMassKg": readback}],
                     "dynamicsSchemaVersion": profile["schemaVersion"],
                     "targetCarlaVersion": profile.get("targetCarlaVersion"),
                     "carlaServerVersion": "1.0", "paramsApplied": ["massKg"],
                     "beforeParams": {"massKg": baseline},
                     "readbackParams": {"massKg": readback}})
    return rows


def source():
    road = {"nativeName": "IsolatedFixture", "opendriveSha256": "a" * 64}
    return {"ready": True, "reason": "", "mode": "isolated", "gatewayId": str(uuid4()), "worldId": "122",
            "cloudVersion": CLOUD, "policyVersion": POLICY, "map": road,
            "scenarioVersionId": "fleet-map-" + content_hash(road)}


def receipt(run, snap):
    """Generate only the shape of the gateway wire contract, never native evidence."""
    cloud = snap["executionConfig"]["cloudControl"]
    plan = snap["executionConfig"]["bsm"]
    preparation = {"frame": 100, "simulationTime": 5., "preparationTicks": 6, "layout": "same-lane",
                   "coordinates": "CARLA world metres; +x forward, +y right at zero yaw; clockwise degrees",
                   "speed": "horizontal m/s", "productionAccepted": False, "vehicles": []}
    for i, v in enumerate(VUTS):
        preparation["vehicles"].append({"vutId": v, "actorId": 51 + i, "blueprint": cloud["blueprints"][i],
            "x": -20. * i, "y": 0., "z": 0., "vx": 0., "vy": 0., "vz": 0., "speedMps": 0.,
            "yawDeg": 0., "control": dict(STOP)})
    frames = []
    previous = preparation
    for step in range(1, cloud["steps"] + 1):
        frame = previous["frame"]
        fault = plan and step == plan["step"]
        row = {"step": step, "inputFrame": frame, "frame": frame + 1, "simulationTime": (frame + 1) * .05,
               "vehicles": [], "alerts": ["V2.speed_jump", "V2.isolated_speed"] if fault else [],
               "status": "degraded" if fault else "normal", "injection": None}
        for rank, before in enumerate(previous["vehicles"], 1):
            v = before["vutId"]
            bsm = {k: before[k] for k in ("vutId", "x", "y", "speedMps", "yawDeg")}
            bsm.update(seq=step, frame=frame, timestampMs=frame * 50)
            if fault and plan["vutId"] == v:
                row["injection"] = {**plan, "before": dict(bsm), "after": bsm | {"speedMps": plan["value"]}}
            command_id = f"{run}.{frame}.{v}"
            target = 0. if fault else 6.
            command = {"id": command_id, "commandId": command_id, "vutId": v, "frame": frame,
                       "action": "stop" if fault else "proceed", "targetSpeedMps": target,
                       "reason": "group_degraded" if fault else "clear", "priority": rank,
                       "followingDistanceM": 6 + 1.5 * bsm["speedMps"], "routeOffsetM": 0.}
            speed = 0. if fault else before["speedMps"] + .1
            control = STOP if fault else DRIVE
            ack = {"vutId": v, "frame": frame, "commandId": command_id, "applied": True, "speedMps": speed}
            row["vehicles"].append({"vutId": v, "actorId": before["actorId"], "command": command, "bsm": bsm,
                "control": dict(control), "requestedControl": dict(control), "requestedLaneOffsetM": 0.,
                "acknowledged": True, "ack": ack, "speedMps": speed, "speedErrorMps": speed - target,
                "x": before["x"] + speed * .05, "y": 0., "z": 0., "yawDeg": 0., "vx": speed, "vy": 0., "vz": 0.})
        frames.append(row)
        previous = row
    cleanup = {"restored": True, "brakeConfirmed": True, "brakeTicks": 3, "frame": previous["frame"] + 3,
               "cleanupFrame": previous["frame"] + 5, "destroyedActorIds": [54, 53, 52, 51],
               "cleanupErrors": [], "cleanupChecks": [
                   {"frame": previous["frame"] + tick, "inSnapshot": [], "inRegistry": [51],
                    "liveActors": [], "vehicles": []} for tick in (4, 5)],
               "vehicles": [{"vutId": v, "actorId": 51 + i, "control": dict(STOP), "speedMps": 0.}
                            for i, v in enumerate(VUTS)]}
    preparation["dynamicsReceipts"] = dynamics_receipts(snap, "applied", preparation["frame"])
    cleanup["dynamicsReceipts"] = dynamics_receipts(snap, "restored", cleanup["frame"])
    return {"runId": run, "snapshotHash": snap["sha256"], "state": "STOPPED", "reason": "", "restored": True,
            "completedSteps": len(frames), "frames": frames, "framesSha256": content_hash(frames),
            "bindingSha256": content_hash({"runId": run, "simulationSnapshot": snap}),
            "preparation": preparation, "cleanup": cleanup}


class EngineFixture:
    def __init__(self):
        self.source = source()
        self.calls = []
        self.lose = set()
        self.response = None

    def send(self, path, body=None):
        self.calls.append((path, deepcopy(body)))
        if path in self.lose:
            raise TimeoutError("isolated test transport")
        if path == "readiness":
            return deepcopy(self.source)
        if path.endswith("/start"):
            run = path.split("/")[0]
            snap = body["simulationSnapshot"]
            self.response = {"runId": run, "snapshotHash": snap["sha256"], "state": "RUNNING",
                             "completedSteps": 0, "reason": ""}
            return dict(self.response)
        if path.endswith("/stop"):
            return {"runId": path.split("/")[0], "stopRequested": True}
        if self.response and self.response["state"] in ("STOPPED", "FAILED"):
            from app.fleet_runs import receipt_mac
            self.response["receiptMac"] = receipt_mac(self.response)
        return deepcopy(self.response)

    @property
    def writes(self):
        return [path for path, body in self.calls if body is not None]


class FleetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict("os.environ", AW_HIL_FLEET_KEY="testing-fleet-signature-credential-123"))
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = JsonFileManagementStore(directory)
        self.service = main.fleet_runs  # Also captured by the cloud-control router.
        self.engine = EngineFixture()
        self.tasks = {}
        users = {role: {"id": role, "name": role, "role": role} for role in ("admin", "operator", "viewer")}
        project = {"id": "fixture", "status": "active", "name": "ASGI fixture"}
        self.enterContext(patch.multiple(main, users=users, management_store=self.store, test_tasks=self.tasks,
                                         resources=deepcopy(PROFILES),
                                         projects={"fixture": project}, audit_log_entries=[],
                                         _MGMT={**main._MGMT, "test-tasks": self.tasks}))
        self.enterContext(patch.multiple(self.service, directory=Path(directory) / "fleet-runs",
                                         repository=RunRepository(Path(directory) / "repository"),
                                         locks={}, watchers={}, send=self.engine.send))
        self.enterContext(patch("http.client.HTTPConnection.connect", side_effect=AssertionError("no TCP")))
        self.single = self.enterContext(patch.object(main.manager, "create_run",
                                                      side_effect=AssertionError("single-VUT bypass")))

    async def asyncTearDown(self):
        watchers = list(self.service.watchers.values())
        for watcher in watchers:
            watcher.cancel()
        await asyncio.gather(*watchers, return_exceptions=True)

    async def call(self, path, body=None, expected=200, role="operator"):
        if not hasattr(self, "run_tokens"):
            self.run_tokens, policy = credentials({"operator": "operator", "viewer": "viewer"})
            self.enterContext(patch.dict("os.environ", AW_HIL_RUN_IDENTITIES=policy))
        route, _, query = ("/api/v1" + path).partition("?")
        raw = b"" if body is None else json.dumps(body, allow_nan=False).encode()
        sent = []

        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}

        async def send(event):
            sent.append(event)

        await main.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                        "method": "GET" if body is None else "POST", "scheme": "http", "path": route,
                        "raw_path": route.encode(), "query_string": query.encode(), "client": ("127.0.0.1", 1),
                        "headers": [(b"content-type", b"application/json"), (b"x-aw-user", role.encode()),
                                    (b"authorization", ("Bearer " + self.run_tokens[role]).encode())]},
                       receive, send)
        data = json.loads(b"".join(msg.get("body", b"") for msg in sent))
        self.assertIn(sent[0]["status"], expected if type(expected) is tuple else (expected,),
                      (path, data.get("message")))
        if expected == 200:
            self.assertEqual(data["code"], 0)
        return data["data"]

    def task_request(self, plan=None):
        return {"projectId": "fixture", "scenarioVersionId": self.engine.source["scenarioVersionId"],
                "name": "Fixture only", "executionConfig": config(plan)}

    async def freeze(self, plan=None):
        task = await self.call("/test-tasks", self.task_request(plan))
        self.assertEqual(task["status"], "draft")
        self.task_id = task["id"]
        self.task_url = "/test-tasks/" + task["id"]
        check = await self.call(self.task_url + "/preflight")
        self.assertTrue(check["ready"])
        self.snap = check["binding"]["simulationSnapshot"]
        self.assertFalse(self.snap["productionAccepted"])
        self.binding = {"taskId": self.task_id, "expectedSimulationSnapshotHash": self.snap["sha256"]}

    async def bind(self, plan=None):
        await self.freeze(plan)
        run = await self.call("/engine/run", self.binding)
        self.run = run["id"]
        self.url = "/cloud-control/runs/" + self.run
        self.assertEqual(run["state"], "CREATED")
        self.assertFalse(run["productionAccepted"])

    async def test_transient_windows_lock_retries_only_the_same_rename(self):
        await self.bind()
        await self.call(self.url + "/start", {})
        self.engine.response["completedSteps"] = 1
        original = Path.replace
        attempts = []

        def sharing_violation(source, path):
            attempts.append((source, path, source.read_bytes()))
            if len(attempts) == 1:
                error = PermissionError("sharing violation")
                error.winerror = 32
                raise error
            return original(source, path)

        with patch.object(Path, "replace", sharing_violation):
            self.assertEqual((await self.call(self.url))["completedSteps"], 1)
            await self.call(self.url)  # No state change, no further replacement.
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(self.engine.writes, [self.run + "/start"])

    async def test_persistent_storage_error_does_not_dispatch(self):
        await self.bind()
        with patch.object(Path, "replace", side_effect=PermissionError("permanent")):
            with self.assertRaises(PermissionError):
                await self.call(self.url + "/start", {})
        self.assertEqual(self.engine.writes, [])
        self.assertEqual((await self.call(self.url))["state"], "CREATED")
        self.assertEqual(list(self.service.directory.iterdir()), [self.service.path(self.run)])

    async def test_concurrent_unified_creation_and_dispatch_once(self):
        await self.freeze()
        results = await asyncio.gather(*(self.call("/engine/run", self.binding) for _ in range(3)))
        run = results[0]["runId"]
        self.assertEqual([item["runId"] for item in results], [run] * 3)
        self.assertEqual(self.store.load("test-tasks", self.task_id)["runIds"], [run])
        self.assertEqual(self.engine.writes, [])
        url = "/cloud-control/runs/" + run
        self.assertEqual((await self.call("/cloud-control/runs"))["runs"], [results[0]])
        await self.call(url + "/start", {}, 403, "viewer")
        await self.call(url + "/start", {"steps": 120}, 400)
        await self.call(url + "/advance", {}, 400)
        self.assertEqual((await self.call(url + "/start", {}))["state"], "RUNNING")
        await self.call(url + "/start", {}, 409)
        self.assertEqual(self.engine.writes, [run + "/start"])
        writes = [body for _, body in self.engine.calls if body is not None]
        self.assertEqual(writes, [{"simulationSnapshot": self.snap}])
        self.assertEqual((await self.call("/engine/run/" + run))["state"], "RUNNING")
        self.assertEqual((await self.call(self.task_url))["status"], "running")
        await self.call(url + "/replay", expected=409)
        self.single.assert_not_called()

    async def test_fleet_cannot_mix_or_bypass_with_single_vehicle_task(self):
        for field, value in [("testPlanId", "plan"), ("algorithmVersionId", "single"),
                             ("evaluationConfig", {"threshold": 1})]:
            await self.call("/test-tasks", self.task_request() | {field: value}, 400)
        await self.freeze()
        await self.call(self.task_url + "/submit", {}, 409)
        await self.call("/engine/run", {"taskId": self.task_id}, 409)
        await self.call("/engine/run", self.binding | {"expectedSimulationSnapshotHash": "0" * 64}, 409)
        for field, value in [("seed", 42), ("executionTarget", "carla-gateway"),
                             ("algorithmVersionId", None), ("executionConfig", {"bsm": PLAN})]:
            with self.subTest(override=field):
                await self.call("/engine/run", self.binding | {field: value}, (409, 422))
        self.assertEqual(self.tasks[self.task_id]["runIds"], [])
        self.assertEqual(self.engine.writes, [])
        self.single.assert_not_called()

    async def test_missing_frozen_snapshot_does_not_fall_back_to_single_vehicle(self):
        await self.freeze()
        self.tasks[self.task_id]["frozenInputs"].pop("fleetSnapshot")
        await self.call("/engine/run", self.binding, 409)
        self.assertEqual(self.engine.writes, [])
        self.single.assert_not_called()

    async def test_failed_task_persistence_rolls_back_before_dispatch(self):
        await self.freeze()
        # Exercise both boundaries. A failed audit must stop before task
        # persistence, while a failed task write must still roll back binding.
        with patch.object(self.store, "save", side_effect=OSError("fixture write unavailable")):
            await self.call("/engine/run", self.binding, 503)
        self.assertEqual(self.tasks[self.task_id]["runIds"], [])
        self.assertEqual(self.engine.writes, [])
        save = self.store.save

        def fail_task(kind, record):
            if kind == "test-tasks":
                raise OSError("fixture task write unavailable")
            return save(kind, record)

        with patch.object(self.store, "save", side_effect=fail_task):
            await self.call("/engine/run", self.binding, 500)
        self.assertEqual(self.tasks[self.task_id]["runIds"], [])
        self.assertEqual(self.store.load("test-tasks", self.task_id)["runIds"], [])
        self.assertEqual((await self.call("/cloud-control/runs"))["runs"], [])
        self.assertEqual(self.engine.writes, [])

    async def test_unknown_after_lost_start_only_reads_original_run(self):
        await self.bind()
        self.engine.lose.update([self.run + "/start", self.run])
        self.assertEqual((await self.call(self.url + "/start", {}))["state"], "UNKNOWN")
        self.assertEqual((await self.call("/engine/run", self.binding))["runId"], self.run)
        for path in [self.url + "/start", self.url + "/stop", self.task_url + "/retry",
                     self.task_url + "/submit", self.task_url + "/cancel"]:
            await self.call(path, {}, 409)
        with self.assertLogs("app.fleet_runs", level="WARNING"):
            self.assertEqual((await self.call(self.url))["state"], "UNKNOWN")
        restarted = FleetRuns(directory=self.service.directory, send=self.engine.send)
        task = self.store.load("test-tasks", self.task_id)
        self.engine.lose.clear()
        self.engine.response = receipt(self.run, self.snap)
        record = await restarted.refresh(task, self.run)
        self.assertTrue(record["report"]["complete"])
        self.assertEqual(self.engine.writes, [self.run + "/start"])
        self.assertEqual(self.engine.calls[-1], (self.run, None))

    async def test_failed_stop_ack_is_never_resent(self):
        await self.bind()
        await self.call(self.url + "/start", {})
        self.engine.lose.add(self.run + "/stop")
        self.assertEqual((await self.call(self.url + "/stop", {}))["state"], "UNKNOWN")
        await self.call(self.url + "/stop", {}, 409)
        self.assertEqual((await self.call(self.url))["state"], "RUNNING")
        await self.call(self.url + "/stop", {}, 409)
        self.assertEqual(self.engine.writes, [self.run + "/start", self.run + "/stop"])

    async def test_readback_cannot_regress_or_swap_the_run(self):
        await self.bind()
        await self.call(self.url + "/start", {})
        self.engine.response["completedSteps"] = 3
        self.assertEqual((await self.call(self.url))["completedSteps"], 3)
        for change in [{"completedSteps": 2}, {"completedSteps": 13}, {"completedSteps": True},
                       {"runId": str(uuid4())}, {"snapshotHash": "0" * 64}, {"state": "CREATED"}]:
            with self.subTest(change=change), patch.dict(self.engine.response, change):
                with self.assertLogs("app.fleet_runs", level="WARNING"):
                    record = await self.call(self.url)
                self.assertEqual((record["state"], record["completedSteps"]), ("UNKNOWN", 3))
                self.assertIsNone(record["report"])
                await self.call(self.url + "/start", {}, 409)
        self.assertEqual(self.engine.writes, [self.run + "/start"])

    async def test_binding_map_and_source_drift_reject_before_dispatch(self):
        ready = await self.call("/cloud-control/readiness")
        self.assertTrue(ready["ready"])
        for update in [{"mode": "production"}, {"worldId": str(2**64)}, {"scenarioVersionId": "other"},
                       {"policyVersion": "stale"}, {"map": {"nativeName": "bad"}}]:
            with patch.dict(self.engine.source, update):
                self.assertFalse((await self.call("/cloud-control/readiness"))["ready"])
                await self.call("/test-tasks", self.task_request(), 409)
        await self.bind()
        for update in [{"worldId": "9"}, {"gatewayId": str(uuid4())}]:
            with patch.dict(self.engine.source, update):
                self.assertFalse((await self.call(self.task_url + "/preflight"))["ready"])
                await self.call(self.url + "/start", {}, 409)
        self.tasks[self.task_id]["executionConfig"]["cloudControl"]["steps"] += 1
        await self.call(self.url + "/start", {}, 409)
        self.assertEqual(self.engine.writes, [])

    async def test_injection_boundaries_and_rejected_extra_fields(self):
        acceptable = [("position", -1e6), ("positionY", 1e6), ("speed", -1000),
                      ("timestamp", 2**53 - 1), ("delay", 60000), ("drop", 0),
                      ("disconnect", 0), ("reorder", 0), ("conflict", 0), ("duplicate", 0)]
        for kind, value in acceptable:
            validate_config(config(PLAN | {"kind": kind, "value": value, "step": 9}))
        bad = [("position", -1e6 - 1), ("positionY", 1e6 + 1), ("speed", 1001), ("speed", True),
               ("timestamp", 1.5), ("timestamp", 2**53), ("delay", 0), ("delay", 60001),
               ("disconnect", 1), ("unknown", 0)]
        plans = [PLAN | {"kind": k, "value": v} for k, v in bad]
        plans += [PLAN | update for update in [{"step": 2}, {"step": 10}, {"step": True},
                                               {"vutId": "V5"}, {"targetUrl": "not-allowed"}]]
        for plan in plans:
            with self.subTest(plan=plan):
                await self.call("/test-tasks", self.task_request(plan), 400)
        for change in [{"blueprints": [VEHICLES[0]] * 3}, {"blueprints": ["unknown"] * 4},
                       {"steps": 11}, {"steps": 241}, {"cloudVersion": "other"}]:
            body = self.task_request()
            body["executionConfig"]["cloudControl"].update(change)
            await self.call("/test-tasks", body, 400)
        self.assertFalse(self.tasks)
        self.assertFalse(self.engine.writes)

    async def test_sealed_replay_recomputes_coverage_and_rejects_tampered_report(self):
        await self.bind(PLAN)
        await self.call(self.url + "/start", {})
        self.engine.response = receipt(self.run, self.snap)
        record = await self.call(self.url)
        self.assertNotIn("archive", record)
        self.assertEqual(record["state"], "STOPPED")
        report = record["report"]
        for flag in ("complete", "restored", "injectionChanged", "anomalyDetected", "recovered"):
            self.assertTrue(report[flag], flag)
        self.assertFalse(report["productionAccepted"])
        self.assertEqual((report["commands"], report["acknowledged"]), (48, 48))
        self.assertEqual((await self.call(self.task_url))["status"], "completed")
        calls = len(self.engine.calls)
        replay = await self.call(self.url + "/replay?offset=3&limit=2")
        self.assertEqual(replay["frames"], self.engine.response["frames"][3:5])
        self.assertEqual(replay["report"], report)
        await self.call(self.url + "/replay?limit=241", expected=422)
        for path in (self.task_url + "/submit", self.task_url + "/retry", self.url + "/start"):
            await self.call(path, {}, 409)
        self.assertEqual(len(self.engine.calls), calls)
        path = self.service.path(self.run)
        raw = json.loads(path.read_bytes())
        raw["data"]["report"]["commands"] = 0
        raw["sha256"] = content_hash(raw["data"])
        path.write_text(json.dumps(raw), encoding="utf8")
        await self.call(self.url + "/replay", expected=409)
        self.assertEqual((await self.call(self.task_url))["aggregation"]["summary"]["unknown"], 1)

    async def test_sealed_record_cannot_be_returned_to_created_or_promoted(self):
        await self.bind()
        await self.call(self.url + "/start", {})
        self.engine.response = receipt(self.run, self.snap)
        self.assertEqual((await self.call(self.url))["state"], "STOPPED")
        path = self.service.path(self.run)
        saved = json.loads(path.read_bytes())
        for change in [{"state": "CREATED"}, {"state": "invented"}, {"productionAccepted": True}]:
            with self.subTest(change=change):
                altered = saved["data"] | change
                path.write_text(json.dumps({"data": altered, "sha256": content_hash(altered)}), encoding="utf8")
                await self.call(self.url, expected=409)
                await self.call(self.url + "/start", {}, 409)
        self.assertEqual(self.engine.writes, [self.run + "/start"])

    async def test_plan_marker_does_not_count_as_independent_detection(self):
        await self.bind(PLAN)
        result = receipt(self.run, self.snap)
        result["frames"][PLAN["step"] - 1]["alerts"] = ["V2.isolated_speed"]
        result["framesSha256"] = content_hash(result["frames"])
        report = evaluate(self.run, self.snap, result)
        self.assertTrue(report["injectionChanged"])
        self.assertFalse(report["anomalyDetected"])
        result.update(state="FAILED", reason="unconfirmed-cleanup", restored=False)
        result["cleanup"]["restored"] = False
        self.assertFalse(evaluate(self.run, self.snap, result)["complete"])

    async def test_injection_requires_one_correct_marker_and_matching_detection(self):
        await self.bind(PLAN)
        data = receipt(self.run, self.snap)
        row = data["frames"][PLAN["step"] - 1]

        def report():
            data["framesSha256"] = content_hash(data["frames"])
            return evaluate(self.run, self.snap, data)

        for alerts in ([], ["V2.speed_jump"], ["V1.isolated_speed"], ["V2.isolated_timestamp"],
                       ["V2.isolated_speed", "V2.isolated_speed"]):
            with self.subTest(markers=alerts), self.assertRaises(ValueError):
                row.update(alerts=alerts, status="degraded" if alerts else "normal")
                report()
        for unrelated in ("V3.speed_jump", "ack_recovery_stop", "V2.position_jump", "V1.V2.conflict"):
            row.update(alerts=["V2.isolated_speed", unrelated], status="degraded")
            self.assertFalse(report()["anomalyDetected"])
        row["alerts"] = ["V2.isolated_speed", "V2.speed_jump"]
        self.assertTrue(report()["anomalyDetected"])
        for delta in (0, .1):
            value = row["injection"]["before"]["speedMps"] + delta
            await self.bind(PLAN | {"value": value})
            checked = evaluate(self.run, self.snap, receipt(self.run, self.snap))
            self.assertFalse(checked["anomalyDetected"])
            self.assertEqual(checked["injectionChanged"], bool(delta))
            if not delta:
                self.assertFalse(checked["recovered"])

    async def test_recovery_needs_three_clean_acked_frames_at_end(self):
        await self.bind(PLAN)
        for remaining in (0, 1, 2, 3):
            with self.subTest(remaining=remaining):
                data = receipt(self.run, self.snap)
                row = data["frames"][-1 - remaining]
                row.update(status="degraded", alerts=["ack_recovery_stop"])
                for car in row["vehicles"]:
                    car["command"].update(action="stop", targetSpeedMps=0., reason="group_degraded")
                    car.update(control=dict(STOP), requestedControl=dict(STOP), speedErrorMps=car["speedMps"])
                data["framesSha256"] = content_hash(data["frames"])
                report = evaluate(self.run, self.snap, data)
                self.assertEqual(report["recovered"], remaining >= 3)
                row["alerts"] = ["V2.isolated_speed"]
                data["framesSha256"] = content_hash(data["frames"])
                with self.assertRaises(ValueError):
                    evaluate(self.run, self.snap, data)

    async def test_per_kind_detection_matches_affected_vehicle_and_direction(self):
        cases = [
            ("position", 200, "V2.position_jump", "V2.speed_jump"),
            ("positionY", -200, "V2.position_jump", "V1.position_jump"),
            ("speed", -50, "V2.speed_range", "V3.speed_jump"),
            ("timestamp", 9000, "V2.timestamp_jump", "V2.delay"),
            ("timestamp", 500, "V2.delay", "V2.timestamp_jump"),
            ("delay", 1, "V2.delay", "V2.timestamp_jump"),
            ("duplicate", 0, "V2.duplicate", "V2.delay"),
            ("reorder", 0, "V2.reorder", "V2.duplicate"),
            ("drop", 0, "V2.packet_loss", "V1.packet_loss"),
            ("disconnect", 0, "V2.packet_loss", "V2.delay"),
            ("conflict", 0, "V1.V2.conflict", "V2.V3.conflict"),
        ]
        for kind, value, expected, unrelated in cases:
            with self.subTest(kind=kind, value=value):
                await self.bind(PLAN | {"kind": kind, "value": value})
                data = receipt(self.run, self.snap)
                idx = PLAN["step"] - 1
                row = data["frames"][idx]
                evt = row["injection"]
                before = evt["before"]
                peer = row["vehicles"][0]["bsm"]
                evt["after"] = {
                    "position": before | {"x": value}, "positionY": before | {"y": value},
                    "speed": before | {"speedMps": value}, "timestamp": before | {"timestampMs": value},
                    "delay": before | {"timestampMs": before["timestampMs"] - value},
                    "duplicate": data["frames"][idx - 1]["vehicles"][1]["bsm"],
                    "reorder": before | {"seq": before["seq"] - 2}, "drop": None, "disconnect": None,
                    "conflict": before | {"x": peer["x"], "y": peer["y"]}}[kind]
                for alert in (expected, unrelated):
                    row["alerts"] = [alert, "V2.isolated_" + kind]
                    data["framesSha256"] = content_hash(data["frames"])
                    report = evaluate(self.run, self.snap, data)
                    self.assertEqual(report["anomalyDetected"], alert == expected)

    async def test_archived_mac_cannot_be_replaced_by_public_hash(self):
        await self.bind()
        await self.call(self.url + "/start", {})
        self.engine.response = receipt(self.run, self.snap)
        self.assertEqual((await self.call(self.url))["state"], "STOPPED")
        path = self.service.path(self.run)
        raw = json.loads(path.read_bytes())
        raw["data"]["archive"]["receiptMac"] = "0" * 64
        raw["sha256"] = content_hash(raw["data"])
        path.write_text(json.dumps(raw), encoding="utf8")
        await self.call(self.url + "/replay", expected=409)

    async def test_cleanup_requires_two_consecutive_empty_frames_even_with_dead_proxies(self):
        await self.bind()
        data = receipt(self.run, self.snap)
        cleanup = data["cleanup"]
        checks = cleanup["cleanupChecks"]
        self.assertTrue(evaluate(self.run, self.snap, data)["restored"])
        for key in ("inSnapshot", "liveActors", "vehicles"):
            for idx in (0, 1):
                with self.subTest(key=key, idx=idx), patch.dict(checks[idx], {key: [51]}):
                    with self.assertRaises(ValueError):
                        evaluate(self.run, self.snap, data)
        for update in ({"cleanupErrors": ["unconfirmed"]}, {"cleanupChecks": checks[:1]},
                       {"cleanupFrame": cleanup["cleanupFrame"] + 1},
                       {"cleanupChecks": [checks[0] | {"frame": checks[0]["frame"] - 1}, checks[1]]}):
            with patch.dict(cleanup, update), self.assertRaises(ValueError):
                evaluate(self.run, self.snap, data)
        for size in (8, 9):
            rows = [checks[0] | {"frame": cleanup["frame"] + i, "inSnapshot": [51] if i <= size - 2 else []}
                    for i in range(1, size + 1)]
            with patch.dict(cleanup, cleanupChecks=rows, cleanupFrame=rows[-1]["frame"]):
                if size == 8:
                    self.assertTrue(evaluate(self.run, self.snap, data)["restored"])
                else:
                    with self.assertRaises(ValueError):
                        evaluate(self.run, self.snap, data)

    async def test_resigned_native_evidence_must_still_be_consistent(self):
        await self.bind(PLAN)
        await self.call(self.url + "/start", {})
        original = receipt(self.run, self.snap)
        self.assertTrue(evaluate(self.run, self.snap, original)["complete"])
        mutations = [
            ("binding", ("bindingSha256",), "b" * 64),
            ("unearned acceptance", ("preparation", "productionAccepted"), True),
            ("duplicate actor", ("preparation", "vehicles", 1, "actorId"), 51),
            ("vehicle identity", ("frames", 1, "vehicles", 0, "actorId"), 52),
            ("unconfirmed ack", ("frames", 1, "vehicles", 0, "acknowledged"), False),
            ("ack for another car", ("frames", 1, "vehicles", 0, "ack", "vutId"), "V3"),
            ("unapplied", ("frames", 1, "vehicles", 0, "ack", "applied"), False),
            ("ack velocity", ("frames", 1, "vehicles", 0, "ack", "speedMps"), 100.),
            ("requested throttle", ("frames", 1, "vehicles", 0, "requestedControl", "throttle"), .1),
            ("prior observation", ("frames", 1, "vehicles", 0, "bsm", "x"), 500.),
            ("native velocity", ("frames", 1, "vehicles", 0, "vx"), 3.),
            ("initial velocity", ("preparation", "vehicles", 0, "vx"), 5.),
            ("frame gap", ("frames", 1, "inputFrame"), 1000),
            ("command", ("frames", 1, "vehicles", 0, "command", "id"), "unknown"),
            ("error", ("frames", 1, "vehicles", 0, "speedErrorMps"), 10.5),
            ("injection", ("frames", 3, "injection", "after", "speedMps"), 10.),
            ("degraded brake", ("frames", 3, "vehicles", 2, "control", "brake"), 0.),
            ("restored without brake", ("cleanup", "brakeConfirmed"), False),
            ("missing actor release", ("cleanup", "destroyedActorIds"), [51, 52, 54]),
            ("moving at release", ("cleanup", "vehicles", 0, "speedMps"), 4.),
        ]
        for label, path, bad in mutations:
            with self.subTest(label=label):
                altered = deepcopy(original)
                row = altered
                for key in path[:-1]:
                    row = row[key]
                row[path[-1]] = bad
                altered["framesSha256"] = content_hash(altered["frames"])
                with self.assertRaises(ValueError):
                    evaluate(self.run, self.snap, altered)
        self.engine.response = altered
        with self.assertLogs("app.fleet_runs", level="WARNING"):
            self.assertEqual((await self.call(self.url))["state"], "UNKNOWN")
            await self.call(self.url + "/replay", expected=409)
        self.assertEqual(self.engine.writes, [self.run + "/start"])
