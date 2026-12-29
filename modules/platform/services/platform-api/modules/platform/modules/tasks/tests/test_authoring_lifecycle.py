"""Explicit protocol fixtures. No SDK, native world, live stores or listeners."""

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
import tempfile
import unittest
from unittest.mock import patch, Mock, AsyncMock
import uuid

from app import simulation_snapshot
from app.authoring_execution import (active_identity, canonical, plan_hash, record_evidence,
    validate_preparation, validate_cleanup, validate_frame, verify_identity_evidence)
from app.dynamics_contract import parameter_names
from app.engine_gateway import GatewayOutcomeUnknown
from app.gateway_execution import GatewayExecutionAdapter, GatewayExecutionRejected, TARGET_STATE
from app.carla_run_archive import CarlaRunArchive
from app.replay_store import JsonFileReplayStore
from modules.platform.modules.tasks.tests.test_authoring_execution import AuthoringFixture, ROAD
from modules.simulation.modules.live_engine.tests.test_authoring_gateway import preparation
from modules.data_storage.modules.replay.tests.test_carla_run_archive import step_receipt


def proof(stage, command, before, after):
    flat = command["binding"]
    value = {"stage": stage, "commandId": command["commandId"], "leaseId": command["leaseId"],
        "fence": command["fence"], "runRecordId": flat["runRecordId"], "runId": flat["runId"],
        "planHash": flat["authoringPlanHash"], "commandFingerprint": plan_hash(command),
        "originBindingHash": plan_hash(flat), "before": deepcopy(before), "after": deepcopy(after)}
    return {**value, "sha256": plan_hash(value)}


class Protocol:
    def __init__(self, fixture):
        self.plan = fixture.freeze()
        self.source = preparation()
        self.original = {key: deepcopy(self.source[key]) for key in ("gatewayId", "source", "sensors")}
        self.runtime = {"gatewayId": self.source["gatewayId"], "source": {"worldId": "2", "egoId": 27, "cameraId": None}, "sensors": []}
        algorithm = {"id": "fixture-pid", "version": 1, "params": {}, "contract": {
            "input": {"observation": {"type": "object"}}, "output": {"control": {"type": "object"}}}}
        self.record = {"id": str(uuid.uuid4()), "pendingRunId": str(uuid.uuid4()), "runId": None,
            "executionTarget": "carla-gateway", "algorithmVersionId": "fixture-pid@v1", "state": "CREATED",
            "scenarioId": fixture.scene["scenarioId"], "versionId": fixture.scene["versionId"],
            "version": fixture.scene["version"], "snapshotHash": fixture.scene["snapshotHash"],
            **{key: deepcopy(value) for key, value in simulation_snapshot.RUN_DEFAULTS.items()},
            "executionBinding": {"scene": deepcopy(fixture.scene), "algorithm": {"reference": "fixture-pid@v1",
                "snapshot": algorithm, "snapshotHash": plan_hash(algorithm)}, "gateway": self.original,
                "preparationSource": self.source, "authoringPlan": self.plan, "authoringPlanHash": plan_hash(self.plan)}}
        self.calls, self.receipts, self.admissions, self.staged = [], {}, {}, []
        self.lease = None
        self.clock = {"frame": 12, "simulationTime": .6}
        self.pending_once = self.failed_initialize = self.pure_rejection = False
        self.inflight = False
        self.bad = None

    async def preparation_source(self):
        self.calls.append(("capture",))
        if self.lease is not None:
            raise AssertionError("native source capture must not run under a lease")
        return deepcopy(self.source)

    async def observe(self):
        self.calls.append(("observe",))
        return {"session": {**deepcopy(self.runtime), "connected": True,
            "clock": {**self.clock, "ageMs": 0}, "capabilities": {"runLifecycle": True, "pause": True, "synchronousStep": True}}}

    async def stage_authoring_input(self, lease_id, fence, digest, kind, raw):
        self.staged.append((lease_id, fence, digest, kind, raw))
        self.calls.append(("stage", kind))
        assert self.lease["leaseId"] == lease_id and self.lease["fence"] == fence

    def dynamics(self, *, phase="applied", first=10):
        resource = self.plan["dynamics"][0]
        original = {"massKg": 1700., "wheels": [{"position": p, "frictionMultiplier": 2.} for p in ("FL", "FR", "RL", "RR")]}
        declared = {row["position"]: row for row in resource["config"]["nativePhysics"]["params"].get("wheels", [])}
        target = {"massKg": 1800., "wheels": [{"position": p, "frictionMultiplier":
            declared.get(p, {}).get("frictionMultiplier", 2.) * self.plan["road"]["roadMu"] / .8} for p in ("FL", "FR", "RL", "RR")]}
        mass = 1800. if phase == "applied" else 1700.
        return {"resourceId": resource["resourceId"], "resourceVersion": resource["resourceVersion"],
            "resourceSha256": resource["configSha256"], "blueprintId": "vehicle.tesla.model3", "state": phase,
            "beforeMassKg": 1700., "targetMassKg": 1800., "readbackMassKg": mass, "driftDetected": False,
            "dynamicsSchemaVersion": "aw-hil.native-dynamics/2", "beforeParams": original,
            "paramsApplied": sorted(parameter_names(target)), "readbackParams": target if phase == "applied" else original,
            "preparationFrames": [{"frame": frame, "simulationTime": frame * .05, "readbackMassKg": mass}
                                  for frame in (first, first + 1)]}

    def prepare(self, command):
        before = deepcopy(self.original)
        empty = {**deepcopy(self.runtime), "source": {"worldId": "2", "egoId": None, "cameraId": None}}
        stages = [("streams-retired", before), ("world-loaded", empty), ("ego-created", self.runtime), ("sensors-created", self.runtime)]
        handoffs = []
        for stage, after in stages:
            handoffs.append(proof(stage, command, before, after)); before = deepcopy(after)
        actor = self.plan["document"]["actors"][0]
        asset = self.plan["assets"][0]
        weather = deepcopy(self.plan["document"]["environment"]["nativeWeather"]["parameters"])
        target_friction = [row["frictionMultiplier"] for row in self.dynamics()["readbackParams"]["wheels"]]
        mu = {"instanceId": "ego", "nativeActorId": 27, "baselineFriction": [value * .8 / self.plan["road"]["roadMu"] for value in target_friction],
              "targetFriction": target_friction, "readbackFriction": deepcopy(target_friction)}
        row = {"instanceId": "ego", "assetId": actor["assetId"], "assetVersion": actor["assetVersion"],
            "blueprintId": actor["blueprintId"], "nativeActorId": 27, "poseENU": deepcopy(actor["pose"]),
            "currentPoseENU": deepcopy(actor["pose"]), "speedMps": 0., "assetSourceSha256": asset["sourceSha256"],
            "frameDeclarationSha256": plan_hash(asset["frameDeclaration"]), "dynamicsReceipt": self.dynamics()}
        value = {"schemaVersion": "aw-hil.authoring-preparation/1", "planSha256": plan_hash(self.plan),
            "sourceSnapshotHash": self.plan["sceneSnapshotHash"], "documentSha256": self.plan["documentSha256"],
            "admittedIdentity": self.original, "runtimeIdentity": self.runtime,
            "world": {"worldId": "2", "opendriveSha256": self.plan["road"]["fileSha256"], "nativeReadback": {
                "opendriveSha256": self.plan["road"]["fileSha256"], "semanticSha256": self.plan["road"]["semanticSha256"],
                "inputSemanticSha256": self.plan["road"]["semanticSha256"], "mapName": "isolated-fixture"}},
            "actors": [row], "environment": {"requestedHash": plan_hash(weather), "readbackHash": plan_hash(weather), "parameters": weather},
            "roadMu": {"method": "equivalent-tire-friction", "requestedMu": .4, "actors": [mu]},
            **self.clock, "checks": [{"field": field, "passed": True, "expected": expected, "actual": actual}
                for field, expected, actual in [("world", self.plan["road"]["semanticSha256"], self.plan["road"]["semanticSha256"]),
                    ("actors", 1, 1), ("environment", weather, weather), ("roadMu", [target_friction], [target_friction])]],
            "cleanupPolicy": "owned-actors-and-restore-native/v1", "productionAccepted": False, "transaction": {"fixture": True}}
        from app.authoring_execution import TOLERANCES
        value["transaction"] = {"schemaVersion": "aw-hil.authoring-preparation/1", "planHash": plan_hash(self.plan),
            **self.clock, "actors": deepcopy(self.frame()["actors"]), "placementReadback": {
                "ego": {"observedCarlaPose": {"x": 1., "y": -2., "z": 0., "yaw": -90.}}},
            "weather": deepcopy(weather), "dynamicsReceipts": {"ego": deepcopy(row["dynamicsReceipt"])},
            "readbackTolerances": deepcopy(TOLERANCES), "productionAccepted": False, "engineVerified": False,
            "visualAssetEquivalenceVerified": False}
        return value, handoffs

    def cleanup(self, *, partial=False):
        first = self.clock["frame"] + 3
        checks = [{"frame": frame, "inSnapshot": [], "liveActors": [], "inWorldRegistry": []} for frame in (first, first + 1)]
        raw = {"restored": True, "destroyedActorIds": [27], "errors": [], "brakeConfirmed": True,
            "weatherRestored": True, "unknownNativeWrite": False, "allCustodyCleanupChecks": checks,
            "partialPreparation": partial, "custody": {"actorIds": {"ego": 27}, "ownedActorIds": [27],
                "sensorIds": [], "unknownNativeWrite": False, "transactionPrepared": not partial},
            "dynamicsRestored": {} if partial else {"ego": {**self.dynamics(phase="restored", first=self.clock["frame"] + 1), "fullPhysicsReadbackMatched": True}}}
        return {"schemaVersion": "aw-hil.authoring-cleanup/1", "planSha256": plan_hash(self.plan),
            "actors": [{"instanceId": "ego", "nativeActorId": 27, "destroyed": True, "absentFrames": [first, first + 1]}],
            "environmentRestored": True, "dynamicsRestored": True, "inputsReleased": False, "cleanupConfirmed": True,
            "productionAccepted": False, "transaction": raw, "sensorIdsRemoved": [], "settingsRestored": True,
            "inputReleasePolicy": "same-lease-release"}

    def frame(self):
        asset, spec = self.plan["assets"][0], self.plan["document"]["actors"][0]
        return {**self.clock, "step": self.clock["frame"] - 12, "productionAccepted": False, "triggeredActions": [],
            "actors": [{"actorId": "ego", "nativeActorId": 27, "blueprintId": spec["blueprintId"],
                "assetId": spec["assetId"], "assetVersion": spec["assetVersion"], "sourceSha256": asset["sourceSha256"],
                "assetSha256": asset["assetSha256"], "x": 1., "y": -2., "z": 0., "yawDeg": -90.,
                "vx": 0., "vy": 0., "vz": 0., "speedMps": 0.}]}

    async def execute_request(self, method, path, body=None):
        self.calls.append((method, path, deepcopy(body)))
        base = "/api/engine/execution"
        if path == base + "/status":
            return {"enabled": True, "lease": deepcopy(self.lease), "inFlight": self.inflight}
        if path.startswith(base + "/receipt/"):
            return deepcopy(self.receipts[path.rsplit("/", 1)[1]])
        if path.startswith(base + "/lease-request/"):
            return deepcopy(self.admissions[path.rsplit("/", 1)[1]])
        if path == base + "/lease":
            assert body["ttl"] == 120
            self.lease = {"leaseId": str(uuid.uuid4()), "fence": 1, "binding": deepcopy(body["binding"]), "phase": "LEASED",
                "remainingMs": 120000., "invalidReason": None, "recoveryRequired": False,
                "runtimeIdentity": deepcopy(self.original), "sourceHandoffs": []}
        elif path == base + "/lease/renew":
            assert body["ttl"] == 120
        elif path == base + "/lease/release":
            self.lease = None
        elif path == base + "/command":
            action = body["action"]
            assert body["binding"] == self.lease["binding"]
            if action in ("step", "advance"):
                self.clock = {"frame": self.clock["frame"] + 1, "simulationTime": self.clock["simulationTime"] + .05}
            result = {"state": TARGET_STATE[action], **self.clock}
            if action == "initialize":
                prep, handoffs = self.prepare(body)
                result.update(authoringPreparation=prep)
                self.lease.update(runtimeIdentity=deepcopy(self.runtime), sourceHandoffs=handoffs)
            elif action == "stop":
                cleaned = {**deepcopy(self.runtime), "source": {"worldId": "2", "egoId": None, "cameraId": None}}
                result["authoringCleanup"] = self.cleanup(partial=self.failed_initialize)
                self.lease["cleanupHandoff"] = proof("actors-cleaned", body, self.runtime, cleaned)
                self.lease["runtimeIdentity"] = cleaned
            elif action in ("advance", "step"):
                result["authoringFrame"] = self.frame()
                native = step_receipt({**self.record, "runId": self.record["pendingRunId"]}, **{
                    "frame": self.clock["frame"], "simulation_time": self.clock["simulationTime"]})
                result["recordedFrame"] = native["result"]["recordedFrame"]
            self.lease["phase"] = result["state"]
            result.update({key: deepcopy(self.lease[key]) for key in ("runtimeIdentity", "sourceHandoffs")})
            if "cleanupHandoff" in self.lease:
                result["cleanupHandoff"] = deepcopy(self.lease["cleanupHandoff"])
            receipt = {"commandId": body["commandId"], "runRecordId": self.record["id"], "runId": self.record["pendingRunId"],
                "status": "succeeded", "code": None, "replayed": False, "completedAfterDeadline": False, "result": result}
            if action == "initialize" and self.failed_initialize:
                self.lease.update(phase="UNKNOWN", recoveryRequired=True)
                self.lease["sourceHandoffs"] = self.lease["sourceHandoffs"][:3]
                receipt.update(status="unknown", code="known-sensor-registration-failed", result=None)
            if action == "initialize" and self.pure_rejection:
                self.lease.update(phase="LEASED", runtimeIdentity=deepcopy(self.original), sourceHandoffs=[], preparationNoWritesConfirmed=True)
                receipt.update(status="rejected", code="precheck-refused-without-custody", result=None)
            if self.bad:
                self.bad(receipt)
            self.receipts[body["commandId"]] = deepcopy(receipt)
            if action == "initialize" and self.pending_once:
                return {**receipt, "status": "pending", "result": None}
            return receipt
        else:
            raise AssertionError(path)
        response = {"requestId": body["requestId"], "status": "succeeded", "lease": deepcopy(self.lease), "code": None}
        self.admissions[body["requestId"]] = deepcopy(response)
        return response


class AuthoringLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.temporary = temporary.name
        self.fixture = AuthoringFixture(temporary.name)
        self.wire = Protocol(self.fixture)
        self.record = self.wire.record
        self.env = patch.dict("os.environ", {"AW_HIL_ENABLE_GATEWAY_EXECUTION": "1"}); self.env.start(); self.addCleanup(self.env.stop)
        self.adapter = GatewayExecutionAdapter(self.wire, wall_clock=lambda: 100., authoring_inputs=lambda record: (deepcopy(self.wire.plan), ROAD))

    async def initialize(self):
        return await self.adapter.perform(self.record, "initialize")

    async def test_complete_lifecycle_stages_same_lease_preserves_anchor_and_native_clock(self):
        origin = deepcopy(self.record["executionBinding"]["gateway"])
        await self.initialize()
        self.assertEqual(origin, self.record["executionBinding"]["gateway"])
        self.assertEqual(self.wire.runtime, active_identity(self.record))
        self.assertEqual(["plan", "road"], [row[3] for row in self.wire.staged])
        self.assertEqual(canonical(self.wire.plan), self.wire.staged[0][4])
        self.assertEqual(190., self.record["gatewayExecution"]["authoringInitializationCommand"]["deadlineAt"])
        await self.adapter.perform(self.record, "start")
        await self.adapter.perform(self.record, "advance", {})
        await self.adapter.perform(self.record, "pause")
        await self.adapter.perform(self.record, "step", {})
        await self.adapter.perform(self.record, "stop")
        state = self.record["gatewayExecution"]
        self.assertEqual("STOPPED", state["confirmedPhase"])
        self.assertEqual(130., state["authoringStopCommand"]["deadlineAt"])
        self.assertFalse(state["authoringCleanup"]["inputsReleased"])
        await self.adapter.release(self.record)
        self.assertIsNone(state["lease"])
        self.assertEqual(1, sum(row == ("capture",) for row in self.wire.calls))

    async def test_pending_world_handoff_reconciles_only_original_ids(self):
        self.wire.pending_once = True
        with self.assertRaises(GatewayOutcomeUnknown): await self.initialize()
        command_id = self.record["gatewayExecution"]["pending"]["command"]["commandId"]
        before = len(self.wire.calls)
        await self.adapter.reconcile(self.record)
        self.assertTrue(all(row[0] == "GET" for row in self.wire.calls[before:]))
        self.assertTrue(any(row[1].endswith(command_id) for row in self.wire.calls[before:]))
        self.assertEqual("READY", self.record["gatewayExecution"]["confirmedPhase"])
        self.assertEqual(1, sum(row[0] == "POST" and row[1].endswith("/command") for row in self.wire.calls))

    async def test_bad_preparation_never_sets_ready_or_runtime_identity(self):
        corruptions = [lambda r: r["result"].pop("authoringPreparation"),
            lambda r: r["result"]["authoringPreparation"]["actors"][0]["poseENU"].update(x=999),
            lambda r: r["result"]["authoringPreparation"]["actors"][0].update(speedMps=1),
            lambda r: r["result"]["authoringPreparation"]["actors"][0]["dynamicsReceipt"]["readbackParams"].update(massKg=1700),
            lambda r: r["result"]["authoringPreparation"]["roadMu"]["actors"][0]["readbackFriction"].__setitem__(0, 2),
            lambda r: r["result"]["authoringPreparation"]["world"]["nativeReadback"].update(semanticSha256="0" * 64),
            lambda r: r["result"]["sourceHandoffs"][1].update(commandFingerprint="0" * 64),
            lambda r: r.update(completedAfterDeadline=True)]
        for corrupt in corruptions:
            with self.subTest(corrupt=corrupt):
                wire = Protocol(self.fixture); wire.bad = corrupt
                adapter = GatewayExecutionAdapter(wire, wall_clock=lambda: 100., authoring_inputs=lambda record: (deepcopy(wire.plan), ROAD))
                with self.assertRaises(GatewayOutcomeUnknown): await adapter.perform(wire.record, "initialize")
                state = wire.record["gatewayExecution"]
                self.assertIsNone(state["confirmedPhase"])
                self.assertNotIn("runtimeIdentity", state)
                self.assertIsNotNone(state["pending"])

    async def test_terminal_partial_initialization_only_authorizes_same_lease_abort(self):
        self.wire.failed_initialize = True
        with self.assertRaises(GatewayOutcomeUnknown): await self.initialize()
        result = await self.adapter.reconcile(self.record)
        self.assertEqual("authoring-abort-stop", result["nextAction"])
        state = self.record["gatewayExecution"]
        self.assertTrue(state["recoveryOnly"]); self.assertIsNone(state["pending"])
        self.assertNotIn("authoringPreparation", state)
        with self.assertRaises(GatewayExecutionRejected): await self.adapter.perform(self.record, "initialize")
        await self.adapter.perform(self.record, "stop")
        self.assertEqual("STOPPED", state["confirmedPhase"])
        self.assertTrue(state["authoringCleanup"]["transaction"]["partialPreparation"])
        await self.adapter.release(self.record)
        self.assertIsNone(state["lease"])

    async def test_inflight_initialization_cannot_be_converted_to_abort_or_release(self):
        self.wire.failed_initialize = True; self.wire.inflight = True
        with self.assertRaises(GatewayOutcomeUnknown): await self.initialize()
        with self.assertRaises(GatewayOutcomeUnknown): await self.adapter.reconcile(self.record)
        self.assertNotIn("authoringAbortEvidence", self.record["gatewayExecution"])
        with self.assertRaises(GatewayOutcomeUnknown): await self.adapter.release(self.record)

    async def test_positive_no_write_precheck_refusal_releases_without_native_cleanup(self):
        self.wire.pure_rejection = True
        with self.assertRaises(GatewayOutcomeUnknown): await self.initialize()
        result = await self.adapter.reconcile(self.record)
        self.assertEqual("authoring-release", result["nextAction"])
        await self.adapter.release(self.record)
        actions = [row[2]["action"] for row in self.wire.calls if row[0] == "POST" and row[1].endswith("/command")]
        self.assertEqual(["initialize"], actions)
        self.assertIsNone(self.record["gatewayExecution"]["lease"])

    async def test_missing_cleanup_retains_original_pending_and_prevents_release(self):
        await self.initialize()
        self.wire.bad = lambda r: r["result"]["authoringCleanup"]["transaction"]["allCustodyCleanupChecks"][-1].update(liveActors=[27])
        with self.assertRaises(GatewayOutcomeUnknown): await self.adapter.perform(self.record, "stop")
        with self.assertRaises(GatewayOutcomeUnknown): await self.adapter.release(self.record)
        self.assertIsNotNone(self.record["gatewayExecution"]["lease"])

    async def test_zero_profile_friction_is_preserved_as_a_real_zero_readback(self):
        fixture = AuthoringFixture(self.fixture.root / "zero", dynamics_params={"massKg": 1800,
            "wheels": [{"position": p, "frictionMultiplier": 0.} for p in ("FL", "FR", "RL", "RR")]})
        resource = fixture.resources["dyn-fixture"]
        wire = Protocol(fixture)
        adapter = GatewayExecutionAdapter(wire, wall_clock=lambda: 100., authoring_inputs=lambda record: (deepcopy(wire.plan), ROAD))
        await adapter.perform(wire.record, "initialize")
        prep = wire.record["gatewayExecution"]["authoringPreparation"]
        self.assertEqual([0.] * 4, prep["roadMu"]["actors"][0]["readbackFriction"])
        self.assertEqual(plan_hash(resource["config"]), prep["actors"][0]["dynamicsReceipt"]["resourceSha256"])
        await adapter.perform(wire.record, "stop")
        await adapter.release(wire.record)

    async def test_archive_and_replay_keep_runtime_identity_and_independent_origin_proof(self):
        from app.authoring_execution import record_evidence
        await self.initialize()
        record = self.record
        binding = record["executionBinding"]
        evaluation = simulation_snapshot.freeze_evaluation({}, {"id": "fixture-rule", "version": 1, "metrics": ["speed"]}, {"speed": {"unit": "m/s"}})
        cfg = {"mode": "single-ai", "executionTarget": "carla-gateway"}
        snapshot = simulation_snapshot.build_snapshot(binding, cfg, None, [], evaluation)
        binding["simulationSnapshotHash"] = snapshot["sha256"]
        record.update(simulationSnapshot=snapshot, taskId=None, runId=record["pendingRunId"])
        start = await self.adapter.perform(record, "start")
        store = JsonFileReplayStore(self.fixture.root / "replays")
        archive = CarlaRunArchive(store, record, start["receipt"]["result"])
        self.assertEqual(self.wire.runtime, archive.header["gateway"])
        self.assertEqual(self.wire.original, archive.header["authoringEvidence"]["originGateway"])
        step = await self.adapter.perform(record, "advance")
        archive.append(step["receipt"])
        await self.adapter.perform(record, "stop")
        published = archive.finish("isolated fixture", "2026-12-22", authoring_evidence=record_evidence(record, cleanup=True))
        simulation_snapshot.verify_replay(published)
        self.assertIn("authoringFrame", published["frames"][0])
        corrupted = deepcopy(published); corrupted["recording"]["gateway"]["source"]["egoId"] = 99
        with self.assertRaises(ValueError): simulation_snapshot.verify_replay(corrupted)
        corrupted = deepcopy(published); corrupted["frames"][0]["authoringFrame"]["actors"][0]["nativeActorId"] = 99
        with self.assertRaises(ValueError): simulation_snapshot.verify_replay(corrupted)

    async def test_real_isolated_runtime_outputs_pass_platform_and_corruption_fails(self):
        from app.authoring_execution import validate_cleanup_handoff
        path = _REPOSITORY_ROOT / "modules/scene-editor/services/scene-editor-service/docs/evidence/production-completion/stage3/formal-chain-interoperability.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        command, plan = value["initializeCommand"], value["plan"]
        result = value["initializeReceipt"]["result"]
        prepared = validate_preparation(plan, command["binding"], command, result["authoringPreparation"], result["sourceHandoffs"])
        stopped = value["stopReceipt"]["result"]
        validate_cleanup(plan, prepared, stopped["authoringCleanup"])
        validate_cleanup_handoff(stopped["cleanupHandoff"], command["binding"], value["stopCommand"], prepared["runtimeIdentity"])
        advanced = value["advanceReceipt"]["result"]
        validate_frame(plan, prepared, advanced["authoringFrame"], frame=advanced["frame"], seconds=advanced["simulationTime"], step=1)
        changed = deepcopy(prepared); changed["transaction"]["actors"][0]["nativeActorId"] += 1
        with self.assertRaises(ValueError): validate_preparation(plan, command["binding"], command, changed, result["sourceHandoffs"])
        changed = deepcopy(stopped["authoringCleanup"]); changed["transaction"]["custody"]["unknownNativeWrite"] = True
        with self.assertRaises(ValueError): validate_cleanup(plan, prepared, changed)
        changed = deepcopy(stopped["cleanupHandoff"]); changed["originBindingHash"] = "0" * 64
        with self.assertRaises(ValueError): validate_cleanup_handoff(changed, command["binding"], value["stopCommand"], prepared["runtimeIdentity"])

    async def test_actual_zero_runtime_readback_and_full_restore_cross_platform_boundary(self):
        from app.authoring_execution import validate_cleanup_handoff
        path = _REPOSITORY_ROOT / "modules/scene-editor/services/scene-editor-service/docs/evidence/production-completion/stage3/zero-friction-interoperability.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        command, plan = value["initializeCommand"], value["plan"]
        result = value["initializeReceipt"]["result"]
        prepared = validate_preparation(plan, command["binding"], command, result["authoringPreparation"], result["sourceHandoffs"])
        self.assertEqual([0.] * 4, prepared["roadMu"]["actors"][0]["readbackFriction"])
        self.assertEqual(plan["dynamics"][0]["configSha256"], prepared["actors"][0]["dynamicsReceipt"]["resourceSha256"])
        stopped = value["stopReceipt"]["result"]
        validate_cleanup(plan, prepared, stopped["authoringCleanup"])
        validate_cleanup_handoff(stopped["cleanupHandoff"], command["binding"], value["stopCommand"], prepared["runtimeIdentity"])

    async def test_segmented_archive_retains_frame_and_terminal_proof_and_rejects_tamper(self):
        import app.carla_run_archive as archive_module
        path = _REPOSITORY_ROOT / "modules/scene-editor/services/scene-editor-service/docs/evidence/production-completion/stage4/segmented-road-interoperability.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        command, plan = value["initializeCommand"], value["plan"]
        prep = value["initializeReceipt"]["result"]["authoringPreparation"]
        advance = value["advanceReceipt"]["result"]
        stop = value["stopReceipt"]["result"]
        evidence = {"originGateway": {key: command["binding"][key] for key in ("gatewayId", "source", "sensors")},
            "authoringPlanHash": plan_hash(plan), "authoringInitializationCommand": command,
            "authoringPreparation": prep, "sourceHandoffs": value["initializeReceipt"]["result"]["sourceHandoffs"],
            "authoringStopCommand": value["stopCommand"], "authoringCleanup": stop["authoringCleanup"],
            "cleanupHandoff": stop["cleanupHandoff"]}
        snapshot = {"components": {"execution": {"value": {"authoringPlan": plan}}}}
        header = {"recordId": command["binding"]["runRecordId"], "runId": command["binding"]["runId"],
            "start": {"frame": prep["frame"], "simulationTime": prep["simulationTime"]},
            "authoringEvidence": {key: evidence[key] for key in ("originGateway", "authoringPlanHash", "authoringInitializationCommand", "authoringPreparation", "sourceHandoffs")}}
        row = {"recordedFrame": {"frame": advance["frame"], "simulationTime": advance["simulationTime"]},
               "authoringFrame": advance["authoringFrame"]}
        archive_module._verify_authoring_frame(snapshot, header, row, row["recordedFrame"])
        archive_module._verify_authoring_terminal(snapshot, header, evidence)
        for mutate in (lambda item: item["actors"][0]["wheels"][0].update(requestedMu=.4),
                       lambda item: item["actors"][0]["wheels"][0].update(segmentIndex=99)):
            bad = deepcopy(row); mutate(bad["authoringFrame"]["roadGripFrame"])
            with self.assertRaises(ValueError): archive_module._verify_authoring_frame(snapshot, header, bad, bad["recordedFrame"])
        # Build a fully lawful Run around the actual isolated coordinator
        # receipts. UUIDs, source scene digest, native clocks and proofs are
        # unchanged. No safety validator or persistence limit is patched.
        flat = command["binding"]
        original = {key: flat[key] for key in ("gatewayId", "source", "sensors")}
        scene = {"scenarioId": plan["scenarioId"], "versionId": plan["scenarioVersionId"], "version": "v1",
                 "snapshot": value["sceneSnapshot"], "snapshotHash": plan["sceneSnapshotHash"]}
        binding = {"scene": scene, "algorithm": {"reference": flat["algorithmVersionId"],
            "snapshotHash": flat["algorithmSnapshotHash"], "snapshot": value["algorithmSnapshot"]},
            "gateway": original, "authoringPlan": plan, "authoringPlanHash": plan_hash(plan)}
        evaluation = simulation_snapshot.freeze_evaluation({}, {"id": "fixture-rule", "version": 1, "metrics": ["speed"]}, {"speed": {"unit": "m/s"}})
        snapshot = simulation_snapshot.build_snapshot(binding, {"mode": "single-ai", "executionTarget": "carla-gateway"}, None, [], evaluation)
        binding["simulationSnapshotHash"] = snapshot["sha256"]
        record = {"id": flat["runRecordId"], "runId": flat["runId"], "pendingRunId": flat["runId"],
            "scenarioId": plan["scenarioId"], "versionId": plan["scenarioVersionId"], "version": "v1",
            "scenarioName": "isolated support2 protocol fixture", "snapshotHash": plan["sceneSnapshotHash"],
            "taskId": None, "algorithmVersionId": flat["algorithmVersionId"], "executionTarget": "carla-gateway",
            **simulation_snapshot.RUN_DEFAULTS, "executionBinding": binding, "simulationSnapshot": snapshot,
            "gatewayExecution": {"runtimeIdentity": stop["runtimeIdentity"], "authoringInitializationCommand": command,
                "authoringPreparation": prep, "sourceHandoffs": evidence["sourceHandoffs"], "authoringCleanup": stop["authoringCleanup"],
                "authoringStopCommand": value["stopCommand"], "cleanupHandoff": stop["cleanupHandoff"]}}
        # Archive construction occurs at confirmed start, before owned actors
        # are cleaned, using the real initialized identity and preparation.
        before_stop = deepcopy(record)
        before_stop["gatewayExecution"]["runtimeIdentity"] = prep["runtimeIdentity"]
        for key in ("authoringCleanup", "authoringStopCommand", "cleanupHandoff"):
            before_stop["gatewayExecution"].pop(key)
        store = JsonFileReplayStore(self.fixture.root / "segmented-replays")
        archive = CarlaRunArchive(store, before_stop, {"frame": prep["frame"], "simulationTime": prep["simulationTime"]})
        for advance_receipt in value.get("advanceReceipts", [value["advanceReceipt"]]):
            archive.append(advance_receipt)
        published = archive.finish("isolated support2 confirmed stop", "2026-12-22", authoring_evidence=record_evidence(record, cleanup=True))
        self.assertIsNotNone(published)
        self.assertEqual(advance["authoringFrame"]["roadGripFrame"], published["frames"][0]["authoringFrame"]["roadGripFrame"])
        self.assertEqual(evidence, published["recording"]["authoringEvidence"])
        simulation_snapshot.verify_replay(published)
        independently_read = store.load(flat["runId"])
        self.assertEqual(published, independently_read)
        simulation_snapshot.verify_replay(independently_read)
        corrupted = deepcopy(published)
        corrupted["frames"][0]["authoringFrame"]["roadGripFrame"]["actors"][0]["wheels"][0]["requestedMu"] = .4
        with self.assertRaises(ValueError): simulation_snapshot.verify_replay(corrupted)
        if len(published["frames"]) > 1:
            corrupted = deepcopy(published)
            corrupted["frames"][1]["authoringFrame"]["roadGripFrame"]["actors"][0]["wheels"][0]["previousTargetMultiplier"] = .99
            with self.assertRaises(ValueError): simulation_snapshot.verify_replay(corrupted)
            self.assertEqual(.5, published["frames"][1]["authoringFrame"]["roadGripFrame"]["actors"][0]["wheels"][0]["targetMultiplier"])
        result_file = path.parent / "segmented-platform-published-replay.json"
        result_file.write_text(json.dumps(published, sort_keys=True, indent=2), encoding="utf-8")

    async def test_segmented_plan_requires_source2_but_uniform_still_uses_original_domain(self):
        from app.execution_preflight import preflight as execution_preflight
        from app.authoring_run_contract_v1 import SEGMENTED_AUTHORING_SUPPORT
        path = _REPOSITORY_ROOT / "modules/scene-editor/services/scene-editor-service/docs/evidence/production-completion/stage4/segmented-road-interoperability.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        plan = value["plan"]
        scene = {"scenarioId": plan["scenarioId"], "versionId": plan["scenarioVersionId"], "snapshot": value["sceneSnapshot"], "snapshotHash": plan["sceneSnapshotHash"]}
        algorithm = {"id": "fixture", "version": 1, "name": "Explicit protocol fixture", "type": "control", "protocol": "http",
                     "params": {}, "environment": {}, "contract": {"input": {"ego": {"type": "object"}}, "output": {"control": {"type": "object"}}}}
        gateway = Mock(preparation_source=AsyncMock(return_value=preparation()))
        cfg = {"scenarioId": scene["scenarioId"], "versionId": scene["versionId"], "algorithmVersionId": "fixture@v1", "executionTarget": "carla-gateway"}
        kwargs = {"resolve_scene": lambda *args: scene, "resolve_algorithm": lambda reference: algorithm,
                  "gateway": gateway, "transport_enabled": True, "resolve_authoring": lambda scene: plan}
        blocked = await execution_preflight(cfg, **kwargs)
        self.assertFalse(next(row for row in blocked["checks"] if row["name"] == "authoring_prepare_capability")["passed"])
        gateway.preparation_source.return_value["capabilities"]["segmentedAuthoringSupport2"] = deepcopy(SEGMENTED_AUTHORING_SUPPORT)
        accepted = await execution_preflight(cfg, **kwargs)
        self.assertTrue(next(row for row in accepted["checks"] if row["name"] == "authoring_prepare_capability")["passed"])

    async def test_segmented_zero_actual_runtime_receipts_pass_independent_platform_checks(self):
        from app.authoring_execution import validate_cleanup_handoff
        path = _REPOSITORY_ROOT / "modules/scene-editor/services/scene-editor-service/docs/evidence/production-completion/stage4/segmented-zero-interoperability.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        plan, command = value["plan"], value["initializeCommand"]
        result = value["initializeReceipt"]["result"]
        prepared = validate_preparation(plan, command["binding"], command, result["authoringPreparation"], result["sourceHandoffs"])
        stopped = value["stopReceipt"]["result"]
        validate_cleanup(plan, prepared, stopped["authoringCleanup"])
        validate_cleanup_handoff(stopped["cleanupHandoff"], command["binding"], value["stopCommand"], prepared["runtimeIdentity"])
        advanced = value["advanceReceipt"]["result"]
        validate_frame(plan, prepared, advanced["authoringFrame"], frame=advanced["frame"], seconds=advanced["simulationTime"], step=1)
        self.assertEqual([0.] * 4, [wheel["readbackMultiplier"] for wheel in prepared["roadGripFrame"]["actors"][0]["wheels"]])

    async def test_task_preflight_and_run_freeze_same_original_document_and_exact_plan(self):
        from app import main
        from app.models import TestTaskCreate
        from app.standard_scene_files import StandardSceneFiles
        StandardSceneFiles(self.fixture.root / "source-files").save("isolated.xodr", ROAD)
        scene = {"id": self.fixture.scene["scenarioId"], "name": "isolated authoring", "snapshot": deepcopy(self.fixture.scene["snapshot"])}
        version = {"id": self.fixture.scene["versionId"], "version": self.fixture.scene["version"], "snapshot": deepcopy(scene["snapshot"])}
        algorithm = {"id": "fixture-pid", "name": "isolated PID protocol fixture", "version": 1, "history": [],
            "type": "control", "protocol": "http", "health": "contract_valid", "params": {}, "environment": {"endpoint": "http://fixture.invalid"},
            "contract": deepcopy(self.record["executionBinding"]["algorithm"]["snapshot"]["contract"])}
        for table, values in ((main.resources, self.fixture.resources), (main.scenarios, {scene["id"]: scene}),
                (main.scenario_versions, {scene["id"]: [version]}), (main.algorithms, {algorithm["id"]: algorithm}),
                (main.projects, {"fixture-project": {"id": "fixture-project", "status": "active"}})):
            self.enterContext(patch.dict(table, values))
        self.enterContext(patch.object(main, "_actor_asset_registry", self.fixture.registry))
        self.enterContext(patch.object(main.scenario_storage, "data_dir", self.fixture.root))
        self.enterContext(patch.object(main, "gateway_client", self.wire))
        body = TestTaskCreate(name="isolated authored task", projectId="fixture-project", scenarioVersionId=version["id"],
            algorithmVersionId="fixture-pid@v1", executionConfig={"mode": "single-ai", "executionTarget": "carla-gateway"})
        task = main._build_single_test_task_record(body)
        self.assertIsInstance(task, dict, task)
        self.assertEqual(self.wire.plan, task["frozenInputs"]["authoringPlan"])
        self.assertEqual("bound", main._task_view(task)["dynamicsBindingStatus"])
        self.enterContext(patch.dict(main.test_tasks, {task["id"]: task}))
        manager = main.EngineManager()
        self.enterContext(patch.object(main, "manager", manager))
        self.enterContext(patch.object(main, "replay_store", JsonFileReplayStore(self.fixture.root / "task-replays")))
        self.enterContext(patch.object(main, "management_store", Mock()))
        self.enterContext(patch.object(main, "_audit", Mock()))
        self.enterContext(patch.object(main, "_auto_evaluate_run", AsyncMock()))
        async def stop_keepalive():
            manager._stop_lease_keepalive()
        self.addAsyncCleanup(stop_keepalive)
        report = await manager.execution_preflight({"taskId": task["id"]})
        checks = {row["name"]: row for row in report["checks"]}
        self.assertTrue(checks["authoring_execution"]["passed"], checks)
        self.assertTrue(checks["simulation_snapshot"]["passed"], checks)
        frozen = report["binding"]["simulationSnapshot"]
        record = await manager.create_run({"taskId": task["id"], "expectedSimulationSnapshotHash": frozen["sha256"]})
        self.assertEqual(self.wire.plan, record["executionBinding"]["authoringPlan"])
        self.assertEqual(self.wire.plan["document"], frozen["components"]["execution"]["value"]["authoringPlan"]["document"])
        self.assertEqual("CREATED", record["state"])
        self.assertEqual([], self.wire.staged)
        self.wire.record = record
        await manager.gateway_action("initialize", record_id=record["id"])
        self.assertEqual("READY", record["state"])
        initialized = record["gatewayExecution"]["authoringInitializationCommand"]["binding"]
        self.assertEqual(record["pendingRunId"], initialized["runId"])
        self.assertEqual(record["id"], initialized["runRecordId"])
        self.assertEqual({key: record["executionBinding"]["gateway"][key] for key in ("gatewayId", "source", "sensors")},
                         {key: initialized[key] for key in ("gatewayId", "source", "sensors")})
        self.assertEqual(record["executionBinding"]["authoringPlanHash"], initialized["authoringPlanHash"])
        self.assertEqual(record["executionBinding"]["authoringPlan"]["scenarioVersionId"], initialized["scenarioVersionId"])
        await manager.start_run({})
        await manager.gateway_action("advance", {})
        await manager.stop_run()
        await manager.release_gateway(record["id"])
        self.assertEqual("STOPPED", record["gatewayExecution"]["confirmedPhase"])
        self.assertIsNone(record["gatewayExecution"]["lease"])
        from fastapi import HTTPException
        for pure_refusal in (False, True):
            self.wire.failed_initialize = not pure_refusal
            self.wire.pure_rejection = pure_refusal
            candidate_report = await manager.execution_preflight({"taskId": task["id"]})
            candidate = await manager.create_run({"taskId": task["id"],
                "expectedSimulationSnapshotHash": candidate_report["binding"]["simulationSnapshot"]["sha256"]})
            self.wire.record = candidate
            with self.assertRaises(HTTPException): await manager.gateway_action("initialize", record_id=candidate["id"])
            await manager.reconcile_gateway(candidate["id"])
            self.assertEqual("FAILED", candidate["state"])
            self.assertTrue(candidate["gatewayExecution"]["recoveryOnly"])
            self.assertNotIn("authoringPreparation", candidate["gatewayExecution"])
            if not pure_refusal:
                await manager.stop_run()
                self.assertEqual("STOPPED", candidate["gatewayExecution"]["confirmedPhase"])
            await manager.release_gateway(candidate["id"])
            self.assertIsNone(candidate["gatewayExecution"]["lease"])
        await self._assert_dynamics_drift_preserves_frozen_task(task, manager)

    async def _assert_dynamics_drift_preserves_frozen_task(self, task, manager):
        before = deepcopy(task["frozenInputs"])
        self.fixture.resources["dyn-fixture"]["config"]["nativePhysics"]["params"]["massKg"] = 1900
        failed = await manager.execution_preflight({"taskId": task["id"]})
        self.assertFalse(next(row for row in failed["checks"] if row["name"] == "authoring_execution")["passed"])
        self.assertEqual(before, task["frozenInputs"])


if __name__ == "__main__": unittest.main()
